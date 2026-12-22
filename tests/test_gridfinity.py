"""Gridfinity bins and plates: the grid's own sizes, and that they fit."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from inventcraft.bridge.host import InProcessHost                # noqa: E402
from inventcraft.core import kernel                              # noqa: E402
from inventcraft.plugins.gridfinity import plugin                # noqa: E402

FAILS = []
host = InProcessHost()


class Api(dict):
    def add_builder(self, b):
        self[b.id] = b


api = Api()
plugin.setup(api)


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if not cond else ""))
    if not cond:
        FAILS.append(name)


def build(kind, **given):
    b = api[kind]
    values = {f.key: f.read(given.get(f.key, f.default)) for f in b.fields}
    doc = host.call("new_document", {})["doc"]
    got = host.call("build", {"doc": doc, "ops": b.make(values)})
    return got, host.workspace.get(doc).document.shape


def moved(shape, x, y, z):
    from OCP.BRepBuilderAPI import BRepBuilderAPI_Transform
    from OCP.gp import gp_Trsf, gp_Vec
    t = gp_Trsf()
    t.SetTranslation(gp_Vec(x, y, z))
    return BRepBuilderAPI_Transform(shape, t, True).Shape()


def common(a, b):
    try:
        got = kernel.boolean(a, b, "intersect")
        return kernel.volume(got) if got is not None else 0.0
    except kernel.KernelError:
        return 0.0


print("a bin")
got, small = build("bin", length=1, width=1, height=3, scoop=False,
                   label=False)
a = got.get("after", {})
check("one solid", got["ok"] and a["solids"] == 1, got.get("error"))
check("41.5 across, 21 high and the lip on top", a["bbox"]
      == [41.5, 41.5, 25.4], a["bbox"])
got, full = build("bin", length=2, width=1, height=4, columns=2,
                  scoop_radius=8, label_depth=8, wall=0.8)
a = got.get("after", {})
check("with everything in it, one solid", got["ok"] and a["solids"] == 1,
      got.get("error"))
from OCP.BRepClass3d import BRepClass3d_SolidClassifier          # noqa: E402
from OCP.TopAbs import TopAbs_IN                                 # noqa: E402
from OCP.gp import gp_Pnt                                        # noqa: E402
solid = kernel.explore(full, kernel.TopAbs_SOLID)[0]
poking = [(x, y, z) for x in (1.0, 83.0) for y in (1.0, 41.0)
          for z in (6.5, 15.0, 24.0) if BRepClass3d_SolidClassifier(
              solid, gp_Pnt(x, y, z), 1e-6).State() == TopAbs_IN]
check("nothing pokes out at the round corners", not poking, poking)
print("a plate")
got, plate = build("baseplate", length=2, width=1)
check("84 by 42, one solid", got["ok"] and got["after"]["bbox"]
      == [84.0, 42.0, 4.4] and got["after"]["solids"] == 1, got)
print("they fit")
low = None
for z in [k * 0.05 for k in range(0, 60)]:
    if common(moved(small, 0, 0, z), plate) < 1e-3:
        low = z
        break
check("the bin drops in, and stands on the pocket's slopes",
      low is not None and low <= 0.3, low)
check("it does rest there", common(moved(small, 0, 0, -0.6), plate) > 1)
low = None
for z in [21 + k * 0.05 for k in range(-20, 40)]:
    if common(moved(small, 0, 0, z), small) < 1e-3:
        low = z
        break
# a foot leans out 0.8 mm at the bottom and the lip 0.7, as the grid has it
check("and one stands on another, 21 up", low is not None
      and abs(low - 21) <= 0.4, low)

print("a drawer")
got, _s = build("baseplate", drawer_length=150, drawer_width=100)
check("filled to its size", got["ok"]
      and got["after"]["bbox"][:2] == [150.0, 100.0], got.get("error"))
got, _s = build("baseplate", length=1, width=1, magnets=True)
check("magnets put a floor under it", got["ok"]
      and abs(got["after"]["bbox"][2] - 7.6) < 1e-6, got.get("error"))
for name, kind, given in (
        ("too many compartments", "bin", {"length": 1, "columns": 9}),
        ("magnets through the floor", "bin", {
            "magnets": True, "magnet_depth": 5, "floor": 0.6}),
        ("too low", "bin", {"height": 2, "label_depth": 12}),
        ("a drawer under one square", "baseplate", {"drawer_width": 30})):
    try:
        build(kind, **given)
        check("%s is refused" % name, False)
    except ValueError as exc:
        check("%s is refused" % name, len(str(exc)) > 20)

print("%d failure(s)" % len(FAILS))
sys.exit(1 if FAILS else 0)
