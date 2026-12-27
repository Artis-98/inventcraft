"""The point a drill leaves in a blind hole, and the spotface, against what
Inventor 2027 makes in the same 60 x 40 x 20 block."""
import math
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402,F401

from PySide6 import QtWidgets  # noqa: E402

from inventcraft.core import features as F  # noqa: E402
from inventcraft.core import kernel, modelparams, rescale, sketch  # noqa: E402
from inventcraft.core.document import Document  # noqa: E402
from inventcraft.ui.main_window import MainWindow  # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if extra != "" and not cond else ""))
    if not cond:
        FAILS.append(name)


def drawn(doc, z, draw):
    made = F.SketchFeature()
    made.sketch = sketch.Sketch(
        sketch.SketchPlane((0, 0, z), (0, 0, 1), (1, 0, 0)))
    draw(made.sketch)
    doc.add_feature(made)
    return made


def holed(doc=None, **fields):
    doc = doc or Document()
    made = F.ExtrudeFeature()
    made.sketch_id = drawn(doc, 0, lambda s: s.add_rectangle(
        (0, 0), (60, 40))).id
    made.distance = "20"
    doc.add_feature(made)
    hole = F.HoleFeature()
    hole.sketch_id = drawn(doc, 20, lambda s: s.add_point(30, 20)).id
    hole.through = False
    for key, value in fields.items():
        assert hasattr(hole, key), key
        setattr(hole, key, value)
    doc.add_feature(hole)
    doc.rebuild()
    return doc, hole


# what Inventor 2027 measured, by volume
for name, volume, fields in (
        ("a flat floor", 47057.52, dict(diameter="10", depth="12")),
        ("a point of 118 below the depth", 46978.87,
         dict(diameter="10", depth="12", tip="118")),
        ("a counterbore over one", 47309.92,
         dict(diameter="6", depth="12", hole_type="counterbore",
              cb_diameter="11", cb_depth="5", tip="118")),
        ("a countersink over one", 47530.62,
         dict(diameter="6", depth="12", hole_type="countersink",
              cb_diameter="12", cs_angle="90", tip="118")),
        ("a spotface, the depth from its floor", 47335.84,
         dict(diameter="6", depth="12", hole_type="spotface",
              cb_diameter="14", cb_depth="2", tip="118")),
        ("a point that breaks through", 46510.57,
         dict(diameter="10", depth="18", tip="118")),
        ("a point of 60", 47144.96,
         dict(diameter="10", depth="8", tip="60")),
        ("a spotface right through", 47183.19,
         dict(diameter="6", through=True, hole_type="spotface",
              cb_diameter="14", cb_depth="2", tip="118"))):
    doc, hole = holed(**fields)
    check("as Inventor: " + name, not hole.error
          and abs(kernel.volume(doc.shape) - volume) < 0.02,
          (hole.error, kernel.volume(doc.shape), volume))

for tip in ("0", "-5", "200"):
    doc, hole = holed(diameter="10", depth="12", tip=tip)
    check("a point of %s is refused, with a word" % tip,
          "drill point" in str(hole.error), hole.error)
for kind in F.FLAT_HOLES:
    doc, plain = holed(depth="6", hole_type=kind)
    other, hole = holed(depth="6", hole_type=kind, tip="118")
    check("a %s pocket keeps its floor flat" % kind, not hole.error and abs(
        kernel.volume(doc.shape) - kernel.volume(other.shape)) < 1e-6,
        hole.error)

# a drawing's note: a drill's point is air on the axis, and read as THRU
from inventcraft.core import views  # noqa: E402


def noted(**fields):
    doc, _hole = holed(**fields)
    found = views.hole_notes(doc.shape, (0, 0, -1), (0, 1, 0))
    return found[0][0] if found else ""


for tip in ("", "118"):
    check("a blind hole's note gives its depth, point %r" % tip,
          noted(diameter="10", depth="12", tip=tip).startswith(
              "\u00d810 DEPTH 12"), noted(diameter="10", depth="12", tip=tip))
check("one whose point breaks through is THRU", "THRU" in noted(
    diameter="10", depth="18", tip="118"))
check("under a counterbore too", "DEPTH 7" in noted(
    diameter="6", depth="12", hole_type="counterbore", cb_diameter="11",
    cb_depth="5", tip="118"))

# the file: nothing new in it for a flat one, and an older one reads flat
doc, hole = holed(diameter="10", depth="12")
check("a flat hole's file says nothing of points",
      "tip" not in hole.field_dict())
doc, hole = holed(diameter="10", depth="12", tip="118")
path = doc.save(os.path.join(tempfile.mkdtemp(), "holed.icpart"))
back = Document.load(path)
back.rebuild()
check("a point comes back from the file", back.feature(hole.id).tip == "118"
      and abs(kernel.volume(back.shape) - 46978.87) < 0.02)
check("it is a parameter of the model, an angle", any(
    row[0] == "tip" for row in modelparams.feature_fields(hole)))
check("and not a length to be scaled", "tip" not in
      rescale.length_attrs("hole") and "depth" in rescale.length_attrs("hole"))

# the window
app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
win = MainWindow()
win.resize(1200, 800)
win.show()


def settle(ms=300):
    harness.settle(ms) if hasattr(harness, "settle") else [
        app.processEvents() for _ in range(20)]


settle()
win.new_document(prompt=False)
doc, old = holed(win.document, diameter="10", depth="12")
settle()
win.edit_feature(old.id)
settle()
dlg = win._active_dialog
check("a hole from before opens as flat", dlg.point_row.value() == "flat"
      and not dlg.tip.isVisibleTo(dlg))
dlg.commit()
settle()
check("and stays so", old.tip == "")
place = drawn(doc, 20, lambda s: s.add_point(10, 10))
doc.rebuild()
win.new_feature(F.HoleFeature)
settle()
dlg = win._active_dialog
dlg.sketch.setCurrentIndex(dlg.sketch.findData(place.id))
check("right through there is no point to ask for",
      not dlg.point_row.isVisibleTo(dlg))
dlg.termination._buttons["distance"].click()
settle()
check("a new one to a depth starts with Inventor's point",
      dlg.point_row.isVisibleTo(dlg) and dlg.point_row.value() == "angle"
      and dlg.tip.isVisibleTo(dlg) and dlg.tip.text().startswith("118"),
      (dlg.point_row.value(), dlg.tip.text()))
dlg.seat_row._buttons["spotface"].click()
settle()
check("Spotface is one of the seats, with its own two sizes",
      dlg.kind.currentData() == "spotface" and dlg.cb_depth.isVisibleTo(dlg)
      and dlg.cb_diameter.isVisibleTo(dlg)
      and not dlg.cs_angle.isVisibleTo(dlg))
dlg.point_row._buttons["flat"].click()
settle()
check("flat asks for no angle", not dlg.tip.isVisibleTo(dlg))
dlg.point_row._buttons["angle"].click()
made = dlg.feature
dlg.commit()
settle()
check("and it is made", made.hole_type == "spotface" and not made.error
      and made.tip.startswith("118"), (made.hole_type, made.error, made.tip))

print("\n%s" % ("all passed" if not FAILS else "%d failed: %s" % (
    len(FAILS), ", ".join(FAILS))))
sys.stdout.flush()
os._exit(1 if FAILS else 0)
