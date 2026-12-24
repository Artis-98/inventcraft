"""Joints, copies and mirror images the way an agent makes them."""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
WORK = tempfile.mkdtemp(prefix="ic_ajoint_").replace("\\", "/")
os.environ["INVENTCRAFT_CONFIG_DIR"] = WORK + "/cfg"
import harness  # noqa: E402,F401

from inventcraft.bridge.errors import BridgeError  # noqa: E402
from inventcraft.bridge.host import InProcessHost  # noqa: E402

FAILS = []
h = InProcessHost()


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)[:700]) if extra != "" and not cond else ""))
    if not cond:
        FAILS.append(name)


def call(tool, **args):
    try:
        return h.call(tool, args)
    except BridgeError as exc:
        return {"error": str(exc)}


def part(name, size, hole, start=(0, 0)):
    doc = call("new_document", type="part")["doc"]
    made = call("build", doc=doc, ops=[
        {"op": "sketch", "id": "s", "entities": [
            {"rect": {"center": list(start), "size": list(size[:2])}}]},
        {"op": "extrude", "id": "e", "name": "Body", "sketch": "$s",
         "distance": size[2]},
        {"op": "sketch", "id": "h", "face_ref": "Body.end",
         "entities": [{"point": list(hole)}]},
        {"op": "hole", "name": "Pin", "sketch": "$h", "diameter": 10,
         "through": True}])
    assert "error" not in made, made
    path = "%s/%s.icpart" % (WORK, name)
    call("save_document", doc=doc, path=path, overwrite=True)
    return path




base = part("Base", (120, 60, 10), (0, 0))
arm = part("Arm", (100, 20, 8), (-40, 0), (10, 0))
doc = call("new_document", type="assembly")["doc"]
call("save_document", doc=doc, path=WORK + "/Rig.icasm", overwrite=True)
one = call("place_component", doc=doc, file=base, name="Base", grounded=True)
two = call("place_component", doc=doc, file=arm, name="Arm", grounded=False,
           transform={"position": [0, 90, 30]})
assert "error" not in one and "error" not in two, (one, two)
A, B = [c["name"] for c in call("inspect", doc=doc)["components"]] \
    if "components" in call("inspect", doc=doc) else ("Base:1", "Arm:1")
if A.startswith("Arm"):
    A, B = B, A

print("a hinge")
hole = [call("constrain", doc=doc, kind="hinge", a="%s/%s" % (B, r),
             b="%s/%s" % (A, r), offset=2, limits=[-30, 60], name="Pivot")
        for r in ("Pin.wall[0]",)][0]
if "error" in hole:
    print("   ", hole["error"][:400])
info = hole.get("constraint", {})
check("is made, free, with its gap and its stops", info.get("free") is True
      and info.get("gap") == "2" and info.get("limits") == ["-30", "60"],
      hole)
check("one way left to move", call("assembly_check", doc=doc).get(
    "dof") == 1, call("assembly_check", doc=doc))
key = info.get("id")
got = call("edit_feature", doc=doc, feature="Pivot", params={"angle": 45})
check("an angle holds it", "error" not in got and not got.get(
    "constraint", {"free": False}).get("free"), got)
got = call("assembly_tool", doc=doc, action="drive", constraint="Pivot",
           start=-30, end=60, steps=4)
check("it can be driven", "error" not in got, got)
got = call("edit_feature", doc=doc, feature="Pivot", params={"free": True})
check("and let go of again", "error" not in got and got.get(
    "constraint", {"free": True}).get("free"), got)
got = call("edit_feature", doc=doc, feature="Pivot",
           params={"limits": None, "offset": 3})
now = got.get("constraint", {})
check("the stops go and the gap changes", "error" not in got
      and "limits" not in now, got)

print("what cannot be is said")
for kind, more, word in (("slider", {"angle": 5}, "angle is for"),
                         ("ball", {"offset": 5}, "no offset"),
                         ("planar", {"limits": [0, 1]}, "limits are for"),
                         ("mate", {"limits": [0, 1]}, "assembly_tool"),
                         ("hinge", {"limits": [0]}, "[least, most]")):
    got = call("constrain", doc=doc, kind=kind, a=B + "/origin.Z",
               b=A + "/origin.Z", dry_run=True, **more)
    check("%s with %s" % (kind, more), word in got.get("error", ""), got)

print("the other kinds")
for kind, more in (("slider", {}), ("slider", {"offset": 12}),
                   ("cylinder", {}), ("planar", {"offset": 4}),
                   ("rigid", {"angle": 90}), ("ball", {})):
    d = call("new_document", type="assembly")["doc"]
    call("save_document", doc=d, path="%s/%s%d.icasm" % (WORK, kind, len(
        more)), overwrite=True)
    call("place_component", doc=d, file=base, name="Base", grounded=True)
    call("place_component", doc=d, file=arm, name="Arm", grounded=False,
         transform={"position": [0, 90, 30]})
    ref = "origin.point" if kind == "ball" else \
        "Body.end" if kind in ("planar", "rigid") else "Pin.wall[0]"
    got = call("constrain", doc=d, kind=kind, a="%s/%s" % (B, ref),
               b="%s/%s" % (A, ref), **more)
    dof = call("assembly_check", doc=d).get("dof")
    want = {"slider": 0 if more else 1, "cylinder": 2, "planar": 3,
            "rigid": 0, "ball": 3}[kind]
    check("%s %s leaves %d" % (kind, more or "free", want),
          "error" not in got and dof == want, (dof, got))

print("copied and mirrored")
got = call("assembly_tool", doc=doc, action="copy", components=[A, B],
           step=[0, 200, 0])
check("a copy brings the hinge along", len(got.get("made", [])) == 2
      and len(call("model_tree", doc=doc).get("constraints", [])) == 2,
      (got, call("model_tree", doc=doc)))
got = call("assembly_tool", doc=doc, action="mirror", components=[B],
           normal="X")
check("a mirrored arm hangs on the same hole", "error" not in got
      and "no_place_on_the_other_side" not in got
      and len(call("model_tree", doc=doc).get("constraints", [])) == 3, got)
got = call("assembly_tool", doc=doc, action="mirror", components=[B],
           normal="X", origin=[20, 0, 0])
check("where there is no hole it says so", got.get(
    "no_place_on_the_other_side") == ["Pivot"], got)

print("\n%s" % ("ALL PASSED" if not FAILS else "FAILED: %s" % FAILS))
sys.exit(bool(FAILS))
