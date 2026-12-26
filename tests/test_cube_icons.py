"""The house, the turning arrows and the menu's arrow round the ViewCube are
filled shapes in a quiet colour with a line round them, as Inventor's are,
and light up in the scheme's accent under the pointer.
"""
import os
import sys
import tempfile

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


def pump(ms=300):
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
where = os.path.join(tempfile.mkdtemp(), "view.png")


def point(x, y):
    at = QtCore.QPointF(vp.width() - x, y)
    app.sendEvent(vp, QtGui.QMouseEvent(
        QtCore.QEvent.MouseMove, at, vp.mapToGlobal(at),
        QtCore.Qt.NoButton, QtCore.Qt.NoButton, QtCore.Qt.NoModifier))
    pump(600)


def colour(x, y):
    """What is on the screen this far from the top right."""
    vp.view.Dump(where)
    image = QtGui.QImage(where)
    k = vp._occt_ratio()
    return image.pixelColor(int(image.width() - x * k), int(y * k))


def apart(a, b):
    return max(abs(a.red() - b.red()), abs(a.green() - b.green()),
               abs(a.blue() - b.blue()))


# a spot inside each, off its middle where the house has its door
INSIDE = {"home": (0, -3)}
BUTTONS = ("home", "menu") + vp.SQUARE_ONLY

vp.set_view("front")
pump()
point(60, 124)
quiet = {}
for name in BUTTONS:
    x, y = vp.CUBE_BUTTONS[name][0]
    dx, dy = INSIDE.get(name, (0, 1 if name == "menu" else 0))
    quiet[name] = colour(x - dx, y + dy)
    ground = colour(x - dx, 3)
    check("%s is filled" % name, apart(quiet[name], ground) > 12,
          (quiet[name].name(), ground.name()))
check("all in one colour", all(apart(c, quiet["home"]) < 8
                               for c in quiet.values()),
      {n: c.name() for n, c in quiet.items()})
x, y = vp.CUBE_BUTTONS["home"][0]
check("the house has its door", apart(colour(x, y + 6), quiet["home"]) > 12)
for name in ("home", "roll_cw"):
    x, y = vp.CUBE_BUTTONS[name][0]
    point(x, y)
    dx, dy = INSIDE.get(name, (0, 0))
    check("%s lights up under the pointer" % name,
          apart(colour(x - dx, y + dy), quiet[name]) > 25)
point(500, 400)
vp.set_view("iso")
vp.fit_all()
pump(600)
check("they are nothing to fit the view to", vp.view_span() < 2000,
      vp.view_span())

print()
print("all passed" if not FAILS else "FAILED: %s" % FAILS)
sys.exit(1 if FAILS else 0)
