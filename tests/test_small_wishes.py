"""Small things people asked for: letters by the height of a capital, 3MF
names and positions, renaming a parameter, measuring to an origin plane,
the parts' own properties in the parts list, and links read again."""
import math
import os
import re
import sys
import tempfile
import zipfile

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                ".."))
sys.dont_write_bytecode = True

from inventcraft.bridge import ops  # noqa: E402
from inventcraft.bridge.errors import BridgeError  # noqa: E402
from inventcraft.bridge.workspace import Workspace  # noqa: E402
from inventcraft.core import kernel, threemf  # noqa: E402
from inventcraft.core.document import Document  # noqa: E402
from inventcraft.core.sketch import SketchText  # noqa: E402

FAILS = []


def check(name, ok, got=""):
    print("  %s  %s%s" % ("PASS" if ok else "FAIL", name,
                          "" if ok else "  %r" % (got,)))
    if not ok:
        FAILS.append(name)


def raised(fn):
    try:
        fn()
    except (BridgeError, ValueError) as exc:
        return "%s %s" % (exc, getattr(exc, "hints", ""))
    return ""


ws = Workspace()
WORK = tempfile.mkdtemp()


def call(method, **kw):
    return ops.call(ws, method, kw)


def part(name, *steps):
    doc = call("new_document")["doc"]
    made = call("build", doc=doc, ops=list(steps))
    if not made.get("ok", True) or made.get("errors"):
        print(made)
    path = os.path.join(WORK, name + ".icpart")
    call("save_document", doc=doc, path=path)
    return doc, path


def letter(what, at, **kw):
    return {"op": "sketch", "id": "s" + what, "plane": "XY", "entities": [
        {"text": dict(kw, text=what, at=at)}]}


print("letters by the height of a capital")
doc, _ = part("Letters", letter("H", [0, 0], cap_height=115.48,
                                font="Arial", bold=True),
              {"op": "extrude", "id": "Letter H", "sketch": "$sH",
               "distance": 0.4})
d = ws.get(doc).document
low, high = kernel.bounding_box(d.shape)[1], kernel.bounding_box(d.shape)[4]
check("an H of 115.48 is 115.48 tall", abs(high - low - 115.48) < 0.01,
      high - low)
old = SketchText(1, 2, "A").to_dict()
check("a text of before is written as before", "caps" not in old, old)
check("and read back", SketchText.from_dict(old).caps is False)
again = Document.load(os.path.join(WORK, "Letters.icpart"))
again.rebuild()
box = kernel.bounding_box(again.shape)
check("kept in the file", abs(box[4] - box[1] - 115.48) < 0.01, box)
got = call("build", doc=doc, ops=[letter("A", [0, 0], size=5, cap_height=5)])
check("size and cap_height together are refused",
      "not both" in str(got.get("error")), got.get("error"))

print("a 3MF says what things are, and where")
doc, path = part(
    "Two", {"op": "parameter", "name": "w", "value": "30"},
    {"op": "parameter", "name": "half", "value": "w / 2"},
    {"op": "sketch", "id": "a", "plane": "XY", "entities": [
        {"rect": {"corner": [50, 60], "size": ["w", 20]}}]},
    {"op": "extrude", "id": "e1", "name": "Body C", "sketch": "$a",
     "distance": 5},
    {"op": "sketch", "id": "b", "plane": "XY", "entities": [
        {"rect": {"corner": [100, 60], "size": ["half", 20]}}]},
    {"op": "extrude", "id": "e2", "name": "Body 9", "sketch": "$b",
     "distance": 5, "operation": "new_body"})
entry = ws.get(doc)


def read(path):
    with zipfile.ZipFile(path) as z:
        text = z.read("3D/3dmodel.model").decode("utf-8")
    xs = [float(v) for v in re.findall(r'<vertex x="([^"]+)"', text)]
    return re.findall(r'type="model" name="([^"]+)"', text), min(xs)


out = os.path.join(WORK, "two.3mf")
call("export", doc=doc, path=out)
names, x = read(out)
check("named for the features that made them", names == ["Body C", "Body 9"],
      names)
check("moved to the corner", abs(x) < 1e-6, x)
call("export", doc=doc, path=out, overwrite=True, keep_position=True)
check("or left where they are modelled", abs(read(out)[1] - 50) < 1e-6,
      read(out))
entry.document.rename_solid(entry.document.bodies[1].name, "Lid")
check("a name given in the tree wins", threemf.names_of(
    entry.document)[entry.document.bodies[1].name] == "Lid")
one = os.path.join(WORK, "one.3mf")
call("export", doc="", path=one) if False else threemf.write(
    one, threemf.pieces_of(again))
