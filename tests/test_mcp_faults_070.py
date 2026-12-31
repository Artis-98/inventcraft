"""John's faults of 0.7.0, found over MCP: PL-2 to PL-9 (PL-1 is
test_body_colours_assembly.py)."""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ["INVENTCRAFT_NO_WORKERS"] = "1"

import harness  # noqa: E402,F401

from inventcraft.bridge import ir, ops  # noqa: E402
from inventcraft.bridge.workspace import Workspace  # noqa: E402
from inventcraft.core import features, kernel  # noqa: E402
from inventcraft.mcp import server  # noqa: E402

FAILS = []
O, ws = ops.OPS, Workspace()


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + ("  " + str(extra) if extra != "" and not cond else ""))
    if not cond:
        FAILS.append(name)


def part(*specs, **more):
    h = O["new_document"](ws, type="part")["doc"]
    return h, O["build"](ws, doc=h, ops=list(specs), **more)


def box(name, x, size=20, **more):
    return dict({"op": "primitive", "kind": "box", "name": name,
                 "body_name": name, "operation": "new", "a": size,
                 "b": size, "c": size, "origin": [x, 0, 0]}, **more)


def tubes(count):
    out = []
    for i in range(count):
        out += [{"op": "sketch", "id": "s%d" % i, "name": "Tube %d sketch"
                 % i, "plane": "XY", "entities": [
                     {"rect": {"center": [i * 60, 0], "size": [40, 40]}},
                     {"rect": {"center": [i * 60, 0], "size": [36, 36]}}]},
                {"op": "extrude", "name": "Tube %d" % i, "sketch": "$s%d"
                 % i, "distance": 100, "operation": "new"}]
    return out


print("PL-2 many sketches: only the one asked for is worked out")
worked = []
real = features.sketch_regions if hasattr(features, "sketch_regions") \
    else kernel.sketch_regions
owner = features if hasattr(features, "sketch_regions") else kernel


def counted(sketch):
    worked.append(sketch)
    return real(sketch)


owner.sketch_regions = counted
h, many = part(*tubes(12))
owner.sketch_regions = real
check("twelve tubes build", many["ok"] and many["after"]["solids"] == 12,
      many["summary"])
check("and are the size they should be", abs(
    many["after"]["volume"] - 12 * (1600 - 1296) * 100) < 1,
    many["after"]["volume"])
check("each sketch worked out a few times, not once for every tube",
      len(worked) <= 12 * 3, len(worked))
d = ws.get(h).document
O["build"](ws, doc=h, ops=[{"op": "parameter", "name": "tall", "value": 50},
                           {"op": "edit", "feature": "Tube 3",
                            "set": {"distance": "tall"}}])
O["build"](ws, doc=h, ops=[{"op": "parameter", "name": "tall",
                            "value": 200}])
check("a parameter still rebuilds what reads it", abs(
    kernel.volume(d.shape) - (13 * (1600 - 1296) * 100)) < 1,
    kernel.volume(d.shape))

print("PL-3 solids that overlap, touch, or are apart")
h, _r = part(box("A", 0), box("B", 10))
said = O["self_check"](ws, doc=h)["findings"]
check("an overlap is called one", any(
    "A and B share 4 000 mm³" in s for s in said), said)
check("and not said to be apart", not any("not touch" in s for s in said),
      said)
seen = O["inspect"](ws, doc=h)
check("inspect says the volume counts it twice",
      seen.get("overlaps") == [{"a": "A", "b": "B", "volume": 4000.0}]
      and "twice" in seen.get("overlap_note", ""), seen.get("overlaps"))
h, _r = part(box("A", 0), box("B", 20))
said = O["self_check"](ws, doc=h)["findings"]
check("touching is called touching", any(
    "touch and are not joined" in s for s in said), said)
check("with no overlap", "overlaps" not in O["inspect"](ws, doc=h))
h, _r = part(box("A", 0), box("B", 50))
said = O["self_check"](ws, doc=h)["findings"]
check("apart is called apart", any(
    "something does not touch" in s for s in said), said)

print("PL-4 nest is in the tool's own text")
text = " ".join((server.cam_sheet.__doc__ or "").split())
check("nest and its settings", "nest {" in text and all(
    w in text for w in ("mode?", "turns?", "gap?", "seconds?", "count?",
                        "sizes?", "keep_manual?")))
from inventcraft.bridge.make_ops import CAM_ACTIONS  # noqa: E402
check("every action is named there", all(a in text for a in CAM_ACTIONS),
      [a for a in CAM_ACTIONS if a not in text])

print("PL-5 a primitive's sizes")
props = ir.schema("primitive")["properties"]
check("the schema says what each is", "cylinder: RADIUS" in
      props["a"]["description"] and "cylinder: height" in
      props["b"]["description"] and "sphere: not used" in
      props["c"]["description"], props["a"])
check("and which kinds there are", props["kind"].get("enum") == [
    "box", "cylinder", "sphere", "cone", "torus"])
h, r = part({"op": "primitive", "kind": "cylinder", "a": 10, "c": 40,
             "operation": "new"})
check("a height given as c is refused", not r["ok"]
      and "b (height)" in r["error"]["message"], r["summary"])
h, r = part({"op": "primitive", "kind": "sphere", "a": 10, "b": 5,
             "operation": "new"})
check("a size with no use is warned about", r["ok"] and any(
    "b is not used" in w for w in r.get("warnings", [])), r["summary"])
h, r = part({"op": "primitive", "kind": "cone", "a": 10, "b": 5, "c": 30,
             "operation": "new"})
check("a cone takes all three", r["ok"] and not r.get("warnings"),
      r.get("warnings"))
h, r = part(*O["read_ir"](ws, doc=h)["ops"])
check("what read_ir gives goes back in", r["ok"], r["summary"])

print("PL-6 a long answer")
check("the summary counts them", "+24 features" in many["summary"]
      and len(many["summary"]) < 250, many["summary"])
small = server._compact(many)
check("the list is cut and says so", len(small["created"]) == server.MANY
      and small["created_count"] == 24 and "detail=true" in small["more"],
      small.get("created_count"))
check("everything is there with detail", len(many["created"]) == 24)
h, r = part(box("A", 0), box("B", 50))
small = server._compact(r)
check("a short one is as it was", "+A +B" in r["summary"]
      and len(small["created"]) == 2 and "more" not in small, r["summary"])

print("PL-7 an extrude of the whole sketch")
h, r = part(*tubes(1))
said = ws.get(h).document.features[1].summary()
check("says so", "whole sketch" in said and "no profile" not in said, said)
check("one with nothing to work on still says that",
      "no profile selected" in features.ExtrudeFeature().summary())

print("PL-8 names")
h, r = part({"op": "primitive", "kind": "cylinder", "a": 5, "b": 5,
             "operation": "new"},
            {"op": "primitive", "kind": "sphere", "a": 5,
             "operation": "new", "origin": [50, 0, 0]})
check("a cylinder and a sphere", [c["name"] for c in r["created"]]
      == ["Cylinder", "Sphere"], r["created"])

print("PL-9 numbers written out again")
h, r = part(box("A", 0, 30))
check("one cube is no pattern", not r.get("lint"), r.get("lint"))
h, r = part(box("A", 0, 30), box("B", 50, 30))
check("the same number in two ops is", len(r.get("lint", [])) == 1,
      r.get("lint"))
check("and the summary does not read as problems",
      "1 number written out in several places" in r["summary"],
      r["summary"])

print("\n%d failure(s)" % len(FAILS))
sys.exit(1 if FAILS else 0)
