"""0.6.0 batch 3: sketching and part features, through the agent path.

Bearing seats and shafts by bearing name, the new sketch shapes, linear
diameter, variable fillets, two-distance and angle chamfers, and/or/not in
expressions, suppress_if, and DXF profiles with true arcs. Volumes are
checked against the hand calculation, so a feature that quietly does
nothing, or the wrong thing, fails here.
"""

import math
import os
import sys
import tempfile

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)
sys.path.insert(0, os.path.join(REPO, "tests"))

import harness  # noqa: E402,F401

os.environ.setdefault("INVENTCRAFT_SETTINGS_ORG", "IITEG-tests")

from inventcraft.bridge.host import InProcessHost                       # noqa: E402
from inventcraft.core import bearings                                    # noqa: E402

FAILS = []
WORK = tempfile.mkdtemp(prefix="ic_batch3_")


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if extra and not cond else ""))
    if not cond:
        FAILS.append(name)


def near(a, b, tol=0.5):
    return a is not None and abs(a - b) <= tol


h = InProcessHost()


def volume_of(ops):
    d = h.call("new_document", {})["doc"]
    r = h.call("build", {"doc": d, "ops": ops})
    if not r.get("ok"):
        return None, r.get("error") or r
    return h.call("inspect", {"doc": d})["volume"], r


print("the bearing table")
b = bearings.find("6805-2RS")
check("6805-2RS is 25 x 37 x 7", b is not None and
      (b.bore, b.outside, b.width) == (25, 37, 7))
check("608ZZ reads as 608", bearings.find("608ZZ").name == "608")
check("an unknown one is None", bearings.find("9999") is None)
check("the lands sit on the rings", b.bore < b.inner_land < b.outer_land
      < b.outside)

print("a seat for two 6805 side by side")
BOX = 60 * 60 * 20
v, r = volume_of([
    {"op": "primitive", "kind": "box", "a": 60, "b": 60, "c": 20,
     "centred": True, "origin": [0, 0, 10]},
    {"op": "sketch", "id": "s", "plane": "XY",
     "entities": [{"point": [0, 0]}]},
    {"op": "hole", "sketch": "$s", "hole_type": "bearing",
     "bearing": "6805-2RS", "bearing_count": 2, "fit": 0.1,
     "lead_in": 0}])
seat_d, shoulder = 37.1, b.outer_land
want = BOX - math.pi / 4 * (seat_d ** 2 * 14 + shoulder ** 2 * 6)
check("it builds", v is not None, r)
check("seat 37.1 x 14 then the shoulder bore through", near(v, want, 2.0),
      (v, want))

print("a blind seat")
v, r = volume_of([
    {"op": "primitive", "kind": "box", "a": 60, "b": 60, "c": 20,
     "centred": True, "origin": [0, 0, 10]},
    {"op": "sketch", "id": "s", "plane": "XY",
     "entities": [{"point": [0, 0]}]},
    {"op": "hole", "sketch": "$s", "hole_type": "bearing",
     "bearing": "608", "through": False, "lead_in": 0}])
check("a 22 x 7 pocket", near(v, BOX - math.pi / 4 * 22 ** 2 * 7, 2.0),
      (v, r))
v_lead, r = volume_of([
    {"op": "primitive", "kind": "box", "a": 60, "b": 60, "c": 20,
     "centred": True, "origin": [0, 0, 10]},
    {"op": "sketch", "id": "s", "plane": "XY",
     "entities": [{"point": [0, 0]}]},
    {"op": "hole", "sketch": "$s", "hole_type": "bearing",
     "bearing": "608", "through": False, "lead_in": 1}])
ring = math.pi * 2 * 11.33 * 0.5
check("a 1 mm lead-in takes its ring off the mouth",
      v is not None and v_lead is not None and near(v - v_lead, ring, 1.5),
      (v, v_lead, ring))

print("an unknown bearing")
v, r = volume_of([
    {"op": "primitive", "kind": "box", "a": 60, "b": 60, "c": 20},
    {"op": "sketch", "id": "s", "plane": "XY",
     "entities": [{"point": [10, 10]}]},
    {"op": "hole", "sketch": "$s", "hole_type": "bearing",
     "bearing": "nope"}])
check("fails, naming it", v is None and "nope" in str(r), r)

