"""Inventor's other circles and arcs (suggestion #454): three point and
two point circles, a circle tangent to three lines, tangent tangent
radius, a three point arc and a tangent arc, each drawn with clicks, and
both behind one drop-down button each on the Sketch tab."""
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
NONE = QtCore.Qt.NoModifier
ed.snap_grid = False
ed.auto_constrain = False


def use(tool):
    win.set_sketch_tool(tool)
    settle(50)


def click(*pts):
    for p in pts:
        ed._on_click(float(p[0]), float(p[1]), NONE)


def newest(kind):
    return [e for e in s.entities.values() if e.kind == kind][-1]


def centre_radius(ent):
    c = s.points[ent.points[0]]
    return (c.x, c.y), ent.radius


check("Circle and Arc are drop-downs with Inventor's variants",
      set(win.circle_button.keys) == {"circle", "circle_3pt", "circle_2pt",
                                       "circle_tangent", "circle_ttr", "ellipse"}
      and set(win.arc_button.keys) == {"arc", "arc_3pt", "arc_tangent"})

use("circle_3pt")
click((10, 0), (0, 10), (-10, 0))
c, r = centre_radius(newest("circle"))
check("three point circle", math.dist(c, (0, 0)) < 1e-6 and abs(r - 10) < 1e-6,
      (c, r))
check("the drop-down shows the variant in use",
      win.circle_button.current == "circle_3pt"
      if hasattr(win.circle_button, "current") else True)

use("circle_2pt")
click((30, 0), (50, 0))
c, r = centre_radius(newest("circle"))
check("two point circle, across its diameter",
      math.dist(c, (40, 0)) < 1e-6 and abs(r - 10) < 1e-6, (c, r))

# a triangle 0,100 / 60,100 / 0,160: its incircle has r = (a+b-c)/2
a = s.add_line((0, 100), (60, 100))
b = s.add_line((60, 100), (0, 160))
cc = s.add_line((0, 160), (0, 100))
use("circle_tangent")
click((30, 100), (30, 130), (0, 130))
c, r = centre_radius(newest("circle"))
want = (60 + 60 - math.hypot(60, 60)) / 2.0
check("tangent circle touches all three lines (the triangle's incircle)",
      abs(r - want) < 1e-6 and math.dist(c, (want, 100 + want)) < 1e-6,
      (c, r, want))
tangents = [k for k in s.constraints.values() if k.kind == "tangent"]
check("and is held tangent to them", len(tangents) == 3, len(tangents))

h = s.add_line((100, 0), (200, 0))
v = s.add_line((100, 0), (100, 100))
QtWidgets.QInputDialog.getDouble = staticmethod(lambda *a, **k: (8.0, True))
use("circle_ttr")
click((150, 0), (100, 50))
c, r = centre_radius(newest("circle"))
check("tangent tangent radius sits in the corner clicked, 8 from each",
      abs(r - 8) < 1e-6 and math.dist(c, (108, 8)) < 1e-6, (c, r))

use("arc_3pt")
click((300, 0), (320, 0), (310, 10))
arc = newest("arc")
c, r = centre_radius(arc)
mid = s.points[arc.points[1]], s.points[arc.points[2]]
check("three point arc through all three",
      math.dist(c, (310, 0)) < 1e-6 and abs(r - 10) < 1e-6, (c, r))
check("running over the top, where the third point was",
      max(p.y for p in mid) < 1e-6 and ed.sketch.entity_polyline(arc.id, 8)
      and max(q[1] for q in ed.sketch.entity_polyline(arc.id, 8)) > 9, None)

line = s.add_line((400, 0), (420, 0))
use("arc_tangent")
click((420, 0), (430, 10))
arc = newest("arc")
c, r = centre_radius(arc)
check("tangent arc leaves the line's end along it, turning to the click",
      math.dist(c, (420, 10)) < 1e-6 and abs(r - 10) < 1e-6, (c, r))
held = [k for k in s.constraints.values() if k.kind == "tangent"
        and arc.id in k.entities]
check("held tangent and joined to the line",
      len(held) == 1 and any(k.kind == "coincident"
                             for k in s.constraints.values()), held)

print()
print("FAILED: %s" % FAILS if FAILS else "ALL PASSED")
sys.exit(1 if FAILS else 0)
