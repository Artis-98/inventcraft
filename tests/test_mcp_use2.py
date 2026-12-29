"""Agents' tools, the second round: Convert Mesh, meshes opened, mirrored
holes, and small words that went wrong."""
import os
import sys
import tempfile
import zipfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import harness  # noqa: E402,F401

from inventcraft.bridge import ir                                # noqa: E402
from inventcraft.bridge.host import InProcessHost                # noqa: E402

FAILS = []
WORK = tempfile.mkdtemp(prefix="ic_use2_")
host = InProcessHost()


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + ascii(extra)[:600]) if extra != "" and not cond else ""),
          flush=True)
    if not cond:
        FAILS.append(name)


def call(op, **args):
    """The answer, or what it was refused with."""
    try:
        return host.call(op, args)
    except Exception as exc:                            # noqa: BLE001
        return {"refused": "%s %s" % (exc, getattr(exc, "hints", ""))}


def build(doc, *ops, **more):
    return call("build", doc=doc, ops=list(ops), **more)


def new():
    return call("new_document", type="part")["doc"]


def said(out):
    return str(out.get("error") or out.get("refused") or "")


def cut(name, *entities, depth=10):
    return [{"op": "sketch", "id": name, "plane": "XY",
             "entities": list(entities)},
            {"op": "extrude", "name": name + " cut", "sketch": "$" + name,
             "distance": depth, "operation": "cut"}]


def circle(x, y, d):
    return {"circle": {"center": [x, y], "d": d}}


def plate(*more):
    """An 80 x 50 x 10 plate in a new part, and what else is built on it."""
    doc = new()
    build(doc, {"op": "sketch", "id": "s", "plane": "XY", "entities": [
        {"rect": {"center": [0, 0], "size": [80, 50]}}]},
          {"op": "extrude", "name": "Plate", "sketch": "$s", "distance": 10})
    return doc, (build(doc, *more) if more else None)


def mesh_of(doc, name):
    path = os.path.join(WORK, name)
    out = call("export", doc=doc, path=path)
    assert os.path.exists(path), out
    return path


def imported(path, **fields):
    return dict({"op": "import", "name": "Mesh", "path": path,
                 "operation": "new"}, **fields)


HOLES, _out = plate(*cut("h", circle(-20, 0, 8), circle(20, 0, 5)))
MESH = mesh_of(HOLES, "holes.stl")

print("Convert Mesh")
about = ir.schema("convert_mesh")
check("it is described", "facets" in about["description"]
      and "12 corners" in about["description"], about["description"])
check("what it did last is not something to set",
      "done" not in about["properties"], list(about["properties"]))
DOC = new()
out = build(DOC, imported(MESH), {"op": "convert_mesh", "name": "Round"})
check("the answer says how many were made round", any(
    "2 holes and 0 posts made round" in n for n in out.get("notes", [])), out)
ops = ir.to_ir(host.workspace.get(DOC).document)
check("the recognition algorithm is described and pinned",
      "recognition" in about["description"] and ops[-1].get("recognition") == 1, ops)
replay = build(new(), *ops)
check("a replay rebuilds the two round holes", any(
    "2 holes and 0 posts made round" in n for n in replay.get("notes", [])), replay)
out = build(DOC, {"op": "convert_mesh"})
check("a second time: they are round already", "already" in said(out), out)
DOC, _out = plate()
out = build(DOC, {"op": "convert_mesh"})
check("nothing round at all is said", "No ring of facets" in said(out), out)
DOC, _out = plate({"op": "sketch", "id": "p", "plane": "XY",
                   "entities": [{"point": [0, 0]}]},
                  {"op": "hole", "name": "K", "sketch": "$p",
                   "hole_type": "countersink", "diameter": 5,
                   "through": True})
DOC2 = new()
out = build(DOC2, imported(mesh_of(DOC, "csk.stl")), {"op": "convert_mesh"})
check("a verified countersink is made round", any(
    "1 hole and 0 posts made round" in n for n in out.get("notes", [])), out)

print("a hole mirrored")
POINT = {"op": "sketch", "id": "p", "plane": "XY",
         "entities": [{"point": [-20, 15]}]}
HOLE = {"op": "hole", "name": "K", "sketch": "$p", "diameter": 5,
        "through": True}
MIRROR = {"op": "mirror", "name": "Other side", "parents": ["K"],
          "plane": "XZ"}
DOC, out = plate(POINT, HOLE)
one = 40000 - out["after"]["volume"]
out = build(DOC, MIRROR)
check("is there twice, and the first is not filled",
      abs(40000 - out["after"]["volume"] - 2 * one) < 0.01, out)
DOC, _out = plate(POINT, HOLE)
out = build(DOC, dict(MIRROR, scope="body"))
check("the whole body when asked, with a word about parents",
      abs(out["after"]["volume"] - 40000) < 0.01
      and "does not read parents" in str(out.get("warnings")), out)
host.workspace.get(DOC).document.features[-1].parents = [4]
ops = call("read_ir", doc=DOC)["ops"]
check("read back, it stays the whole body",
      "parents" not in ops[-1], ops[-1])
DOC, _out = plate(POINT, HOLE)
out = build(DOC, {"op": "mirror", "plane": "XZ"})
check("without parents it is the whole body, as before",
      out.get("ok") and abs(out["after"]["volume"] - 40000) < 0.01, out)

print("a mesh opened")
VERTS = [(x, y, z) for z in (0, 30) for x, y in ((0, 0), (10, 0), (10, 20),
                                                 (0, 20))]
