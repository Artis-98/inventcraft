"""What moves when a constraint or a dimension is put on a sketch: the first
thing picked stays, and the second comes to it whole, as in Inventor.  The
numbers are the ones Inventor 2027 gives for the same sketches."""

import math
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402,F401

os.environ.setdefault("INVENTCRAFT_SETTINGS_ORG", "IITEG-tests")

from PySide6 import QtWidgets                                      # noqa: E402

from inventcraft.ui.main_window import MainWindow                  # noqa: E402

FAILS = []
app = QtWidgets.QApplication(sys.argv)
win = MainWindow()
win.resize(1200, 800)
win.show()
app.processEvents()
ed = win.editor
said = []
ed._complain = said.append


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if extra and not cond else ""))
    if not cond:
        FAILS.append(name)


def fresh():
    if ed.active:
        win.finish_sketch()
    win.new_document()
    win.start_sketch_on_plane("XY")
    ed.autoscale = False
    del said[:]
    return ed.sketch


def line(ax, ay, bx, by):
    return ed.sketch.add_line((ax, ay), (bx, by))


def circle(x, y, r):
    return ed.sketch.add_circle((x, y), r)


def put(kind, points=(), entities=()):
    ed.selected_points, ed.selected_entities = list(points), list(entities)
    ed.apply_constraint(kind)


def where(eid):
    e = ed.sketch.entities[eid]
    out = [c for p in e.points for c in (ed.sketch.points[p].x,
                                         ed.sketch.points[p].y)]
    return out + ([e.radius] if e.kind in ("circle", "arc") else [])


def at(name, eid, *wanted):
    got = where(eid)[:len(wanted)]
    check(name, all(abs(a - b) < 0.01 for a, b in zip(got, wanted)),
          [round(v, 3) for v in got])


def ends(eid):
    return ed.sketch.entities[eid].points


def kinds():
    return sorted(c.kind for c in ed.sketch.constraints.values())


print("- the first stays and the second comes to it")
fresh()
a = line(10, 10, 50, 20)
put("horizontal", entities=[a])
at("a line made level turns about its middle", a, 9.38, 15, 50.62, 15)

fresh()
a, b = line(10, 10, 50, 10), line(10, 30, 70, 30)
put("equal", entities=[a, b])
at("equal leaves the first", a, 10, 10, 50, 10)
at("and gives the second its length", b, 10, 30, 50, 30)

for order in (0, 1):
    fresh()
    a, c = line(0, 0, 60, 0), circle(30, 20, 10)
    put("tangent", entities=[a, c][::-1] if order else [a, c])
    at("tangent leaves the line", a, 0, 0, 60, 0)
    at("and brings the circle to it, its size kept", c, 30, 10, 10)

fresh()
a, b = circle(0, 0, 30), circle(15, 0, 10)
put("tangent", entities=[a, b])
at("one circle inside another touches it from inside", b, 20, 0, 10)

fresh()
a, b = line(10, 10, 50, 10), line(60, 20, 90, 40)
put("coincident", points=[ends(a)[1], ends(b)[0]])
at("a point goes to the first one", a, 10, 10, 50, 10)

print("- symmetry of lines and of circles")
fresh()
m, a, b = line(0, -50, 0, 50), line(-30, 10, -40, 30), line(20, 15, 45, 30)
put("symmetric", entities=[a, b, m])
at("the first line stays", a, -30, 10, -40, 30)
at("the second is laid on its image", b, 28.98, 7.96, 42.02, 34.04)
put("symmetric", entities=[b, a, m])
check("and it goes on once", kinds() == ["symmetric"] and not said, kinds())
fresh()
m, a, b = line(0, -50, 0, 50), circle(-30, 10, 8), circle(20, 15, 5)
put("symmetric", entities=[a, b, m])
at("circles too, size and all", b, 30, 10, 8)

print("- what is refused")
fresh()
a = line(10, 10, 50, 10)
put("horizontal", entities=[a])
before = len(ed._undo_stack)
put("horizontal", entities=[a])
check("the same constraint twice", kinds() == ["horizontal"] and not said, kinds())
check("without a step to undo", len(ed._undo_stack) == before)
del said[:]
put("vertical", entities=[a])
check("vertical on a horizontal line", kinds() == ["horizontal"] and said,
      kinds())
at("which keeps its length", a, 10, 10, 50, 10)
p, q = ends(a)
ed._add_dimension("distance_x", [p, q], [], 40, "40")
del said[:]
check("the same dimension twice",
      ed._add_dimension("distance_x", [p, q], [], 40, "40") is None and said)

fresh()
s = ed.sketch
tri = [s.add_point(*t) for t in ((0, 0), (40, 0), (10, 30))]
for i in range(3):
    s.add_line_ids(tri[i], tri[(i + 1) % 3])
check("a triangle's two heights are not the same dimension",
      ed._add_dimension("distance_pl", [tri[2], tri[1], tri[0]], [], 30, "30")
      is not None
      and ed._add_dimension("distance_pl", [tri[0], tri[2], tri[1]], [], 28,
                            "28") is not None, said)

print("- dimensions")
fresh()
sides = ed.sketch.add_rectangle((10, 10), (60, 40))
ed.solve()
p, q = ends(sides[0])
ed._add_dimension("distance_x", [p, q], [], 50, "70")
at("a width moves the far side", sides[0], 10, 10, 80, 10)
at("and nothing else", sides[2], 80, 40, 10, 40)
fresh()
sides = ed.sketch.add_rectangle((-30, -20), (30, 20))
mid = ed.sketch.add_centre_mark(sides)
ed.sketch.add_constraint("coincident", points=[
    mid, ed.sketch.ensure_origin_point()])
p, q = ends(sides[0])
ed._add_dimension("distance_x", [p, q], [], 60, "100")
at("a rectangle held by its middle keeps its height", sides[0],
   -50, -20, 50, -20)
fresh()
arc = ed.sketch.add_arc((0, 0), 10, 0.0, math.pi / 2)
ed._pending = [("entity", arc)]
target = ed._dimension_target()
ed._pending = []
check("an arc is given its radius", bool(target)
      and target["kind"] == "radius" and abs(target["current"] - 10) < 1e-9,
      target)

print("- an arc slot stays one")
s = fresh()
ids = s.add_arc_slot((0, 0), 30, 0.0, math.pi / 2, 10)
ed.solve()
check("its ends are held tangent", kinds().count("tangent") == 4, kinds())
cid = s.add_constraint("radius", entities=[ids[2]], value=8)
check("a new width is met", s.settle(cid), s.solve_message)
check("by both sides alike", abs(where(ids[0])[-1] - 38) < 0.01
      and abs(where(ids[1])[-1] - 22) < 0.01,
      (where(ids[0])[-1], where(ids[1])[-1]))

print("all passed" if not FAILS else "%d failed: %s" % (len(FAILS), FAILS))
sys.stdout.flush()
os._exit(1 if FAILS else 0)
