"""Core/Cavity: the two halves of a mould about a part, against the block's
own volume, and that nothing of either half is in the way as it opens."""
import math
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402,F401

from OCP.BRepMesh import BRepMesh_IncrementalMesh  # noqa: E402
from PySide6 import QtWidgets  # noqa: E402

from inventcraft.core import features as F  # noqa: E402
from inventcraft.core import kernel, sketch  # noqa: E402
from inventcraft.core.document import Document  # noqa: E402
from inventcraft.core.mold import CoreCavityFeature, halves  # noqa: E402
from inventcraft.core.modelparams import feature_fields  # noqa: E402
from inventcraft.ui.main_window import MainWindow  # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if extra != "" and not cond else ""))
    if not cond:
        FAILS.append(name)


FLOOR = ((0, 0, 0), (0, 0, 1), (1, 0, 0))
FRONT = ((0, 0, 0), (0, -1, 0), (1, 0, 0))


def pushed(doc, plane, draw, **fields):
    made = F.SketchFeature()
    made.sketch = sketch.Sketch(sketch.SketchPlane(*plane))
    draw(made.sketch)
    doc.add_feature(made)
    out = F.ExtrudeFeature()
    out.sketch_id = made.id
    for key, value in fields.items():
        setattr(out, key, value)
    doc.add_feature(out)
    doc.rebuild()
    return out


def disc(r, *at):
    return lambda s: s.add_circle(at or (0, 0), r)


def cup(doc=None, taper="-2"):
    """A cup, mouth down: 40 across, 30 high, 2 thick."""
    doc = doc or Document()
    pushed(doc, FLOOR, disc(20), distance="30", taper=taper)
    pushed(doc, FLOOR, disc(18), distance="28", taper=taper, operation="cut")
    return doc


def mould(doc, **fields):
    made = CoreCavityFeature()
    for key, value in fields.items():
        setattr(made, key, value)
    doc.add_feature(made)
    doc.rebuild()
    return made


def body(doc, name):
    return next((b.shape for b in doc.bodies if b.name == name), None)


def fills(doc, made, block, part="Solid1"):
    """The two halves and the part are the whole block, one solid each."""
    halves = body(doc, "Core"), body(doc, "Cavity")
    if made.error or None in halves:
        return False
    whole = sum(map(kernel.volume, halves)) + kernel.volume(body(doc, part))
    return (abs(whole - block) < 1e-6 * block
            and all(len(kernel.solids(h)) == 1 and kernel.is_valid(h)
                    for h in halves)
            and kernel.common_volume(*halves) < 1e-6)


def opens(doc, way=(0, 0, 1)):
    """Neither half runs into the part as it is pulled off."""
    part = body(doc, "Solid1")
    for step in (0.5, 5.0, 40.0):
        for name, s in (("Cavity", step), ("Core", -step)):
            moved = kernel.translate(body(doc, name), [s * c for c in way])
            if kernel.common_volume(moved, part) > 1e-3:
                return False
    return True


print("== a cup")
doc = cup()
made = mould(doc)
check("the halves and the cup fill the block", fills(doc, made, 80 * 80 * 70),
      made.error)
check("it opens", opens(doc))
box = kernel.exact_bounding_box(body(doc, "Cavity"))
check("they part at the mouth", abs(box[2]) < 1e-3 and abs(box[5] - 50) < 1e-3,
      box)
box = kernel.exact_bounding_box(body(doc, "Core"))
check("the core goes up inside", abs(box[2] + 20) < 1e-3
      and abs(box[5] - 28) < 1e-3, box)
check("nothing to say but that it opens", "it opens" in made.summary(),
      made.summary())

mesh = BRepMesh_IncrementalMesh(doc.shape, 1.0)
box = kernel.exact_bounding_box(body(doc, "Solid1"))
again = halves(body(doc, "Solid1"), 20, 20, 20)
check("a part drawn on the screen is measured no looser", abs(
    kernel.volume(again.core) + kernel.volume(again.cavity)
    + kernel.volume(body(doc, "Solid1")) - 80 * 80 * 70) < 0.5, box)

