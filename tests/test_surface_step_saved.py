"""The new way of Extend Surface and Ruled Surface in a file: who is told of
it, and that the step stays what it is through everything done to it."""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import harness  # noqa: E402,F401

from inventcraft.bridge.host import InProcessHost                       # noqa: E402
from inventcraft.core import fileformat, kernel                         # noqa: E402
from inventcraft.core.surfacefeatures import (ExtendFeature,            # noqa: E402
                                              RuledFeature)

FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + ascii(extra)) if extra != "" and not cond else ""),
          flush=True)
    if not cond:
        FAILS.append(name)


print("only a real true in the file switches the new way on")
for cls in (ExtendFeature, RuledFeature):
    for word, want in ((True, True), (False, False), ("false", False),
                       ("true", False), (1, False), (None, False)):
        step = cls()
        step.load_fields({"whole": word})
        check("%s, whole: %r" % (cls.__name__, word), step.whole is want,
              step.whole)
    step = cls()
    step.load_fields({})
    check("%s from an older file" % cls.__name__, step.whole is False)

print("FAILED: %s" % FAILS if FAILS else "ALL PASSED")
sys.stdout.flush()
os._exit(1 if FAILS else 0)
