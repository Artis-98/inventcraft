"""A hole down to a face or a plane, against what Inventor 2027 makes of
the same block: 60 x 40 x 20, a 10 mm hole in the middle of its top."""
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


FRONT = ((0, 0, 0), (0, -1, 0), (1, 0, 0))


def extruded(doc, plane, draw, distance, **fields):
    drawn = F.SketchFeature()
    drawn.sketch = sketch.Sketch(sketch.SketchPlane(*plane))
    draw(drawn.sketch)
    doc.add_feature(drawn)
    made = F.ExtrudeFeature()
    made.sketch_id, made.distance = drawn.id, str(distance)
    for key, value in fields.items():
        setattr(made, key, value)
    doc.add_feature(made)


def block(doc=None, cut=None):
    doc = doc or Document()
    extruded(doc, ((0, 0, 0), (0, 0, 1), (1, 0, 0)),
             lambda s: s.add_rectangle((0, 0), (60, 40)), 20)
    if cut == "pocket":
        extruded(doc, ((0, 0, 5), (0, 0, 1), (1, 0, 0)),
                 lambda s: s.add_rectangle((-1, 10), (45, 30)), 6,
                 operation=F.CUT)
    elif cut == "half":
        extruded(doc, ((0, 0, 5), (0, 0, 1), (1, 0, 0)),
                 lambda s: s.add_rectangle((-1, 10), (30, 30)), 6,
                 operation=F.CUT)
    elif cut == "round":
        extruded(doc, FRONT, lambda s: s.add_circle((30, 6), 4), 200,
                 operation=F.CUT, extent="symmetric")
    doc.rebuild()
    return doc


def picked(doc, where):
    """The face whose middle passes ``where``, as a pick."""
    face = [f for f in kernel.faces(doc.shape) if where(f)][0]
    ref = RefSet()
    ref.capture_from(doc.shape, "face", [face])
    return ref


def at_height(z):
    return lambda f: abs(kernel.shape_centre(f)[2] - z) < 1e-6 \
        and kernel.bounding_box(f)[5] - kernel.bounding_box(f)[2] < 1e-3


def lean(doc, degrees, z=0.0, name="Lean"):
    """A work plane through a line along Y at the block's edge."""
    plane = F.WorkPlaneFeature()
    plane.name, plane.mode = name, "placed"
    a = math.radians(degrees)
    plane.origin = ("0", "0", str(z))
    plane.normal = (str(-math.sin(a)), "0", str(math.cos(a)))
    plane.xdir = ("0", "1", "0")
    doc.add_feature(plane)


def drilled(doc, at=(30, 20), diameter="10", tip="118", **fields):
    drawn = F.SketchFeature()
    drawn.sketch = sketch.Sketch(
        sketch.SketchPlane((0, 0, 20), (0, 0, 1), (1, 0, 0)))
    for spot in (at if isinstance(at, list) else [at]):
        drawn.sketch.add_point(*spot)
    doc.add_feature(drawn)
    made = F.HoleFeature()
    made.sketch_id, made.diameter, made.tip = drawn.id, diameter, tip
    made.through, made.up_to = False, True
    for key, value in fields.items():
        assert hasattr(made, key), key
        setattr(made, key, value)
    doc.add_feature(made)
    doc.rebuild()
    return made


def close(a, b, slack=0.05):
    return abs(a - b) < slack


def result(name, doc, made, wanted, slack=0.05):
    check(name, not made.error and close(kernel.volume(doc.shape), wanted,
                                         slack),
          (made.error, kernel.volume(doc.shape)))


for tip in ("", "118"):
    doc = block(cut="pocket")
    made = drilled(doc, tip=tip, to_ref=picked(doc, at_height(11)))
    result("as Inventor: to a pocket's roof, point %r" % tip, doc, made,
           41893.14)
doc = block(cut="pocket")
made = drilled(doc, to_ref=picked(doc, at_height(11)),
               hole_type="counterbore", cb_diameter="16", cb_depth="3")
result("with a counterbore", doc, made, 41525.58)
for tip, wanted in (("", 47057.52), ("118", 46978.87)):
    doc = block()
    lean(doc, 0, 8)
    made = drilled(doc, tip=tip, to_plane="Lean")
    result("to a plane, the drill's point below it, point %r" % tip, doc,
           made, wanted)
    doc = block()
    lean(doc, 10)
    made = drilled(doc, tip=tip, to_plane="Lean")
    result("to a sloping plane, no point, %r" % tip, doc, made, 46844.66)
