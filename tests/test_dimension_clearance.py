"""Sketch distance dimension labels sit clear of their dimension line.

Distance labels (horizontal, vertical, aligned) are offset roughly one and a
half characters perpendicular to the dimension line so the value does not
collide with the line and is easy to click.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402,F401

os.environ.setdefault("INVENTCRAFT_SETTINGS_ORG", "IITEG-tests")

from PySide6 import QtCore, QtWidgets                               # noqa: E402

from inventcraft.ui.main_window import MainWindow                   # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if extra and not cond else ""))
    if not cond:
        FAILS.append(name)


app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
win = MainWindow()
win.resize(1400, 900)
win.show()
app.processEvents()
ed = win.editor
vp = win.viewport


def settle(ms=400):
    loop = QtCore.QEventLoop()
    QtCore.QTimer.singleShot(ms, loop.quit)
    loop.exec()

win.new_document(prompt=False)
settle(400)
win.start_sketch_on_plane("XY")
settle(600)
s = ed.sketch

# 1. Horizontal distance dragged above (off_y > 0)
lid_h = s.add_line((0.0, 0.0), (40.0, 0.0))
pa, pb = s.entities[lid_h].points
s.add_constraint("horizontal", entities=[lid_h])
s.add_constraint("fix", points=[pa])
cid_h = s.add_constraint("distance", points=[pa, pb], value=40.0)
s.constraints[cid_h].label_offset = (0.0, 12.0)

# 2. Vertical distance dragged to the right (off_x > 0)
lid_v = s.add_line((60.0, 0.0), (60.0, 30.0))
pc, pd = s.entities[lid_v].points
s.add_constraint("vertical", entities=[lid_v])
s.add_constraint("fix", points=[pc])
cid_v = s.add_constraint("distance_y", points=[pc, pd], value=30.0)
s.constraints[cid_v].label_offset = (12.0, 0.0)

ed.solve()
vp.set_view("top")
vp.fit_all()
settle(300)
ed.render()
settle(200)

scale = vp.pixel_scale()
min_gap_px = ed.LABEL_HEIGHT * ed.LABEL_CHAR  # at least 1 full character

# Check horizontal label sits above the dimension line y = 12.0
text_h, at_h = ed._dim_labels[cid_h]
gap_h_px = (at_h[1] - 12.0) / scale
check("horizontal distance label sits clear above its dimension line",
      gap_h_px >= min_gap_px, (round(gap_h_px, 2), round(min_gap_px, 2)))

# Check vertical label sits right of the dimension line x = 72.0
text_v, at_v = ed._dim_labels[cid_v]
gap_v_px = (at_v[0] - 72.0) / scale
check("vertical distance label sits clear to the right of its dimension line",
      gap_v_px >= min_gap_px, (round(gap_v_px, 2), round(min_gap_px, 2)))

# Check clicking the separated horizontal label picks the dimension
lx, ly = vp.project(ed._to3d(at_h))
w_h = len(text_h) * ed.LABEL_HEIGHT * ed.LABEL_CHAR
uv = vp.plane_point(int(lx + w_h / 2.0), int(ly - ed.LABEL_HEIGHT / 2.0))
check("clicking the offset label picks the dimension",
      uv is not None and ed.pick_dimension(uv[0], uv[1]) == cid_h,
      ((lx, ly), uv, ed.pick_dimension(uv[0], uv[1]) if uv else None))

# Check horizontal distance dragged BELOW (off_y < 0) sits below the line
# with its top edge clear of the line
s.constraints[cid_h].label_offset = (0.0, -12.0)
ed.render()
settle(200)
_text_b, at_b = ed._dim_labels[cid_h]
# Text grows upward by LABEL_HEIGHT from at_b[1], so top edge is at_b[1] + h
top_gap_px = (-12.0 - (at_b[1] + ed.LABEL_HEIGHT * scale)) / scale
check("horizontal label dragged below sits with its top edge clear of the line",
      top_gap_px >= min_gap_px, (round(top_gap_px, 2), round(min_gap_px, 2)))

win.finish_sketch()

print()
print("all passed" if not FAILS else "FAILED: %s" % FAILS)
sys.exit(1 if FAILS else 0)
