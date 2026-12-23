"""The surface tools as steps of the tree: they build the volumes and areas
they should, follow a size changed before them, and come back the same from
a file, from the results kept on disk and from a worker."""
import math
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402,F401

from inventcraft.bridge.host import InProcessHost  # noqa: E402
from inventcraft.core import features as F, kernel as k, surfaces  # noqa: E402
from inventcraft.core import surfacefeatures as sf  # noqa: E402
from inventcraft.core.document import Document  # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)[:600]) if extra != "" and not cond else ""),
          flush=True)
    if not cond:
        FAILS.append(name)


def near(a, b, tol=1e-3):
    return abs(a - b) <= tol * max(1.0, abs(b))


host = InProcessHost()


def part(*ops):
    h = host.call("new_document", {"type": "part"})["doc"]
    host.call("build", {"doc": h, "ops": list(ops)})
    return host.workspace.get(h).document


def add(doc, feature):
    feature.id = max([f.id for f in doc.features] or [0]) + 1
    doc.features.append(feature)
    doc.rebuild()
    return feature


def said(doc):
    return [f.error for f in doc.features if f.error]


def picks(doc, kind, want):
    pool = (k.edges if kind == "edge" else k.faces)(doc.everything)
    refs = F.RefSet()
    refs.capture_from(doc.everything, kind, [s for s in pool if want(s)])
    return refs


def level(z):
    def at(s):
        b = k.bounding_box(s)
        return abs(b[2] - z) < 0.01 and abs(b[5] - z) < 0.01
    return at


BLOCK = [
    {"op": "sketch", "id": "base", "plane": "XY",
     "entities": [{"rect": {"size": [40, 30], "center": [20, 15]}}]},
    {"op": "extrude", "id": "block", "sketch": "$base", "distance": 20}]
DISC = [
    {"op": "sketch", "id": "base", "plane": "XY",
     "entities": [{"circle": {"center": [0, 0], "r": 10}}]},
    {"op": "extrude", "id": "tube", "sketch": "$base", "distance": 30}]
LINE = [{"op": "sketch", "id": "base", "plane": "XY",
         "entities": [{"line": [[5, 0], [5, 20]]}]}]


def one(doc, cls):
    return next(f for f in doc.features if isinstance(f, cls))


print("Surface as an output")
doc = part(*DISC)
one(doc, F.ExtrudeFeature).operation = F.SURFACE
doc.rebuild()
check("an extrusion's sides, ends open", not said(doc) and not doc.bodies
      and len(doc.quilts) == 1 and near(surfaces.area(doc.quilts[0].shape),
                                        2 * math.pi * 300),
      (said(doc), [surfaces.area(q.shape) for q in doc.quilts]))
rim = picks(doc, "edge", level(30))
check("its rim can be picked", len(rim) == 1, len(rim))
foot = picks(doc, "edge", level(0))
add(doc, sf.PatchFeature(edges=rim, condition="tangent"))
add(doc, sf.PatchFeature(edges=foot, name="Floor"))
add(doc, sf.StitchFeature(surfaces=[q.name for q in doc.quilts],
                          tolerance="0.05"))
half = math.pi * 100 * 30 + 2 / 3 * math.pi * 1000
check("patched, floored and stitched: a solid", not said(doc)
      and len(doc.bodies) == 1 and not doc.quilts
      and near(k.volume(doc.shape), half, 0.02),
      (said(doc), len(doc.bodies), len(doc.quilts)))
for size in ("50", "120"):              # 120: the foot is nearer than the rim
    one(doc, F.ExtrudeFeature).distance = size
    doc.rebuild()
    check("a size changed before them carries through, %s" % size,
          not said(doc) and near(k.volume(doc.shape), half + math.pi * 100 * (
              float(size) - 30), 0.02), said(doc))
volume = k.volume(doc.shape)
again = Document()
again.load_dict(doc.to_dict())
again.rebuild()
check("and through a file", not said(again) and doc.shape is not None
      and near(k.volume(again.shape), volume), said(again))

print("an open line")
doc = part(*LINE)
sid = one(doc, F.SketchFeature).id
add(doc, F.ExtrudeFeature(sketch_id=sid, distance="10", operation=F.SURFACE))
check("pushed", not said(doc) and near(surfaces.area(doc.quilts[0].shape),
                                       200), said(doc))