print("== the way it opens")
made.flip = True
doc.rebuild()
box = kernel.exact_bounding_box(body(doc, "Cavity"))
check("turned round, the cavity is the inside's", abs(box[5] - 28) < 1e-3
      and fills(doc, made, 80 * 80 * 70) and opens(doc, (0, 0, -1)), box)
made.flip = False

print("== shrinkage, the block, the part")
made.shrinkage = "2"
made.side, made.above, made.below = "10", "15", "25"
doc.rebuild()
grown = 40 * 1.02
check("2% bigger all round", fills(
    doc, made, (grown + 20) ** 2 * (30 * 1.02 + 40)), made.error)
made.opening = "50"
doc.rebuild()
box = kernel.exact_bounding_box(body(doc, "Cavity"))
check("opened, the cavity is up", abs(box[2] - 50) < 1e-3, box)
made.keep, made.opening = False, "0"
doc.rebuild()
check("the part can go", sorted(b.name for b in doc.bodies)
      == ["Cavity", "Core"], [b.name for b in doc.bodies])
made.side = "0"
doc.rebuild()
check("a block no bigger than the part is refused",
      "bigger" in str(made.error), made.error)
made.side, made.keep = "10", True
kept = Document()
kept.load_dict(doc.to_dict())
kept.rebuild()
again = kept.features[-1]
check("the file keeps it", again.to_dict() == made.to_dict())
check("its sizes are parameters", [f[0] for f in feature_fields(made)]
      == ["shrinkage", "side", "above", "below", "opening"])

print("== holes")
doc = cup()
pushed(doc, FLOOR, disc(3, 8, 0), distance="60", operation="cut")
pushed(doc, FLOOR, disc(3, -8, 0), distance="60", operation="cut")
made = mould(doc)
check("both are closed", fills(doc, made, 80 * 80 * 70) and opens(doc)
      and made._made.holes == 2, made.error)
check("and it says so, and that they have no draft",
      "2 hole(s) closed" in made.summary() and "no draft" in made.summary(),
      made.summary())

print("== where they part, found")
doc = Document()
pushed(doc, FRONT, disc(10), distance="40")
made = mould(doc)
check("a cylinder lying down parts half way", abs(
    kernel.exact_bounding_box(body(doc, "Core"))[5]) < 1e-3
    and fills(doc, made, 60 * 80 * 60) and opens(doc), made.error)
doc = Document()
pushed(doc, FLOOR, lambda s: s.add_rectangle((0, 0), (30, 30)), distance="10")
pushed(doc, ((0, 0, 10), (0, 0, 1), (1, 0, 0)),
       lambda s: s.add_rectangle((10, 0), (40, 30)), distance="10")
made = mould(doc)
check("a step parts at the step", abs(made._made.height - 10) < 1e-3
      and fills(doc, made, 80 * 70 * 60) and opens(doc), made.error)

print("== what it cannot do is said")
doc = cup()
pushed(doc, FRONT, disc(4, 0, 14), distance="60", operation="cut")
made = mould(doc)
check("a hole through the side needs a slide", "slide" in str(made.error),
      (made.error, made.summary(), opens(doc) if not made.error else ""))
doc = Document()
pushed(doc, FLOOR, lambda s: s.add_rectangle((0, 0), (40, 30)), distance="20")
pushed(doc, ((0, 0, 0), (0, 1, 0), (-1, 0, 0)), disc(3, -20, 10),
       distance="10", operation="cut")
made = mould(doc)
check("a hollow in the side stops it opening, and it says so",
      not made.error and "stop it opening" in made.summary(),
      made.error or made.summary())




def plate(*draws, across="400"):
    """A plate 60 x 40 x 20 with something cut in from its sides; with 400
    across it goes right through, with 60 it stops 30 deep."""
    doc = Document()
    pushed(doc, FLOOR, lambda s: s.add_rectangle((0, 0), (60, 40)),
           distance="20")
    for draw in draws:
        pushed(doc, FRONT, draw, distance=across, operation="cut",
               extent="symmetric")
    return doc


SHAPES = (("round", disc(4, 30, 10)),
          ("square", lambda s: s.add_rectangle((20, 5), (40, 15))),
          ("pointed", lambda s: [s.add_line(a, b) for a, b in (
              ((30, 5), (35, 10)), ((35, 10), (30, 15)),
              ((30, 15), (25, 10)), ((25, 10), (30, 5)))]))
