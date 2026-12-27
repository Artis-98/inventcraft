"""A new Extrude or Revolve starts with the sketch's closed outlines taken,
less the holes in them, where Application Options says so; construction
lines part nothing, and a lone one is the axis (run hidden)."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import harness  # noqa: E402,F401

from PySide6 import QtWidgets                                       # noqa: E402

app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
from inventcraft.core import prefs                                  # noqa: E402
from inventcraft.core.features import (ExtrudeFeature,              # noqa: E402
                                       RevolveFeature, SketchFeature)
from inventcraft.core.sketch import STANDARD_PLANES, Sketch         # noqa: E402
from inventcraft.ui.main_window import MainWindow                   # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if extra != "" and not cond else ""),
          flush=True)
    if not cond:
        FAILS.append(name)


def pump(n=15):
    for _ in range(n):
        app.processEvents()


win = MainWindow()
win.resize(1300, 850)
win.show()


def start(draw, cls=ExtrudeFeature):
    """The area taken for a new feature on a sketch drawn so."""
    win.close_dialogs()
    win.new_document(prompt=False)
    sketch = Sketch(STANDARD_PLANES["XY"])
    draw(sketch)
    win.document.add_feature(SketchFeature(sketch=sketch))
    win.rebuild()
    win.new_feature(cls)
    pump()
    taken = win._active_dialog.feature.profiles
    return len(taken), round(sum(
        r["area"] for r in win._profile_regions
        if taken.contains(r["sketch_id"], r["centre"])), 1)


def box(s, u, v, w, h):
    s.add_rectangle((u, v), (u + w, v + h))


def construction(s, a, b):
    s.entities[s.add_line(a, b)].construction = True


def apart(s):
    box(s, 0, 0, 40, 30)
    box(s, 50, 0, 40, 30)


def holed(s):
    box(s, 0, 0, 40, 30)
    s.add_circle((20, 15), 5)


print("as it comes: only what is alone in the sketch")
check("the setting is off", prefs.Preferences().outlines_all is False
      and prefs.Preferences.from_dict({}).outlines_all is False)
check("one outline", start(lambda s: box(s, 0, 0, 40, 30)) == (1, 1200.0))
got = start(apart)
check("two apart: none, and you pick", got[0] == 0, got)
got = start(holed)
check("a plate less its hole", got[0] == 1 and got[1] < 1200, got)
got = start(apart, RevolveFeature)
check("revolve too", got[0] == 0, got)

prefs.prefs().outlines_all = True
check("the setting is kept", prefs.Preferences.from_dict(
    prefs.prefs().to_dict()).outlines_all is True)
print("extrude")
check("one outline", start(lambda s: box(s, 0, 0, 40, 30)) == (1, 1200.0))
got = start(lambda s: [box(s, 50 * i, 0, 40, 30) for i in range(3)])
check("three apart, all three", got == (3, 3600.0), got)


def plate(s):
    box(s, 0, 0, 100, 100)
    box(s, 20, 20, 60, 60)
    box(s, 40, 40, 20, 20)
    box(s, 200, 0, 10, 10)


got = start(plate)
check("a hole is left out, what stands in it is not",
      got == (3, 10000.0 - 3600 + 400 + 100), got)


def ell(s):
    """An L, and a square in its corner that is in no hole of it."""
    pts = [(0, 0), (60, 0), (60, 20), (20, 20), (20, 60), (0, 60)]
    for a, b in zip(pts, pts[1:] + pts[:1]):
        s.add_line(a, b)
    box(s, 35, 35, 10, 10)


got = start(ell)
check("beside an L is not in it", got == (2, 2100.0), got)


def helped(s):
    box(s, 0, 0, 40, 30)
    construction(s, (-10, 15), (50, 15))
    construction(s, (20, -10), (20, 40))


got = start(helped)
check("construction lines part nothing", got == (1, 1200.0), got)


def split(s):
    box(s, 0, 0, 40, 30)
    s.add_line((15, 0), (15, 30))


got = start(split)
check("parted by a line, none is taken (GitHub #55)", got[0] == 0, got)

print("revolve")


def turned(s):
    box(s, 10, 0, 10, 30)
    box(s, 10, 50, 10, 30)
    construction(s, (0, -10), (0, 90))


got = start(turned, RevolveFeature)
check("both outlines", got == (2, 600.0), got)
check("round the lone construction line",
      str(win._active_dialog.axis.currentData()).startswith("entity:"),
      win._active_dialog.axis.currentData())
win.close_dialogs()

print("ALL PASS" if not FAILS else "FAILED: %s" % FAILS, flush=True)
os._exit(1 if FAILS else 0)
