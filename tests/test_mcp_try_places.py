"""assembly_tool verify for chosen components, and at places they are tried.

A twist lock in a big assembly needed the whole assembly checked, and each
angle a new placement, a check and the way back.
"""
import json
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
folder = tempfile.mkdtemp()


def box(name, w, d, h):
    doc = host.call("new_document", {})["doc"]
    host.call("build", {"doc": doc, "ops": [
        {"op": "sketch", "id": "s", "plane": "XY", "entities": [
            {"rect": {"center": [0, 0], "size": [w, d]}}]},
        {"op": "extrude", "sketch": "$s", "distance": h}]})
    path = os.path.join(folder, name + ".icpart")
    host.call("save_document", {"doc": doc, "path": path})
    return path


asm = host.call("new_document", {"type": "assembly"})["doc"]
key, wall = box("Key", 30, 4, 5), box("Wall", 10, 10, 5)
for file, name, at in ((key, "Key", [0, 0, 0]), (wall, "Left", [-18, 0, 0]),
                       (wall, "Right", [18, 0, 0]),
                       (wall, "Far", [18, 5, 0])):
    host.call("place_component", {"doc": asm, "file": file, "name": name,
                                  "transform": {"position": at}})


def verify(**args):
    try:
        return host.call("assembly_tool", dict(args, doc=asm,
                                               action="verify"))
    except Exception as exc:                                # noqa: BLE001
        return {"error": str(exc), "count": None, "pairs": [], "moves": []}


def pairs(got):
    return sorted("/".join(sorted((p["a"], p["b"]))) for p in got["pairs"])


print("chosen components")
check("all: the key in both walls, the two walls in each other",
      pairs(verify()) == ["Far:1/Key:1", "Far:1/Right:1", "Key:1/Left:1",
                          "Key:1/Right:1"], pairs(verify()))
check("several, with the rest", pairs(verify(
    components=["Left:1", "Right:1"])) == [
        "Far:1/Right:1", "Key:1/Left:1", "Key:1/Right:1"],
      verify(components=["Left:1", "Right:1"]))
check("against only one", pairs(verify(
    components=["Key:1"], against="Left:1")) == ["Key:1/Left:1"],
      verify(components=["Key:1"], against="Left:1"))

print("places")
before = json.dumps(host.call("model_tree", {"doc": asm}), sort_keys=True)
moves = [{"turn": 0, "name": "locked"}, {"turn": 90}, {"move": [0, 0, 2.5]},
         {"move": [0, 0, 9]}, {"turn": 180, "axis": "Z", "about": [9, 0, 0]}]
got = verify(components=["Key:1"], against=["Left:1", "Right:1"],
             moves=moves)
volumes = [m["volume_mm3"] for m in got["moves"]]
# 2 mm into each wall, 4 wide, 5 high; turned about x = 9 it lies over the
# right wall alone, 10 mm deep
check("the overlap at each", volumes == [80, 0, 40, 0, 200], got)
check("which are clear", got.get("clear") == [1, 3], got)
check("a name comes back", got["moves"] and got["moves"][0].get("name")
      == "locked", got)
check("nothing moved", before == json.dumps(
    host.call("model_tree", {"doc": asm}), sort_keys=True))
check("two go as one: Right takes Far along", [
    m["volume_mm3"] for m in verify(components=["Right:1", "Far:1"], moves=[
        {"move": [0, 0, 0]}, {"move": [20, 0, 0]}])["moves"]] == [60, 0],
      verify(components=["Right:1", "Far:1"], moves=[{"move": [0, 0, 0]}]))

print("a page at a time")
first = verify(components=["Key:1"], moves=moves, limit=2)
check("two, and where to go on", len(first["moves"]) == 2
      and first.get("next_start") == 2 and not first["complete"], first)
resume = (first.get("resume") or {}).get("args", {})
rest = verify(**resume)
check("the rest", [m["n"] for m in rest["moves"]] == [2, 3]
      and rest["next_start"] == 4, rest)

print("what is refused")
for name, args in (
        ("moves without components", {"moves": moves}),
        ("a move that says nothing", {"components": "Key:1", "moves": [{}]}),
        ("an unknown word", {"components": "Key:1",
                             "moves": [{"rotate": 5}]}),
        ("against itself", {"components": "Key:1", "against": "Key:1"})):
    check(name, "error" in verify(**args), verify(**args))

print("\n%d failure(s)" % len(FAILS))
sys.exit(1 if FAILS else 0)
