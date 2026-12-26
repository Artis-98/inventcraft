"""Trim, Extend and Offset where Inventor goes further than what is drawn:
a line that would cross if it ran on is a limit too, when nothing else is,
and a rounded corner offset in past its radius comes out sharp.  The numbers
are the ones Inventor 2027 gives for the same sketches."""

import math
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402,F401

from inventcraft.core import sketchedit, trim                      # noqa: E402
from inventcraft.core.sketch import Entity, Sketch, SketchPlane    # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if extra and not cond else ""))
    if not cond:
        FAILS.append(name)


def drawn(*lines):
    s = Sketch(SketchPlane(), "s")
    return (s,) + tuple(s.add_line(*q) for q in lines)


def ends(s, eid):
    return [(round(s.points[p].x, 3) + 0.0, round(s.points[p].y, 3) + 0.0)
            for p in s.entities[eid].points]


print("- trim")
s, a, _b = drawn(((0, 0), (60, 0)), ((20, 8), (20, 25)))
lit = trim.piece(s, a, (45, 0))
check("what would go lights up", abs(lit[0][0] - 20) < 1e-6, lit)
trim.trim(s, a, (45, 0))
check("a line stops where another would cross it", a in s.entities
      and ends(s, a) == [(0, 0), (20, 0)])
s, a, _b, _c = drawn(((0, 0), (60, 0)), ((20, -10), (20, 10)),
                     ((35, 8), (35, 25)))
trim.trim(s, a, (50, 0))
check("one that does cross comes first", ends(s, a) == [(0, 0), (20, 0)],
      ends(s, a))
s, _b = drawn(((-10, 0), (5, 0)))
c = s.add_circle((30, 0), 20)
trim.trim(s, c, (30, 20))
check("a circle too", c in s.entities and s.entities[c].kind == "arc"
      and sorted(ends(s, c)[1:]) == [(10, 0), (50, 0)])
s, a, _b, _c = drawn(((0, 0), (60, 0)), ((20, -9), (20, 9)),
                     ((40, -9), (40, 9)))
trim.trim(s, a, (30, 0))
check("the pieces either side of a gap are free of each other",
      not any(k.kind == "collinear" for k in s.constraints.values()))

print("- trim, with a dimension on the length")


def cut(before=None, dim="distance", at=(45, 0), value=60, text=""):
    s, a, b = drawn(((0, 0), (60, 0)), ((20, -20), (20, 20)))
    s.add_constraint(dim, points=list(s.entities[a].points), value=value,
                     expression=text)
    if before:
        before(s, a, b)
    try:
        trim.trim(s, a, at, {"wide": 60.0})
        said = ""
    except ValueError as exc:
        said = str(exc)
    return s, a, b, said


def hold(s, a, *_b):
    s.points[s.entities[a].points[0]].fixed = True


def hold_all(s, a, b):
    for p in list(s.points.values()):
        p.fixed = p.id != s.entities[a].points[1]


for dim, text in (("distance", ""), ("distance_x", "wide")):
    s, a, b, _said = cut(dim=dim, text=text)
    check("it stays, and the other end moves out (%s)" % dim,
          ends(s, a) == [(-40, 0), (20, 0)] and len(s.constraints) == 2
          and ends(s, b) == [(20, -20), (20, 20)], (ends(s, a), ends(s, b)))
s, a, b, _said = cut(at=(5, 0))
check("from the start too", ends(s, a) == [(20, 0), (80, 0)], ends(s, a))
s, a, b, _said = cut(hold)
check("with that end held, what it was cut at moves",
      ends(s, a) == [(0, 0), (60, 0)] and ends(s, b)[0][0] == 60,
      (ends(s, a), ends(s, b)))
s, a, b, said = cut(hold_all)
check("with both held it is refused, and nothing is lost",
      "dimension" in said and ends(s, a) == [(0, 0), (60, 0)]
      and len(s.constraints) == 1, (said, ends(s, a)))