doc = block()
made = drilled(doc, to_ref=picked(doc, at_height(0)))
result("to the face underneath it is right through", doc, made, 46429.20)
doc = block(cut="round")
made = drilled(doc, diameter="4", to_ref=picked(
    doc, lambda f: abs(kernel.shape_centre(f)[2] - 6) < 1e-3
    and kernel.bounding_box(f)[4] - kernel.bounding_box(f)[1] > 39
    and kernel.bounding_box(f)[3] - kernel.bounding_box(f)[0] < 9))
# Inventor weighs it 45862.79; worked out by hand it is this
taken = sum((14 - math.sqrt(16 - x * x)) * 2 * math.sqrt(4 - x * x)
            for x in (-2 + 4 * (i + 0.5) / 4000 for i in range(4000))) / 1000
result("to a round face, along its curve", doc, made,
       48000 - 16 * math.pi * 40 - taken)

for tip, wanted in (("", 43693.14), ("118", 43653.82)):
    doc = block(cut="half")
    made = drilled(doc, tip=tip, to_ref=picked(doc, at_height(11)),
                   extend_face=True)
    result("a face that covers half of it, run out, point %r" % tip, doc,
           made, wanted)
doc = block(cut="half")
made = drilled(doc, to_ref=picked(doc, at_height(11)))
check("and not run out it is refused, as Inventor refuses it",
      "Extend Face" in str(made.error), made.error)
doc = block()
lean(doc, 0, 25)
made = drilled(doc, to_plane="Lean")
check("a plane behind it is said to be", "behind" in str(made.error),
      made.error)
doc = block()
made = drilled(doc)
check("nothing picked asks for it", "pick the face" in str(made.error),
      made.error)
doc = block()
lean(doc, 10)
made = drilled(doc, at=[(15, 20), (45, 20)], to_plane="Lean")
result("each hole is as deep as the slope is where it is", doc, made,
       48000 - 25 * math.pi * (40 - 60 * math.tan(math.radians(10))))
doc = block()
lean(doc, 10)
made = drilled(doc, to_plane="Lean", hole_type="tapped", size="M8",
               thread_depth="16", process="machine")
check("a thread deeper than that hole is refused", "thread" in
      str(made.error), made.error)
made.thread_depth = "8"
doc.rebuild()
check("and one that is not is made", not made.error and len(made.marks) == 1,
      (made.error, made.marks))

again = F.HoleFeature()
again.load_fields(made.field_dict())
check("the file keeps what it goes down to",
      again.up_to and again.to_plane == "Lean" and not again.through)
check("and says nothing of it for one with a depth", not
      {"up_to", "to_plane", "to_ref", "extend_face"}
      & set(F.HoleFeature().field_dict()))
check("it has no depth among the parameters", "depth" not in [
    row[0] for row in modelparams.feature_fields(made)])

app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
win = MainWindow()
win.resize(1200, 800)
win.show()


def settle():
    for _ in range(20):
        app.processEvents()


settle()
win.new_document(prompt=False)
doc = block(win.document, "pocket")
made = drilled(doc, up_to=False, depth="6")
settle()
win.edit_feature(made.id)
settle()
dlg = win._active_dialog
check("with a depth there is nothing to pick",
      not dlg.to_end.isVisibleTo(dlg) and dlg.depth.isVisibleTo(dlg))
dlg.termination._buttons["to"].click()
settle()
check("To asks for a face in the depth's place", dlg.to_end.isVisibleTo(dlg)
      and not dlg.depth.isVisibleTo(dlg) and dlg.to_end.pick.picking
      and dlg.termination.value() == "to")
dlg.to_end._from_view([f for f in kernel.faces(win.pick_shape())
                       if at_height(11)(f)][:1])
settle()
dlg.commit()
settle()
result("and makes it", doc, made, 41893.14)
win.edit_feature(made.id)
settle()
dlg = win._active_dialog
check("which it still is when opened again",
      dlg.termination.value() == "to" and dlg.to_end.isVisibleTo(dlg))
dlg.termination._buttons["through"].click()
settle()
check("Through All puts the face away", not dlg.to_end.isVisibleTo(dlg)
      and dlg.through.isChecked())
dlg.termination._buttons["distance"].click()
settle()
check("and Distance brings the depth back", dlg.depth.isVisibleTo(dlg)
      and not dlg.to_end.isVisibleTo(dlg))
dlg.cancel()

print("\n%s" % ("all passed" if not FAILS else "%d failed: %s" % (
    len(FAILS), ", ".join(FAILS))))
sys.stdout.flush()
os._exit(1 if FAILS else 0)
