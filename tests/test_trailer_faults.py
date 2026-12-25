"""Faults found by an agent building a log trailer over MCP: things that
said "build ok" and were not, names that got lost, and labels."""
import base64
import io
import json
import math
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
WORK = tempfile.mkdtemp(prefix="ic_trailer_")
os.environ["INVENTCRAFT_CONFIG_DIR"] = os.path.join(WORK, "cfg")
import harness  # noqa: E402,F401

import numpy as np  # noqa: E402
from PIL import Image  # noqa: E402

from inventcraft.bridge.host import InProcessHost  # noqa: E402

FAILS = []
h = InProcessHost()


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)[:600]) if str(extra) and not cond else ""))
    if not cond:
        FAILS.append(name)


def call(op, **k):
    try:
        return h.call(op, k)
    except Exception as exc:                            # noqa: BLE001
        return {"ok": False, "error": {
            "kind": getattr(exc, "kind", type(exc).__name__),
            "message": str(exc), "hints": getattr(exc, "hints", [])}}


def make(ops, **k):
    d = call("new_document")["doc"]
    return d, call("build", doc=d, ops=ops, **k)


def ext(name, plane, entities, distance, operation="join", **k):
    return [{"op": "sketch", "id": "s_" + name, "plane": plane,
             "entities": entities},
            dict({"op": "extrude", "name": name, "sketch": "$s_" + name,
                  "distance": distance, "operation": operation}, **k)]


def at(z):
    return {"origin": [0, 0, z], "normal": [0, 0, 1], "x": [1, 0, 0]}


def circle(x, y, d):
    return {"circle": {"center": [x, y], "d": d}}


def rect(x, y, w, t):
    return {"rect": {"center": [x, y], "size": [w, t]}}


print("a sketch goes on the plane it is given, by any of its names")
for key in ("plane", "plane_ref"):
    d, r = make([{"op": "workplane", "id": "w", "mode": "placed",
                  "origin": [300, 200, 100], "normal": [0, 0, 1]},
                 {"op": "sketch", "id": "s", key: "$w",
                  "entities": [circle(0, 0, 20)]},
                 {"op": "extrude", "sketch": "$s", "distance": 10}])
    box = r["after"].get("bbox_min") if r.get("ok") else r
    check(key, r.get("ok") and np.allclose(box, [290, 190, 100], atol=.01),
          box)
d, r = make([{"op": "sketch", "id": "s", "plane": "XY", "plane_ref": "XZ",
              "entities": [circle(0, 0, 20)]}])
check("two planes at once are refused", not r.get("ok"), r)

print("a sweep whose profile is far beside its path")
path = {"op": "sketch3d", "id": "r", "curves": [{"spline": [
    [1502.571, 187.298, 2478.62], [1533.488, 170.859, 2500.777],
    [1644.794, 111.677, 2616.208], [1754.259, 53.473, 2411.749],
    [1782.993, 38.195, 2377.736]]}]}
sweep = {"op": "sweep", "sketch_id": "$p", "path_id": "$r",
         "operation": "join"}
d, r = make([path, {"op": "sketch", "id": "p", "plane": "XY",
                    "entities": [circle(0, 0, 10)]}, sweep])
check("is an error and not the end of the program",
      not r.get("ok") and "beside its path" in str(r.get("error")), r)
d, r = make([path, {"op": "workplane", "id": "w", "mode": "line_point",
                    "refs": ["$r.start", "$r.start.point"]},
             {"op": "sketch", "id": "p", "plane_ref": "$w",
              "entities": [circle(0, 0, 10)]}, sweep])
check("the same hose with its profile in place builds",
      r.get("ok") and abs(r["after"]["volume"] - 39870) < 40, r)

print("a join or a cut goes to the solid it meets")
angle = ext("Angle", at(0), [{"polyline": [
    [0, 0], [100, 0], [100, 10], [10, 10], [10, 100], [0, 100]],
    "closed": True}], 20)
bar = ext("Bar", at(0), [circle(60, 60, 20)], 20, "new")
base = 38000 + math.pi * 100 * 20
d, r = make(angle + bar + ext("Cap", at(20), [circle(60, 60, 30)], 10))
check("a cap joins the bar it stands on, not the angle round it",
      r["after"]["solids"] == 2 and not r.get("warnings"), r.get("summary"))
d, r = make(angle + bar + ext("Slot", at(10), [rect(60, 60, 40, 5)], 20,
                              "cut"))
check("a slot cuts the bar", r["after"]["solids"] in (2, 3)
      and r["after"]["volume"] < base - 900, r.get("summary"))
two = ext("One", at(0), [rect(0, 0, 20, 20)], 10) + ext(
    "Two", at(0), [rect(40, 0, 20, 20)], 10, "new")
