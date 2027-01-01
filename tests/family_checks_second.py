"""What the tests of the pneumatic and machine part families ask of every
size, read from the solid that was built and not from its parameters."""
import math
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402,F401

from OCP.BRep import BRep_Tool  # noqa: E402,F401
from OCP.BRepAdaptor import BRepAdaptor_Surface  # noqa: E402
from OCP.BRepCheck import BRepCheck_Analyzer  # noqa: E402
from OCP.GeomAbs import GeomAbs_SurfaceType  # noqa: E402
from OCP.TopAbs import TopAbs_FACE, TopAbs_SOLID  # noqa: E402
from OCP.TopExp import TopExp_Explorer  # noqa: E402
from OCP.TopoDS import TopoDS  # noqa: E402

from inventcraft.core import families, kernel, ports, stdlib  # noqa: E402

FAILS = []
# seconds; GitHub's machines are slower, and share themselves with others
SLOW = 5.0 if os.environ.get("CI") else 1.0


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + ("  " + str(extra) if extra != "" and not cond else ""))
    if not cond:
        FAILS.append(name)


def near(a, b, tol=1e-4):
    if isinstance(a, (tuple, list)):
        return len(a) == len(b) and all(near(x, y, tol) for x, y in zip(a, b))
    return abs(a - b) <= tol


def family(family_id):
    fam = families.read(os.path.join(stdlib.folder(), "families",
                                     family_id + ".csv"))
    from inventcraft.core.document import Document
    doc = Document.load(fam.backbone)
    wrong = families.problems(fam, doc.params.names(),
                              [f.name for f in doc.features])
    check("the table fits its part", not wrong, wrong)
    wrong = families.check(fam)
    check("every size builds from the library", not wrong, wrong)
    check("source and licence are written down",
          fam.source and fam.licence and fam.name and fam.category)
    return fam


def _each(shape, kind):
    walk = TopExp_Explorer(shape, kind)
    while walk.More():
        yield walk.Current()
        walk.Next()


def box(shape):
    """(x0, y0, z0, x1, y1, z1), exact and without the kernel's margin."""
    from OCP.Bnd import Bnd_Box
    from OCP.BRepBndLib import BRepBndLib
    out = Bnd_Box()
    BRepBndLib.AddOptimal_s(shape, out, False, False)
    return out.Get()


def make(fam, size, values=None):
    """One size, checked to be one valid solid and quick to build."""
    began = time.perf_counter()
    doc = families.make(fam, size, values)
    took = time.perf_counter() - began
    said = "%s %s" % (size, values or "")
    check(said + ": one valid solid",
          len(list(_each(doc.shape, TopAbs_SOLID))) == 1
          and BRepCheck_Analyzer(doc.shape).IsValid()
          and kernel.volume(doc.shape) > 0)
    check(said + ": no helper planes in sight", not [
        f.name for f in doc.features if f.type_name == "workplane"
        and doc.plane_visible(f.name)])
    check(said + ": quick to build", took < SLOW, "%.2f s" % took)
    return doc


def bores(shape, diameter=None):
    """The round holes of a solid: (diameter, a point on the axis, the
    axis, least and most along it)."""
    return _round(shape, True, diameter)


def faces(shape, diameter=None, hollow=True):
    """The round faces one by one, not joined along their axis."""
    out = []
    for face in _each(shape, TopAbs_FACE):
        out += _round(face, hollow, diameter)
    return out


def flats(shape, axis):
    """Where the flat faces square to X, Y or Z (0, 1, 2) lie on it."""
    out = []
    for face in _each(shape, TopAbs_FACE):
        surface = BRepAdaptor_Surface(TopoDS.Face_s(face))
        if surface.GetType() != GeomAbs_SurfaceType.GeomAbs_Plane:
            continue
        plane = surface.Plane()
        way, at = plane.Axis().Direction(), plane.Location()
        if near(abs((way.X(), way.Y(), way.Z())[axis]), 1.0, 1e-9):
            out.append((at.X(), at.Y(), at.Z())[axis])
    return sorted(out)


def shafts(shape, diameter=None):
    return _round(shape, False, diameter)


def _round(shape, hollow, diameter):
    out = {}
    for face in _each(shape, TopAbs_FACE):
        face = TopoDS.Face_s(face)
        surface = BRepAdaptor_Surface(face)
        if surface.GetType() != GeomAbs_SurfaceType.GeomAbs_Cylinder:
            continue
        cylinder = surface.Cylinder()
        at, way = cylinder.Axis().Location(), cylinder.Axis().Direction()
        o = (at.X(), at.Y(), at.Z())
        d = (way.X(), way.Y(), way.Z())
        if ports._faces_axis(face, o, d) != hollow:
            continue
        big = max(range(3), key=lambda i: abs(d[i]))
        sign = 1.0 if d[big] > 0 else -1.0
        d = tuple(sign * c for c in d)
        along = sum(a * b for a, b in zip(o, d))
        foot = tuple(a - along * b for a, b in zip(o, d))
        size = 2.0 * cylinder.Radius()
        if diameter is not None and not near(size, diameter):
            continue
        ends = sorted(along + sign * v for v in (surface.FirstVParameter(),
                                                 surface.LastVParameter()))
        key = tuple(round(v, 4) + 0.0 for v in (size,) + foot + d)
        have = out.get(key)
        if have:
            ends = [min(ends[0], have[3]), max(ends[1], have[4])]
        out[key] = (size, tuple(v + 0.0 for v in foot), d, ends[0], ends[1])
    return [out[k] for k in sorted(out)]


def square_of(holes):
    """The spacing of four holes on a square about the axis, or None."""
    spots = sorted((round(h[1][0], 4), round(h[1][1], 4)) for h in holes)
    if len(spots) != 4:
        return None
    a = abs(spots[0][0])
    want = sorted((x * a, y * a) for x in (-1, 1) for y in (-1, 1))
    return 2 * a if all(math.dist(p, q) < 1e-3
                        for p, q in zip(spots, want)) else None


def refused(what):
    try:
        what()
    except (KeyError, ValueError):
        return True
    return False


def done():
    print("\n%d failure(s)" % len(FAILS))
    sys.exit(1 if FAILS else 0)
