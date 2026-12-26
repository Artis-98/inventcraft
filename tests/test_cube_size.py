"""The view cube's size is Preferences' to choose, in per cent or by the size
of the view, and what stands round it goes along: nothing overlaps, and a
click lands on what is drawn."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402,F401

from PySide6 import QtWidgets                                  # noqa: E402

from inventcraft.core import prefs                             # noqa: E402
from inventcraft.core.features import PrimitiveFeature         # noqa: E402
from inventcraft.ui.main_window import MainWindow              # noqa: E402
from inventcraft.ui.prefs_ui import PreferencesDialog          # noqa: E402
from inventcraft.ui.viewport import CUBE_SIDE                  # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if extra and not cond else ""))
    if not cond:
        FAILS.append(name)


app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
win = MainWindow()
win.resize(1300, 850)
win.show()
win.new_document(prompt=False)
win.document.add_feature(PrimitiveFeature())
win.rebuild()
vp = win.viewport


def pump(n=15):
    for _ in range(n):
        app.processEvents()


def choose(percent, automatic=False):
    """As the Preferences window does it."""
    dialog = PreferencesDialog(win)
    dialog.display_changed.connect(win._preferences_applied)
    dialog.cube_spin.setValue(percent)
    dialog.cube_auto_box.setChecked(automatic)
    dialog.apply()
    dialog.close()
    pump()
    return dialog


def width():
    """How wide the cube is on the screen, by where the pointer meets it."""
    cx, cy = vp.CUBE_CENTRE
    met = [dx for dx in range(-110, 111)
           if vp.over_cube(vp.width() - cx + dx, cy)]
    return max(met) - min(met) + 1 if met else 0


print("the preference")
new = prefs.Preferences()
check("the usual size unless asked", new.cube_percent == 100
      and not new.cube_automatic)
kept = prefs.Preferences.from_dict(prefs.Preferences(
    cube_percent=140, cube_automatic=True).to_dict())
check("it is written and read back", kept.cube_percent == 140
      and kept.cube_automatic)
for written, read in ((5, 60), (900, 200), ("big", 100), (None, 100)):
    got = prefs.Preferences.from_dict({"cube_percent": written}).cube_percent
    check("%r reads as %d" % (written, read), got == read, got)

print("in the view")
pump()
places = dict(type(vp).CUBE_BUTTONS)
check("at 100 nothing is anywhere else", vp.CUBE_CENTRE
      == type(vp).CUBE_CENTRE and all(
          vp.CUBE_BUTTONS[n][0] == at for n, (at, _s) in places.items()))
for percent in (60, 100, 150, 200):
    choose(percent)
    vp.set_view("front")
    vp.finish_animation()
    pump()
    want = CUBE_SIDE * percent / 100.0
    check("%d %%: the cube is that big" % percent, abs(width() - want) <= 3,
          (width(), want))
    check("  and only one is there", len(vp._cube_areas) == 26)
    cx, cy = vp.CUBE_CENTRE
    half = want / 2.0
    clear = [n for n, (at, _s) in vp.CUBE_BUTTONS.items()
             if abs(at[0] - cx) < half + 5 and abs(at[1] - cy) < half + 5]
    check("  no button is over it", not clear, clear)
    spots = [at for n, (at, _s) in vp.CUBE_BUTTONS.items()
             if not n.startswith("nav_orbit")]
    near = [(a, b) for i, a in enumerate(spots) for b in spots[i + 1:]
            if abs(a[0] - b[0]) < 14 and abs(a[1] - b[1]) < 14]
    check("  nor over another", not near, near)
    check("  all are in the view", all(
        5 < x < vp.width() and 5 < y < vp.height() - 5 for x, y in spots))
    took = vp.cube_click(vp.width() - cx - int(half) + 3, cy)
    vp.finish_animation()
    check("  its edge takes the click", bool(took))

print("automatic")
dialog = choose(100, True)
check("the number is not asked for then", not dialog.cube_spin.isEnabled())
sizes = []
for w, h in ((900, 620), (1300, 850), (1800, 1300)):
    vp.setFixedSize(w - 300, h - 250)
    vp.sync_size()
    pump()
    sizes.append(vp._cube_side_now)
check("the cube grows with the view", sizes[0] < sizes[1] < sizes[2], sizes)
vp.set_view("front")
vp.finish_animation()
pump()
check("and is drawn so", abs(width() - sizes[2]) <= 3, (width(), sizes))
choose(100)
check("off again, it is the usual size", vp._cube_side_now == CUBE_SIDE)

print()
if FAILS:
    print("FAILED: %s" % FAILS)
    sys.stdout.flush()
    os._exit(1)
print("all good")
sys.stdout.flush()
os._exit(0)