s = Sketch(SketchPlane(), "s")
sides = s.add_rectangle((0, 0), (60, 30))
s.add_line((20, -10), (20, 40))
bottom = next(e for e in sides if all(y == 0 for _x, y in ends(s, e)))
s.add_constraint("distance", points=list(s.entities[bottom].points), value=60)
count = len(s.constraints)
trim.trim(s, bottom, (45, 0))
s.solve()
check("a side's stays on the corners and nothing moves",
      sorted(ends(s, bottom)) == [(0, 0), (20, 0)]
      and any(c.kind == "distance" for c in s.constraints.values())
      and max(p.x for p in s.points.values()) == 60, ends(s, bottom))
s, a, _b, _c = drawn(((0, 0), (60, 0)), ((20, -9), (20, 9)),
                     ((40, -9), (40, 9)))
s.add_constraint("distance", points=list(s.entities[a].points), value=60)
trim.trim(s, a, (30, 0))
s.solve()
check("and so does one across a gap", ends(s, a) == [(0, 0), (20, 0)]
      and any(c.kind == "distance" for c in s.constraints.values()),
      ends(s, a))

print("- extend")
s, a, _b, _c = drawn(((0, 0), (30, 0)), ((40, 8), (40, 25)),
                     ((55, -20), (55, 20)))
sketchedit.extend(s, a, (25, 0))
check("past where a line would be, to one that is there",
      ends(s, a)[1] == (55, 0), ends(s, a))
s, a, _b = drawn(((0, 0), (30, 0)), ((50, 8), (50, 25)))
sketchedit.extend(s, a, (25, 0))
check("and to where it would be with nothing there", ends(s, a)[1] == (50, 0),
      ends(s, a))
s, a = drawn(((0, 0), (10, 0)))
s.add_arc((40, 5), 10, 0.0, math.pi)
sketchedit.extend(s, a, (8, 0))
check("to an arc run on round its circle",
      abs(ends(s, a)[1][0] - 31.34) < 0.01, ends(s, a))
s, a, _b = drawn(((0, 0), (30, 0)), ((50, -20), (50, 20)))
s.add_constraint("distance", points=list(s.entities[a].points), value=30)
try:
    sketchedit.extend(s, a, (25, 0))
    refused = False
except ValueError:
    refused = True
check("not with a dimension on it, which stays", refused
      and ends(s, a)[1] == (30, 0) and len(s.constraints) == 1)

print("- offset")
s = Sketch(SketchPlane(), "s")
p = [s.add_point(*t) for t in ((10, 10), (55, 10), (60, 15), (60, 40),
                               (10, 40))]
centre = s.add_point(55, 15)
first = s.add_line_ids(p[0], p[1])
for i, j in ((2, 3), (3, 4), (4, 0)):
    s.add_line_ids(p[i], p[j])
arc = s._new_id()
s.entities[arc] = Entity(arc, "arc", [centre, p[1], p[2]], radius=5.0)
chain, closed = s.offset_chain(first)
gap = s.offset_distance(chain, (30, 13))
made = s.add_offset(chain, closed, gap)
check("a rounded corner stays round inside its radius",
      made is not None and len(made["pairs"]) == 5)
made = s.add_offset(chain, closed, s.offset_distance(chain, (30, 18)))
corners = {q for _e, n in made["pairs"] for q in ends(s, n)} if made else None
check("and is a sharp one past it",
      corners == {(18, 18), (52, 18), (52, 32), (18, 32)}, corners)
check("which solves as it stands", s.solve() and made is not None
      and corners == {q for _e, n in made["pairs"] for q in ends(s, n)},
      s.solve_message)
s = Sketch(SketchPlane(), "s")
ids = s.add_slot((0, 0), (40, 0), 10) if hasattr(s, "add_slot") else []
if ids:
    chain, closed = s.offset_chain(ids[0])
    way = 6 if s.offset_distance(chain, (20, 0)) > 0 else -6
    check("a slot offset in past its ends is refused still",
          s.offset_layout(chain, closed, way) is None)

print("all passed" if not FAILS else "%d failed: %s" % (len(FAILS), FAILS))
sys.exit(1 if FAILS else 0)
