"""0.6.0 batch 4: 3D printing, through the agent path and the core.

Screw holes by size (clearance, tapped, thread forming, heat insert,
captive nut) with printed sizes and a sacrificial bridge layer; teardrop
holes; the print check, orientation, time and filament, plates and batch
plans across the three printers; 3MF with colours, coloured STEP, and the
multi-file export.  Volumes and counts are checked against the hand
calculation, so a feature that quietly does nothing fails here.
"""

import math
import os
import sys
import tempfile
import zipfile

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)
sys.path.insert(0, os.path.join(REPO, "tests"))

import harness  # noqa: E402,F401

os.environ.setdefault("INVENTCRAFT_SETTINGS_ORG", "IITEG-tests")

from inventcraft.bridge.host import InProcessHost                       # noqa: E402
from inventcraft.core import holes, kernel                              # noqa: E402

FAILS = []
WORK = tempfile.mkdtemp(prefix="ic_batch4_")


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if extra and not cond else ""))
    if not cond:
        FAILS.append(name)


def near(a, b, tol=0.5):
    return a is not None and abs(a - b) <= tol


h = InProcessHost()


def build(ops):
    d = h.call("new_document", {})["doc"]
    r = h.call("build", {"doc": d, "ops": ops})
    return d, r


def volume_of(ops):
    d, r = build(ops)
    if not r.get("ok"):
        return None, r.get("error") or r
    return h.call("inspect", {"doc": d})["volume"], r


BOX = 40 * 40 * 20
PLATE = [{"op": "primitive", "kind": "box", "a": 40, "b": 40, "c": 20,
          "centred": True, "origin": [0, 0, 10]},
         {"op": "sketch", "id": "s", "plane": "XY",
          "entities": [{"point": [0, 0]}]}]


def hole(**kw):
    op = {"op": "hole", "sketch": "$s"}
    op.update(kw)
    return volume_of(PLATE + [op])


print("the screw table")
m3 = holes.find("m3")
check("M3 is in it", m3 is not None and m3.tap == 2.5)
check("printed clearance is 0.2 over ISO 273",
      near(holes.clearance(m3, "normal", "print"), 3.6, 1e-9))
check("machined is ISO 273 as it is",
      near(holes.clearance(m3, "close", "machine"), 3.2, 1e-9))

print("screw holes")
v, r = hole(hole_type="clearance", size="M3", process="machine")
check("an M3 clearance hole is 3.4 through",
      near(v, BOX - math.pi / 4 * 3.4 ** 2 * 20, 0.5), (v, r))
v, r = hole(hole_type="tapped", size="M4", through=False, depth=10)
check("an M4 tapped hole is a 3.3 drill, 10 deep",
      near(v, BOX - math.pi / 4 * 3.3 ** 2 * 10, 0.5), (v, r))
v, r = hole(hole_type="forming", size="M3", through=False, depth=8)
check("a thread forming M3 is 2.6",
      near(v, BOX - math.pi / 4 * 2.6 ** 2 * 8, 0.5), (v, r))
v, r = hole(hole_type="insert", size="M3", process="machine")
ins_d, ins_l = 4.0, 5.7 + 0.5
want = BOX - math.pi / 4 * (ins_d ** 2 * ins_l + 3.4 ** 2 * (20 - ins_l))
check("an M3 heat insert pocket over its clearance bore",
      near(v, want, 0.5), (v, want, r))
v, r = hole(hole_type="nut", size="M3", process="machine")
s, m = 5.5, 2.4
hexa = math.sqrt(3) / 2 * s * s
want = BOX - hexa * m - math.pi / 4 * 3.4 ** 2 * (20 - m)
check("an M3 captive nut is a 5.5 hex, 2.4 deep",
      near(v, want, 0.5), (v, want, r))
v2, r = hole(hole_type="nut", size="M3", process="machine",
             bridge_layer=0.2)
check("a bridge layer leaves one layer across the bore",
      v is not None and v2 is not None
      and near(v2 - v, math.pi / 4 * 3.4 ** 2 * 0.2, 0.05), (v, v2))
