"""A work plane deleted while a plane tool's picker is up goes from the view
too (GitHub #76, Zoidiano0's report).

The picker kept the sheet of a plane that was no longer in the part: gone
from the tree, still on screen, and still offering a sketch on a right
click until the file was opened again.
"""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402,F401

from PySide6 import QtCore, QtWidgets  # noqa: E402

from inventcraft.core.document import Document  # noqa: E402
from inventcraft.core.features import (  # noqa: E402
    PrimitiveFeature, WorkPlaneFeature)

FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if extra and not cond else ""))
    if not cond:
        FAILS.append(name)


doc = Document()
box = PrimitiveFeature()
box.kind, box.a, box.b, box.c = "box", "100", "60", "10"
doc.add_feature(box)
plane = WorkPlaneFeature(name="Work Plane1")
plane.mode, plane.base, plane.offset = "offset", "XY", "25"
doc.add_feature(plane)
other = WorkPlaneFeature(name="Work Plane2")
other.mode, other.base, other.offset = "offset", "XZ", "15"
doc.add_feature(other)
doc.rebuild()
path = os.path.join(tempfile.mkdtemp(prefix="ic_wp_del_"), "planes.icpart")
doc.save(path)

from inventcraft.ui.main_window import MainWindow  # noqa: E402

app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)


def settle(ms=300):
    end = QtCore.QTime.currentTime().addMSecs(ms)
    while QtCore.QTime.currentTime() < end:
        app.processEvents()


win = MainWindow()
win.resize(1400, 900)
win.show()
win.open_path(path)
settle(800)
d = win.document
vp = win.viewport
QtWidgets.QMessageBox.exec = lambda self: QtWidgets.QMessageBox.Yes

win.start_work_plane()
settle(300)
check("the plane tool offers both work planes",
      {"Work Plane1", "Work Plane2"} <= set(vp._plane_picker),
      list(vp._plane_picker))
win.delete_feature(d.features[1].id)
settle(600)
check("the deleted plane is gone from the part",
      "Work Plane1" not in d.planes, list(d.planes))
check("and from the picker on screen",
      "Work Plane1" not in vp._plane_picker, list(vp._plane_picker))
check("the other plane is still offered",
      "Work Plane2" in vp._plane_picker, list(vp._plane_picker))
check("the plane tool is still running",
      getattr(win, "_plane_tool_active", False))

win.close_dialogs()
print("FAILURES: %d" % len(FAILS))
sys.exit(1 if FAILS else 0)
