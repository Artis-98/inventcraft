"""What designing over MCP ran into in December: where a join goes,
expressions in queries, bolted holes paired by thread, faces found in an
assembly, and a verify that finishes (ideas 225, 230, 232, 234, 236)."""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from inventcraft.bridge import ops                               # noqa: E402
from inventcraft.bridge.errors import BridgeError                # noqa: E402
from inventcraft.bridge.workspace import Workspace               # noqa: E402
from inventcraft.core import kernel                              # noqa: E402

FAILS = []
O = ops.OPS


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)[:700]) if extra != "" and not cond else ""))
    if not cond:
        FAILS.append(name)


def block(name, at, size, z=0, high=10, **more):
    return [{"op": "sketch", "id": "s" + name, "plane": "XY", "entities": [
                {"rect": {"center": list(at), "size": list(size)}}]},
            dict({"op": "extrude", "id": name, "name": name,
                  "sketch": "$s" + name, "distance": high}, **more)]


def fresh(ws, ops_list, kind="part"):
    h = O["new_document"](ws, type=kind)["doc"]
    got = O["build"](ws, doc=h, ops=ops_list) if ops_list else {}
    return h, got, ws.get(h).document


ws = Workspace()
print("234: where a join goes")
two = (block("A", (0, 0), (20, 20), operation="new", body_name="Leaf A")
       + block("B", (50, 0), (20, 20), operation="new", body_name="Leaf B"))


def volumes(d):
    return {b.name: round(kernel.volume(b.shape)) for b in d.bodies}


h, got, d = fresh(ws, two + block("K", (65, 0), (10, 10), operation="join"))
check("flush against the second solid: that one",
      volumes(d) == {"Leaf A": 4000, "Leaf B": 5000}, volumes(d))
check("and nothing to say", not got.get("warnings"), got.get("warnings"))
h, got, d = fresh(ws, two + block("K", (15, 0), (10, 10), operation="join",
                                  body_name="Leaf B"))
check("body_name of another solid is said",
      any("joined the solid Leaf A, not Leaf B" in w
          for w in got.get("warnings", [])), got.get("warnings"))
h, got, d = fresh(ws, two + block("K", (0, 80), (10, 10), operation="join"))
check("touching none is said", any("touches no solid" in w
                                   for w in got.get("warnings", [])), got)
h, got, d = fresh(ws, two + block("K", (0, 80), (10, 10), operation="join",
                                  solids=["Leaf B"], body_name="Leaf B"))
check("told which: not a word", not got.get("warnings")
      and volumes(d)["Leaf B"] == 5000, (got.get("warnings"), volumes(d)))

print("236: expressions in edge queries")
h, got, d = fresh(ws, [{"op": "parameter", "name": "T", "value": 10}]
                  + block("P", (0, 0), (40, 6), high="T")
                  + [{"op": "fillet", "id": "f", "radius": 1, "edges": {
                      "along": "z", "min_length": "T-0.01"}}])
check("min_length takes one", got.get("ok"), got)
was = d.shape
O["build"](ws, doc=h, ops=[{"op": "parameter", "name": "T", "value": 25}])
check("and follows the parameter", abs(
    kernel.volume(d.shape) - (40 * 6 - (4 - 3.14159265)) * 25) < 0.01
      and not d.last_report.errors, d.last_report.errors)
got = O["build"](ws, doc=h, ops=[{"op": "chamfer", "id": "c", "distance": 1,
                                  "edges": {"min_length": "Q*2"}}])
check("a wrong one says which", got["error"]["kind"] == "BAD_VALUE"
      and "Q*2" in got["error"]["message"], got.get("error"))

print("assembly")
root = tempfile.mkdtemp(prefix="ic_065_")


def saved(name, ops_list):
    h, got, _d = fresh(ws, ops_list)
    if not got["ok"]:
        raise RuntimeError(got)
    path = os.path.join(root, name + ".icpart")
    O["save_document"](ws, doc=h, path=path)
    return path


def drilled(points, **hole):
    return block("P", (0, 0), (80, 40)) + [
        {"op": "sketch", "id": "sh", "plane": "$P.end", "entities": [
            {"point": p} for p in points]},
        dict({"op": "hole", "id": "h", "sketch": "$sh", "through": True},
             **hole)]


SPOTS = [[-30, 0], [30, 0]]
try:
    plate = saved("Tapped", drilled(SPOTS, hole_type="tapped", size="M8"))
    strap = saved("Strap", drilled(SPOTS, diameter=9))
except Exception as exc:                                # noqa: BLE001
    print("  FAIL ", str(exc)[:900])
    sys.exit(1)
