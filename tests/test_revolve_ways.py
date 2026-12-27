"""Revolve both ways from its sketch, Symmetric and Asymmetric: the first
against what Inventor 2027 makes of the same profile."""
import math
import os
import sys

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


def turned(doc=None, **fields):
    """A 10 x 30 rectangle, 10 from the Y axis, turned about it."""
    doc = doc or Document()
    drawn = F.SketchFeature()
    drawn.sketch = sketch.Sketch(
        sketch.SketchPlane((0, 0, 0), (0, 0, 1), (1, 0, 0)))
    drawn.sketch.add_rectangle((10, 0), (20, 30))
    doc.add_feature(drawn)
    made = F.RevolveFeature()
    made.sketch_id, made.axis = drawn.id, "Y"
    for key, value in fields.items():
        assert hasattr(made, key), key
        setattr(made, key, value)
    doc.add_feature(made)
    doc.rebuild()
    return doc, made


def close(a, b, slack=0.02):
    return abs(a - b) < slack


FULL = math.pi * (20.0 ** 2 - 10.0 ** 2) * 30.0
doc, made = turned(angle="90", extent="symmetric")
box = kernel.bounding_box(doc.shape)
check("as Inventor: symmetric is half the angle each way",
      not made.error and close(kernel.volume(doc.shape), 7068.58)
      and close(box[2], -14.14) and close(box[5], 14.14)
      and close(box[0], 7.07), (made.error, box))
doc, made = turned(angle="90", angle2="30", extent="asymmetric")
box = kernel.bounding_box(doc.shape)
check("asymmetric is an angle each way",
      not made.error and close(kernel.volume(doc.shape), FULL / 3.0)
      and close(box[2], -20.0) and close(box[5], 10.0), (made.error, box))
doc, made = turned(angle="90", angle2="30", extent="asymmetric",
                   reversed=True)
box = kernel.bounding_box(doc.shape)
check("and the other way round when it is reversed",
      close(box[2], -10.0) and close(box[5], 20.0), box)
doc, made = turned(angle="300", angle2="90", extent="asymmetric")
check("more than a whole turn between them is refused",
      "360" in str(made.error), made.error)
doc, made = turned(angle="90", angle2="0", extent="asymmetric")
check("so is no angle at all on one side", "both angles" in str(made.error),
      made.error)
doc, made = turned(angle="270", angle2="90", extent="asymmetric")
check("a whole turn between them is one", not made.error
      and close(kernel.volume(doc.shape), FULL), made.error)

# the faces keep their names whichever way it goes
def names(doc):
    tags = doc.bodies[0].tags
    return sorted(r for roles in tags.tags.values() for r in roles)


one, _made = turned(angle="90")
two, _made = turned(angle="90", extent="symmetric")
check("the faces are named as they were one way", names(one) == names(two)
      and len(names(one)) >= 6, (names(one), names(two)))

check("the file says nothing new of one that goes one way",
      not {"extent", "angle2"} & set(_made.__class__().field_dict()))
doc, made = turned(angle="90", angle2="30", extent="asymmetric")
again = F.RevolveFeature()
again.load_fields(made.field_dict())
check("and keeps both angles of one that goes both",
      (again.extent, again.angle, again.angle2) == ("asymmetric", "90", "30"))
check("both are parameters of the model", [row[0] for row in
      modelparams.feature_fields(made)] == ["angle", "angle2"])
check("neither is a length, to grow when the part's units change",
      not rescale.length_attrs("revolve"), rescale.length_attrs("revolve"))
made.extent = "angle"
check("the second only where it counts", [row[0] for row in
      modelparams.feature_fields(made)] == ["angle"])

app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
win = MainWindow()
win.resize(1200, 800)
win.show()


def settle():
    for _ in range(20):
        app.processEvents()


settle()
win.new_document(prompt=False)
doc, made = turned(win.document, angle="360")
settle()
win.edit_feature(made.id)
settle()
dlg = win._active_dialog
check("a full one opens as Full, with one angle", dlg.full.isChecked()
      and not dlg.angle2.isVisibleTo(dlg))
dlg.direction._buttons["asymmetric"].click()
settle()
check("Asymmetric leaves Full and asks for a second angle",
      not dlg.full.isChecked() and dlg.angle2.isVisibleTo(dlg)
      and dlg.angle.isEnabled())
dlg.angle.set_text("90")
dlg.angle2.set_text("45")
dlg.commit()
settle()
check("and makes it", not made.error and close(kernel.volume(doc.shape),
                                               FULL * 135 / 360),
      (made.error, kernel.volume(doc.shape)))
win.edit_feature(made.id)
settle()
dlg = win._active_dialog
check("which it still is when opened again",
      dlg.direction.value() == "asymmetric" and dlg.angle2.isVisibleTo(dlg))
dlg.full.click()
settle()
check("Full goes back to one way", dlg.direction.value() == "default"
      and not dlg.angle2.isVisibleTo(dlg))
dlg.cancel()

print("\n%s" % ("all passed" if not FAILS else "%d failed: %s" % (
    len(FAILS), ", ".join(FAILS))))
sys.stdout.flush()
os._exit(1 if FAILS else 0)
