"""How steep a part hangs out and where, for the way up it is printed.

The print check said "120 mm2 hangs out past 45 degrees" and not which face
or how far past, and an exported STL said nothing of it at all.
"""
import math
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from inventcraft.bridge.host import InProcessHost  # noqa: E402

FAILS = []


def check(name, ok, note=""):
    print("  %s %s%s" % ("ok  " if ok else "FAIL", name,
                         "" if ok else "  -- %s" % (note,)))
    if not ok:
        FAILS.append(name)


host = InProcessHost()


def part(points, depth=20):
    """An outline seen from the front, X across and Z up."""
    doc = host.call("new_document", {})["doc"]
    r = host.call("build", {"doc": doc, "ops": [
        {"op": "sketch", "id": "s", "plane": "XZ", "entities": [
            {"polyline": points, "closed": True}]},
        {"op": "extrude", "sketch": "$s", "distance": depth}]})
    assert r["ok"], r["summary"]
    return doc


def steep(doc, up="+Z"):
    return host.call("inspect", {"doc": doc, "printer": "Bambu A1",
                                 "up": up})["print"].get("steepest") or [{}]


print("a foot 20 wide, 10 high, and an arm that leans out")
# out 20 while it rises 10: 63.4 degrees from a wall
doc = part([[0, 0], [20, 0], [20, 10], [40, 20], [40, 30], [0, 30]])
got = steep(doc)
first = got[0]
check("its angle", first.get("angle_deg") == round(math.degrees(
    math.atan2(20, 10)), 1), got)
check("the middle of the face", first.get("at", [0] * 3)[0::2] == [30, 15],
      got)
check("how far over the bed", first.get("height_mm") == 15, got)
check("how much", abs(first.get("area_past_limit_mm2", 0)
                      - 20 * math.hypot(20, 10)) < 0.1, got)
check("the face, as others take it", len(host.call("find_geometry", {
    "doc": doc, "what": "edge", "where": {"on": first.get("face", "@F:0")}
    })["items"]) == 4 if "face" in first else False, got)
check("the bed and the walls are not in it", len(got) == 1, got)

print("other ways up")
check("upside down nothing hangs out", steep(doc, "-Z") in ([], [{}]),
      steep(doc, "-Z"))
gentle = part([[0, 0], [20, 0], [25, 10], [25, 30], [0, 30]])
got = steep(gentle)
check("one within the limit is given too, with no area past it",
      got[0].get("angle_deg") == 26.6
      and got[0].get("area_past_limit_mm2") == 0, got)
shelf = part([[0, 0], [20, 0], [20, 20], [40, 20], [40, 30], [0, 30]])
check("a flat ceiling is 90", steep(shelf)[0].get("angle_deg") == 90,
      steep(shelf))

print("a file to print points to it")
folder = tempfile.mkdtemp()
for ext, wanted in (("stl", True), ("3mf", True), ("step", False)):
    r = host.call("export", {"doc": doc, "path": os.path.join(
        folder, "arm." + ext)})
    check(ext, ("inspect(printer=" in r.get("note", "")) == wanted, r)

print("\n%d failure(s)" % len(FAILS))
sys.exit(1 if FAILS else 0)
