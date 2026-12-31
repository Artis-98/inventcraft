"""w^2 is a power, as in Inventor, and is kept as w**2.

It answered "BitXor is not allowed in an expression". What is stored is
what every earlier version reads.
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from inventcraft.bridge.host import InProcessHost  # noqa: E402

FAILS = []


def check(name, ok, note=""):
    print("  %s %s%s" % ("ok  " if ok else "FAIL", name,
                         "" if ok else "  -- %s" % (note,)))
    if not ok:
        FAILS.append(name)


from inventcraft.core import units                           # noqa: E402
from inventcraft.core.params import evaluate, referenced_names  # noqa: E402

print("the sum itself")
check("a number", evaluate("3^2", {}) == 9)
check("a name", evaluate("w^2 + 1", {"w": 4}) == 17)
check("the names in it", referenced_names("w^h") == ["w", "h"])
check("kept in mm", units.for_storage("w^2", "mm") == "w**2")
check("kept in inches, the power no length",
      units.for_storage("w^2", "in") == "w**2", units.for_storage("w^2", "in"))

print("over MCP")
host = InProcessHost()
doc = host.call("new_document", {})["doc"]
r = host.call("build", {"doc": doc, "ops": [
    {"op": "parameter", "name": "w", "value": 3},
    {"op": "parameter", "name": "q", "value": "w^2"},
    {"op": "sketch", "id": "a", "plane": "XY", "entities": [
        {"rect": {"center": [0, 0], "size": ["w^2", 10]}}]},
    {"op": "extrude", "sketch": "$a", "distance": "w^2 + 1"}]})
check("9 x 10 x 10", r["ok"] and abs(r["after"]["volume"] - 900) < 1e-6,
      r["summary"])
tree = host.call("model_tree", {"doc": doc})
check("no ^ is kept", "^" not in str(tree["parameters"])
      + str([f["summary"] for f in tree["features"]]), tree)

print("\n%d failure(s)" % len(FAILS))
sys.exit(1 if FAILS else 0)
