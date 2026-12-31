"""Shell on a square that is lofted into a circle.

It was refused at any wall, as a wall too thick: the corners fade out into
the round end, and OpenCASCADE does not find where the offset sides cross
there. What comes back is measured everywhere, and closely along the
corners, where cutting offset sides from the body left hairline notches.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import numpy as np                                             # noqa: E402
from OCP.BRep import BRep_Tool                                 # noqa: E402
from OCP.BRepAdaptor import BRepAdaptor_Curve                  # noqa: E402
from OCP.BRepBuilderAPI import (                               # noqa: E402
    BRepBuilderAPI_MakeEdge, BRepBuilderAPI_MakePolygon,
    BRepBuilderAPI_MakeWire)
from OCP.TopAbs import TopAbs_EDGE                             # noqa: E402
from OCP.TopoDS import TopoDS                                  # noqa: E402
from OCP.gp import gp_Ax2, gp_Circ, gp_Dir, gp_Pnt             # noqa: E402

from inventcraft.core import kernel, shellring                 # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if extra and not cond else ""))
    if not cond:
        FAILS.append(name)


def rectangle(x, y, z):
    p = BRepBuilderAPI_MakePolygon()
    for a, b in ((-1, -1), (1, -1), (1, 1), (-1, 1)):
        p.Add(gp_Pnt(a * x / 2, b * y / 2, z))
    p.Close()
    return p.Wire()


def circle(d, z, x=0.0):
    return BRepBuilderAPI_MakeWire(BRepBuilderAPI_MakeEdge(gp_Circ(gp_Ax2(
        gp_Pnt(x, 0, z), gp_Dir(0, 0, 1)), d / 2)).Edge()).Wire()


def flat_ends(body):
    return sorted((f for f in kernel.faces(body)
                   if kernel._face_plane(f) is not None),
                  key=lambda f: kernel.bounding_box(f)[2])


def measured(name, body, opened, wall, most=1.1):
    """Shell it, and hold the inside against the outside."""
    ends = [flat_ends(body)[i] for i in opened]
    try:
        got = kernel.shell(body, ends, wall)
    except kernel.KernelError as exc:
        check(name, False, exc)
        return
    check(name + ": one sound solid", kernel.sound(got)
          and len(kernel.solids(got)) == 1)
    outside = kernel.compound([f for f in kernel.faces(body) if not any(
        f.IsSame(e) for e in ends)])
    skin = kernel.compound(kernel.faces(body))
    walls = [kernel.distance_to_point(outside, p) / wall
             for f in kernel.faces(got)
             for p in kernel._face_points(f, np.linspace(0.01, 0.99, 7))
             if kernel.distance_to_point(skin, p) > 1e-3]
    # up the inner corners, all the way into both ends
    seams = []
    for edge in kernel.explore(got, TopAbs_EDGE):
        curve = BRepAdaptor_Curve(TopoDS.Edge_s(edge))
        a, b = curve.FirstParameter(), curve.LastParameter()
        points = [curve.Value(a + (b - a) * s)
                  for s in np.linspace(0, 1, 41)]
        points = [(p.X(), p.Y(), p.Z()) for p in points]
        if abs(points[0][2] - points[-1][2]) > 5 and \
                kernel.distance_to_point(skin, points[20]) > 1e-3:
            seams += [kernel.distance_to_point(outside, p) / wall
                      for p in points]
    check(name + ": the wall is what was asked", walls
          and min(walls) > 0.998 and max(walls) < most,
          (min(walls), max(walls)) if walls else "")
    check(name + ": and along the corners", seams and min(seams) > 0.998,
          seams and min(seams))
    loosest = max(BRep_Tool.Tolerance_s(TopoDS.Edge_s(e))
                  for e in kernel.explore(got, TopAbs_EDGE))
    check(name + ": its faces meet", loosest < 1e-4, loosest)


hood = kernel.loft([rectangle(100, 100, 0), circle(52, 80)])
measured("open at both ends", hood, (0, 1), 2.5)
measured("a thin wall", hood, (0, 1), 0.5)
measured("a floor left in the square end", hood, (1,), 2.5)
measured("closed all round", hood, (), 2.5)
measured("growing into the circle", kernel.loft(
    [rectangle(60, 60, 0), circle(80, 50)]), (0, 1), 2.5)
measured("a rectangle, the circle to one side", kernel.loft(
    [rectangle(120, 60, 0), circle(50, 90, 30)]), (0, 1), 3.0)

try:
    kernel.shell(hood, flat_ends(hood), 30.0)
    check("a wall that leaves no room is still refused", False)
except kernel.KernelError:
    check("a wall that leaves no room is still refused", True)
check("a round body is none of its business", shellring.shell(
    kernel.loft([circle(40, 0), circle(30, 40)]), [], 2.0) is None)

print("\n%d FAILED: %s" % (len(FAILS), FAILS) if FAILS else "\nall passed")
sys.exit(1 if FAILS else 0)
