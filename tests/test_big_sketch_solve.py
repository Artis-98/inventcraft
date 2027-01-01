"""A big sketch is solved part by part: the same answer as all at once."""
import os
import random
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from inventcraft.core import lstsq                            # noqa: E402
from inventcraft.core.sketch import Sketch                    # noqa: E402


def plan(pieces, seed=5):
    """Loose rectangles, some squared up, some with a size, some fixed."""
    rnd = random.Random(seed)
    sk = Sketch(name="plan")
    for i in range(pieces):
        x, y = 50.0 * (i % 20), 50.0 * (i // 20)
        pts = [sk.add_point(x + a + rnd.uniform(-1, 1),
                            y + b + rnd.uniform(-1, 1),
                            i % 7 == 0 and k == 0)
               for k, (a, b) in enumerate(
                   ((0, 0), (30, 0), (30, 20), (0, 20)))]
        lines = [sk.add_line_ids(pts[k], pts[(k + 1) % 4]) for k in range(4)]
        if i % 3:
            sk.add_constraint("horizontal", entities=[lines[0]])
            sk.add_constraint("parallel", entities=[lines[0], lines[2]])
        if i % 3 == 2:
            sk.add_constraint("perpendicular", entities=[lines[0], lines[1]])
            sk.add_constraint("distance", points=pts[:2], value=33.0)
        if i % 5 == 0:
            sk.add_circle((x + 10, y + 10), 3.0)
    return sk


def found(sk):
    return {"dof": sk.dof, "points": sk.free_points, "radii": sk.free_radii,
            "turn": sk.free_turn, "said": sk.solve_message,
            "ways": {p: len(w) for p, w in sk.free_motion.items()}}


def same_way(a, b):
    return abs(abs(a[0] * b[0] + a[1] * b[1]) - 1) < 1e-6


many = lstsq.MANY
try:
    a, b = plan(60), plan(60)
    lstsq.MANY = 10 ** 9
    assert a.solve()
    lstsq.MANY = many
    assert len(b.points) * 2 > many
    assert b.solve()
finally:
    lstsq.MANY = many
assert found(a) == found(b), (found(a), found(b))
far = max(max(abs(p.x - b.points[i].x), abs(p.y - b.points[i].y))
          for i, p in a.points.items())
assert far < 1e-6, far
one = [(i, w) for i, w in a.free_motion.items() if len(w) == 1]
assert one and all(same_way(w[0], b.free_motion[i][0]) for i, w in one)

# each constraint asked on its own, nothing moved
c = plan(6)
where = {i: (p.x, p.y) for i, p in c.points.items()}
off = c.errors()
assert set(off) == set(c.constraints) and max(off.values()) > 0.01
assert where == {i: (p.x, p.y) for i, p in c.points.items()}
assert c.solve() and max(c.errors().values()) < 1e-6

# a floor plan's worth of lines: minutes, all at once
big = plan(1000)
start = time.time()
assert big.solve()
took = time.time() - start
assert took < 30, took
bare = Sketch(name="bare")
for i in range(3000):
    bare.add_line_ids(bare.add_point(i, 0.0), bare.add_point(i, 5.0))
assert bare.solve() and bare.dof == 12000
assert len(bare.free_points) == len(bare.points)
print("PASS: big sketch part by part, 1000 pieces in %.1f s" % took)
