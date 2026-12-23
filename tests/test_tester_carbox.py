"""The six faults of the car box report (2026-12-23), as they were found."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402,F401

os.environ.setdefault("INVENTCRAFT_SETTINGS_ORG", "IITEG-tests")

from inventcraft.bridge import ops  # noqa: E402
from inventcraft.bridge.workspace import Workspace  # noqa: E402
from inventcraft.core import edgequery, kernel, manual  # noqa: E402
from inventcraft.core.features import Feature, HoleFeature  # noqa: E402

FAILS = []
O = ops.OPS
ws = Workspace()


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + ("" if cond else "  " + ascii(extra)[:700]))
    if not cond:
        FAILS.append(name)


def new():
    return O["new_document"](ws, type="part")["doc"]


def build(h, *rows):
    return O["build"](ws, doc=h, ops=list(rows))


def sk(i, plane, *entities):
    return {"op": "sketch", "id": i, "plane": plane,
            "entities": list(entities)}


def volume(h):
    return kernel.volume(ws.get(h).document.shape)


print("1. a countersink beside an arm")
OUT = {"origin": [5, 0, 0], "normal": [1, 0, 0], "x": [0, 1, 0]}


def plate(arm, kind="countersink", **more):
    h = new()
    rows = [sk("a", "XY", {"rect": {"center": [2.5, 0], "size": [5, 60]}}),
            {"op": "extrude", "sketch": "$a", "distance": 14}]
    if arm:
        rows += [sk("b", "XY", {"rect": {"center": [5 + arm / 2, -20],
                                         "size": [arm, 6]}}),
                 {"op": "extrude", "sketch": "$b", "distance": 14}]
    build(h, *rows)
    whole = volume(h)
    got = build(h, sk("h", OUT, {"point": [10, 7]}), dict({
        "op": "hole", "name": "H", "sketch": "$h", "diameter": 3.4,
        "through": True, "hole_type": kind, "cb_diameter": 6.6,
        "cb_depth": 2, "cs_angle": 90}, **more))
    return h, got, whole - volume(h)


for arm in (0, 20, 60):
    for flip in (False, True):
        _h, got, cut = plate(arm, flip=flip)
        check("arm %d, flip %s: the cone is cut" % (arm, flip),
              got["ok"] and abs(cut - 63.4) < 0.1, cut)
h, _got, cut = plate(60, through=False, depth=3)
check("a blind hole goes into the plate too", cut > 27, cut)

doc = ws.get(h).document
hole = next(f for f in doc.features if isinstance(f, HoleFeature))
old = hole.to_dict()
check("a new hole says what aimed it", old.get("aims") == "material")
old.pop("aims")
back = Feature.from_dict(old)
check("an older one keeps the way it was drilled", back.aims == "box"
      and "aims" not in back.to_dict())
h, _got, _cut = plate(60)
doc = ws.get(h).document
hole = next(f for f in doc.features if isinstance(f, HoleFeature))
hole.aims = "box"
doc.rebuild(from_feature=hole.id) if "from_feature" in \
    doc.rebuild.__code__.co_varnames else doc.rebuild()
check("and a head cut in the air is said", any(
    "cuts nothing" in w for w in doc.last_report.warnings),
    doc.last_report.warnings)

print("2. dimensions over the part")
h = new()
build(h, sk("a", "XZ", {"rect": {"center": [0, 0], "size": [60, 40]}},
            {"rect": {"center": [0, 0], "size": [20, 10]}}),
      {"op": "extrude", "sketch": "$a", "distance": 10})
path = os.path.join(harness.temp_folder() if hasattr(harness, "temp_folder")
                    else __import__("tempfile").mkdtemp(), "Plate.icpart")
O["save_document"](ws, doc=h, path=path)
dr = O["drawing_create"](ws, source=path, size="A3")["doc"]
O["drawing_base_view"](ws, doc=dr, orientation="front", scale="1:1",
                       at=[150, 200])


def dim(axis, a, b, offset):
    O["drawing_dimension"](ws, doc=dr, view="View1", kind="linear",
                           axis=axis, between=[a, b], offset=offset)


def said():
    return [o for o in O["drawing_tool"](
        ws, action="check_layout", doc=dr)["overlaps"]
        if "dimension" in o["what"]]


dim("x", [-30, 20], [30, 20], [0, 12])
dim("y", [30, -20], [30, 20], [12, 0])
check("beside the part: fine", not said(), said())
dim("y", [0, -20], [0, 20], [2, 0])
check("across it: listed", len(said()) == 1 and "40" in said()[0]["what"],
      said())

print("3. near takes the edge the point is on")
h = new()
build(h, sk("a", "XY", {"rect": {"center": [0, 0], "size": [100, 10]}}),
      {"op": "extrude", "sketch": "$a", "distance": 4})
shape = ws.get(h).document.shape
P = [48, -5, 4]                 # on the long edge, close to a short one
hit = edgequery.edges(shape, {"near": P})
check("not the one whose middle is closer", len(hit) == 1 and abs(
    edgequery.describe(hit)[0]["length"] - 100) < 1e-6,
    edgequery.describe(hit))
got = O["find_geometry"](ws, doc=h, what="edge", where={"near": P})
check("find_geometry says the same", abs(
    got["items"][0]["length"] - 100) < 1e-6 and "_off" not in
    got["items"][0], got)
got = O["find_geometry"](ws, doc=h, what="edge", where={"near": [60, 0, 9]})
check("off the part, the nearest middle", abs(
    got["items"][0]["length"] - 10) < 1e-6, got)

edges = kernel.edges(shape)


def refuses(_e, _r):
    raise kernel.KernelError("no")


text = kernel._which_will_not(edges[:1], 0.01, "round", refuses)
check("an edge that takes no round is named", "This edge takes no round"
      in text and "(" in text, text)
text = kernel._which_will_not(edges[:2], 0.01, "round", lambda e, r: None)
check("or that they do not go together", "not all together" in text, text)

print("4. a doubled point")
h = new()
got = build(h, sk("p", "XY", {"polyline": {"points": [
    [0, 0], [10, 0], [10, 0], [10, 10], [0, 10]], "closed": True},
    "id": "o"}), {"op": "extrude", "sketch": "$p", "distance": 5})
check("is left out", got["ok"] and abs(volume(h) - 500) < 1e-6, got)

print("5. a point written wrong")
got = build(new(), sk("p", "XY", {"point": {"at": [0, 0]}}))
check("says how it is written", got["error"]["kind"] == "BAD_OP"
      and "[10, 5]" in str(got["error"]["hints"]), got["error"])
got = build(new(), sk("p", "XY", {"line": [[0, 0], [1]]}))
check("so does any other entity", got["error"]["kind"] == "BAD_OP",
      got["error"])

print("6. the isometric")
for corner, place, want in (("below-right", "", "above"),
                            ("above-left", "", "above"),
                            ("below-right", "iso", "below")):
    more = {"place": place} if place else {"shows": "iso"}
    v = O["drawing_projected_view"](ws, doc=dr, parent="View1",
                                    corner=corner, **more)["view"]
    check("%s %s is seen from %s" % (corner, place or "shows", want),
          v["looks"] == "iso" and v["seen_from"] == want, v)

print("ALL PASSED" if not FAILS else "FAILED: %s" % FAILS)
sys.exit(1 if FAILS else 0)