d, r = make(two + ext("Both", at(-1), [rect(20, 0, 200, 5)], 12, "cut"))
check("a cut through two solids says which one it left whole",
      any("Solid2" in w for w in r.get("warnings", [])), r.get("warnings"))
check("and says so in the summary", "Solid2" in r.get("summary", ""),
      r.get("summary"))

print("outlines that miss by a hair")


def plate(gap):
    return [{"line": [[0, 0], [200, 0]]}, {"line": [[200, 0], [200, 100]]},
            {"line": [[200, 100], [0, 100]]},
            {"line": [[0, 100 + gap], [0, 0]]}]


for gap in (1e-6, 1e-5, 1e-3):
    d, r = make(ext("Plate", "XY", plate(gap) + [circle(100, 50, 40)], 8))
    check("a plate with a hole, %g mm open, is the plate" % gap,
          r.get("ok") and abs(r["after"]["volume"] - 149947) < 5,
          r.get("summary") or r)
e = 1e-6
d, r = make(ext("Stadium", "XZ", [
    {"line": [[0, -20], [100, -20]]},
    {"arc": {"center": [100, 0], "r": 20 + e, "start": 270, "end": 450}},
    {"line": [[100, 20], [0, 20]]},
    {"arc": {"center": [0, 0], "r": 20 + e, "start": 90, "end": 270}}], 8))
check("lines and arcs too", r.get("ok"), r.get("error"))
d, r = make(ext("Plate", "XY", plate(0.1) + [circle(100, 50, 40)], 8))
check("open by more, beside another shape, it is said",
      any("is open and was left out" in w for w in r.get("warnings", [])),
      r.get("warnings"))
d, r = make(ext("Plate", "XY", plate(0.1), 8))
check("alone it is refused, saying where", not r.get("ok")
      and "misses" in r["error"]["message"] and "0.1" in
      r["error"]["message"], r.get("error"))
call("build", doc=d, ops=[{"op": "sketch", "id": "s", "name": "S",
                           "entities": plate(0.1)}])
r = call("sketch_status", doc=d, sketch="S")
check("sketch_status shows the two ends and the gap",
      r["open_ends"] and abs(r["open_ends"][0]["gap_mm"] - 0.1) < 1e-6
      and len(r["open_ends"][0]["ends"]) == 2, r.get("open_ends"))

print("a face given to a chamfer or a fillet")
box = ext("P", at(0), [rect(0, 0, 60, 40)], 10)
for op, size in (("chamfer", "distance"), ("fillet", "radius")):
    for word, refs in (("one face", ["P.end"]),
                       ("a query", [{"faces": {"at": "+z"}}])):
        d, r = make(box + [{"op": op, "refs": refs, size: 1}])
        check("%s, %s" % (op, word), r.get("ok")
              and r["after"]["faces"] == 10, r.get("error") or r["summary"])
again = [o for o in call("read_ir", doc=d)["ops"]]
d, r = make(again)
check("a part read out builds the same again",
      r.get("ok") and r["after"]["faces"] == 10, r.get("error"))

print("names")
d, r = make(ext("Plate", "XY", [rect(0, 0, 80, 40)], 10) + ext(
    "Cut", "XY", [dict(circle(20, 0, 10), id="c")], 10, "cut") + [
    {"op": "sketch", "id": "far", "plane": {
        "origin": [0, 40, 0], "normal": [0, -1, 0], "x": [1, 0, 0]},
     "entities": [circle(-20, 5, 4)]},
    {"op": "extrude", "name": "Across", "sketch": "$far", "distance": 80,
     "operation": "cut"}])
part = os.path.join(WORK, "Named.icpart")
call("save_document", doc=d, path=part)
r = call("measure", doc=d, a="Across.side(nothing)")
listed = str(r["error"]["hints"])
check("a circle is listed by its real size", "d 4 " in listed, listed)
number = listed.split(" circle")[0].split("#")[-1]
r = call("measure", doc=d, a="Across.side(#%s)" % number)
check("and what is listed can be used", "error" not in r, r.get("error"))
r = call("measure", doc=d, a="Plate.middle")
check("no talk of phases", "Phase" not in str(r), r)
call("close_document", doc=d)
d = call("open_document", path=part)["doc"]
r = call("measure", doc=d, a="Cut.side(c)")
check("a name is kept in the file", "error" not in r, r.get("error"))
a = call("new_document", type="assembly")["doc"]
call("place_component", doc=a, file=part, name="N", grounded=True)
r = call("measure", doc=a, a="N:1/Cut.side(c)")
check("and is good from an assembly", "error" not in r, r.get("error"))

