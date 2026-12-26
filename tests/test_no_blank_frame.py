"""Dragging a dimension draws the sketch once a move, never an empty frame
first: it blinked.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402,F401

from PySide6 import QtCore, QtWidgets                               # noqa: E402

from inventcraft.ui.main_window import MainWindow                   # noqa: E402

FAILS = []
NONE = QtCore.Qt.NoModifier


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if extra and not cond else ""))
    if not cond:
        FAILS.append(name)


app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
win = MainWindow()
win.show()
win.new_document(prompt=False)
win.start_sketch_on_plane("XY")
app.processEvents()
vp, ed = win.viewport, win.editor
vp.finish_animation()
ed.set_tool("rect")
for at in ((0.0, 0.0), (40.0, 25.0)):
    ed._on_move(*at, NONE)
    ed._on_click(*at, NONE)
ed.set_tool("select")
line = next(e for e in ed.sketch.entities.values() if e.kind == "line")
made = ed.sketch.add_constraint("distance", points=list(line.points),
                                value=40.0)
cid = getattr(made, "id", made)
ed.solve()
ed.render()

frames = []
real = vp.redraw


def redraw():
    if not getattr(vp, "_frame_depth", 0):
        frames.append(len(vp._overlay))
    real()


vp.redraw = redraw
ed._drag_dimension = cid
for step in range(1, 5):
    frames.clear()
    ed._on_drag_move(20.0, -8.0 - 3.0 * step)
    check("move %d is one frame, with the sketch in it" % step,
          len(frames) == 1 and frames[0] > 4, frames)

print()
print("all passed" if not FAILS else "FAILED: %s" % FAILS)
sys.exit(1 if FAILS else 0)
