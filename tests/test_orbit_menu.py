"""The little arrow under Orbit: which way orbiting turns the view, and
turning it by an exact angle.
"""
import math
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402,F401

from PySide6 import QtCore, QtGui, QtWidgets                        # noqa: E402

from inventcraft.core import prefs                                  # noqa: E402
from inventcraft.ui.main_window import MainWindow                   # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if extra and not cond else ""))
    if not cond:
        FAILS.append(name)


app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
win = MainWindow()
win.resize(1200, 900)
win.show()
win.new_document(prompt=False)
app.processEvents()
vp = win.viewport
vp.finish_animation()
prefs.Preferences.save = lambda self, path="": saved.append(self.orbit)
saved = []

print("the arrow and its menu")
for name in vp.NAV_BUTTONS:
    at = vp.CUBE_BUTTONS[name][0]
    check("%s answers where it is drawn" % name,
          vp.button_at(vp.width() - at[0], at[1]) == name)
asked = []
vp.orbit_menu_requested.disconnect()
vp.orbit_menu_requested.connect(asked.append)
at = vp.CUBE_BUTTONS["nav_orbit_more"][0]
spot = QtCore.QPointF(vp.width() - at[0], at[1])
for kind in (QtCore.QEvent.MouseButtonPress, QtCore.QEvent.MouseButtonRelease):
    app.sendEvent(vp, QtGui.QMouseEvent(
        kind, spot, vp.mapToGlobal(spot), QtCore.Qt.LeftButton,
        QtCore.Qt.LeftButton, QtCore.Qt.NoModifier))
check("a click on it asks for the menu, and starts nothing",
      len(asked) == 1 and vp.nav_mode is None, (asked, vp.nav_mode))

prefs.prefs().orbit = prefs.ORBIT_FREE
menu = win.build_orbit_menu(QtWidgets.QMenu(win))
free, level, angle = menu.actions()
check("the way in use is ticked", free.isChecked() and not level.isChecked())
level.trigger()
check("another is taken, kept, and Orbit starts",
      prefs.prefs().orbit == prefs.ORBIT_TURNTABLE
      and saved == [prefs.ORBIT_TURNTABLE] and vp.nav_mode == "orbit",
      (prefs.prefs().orbit, saved, vp.nav_mode))
level.trigger()
check("picked again, Orbit is still on", vp.nav_mode == "orbit")

print("Rotate at Angle")
vp.set_view("front")
vp.finish_animation()
angle.trigger()
window = win._rotate_window
check("its window opens and Orbit ends",
      window is not None and window.isVisible() and vp.nav_mode is None)


def on_screen(point):
    """How far right, up and towards the eye a direction points."""
    right, up, forward = vp.screen_basis()
    return tuple(sum(a * b for a, b in zip(point, axis)) * way
                 for axis, way in ((right, 1), (up, 1), (forward, -1)))


window.angle.setValue(30.0)
start = vp.screen_basis()
half = math.sin(math.radians(30.0))
for way, marked, says in (
        ("right", 2, lambda s: abs(s[0] - half) < 1e-6),
        ("left", 2, lambda s: abs(s[0] + half) < 1e-6),
        ("up", 2, lambda s: abs(s[1] - half) < 1e-6),
        ("down", 2, lambda s: abs(s[1] + half) < 1e-6),
        ("roll_ccw", 0, lambda s: abs(s[1] - half) < 1e-6),
        ("roll_cw", 0, lambda s: abs(s[1] + half) < 1e-6)):
    right, up, forward = vp.screen_basis()
    # what faces the eye, or for a roll what points right, goes that way
    mark = tuple(-c for c in forward) if marked == 2 else right
    window.ways[way].click()
    check("%s, by the increment" % way, says(on_screen(mark)),
          on_screen(mark))
    window.put_back()
    check("and Reset puts it back", all(
        abs(a - b) < 1e-6 for x, y in zip(vp.screen_basis(), start)
        for a, b in zip(x, y)))
window.ways["up"].click()
window.reject()
app.processEvents()
check("Cancel puts it back too, and shuts it", win._rotate_window is None
      and all(abs(a - b) < 1e-6 for x, y in zip(vp.screen_basis(), start)
              for a, b in zip(x, y)))

print()
print("all passed" if not FAILS else "FAILED: %s" % FAILS)
sys.stdout.flush()
os._exit(1 if FAILS else 0)
