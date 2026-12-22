"""Faults the tester found in assemblies: clashes, welds, frames and
motion, each in its smallest case with the answer by hand."""
import math
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
WORK = tempfile.mkdtemp(prefix="ic_tasm_")
os.environ["INVENTCRAFT_CONFIG_DIR"] = os.path.join(WORK, "cfg")
import harness  # noqa: E402,F401

from inventcraft.bridge.errors import BridgeError  # noqa: E402
from inventcraft.bridge.host import InProcessHost  # noqa: E402

FAILS = []
h = InProcessHost()


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if extra != "" and not cond else ""))
    if not cond:
        FAILS.append(name)


def call(tool, **args):
    """A command's answer; {"error": why} when it was refused."""
    try:
        return h.call(tool, args)
    except BridgeError as exc:
        return {"error": str(exc)}


def near(a, b, tol=0.01):
    return a is not None and abs(a - b) <= tol


def plane(o, n=(0, 0, 1), x=(1, 0, 0)):
    return {"origin": list(o), "normal": list(n), "x": list(x)}


def circle(x, y, d, name=None):
    return {"circle": {"center": [x, y], "d": d},
            **({"id": name} if name else {})}


def rect(x0, y0, x1, y1):
    return {"rect": {"center": [(x0 + x1) / 2, (y0 + y1) / 2],
                     "size": [x1 - x0, y1 - y0]}}


def sketch(name, on, entities):
    return {"op": "sketch", "id": name, "name": name, "plane": on,
            "entities": entities}


def extrude(name, on, entities, distance, op="join"):
    return [sketch(name + "_s", on, entities),
            {"op": "extrude", "id": name, "name": name,
             "sketch": "$" + name + "_s", "distance": distance,
             "operation": op}]


def new(ops):
    """A part built from ops: (its handle, what build answered)."""
    d = h.call("new_document", {})["doc"]
    return d, call("build", doc=d, ops=ops)


def save(doc, name):
    path = os.path.join(WORK, name)
    h.call("save_document", {"doc": doc, "path": path, "overwrite": True})
    return path


def assembly(name):
    a = h.call("new_document", {"type": "assembly"})["doc"]
    save(a, name + ".icasm")
    return a


def put(file, name=None, at=None, fixed=False):
    return {"place_component": {
        "file": os.path.join(WORK, file), "grounded": fixed,
        **({"name": name} if name else {}),
        **({"transform": {"position": at}} if at else {})}}


def tie(kind, a, b, **k):
    return {"constrain": {"kind": kind, "a": a, "b": b, **k}}


def tool(a, action, **args):
    return call("assembly_tool", doc=a, action=action, **args)


def where(a, name):
    tree = h.call("model_tree", {"doc": a})
    return next(o["position"] for o in tree["occurrences"]
                if o["name"] == name)


def slider(name):
    """A block that slides along X on the bar, "Travel" its place."""
    return [put("Block.icpart", name),
            tie("flush", "Bar:1/origin.XY", name + ":1/origin.XY", offset=5),
            tie("flush", "Bar:1/origin.XZ", name + ":1/origin.XZ"),
            tie("flush", "Bar:1/origin.YZ", name + ":1/origin.YZ",
                name="Travel")]


for name, wide in (("Bar", 300), ("Block", 20)):
    d, _r = new(extrude("B", plane((0, 0, 0)),
                        [rect(-wide / 2, -10, wide / 2, 10)], 5))
    save(d, name + ".icpart")


print("clashes inside a sub-assembly")
sub = assembly("Sub")
call("assemble", doc=sub, steps=[put("Block.icpart", "A", fixed=True),
                                 put("Block.icpart", "B", [10, 0, 0], True)])
save(sub, "Sub.icasm")
top = assembly("Top")
call("assemble", doc=top, steps=[put("Sub.icasm", "S", fixed=True)])
r = call("assembly_check", doc=top)
check("an overlap one level down is reported",
      len(r["interference"]["pairs"]) >= 1, r["interference"])


