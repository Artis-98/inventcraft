"""The rib drawn from the side, Inventor's Parallel to Sketch Plane: against
what Inventor 2027 makes between the same floor and wall."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402,F401

from PySide6 import QtWidgets  # noqa: E402

from inventcraft.core import features as F  # noqa: E402
from inventcraft.core import kernel, sketch  # noqa: E402
from inventcraft.core.document import Document  # noqa: E402
from inventcraft.core.printjoints import RibFeature  # noqa: E402
from inventcraft.ui.dialogs import RibDialog  # noqa: E402
from inventcraft.ui.main_window import MainWindow  # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if extra != "" and not cond else ""))
    if not cond:
        FAILS.append(name)


def drawn(doc, plane, draw):
    made = F.SketchFeature()
    made.sketch = sketch.Sketch(plane)
    draw(made.sketch)
    doc.add_feature(made)
    return made


def corner(doc, line, y=20):
    """A 60 x 40 floor 5 thick, a wall 40 high along one end of it, and
    the rib's line drawn from the side: its sketch."""
    flat = sketch.SketchPlane((0, 0, 0), (0, 0, 1), (1, 0, 0))
    for size, high in ((60, "5"), (5, "40")):
        made = F.ExtrudeFeature()
        made.sketch_id = drawn(doc, flat, lambda s: s.add_rectangle(
            (0, 0), (size, 40))).id
        made.distance = high
        doc.add_feature(made)
    return drawn(doc, sketch.SketchPlane((0, y, 0), (0, -1, 0), (1, 0, 0)),
                 lambda s: [s.add_line(a, b) for a, b in zip(line, line[1:])])


def ribbed(*line, **fields):
    doc = Document()
    made = RibFeature(sketch_id=corner(doc, line).id, way="parallel",
                      thickness="4")
    for key, value in fields.items():
        assert hasattr(made, key), key
        setattr(made, key, value)
    doc.add_feature(made)
    doc.rebuild()
    return doc, made


for name, line, fields, want in (
        ("wall to floor", ((5, 30), (40, 5)), {}, 20750.00),
        ("a short line run on to both", ((12, 25), (33, 10)), {}, 20750.00),
        ("a bent one", ((5, 30), (20, 30), (40, 5)), {}, 21500.00),
        ("only so high", ((5, 30), (40, 5)), {"height": "3"}, 19478.08)):
    doc, made = ribbed(*line, **fields)
    check("as Inventor: " + name, not made.error
          and abs(kernel.volume(doc.shape) - want) < 0.02
          and len(doc.bodies) == 1, (made.error, kernel.volume(doc.shape)))
    check("half its thickness each side of the sketch: " + name,
          kernel.is_valid(doc.shape) and abs(kernel.common_volume(
              doc.shape, kernel.box(100, 100, 100, (5.01, 22.001, 5.01))))
          < 1e-6)
doc, made = ribbed((12, 25), (33, 10), extend=False)
check("kept to its line when it is not run on", not made.error
      and 19000 < kernel.volume(doc.shape) < 20750, made.error)
doc, made = ribbed((5, 30), (40, 5), flip=True)
check("the open side is refused, saying what to do",
      "other side" in str(made.error), made.error)
doc, made = ribbed((5, 30), (40, 5), (40, 30), (5, 30))
check("so is a closed line", bool(made.error), made.error)

doc, made = ribbed((5, 30), (40, 5))
again = RibFeature()
again.load_fields(made.field_dict())
check("the file keeps which it is", again.way == "parallel")
check("and says nothing of the one there always was",
      "way" not in RibFeature().field_dict())

app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
win = MainWindow()
win.resize(1200, 800)
win.show()


def settle():
    for _ in range(20):
        app.processEvents()


settle()
win.new_document(prompt=False)
doc = win.document
place = corner(doc, ((5, 30), (40, 5)))
doc.rebuild()
settle()
win.new_print_feature(RibFeature)
settle()
dlg = win._active_dialog
check("the window opens on the first kind", isinstance(dlg, RibDialog)
      and dlg.feature.way == "normal")
combo = dlg.widgets["way"][0]
combo.setCurrentIndex(combo.findData("parallel"))
dlg.widgets["thickness"][0].set_text("4")
made = dlg.feature
dlg.commit()
settle()
check("and makes the other", made.way == "parallel" and not made.error
      and abs(kernel.volume(doc.shape) - 20750) < 0.02,
      (made.way, made.sketch_id == place.id, made.error))

print("\n%s" % ("all passed" if not FAILS else "%d failed: %s" % (
    len(FAILS), ", ".join(FAILS))))
sys.stdout.flush()
os._exit(1 if FAILS else 0)
