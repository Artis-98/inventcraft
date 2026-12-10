"""The SpaceMouse moves the view by the time that passes, not by the
frame: frames that come slower, because one frame pans, zooms and orbits
at once on a big model, move as far each as the time they took, so the
model no longer crawls when the puck is pushed several ways at once."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402,F401

os.environ.setdefault("INVENTCRAFT_SETTINGS_ORG", "IITEG-tests")

from PySide6 import QtWidgets                                      # noqa: E402

from inventcraft.core.features import PrimitiveFeature                   # noqa: E402
from inventcraft.ui import viewport as vpmod                             # noqa: E402
from inventcraft.ui.main_window import MainWindow                        # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + ("  " + str(extra) if extra and not cond else ""))
    if not cond:
        FAILS.append(name)


app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
win = MainWindow()
win.resize(1200, 800)
win.show()
win.new_document(prompt=False)
win.document.add_feature(PrimitiveFeature(kind="box", a="40", b="40",
                                          c="40"))
win.rebuild()
vp = win.viewport
seen = []
vp._spacemouse_frame = lambda *a: seen.append(a)

clock = [100.0]
real = vpmod.Viewport.apply_spacemouse.__globals__
import time as _time                                               # noqa: E402
_real_counter = _time.perf_counter
_time.perf_counter = lambda: clock[0]
try:
    vp._spacemouse_last = 0.0
    vp.apply_spacemouse(0, 0, 0, 0.5, 0, 0)          # a new push
    clock[0] += 0.016
    vp.apply_spacemouse(0, 0, 0, 0.5, 0, 0)          # on time
    clock[0] += 0.048
    vp.apply_spacemouse(0, 0, 0, 0.5, 0, 0)          # three frames late
    clock[0] += 2.0
    vp.apply_spacemouse(0, 0, 0, 0.5, 0, 0)          # after a stall
finally:
    _time.perf_counter = _real_counter

turns = [round(a[3], 4) for a in seen]
check("a new push moves one frame's worth", turns[0] == 0.5, turns)
check("a frame on time moves one frame's worth", turns[1] == 0.5, turns)
check("a frame three times as late moves three times as far",
      abs(turns[2] - 1.5) < 1e-6, turns)
check("after a long gap it starts over, no lurch", turns[3] == 0.5, turns)

print()
print("FAILED: %s" % FAILS if FAILS else "ALL PASSED")
sys.exit(1 if FAILS else 0)
