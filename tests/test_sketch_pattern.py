"""The sketch's pattern and modify dialogs, laid out and worked through as
Inventor's: arrows that pick in the sketch, values taken from dimensions
clicked there, copies that stay linked, one undo step each.
"""
import math
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402,F401

from PySide6 import QtCore, QtWidgets  # noqa: E402

from inventcraft.core import sketchedit  # noqa: E402
from inventcraft.ui import sketch_tools  # noqa: E402
from inventcraft.ui.main_window import MainWindow  # noqa: E402
from inventcraft.ui.sketch_pattern import open_pattern  # noqa: E402

FAILS = []
NONE = QtCore.Qt.NoModifier


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)[:300]) if extra and not cond else ""))
    if not cond:
        FAILS.append(name)


app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
win = MainWindow()
win.resize(1400, 900)
win.show()
ed = win.editor


def pump():
    for _ in range(3):
        app.processEvents()


def click(x, y):
    ed._on_click(x, y, NONE)
    pump()


def fresh():
    """An 80 by 50 rectangle from the origin, dimensioned, and a hole."""
    win.new_document(prompt=False)
    win.start_sketch_on_plane("XY")
    pump()
    ed.snap_grid = False
    s = ed.sketch
    sides = s.add_rectangle((0, 0), (80, 50))
    b = s.entities[sides[0]].points
    s.add_constraint("distance_x", points=list(b), value=80)
    s.add_constraint("distance_y",
                     points=list(s.entities[sides[1]].points), value=50)
    hole = s.add_circle((10, 10), 3)
    s.add_constraint("diameter", entities=[hole], value=6)
    for c, off in zip(list(s.constraints.values())[-3:],
                      ((0, -10), (12, 0), (8, 8))):
        c.label_offset = off
    ed.solve()
    ed.render()
    win.viewport.fit_all()
    pump()
    return s, sides, hole


def holes(s, r=None):
    return sorted((round(s.points[e.points[0]].x, 3),
                   round(s.points[e.points[0]].y, 3))
                  for e in s.entities.values() if e.kind == "circle")


def dim(s, kind):
    return next(c for c in s.constraints.values() if c.kind == kind)


def label(c):
    """Where a dimension's text is, to click on."""
    return ed._dimension_label_at(c)


print("Rectangular Pattern: pick, pick a line, type")
s, sides, hole = fresh()
d = open_pattern(win, "rect")
pump()
check("the Geometry arrow is down first", d.role == "geometry"
      and d.arrows["geometry"].isChecked())
check("its fields wait for a direction", not d.count.isEnabled()
      and not d.main_button.isEnabled())
click(13, 10)
check("a click picks the hole", d.geometry_ids() == [hole],
      d.geometry_ids())
d.take("line1")
click(40, 0)
check("a click gives the direction", d.pattern.line1 == sides[0]
      and d.count.isEnabled(), d.pattern.line1)
d.count.edit.setText("4")
d.spacing.focus()
pump()
w = dim(s, "distance_x")
click(*label(w))
check("a dimension clicked goes into the box", d.spacing.edit.text()
      == w.name, d.spacing.edit.text())
d.spacing.edit.setText(w.name + "/4")
check("a plain number shows its unit", d.spacing2.edit.text() == "10 mm",
      d.spacing2.edit.text())
d.take("line2")
click(80 if abs(s.points[s.entities[sides[1]].points[0]].x - 80) < 1 else 0,
      25)
d.count2.edit.setText("2")
d.spacing2.edit.setText("30")
pump()
before = len(ed._undo_stack)
d.apply()
pump()
check("eight holes", len(holes(s)) == 8, holes(s))
check("20 apart", {x for x, _y in holes(s)} == {10, 30, 50, 70}, holes(s))
check("the dialog closed and gave the clicks back", ed.form is None)
w.value = 100.0
ed.solve()
check("and follow the dimension", {x for x, _y in holes(s)}
      == {10, 35, 60, 85}, holes(s))
