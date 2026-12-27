"""Revolve up to a face, a plane or whatever it meets next, against what
Inventor 2027 makes of the same part."""
import math
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402,F401

from PySide6 import QtWidgets  # noqa: E402

from inventcraft.core import features as F  # noqa: E402
from inventcraft.core import kernel, modelparams, sketch  # noqa: E402
from inventcraft.core.document import Document  # noqa: E402
from inventcraft.core.naming import RefSet  # noqa: E402
from inventcraft.ui.main_window import MainWindow  # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if extra != "" and not cond else ""))
    if not cond:
        FAILS.append(name)


def pushed(doc, plane, a, b, distance, **fields):
    drawn = F.SketchFeature()
    drawn.sketch = sketch.Sketch(sketch.SketchPlane(*plane))
    drawn.sketch.add_rectangle(a, b)
    doc.add_feature(drawn)
    made = F.ExtrudeFeature()
    made.sketch_id, made.distance = drawn.id, str(distance)
    for key, value in fields.items():
        setattr(made, key, value)
    doc.add_feature(made)


TOP = ((0, 0, 0), (0, 0, 1), (1, 0, 0))
SIDE = ((0, 0, 0), (1, 0, 0), (0, 1, 0))


def part(doc=None):
    """A floor 5 thick under Z 0 and a wall 5 thick along its edge."""
    doc = doc or Document()
    pushed(doc, TOP, (-5, 0), (25, 30), 5, reversed=True)
    pushed(doc, ((-5, 0, 0), (1, 0, 0), (0, 1, 0)), (0, -5), (30, 30), 5,
           reversed=True)
    return doc


def turned(doc=None, **fields):
    """A 20 x 10 rectangle standing over the floor, turned about Y."""
    doc = doc or part()
    drawn = F.SketchFeature()
    drawn.sketch = sketch.Sketch(sketch.SketchPlane(*SIDE))
    drawn.sketch.add_rectangle((5, 10), (25, 20))
    doc.add_feature(drawn)
    made = F.RevolveFeature()
    made.sketch_id, made.axis = drawn.id, "axis:Y"
    for key, value in fields.items():
        assert hasattr(made, key), key
        setattr(made, key, value)
    doc.add_feature(made)
    doc.rebuild()
    return doc, made


def floor(doc):
    """The top of the floor, picked."""
    doc.rebuild()
    face = [f for f in kernel.faces(doc.shape)
            if kernel.shape_centre(f)[2] == 0
            or abs(kernel.shape_centre(f)[2]) < 1e-6
            and abs(kernel.shape_centre(f)[0] - 10) < 1][0]
    ref = RefSet()
    ref.capture_from(doc.shape, "face", [face])
    return ref


def close(a, b, slack=0.05):
    return abs(a - b) < slack


doc = part()
doc.rebuild()
check("the part is the one measured", close(kernel.volume(doc.shape), 9750),
      kernel.volume(doc.shape))

for reverse, joined, cut in ((False, 14462.39, 8727.64),
                             (True, 10772.36, 8516.71)):
    doc, made = turned(extent="to_next", reversed=reverse)
    check("as Inventor: joined to the next face, reversed %s" % reverse,
          not made.error and close(kernel.volume(doc.shape), joined),
          (made.error, kernel.volume(doc.shape)))
    doc, made = turned(extent="to_next", reversed=reverse, operation=F.CUT)
    check("and cut through the first of the material, reversed %s" % reverse,
          not made.error and close(kernel.volume(doc.shape), cut),
          (made.error, kernel.volume(doc.shape)))

for reverse, wanted in ((False, 14462.39), (True, 13229.09)):
    doc = part()
    doc, made = turned(doc, extent="to", to_ref=floor(doc), extend_face=True,
                       reversed=reverse)
    check("as Inventor: to the floor's face run out, reversed %s" % reverse,
          not made.error and close(kernel.volume(doc.shape), wanted),
          (made.error, kernel.volume(doc.shape)))
doc = part()
doc, made = turned(doc, extent="to", to_ref=floor(doc))
check("the floor as it is stops it where it is there",
      not made.error and close(kernel.volume(doc.shape), 14462.39),
      made.error)
doc = part()
doc, made = turned(doc, extent="to", to_ref=floor(doc), reversed=True)
box = kernel.bounding_box(doc.shape)
check("the other way it is met only after going round underneath",
      not made.error and close(box[2], -20.0), (made.error, box))
doc = part()
doc.rebuild()
high = [f for f in kernel.faces(doc.shape)
        if abs(kernel.shape_centre(f)[2] - 30) < 1e-6]
ref = RefSet()
ref.capture_from(doc.shape, "face", high[:1])
doc, made = turned(doc, extent="to", to_ref=ref)
check("a face it never meets as it is says to run it out",
      "Extend Face" in str(made.error), made.error)