print("motion")
a = assembly("Limits")
call("assemble", doc=a, steps=[put("Bar.icpart", fixed=True)] + slider("S"))
tool(a, "limits", constraint="Travel", low=0, high=60)
r = tool(a, "drive", constraint="Travel", start=-30, end=90, steps=1)
xs = [s["placements"]["S:1"]["position"][0] for s in r.get("steps", [])]
check("a low limit of the number 0 holds", xs and min(xs) >= -1e-6
      and max(xs) <= 60 + 1e-6, r)
check("a drive leaves the part where it was",
      near(where(a, "S:1")[0], 0.0), where(a, "S:1"))

a = assembly("Copy")
call("assemble", doc=a, steps=[put("Bar.icpart", fixed=True)] + slider("S"))
tool(a, "pattern", components=["S:1"], count=2, spacing=50, direction="+X")
call("assemble", doc=a, steps=[
    put("Block.icpart", "Rider"),
    tie("flush", "S:2/origin.XY", "Rider:1/origin.XY", offset=10),
    tie("flush", "S:2/origin.XZ", "Rider:1/origin.XZ"),
    tie("flush", "S:2/origin.YZ", "Rider:1/origin.YZ")])
call("edit_feature", doc=a, feature="Travel", params={"offset": 30})
check("a part on a pattern's copy goes with it at once",
      near(where(a, "S:2")[0], where(a, "Rider:1")[0])
      and near(abs(where(a, "S:1")[0]), 30),
      (where(a, "S:1"), where(a, "S:2"), where(a, "Rider:1")))
r = tool(a, "pattern", components=["Rider:1"], count=2, spacing="pich*2",
         direction="+Y")
check("a name nobody has is refused in an expression", "error" in r, r)

sub = assembly("Moving")
call("assemble", doc=sub, steps=[put("Bar.icpart", fixed=True)]
     + slider("S"))
save(sub, "Moving.icasm")
a = assembly("Flex")
call("assemble", doc=a, steps=[put("Moving.icasm", "M", fixed=True)])
r = tool(a, "flexible", component="M:1", values={"Travle": 100})
check("flexible refuses a name that is not there", "error" in r, r)


print("frames")
a = assembly("Frame")
d, r = new([{"op": "parameter", "name": "L", "value": 600},
            {"op": "sketch", "id": "R", "name": "R", "plane": "XZ",
             "entities": [{"line": [[0, 0], [600, 0]]}]}])
save(d, "Skeleton.icpart")
call("assemble", doc=a, steps=[put("Skeleton.icpart", "K", fixed=True)])
r = call("frame_insert", doc=a, skeleton="K:1", sketch="R",
         profile="din-en-10219-2-square", size="50 x 50 x 3",
         material="Steel, Mild")
frame = r.get("frame")
check("a frame is made", bool(frame), r)


def files():
    out = {}
    for root, _dirs, names in os.walk(WORK):
        for f in names:
            if f.endswith((".icpart", ".icasm")):
                with open(os.path.join(root, f), "rb") as fh:
                    out[os.path.join(root, f)] = fh.read()
    return out


held = files()
r = call("frame_treat", doc=a, frame=frame, kind="lengthen", members=[1],
         amount=100, dry_run=True)
check("a dry run of a frame tool leaves its files alone",
      "error" not in r and files() == held, r)
before = call("bom", doc=a, structure="flat")["flat"][0]["mass_g"]
r = call("frame_tool", doc=a, frame=frame, action="change",
         args={"members": [1], "material": "Aluminium 6061"})
after = call("bom", doc=a, structure="flat")["flat"][0]
check("a member's new material is what it weighs",
      after["mass_g"] < before * 0.4 and "lumin" in after["material"],
      (before, after))
r = call("frame_insert", doc=a, skeleton="K:1", sketch="R",
         profile="din-en-10219-2-square", size="50 x 50 x 3",
         material="Cheese")
check("a material nobody has heard of is not taken in silence",
      "error" in r or r.get("warnings"), r)


print("FAILED: %s" % FAILS if FAILS else "ALL PASS")
sys.exit(1 if FAILS else 0)
