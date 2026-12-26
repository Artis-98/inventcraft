"""Offsetting a rectangle (or other closed loop) when extra lines or inner
rectangles share its corners, plus pre-selected curve offsetting.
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


app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
win = MainWindow()
NONE = QtCore.Qt.NoModifier

# 1. Big rectangle with lines on its sides + inner rectangles at ALL 4 corners
win.new_document(prompt=False)
win.start_sketch_on_plane("XY")
ed = win.editor
s = ed.sketch

big = s.add_rectangle((0.0, 0.0), (100.0, 80.0))
# Add lines starting on the sides (midpoints)
s.add_line((50.0, 0.0), (50.0, 20.0))
s.add_line((0.0, 40.0), (20.0, 40.0))
# Add inner rectangles anchored at all 4 corners (separate point IDs, coincident)
c1 = s.add_rectangle((0.0, 0.0), (15.0, 12.0))
c2 = s.add_rectangle((100.0, 0.0), (85.0, 12.0))
c3 = s.add_rectangle((100.0, 80.0), (85.0, 68.0))
c4 = s.add_rectangle((0.0, 80.0), (15.0, 68.0))
ed.solve()
ed.render()

chain_big, closed_big = s.offset_chain(big[0])
check("big rectangle with corner rectangles at all 4 corners still chains as 4-edge closed loop",
      closed_big and len(chain_big) == 4 and {e for e, _ in chain_big} == set(big),
      (closed_big, chain_big))

made_big = s.add_offset(chain_big, closed_big, 5.0)
check("offsetting the big rectangle produces a valid 4-edge offset loop",
      made_big is not None and len(made_big["pairs"]) == 4, made_big)

chain_inner, closed_inner = s.offset_chain(c3[0])
check("inner corner rectangle also chains cleanly as its own 4-edge closed loop",
      closed_inner and len(chain_inner) == 4 and {e for e, _ in chain_inner} == set(c3),
      (closed_inner, chain_inner))

# 2. Closed loop built from 4 separate lines (different point IDs at corners)
#    plus an extra branch line meeting one corner
win.new_document(prompt=False)
win.start_sketch_on_plane("XY")
ed = win.editor
s = ed.sketch

l1 = s.add_line((0.0, 0.0), (60.0, 0.0))
l2 = s.add_line((60.0, 0.0), (60.0, 40.0))
l3 = s.add_line((60.0, 40.0), (0.0, 40.0))
l4 = s.add_line((0.0, 40.0), (0.0, 0.0))
branch = s.add_line((60.0, 40.0), (80.0, 60.0))
ed.solve()

chain_sep, closed_sep = s.offset_chain(l1)
check("separate-line closed loop with branch at corner still finds 4-edge closed loop",
      closed_sep and len(chain_sep) == 4
      and {e for e, _ in chain_sep} == {l1, l2, l3, l4},
      (closed_sep, chain_sep))

# 3. Pre-selected curves in SketchEditor: selecting 2 connected sides then
#    activating Offset arms that exact 2-edge chain immediately
win.new_document(prompt=False)
win.start_sketch_on_plane("XY")
ed = win.editor
s = ed.sketch
big2 = s.add_rectangle((0.0, 0.0), (80.0, 50.0))
ed.solve()
ed.render()

ed.set_tool("select")
ed.selected_entities = [big2[0], big2[1]]
ed.set_tool("offset")
check("pre-selecting 2 connected sides before clicking Offset arms that exact 2-edge chain",
      ed._offset_chain is not None
      and len(ed._offset_chain[0]) == 2
      and {e for e, _ in ed._offset_chain[0]} == {big2[0], big2[1]}
      and ed._offset_chain[1] is False,
      ed._offset_chain)

before_ents = len(s.entities)
ed._on_move(40.0, -25.0, NONE)
ed._on_click(40.0, -25.0, NONE)
check("clicking places the offset of the pre-selected 2-edge chain",
      len(s.entities) == before_ents + 2 and ed._offset_chain is None,
      (before_ents, len(s.entities), ed._offset_chain))

print()
print("all passed" if not FAILS else f"FAILED: {FAILS}")
sys.exit(1 if FAILS else 0)
