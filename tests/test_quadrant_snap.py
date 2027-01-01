"""Circle and finite arc quadrant snaps, attachments and overrides (#195)."""
import math
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import harness  # noqa: E402,F401
from PySide6 import QtCore, QtWidgets
from inventcraft.core import prefs
from inventcraft.ui.main_window import MainWindow

app = QtWidgets.QApplication(sys.argv)
win = MainWindow()
win.show()
win.new_document(prompt=False)
win.start_sketch_on_plane("XY")
ed = win.editor
s = ed.sketch
ed.set_tool("line")
win.viewport.pixel_scale = lambda: 0.1
circle = s.add_circle((30, 40), 10)
for dx, dy in ((1, 0), (0, 1), (-1, 0), (0, -1)):
    x, y = 30 + 10*dx, 40 + 10*dy
    assert ed._snap(x + .2*dy, y + .2*dx) == (x, y)
    assert ed._snap_info == "quadrant"

alt = QtCore.Qt.AltModifier
assert ed._snap(40, 40.2, alt) == (40, 40.2)
assert ed._snap_target(40, 40.2) is None


def attach(x, y):
    pos = ed._snap(x, y)
    target = ed._snap_target(*pos)
    before = set(s.constraints)
    pid = s.add_point(*pos)
    ed._attach(pid, target)
    return {c.kind: c for k, c in s.constraints.items() if k not in before}


def check_pair(x, y, eid, axis):
    added = attach(x, y)
    assert set(added) == {"point_on", axis}, added
    assert added["point_on"].entities == [eid]
    assert set(added[axis].points) == {
        s.entities[eid].points[0], added["point_on"].points[0]}


check_pair(40, 40.2, circle, "horizontal")
check_pair(30.2, 50, circle, "vertical")
ed.auto_constrain = False
assert not attach(20, 40.2)
ed.auto_constrain = True
prefs.prefs().sketch_auto["hv"] = False
assert set(attach(30.2, 30)) == {"point_on"}
prefs.prefs().sketch_auto["hv"] = True

# The minor arc crosses the angle cut at +/- pi. Its reverse includes
# all three other quadrants. Neither may snap to its missing half.
arc = s.add_arc((-40, 40), 10, math.radians(130), math.radians(-150))
assert ed._snap_candidate(-30, 40, 1) is None
check_pair(-50, 40.2, arc, "horizontal")
rev = s.add_arc((-40, -40), 10, math.radians(130), math.radians(-150))
s.entities[rev].ccw = False
assert ed._snap_candidate(-50, -40, 1) is None
assert ed._snap(-30, -40.2) == (-30, -40)
check_pair(-40.2, -30, rev, "vertical")
prefs.prefs().sketch_auto["on_curve"] = False
assert not attach(-40.2, -50)
prefs.prefs().sketch_auto["on_curve"] = True

semi = s.add_arc((70, 40), 10, 0, math.pi)
assert ed._snap_candidate(80, 40, 1)[0] == "point"
check_pair(70.2, 50, semi, "vertical")
os._exit(0)
