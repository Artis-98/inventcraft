"""Fans and Propellers: sound parts, their sizes, their pitch and the way
they turn."""
import math
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from inventcraft.bridge.host import InProcessHost                # noqa: E402
from inventcraft.core import kernel                              # noqa: E402
from inventcraft.plugins.fans import plugin                      # noqa: E402

FAILS = []
host = InProcessHost()


class Api(dict):
    def add_builder(self, b):
        self[b.id] = b


api = Api()
plugin.setup(api)


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)[:500]) if not cond else ""))
    if not cond:
        FAILS.append(name)


def build(kind, **given):
    b = api[kind]
    values = {f.key: f.read(given.get(f.key, f.default)) for f in b.fields}
    doc = host.call("new_document", {})["doc"]
    got = host.call("build", {"doc": doc, "ops": b.make(values)})
    shape = host.workspace.get(doc).document.shape
    good = got["ok"] and got["after"]["solids"] == 1 \
        and kernel.is_valid(shape)
    return good, got, shape


def refused(kind, **given):
    b = api[kind]
    try:
        b.make({f.key: f.read(given.get(f.key, f.default))
                for f in b.fields})
    except ValueError as exc:
        return str(exc)
    return ""


def reach(shape):
    """The farthest it comes from its axis, and how high it is."""
    from inventcraft.core import mesh
    from OCP.BRep import BRep_Tool
    from OCP.TopLoc import TopLoc_Location
    from OCP.TopoDS import TopoDS
    mesh.mesh_all([shape])
    far = 0.0
    for f in kernel.faces(shape):
        net = BRep_Tool.Triangulation_s(TopoDS.Face_s(f), TopLoc_Location())
        for i in range(1, net.NbNodes() + 1):
            p = net.Node(i)
            far = max(far, math.hypot(p.X(), p.Y()))
    return far


def slope(shape, r):
    """How a blade leans where it crosses X at radius r: the rise, in the
    direction it turns, of the middle of its section there."""
    pts = []
    for y in (-2.0, 2.0):
        hits = kernel.ray_hits(shape, (r, y, 100.0), (0, 0, -1))
        if len(hits) < 2:
            return None
        pts.append(100 - (hits[0] + hits[1]) / 2)
    return (pts[1] - pts[0]) / 4.0


print("a propeller")
good, got, prop = build("propeller")
check("one sound solid", good, got.get("error"))
check("as wide as asked", abs(reach(prop) - 63.5) < 0.6, reach(prop))
for r in (30.0, 45.0):
    want = 76 / (2 * math.pi * r)
    has = slope(prop, r)
    check("at %g out it leans as its pitch says" % r,
          has is not None and abs(has - want) < 0.05, (has, want))
good, got, other = build("propeller", turns=plugin.CW, blades=2,
                         diameter=200, pitch=100, hub=20, bore=8, flat=0.7)
check("the other way round, two blades, a D shaft", good, got.get("error"))
check("it leans the other way", slope(other, 50) < -0.2, slope(other, 50))
hole = kernel.ray_hits(other, (0, 0, 50), (1, 0, 0))
check("the shaft's flat is flat", [
    round(kernel.ray_hits(other, (0, y, got["after"]["bbox"][2] / 2),
                          (1, 0, 0))[0], 3) for y in (-1, 1)]
      == [3.3, 3.3])

print("an axial fan")
good, got, fan = build("axial")
check("one sound solid inside its diameter", good
      and reach(fan) < 56.01, (got.get("error"), reach(fan)))
good, got, ringed = build("axial", ring=True, screws=4, screw_circle=20,
                          blades=5)
check("with a ring and screw holes", good and got["after"]["bbox"][0] == 112,
      got.get("error"))
check("a ring round every blade", all(kernel.ray_hits(
    ringed, (100 * math.cos(a), 100 * math.sin(a),
             got["after"]["bbox"][2] / 2),
    (-math.cos(a), -math.sin(a), 0))[0] < 44.01
    for a in (0.1, 1.0, 2.0, 3.0, 4.0, 5.0)))

print("an impeller")
for given in ({}, {"cover": True, "outlet_angle": 120, "blades": 11},
              {"outlet_angle": 90, "outlet_height": 16}):
    good, got, wheel = build("impeller", **given)
    check("one sound solid %s" % given, good
          and abs(got["after"]["bbox"][0] - 80) < 0.01, got.get("error"))

print("what cannot be is said")
for kind, given in (
        ("propeller", {"hub": 100}), ("propeller", {"bore": 15.5}),
        ("propeller", {"flat": 3}), ("axial", {"hub": 110}),
        ("axial", {"screws": 4, "screw_circle": 35}),
        ("impeller", {"inlet": 78}), ("impeller", {"hub": 35}),
        ("impeller", {"outlet_height": 30}),
        ("impeller", {"blades": 40, "blade": 4})):
    said = refused(kind, **given)
    check("%s %s" % (kind, given), bool(said))

print()
print("FAILED: %s" % FAILS if FAILS else "ALL PASSED")
sys.exit(1 if FAILS else 0)
