"""A work plane whose own plane is gone says it goes by XY."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import harness  # noqa: E402,F401

from inventcraft.core import features as F  # noqa: E402
from inventcraft.core.document import Document  # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + ascii(extra)) if extra != "" and not cond else ""),
          flush=True)
    if not cond:
        FAILS.append(name)


doc = Document()
plane = F.WorkPlaneFeature(base="Work Plane9", offset="5")
doc.add_feature(plane)
doc.rebuild()
check("a work plane whose plane is gone says so", any(
    "Work Plane9" in w and "XY" in w for w in doc.last_report.warnings),
    doc.last_report.warnings)
check("and is still there, for an old part", not plane.error
      and plane.name in doc.planes)
plane.base = "XZ"
doc.rebuild()
check("with one it says nothing", not doc.last_report.warnings,
      doc.last_report.warnings)
sys.exit(1 if FAILS else 0)