v, r = hole(hole_type="counterbore", diameter=3.4, cb_diameter=6.5,
            cb_depth=3)
v2, r = hole(hole_type="counterbore", diameter=3.4, cb_diameter=6.5,
             cb_depth=3, bridge_layer=0.3)
check("and under a counterbore too",
      v is not None and v2 is not None
      and near(v2 - v, math.pi / 4 * 3.4 ** 2 * 0.3, 0.05), (v, v2))
v, r = hole(hole_type="clearance", size="M7")
check("an unknown size says so", v is None and "M7" in str(r), r)

print("teardrops")
SIDE = [{"op": "primitive", "kind": "box", "a": 40, "b": 40, "c": 20,
         "centred": True, "origin": [0, 0, 10]},
        {"op": "sketch", "id": "t", "plane": "YZ",
         "entities": [{"point": [0, 10]}]},
        {"op": "hole", "sketch": "$t", "diameter": 8}]
v0, r = volume_of(SIDE)
check("a hole along X, on its side", near(
    v0, BOX - math.pi * 16 * 40, 1.0), (v0, r))
v1, r = volume_of(SIDE + [{"op": "teardrop", "up": "+Z"}])
check("a teardrop takes r squared (1 - pi/4) along it",
      v1 is not None and v0 is not None
      and near(v0 - v1, 16 * (1 - math.pi / 4) * 40, 1.0), (v0, v1, r))
v2, r = volume_of(SIDE + [{"op": "teardrop", "up": "+Z", "truncate": True}])
tip = (math.sqrt(2) - 1) ** 2 * 16
check("flat topped takes less, the tip left",
      v2 is not None and v0 is not None
      and near(v0 - v2, 16 * (1 - math.pi / 4) * 40 - tip * 40, 1.0),
      (v0, v2, r))
v3, r = volume_of(SIDE + [{"op": "teardrop", "up": "+X"}])
check("standing on its end there is nothing to do", v3 is None
      and "on its side" in str(r), r)

from inventcraft.core import printing, threemf, fileio, exportall  # noqa: E402

print("the print check")
cube = kernel.box(20, 20, 20)
rep = printing.check(cube, "Bambu A1 mini", "+Z")
check("a 20 mm cube fits the A1 mini", rep.fits is True, rep.text())
check("400 mm2 on the bed", near(rep.contact_area, 400, 1), rep.contact_area)
check("and nothing to complain about", not rep.problems, rep.text())
mushroom = kernel.boolean(kernel.box(10, 10, 10, (10, 10, 0)),
                          kernel.box(30, 30, 5, (0, 0, 10)), "join")
rep = printing.check(mushroom, "Bambu A1", "+Z")
kinds = {f.kind for f in rep.problems}
check("a 30 mm wide ceiling is too long a bridge", "bridge" in kinds,
      rep.text())
check("so it needs supports under 800 mm2",
      near(rep.support_area, 800, 2), rep.support_area)
big = kernel.box(300, 100, 10)
check("300 mm does not fit the A1",
      printing.check(big, "Bambu A1").fits is None)
check("but fits the Kobra 3 Max",
      printing.check(big, "Kobra").fits is True)
thin = kernel.box(20, 0.6, 10)
rep = printing.check(thin, "Bambu A1", "+Z")
check("a 0.6 mm wall is under two lines",
      any(f.kind == "wall" and not f.ok for f in rep.findings), rep.text())
d, r = build(SIDE)
part = h.workspace.get(d).document
rep = printing.check(part.shape, "Bambu A1", "+Z")
check("the hole on its side is pointed out",
      any(f.kind == "hole" for f in rep.problems), rep.text())

print("which way up")
best = printing.suggest(mushroom, "Bambu A1")
check("the mushroom goes on its cap", best[0].up == "-Z"
      and best[0].support_area < 1, [(c.up, c.score) for c in best])
check("with its reasons", any("no supports" in t for t in best[0].reasons),
      best[0].reasons)
