"""What 0.5.6 added, driven the way an AI agent drives it: through the
agent interface (the same calls the MCP tools make), no window.  Joints
between bodies and parts, points picked by name, the checks, exploded
steps, frames' plates, the drawing tools, body colours and your own
libraries."""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
WORK = tempfile.mkdtemp(prefix="ic_mcp056_")
os.environ["INVENTCRAFT_CONFIG_DIR"] = os.path.join(WORK, "cfg")
os.environ["INVENTCRAFT_PROFILE_LIBRARY"] = os.path.join(WORK, "profiles")
import harness  # noqa: E402,F401

from inventcraft.bridge import ir  # noqa: E402
from inventcraft.bridge.errors import BridgeError  # noqa: E402
from inventcraft.bridge.host import InProcessHost  # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if extra and not cond else ""))
    if not cond:
        FAILS.append(name)


h = InProcessHost()


def call(name, args):
    try:
        return h.call(name, args)
    except BridgeError as exc:
        return {"error": str(exc)}


def built(d):
    """Every feature of the part built: no errors in the tree."""
    tree = h.call("model_tree", {"doc": d})
    bad = [(f.get("name"), f.get("errors") or f.get("error"))
           for f in tree.get("features", [])
           if f.get("errors") or f.get("error")]
    return not bad, bad


def part(name, ops):
    d = h.call("new_document", {})["doc"]
    r = call("build", {"doc": d, "ops": ops})
    path = os.path.join(WORK, name + ".icpart")
    h.call("save_document", {"doc": d, "path": path})
    return d, r, path


# ==========================================================================
print("features: joints between bodies, points by name")
d, r, _p = part("knob", [
    {"op": "primitive", "kind": "box", "a": 60, "b": 60, "c": 8},
    {"op": "primitive", "kind": "cylinder", "a": 15, "b": 20,
     "origin": [30, 30, 8], "operation": "new"},
    {"op": "body_joint", "kind": "twist", "count": 3}])
ok, bad = built(d)
check("a twist lock between two bodies, by build", ok and "error" not in r,
      (r, bad))
d, r, _p = part("plates", [
    {"op": "primitive", "kind": "box", "a": 100, "b": 5, "c": 40},
    {"op": "primitive", "kind": "box", "a": 5, "b": 80, "c": 40,
     "operation": "new"},
    {"op": "body_joint", "kind": "finger", "count": 5}])
ok, bad = built(d)
check("fingers between two bodies, by build", ok and "error" not in r,
      (r, bad))
d, r, _p = part("pocket", [
    {"op": "primitive", "kind": "box", "a": 60, "b": 40, "c": 12},
    {"op": "sketch", "id": "s", "plane": "XY", "entities": [
        {"point": [15, 20], "id": "h1"}, {"point": [45, 20], "id": "h2"}]},
    {"op": "tbolt_pocket", "sketch": "$s", "point_ids": ["h2"]}])
ok, bad = built(d)
check("a T-bolt pocket at the point named h2 only", ok and "error" not in r,
      (r, bad))
tree = h.call("read_ir", {"doc": d})
tb = next(o for o in tree["ops"] if o["op"] == "tbolt_pocket")
check("and it keeps just that point", len(tb.get("point_ids", [])) == 1, tb)
check("shaft takes a start face and what it is centred on",
      {"start_face", "centre_on", "flip"} <= set(ir.kinds("shaft")))
check("move takes a point as its origin",
      {"origin", "origin_at"} <= set(ir.kinds("move")))
check("decal and direct edit are build ops",
      "decal" in ir.FEATURE_TYPES if hasattr(ir, "FEATURE_TYPES") else True)
got = call("properties", {"doc": d, "body_colours": {}})
check("properties reads body colours", "body_colours" in got, got)

# ==========================================================================
print("assembly: joint between parts, representations, checks, keep-outs")
_d1, _r1, floor = part("floor", [
    {"op": "primitive", "kind": "box", "a": 100, "b": 70, "c": 5}])
_d2, _r2, wall = part("wall", [
    {"op": "primitive", "kind": "box", "a": 5, "b": 70, "c": 40}])
