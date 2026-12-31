"""Quick Setup, the first start's window: every choice is felt in its own
3D view at once, Done keeps them, Skip puts everything back; and Inventor's
held keys, F2 pan, F3 zoom and F4 orbit, in any 3D view."""
import json
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import harness  # noqa: E402,F401

os.environ["INVENTCRAFT_CONFIG_DIR"] = tempfile.mkdtemp(prefix="ic_setup_")
from PySide6 import QtCore, QtGui, QtWidgets  # noqa: E402

from inventcraft.core import prefs  # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if extra and not cond else ""))
    if not cond:
        FAILS.append(name)


check("no preferences: a first start", not prefs.kept())
app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
from inventcraft.ui import theme  # noqa: E402
theme.set_theme(prefs.prefs().theme)
from inventcraft.ui.main_window import MainWindow  # noqa: E402
from inventcraft.ui.quicksetup import QuickSetup  # noqa: E402
app.setStyle("Fusion")
app.setStyleSheet(theme.stylesheet())
QEvent, Qt = QtCore.QEvent, QtCore.Qt


def pump(ms=120):
    loop = QtCore.QEventLoop()
    QtCore.QTimer.singleShot(ms, loop.quit)
    loop.exec()


def mouse(view, kind, x, y, button, held):
    spot = QtCore.QPointF(x, y)
    app.sendEvent(view, QtGui.QMouseEvent(
        kind, spot, QtCore.QPointF(view.mapToGlobal(spot.toPoint())),
        button, held, Qt.NoModifier))


def drag(view, button):
    x, y = view.width() // 2, view.height() // 2 + 40
    mouse(view, QEvent.MouseButtonPress, x, y, button, button)
    for i in range(1, 6):
        mouse(view, QEvent.MouseMove, x + 12 * i, y + 5 * i, Qt.NoButton,
              button)
    mouse(view, QEvent.MouseButtonRelease, x + 60, y + 25, button,
          Qt.NoButton)
    pump(30)


def looks(view):
    """The way the camera looks, and where it looks at."""
    c = view.view.Camera()
    d, p = c.Direction(), c.Center()
    return ([round(v, 4) for v in (d.X(), d.Y(), d.Z())],
            [round(v, 3) for v in (p.X(), p.Y(), p.Z())])


def key(view, kind, k):
    app.sendEvent(view, QtGui.QKeyEvent(kind, k, Qt.NoModifier))


win = MainWindow()
win.resize(1300, 850)
win.show()
pump()

dlg = QuickSetup(win)
win.practice_view = dlg.view
dlg.show()
pump(500)
v, o = dlg.view, dlg.options
check("a part to try it on", v.has_model)
check("nothing asks for a restart yet", not dlg.needs_restart()
      and dlg.done_button.text() == "Done")
check("the buttons it comes with go by their name",
      o.scheme_combo.currentText() == "InventCraft",
      o.scheme_combo.currentText())
if len(sys.argv) > 1:
    v.finish_animation()
    drag(v, Qt.RightButton)
    pump(200)
    img = dlg.grab().toImage()
    shot = sys.argv[1] + ".view.png"
    v.grab_image(shot)
    p = QtGui.QPainter(img)
    p.drawImage(QtCore.QRect(v.mapTo(dlg, QtCore.QPoint(0, 0)), v.size()),
                QtGui.QImage(shot))
    p.end()
    img.save(sys.argv[1])

for button, name in ((Qt.RightButton, "the right button"),
                     (Qt.MiddleButton, "the wheel button")):
    before = looks(v)
    drag(v, button)
    after = looks(v)
    turned = after[0] != before[0]
    check("%s %s" % (name, "turns it" if button == Qt.RightButton
                     else "slides it"),
          turned == (button == Qt.RightButton) and after != before,
          (before, after))
o.mouse_orbit_combo.setCurrentIndex(
    o.mouse_orbit_combo.findData(prefs.MOUSE_MIDDLE))