down = printing.orient(mushroom, "-Z")
b = kernel.bounding_box(down)
check("turned over and set on the bed", near(b[2], 0, 1e-6)
      and near(b[5], 15, 1e-6) and near(b[0], 0, 1e-6), b)
check("extents follow the turn", printing.extents(
    kernel.box(10, 20, 30), "+X") == (30.0, 20.0, 10.0))

print("time and filament")
est = printing.estimate(cube, "Bambu A1", "+Z", "PLA")
check("a 20 mm cube is a few grams", 2 < est.grams < 8, est.text())
check("and a few minutes", 4 < est.minutes < 40, est.text())
check("metres follow from grams", near(
    est.metres, est.grams / 1.24 / (math.pi * 0.875 ** 2), 0.01))
tpu = printing.estimate(cube, "Bambu A1", "+Z", "TPU")
check("TPU is slower", tpu.minutes > est.minutes, (tpu.minutes,
                                                   est.minutes))

print("plates")
plates = printing.pack([("block", (50.0, 50.0, 10.0), 10)],
                       printing.printer("A1 mini"))
check("ten 50 mm blocks are 9 and 1 on the A1 mini",
      [len(pl) for pl in plates] == [9, 1], [len(pl) for pl in plates])
inside = all(0 <= q.x and q.x + 50 <= 180 and q.y + 50 <= 180
             for pl in plates for q in pl)
check("all on the bed", inside)
block = kernel.box(50, 50, 10)
files = threemf.write_plates(os.path.join(WORK, "blocks.3mf"), plates,
                             {"block": block}, {"block": "+Z"},
                             {"block": "#3366cc"}, foot=0.3)
check("one 3MF a plate", len(files) == 2 and all(
    os.path.exists(f) for f in files), files)
objs, tris, cols = threemf.read_counts(files[0])
check("nine objects on the first, one blue", objs == 9
      and cols == ["#3366CCFF"], (objs, cols))
with zipfile.ZipFile(files[0]) as z:
    names = set(z.namelist())
check("a proper 3MF package", {"[Content_Types].xml", "_rels/.rels",
                               "3D/3dmodel.model"} <= names, names)
foot = printing.elephant_foot(block, 0.3)
check("elephant foot takes a chamfer off the bottom", near(
    kernel.volume(block) - kernel.volume(foot), 4 * 50 * 0.045, 0.2),
    kernel.volume(block) - kernel.volume(foot))

print("a week's printing")
plans = printing.plan([printing.Job("cube", cube, 30)])
total = sum(sum(pl.copies.values()) for pl in plans)
check("all 30 copies placed", total == 30, [pl.text() for pl in plans])
check("spread over all three", all(pl.copies for pl in plans),
      [pl.text() for pl in plans])
spans = [pl.minutes for pl in plans]
check("finishing close together", max(spans) < 1.6 * min(spans), spans)
plans = printing.plan([printing.Job("long", big, 2)])
check("a part only the Kobra takes goes to the Kobra",
      [sum(pl.copies.values()) for pl in plans] == [0, 0, 2],
      [pl.text() for pl in plans])

print("colours out")
d, r = build([
    {"op": "primitive", "kind": "box", "a": 20, "b": 20, "c": 10,
     "body_name": "Base"},
    {"op": "primitive", "kind": "box", "a": 10, "b": 10, "c": 5,
     "origin": [40, 0, 0], "operation": "new", "body_name": "Cap"}])
check("two bodies", r.get("ok"), r)
part = h.workspace.get(d).document
part.body_colours = {"Base": "#ff0000", "Cap": "#00aa00"}
parts = part.coloured_bodies()
check("each with its colour", [c for _n, _s, c in parts]
      == ["#ff0000", "#00aa00"], [(n, c) for n, _s, c in parts])
step = os.path.join(WORK, "two.step")
fileio.write_step_parts(parts, step)
check("the STEP carries the names and colours", sorted(
    fileio.step_colours(step)) == [("Base", "#ff0000"),
                                   ("Cap", "#00aa00")],
    fileio.step_colours(step))
