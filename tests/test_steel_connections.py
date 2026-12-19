"""Exercise every shipped connection through the same bridge as MCP."""
import os
from pathlib import Path
import sys
import tempfile

root = Path(tempfile.mkdtemp(prefix="ic_steel_"))
os.environ["INVENTCRAFT_CONFIG_DIR"] = str(root/"cfg")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from inventcraft.bridge.host import InProcessHost
from inventcraft.bridge.errors import BridgeError
from inventcraft.core import plugins
from inventcraft.core.document import Document
from inventcraft.core.requirements import holes

host = InProcessHost()
call = host.call
prefix = "steel_connections."
assert not any(k.startswith(prefix) for k in plugins.registry().builders)
plugins.switch("steel_connections", True)
builders = [b for b in call("plugins", {"action": "list"})["builders"]
            if b["id"].startswith(prefix)]
assert len(builders) == 10, builders
built = {}


def run(builder, style, values=None):
    target = root/style
    request = dict(builder=builder, values=dict(values or {}, style=style))
    preview = call("plugins", dict(request, action="steps"))["made"]
    names = [p["name"] for p in preview["parts"]]
    plan = call("plugins", dict(request, action="plan"))
    assert plan["occurrences"] == sum(plan["schedule"].values()) == len(names)
    assert plan["settings"]["style"] == style
    request.update(action="run", folder=str(target))
    assert call("plugins", dict(request, dry_run=True))["parts"] == names
    assert not target.exists()
    result = call("plugins", request)
    assert result["parts"] == names
    doc = result["doc"]
    checked = call("assembly_check", {"doc": doc})
    assert checked["ok"], (style, checked["summary"], checked["interference"])
    if style == "cross_braced":
        assert len(names) == 63
    if style == "haunched":
        assert any(p["steps"][0].get("cuts") for p in preview["parts"])
    for f in target.glob("*.icpart"):
        part = Document.load(str(f))
        part.rebuild()
        for pattern in plan["patterns"]:
            if pattern["part"] == f.stem:
                assert len(holes(part.shape)) == len(pattern["xy_diameter_mm"])
        assert part.material == "Steel, Mild" and part.shape is not None
    built[style] = result["path"]
    print("PASS", style, len(names), flush=True)
    call("close_document", {"doc": doc})


for builder in builders:
    if builder["fields"][0]["key"] != "style":
        continue
    for style in builder["fields"][0]["choices"]:
        run(builder["id"], style)

assert len(built) == 31
assert len(holes(Document.load(str(root/"round_base"/"Foot.icpart")).shape)) == 4

def reject(method, params):
    try:
        call(method, params)
    except BridgeError:
        return
    raise AssertionError(params)


for values in ({"width": 0}, {"edge": 8}, {"width": float("nan")},
               {"rows": 8, "depth": 80}, {"post": 220, "style": "ribbed_base"}):
    reject("plugins", dict(action="steps", builder=prefix+"foot", values=values))
reject("plugins", dict(action="plan", builder=prefix+"node",
                       values={"pitch": 85, "beam": "IPE 200"}))
reject("plugins", dict(action="run", builder=prefix+"foot", folder=str(root/"base")))

skel = call("new_document")["doc"]
call("build", {"doc": skel, "ops": [
    {"op": "sketch", "name": "Posts", "plane": "XZ", "entities": [
        {"line": [[0, 0], [0, 1000]]}, {"line": [[1000, 0], [1000, 1000]]}]}]})
skel_path = str(root/"Skeleton.icpart")
call("save_document", {"doc": skel, "path": skel_path})
asm = call("new_document", {"type": "assembly"})["doc"]
call("save_document", {"doc": asm, "path": str(root/"Railing.icasm")})
call("place_component", {"doc": asm, "file": skel_path})
frame = call("frame_insert", {"doc": asm, "skeleton": "Skeleton", "sketch": "Posts",
                              "profile": "din-en-10219-2-square", "size": "30 x 30 x 2"})
ids = [m["id"] for m in frame["members"]]
assert len(ids) == 2


def sites(**args):
    return call("frame_tool", {"action": "connection_sites", "doc": asm, "args": args})


first = sites(limit=1)
assert first["total"] == 4 and first["next_start"] == 1, first
assert sites(start=1)["sites"][0]["end"] == "end"
assert sites(members=ids[:1], end="end")["total"] == 1
assert sites()["revision"] == first["revision"]
for args in ({"members": [888]}, {"end": "middle"}, {"roll": float("inf")}):
    reject("frame_tool", {"doc": asm, "action": "connection_sites", "args": args})