def alone(angle, **fields):
    """A 10 x 30 rectangle turned about Y to a plane leaned through it."""
    doc = Document()
    plane = F.WorkPlaneFeature()
    plane.name, plane.mode = "Lean", "placed"
    a = math.radians(angle)
    plane.origin = ("0", "0", "0")
    plane.normal = (str(math.sin(a)), "0", str(math.cos(a)))
    plane.xdir = ("0", "1", "0")
    doc.add_feature(plane)
    drawn = F.SketchFeature()
    drawn.sketch = sketch.Sketch(sketch.SketchPlane(*TOP))
    drawn.sketch.add_rectangle((10, 0), (20, 30))
    doc.add_feature(drawn)
    made = F.RevolveFeature()
    made.sketch_id, made.axis = drawn.id, "Y"
    made.extent, made.to_plane = "to", "Lean"
    for key, value in fields.items():
        setattr(made, key, value)
    doc.add_feature(made)
    doc.rebuild()
    return doc, made


FULL = math.pi * (20.0 ** 2 - 10.0 ** 2) * 30.0
for angle, reverse, degrees in ((70, False, 70), (70, True, 110),
                                (-40, False, 140), (-40, True, 40)):
    doc, made = alone(angle, reversed=reverse)
    check("as Inventor: to a plane at %d, reversed %s, is %d degrees"
          % (angle, reverse, degrees),
          not made.error and doc.shape is not None
          and close(kernel.volume(doc.shape), FULL * degrees / 360),
          (made.error, doc.shape and kernel.volume(doc.shape) * 360 / FULL))
doc, made = alone(70, to_plane="Gone")
check("a plane that is gone is said to be", "Gone" in str(made.error),
      made.error)
doc, made = alone(70, to_plane="")
check("nothing picked asks for it", "pick the face" in str(made.error),
      made.error)
doc, made = alone(70, extent="to_next")
check("To Next with no part to stop at says so", "solid" in str(made.error),
      made.error)

doc, made = alone(70, extend_face=True)
again = F.RevolveFeature()
again.load_fields(made.field_dict())
check("the file keeps what it runs to",
      (again.extent, again.to_plane, again.extend_face)
      == ("to", "Lean", True))
check("and says nothing of it for one that has an angle", not
      {"to_plane", "to_ref", "extend_face"}
      & set(F.RevolveFeature().field_dict()))
check("nor in the line that sums it up", "to a face" in made.summary()
      and "deg" not in made.summary(), made.summary())
check("it has no angle among the parameters",
      modelparams.feature_fields(made) == [])

app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
win = MainWindow()
win.resize(1200, 800)
win.show()


def settle():
    for _ in range(20):
        app.processEvents()


settle()
win.new_document(prompt=False)
doc, made = turned(part(win.document), angle="30")
settle()
win.edit_feature(made.id)
settle()
dlg = win._active_dialog
check("with an angle there is nothing to pick",
      not dlg.to_end.isVisibleTo(dlg) and dlg.angle.isVisibleTo(dlg))
dlg.end_buttons["to_next"].click()
settle()
check("To Next greys the angle and both ways", not dlg.angle.isEnabled()
      and not dlg.direction._buttons["symmetric"].isEnabled())
dlg.end_buttons["to"].click()
settle()
check("To asks for a face in the angle's place", dlg.to_end.isVisibleTo(dlg)
      and not dlg.angle.isVisibleTo(dlg) and dlg.to_end.pick.picking
      and not dlg.end_buttons["to_next"].isChecked())
base = win.pick_shape()
dlg.to_end._from_view([f for f in kernel.faces(base)
                       if abs(kernel.shape_centre(f)[2]) < 1e-6
                       and kernel.shape_centre(f)[0] > 0][:1])
settle()
dlg.commit()
settle()
check("and makes it", not made.error and made.extent == "to"
      and close(kernel.volume(doc.shape), 14462.39),
      (made.error, made.extent, kernel.volume(doc.shape)))
win.edit_feature(made.id)
settle()
dlg = win._active_dialog
check("which it still is when opened again",
      dlg.end_buttons["to"].isChecked() and dlg.to_end.isVisibleTo(dlg))
dlg.end_buttons["to"].click()
settle()
check("pressed again it is an angle", dlg.angle.isVisibleTo(dlg)
      and dlg.angle.isEnabled() and not dlg.to_end.isVisibleTo(dlg))
dlg.cancel()


# two regions, one far from the axis: what cuts the one is no measure for
# the other
def regions(*boxes):
    doc = Document()
    drawn = F.SketchFeature()
    drawn.sketch = sketch.Sketch(sketch.SketchPlane(*SIDE))
    for a, b in boxes:
        drawn.sketch.add_rectangle(a, b)
    doc.add_feature(drawn)
    made = F.RevolveFeature()
    made.sketch_id, made.axis = drawn.id, "axis:Y"
    made.extent, made.to_plane = "to", "XY"
    doc.add_feature(made)
    doc.rebuild()
    return made.error, kernel.volume(doc.shape) if doc.shape else 0.0


NEAR, FAR = ((0, 5), (3, 8)), ((0, 900), (3, 910))
both = regions(NEAR)[1] + regions(FAR)[1]
for boxes in ((NEAR, FAR), (FAR, NEAR)):
    error, volume = regions(*boxes)
    check("two regions far apart both reach the plane, whichever is first",
          not error and close(volume, both), (error, volume, both))

print("\n%s" % ("all passed" if not FAILS else "%d failed: %s" % (
    len(FAILS), ", ".join(FAILS))))
sys.stdout.flush()
os._exit(1 if FAILS else 0)