p = next(iter(s.patterns.values()))
d = open_pattern(win, "rect", p)
check("Edit Pattern opens it as it was", d.count.edit.text() == "4"
      and d.windowTitle() == "Edit Rectangular Pattern")
d.count.edit.setText("3")
d.take("suppress")
click(38, 10)
check("Suppress takes a copy out by a click", p.suppressed == []
      and d.pattern.suppressed == [[1, 0]], d.pattern.suppressed)
d.apply()
pump()
check("three by two, one left out", len(holes(s)) == 5, holes(s))
ed.undo()
pump()
check("one undo takes the edit back", len(holes(ed.sketch)) == 8,
      holes(ed.sketch))

print("Flip, midplane, fitted and a boundary")
s, sides, hole = fresh()
d = open_pattern(win, "rect")
click(13, 10)
d.take("line1")
click(40, 0)
d.take("line2")
click(80 if abs(s.points[s.entities[sides[1]].points[0]].x - 80) < 1 else 0,
      25)
for box, text in ((d.spacing, "20"), (d.spacing2, "15")):
    box.edit.setText(text)
d.take("boundary")
click(40, 0)
check("a side takes the whole loop", len(d.pattern.boundary) == 4)
d.apply()
pump()
check("filled: 4 by 3 go in", len(holes(s)) == 12, holes(s))

print("Circular Pattern")
s, sides, hole = fresh()
ed.selected_entities = [hole]
d = open_pattern(win, "circ")
check("with the geometry picked it asks for the axis", d.role == "axis")
click(0, 0)
d.count.edit.setText("4")
d.apply()
pump()
check("four round the origin", holes(s) == sorted(
    [(10, 10), (-10, 10), (-10, -10), (10, -10)]), holes(s))

print("Mirror: Apply, and it stays for the next one")
s, sides, hole = fresh()
axis = s.add_line((90, 0), (90, 50), construction=True)
ed.render()
d = open_pattern(win, "mirror")
click(13, 10)
d.take("line")
click(90, 30)
d.apply()
pump()
check("mirrored", (170.0, 10.0) in holes(s), holes(s))
check("still open", ed.form is d and d.role == "geometry")
d.reject()

print("Move, Copy, Rotate, Scale, Stretch")
s, sides, hole = fresh()
sketch_tools.POLICY.update(relax="always", **{"break": "always"})
d = sketch_tools.open_tool(win, "move")
click(13, 10)
d.take("base")
click(20, 20)
check("then it asks where to", d.role == "to")
click(45, 25)
check("moved by the difference", holes(s) == [(35, 15)], holes(s))
d.precise.setChecked(True)
click(38, 15)
d.dx.edit.setText("5")
d.apply()
check("and by numbers", holes(s) == [(40, 15)], holes(s))
d.reject()
d = sketch_tools.open_tool(win, "copy")
click(43, 15)
d.take("base")
click(20, 25)
click(20, 35)
click(30, 35)
check("Copy goes on placing", len(holes(s)) == 3, holes(s))
d.reject()
s, sides, hole = fresh()
d = sketch_tools.open_tool(win, "rotate")
click(13, 10)
d.take("base")
click(0, 0)
d.amount.edit.setText("90")
d.apply()
check("turned a quarter", holes(s) == [(-10, 10)], holes(s))
d.reject()
s, sides, hole = fresh()
d = sketch_tools.open_tool(win, "scale")
click(13, 10)
d.take("base")
click(0, 0)
d.amount.edit.setText("2")
d.apply()
check("twice as big and as far", holes(s) == [(20, 20)]
      and abs(s.entities[hole].radius - 6) < 1e-3,
      (holes(s), s.entities[hole].radius))
