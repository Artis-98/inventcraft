"""The mouse wheel zooms by how far it turned: a smooth wheel, which sends
one notch in many small turns, goes no further than an ordinary one, and
the speed is a setting."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import harness  # noqa: E402,F401
from PySide6 import QtCore, QtGui, QtWidgets  # noqa: E402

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


vp = Viewport()
vp.resize(900, 700)
vp.show()
loop = QtCore.QEventLoop()
QtCore.QTimer.singleShot(400, loop.quit)
loop.exec()
doc = Document()
doc.add_feature(PrimitiveFeature(kind="box", a="200", b="30", c="20"))
doc.rebuild()
vp.set_shape(doc.shape, keep_camera=False)
mine = prefs.prefs()


def turned(*deltas):
    """How much closer it is after these turns of the wheel."""
    vp.fit_all()
    vp.finish_animation()
    vp._wheel_stamp = 0.0
    before = vp.view.Scale()
    at = QtCore.QPointF(450, 350)
    for delta in deltas:
        QtWidgets.QApplication.sendEvent(vp, QtGui.QWheelEvent(
            at, QtCore.QPointF(vp.mapToGlobal(at.toPoint())),
            QtCore.QPoint(), QtCore.QPoint(0, delta), Q.NoButton,
            Q.NoModifier, Q.NoScrollPhase, False))
    return vp.view.Scale() / before


def near(a, b, off=0.04):
    return abs(a / b - 1.0) < off


notch = turned(120)
check("one notch zooms as it always did", near(notch, 1.6, 0.01), notch)
for size in (60, 15, 8, 1):
    got = turned(*[size] * (120 // size))
    check("the same notch in turns of %d goes as far" % size,
          near(got, notch), got)
check("two notches told at once count as two",
      near(turned(240), notch * notch), turned(240))
back = turned(*[15] * 16, *[-15] * 16)
check("there and back is where it began", near(back, 1.0), back)
check("a small turn the other way starts at once",
      turned(7, -30) < 1.0, turned(7, -30))

mine.zoom_speed = 50
check("half the speed, half a notch", near(turned(120), notch ** 0.5),
      turned(120))
mine.zoom_speed = 200
check("twice the speed, two notches", near(turned(120), notch ** 2),
      turned(120))
mine.zoom_speed = 100

kept = prefs.Preferences.from_dict({"zoom_speed": 40})
check("it is kept", kept.zoom_speed == 40
      and kept.to_dict()["zoom_speed"] == 40)
check("and held to what makes sense",
      [prefs.Preferences.from_dict({"zoom_speed": v}).zoom_speed
       for v in (0, 9999, "x", None)] == [10, 300, 100, 100])

from inventcraft.ui.prefs_ui import PreferencesDialog  # noqa: E402

dialog = PreferencesDialog()
dialog.zoom_speed_spin.setValue(70)
dialog.gather()
check("the settings window sets it", dialog.prefs.zoom_speed == 70)

print("%d failure(s)" % len(FAILS))
sys.stdout.flush()
os._exit(1 if FAILS else 0)
