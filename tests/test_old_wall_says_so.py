"""A part 0.6.9 saved, with a wall that version built wrong: it opens with
the body it had, and with the word that says so.

0.6.9 keeps the finished body in the file as well.  Taken as it was, the
step was never built, so nothing was said until the first change.
"""
import os
import shutil
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ["INVENTCRAFT_NO_WORKERS"] = "1"

import harness  # noqa: E402,F401

from inventcraft.core import kernel  # noqa: E402
from inventcraft.core.document import Document  # noqa: E402

OLD = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures",
                   "wall-0.6.9.icpart")
failures = []


def check(name, ok, said=""):
    print("  %s  %s  %s" % ("PASS" if ok else "FAIL", name, said))
    if not ok:
        failures.append(name)


def warned(doc):
    return any("older version" in w for w in doc.last_report.warnings)


path = shutil.copy(OLD, tempfile.mkdtemp())
doc = Document.load(path)
was = kernel.volume(doc.shape)
check("it opens with the body it had", abs(was - 17393.85) < 0.01, was)
check("and says so at once", warned(doc), doc.last_report.warnings)

doc.properties["Comments"] = "changed"
doc.save(path)
again = Document.load(path)
check("saved by this version the body is the same",
      abs(kernel.volume(again.shape) - was) < 1e-6)
check("and it still says so", warned(again), again.last_report.warnings)

wall = next(f for f in again.features if f.type_name == "extrude")
again.upgrade_wall(wall)
again.rebuild()
check("the step rebuilt, the wall is right",
      abs(kernel.volume(again.shape) - 3508.32) < 0.01,
      kernel.volume(again.shape))
again.save(path)
last = Document.load(path)
check("and there is nothing left to say", not last.last_report.warnings,
      last.last_report.warnings)
check("and it stays right", abs(kernel.volume(last.shape) - 3508.32) < 0.01)

print("\n%d failed" % len(failures))
sys.stdout.flush()
os._exit(1 if failures else 0)
