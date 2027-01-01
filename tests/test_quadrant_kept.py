"""Drawing latches onto the top, bottom, left and right of a circle, and of
an arc where it reaches, and stays tied there (GitHub #195)."""
import math
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import harness  # noqa: F401
from PySide6 import QtCore, QtWidgets
from inventcraft.core import prefs
from inventcraft.ui.main_window import MainWindow

FAILS = []
PLAIN, ALT = QtCore.Qt.NoModifier, QtCore.Qt.AltModifier


def check(name, ok, detail=""):
    print("  %s  %s%s" % ("PASS" if ok else "FAIL", name,
                          "" if ok else "  (%s)" % (detail,)))
    if not ok:
        FAILS.append(name)


def near(a, b, tol=1e-6):
    return math.dist(a, b) < tol


def fresh():
    win.new_document(prompt=False)
    win.start_sketch_on_plane("XY")
    ed = win.editor
    ring = ed.sketch.add_circle((60.0, 40.0), 25.0)
    ed.render()
    ed.set_tool("line")
    return ed, ed.sketch, ring


def line(ed, a, b):
    had = set(ed.sketch.entities)
    ed._on_click(a[0], a[1], PLAIN)
    ed._on_click(b[0], b[1], PLAIN)
    ed.set_tool("select")
    new = [e for e in ed.sketch.entities if e not in had]
    return [ed.sketch.points[p] for p in ed.sketch.entities[new[0]].points]


def kinds(s):
    return sorted(c.kind for c in s.constraints.values())


app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
win = MainWindow()
win.resize(1000, 700)
win.show()

ed, s, ring = fresh()
px = win.viewport.pixel_scale() or 0.25
for name, spot in (("top", (60, 65)), ("bottom", (60, 15)),
                   ("left", (35, 40)), ("right", (85, 40))):
    off = (spot[0] + 3 * px, spot[1] + 3 * px)
    ed._on_move(off[0], off[1], PLAIN)
    check("the pointer jumps to the %s" % name,
          ed._snap_info == "quadrant" and near(ed._cursor, spot),
          (ed._snap_info, ed._cursor))
ed._on_move(60 + 3 * px, 65 + 3 * px, ALT)
check("not with Alt held", not near(ed._cursor, (60, 65)), ed._cursor)
turn = math.radians(40)
ed._on_move(60 + 25 * math.cos(turn), 40 + 25 * math.sin(turn), PLAIN)
check("elsewhere it is on the curve, as before",
      ed._snap_info == "on curve", ed._snap_info)

# a line up and away from the top stays on the top
a, b = line(ed, (60 + 2 * px, 65 + 2 * px), (100, 95))
check("the line starts at the top", near((a.x, a.y), (60, 65)), (a.x, a.y))
check("tied on the circle and plumb with its centre",
      kinds(s) == ["point_on", "vertical"], kinds(s))
s.entities[ring].radius = 10.0
s.points[s.entities[ring].points[0]].x = 20.0
size = s.add_constraint("radius", entities=[ring], value=10.0)
s.solve()
c = s.points[s.entities[ring].points[0]]
check("still the top of a circle moved and made smaller",
      near((a.x, a.y), (c.x, c.y + 10), 1e-5), (a.x, a.y, c.x, c.y))

# from the centre up to the top, both ways round: nothing said twice
for ends in (((60, 40), (60, 65)), ((60, 65), (60, 40))):
    ed, s, ring = fresh()
    line(ed, *ends)
    check("centre and top: no constraint that is already held",
          kinds(s) == ["point_on", "vertical"]
          and not any(c.points and c.kind == "vertical"
                      for c in s.constraints.values()), kinds(s))
    check("and nothing is in conflict", s.solve() and not s.conflicting)

# right across, left to right
ed, s, ring = fresh()
a, b = line(ed, (35, 40), (85, 40))
check("right across it, level once by the line and once to the centre",
      kinds(s) == ["horizontal", "horizontal", "point_on", "point_on"],
      kinds(s))
check("and both ends are where they were put",
      near((a.x, a.y), (35, 40)) and near((b.x, b.y), (85, 40)))

# an arc from 20 to 130 degrees reaches the top only, and nothing of it is
# caught past its ends
ed, s, ring = fresh()
s.remove_entity(ring)
s.add_arc((60, 40), 25.0, math.radians(20), math.radians(130))
ed.render()
for name, spot, want in (("top", (60, 65), True), ("right", (85, 40), False),
                         ("bottom", (60, 15), False)):
    ed._on_move(spot[0] + 2 * px, spot[1] + 2 * px, PLAIN)
    check("an arc's %s is %s" % (name, "caught" if want else "not there"),
          (ed._snap_info == "quadrant") == want
          and (want or ed._snap_info != "on curve"), ed._snap_info)

# with Alt held the point is neither moved nor tied
ed, s, ring = fresh()
ed._on_click(60, 65 + 2 * px, ALT)
ed._on_click(100, 95, ALT)
check("Alt: nothing is tied", kinds(s) == [], kinds(s))

# the switches for constraints while drawing
mine = prefs.prefs()
for off, left in (("hv", ["point_on"]), ("on_curve", [])):
    mine.sketch_auto[off] = False
    ed, s, ring = fresh()
    a, b = line(ed, (60, 65), (100, 95))
    check("%s off: what is added is %s" % (off, left or "nothing"),
          kinds(s) == left and near((a.x, a.y), (60, 65)), kinds(s))
    mine.sketch_auto[off] = True

print("%d FAILED: %s" % (len(FAILS), FAILS) if FAILS else "ALL PASSED")
sys.stdout.flush()
os._exit(1 if FAILS else 0)
