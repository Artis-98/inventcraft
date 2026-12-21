"""Spline fit vertices should show a minimalistic visible handle in sketch edit
mode so users can see and drag them without hunting blindly with the mouse.
"""

from __future__ import annotations

import math
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PySide6 import QtWidgets
from inventcraft.ui.main_window import MainWindow
from inventcraft.ui.theme import C

FAILS = []


def check(name: str, ok: bool, detail="") -> None:
    print(f"  {'PASS' if ok else 'FAIL'}  {name}"
          + (f" ({detail})" if detail and not ok else ""))
    if not ok:
        FAILS.append(name)


app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
win = MainWindow()
win.new_document(prompt=False)
win.start_sketch_on_plane("XY")
ed = win.editor
s = ed.sketch

# Add a 4-point open spline and a regular line (to verify line endpoints stay uncluttered)
sp_pts = [(10.0, 10.0), (25.0, 35.0), (55.0, 20.0), (80.0, 40.0)]
sp_id = s.add_spline(sp_pts)
line_id = s.add_line((-30.0, -10.0), (-10.0, -10.0))
ed.solve()

# Capture all non-preview draw_point calls during render()
drawn = []
orig_draw_point = win.viewport.draw_point


def _cap_point(pos, colour, size=3.0, preview=False, marker=None):
    if not preview:
        drawn.append((pos, colour, size, marker))
    return orig_draw_point(pos, colour, size=size, preview=preview, marker=marker)


win.viewport.draw_point = _cap_point
try:
    ed.render()
finally:
    win.viewport.draw_point = orig_draw_point

# 1. Every spline vertex is rendered with a minimalistic handle at rest
for idx, (ux, uy) in enumerate(sp_pts):
    hit = [d for d in drawn if math.hypot(d[0][0] - ux, d[0][1] - uy) < 1e-4]
    check(f"spline vertex #{idx} at {(ux, uy)} is drawn at rest",
          bool(hit) and hit[0][1] == C.sketch_free and hit[0][2] <= 3.2,
          hit)

# 2. Regular line endpoints remain hidden at rest (no clutter on bare lines)
line_hits = [d for d in drawn if math.hypot(d[0][0] - (-30.0), d[0][1] - (-10.0)) < 1e-4]
check("regular line endpoints remain hidden at rest",
      not line_hits, line_hits)

# 3. Dragging an interior spline vertex updates the spline and supports Ctrl+Z / Ctrl+Y
interior_pid = s.entities[sp_id].points[1]
orig_xy = (s.points[interior_pid].x, s.points[interior_pid].y)
ed.set_tool("select")
ed._on_drag_start(orig_xy[0], orig_xy[1])
ed._on_drag_move(30.0, 48.0)
ed._on_drag_end()
moved = s.points[interior_pid]
check("dragging interior spline vertex moves it to the new position",
      math.hypot(moved.x - 30.0, moved.y - 48.0) < 1e-3,
      (moved.x, moved.y))

# Undo (Ctrl+Z) restores the exact pre-drag vertex position
win.undo()
undone = s.points[interior_pid]
check("Ctrl+Z after dragging a vertex restores its original position",
      math.hypot(undone.x - orig_xy[0], undone.y - orig_xy[1]) < 1e-3,
      (undone.x, undone.y))

# Redo (Ctrl+Y) moves the vertex back to the dragged position
win.redo()
redone = s.points[interior_pid]
check("Ctrl+Y after undoing a vertex drag moves it back to the dragged position",
      math.hypot(redone.x - 30.0, redone.y - 48.0) < 1e-3,
      (redone.x, redone.y))

# Dragging a fixed vertex (no actual movement) must not push a no-op undo entry
s.points[interior_pid].fixed = True
undo_len_before = len(ed._undo_stack)
ed._on_drag_start(30.0, 48.0)
ed._on_drag_move(40.0, 55.0)
ed._on_drag_end()
check("dragging a fixed vertex does not push a no-op undo step",
      len(ed._undo_stack) == undo_len_before,
      (undo_len_before, len(ed._undo_stack)))

print()
print("all passed" if not FAILS else f"FAILED: {FAILS}")
sys.exit(1 if FAILS else 0)
