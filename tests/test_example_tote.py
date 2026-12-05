"""The shipped plywood tote example is whole: every panel the 12 mm ply
it is drawn for, so every tab sits flush in its slot and nothing stands
proud of the ends.  An end panel once went into the repository 6 mm thick
and the side tabs stuck out of the far end."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402,F401

from inventcraft.core import kernel  # noqa: E402
from inventcraft.core.assembly import AssemblyDocument  # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if extra and not cond else ""))
    if not cond:
        FAILS.append(name)


REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
asm = AssemblyDocument.load(os.path.join(REPO, "examples", "plywood-tote",
                                         "Tote.icasm"))
asm.rebuild()
print("the plywood tote")
thin = {}
for occ in asm.occurrences:
    box = kernel.bounding_box(occ.placed())
    thin[occ.label] = round(min(box[3] - box[0], box[4] - box[1],
                                box[5] - box[2]), 1)
check("every panel is 12 mm ply", set(thin.values()) == {12.0}, thin)
box = kernel.bounding_box(asm.shape)
size = [round(box[i + 3] - box[i], 1) for i in range(3)]
check("300 x 160 x 200: no tab stands proud of an end", size
      == [300.0, 160.0, 200.0], size)
ends = sorted(kernel.bounding_box(o.placed())[3] for o in asm.occurrences
              if o.label.startswith("End Panel"))
check("the far end's outer face is where the tabs finish",
      abs(ends[-1] - 300.0) < 0.01, ends)

print("FAILED: %s" % FAILS if FAILS else "ALL PASS")
sys.exit(1 if FAILS else 0)
