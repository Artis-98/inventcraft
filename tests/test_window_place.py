"""A feature's window opens where all of it is seen, tells what it says in
full, and leaves nothing of its own in the status line when it is closed.

Fillet's opened 74 pixels too far right, its OK cut off by the edge of the
screen: it was placed by the width it asks for, which is less than the
width every one of them has.
"""
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ["INVENTCRAFT_NO_WORKERS"] = "1"

import harness  # noqa: E402,F401

from PySide6 import QtCore, QtWidgets  # noqa: E402

from inventcraft.core import kernel  # noqa: E402
from inventcraft.core.features import (  # noqa: E402
    ChamferFeature, ExtrudeFeature, FilletFeature, HoleFeature,
    PrimitiveFeature, ShellFeature, SketchFeature)
from inventcraft.core.sketch import STANDARD_PLANES, Sketch  # noqa: E402
from inventcraft.ui.main_window import MainWindow  # noqa: E402

FAILS = []
app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
win = MainWindow()
win.resize(1500, 900)
win.show()


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + ("  " + ascii(extra) if extra != "" and not cond else ""))
    if not cond:
        FAILS.append(name)


def pump(n=12):
    for _ in range(n):
        time.sleep(0.01)
        app.processEvents()


win.new_document(prompt=False)
pump()
doc = win.document
doc.add_feature(PrimitiveFeature(kind="box", a="60", b="40", c="12"))
win.rebuild()
pump()

kinds = {"fillet": FilletFeature, "chamfer": ChamferFeature,
         "extrude": ExtrudeFeature, "hole": HoleFeature,
         "shell": ShellFeature}
print("all of the window is in the view")
for name in ("hole", "fillet", "chamfer", "extrude", "shell"):
    if name == "extrude":
        made = SketchFeature()
        made.sketch = Sketch(STANDARD_PLANES["XY"], "Sketch")
        made.sketch.add_rectangle((70.0, 0.0), (90.0, 20.0))
        doc.add_feature(made)
        win.rebuild()
    win.new_feature(kinds[name])
    pump()
    d = win._active_dialog
    view = win.viewport
    right = view.mapToGlobal(QtCore.QPoint(view.width(), 0)).x()
    check(name, d is not None and d.frameGeometry().right() <= right,
          (d and d.frameGeometry().getRect(), right))
    if name == "hole":
        d.place_on(kernel.faces(doc.shape)[-1])
        pump()
        label = d.centres_label
        check("what it says about the holes is not cut", label.minimumHeight()
              >= label.heightForWidth(label.width()),
              (label.height(), label.heightForWidth(label.width()),
               label.text()))
    if d is not None:
        d.close()
        pump()

print("the hint about regions goes with its window")
win.new_feature(kinds["extrude"])
pump()
said = win.status_message.text()
check("it is said", "regions" in said, said)
win._active_dialog.close()
pump()
check("and gone", "regions" not in win.status_message.text(),
      win.status_message.text())

for entry in list(win.session.documents):
    entry.document.modified = False
print("FAILED: %s" % FAILS if FAILS else "ALL PASSED")
sys.stdout.flush()
os._exit(1 if FAILS else 0)
