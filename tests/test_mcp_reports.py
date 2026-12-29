"""What was reported of agents' tools for 0.6.8, each made again here."""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import harness  # noqa: E402,F401

from inventcraft.bridge.host import InProcessHost                       # noqa: E402

FAILS = []
WORK = tempfile.mkdtemp(prefix="ic_reports_")
host = InProcessHost()


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if extra != "" and not cond else ""),
          flush=True)
    if not cond:
        FAILS.append(name)


def call(op, **args):
    """The answer, or what it was refused with."""
    try:
        return host.call(op, args)
    except Exception as exc:                            # noqa: BLE001
        return {"refused": str(exc)}


def new(kind="part"):
    return call("new_document", type=kind)["doc"]


def build(doc, *ops):
    return call("build", doc=doc, ops=list(ops))


def rect(a, b, sid="s"):
    return {"op": "sketch", "id": sid, "plane": "XY", "entities": [
        {"rect": {"center": [0, 0], "size": [a, b]}}]}


def circles(sid, plane, *rows):
    return {"op": "sketch", "id": sid, "plane": plane, "entities": [
        {"circle": {"center": [x, y], "diameter": d}} for x, y, d in rows]}


def block(a, b, c):
    return [rect(a, b), {"op": "extrude", "id": "e", "name": "Box",
                         "sketch": "$s", "distance": c}]


def saved(name, *ops):
    doc = new()
    build(doc, *ops)
    path = os.path.join(WORK, name + ".icpart")
    call("save_document", doc=doc, path=path)
    return path


print("which way the offset of a flush goes: Inventor's, along the first pick")
PLATE, BLOCK = saved("plate", *block(40, 40, 5)), \
    saved("block", *block(20, 20, 10))
for kind, first, fixed, high in (
        ("flush", "Block", "Plate", -6.0), ("flush", "Block", "Block", -6.0),
        ("flush", "Plate", "Plate", 6.0), ("flush", "Plate", "Block", 6.0),
        ("mate", "Block", "Plate", 6.0), ("mate", "Plate", "Plate", 6.0)):
    asm = new("assembly")
    for name, path, z in (("Plate", PLATE, 0), ("Block", BLOCK, 30)):
        call("place_component", doc=asm, file=path, name=name,
             grounded=name == fixed, transform={"position": [0, 0, z]})
    a, b = (first, "Plate" if first == "Block" else "Block")
    call("constrain", doc=asm, kind=kind, a=a + ":1/origin.XY",
         b=b + ":1/origin.XY", offset=6)
    at = {o["name"]: o["position"][2]
          for o in call("model_tree", doc=asm)["occurrences"]}
    check("%s, %s picked first, %s fixed" % (kind, first, fixed),
          abs(at["Block:1"] - at["Plate:1"] - high) < 1e-6, at)
from inventcraft.mcp import server, skills                             # noqa: E402

for name, text in (("the tool", server.constrain.__doc__ or ""),
                   ("the guide", skills.shipped()["guides/assemblies.md"])):
    check(name + " says which way", "along a's normal" in " ".join(
        text.split()))

print("a symmetric cut that ends short of the walls says how far it went")
doc = new()
build(doc, {"op": "parameter", "name": "Thickness", "value": 3.175},
      {"op": "parameter", "name": "BendRadius", "value": 3.175},
      rect(160, 100), {"op": "sheet_face", "id": "b", "sketch": "$s"},
      {"op": "flange", "height": 45, "edges": {"edges": {
          "at": "+z", "kind": "line", "along": "x"}}})
CUT = {"op": "extrude", "id": "c", "name": "Holes", "sketch": "$h",
       "operation": "cut", "profiles": "all", "extent": "symmetric"}
out = build(doc, circles("h", "XZ", (-40, 22, 6.5), (40, 22, 6.5)),
            dict(CUT, distance=60))
said = " ".join(out.get("warnings", []))
check("60 is 30 to each side, and that is said",
      "30 mm to each side" in said and "other direction" not in said, said)
out = call("edit_feature", doc=doc, feature="Holes",
           params={"distance": "100"})
check("100 reaches both walls", abs(out["delta"]["volume"] + 421.425) < 0.01
      and not out.get("warnings"), out)
check("the tool says the distance is the whole of it",
      "half to each side" in " ".join((server.BUILD_DOC).split()))

print("ok" if not FAILS else "FAILED: %s" % FAILS)
sys.stdout.flush()
os._exit(1 if FAILS else 0)
