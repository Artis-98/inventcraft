"""Faults the tester found in parts: solid geometry, sheet metal and
3D printing, each in its smallest case with the answer by hand."""
import math
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
WORK = tempfile.mkdtemp(prefix="ic_tparts_")
os.environ["INVENTCRAFT_CONFIG_DIR"] = os.path.join(WORK, "cfg")
import harness  # noqa: E402,F401

from inventcraft.bridge.errors import BridgeError  # noqa: E402
from inventcraft.bridge.host import InProcessHost  # noqa: E402

FAILS = []
h = InProcessHost()


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if extra != "" and not cond else ""))
    if not cond:
        FAILS.append(name)


def call(tool, **args):
    """A command's answer; {"error": why} when it was refused."""
    try:
        return h.call(tool, args)
    except BridgeError as exc:
        return {"error": str(exc)}


def near(a, b, tol=0.01):
    return a is not None and abs(a - b) <= tol


def plane(o, n=(0, 0, 1), x=(1, 0, 0)):
    return {"origin": list(o), "normal": list(n), "x": list(x)}


def circle(x, y, d, name=None):
    return {"circle": {"center": [x, y], "d": d},
            **({"id": name} if name else {})}


def rect(x0, y0, x1, y1):
    return {"rect": {"center": [(x0 + x1) / 2, (y0 + y1) / 2],
                     "size": [x1 - x0, y1 - y0]}}


def sketch(name, on, entities):
    return {"op": "sketch", "id": name, "name": name, "plane": on,
            "entities": entities}


def extrude(name, on, entities, distance, op="join"):
    return [sketch(name + "_s", on, entities),
            {"op": "extrude", "id": name, "name": name,
             "sketch": "$" + name + "_s", "distance": distance,
             "operation": op}]


def new(ops):
    """A part built from ops: (its handle, what build answered)."""
    d = h.call("new_document", {})["doc"]
    return d, call("build", doc=d, ops=ops)


def save(doc, name):
    path = os.path.join(WORK, name)
    h.call("save_document", {"doc": doc, "path": path, "overwrite": True})
    return path


def size(ops):
    d, r = new(ops)
    if "error" in r:
        return None, 0, r["error"]
    i = h.call("inspect", {"doc": d})
    return i["volume"], i["solids"], r


XZ = plane((0, 0, 0), (0, -1, 0))
RING = [sketch("a", "XZ", [circle(11, 0, 4)]),
        {"op": "revolve", "sketch": "$a", "axis": "Z"}]


def box(a, b, c, at=(0, 0, 0), op="join"):
    return {"op": "primitive", "kind": "box", "a": a, "b": b, "c": c,
            "origin": list(at), "operation": op}


print("solid geometry")
v, n, _ = size(RING + [box(5, 5, 5, (100, 0, 0))])
check("a ring and a box far away are both there",
      near(v, 88 * math.pi ** 2 + 125, 0.05) and n == 2, (v, n))
bar = extrude("bar", plane((0, 0, 0), (1, 0, 0), (0, 1, 0)),
              [circle(11, 0, 4)], 13)
v, n, _ = size(RING + bar)
check("a bar of the ring's own size is merged", near(v, 957.73, 0.05)
      and n == 1, (v, n))
bar[1]["operation"] = "cut"
v, n, _ = size(RING + bar)
check("and cut away it does not add", near(v, 794.37, 0.05), v)
lens = 2 * 6.25 * math.acos(1.5 / 2.5) - 1.5 * math.sqrt(25 - 9)
v, n, _ = size([box(60, 40, 10, (-30, -20, 0)), sketch(
    "p", plane((0, 0, 10)), [{"point": [0, 0], "id": "a"},
                             {"point": [3, 0], "id": "b"}]),
    {"op": "hole", "sketch": "$p", "diameter": 5}])
check("two holes that overlap", near(
    v, 24000 - 10 * (12.5 * math.pi - lens), 0.05), v)
v, n, _ = size([sketch("a", plane((0, 0, 0)), [circle(0, 0, 20),
                                               circle(0, 0, 10)]),
                sketch("b", plane((0, 0, 30)), [circle(0, 0, 20),
                                                circle(0, 0, 10)]),
                {"op": "loft", "sections": ["$a", "$b"]}])
check("a lofted tube keeps its hole", near(v, math.pi * 75 * 30, 0.05), v)
v, n, _ = size([box(100, 40, 10, (-50, -20, 0)),
                dict(box(10, 10, 10, (-45, -5, 10)), id="b"),
                {"op": "chamfer", "id": "f", "distance": 2, "distance2": 6,
                 "edges": {"near": [-45, -5, 15]}},
                {"op": "pattern", "parents": ["$b", "$f"], "count1": 2,
                 "spacing1": 30, "dir1": "X"}])
check("a patterned chamfer keeps its two sizes", near(v, 41880, 0.05), v)
v, n, _ = size([sketch("p", XZ, [{"polyline": [[0, 0], [0, 50], [5, 50]],
                                  "closed": False}]),
                sketch("q", plane((0, 0, 0)), [circle(0, 0, 10)]),
                {"op": "sweep", "sketch": "$q", "path_id": "$p"}])
