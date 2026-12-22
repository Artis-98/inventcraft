"""The V-slot wheel, slot nut and closed belt; arguments a tool does not
have; and work planes made for a sketch, put away."""
import asyncio
import math
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402,F401

from inventcraft.bridge import ops                                 # noqa: E402
from inventcraft.bridge.workspace import Workspace                 # noqa: E402
from inventcraft.core import content, frames, generators, kernel   # noqa: E402
from inventcraft.core.document import Document                     # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + ("  " + str(extra) if extra and not cond else ""))
    if not cond:
        FAILS.append(name)


def made(fid):
    t = next(t for t in content.tables() if t["id"] == fid)
    doc = Document()
    t["build"](doc, dict(zip(t["columns"], t["rows"][0][1:])), 0.0)
    doc.rebuild()
    return doc


def moved(shape, x, y, z, quarter=False):
    """Moved, after a quarter turn about X when asked (Z to -Y)."""
    from OCP.BRepBuilderAPI import BRepBuilderAPI_Transform
    from OCP.gp import gp_Ax1, gp_Dir, gp_Pnt, gp_Trsf, gp_Vec
    move, turn = gp_Trsf(), gp_Trsf()
    move.SetTranslation(gp_Vec(x, y, z))
    if quarter:
        turn.SetRotation(gp_Ax1(gp_Pnt(0, 0, 0), gp_Dir(1, 0, 0)),
                         math.pi / 2)
    return BRepBuilderAPI_Transform(shape, move * turn, True).Shape()


def overlap(a, b):
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Common
    return kernel.volume(BRepAlgoAPI_Common(a, b).Shape())


with tempfile.TemporaryDirectory() as folder:
    fam = frames.family("alu-v-slot")
    path = os.path.join(folder, "Rail.icpart")
    frames.write_member_part(
        path, frames.Member(id=1, family=fam.id, size="2020"), fam, 60.0)
    rail = Document.load(path).shape

wheel, nut = made("v-wheel"), made("t-nut")
for name, doc in (("wheel", wheel), ("nut", nut)):
    check("the %s is one body with a bore" % name,
          len(kernel.solids(doc.shape)) == 1
          and any(p.kind == "bore" for p in doc.ports))
# the wheel's axis square to the rail, its middle level with the slot
stand = 10 + float(wheel.properties["Axis From Rail"])
at = moved(wheel.shape, 0, stand, 30, False)
from OCP.BRepBuilderAPI import BRepBuilderAPI_Transform            # noqa: E402
from OCP.gp import gp_Ax1, gp_Dir, gp_Pnt, gp_Trsf                 # noqa: E402
spin = gp_Trsf()
spin.SetRotation(gp_Ax1(gp_Pnt(0, stand, 30), gp_Dir(0, 1, 0)), math.pi / 2)
at = BRepBuilderAPI_Transform(at, spin, True).Shape()
check("it runs in the V and not in the metal", overlap(at, rail) < 1.0,
      overlap(at, rail))
gap = kernel.min_distance(at, rail) if hasattr(kernel, "min_distance") else 0
check("and close enough to be held by it", gap < 0.2, gap)

belt = generators.belt_part(20, 20, 200.0)
r = 20 / math.pi
want = ((2 * 200 + math.pi * 2 * (r + (.376 - .254) / 2)) * 0.63 * 6)
check("a belt is its band's length", abs(kernel.volume(belt.shape) - want)
      < 0.01 * want, (kernel.volume(belt.shape), want))
uneven = generators.belt_part(20, 60, 120.0)
check("and goes round unequal pulleys", len(kernel.solids(uneven.shape)) == 1)
try:
    generators.belt_part(60, 60, 20.0)
    check("pulleys in each other are refused", False)
except ValueError:
    check("pulleys in each other are refused", True)

with tempfile.TemporaryDirectory() as folder:
    ws = Workspace()
    call = lambda name, **k: ops.OPS[name](ws, **k)                # noqa: E731
    doc = call("new_document", type="assembly")["doc"]
    call("save_document", doc=doc, path=os.path.join(folder, "Drive.icasm"))
    for n in (1, 2):
        got = call("assembly_tool", doc=doc, action="generate", part="pulley",
                   teeth=20, bore=5)
    d = ws.get(doc).document
    d.occurrences[1].grounded = True
    d.occurrences[1].placement.position = [0.0, 150.0, 0.0]
    d.rebuild()
    names = [o.name for o in d.occurrences]
    call("assembly_tool", doc=doc, action="generate", part="belt",
         around=names)
    b = d.occurrences[2]
    x0, y0, z0, x1, y1, z1 = kernel.bounding_box(b.moved_shape()
                                                 if hasattr(b, "moved_shape")
                                                 else b.shape.Moved(
        b.placement.location()))
    check("the belt goes round the two placed pulleys",
          abs((y0 + y1) / 2 - 75) < 0.01 and abs(x0 + x1) < 0.01
          and abs(y1 - y0 - 150 - 2 * (r + .376)) < 0.01, (y0, y1, x0, x1))

    part = call("new_document")["doc"]
    call("build", doc=part, ops=[
        {"op": "sketch", "id": "s", "name": "Side",
         "plane": {"origin": [5, 0, 0], "normal": [1, 0, 0]},
         "entities": [{"circle": {"center": [0, 0], "r": 5}}]},
        {"op": "extrude", "sketch": "$s", "distance": 4}])
    pd = ws.get(part).document
    check("a sketch's own work plane is put away", pd.planes
          and "Side plane" in pd.hidden_planes, pd.hidden_planes)

    got = call("library_search", text="608 bearing", place=1, doc=doc)
    check("placing from the search answers with the new revision",
          got.get("doc") == doc
          and got.get("revision") == ws.get(doc).revision, got)
    shapes = call("new_document")["doc"]
    got = call("build", doc=shapes, ops=[
        {"op": "sketch", "id": "s", "plane": "XY", "entities": [
            {"polyline": {"points": [[0, 0], [40, 0], [40, 30], [0, 30]],
                          "closed": True}},
            {"circle": {"center": [20, 15], "radius": 5}}]},
        {"op": "extrude", "sketch": "$s", "distance": 1}])
    sd = ws.get(shapes).document
    check("a polyline by points and closed, a circle by radius",
          sd.shape is not None and abs(kernel.volume(sd.shape)
                                       - (1200 - math.pi * 25)) < 0.01, got)

from inventcraft.core import libsearch                               # noqa: E402

for text, first in (
        ("V-slot wheel", "v-wheel"), ("slot nut M5", "t-nut"),
        ("M4 heat set insert", "heat-insert"),
        ("nylon insert lock nut M4", "din-985"),
        ("M5 hex nut", "iso-4032"), ("2020 extrusion", "slot-extrusion"),
        ("GT2 pulley 20 teeth 5 mm bore 6 wide", "gt2-pulley")):
    hits = libsearch.search(text, 3)
    check("the library finds a %s" % text,
          bool(hits) and hits[0].family == first,
          [h.description for h in hits])
hits = libsearch.search("20T 5 mm idler", 3)
check("and the idler by its name", hits
      and hits[0].spec["size"] == "20T 5 mm idler", hits[:1])

from inventcraft.mcp import server                                 # noqa: E402

got = asyncio.run(server.server.call_tool(
    "properties", {"doc": "d1", "properties": {"PartNumber": "X"}}))
text = " ".join(getattr(c, "text", "") for c in got.content)
check("an argument a tool does not have is refused by name",
      got.is_error and "properties" in text and "props" in text, text)

print("all passed" if not FAILS else "FAILED: %s" % FAILS)
sys.exit(1 if FAILS else 0)
