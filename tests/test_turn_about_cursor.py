"""Orbit about the point under the cursor: off until asked for, the point
stays where it is on the screen, and its mark goes when the drag ends.
And the SolidWorks mouse buttons."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import harness  # noqa: E402,F401
from PySide6 import QtCore, QtTest, QtWidgets  # noqa: E402

app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
from inventcraft.core import prefs  # noqa: E402
from inventcraft.core.document import Document  # noqa: E402
from inventcraft.core.features import PrimitiveFeature  # noqa: E402
from inventcraft.ui.viewport import Viewport  # noqa: E402

FAILS = []
Q = QtCore.Qt


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if extra and not cond else ""))
    if not cond:
        FAILS.append(name)


def pump(ms=60):
    loop = QtCore.QEventLoop()
    QtCore.QTimer.singleShot(ms, loop.quit)
    loop.exec()


vp = Viewport()
vp.resize(900, 700)
vp.show()
pump(400)
doc = Document()
doc.add_feature(PrimitiveFeature(kind="box", a="200", b="30", c="20"))
doc.rebuild()
vp.set_shape(doc.shape, keep_camera=False)
vp.set_view("iso")
vp.fit_all()
vp.finish_animation()
pump(300)
mine = prefs.prefs()


def on_screen(p):
    x, y = vp.view.Convert(*p)
    return x, y


def drag(at, by, until=None):
    """Turn with the right button; what ``until`` says before it is let go."""
    QtTest.QTest.mousePress(vp, Q.RightButton, Q.NoModifier, at)
    steps = 8
    for i in range(1, steps + 1):
        QtTest.QTest.mouseMove(vp, at + QtCore.QPoint(
            by.x() * i // steps, by.y() * i // steps))
        pump(15)
    said = until() if until else None
    QtTest.QTest.mouseRelease(vp, Q.RightButton, Q.NoModifier, at + by)
    pump()
    return said


# a place on the box well off its middle
corner = (190.0, 5.0, 20.0)
box = doc.shape
from inventcraft.core import kernel  # noqa: E402
x0, y0, z0, x1, y1, z1 = kernel.bounding_box(box)
corner = (x1 - 10.0, (y0 + y1) / 2.0, z1)
ratio = vp.devicePixelRatioF()
at = QtCore.QPoint(*[int(round(c / ratio)) for c in on_screen(corner)])

print("as it comes")
check("about the middle of the model", mine.orbit_about == prefs.ABOUT_MODEL)
seen = drag(at, QtCore.QPoint(90, 50), lambda: (vp._pivot, vp._pivot_mark))
check("no point is held and no mark shown", seen == (None, None), seen)

for orbit in prefs.ORBITS:
    for mode in ("part", "none"):
        print("about the cursor:", orbit, mode)
        mine.orbit, mine.orbit_about = orbit, prefs.ABOUT_CURSOR
        vp.set_selection_mode(mode)
        vp.set_view("iso")
        vp.fit_all()
        vp.finish_animation()
        pump(100)
        at = QtCore.QPoint(*[int(round(c / ratio))
                             for c in on_screen(corner)])
        eye = vp.camera_state()[0]
        was = []

        def during():
            p = vp._pivot
            return p, p and on_screen(p), vp._pivot_mark is not None

        p, now, mark = drag(at, QtCore.QPoint(90, 50), during)
        check("the point under it is found", p is not None and max(
            abs(p[i] - corner[i]) for i in range(3)) < 2.0, p)
        check("it stays under the cursor's first place", now and max(
            abs(now[0] / ratio - at.x()), abs(now[1] / ratio - at.y()))
            < 3.0, (now, at))
        check("the view has turned", max(abs(a - b) for a, b in zip(
            eye, vp.camera_state()[0])) > 5.0)
        check("marked while it turns, and not after",
              mark and vp._pivot_mark is None and vp._pivot is None)

print("off the model")
p, _now, mark = drag(QtCore.QPoint(20, 660), QtCore.QPoint(60, -40), during)
check("its middle, and no mark", p is None and not mark)

print("buttons like SolidWorks")
name, mine.mouse_orbit, mine.mouse_pan = next(
    s for s in prefs.MOUSE_SCHEMES if s[0] == "SolidWorks")
nav = Viewport.navigation_for
check("the wheel button orbits",
      nav(Q.MiddleButton, Q.NoModifier) == "orbit")
check("with Ctrl it pans", nav(Q.MiddleButton, Q.ControlModifier) == "pan")
again = prefs.Preferences.from_dict(mine.to_dict())
check("kept with the preferences", (again.mouse_pan, again.orbit_about) == (
    prefs.MOUSE_CTRL_MIDDLE, prefs.ABOUT_CURSOR))
fresh = prefs.Preferences()
check("Inventor's own ways still work as it comes", nav is not None and (
    fresh.orbit_about, fresh.orbit) == (prefs.ABOUT_MODEL, prefs.ORBIT_FREE))

print()
print("all passed" if not FAILS else "%d FAILED: %s" % (len(FAILS), FAILS))
sys.stdout.flush()
os._exit(1 if FAILS else 0)
