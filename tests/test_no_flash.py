"""A view that turns sets off from where it is: no frame of where it is
going is drawn first.
"""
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


def pump(ms=200):
    loop = QtCore.QEventLoop()
    QtCore.QTimer.singleShot(ms, loop.quit)
    loop.exec()


app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
win = MainWindow()
win.show()
win.new_document(prompt=False)
vp = win.viewport
vp.set_view("front")
pump(600)

# where the camera looks in every frame asked for, and whether OCCT may
# draw by itself while the camera is being put where it is going
frames, by_itself = [], []
real = vp.redraw


def redraw():
    if not getattr(vp, "_frame_depth", 0):
        frames.append(vp.screen_basis()[2])
    real()


def to_the_top():
    vp.view.SetProj(0.0, 0.0, 1.0)
    was = vp.view.SetImmediateUpdate(False)
    vp.view.SetImmediateUpdate(was)
    by_itself.append(was)
    vp.view.SetUp(0.0, 1.0, 0.0)
    vp.redraw()


vp.redraw = redraw
vp.animate_to(to_the_top, duration_ms=300)
check("OCCT draws nothing while the end is worked out", by_itself == [False],
      by_itself)
check("the frames before it sets off are of where it was",
      frames and all(f[1] > 0.999 for f in frames), frames)
pump(700)
down = [-f[2] for f in frames]
check("then it turns, always onwards", len(down) > 3 and all(
    b >= a - 1e-6 for a, b in zip(down, down[1:])), down)
check("and ends where it was going", down[-1] > 0.999, down[-1])

frames.clear()
vp.animate_to(to_the_top, duration_ms=300)
check("nothing to turn: drawn once, there", len(frames) == 1
      and frames[0][2] < -0.999, frames)

print()
print("all passed" if not FAILS else "FAILED: %s" % FAILS)
sys.exit(1 if FAILS else 0)
