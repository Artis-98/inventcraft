"""Save Copy As Part: an assembly as one part, each component a body where
it sits, in its own appearance; a part placed twice stored once; sub-
assemblies taken apart; the file opening on its own, in a worker too."""
import os
import shutil
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402,F401

os.environ.setdefault("INVENTCRAFT_SETTINGS_ORG", "IITEG-tests")

from PySide6 import QtCore, QtWidgets                              # noqa: E402

from inventcraft.core import asm_to_part, kernel                         # noqa: E402
from inventcraft.core.assembly import AssemblyDocument                   # noqa: E402
from inventcraft.core.document import Document                           # noqa: E402
from inventcraft.core.features import (PrimitiveFeature,                 # noqa: E402
                                       StoredBodyFeature)

FAILS = []
WORK = tempfile.mkdtemp(prefix="ic_asm_part_")


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + ("  " + str(extra) if extra and not cond else ""))
    if not cond:
        FAILS.append(name)


def part(name, kind, a, b, c, appearance):
    d = Document()
    sizes = dict(kind=kind, a=a, b=b)
    if c:
        sizes["c"] = c
    d.add_feature(PrimitiveFeature(**sizes))
    d.appearance = appearance
    d.rebuild()
    return d.save(os.path.join(WORK, name))


plate = part("Plate", "box", "200", "100", "10", "Brick, Red")
post = part("Post", "box", "20", "20", "80", "Oak")
pin = part("Pin", "cylinder", "5", "30", "", "Steel, Brushed")

sub = AssemblyDocument()
sub.path = os.path.join(WORK, "Post and pin.icasm")
sub.place(post)
p2 = sub.place(pin)
p2.placement.position = [10.0, 10.0, 80.0]
sub.save(sub.path)

asm = AssemblyDocument()
asm.path = os.path.join(WORK, "Bench.icasm")
asm.place(plate)
left = asm.place(sub.path)
left.placement.position = [10.0, 10.0, 10.0]
right = asm.place(sub.path)
right.placement.position = [170.0, 70.0, 10.0]
hidden = asm.place(pin)
hidden.visible = False
asm.save(asm.path)
asm.rebuild()

print("the parts of it")
found = asm_to_part.leaves(asm)
names = [n for n, _s, _l in found]
check("every visible part, sub-assemblies opened: 1 + 2 x 2",
      len(found) == 5, names)
check("named by where they are", any("Post and pin" in n and "Pin" in n
                                     for n in names), names)
check("each with its own appearance", {l.name for _n, _s, l in found if l}
      >= {"Brick, Red", "Oak", "Steel, Brushed"},
      [l and l.name for _n, _s, l in found])
check("the hidden one left out, unless asked",
      len(asm_to_part.leaves(asm, include_hidden=True)) == 6)

print("as one part")
doc = asm_to_part.as_part(asm)
check("five bodies", len(doc.bodies) == 5, len(doc.bodies))
check("made of Stored Body features", all(isinstance(f, StoredBodyFeature)
                                         for f in doc.features))
check("a part placed twice stored once: three shapes for five bodies",
      len(doc.stored) == 3, len(doc.stored))


def volume(shape):
    return kernel.volume(shape)


want = 200 * 100 * 10 + 2 * (20 * 20 * 80 + 3.14159265 * 25 * 30)
check("all of it, as much material as the assembly",
      abs(volume(doc.shape) - want) < 1.0, (volume(doc.shape), want))
check("each body keeps its appearance",
      set(doc.body_appearances.values())
      >= {"Brick, Red", "Oak", "Steel, Brushed"}, doc.body_appearances)
check("and is drawn in its colour",
      doc.colour_of(next(n for n, a in doc.body_appearances.items()
                         if a == "Oak")).lower()
      != doc.colour_of(next(n for n, a in doc.body_appearances.items()
                            if a == "Brick, Red")).lower())

print("saved, and opened on its own")
out = asm_to_part.save_as_part(asm, os.path.join(WORK, "Bench as part"))
moved = os.path.join(tempfile.mkdtemp(prefix="ic_elsewhere_"),
                     "Bench as part.icpart")
shutil.copyfile(out, moved)
shutil.rmtree(WORK)                     # the parts gone: nothing links back
back = Document.load(moved)
check("it opens with the parts gone", len(back.bodies) == 5
      and not [f.error for f in back.features if f.error],
      [f.error for f in back.features if f.error])
check("the same material", abs(volume(back.shape) - want) < 1.0)
check("its appearances kept", back.body_appearances == doc.body_appearances)

print("a worker's copy, handed the text and the path")
copy = Document()
copy.path = moved
copy.load_dict(back.to_dict())
copy.rebuild()
check("builds from the file", len(copy.bodies) == 5
      and not [f.error for f in copy.features if f.error])

print("from the window")
from inventcraft.ui.main_window import MainWindow                        # noqa: E402
WORK2 = tempfile.mkdtemp(prefix="ic_asm_part2_")
plate = Document()
plate.add_feature(PrimitiveFeature(kind="box", a="50", b="50", c="5"))
plate.appearance = "Oak"
plate.rebuild()
plate_path = plate.save(os.path.join(WORK2, "Board"))
a2 = AssemblyDocument()
a2.path = os.path.join(WORK2, "Two boards.icasm")
a2.place(plate_path)
o = a2.place(plate_path)
o.placement.position = [0.0, 0.0, 20.0]
a2.save(a2.path)
app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
win = MainWindow()
win.resize(1300, 850)
win.show()
win.open_path(a2.path)
loop = QtCore.QEventLoop()
QtCore.QTimer.singleShot(800, loop.quit)
loop.exec()
written = win.save_copy_as_part(os.path.join(WORK2, "Two boards part.icpart"))
check("File, Save Copy As Part writes it", written
      and os.path.isfile(written), written)
check("with a picture of it",
      bool(Document.load(written, build=False).thumbnail))

print("a body that is several solids is drawn in its colour")
from inventcraft.core import kernel as _k                                # noqa: E402
from inventcraft.core.features import brep_bytes                         # noqa: E402
group = Document()
group.stored["g"] = brep_bytes(_k.compound([
    _k.make_box(10, 10, 10) if hasattr(_k, "make_box") else
    Document.load(written).shape]))
group.add_feature(StoredBodyFeature(name="Group", key="g"))
group.body_colours["Group"] = "#ff0000"
group.rebuild()
check("the part says its colour", group.colour_of("Group") == "#ff0000")
win.viewport._paint = [(b.shape, group.colour_of(b.name))
                       for b in group.bodies]
pieces = win.viewport._paint_in(group.shape)
check("each solid of it gets the colour", len(pieces) == 2 and all(
    c == "#ff0000" for _s, c in pieces), pieces)

print()
print("FAILED: %s" % FAILS if FAILS else "ALL PASSED")
sys.exit(1 if FAILS else 0)
