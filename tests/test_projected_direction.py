"""A projected view told which way to look is drawn that way, whoever
draws it, and a saved drawing keeps its lines until it is updated."""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import harness  # noqa: E402,F401

from inventcraft.core import drawing as dwg, fileformat, hlr  # noqa: E402
from inventcraft.core import views, workers  # noqa: E402
from inventcraft.core.document import Document  # noqa: E402
from inventcraft.core.features import PrimitiveFeature  # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + ascii(extra)) if extra != "" and not cond else ""),
          flush=True)
    if not cond:
        FAILS.append(name)


workers.pool = lambda: None         # drawn here, as an agent's are

folder = tempfile.mkdtemp()
part = Document()
part.add_feature(PrimitiveFeature(kind="box", a="40", b="30", c="20"))
part.add_feature(PrimitiveFeature(kind="cylinder", a="5", b="35"))
part.rebuild()
part.save(os.path.join(folder, "p.icpart"))


def lines(projection):
    return sorted(repr(x) for x in projection.to_dict().items())


doc = dwg.DrawingDocument()
doc.path = os.path.join(folder, "d.icdraw")
sheet = doc.add_sheet("A3")
base = dwg.View(kind=dwg.BASE, orientation="front", scale=1.0, x=120, y=150)
base.ref = fileformat.ComponentRef(path="p.icpart", name="p.icpart")
doc.add_view(sheet, base)
turned = dwg.View(kind=dwg.PROJECTED, parent=base.id, x=220, y=80)
direction, up = views.iso_orientation(*views.orientation_of(base), 1, 1)
below = views.iso_orientation(*views.orientation_of(base), 1, -1)
check("the two sides differ", max(
    abs(a - b) for a, b in zip(direction, below[0])) > 0.1)
turned.direction, turned.up = list(direction), list(up)
doc.add_view(sheet, turned)
gen = views.Generator()
gen.rebuild(doc, folder)
shape = gen.library.shape(os.path.join(folder, "p.icpart"))
right = lines(hlr.project(shape, direction, up,
                          hidden=doc.view_display(sheet, turned)
                          == dwg.WITH_HIDDEN))
wrong_projection = hlr.project(shape, *below, hidden=doc.view_display(
    sheet, turned) == dwg.WITH_HIDDEN)
wrong = lines(wrong_projection)
check("another picture from below", right != wrong)
check("drawn the way it was told", lines(turned.projection) == right)

# a drawing saved with the lines of before
turned.projection = wrong_projection
doc.save(doc.path)
old = dwg.DrawingDocument.load(doc.path)
view = old.active().view(turned.id)
kept = lines(view.projection)
gen = views.Generator()
gen.rebuild(old, folder)
check("opened, it looks as it was saved", lines(view.projection) == kept)
gen.rebuild(old, folder, force=True)
check("updated, it looks the way it was told",
      lines(view.projection) == right)
sys.exit(1 if FAILS else 0)
