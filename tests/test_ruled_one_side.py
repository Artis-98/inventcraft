"""Ruled strips along a rim all go from the same face.

On a block with rounded corners some went up from the lid and some sideways
from the wall, with gaps between them.  A plain block is as it always was,
for one edge, two and four, and so is a step saved by 0.6.8 or before.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402,F401

from inventcraft.core import kernel as k, surfaces as s  # noqa: E402
from inventcraft.core import surfacefeatures as sf  # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + ("  " + ascii(extra) if extra != "" and not cond else ""))
    if not cond:
        FAILS.append(name)


def rim(shape, z):
    return [e for e in k.edges(shape)
            if abs(k.bounding_box(e)[2] - z) < 0.01
            and abs(k.bounding_box(e)[5] - z) < 0.01]


def size(shape):
    return [round(c, 4) for c in k.exact_bounding_box(shape)]


print("a plain block, 100 x 60 x 40, by 10")
box = k.box(100, 60, 40)
top = sorted(rim(box, 40), key=lambda e: tuple(k.shape_centre(e)[:2]))
for kind, high, area4 in (("normal", 40, 3600), ("tangent", 50, 3200)):
    for n in (1, 2, 4):
        for pick in (top[:n], top[:n][::-1]):
            made = s.ruled(box, pick, 10, kind)
            check("%s, %d edge(s): the same way" % (kind, n),
                  size(made)[5] == high, size(made))
            check("%s, %d edge(s): as in 0.6.8" % (kind, n),
                  k.surface_area(made) == k.surface_area(
                      s.ruled(box, pick, 10, kind, whole=False)))
    check("%s, all four: closed at the corners" % kind,
          abs(k.surface_area(made) - area4) < 1e-6
          and len(s.free_edges(made)) == 8, k.surface_area(made))
walls = {}
for e in top:
    walls[e] = next(f for f in s.faces_of_edge(box, e)
                    if k.shape_centre(f)[2] < 39)
lid = next(f for f in s.faces_of_edge(box, top[0])
           if k.shape_centre(f)[2] > 39)
check("told to go from the lid: up", size(s.ruled(
    box, top, 10, "normal", faces=[lid] * 4))[5] == 50)
check("told to go from the walls: sideways", size(s.ruled(
    box, top, 10, "normal", faces=[walls[e] for e in top]))[0] == -10)

print("rounded corners")
block = k.fillet(box, [e for e in k.edges(box)
                       if abs(k.edge_length(e) - 40) < 1e-6], 10)
top = rim(block, 40)
for kind in ("normal", "tangent"):
    for pick in (top, top[::-1]):
        made = s.ruled(block, pick, 10, kind)
        b = size(made)
        check(kind + ": one band, no gap", len(s.free_edges(made)) == 16
              and k.is_valid(made), len(s.free_edges(made)))
        check(kind + ": all one way", (b[5] == 50) != (b[0] == -10), b)

print("files from before")
new = sf.RuledFeature().to_dict()
check("a new step says it is new", new.get("whole") is True)
new.pop("whole")
back = sf.RuledFeature.from_dict(new)
check("an old one is not", back.whole is False
      and "whole" not in back.to_dict())

print("FAILED: %s" % FAILS if FAILS else "ALL PASSED")
sys.exit(1 if FAILS else 0)
