"""Extended round a cylinder, a ball or a ring by 9, a surface is 9 longer.

It was the distance straight across that was made 9: 11.2 along a radius of
5, and at 10 the surface went right round.
"""
import math
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402,F401

from OCP.BRepPrimAPI import (BRepPrimAPI_MakeCylinder,  # noqa: E402
                             BRepPrimAPI_MakeSphere, BRepPrimAPI_MakeTorus)
from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt  # noqa: E402

from inventcraft.core import kernel as k, surfaces as s  # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + ("  " + ascii(extra) if extra != "" and not cond else ""))
    if not cond:
        FAILS.append(name)


up = gp_Ax2(gp_Pnt(0, 0, 0), gp_Dir(0, 0, 1))


def skin(solid):
    return s.quilt([max(k.faces(solid), key=lambda f: (
        k.face_normal(f) is None, k.surface_area(f)))])


tube = skin(BRepPrimAPI_MakeCylinder(up, 5, 20, 1.5).Shape())
for by in (1, 3, 9, 12):
    for e in s.free_edges(tube):
        grew = k.surface_area(s.extend(tube, [e], by)) - k.surface_area(tube)
        want = by * k.edge_length(e)
        check("a tube of radius 5, by %g" % by, abs(grew - want) < 1e-3,
              (grew, want))
ball = skin(BRepPrimAPI_MakeSphere(up, 20, -0.5, 0.5, 2.0).Shape())
high = 20.0 * 20.0 * 2.0 * (math.sin(0.5 + 9 / 20) - math.sin(0.5))
wide = 20.0 * 9.0 * 2 * math.sin(0.5)
for e in s.free_edges(ball):
    grew = k.surface_area(s.extend(ball, [e], 9)) - k.surface_area(ball)
    check("a ball of radius 20, by 9", min(abs(grew - high),
                                           abs(grew - wide)) < 1e-2,
          (grew, high, wide))
both = s.extend(ball, s.free_edges(ball), 9)
check("a ball, all four edges", k.is_valid(both)
      and len(s.free_edges(both)) == 4, len(s.free_edges(both)))
ring = skin(BRepPrimAPI_MakeTorus(up, 30, 8, 0.0, 1.5, 2.0).Shape())
outer = max(s.free_edges(ring), key=k.edge_length)
grew = k.surface_area(s.extend(ring, [outer], 9)) - k.surface_area(ring)
want = 2.0 * 8 * (30 * 9 / 8 + 8 * math.sin(9 / 8))
check("a ring, round its tube by 9", abs(grew - want) < 1e-2, (grew, want))
round_ = s.extend(tube, s.free_edges(tube), 500)
check("never past itself", k.surface_area(round_) < 2 * math.pi * 5 * 1021,
      k.surface_area(round_))
print("a step from before")
e = max(s.free_edges(tube), key=k.edge_length)
grew = k.surface_area(s.extend(tube, [e], 3, False)) - k.surface_area(tube)
check("builds as it did", abs(grew - 60) > 0.5 or grew < 1e-9, grew)

print("FAILED: %s" % FAILS if FAILS else "ALL PASSED")
sys.exit(1 if FAILS else 0)