a = O["new_document"](ws, type="assembly")["doc"]
O["save_document"](ws, doc=a, path=os.path.join(root, "Sub.icasm"))
O["place_component"](ws, doc=a, file=plate, name="Plate", grounded=True)
O["place_component"](ws, doc=a, file=strap, name="Strap",
                     transform={"position": [0, 0, 60]})


def tool(action, dry_run=False, doc=None, **args):
    return O["assembly_tool"](ws, action=action, doc=doc or a,
                              dry_run=dry_run, **args)


print("225: clearance over tapped")
rows = tool("ports", component="Plate")["ports"]
check("the tapped hole's port says its thread",
      any(p.get("thread") == "M8x1.25" for p in rows), rows)
got = tool("suggest", component="Strap", onto="Plate", align_bores=True)
top = got["candidates"][0] if got["candidates"] else {}
check("9 mm over an M8 tapped hole is suggested", top.get("screw") == "M8",
      got)
check("both holes at once", "pattern_preview" in top, top)
if "pattern_preview" in top:
    args = dict(top["pattern_preview"]["args"])
    args.pop("revision", None)
    done = tool("locate", **args)
    strap_occ = next(o for o in ws.get(a).document.occurrences
                     if o.name.startswith("Strap"))
    check("and located", done["motion"]["dof_after"] == 0
          if "motion" in done else len(done.get("constraints", [])) == 2,
          done)

print("230: faces in an assembly")
got = O["find_geometry"](ws, doc=a, what="face", where={
    "component": "Strap", "type": "plane", "at": "+z"})
strap_occ = next(o for o in ws.get(a).document.occurrences
                 if o.name.startswith("Strap"))
top_z = kernel.bounding_box(strap_occ.placed())[5]
row = got["items"][0]
check("the top of a placed part, in assembly coordinates",
      got["found"] == 1 and abs(row["centre"][2] - top_z) < 0.01
      and row["ref"].startswith("Strap:1/@F:"), got)
size = O["measure"](ws, doc=a, a=row["ref"])
check("its ref measures", abs(size["a"]["centre"][2] - top_z) < 0.01, size)
low = O["find_geometry"](ws, doc=a, what="face", where={
    "type": "cylinder", "near": [-30, 0, 0], "count": 1})
check("without a component, every part", low["items"][0]["component"]
      in ("Plate:1", "Strap:1") and low["found"] == 1, low)
O["save_document"](ws, doc=a)
outer = O["new_document"](ws, type="assembly")["doc"]
O["save_document"](ws, doc=outer, path=os.path.join(root, "Top.icasm"))
O["place_component"](ws, doc=outer, file=os.path.join(root, "Sub.icasm"),
                     name="Frame", transform={"position": [0, 0, 500]})
deep = O["find_geometry"](ws, doc=outer, what="face", where={
    "component": "Frame:1/Plate:1", "type": "plane", "at": "+z"})
check("a part inside a sub-assembly", deep["items"][0]["ref"].startswith(
    "Frame:1/Plate:1/@F:") and deep["items"][0]["centre"][2] > 500, deep)
size = O["measure"](ws, doc=outer, a=deep["items"][0]["ref"])
check("measured through it too", abs(size["a"]["centre"][2]
      - deep["items"][0]["centre"][2]) < 1e-6, size)
whole = O["find_geometry"](ws, doc=outer, what="face", where={
    "component": "Frame", "type": "plane", "at": "-z"})
check("the whole sub-assembly by name", whole["found"] >= 1, whole)
try:
    O["constrain"](ws, doc=outer, kind="mate", a=deep["items"][0]["ref"],
                   b="Frame/origin.XY")
    check("a constraint inside one component", False)
except BridgeError as exc:
    check("a constraint needs two components, and says so",
          "two different components" in str(exc), exc)

print("232: verify")
many = O["new_document"](ws, type="assembly")["doc"]
O["save_document"](ws, doc=many, path=os.path.join(root, "Many.icasm"))
for i in range(14):
    O["place_component"](ws, doc=many, file=strap, name="S%d" % i,
                         transform={"position": [0, 0, 10 * i]})
got = tool("verify", doc=many)
check("13 touching pairs in one go", got["complete"]
      and got["pairs_total"] == 13, got)
got = tool("verify", doc=many, limit=5)
check("a page says it is the limit, not the time",
      "limit of 5" in got["note"] and got["next_start"] == 5, got)

print()
print("%d failure(s)" % len(FAILS))
sys.exit(1 if FAILS else 0)
