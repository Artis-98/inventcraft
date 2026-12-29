"""A thin wall round a region with holes has a wall round each hole.

Off the origin the wall round a round hole was missing, and with a square
hole the whole region was filled, neither with a word."""
import math
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import harness  # noqa: E402,F401

from inventcraft.core import features as F, kernel, sketch  # noqa: E402
from inventcraft.core.document import Document  # noqa: E402

FAILS = []
T = 0.4


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + ascii(extra)) if extra != "" and not cond else ""),
          flush=True)
    if not cond:
        FAILS.append(name)


def grown(kind, size, by):
    return math.pi * (size + by) ** 2 if kind == "round" \
        else 4 * (size + by) ** 2


def plate(plane, holes, **fields):
    doc = Document()
    drawn = F.SketchFeature()
    drawn.sketch = sketch.Sketch(sketch.SketchPlane(*plane), "s")
    drawn.sketch.add_rectangle((-20, -10), (20, 10))
    for kind, (x, y), size in holes:
        if kind == "round":
            drawn.sketch.add_circle((x, y), size)
        else:
            drawn.sketch.add_rectangle((x - size, y - size),
                                       (x + size, y + size))
    doc.add_feature(drawn)
    made = F.ExtrudeFeature()
    made.sketch_id, made.distance = drawn.id, "10"
    for key, value in fields.items():
        assert hasattr(made, key), key
        setattr(made, key, value)
    doc.add_feature(made)
    doc.rebuild()
    return made.error, kernel.volume(doc.shape) if doc.shape else 0.0


PLANES = {"on the origin": ((0, 0, 0), (0, 0, 1), (1, 0, 0)),
          "beside it": ((5, 6, 0), (0, 0, 1), (1, 0, 0)),
          "upright": ((5, 6, 7), (0, -1, 0), (1, 0, 0)),
          "sloping": ((5, 6, 7), (0.6, 0, 0.8), (0, 1, 0))}
HOLES = {"a round hole": [("round", (0, 0), 3)],
         "a square hole": [("square", (0, 0), 3)],
         "one of each": [("round", (-9, 1), 4), ("square", (9, -2), 3)]}
for where, plane in PLANES.items():
    for what, holes in HOLES.items():
        for side, out, inn in (("one", 0, -T), ("other", T, 0),
                               ("middle", T / 2, -T / 2)):
            want = (40 + 2 * out) * (20 + 2 * out) \
                - (40 + 2 * inn) * (20 + 2 * inn) \
                + sum(grown(k, s, -inn) - grown(k, s, -out)
                      for k, _c, s in holes)
            error, got = plate(plane, holes, thin=True, thickness=str(T),
                               thin_side=side)
            check("%s, %s, %s" % (what, where, side),
                  not error and abs(got - 10 * want) < 1e-3 * want,
                  (error, got, 10 * want))
# an outline going in and out, whose shrinking with sharp corners the kernel
# gives up on: that is not the same as nothing being left of it
at = [(15, 0), (13, 11), (2, 14), (-11, 19), (-11, 4), (-19, -7), (-12, -21),
      (4, -23), (9, -8)]
doc = Document()
drawn = F.SketchFeature()
drawn.sketch = sketch.Sketch(sketch.SketchPlane(*PLANES["upright"]), "s")
for a, b in zip(at, at[1:] + at[:1]):
    drawn.sketch.add_line(a, b)
face = kernel.faces(kernel.sketch_profile(drawn.sketch))[0]
round_it = sum(math.dist(a, b) for a, b in zip(at, at[1:] + at[:1]))
for t in (0.2, 0.8, 2.0):
    wall = abs(kernel.face_area(kernel.thin_region(face, t, "one")))
    check("a wall %g in a crooked outline" % t, 0.85 * round_it * t < wall
          < 1.02 * round_it * t, (wall, round_it * t))
error, got = plate(PLANES["upright"], HOLES["a square hole"], fit="0.4")
want = 10 * (39.2 * 19.2 - 6.8 ** 2)
check("a fit round a square hole", not error and abs(got - want) < 0.1,
      (error, got, want))
sys.exit(1 if FAILS else 0)