p3 = threemf.write(os.path.join(WORK, "two.3mf"), parts)
objs, tris, cols = threemf.read_counts(p3)
check("the 3MF two objects in two colours", objs == 2 and cols ==
      ["#FF0000FF", "#00AA00FF"], (objs, cols))

print("export everything at once")
folder = os.path.join(WORK, "out")

done = exportall.export_all(part, folder, name="Bracket")
names = sorted(os.path.basename(p) for p in done["written"])
check("STEP, STL, 3MF and the parts list", names == [
    "Bracket BOM.csv", "Bracket.3mf", "Bracket.step", "Bracket.stl"],
    names)
check("the DXF skipped, it is not a plate",
      [k for k, _why in done["skipped"]] == ["dxf"], done["skipped"])
d, r = build([{"op": "primitive", "kind": "box", "a": 100, "b": 60,
               "c": 3}])
plate = h.workspace.get(d).document

done = exportall.export_all(plate, folder, ["dxf"], name="Plate")
check("a plate's profile as DXF", [os.path.basename(p) for p in
                                   done["written"]] == ["Plate.dxf"], done)


print("pad and pocket with a fit")
SQ = [{"op": "primitive", "kind": "box", "a": 40, "b": 40, "c": 20,
       "centred": True, "origin": [0, 0, 10]},
      {"op": "sketch", "id": "q", "plane": "XY",
       "entities": [{"rect": {"center": [0, 0], "size": [10, 10]}}]}]
v, r = volume_of(SQ + [{"op": "extrude", "sketch": "$q", "distance": 5,
                        "operation": "cut", "fit": 0.2}])
check("a pocket grows by the fit, 10.4 square",
      near(v, BOX - 10.4 ** 2 * 5, 0.5), (v, r))
v, r = volume_of(SQ + [{"op": "extrude", "sketch": "$q", "distance": 5,
                        "reversed": True, "fit": 0.2}])
check("a pad shrinks by it, 9.6 square",
      near(v, BOX + 9.6 ** 2 * 5, 0.5), (v, r))


print("modelled threads to print")
ROD = [{"op": "primitive", "kind": "cylinder", "a": 4, "b": 20}]


def threaded(**kw):
    op = {"op": "thread", "refs": {"faces": {"kind": "cylinder"}},
          "pitch": 1.25, "diameter": 8, "modelled": True}
    op.update(kw)
    return volume_of(ROD + [op])


rod = math.pi * 16 * 20
v, r = threaded(profile="iso")
check("an M8 thread cut into an 8 mm rod, about 175 mm3 out",
      v is not None and 150 < rod - v < 200, (v and rod - v, r))
v2, r = threaded(profile="iso", clearance=0.3)
check("clearance takes more", v is not None and v2 is not None
      and v2 < v - 5, (v, v2, r))
v3, r = threaded(profile="printable")
check("the printable form is shallower", v3 is not None and v is not None
      and rod - v3 < rod - v, (v, v3, r))
v, r = volume_of(ROD + [{"op": "thread", "refs": {"faces": {
    "kind": "cylinder"}}, "pitch": 1.25, "diameter": 8}])
check("a cosmetic thread leaves the rod as it is", near(v, rod, 0.5), (v, r))


print("split for the bed")
d, r = build([{"op": "primitive", "kind": "box", "a": 300, "b": 100,
               "c": 10},
              {"op": "bed_split", "printer": "Bambu A1",
               "pin_diameter": 4, "pin_depth": 6}])
check("it builds", r.get("ok"), r)
part = h.workspace.get(d).document
names = [b.name for b in part.bodies if b.valid]
pieces = [b for b in part.bodies if b.valid and not b.name.startswith("Pin")]
pins = [b for b in part.bodies if b.valid and b.name.startswith("Pin")]
check("two pieces and their pins", len(pieces) == 2 and len(pins) >= 2,
      names)
check("each piece fits the A1", all(printing.check(
    b.shape, "Bambu A1").fits is not None for b in pieces))