print("decals")
yellow, sticker = (242, 178, 10), os.path.join(WORK, "paper.png")
im = Image.new("RGBA", (200, 100), (255, 255, 255, 255))
im.paste((255, 0, 0, 255), (0, 0, 100, 50))         # top left
im.save(sticker)
d, r = make(ext("Block", at(0), [rect(0, 0, 200, 100)], 10) + [
    {"op": "decal", "refs": ["Block.end"], "image_path": sticker,
     "width": 120}, {"op": "properties", "appearance": "#f2b20a"}])
check("image_path is the picture", r.get("ok"), r.get("error"))
check("nothing hangs over", not r.get("warnings"), r.get("warnings"))


def picture(doc, **k):
    got = call("render_view", doc=doc, view="top", style="shaded",
               width=400, height=300, **k)
    return np.asarray(Image.open(io.BytesIO(base64.b64decode(
        got["png_base64"]))).convert("RGB")).astype(int), got


pic, _ = picture(d)
low, right = pic[165, 225], pic[135, 165]
check("white paper on yellow paint is white in the picture",
      low.min() > 0.93 * low.max() and low.min() > 170, low)
check("the picture is the right way up", right[0] > 2 * right[1], right)
check("and beside it is the paint", pic[150, 60][2] < 0.5 * pic[150, 60][0],
      pic[150, 60])
r = call("render_view", doc=d, view="top", style="lines")
check("a line drawing says it leaves decals out",
      "decal" in r.get("note", ""), r.get("note"))
d2, r = make(ext("Block", at(0), [rect(0, 0, 100, 100)], 10) + [
    {"op": "decal", "refs": ["Block.end"], "image": sticker, "width": 300}])
check("one larger than its face says so",
      any("hangs over" in w for w in r.get("warnings", [])),
      r.get("warnings"))
part = os.path.join(WORK, "Labelled.icpart")
call("save_document", doc=d, path=part)
a = call("new_document", type="assembly")["doc"]
call("place_component", doc=a, file=part, name="L", grounded=True,
     transform={"position": [500, 0, 0]})
pic, _ = picture(a)
check("the assembly shows it, where the part is",
      pic[165, 225].min() > 170, pic[165, 225])
check("and the part's colour, though never saved",
      pic[150, 60][2] < 0.5 * pic[150, 60][0], pic[150, 60])

call("save_document", doc=a, path=os.path.join(WORK, "First.icasm"))
pic, _ = picture(a)
check("and right after saving", pic[150, 60][2] < 0.5 * pic[150, 60][0],
      pic[150, 60])


print("an assembly")


def saved(name, ops):
    d, r = make(ops)
    check(name + " builds", r.get("ok"), r.get("error"))
    path = os.path.join(WORK, name + ".icpart")
    call("save_document", doc=d, path=path)
    call("close_document", doc=d)
    return path


def across(y, x=0, z=0):
    return {"origin": [x, y, z], "normal": [0, -1, 0], "x": [1, 0, 0]}


fork = saved("Fork", ext("Base", at(0), [rect(0, 0, 40, 60)], 10)
             + ext("Lug a", at(10), [rect(0, -25, 40, 10)], 40)
             + ext("Lug b", at(10), [rect(0, 25, 40, 10)], 40)
             + [{"op": "sketch", "id": "h", "plane": across(40),
                 "entities": [circle(0, 35, 12)]},
                {"op": "hole", "name": "Bore", "sketch": "$h",
                 "diameter": 12, "through": True}])
pin = saved("Pin", ext("Pin", across(0), [
    dict(circle(0, 0, 12), id="c")], 80))
a = call("new_document", type="assembly")["doc"]
call("place_component", doc=a, file=fork, name="Fork",
     transform={"position": [0, 0, 100]})
call("place_component", doc=a, file=pin, name="Pin",
     transform={"position": [200, 0, 0]})
r = call("constrain", doc=a, kind="hinge", a="Fork:1/Bore.wall[0]",
         b="Pin:1/Pin.side(c)", name="Turn")
check("a hole through two lugs is held by its axis",
      "error" not in r and any("one bore" in n for n in r.get("notes", [])), r)
check("a joint between two free parts holds",
      not any("no freedom" in w for w in r.get("warnings", [])),
      r.get("warnings"))
r = call("constrain", doc=a, kind="hinge", a="Fork:1/Bore.wall[0]",
         b="Pin:1/Pin.side(c)", name="Again")
check("said twice it takes nothing, and that is said",
      any("no freedom" in w for w in r.get("warnings", [])), r)

post = saved("Post", ext("Post", at(0), [rect(0, 0, 60, 60)], 300))
sub = call("new_document", type="assembly")["doc"]
call("place_component", doc=sub, file=post, name="Post", grounded=True)
call("place_component", doc=sub, file=fork, name="Fork", grounded=True,
     transform={"position": [0, 0, 300]})
