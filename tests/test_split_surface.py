"""Split along a surface, a mould's parting surface: against what Inventor
2027 makes of the same 60 x 40 x 20 block."""
import math
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402,F401

from PySide6 import QtWidgets  # noqa: E402

from inventcraft.core import features as F  # noqa: E402
from inventcraft.core import kernel, sketch  # noqa: E402
from inventcraft.core.document import Document  # noqa: E402
from inventcraft.ui.main_window import MainWindow  # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if extra != "" and not cond else ""))
    if not cond:
        FAILS.append(name)


def pushed(doc, plane, draw, **fields):
    made = F.SketchFeature()
    made.sketch = sketch.Sketch(plane)
    draw(made.sketch)
    doc.add_feature(made)
    out = F.ExtrudeFeature()
    out.sketch_id = made.id
    for key, value in fields.items():
        setattr(out, key, value)
    doc.add_feature(out)
    return out


def step(s):
    s.add_line((-5, 8), (30, 8))
    s.add_line((30, 8), (30, 14))
    s.add_line((30, 14), (65, 14))


def arc(s):
    # through (-5, 6), (30, 16) and (65, 6)
    r = (35.0 ** 2 + 10.0 ** 2) / 20.0
    t = math.atan2(6.0 - (16.0 - r), 35.0)
    s.add_arc((30, 16.0 - r), r, t, math.pi - t)


def part(line, doc=None, **fields):
    """The block with a surface run right across it, and split by that."""
    doc = doc or Document()
    pushed(doc, sketch.SketchPlane((0, 0, 0), (0, 0, 1), (1, 0, 0)),
           lambda s: s.add_rectangle((0, 0), (60, 40)), distance="20")
    pushed(doc, sketch.SketchPlane((0, 0, 0), (0, -1, 0), (1, 0, 0)), line,
           distance="120", operation="surface", extent="symmetric")
    doc.rebuild()
    if fields.pop("split", True):
        made = F.SplitFeature()
        made.surface = doc.quilts[0].name
        for key, value in fields.items():
            setattr(made, key, value)
        doc.add_feature(made)
        doc.rebuild()
        return doc, made
    return doc, None


def volumes(doc):
    return sorted(round(kernel.volume(b.shape), 2) for b in doc.bodies)


for name, line, want in (
        ("a stepped one", step, [21600.0, 26400.0]),
        ("a sloping one", lambda s: s.add_line((-5, 5), (65, 15)),
         [24000.0, 24000.0]),
        ("a curved one", arc, [15214.73, 32785.27])):
    doc, made = part(line)
    check("as Inventor: two solids by %s" % name, not made.error and all(
        abs(a - b) < 0.02 for a, b in zip(volumes(doc), want))
        and len(doc.bodies) == 2, (made.error, volumes(doc)))
for name, line, want in (("stepped", step, 48000.0), ("curved", arc,
                                                      48000.0)):
    kept = {}
    for keep in ("front", "back"):
        doc, made = part(line, keep=keep)
        kept[keep] = kernel.bounding_box(doc.shape)
        check("%s, only the %s is left" % (name, keep), not made.error
              and len(doc.bodies) == 1, made.error)
        want -= kernel.volume(doc.shape)
    check("%s: the two are the whole between them" % name, abs(want) < 0.02,
          want)
    check("%s: one is over the surface and one under" % name,
          sorted(round(b[5]) for b in kept.values()) == (
              [14, 20] if name == "stepped" else [16, 20]), kept)

doc, made = part(step, mode="faces", all_faces=True)
check("faces are divided and the solid stays whole", not made.error
      and len(doc.bodies) == 1 and len(kernel.faces(doc.shape)) == 10,
      (made.error, len(kernel.faces(doc.shape))))
doc, made = part(lambda s: s.add_line((-5, 8), (30, 8)))
check("one that stops half way is refused, saying what to do",
      "extend it" in str(made.error), made.error)
doc, made = part(step)
again = F.SplitFeature()
again.load_fields(made.field_dict())
check("the surface is kept in the file", again.surface == made.surface)
check("a split by a plane says nothing of one",
      "surface" not in F.SplitFeature().field_dict())
made.surface = "Nothing1"
doc.rebuild()
check("a surface gone is said by name", "Nothing1" in str(made.error),
      made.error)

app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
win = MainWindow()
win.resize(1200, 800)
win.show()


def settle():
    for _ in range(20):
        app.processEvents()


settle()
win.new_document(prompt=False)
doc, _none = part(step, win.document, split=False)
name = doc.quilts[0].name
settle()
win.new_feature(F.SplitFeature)
settle()
dlg = win._active_dialog
dlg.method.set_value("solid")
dlg.tool_pick.set_picking(True)
face = kernel.faces(doc.quilts[0].shape)[0]
held = win.viewport.selected_faces
win.viewport.selected_faces = lambda: [face]
dlg.on_selection()
win.viewport.selected_faces = held
settle()
check("a click on the surface makes it the tool",
      dlg.feature.surface == name and dlg.plane.currentText() == name,
      (dlg.feature.surface, dlg.plane.currentText()))
made = dlg.feature
dlg.commit()
settle()
check("and the block is in two", not made.error and len(doc.bodies) == 2,
      (made.error, len(doc.bodies)))
win.edit_feature(made.id)
settle()
dlg = win._active_dialog
check("opened again it still names it", dlg.plane.currentText() == name)
dlg.plane.setCurrentIndex(dlg.plane.findData("XY"))
dlg.store()
check("a plane taken instead lets it go", made.surface == ""
      and made.plane == "XY")
dlg.cancel()

print("\n%s" % ("all passed" if not FAILS else "%d failed: %s" % (
    len(FAILS), ", ".join(FAILS))))
sys.stdout.flush()
os._exit(1 if FAILS else 0)