want = 300 * 100 * 10 - len(pins) * math.pi / 4 * 4.15 ** 2 * 12
got = sum(kernel.volume(b.shape) for b in pieces)
check("the pin holes are in both halves", near(got, want, 2.0), (got, want))
check("each pin a little shorter than its two holes",
      all(near(kernel.volume(p.shape), math.pi * 4 * (12 - 0.4), 0.2)
          for p in pins), [kernel.volume(p.shape) for p in pins])
v, r = volume_of([{"op": "primitive", "kind": "box", "a": 50, "b": 50,
                   "c": 10}, {"op": "bed_split"}])
check("a part that fits is left alone, and says so",
      v is None and "already fits" in str(r), r)

print("lightening windows")
PL = [{"op": "primitive", "kind": "box", "a": 100, "b": 60, "c": 3}]
v, r = volume_of(PL + [{"op": "lightening",
                        "refs": {"faces": {"normal": "+z"}},
                        "cell": 20, "web": 3, "margin": 4, "corner": 2}])
check("windows take out a good part of the plate",
      v is not None and 0.35 < 1 - v / 18000 < 0.75, (v, r))
d, r = build(PL + [{"op": "lightening", "refs": {"faces": {
    "normal": "+z"}}, "cell": 20, "web": 3, "margin": 4}])
shape = h.workspace.get(d).document.shape
band = kernel.boolean(shape, kernel.box(92, 52, 3, (4, 4, 0)), "cut")
check("the margin round the edge is whole",
      near(kernel.volume(band), 18000 - 92 * 52 * 3, 1.0),
      kernel.volume(band))
v, r = volume_of(PL + [{"op": "lightening", "refs": {"faces": {
    "normal": "+z"}}, "web": 0.5}])
check("a web under two lines is refused", v is None and "two lines"
      in str(r), r)
v, r = volume_of(PL + [{"op": "lightening", "refs": {"faces": {
    "normal": "+z"}}, "pattern": "triangle", "cell": 20}])
check("triangles too", v is not None and v < 18000 * 0.8, (v, r))

print("plastic part features")
BASE = [{"op": "primitive", "kind": "box", "a": 60, "b": 60, "c": 3,
         "origin": [-30, -30, -3]},
        {"op": "sketch", "id": "p", "plane": "XY",
         "entities": [{"point": [0, 0]}, {"point": [15, 0]}]}]
v, r = volume_of(BASE + [{"op": "boss", "sketch": "$p", "outer": 8,
                          "hole": 2.6, "height": 10, "ribs": 0}])
want = 10800 + 2 * math.pi * 10 * (16 - 1.69)
check("two bosses with their holes", near(v, want, 1.0), (v, want, r))
v2, r = volume_of(BASE + [{"op": "boss", "sketch": "$p", "outer": 8,
                           "hole": 2.6, "height": 10, "ribs": 4}])
check("gussets add to them", v2 is not None and v is not None
      and v2 > v + 20, (v, v2, r))
v, r = volume_of(BASE + [{"op": "snap_fit", "sketch": "$p",
                          "length": 12, "thickness": 1.6, "width": 5,
                          "hook": 1}])
want = 10800 + 2 * (1.6 * 12 + 1 * 2 / 2) * 5
check("two snap hooks, beam and catch", near(v, want, 0.5), (v, want, r))
v, r = volume_of([{"op": "primitive", "kind": "box", "a": 60, "b": 40,
                   "c": 2, "centred": True, "origin": [0, 0, -1]},
                  {"op": "sketch", "id": "g", "plane": "XY",
                   "entities": [{"rect": {"center": [0, 0],
                                          "size": [40, 20]}}]},
                  {"op": "grill", "sketch": "$g", "slot": 3, "web": 2,
                   "margin": 3}])
stadium = 31 * 3 + math.pi * 1.5 ** 2
check("a grill of two whole slots", near(4800 - v if v else None,
                                         2 * stadium * 2, 3.0),
      (v and 4800 - v, 2 * stadium * 2, r))