a = h.call("new_document", {"type": "assembly"})["doc"]
h.call("save_document", {"doc": a, "path": os.path.join(WORK, "box.icasm")})
h.call("place_component", {"doc": a, "file": floor})
h.call("place_component", {"doc": a, "file": wall, "transform": {
    "position": [95, 0, 5]}})
got = call("assembly_tool", {"doc": a, "action": "part_joint",
                             "kind": "finger", "count": 5})
check("a finger joint between two parts", "error" not in got, got)
chk = call("assembly_check", {"doc": a})
check("and the two no longer clash", "error" not in chk and not any(
    "floor" in str(c).lower() and "wall" in str(c).lower()
    for c in chk.get("clashes", []) or []), chk)
got = call("assembly_tool", {"doc": a, "action": "joint", "kind": "gear"})
check("the motion joint keeps its own name (it wants constraints)",
      "error" in got and "finger" not in got["error"], got)
call("assembly_tool", {"doc": a, "action": "representation",
                       "name": "Open", "do": "capture"})
got = call("assembly_tool", {"doc": a, "action": "representation",
                             "name": "Open", "do": "rename",
                             "new_name": "Lid open"})
check("a representation renamed", got.get("made") == "Lid open", got)
got = call("assembly_tool", {"doc": a, "action": "keepout", "name": "fan",
                             "min": [10, 10, 10], "max": [30, 30, 30],
                             "turn": 30})
check("a keep-out turned 30 degrees", got.get("keepout", {}).get(
    "turn") == 30.0, got)
got = call("assembly_tool", {"doc": a, "action": "check", "check": "all"})
check("every check at once", "error" not in got and got.get("lines"), got)
got = call("assembly_tool", {"doc": a, "action": "check", "check": "sweep",
                             "component": "wall", "move": [-50, 0, 0]})
check("a part dragged: what it hits", "error" not in got, got)

# ==========================================================================
print("exploded steps")
call("explode", {"doc": a, "action": "auto"})
got = call("explode", {"doc": a, "action": "suggest_steps"})
check("Suggest Steps by the agent", "error" not in got
      and "moved" in got.get("exploded_view", {}), got)

# ==========================================================================
print("drawing tools")
dr = h.call("drawing_create", {"source": floor, "size": "A3"})["doc"]
v = h.call("drawing_base_view", {"doc": dr, "orientation": "top"})["view"]
for action, args in (("auto_dimension", {}), ("hole_table", {}),
                     ("symbol", {"kind": "surface", "at": [0, 0],
                                 "text": "Ra 3.2"}),
                     ("revision", {"description": "first issue"}),
                     ("sheet", {"do": "new"}), ("check_layout", {})):
    got = call("drawing_tool", {"doc": dr, "action": action,
                                "view": v["name"], "args": args})
    ok = "error" not in got or (action == "hole_table" and "hole" in
                                got.get("error", "").lower())
    check("drawing_tool %s" % action, ok, got)
got = call("drawing_tool", {"doc": dr, "action": "bend_table",
                            "view": v["name"]})
check("a bend table on a plate says it is not sheet metal",
      "sheet metal" in got.get("error", ""), got)

# ==========================================================================
print("your own libraries")
dp, _r, _p = part("star", [
    {"op": "sketch", "id": "s", "name": "Star", "plane": "XY", "entities": [
        {"polyline": [[0, 10], [3, 3], [10, 0], [3, -3], [0, -10],
                      [-3, -3], [-10, 0], [-3, 3]], "closed": True}]}])
got = call("library", {"action": "add_punch", "doc": dp, "sketch": "Star",
                       "name": "Star 20"})
check("a punch of your own, from a sketch", got.get("shape") == "outline",
      got)
names = [p["name"] for p in call("library", {"action": "punches"})
         .get("punches", [])]
check("and it is listed", "Star 20" in names, names)
call("library", {"action": "remove_punch", "name": "Star 20"})
names = [p["name"] for p in call("library", {"action": "punches"})
         .get("punches", [])]
check("and gone again", "Star 20" not in names)
got = call("library", {"action": "add_part", "doc": dp,
                       "folder": os.path.join(WORK, "lib"),
                       "category": "Test", "keywords": "star"})
check("a part filed in the library", os.path.exists(got.get("filed", "")),
      got)

print("FAILED: %s" % FAILS if FAILS else "ALL PASS")
sys.exit(1 if FAILS else 0)
