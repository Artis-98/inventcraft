"""The free orbit: a drag, let go, and the same drag back is where it began.

A slanting drag used to be a turn across and then one up.  Going back ran
the two in the same order instead of the other way round, so the view came
back leaning: 31 degrees after a drag of 200 pixels each way, 47 after 250.
"""
import math
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                ".."))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import harness  # noqa: E402,F401

import numpy as np                                                  # noqa: E402
from PySide6 import QtCore, QtGui, QtWidgets                        # noqa: E402

from inventcraft.core import prefs                                  # noqa: E402
from inventcraft.ui.main_window import MainWindow                   # noqa: E402

failures = []


def check(name, ok, got=None):
    print("  %s  %s%s" % ("ok  " if ok else "FAIL", name,
                          "" if ok or got is None else "  (%s)" % (got,)))
    if not ok:
        failures.append(name)


app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
win = MainWindow()
win.resize(1200, 800)
win.show()


def pump(n=10):
    for _ in range(n):
        app.processEvents()


pump()
win.new_assembly(prompt=False)
pump(40)
view = win.viewport
prefs.prefs().orbit = prefs.ORBIT_FREE
prefs.prefs().mouse_orbit = prefs.MOUSE_MIDDLE
prefs.prefs().mouse_pan = prefs.MOUSE_RIGHT
MID = (view.width() // 2, view.height() // 2)


def home():
    view.view.SetProj(1.0, -1.0, 1.0)
    view.view.SetUp(0.0, 0.0, 1.0)


def frame():
    """The screen's right, up and depth, in the model's space."""
    eye, centre, up = (np.array(v, float) for v in view.camera_state()[:3])
    ahead = (centre - eye) / np.linalg.norm(centre - eye)
    up = up - ahead * (up @ ahead)
    up /= np.linalg.norm(up)
    return np.array([np.cross(ahead, up), up, ahead])


def apart(a, b):
    """How many degrees one view is turned from the other."""
    cos = (np.trace(a @ b.T) - 1.0) / 2.0
    return math.degrees(math.acos(max(-1.0, min(1.0, cos))))


def mouse(kind, x, y, button, buttons):
    at = QtCore.QPointF(x, y)
    handler = {QtCore.QEvent.MouseButtonPress: view.mousePressEvent,
               QtCore.QEvent.MouseMove: view.mouseMoveEvent,
               QtCore.QEvent.MouseButtonRelease: view.mouseReleaseEvent}
    handler[kind](QtGui.QMouseEvent(
        kind, at, QtCore.QPointF(view.mapToGlobal(at.toPoint())), button,
        buttons, QtCore.Qt.NoModifier))


def drag(*points):
    """One drag with the wheel button, in small steps, through these."""
    wheel, none = QtCore.Qt.MiddleButton, QtCore.Qt.NoButton
    x, y = MID[0] + points[0][0], MID[1] + points[0][1]
    mouse(QtCore.QEvent.MouseButtonPress, x, y, wheel, wheel)
    for one, two in zip(points, points[1:]):
        for i in range(1, 21):
            x = MID[0] + one[0] + (two[0] - one[0]) * i / 20.0
            y = MID[1] + one[1] + (two[1] - one[1]) * i / 20.0
            mouse(QtCore.QEvent.MouseMove, x, y, none, wheel)
    mouse(QtCore.QEvent.MouseButtonRelease, x, y, wheel, none)
    pump(2)


print("there and back, let go in between")
for way in ((200, 0), (0, 200), (100, 100), (200, 200), (-200, 120),
            (60, -220)):
    home()
    began = frame()
    drag((0, 0), way)
    turned = apart(began, frame())
    drag(way, (0, 0))
    check("%d across, %d down" % way, turned > 15.0
          and apart(began, frame()) < 0.05, (turned, apart(began, frame())))

print("in one drag")
home()
began = frame()
drag((0, 0), (150, 0), (150, 150), (0, 150), (0, 0))
check("round a square is where it began", apart(began, frame()) < 0.05,
      apart(began, frame()))

print("the way and the pace it always had")
for way, axis in (((200, 0), 1), ((0, 200), 0)):
    home()
    began = frame()
    drag((0, 0), way)
    now = frame()
    wide = view.width() if way[0] else view.height()
    check("%s: half a turn for the whole window" % (
        "across" if way[0] else "down"),
        abs(apart(began, now) - 180.0 * 200 / wide) < 0.5,
        (apart(began, now), 180.0 * 200 / wide))
    check("  about the line on the screen square to it",
          np.dot(began[axis], now[axis]) > 0.9999)
    # what was in front goes the way the mouse went
    front = -began[2]
    went = now @ front
    check("  and the model follows the mouse",
          (went[0] if way[0] else -went[1]) > 0.1, went)

print("the middle and the zoom")
home()
scale = view.camera_state()[3]
pivot = np.array(view._gravity_point())


def on_screen():
    eye, centre = (np.array(v, float) for v in view.camera_state()[:2])
    return (frame() @ (pivot - centre))[:2]


was = on_screen()
drag((0, 0), (170, -90))
check("what it turns about stays where it was on the screen",
      np.linalg.norm(on_screen() - was) < 1e-6 * max(1.0, scale),
      (was, on_screen()))
check("and nothing zooms", abs(view.camera_state()[3] - scale) < 1e-9)

print("about the point under the cursor, for who asks for it")
home()
began, was = frame(), on_screen()
view._point_to_turn_about = lambda _pos: tuple(pivot)
drag((0, 0), (200, 200))
turned = apart(began, frame())
check("the point stays where it was on the screen",
      np.linalg.norm(on_screen() - was) < 1e-6 * max(1.0, scale),
      (was, on_screen()))
drag((200, 200), (0, 0))
check("and the same drag back is where it began",
      turned > 15.0 and apart(began, frame()) < 0.05,
      (turned, apart(began, frame())))
del view._point_to_turn_about

print("%d FAILED: %s" % (len(failures), failures) if failures
      else "all passed")
sys.stdout.flush()
os._exit(1 if failures else 0)