v, r = volume_of([{"op": "primitive", "kind": "box", "a": 80, "b": 40,
                   "c": 1, "centred": True, "origin": [0, 0, -0.5]},
                  {"op": "sketch", "id": "g", "plane": "XY",
                   "entities": [{"rect": {"center": [0, 0],
                                          "size": [30, 36]}}]},
                  {"op": "grill", "sketch": "$g", "slot": 1, "web": 1,
                   "margin": 0.8, "pattern": "staggered", "length": 10,
                   "angle": 90}])
check("a living hinge, staggered slots", v is not None and v < 3200 - 100,
      (v, r))
CASE = [{"op": "primitive", "kind": "box", "a": 40, "b": 40, "c": 20},
        {"op": "shell", "thickness": 2,
         "refs": {"faces": {"normal": "+z"}}}]
v0, r = volume_of(CASE)
v, r = volume_of(CASE + [{"op": "lip", "refs": {"faces": {
    "normal": "+z"}}, "height": 1.5, "clearance": 0.15}])
check("a lip on the inner half of the rim",
      v is not None and near(v - v0, (37.85 ** 2 - 36 ** 2) * 1.5, 1.0),
      (v and v - v0, r))
v, r = volume_of(CASE + [{"op": "lip", "kind": "groove", "refs": {
    "faces": {"normal": "+z"}}, "height": 1.5, "clearance": 0.15}])
check("and its groove in the other half",
      v is not None and near(v0 - v, (38.15 ** 2 - 36 ** 2) * 1.65, 1.0),
      (v and v0 - v, r))

print("a print-in-place hinge")
d, r = build([{"op": "hinge", "length": 40, "knuckles": 5}])
check("it builds", r.get("ok"), r)
part = h.workspace.get(d).document
leaves = [b for b in part.bodies if b.valid]
check("two leaves", len(leaves) == 2, [b.name for b in leaves])
if len(leaves) == 2:
    from OCP.BRepExtrema import BRepExtrema_DistShapeShape
    gap = BRepExtrema_DistShapeShape(leaves[0].shape, leaves[1].shape)
    check("they never touch: free to turn",
          gap.IsDone() and gap.Value() > 0.3, gap.Value())
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Common
    both = BRepAlgoAPI_Common(leaves[0].shape, leaves[1].shape)
    both.Build()
    check("and do not overlap", kernel.volume(both.Shape()) < 1e-6)


print("calibration coupons")
d, r = build([{"op": "coupon", "nominal": 5, "start": -0.2, "step": 0.1,
               "count": 7}])
check("a hole coupon builds", r.get("ok"), r)
part = h.workspace.get(d).document
body = [b for b in part.bodies if b.valid]
check("as a body of its own", len(body) == 1 and body[0].name == "Coupon",
      [b.name for b in body])
shape = body[0].shape
from OCP.BRepAdaptor import BRepAdaptor_Surface                    # noqa: E402
from OCP.GeomAbs import GeomAbs_SurfaceType                         # noqa: E402
radii = sorted({round(BRepAdaptor_Surface(f).Cylinder().Radius() * 2, 3)
                for f in kernel.faces(shape)
                if BRepAdaptor_Surface(f).GetType()
                == GeomAbs_SurfaceType.GeomAbs_Cylinder})
check("seven holes from 4.8 to 5.4", radii == [4.8, 4.9, 5.0, 5.1, 5.2,
                                               5.3, 5.4], radii)
b = kernel.bounding_box(shape)
plain = (b[3] - b[0]) * (b[4] - b[1]) * 3
holes_v = sum(math.pi / 4 * x * x * 3 for x in radii)
check("labels engraved too", kernel.volume(shape) < plain - holes_v - 1,
      (kernel.volume(shape), plain - holes_v))
v, r = volume_of([{"op": "coupon", "kind": "peg", "nominal": 5,
                   "count": 4}])
check("a peg coupon stands its pegs up", v is not None and r.get("ok"),
      r)

print("%d FAILURES" % len(FAILS) if FAILS else "ALL PASS")
sys.exit(1 if FAILS else 0)
