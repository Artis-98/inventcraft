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
check("a countersunk hole: seen, and why it stays", "round edge" in said(out)
      and "chamfered" in said(out), out)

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

print("ok" if not FAILS else "FAILED: %s" % FAILS)
sys.stdout.flush()
os._exit(1 if FAILS else 0)
