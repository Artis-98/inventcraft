"""Points put on a face stay where they were put when the part grows.

A side face's own zero is one of its corners. A hole in it slid sideways
when the plate grew on that side; on the top it stayed.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import harness  # noqa: E402,F401

from inventcraft.core import kernel                                     # noqa: E402
from inventcraft.core.document import Document                          # noqa: E402
from inventcraft.core.features import (ExtrudeFeature, SketchFeature,   # noqa: E402
                                       plane_from_face)
from inventcraft.core.naming import RefSet                              # noqa: E402
from inventcraft.core.sketch import Sketch, SketchPlane                 # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if extra != "" and not cond else ""))
    if not cond:
        FAILS.append(name)


def outline(x0, y0, x1, y1):
    sketch = Sketch(SketchPlane(), "S")
    sketch.add_rectangle((x0, y0), (x1, y1))
    return sketch


def put(side, line=False):
    """A plate 50 x 30 x 10 and a sketch on the face that looks ``side``,
    a point in its middle, or a line through it."""
    doc = Document()
    base = SketchFeature(name="S")
    base.sketch = outline(0, 0, 50, 30)
    doc.add_feature(base)
    plate = ExtrudeFeature(name="Plate")
    plate.sketch_id, plate.distance = base.id, "10"
    doc.add_feature(plate)
    doc.rebuild()
    face = max(kernel.faces(doc.shape), key=lambda f: sum(
        a * b for a, b in zip(kernel.shape_centre(f), side)))
    refs = RefSet()
    refs.capture_from(doc.shape, "face", [face])
    on = SketchFeature(name="On")
    on.sketch = Sketch(plane_from_face(face), "On")
    on.face_ref = refs.refs[0]
    u, v = on.sketch.plane.to_2d(kernel.shape_centre(face))
    if line:
        on.sketch.add_line((u, v), (u + 2, v))
    else:
        on.sketch.add_point(u, v)
    doc.add_feature(on)
    doc.rebuild()
    return doc, base, on


def where(on):
    p = next(p for p in on.sketch.points.values() if not p.origin)
    return on.sketch.plane.to_3d(p.x, p.y)


def near(a, b):
    return max(abs(p - q) for p, q in zip(a, b)) < 1e-6


print("the plate grows on one side after the other")
for side in ((0, 1, 0), (0, -1, 0), (1, 0, 0), (-1, 0, 0), (0, 0, 1)):
    for what, size in (("right", (0, 0, 80, 30)), ("left", (-30, 0, 50, 30)),
                       ("front", (0, -20, 50, 30))):
        doc, base, on = put(side)
        was = where(on)
        base.sketch = outline(*size)
        doc.rebuild()
        now, along = where(on), [k for k in range(3) if not side[k]]
        check("on %s, grown %s" % (side, what),
              near([was[k] for k in along], [now[k] for k in along]),
              (was, now))
        path_free = Document()
        path_free.load_dict(doc.to_dict())
        path_free.rebuild()
        check("  and the same from its file", near(now, where(
            next(f for f in path_free.features if f.name == "On"))))
        base.sketch = outline(0, 0, 50, 30)
        doc.rebuild()
        check("  and back", near(was, where(on)), (was, where(on)))

print("a sketch with lines in it goes with its face as before")
doc, base, on = put((0, 1, 0), line=True)
p = next(p for p in on.sketch.points.values() if not p.origin)
was = (p.x, p.y)
base.sketch = outline(0, 0, 80, 30)
doc.rebuild()
check("its numbers are left alone", abs(p.x - was[0]) < 1e-9
      and abs(p.y - was[1]) < 1e-9, (was, p))

print("FAILED: %s" % FAILS if FAILS else "ALL PASSED")
sys.stdout.flush()
os._exit(1 if FAILS else 0)