print("a shaft from its steps")
v, r = volume_of([
    {"op": "shaft", "axis": "Z", "chamfer": 0, "sections": [
        {"d": 10, "length": 20}, {"bearing": "6001"},
        {"d": "16", "length": 5}]}])
want = math.pi / 4 * (10 ** 2 * 20 + 12 ** 2 * 8 + 16 ** 2 * 5)
check("10 x 20, then a 6001's 12 x 8, then 16 x 5", near(v, want, 1.0),
      (v, want, r))
v2, r = volume_of([
    {"op": "shaft", "axis": "X", "chamfer": 0.5, "bore": 4,
     "sections": [{"d": 10, "length": 20}]}])
plain = math.pi / 4 * (100 - 16) * 20
check("a bore and chamfers take a little off", v2 is not None
      and plain - 10 < v2 < plain - 5, (v2, plain, r))

v3, r = volume_of([
    {"op": "shaft", "axis": "Z", "chamfer": 0, "sections": [
        {"d": 20, "length": 40, "flat": 2, "keyway": [6, 3],
         "groove": [1.3, 1, 10]}]}])
full = math.pi * 100 * 40
seg = 100 * math.acos(8 / 10) - 8 * math.sqrt(100 - 64)
key = 6 * 36 * (10 - 7) - 0
check("a flat, a keyway and a groove each take something",
      v3 is not None and full - v3 > seg * 40, (v3, full, r))

v4, r = volume_of([
    {"op": "shaft", "axis": "Z", "chamfer": 0, "sections": [
        {"d": 20, "length": 40, "flat": 2}]}])
check("a 2 mm flat takes exactly its segment", near(v4, full - seg * 40,
                                                     0.5), (v4, r))
v5, r = volume_of([
    {"op": "shaft", "axis": "Z", "chamfer": 0, "sections": [
        {"d": 20, "length": 40, "groove": [1.3, 1, 10]}]}])
check("a 1.3 x 1 groove takes its ring",
      near(v5, full - math.pi * (100 - 81) * 1.3, 0.5), (v5, r))

print("sketch shapes for agents")
for entity, want in (
        ({"slot": {"center": [0, 0], "length": 30, "width": 10}},
         30 * 10 + math.pi * 25),
        ({"rounded_rect": {"center": [0, 0], "size": [40, 20],
                           "r": 5}}, 800 - (4 - math.pi) * 25),
        ({"sector": {"center": [0, 0], "r": 20, "angle": 90}},
         math.pi * 400 / 4)):
    kind = next(iter(entity))
    v, r = volume_of([
        {"op": "sketch", "id": "s", "plane": "XY", "entities": [entity]},
        {"op": "extrude", "sketch": "$s", "distance": 1}])
    check("%s has the area it should" % kind, near(v, want, 0.5),
          (v, want, r))

print("linear diameter")
v, r = volume_of([
    {"op": "sketch", "id": "s", "plane": "XZ", "entities": [
        {"polyline": [[0, 0], [10, 0], [10, 50], [0, 50]], "closed": True,
         "id": "p"}],
     "constraints": [{"coincident": ["origin", "p.p0"]}],
     "dimensions": [{"diameter_about": ["p.p2", "p.s3"], "value": 60},
                    {"length": ["p.s1"], "value": 50}]},
    {"op": "revolve", "sketch": "$s", "axis": "Z"}])
check("a 60 diameter, 50 long turned shaft",
      near(v, math.pi * 30 ** 2 * 50, 30), (v, r))

print("fillets and chamfers")
CUBE = [{"op": "primitive", "kind": "box", "a": 40, "b": 40, "c": 40}]
v_fixed, _ = volume_of(CUBE + [{"op": "fillet", "edges": [
    {"along": "z", "near": [40, 40, 20], "count": 1}], "radius": 4}])
v_var, r = volume_of(CUBE + [{"op": "fillet", "edges": [
    {"along": "z", "near": [40, 40, 20], "count": 1}], "radius": 4,
    "radius2": 10}])
check("a 4 to 10 fillet takes more than a plain 4",
      v_fixed is not None and v_var is not None and v_var < v_fixed,
      (v_fixed, v_var, r))
v, r = volume_of(CUBE + [{"op": "chamfer", "edges": [
    {"along": "z", "near": [40, 40, 20], "count": 1}], "distance": 2,
    "distance2": 4}])
