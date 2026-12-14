"""A diameter or radius typed while drawing (click the centre, type the
size, Enter) is placed out past the rim, up and to the right, as a dragged
one is; not on the centre, where it jumped away the first time it was
moved.  One saved with no place yet is drawn the same way."""
import math
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402,F401

from PySide6 import QtCore, QtWidgets  # noqa: E402

from inventcraft.ui.main_window import MainWindow  # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if extra and not cond else ""))
    if not cond:
        FAILS.append(name)


def settle(ms=300):
    loop = QtCore.QEventLoop()
    QtCore.QTimer.singleShot(ms, loop.quit)
    loop.exec()


app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
win = MainWindow()
win.resize(1300, 850)
win.show()
win.new_document(prompt=False)
settle()
win.start_sketch_on_plane("XY")
settle(500)
ed = win.editor
s = ed.sketch

# the circle tool's typed size, as the heads-up box hands it over
circle = s.add_circle((20.0, 10.0), 5.0)
ed._dimension_created("circle", [circle], (20.0, 10.0), (25.0, 10.0), ["16"])
dia = next(c for c in s.constraints.values() if c.kind == "diameter")
off = dia.label_offset
r = s.entities[circle].radius
check("the typed size holds the circle", abs(r - 8.0) < 1e-6, r)
check("its value is placed, not left on the centre",
      math.hypot(*off) > r, (off, r))
check("up and to the right, as Inventor puts it",
      off[0] > 0 and off[1] > 0 and abs(off[0] - off[1]) < 1e-9, off)

# an arc's typed radius the same
arc = s.add_arc((60.0, 0.0), 6.0, 0.0, math.pi)
rid = ed._add_dimension("radius", [], [arc], 6.0, "7")
rad = s.constraints[rid]
check("an arc's typed radius is placed past its rim too",
      math.hypot(*rad.label_offset) > s.entities[arc].radius,
      rad.label_offset)

# one with no place (a part saved before) is drawn there as well
dia.label_offset = (0.0, 0.0)
win.viewport.set_view("top")
win.viewport.fit_all()
ed.render()
settle(200)
text, at = ed._dim_labels[dia.id]
centre = s.points[s.entities[circle].points[0]]
check("an unplaced one is drawn past the rim, not on the centre",
      math.hypot(at[0] - centre.x, at[1] - centre.y) > r, (at, r))
check("and its value can be clicked there",
      ed._dimension_label_hit(at[0] + 6 * win.viewport.pixel_scale(),
                              at[1] + 6 * win.viewport.pixel_scale())
      == dia.id)

print()
print("FAILED: %s" % FAILS if FAILS else "ALL PASSED")
sys.exit(1 if FAILS else 0)