d.reject()
s, sides, hole = fresh()
d = sketch_tools.open_tool(win, "stretch")
ed._box_start, ed._box_end = (95, 60), (60, -10)
ed._apply_box()
d.take("base")
click(70, 20)
click(90, 20)
pump()
xs = [q.x for q in s.points.values()]
check("the right side went 20 out", abs(max(xs) - 100) < 1e-3
      and abs(min(xs)) < 1e-6, xs)
check("and its dimension reads it", abs(dim(s, "distance_x").value - 100)
      < 1e-3, dim(s, "distance_x").value)
ed.escape()
check("Escape closes the dialog", ed.form is None)

print("Fillet and Chamfer")
s, sides, hole = fresh()
d = sketch_tools.open_tool(win, "fillet2d")
d.radius.edit.setText("5")
click(80, 50)
click(0, 50)
arcs = [e for e in s.entities.values() if e.kind == "arc"]
check("two corners, each by one click", len(arcs) == 2
      and all(abs(a.radius - 5) < 1e-3 for a in arcs),
      [a.radius for a in arcs])
r = [c for c in s.constraints.values() if c.kind == "radius"]
check("one radius drives both", len(r) == 1)
r[0].value = 8
ed.solve()
check("so they change together", all(abs(a.radius - 8) < 1e-3
                                     for a in arcs))
d.reject()
d = sketch_tools.open_tool(win, "chamfer2d")
d.one.edit.setText("4")
# where the corner is now: the solve above moved it a little, and how near
# a click has to come depends on the zoom
corner = s.points[s.entities[sides[0]].points[1]]
click(corner.x, corner.y)
cut = max((e for e in s.entities.values() if e.kind == "line"),
          key=lambda e: e.id)
ends = [s.points[q] for q in cut.points]
check("a chamfer of 4", abs(math.dist(*[(q.x, q.y) for q in ends])
                            - 4 * math.sqrt(2)) < 1e-3)
check("nothing over-constrained", not s.conflicting, s.solve_message)
d.reject()

print("Extend, Split, Polygon")
s, sides, hole = fresh()
a = s.add_line((20, 20), (40, 20))
ed.render()
ed.set_tool("extend")
click(38, 20)
check("runs on to the side", abs(s.points[s.entities[a].points[1]].x - 80)
      < 1e-3)
n = len(s.entities)
ed.set_tool("split")
top = next(e for e in sides if all(abs(s.points[q].y - 50) < 1e-6
                                   for q in s.entities[e].points))
s.add_line((30, 40), (30, 60))
ed.render()
click(32, 50)
check("split at the crossing", len(s.entities) == n + 2)
win._tool_button("polygon")
check("Polygon opens its box", type(ed.form).__name__ == "PolygonForm"
      and ed.tool == "polygon")
ed.form.outside.setChecked(True)
ed.form.sides.edit.setText("8")
n = len(s.entities)
click(150, 25)
click(160, 25)
check("an octagon, 10 to the flat", len(s.entities) == n + 9 and abs(
    max(s.points[q].x for e in s.entities.values() if e.kind == "line"
        for q in e.points) - 160) < 1e-3)
ed.form.reject()
check("Done puts the tool away", ed.tool == "select" and ed.form is None)

print("A dimension clicked while drawing is the size")
s, sides, hole = fresh()
ed.set_tool("circle")
click(120, 25)
ed._on_move(125, 25, NONE)
pump()
click(*label(dim(s, "diameter")))
check("its name is in the field", ed.live.values()[0]
      == dim(s, "diameter").name, ed.live.values())
ed._commit_live()
pump()
made = max(s.entities.values(), key=lambda e: e.id)
check("the circle is that size", abs(made.radius - 3) < 1e-3, made.radius)
c = max((c for c in s.constraints.values() if c.kind == "diameter"),
        key=lambda c: c.id)
check("and stays it", c.expression == dim(s, "diameter").name, c.expression)

print()
print("FAILED: %s" % ", ".join(FAILS) if FAILS else "All passed")
os._exit(1 if FAILS else 0)
