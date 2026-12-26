"""A big sketch's Jacobian is worked out with many unknowns nudged at once.
It must be the very same as nudging them one at a time, for every kind of
constraint, with and without a drag or something held."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import numpy as np                                               # noqa: E402

from inventcraft.core import lstsq, settle                       # noqa: E402
from inventcraft.core.sketch import Sketch                       # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if extra and not cond else ""))
    if not cond:
        FAILS.append(name)


def everything():
    """One sketch with every kind of constraint on it."""
    s = Sketch()
    line = [s.add_line((i * 20.0, (i % 3) * 7.0), (i * 20.0 + 13.0,
                                                   i % 5 * 4.0 + 9.0))
            for i in range(24)]
    ring = [s.add_circle((i * 25.0, 80.0 + i % 4), 4.0 + i % 3)
            for i in range(10)]
    arc = [s.add_arc((i * 30.0, 120.0), 8.0, 0.2, 2.0 + 0.1 * i)
           for i in range(4)]
    ends = lambda e: s.entities[e].points                       # noqa: E731
    add = s.add_constraint
    add("coincident", points=[ends(line[0])[1], ends(line[1])[0]])
    add("horizontal", entities=[line[1]])
    add("vertical", points=[ends(line[2])[0], ends(line[3])[1]])
    add("parallel", entities=[line[3], line[4]])
    add("perpendicular", entities=[line[4], line[5]])
    add("collinear", entities=[line[6], line[7]])
    add("equal", entities=[line[7], line[8]])
    add("equal", entities=[ring[0], ring[1]])
    add("concentric", entities=[ring[1], ring[2]])
    add("tangent", entities=[line[9], ring[3]])
    add("tangent", entities=[ring[4], ring[5]])
    add("distance", points=list(ends(line[10])), value=21.0)
    add("distance_x", points=list(ends(line[11])), value=11.0)
    add("distance_y", points=list(ends(line[12])), value=8.0)
    add("distance_pl", points=[ends(line[13])[0]] + list(ends(line[14])),
        value=6.0)
    add("radius", entities=[arc[0]], value=9.0)
    add("diameter", entities=[ring[6]], value=9.0)
    add("radial_gap", entities=[ring[2], ring[1]], value=1.0)
    add("point_on", points=[ends(line[15])[0]], entities=[ring[7]])
    add("point_on", points=[ends(line[15])[1]], entities=[line[16]])
    add("midpoint", points=[ends(line[17])[0]], entities=[line[18]])
    add("angle", entities=[line[19], line[20]], value=40.0)
    add("angle", entities=[line[21]], value=10.0)
    add("symmetric", points=[ends(line[21])[0], ends(line[22])[0]],
        entities=[line[23]])
    add("offset", entities=[line[0], line[2], line[5], line[9]], value=1.0)
    add("symmetric", entities=[ring[8], ring[9], line[23]])
    s.points[ends(line[0])[0]].fixed = True
    return s, line


def both(s):
    """The Jacobian both ways: (bunched, one at a time, bunches)."""
    s._follow = None
    layout, x = s._variable_map()
    fn = s._residual_builder(s._index(layout), {})
    reach = []
    r = fn(x, reach)
    check("every residual says what it looks at", len(reach) == len(r),
          (len(reach), len(r)))
    sparse = lstsq.Sparsity(reach, len(x))
    return (lstsq.jacobian(fn, x, r, sparse), lstsq.jacobian(fn, x, r),
            len(sparse.bunches), len(x))


print("the same numbers")
sketch, lines = everything()
kinds = {c.kind for c in sketch.constraints.values()}
check("every kind is there", len(kinds) == 21, sorted(kinds))
fast, slow, bunches, n = both(sketch)
check("bit for bit", np.array_equal(fast, slow), np.abs(fast - slow).max())
check("in far fewer goes", bunches * 4 < n, (bunches, n))

print("with things held, as when a constraint is put on")
stay = set(sketch.entities[lines[3]].points)
for shape in settle.SHAPES:
    sketch._held = settle.Held(sketch, stay, shape, {lines[4]},
                               {sketch.entities[lines[5]].points[0]},
                               {sketch.entities[lines[6]].points[0]})
    fast, slow, _b, _n = both(sketch)
    check("shape %r" % shape, np.array_equal(fast, slow))
sketch._held = None

print("and the same answer")
sparsity, answers = lstsq.Sparsity, []
for way in (sparsity, lambda rows, n: None):
    lstsq.Sparsity = way
    one, _lines = everything()
    one.solve(anchors={one.entities[_lines[12]].points[0]: (250.0, 5.0)})
    one.solve()
    answers.append(([(p.x, p.y) for p in one.points.values()], one.dof,
                    sorted(one.free_points)))
lstsq.Sparsity = sparsity
check("where everything is, and what is free", answers[0] == answers[1])

print("ALL PASS" if not FAILS else "%d FAILED: %s" % (len(FAILS), FAILS))
sys.exit(1 if FAILS else 0)
