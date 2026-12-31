"""What the tests of the linear motion and drive families share: every size
is built through families.make and measured on the solid that comes out,
never on its parameters."""
import math
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402,F401

from OCP.BRepAdaptor import BRepAdaptor_Surface  # noqa: E402
from OCP.BRepCheck import BRepCheck_Analyzer  # noqa: E402
from OCP.GeomAbs import GeomAbs_SurfaceType  # noqa: E402
from OCP.TopAbs import TopAbs_FACE, TopAbs_Orientation, TopAbs_SOLID  # noqa: E402
from OCP.TopExp import TopExp_Explorer  # noqa: E402
from OCP.TopoDS import TopoDS  # noqa: E402

from inventcraft.core import families, kernel  # noqa: E402

FAILS = []
SLOWEST = [0.0, ""]


def check(name, cond, extra=""):
    if not cond:
        FAILS.append(name)
        print("  FAIL  " + name + ("  " + str(extra) if extra != "" else ""))


def close(a, b, by=1e-4):
    return abs(a - b) <= by


def shipped(family):
    """The family, its table and backbone found to fit each other."""
    fam = [f for f in families.shipped() if f.id == family][0]
    wrong = families.check(fam, build=False)
    check("table and backbone fit", not wrong, wrong[:4])
    check("it says where its sizes are from and on what terms",
          fam.source and fam.licence and fam.standard and fam.category)
    return fam


def made(fam, size, values=None):
    """One size, built: a single valid solid with nothing gone wrong."""
    said = size + (" %s" % values if values else "")
    start = time.time()
    doc = families.make(fam, size, values)
    took = time.time() - start
    if took > SLOWEST[0]:
        SLOWEST[:] = [took, said]
    wrong = [f.name + ": " + f.error for f in doc.features if f.error]
    check(said + " builds", not wrong, wrong)
    count, walk = 0, TopExp_Explorer(doc.shape, TopAbs_SOLID)
    while walk.More():
        count += 1
        walk.Next()
    check(said + " is one valid solid",
          count == 1 and BRepCheck_Analyzer(doc.shape).IsValid()
          and kernel.volume(doc.shape) > 0, count)
    return doc


def box(doc):
    """(x0, y0, z0, x1, y1, z1), measured exactly, not from a mesh."""
    from OCP.Bnd import Bnd_Box
    from OCP.BRepBndLib import BRepBndLib

    b = Bnd_Box()
    BRepBndLib.AddOptimal_s(doc.shape, b, False, False)
    b.SetGap(0.0)
    return b.Get()


def is_box(name, doc, wanted, by=1e-3):
    got = box(doc)
    check(name + " outer size", all(close(a, b, by) for a, b in
                                    zip(got, wanted)),
          "%s, not %s" % ([round(v, 4) for v in got], wanted))


def rounds(doc, hollow=None):
    """The cylinders of the solid: (diameter, a point of the axis, its
    direction, low and high end along it from that point, hollow)."""
    out, walk = [], TopExp_Explorer(doc.shape, TopAbs_FACE)
    while walk.More():
        face = TopoDS.Face_s(walk.Current())
        walk.Next()
        surface = BRepAdaptor_Surface(face)
        if surface.GetType() != GeomAbs_SurfaceType.GeomAbs_Cylinder:
            continue
        cylinder = surface.Cylinder()
        at, way = cylinder.Axis().Location(), cylinder.Axis().Direction()
        # a hole's face looks at its axis: against the surface's own normal,
        # and that turns round in a left handed frame
        inside = ((face.Orientation() == TopAbs_Orientation.TopAbs_REVERSED)
                  == cylinder.Position().Direct())
        if hollow is not None and inside != hollow:
            continue
        out.append((2 * cylinder.Radius(), (at.X(), at.Y(), at.Z()),
                    (way.X(), way.Y(), way.Z()), surface.FirstVParameter(),
                    surface.LastVParameter(), inside))
    return out


def ends(cylinder):
    """The two ends of a cylinder's axis, the lower first."""
    _d, at, way, low, high, _hollow = cylinder
    return sorted(tuple(round(a + w * t, 4) + 0.0 for a, w in zip(at, way))
                  for t in (low, high))


def holes(doc, diameter, along):
    """The axes of the holes of a diameter that run along X, Y or Z: where
    each is in the other two directions, once each."""
    k = "XYZ".index(along)
    return sorted({tuple(round(at[i], 4) + 0.0 for i in range(3) if i != k)
                   for d, at, way, _l, _h, _in in rounds(doc, True)
                   if close(d, diameter) and abs(abs(way[k]) - 1) < 1e-9})


def same(got, wanted, by=1e-3):
    wanted = sorted(wanted)
    return len(got) == len(wanted) and all(
        close(a, b, by) for p, q in zip(got, wanted) for a, b in zip(p, q))


def refused(what):
    try:
        what()
    except (KeyError, ValueError):
        return True
    return False


def done(what):
    print("%s; slowest %.2f s (%s)" % (what, SLOWEST[0], SLOWEST[1]))
    print("\n%d failure(s)" % len(FAILS))
    sys.exit(1 if FAILS else 0)


__all__ = ["check", "close", "shipped", "made", "box", "is_box", "rounds",
           "ends", "holes", "same", "refused", "done", "families", "kernel",
           "math"]