before = looks(v)[0]
drag(v, Qt.MiddleButton)
check("another choice works at once", looks(v)[0] != before)
check("and one button is not both",
      o.mouse_pan_combo.currentData() != prefs.MOUSE_MIDDLE)
spot = QtCore.QPointF(v.width() / 2, v.height() / 2)
app.sendEvent(v, QtGui.QWheelEvent(
    spot, QtCore.QPointF(v.mapToGlobal(spot.toPoint())), QtCore.QPoint(),
    QtCore.QPoint(0, 120), Qt.NoButton, Qt.NoModifier, Qt.NoScrollPhase,
    False))
check("what was tried is ticked", {"orbit", "pan", "zoom"} == dlg._done
      and "\u2713" in dlg.steps["zoom"].text(), dlg._done)
before = looks(v)[0]
win._spacemouse_moved(0, 0, 0, 0.5, 0, 0.5)
check("a CAD mouse turns this one, not the window behind",
      looks(v)[0] != before and "puck" in dlg._done)
o.theme_combo.setCurrentIndex(o.theme_combo.findData(prefs.THEME_COPPER))
check("a look that waits for a restart says so", dlg.needs_restart()
      and "Restart" in dlg.done_button.text())
dlg.reject()
now = prefs.prefs()
check("Skip puts everything back", (now.mouse_orbit, now.mouse_pan, now.theme)
      == (prefs.MOUSE_RIGHT, prefs.MOUSE_MIDDLE, prefs.DEFAULT_THEME))
check("and is not asked again", prefs.kept())
check("the CAD mouse is the window's again", win.practice_view is None)

dlg = QuickSetup(win)
dlg.show()
pump(300)
o = dlg.options
o.orbit_combo.setCurrentIndex(o.orbit_combo.findData(prefs.ORBIT_TURNTABLE))
o.units_combo.setCurrentIndex(o.units_combo.findData("in"))
dlg.accept()
with open(prefs._writable_path(), encoding="utf-8") as f:
    kept = json.load(f)
check("Done keeps them", kept["orbit"] == prefs.ORBIT_TURNTABLE
      and kept["units"] == "in" and not dlg.restart, kept.get("orbit"))
prefs.prefs().orbit = prefs.ORBIT_FREE

print("held keys")
win.new_document(prompt=False)
from inventcraft.core.features import PrimitiveFeature  # noqa: E402
win.document.add_feature(PrimitiveFeature(kind="box", a="60", b="30", c="15"))
win.rebuild()
pump(300)
v = win.viewport
v.finish_animation()
for k, name, turns in ((Qt.Key_F4, "F4 orbits", True),
                       (Qt.Key_F2, "F2 pans", False)):
    before = looks(v)
    key(v, QEvent.KeyPress, k)
    drag(v, Qt.LeftButton)
    after = looks(v)
    key(v, QEvent.KeyRelease, k)
    check(name + " while held", after != before
          and (after[0] != before[0]) == turns, (before, after))
    check("  and no longer", v.nav_mode is None)
v.set_nav_mode("pan")
key(v, QEvent.KeyPress, Qt.Key_F2)
key(v, QEvent.KeyRelease, Qt.Key_F2)
check("a tool from the bar is not left stuck", v.nav_mode is None)

print("its words in every language")
from inventcraft.ui import i18n                                 # noqa: E402
said = ("Buttons like", "Orbit with", "Pan with", "Pan with the left button",
        "Left button", "Right button", "Wheel button",
        "Wheel button with Shift", "Wheel button with Ctrl",
        "Slate Blue, following the system")
for code in i18n.languages():
    if code != "en":
        i18n.load(code)
        left = [t for t in said if i18n.tr(t) == t]
        check(code, not left, left)
level = win.start_page.level
check("the start page's tools can be put in another language",
      all(level.itemData(i) for i in range(level.count())))
i18n.load("en")

print()
print("all passed" if not FAILS else "%d FAILED: %s" % (len(FAILS), FAILS))
sys.stdout.flush()
os._exit(1 if FAILS else 0)
