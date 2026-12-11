"""Deleting a feature offers its sketch too (GitHub #51): ticked, the
sketch goes with it; unticked, it stays; a sketch another feature still
uses is not offered."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402,F401

from PySide6 import QtCore, QtWidgets                              # noqa: E402

from inventcraft.core.features import (                                  # noqa: E402
    ExtrudeFeature, ProfileSelection, SketchFeature)
from inventcraft.core import kernel                                      # noqa: E402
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
offered = []
answer = {"tick": True}


def fake_exec(self):
    box = self.checkBox()
    offered.append(box.text() if box is not None else None)
    if box is not None:
        box.setChecked(answer["tick"])
    return QtWidgets.QMessageBox.Yes


QtWidgets.QMessageBox.exec = fake_exec


def part(two_extrudes=False):
    win.new_document(prompt=False)
    doc = win.document
    sk = SketchFeature()
    sk.name = "Sketch1"
    sk.sketch = Sketch(STANDARD_PLANES["XY"], "Sketch1")
    sk.sketch.add_rectangle((0, 0), (40, 30))
    doc.add_feature(sk)
    win.rebuild()
    centre = kernel.sketch_regions(sk.sketch)[0]["centre"]
    made = []
    for n in range(2 if two_extrudes else 1):
        ex = ExtrudeFeature()
        ex.name = "Extrusion%d" % (n + 1)
        ex.profiles = ProfileSelection()
        ex.profiles.add(sk.id, centre)
        ex.distance = "10"
        doc.add_feature(ex)
        made.append(ex)
    win.rebuild()
    return sk, made


sk, (ex,) = part()
win.delete_feature(ex.id)
check("the sketch is offered", offered and offered[-1]
      and "Sketch1" in offered[-1], offered)
check("ticked, both go", win.document.feature(ex.id) is None
      and win.document.feature(sk.id) is None,
      [f.name for f in win.document.features])

sk, (ex,) = part()
answer["tick"] = False
win.delete_feature(ex.id)
check("unticked, the sketch stays", win.document.feature(ex.id) is None
      and win.document.feature(sk.id) is not None,
      [f.name for f in win.document.features])

answer["tick"] = True
sk, (ex1, ex2) = part(two_extrudes=True)
win.delete_feature(ex1.id)
check("used by another feature: not offered", offered[-1] is None,
      offered[-1])
check("and kept", win.document.feature(sk.id) is not None)

print()
print("FAILED: %s" % FAILS if FAILS else "ALL PASSED")
sys.exit(1 if FAILS else 0)
