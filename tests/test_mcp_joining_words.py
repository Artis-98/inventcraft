"""The build notes name the features that hold two printed parts together.

They are in the list of types under their own names, where somebody looking
for "a lid that clicks on" does not find them.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from inventcraft.bridge.feature_names import FEATURE_NAMES      # noqa: E402
from inventcraft.mcp.server import BUILD_DOC                # noqa: E402

FAILS = []


def check(name, ok, note=""):
    print("  %s %s%s" % ("ok  " if ok else "FAIL", name,
                         "" if ok else "  -- %s" % (note,)))
    if not ok:
        FAILS.append(name)


print("the way to hold two printed parts together")
line = " ".join(BUILD_DOC.split()).partition(
    "hold two printed parts together:")[2][:300]
check("build says which", all(w in line for w in (
    "twist_lock", "snap_fit", "thread", "dovetail", "lip", "insert")), line)

check("each of them is a feature", all(w in FEATURE_NAMES for w in (
    "twist_lock", "snap_fit", "thread", "dovetail", "lip", "boss")))

print("\n%d failure(s)" % len(FAILS))
sys.exit(1 if FAILS else 0)
