"""A hole down a boss is called by what is cut, not by the boss round it.

The outside of the boss was read as a counterbore: a boss of 30 with a hole
of 16 through it came out as "16 THRU CBORE 30 DEPTH 20", a cut nobody drew.
Inventor's note for it says 16 THRU.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import harness  # noqa: E402,F401

from inventcraft.core import views                                  # noqa: E402
from inventcraft.core.document import Document                      # noqa: E402
from inventcraft.core.features import (                             # noqa: E402
    CUT, JOIN, PrimitiveFeature)

FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + ("  " + str(extra) if not cond else ""))
    if not cond:
        FAILS.append(name)


def notes(*cylinders):
    """The notes from above of a plate of 100 x 60 x 15 with these on its
    middle: (radius, how high, where from, joined or cut)."""
    doc = Document()
    doc.add_feature(PrimitiveFeature(kind="box", a="100", b="60", c="15"))
    for r, h, z, what in cylinders:
        doc.add_feature(PrimitiveFeature(
            kind="cylinder", a=str(r), b=str(h), operation=what,
            origin=("50", "30", str(z))))
    doc.rebuild()
    return [n[0] for n in views.hole_notes(
        doc.shape, (0, 0, 1), (0, 1, 0), infer_fasteners=False)]


BOSS = (15, 20, 15, JOIN)
found = notes(BOSS, (8, 35, 0, CUT))
check("through a boss: only the hole", found == ["\u00d816 THRU"], found)
found = notes(BOSS, (8, 10, 25, CUT))
check("into a boss, and not through", found == ["\u00d816 DEPTH 10"], found)
found = notes(BOSS, (5, 35, 0, CUT), (8, 6, 29, CUT))
check("a counterbore in the boss is still one", found
      == ["\u00d810 THRU  CBORE \u00d816 DEPTH 6"], found)
found = notes((5, 15, 0, CUT), (8, 6, 9, CUT))
check("and one in the plate", found
      == ["\u00d810 THRU  CBORE \u00d816 DEPTH 6"], found)
check("a boss alone has no note", notes(BOSS) == [], notes(BOSS))

print()
print("FAILED: %s" % FAILS if FAILS else "ALL PASSED")
sys.stdout.flush()
os._exit(1 if FAILS else 0)