check("a sweep that makes nothing says so", v is None, v)
# the kernel's quick volume is out by 20 mm3 on a wall that leans: the good
# cut was taken for a wrong one, and refused
from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox  # noqa: E402
from inventcraft.core import kernel, sheetmetal  # noqa: E402
plate = BRepPrimAPI_MakeBox(100, 80, 2).Shape()
edges = []
for e in kernel.edges(plate):
    b = kernel.bounding_box(e)
    if min(b[2], b[5]) > 1.9 and (b[4] < 0.01 or b[3] < 0.01):
        edges.append(e)
made = sheetmetal.flanges(plate, edges, 2.0, 2.0, 45.0, 20.0, relief="tear")
check("a good cut on leaning walls is not refused",
      kernel.sound(made) and len(kernel.solids(made)) == 1)


print("sheet metal")
SHEET = [{"op": "parameter", "name": "Thickness", "value": 1.5},
         {"op": "parameter", "name": "BendRadius", "value": 1.5},
         sketch("s", "XY", [rect(-100, -60, 100, 60)]),
         {"op": "sheet_face", "sketch": "$s"}]
EDGE = {"edges": {"near": [100, 0, 1.5], "count": 1, "kind": "line"}}


def said(answer):
    return str(answer).lower()


d, r = new(SHEET + extrude("lip", plane((0, 0, 1.5)),
                           [rect(-20, -60, 20, -58.5)], 15))
flat = call("flat_pattern", doc=d)
check("a sharp lip is not left out of the flat in silence",
      "error" in flat or flat.get("warnings"), flat)
_d, r = new(SHEET + [{"op": "hem", "edges": EDGE, "kind": "closed"}])
check("an unknown hem is refused", "error" in r, r)
_d, r = new(SHEET + [{"op": "flange", "height": 20, "edges": EDGE,
                      "position": "outside"}])
check("an unknown flange position is refused", "error" in r, r)
d, r = new(SHEET + [{"op": "hem", "edges": EDGE}])
check("the default hem passes the sheet check",
      call("sheet_check", doc=d).get("ok"), call("sheet_check", doc=d))
WALLS = {"op": "flange", "height": 40,
         "edges": {"edges": {"at": "+z", "kind": "line"}}}
got = []
for gap in (None, 0.2, 3.0):
    d, r = new(SHEET)
    if gap:
        call("sheet_rules", doc=d, gap=gap)
    call("build", doc=d, ops=[WALLS])
    got.append(h.call("inspect", {"doc": d})["volume"])
check("the corner gap in the sheet rules is used",
      len({round(g, 2) for g in got[1:]}) == 2, got)
d, r = new(SHEET)
r = call("sheet_rules", doc=d, thickness=-1)
check("a sheet thinner than nothing is refused", "error" in r
      and near(h.call("inspect", {"doc": d})["volume"], 36000), r)


print("3D printing")
CASE = extrude("B", plane((0, 0, 0)), [rect(-30, -20, 30, 20)], 30) + [
    {"op": "shell", "thickness": 2, "refs": ["$B.end"]}]
HALF = extrude("H", plane((0, 0, -1)), [rect(-40, 0, 40, 30)], 40, "cut")
BACK = extrude("H", plane((0, 0, -1)), [rect(-40, -30, 40, 0)], 40, "cut")
plain, _n, _r = size(CASE + BACK)
v, _n, r = size(CASE + [{"op": "face_pattern", "refs": [
    {"faces": {"normal": "-y", "at": "-y"}}]}] + BACK)
check("a pattern through the front leaves the back wall whole",
      near(v, plain, 0.05), (v, plain, r))
d, r = new([sketch("b", plane((0, 0, 0)), [circle(0, 0, 30, "c")]),
            {"op": "extrude", "id": "B", "name": "B", "sketch": "$b",
             "distance": 6},
            {"op": "knurl", "pitch": 3, "depth": 0.8,
             "refs": ["$B.side(c)"]}])
i = call("inspect", doc=d)
check("a diamond knurl is a valid solid or an error",
      "error" in r or (i.get("valid") and i.get("solids") == 1), (r, i))
v, _n, r = size(extrude("B", plane((0, 0, 0)), [rect(-40, -30, 40, 30)], 3)
                + [sketch("g", plane((0, 0, 3)), [circle(0, 0, 40)]),
                   {"op": "grill", "sketch": "$g", "margin": 1}])
check("a grill in a circle", v is not None and 10000 < v < 14300, (v, r))
d, r = new(extrude("P", plane((0, 0, 0)), [rect(0, 0, 10, 20),
                                           rect(70, 0, 80, 20)], 20)
           + extrude("T", plane((0, 0, 20)), [rect(0, 0, 80, 20)], 5))
r = call("inspect", doc=d, printer="Bambu A1")
check("a 60 mm bridge is reported", any(
    not f["ok"] and "60" in f["text"] for f in r["print"]["findings"]),
      r.get("print", r))
d, r = new(extrude("B", plane((0, 0, 0)), [rect(0, 0, 400, 100)], 6)
           + [{"op": "bed_split"}])
check("a bed split too thin for pins says so", "pin" in said(r), r)


print("FAILED: %s" % FAILS if FAILS else "ALL PASS")
sys.exit(1 if FAILS else 0)
