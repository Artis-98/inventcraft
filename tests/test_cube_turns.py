"""Clicks on the ViewCube: whatever the view was, the side clicked comes up
with Top up, never lying on its side; and the turning arrows are there when
the view is square to a face, and not over the cube when it is not.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402,F401

from PySide6 import QtCore, QtGui, QtWidgets                        # noqa: E402

from inventcraft.ui.main_window import MainWindow                   # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if extra and not cond else ""))
    if not cond:
        FAILS.append(name)


def pump(ms=120):
    loop = QtCore.QEventLoop()
    QtCore.QTimer.singleShot(ms, loop.quit)
    loop.exec()


app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
win = MainWindow()
win.resize(1100, 800)
win.show()
win.new_document(prompt=False)
vp = win.viewport
pump(600)


def send(kind, x, y, button, buttons):
    at = QtCore.QPointF(x, y)
    app.sendEvent(vp, QtGui.QMouseEvent(
        kind, at, vp.mapToGlobal(at), button, buttons,
        QtCore.Qt.NoModifier))


def click(dx, dy):
    """Press and let go on the cube, this far from its middle."""
    none, left = QtCore.Qt.NoButton, QtCore.Qt.LeftButton
    x, y = vp.width() - vp.CUBE_CENTRE[0] + dx, vp.CUBE_CENTRE[1] + dy
    send(QtCore.QEvent.MouseMove, x - 2, y, none, none)
    send(QtCore.QEvent.MouseMove, x, y, none, none)
    pump(60)
    send(QtCore.QEvent.MouseButtonPress, x, y, left, left)
    send(QtCore.QEvent.MouseButtonRelease, x, y, left, none)
    pump(1300)


def level():
    """The document's Top is up the screen, neither on its side nor over."""
    right, up, _forward = vp.screen_basis()
    return abs(right[2]) < 1e-3 and up[2] > 0.01


def arrows():
    return vp._arrow_fade


for start in ("top", "bottom", "front"):
    for roll in (0, 1):
        vp.set_view(start)
        pump(80)
        if roll:
            vp.cube_step("roll_cw", animate=False)
        click(23, 23)
        name = start + (", rolled" if roll else "")
        check("a corner from %s: Top is up" % name, level(),
              vp.screen_basis())
        check("  and the view is of a corner",
              all(abs(c) > 0.5 for c in vp.screen_basis()[2]),
              vp.screen_basis()[2])
        check("  with no arrows over the cube", arrows() == 0.0, arrows())

vp.set_view("iso")
pump(80)
click(0, -22)
check("the top face from the corner view", vp.is_square()
      and vp.screen_basis()[2][2] < -0.99, vp.screen_basis())
check("  has the arrows with it", arrows() == 1.0, arrows())
click(23, 0)
check("an edge: Top is up, and the arrows gone", level() and arrows() == 0.0,
      (vp.screen_basis(), arrows()))

vp.set_view("front")
pump(80)
vp.cube_step("roll_ccw", animate=False)
click(0, 0)
check("a face lying on its side is set upright by a click", level()
      and vp.is_square(), vp.screen_basis())
vp.set_view("bottom")
pump(80)
click(0, 0)
_right, up, _forward = vp.screen_basis()
check("BOTTOM comes up as its name reads, Front above", up[1] < -0.99, up)

print()
print("all passed" if not FAILS else "FAILED: %s" % FAILS)
sys.exit(1 if FAILS else 0)
