"""While the Dimension tool runs the pointer carries a small dimension, as
Inventor's does, and is the plain one again when the tool ends."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402,F401

from PySide6 import QtCore, QtWidgets                               # noqa: E402

from inventcraft.ui.main_window import MainWindow                   # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if extra and not cond else ""))
    if not cond:
        FAILS.append(name)


app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
win = MainWindow()
win.show()


def settle(ms=300):
    loop = QtCore.QEventLoop()
    QtCore.QTimer.singleShot(ms, loop.quit)
    loop.exec()


win.new_document(prompt=False)
settle(500)
win.start_sketch_on_plane("XY")
settle(500)
ed, vp = win.editor, win.viewport


def carries():
    return vp.cursor().shape() == QtCore.Qt.BitmapCursor


check("selecting, the pointer is the plain one", not carries())
ed.set_tool("dimension")
check("dimensioning, it carries the sign", carries())
check("  and still points with its tip", vp.cursor().hotSpot()
      == QtCore.QPoint(1, 1), vp.cursor().hotSpot())
vp.set_nav_mode("pan")
check("panning, it is the hand", vp.cursor().shape()
      == QtCore.Qt.OpenHandCursor)
vp.set_nav_mode(None)
check("  and the sign is back after", carries())
ed.set_tool("line")
check("another tool puts it away", not carries())
ed.set_tool("dimension")
ed.escape()
ed.escape()
check("so does Esc", ed.tool == "select" and not carries(), ed.tool)
ed.set_tool("dimension")
win.finish_sketch()
check("and finishing the sketch", not carries())

print()
print("all passed" if not FAILS else "FAILED: %s" % FAILS)
sys.exit(1 if FAILS else 0)
