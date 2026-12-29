"""A hole beside the part says that, not to turn it round."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import harness  # noqa: E402,F401

from inventcraft.core import features as F  # noqa: E402
from inventcraft.core.document import Document  # noqa: E402
from inventcraft.core.sketch import Sketch, SketchPlane  # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + ascii(extra)) if extra != "" and not cond else ""),
          flush=True)
    if not cond:
        FAILS.append(name)


def said(at, height=0.0, **fields):
    doc = Document()
    doc.add_feature(F.PrimitiveFeature(kind="box", a="40", b="30", c="10"))
    doc.rebuild()
    f = F.SketchFeature()
    f.sketch = Sketch(SketchPlane((0, 0, height), (0, 0, 1), (1, 0, 0)), "S")
    for p in at:
        f.sketch.add_circle(p, 1.0)
    doc.add_feature(f)
    doc.add_feature(F.HoleFeature(sketch_id=f.id, diameter="5", **fields))
    doc.rebuild()
    return " ".join(w for w in doc.last_report.warnings if "nothing" in w)


BLIND = dict(through=False, depth="6")
check("through, beside the plate: said so",
      "beside the material" in said([(60, 15)]), said([(60, 15)]))
check("blind too", "beside the material" in said([(60, 15)], **BLIND),
      said([(60, 15)], **BLIND))
turned = said([(20, 15)], 10.0, flip=True, **BLIND)
check("over the plate, going away from it: turn it round",
      "other direction" in turned, turned)
check("one of two over it", "other direction"
      in said([(60, 15), (20, 15)], 10.0, flip=True, **BLIND))
check("a hole that cuts says nothing", said([(20, 15)]) == "")

sys.exit(1 if FAILS else 0)
