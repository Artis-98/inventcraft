"""Spline fit vertices should show a minimalistic visible handle in sketch edit
mode so users can see and drag them without hunting blindly with the mouse.
"""

from __future__ import annotations

import math
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import harness  # noqa: E402,F401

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

# 4. Insert Vertex on a spline via right-click context menu (between vertices 1 and 2)
from PySide6 import QtCore

s.points[interior_pid].fixed = False
win.resize(1000, 700)
win.show()
win.viewport.fit_all()
for _ in range(5):
    app.processEvents()

# Pick a point on the spline between vertex 1 (30, 48) and vertex 2 (55, 20)
poly = s.entity_polyline(sp_id, 64)
mid_sample = poly[len(poly) // 2]
sx, sy = win.viewport.project(s.plane.to_3d(mid_sample[0], mid_sample[1]))
win.viewport._menu_pos = QtCore.QPoint(int(round(sx)), int(round(sy)))

menu = win.build_sketch_menu(QtWidgets.QMenu())
actions = {a.text(): a for a in menu.actions() if a.text()}
check("right-clicking a spline offers 'Insert Vertex' in the context menu",
      "Insert Vertex" in actions, list(actions))

if "Insert Vertex" in actions:
    before_count = len(s.entities[sp_id].points)
    actions["Insert Vertex"].trigger()
    after_pts = s.entities[sp_id].points
    check("triggering 'Insert Vertex' adds a vertex between the surrounding vertices",
          len(after_pts) == before_count + 1
          and after_pts[2] in ed.selected_points,
          (before_count, len(after_pts), ed.selected_points))
    # Ctrl+Z undoes the inserted vertex and Ctrl+Y brings it back
    win.undo()
    check("Ctrl+Z undoes inserted spline vertex",
          len(s.entities[sp_id].points) == before_count,
          len(s.entities[sp_id].points))
    win.redo()
    check("Ctrl+Y redoes inserted spline vertex",
          len(s.entities[sp_id].points) == before_count + 1,
          len(s.entities[sp_id].points))

# 5. Selecting 2 adjacent vertices and right-clicking offers 'Insert Vertex' between them
win.viewport._menu_pos = None
v0, v1 = s.entities[sp_id].points[0], s.entities[sp_id].points[1]
ed.selected_points = [v0, v1]
ed.selected_entities = []
menu2 = win.build_sketch_menu(QtWidgets.QMenu())
actions2 = {a.text(): a for a in menu2.actions() if a.text()}
check("selecting 2 adjacent spline vertices offers 'Insert Vertex'",
      "Insert Vertex" in actions2, list(actions2))
if "Insert Vertex" in actions2:
    before_count = len(s.entities[sp_id].points)
    actions2["Insert Vertex"].trigger()
    check("inserting between 2 selected vertices places new vertex at index 1",
          len(s.entities[sp_id].points) == before_count + 1
          and s.entities[sp_id].points[0] == v0
          and s.entities[sp_id].points[2] == v1,
          s.entities[sp_id].points)

# 6. Right-clicking directly on an interior spline vertex offers 'Delete Vertex'
del_pid = s.entities[sp_id].points[1]
dp = s.points[del_pid]
dx, dy = win.viewport.project(s.plane.to_3d(dp.x, dp.y))
win.viewport._menu_pos = QtCore.QPoint(int(round(dx)), int(round(dy)))
ed.selected_points = []
menu3 = win.build_sketch_menu(QtWidgets.QMenu())
actions3 = {a.text(): a for a in menu3.actions() if a.text()}
check("right-clicking a spline vertex offers 'Delete Vertex'",
      "Delete Vertex" in actions3, list(actions3))
if "Delete Vertex" in actions3:
    before_count = len(s.entities[sp_id].points)
    actions3["Delete Vertex"].trigger()
    check("triggering 'Delete Vertex' removes that vertex cleanly",
          len(s.entities[sp_id].points) == before_count - 1
          and del_pid not in s.entities[sp_id].points,
          s.entities[sp_id].points)

# 7. Inserting a vertex into a closed spline keeps it closed
closed_id = s.add_spline([(0.0, -40.0), (20.0, -25.0), (40.0, -40.0), (20.0, -55.0)],
                         closed=True)
if hasattr(s, "insert_spline_vertex"):
    c_before = len(s.entities[closed_id].points)
    ins_pid = s.insert_spline_vertex(closed_id, (10.0, -30.0))
    c_pts = s.entities[closed_id].points
    check("inserting a vertex on a closed spline keeps it closed",
          ins_pid is not None and len(c_pts) == c_before + 1
          and c_pts[0] == c_pts[-1],
          c_pts)
else:
    check("Sketch.insert_spline_vertex exists", False, "missing method")

print()
print("all passed" if not FAILS else f"FAILED: {FAILS}")
sys.exit(1 if FAILS else 0)
