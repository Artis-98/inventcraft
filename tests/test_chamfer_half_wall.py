"""A chamfer half a wall wide, against what Inventor 2027 makes of a
60 x 40 x 20 block."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402,F401

from inventcraft.core import kernel  # noqa: E402
from inventcraft.core import features as F  # noqa: E402
from inventcraft.core.document import Document  # noqa: E402
from inventcraft.core.naming import RefSet  # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if extra != "" and not cond else ""))
    if not cond:
        FAILS.append(name)


def block(doc=None):
    doc = doc or Document()
    made = F.PrimitiveFeature()
    made.kind, made.a, made.b, made.c = "box", "60", "40", "20"
    doc.add_feature(made)
    doc.rebuild()
    x, y, z = kernel.bounding_box(doc.shape)[:3]
    made.origin = tuple(str(round(-v, 6)) for v in (x, y, z))
    doc.rebuild()
    return doc


def refs(doc, kind, test):
    out = RefSet()
    pool = kernel.edges if kind == "edge" else kernel.faces
    out.capture_from(doc.shape, kind, [s for s in pool(doc.shape)
                                       if test(s)])
    return out


def add(doc, made, **fields):
    for key, value in fields.items():
        assert hasattr(made, key), key
        setattr(made, key, value)
    doc.add_feature(made)
    doc.rebuild()
    return made


def upright(edge):
    a, b = kernel.edge_ends(edge)
    return abs(a[2] - b[2]) > 1


print("a chamfer half the wall wide")
doc = block()
made = add(doc, F.ChamferFeature(), distance="20",
           refs=refs(doc, "edge", upright))
check("is made", not made.error and abs(kernel.volume(doc.shape) - 32000) < 1,
      (made.error, kernel.volume(doc.shape)))

doc = block()
made = add(doc, F.ChamferFeature(), distance="20.5",
           refs=refs(doc, "edge", upright))
check("one wider than that is still refused", bool(made.error), made.error)

print()
print("FAILED: %s" % FAILS if FAILS else "all passed")
sys.stdout.flush()
os._exit(1 if FAILS else 0)