check("a part of one solid goes by its own name", read(one)[0] == ["Letters"],
      read(one)[0])

print("a parameter renamed")
got = call("properties", doc=doc, rename={"w": "width"})
rows = {p["name"]: p for p in got["parameters"]}
check("the new name, and what reads it follows", "width" in rows
      and "w" not in rows and rows["half"]["expression"] == "width / 2",
      rows)
check("the part is as it was", abs(entry.document.mass_properties()[
    "volume_mm3"] - (30 + 15) * 20 * 5) < 1e-3)
check("a taken name is refused and nothing moves", "already" in raised(
    lambda: call("properties", doc=doc, rename={"width": "half"}))
    and "width" in entry.document.params)
entry.document.undo()
check("one step to undo", "w" in entry.document.params, [
    p.name for p in entry.document.params])
entry.document.redo()

print("measured to an origin plane")
side = call("find_geometry", doc=doc, what="face", where={
    "normal": [-1, 0, 0]})
ref = side["items"][0]["ref"]
got = call("measure", doc=doc, a="origin.YZ", b=ref)
check("a face from the plane it is parallel to", got["min_distance"]
      == got["plane_gap"] and round(got["plane_gap"]) in (50, 100), got)
check("the plane alone says where it is", call(
    "measure", doc=doc, a="origin.XY")["a"]["kind"] == "plane")
got = call("measure", doc=doc, a="origin.Z", b="body:Solid1")
check("a body from an axis", abs(got["min_distance"] - math.hypot(50, 60))
      < 1e-3, got)
got = call("measure", doc=doc, a="origin.XY", b="origin.X")
check("a plane and an axis in it", got["min_distance"] == 0
      and got["angle"] == 0, got)

print("what is there, when a name is not")
said = raised(lambda: call("measure", doc=doc, a="Body C.side(#nope)"))
check("every line of the sketch, with its size", "#e" in said and
      "30 long" in said, said)

print("an assembly")
call("properties", doc=doc, props={"Make": "BUY", "PartNumber": "T-1"})
call("save_document", doc=doc)
asm = call("new_document", type="assembly")["doc"]
call("place_component", doc=asm, file=path, transform={"position": [0, 0, 0]})
call("place_component", doc=asm, file=path, transform={"position": [0, 0, 100]})
call("save_document", doc=asm, path=os.path.join(WORK, "Both.icasm"))
got = call("measure", doc=asm, a="Two:2/origin.XY", b="Two:1/origin.XY")
check("from one part's origin to the other's", got.get("plane_gap") == 100,
      got)
got = call("measure", doc=asm, a="origin.XY", b="Two:2")
check("from the assembly's own", got["min_distance"] == 100, got)
flat = call("bom", doc=asm, props=["Make"])["flat"]
check("the parts list has their own properties", flat[0]["properties"]
      == {"Make": "BUY"}, flat)
check("and leaves them out when not asked", "properties" not in call(
    "bom", doc=asm)["flat"][0] and "_own" not in call(
    "bom", doc=asm)["flat"][0])
from inventcraft.mcp import safety  # noqa: E402
check("looked for by them", len(safety.narrow(
    call("bom", doc=asm, props=["Make"]), ("flat",), "BUY")["flat"]) == 1)
call("properties", doc=asm, parameters={"gap": "7"})
call("constrain", doc=asm, kind="flush", a="Two:2/origin.XY",
     b="Two:1/origin.XY", offset="gap * 2")
a = ws.get(asm).document
call("properties", doc=asm, rename={"gap": "space"})
check("a parameter renamed there, offsets and all",
      a.constraints[-1].offset.replace(" ", "") == "space*2"
      and a.constraints[-1].error == "", a.constraints[-1])

print("links")
main, main_path = part("Main", {"op": "parameter", "name": "W", "value": "40"})
user, user_path = part("User", {"op": "parameter", "link": main_path},
                       {"op": "primitive", "kind": "box", "a": "W", "b": 10,
                        "c": 10})
check("taken from the other file", ws.get(user).document.params["W"].value
      == 40)
call("properties", doc=main, parameters={"W": "55"})
call("save_document", doc=main)
got = call("properties", doc=user, update_links=True)
check("read again in one call, and it says what changed", any(
    "W is 55" in s for s in got["links_updated"]), got["links_updated"])
check("and the part with it", abs(ws.get(user).document.mass_properties()[
    "volume_mm3"] - 5500) < 1e-3)
check("nothing the second time", call(
    "properties", doc=user, update_links=True)["links_updated"] == [])

print("%d FAILED: %s" % (len(FAILS), FAILS) if FAILS else "ALL PASSED")
sys.exit(1 if FAILS else 0)
