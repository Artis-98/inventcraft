"""Outlines whose ends miss by a rounded sixth place, held by dimensions.

Coordinates written as sums are dimensions, an arc has its radius, and the
two cannot both hold when they differ by a millionth. The ends were joined,
the solver could not close them, and the sketch had "no closed region".
"""

import math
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



host = InProcessHost()


def build(entities):
    doc = host.call("new_document", {})["doc"]
    return doc, host.call("build", {"doc": doc, "ops": [
        {"op": "sketch", "id": "a", "plane": "XY", "entities": entities},
        {"op": "extrude", "sketch": "$a", "distance": 5}]})


def sector(r1, r2, a, b, cx=0.0, cy=0.0):
    def at(r, deg):
        return [str(round(cx + r * math.cos(math.radians(deg)), 5)),
                str(round(cy + r * math.sin(math.radians(deg)), 5))]
    return [{"arc": {"center": [cx, cy], "r": r2, "start": a, "end": b}},
            {"line": [at(r2, b), at(r1, b)]},
            {"arc": {"center": [cx, cy], "r": r1, "start": a, "end": b}},
            {"line": [at(r1, a), at(r2, a)]}]


print("lines held at their ends, against arcs")
for name, args in (("round the origin", (20, 25, 10, 55)),
                   ("beside it", (20, 25, -17.3, 33.1, 7.7, 3.3)),
                   ("standing up", (20, 25, 70, 115))):
    doc, r = build(sector(*args))
    want = math.pi * (25 ** 2 - 20 ** 2) * (args[3] - args[2]) / 360 * 5
    check(name, r["ok"] and abs(r["after"]["volume"] - want) < 0.01,
          r["summary"])
    check("  and it says so", any("joined" in n for n in r["notes"]),
          r["notes"])

print("lines held at their ends, against each other")
doc, r = build([{"line": [["0", "0"], ["10", "0"]]},
                {"line": [["10.000001", "0.000002"], ["5", "8"]]},
                {"line": [["5", "8"], ["0", "0.0000015"]]}])
check("a triangle closes", r["ok"]
      and abs(r["after"]["volume"] - 200) < 0.01, r["summary"])

print("a gap somebody can see")
doc, r = build([{"line": [["0", "0"], ["10", "0"]]},
                {"line": [["10.01", "0"], ["5", "8"]]},
                {"line": [["5", "8"], ["0", "0"]]}])
check("stays open", not r["ok"]
      and r["error"]["kind"] == "PROFILE_NOT_CLOSED", r["summary"])

print("\n%d failure(s)" % len(FAILS))
sys.exit(1 if FAILS else 0)