check("a 2 x 4 chamfer takes 4 x 40", near(v, 64000 - 4 * 40, 1.0),
      (v, r))

print("and, or and not in expressions, and suppress_if")
v, r = volume_of([
    {"op": "parameter", "name": "big", "value": 1},
    {"op": "parameter", "name": "holes", "value": 0},
    {"op": "primitive", "kind": "box", "a": 20, "b": 20, "c": 20},
    {"op": "sketch", "id": "s", "plane": "XY",
     "entities": [{"point": [10, 10]}]},
    {"op": "hole", "sketch": "$s", "diameter": 5,
     "suppress_if": "not holes and big > 0"}])
check("the hole is left out by its rule", near(v, 8000, 0.5),
      (v, r))

print("DXF profiles keep true arcs")
dxf = os.path.join(WORK, "plate.dxf")
with open(dxf, "w") as handle:
    handle.write("0\nSECTION\n2\nENTITIES\n"
                 "0\nCIRCLE\n8\n0\n10\n0\n20\n0\n40\n10\n"
                 "0\nENDSEC\n0\nEOF\n")
v, r = volume_of([
    {"op": "sketch", "id": "s", "plane": "XY",
     "entities": [{"dxf": {"file": dxf}}]},
    {"op": "extrude", "sketch": "$s", "distance": 1}])
check("a circle from a DXF is round, not faceted",
      near(v, math.pi * 100, 0.05), (v, r))

print("SVG outlines into a sketch")
svg = os.path.join(WORK, "panel.svg")
with open(svg, "w") as handle:
    handle.write(
        '<svg xmlns="http://www.w3.org/2000/svg" width="100mm" '
        'height="100mm" viewBox="0 0 200 200">'
        '<rect x="0" y="0" width="80" height="40" rx="10"/>'
        '<g transform="translate(100,100)"><path d="M -20 0 A 20 20 0 0 1 '
        '20 0 A 20 20 0 0 1 -20 0 Z"/></g>'
        '<path d="M 0 150 C 20 120 60 120 80 150 L 80 180 L 0 180 Z"/>'
        '<text x="5" y="5">left out</text></svg>')
from inventcraft.core import svgprofile                                  # noqa: E402
drawing = svgprofile.read(svg)
check("rounded corners and the circle stay true arcs",
      len(drawing.arcs) == 6 and not drawing.circles, drawing.arcs)
pts = []
for i in range(2001):
    t = i / 2000.0
    u = 1 - t
    pts.append(((60 * u * u * t + 180 * u * t * t + 80 * t ** 3) / 2,
                (150 * u ** 3 + 360 * u * u * t + 360 * u * t * t
                 + 150 * t ** 3) / 2))
pts += [(40, 90), (0, 90)]
bulge = abs(sum(a[0] * b[1] - b[0] * a[1]
                for a, b in zip(pts, pts[1:] + pts[:1]))) / 2
want = 800 - (4 - math.pi) * 25 + math.pi * 100 + bulge
v, r = volume_of([
    {"op": "sketch", "id": "s", "plane": "XY",
     "entities": [{"svg": {"file": svg}}]},
    {"op": "extrude", "sketch": "$s", "distance": 1, "profiles": "all"}])
check("100 mm wide over a 200 unit viewBox: the areas in millimetres",
      near(v, want, 2.0), (v, want, r))

print("expressions in sketch text")
from inventcraft.core.sketch import Sketch                               # noqa: E402
sk = Sketch()
tid = sk.add_text(0, 0, "W {w} mm, {w/3}, {{w}}, {nope}")
sk.solve({"w": 40})
check("filled from the parameters, the rest left as written",
      sk.shown_text(tid) == "W 40 mm, 13.333, {w}, {nope}",
      sk.shown_text(tid))

print("a shell with a thicker floor")
v, r = volume_of(CUBE + [{"op": "shell", "thickness": 2,
                          "refs": {"faces": {"normal": "+z"}},
                          "unique_refs": {"faces": {"normal": "-z"}},
                          "unique_thickness": 6}])
check("2 mm walls, open top, 6 mm floor",
      near(v, 64000 - 36 * 36 * 34, 1.0), (v, r))

print()
if FAILS:
    print("%d FAILURES: %s" % (len(FAILS), ", ".join(FAILS)))
    sys.exit(1)
print("all passed")
