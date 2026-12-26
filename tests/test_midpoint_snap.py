"""Midpoint snapping, magnetic priority over on-curve, spline/arc midpoints,
and distinct visual midpoint indicator in SketchEditor.
"""

from __future__ import annotations

import math
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import harness  # noqa: E402,F401

from PySide6 import QtCore, QtWidgets
from inventcraft.core.features import WorkPlaneFeature
from inventcraft.ui.main_window import MainWindow

FAILS = []


def check(name: str, ok: bool, detail="") -> None:
    print(f"  {'PASS' if ok else 'FAIL'}  {name}"
          + (f" ({detail})" if detail and not ok else ""))
    if not ok:
        FAILS.append(name)


app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
win = MainWindow()
win.resize(1000, 700)
win.show()
win.new_document(prompt=False)
win.start_sketch_on_plane("XY")
ed = win.editor
s = ed.sketch

# 1. Rectangle side midpoint magnet while cursor slides RIGHT ON the edge (dd == 0)
rect = s.add_rectangle((0.0, 0.0), (100.0, 60.0))
for eid in rect:
    for pid in s.entities[eid].points:
        s.points[pid].fixed = True
ed.render()

scale = win.viewport.pixel_scale() or 0.25
offset_px = 4.0 * scale  # 4 pixels along the top edge away from exact midpoint (50, 60)

ed.set_tool("line")
ed._on_move(50.0 + offset_px, 60.0, QtCore.Qt.NoModifier)
check("sliding along rectangle edge within snap radius locks onto midpoint",
      ed._snap_info == "midpoint"
      and math.hypot(ed._cursor[0] - 50.0, ed._cursor[1] - 60.0) < 1e-6,
      f"snap={ed._snap_info!r} cursor={ed._cursor}")

# Clicking there starts a line at exact midpoint and adds a midpoint constraint
ed._on_click(50.0 + offset_px, 60.0, QtCore.Qt.NoModifier)
ed._on_click(50.0, 90.0, QtCore.Qt.NoModifier)
has_mid_c = any(c.kind == "midpoint" and c.entities == [rect[2]]
                for c in s.constraints.values())
check("drawing a line from rectangle side midpoint attaches a midpoint constraint",
      has_mid_c, [(c.kind, c.entities) for c in s.constraints.values()])
ed.set_tool("select")

# 2. Spline midpoint snap (asymmetric 4-point spline so midpoint != control point)
spline_id = s.add_spline([(0.0, -30.0), (25.0, -55.0), (60.0, -45.0), (90.0, -30.0)])
poly = s.entity_polyline(spline_id, 64)
# Compute expected arc-length midpoint
lens = [math.hypot(poly[i + 1][0] - poly[i][0], poly[i + 1][1] - poly[i][1])
        for i in range(len(poly) - 1)]
half = sum(lens) / 2.0
acc = 0.0
exp_mid = poly[len(poly) // 2]
for i, seg in enumerate(lens):
    if acc + seg >= half and seg > 1e-12:
        t = (half - acc) / seg
        exp_mid = (poly[i][0] + t * (poly[i + 1][0] - poly[i][0]),
                   poly[i][1] + t * (poly[i + 1][1] - poly[i][1]))
        break
    acc += seg

# Cursor sits right on the spline curve, ~3 pixels away from exp_mid
near_pt = min(poly, key=lambda p: abs(math.hypot(p[0] - exp_mid[0], p[1] - exp_mid[1]) - 3.0 * scale))
ed.set_tool("line")
ed._on_move(near_pt[0], near_pt[1], QtCore.Qt.NoModifier)
check("hovering near spline midpoint locks onto spline midpoint",
      ed._snap_info == "midpoint"
      and math.hypot(ed._cursor[0] - exp_mid[0], ed._cursor[1] - exp_mid[1]) < 1e-4,
      f"snap={ed._snap_info!r} cursor={ed._cursor} exp={exp_mid}")

# Clicking starts a line at exact spline midpoint and solver does NOT pull it away
before_pts = set(s.points)
ed._on_click(near_pt[0], near_pt[1], QtCore.Qt.NoModifier)
ed._on_click(exp_mid[0], exp_mid[1] - 25.0, QtCore.Qt.NoModifier)
new_pts = [s.points[pid] for pid in s.points if pid not in before_pts]
start_stayed = any(math.hypot(p.x - exp_mid[0], p.y - exp_mid[1]) < 1e-3 for p in new_pts)
check("line drawn from spline midpoint stays at exact spline midpoint after solve",
      start_stayed, [(round(p.x, 2), round(p.y, 2)) for p in new_pts])
ed.set_tool("select")

# 3. Arc midpoint snap
arc_id = s.add_arc((-50.0, 0.0), 20.0, 0.0, math.pi)
arc_mid = (-50.0, 20.0)
ed.set_tool("line")
ed._on_move(arc_mid[0] + 3.0 * scale, arc_mid[1], QtCore.Qt.NoModifier)
check("hovering near arc midpoint locks onto arc midpoint",
      ed._snap_info == "midpoint"
      and math.hypot(ed._cursor[0] - arc_mid[0], ed._cursor[1] - arc_mid[1]) < 1e-3,
      f"snap={ed._snap_info!r} cursor={ed._cursor} exp={arc_mid}")

# 4. Midpoint snap draws distinct triangle + M badge preview
drawn_texts = []
drawn_edges = []
orig_text = win.viewport.draw_text
orig_edge = win.viewport.draw_edge


def _cap_text(text, *a, **kw):
    drawn_texts.append(text)
    return orig_text(text, *a, **kw)


def _cap_edge(*a, **kw):
    if kw.get("preview"):
        drawn_edges.append(a)
    return orig_edge(*a, **kw)


win.viewport.draw_text = _cap_text
win.viewport.draw_edge = _cap_edge
try:
    # Hover near the untouched bottom edge midpoint (50, 0)
    ed._on_move(50.0 + offset_px, 0.0, QtCore.Qt.NoModifier)
finally:
    win.viewport.draw_text = orig_text
    win.viewport.draw_edge = orig_edge

check("midpoint snap draws a distinct triangle indicator and 'M' badge",
      "M" in drawn_texts and len(drawn_edges) >= 3,
      f"texts={drawn_texts} preview_edges={len(drawn_edges)}")

# 5. Reference sketch on another plane: untouched spline midpoint snaps as 'model mid'
spline2_id = s.add_spline([(0.0, -90.0), (25.0, -110.0), (60.0, -100.0), (90.0, -90.0)])
exp_mid2 = ed._entity_midpoint(s, spline2_id)
win.finish_sketch()
wp = WorkPlaneFeature(name="WP_Top", base="XY", offset="20")
win.document.add_feature(wp)
win.rebuild()
win.start_sketch_on_plane("WP_Top")
ed2 = win.editor
ed2.set_tool("line")
scale2 = win.viewport.pixel_scale() or 0.25
ed2._on_move(exp_mid2[0] + 2.0 * scale2, exp_mid2[1], QtCore.Qt.NoModifier)
check("new plane sketch snaps to visible reference sketch spline midpoint",
      ed2._snap_info == "model mid"
      and math.hypot(ed2._cursor[0] - exp_mid2[0], ed2._cursor[1] - exp_mid2[1]) < 1e-2,
      f"snap={ed2._snap_info!r} cursor={ed2._cursor} exp={exp_mid2}")

print()
print("all passed" if not FAILS else f"FAILED: {FAILS}")
sys.exit(1 if FAILS else 0)
