"""Dragging features along the tree (GitHub #54): a move that would put a
feature above what it is made from is refused with the reason, a move
that would break a feature on rebuild is put back, and a harmless one
goes through."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402,F401

from PySide6 import QtWidgets                                      # noqa: E402

from inventcraft.core import kernel                                      # noqa: E402
from inventcraft.core.features import (                                  # noqa: E402
    ExtrudeFeature, FilletFeature, ProfileSelection, SketchFeature)
from inventcraft.core.sketch import STANDARD_PLANES, Sketch              # noqa: E402
from inventcraft.ui.main_window import MainWindow                        # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + ("  " + str(extra) if extra and not cond else ""))
    if not cond:
        FAILS.append(name)


app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
win = MainWindow()
win.show()
win.new_document(prompt=False)
doc = win.document
sk = SketchFeature()
sk.name = "Sketch1"
sk.sketch = Sketch(STANDARD_PLANES["XY"], "Sketch1")
sk.sketch.add_rectangle((0, 0), (40, 30))
doc.add_feature(sk)
win.rebuild()
ex = ExtrudeFeature()
ex.name = "Extrusion1"
ex.profiles = ProfileSelection()
ex.profiles.add(sk.id, kernel.sketch_regions(sk.sketch)[0]["centre"])
ex.distance = "10"
doc.add_feature(ex)
win.rebuild()
fil = FilletFeature()
fil.name = "Fillet1"
fil.all_edges = True
fil.radius = "1"
doc.add_feature(fil)
sk2 = SketchFeature()
sk2.name = "Sketch2"
sk2.sketch = Sketch(STANDARD_PLANES["XZ"], "Sketch2")
sk2.sketch.add_rectangle((0, 0), (5, 5))
doc.add_feature(sk2)
win.rebuild()
order = lambda: [f.name for f in doc.features]            # noqa: E731
check("starts in order, nothing failing",
      order() == ["Sketch1", "Extrusion1", "Fillet1", "Sketch2"]
      and not any(f.error for f in doc.features),
      (order(), [f.error for f in doc.features]))

win.reorder_feature(ex.id, 0)
check("the extrude above its own sketch: refused",
      order() == ["Sketch1", "Extrusion1", "Fillet1", "Sketch2"], order())
check("saying why", "made from Sketch1" in win.status_message.text(),
      win.status_message.text())

win.reorder_feature(sk.id, 2)
check("the sketch below what is made from it: refused",
      order() == ["Sketch1", "Extrusion1", "Fillet1", "Sketch2"], order())

win.reorder_feature(fil.id, 1)
check("the fillet above the body it rounds: put back",
      order() == ["Sketch1", "Extrusion1", "Fillet1", "Sketch2"], order())
check("and nothing failing after", not any(f.error for f in doc.features),
      [f.error for f in doc.features])
check("saying so", "Not moved" in win.status_message.text(),
      win.status_message.text())

win.reorder_feature(sk2.id, 0)
check("a sketch nothing uses goes to the top",
      order() == ["Sketch2", "Sketch1", "Extrusion1", "Fillet1"], order())

print()
print("FAILED: %s" % FAILS if FAILS else "ALL PASSED")
sys.exit(1 if FAILS else 0)
