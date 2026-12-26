"""Typed heads-up rectangle dimensions must keep the rectangle in the quadrant
the cursor is pointing toward, rather than flipping it across the start corner.

``distance_x`` and ``distance_y`` are signed constraints (``b.x - a.x = val``
and ``b.y - a.y = val``).  When a rectangle is drawn from a corner toward the
left or bottom (negative dx or dy) and dimensioned via the heads-up display,
the dimension endpoints must be ordered left-to-right and bottom-to-top so a
positive width/height holds the rectangle on the side the mouse pointed to.
"""

from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import harness  # noqa: E402,F401

from PySide6 import QtCore, QtWidgets
from inventcraft.ui.main_window import MainWindow

FAILS = []


def check(name: str, ok: bool, detail="") -> None:
    print(f"  {'PASS' if ok else 'FAIL'}  {name}"
          + (f" ({detail})" if detail and not ok else ""))
    if not ok:
        FAILS.append(name)


def _type_dims(ed, w_text=None, h_text=None):
    if w_text is not None:
        for ch in w_text:
            ed.live.type_key(ord(ch), ch)
    if h_text is not None:
        ed.live.type_key(QtCore.Qt.Key_Tab, "\t")
        for ch in h_text:
            ed.live.type_key(ord(ch), ch)


def _new_sketch_with_outer(win):
    win.new_document(prompt=False)
    win.start_sketch_on_plane("XY")
    ed = win.editor
    s = ed.sketch
    outer = s.add_rectangle((0.0, 0.0), (100.0, 80.0))
    for eid in outer:
        for pid in s.entities[eid].points:
            s.points[pid].fixed = True
    ed.render()
    return ed, s


app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
win = MainWindow()

# 1. Two-point rectangle anchored to each of the 4 outer corners, dragged
#    strictly INWARD into the (0..100, 0..80) rectangle with typed W=20, H=15.
cases = [
    ("bottom-left -> up-right",  (0.0, 0.0),    (40.0, 30.0),  (0.0, 20.0),   (0.0, 15.0)),
    ("bottom-right -> up-left",  (100.0, 0.0),  (60.0, 30.0),  (80.0, 100.0), (0.0, 15.0)),
    ("top-left -> down-right",   (0.0, 80.0),   (40.0, 50.0),  (0.0, 20.0),   (65.0, 80.0)),
    ("top-right -> down-left",   (100.0, 80.0), (60.0, 50.0),  (80.0, 100.0), (65.0, 80.0)),
]

for label, start, cursor, exp_x, exp_y in cases:
    ed, s = _new_sketch_with_outer(win)
    before = set(s.points)
    ed.set_tool("rect")
    ed._on_click(start[0], start[1], QtCore.Qt.NoModifier)
    ed._on_move(cursor[0], cursor[1], QtCore.Qt.NoModifier)
    _type_dims(ed, "20", "15")
    ed._commit_live()

    pts = [s.points[pid] for pid in s.points if pid not in before]
    xs = (round(min(p.x for p in pts), 2), round(max(p.x for p in pts), 2))
    ys = (round(min(p.y for p in pts), 2), round(max(p.y for p in pts), 2))
    check(f"typed rect ({label}) stays inside outer rectangle",
          xs == exp_x and ys == exp_y,
          f"got x={xs} y={ys}, expected x={exp_x} y={exp_y}")

# 2. Editing the inward rectangle's dimensions afterward grows it further inward
ed, s = _new_sketch_with_outer(win)
before = set(s.points)
ed.set_tool("rect")
ed._on_click(100.0, 80.0, QtCore.Qt.NoModifier)
ed._on_move(60.0, 50.0, QtCore.Qt.NoModifier)
_type_dims(ed, "20", "15")
ed._commit_live()
for c in s.constraints.values():
    if c.kind == "distance_x":
        c.value, c.expression = 30.0, "30"
    elif c.kind == "distance_y":
        c.value, c.expression = 25.0, "25"
ed.solve()
pts = [s.points[pid] for pid in s.points if pid not in before]
xs = (round(min(p.x for p in pts), 2), round(max(p.x for p in pts), 2))
ys = (round(min(p.y for p in pts), 2), round(max(p.y for p in pts), 2))
check("editing typed inward rect dims grows it inward (70..100, 55..80)",
      xs == (70.0, 100.0) and ys == (55.0, 80.0), f"got x={xs} y={ys}")

# 3. Partial typed dim (width only, pointing left/down) stays on the inside
ed, s = _new_sketch_with_outer(win)
before = set(s.points)
ed.set_tool("rect")
ed._on_click(100.0, 80.0, QtCore.Qt.NoModifier)
ed._on_move(60.0, 50.0, QtCore.Qt.NoModifier)
_type_dims(ed, w_text="25")
ed._commit_live()
pts = [s.points[pid] for pid in s.points if pid not in before]
xs = (round(min(p.x for p in pts), 2), round(max(p.x for p in pts), 2))
ys = (round(min(p.y for p in pts), 2), round(max(p.y for p in pts), 2))
check("typed rect width-only pointing left/down stays inside (75..100, 50..80)",
      xs == (75.0, 100.0) and ys == (50.0, 80.0), f"got x={xs} y={ys}")

# 4. Centre rectangle with cursor in negative quadrant keeps centre & exact dims
ed, s = _new_sketch_with_outer(win)
before = set(s.points)
ed.set_tool("rect_centre")
ed._on_click(50.0, 40.0, QtCore.Qt.NoModifier)
ed._on_move(30.0, 20.0, QtCore.Qt.NoModifier)
_type_dims(ed, "30", "20")
ed._commit_live()
pts = [s.points[pid] for pid in s.points if pid not in before]
xs = (round(min(p.x for p in pts), 2), round(max(p.x for p in pts), 2))
ys = (round(min(p.y for p in pts), 2), round(max(p.y for p in pts), 2))
check("typed rect_centre pointing down-left keeps centre (35..65, 30..50)",
      xs == (35.0, 65.0) and ys == (30.0, 50.0), f"got x={xs} y={ys}")

print()
print("all passed" if not FAILS else f"FAILED: {FAILS}")
sys.exit(1 if FAILS else 0)
