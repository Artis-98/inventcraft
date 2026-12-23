"""The validity check that takes the holes of a big flat face in groups says
what OpenCASCADE's own says, of good shapes and of broken ones, and does not
slow down with the square of the holes."""
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402,F401

from OCP.BRep import BRep_Builder                                 # noqa: E402
from OCP.gp import gp_Ax1, gp_Ax2, gp_Circ, gp_Dir, gp_Pnt, gp_Trsf  # noqa: E402
from OCP.TopLoc import TopLoc_Location                           # noqa: E402
from OCP.TopoDS import TopoDS_Shell, TopoDS_Solid                 # noqa: E402

from inventcraft.core import kernel                               # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if extra and not cond else ""))
    if not cond:
        FAILS.append(name)


def ring(x, y, r, up=False):
    circle = gp_Circ(gp_Ax2(gp_Pnt(x, y, 0), gp_Dir(0, 0, 1 if up else -1)), r)
    return kernel.BRepBuilderAPI_MakeWire(
        kernel.BRepBuilderAPI_MakeEdge(circle).Edge()).Wire()


def sheet(extra=(), count=400):
    """A square with a grid of holes and whatever else is asked for."""
    outline = kernel.BRepBuilderAPI_MakePolygon()
    for x, y in ((0, 0), (1000, 0), (1000, 1000), (0, 1000)):
        outline.Add(gp_Pnt(x, y, 0))
    outline.Close()
    mk = kernel.BRepBuilderAPI_MakeFace(outline.Wire(), True)
    side = int(count ** 0.5)
    for i in range(side):
        for j in range(side):
            mk.Add(ring(25 + 950 / side * i, 25 + 950 / side * j, 8))
    for wire in extra:
        mk.Add(wire)
    return mk.Face()


def same(name, shape, good):
    # many times over: it is worked out on every core, and once in fifteen
    # goes two groups got in each other's way
    said = {kernel._sound_in_groups(shape) for _ in range(40)}
    groups = said.pop() if len(said) == 1 else said
    whole = kernel._analysed(shape)
    check("%s: %s, as OpenCASCADE says" % (name, "good" if good else "bad"),
          groups is not None and groups == whole == good, (groups, whole))


print("one face")
same("400 holes", sheet(), True)
# 25 + 47.5 i: free room between the holes is at 48.75
same("two holes that cross", sheet([ring(29, 25, 8)]), False)
same("a hole inside a hole", sheet([ring(25, 25, 3)]), False)
same("the same hole twice", sheet([ring(25, 25, 8)]), False)
same("a hole across the outline", sheet([ring(0, 500, 12)]), False)
same("a hole outside the outline", sheet([ring(1500, 500, 8)]), False)
same("one more that is clear", sheet([ring(48.75, 48.75, 5)]), True)
same("a big one round many", sheet([ring(500, 500, 300)]), False)
turned = sheet([ring(48.75, 48.75, 5, up=True)])
same("a hole wound the wrong way", turned, kernel._analysed(turned))
same("turned over", sheet().Reversed(), True)

print("solids")
holes = [kernel.cylinder(6, 20, (12.5 + 25 * i, 12.5 + 25 * j, 0))
         for i in range(12) for j in range(10)]
body = kernel.boolean_many(kernel.box(300, 250, 20), holes, "cut")
same("a plate of 120 holes", body, True)
put = gp_Trsf()
put.SetRotation(gp_Ax1(gp_Pnt(3, 4, 5), gp_Dir(1, 2, 3)), 0.7)
same("moved and turned", body.Moved(TopLoc_Location(put)), True)


def rebuilt(faces):
    b, shell, solid = BRep_Builder(), TopoDS_Shell(), TopoDS_Solid()
    b.MakeShell(shell)
    for f in faces:
        b.Add(shell, f)
    b.MakeSolid(solid)
    b.Add(solid, shell)
    return solid


same("a wall missing", rebuilt(kernel.faces(body)[:-1]), False)
wrong = kernel.faces(body)
wrong[-1] = wrong[-1].Reversed()
same("a wall facing in", rebuilt(wrong), False)
same("beside an open surface", kernel.compound(
    [body, next(iter(kernel.explore(rebuilt(kernel.faces(body)[:-1]),
                                    kernel.TopAbs_SHELL)))]), True)
check("a plain box is left to OpenCASCADE",
      kernel._sound_in_groups(kernel.box(1, 1, 1)) is None)

print("time")
took = []
for count in (400, 1600):
    face = sheet(count=count)
    start = time.perf_counter()
    kernel._sound_in_groups(face)
    took.append(time.perf_counter() - start)
check("four times the holes, nowhere near sixteen times the time",
      took[1] < took[0] * 9, took)
print("  400 holes %.0f ms, 1600 holes %.0f ms" % tuple(
    t * 1000 for t in took))

print()
if FAILS:
    print("%d FAILED: %s" % (len(FAILS), ", ".join(FAILS)))
    sys.exit(1)
print("all passed")
