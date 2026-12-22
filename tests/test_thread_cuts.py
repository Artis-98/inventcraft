"""Modelled threads that end flush with the part's faces: the case the
kernel gets wrong by taking nothing, or everything, and calling it done
(found on an M10 tapped through a block)."""
import math
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402,F401

from inventcraft.bridge import ops                                 # noqa: E402
from inventcraft.bridge.workspace import Workspace                 # noqa: E402
from inventcraft.core import kernel, threads                       # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)[:500]) if extra != "" and not cond else ""))
    if not cond:
        FAILS.append(name)


def cut(d, p, hole=0.0, left=False, tip=0.0, where=None):
    """(what the thread took, what its section says, the part, summary)."""
    ws = Workspace()
    ops.call(ws, "new_document", {})
    if hole:
        shapes = [{"rect": {"size": [2 * d, 2 * d], "center": [0, 0]}}] + [
            {"circle": {"d": hole, "center": c}}
            for c in (where or [[0, 0]])]
        if where:
            shapes[0]["rect"] = {"size": [6 * d, 2 * d], "center": [d, 0]}
    else:
        shapes = [{"circle": {"d": d, "center": [0, 0]}}]
    steps = [{"op": "sketch", "id": "s", "entities": shapes},
             {"op": "extrude", "id": "e", "sketch": "$s", "distance": 10}]
    if tip:
        steps.append({"op": "chamfer", "distance": tip, "edges": ["$e.end"]})
    assert ops.call(ws, "build", {"ops": steps})["ok"]
    doc = ws.get("").document
    before = kernel.volume(doc.shape)
    out = ops.call(ws, "build", {"ops": [
        {"op": "thread", "refs": {"faces": {"kind": "cylinder"}},
         "diameter": d, "pitch": p, "modelled": True, "left_hand": left}]})
    if not out["ok"]:
        return None, 1.0, doc, out["summary"]
    want = sum(threads.groove_volume(m, d) for m in threads.marks_of(doc))
    return before - kernel.volume(doc.shape), want, doc, out["summary"]


CASES = [("tapped", 5, .8, 4.2, False), ("tapped", 6, 1, 5, False),
         ("tapped", 8, 1.25, 6.8, False), ("tapped", 10, 1.5, 8.5, False),
         ("tapped", 12, 1.75, 10.2, False), ("tapped", 16, 2, 14, True),
         ("rod", 6, 1, 0, True), ("rod", 8, 1.25, 0, False),
         ("rod", 10, 1.5, 0, False), ("rod", 12, 1.5, 0, True),
         ("rod", 20, 2.5, 0, False)]
for kind, d, p, hole, left in CASES:
    took, want, doc, say = cut(d, p, hole, left)
    check("M%g %s%s: the groove, all of it and no more" % (
        d, kind, " left hand" if left else ""),
        took is not None and abs(took - want) < 0.02 * want
        and kernel.is_valid(doc.shape)
        and len(kernel.solids(doc.shape)) == 1, (took, want, say))

took, want, doc, say = cut(10, 1.5, 8.5, where=[[0, 0], [20, 0]])
check("two holes in one feature", took is not None
      and abs(took - want) < 0.02 * want, (took, want, say))
mark = threads.marks_of(doc)[0]
check("the section's own sum is right", abs(threads.groove_volume(
    mark, 10) - 112.2) < 0.1, threads.groove_volume(mark, 10))

print("\n%d failed" % len(FAILS) if FAILS else "\nall passed")
sys.exit(1 if FAILS else 0)