call("frame_treat", {"doc": asm, "kind": "lengthen", "members": ids,
                     "side": "a", "amount": 20})
import numpy as np
from inventcraft.bridge.assembly_ops import parse_transform

steps = []
for site in sites(end="start", roll=30)["sites"]:
    pos = parse_transform(site["transform"])
    assert np.allclose(pos.apply_direction([0, 0, 1]), site["outward"])
    assert np.allclose(site["section_mm"], [30, 30])
    assert abs(abs(pos.position[2])-20) < .001, site
    steps.append({"place_component": {"file": built["base"], "grounded": True,
                                     "transform": site["transform"]}})
assert len(steps) == 2
call("assemble", {"doc": asm, "steps": steps})
check = call("assembly_check", {"doc": asm})
assert check["ok"], check
print("PASS repeated foot placement", check["summary"])


from inventcraft.bridge.design_ops import _frame_occurrence
from inventcraft.core.assembly import AssemblyDocument

skeleton = call("new_document")["doc"]
call("build", {"doc": skeleton, "ops": [
    dict(op="sketch", name=name, plane="XY", entities=[{"line": line}])
    for name, line in [("Column", [[0, -600], [0, 240]]), ("Beam", [[0, 0], [800, 0]])]]})
path = str(root/"Layout.icpart")
call("save_document", dict(doc=skeleton, path=path))
parent = call("new_document", {"type": "assembly"})["doc"]
call("save_document", dict(doc=parent, path=str(root/"Portal.icasm")))
call("place_component", dict(doc=parent, file=path))
main = call("frame_insert", dict(doc=parent, skeleton="Layout", sketch="Column",
                                 profile="en-10365-heb", size="HEB 300", rotate=90))
secondary = call("frame_insert", dict(doc=parent, skeleton="Layout", sketch="Beam",
                                     frame=main["frame"], profile="en-10365-ipe",
                                     size="IPE 240", rotate=90))
pair = [m["members"][-1]["id"] for m in (main, secondary)]
args = dict(builder=prefix+"node", members=pair, values=dict(style="end_plate"))
plan = call("frame_tool", dict(doc=parent, action="connection_plan", args=args))
assert plan["length_change"]["amount"] < -150 and plan["cuts"], plan
_, file = _frame_occurrence(host.workspace.get(parent).document, "")
before = AssemblyDocument.load(file)
trial = call("frame_tool", dict(doc=parent, action="fit_connection", args=args, dry_run=True))
assert trial == plan
assert len(AssemblyDocument.load(file).occurrences) == len(before.occurrences)
installed = call("frame_tool", dict(doc=parent, action="fit_connection", args=args))
assert Path(installed["path"]).is_file()
assert len(AssemblyDocument.load(file).occurrences) == len(before.occurrences)+1
opened = call("open_document", dict(path=file))
report = call("assembly_check", dict(doc=opened["doc"]))
assert report["ok"], report
print("PASS fitted end plate", report["summary"])


import json

for key, opts in [("flooring", {"floor": "grating"}), ("stairs", {"height": 2000}),
                  ("path_rail", {"path": "2000,0,500;0,0,0;0,-1500,800", "toe": True}),
                  ("platform", {"stair": False, "floor": "grating"})]:
    req = dict(builder=prefix+key, values=opts)
    result = call("plugins", dict(req, action="run", folder=str(root/key)))
    saved = AssemblyDocument.load(result["path"])
    recipe = json.loads(saved.properties["InventCraftRecipe"])
    assert recipe["builder"] == prefix+key
    plan = call("plugins", dict(recipe, action="plan"))
    assert plan["occurrences"] == len(saved.occurrences)
    check = call("assembly_check", dict(doc=result["doc"]))
    assert check["ok"] and check["interference"]["complete"], check["summary"]
    call("close_document", dict(doc=result["doc"]))
for path in ["0,0;2,1", "0,0,0;100,100,0", "0,0,0;300,0,0;100,0,0", "0,0,0;inf,0,0"]:
    reject("plugins", dict(action="plan", builder=prefix+"path_rail", values=dict(path=path)))
reject("plugins", dict(action="plan", builder=prefix+"platform", values=dict(width=1800)))