edge = picks(doc, "edge", level(10))
add(doc, sf.ExtendFeature(edges=edge, distance="5"))
one(doc, F.ExtrudeFeature).distance = "70"
doc.rebuild()
check("its far edge is followed", not said(doc) and near(
    surfaces.area(doc.quilts[0].shape), 1500), said(doc))
del doc.features[-2:]
add(doc, F.RevolveFeature(sketch_id=sid, axis="Y", operation=F.SURFACE))
check("turned", not said(doc) and near(surfaces.area(doc.quilts[0].shape),
                                       2 * math.pi * 5 * 20), said(doc))
add(doc, sf.ThickenFeature(surfaces=["Surface1"], distance="1"))
wall = k.volume(doc.shape) if doc.shape is not None else 0
check("and given a wall", not said(doc) and doc.quilts and (
    near(wall, math.pi * 11 * 20) or near(wall, math.pi * 9 * 20)),
      (said(doc), wall))

print("the other sweeps")
RING = {"op": "sketch", "id": "a", "plane": "XY",
        "entities": [{"circle": {"center": [20, 0], "r": 3}}]}
doc = part(RING)
sid = one(doc, F.SketchFeature).id
add(doc, F.CoilFeature(sketch_id=sid, axis="Y", operation=F.SURFACE))
coil = one(doc, F.CoilFeature)
rims = surfaces.free_edges(doc.quilts[0].shape) if doc.quilts else []
check("a coil, open at both ends", not said(doc) and len(rims) == 2,
      (said(doc), len(rims)))
doc.features.remove(coil)
add(doc, F.RevolveFeature(sketch_id=sid, axis="Y", angle="90",
                          operation=F.SURFACE))
check("part of a turn is open at both ends", not said(doc) and near(
    surfaces.area(doc.quilts[0].shape), 2 * math.pi * 3 * math.pi * 10),
      said(doc))
one(doc, F.RevolveFeature).angle = "360"
doc.rebuild()
check("a whole turn has none", not said(doc) and near(
    surfaces.area(doc.quilts[0].shape), 2 * math.pi * 3 * math.pi * 40),
      said(doc))
doc = part({"op": "sketch", "id": "a", "plane": "XY",
            "entities": [{"circle": {"center": [0, 0], "r": 3}}]},
           {"op": "sketch", "id": "b", "plane": "XZ",
            "entities": [{"line": [[0, 0], [0, 40]]}]})
a, b = [f.id for f in doc.features if isinstance(f, F.SketchFeature)]
add(doc, F.SweepFeature(sketch_id=a, path_id=b, operation=F.SURFACE))
check("a sweep's sides", not said(doc) and near(
    surfaces.area(doc.quilts[0].shape), 2 * math.pi * 3 * 40), said(doc))
doc = part({"op": "sketch", "id": "a", "plane": "XY",
            "entities": [{"circle": {"center": [0, 0], "r": 10}}]},
           {"op": "workplane", "id": "up", "offset": 30, "base": "XY"},
           {"op": "sketch", "id": "b", "plane": "$up",
            "entities": [{"circle": {"center": [0, 0], "r": 10}}]})
a, b = [f.id for f in doc.features if isinstance(f, F.SketchFeature)]
add(doc, F.LoftFeature(sections=[a, b], operation=F.SURFACE))
check("a loft's sides", not said(doc) and near(
    surfaces.area(doc.quilts[0].shape), 2 * math.pi * 10 * 30), said(doc))

print("on a solid")
doc = part(*BLOCK)
add(doc, sf.OpenFaceFeature(faces=picks(doc, "face", level(20))))
check("a face taken off leaves a surface", not said(doc) and not doc.bodies
      and near(surfaces.area(doc.quilts[0].shape), 2 * 800 + 2 * 600 + 1200),
      said(doc))
add(doc, sf.ExtendFeature(edges=picks(doc, "edge", level(20)),
                          distance="5"))
check("run on", not said(doc) and near(k.bounding_box(
    doc.quilts[0].shape)[5], 25, 1e-2), said(doc))
add(doc, sf.TrimFeature(surface="Surface1", tool_name="YZ"))
check("a trim that misses says so", len(said(doc)) == 1, said(doc))
doc.features.pop()

doc = part(*BLOCK, {"op": "sketch", "id": "cutline", "plane": "XZ",
                    "entities": [{"line": [[-10, 12], [60, 12]]}]})