TRIS = [(0, 2, 1), (0, 3, 2), (4, 5, 6), (4, 6, 7), (0, 1, 5), (0, 5, 4),
        (1, 2, 6), (1, 6, 5), (2, 3, 7), (2, 7, 6), (3, 0, 4), (3, 4, 7)]


def threemf(name, *items):
    """A 3MF with a plain box, 1, and an object made of it, 2."""
    path = os.path.join(WORK, name)
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("3D/3dmodel.model", (
            '<?xml version="1.0"?><model unit="millimeter" xmlns="http://'
            'schemas.microsoft.com/3dmanufacturing/core/2015/02"><resources>'
            '<object id="1" type="model"><mesh><vertices>%s</vertices>'
            '<triangles>%s</triangles></mesh></object><object id="2" '
            'type="model"><components><component objectid="1"/></components>'
            '</object></resources><build>%s</build></model>') % (
                "".join('<vertex x="%d" y="%d" z="%d"/>' % p for p in VERTS),
                "".join('<triangle v1="%d" v2="%d" v3="%d"/>' % t
                        for t in TRIS),
                "".join('<item objectid="%d"/>' % i for i in items)))
    return path


out = call("open_document", path=MESH)
check("an STL opens as a new part", out.get("type") == "part"
      and "convert_mesh" in out.get("note", ""), out)
if out.get("doc"):
    out = build(out["doc"], {"op": "convert_mesh"})
check("and can be made round there", out.get("ok"), out)
out = call("open_document", path=threemf("plain.3mf", 1))
check("a 3MF too, and one that is whole says nothing more",
      out.get("doc") and not out.get("warnings"), out)
MIXED = threemf("mixed.3mf", 1, 2)
out = call("open_document", path=MIXED)
check("what the reader leaves out is said", "1 object of mixed.3mf not "
      "imported" in str(out.get("warnings")), out)
out = build(new(), imported(MIXED))
check("by the import op as well, with a real file", "1 object of mixed.3mf "
      "not imported" in str(out.get("warnings")), out)
from inventcraft.core import meshimport                          # noqa: E402
advised, meshimport.SOLID_ADVISED = meshimport.SOLID_ADVISED, 5
out = call("open_document", path=MESH)
meshimport.SOLID_ADVISED = advised
check("a very large one comes in as triangles, and it says so",
      "nothing can be cut" in out.get("note", ""), out)
broken = os.path.join(WORK, "broken.3mf")
with open(broken, "wb") as f:
    f.write(b"not a mesh")
out = call("open_document", path=broken)
check("a broken one is refused by name", "broken.3mf could not be opened"
      in said(out), out)

print("axes and planes by their names")
ROW = {"op": "pattern", "name": "Row", "parents": ["K"], "count1": 3,
       "spacing1": 10, "dir1": "x"}
DOC, _out = plate(POINT, HOLE)
out = build(DOC, ROW)
check("a small x is X", out.get("ok"), out)
DOC, _out = plate(POINT, HOLE)
out = build(DOC, dict(MIRROR, plane="xz"))
check("a small xz is XZ", out.get("ok"), out)
out = build(DOC, {"op": "workplane", "name": "Up", "base": "xy",
                  "offset": 5})
check("for a work plane too", out.get("ok"), out)
out = build(DOC, dict(ROW, dir1="-X"))
check("-X: refused, with how to turn it round", "flip1" in said(out), out)
out = build(DOC, dict(ROW, dir1="X", spacing1=-5))
check("a negative spacing goes the other way", out.get("ok"), out)
out = build(DOC, dict(MIRROR, plane="Side"))
check("a plane that is not there names the real ones",
      "XY, XZ or YZ" in said(out), out)

print("counts")
DOC, _out = plate({"op": "parameter", "name": "L", "value": 26}, POINT, HOLE)
ROW["dir1"] = "X"
for count in (2.6, 0, -2, "2.6"):
    out = build(DOC, dict(ROW, count1=count))
    check("%r copies are refused" % (count,), "whole number" in said(out), out)
out = build(DOC, dict(ROW, count1="L/10"))
check("a sum that is not whole is built, and told", out.get("ok")
      and "L/10 is 2.6 now, taken as 3" in str(out.get("warnings")), out)
out = build(DOC, dict(ROW, name="Row 2", count1="3", spacing1=-5))
check("a whole one in words is not spoken of", out.get("ok")
      and "taken as" not in str(out.get("warnings")), out)
out = build(DOC, {"op": "hole", "sketch": "$Sketch1", "bearing_count": 1.5})
check("half a bearing is refused", "an integer" in said(out), out)

print("a mass without a material")
DOC, _out = plate()
out = call("inspect", doc=DOC)
check("it says that none is set", "no material" in out.get("mass_note", ""),
      out)
call("properties", doc=DOC, material="Steel, Mild")
out = call("inspect", doc=DOC)
check("and nothing once one is", out["material"] == "Steel, Mild"
      and "mass_note" not in out, out)

print("the texts name them")
import asyncio                                                  # noqa: E402
from inventcraft.mcp import server                              # noqa: E402
text = next(t.description for t in asyncio.run(server.server.list_tools())
            if t.name == "open_document")
check("open_document names the meshes it opens",
      all(w in text for w in ("STL", "OBJ", "3MF", "convert_mesh")), text)
with open(os.path.join(os.path.dirname(server.__file__), "skills",
                       "inventcraft", "guides", "import.md"),
          encoding="utf-8") as f:
    guide = f.read()
check("the import guide names Convert Mesh", "convert_mesh" in guide)

print("ok" if not FAILS else "FAILED: %s" % FAILS)
sys.stdout.flush()
os._exit(1 if FAILS else 0)