for name, draw in SHAPES:
    made = mould(plate(draw))
    check("a %s hole through the side of a solid plate needs one too" % name,
          "slide" in str(made.error), made.error or made.summary())
    doc = plate(draw, across="60")
    made = mould(doc)
    check("a %s one that stops inside is no hole that was closed" % name,
          not made.error and "stop it opening" in made.summary()
          and "closed" not in made.summary(), made.error or made.summary())
    check("and leaves the core as it is without, in one piece",
          not made.error and fills(doc, made, 100 * 80 * 60) and abs(
              kernel.volume(body(doc, "Core")) - 100 * 80 * 20) < 1e-3,
          made.error or kernel.volume(body(doc, "Core")))
doc = plate(disc(4, 30, 10), across="4")
made = mould(doc)
check("a shallow one is not called a hole through",
      not made.error and "stop it opening" in made.summary(),
      made.error or made.summary())
doc = plate()
pushed(doc, FLOOR, disc(5, 30, 20), distance="20", operation="cut")
made = mould(doc)
check("a hole along the way out is closed as before",
      made._made is not None and made._made.holes == 1
      and fills(doc, made, 100 * 80 * 60) and opens(doc), made.error)

print("== a parting surface")
doc = Document()
# a plate up a slope: no level line goes all round it
pushed(doc, FRONT, lambda s: [s.add_line(a, b) for a, b in (
    ((0, 0), (40, 30)), ((40, 30), (40, 35)), ((40, 35), (0, 5)),
    ((0, 5), (0, 0)))], distance="30")
made = mould(doc)
check("an outline that climbs asks for one", "not flat" in str(made.error),
      made.error)
doc = Document()
pushed(doc, FRONT, lambda s: [s.add_line(a, b) for a, b in (
    ((0, 0), (40, 30)), ((40, 30), (40, 35)), ((40, 35), (0, 5)),
    ((0, 5), (0, 0)))], distance="30")
pushed(doc, FRONT, lambda s: s.add_line((-40, -30), (80, 60)),
       distance="200", operation="surface", extent="symmetric")
made = mould(doc, parting=doc.quilts[0].name)
check("and with it is made", fills(doc, made, 80 * 70 * 75) and opens(doc),
      made.error)
made.parting = "Gone"
doc.rebuild()
check("one that is gone is said to be", "Gone is gone" in str(made.error),
      made.error)
doc = cup()
check("a plane does too", fills(doc, mould(doc, parting="XY"), 80 * 80 * 70))

print("== the window")
app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
win = MainWindow()
win.resize(1200, 800)
win.show()


def settle():
    for _ in range(20):
        app.processEvents()


settle()
win.new_document(prompt=False)
doc = cup(win.document)
settle()
win.new_feature(CoreCavityFeature)
settle()
dlg = win._active_dialog
made = dlg.feature
check("it opens with the halves made", dlg.ok_button.isEnabled()
      and fills(doc, made, 80 * 80 * 70) and made.parting == "",
      dlg.status.text())
check("and says it opens", "\u2713" in dlg.status.text(), dlg.status.text())
dlg.shrinkage.set_text("1.5")
dlg.preview()
for text in ("30", "0"):
    dlg.opening.set_text(text)
    dlg.preview()
    settle()
check("changed again after it was drawn, it is made still", not made.error,
      made.error)
check("the shrinkage is taken", made.shrinkage == "1.5" and fills(
    doc, made, (40 * 1.015 + 40) ** 2 * (30 * 1.015 + 40)), made.error)
dlg.commit()
settle()
check("and it is in the part", not made.error and sorted(
    b.name for b in doc.bodies) == ["Cavity", "Core", "Solid1"], made.error)
win.edit_feature(made.id)
settle()
dlg = win._active_dialog
check("opened again it has what it was given",
      dlg.shrinkage.text() == "1.5" and dlg.keep.isChecked()
      and dlg.parting.currentData() == "", dlg.shrinkage.text())
dlg.cancel()

print("\n%s" % ("all passed" if not FAILS else "%d failed: %s" % (
    len(FAILS), ", ".join(FAILS))))
sys.stdout.flush()
os._exit(1 if FAILS else 0)