lid = [f for f in doc.features if isinstance(f, F.SketchFeature)][-1]
add(doc, F.ExtrudeFeature(sketch_id=lid.id, distance="100",
                          extent="symmetric", operation=F.SURFACE))
check("beside a solid it stays apart", not said(doc)
      and near(k.volume(doc.shape), 24000) and len(doc.quilts) == 1,
      said(doc))
step = add(doc, sf.ReplaceFaceFeature(faces=picks(doc, "face", level(20)),
                                      tool_name="Surface1"))
check("a face replaced", not said(doc)
      and near(k.volume(doc.shape), 40 * 30 * 12),
      (said(doc), k.volume(doc.shape)))
doc.features.remove(step)
add(doc, sf.SculptFeature(surfaces=["Surface1"], operation=F.CUT))
left = k.volume(doc.shape)
check("sculpted, and the surface used up", not said(doc) and not doc.quilts
      and (near(left, 14400) or near(left, 9600)), (said(doc), left))
one(doc, sf.SculptFeature).flip = True
doc.rebuild()
check("flipped keeps the rest", near(k.volume(doc.shape), 24000 - left),
      k.volume(doc.shape))
doc = part(*BLOCK)
top = picks(doc, "edge", level(20))
add(doc, sf.RuledFeature(edges=top, distance="10", kind="vector"))
check("a strip up from a solid's edges", not said(doc) and near(
    surfaces.area(doc.quilts[0].shape), 1400), said(doc))
add(doc, sf.RepairFeature())
check("nothing to mend, nothing changed", not said(doc)
      and near(k.volume(doc.shape), 24000), said(doc))
check("steps after a surface still see the solid alone",
      len(doc.bodies) == 1 and doc.quilts, "")

print("handed over by a worker")
from inventcraft.core import worker  # noqa: E402

data = doc.to_dict()
answer = Document()
answer.load_dict(data)
answer.apply_remote(worker._rebuild("quilts", "", data, False),
                    {"data": data})
check("solid and surface both arrive", len(answer.bodies) == 1
      and len(answer.quilts) == len(doc.quilts)
      and near(surfaces.area(answer.quilts[0].shape), 1400),
      (len(answer.bodies), len(answer.quilts)))

print("over the bridge")
h = host.call("new_document", {"type": "part"})["doc"]
r = host.call("build", {"doc": h, "ops": DISC[:1] + [
    {"op": "extrude", "id": "wall", "sketch": "$base", "distance": 30,
     "operation": "surface", "body_name": "Wall"},
    {"op": "surface_patch", "id": "dome", "condition": "tangent",
     "body_name": "Dome",
     "edges": {"edges": {"near": [10, 0, 30], "kind": "circle"}}},
    {"op": "surface_patch", "id": "floor", "body_name": "Floor",
     "edges": {"edges": {"near": [10, 0, 0], "kind": "circle"}}}]})
check("built, with the surfaces told", r["ok"] and not r.get("no_effect")
      and [s["name"] for s in r["surfaces"]] == ["Wall", "Dome", "Floor"]
      and r["surfaces"][0]["open_edges"] == 2, r)
check("in the summary too", "Wall 1884" in r["summary"].replace(",", ""),
      r["summary"])
r = host.call("model_tree", {"doc": h})
check("listed", r.get("surfaces") == ["Wall", "Dome", "Floor"], r)
picture = host.call("render_view", {"doc": h})
check("and drawn with no solid there", bool(picture), "")
r = host.call("build", {"doc": h, "ops": [
    {"op": "surface_stitch", "id": "all", "tolerance": 0.05,
     "surfaces": ["Wall", "Dome", "Floor"]}]})
check("stitched to a solid", r["ok"] and r["after"]["solids"] == 1
      and near(r["after"]["volume"], half, 0.02) and not r.get("surfaces"), r)

print("what cannot be")
doc = part(*BLOCK)
add(doc, sf.StitchFeature(surfaces=["Surface9"]))
check("a surface that is gone is named", "Surface9" in "".join(said(doc)),
      said(doc))
doc.features.pop()
add(doc, sf.PatchFeature())
check("nothing picked is said", "pick" in "".join(said(doc)), said(doc))

print("%d FAILED: %s" % (len(FAILS), FAILS) if FAILS else "all passed")
sys.exit(1 if FAILS else 0)