frame = os.path.join(WORK, "Frame.icasm")
call("save_document", doc=sub, path=frame)
top = call("new_document", type="assembly")["doc"]
call("place_component", doc=top, file=frame, name="Frame", grounded=True,
     transform={"position": [1000, 0, 0],
                "rotate": {"axis": [0, 0, 1], "angle": 90}})
call("place_component", doc=top, file=pin, name="Pin")
found = call("find_geometry", doc=top, what="face", where={
    "component": "Frame:1/Fork:1", "type": "cylinder", "hole": True})
r = call("constrain", doc=top, kind="hinge", a=found["items"][0]["ref"],
         b="Pin:1/Pin.side(c)", name="Turn")
check("a face of a part inside a sub-assembly holds a joint",
      "error" not in r, r)
box = call("inspect", doc=top)
r = call("find_geometry", doc=top, what="face", where={
    "component": "Pin:1", "type": "cylinder"})["items"][0]
check("and the part goes there", abs(r["centre"][0] - 1000) < 60
      and abs(r["centre"][2] - 335) < .01, r)
path = os.path.join(WORK, "Top.icasm")
call("save_document", doc=top, path=path)
call("close_document", doc=top)
top = call("open_document", path=path)["doc"]
r = call("assembly_check", doc=top, interference=False)
check("and holds after opening it again", r.get("ok", True)
      and "Turn" not in str(r.get("errors")), r)
m = call("inspect", doc=top)
check("its size is that of its parts", abs(m["volume"] - (
    300 * 3600 + 40 * 60 * 10 + 2 * 400 * 40 - 2 * math.pi * 36 * 10
    + math.pi * 36 * 80)) < 1, m["volume"])


print("a cylinder of a crane made 53 mm longer in one go")
from inventcraft.core import constraints3d as c3  # noqa: E402
with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "data",
                       "crane_joints.json"), encoding="utf-8") as fh:
    crane = json.load(fh)


def driven(more, places=None):
    """The crane with its lift cylinder this much longer."""
    stand = places or {int(k): c3.Placement(list(p), list(r))
                       for k, (p, r) in crane["places"].items()}
    stand = {k: v.copy() for k, v in stand.items()}
    asked = [c3.ResolvedConstraint(
        id=j["id"], kind=j["kind"], occ_a=j["a"], occ_b=j["b"],
        frame_a=c3.Frame(*j["fa"]), frame_b=c3.Frame(*j["fb"]),
        offset=j["offset"] + (more if j["lift"] else 0.0), flip=j["flip"],
        gap=j["gap"], loose=j["loose"],
        across=j["across"] and tuple(map(tuple, j["across"])))
        for j in crane["joints"]]
    return c3.solve(stand, asked, crane["free"]), stand


got, stand = driven(53.3)
tip = stand[crane["tip"]].position[2]
check("it goes there", got.ok, got.message)
check("the elbow is where the geometry says", abs(tip - 2764.49) < 0.05, tip)
small, there = None, None
for k in range(1, 6):
    small, there = driven(10.66 * k, there)
check("the same place as in small steps", small.ok and abs(
    there[crane["tip"]].position[2] - tip) < 0.05,
    there[crane["tip"]].position)
back, there = driven(0.0, stand)
check("and back again", back.ok and abs(
    there[crane["tip"]].position[2] - 2426.93) < 0.05,
    there[crane["tip"]].position)

print("a stress study of a shaft whose collar leaves a narrow ring")


def round_(name, x, dia, long):
    return ext(name, {"origin": [x, 0, 0], "normal": [1, 0, 0],
                      "x": [0, 1, 0]}, [circle(0, 0, dia)], long)


d, r = make(round_("Axle", 0, 60, 100) + round_("Collar", 20, 80, 15)
            + round_("Bead", 35, 70, 5) + [
    {"op": "chamfer", "edges": [{"near": [40, 35, 0], "count": 1}],
     "distance": 4.5}])
call("properties", doc=d, material="Steel, Mild")
from inventcraft.simulation import study                     # noqa: E402

if study.available():       # Linux on ARM has no mesher to install
    print("not here: " + study.available())
else:
    r = call("simulate", doc=d, kind="stress",
             supports=[{"kind": "fixed", "refs": ["Axle.start"]}],
             loads=[{"kind": "force", "refs": ["Axle.end"], "value": 1000,
                     "direction": "+Z"}], fineness=0.4)
    check("solves, with smaller elements, and says so", "error" not in r
          and "would not mesh" in str(r), str(r)[:400])

harness.finish(FAILS) if hasattr(harness, "finish") else None
print("ALL PASSED" if not FAILS else "FAILED: %s" % FAILS)
sys.exit(1 if FAILS else 0)
