"""Thin, well-behaved wrapper around the OpenCASCADE modelling calls.

Everything that touches OCCT lives here so the rest of the application deals
in plain Python.  Each operation validates its result and raises
:class:`KernelError` with a readable message instead of letting a failed
algorithm return a null shape that explodes three calls later.
"""

from __future__ import annotations

import functools
import math
from collections import OrderedDict
import os
import threading
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Tuple

from OCP.BRep import BRep_Builder, BRep_Tool
from OCP.BRepAlgoAPI import (
    BRepAlgoAPI_Common, BRepAlgoAPI_Cut, BRepAlgoAPI_Fuse, BRepAlgoAPI_Section,
)
from OCP.BRepBuilderAPI import (
    BRepBuilderAPI_Copy, BRepBuilderAPI_MakeEdge, BRepBuilderAPI_MakeFace,
    BRepBuilderAPI_MakePolygon, BRepBuilderAPI_MakeVertex,
    BRepBuilderAPI_MakeWire, BRepBuilderAPI_Sewing, BRepBuilderAPI_Transform,
)
from OCP.BRepCheck import BRepCheck_Analyzer
from OCP.BRepFilletAPI import BRepFilletAPI_MakeChamfer, BRepFilletAPI_MakeFillet
from OCP.BRepGProp import BRepGProp
from OCP.BRepOffsetAPI import BRepOffsetAPI_MakeThickSolid, BRepOffsetAPI_MakePipe
from OCP.BRepPrimAPI import (
    BRepPrimAPI_MakeBox, BRepPrimAPI_MakeCone, BRepPrimAPI_MakeCylinder,
    BRepPrimAPI_MakePrism, BRepPrimAPI_MakeRevol, BRepPrimAPI_MakeSphere,
    BRepPrimAPI_MakeTorus,
)
from OCP.BRepOffset import BRepOffset_Mode
from OCP.Bnd import Bnd_Box
from OCP.BRepBndLib import BRepBndLib
from OCP.BRepClass3d import BRepClass3d_SolidClassifier
from OCP.GProp import GProp_GProps
from OCP.GeomAPI import GeomAPI_PointsToBSpline
from OCP.GeomAbs import GeomAbs_JoinType
from OCP.ShapeFix import ShapeFix_Face, ShapeFix_Shape
from OCP.TColgp import TColgp_Array1OfPnt
from OCP.TopAbs import (
    TopAbs_EDGE, TopAbs_FACE, TopAbs_ShapeEnum, TopAbs_SHELL, TopAbs_SOLID,
    TopAbs_VERTEX, TopAbs_FORWARD, TopAbs_REVERSED,
    TopAbs_WIRE, TopAbs_COMPOUND, TopAbs_IN, TopAbs_ON, TopAbs_OUT,
)
from OCP.TopExp import TopExp, TopExp_Explorer
from OCP.ShapeUpgrade import ShapeUpgrade_UnifySameDomain
from OCP.TopTools import TopTools_IndexedMapOfShape, TopTools_ListOfShape
from OCP.TopoDS import (TopoDS, TopoDS_Compound, TopoDS_Edge, TopoDS_Face,
                        TopoDS_Iterator, TopoDS_Shape)
from OCP.gp import (
    gp_Ax1, gp_Ax2, gp_Ax3, gp_Circ, gp_Dir, gp_Pln, gp_Pnt, gp_Trsf, gp_Vec,
)

from .sketch import Sketch, SketchPlane, point_in_polygon, polygon_area

MakePolygon = BRepBuilderAPI_MakePolygon

TOL = 1e-7


# OpenCASCADE will run a boolean across cores if it is told to, and it is
# not told to by default.  Measured on the excavator: the whole assembly
# builds about 7 per cent faster and the result is identical to the last
# decimal, which is the only reason to take it.  Off by setting
# INVENTCRAFT_SERIAL_BOOLEANS, because parallel evaluation is the sort of thing
# that turns out to matter on one machine in a thousand.
def _enable_parallel_booleans() -> None:
    if os.environ.get("INVENTCRAFT_SERIAL_BOOLEANS"):
        return
    try:
        from OCP.BOPAlgo import BOPAlgo_Options

        BOPAlgo_Options.SetParallelMode_s(True)
    except Exception:
        pass


_enable_parallel_booleans()

# and meshing, which is most of what drawing a body costs; see mesh.py
from . import mesh as _mesh                                   # noqa: E402

_mesh.enable_parallel_default()


class KernelError(RuntimeError):
    """A modelling operation failed."""

    # the largest size of a round or a chamfer that would have worked
    largest: Optional[float] = None
    # False where the search for it ran out of time: it fits, but a larger
    # one may as well
    largest_sure: bool = True


# What to try, by the feature that failed, when the kernel only says it
# could not do it (FreeCAD #19255: "BRep_API: command not done" is not an
# error message anybody can act on).
_TRY = {
    "fillet": "a radius too big for an edge next to it is the usual cause: "
              "try a smaller radius, or fewer edges at once",
    "chamfer": "a distance too big for a face next to it is the usual "
               "cause: try a smaller distance, or fewer edges at once",
    "shell": "a wall thicker than a fillet or a thin part allows is the "
             "usual cause: try a thinner wall",
    "loft": "profiles with different numbers of edges, or in a twisted "
            "order, are the usual cause",
    "sweep": "a path that turns tighter than the profile is wide is the "
             "usual cause",
    "extrude": "a cut or join that only touches the body at an edge or a "
               "face is the usual cause: make it overlap",
    "revolve": "a profile that crosses the axis is the usual cause",
    "hole": "a hole that misses the body, or a point off the face, is the "
            "usual cause",
    "pattern": "copies that overlap each other or miss the body are the "
               "usual cause",
    "thread": "a thread longer than the face, or a pitch too fine for the "
              "size, is the usual cause",
}


def explain(exc: BaseException, feature_type: str = "") -> str:
    """A kernel failure in words a person can act on, with the kernel's
    own words kept at the end for whoever reports it."""
    kind = type(exc).__name__
    raw = str(exc).strip()
    words = ("%s %s" % (kind, raw)).lower()
    if "notdone" in words or "not done" in words or "failure" in kind.lower():
        head = "the shape could not be made"
    elif "construction" in words:
        head = ("these values make no shape: a zero length, points on top "
                "of each other or a zero radius")
    elif "nullobject" in words or "null" in kind.lower():
        head = "something it uses is empty or no longer there"
    elif "domain" in words or "range" in words:
        head = "a value is outside what this operation accepts"
    else:
        return "%s: %s" % (kind, raw) if raw else kind
    hint = _TRY.get(feature_type, "")
    text = head + ("; " + hint if hint else "")
    return "%s (kernel: %s)" % (text, raw or kind)


# ==========================================================================
# small helpers
# ==========================================================================


def pnt(xyz: Sequence[float]) -> gp_Pnt:
    return gp_Pnt(float(xyz[0]), float(xyz[1]), float(xyz[2]))


def vec(xyz: Sequence[float]) -> gp_Vec:
    return gp_Vec(float(xyz[0]), float(xyz[1]), float(xyz[2]))


def direction(xyz: Sequence[float]) -> gp_Dir:
    return gp_Dir(float(xyz[0]), float(xyz[1]), float(xyz[2]))


def plane_ax2(plane: SketchPlane) -> gp_Ax2:
    return gp_Ax2(pnt(plane.origin), direction(plane.normal), direction(plane.xdir))


def plane_gp(plane: SketchPlane) -> gp_Pln:
    return gp_Pln(gp_Ax3(plane_ax2(plane)))


def explore(shape: TopoDS_Shape, kind: TopAbs_ShapeEnum) -> List[TopoDS_Shape]:
    """All sub-shapes of ``kind``, de-duplicated, in deterministic order.

    OpenCASCADE's indexed map, not a list searched for each new one. The
    list compared every edge with every edge before it, which on an
    assembly of 48 components was eighteen million comparisons and seven
    seconds of every open. The map hashes instead, and gives the same
    shapes in the same order, first met first, by the same test of
    sameness, which matters because naming hangs off this order.
    """
    found = TopTools_IndexedMapOfShape()
    TopExp.MapShapes_s(shape, kind, found)
    return [found.FindKey(i) for i in range(1, found.Extent() + 1)]


def faces(shape: TopoDS_Shape) -> List[TopoDS_Face]:
    return [TopoDS.Face_s(f) for f in explore(shape, TopAbs_FACE)]


def edges(shape: TopoDS_Shape) -> List[TopoDS_Edge]:
    return [TopoDS.Edge_s(e) for e in explore(shape, TopAbs_EDGE)]


def vertices(shape: TopoDS_Shape) -> List[TopoDS_Shape]:
    return explore(shape, TopAbs_VERTEX)


def solids(shape: TopoDS_Shape) -> List[TopoDS_Shape]:
    return explore(shape, TopAbs_SOLID)


def vertex_point(vertex: TopoDS_Shape) -> Tuple[float, float, float]:
    p = BRep_Tool.Pnt_s(TopoDS.Vertex_s(vertex))
    return (p.X(), p.Y(), p.Z())


def point_inside(shape: TopoDS_Shape, p: Sequence[float]) -> bool:
    """Whether a point is in a solid's material, not on or outside it."""
    from OCP.BRepClass3d import BRepClass3d_SolidClassifier
    from OCP.TopAbs import TopAbs_IN
    try:
        probe = BRepClass3d_SolidClassifier(shape, pnt(p), 1e-6)
        return probe.State() == TopAbs_IN
    except Exception:
        return False


def ray_meets(shape: TopoDS_Shape, p: Sequence[float],
              direction: Sequence[float]) -> bool:
    """Whether a shape lies anywhere ahead of a point along a direction."""
    from OCP.IntCurvesFace import IntCurvesFace_ShapeIntersector
    from OCP.gp import gp_Lin
    try:
        probe = IntCurvesFace_ShapeIntersector()
        probe.Load(shape, 1e-6)
        probe.Perform(gp_Lin(pnt(p), gp_Dir(*direction)), 1e-4, 1e9)
        return probe.NbPnt() > 0
    except Exception:
        return False


def touches(shape: TopoDS_Shape, p: Sequence[float],
            within: float = 1e-3) -> bool:
    """Whether a point lies on a face, an edge or a vertex."""
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeVertex
    from OCP.BRepExtrema import BRepExtrema_DistShapeShape
    box = bounding_box(shape)
    if any(not box[i] - within <= p[i] <= box[i + 3] + within
           for i in range(3)):
        return False
    try:
        gap = BRepExtrema_DistShapeShape(
            BRepBuilderAPI_MakeVertex(pnt(p)).Vertex(), shape)
        return gap.IsDone() and gap.Value() <= within
    except Exception:                                   # noqa: BLE001
        return False


def nearness(shape: TopoDS_Shape, centre: Sequence[float],
             p: Sequence[float]) -> Tuple[int, float]:
    """What "near a point" sorts by: a piece the point lies on comes first,
    then how far its middle is. By the middle alone, a point on a long edge
    was given a shorter one beside it."""
    return (0 if touches(shape, p) else 1, math.dist(centre, p))


def inside_test(shape: TopoDS_Shape):
    """``point_inside`` for many points of one solid: the solid is taken
    in once, which is most of what asking costs."""
    from OCP.BRepClass3d import BRepClass3d_SolidClassifier
    from OCP.TopAbs import TopAbs_IN
    probe = BRepClass3d_SolidClassifier(shape)

    def inside(p: Sequence[float]) -> bool:
        try:
            probe.Perform(pnt(p), 1e-6)
            return probe.State() == TopAbs_IN
        except Exception:
            return False
    return inside


def same_shape(a: Optional[TopoDS_Shape],
               b: Optional[TopoDS_Shape]) -> bool:
    """Whether two shapes are the same geometry, not merely equal-looking.

    A multibody part is a fresh compound every rebuild even when every
    body in it is the one it was, so a compound is compared by what it
    holds, one level down.
    """
    if a is None or b is None or a.IsNull() or b.IsNull():
        return False
    if a.IsEqual(b):
        return True
    if (a.ShapeType() != TopAbs_COMPOUND
            or b.ShapeType() != TopAbs_COMPOUND):
        return False
    left, right = TopoDS_Iterator(a), TopoDS_Iterator(b)
    while left.More() and right.More():
        if not left.Value().IsEqual(right.Value()):
            return False
        left.Next()
        right.Next()
    return not left.More() and not right.More()


def is_valid(shape: Optional[TopoDS_Shape]) -> bool:
    return shape is not None and not shape.IsNull()


def bounding_box(shape: TopoDS_Shape) -> Tuple[float, float, float, float, float, float]:
    if shape.ShapeType() == TopAbs_COMPOUND:
        # a compound of many pieces, measured a piece at a time and each
        # piece only once: most of them are the same pieces as last time
        parts = pieces(shape)
        if len(parts) > 1:
            boxes = [b for b in map(_box_of, parts) if b != _NO_BOX]
            if not boxes:
                return _NO_BOX
            return (min(b[0] for b in boxes), min(b[1] for b in boxes),
                    min(b[2] for b in boxes), max(b[3] for b in boxes),
                    max(b[4] for b in boxes), max(b[5] for b in boxes))
    box = Bnd_Box()
    BRepBndLib.Add_s(shape, box, True)
    if box.IsVoid():
        return _NO_BOX
    return box.Get()


_NO_BOX = (0.0, 0.0, 0.0, 0.0, 0.0, 0.0)


def exact_bounding_box(shape: TopoDS_Shape
                       ) -> Tuple[float, float, float, float, float, float]:
    """The tight box, for the sizes a person or an agent reads.

    :func:`bounding_box` is OCC's quick box, which is padded around curved
    faces: a hex nut whose corners a revolved cone chamfers measured 19.63
    across its 17 mm flats.  Good enough for culling, wrong as a size.
    """
    if shape is None or shape.IsNull():
        return _NO_BOX
    box = Bnd_Box()
    try:
        BRepBndLib.AddOptimal_s(shape, box, False, False)
    except Exception:
        return bounding_box(shape)
    if box.IsVoid():
        return _NO_BOX
    return box.Get()


# How far OpenCASCADE's two integrations may differ before a mesh of the
# shape is asked which is right, and how far from that mesh the better of
# them may be before the mesh is believed over both.
_AGREE = 2e-3
_BELIEVE_MESH = 2e-2


def _freeform(shape: TopoDS_Shape) -> str:
    """"" for planes and simple curves; "swept" where a curve has been
    swept, turned or offset into a surface; else "spline" where any face
    or edge is more than a simple curve."""
    from OCP.BRepAdaptor import BRepAdaptor_Curve, BRepAdaptor_Surface
    from OCP.GeomAbs import GeomAbs_CurveType as C, GeomAbs_SurfaceType as S
    plain = (S.GeomAbs_Plane, S.GeomAbs_Cylinder, S.GeomAbs_Cone,
             S.GeomAbs_Sphere, S.GeomAbs_Torus)
    made = (S.GeomAbs_SurfaceOfExtrusion, S.GeomAbs_SurfaceOfRevolution,
            S.GeomAbs_OffsetSurface)
    found = TopTools_IndexedMapOfShape()
    TopExp.MapShapes_s(shape, TopAbs_FACE, found)
    worst = ""
    for i in range(1, found.Extent() + 1):
        face = TopoDS.Face_s(found.FindKey(i))
        surface = BRepAdaptor_Surface(face, False)
        kind = surface.GetType()
        if kind in made:
            # a swept ellipse has no knots to lose, and costs to convert
            if kind == S.GeomAbs_OffsetSurface:
                return "swept"
            if surface.BasisCurve().GetType() in (
                    C.GeomAbs_BSplineCurve, C.GeomAbs_BezierCurve,
                    C.GeomAbs_OffsetCurve, C.GeomAbs_OtherCurve):
                return "swept"
            worst = "spline"
        if kind not in plain:
            worst = "spline"
    if worst:
        return worst
    simple = (C.GeomAbs_Line, C.GeomAbs_Circle, C.GeomAbs_Ellipse,
              C.GeomAbs_Hyperbola, C.GeomAbs_Parabola)
    found.Clear()
    TopExp.MapShapes_s(shape, TopAbs_EDGE, found)
    for i in range(1, found.Extent() + 1):
        edge = TopoDS.Edge_s(found.FindKey(i))
        if BRep_Tool.Degenerated_s(edge):
            continue
        if BRepAdaptor_Curve(edge).GetType() not in simple:
            return "spline"
    return ""


def _meshed(shape: TopoDS_Shape, apart: float
            ) -> Optional[Tuple[float, float, Tuple[float, float, float]]]:
    """Volume, area and first moments of a mesh of a copy of a shape, or
    None where a face would not mesh.

    ``apart`` is how far apart the two answers it is to judge are, as a
    fraction: telling a quarter from nothing takes a hundredth of the
    triangles that telling a thousandth does.
    """
    import numpy as np
    from OCP.BRepMesh import BRepMesh_IncrementalMesh
    from OCP.TopAbs import TopAbs_REVERSED
    from OCP.TopLoc import TopLoc_Location
    box = bounding_box(shape)
    size = math.dist(box[:3], box[3:])
    if not size:
        return None
    middle = np.array([(box[i] + box[i + 3]) / 2.0 for i in range(3)])
    work = BRepBuilderAPI_Copy(shape, True, False).Shape()
    fine = min(5e-4, max(4e-5, apart / 60.0))
    BRepMesh_IncrementalMesh(work, max(size * fine, 1e-5), False, 0.4, True)
    vol, area, moment = 0.0, 0.0, np.zeros(3)
    for face in explore(work, TopAbs_FACE):
        loc = TopLoc_Location()
        net = BRep_Tool.Triangulation_s(TopoDS.Face_s(face), loc)
        if net is None:
            return None
        move = loc.Transformation()
        at = np.array([
            (p.X(), p.Y(), p.Z()) for p in
            (net.Node(i).Transformed(move)
             for i in range(1, net.NbNodes() + 1))]) - middle
        tri = np.array([net.Triangle(i).Get()
                        for i in range(1, net.NbTriangles() + 1)]) - 1
        if (face.Orientation() == TopAbs_REVERSED) != move.IsNegative():
            tri = tri[:, [0, 2, 1]]
        a, b, c = at[tri[:, 0]], at[tri[:, 1]], at[tri[:, 2]]
        normal = np.cross(b - a, c - a)
        area += float(np.linalg.norm(normal, axis=1).sum()) / 2.0
        each = (a * normal).sum(axis=1) / 6.0
        vol += float(each.sum())
        moment += (each[:, None] * (a + b + c) / 4.0).sum(axis=0)
    moment += vol * middle
    return vol, area, (float(moment[0]), float(moment[1]), float(moment[2]))


def _nurbs_safe(shape: TopoDS_Shape) -> bool:
    """Whether every face and face-edge in ``shape`` can safely enter
    ``BRepBuilderAPI_NurbsConvert``.

    OpenCASCADE 7.9.3's ``BRepTools_NurbsConvertModification::NewCurve2d``
    dereferences a null ``Geom2d_Curve`` handle (SIGSEGV, uncatchable from
    Python) when any edge on a face has no 2D PCurve.
    """
    for f in explore(shape, TopAbs_FACE):
        face = TopoDS.Face_s(f)
        if BRep_Tool.Surface_s(face) is None:
            return False
        for e in explore(face, TopAbs_EDGE):
            edge = TopoDS.Edge_s(e)
            curve2d = BRep_Tool.CurveOnSurface_s(edge, face, 0.0, 0.0)
            if curve2d is None:
                return False
    return True


def _repair_pcurves(shape: TopoDS_Shape) -> Optional[TopoDS_Shape]:
    """Return a copy of ``shape`` with missing 2D PCurves rebuilt, or None if
    any face or face-edge is still unsafe for ``BRepBuilderAPI_NurbsConvert``."""
    from OCP.ShapeFix import ShapeFix_Edge
    work = BRepBuilderAPI_Copy(shape, True, False).Shape()
    fixer = ShapeFix_Edge()
    for f in explore(work, TopAbs_FACE):
        face = TopoDS.Face_s(f)
        if BRep_Tool.Surface_s(face) is None:
            return None
        for e in explore(face, TopAbs_EDGE):
            edge = TopoDS.Edge_s(e)
            if BRep_Tool.CurveOnSurface_s(edge, face, 0.0, 0.0) is None:
                fixer.FixAddPCurve(edge, face, False)
    return work if _nurbs_safe(work) else None


def _integrate(shape: TopoDS_Shape, what: str) -> Tuple[Any, ...]:
    """One piece's ``(volume, first moments)``, or its ``(area,)``.

    OpenCASCADE's plain integration takes each face in one go, which is
    exact enough on planes and cylinders and can be wildly out on a spline:
    a lofted wing weighed a quarter too little and a sharklet came out
    negative.  So wherever there is a freeform face or edge the adaptive
    integration is made as well.  It only divides a face at the knots of a
    B-spline surface, so a swept spline is measured on a B-spline copy:
    as swept, an extruded airfoil measured 2.7 times too big.  And it has
    been seen to settle on a wrong answer at looser tolerances, so when it
    and the plain one disagree a mesh says which to take.
    """
    of_volume = what == "volume"
    call = (BRepGProp.VolumeProperties_s if of_volume
            else BRepGProp.SurfaceProperties_s)

    def answer(props):
        mass = props.Mass()
        if not of_volume:
            return (mass,)
        p = props.CentreOfMass()
        return (mass, (mass * p.X(), mass * p.Y(), mass * p.Z()))

    props = GProp_GProps()
    call(shape, props)
    plain = answer(props)
    # a volume means nothing without a solid, so there is nothing to check
    if of_volume and not explore(shape, TopAbs_SOLID):
        return plain
    kind = _freeform(shape)
    if not kind:
        return plain
    work = shape
    if kind == "swept" and not _nurbs_safe(shape):
        # OpenCASCADE 7.9.3's NewCurve2d segfaults when a face edge has no 2D
        # PCurve; rebuild missing PCurves on a copy first, and if still unsafe
        # bypass NurbsConvert and measure from the mesh instead.
        repaired = _repair_pcurves(shape)
        if repaired is None:
            net = _meshed(shape, 1.0)
            if net is not None:
                return (net[0], net[2]) if of_volume else (net[1],)
            return plain
        work = repaired
    try:
        if kind == "swept":
            from OCP.BRepBuilderAPI import BRepBuilderAPI_NurbsConvert
            work = BRepBuilderAPI_NurbsConvert(work, True).Shape()
        props = GProp_GProps()
        call(work, props, 1e-5)
        fine = answer(props)
    except Exception:
        fine = plain
    else:
        if abs(fine[0] - plain[0]) <= _AGREE * abs(fine[0]):
            return fine
    net = _meshed(shape, abs(fine[0] - plain[0])
                  / max(abs(fine[0]), abs(plain[0]), 1e-12))
    if net is None:
        return fine
    target = net[0] if of_volume else net[1]
    best = min((fine, plain), key=lambda found: abs(found[0] - target))
    if abs(best[0] - target) <= _BELIEVE_MESH * abs(target):
        return best
    return (net[0], net[2]) if of_volume else (net[1],)


_SIZES: "OrderedDict[Tuple[int, bool], Tuple[TopoDS_Shape, float]]" = \
    OrderedDict()


def _quick_size(shape: TopoDS_Shape, solid: bool = True) -> float:
    """Plain integration: for telling whether a tidy left a shape as it
    was, and which way round a face is; not a size to report.

    What such a test lets through is geometry that saved parts refer to.
    Judged by :func:`volume`, a ram barrel came back with 78 faces for 83
    and every reference past them could land on another face. An area has
    a sign only here, too: a mesh's never has one.
    """
    # a cut weighs what the feature before it left, which was weighed then
    key = (hash(shape), solid)
    held = _SIZES.get(key)
    if held is not None and held[0].IsEqual(shape):
        return held[1]
    props = GProp_GProps()
    (BRepGProp.VolumeProperties_s if solid
     else BRepGProp.SurfaceProperties_s)(shape, props)
    size = props.Mass()
    _SIZES[key] = (shape, size)
    while len(_SIZES) > 64:
        try:
            _SIZES.popitem(last=False)
        except KeyError:                # another thread got there first
            break
    return size


def volume(shape: TopoDS_Shape) -> float:
    return sum(_measure(part, "volume")[0]
               for part in _measured_pieces(shape))


def surface_area(shape: TopoDS_Shape) -> float:
    """The area as a person reads it.

    :func:`face_area` is quicker and is what names, sorts and matches faces.
    Saved references hold its answers, so it stays as it is.
    """
    return sum(_measure(part, "area")[0]
               for part in _measured_pieces(shape))


def volume_and_centre(shape: TopoDS_Shape
                      ) -> Tuple[float, Tuple[float, float, float]]:
    """Volume and centre of mass from the one integration that gives both.

    Asking for them separately integrates the whole body twice, which on a
    15 000 face import is two seconds each. And a body of many pieces is
    integrated a piece at a time, each piece once: after a hole through a
    300 solid import only the solids it cut are measured again, which is
    the difference between four and a half seconds and a few hundredths.
    Volume and first moments add up, so the sum is the whole.
    """
    total = 0.0
    moment = [0.0, 0.0, 0.0]
    for part in _measured_pieces(shape):
        volume, first = _measure(part, "volume")
        total += volume
        for axis in range(3):
            moment[axis] += first[axis]
    if abs(total) < 1e-12:
        # nothing to weigh the centre by: a sheet, or nothing at all
        props = GProp_GProps()
        BRepGProp.VolumeProperties_s(shape, props)
        p = props.CentreOfMass()
        return props.Mass(), (p.X(), p.Y(), p.Z())
    return total, (moment[0] / total, moment[1] / total, moment[2] / total)


def total_area(shape: TopoDS_Shape) -> float:
    """Surface area, a piece at a time and each piece once; see above."""
    return sum(_measure(part, "area")[0] for part in _measured_pieces(shape))


# Pieces already integrated, by what was asked of them: hash -> entries of
# (piece, what, answer). Kept to a size, oldest first out.
_MEASURES: "OrderedDict[int, list]" = OrderedDict()
_MEASURES_LOCK = threading.RLock()
_MEASURES_KEEP = 8192


def forget() -> None:
    """Let go of every piece measured or boxed, and whatever it keeps alive.

    A piece holds its mesh, so these would otherwise keep a closed import's
    three hundred solids in memory until eight thousand others pushed them
    out. They are worked out again when asked for.
    """
    _BOXES.clear()
    with _MEASURES_LOCK:
        _MEASURES.clear()
        _KEPT_BY.clear()


def _measured_pieces(shape: TopoDS_Shape) -> List[TopoDS_Shape]:
    if shape.ShapeType() == TopAbs_COMPOUND:
        # one in a wrapper is that one: measured inside or out, it is known
        found = pieces(shape)
        if found:
            return found
    return [shape]


def _measured(piece: TopoDS_Shape, what: str):
    with _MEASURES_LOCK:
        entries = list(_MEASURES.get(hash(piece), ()))
    for held, kind, answer in entries:
        if kind == what and held.IsEqual(piece):
            return answer
    return None


def unmeasured(shape: TopoDS_Shape) -> Tuple[List[TopoDS_Shape], List[int]]:
    """A body's pieces, and which of them have not been measured yet."""
    parts = _measured_pieces(shape)
    return parts, [i for i, part in enumerate(parts)
                   if _measured(part, "volume") is None
                   or _measured(part, "area") is None]


def remember_measure(piece: TopoDS_Shape, what: str, answer) -> None:
    """Take a measurement made elsewhere, a worker say, as made here."""
    if _measured(piece, what) is None:
        _keep_measure(piece, what, tuple(answer))


# Pieces that are kept somewhere: hash -> (piece, who to tell its size).
_KEPT_BY: "OrderedDict[int, Tuple[TopoDS_Shape, Callable]]" = OrderedDict()


def sizes_known(shape: TopoDS_Shape) -> List[List[Any]]:
    """What has been measured of a shape: [piece, what, answer] each."""
    out: List[List[Any]] = []
    for i, piece in enumerate(_measured_pieces(shape)):
        for what in ("volume", "area"):
            answer = _measured(piece, what)
            if answer is not None:
                out.append([i, what, answer])
    return out


def sizes_given(shape: TopoDS_Shape, sizes) -> None:
    """Take what ``sizes_known`` said of this same shape as measured here.
    It is only a memory: anything that does not read right is left."""
    parts = _measured_pieces(shape)
    for i, what, answer in sizes or []:
        numbers = [answer[0]] + (list(answer[1]) if what == "volume" else [])
        if not 0 <= i < len(parts) or what not in ("volume", "area") \
                or len(numbers) != (4 if what == "volume" else 1) \
                or not all(math.isfinite(n) for n in numbers):
            continue
        remember_measure(parts[i], what, (float(answer[0]),) if what == "area"
                         else (float(answer[0]),
                               tuple(float(n) for n in answer[1])))


def tell_sizes(shape: TopoDS_Shape, told: Callable) -> None:
    """``told(piece number, what, answer)`` whenever a piece of this shape
    is measured from here on."""
    with _MEASURES_LOCK:
        for i, piece in enumerate(_measured_pieces(shape)):
            _KEPT_BY[hash(piece)] = (piece, functools.partial(told, i))
        while len(_KEPT_BY) > _MEASURES_KEEP:
            _KEPT_BY.popitem(last=False)


def _keep_measure(piece: TopoDS_Shape, what: str, answer) -> None:
    key = hash(piece)
    keeper = _KEPT_BY.get(key)
    if keeper is not None and keeper[0].IsEqual(piece):
        keeper[1](what, answer)
    with _MEASURES_LOCK:
        _MEASURES.setdefault(key, []).append((piece, what, answer))
        _MEASURES.move_to_end(key)
        while len(_MEASURES) > _MEASURES_KEEP:
            _MEASURES.popitem(last=False)


def _measure(piece: TopoDS_Shape, what: str):
    known = _measured(piece, what)
    if known is not None:
        return known
    # A part weighs the same wherever it stands. Every placing of one makes
    # a new location, so an assembly's parts were measured again each time
    # they were asked about: nine seconds for a hose that needs its mesh.
    from OCP.TopLoc import TopLoc_Location
    where = piece.Location()
    if not where.IsIdentity():
        move = where.Transformation()
        if not move.IsNegative() and abs(move.ScaleFactor() - 1.0) < 1e-12:
            answer = _measure(piece.Located(TopLoc_Location()), what)
            if what != "volume":
                return answer
            size, first = answer
            return size, tuple(
                sum(move.Value(r, c) * first[c - 1] for c in (1, 2, 3))
                + size * move.Value(r, 4) for r in (1, 2, 3))
    answer = _integrate(piece, what)
    _keep_measure(piece, what, answer)
    return answer


def geometry_properties(shape: TopoDS_Shape) -> Dict[str, Any]:
    """Everything about a body's size that does not depend on its material."""
    vol, centre = volume_and_centre(shape)
    xmin, ymin, zmin, xmax, ymax, zmax = exact_bounding_box(shape)
    return {
        "volume_mm3": vol,
        "area_mm2": total_area(shape),
        "centre": centre,
        "bbox": (xmax - xmin, ymax - ymin, zmax - zmin),
        "bbox_min": (xmin, ymin, zmin),
        "bbox_max": (xmax, ymax, zmax),
        "faces": len(faces(shape)),
        "edges": len(edges(shape)),
    }


def face_count(shape: TopoDS_Shape, stop: int = 0) -> int:
    """How many faces a shape has, counting no further than ``stop``."""
    from OCP.TopExp import TopExp_Explorer
    n, ex = 0, TopExp_Explorer(shape, TopAbs_FACE)
    while ex.More():
        n += 1
        if stop and n >= stop:
            break
        ex.Next()
    return n


def centre_of_mass(shape: TopoDS_Shape) -> Tuple[float, float, float]:
    if explore(shape, TopAbs_SOLID):
        return volume_and_centre(shape)[1]
    props = GProp_GProps()
    BRepGProp.VolumeProperties_s(shape, props)
    p = props.CentreOfMass()
    return (p.X(), p.Y(), p.Z())


def edge_length(edge: TopoDS_Edge) -> float:
    props = GProp_GProps()
    BRepGProp.LinearProperties_s(edge, props)
    return props.Mass()


def face_area(face: TopoDS_Face) -> float:
    props = GProp_GProps()
    BRepGProp.SurfaceProperties_s(face, props)
    return props.Mass()


def outline_centre(face: TopoDS_Shape) -> Tuple[float, float, float]:
    """The middle of a flat face as its outline has it, whatever holes are
    in it: one off to a side does not pull it over."""
    from OCP.BRepTools import BRepTools
    try:
        filled = BRepBuilderAPI_MakeFace(
            BRepTools.OuterWire_s(TopoDS.Face_s(face)), True)
        if filled.IsDone():
            return shape_centre(filled.Face())
    except Exception:                                       # noqa: BLE001
        pass
    return shape_centre(face)


def shape_centre(shape: TopoDS_Shape) -> Tuple[float, float, float]:
    """Geometric centre of a sub-shape, used for persistent naming."""
    props = GProp_GProps()
    if shape.ShapeType() == TopAbs_VERTEX:
        p = BRep_Tool.Pnt_s(TopoDS.Vertex_s(shape))
        return (p.X(), p.Y(), p.Z())
    if shape.ShapeType() == TopAbs_EDGE:
        BRepGProp.LinearProperties_s(shape, props)
    else:
        BRepGProp.SurfaceProperties_s(shape, props)
    p = props.CentreOfMass()
    return (p.X(), p.Y(), p.Z())


def copy_shape(shape: TopoDS_Shape) -> TopoDS_Shape:
    return BRepBuilderAPI_Copy(shape).Shape()


def compound(shapes: Sequence[TopoDS_Shape]) -> TopoDS_Compound:
    comp = TopoDS_Compound()
    builder = BRep_Builder()
    builder.MakeCompound(comp)
    for s in shapes:
        if is_valid(s):
            builder.Add(comp, s)
    return comp


def heal(shape: TopoDS_Shape) -> TopoDS_Shape:
    """Repair small inconsistencies that upstream algorithms can leave.

    On a copy. ShapeFix mends faces where they stand, and the faces of a
    boolean's result are shared with the shapes that went into it, so
    healing a cut late in the tree was rewriting the body as it had been
    several features earlier: on one sample part its volume dropped by
    an eighth after the fact. Nothing looked back at earlier shapes, so
    it went unseen until results started being kept. A copy costs a
    little; a history that edits itself costs correctness.
    """
    return heal_h(shape)[0]


# a sketch's curves are split on every core past this many: below it the
# threads cost more to start than the split takes
PARALLEL_FROM = 64


def _analysed(shape: TopoDS_Shape) -> bool:
    try:
        return BRepCheck_Analyzer(shape, True, True).IsValid()
    except TypeError:
        return BRepCheck_Analyzer(shape).IsValid()


# A flat face with more wires than this is checked a few of them at a time.
# OpenCASCADE tries every wire of a face against every other, so a plate of
# 1200 holes took eight seconds to be found good after every feature on it.
WIRES_TOGETHER = 16


def _sound_in_groups(shape: TopoDS_Shape) -> Optional[bool]:
    """The validity check with the holes of big flat faces taken in groups,
    or None when nothing in the shape calls for it.

    Two holes whose boxes are apart can neither cross nor hold one another,
    so each is tried against the face's outline and only the holes near it.
    Everything else OpenCASCADE checks, it still does: every face with its
    edges and corners, each shell shut and facing one way, each solid."""
    from OCP.BRepCheck import (BRepCheck_Shell, BRepCheck_Solid,
                               BRepCheck_Status)
    if shape.ShapeType() not in (TopAbs_COMPOUND, TopAbs_SOLID, TopAbs_SHELL,
                                 TopAbs_FACE):
        return None
    all_faces = explore(shape, TopAbs_FACE)
    split, plain = [], []
    for face in all_faces:
        groups = _hole_groups(TopoDS.Face_s(face))
        if groups is None:
            plain.append(face)
        else:
            split += groups
    if not split:
        return None
    for kind in (TopAbs_WIRE, TopAbs_EDGE, TopAbs_VERTEX):
        if TopExp_Explorer(shape, kind, TopAbs_FACE).More():
            return None                 # loose ones are for the whole check
    good = BRepCheck_Status.BRepCheck_NoError
    for one in explore(shape, TopAbs_SHELL):
        shell = BRepCheck_Shell(TopoDS.Shell_s(one))
        if any(s != good for s in shell.Status()):
            return False
    for one in explore(shape, TopAbs_SOLID):
        for skin in explore(one, TopAbs_SHELL):
            shell = BRepCheck_Shell(TopoDS.Shell_s(skin))
            if shell.Closed(False) != good \
                    or shell.Orientation(False) != good:
                return False
        solid = BRepCheck_Solid(TopoDS.Solid_s(one))
        solid.Minimum()
        if any(s != good for s in solid.Status()):
            return False
    return _analysed(compound(plain + split))


def _hole_groups(face: TopoDS_Face) -> Optional[List[TopoDS_Shape]]:
    """A flat face with many holes as several of the same outline with a
    few holes each, those that come near each other kept together."""
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.BRepTools import BRepTools
    from OCP.GeomAbs import GeomAbs_Plane
    forward = TopoDS.Face_s(face.Oriented(TopAbs_FORWARD))
    wires, walk = [], TopoDS_Iterator(forward)
    while walk.More():
        wires.append(walk.Value())
        walk.Next()
    if len(wires) <= WIRES_TOGETHER + 1 \
            or any(w.ShapeType() != TopAbs_WIRE for w in wires) \
            or BRepAdaptor_Surface(forward).GetType() != GeomAbs_Plane:
        return None
    outline = BRepTools.OuterWire_s(forward)
    holes = [w for w in wires if not w.IsSame(outline)]
    if len(holes) != len(wires) - 1:
        return None
    boxes = [bounding_box(h) for h in holes]
    lead = list(range(len(holes)))

    def first(i):
        while lead[i] != i:
            lead[i] = lead[lead[i]]
            i = lead[i]
        return i
    # along the axis they are spread over most, so few are open at a time
    spread = [max(b[a + 3] for b in boxes) - min(b[a] for b in boxes)
              for a in range(3)]
    along = spread.index(max(spread))
    open_: List[int] = []
    for i in sorted(lead[:], key=lambda n: boxes[n][along]):
        start = boxes[i][along]
        open_ = [j for j in open_ if boxes[j][along + 3] >= start]
        for j in open_:
            if _boxes_meet(boxes[i], boxes[j], 1e-3):
                lead[first(i)] = first(j)
        open_.append(i)
    near: Dict[int, List[int]] = {}
    for i in range(len(holes)):
        near.setdefault(first(i), []).append(i)
    builder, out, batch = BRep_Builder(), [], []

    def close():
        # an outline of its own: OpenCASCADE checks faces side by side, and
        # two of them with one wire between them now and then came out bad
        ahead = outline.Oriented(TopAbs_FORWARD)
        rim = ahead.EmptyCopied()
        edge = TopoDS_Iterator(ahead)
        while edge.More():
            builder.Add(rim, edge.Value())
            edge.Next()
        rim.Closed(outline.Closed())
        part = forward.EmptyCopied()
        builder.Add(part, rim.Oriented(outline.Orientation()))
        for i in batch:
            builder.Add(part, holes[i])
        out.append(part.Oriented(face.Orientation()))
        batch.clear()
    for group in near.values():
        if batch and len(batch) + len(group) > WIRES_TOGETHER:
            close()
        batch.extend(group)
    close()
    return out


def _bodies_once(shape: TopoDS_Shape) -> List[TopoDS_Shape]:
    """The different bodies of an assembly that holds some of them several
    times, or [] when it holds none twice. A body is as sound wherever it
    stands, and bodies beside each other are not checked against each
    other: forty bolts are one check."""
    from OCP.TopLoc import TopLoc_Location
    from OCP.TopoDS import TopoDS_Iterator
    if shape is None or shape.IsNull() \
            or shape.ShapeType() != TopAbs_COMPOUND:
        return []
    alike: Dict[int, List[TopoDS_Shape]] = {}
    out, todo, again = [], [shape], False
    while todo:
        walk = TopoDS_Iterator(todo.pop())
        while walk.More():
            one = walk.Value()
            walk.Next()
            if one.ShapeType() == TopAbs_COMPOUND:
                todo.append(one)
                continue
            body = one.Located(TopLoc_Location())
            same = alike.setdefault(hash(body), [])
            if any(body.IsSame(b) for b in same):
                again = True
                continue
            same.append(body)
            out.append(body)
    return out if again else []


def sound(shape: TopoDS_Shape) -> bool:
    """Whether a shape passes OpenCASCADE's validity check, worked out on
    every core: its faces and edges are checked side by side."""
    alone = _bodies_once(shape)
    if alone:
        return all(sound(body) for body in alone)

    def check(what) -> bool:
        try:
            quick = _sound_in_groups(what)
        except Exception:                               # noqa: BLE001
            quick = None
        if quick is not None:
            return quick
        return _analysed(what)
    if check(shape):
        return True
    # The triangles it was drawn with are checked along with it, and those
    # say nothing of the solid: without them, once more
    from OCP.BRepBuilderAPI import BRepBuilderAPI_Copy
    return check(BRepBuilderAPI_Copy(shape, True, False).Shape())


def check(shape: TopoDS_Shape, what: str) -> TopoDS_Shape:
    return check_h(shape, what)[0]


# ==========================================================================
# history: what became of the faces that went into an operation
# ==========================================================================


class History:
    """What an operation made of the faces it was given.

    ``image(face)`` is the faces of the result a face of an argument became:
    itself when nothing touched it, several when it was split, one when it
    was merged into a neighbour, none when it was removed.  ``None`` means
    the operation cannot say, and the caller falls back on matching by
    geometry.  ``generated(sub)`` is what a sub-shape of a profile or edge
    gave rise to (the side face swept from an edge).  Nothing here is stored:
    it holds the OpenCASCADE builder for as long as the caller wants to ask,
    and what outlives a rebuild is the index map `provenance` writes from it.
    """

    def __init__(self, image=None, generated=None, first=None, last=None):
        self._image = image
        self._generated = generated
        self._first = first
        self._last = last

    @classmethod
    def identity(cls) -> "History":
        return cls(image=lambda f: [f])

    @property
    def known(self) -> bool:
        return self._image is not None

    def image(self, face: TopoDS_Shape):
        return None if self._image is None else self._image(face)

    def generated(self, sub: TopoDS_Shape) -> List[TopoDS_Shape]:
        if self._generated is None:
            return []
        return self._generated(sub)

    def first_faces(self) -> List[TopoDS_Face]:
        return faces(self._first) if self._first is not None else []

    def last_faces(self) -> List[TopoDS_Face]:
        return faces(self._last) if self._last is not None else []

    def then(self, other: "History") -> "History":
        """This operation followed by ``other``, as one history."""
        if self._image is None or other._image is None:
            return History(image=None, generated=self._generated,
                           first=self._first, last=self._last)
        mine, theirs = self._image, other._image

        def image(face):
            out: List[TopoDS_Shape] = []
            for mid in mine(face):
                for new in theirs(mid):
                    if not any(new.IsSame(o) for o in out):
                        out.append(new)
            return out

        def generated(sub):
            out = []
            for mid in self.generated(sub):
                out.extend(theirs(mid))
            return out

        return History(image=image, generated=generated if self._generated
                       is not None else None, first=self._first,
                       last=self._last)


def _list(items) -> List[TopoDS_Shape]:
    """The shapes of an OpenCASCADE list. Iterating one from Python costs
    about a millisecond however short it is, which added up to seconds over
    the faces of a big part; taking from the front of a copy is seventy times
    quicker."""
    try:
        rest = type(items)(items)
        out: List[TopoDS_Shape] = []
        while rest.Size():
            out.append(rest.First())
            rest.RemoveFirst()
        return out
    except Exception:
        return [s for s in items]


def algo_history(algo) -> History:
    """The history of a boolean or any other OpenCASCADE shape builder."""
    def image(face):
        if algo.IsDeleted(face):
            return []
        made = _list(algo.Modified(face))
        return made if made else [face]

    def generated(sub):
        return _list(algo.Generated(sub))

    return History(image=image, generated=generated)


def remap_history(old: TopoDS_Shape, new: TopoDS_Shape,
                  context: Any = None) -> History:
    """For a repair that changes no geometry: each face of ``old`` is the
    face of ``new`` it still is, the very one if it survived, else the one
    the repair says replaced it (``context``, ShapeFix's record), else the
    one in the same place with the same surface and area. Matching by
    place measures every face, so it is the last resort."""
    state: Dict[str, Any] = {}

    def held():
        if "held" not in state:
            found = TopTools_IndexedMapOfShape()
            TopExp.MapShapes_s(new, TopAbs_FACE, found)
            state["held"] = found
        return state["held"]

    def keys():
        if "keys" not in state:
            table: Dict[Any, List[TopoDS_Shape]] = {}
            for f in faces(new):
                table.setdefault(_face_key(f), []).append(f)
            state["keys"] = table
        return state["keys"]

    def replaced(face):
        if context is None:
            return None
        try:
            if not context.IsRecorded(face):
                return None
            value = context.Value(face)
        except Exception:
            return None
        if value is None or value.IsNull():
            return None
        got = [value] if value.ShapeType() == TopAbs_FACE else faces(value)
        inside = held()
        return got if got and all(inside.Contains(f) for f in got) else None

    def image(face):
        if held().Contains(face):
            return [face]
        got = replaced(face)
        if got is not None:
            return got
        return list(keys().get(_face_key(face), ()))

    return History(image=image)


def _face_key(face: TopoDS_Shape):
    props = GProp_GProps()
    BRepGProp.SurfaceProperties_s(face, props)
    p = props.CentreOfMass()
    try:
        from OCP.BRepAdaptor import BRepAdaptor_Surface
        geom = BRepAdaptor_Surface(TopoDS.Face_s(face)).GetType().value
    except Exception:
        geom = -1
    return (geom, round(p.X(), 3), round(p.Y(), 3), round(p.Z(), 3),
            round(props.Mass(), 2))




def mend_h(shape: TopoDS_Shape) -> Tuple[TopoDS_Shape, History]:
    """``heal_h`` for a boolean's result, only where something is wrong
    with it. Of 2267 sound results in 522 real parts the repair changed
    none, not a face, an order or a tolerance, and it was nearly half of
    the time a cut took."""
    if sound(shape):
        return in_walking_order(shape)
    return heal_h(shape)


_WALKED = TopTools_IndexedMapOfShape()


def in_walking_order(shape: TopoDS_Shape) -> Tuple[TopoDS_Shape, History]:
    """The edges of each outline listed as one would walk round it.

    A boolean lists those of a face it changed as it found them. The next
    step takes its faces and edges in the order it meets them, and a saved
    reference leans on that order between two places that are equally near,
    so parts made before the repair was left out need it kept. Only the
    outlines out of order are touched, which are the ones just made."""
    from OCP.BRepTools import BRepTools_ReShape
    from OCP.ShapeFix import ShapeFix_Wire
    swap = None
    # a face nothing touched is the very one it was a feature ago
    if _WALKED.Extent() > 20000:
        _WALKED.Clear()
    try:
        for face in explore(shape, TopAbs_FACE):
            seen = _WALKED.Extent()
            if _WALKED.Add(face) <= seen:
                continue
            forward = TopoDS.Face_s(face.Oriented(TopAbs_FORWARD))
            walk = TopoDS_Iterator(forward)
            while walk.More():
                wire = walk.Value().Oriented(TopAbs_FORWARD)
                walk.Next()
                if wire.ShapeType() != TopAbs_WIRE or _walkable(wire):
                    continue
                fixer = ShapeFix_Wire(TopoDS.Wire_s(wire), forward, 1e-7)
                fixer.ModifyTopologyMode = True
                fixer.FixReorder()
                if swap is None:
                    swap = BRepTools_ReShape()
                swap.Replace(wire, fixer.Wire())
        if swap is None:
            return shape, History.identity()
        done = swap.Apply(shape)
    except Exception:                                   # noqa: BLE001
        return shape, History.identity()
    if not is_valid(done):
        return shape, History.identity()

    def image(face):
        now = swap.Value(face)
        return [now] if not now.IsNull() else [face]
    return done, History(image=image)


def _walkable(wire: TopoDS_Shape) -> bool:
    """Whether the edges of a wire follow one another, in the order they are
    listed or in just the opposite one, which the repair left alone too."""
    ends, edge = [], TopoDS_Iterator(wire)
    while edge.More():
        here = TopoDS.Edge_s(edge.Value())
        edge.Next()
        ends.append((TopExp.FirstVertex_s(here, True),
                     TopExp.LastVertex_s(here, True)))
    if len(ends) < 2:
        return True
    return (all(ends[n - 1][1].IsSame(ends[n][0]) for n in range(len(ends)))
            or all(ends[n][1].IsSame(ends[n - 1][0])
                   for n in range(len(ends))))


def heal_h(shape: TopoDS_Shape) -> Tuple[TopoDS_Shape, History]:
    """``heal`` and what it did to the faces."""
    try:
        cp = BRepBuilderAPI_Copy(shape)
        work = cp.Shape()
        fixer = ShapeFix_Shape(work)
        fixer.Perform()
        fixed = fixer.Shape()
        if not is_valid(fixed):
            return shape, History.identity()
        if not _same_size(shape, fixed) and sound(shape):
            # nothing was wrong with it and the repair changed it: a ring
            # on its own came back as nothing at all
            return shape, History.identity()
        copied = History(image=lambda f: _list(cp.Modified(f)))
        return fixed, copied.then(remap_history(work, fixed,
                                                fixer.Context()))
    except Exception:
        return shape, History.identity()


def _same_size(a: TopoDS_Shape, b: TopoDS_Shape) -> bool:
    """Whether two shapes hold as many solids, of the same volume."""
    solids_a = len(explore(a, TopAbs_SOLID))
    if solids_a != len(explore(b, TopAbs_SOLID)):
        return False
    if not solids_a:
        return True
    va, vb = _quick_size(a), _quick_size(b)
    return abs(va - vb) <= max(1e-6, abs(va) * 1e-6)


def check_h(shape: TopoDS_Shape, what: str) -> Tuple[TopoDS_Shape, History]:
    if not is_valid(shape):
        raise KernelError("%s produced no geometry" % what)
    hist = History.identity()
    if not sound(shape):
        shape, hist = heal_h(shape)
        if not sound(shape):
            raise KernelError("%s produced an invalid solid" % what)
    return shape, hist


# ==========================================================================
# sketch -> topology
# ==========================================================================


def _sketch_edge(sketch: Sketch, eid: int) -> Optional[TopoDS_Edge]:
    ent = sketch.entities[eid]
    plane = sketch.plane

    if ent.kind == "line":
        a = sketch.points[ent.points[0]]
        b = sketch.points[ent.points[1]]
        if math.hypot(b.x - a.x, b.y - a.y) < 1e-9:
            return None
        mk = BRepBuilderAPI_MakeEdge(pnt(plane.to_3d(a.x, a.y)),
                                     pnt(plane.to_3d(b.x, b.y)))
        return mk.Edge() if mk.IsDone() else None

    if ent.kind in ("circle", "arc"):
        if ent.radius < 1e-9:
            return None
        c = sketch.points[ent.points[0]]
        ax2 = gp_Ax2(pnt(plane.to_3d(c.x, c.y)),
                     direction(plane.normal), direction(plane.xdir))
        circ = gp_Circ(ax2, ent.radius)
        if ent.kind == "circle":
            mk = BRepBuilderAPI_MakeEdge(circ)
        else:
            a0, a1 = sketch.arc_angles(eid)
            if abs(a1 - a0) < 1e-9:
                return None
            mk = BRepBuilderAPI_MakeEdge(circ, a0, a1)
        return mk.Edge() if mk.IsDone() else None

    if ent.kind == "ellipse":
        (cx, cy), a, b, turn = sketch.ellipse_axes(eid)
        if a < 1e-9 or b < 1e-9:
            return None
        major = (math.cos(turn), math.sin(turn))
        if b > a:
            # OCCT's ellipse is its longer axis first
            a, b = b, a
            major = (-major[1], major[0])
        u = plane.xdir
        v = plane.ydir
        along = tuple(major[0] * u[i] + major[1] * v[i] for i in range(3))
        ax2 = gp_Ax2(pnt(plane.to_3d(cx, cy)), direction(plane.normal),
                     direction(along))
        from OCP.gp import gp_Elips
        mk = BRepBuilderAPI_MakeEdge(gp_Elips(ax2, a, b))
        return mk.Edge() if mk.IsDone() else None

    if ent.kind == "spline":
        pts = [sketch.points[p] for p in ent.points]
        if len(pts) < 2:
            return None
        closed = len(ent.points) > 3 and ent.points[0] == ent.points[-1]
        curve = _spline_curve([plane.to_3d(p.x, p.y) for p in pts],
                              plane.normal, ent.fit == "through", closed)
        if curve is None:
            return None
        mk = BRepBuilderAPI_MakeEdge(curve)
        return mk.Edge() if mk.IsDone() else None

    return None


def _spline_curve(pts: Sequence[Sequence[float]], normal: Sequence[float],
                  through: bool, closed: bool):
    """A sketch spline's curve.

    The fitter used before only passes near the points, with whatever
    degree up to eight suits it: that looped over itself round a 14 point
    airfoil, and left the sketch's plane round a 27 point one, so nothing
    would cap.  New splines are interpolated.  Saved ones keep the fitted
    curve, unless it is one of those that will not lie flat.
    """
    if not through:
        try:
            arr = TColgp_Array1OfPnt(1, len(pts))
            for i, p in enumerate(pts, start=1):
                arr.SetValue(i, pnt(p))
            curve = GeomAPI_PointsToBSpline(arr).Curve()
            t0, t1 = curve.FirstParameter(), curve.LastParameter()
            level = sum(a * b for a, b in zip(pts[0], normal))
            off = 0.0
            for i in range(65):
                q = curve.Value(t0 + (t1 - t0) * i / 64.0)
                off = max(off, abs(q.X() * normal[0] + q.Y() * normal[1]
                                   + q.Z() * normal[2] - level))
            if off < 1e-4:
                return curve
        except Exception:
            pass
    from OCP.GeomAPI import GeomAPI_Interpolate
    from OCP.TColgp import TColgp_HArray1OfPnt
    kept: List[Sequence[float]] = []
    for p in (pts[:-1] if closed else pts):
        if not kept or math.dist(kept[-1], p) > 1e-6:
            kept.append(p)
    if closed and len(kept) > 1 and math.dist(kept[0], kept[-1]) <= 1e-6:
        kept.pop()
    if len(kept) < (3 if closed else 2):
        return None
    held = TColgp_HArray1OfPnt(1, len(kept))
    for i, p in enumerate(kept, start=1):
        held.SetValue(i, pnt(p))
    made = GeomAPI_Interpolate(held, closed, TOL)
    made.Perform()
    return made.Curve() if made.IsDone() else None


def _chains(sketch: Sketch) -> Tuple[List[List[int]], List[List[int]]]:
    """Split a sketch's geometry into (closed loops, open chains)."""
    ents = {eid: e for eid, e in sketch.entities.items()
            if not e.construction
            and e.kind in ("line", "arc", "circle", "spline", "ellipse")}

    loops: List[List[int]] = []
    open_chains: List[List[int]] = []

    # circles, ellipses and closed splines are self-closed
    for eid, e in list(ents.items()):
        if (e.kind in ("circle", "ellipse")
                or e.kind == "spline" and len(e.points) > 3
                and e.points[0] == e.points[-1]):
            loops.append([eid])
            del ents[eid]

    def ends(eid: int) -> Tuple[int, int]:
        e = ents[eid]
        if e.kind == "arc":
            return e.points[1], e.points[2]
        return e.points[0], e.points[-1]

    # Two loose ends in one place are joined, if they are the only two
    # there: a spline drawn after the line it starts from has a point of
    # its own there, as an arc has.  Ends already joined are left be, so
    # two loops that touch at a corner stay two.
    used: Dict[int, int] = {}
    for eid in ents:
        for pid in ends(eid):
            used[pid] = used.get(pid, 0) + 1
    loose = [pid for pid, count in used.items() if count == 1]
    cell = 1e-6
    places: Dict[Tuple[int, int], List[int]] = {}
    for pid in loose:
        p = sketch.points[pid]
        places.setdefault((math.floor(p.x / cell), math.floor(p.y / cell)),
                          []).append(pid)
    same: Dict[int, int] = {}
    for pid in loose:
        p = sketch.points[pid]
        cx, cy = math.floor(p.x / cell), math.floor(p.y / cell)
        here = [q for i in (-1, 0, 1) for j in (-1, 0, 1)
                for q in places.get((cx + i, cy + j), ())
                if math.hypot(sketch.points[q].x - p.x,
                              sketch.points[q].y - p.y) <= 2 * TOL]
        if len(here) == 2:
            same[pid] = min(here)
    own_ends = ends

    def ends(eid: int) -> Tuple[int, int]:
        a, b = own_ends(eid)
        return same.get(a, a), same.get(b, b)

    adjacency: Dict[int, List[int]] = {}
    for eid in ents:
        a, b = ends(eid)
        adjacency.setdefault(a, []).append(eid)
        adjacency.setdefault(b, []).append(eid)

    unused = set(ents)
    while unused:
        start = min(unused)
        chain = [start]
        unused.discard(start)
        a, b = ends(start)
        head, tail = a, b

        while True:
            nxt = None
            for cand in adjacency.get(tail, []):
                if cand in unused:
                    nxt = cand
                    break
            if nxt is None:
                break
            unused.discard(nxt)
            chain.append(nxt)
            ca, cb = ends(nxt)
            tail = cb if ca == tail else ca
            if tail == head:
                break

        while tail != head:
            prev = None
            for cand in adjacency.get(head, []):
                if cand in unused:
                    prev = cand
                    break
            if prev is None:
                break
            unused.discard(prev)
            chain.insert(0, prev)
            ca, cb = ends(prev)
            head = cb if ca == head else ca

        if tail == head and len(chain) >= 2:
            loops.append(chain)
        elif chain:
            open_chains.append(chain)

    return loops, open_chains


def _loops(sketch: Sketch) -> List[List[int]]:
    """Closed chains of sketch entities, walking the connectivity graph."""
    return _chains(sketch)[0]


def sketch_path_wire(sketch: Sketch) -> Any:
    """The longest open chain in a sketch, as a wire - a sweep path.

    A closed loop is accepted too, so a sweep can follow a full profile.
    """
    loops, open_chains = _chains(sketch)
    candidates = sorted(open_chains + loops, key=len, reverse=True)
    for chain in candidates:
        mk = BRepBuilderAPI_MakeWire()
        ok = True
        for eid in chain:
            edge = _sketch_edge(sketch, eid)
            if edge is None:
                ok = False
                break
            mk.Add(edge)
        if ok and mk.IsDone():
            return mk.Wire()
    raise KernelError("sketch '%s' has no usable path curve" % sketch.name)


def chain_wire(edges: Sequence[Any], tolerance: float = 1e-4) -> Any:
    """Curves picked one by one, perhaps from sketches on different
    planes, as one wire: put end to end in the order they join, whatever
    order they were picked in.  Every one must meet the next; a gap or a
    fork is an error, as it is in Inventor."""
    from OCP.BRep import BRep_Tool as _Tool
    from OCP.TopExp import TopExp

    pieces = []
    for edge in edges:
        e = TopoDS.Edge_s(edge)
        a = _Tool.Pnt_s(TopExp.FirstVertex_s(e))
        b = _Tool.Pnt_s(TopExp.LastVertex_s(e))
        pieces.append((e, (a.X(), a.Y(), a.Z()), (b.X(), b.Y(), b.Z())))
    if not pieces:
        raise KernelError("pick the curves of the path")

    def near(p, q):
        return math.dist(p, q) <= tolerance

    # start from an end that nothing else meets, if there is one
    def meets(point, skip):
        return sum(1 for i, (_e, a, b) in enumerate(pieces)
                   if i != skip and (near(point, a) or near(point, b)))

    start = 0
    for i, (_e, a, b) in enumerate(pieces):
        if meets(a, i) == 0 or meets(b, i) == 0:
            start = i
            break
    order = [start]
    used = {start}
    _e, a, b = pieces[start]
    tail = b if meets(b, start) else a
    if len(pieces) > 1 and meets(tail, start) == 0:
        raise KernelError("the path's curves are not joined end to end")
    while len(order) < len(pieces):
        found = [i for i, (_e, p, q) in enumerate(pieces)
                 if i not in used and (near(tail, p) or near(tail, q))]
        if not found:
            raise KernelError("the path's curves are not joined end to "
                              "end: each has to meet the next")
        if len(found) > 1:
            raise KernelError("the path forks: more than two curves meet "
                              "at one point")
        nxt = found[0]
        used.add(nxt)
        order.append(nxt)
        _e, p, q = pieces[nxt]
        tail = q if near(tail, p) else p
    maker = BRepBuilderAPI_MakeWire()
    for i in order:
        maker.Add(pieces[i][0])
        if not maker.IsDone():
            raise KernelError("the path's curves are not joined end to end")
    return maker.Wire()


def _offset_open(wire: TopoDS_Shape, distance: float) -> TopoDS_Shape:
    """An open planar wire moved sideways by ``distance``, corners kept
    sharp; which side by the sign."""
    from OCP.BRepOffsetAPI import BRepOffsetAPI_MakeOffset
    from OCP.GeomAbs import GeomAbs_Intersection
    if abs(distance) < 1e-9:
        return wire
    maker = BRepOffsetAPI_MakeOffset(TopoDS.Wire_s(wire),
                                     GeomAbs_Intersection, True)
    maker.Perform(float(distance))
    if not maker.IsDone() or maker.Shape().IsNull():
        raise KernelError("the open profile cannot be thickened that much")
    found = list(explore(maker.Shape(), TopAbs_WIRE))
    if len(found) != 1:
        raise KernelError("the open profile cannot be thickened that much")
    return found[0]


def _ordered_edges(wire: TopoDS_Shape) -> List[TopoDS_Shape]:
    """A wire's edges from its first end to its last, each the way round
    the wire runs."""
    from OCP.BRepTools import BRepTools_WireExplorer
    out = []
    walk = BRepTools_WireExplorer(TopoDS.Wire_s(wire))
    while walk.More():
        out.append(walk.Current())
        walk.Next()
    return out


def _reversed_wire(wire: TopoDS_Shape) -> TopoDS_Shape:
    maker = BRepBuilderAPI_MakeWire()
    for edge in reversed(_ordered_edges(wire)):
        maker.Add(TopoDS.Edge_s(edge.Reversed()))
    return maker.Wire()


def _ends(wire: TopoDS_Shape):
    from OCP.TopoDS import TopoDS_Vertex
    first, last = TopoDS_Vertex(), TopoDS_Vertex()
    TopExp.Vertices_s(TopoDS.Wire_s(wire), first, last)
    return BRep_Tool.Pnt_s(first), BRep_Tool.Pnt_s(last)


def thin_open(wire: TopoDS_Shape, thickness: float,
              side: str = "one") -> TopoDS_Shape:
    """An open profile given a wall: the flat band between it and its copy
    ``thickness`` to one side ("one"), the other ("other"), or half to each
    ("middle"), with square ends, as Inventor's Thin does."""
    if thickness <= 0:
        raise KernelError("the wall thickness must be more than 0")
    if side == "middle":
        a = _offset_open(wire, thickness / 2.0)
        b = _offset_open(wire, -thickness / 2.0)
    else:
        a = wire
        b = _offset_open(wire, thickness if side == "one" else -thickness)
    a0, a1 = _ends(a)
    b0, b1 = _ends(b)
    # the copy can come out running the other way round
    if a0.Distance(b0) + a1.Distance(b1) > a0.Distance(b1) + a1.Distance(b0):
        b0, b1 = b1, b0
        b = _reversed_wire(b)
    maker = BRepBuilderAPI_MakeWire()
    for edge in _ordered_edges(a):
        maker.Add(edge)
    maker.Add(BRepBuilderAPI_MakeEdge(a1, b1).Edge())
    for edge in reversed(_ordered_edges(b)):
        maker.Add(TopoDS.Edge_s(edge.Reversed()))
    maker.Add(BRepBuilderAPI_MakeEdge(b0, a0).Edge())
    if not maker.IsDone():
        raise KernelError("the open profile's wall does not close up")
    face = BRepBuilderAPI_MakeFace(maker.Wire(), True)
    if not face.IsDone():
        raise KernelError("the open profile's wall does not close up")
    return _fixed_face(face.Face())


def _fixed_face(face: TopoDS_Shape) -> TopoDS_Shape:
    fixer = ShapeFix_Face(TopoDS.Face_s(face))
    fixer.Perform()
    return fixer.Face()


# one whole circle of this radius or less, made smaller, ends the program
# inside the kernel's flat offset: no error, everything unsaved gone
_DEADLY_RADIUS = 1.0 + 1e-5


def _whole_circle(wire: TopoDS_Shape) -> Optional[TopoDS_Shape]:
    """The edge of a wire that is one whole circle, or None."""
    from OCP.BRepAdaptor import BRepAdaptor_Curve
    from OCP.GeomAbs import GeomAbs_Circle
    edges = explore(wire, TopAbs_EDGE)
    if len(edges) != 1:
        return None
    curve = BRepAdaptor_Curve(TopoDS.Edge_s(edges[0]))
    turn = abs(curve.LastParameter() - curve.FirstParameter())
    return edges[0] if curve.GetType() == GeomAbs_Circle \
        and abs(turn - 2.0 * math.pi) < 1e-6 else None


def _small_circle(wire: TopoDS_Shape) -> bool:
    from OCP.BRepAdaptor import BRepAdaptor_Curve
    edge = _whole_circle(wire)
    return edge is not None and BRepAdaptor_Curve(TopoDS.Edge_s(
        edge)).Circle().Radius() <= _DEADLY_RADIUS


def _circle_resized(wire: TopoDS_Shape, by: float) -> List[TopoDS_Shape]:
    """A wire that is one circle with ``by`` more radius, begun at the same
    place and run the same way; nothing when no radius is left."""
    from OCP.BRepAdaptor import BRepAdaptor_Curve
    edge = _whole_circle(wire)
    curve = BRepAdaptor_Curve(TopoDS.Edge_s(edge))
    circle = curve.Circle()
    radius = circle.Radius() + by
    if radius < 1e-6:
        return []
    circle.SetRadius(radius)
    made = BRepBuilderAPI_MakeEdge(circle, curve.FirstParameter(),
                                   curve.LastParameter()).Edge()
    return [BRepBuilderAPI_MakeWire(TopoDS.Edge_s(
        made.Oriented(edge.Orientation()))).Wire()]


def _bare_wire(wire: TopoDS_Shape) -> TopoDS_Shape:
    """A wire of new edges on the same curves.  Those the kernel's offset
    makes keep where they lay on a plane of its own, and a cut that goes by
    that passes a whole circle by; the wire itself when it will not join."""
    from OCP.BRepAdaptor import BRepAdaptor_Curve
    maker = BRepBuilderAPI_MakeWire()
    for edge in _ordered_edges(wire):
        curve = BRepAdaptor_Curve(TopoDS.Edge_s(edge))
        made = BRepBuilderAPI_MakeEdge(
            curve.Curve().Curve().Transformed(curve.Trsf()),
            curve.FirstParameter(), curve.LastParameter())
        if not made.IsDone():
            return wire
        maker.Add(TopoDS.Edge_s(made.Edge().Oriented(edge.Orientation())))
    if not maker.IsDone() or maker.Wire().Closed() != wire.Closed():
        return wire
    return maker.Wire()


def flat_offset(shape: TopoDS_Shape, distance: float, join
                ) -> Optional[List[TopoDS_Shape]]:
    """The loops of a flat face grown (distance > 0) or shrunk, holes and
    all, or of one closed wire, whose direction says which way is out; None
    when it cannot be done.  Every flat offset of a loop that may be a
    circle goes through here: the small ones that get smaller are made by
    their radius, since the kernel does not survive them."""
    from OCP.BRepOffsetAPI import BRepOffsetAPI_MakeOffset

    def loops_of(what, by=None) -> Optional[List[TopoDS_Shape]]:
        from OCP.GeomAbs import GeomAbs_Arc
        # with sharp corners it gives up on some outlines, and that is not
        # the same as nothing being left of them: round corners tell
        for corners in (join, GeomAbs_Arc):
            maker = BRepOffsetAPI_MakeOffset(what, corners)
            maker.Perform(float(distance if by is None else by))
            if maker.IsDone():
                return [_bare_wire(w)
                        for w in explore(maker.Shape(), TopAbs_WIRE)]
        return None

    if shape.ShapeType() == TopAbs_WIRE:
        if _small_circle(shape):
            out = _whole_circle(shape).Orientation() != TopAbs_REVERSED
            return _circle_resized(shape, distance if out else -distance)
        return loops_of(TopoDS.Wire_s(shape))

    face = TopoDS.Face_s(shape)
    outer, *holes = _face_loops(face)

    def alone(wire, by: float) -> List[TopoDS_Shape]:
        if _small_circle(wire):
            return _circle_resized(wire, by)

        def size(one) -> float:
            return abs(face_area(BRepBuilderAPI_MakeFace(
                TopoDS.Wire_s(one), True).Face()))
        for way in (wire, wire.Reversed()):
            # the way a hole runs, it is the room about it that grows
            made = loops_of(BRepBuilderAPI_MakeFace(
                TopoDS.Wire_s(way), True).Face(), by) or []
            if made and (size(made[0]) > size(wire)) == (by > 0):
                return made
        return []

    if distance > 0:
        # the outline grows and the holes close: they never meet
        small = [w for w in holes if _small_circle(w)]
        rest = face
        if small:
            from OCP.BRepTools import BRepTools_ReShape
            without = BRepTools_ReShape()
            for wire in small:
                without.Remove(wire)
            rest = TopoDS.Face_s(without.Apply(face))
        loops = loops_of(rest)
        if loops is not None:
            for wire in small:
                loops += _circle_resized(wire, -distance)
            return loops
        # a hole with corners is refused beside its outline, and is made
        # well enough on its own
        loops = alone(outer, distance)
        for wire in holes if loops else ():
            loops += alone(wire, -distance)
        return loops or None
    if not holes and not _small_circle(outer):
        return loops_of(face)
    # the outline closes and the holes in it grow, maybe out through it:
    # each on its own, for together the kernel loses or misplaces some
    left = alone(outer, distance)
    if not left or not holes:
        return left
    rest = BRepBuilderAPI_MakeFace(TopoDS.Wire_s(left[0]), True).Face()
    for wire in holes:
        grown = alone(wire, -distance)
        if not grown:
            # None would say that nothing is left of it
            raise KernelError("a hole in the region cannot be made that "
                              "much larger")
        maker = BRepAlgoAPI_Cut(rest, BRepBuilderAPI_MakeFace(
            TopoDS.Wire_s(grown[0]), True).Face())
        maker.Build()
        pieces = [f for f in explore(maker.Shape(), TopAbs_FACE)
                  if abs(face_area(f)) > 1e-9] if maker.IsDone() else []
        if not pieces:
            return []
        if len(pieces) > 1:
            raise KernelError("the region comes apart when it is made that "
                              "much smaller")
        rest = pieces[0]
    return _face_loops(rest)


def _legacy_flat_offset(shape: TopoDS_Shape, distance: float, join
                ) -> Optional[List[TopoDS_Shape]]:
    """The loops of a flat face grown (distance > 0) or shrunk, holes and
    all, or of one closed wire, whose direction says which way is out; None
    when it cannot be done.  Every flat offset of a loop that may be a
    circle goes through here: the small ones that get smaller are made by
    their radius, since the kernel does not survive them."""
    from OCP.BRepOffsetAPI import BRepOffsetAPI_MakeOffset

    def loops_of(what) -> Optional[List[TopoDS_Shape]]:
        maker = BRepOffsetAPI_MakeOffset(what, join)
        maker.Perform(float(distance))
        return list(explore(maker.Shape(), TopAbs_WIRE)) \
            if maker.IsDone() else None

    if shape.ShapeType() == TopAbs_WIRE:
        if _small_circle(shape):
            out = _whole_circle(shape).Orientation() != TopAbs_REVERSED
            return _circle_resized(shape, distance if out else -distance)
        return loops_of(TopoDS.Wire_s(shape))

    face = TopoDS.Face_s(shape)
    outer, *holes = _face_loops(face)
    if distance > 0:
        # the outline grows and the holes close: they never meet
        small = [w for w in holes if _small_circle(w)]
        if not small:
            return loops_of(face)
        from OCP.BRepTools import BRepTools_ReShape
        without = BRepTools_ReShape()
        for wire in small:
            without.Remove(wire)
        loops = loops_of(TopoDS.Face_s(without.Apply(face)))
        if loops is not None:
            for wire in small:
                loops += _circle_resized(wire, -distance)
        return loops
    if not _small_circle(outer):
        return loops_of(face)
    # the outline closes and the holes in it grow, maybe out through it
    left = _circle_resized(outer, distance)
    if not left or not holes:
        return left
    rest = BRepBuilderAPI_MakeFace(TopoDS.Wire_s(left[0]), True).Face()
    for wire in holes:
        grown = _legacy_flat_offset(BRepBuilderAPI_MakeFace(
            TopoDS.Wire_s(wire), True).Face(), -distance, join)
        if not grown:
            return None
        maker = BRepAlgoAPI_Cut(rest, BRepBuilderAPI_MakeFace(
            TopoDS.Wire_s(grown[0]), True).Face())
        maker.Build()
        pieces = explore(maker.Shape(), TopAbs_FACE) if maker.IsDone() else []
        if not pieces:
            return []
        rest = max(pieces, key=lambda f: abs(face_area(f)))
    return _face_loops(rest)


def _offset_face(face: TopoDS_Shape, distance: float, *, legacy=False) -> TopoDS_Shape:
    """A flat face grown (distance > 0) or shrunk, holes and all; None
    when it shrinks away to nothing."""
    from OCP.GeomAbs import GeomAbs_Intersection
    if abs(distance) < 1e-9:
        return face
    offset = _legacy_flat_offset if legacy else flat_offset
    wires = offset(face, distance, GeomAbs_Intersection)
    if not wires:
        return None
    surface = BRep_Tool.Surface_s(TopoDS.Face_s(face))

    def area(w):
        made = BRepBuilderAPI_MakeFace(surface, TopoDS.Wire_s(w), True)
        return abs(face_area(made.Face())) if made.IsDone() else 0.0
    wires.sort(key=area, reverse=True)
    made = BRepBuilderAPI_MakeFace(surface, TopoDS.Wire_s(wires[0]), True)
    for hole in wires[1:]:
        made.Add(TopoDS.Wire_s(hole))
    if not made.IsDone():
        return None
    return _fixed_face(made.Face())


def _square_inset(face, wire, t):
    """Erode a right-angled outline by square strips. Unlike the offset
    builder this also works where two opposing sides disappear together."""
    from OCP.BRepAdaptor import BRepAdaptor_Curve
    from OCP.GeomAbs import GeomAbs_Line
    normal = gp_Vec(*_face_plane(face)[1])
    strips = []
    first = None
    for edge in _ordered_edges(wire):
        c = BRepAdaptor_Curve(edge)
        if c.GetType() != GeomAbs_Line:
            return None
        a, b = c.Value(c.FirstParameter()), c.Value(c.LastParameter())
        along = gp_Vec(a, b).Normalized()
        if first is None:
            first = along
        dot = abs(first.Dot(along))
        if min(dot, 1 - dot) > 1e-10:
            return None
        across = normal.Crossed(along).Multiplied(t)
        start = a.Translated(along.Multiplied(-t))
        end = b.Translated(along.Multiplied(t))
        polygon = BRepBuilderAPI_MakePolygon()
        for p in (start, end):
            polygon.Add(p.Translated(across))
        for p in (end, start):
            polygon.Add(p.Translated(across.Reversed()))
        polygon.Close()
        strips.append(BRepBuilderAPI_MakeFace(polygon.Wire(), True).Face())
    for strip in strips:
        cut = BRepAlgoAPI_Cut(face, strip)
        if not cut.IsDone() or not is_valid(cut.Shape()):
            raise KernelError("cannot verify the pockets inside this wall")
        face = cut.Shape()
        if not faces(face):
            return []
    return faces(face)


def _profile_offset(face, distance):
    """Offset each boundary separately. Keep every island of the inset."""
    from OCP.GeomAbs import GeomAbs_Intersection
    if abs(distance) < 1e-9:
        return face

    def offset(wire, amount):
        filled = BRepBuilderAPI_MakeFace(TopoDS.Wire_s(wire), True).Face()
        if _whole_circle(wire):
            wires = _circle_resized(wire, amount)
        else:
            if amount < 0 and len(edges(wire)) > 4:
                inset = _square_inset(filled, wire, -amount)
                if inset is not None:
                    return inset
            wires = flat_offset(filled, amount, GeomAbs_Intersection)
        if not wires:
            # Empty and failed offsets are indistinguishable for general
            # polygons. A circle, however, has a known limiting radius.
            if _whole_circle(wire) and not _circle_resized(wire, amount):
                return []
            raise KernelError("cannot tell how much of the profile remains "
                              "at this thickness. Try a smaller value")
        pieces = [BRepBuilderAPI_MakeFace(TopoDS.Wire_s(w), True).Face()
                  for w in wires]
        if (not all(is_valid(p) for p in pieces)
                or (sum(abs(face_area(p)) for p in pieces)
                    > abs(face_area(filled))) != (amount > 0)):
            raise KernelError("cannot verify the offset of this profile")
        return pieces

    outline, *holes = _face_loops(face)
    pieces = offset(outline, distance)
    if not pieces:
        return None
    rest = pieces[0] if len(pieces) == 1 else compound(pieces)
    for hole in holes:
        for tool in offset(hole, -distance):
            cut = BRepAlgoAPI_Cut(rest, tool)
            if not cut.IsDone() or not is_valid(cut.Shape()):
                raise KernelError("cannot build the wall around this hole")
            rest = cut.Shape()
            if not faces(rest):
                return None
    return rest


def _profile_area(shape):
    return sum(abs(face_area(f)) for f in faces(shape))


def same_profile(a, b):
    """Area alone misses pockets exchanged between equally sized lobes."""
    if a is None or b is None:
        return a is b
    area = _profile_area(a)
    eps = max(1e-7, 1e-9 * area)
    if abs(area - _profile_area(b)) > eps:
        return False
    common = BRepAlgoAPI_Common(a, b)
    return common.IsDone() and abs(_profile_area(common.Shape()) - area) <= eps


def thin_region(face: TopoDS_Shape, thickness: float,
                side: str = "one", *, legacy=False) -> TopoDS_Shape:
    """A closed region given a wall along its edges instead of filled in:
    the wall inside the outline ("one"), outside it ("other"), or half each
    side ("middle").  Holes in the region get walls round them too."""
    if thickness <= 0:
        raise KernelError("the wall thickness must be more than 0")
    grow = {"one": (0.0, -thickness), "other": (thickness, 0.0),
            "middle": (thickness / 2.0, -thickness / 2.0)}[side]
    def offset(face, by):
        return _offset_face(face, by, legacy=True) if legacy else _profile_offset(face, by)

    outer = offset(face, grow[0])
    if outer is None:
        raise KernelError("the region cannot be thickened that much")
    inner = offset(face, grow[1])
    if inner is None:
        return outer        # thicker than the region: it is all wall
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut
    cut = BRepAlgoAPI_Cut(outer, inner)
    if not cut.IsDone():
        raise KernelError("the region cannot be thickened that much")
    faces = list(explore(cut.Shape(), TopAbs_FACE))
    if not faces:
        raise KernelError("the wall is thicker than the region")
    if legacy:
        return faces[0] if len(faces) == 1 else compound(faces)
    whole = _profile_area(outer)
    if (not is_valid(cut.Shape()) or abs(whole - _profile_area(inner)
            - _profile_area(cut.Shape())) > max(1e-7, 1e-8 * whole)):
        raise KernelError("the wall does not come out right all the way "
                          "round")
    return faces[0] if len(faces) == 1 else compound(faces)


def open_chain_wire(sketch: Sketch) -> Any:
    """The longest open chain of a sketch as a wire, Match Shape's profile;
    None when every curve in it closes on itself."""
    _closed, open_chains = _chains(sketch)
    for chain in sorted(open_chains, key=len, reverse=True):
        mk = BRepBuilderAPI_MakeWire()
        ok = True
        for eid in chain:
            edge = _sketch_edge(sketch, eid)
            if edge is None:
                ok = False
                break
            mk.Add(edge)
        if ok and mk.IsDone():
            return mk.Wire()
    return None


def sketch_wires(sketch: Sketch) -> List[Any]:
    """Closed wires built from a sketch's non-construction geometry."""
    out = []
    for loop in _loops(sketch):
        mk = BRepBuilderAPI_MakeWire()
        ok = True
        for eid in loop:
            e = _sketch_edge(sketch, eid)
            if e is None:
                ok = False
                break
            mk.Add(e)
        if ok and mk.IsDone():
            out.append(mk.Wire())
    return out


def _loop_polyline(sketch: Sketch, loop: Sequence[int]) -> List[Tuple[float, float]]:
    pieces = [p for p in (list(sketch.entity_polyline(eid, 24))
                          for eid in loop) if p]
    pts: List[Tuple[float, float]] = []
    for n, piece in enumerate(pieces):
        # a line drawn the other way round the loop is walked backwards
        if n:
            turn = (math.dist(pts[-1], piece[-1])
                    < math.dist(pts[-1], piece[0]))
        else:
            ends = ([pieces[1][0], pieces[1][-1]] if len(pieces) > 1
                    else [])
            turn = bool(ends) and (
                min(math.dist(piece[0], e) for e in ends)
                < min(math.dist(piece[-1], e) for e in ends))
        pts.extend(reversed(piece) if turn else piece)
    return pts


def _iterate_shapes(collection) -> List[TopoDS_Shape]:
    """OCCT shape lists are not uniformly iterable from Python."""
    try:
        return [s for s in collection]
    except TypeError:
        pass
    out: List[TopoDS_Shape] = []
    try:
        from OCP.TopTools import TopTools_ListIteratorOfListOfShape

        it = TopTools_ListIteratorOfListOfShape(collection)
        while it.More():
            out.append(it.Value())
            it.Next()
    except Exception:
        pass
    return out


def _split_at_intersections(edge_list: Sequence[TopoDS_Edge]
                            ) -> List[TopoDS_Edge]:
    """Cut every edge where another crosses it.

    Without this, three overlapping circles are three closed curves; with
    it they become the twelve arcs that bound the seven regions a Venn
    diagram actually has.
    """
    if len(edge_list) < 2:
        return list(edge_list)

    from OCP.BOPAlgo import BOPAlgo_Builder

    try:
        builder = BOPAlgo_Builder()
        for edge in edge_list:
            builder.AddArgument(edge)
        # on every core once there is enough to share out
        builder.SetRunParallel(len(edge_list) > PARALLEL_FROM)
        builder.SetFuzzyValue(1e-7)
        builder.Perform()
        if builder.HasErrors():
            return list(edge_list)
        result = builder.Shape()
        if not is_valid(result):
            return list(edge_list)
        split = edges(result)
        return split or list(edge_list)
    except Exception:
        return list(edge_list)


def _bounding_only(edge_list: Sequence[TopoDS_Edge]) -> List[TopoDS_Edge]:
    """The pieces of curve that bound something, loose ends pruned away.

    A line with an end hanging free inside a region does not divide it,
    and handed to the splitter anyway it is sewn into the region's face as
    an edge of its own: the extrusion then carries it into the solid as a
    line across the top, fillets trip over it, and the regions round it can
    come out wrong.  So any piece with an end nothing else meets is dropped,
    and again, until every piece left is part of some loop.  The edges have
    been cut where they cross already, so a line crossing a circle right
    through still divides it, as it should.
    """
    from OCP.BRep import BRep_Tool
    from OCP.TopExp import TopExp

    def key(vertex) -> Tuple[float, float, float]:
        p = BRep_Tool.Pnt_s(vertex)
        return (round(p.X(), 6), round(p.Y(), 6), round(p.Z(), 6))

    pieces = list(edge_list)
    ends = []
    for edge in pieces:
        try:
            ends.append((key(TopExp.FirstVertex_s(edge)),
                         key(TopExp.LastVertex_s(edge))))
        except Exception:
            ends.append(None)
    while True:
        degree: Dict[Tuple[float, float, float], int] = {}
        for pair in ends:
            if pair is None:
                continue
            for point in pair:
                degree[point] = degree.get(point, 0) + 1
        keep = [i for i, pair in enumerate(ends)
                if pair is None or pair[0] == pair[1]
                or (degree[pair[0]] > 1 and degree[pair[1]] > 1)]
        if len(keep) == len(pieces):
            return pieces
        pieces = [pieces[i] for i in keep]
        ends = [ends[i] for i in keep]


def _host_face(sketch: Sketch, margin: float = 1.6):
    """A rectangle on the sketch plane comfortably bigger than the sketch."""
    umin, vmin, umax, vmax = sketch.bounds()
    du = max(umax - umin, 1.0) * margin
    dv = max(vmax - vmin, 1.0) * margin
    cu, cv = (umin + umax) / 2.0, (vmin + vmax) / 2.0

    poly = BRepBuilderAPI_MakePolygon()
    for u, v in ((cu - du, cv - dv), (cu + du, cv - dv),
                 (cu + du, cv + dv), (cu - du, cv + dv)):
        poly.Add(pnt(sketch.plane.to_3d(u, v)))
    poly.Close()
    if not poly.IsDone():
        raise KernelError("could not build the sketch's working plane")
    return BRepBuilderAPI_MakeFace(poly.Wire()).Face(), (cu, cv, du, dv)


def sketch_regions_faces(sketch: Sketch) -> List[TopoDS_Face]:
    """Every smallest closed region the sketch's curves bound.

    This is a real planar decomposition rather than a walk over closed
    loops: a sheet covering the sketch is split by every curve, and the
    pieces that do not reach the sheet's border are the enclosed regions.
    Three overlapping circles come back as seven separately selectable
    areas, which is what you would expect to be able to extrude.
    """
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Splitter

    curves: List[TopoDS_Edge] = []
    for eid, entity in sketch.entities.items():
        if entity.construction:
            continue
        edge = _sketch_edge(sketch, eid)
        if edge is not None:
            curves.append(edge)
    if not curves:
        return []
    # only what encloses something divides the sheet
    split = _split_at_intersections(curves)
    curves = _bounding_only(split)
    if not curves:
        return []
    pruned = len(curves) < len(split)

    try:
        host, (cu, cv, du, dv) = _host_face(sketch)

        arguments = TopTools_ListOfShape()
        arguments.Append(host)
        tools = TopTools_ListOfShape()
        for edge in curves:
            tools.Append(edge)

        splitter = BRepAlgoAPI_Splitter()
        splitter.SetArguments(arguments)
        splitter.SetTools(tools)
        splitter.SetFuzzyValue(1e-7)
        splitter.SetRunParallel(len(curves) > PARALLEL_FROM)
        splitter.Build()
        if not splitter.IsDone():
            return []
        pieces = faces(splitter.Shape())
    except Exception:
        return []

    out: List[TopoDS_Face] = []
    for face in pieces:
        if face_area(face) < 1e-9:
            continue
        if _touches_border(face, sketch, cu, cv, du, dv):
            continue                  # leftover sheet outside the sketch
        out.append(_whole_edges(face) if pruned else face)

    # deterministic order, so a region keeps its place between rebuilds
    out.sort(key=lambda f: (round(-face_area(f), 6),
                            round(shape_centre(f)[0], 6),
                            round(shape_centre(f)[1], 6),
                            round(shape_centre(f)[2], 6)))
    return out


def _whole_edges(face: TopoDS_Face) -> TopoDS_Face:
    """A region with its outline in as few edges as its curves allow.

    Where a loose line was pruned away, the point it crossed the outline
    at is left behind, cutting a circle into two arcs or a side into two
    lines.  Extruded, that point is an edge down the side of the solid.
    Joining the pieces of one curve back up gets rid of it.
    """
    try:
        joined = unify(face)
    except Exception:
        return face
    if joined is face or joined.IsNull():
        return face
    if joined.ShapeType() == TopAbs_FACE:
        return TopoDS.Face_s(joined)
    found = faces(joined)
    return found[0] if len(found) == 1 else face


def _touches_border(face: TopoDS_Face, sketch: Sketch, cu: float, cv: float,
                    du: float, dv: float) -> bool:
    for vertex in vertices(face):
        u, v = sketch.plane.to_2d(shape_centre(vertex))
        if abs(abs(u - cu) - du) < 1e-6 or abs(abs(v - cv) - dv) < 1e-6:
            return True
    return False


# ---------------------------------------------------------------- text

_TEXT_CACHE: Dict[Tuple, TopoDS_Shape] = {}
_FONT_PATH_CACHE: Dict[Tuple[str, bool, bool], Optional[Tuple[str, int]]] = {}
_OCCT_FONTS: Optional[List[Tuple[str, object]]] = None


def _resolve_font_path(font: str, bold: bool,
                       italic: bool) -> Optional[Tuple[str, int]]:
    """Find a concrete font file and face index for ``font``.

    OpenCASCADE's ``FindAndInit`` matches ``Font_FontMgr`` names strictly and
    silently falls back to ``FreeSans`` when a family is registered under a
    style-suffixed name (such as ``Z003 Medium``, ``URW Bookman Light``, or
    ``Usuzi Bold Bold``) or lacks the exact requested aspect.  Resolving the
    file path lets ``StdPrs_BRepFont.Init`` load the font the user picked.
    """
    import os
    import re
    import shutil
    import subprocess
    import sys
    from OCP.Font import Font_FontAspect, Font_FontMgr

    cleaned = re.sub(r"\s*\[[^\]]*\]$", "", (font or "").strip())
    if not cleaned:
        return None
    key = (cleaned.lower(), bool(bold), bool(italic))
    if key in _FONT_PATH_CACHE:
        return _FONT_PATH_CACHE[key]

    global _OCCT_FONTS
    if _OCCT_FONTS is None:
        mgr = Font_FontMgr.GetInstance_s()
        _OCCT_FONTS = [(f.FontName().ToCString(), f)
                       for f in mgr.GetAvailableFonts()]

    # Order aspects from the requested one down to any available cut on the
    # same family, so an italic-only font like Z003 still uses Z003.
    all_aspects = (
        Font_FontAspect.Font_FontAspect_Regular,
        Font_FontAspect.Font_FontAspect_Bold,
        Font_FontAspect.Font_FontAspect_Italic,
        Font_FontAspect.Font_FontAspect_BoldItalic,
    )
    preferred = (
        Font_FontAspect.Font_FontAspect_BoldItalic if bold and italic
        else Font_FontAspect.Font_FontAspect_Bold if bold
        else Font_FontAspect.Font_FontAspect_Italic if italic
        else Font_FontAspect.Font_FontAspect_Regular
    )
    order = [preferred] + [a for a in all_aspects if a != preferred]

    def _pick_from(sys_font) -> Optional[Tuple[str, int]]:
        for asp in order:
            if sys_font.HasFontAspect(asp):
                path = sys_font.FontPath(asp).ToCString()
                if path and os.path.isfile(path):
                    face = int(sys_font.FontFaceId(asp))
                    return (path, max(0, face))
        return None

    target = cleaned.lower()
    # 1. Exact family match in Font_FontMgr
    for name, sys_font in _OCCT_FONTS:
        if name.lower() == target:
            found = _pick_from(sys_font)
            if found:
                _FONT_PATH_CACHE[key] = found
                return found

    # 2. Style-suffixed family match (e.g. "Z003" -> "Z003 Medium",
    #    "Usuzi Bold" -> "Usuzi Bold Bold")
    prefix = target + " "
    candidates = [(name, sys_font) for name, sys_font in _OCCT_FONTS
                  if name.lower().startswith(prefix)]
    if candidates:
        candidates.sort(key=lambda pair: (
            0 if pair[1].HasFontAspect(preferred) else 1,
            len(pair[0]),
        ))
        for _name, sys_font in candidates:
            found = _pick_from(sys_font)
            if found:
                _FONT_PATH_CACHE[key] = found
                return found

    # 3. On Linux, ask fontconfig for user-installed or alias-matched fonts
    #    that Font_FontMgr did not index, accepting only a real family match.
    if sys.platform.startswith("linux") and shutil.which("fc-match"):
        pattern = cleaned
        if bold:
            pattern += ":weight=bold"
        if italic:
            pattern += ":slant=italic"
        try:
            out = subprocess.check_output(
                ["fc-match", "-f", "%{family}\n%{file}\n%{index}\n", pattern],
                text=True, timeout=2.0, stderr=subprocess.DEVNULL,
            ).splitlines()
            if len(out) >= 3:
                matched_fams = {p.strip().lower() for p in out[0].split(",")}
                path = out[1].strip()
                face = int(out[2].strip() or 0)
                if target in matched_fams and os.path.isfile(path):
                    found = (path, max(0, face))
                    _FONT_PATH_CACHE[key] = found
                    return found
        except Exception:
            pass

    _FONT_PATH_CACHE[key] = None
    return None


def _text_raw(text: str, font: str, size: float, bold: bool, italic: bool,
              top: bool = False) -> Optional[TopoDS_Shape]:
    """OpenCASCADE's letters for ``text``, the bottom of the block (or its
    top) on the X axis."""
    from OCP.Font import Font_FontAspect
    from OCP.Graphic3d import (Graphic3d_HorizontalTextAlignment,
                               Graphic3d_VerticalTextAlignment)
    from OCP.NCollection import NCollection_Utf8String
    from OCP.StdPrs import StdPrs_BRepFont, StdPrs_BRepTextBuilder
    from OCP.TCollection import TCollection_AsciiString

    aspect = (Font_FontAspect.Font_FontAspect_BoldItalic if bold and italic
              else Font_FontAspect.Font_FontAspect_Bold if bold
              else Font_FontAspect.Font_FontAspect_Italic if italic
              else Font_FontAspect.Font_FontAspect_Regular)
    brep_font = StdPrs_BRepFont()
    resolved = _resolve_font_path(font or "Arial", bold, italic)
    ready = False
    if resolved is not None:
        ready = brep_font.Init(NCollection_Utf8String(resolved[0]),
                               float(size), resolved[1])
    if not ready and not brep_font.FindAndInit(
            TCollection_AsciiString(font or "Arial"), aspect, float(size)):
        return None
    try:
        shape = StdPrs_BRepTextBuilder().Perform(
            brep_font, NCollection_Utf8String(text), gp_Ax3(),
            Graphic3d_HorizontalTextAlignment.Graphic3d_HTA_LEFT,
            Graphic3d_VerticalTextAlignment.Graphic3d_VTA_TOP if top
            else Graphic3d_VerticalTextAlignment.Graphic3d_VTA_BOTTOM)
    except Exception:
        return None
    if shape is None or shape.IsNull() or not faces(shape):
        return None
    return shape


# Where a part's text finds its properties: a function giving the values
# <Model.Mass> and the like stand for, set by the part being rebuilt, so
# an engraved weight follows the plate it is on.
_TEXT_VALUES: Optional[Callable[[], Dict[str, str]]] = None


def set_text_values(source: Optional[Callable[[], Dict[str, str]]]) -> None:
    global _TEXT_VALUES
    _TEXT_VALUES = source


def filled_text(text: str) -> str:
    """Sketch text with the properties in it filled in, as the part is."""
    if "<" not in text or _TEXT_VALUES is None:
        return text
    try:
        from .drawing import fill_properties
        return fill_properties(text, _TEXT_VALUES())
    except Exception:
        return text


def _faces_overlap(some: Sequence[TopoDS_Shape]) -> bool:
    """Whether any two of these flat faces share more than an edge."""
    boxes = []
    for face in some:
        box = Bnd_Box()
        BRepBndLib.Add_s(face, box)
        low, high = box.CornerMin(), box.CornerMax()
        boxes.append((low.X(), low.Y(), high.X(), high.Y()))
    for i, a in enumerate(boxes):
        for j in range(i):
            b = boxes[j]
            if min(a[2], b[2]) - max(a[0], b[0]) < 1e-6 \
                    or min(a[3], b[3]) - max(a[1], b[1]) < 1e-6:
                continue
            shared = BRepAlgoAPI_Common(some[i], some[j]).Shape()
            if shared is not None and sum(
                    face_area(f) for f in faces(shared)) \
                    > 1e-6 * face_area(some[i]):
                return True
    return False


def _outline_points(wire) -> Any:
    """An outline as short straight pieces, from and to, each the way the
    outline goes; in no order, which going round does not need."""
    import numpy as np
    from OCP.BRepAdaptor import BRepAdaptor_Curve
    from OCP.GeomAbs import GeomAbs_Line
    out: List[Tuple[float, float, float, float]] = []
    for edge in explore(wire, TopAbs_EDGE):
        curve = BRepAdaptor_Curve(TopoDS.Edge_s(edge))
        a, b = curve.FirstParameter(), curve.LastParameter()
        if edge.Orientation() == TopAbs_REVERSED:
            a, b = b, a
        n = 1 if curve.GetType() == GeomAbs_Line else 24
        some = [curve.Value(a + (b - a) * k / n) for k in range(n + 1)]
        out += [(p.X(), p.Y(), q.X(), q.Y())
                for p, q in zip(some, some[1:])]
    return np.array(out)


def _times_round(outline, x: float, y: float) -> int:
    """How often an outline goes round a point."""
    import numpy as np
    d, e = outline[:, :2] - (x, y), outline[:, 2:] - (x, y)
    turn = np.arctan2(d[:, 0] * e[:, 1] - d[:, 1] * e[:, 0],
                      (d * e).sum(1)).sum()
    return int(round(float(turn) / (2 * math.pi)))


def _clean_letters(shape: TopoDS_Shape) -> TopoDS_Shape:
    """Letters made into proper faces.

    Some fonts draw a letter from pieces that overlap, or with an outline
    that crosses itself, and fill whatever the outlines go round.  The
    plane is cut along every outline here, the pieces gone round are kept
    and joined.  Letters that need none of it are left as they are.
    """
    some = faces(shape)
    if all(BRepCheck_Analyzer(f).IsValid() for f in some) \
            and not _faces_overlap(some):
        return shape
    from OCP.BOPTools import BOPTools_AlgoTools3D
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Splitter
    from OCP.BRepTools import BRepTools
    from OCP.IntTools import IntTools_Context
    from OCP.gp import gp_Pnt2d
    context = IntTools_Context()
    letters = []
    for face in some:
        outer = BRepTools.OuterWire_s(TopoDS.Face_s(face))
        letters.append((_outline_points(outer), [
            _outline_points(w) for w in explore(face, TopAbs_WIRE)
            if not w.IsSame(outer)]))
    box = Bnd_Box()
    BRepBndLib.Add_s(shape, box)
    low, high = box.CornerMin(), box.CornerMax()
    room = 1.0 + high.X() - low.X()
    sheet = BRepBuilderAPI_MakeFace(
        gp_Pln(gp_Pnt(0, 0, 0), gp_Dir(0, 0, 1)), low.X() - room,
        high.X() + room, low.Y() - room, high.Y() + room).Face()
    whole, tools = TopTools_ListOfShape(), TopTools_ListOfShape()
    whole.Append(sheet)
    for edge in explore(shape, TopAbs_EDGE):
        tools.Append(edge)
    cut = BRepAlgoAPI_Splitter()
    cut.SetArguments(whole)
    cut.SetTools(tools)
    cut.Build()
    if not cut.IsDone():
        return shape
    kept = []
    for cell in faces(cut.Shape()):
        inside, flat = gp_Pnt(), gp_Pnt2d()
        if BOPTools_AlgoTools3D.PointInFace_s(
                TopoDS.Face_s(cell), inside, flat, context) != 0:
            return shape
        x, y = inside.X(), inside.Y()
        if any(_times_round(outer, x, y)
                and not any(_times_round(h, x, y) for h in holes)
                for outer, holes in letters):
            kept.append(cell)
    if not kept:
        return shape
    join = ShapeUpgrade_UnifySameDomain(compound(kept), True, True, False)
    join.Build()
    made = join.Shape()
    if made is None or made.IsNull() or not faces(made) or not all(
            BRepCheck_Analyzer(f).IsValid() for f in faces(made)):
        return shape
    return made


def bad_letter(text: str, font: str, size: float, bold: bool,
               italic: bool) -> str:
    """The first letter of a text that has no proper outline, or ""."""
    for letter in dict.fromkeys(text):
        if not letter.strip():
            continue
        made = _text_outline(letter, font, size, bold, italic)
        if made is not None and not all(
                BRepCheck_Analyzer(f).IsValid() for f in faces(made)):
            return letter
    return ""


def _text_outline(text: str, font: str, size: float, bold: bool,
                  italic: bool) -> Optional[TopoDS_Shape]:
    """The letters of ``text`` as planar faces, holes and all, on the XY
    plane with the bottom of the first line at the origin; lines broken at
    newlines go down from it.  Made by OpenCASCADE from the font itself,
    and kept, since the same text comes up on every rebuild."""
    text = filled_text(text)
    key = (text, font, round(float(size), 9), bool(bold), bool(italic))
    if key in _TEXT_CACHE:
        return _TEXT_CACHE[key]
    if not text.strip() or size <= 0:
        return None
    lines = text.split("\n")
    first = lines[0] if lines[0].strip() else "x"
    shape = _text_raw(text, font, size, bold, italic, top=len(lines) > 1)
    if shape is not None and len(lines) > 1:
        # the block hangs from its top, as the first line alone does: the
        # first line put where it sits on its own carries the rest along
        on_own = _text_raw(first, font, size, bold, italic)
        hung = _text_raw(first, font, size, bold, italic, top=True)
        if on_own is not None and hung is not None:
            low, high = Bnd_Box(), Bnd_Box()
            BRepBndLib.Add_s(on_own, low)
            BRepBndLib.Add_s(hung, high)
            drop = low.CornerMax().Y() - high.CornerMax().Y()
            shape = BRepBuilderAPI_Transform(
                shape, _translation((0.0, drop, 0.0)), True).Shape()
    if shape is not None:
        shape = _clean_letters(shape)
    if len(_TEXT_CACHE) > 200:
        _TEXT_CACHE.clear()
    _TEXT_CACHE[key] = shape
    return shape


_CAPITALS: Dict[Tuple[str, bool, bool], float] = {}


def capital_ratio(font: str, bold: bool = False, italic: bool = False
                  ) -> float:
    """How tall a capital H is, for a font of size 1."""
    key = (font or "Arial", bool(bold), bool(italic))
    if key not in _CAPITALS:
        made = _text_raw("H", key[0], 100.0, key[1], key[2])
        tall = 0.0
        if made is not None and faces(made):
            box = Bnd_Box()
            BRepBndLib.AddOptimal_s(made, box, False, False)
            tall = (box.CornerMax().Y() - box.CornerMin().Y()) / 100.0
        _CAPITALS[key] = tall if tall > 0.05 else 0.7
    return _CAPITALS[key]


def font_size(record: Any) -> float:
    """The size of a sketch text's font, worked out where it was asked for
    by the height of its capitals."""
    if not getattr(record, "caps", False):
        return record.size
    return record.size / capital_ratio(record.font, record.bold,
                                       record.italic)


def text_faces(sketch: Sketch, tid: int) -> List[TopoDS_Face]:
    """The faces of one sketch text, in place on the sketch's plane."""
    record = sketch.texts.get(tid)
    if record is None or record.point not in sketch.points:
        return []
    outline = _text_outline(sketch.shown_text(tid) if hasattr(
        sketch, "shown_text") else record.text, record.font,
                            font_size(record),
                            record.bold, record.italic)
    if outline is None:
        return []
    anchor = sketch.points[record.point]
    plane = sketch.plane
    a = math.radians(record.angle)
    xd = [math.cos(a) * x + math.sin(a) * y
          for x, y in zip(plane.xdir, plane.ydir)]
    place = gp_Trsf()
    place.SetTransformation(
        gp_Ax3(pnt(plane.to_3d(anchor.x, anchor.y)), direction(plane.normal),
               direction(xd)),
        gp_Ax3())
    placed = BRepBuilderAPI_Transform(outline, place, True).Shape()
    return faces(placed)


def sketch_text_faces(sketch: Sketch) -> Dict[int, List[TopoDS_Face]]:
    """Every text of a sketch, as its faces, by text id."""
    out: Dict[int, List[TopoDS_Face]] = {}
    for tid in getattr(sketch, "texts", {}):
        found = text_faces(sketch, tid)
        if not all(BRepCheck_Analyzer(f).IsValid() for f in found):
            r = sketch.texts[tid]
            text = filled_text(sketch.shown_text(tid) if hasattr(
                sketch, "shown_text") else r.text)
            raise KernelError(
                "the letter %s of %s has an outline that crosses itself and "
                "cannot be made into a shape: use another font" % (
                    bad_letter(text, r.font, font_size(r), r.bold, r.italic)
                    or text, r.font or "Arial"))
        if found:
            out[tid] = found
    return out


def text_box(sketch: Sketch, tid: int
             ) -> Optional[List[Tuple[float, float]]]:
    """The four corners of a text's box, in sketch coordinates, anticlockwise
    from its bottom left: what is drawn round it and picked."""
    record = sketch.texts.get(tid)
    if record is None or record.point not in sketch.points:
        return None
    outline = _text_outline(sketch.shown_text(tid) if hasattr(
        sketch, "shown_text") else record.text, record.font,
                            font_size(record),
                            record.bold, record.italic)
    if outline is None:
        x0, y0, x1, y1 = 0.0, 0.0, record.size * 2.0, record.size * 0.7
    else:
        box = Bnd_Box()
        BRepBndLib.Add_s(outline, box)
        x0, y0 = min(0.0, box.CornerMin().X()), box.CornerMin().Y()
        x1, y1 = box.CornerMax().X(), box.CornerMax().Y()
    anchor = sketch.points[record.point]
    a = math.radians(record.angle)
    c, s = math.cos(a), math.sin(a)
    return [(anchor.x + x * c - y * s, anchor.y + x * s + y * c)
            for x, y in ((x0, y0), (x1, y0), (x1, y1), (x0, y1))]


def sketch_faces(sketch: Sketch) -> List[TopoDS_Face]:
    """Planar faces from a sketch, with nested loops turned into holes.

    Nesting is resolved in 2D on the sketch itself (parity of containment),
    which is far more reliable than trying to infer it from the built wires.
    Text adds its letters.
    """
    lettering = [f for found in sketch_text_faces(sketch).values()
                 for f in found]
    return _loop_faces(sketch) + lettering


def _meetings(polys: Sequence[Sequence[Tuple[float, float]]]
              ) -> List[Tuple[int, int, bool]]:
    """Which closed outlines meet: (i, j, crossing). Crossing means that
    each has a part outside the other; otherwise they only touch."""
    import numpy as np
    eps = 1e-6
    rings = [np.asarray(p, float) if len(p) > 2 else None for p in polys]
    boxes = [None if r is None else (r.min(axis=0) - eps, r.max(axis=0) + eps)
             for r in rings]

    def sides(ring, other):
        """Of the ring's points and the middles between them: is one
        inside the other outline, one outside it, one on it."""
        pts = np.vstack([ring, (ring + np.roll(ring, -1, axis=0)) / 2.0])
        a, b = other, np.roll(other, -1, axis=0)
        run = b - a
        long2 = np.maximum((run * run).sum(axis=1), 1e-18)
        off = pts[:, None, :] - a[None]
        t = np.clip((off * run[None]).sum(axis=2) / long2[None], 0.0, 1.0)
        gap = np.linalg.norm(off - t[..., None] * run[None], axis=2)
        # a chord stands off the arc it is drawn for: that near is on it
        on = gap.min(axis=1) < eps
        x, y = pts[:, 0:1], pts[:, 1:2]
        up = (a[None, :, 1] > y) != (b[None, :, 1] > y)
        rise = np.where(np.abs(run[:, 1]) < 1e-18, 1e-18, run[:, 1])
        at = a[None, :, 0] + (y - a[None, :, 1]) * run[None, :, 0] / rise
        within = ((up & (at > x)).sum(axis=1) % 2) == 1
        return ((within & ~on).any(), (~within & ~on).any(), on.any())

    out: List[Tuple[int, int, bool]] = []
    for i, ring in enumerate(rings):
        for j in range(i + 1, len(rings)):
            if ring is None or rings[j] is None \
                    or (boxes[i][0] > boxes[j][1]).any() \
                    or (boxes[j][0] > boxes[i][1]).any():
                continue
            in1, out1, on1 = sides(ring, rings[j])
            in2, out2, on2 = sides(rings[j], ring)
            if (in1 and out1) or (in2 and out2) \
                    or _cross(ring, rings[j]):
                out.append((i, j, True))
            elif on1 or on2:
                out.append((i, j, False))
    return out


def _cross(p, q) -> bool:
    """Whether two closed outlines properly cross somewhere."""
    import numpy as np
    a, b = p[:, None], np.roll(p, -1, axis=0)[:, None]
    c, d = q[None], np.roll(q, -1, axis=0)[None]

    def side(o, u, v):
        w, z = u - o, v - o
        s = w[..., 0] * z[..., 1] - w[..., 1] * z[..., 0]
        return np.where(np.abs(s) < 1e-6 * (1.0 + np.linalg.norm(
            w, axis=-1)), 0.0, s)
    return bool(((side(a, b, c) * side(a, b, d) < 0)
                 & (side(c, d, a) * side(c, d, b) < 0)).any())


def overlapping_shapes(sketch: Sketch) -> int:
    """How many of a sketch's closed shapes cross another one."""
    met = _meetings([_loop_polyline(sketch, lp) for lp in _loops(sketch)])
    return len({k for i, j, crossing in met if crossing for k in (i, j)})


def _joined_faces(sketch: Sketch, wires, polys, met) -> List[TopoDS_Face]:
    """The faces of outlines that cross or touch: those that cross are one
    shape, their union, and what lies wholly inside a shape is a hole in
    it, as it is for outlines that keep clear of each other."""
    group = list(range(len(polys)))

    def root(i):
        while group[i] != i:
            i = group[i]
        return i
    for i, j, crossing in met:
        if crossing:
            group[root(i)] = root(j)
    clear = {frozenset((i, j)) for i, j, _c in met}

    def inside(i, j) -> bool:
        if len(polys[j]) < 3 or not polys[i]:
            return False
        if frozenset((i, j)) not in clear:
            return point_in_polygon(polys[i][len(polys[i]) // 3], polys[j])
        # they touch: a point of the outline may lie on the other one, so
        # most of the points decide
        pts = list(polys[i]) + [((a[0] + b[0]) / 2.0, (a[1] + b[1]) / 2.0)
                                for a, b in zip(polys[i], polys[i][1:])]
        return (sum(point_in_polygon(p, polys[j]) for p in pts) * 2 > len(pts)
                and abs(_ring_area(polys[i])) < abs(_ring_area(polys[j])))

    pln = plane_gp(sketch.plane)
    levels: Dict[int, List[TopoDS_Shape]] = {}
    for i, wire in enumerate(wires):
        if wire is None:
            continue
        mk = BRepBuilderAPI_MakeFace(pln, wire)
        if not mk.IsDone():
            continue
        fixer = ShapeFix_Face(mk.Face())
        fixer.FixOrientation()
        round_it = {root(j) for j in range(len(polys))
                    if root(j) != root(i) and inside(i, j)}
        levels.setdefault(len(round_it), []).append(fixer.Face())
    made: Optional[TopoDS_Shape] = None
    for level in sorted(levels):
        layer = fuse_all(levels[level])
        if layer is None:
            continue
        if made is None:
            made = layer
        elif level % 2:
            cut = BRepAlgoAPI_Cut(made, layer)
            made = cut.Shape() if cut.IsDone() else made
        else:
            made = fuse_all([made, layer])
    return faces(unify(made)) if made is not None else []


def _ring_area(p) -> float:
    return sum(a[0] * b[1] - b[0] * a[1]
               for a, b in zip(p, list(p[1:]) + [p[0]])) / 2.0


def _loop_faces(sketch: Sketch) -> List[TopoDS_Face]:
    loops = _loops(sketch)
    if not loops:
        return []

    polys = [_loop_polyline(sketch, lp) for lp in loops]
    wires = []
    for lp in loops:
        mk = BRepBuilderAPI_MakeWire()
        ok = True
        for eid in lp:
            e = _sketch_edge(sketch, eid)
            if e is None:
                ok = False
                break
            mk.Add(e)
        wires.append(mk.Wire() if ok and mk.IsDone() else None)

    met = _meetings(polys)
    if met:
        return _joined_faces(sketch, wires, polys, met)

    # depth[i] = how many other loops contain loop i
    depth = [0] * len(loops)
    for i, poly_i in enumerate(polys):
        if not poly_i:
            continue
        probe = poly_i[len(poly_i) // 3]
        for j, poly_j in enumerate(polys):
            if i == j or len(poly_j) < 3:
                continue
            if point_in_polygon(probe, poly_j):
                depth[i] += 1

    pln = plane_gp(sketch.plane)
    result: List[TopoDS_Face] = []

    for i, wire in enumerate(wires):
        if wire is None or depth[i] % 2 == 1:
            continue  # None = unbuildable, odd depth = a hole in someone else
        mk = BRepBuilderAPI_MakeFace(pln, wire)
        if not mk.IsDone():
            continue
        face = mk.Face()
        # add every loop that sits directly inside this one as a hole
        for j, inner in enumerate(wires):
            if inner is None or j == i or depth[j] != depth[i] + 1:
                continue
            if not polys[j] or not point_in_polygon(
                    polys[j][len(polys[j]) // 3], polys[i]):
                continue
            addition = BRepBuilderAPI_MakeFace(face)
            addition.Add(inner)
            if addition.IsDone():
                face = addition.Face()
        fixer = ShapeFix_Face(face)
        fixer.FixOrientation()
        result.append(fixer.Face())

    return result


def sketch_regions(sketch: Sketch) -> List[Dict[str, Any]]:
    """Every closed region of a sketch, with a fingerprint to identify it.

    Regions come from a planar decomposition, so overlapping curves give the
    smallest enclosed areas - three overlapping circles yield seven regions,
    each selectable on its own.
    """
    faces = sketch_regions_faces(sketch)
    if not faces:
        faces = _loop_faces(sketch)       # fall back to whole closed loops
    # each text is one region, every letter of it, so one click takes the
    # whole word
    for tid, letters in sketch_text_faces(sketch).items():
        faces = list(faces) + [letters[0] if len(letters) == 1
                               else compound(letters)]

    out: List[Dict[str, Any]] = []
    for index, face in enumerate(faces):
        # the identity point is one guaranteed to lie *on* the region: a
        # crescent's centre of mass falls outside it, which would make two
        # regions indistinguishable
        inside = _inside_point(
            face if face.ShapeType() == TopAbs_FACE
            else TopoDS.Face_s(explore(face, TopAbs_FACE)[0]), sketch)
        out.append({
            "index": index,
            "face": face,
            "centre": inside,
            "centroid": sketch.plane.to_2d(shape_centre(face)),
            "area": face_area(face),
        })
    return out


def outline_regions(regions: Sequence[Dict[str, Any]], sketch: Sketch
                    ) -> List[Dict[str, Any]]:
    """The regions a sketch means when nothing more is said: each closed
    outline less the outlines inside it, and an outline inside one of those
    again, as SolidWorks takes a sketch.  [] where that is not clear, with
    regions side by side, parted by a line or by outlines that cross."""
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace
    from OCP.BRepClass import BRepClass_FaceClassifier
    from OCP.BRepTools import BRepTools
    from OCP.TopAbs import TopAbs_IN
    if not regions or len(regions) > 200:
        return []
    if len(regions) == 1:
        return list(regions)
    filled = []
    for region in regions:
        face = region["face"]
        if face.ShapeType() != TopAbs_FACE:
            filled.append((region, None, 0.0))          # a text
            continue
        whole = BRepBuilderAPI_MakeFace(
            BRepTools.OuterWire_s(TopoDS.Face_s(face)), True)
        if not whole.IsDone():
            return []
        filled.append((region, whole.Face(), face_area(whole.Face())))
    out = []
    for region, _face, size in filled:
        at = pnt(sketch.plane.to_3d(*region["centre"]))
        # a ring is round what is in it: only what is bigger can hold it
        depth = sum(
            1 for other, face, area in filled
            if other is not region and face is not None and area > size
            and BRepClass_FaceClassifier(face, at, 1e-7).State() == TopAbs_IN)
        if depth % 2 == 0:
            out.append(region)
    seen: set = set()
    for region in out:
        bounds = set(region_bounds(region["face"], sketch))
        if bounds & seen:
            return []
        seen |= bounds
    return out


def region_bounds(face: TopoDS_Shape, sketch: Sketch) -> Tuple[int, ...]:
    """Which of the sketch's curves a region's outline runs along, by id.

    A size changed moves a region but not what bounds it, so this is what
    finds a picked region again wherever it went.  Empty for text, whose
    outline is no curve of the sketch."""
    from OCP.BRepAdaptor import BRepAdaptor_Curve
    middles = []
    for edge in edges(face):
        try:
            curve = BRepAdaptor_Curve(TopoDS.Edge_s(edge))
            at = curve.Value((curve.FirstParameter()
                              + curve.LastParameter()) / 2.0)
        except Exception:                               # noqa: BLE001
            return ()
        middles.append(sketch.plane.to_2d((at.X(), at.Y(), at.Z())))
    left = set(range(len(middles)))
    out = []
    for eid, ent in sketch.entities.items():
        if ent.construction:
            continue
        on = set()
        if ent.kind == "line":
            a, b = (sketch.points[p] for p in ent.points[:2])
            dx, dy = b.x - a.x, b.y - a.y
            size = dx * dx + dy * dy
            if size < 1e-18:
                continue
            for i, (x, y) in enumerate(middles):
                t = ((x - a.x) * dx + (y - a.y) * dy) / size
                if -1e-9 <= t <= 1.0 + 1e-9 and math.hypot(
                        a.x + t * dx - x, a.y + t * dy - y) < 1e-5:
                    on.add(i)
        elif ent.kind == "circle":
            c = sketch.points[ent.points[0]]
            on = {i for i, (x, y) in enumerate(middles)
                  if abs(math.hypot(x - c.x, y - c.y) - ent.radius) < 1e-5}
        else:
            from OCP.BRepExtrema import BRepExtrema_DistShapeShape
            edge = _sketch_edge(sketch, eid)
            if edge is None:
                continue
            for i, (x, y) in enumerate(middles):
                dot = BRepBuilderAPI_MakeVertex(
                    pnt(sketch.plane.to_3d(x, y))).Vertex()
                probe = BRepExtrema_DistShapeShape(dot, edge)
                if probe.IsDone() and probe.Value() < 1e-5:
                    on.add(i)
        if on:
            out.append(eid)
            left -= on
    # an outline part of which nothing accounts for cannot be told by it
    return () if left else tuple(sorted(out))


# the inside points of regions too thin for a coarse grid, by outline
_THIN: Dict[Any, Tuple[float, float]] = {}


def _keep_thin(key, at) -> None:
    if len(_THIN) >= 4096:
        _THIN.clear()
    _THIN[key] = at


def _outline_key(face: TopoDS_Face, sketch: Sketch):
    """What an inside point is worked out from: the plane, and the ends and
    middle of every edge."""
    from OCP.BRepAdaptor import BRepAdaptor_Curve
    out = [tuple(sketch.plane.origin), tuple(sketch.plane.normal),
           tuple(sketch.plane.xdir)]
    for edge in explore(face, TopAbs_EDGE):
        curve = BRepAdaptor_Curve(TopoDS.Edge_s(edge))
        a, b = curve.FirstParameter(), curve.LastParameter()
        for t in (a, (2 * a + b) / 3, (a + b) / 2, b):
            p = curve.Value(t)
            out.append((p.X(), p.Y(), p.Z()))
    return tuple(out)


def _inside_point(face: TopoDS_Face, sketch: Sketch) -> Tuple[float, float]:
    """A point that really lies on the face, in sketch coordinates.

    A crescent's centre of mass falls outside it, so the centroid alone is
    not enough to tell two regions apart or to hit-test one.
    """
    from OCP.BRepTopAdaptor import BRepTopAdaptor_FClass2d
    from OCP.TopAbs import TopAbs_OUT
    from OCP.BRepTools import BRepTools
    from OCP.ElSLib import ElSLib
    from OCP.gp import gp_Pnt2d

    from OCP.BRepAdaptor import BRepAdaptor_Surface

    centre = sketch.plane.to_2d(shape_centre(face))
    try:
        classifier = BRepTopAdaptor_FClass2d(face, 1e-6)
        surface = BRepAdaptor_Surface(face)

        # the centre of mass is the natural choice whenever it is on the
        # face; only a concave region needs the search below
        try:
            projected = surface.Plane()
            location = gp_Pnt(*sketch.plane.to_3d(centre[0], centre[1]))
            u, v = ElSLib.Parameters_s(projected, location)
            if classifier.Perform(gp_Pnt2d(u, v)) != TopAbs_OUT:
                return centre
        except Exception:
            pass

        umin, umax, vmin, vmax = BRepTools.UVBounds_s(face)
        # coarse first, then finer: a tube's wall is a thin ring round a
        # hole the centre falls in, and a coarse grid can miss it entirely
        for steps in (12, 48, 192):
            if steps == 192:
                # half a second for the thin wall of a floor plan, asked
                # again by every feature on the sketch
                thin = _outline_key(face, sketch)
                if thin in _THIN:
                    return _THIN[thin]
            for i in range(1, steps):
                for j in range(1, steps):
                    u = umin + (umax - umin) * i / steps
                    v = vmin + (vmax - vmin) * j / steps
                    if classifier.Perform(gp_Pnt2d(u, v)) != TopAbs_OUT:
                        point = surface.Value(u, v)
                        at = sketch.plane.to_2d((point.X(), point.Y(),
                                                 point.Z()))
                        if steps == 192:
                            _keep_thin(thin, at)
                        return at
        _keep_thin(thin, centre)
    except Exception:
        pass
    return centre


def _angle_between(angle: float, start: float, end: float) -> bool:
    """Whether ``angle`` lies on the anticlockwise sweep from start to end."""
    full = 2.0 * math.pi
    return (angle - start) % full <= (end - start) % full


def project_to_plane(shape: TopoDS_Shape, plane: SketchPlane
                     ) -> List[Tuple[str, Any]]:
    """Flatten a model edge onto a sketch plane, as sketch-space geometry.

    Returns primitives the sketcher can turn into real entities: straight
    edges stay lines, circles stay circles when they are parallel to the
    plane, and anything else is approximated by a polyline.  A circle seen
    edge-on collapses to a line, which is the geometrically honest answer.
    """
    from OCP.BRepAdaptor import BRepAdaptor_Curve
    from OCP.GCPnts import GCPnts_QuasiUniformDeflection
    from OCP.GeomAbs import GeomAbs_CurveType

    results: List[Tuple[str, Any]] = []

    for edge in edges(shape):
        try:
            curve = BRepAdaptor_Curve(TopoDS.Edge_s(edge))
            kind = curve.GetType()
            first, last = curve.FirstParameter(), curve.LastParameter()
        except Exception:
            continue

        def flat(point):
            return plane.to_2d((point.X(), point.Y(), point.Z()))

        if kind == GeomAbs_CurveType.GeomAbs_Line:
            a, b = flat(curve.Value(first)), flat(curve.Value(last))
            if math.dist(a, b) > 1e-9:
                results.append(("line", (a, b)))
            continue

        if kind == GeomAbs_CurveType.GeomAbs_Circle:
            circ = curve.Circle()
            axis = circ.Axis().Direction()
            alignment = abs(axis.X() * plane.normal[0]
                            + axis.Y() * plane.normal[1]
                            + axis.Z() * plane.normal[2])
            if abs(alignment - 1.0) < 1e-6:
                centre = flat(circ.Location())
                if abs((last - first) - 2 * math.pi) < 1e-6:
                    results.append(("circle", (centre, circ.Radius())))
                else:
                    start, end = flat(curve.Value(first)), flat(curve.Value(last))
                    mid = flat(curve.Value(0.5 * (first + last)))
                    a0 = math.atan2(start[1] - centre[1], start[0] - centre[0])
                    a1 = math.atan2(end[1] - centre[1], end[0] - centre[0])
                    am = math.atan2(mid[1] - centre[1], mid[0] - centre[0])
                    # A sketch arc runs anticlockwise from its start to its
                    # end.  A circle facing the other way from the sketch
                    # runs clockwise in it, and taken as it came the sketch
                    # drew the rest of the circle instead: a rounded corner
                    # bulging the long way round.  Whichever way the arc
                    # really goes, its own middle has to be on it.
                    if not _angle_between(am, a0, a1):
                        a0, a1 = a1, a0
                    results.append(("arc", (centre, circ.Radius(), a0, a1)))
                continue

        # Anything else (a fillet's blend, a spline, a circle seen at a
        # slant) comes onto the sketch as one continuous curve: an arc
        # when its shadow is a circle, a line when it is straight, else
        # a single spline through points on it.  Never a run of short
        # lines: a fillet projected as twenty segments has nineteen
        # corners nobody drew, and nothing dimensions to it.
        smooth = _flat_curve(curve, first, last, flat)
        if smooth is not None:
            results.append(smooth)
            continue

        a, b = flat(curve.Value(first)), flat(curve.Value(last))
        if math.dist(a, b) > 1e-9:
            results.append(("line", (a, b)))

    return results


# how far a projected curve may stray from what it stands for, in mm
CAST_TOLERANCE = 1e-3


def _flat_curve(curve, first: float, last: float, flat):
    """A curve's shadow on the sketch as one primitive: ("line", ...),
    ("arc", ...), ("circle", ...) or ("spline", points); None if it has
    no length there."""
    n = 48
    samples = [flat(curve.Value(first + (last - first) * i / n))
               for i in range(n + 1)]
    a, b = samples[0], samples[-1]
    closed = math.dist(a, b) < 1e-7
    span = max(math.dist(p, q) for p in samples for q in samples[::8])
    if span < 1e-7:
        return None
    # straight
    if not closed:
        ux, uy = b[0] - a[0], b[1] - a[1]
        length = math.hypot(ux, uy)
        if length > 1e-9 and max(abs((p[0] - a[0]) * uy - (p[1] - a[1]) * ux)
                                 / length for p in samples) < CAST_TOLERANCE:
            return ("line", (a, b))
    # round
    circle = _fit_circle(samples)
    if circle is not None:
        (cx, cy), r = circle
        if r < 1e6 and max(abs(math.dist(p, (cx, cy)) - r)
                           for p in samples) < CAST_TOLERANCE:
            if closed:
                return ("circle", ((cx, cy), r))
            mid = samples[n // 2]
            a0 = math.atan2(a[1] - cy, a[0] - cx)
            a1 = math.atan2(b[1] - cy, b[0] - cx)
            am = math.atan2(mid[1] - cy, mid[0] - cx)
            if not _angle_between(am, a0, a1):
                a0, a1 = a1, a0
            return ("arc", ((cx, cy), r, a0, a1))
    # anything else: one spline, through as few points as keep it true
    count = 6
    while True:
        points = [flat(curve.Value(first + (last - first) * i / count))
                  for i in range(count + 1)]
        if closed:
            points[-1] = points[0]
        if count >= 96 or _spline_true(points, samples):
            return ("spline", points)
        count *= 2


def _fit_circle(points):
    """The circle nearest a set of points (Kasa's least squares), or None
    when they lie on a line."""
    n = len(points)
    mx = sum(p[0] for p in points) / n
    my = sum(p[1] for p in points) / n
    suu = suv = svv = suuu = svvv = suvv = svuu = 0.0
    for x, y in points:
        u, v = x - mx, y - my
        suu += u * u
        suv += u * v
        svv += v * v
        suuu += u * u * u
        svvv += v * v * v
        suvv += u * v * v
        svuu += v * u * u
    det = suu * svv - suv * suv
    if abs(det) < 1e-18:
        return None
    rhs1 = 0.5 * (suuu + suvv)
    rhs2 = 0.5 * (svvv + svuu)
    uc = (rhs1 * svv - rhs2 * suv) / det
    vc = (suu * rhs2 - suv * rhs1) / det
    r = math.sqrt(uc * uc + vc * vc + (suu + svv) / n)
    return (uc + mx, vc + my), r


def _spline_true(points, samples) -> bool:
    """Whether the spline the sketch would draw through ``points`` stays
    within tolerance of the curve's own samples."""
    try:
        from OCP.GeomAPI import GeomAPI_ProjectPointOnCurve
        arr = TColgp_Array1OfPnt(1, len(points))
        for i, (x, y) in enumerate(points, start=1):
            arr.SetValue(i, gp_Pnt(x, y, 0.0))
        spline = GeomAPI_PointsToBSpline(arr).Curve()
        for x, y in samples:
            probe = GeomAPI_ProjectPointOnCurve(gp_Pnt(x, y, 0.0), spline)
            if probe.NbPoints() == 0 or                     probe.LowerDistance() > CAST_TOLERANCE * 5:
                return False
        return True
    except Exception:
        return False


def sketch_profile(sketch: Sketch,
                   regions: Optional[Sequence[Dict[str, Any]]] = None
                   ) -> TopoDS_Shape:
    """The material a sketch contributes, optionally only chosen regions."""
    if regions is not None:
        fs = [r["face"] for r in regions]
    else:
        fs = sketch_faces(sketch)
    if not fs:
        raise KernelError("sketch '%s' has no closed profile" % sketch.name)
    if len(fs) == 1:
        return fs[0]
    return compound(fs)


# ==========================================================================
# modelling operations
# ==========================================================================


def extrude(profile: TopoDS_Shape, dir_vec: Sequence[float], distance: float,
            taper_deg: float = 0.0) -> TopoDS_Shape:
    return extrude_h(profile, dir_vec, distance, taper_deg)[0]


def extrude_h(profile: TopoDS_Shape, dir_vec: Sequence[float],
              distance: float, taper_deg: float = 0.0
              ) -> Tuple[TopoDS_Shape, History]:
    """An extrusion and its history: the caps are ``first_faces`` (the
    profile) and ``last_faces`` (where it ended), and ``generated(edge)``
    is the side face swept from an edge of the profile.  A tapered extrusion
    reports no history."""
    if abs(distance) < 1e-9:
        raise KernelError("extrude distance is zero")
    v = vec((dir_vec[0] * distance, dir_vec[1] * distance, dir_vec[2] * distance))

    if abs(taper_deg) > 1e-9:
        return (_tapered_extrude(profile, dir_vec, distance, taper_deg),
                History())

    mk = BRepPrimAPI_MakePrism(profile, v)
    if not mk.IsDone():
        raise KernelError("extrude failed")
    shape, healed = check_h(mk.Shape(), "Extrude")
    prism = History(image=lambda f: [f], generated=lambda e: _list(
        mk.Generated(e)), first=mk.FirstShape(), last=mk.LastShape())
    return shape, prism.then(healed)


def _tapered_extrude(profile: TopoDS_Shape, dir_vec: Sequence[float],
                     distance: float, taper_deg: float) -> TopoDS_Shape:
    """An extrusion whose sides lean by ``taper_deg``: a positive angle
    widens it the way it goes, and so closes its holes.

    Every side face is drafted about the profile's own plane, which keeps
    each at exactly the angle and corners sharp.  What cannot be drafted (a
    side swept from a spline or an ellipse, or a corner radius that runs
    out on the way) is lofted to the profile offset by as much instead.
    """
    if abs(taper_deg) >= 89.0:
        raise KernelError("a taper must be under 89 degrees")
    solids = []
    for face in faces(profile) or [profile]:
        made = _drafted_prism(face, dir_vec, distance, taper_deg)
        if made is None:
            made = _offset_loft(face, dir_vec, distance, taper_deg)
        if made is None:
            raise KernelError(
                "a taper of %g degrees over %g mm folds the profile's sides "
                "into each other; use a smaller angle or distance"
                % (taper_deg, abs(distance)))
        solids.append(made)
    result = solids[0]
    for s in solids[1:]:
        result = boolean(result, s, "join")
    return check(result, "Extrude")


def _leans_right(shape: TopoDS_Shape, face: TopoDS_Shape, run: float,
                 grow: float) -> bool:
    """Whether a tapered solid is sound and about the size it should be:
    between its two ends' areas, on the side the taper says."""
    if shape is None or shape.IsNull() \
            or len(explore(shape, TopAbs_SOLID)) != 1 \
            or not BRepCheck_Analyzer(shape).IsValid():
        return False
    size, straight = volume(shape), abs(face_area(face)) * run
    if size <= 0:
        return False
    # the profile's edges all moved over by half of ``grow`` on average
    around = sum(edge_length(TopoDS.Edge_s(e)) for e in edges(face))
    want = straight + around * grow / 2.0 * run
    # corners add or take a little more: up to pi or 4 times grow squared
    # each, and an offset of a small loop is far from linear, so be easy
    slack = straight * 0.02 + 8.0 * len(edges(face)) * grow * grow * run
    return abs(size - want) <= slack


def _drafted_prism(face, dir_vec, distance: float, taper_deg: float
                   ) -> Optional[TopoDS_Shape]:
    from OCP.BRepOffsetAPI import BRepOffsetAPI_DraftAngle
    run = abs(distance)
    way = [c * (1.0 if distance > 0 else -1.0) for c in dir_vec]
    try:
        mk = BRepPrimAPI_MakePrism(face, vec([c * run for c in way]))
        prism = mk.Shape()
        draft = BRepOffsetAPI_DraftAngle(prism)
        on = gp_Pln(pnt(shape_centre(face)), direction(way))
        for edge in edges(face):
            for side in _list(mk.Generated(edge)):
                draft.Add(TopoDS.Face_s(side), direction(way),
                          -math.radians(taper_deg), on)
                if not draft.AddDone():
                    return None
        draft.Build()
        if not draft.IsDone():
            return None
        made = draft.Shape()
    except Exception:                                   # noqa: BLE001
        return None
    grow = run * math.tan(math.radians(taper_deg))
    return made if _leans_right(made, face, run, grow) else None


def _offset_loft(face, dir_vec, distance: float, taper_deg: float
                 ) -> Optional[TopoDS_Shape]:
    from OCP.BRepOffsetAPI import BRepOffsetAPI_ThruSections
    run = abs(distance)
    grow = run * math.tan(math.radians(taper_deg))
    try:
        far = _offset_face(TopoDS.Face_s(face), grow)
        if far is None:
            return None
        move = gp_Trsf()
        move.SetTranslation(vec([c * distance for c in dir_vec]))
        near_wires = _face_loops(face)
        far_wires = _face_loops(BRepBuilderAPI_Transform(far, move, True).Shape())
        if len(near_wires) != len(far_wires):
            return None
        solids = []
        for i, wire in enumerate(near_wires):
            # each loop with the one it became: the nearest middle
            middle = shape_centre(wire)
            pair = far_wires.pop(0) if i == 0 else far_wires.pop(min(
                range(len(far_wires)), key=lambda k: math.dist(
                    middle, shape_centre(far_wires[k]))))
            loft = BRepOffsetAPI_ThruSections(True, True, 1e-6)
            loft.AddWire(TopoDS.Wire_s(wire))
            loft.AddWire(TopoDS.Wire_s(pair))
            loft.Build()
            if not loft.IsDone():
                return None
            solids.append(loft.Shape())
        made = solids[0]
        for hole in solids[1:]:
            made = boolean(made, hole, "cut")
        made = explore(made, TopAbs_SOLID)[0]
    except Exception:                                   # noqa: BLE001
        return None
    return made if _leans_right(made, face, run, grow) else None


def _face_loops(face) -> List[TopoDS_Shape]:
    """A face's wires, the outer one first."""
    from OCP.BRepTools import BRepTools
    face = TopoDS.Face_s(explore(face, TopAbs_FACE)[0])
    outer = BRepTools.OuterWire_s(face)
    return [outer] + [w for w in explore(face, TopAbs_WIRE)
                      if not w.IsSame(outer)]


def revolve(profile: TopoDS_Shape, axis_origin: Sequence[float],
            axis_dir: Sequence[float], angle_deg: float) -> TopoDS_Shape:
    return revolve_h(profile, axis_origin, axis_dir, angle_deg)[0]


def revolve_h(profile: TopoDS_Shape, axis_origin: Sequence[float],
              axis_dir: Sequence[float], angle_deg: float
              ) -> Tuple[TopoDS_Shape, History]:
    """A revolution and its history, as ``extrude_h`` reports an extrusion's."""
    if abs(angle_deg) < 1e-9:
        raise KernelError("revolve angle is zero")
    ax = gp_Ax1(pnt(axis_origin), direction(axis_dir))
    mk = BRepPrimAPI_MakeRevol(profile, ax, math.radians(angle_deg))
    if not mk.IsDone():
        raise KernelError("revolve failed")
    shape, healed = check_h(mk.Shape(), "Revolve")
    turned = History(image=lambda f: [f], generated=lambda e: _list(
        mk.Generated(e)), first=mk.FirstShape(), last=mk.LastShape())
    return shape, turned.then(healed)


def sweep(profile: TopoDS_Shape, path_wire: Any) -> TopoDS_Shape:
    return sweep_h(profile, path_wire)[0]


def _folds_beside(profile: TopoDS_Shape, path_wire: Any) -> float:
    """How far a profile lies beside its path, where being swept along a
    free curve from there folds it over itself; 0 when it is fine. A
    profile the path runs through is never looked at: that one the kernel
    can answer for."""
    import numpy as np
    from OCP.BRepAdaptor import BRepAdaptor_CompCurve, BRepAdaptor_Curve
    from OCP.GeomAbs import GeomAbs_Circle, GeomAbs_Line
    free = False
    rows = []
    try:
        walk = BRepAdaptor_CompCurve(path_wire)
        for e in edges(path_wire):
            free = free or BRepAdaptor_Curve(e).GetType() not in (
                GeomAbs_Line, GeomAbs_Circle)
        if not free:
            return 0.0
        first, last = walk.FirstParameter(), walk.LastParameter()
        n = 200
        for i in range(n + 1):
            p, d1, d2 = gp_Pnt(), gp_Vec(), gp_Vec()
            walk.D2(first + (last - first) * i / n, p, d1, d2)
            v = np.array([d1.X(), d1.Y(), d1.Z()])
            a = np.array([d2.X(), d2.Y(), d2.Z()])
            speed = float(np.linalg.norm(v))
            if speed < 1e-12:
                continue
            t = v / speed
            rows.append((np.array([p.X(), p.Y(), p.Z()]), t,
                         (a - (a @ t) * t) / speed ** 2))
        if len(rows) < 3:
            return 0.0
        start, t, _k = rows[0]
        rim = []
        for e in edges(profile):
            c = BRepAdaptor_Curve(e)
            f, g = c.FirstParameter(), c.LastParameter()
            for i in range(9):
                q = c.Value(f + (g - f) * i / 8.0)
                rim.append([q.X(), q.Y(), q.Z()])
        off = np.array(rim) - start
        off -= np.outer(off @ t, t)
        middle = (off.min(axis=0) + off.max(axis=0)) / 2.0
        beside = float(np.linalg.norm(middle))
        if beside <= float(np.linalg.norm(off - middle, axis=1).max()):
            return 0.0
        # carried along without twisting, as the sweep does
        for (_p, t0, _a), (_q, t1, bend) in zip(rows, rows[1:]):
            axis = np.cross(t0, t1)
            s, c = float(np.linalg.norm(axis)), float(t0 @ t1)
            if s > 1e-12:
                u = axis / s
                off = (off * c + np.cross(u, off) * s
                       + np.outer(off @ u, u) * (1 - c))
            # further off than the path's own bend, whichever way it leans:
            # from 1.05 the kernel copes, at 1.9 it did not
            if (float(np.linalg.norm(bend))
                    * float(np.linalg.norm(off, axis=1).max())) >= 1.2:
                return beside
    except Exception:                                   # noqa: BLE001
        return 0.0
    return 0.0


def sweep_h(profile: TopoDS_Shape, path_wire: Any
            ) -> Tuple[TopoDS_Shape, History]:
    if _has_corners(path_wire):
        # a mitred sweep cannot say which face became which: no history,
        # so the caller matches faces by geometry
        return _swept(_mitred_sweep(profile, path_wire)), History()
    beside = _folds_beside(profile, path_wire)
    if beside:
        # the kernel does not fail at this, it ends the program
        raise KernelError(
            "the profile sits %.4g mm beside its path, which turns tighter "
            "than that, so the sweep would fold through itself: draw the "
            "profile where the path starts" % beside)
    mk = BRepOffsetAPI_MakePipe(path_wire, profile)
    mk.Build()
    if not mk.IsDone():
        raise KernelError("sweep failed")
    shape, healed = check_h(mk.Shape(), "Sweep")
    if shape.ShapeType() == TopAbs_SOLID and _quick_size(shape) < 0:
        # a profile that starts off the path can come out inside out
        shape = shape.Reversed()
    if explore(profile, TopAbs_FACE):
        shape = _swept(shape)
    made = History(image=lambda f: [f], generated=lambda e: _list(
        mk.Generated(e)), first=mk.FirstShape(), last=mk.LastShape())
    return shape, made.then(healed)


def path_crosses(path_wire: Any) -> bool:
    """Whether a path runs across itself (a figure of eight), its ends and
    the corners between its curves not counted."""
    from OCP.BRepExtrema import BRepExtrema_DistShapeShape
    from OCP.BRepTools import BRepTools_WireExplorer
    walk, run = BRepTools_WireExplorer(TopoDS.Wire_s(path_wire)), []
    while walk.More():
        run.append(walk.Current())
        walk.Next()
    n = len(run)
    if n < 3 or n > 200:
        return False
    boxes = [_box_of(e) for e in run]
    ends = [edge_ends(e) for e in run]
    for i in range(n):
        for j in range(i + 2, n):
            if not _boxes_meet(boxes[i], boxes[j], 1e-6) or min(
                    math.dist(p, q) for p in ends[i] for q in ends[j]) < 1e-5:
                continue
            gap = BRepExtrema_DistShapeShape(run[i], run[j])
            if gap.IsDone() and gap.Value() < 1e-5:
                return True
    return False


def sweep_shaped(profile: TopoDS_Shape, path_wire: Any, taper: float = 0.0,
                 twist: float = 0.0, parallel: bool = False) -> TopoDS_Shape:
    """A sweep that changes on its way, as Inventor's Taper, Twist and
    Parallel make it.  ``taper`` grows the profile by its tangent times the
    way along the path, ``twist`` turns it that many degrees in all, and
    ``parallel`` keeps it facing the way it was drawn."""
    if _has_corners(path_wire):
        raise KernelError("a taper, a twist or a parallel profile needs a "
                          "path without sharp corners: round them")
    if abs(taper) >= 89.0:
        raise KernelError("a taper must be under 89 degrees")
    if parallel and (abs(taper) > 1e-9 or abs(twist) > 1e-9):
        raise KernelError("a parallel profile takes no taper and no twist")
    beside = _folds_beside(profile, path_wire)
    if beside and not parallel:
        raise KernelError(
            "the profile sits %.4g mm beside its path, which turns tighter "
            "than that, so the sweep would fold through itself: draw the "
            "profile where the path starts" % beside)
    out = None
    begin = (0.0, False) if parallel else _path_begin(profile, path_wire)
    for face in explore(profile, TopAbs_FACE):
        solid = _carried(face, path_wire) if parallel else \
            _through_stations(face, path_wire, taper, twist, begin)
        out = solid if out is None else boolean(out, solid, "join")
    if out is None:
        raise KernelError("a taper, a twist or a parallel profile needs a "
                          "closed profile")
    return _swept(check(out, "Sweep"))


def _ring_solid(face: TopoDS_Shape, make) -> TopoDS_Shape:
    """A solid from ``make`` of a face's outline, less one for each of its
    holes; ``make`` is given the ring's place among the face's own."""
    from OCP.BRepTools import BRepTools
    outer = BRepTools.OuterWire_s(TopoDS.Face_s(face))
    rings = [outer] + [w for w in explore(face, TopAbs_WIRE)
                       if not w.IsSame(outer)]
    solid = make(0)
    for i in range(1, len(rings)):
        solid = boolean(solid, make(i), "cut")
    return solid


def _rings(face: TopoDS_Shape) -> List[TopoDS_Shape]:
    """A flat face's outline and then its holes, by where they are, so the
    same holes of the face grown or shrunk come in the same order."""
    from OCP.BRepTools import BRepTools
    outer = BRepTools.OuterWire_s(TopoDS.Face_s(face))
    holes = [w for w in explore(face, TopAbs_WIRE) if not w.IsSame(outer)]

    def spot(wire):
        box = bounding_box(wire)
        return tuple(round((box[i] + box[i + 3]) / 2.0, 3) for i in range(3))
    return [outer] + sorted(holes, key=spot)


def _carried(face: TopoDS_Shape, path_wire: Any) -> TopoDS_Shape:
    """A face carried along a path without turning."""
    from OCP.BRepOffsetAPI import BRepOffsetAPI_MakePipeShell
    from OCP.gp import gp_Ax2, gp_Dir
    n = face_normal(face)
    walk = _path_stations(path_wire, 60)
    rises = [sum(t[i] * n[i] for i in range(3)) for _p, t, _s in walk]
    if min(rises) * max(rises) < 0 and min(abs(min(rises)),
                                           abs(max(rises))) > 1e-6:
        raise KernelError("the path turns back past the profile's plane, "
                          "so a parallel profile would fold")
    rings = _rings(face)

    def make(i):
        shell = BRepOffsetAPI_MakePipeShell(TopoDS.Wire_s(path_wire))
        shell.SetMode(gp_Ax2(gp_Pnt(0, 0, 0), gp_Dir(*n)))
        shell.Add(TopoDS.Wire_s(rings[i]))
        shell.Build()
        if not shell.IsDone() or not shell.MakeSolid():
            raise KernelError("sweep failed")
        return shell.Shape()
    return _ring_solid(face, make)


def _path_stations(path_wire: Any, least: int,
                   begin: Tuple[float, bool] = (0.0, False)):
    """(point, direction, way along) down a smooth path, evenly spread over
    each of its curves, whose ends are all among them.  ``begin`` is where
    to start, that far along a closed path, and whether to walk it from its
    other end."""
    from OCP.BRepAdaptor import BRepAdaptor_Curve
    from OCP.BRepTools import BRepTools_WireExplorer
    from OCP.GCPnts import GCPnts_AbscissaPoint
    from OCP.TopAbs import TopAbs_REVERSED
    walker = BRepTools_WireExplorer(TopoDS.Wire_s(path_wire))
    runs, whole = [], 0.0
    while walker.More():
        edge = walker.Current()
        curve = BRepAdaptor_Curve(edge)
        size = GCPnts_AbscissaPoint.Length_s(curve)
        runs.append((curve, edge.Orientation() == TopAbs_REVERSED, size,
                     0.0, size))
        whole += size
        walker.Next()
    skip, backwards = begin
    gone = 0.0
    for i, (curve, back, size, _lo, _hi) in enumerate(runs):
        cut = skip - gone
        if skip > 0 and cut < size:
            # the curve it starts on is walked in two goes, last and first
            runs = [(curve, back, size, cut, size)] + runs[i + 1:] + \
                runs[:i] + ([(curve, back, size, 0.0, cut)]
                            if cut > 1e-6 else [])
            break
        gone += size
    out, gone = [], 0.0
    for curve, back, size, lo, hi in runs:
        n = max(4, int(math.ceil(least * (hi - lo) / whole)))
        for i in range(n + 1):
            if out and i == 0:
                continue
            s = lo + (hi - lo) * i / n
            at = GCPnts_AbscissaPoint(curve, size - s if back else s,
                                      curve.FirstParameter()).Parameter()
            p, v = gp_Pnt(), gp_Vec()
            curve.D1(at, p, v)
            sign = (-1.0 if back else 1.0) / max(v.Magnitude(), 1e-12)
            out.append(((p.X(), p.Y(), p.Z()),
                        (v.X() * sign, v.Y() * sign, v.Z() * sign),
                        gone + s - lo))
        gone += hi - lo
    if backwards:
        out = [(p, tuple(-c for c in t), gone - s)
               for p, t, s in reversed(out)]
    return out


def _path_begin(profile: TopoDS_Shape, path_wire: Any) -> Tuple[float, bool]:
    """Where a path is to be walked from so that it leaves the profile, as
    ``_path_stations`` takes it: whichever way its curves were drawn, and
    wherever a closed one happens to start."""
    face = explore(profile, TopAbs_FACE)
    if not face:
        return 0.0, False
    n, centre = face_normal(face[0]), shape_centre(profile)
    walk = _path_stations(path_wire, 400)

    def rise(p):
        return sum((p[i] - centre[i]) * n[i] for i in range(3))
    high = [rise(p) for p, _t, _s in walk]
    first, last = walk[0], walk[-1]
    crossed = []                    # (how far from the profile, way along)
    for (p, _t, s), (q, _u, r), a, b in zip(walk, walk[1:], high, high[1:]):
        if a * b < 0:
            k = a / (a - b)
            at = [p[i] + (q[i] - p[i]) * k for i in range(3)]
            crossed.append((math.dist(at, centre), s + (r - s) * k))
    crossed += [(math.dist(p, centre), s) for (p, _t, s), a
                in zip(walk, high) if abs(a) < 1e-6]
    if math.dist(first[0], last[0]) < 1e-5:
        far, s = min(crossed, default=(0.0, 0.0))
        # no better than its own start is no reason to leave it
        if abs(high[0]) < 1e-6 and math.dist(first[0], centre) < far + 1e-6:
            s = 0.0
        return (0.0 if s > last[2] - 1e-6 else s), False
    ends = (abs(high[0]), abs(high[-1]))
    if min(ends) > 1e-3 and crossed:
        raise KernelError("a taper or a twist needs a path that starts at "
                          "the profile, and this one runs through it")
    if max(ends) <= 1e-3:           # both beside it, as a U's are
        return 0.0, math.dist(last[0], centre) < \
            math.dist(first[0], centre) - 1e-6
    return 0.0, ends[1] < ends[0] - 1e-6


def _through_stations(face: TopoDS_Shape, path_wire: Any, taper: float,
                      twist: float, begin: Tuple[float, bool] = (0.0, False)
                      ) -> TopoDS_Shape:
    """A face swept as sections set square along the path, each grown by
    the taper and turned by its share of the twist, a skin over them."""
    import numpy as np
    from OCP.BRepOffsetAPI import BRepOffsetAPI_ThruSections
    from OCP.gp import gp_Trsf

    turning = 0.0
    walk = _path_stations(path_wire, 8, begin)
    for (_p, a, _s), (_q, b, _r) in zip(walk, walk[1:]):
        turning += math.degrees(math.acos(max(-1.0, min(1.0, sum(
            a[i] * b[i] for i in range(3))))))
    count = int(min(240, max(8, turning / 5.0, abs(twist) / 6.0)))
    walk = _path_stations(path_wire, count, begin)
    if turning < 1e-6 and abs(twist) < 1e-9:
        walk = [walk[0], walk[-1]]          # straight: two ends say it all
    whole, lean = walk[-1][2], math.tan(math.radians(taper))
    area = abs(face_area(face))

    # each section is the first one moved: turned with the path by as
    # little as takes it from one station to the next
    turn = np.eye(3)
    start = np.array(walk[0][0])
    was = np.array(walk[0][1])
    sections = []
    for point, along, gone in walk:
        now = np.array(along)
        axis = np.cross(was, now)
        size = float(np.linalg.norm(axis))
        if size > 1e-12:
            turn = _turned(axis / size, math.atan2(size, float(was @ now))
                           ) @ turn
        was = now
        full = _turned(now, math.radians(twist) * gone / whole) @ turn
        shift = np.array(point) - full @ start
        move = gp_Trsf()
        move.SetValues(*[float(c) for r in range(3)
                         for c in (*full[r], shift[r])])
        grown = _offset_face(face, lean * gone)
        if grown is not None and gone * abs(lean) > 1e-6 and (
                abs(face_area(grown)) > area) != (lean > 0):
            grown = _offset_face(face, -lean * gone)
        if grown is None:
            raise KernelError("the taper closes the profile before the end "
                              "of the path")
        rings = _rings(grown)
        if sections and len(rings) == len(first):
            rings = [_in_step(w, f) for w, f in zip(rings, first)]
        elif not sections:
            first = rings
        sections.append([BRepBuilderAPI_Transform(w, move, True).Shape()
                         for w in rings])
    if len({tuple(len(edges(w)) for w in rings)
            for rings in sections}) != 1:
        raise KernelError("the taper folds the profile's sides into each "
                          "other before the end of the path")

    def make(i):
        skin = BRepOffsetAPI_ThruSections(True, len(sections) == 2, 1e-5)
        for rings in sections:
            skin.AddWire(TopoDS.Wire_s(rings[i]))
        skin.CheckCompatibility(False)
        skin.Build()
        if not skin.IsDone():
            raise KernelError("sweep failed")
        made = skin.Shape()
        return made.Reversed() if _quick_size(made) < 0 else made
    return _ring_solid(face, make)


def _in_step(ring: TopoDS_Shape, first: TopoDS_Shape) -> TopoDS_Shape:
    """A ring started at the corner that was the first one's start, and run
    the same way round: grown, it may begin anywhere, and a skin from one
    to the other would wring the solid."""
    from OCP.BRepTools import BRepTools_WireExplorer

    def walked(wire):
        walk, out = BRepTools_WireExplorer(TopoDS.Wire_s(wire)), []
        while walk.More():
            p = BRep_Tool.Pnt_s(walk.CurrentVertex())
            out.append((walk.Current(), (p.X(), p.Y(), p.Z())))
            walk.Next()
        return out
    mine, given = walked(ring), walked(first)
    n = len(mine)
    if n < 2 or n != len(given):
        return ring
    best = None
    for back in (False, True):
        for k in range(n):
            order = [(k - i) % n if back else (k + i) % n for i in range(n)]
            far = sum(math.dist(mine[j][1], given[i][1])
                      for i, j in enumerate(order))
            if best is None or far < best[0] - 1e-9:
                best = (far, back, order)
    _far, back, order = best
    maker = BRepBuilderAPI_MakeWire()
    for j in order:
        # run backwards, the edge that leaves a corner is the one before it
        edge = mine[(j - 1) % n][0] if back else mine[j][0]
        maker.Add(TopoDS.Edge_s(edge.Reversed() if back else edge))
    return maker.Wire() if maker.IsDone() else ring


def _turned(axis, angle: float):
    """The turn about an axis of length one, as a matrix."""
    import numpy as np
    x, y, z = (float(c) for c in axis)
    k = np.array([[0.0, -z, y], [z, 0.0, -x], [-y, x, 0.0]])
    return np.eye(3) + math.sin(angle) * k + (1 - math.cos(angle)) * k @ k


def _swept(shape: TopoDS_Shape) -> TopoDS_Shape:
    """A swept region has to be a solid with something in it."""
    if not explore(shape, TopAbs_SOLID) or abs(_quick_size(shape)) < 1e-9:
        raise KernelError("sweep made no solid: the path turns tighter, or "
                          "has a leg shorter, than the profile is wide")
    return shape


def _has_corners(path_wire: Any, tolerance_deg: float = 0.5) -> bool:
    """Whether a path turns sharply anywhere: one curve not leaving off
    the way the one before it arrived."""
    from OCP.BRepAdaptor import BRepAdaptor_Curve
    from OCP.BRepTools import BRepTools_WireExplorer
    from OCP.TopAbs import TopAbs_REVERSED
    from OCP.gp import gp_Pnt as _P, gp_Vec as _V

    tangents = []
    walker = BRepTools_WireExplorer(TopoDS.Wire_s(path_wire))
    while walker.More():
        edge = walker.Current()
        curve = BRepAdaptor_Curve(edge)
        first, last = curve.FirstParameter(), curve.LastParameter()
        reverse = edge.Orientation() == TopAbs_REVERSED
        p, v0, v1 = _P(), _V(), _V()
        curve.D1(first, p, v0)
        curve.D1(last, p, v1)
        start, end = (v1.Reversed(), v0.Reversed()) if reverse else (v0, v1)
        tangents.append((start, end))
        walker.Next()
    for (_s0, e0), (s1, _e1) in zip(tangents, tangents[1:]):
        if e0.Magnitude() < 1e-12 or s1.Magnitude() < 1e-12:
            continue
        if math.degrees(e0.Angle(s1)) > tolerance_deg:
            return True
    return False


def _mitred_sweep(profile: TopoDS_Shape, path_wire: Any) -> TopoDS_Shape:
    """A sweep round sharp corners, mitred as Inventor's is: each loop of
    the profile swept as a pipe shell that turns the corners square, the
    holes taken out of the outside."""
    from OCP.BRepBuilderAPI import BRepBuilderAPI_TransitionMode
    from OCP.BRepOffsetAPI import BRepOffsetAPI_MakePipeShell

    def pipe(wire):
        shell = BRepOffsetAPI_MakePipeShell(TopoDS.Wire_s(path_wire))
        shell.SetMode(False)
        shell.SetTransitionMode(
            BRepBuilderAPI_TransitionMode.BRepBuilderAPI_RightCorner)
        shell.Add(TopoDS.Wire_s(wire))
        shell.Build()
        if not shell.IsDone() or not shell.MakeSolid():
            raise KernelError("sweep failed at a corner of the path")
        return shell.Shape()

    out = None
    for face in explore(profile, TopAbs_FACE) or [profile]:
        from OCP.BRepTools import BRepTools as _Tools
        outer = _Tools.OuterWire_s(TopoDS.Face_s(face))
        solid = pipe(outer)
        for wire in explore(face, TopAbs_WIRE):
            if wire.IsSame(outer):
                continue
            solid = boolean(solid, pipe(wire), "cut")
        out = solid if out is None else boolean(out, solid, "join")
    if out is None:
        raise KernelError("sweep failed")
    return check(out, "Sweep")


def coil_path(start: Sequence[float], axis_origin: Sequence[float],
              axis_dir: Sequence[float], pitch: float, turns: float,
              taper_deg: float = 0.0, left_hand: bool = False,
              spiral: bool = False) -> TopoDS_Shape:
    """The path of a coil through ``start``: round the axis ``turns``
    times, rising ``pitch`` a turn (a helix, its radius growing by the
    taper as it rises), or, for a spiral, staying level and moving out by
    ``pitch`` a turn.  A smooth curve through closely spaced points."""
    from OCP.GeomAPI import GeomAPI_Interpolate
    from OCP.TColgp import TColgp_HArray1OfPnt

    d = _unit3(axis_dir)
    rel = [start[i] - axis_origin[i] for i in range(3)]
    along0 = sum(rel[i] * d[i] for i in range(3))
    foot = [axis_origin[i] + d[i] * along0 for i in range(3)]
    radial = [start[i] - foot[i] for i in range(3)]
    r0 = math.sqrt(sum(c * c for c in radial))
    if r0 < 1e-6:
        raise KernelError("the profile sits on the axis: move it off it")
    if turns <= 0 or pitch <= 0:
        raise KernelError("a coil needs a pitch and turns above 0")
    if turns > 500:
        raise KernelError("more than 500 turns is too many")
    u = [c / r0 for c in radial]
    v = [d[1] * u[2] - d[2] * u[1], d[2] * u[0] - d[0] * u[2],
         d[0] * u[1] - d[1] * u[0]]
    hand = -1.0 if left_hand else 1.0
    grow = math.tan(math.radians(taper_deg))
    count = max(24, int(math.ceil(turns * 48)))
    points = TColgp_HArray1OfPnt(1, count + 1)
    for k in range(count + 1):
        f = k / count
        ang = hand * 2.0 * math.pi * turns * f
        if spiral:
            rise, r = 0.0, r0 + pitch * turns * f
        else:
            rise = pitch * turns * f
            r = r0 + rise * grow
            if r <= 1e-6:
                raise KernelError("the taper closes the coil onto its axis")
        c, s = math.cos(ang), math.sin(ang)
        points.SetValue(k + 1, gp_Pnt(*[
            foot[i] + d[i] * rise + r * (c * u[i] + s * v[i])
            for i in range(3)]))
    fit = GeomAPI_Interpolate(points, False, 1e-7)
    fit.Perform()
    if not fit.IsDone():
        raise KernelError("the coil's path could not be made")
    edge = BRepBuilderAPI_MakeEdge(fit.Curve()).Edge()
    return BRepBuilderAPI_MakeWire(edge).Wire()


def _unit3(v: Sequence[float]) -> List[float]:
    n = math.sqrt(sum(c * c for c in v))
    if n < 1e-12:
        raise KernelError("the axis has no direction")
    return [c / n for c in v]


def _box_corners(box):
    return [(x, y, z) for x in (box[0], box[3]) for y in (box[1], box[4])
            for z in (box[2], box[5])]


def _axis_square(d: Sequence[float]) -> bool:
    """Whether a direction runs along X, Y or Z, so a box measures it."""
    return sum(1 for c in _unit3(d) if abs(c) > 1e-9) == 1


def coil(profile: TopoDS_Shape, axis_origin: Sequence[float],
         axis_dir: Sequence[float], pitch: float, turns: float,
         taper_deg: float = 0.0, left_hand: bool = False,
         spiral: bool = False) -> TopoDS_Shape:
    """A profile swept round an axis as a coil (a spring, a thread, a
    spiral), the profile kept square to the axis all the way round the way
    Inventor's Coil keeps it."""
    from OCP.BRepOffsetAPI import BRepOffsetAPI_MakePipeShell
    from OCP.BRepTools import BRepTools
    from OCP.gp import gp_Dir

    faces = explore(profile, TopAbs_FACE) or [profile]
    start = shape_centre(faces[0])
    path = coil_path(start, axis_origin, axis_dir, pitch, turns, taper_deg,
                     left_hand, spiral)
    axis = gp_Dir(*_unit3(axis_dir))

    def pipe(wire):
        shell = BRepOffsetAPI_MakePipeShell(TopoDS.Wire_s(path))
        # binormal mode: the profile turns with the coil about its axis,
        # and does not twist
        shell.SetMode(axis)
        shell.Add(TopoDS.Wire_s(wire), False, False)
        shell.Build()
        if not shell.IsDone() or not shell.MakeSolid():
            raise KernelError("the coil could not be made: the profile may "
                              "be too big for the pitch, so turns run into "
                              "each other")
        return shell.Shape()

    out = None
    for face in faces:
        outer = BRepTools.OuterWire_s(TopoDS.Face_s(face))
        solid = pipe(outer)
        for wire in explore(face, TopAbs_WIRE):
            if wire.IsSame(outer):
                continue
            solid = boolean(solid, pipe(wire), "cut")
        out = solid if out is None else boolean(out, solid, "join")
    if out is None:
        raise KernelError("the coil has no profile")
    if not spiral and abs(taper_deg) < 1e-9 and turns > 1:
        spread = [sum(c * d for c, d in zip(corner, _unit3(axis_dir)))
                  for corner in _box_corners(exact_bounding_box(profile))]
        tall = max(spread) - min(spread)
        if tall > pitch * (1 + 1e-6) and _axis_square(axis_dir):
            raise KernelError(
                "the coil runs into itself: the profile is %.4g tall along "
                "the axis and the pitch is only %.4g" % (tall, pitch))
    return check(out, "Coil")


def loft(profiles: Sequence[Any], solid: bool = True,
         ruled: bool = False) -> TopoDS_Shape:
    return loft_h(profiles, solid, ruled)[0]


def loft_h(profiles: Sequence[Any], solid: bool = True,
           ruled: bool = False) -> Tuple[TopoDS_Shape, History]:
    from OCP.BRepOffsetAPI import BRepOffsetAPI_ThruSections

    if len(profiles) < 2:
        raise KernelError("loft needs at least two profiles")
    if solid:
        layout = [_regions_of(p) for p in profiles]
        if any(len(r) > 1 or any(len(w) > 1 for w in r) for r in layout):
            return _loft_regions(layout, ruled)
    try:
        return _loft_wires(profiles, solid, ruled, True)
    except KernelError as exc:
        # The pass that makes the sections alike first gives up on some
        # pairs of free curves that loft perfectly well as they are.
        counts = {len(explore(p, TopAbs_EDGE)) for p in profiles}
        if "ProfilesInconsistent" not in str(exc) or len(counts) != 1:
            raise
        try:
            return _loft_wires(profiles, solid, ruled, False)
        except KernelError:
            raise exc from None


def _regions_of(profile) -> List[List[TopoDS_Shape]]:
    """Each face of a section as its outline followed by its holes."""
    from OCP.BRepTools import BRepTools
    out = []
    for face in explore(profile, TopAbs_FACE):
        outer = BRepTools.OuterWire_s(TopoDS.Face_s(face))
        out.append([outer] + [w for w in explore(face, TopAbs_WIRE)
                              if not w.IsSame(outer)])
    return out


def _wire_centre(wire) -> Tuple[float, float, float]:
    props = GProp_GProps()
    BRepGProp.LinearProperties_s(wire, props)
    c = props.CentreOfMass()
    return (c.X(), c.Y(), c.Z())


def _matched(wires_, others) -> List[TopoDS_Shape]:
    """``others`` in the order of ``wires_``, each with the one lying most
    alike about the middle of its own section, the closest pairs first."""
    if len(wires_) <= 1:
        return list(others)

    def placed(group):
        at = [_wire_centre(w) for w in group]
        mid = [sum(p[i] for p in at) / len(at) for i in range(3)]
        return [[p[i] - mid[i] for i in range(3)] for p in at]
    a, b = placed(wires_), placed(others)
    pairs = sorted((math.dist(a[i], b[j]), i, j) for i in range(len(a))
                   for j in range(len(b)))
    out: List[Any] = [None] * len(a)
    used = set()
    for _d, i, j in pairs:
        if out[i] is None and j not in used:
            out[i] = others[j]
            used.add(j)
    return out


def _loft_regions(layout, ruled: bool) -> Tuple[TopoDS_Shape, History]:
    """Sections of several regions, or with holes: region lofted to region,
    each hole lofted to its own and taken out."""
    first = layout[0]
    for number, regions in enumerate(layout[1:], start=2):
        if len(regions) != len(first):
            raise KernelError(
                "loft section 1 has %d closed region(s) and section %d has "
                "%d: give every section the same, or pick the one to use"
                % (len(first), number, len(regions)))
    tracks = [[region] for region in first]
    for regions in layout[1:]:
        outers = _matched([t[-1][0] for t in tracks], [r[0] for r in regions])
        for track, outer in zip(tracks, outers):
            track.append(next(r for r in regions if r[0] is outer))
    out, steps = None, []
    for track in tracks:
        holes = [len(r) - 1 for r in track]
        if len(set(holes)) != 1:
            raise KernelError(
                "loft: the sections of one region have %s holes; each hole "
                "needs one to run to in every section"
                % " and ".join(str(h) for h in sorted(set(holes))))
        body, hist = _loft_wires([r[0] for r in track], True, ruled, True)
        lines = [[w] for w in track[0][1:]]
        for region in track[1:]:
            for line, wire in zip(lines, _matched([x[-1] for x in lines],
                                                  region[1:])):
                line.append(wire)
        mine = [hist]
        for line in lines:
            tool, made = _loft_wires(line, True, ruled, True)
            body, cut = boolean_h(body, tool, "cut")
            mine = [h.then(cut) for h in mine] + [made.then(cut)]
        if out is None:
            out, steps = body, mine
        else:
            out, joined = boolean_h(out, body, "join")
            steps = [h.then(joined) for h in steps + mine]
    shape, healed = check_h(out, "Loft")
    steps = [h.then(healed) for h in steps]

    def generated(edge):
        return [f for h in steps for f in h.generated(edge)]

    def ends(which):
        """The caps, found again by the plane they lie in."""
        plane = _face_plane(face_from_wire(layout[which][0][0]))
        if plane is None:
            return None
        origin, normal = plane
        caps = []
        for f in explore(shape, TopAbs_FACE):
            here = _face_plane(f)
            if here is None or abs(abs(sum(
                    a * b for a, b in zip(here[1], normal))) - 1) > 1e-6:
                continue
            if abs(sum((a - b) * n for a, b, n in zip(
                    here[0], origin, normal))) < 1e-5:
                caps.append(f)
        return compound(caps) if caps else None
    return shape, History(image=lambda f: [f], generated=generated,
                          first=ends(0), last=ends(-1))


def face_from_wire(wire) -> TopoDS_Shape:
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace
    return BRepBuilderAPI_MakeFace(TopoDS.Wire_s(wire), True).Face()


def _loft_wires(profiles: Sequence[Any], solid: bool, ruled: bool,
                alike: bool) -> Tuple[TopoDS_Shape, History]:
    from OCP.BRepOffsetAPI import BRepOffsetAPI_ThruSections
    mk = BRepOffsetAPI_ThruSections(solid, ruled, 1e-6)
    if not alike:
        mk.CheckCompatibility(False)
    for number, prof in enumerate(profiles, start=1):
        wires_ = explore(prof, TopAbs_WIRE)
        if not wires_:
            raise KernelError("loft profile has no wire")
        if (solid and explore(prof, TopAbs_FACE)
                and not BRepCheck_Analyzer(prof).IsValid()):
            raise KernelError("loft section %d is not a clean flat profile: "
                              "its outline crosses itself or leaves its "
                              "plane" % number)
        mk.AddWire(TopoDS.Wire_s(wires_[0]))
    try:
        mk.Build()
        done = mk.IsDone()
    except Exception:
        done = False
    if not done:
        why = ""
        try:
            why = str(mk.GetStatus()).rsplit("_", 1)[-1].split(":")[0]
        except Exception:
            pass
        hint = {
            "ProfilesInconsistent": "the sections cannot be matched to each "
            "other; give them the same number of lines and curves, drawn "
            "the same way round",
            "NotSameTopology": "some sections are closed and some are open",
            "WrongUsage": "a point can only be the first or last section",
            "NotDone": "the sections may be too far turned from each other",
        }.get(why, "")
        raise KernelError("loft failed%s%s" % (
            ": " + hint if hint else "", " (%s)" % why if why else ""))
    shape, healed = check_h(mk.Shape(), "Loft")
    if solid:
        found = solids(shape)
        if not found or not all(BRep_Tool.IsClosed_s(shell) for one in found
                                for shell in explore(one, TopAbs_SHELL)):
            raise KernelError("loft made an open skin instead of a solid: "
                              "its sections need closed, flat outlines that "
                              "can be capped, and must not cross each other")
    made = History(image=lambda f: [f], generated=lambda e: _list(
        mk.Generated(e)), first=mk.FirstShape(), last=mk.LastShape())
    return shape, made.then(healed)


def boolean(base: TopoDS_Shape, tool: TopoDS_Shape, op: str) -> TopoDS_Shape:
    """``op`` is one of join / cut / intersect."""
    return boolean_h(base, tool, op)[0]


def common_volume(a: TopoDS_Shape, b: TopoDS_Shape) -> float:
    """The volume two solids share, 0 for two that keep clear. ``boolean``
    raises for nothing in common, which is not a failure here."""
    try:
        return abs(volume(boolean(a, b, "intersect")))
    except KernelError as exc:
        if "removed all material" in str(exc):
            return 0.0
        return float("inf")             # no answer: as good as meeting
    except Exception:                                   # noqa: BLE001
        return float("inf")


def boolean_h(base: TopoDS_Shape, tool: TopoDS_Shape, op: str
              ) -> Tuple[TopoDS_Shape, History]:
    """``boolean`` and the history of the faces of both arguments."""
    if not is_valid(base):
        return tool, History.identity()
    if not is_valid(tool):
        return base, History.identity()
    builders = {
        "join": BRepAlgoAPI_Fuse,
        "cut": BRepAlgoAPI_Cut,
        "intersect": BRepAlgoAPI_Common,
    }
    if op not in builders:
        raise KernelError("unknown boolean operation %r" % op)
    given = pieces(tool)
    if op == "intersect" and _crowded(given):
        fused = fuse_all(given)
        given = [fused] if fused is not None else given
    elif op == "intersect" or not given:
        given = [tool]
    result, hist = _run_boolean(builders[op], base, given, op)
    # plain integration is a hair out on faces that taper, enough to call a
    # good cut wrong: a doubt it raises is settled by the real volume
    if not (_misjudged(base, given, result, op, hist)
            and _misjudged(base, given, result, op, hist, volume)):
        healed, mended = mend_h(result)
        return healed, hist.then(mended)
    # Two round faces of one size lying against each other all along a line
    # (a bar bent on in line with a ring of the same wire) are missed by the
    # intersection. A tool a millionth bigger is not.
    for grow in (1e-6, 1e-5, 1e-4):
        try:
            grown, became = [], []
            for one in given:
                t = gp_Trsf()
                t.SetScale(pnt(shape_centre(one)), 1.0 + grow)
                mk = BRepBuilderAPI_Transform(one, t, True)
                grown.append(mk.Shape())
                became.append(mk)
            again, step = _run_boolean(builders[op], base, grown, op, 1e-7)
            before = volume(result)
            same = abs(volume(again) - before) <= abs(before) * 1e-4
            if same and op == "intersect":
                break                   # asked twice, answered the same
            if (same or _misjudged(base, grown, again, op, step, volume)
                    or not sound(again)):
                continue
        except KernelError:
            continue

        def image(face, became=became, step=step, given=given):
            for one, mk in zip(given, became):
                if any(f.IsSame(face) for f in explore(one, TopAbs_FACE)):
                    return [g for moved in _list(mk.Modified(face))
                            for g in step.image(moved) or []]
            return step.image(face) or []
        healed, mended = mend_h(again)
        return healed, History(image=image).then(mended)
    if op == "intersect":
        healed, mended = mend_h(result)
        return healed, hist.then(mended)
    raise KernelError("%s could not work out where the two shapes meet: "
                      "their faces only just touch. Make one of them a "
                      "little bigger, or move it slightly" % op)


def _crowded(shapes: Sequence[TopoDS_Shape]) -> bool:
    """Whether any two of these come near each other."""
    boxes = [_box_of(s) for s in shapes]
    return any(_boxes_meet(boxes[i], boxes[j], 1e-6)
               for i in range(len(boxes)) for j in range(i))


def _misjudged(base: TopoDS_Shape, tools: Sequence[TopoDS_Shape],
               result: TopoDS_Shape, op: str, hist: History,
               size: Callable[[TopoDS_Shape], float] = _quick_size) -> bool:
    """Whether a boolean says two shapes do not meet when they do.

    Only a result that changed nothing is looked at twice (a join as big as
    both, a cut that took nothing, a common part as big as the tool), and
    only then are points of one tried in the other, so this costs next to
    nothing."""
    if not explore(base, TopAbs_SOLID):
        return False
    a, r = abs(size(base)), abs(size(result))
    sizes = [abs(size(t)) for t in tools]
    b = sum(sizes)
    if not (math.isfinite(b) and b < 1e18) or any(
            max(map(abs, _box_of(t))) > 1e9 for t in tools):
        return False                    # a half space has no size to weigh
    close = max(1e-6, (a + b) * 2e-6)
    # a size alone would call a pin hole in a big plate no change at all: a
    # cut that did anything has faces of its tool in it, and a join that
    # did has lost the faces that ended up inside
    if op == "cut":
        if r > a + max(1e-5, a * 1e-5):
            return True                 # a cut that added
        if r < a - b - close:
            # took away more than the tool is: something was dropped
            outside = [_state_of(s) for t in tools
                       for s in explore(t, TopAbs_SOLID)]
            left = [p for p in _samples(base)
                    if all(state(p) == TopAbs_OUT for state in outside)]
            return _lost(result, left)
        if abs(r - a) > close:
            return False
        held = TopTools_IndexedMapOfShape()
        TopExp.MapShapes_s(result, TopAbs_FACE, held)
        if any(held.Contains(f) and _is_wall(result, f) for t in tools
               for g in explore(t, TopAbs_FACE) for f in hist.image(g) or []):
            return any(_share_a_ball(base, t, 10 * close) for t in tools)
    elif op == "join":
        if r <= max([a] + sizes) + close and b > close:
            # no more than the biggest of them: right only when that one
            # holds all the others
            return any(_lost(result, _samples(s)) for s in [base, *tools])
        if abs(r - a - b) > close:
            return r > a + b + max(1e-5, (a + b) * 1e-5)
        count = sum(len(explore(s, TopAbs_FACE)) for s in [base, *tools])
        if len(explore(result, TopAbs_FACE)) < count:
            return False
    else:
        # weighed against the smaller of the two: a small probe that is
        # partly outside a big body is a common part like any other
        close = max(1e-6, min(a, b) * 2e-6)
        if abs(r - b) > close and abs(r - a) > close:
            return False
    box = _box_of(base) if base.ShapeType() != TopAbs_COMPOUND \
        else bounding_box(base)
    near = [t for t in tools if _boxes_meet(box, _box_of(t), -1e-4)]
    if op != "intersect":
        return any(_reaches_into(base, t) for t in near)
    # a common part as big as the tool is right when the tool is inside
    small, big = (tools, base) if abs(r - b) <= close else ([base], None)
    if big is None:
        return False
    return any(_sticks_out(big, t) for t in small)


def _samples(shape: TopoDS_Shape, most: int = 24):
    got = explore(shape, TopAbs_FACE)
    step = max(1, len(got) // most)
    return [p for p in map(point_on_face, got[::step]) if p is not None]


def _state_of(shape: TopoDS_Shape):
    probe = BRepClass3d_SolidClassifier(shape)

    def state(p):
        probe.Perform(pnt(p), 1e-3)
        return probe.State()
    return state


def _reaches_into(a: TopoDS_Shape, b: TopoDS_Shape) -> bool:
    """Whether a point of one's surface is well inside the other."""
    for one, other in ((a, b), (b, a)):
        points = _samples(other)
        for solid in explore(one, TopAbs_SOLID):
            state = _state_of(solid)
            if any(state(p) == TopAbs_IN for p in points):
                return True
    return False


def _is_wall(solid: TopoDS_Shape, face: TopoDS_Shape) -> bool:
    """Whether a face has the solid on one side of it and air on the other,
    and is not left standing in the middle of the material."""
    from OCP.BRepGProp import BRepGProp_Face
    at = point_on_face(face)
    if at is None:
        return False
    foot = _uv_of(face, at)
    if foot is None:
        return True
    p, n = gp_Pnt(), gp_Vec()
    BRepGProp_Face(TopoDS.Face_s(face)).Normal(foot[0], foot[1], p, n)
    if n.Magnitude() < 1e-12:
        return True
    n.Normalize()
    probe = BRepClass3d_SolidClassifier()
    sides = []
    for step in (2e-3, -2e-3):
        q = p.Translated(n.Multiplied(step))
        inside = False
        for one in explore(solid, TopAbs_SOLID):
            probe.Load(one)
            probe.Perform(q, 1e-5)
            inside = inside or probe.State() == TopAbs_IN
        sides.append(inside)
    return sides[0] != sides[1]


def _uv_of(face: TopoDS_Shape, p):
    from OCP.BRep import BRep_Tool
    from OCP.GeomAPI import GeomAPI_ProjectPointOnSurf
    foot = GeomAPI_ProjectPointOnSurf(pnt(p), BRep_Tool.Surface_s(
        TopoDS.Face_s(face)))
    return foot.LowerDistanceParameters() if foot.NbPoints() else None


def _share_a_ball(a: TopoDS_Shape, b: TopoDS_Shape, size: float) -> bool:
    """Whether a ball of more than this volume fits inside both, tried at
    points between the points of ``b``'s skin."""
    points = _samples(b, 9)
    if not points:
        return False
    tries = [shape_centre(b)] + [
        tuple((p[i] + q[i]) / 2.0 for i in range(3))
        for n, p in enumerate(points) for q in points[:n]]
    skins = [compound(explore(s, TopAbs_FACE)) for s in (a, b)]
    inside = [[_state_of(s) for s in explore(one, TopAbs_SOLID)]
              for one in (a, b)]
    for p in tries:
        if all(any(state(p) == TopAbs_IN for state in states)
               for states in inside):
            r = min(distance_to_point(skin, p) for skin in skins)
            if 4.0 / 3.0 * math.pi * r ** 3 > size:
                return True
    return False


def _lost(result: TopoDS_Shape, points) -> bool:
    """Whether any of these points, on the skin of something that should
    still be there, is well outside the result."""
    states = [_state_of(s) for s in explore(result, TopAbs_SOLID)]
    return any(all(state(p) == TopAbs_OUT for state in states)
               for p in points)


def _sticks_out(big: TopoDS_Shape, small: TopoDS_Shape) -> bool:
    states = [_state_of(s) for s in explore(big, TopAbs_SOLID)]
    return any(all(state(p) == TopAbs_OUT for state in states)
               for p in _samples(small))


def _run_boolean(builder, base: TopoDS_Shape, given, op: str,
                 fuzzy: float = 1e-6) -> Tuple[TopoDS_Shape, History]:
    algo = builder()
    arguments = TopTools_ListOfShape()
    arguments.Append(base)
    tools = TopTools_ListOfShape()
    for one in given:
        tools.Append(one)
    algo.SetArguments(arguments)
    algo.SetTools(tools)
    algo.SetRunParallel(True)
    algo.SetFuzzyValue(fuzzy)
    # Left to itself a boolean may rework the faces of the shapes it was
    # given, in place, and those faces are shared: a cut late in the tree
    # was quietly changing the body as it stood several features earlier.
    # Nothing used to look back, so nothing noticed. Kept results do.
    algo.SetNonDestructive(True)
    algo.Build()
    if not algo.IsDone():
        raise KernelError("%s operation failed" % op)
    result = algo.Shape()
    if not is_valid(result) or not explore(result, TopAbs_SOLID):
        raise KernelError("%s removed all material" % op)
    return result, algo_history(algo)


def boolean_many(base: TopoDS_Shape, tools: Sequence[TopoDS_Shape],
                 op: str) -> TopoDS_Shape:
    """One boolean with many tools: every copy of a pattern at once.

    The same as applying the tools one after another, for a join or a cut,
    and far quicker: the result is worked out once, rather than once per
    tool on a body that grows more complicated each time, and healed once
    at the end.  A hundred teeth round a sprocket went from one boolean
    each to one in all.  An intersection is not the same thing done this
    way, the common part of the base with all the tools at once being
    another answer, so it is still done one at a time.
    """
    return boolean_many_h(base, tools, op)[0]


def boolean_many_h(base: TopoDS_Shape, tools: Sequence[TopoDS_Shape],
                   op: str, part: bool = True
                   ) -> Tuple[TopoDS_Shape, History]:
    """``boolean_many`` and the history of the faces of base and tools.
    ``part``: on as much of the base as the tools reach, where it can."""
    tools = [t for t in tools if is_valid(t)]
    if not tools:
        return base, History.identity()
    if op == "intersect" or len(tools) == 1 or not is_valid(base):
        hist = History.identity()
        for tool in tools:
            base, step = boolean_h(base, tool, op)
            hist = hist.then(step)
        return base, hist
    builders = {"join": BRepAlgoAPI_Fuse, "cut": BRepAlgoAPI_Cut}
    if op not in builders:
        raise KernelError("unknown boolean operation %r" % op)
    if part:
        from . import islands
        got = islands.boolean(base, tools, lambda piece: boolean_many_h(
            piece, tools, op, part=False))
        if got is not None:
            return got
    algo = builders[op]()
    arguments = TopTools_ListOfShape()
    arguments.Append(base)
    listed = TopTools_ListOfShape()
    for tool in tools:
        listed.Append(tool)
    algo.SetArguments(arguments)
    algo.SetTools(listed)
    algo.SetRunParallel(True)
    algo.SetFuzzyValue(1e-6)
    algo.SetNonDestructive(True)        # see boolean()
    algo.Build()
    if not algo.IsDone():
        raise KernelError("%s operation failed" % op)
    result = algo.Shape()
    if not is_valid(result) or not explore(result, TopAbs_SOLID):
        raise KernelError("%s removed all material" % op)
    healed, mended = mend_h(result)
    return healed, algo_history(algo).then(mended)


def point_on_face(face: TopoDS_Shape) -> Optional[Tuple[float, float, float]]:
    """A point that lies on a face's surface: the middle of its parameters.

    Not its centre of area, which for a ring or a curved face lies off it.
    """
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.BRepTools import BRepTools

    try:
        f = TopoDS.Face_s(face)
        u0, u1, v0, v1 = BRepTools.UVBounds_s(f)
        p = BRepAdaptor_Surface(f).Value((u0 + u1) / 2.0, (v0 + v1) / 2.0)
        return (p.X(), p.Y(), p.Z())
    except Exception:
        return None


def distance_to_point(shape: TopoDS_Shape, p: Sequence[float]) -> float:
    """How far a point is from a shape's nearest surface, edge or corner."""
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeVertex
    from OCP.BRepExtrema import BRepExtrema_DistShapeShape

    try:
        probe = BRepExtrema_DistShapeShape(
            BRepBuilderAPI_MakeVertex(pnt(p)).Vertex(), shape)
        if probe.IsDone():
            return probe.Value()
    except Exception:
        pass
    return float("inf")


def _cutting_face(shape: TopoDS_Shape, origin: Sequence[float],
                  normal: Sequence[float]) -> TopoDS_Face:
    """A square of the plane big enough to cross the whole shape."""
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace

    x0, y0, z0, x1, y1, z1 = bounding_box(shape)
    size = math.dist((x0, y0, z0), (x1, y1, z1)) * 2.0 + 10.0
    centre = ((x0 + x1) / 2.0, (y0 + y1) / 2.0, (z0 + z1) / 2.0)
    n = list(normal)
    # the shape's middle, dropped onto the plane, is where the square goes
    off = sum((centre[i] - origin[i]) * n[i] for i in range(3))
    foot = [centre[i] - off * n[i] for i in range(3)]
    plane = gp_Pln(pnt(foot), direction(normal))
    return BRepBuilderAPI_MakeFace(plane, -size, size, -size, size).Face()


def split_solid(shape: TopoDS_Shape, origin: Sequence[float],
                normal: Sequence[float]) -> List[TopoDS_Shape]:
    """The solids a plane cuts a shape into: the side the normal points to
    first.  One solid back means the plane missed it."""
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Splitter

    splitter = BRepAlgoAPI_Splitter()
    arguments = TopTools_ListOfShape()
    arguments.Append(shape)
    tools = TopTools_ListOfShape()
    tools.Append(_cutting_face(shape, origin, normal))
    splitter.SetArguments(arguments)
    splitter.SetTools(tools)
    splitter.SetRunParallel(True)
    splitter.SetNonDestructive(True)
    splitter.SetFuzzyValue(1e-6)
    splitter.Build()
    if not splitter.IsDone():
        raise KernelError("the split failed")
    pieces = explore(splitter.Shape(), TopAbs_SOLID)

    def side(piece):
        c = shape_centre(piece)
        return sum((c[i] - origin[i]) * normal[i] for i in range(3))

    return sorted(pieces, key=side, reverse=True)


# ------------------------------------------------------------ direct edit


def offset_faces(shape: TopoDS_Shape, faces: Sequence[TopoDS_Shape],
                 distance: float) -> TopoDS_Shape:
    """These faces pushed out of the solid by ``distance`` (in, when it is
    negative), every other face where it was: Inventor's Size, or a flat
    face moved along its normal.  Out of the solid is into a hole, so a
    hole's face pushed out makes the hole smaller."""
    return offset_faces_h(shape, faces, distance)[0]


def offset_faces_h(shape: TopoDS_Shape, faces: Sequence[TopoDS_Shape],
                   distance: float) -> Tuple[TopoDS_Shape, "History"]:
    """``offset_faces``, and what became of every face."""
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeSolid
    from OCP.BRepOffset import BRepOffset_MakeOffset, BRepOffset_Skin
    from OCP.GeomAbs import GeomAbs_Intersection

    maker = BRepOffset_MakeOffset()
    maker.Initialize(shape, 0.0, 1e-6, BRepOffset_Skin, False, False,
                     GeomAbs_Intersection, False, False)
    for face in faces:
        maker.SetOffsetOnFace(TopoDS.Face_s(face), float(distance))
    maker.MakeOffsetShape()
    if not maker.IsDone():
        raise KernelError("those faces cannot be moved that far")
    made = _solid_of(maker.Shape())
    if not explore(made, TopAbs_SOLID):
        # what comes back is the skin alone: a closed one is a solid still
        shells = explore(made, TopAbs_SHELL)
        if len(shells) == 1 and BRep_Tool.IsClosed_s(shells[0]):
            whole = BRepBuilderAPI_MakeSolid(TopoDS.Shell_s(shells[0]))
            if whole.IsDone():
                made = whole.Solid()
    out = check(made, "Direct Edit")

    def image(face):
        became = [f for f in maker.Modified(face)
                  if f.ShapeType() == TopAbs_FACE]
        became += [f for f in maker.Generated(face)
                   if f.ShapeType() == TopAbs_FACE]
        return became or [face]
    history = History(image=image)
    if not out.IsSame(made):
        history = history.then(remap_history(made, out))
    return out, history


def remove_faces(shape: TopoDS_Shape,
                 faces: Sequence[TopoDS_Shape]) -> TopoDS_Shape:
    """The solid with these faces taken away and the gap closed by the
    faces round it, as if the feature that made them was never there."""
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Defeaturing

    maker = BRepAlgoAPI_Defeaturing()
    maker.SetShape(shape)
    for face in faces:
        maker.AddFaceToRemove(face)
    maker.SetRunParallel(True)
    maker.Build()
    if not maker.IsDone() or maker.Shape().IsNull():
        raise KernelError("those faces cannot be taken away: the faces "
                          "round them do not close the gap")
    return check(_solid_of(maker.Shape()), "Direct Edit")


def move_faces(shape: TopoDS_Shape, faces: Sequence[TopoDS_Shape],
               place) -> TopoDS_Shape:
    """A hole, a pocket or a boss, the faces of it picked, moved by
    ``place`` (a function of a shape giving it moved): taken away, then
    put back where it is moved to."""
    plain = remove_faces(shape, faces)
    # what the faces were: material they held out (a hole) and material
    # they added (a boss), each moved and put back
    def left(a, b):
        """What of a is not in b; None when nothing is."""
        try:
            out = boolean(a, b, "cut")
        except KernelError:
            return None
        return out if is_valid(out) else None

    holes = left(plain, shape)
    bosses = left(shape, plain)
    if holes is None and bosses is None:
        raise KernelError("those faces make nothing that can be moved")
    out = plain
    if holes is not None and volume(holes) > 1e-9:
        out = boolean(out, place(holes), "cut")
    if bosses is not None and volume(bosses) > 1e-9:
        out = boolean(out, place(bosses), "join")
    return check(_solid_of(out), "Direct Edit")


def face_normal(face) -> Optional[Tuple[float, float, float]]:
    """A flat face's normal, out of the solid; None for a curved one."""
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.GeomAbs import GeomAbs_SurfaceType
    from OCP.TopAbs import TopAbs_REVERSED
    f = TopoDS.Face_s(face)
    surface = BRepAdaptor_Surface(f)
    if surface.GetType() != GeomAbs_SurfaceType.GeomAbs_Plane:
        return None
    position = surface.Plane().Position()
    d = position.Direction()
    n = (d.X(), d.Y(), d.Z())
    # a mirrored plane's frame is left-handed, and its surface's normal
    # is the other way from its axis
    if not position.Direct():
        n = (-n[0], -n[1], -n[2])
    if f.Orientation() == TopAbs_REVERSED:
        n = (-n[0], -n[1], -n[2])
    return n


def _solid_of(shape: TopoDS_Shape) -> TopoDS_Shape:
    """A result with one solid in it as that solid."""
    solids = explore(shape, TopAbs_SOLID)
    return solids[0] if len(solids) == 1 else shape


def split_faces(shape: TopoDS_Shape, faces: Sequence[TopoDS_Shape],
                origin: Sequence[float], normal: Sequence[float],
                surface: Optional[TopoDS_Shape] = None
                ) -> Tuple[TopoDS_Shape, int]:
    """The shape with these faces split where the plane crosses them, or
    ``surface`` when there is one, and how many lines were cut.  The solid
    itself is one piece still."""
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Section
    from OCP.BRepFeat import BRepFeat_SplitShape
    from OCP.TopTools import TopTools_SequenceOfShape

    if not faces:
        return shape, 0
    plane = surface if surface is not None else gp_Pln(
        pnt(origin), direction(normal))
    section = BRepAlgoAPI_Section(compound(list(faces)), plane, False)
    section.ComputePCurveOn1(True)
    section.Approximation(True)
    section.Build()
    if not section.IsDone():
        raise KernelError("the surface could not be crossed with the faces"
                          if surface is not None else
                          "the plane could not be crossed with the faces")
    cuts = explore(section.Shape(), TopAbs_EDGE)
    if not cuts:
        return shape, 0
    # handed over all together: OCCT then finds each line's face itself,
    # and a line ending where two faces meet splits both consistently
    edges_in = TopTools_SequenceOfShape()
    for edge in cuts:
        edges_in.Append(edge)
    splitter = BRepFeat_SplitShape(shape)
    if not splitter.Add(edges_in):
        raise KernelError("the split lines do not lie on the faces")
    splitter.Build()
    if not splitter.IsDone() or not is_valid(splitter.Shape()):
        raise KernelError("the faces could not be split")
    return splitter.Shape(), len(cuts)


def distance_between(a: TopoDS_Shape, b: TopoDS_Shape) -> float:
    """How far apart two shapes are at their nearest; 0 where they touch."""
    from OCP.BRepExtrema import BRepExtrema_DistShapeShape

    try:
        probe = BRepExtrema_DistShapeShape(a, b)
        if probe.IsDone():
            return probe.Value()
    except Exception:
        pass
    return float("inf")


def depth_range(shape: TopoDS_Shape, origin: Sequence[float],
                direction: Sequence[float]) -> Tuple[float, float]:
    """How far along a direction from a point a shape's corners reach, the
    nearest and the farthest."""
    from OCP.BRep import BRep_Tool

    depths = []
    for vertex in vertices(shape):
        p = BRep_Tool.Pnt_s(TopoDS.Vertex_s(vertex))
        depths.append((p.X() - origin[0]) * direction[0]
                      + (p.Y() - origin[1]) * direction[1]
                      + (p.Z() - origin[2]) * direction[2])
    if not depths:
        return 0.0, 0.0
    return min(depths), max(depths)


def turn_range(shape: TopoDS_Shape, origin: Sequence[float],
               axis: Sequence[float], start: Sequence[float]
               ) -> Tuple[float, float]:
    """How far round an axis a shape's edges reach, in degrees from the
    half plane that ``start`` points along, the least and the most."""
    from OCP.BRepAdaptor import BRepAdaptor_Curve
    d = _unit3(axis)
    along = sum(start[i] * d[i] for i in range(3))
    u = _unit3([start[i] - along * d[i] for i in range(3)])
    v = [d[1] * u[2] - d[2] * u[1], d[2] * u[0] - d[0] * u[2],
         d[0] * u[1] - d[1] * u[0]]
    found = []
    for edge in edges(shape):
        curve = BRepAdaptor_Curve(edge)
        a, b = curve.FirstParameter(), curve.LastParameter()
        for i in range(17):
            p = curve.Value(a + (b - a) * i / 16.0)
            r = (p.X() - origin[0], p.Y() - origin[1], p.Z() - origin[2])
            x = sum(r[k] * u[k] for k in range(3))
            y = sum(r[k] * v[k] for k in range(3))
            if math.hypot(x, y) < 1e-5:
                continue            # on the axis it is at every angle
            angle = math.degrees(math.atan2(y, x)) % 360.0
            found.append(0.0 if angle > 360.0 - 1e-3 else angle)
    return (min(found), max(found)) if found else (0.0, 0.0)


def disc(centre: Sequence[float], normal: Sequence[float],
         radius: float) -> TopoDS_Face:
    """A flat round face."""
    from OCP.gp import gp_Ax2, gp_Circ
    ring = BRepBuilderAPI_MakeEdge(gp_Circ(
        gp_Ax2(pnt(centre), direction(normal)), float(radius))).Edge()
    return BRepBuilderAPI_MakeFace(
        BRepBuilderAPI_MakeWire(ring).Wire(), True).Face()


def reach_along(shape: TopoDS_Shape, origin: Sequence[float],
                way: Sequence[float]) -> Tuple[float, float]:
    """(its nearest end, how deep it is where it is shallowest) for a bore
    from a point along a direction: of the edges round its floor."""
    from OCP.BRepAdaptor import BRepAdaptor_Curve
    d = _unit3(way)
    depths = []
    for edge in edges(shape):
        curve = BRepAdaptor_Curve(edge)
        a, b = curve.FirstParameter(), curve.LastParameter()
        depths.append([sum((q - o) * c for q, o, c in zip(
            (p.X(), p.Y(), p.Z()), origin, d)) for p in (
                curve.Value(a + (b - a) * i / 16.0) for i in range(17))])
    every = [x for run in depths for x in run]
    floor = [x for run in depths for x in run if min(run) > 1e-6]
    return min(every, default=0.0), min(floor, default=max(
        every, default=0.0))


def split_pieces(shape: TopoDS_Shape, tools: Sequence[TopoDS_Shape]
                 ) -> List[TopoDS_Shape]:
    """The solids a shape falls into when faces cut it.  A face that does
    not reach right across leaves it in one piece."""
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Splitter

    splitter = BRepAlgoAPI_Splitter()
    arguments = TopTools_ListOfShape()
    arguments.Append(shape)
    cutters = TopTools_ListOfShape()
    for tool in tools:
        cutters.Append(tool)
    splitter.SetArguments(arguments)
    splitter.SetTools(cutters)
    splitter.SetNonDestructive(True)
    splitter.SetFuzzyValue(1e-6)
    splitter.Build()
    if not splitter.IsDone():
        raise KernelError("the split failed")
    return explore(splitter.Shape(), TopAbs_SOLID)


def plane_face(around: TopoDS_Shape, origin: Sequence[float],
               normal: Sequence[float]) -> TopoDS_Face:
    """A square of a plane big enough to cross the whole of a shape."""
    return _cutting_face(around, origin, normal)


def extended_face(face: TopoDS_Shape, size: float) -> TopoDS_Face:
    """A face's surface run out well past its edges: Inventor's Extend Face.

    A flat face becomes a square of its plane, ``size`` each way of its
    middle; a cylinder or a cone goes all the way round and ``size`` along
    its axis; a surface with edges of its own, a sphere or a spline, is all
    of itself there is.
    """
    from OCP.BRep import BRep_Tool
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.GeomAbs import GeomAbs_SurfaceType

    face = TopoDS.Face_s(face)
    surface = BRepAdaptor_Surface(face)
    if surface.GetType() == GeomAbs_SurfaceType.GeomAbs_Plane:
        axis = surface.Plane().Axis().Direction()
        plane = gp_Pln(pnt(shape_centre(face)), axis)
        return BRepBuilderAPI_MakeFace(plane, -size, size, -size,
                                       size).Face()
    geom = BRep_Tool.Surface_s(face)
    u0, u1, v0, v1 = geom.Bounds()

    def clamp(x):
        return max(-size, min(size, x))

    made = BRepBuilderAPI_MakeFace(geom, clamp(u0), clamp(u1), clamp(v0),
                                   clamp(v1), 1e-6)
    if not made.IsDone():
        raise KernelError("the face could not be run out")
    return made.Face()


def _walk(wire: TopoDS_Shape) -> List[TopoDS_Shape]:
    """A wire's edges in the order it runs through them."""
    from OCP.BRepTools import BRepTools_WireExplorer

    out = []
    walker = BRepTools_WireExplorer(TopoDS.Wire_s(wire))
    while walker.More():
        out.append(walker.Current())
        walker.Next()
    return out


def _point_and_tangent(edge: TopoDS_Shape, where: str):
    """A point of an edge, "start", "end" or "middle" as the wire runs it,
    and the way the wire runs there."""
    from OCP.BRepAdaptor import BRepAdaptor_Curve
    from OCP.TopAbs import TopAbs_REVERSED

    curve = BRepAdaptor_Curve(TopoDS.Edge_s(edge))
    first, last = curve.FirstParameter(), curve.LastParameter()
    backwards = edge.Orientation() == TopAbs_REVERSED
    if where == "middle":
        u = (first + last) / 2.0
    elif where == "start":
        u = last if backwards else first
    else:
        u = first if backwards else last
    p, v = gp_Pnt(), gp_Vec()
    curve.D1(u, p, v)
    t = [v.X(), v.Y(), v.Z()]
    if backwards:
        t = [-c for c in t]
    size = math.sqrt(sum(c * c for c in t)) or 1.0
    return (p.X(), p.Y(), p.Z()), tuple(c / size for c in t)


def match_region(wire: TopoDS_Shape, origin: Sequence[float],
                 normal: Sequence[float], around: TopoDS_Shape,
                 flip: bool) -> Tuple[TopoDS_Face, TopoDS_Face]:
    """Match Shape's profile: the sketch plane on one side of an open
    profile whose ends run straight on until they are clear of the part.

    Returns that region and the square of the plane it was cut from.  The
    side is the left of the profile as it runs, or the right with ``flip``.
    """
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Splitter

    square = _cutting_face(compound([around, wire]), origin, normal)
    x0, y0, z0, x1, y1, z1 = bounding_box(square)
    size = math.dist((x0, y0, z0), (x1, y1, z1))
    ordered = _walk(wire)
    if not ordered:
        raise KernelError("the open profile has no curves")
    cutters = TopTools_ListOfShape()
    for edge in ordered:
        cutters.Append(edge)
    for edge, where, outward in ((ordered[0], "start", -1.0),
                                 (ordered[-1], "end", 1.0)):
        point, tangent = _point_and_tangent(edge, where)
        far = [point[i] + outward * tangent[i] * size for i in range(3)]
        cutters.Append(BRepBuilderAPI_MakeEdge(pnt(point), pnt(far)).Edge())
    splitter = BRepAlgoAPI_Splitter()
    arguments = TopTools_ListOfShape()
    arguments.Append(square)
    splitter.SetArguments(arguments)
    splitter.SetTools(cutters)
    splitter.SetFuzzyValue(1e-6)
    splitter.Build()
    if not splitter.IsDone():
        raise KernelError("the open profile could not divide the plane")
    pieces = explore(splitter.Shape(), TopAbs_FACE)
    if len(pieces) < 2:
        raise KernelError("the open profile does not divide the part in two")
    # a step off the middle of the first curve, square to it, says which
    point, tangent = _point_and_tangent(ordered[0], "middle")
    left = [normal[1] * tangent[2] - normal[2] * tangent[1],
            normal[2] * tangent[0] - normal[0] * tangent[2],
            normal[0] * tangent[1] - normal[1] * tangent[0]]
    step = max(1e-3, size * 1e-5) * (-1.0 if flip else 1.0)
    probe = [point[i] + left[i] * step for i in range(3)]
    region = min(pieces, key=lambda f: distance_to_point(f, probe))
    return TopoDS.Face_s(region), square


def walls(face: TopoDS_Shape, normal: Sequence[float],
          reach: float) -> TopoDS_Shape:
    """A face's outline run out both ways along a normal: the sides of a
    box with no top or bottom, for telling what reaches its edge."""
    from OCP.BRepTools import BRepTools

    outline = BRepTools.OuterWire_s(TopoDS.Face_s(face))
    start = translate(outline, [-normal[i] * reach for i in range(3)])
    made = BRepPrimAPI_MakePrism(
        start, vec([normal[i] * 2.0 * reach for i in range(3)]))
    if not made.IsDone():
        raise KernelError("the outline could not be run out")
    return made.Shape()


def edges_along(shape: TopoDS_Shape, guides: Sequence[TopoDS_Shape],
                tol: float = 1e-3) -> List[TopoDS_Edge]:
    """The edges of a shape that lie along some guide edges.

    How a fillet is repeated on a copy: the edges it rounded are moved to
    where the copy is, and the copy's own edges found under them.  Found
    by where they run rather than by matching one to one, because a copy
    can come out split differently, a rim crossing a cylinder's seam in
    one place and not in another.
    """
    from OCP.BRepAdaptor import BRepAdaptor_Curve
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeVertex
    from OCP.BRepExtrema import BRepExtrema_DistShapeShape

    if not guides:
        return []
    guide = compound(list(guides))
    gx0, gy0, gz0, gx1, gy1, gz1 = bounding_box(guide)
    out: List[TopoDS_Edge] = []
    for edge in edges(shape):
        try:
            x0, y0, z0, x1, y1, z1 = bounding_box(edge)
        except Exception:
            continue
        if (x1 < gx0 - tol or x0 > gx1 + tol or y1 < gy0 - tol
                or y0 > gy1 + tol or z1 < gz0 - tol or z0 > gz1 + tol):
            continue
        try:
            curve = BRepAdaptor_Curve(TopoDS.Edge_s(edge))
            first, last = curve.FirstParameter(), curve.LastParameter()
        except Exception:
            continue
        along = True
        for t in (0.0, 0.25, 0.5, 0.75, 1.0):
            point = curve.Value(first + (last - first) * t)
            probe = BRepExtrema_DistShapeShape(
                BRepBuilderAPI_MakeVertex(point).Vertex(), guide)
            if not probe.IsDone() or probe.Value() > tol:
                along = False
                break
        if along:
            out.append(TopoDS.Edge_s(edge))
    return out


def half_box(origin: Sequence[float], normal: Sequence[float],
             keep: Sequence[float], size: float) -> TopoDS_Shape:
    """A big block standing on a plane, on the side ``keep`` is on.

    What a trim to a plane intersects with.  A real half-space would do the
    same job, but an infinite solid is where booleans go to misbehave, and
    a block bigger than anything it meets is indistinguishable from one.
    """
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace

    side = sum(normal[i] * (keep[i] - origin[i]) for i in range(3))
    towards = list(normal) if side >= 0 else [-c for c in normal]
    # centre the block's footprint under the point being kept
    foot = [keep[i] - side * normal[i] for i in range(3)]
    plane = gp_Pln(pnt(foot), direction(normal))
    face = BRepBuilderAPI_MakeFace(plane, -size, size, -size, size).Face()
    return extrude(face, towards, size, 0.0)


def is_seam(edge: TopoDS_Shape) -> bool:
    """Whether an edge is a join nobody would call an edge.

    A cylinder's side is one face wrapped round, and where it meets itself
    there is an edge OCCT needs and a person does not: there is no corner
    there to see or to fillet.  OCCT marks such an edge as smooth to any
    order, which is the test, so a seam left between two pieces of the same
    surface that a boolean did not merge is caught too.  A tangent edge, a
    fillet running into a flat, is only smooth to the first order and stays
    an edge, as it does in Inventor.
    """
    from OCP.GeomAbs import GeomAbs_Shape
    try:
        smooth = BRep_Tool.MaxContinuity_s(TopoDS.Edge_s(edge))
        return smooth.value > GeomAbs_Shape.GeomAbs_C2.value
    except Exception:
        return False


def mark_seams(shape: Optional[TopoDS_Shape]) -> None:
    """Make sure every seam on a shape is marked as one.

    The bodies built here come out marked; one read from a STEP file often
    does not, and an unmarked seam is drawn down the side of every cylinder,
    can be picked like a corner and turns up in the drawings.  Only the
    edges a closed face meets itself along are looked at, so this costs
    little even on a big import, and marking an edge twice does nothing.
    """
    if shape is None or shape.IsNull():
        return
    from OCP.BRepLib import BRepLib
    from OCP.GeomAbs import GeomAbs_Shape

    loose = TopTools_ListOfShape()
    found = False
    builder = None
    faces_of = TopExp_Explorer(shape, TopAbs_FACE)
    while faces_of.More():
        face = TopoDS.Face_s(faces_of.Current())
        faces_of.Next()
        try:
            surface = BRep_Tool.Surface_s(face)
            if not (surface.IsUClosed() or surface.IsVClosed()):
                continue
        except Exception:
            continue
        edges_of = TopExp_Explorer(face, TopAbs_EDGE)
        while edges_of.More():
            edge = TopoDS.Edge_s(edges_of.Current())
            edges_of.Next()
            if not BRep_Tool.IsClosed_s(edge, face):
                continue
            smooth = BRep_Tool.MaxContinuity_s(edge)
            if smooth == GeomAbs_Shape.GeomAbs_C0:
                loose.Append(edge)
                found = True
            elif smooth.value <= GeomAbs_Shape.GeomAbs_C2.value:
                # A face closing on itself: a fillet round a hole in a
                # cylinder is a freeform surface whose seam OCCT reports
                # as only tangent, so it was drawn as a line across the
                # fillet and could be picked.  It is the same surface on
                # both sides, so it is as smooth as the surface is.
                from OCP.BRep import BRep_Builder
                builder = builder or BRep_Builder()
                try:
                    builder.Continuity(edge, face, face,
                                       GeomAbs_Shape.GeomAbs_CN)
                except Exception:
                    pass
    if found:
        try:
            BRepLib.EncodeRegularity_s(shape, loose, 1e-10)
        except Exception:
            pass


def unify(shape: TopoDS_Shape) -> TopoDS_Shape:
    return unify_h(shape)[0]


def unify_h(shape: TopoDS_Shape) -> Tuple[TopoDS_Shape, History]:
    """Merge faces that lie in the same surface, and edges in the same curve.

    A boolean leaves its seams behind: fuse a boss onto a plate at the same
    height and the top comes back as two coplanar faces with a line between
    them.  The line is real topology, not a drawing artefact - it splits the
    face you want to sketch on and it exports to DXF.  Inventor merges them,
    so this does too.

    Failure is not an error.  A shape that will not unify is returned as it
    was, because a visible seam is a much smaller problem than a rebuild
    that stops.
    """
    if not is_valid(shape):
        return shape, History.identity()
    solid = bool(explore(shape, TopAbs_SOLID))
    try:
        before = _quick_size(shape, solid)
        tool = ShapeUpgrade_UnifySameDomain(shape, True, True, False)
        tool.SetSafeInputMode(True)
        tool.Build()
        result = tool.Shape()
    except Exception:
        return shape, History.identity()
    if not is_valid(result):
        return shape, History.identity()
    if solid and not explore(result, TopAbs_SOLID):
        return shape, History.identity()
    try:
        # a unify that changed the size has done something other than tidy
        # the topology, and is not to be trusted
        after = _quick_size(result, solid)
        if abs(after - before) > max(1e-6, abs(before) * 1e-9):
            return shape, History.identity()
    except Exception:
        return shape, History.identity()

    def image(face):
        record = tool.History()
        if record.IsRemoved(face):
            return []
        merged = _list(record.Modified(face))
        return merged if merged else [face]

    return result, History(image=image)


# A body made of at least this many separate solids is combined with a tool
# one neighbourhood at a time.  Below it, splitting costs more than it saves.
LOCAL_SOLIDS = 8


# Boxes of solids already measured.  A body of three hundred solids is
# combined with tool after tool, and all but a few of its solids are the
# same objects every time; measuring them again was a sixth of a cut.
_BOXES: "OrderedDict[int, Tuple[TopoDS_Shape, Tuple]]" = OrderedDict()
_BOXES_KEEP = 8192


def _box_of(shape: TopoDS_Shape):
    key = hash(shape)
    held = _BOXES.get(key)
    if held is not None and held[0].IsEqual(shape):
        return held[1]
    box = bounding_box(shape)
    _BOXES[key] = (shape, box)
    while len(_BOXES) > _BOXES_KEEP:
        _BOXES.popitem(last=False)
    return box


def pieces(shape: Optional[TopoDS_Shape]) -> List[TopoDS_Shape]:
    """A shape's separate pieces: compounds opened up, down to what is in them."""
    out: List[TopoDS_Shape] = []
    if shape is None or shape.IsNull():
        return out
    if shape.ShapeType() != TopAbs_COMPOUND:
        return [shape]
    pending = [shape]
    while pending:
        here = pending.pop(0)
        children = TopoDS_Iterator(here)
        while children.More():
            child = children.Value()
            if child.ShapeType() == TopAbs_COMPOUND:
                pending.append(child)
            else:
                out.append(child)
            children.Next()
    return out


def _boxes_meet(a, b, margin: float) -> bool:
    return not (a[3] + margin < b[0] or b[3] + margin < a[0]
                or a[4] + margin < b[1] or b[4] + margin < a[1]
                or a[5] + margin < b[2] or b[5] + margin < a[2])


def combine(base: TopoDS_Shape, tool: TopoDS_Shape, op: str) -> TopoDS_Shape:
    return combine_h(base, tool, op)[0]


def _boolean_unified(base, tool, op) -> Tuple[TopoDS_Shape, History]:
    """A boolean and a tidy-up, on as much of the base as the tool reaches
    where the base is a plate full of holes or studs (`islands`)."""
    if op in ("cut", "join") and is_valid(base) and is_valid(tool):
        from . import islands
        got = islands.boolean(base, [tool],
                              lambda part: _whole_unified(part, tool, op))
        if got is not None:
            return got
    return _whole_unified(base, tool, op)


def _whole_unified(base, tool, op) -> Tuple[TopoDS_Shape, History]:
    done, hist = boolean_h(base, tool, op)
    tidy, merged = unify_h(done)
    return tidy, hist.then(merged)


def combine_h(base: TopoDS_Shape, tool: TopoDS_Shape, op: str
              ) -> Tuple[TopoDS_Shape, History]:
    """A boolean and a tidy-up, touching only what the tool can reach.

    An imported model is often one body of hundreds of solids, and a hole
    drilled through it meets three of them. Handing the whole body to the
    boolean meant intersecting, repairing, merging faces and measuring the
    volume of all of them: twenty seconds on a 300 solid Inventor export,
    for a hole. The solids whose boxes the tool does not reach cannot be
    changed by it, so they are left exactly as they were, meshes and all,
    and only the neighbourhood goes through the boolean.
    """
    if not is_valid(base) or not is_valid(tool):
        return _boolean_unified(base, tool, op)
    parts = explore(base, TopAbs_SOLID)
    if len(parts) < LOCAL_SOLIDS:
        return _boolean_unified(base, tool, op)

    reach = bounding_box(tool)
    size = max(reach[3] - reach[0], reach[4] - reach[1], reach[5] - reach[2])
    margin = max(1e-3, size * 1e-6)
    near, far = [], []
    for part in parts:
        (near if _boxes_meet(_box_of(part), reach, margin)
         else far).append(part)
    if not far:
        return _boolean_unified(base, tool, op)

    if not near:
        # the tool meets nothing: a cut changes nothing, a join adds the
        # tool beside the rest, and an intersection leaves nothing at all
        if op == "cut":
            return base, History.identity()
        if op == "join":
            return compound(far + [tool]), History.identity()
        raise KernelError("intersect removed all material")

    neighbourhood = near[0] if len(near) == 1 else compound(near)
    try:
        changed, hist = _boolean_unified(neighbourhood, tool, op)
    except KernelError as exc:
        if op == "cut" and "removed all material" in str(exc):
            # the cut took the whole neighbourhood away, not the whole body
            return compound(far), History.identity()
        raise
    if op == "intersect":
        return changed, hist
    return compound(far + explore(changed, TopAbs_SOLID)), hist


def fuse_all(shapes: Sequence[TopoDS_Shape]) -> Optional[TopoDS_Shape]:
    """Fuse a list into one shape, merging anything that touches.

    Pieces that do not touch stay separate inside the result, which is what
    lets one extrude cover several islands of a sketch.
    """
    live = [s for s in shapes if is_valid(s)]
    if not live:
        return None
    if len(live) == 1:
        return live[0]

    arguments = TopTools_ListOfShape()
    arguments.Append(live[0])
    tools = TopTools_ListOfShape()
    for shape in live[1:]:
        tools.Append(shape)

    try:
        algo = BRepAlgoAPI_Fuse()
        algo.SetArguments(arguments)
        algo.SetTools(tools)
        algo.SetRunParallel(True)
        algo.SetFuzzyValue(1e-6)
        algo.SetNonDestructive(True)
        algo.Build()
        if algo.IsDone() and is_valid(algo.Shape()):
            return algo.Shape()
    except Exception:
        pass
    return compound(live)


# sizes already searched for, so a part that keeps its failed fillet does
# not search again at every rebuild
_FITS: Dict[tuple, Tuple[Any, Tuple[Optional[float], bool]]] = {}


def largest_that_fits(attempt, wanted: float, key: tuple = (), held=None,
                      seconds: float = 2.0) -> Tuple[Optional[float], bool]:
    """The largest size, rounded down to one that can be typed, for which
    ``attempt(size)`` works; None when not even a tiny one does, so size is
    not what is wrong. ``key`` remembers the answer for the shape ``held``.
    With it, whether that is the largest: a search that ran out of time has
    found one that fits, and no more than that."""
    import time
    if key and key in _FITS and _FITS[key][0].IsSame(held):
        return _FITS[key][1]

    def works(size) -> bool:
        try:
            attempt(size)
            return True
        except Exception:                               # noqa: BLE001
            return False
    until = time.monotonic() + seconds
    low, high = wanted * 0.01, float(wanted)
    found: Optional[float] = None
    sure = True
    if works(low):
        while high - low > high * 2e-3 and time.monotonic() < until:
            middle = (low + high) / 2.0
            if works(middle):
                low = middle
            else:
                high = middle
        sure = high - low <= high * 2e-3
        # 7.4963 is offered as 7.4 or 7.49, whichever is near enough
        step = 10.0 ** (math.floor(math.log10(low)) - 1)
        for each in (step, step / 10.0, step / 100.0):
            # the search stops a hair short of 20, which itself works
            size = round(math.ceil(low / each - 1e-9) * each, 6)
            if size < wanted and size <= high * 1.005 and works(size):
                found = size
                break
            size = round(math.floor(low / each + 1e-9) * each, 6)
            if size >= low * 0.98 and works(size):
                found = size
                break
        else:
            found = low
    if key:
        if len(_FITS) > 60:
            _FITS.clear()
        _FITS[key] = (held, (found, sure))
    return found, sure


def _still_a_body(before, after) -> bool:
    """A round or a chamfer leaves a solid a solid, and never reaches out
    of the box it was in. OCCT, asked for rounds that meet, may answer with
    loose faces that call themselves done."""
    if len(explore(after, TopAbs_SOLID)) < len(explore(before, TopAbs_SOLID)):
        return False
    # the quick box reaches past a curved face, so only the tight one
    # may turn a result down
    for box in (bounding_box, exact_bounding_box):
        a, b = box(before), box(after)
        room = 1e-3 + 1e-3 * max(a[i + 3] - a[i] for i in range(3))
        if all(b[i] >= a[i] - room and b[i + 3] <= a[i + 3] + room
               for i in range(3)):
            return True
    return False


def _edges_key(kind: str, shape, edge_list, *rest) -> tuple:
    return (kind, hash(shape), tuple(sorted(hash(e) for e in edge_list))) + rest


def fillet(shape: TopoDS_Shape, edge_list: Sequence[TopoDS_Edge],
           radius: float) -> TopoDS_Shape:
    return fillet_h(shape, edge_list, radius)[0]


def edge_ends(edge: TopoDS_Shape):
    """Where an edge starts and where it ends, the way it is walked."""
    from OCP.BRepAdaptor import BRepAdaptor_Curve
    c = BRepAdaptor_Curve(TopoDS.Edge_s(edge))
    ends = [c.Value(c.FirstParameter()), c.Value(c.LastParameter())]
    return [(p.X(), p.Y(), p.Z()) for p in ends]


def edge_middle(edge: TopoDS_Shape) -> Tuple[float, float, float]:
    """The point half way along an edge."""
    from OCP.BRepAdaptor import BRepAdaptor_Curve
    c = BRepAdaptor_Curve(TopoDS.Edge_s(edge))
    p = c.Value((c.FirstParameter() + c.LastParameter()) / 2.0)
    return (p.X(), p.Y(), p.Z())


def fillet_h(shape: TopoDS_Shape, edge_list: Sequence[TopoDS_Edge],
             radius: float, radius2: Optional[float] = None,
             search: bool = True, part: bool = True
             ) -> Tuple[TopoDS_Shape, History]:
    """``fillet``; ``generated(edge)`` is the round that edge became. With
    ``radius2`` the round runs from ``radius`` at each edge's start to
    ``radius2`` at its end (a variable fillet)."""
    if radius <= 0:
        raise KernelError("fillet radius must be positive")
    if not edge_list:
        raise KernelError("no edges selected for fillet")
    if part:
        from . import islands
        got = islands.rounded(shape, edge_list, lambda piece, some, _at, _f:
                              fillet_h(piece, some, radius, radius2, False,
                                       False))
        if got is not None:
            return got
    # A radius that is exactly half a wall, rounding both of its edges, is
    # a full round: the two fillets meet in a line with nothing flat left
    # between them.  OCCT will not build two surfaces that touch along an
    # edge it then has to make, and refuses outright.  A hair less leaves
    # a band too thin to see or measure, which is the full round anyone
    # asking for one wants, so that is tried before giving up.
    for shrink in (0.0, 1e-5, 1e-4, 1e-3):
        size = float(radius) * (1.0 - shrink)
        mk = BRepFilletAPI_MakeFillet(shape)
        for e in edge_list:
            if radius2 is not None and radius2 > 0:
                mk.Add(size, float(radius2) * (1.0 - shrink), e)
            else:
                mk.Add(size, e)
        try:
            mk.Build()
        except Exception:
            continue
        if mk.IsDone() and is_valid(mk.Shape()):
            done, healed = check_h(mk.Shape(), "Fillet")
            if _still_a_body(shape, done):
                return done, algo_history(mk).then(healed)
    failed = KernelError("fillet failed - radius %.3f is probably too large"
                         % radius)
    if search and radius2 is None:
        failed.largest, failed.largest_sure = largest_that_fits(
            lambda r: fillet_h(shape, edge_list, r, search=False), radius,
            _edges_key("fillet", shape, edge_list, round(radius, 9)), shape)
        if failed.largest is None:
            failed = KernelError("fillet failed - not for its radius, %s"
                                 % _which_will_not(
                                     edge_list, radius * 0.01, "round",
                                     lambda e, r: fillet_h(
                                         shape, [e], r, search=False)))
    raise failed


def _which_will_not(edge_list, size: float, what: str, attempt,
                    seconds: float = 2.0) -> str:
    """Which edges take no round or chamfer however small, in words."""
    import time
    until = time.monotonic() + seconds
    bad, asked = [], 0
    for e in edge_list:
        if time.monotonic() > until:
            break
        asked += 1
        try:
            attempt(e, size)
        except Exception:                               # noqa: BLE001
            bad.append(e)
    text = "%.3g fails too. " % size
    if not bad:
        if asked < len(edge_list):
            return text + "Try the edges a few at a time"
        return text + "Each edge takes a %s by itself, but not all " \
            "together: use two features" % what

    def said(e) -> str:
        return " to ".join("(%s)" % ", ".join(
            "%g" % round(c, 2) for c in p) for p in edge_ends(e))
    return text + "%s no %s at any size: %s%s" % (
        "This edge takes" if len(bad) == 1 else "These edges take", what,
        "; ".join(said(e) for e in bad[:4]),
        "" if len(bad) <= 4 else " and %d more" % (len(bad) - 4))


def chamfer(shape: TopoDS_Shape, edge_list: Sequence[TopoDS_Edge],
            distance: float) -> TopoDS_Shape:
    return chamfer_h(shape, edge_list, distance)[0]


def _face_of(shape: TopoDS_Shape, edge: TopoDS_Edge):
    """The first face of ``shape`` that has ``edge``: the face a chamfer's
    first distance, or its angle, is measured on."""
    from OCP.TopTools import TopTools_IndexedDataMapOfShapeListOfShape
    from OCP.TopoDS import TopoDS
    faces_by_edge = TopTools_IndexedDataMapOfShapeListOfShape()
    TopExp.MapShapesAndAncestors_s(shape, TopAbs_EDGE, TopAbs_FACE,
                                   faces_by_edge)
    if not faces_by_edge.Contains(edge):
        return None
    found = faces_by_edge.FindFromKey(edge)
    return TopoDS.Face_s(found.First()) if found.Size() else None


def measured_face(shape: TopoDS_Shape, edge: TopoDS_Edge, flip: bool = False):
    """The face a chamfer's first distance or its angle is measured on."""
    beside = faces_beside(shape, edge)
    return None if not beside else beside[-1 if flip else 0]


def faces_beside(shape: TopoDS_Shape, edge: TopoDS_Shape) -> List[TopoDS_Face]:
    from OCP.TopTools import TopTools_IndexedDataMapOfShapeListOfShape
    by_edge = TopTools_IndexedDataMapOfShapeListOfShape()
    TopExp.MapShapesAndAncestors_s(shape, TopAbs_EDGE, TopAbs_FACE, by_edge)
    if not by_edge.Contains(edge):
        return []
    return [TopoDS.Face_s(f) for f in _list(by_edge.FindFromKey(edge))]


def chamfer_h(shape: TopoDS_Shape, edge_list: Sequence[TopoDS_Edge],
              distance: float, distance2: Optional[float] = None,
              angle: Optional[float] = None, flip: bool = False,
              search: bool = True, beside: Optional[Sequence[Any]] = None,
              part: bool = True) -> Tuple[TopoDS_Shape, History]:
    """Equal chamfer by ``distance``; or two distances (``distance2``), or a
    distance and an ``angle`` in degrees, measured from one of the faces
    beside each edge (``flip`` takes the other)."""
    if distance <= 0:
        raise KernelError("chamfer distance must be positive")
    if not edge_list:
        raise KernelError("no edges selected for chamfer")
    # a chamfer exactly half a wall wide, on both its edges, leaves nothing
    # flat between them: as for a fillet, a hair less is tried before giving
    # up, too thin a band to see or measure
    if search and distance2 is None and angle is None:
        for shrink in (0.0, 1e-5, 1e-4, 1e-3):
            try:
                return chamfer_h(shape, edge_list, distance * (1.0 - shrink),
                                 search=False, part=part)
            except KernelError:
                continue
    # which face a size is measured on is asked of the whole body
    if part and (beside or (distance2 is None and angle is None)):
        from . import islands
        got = islands.rounded(shape, edge_list, lambda piece, some, at, flat:
                              chamfer_h(piece, some, distance, distance2,
                                        angle, flip, False,
                                        [flat(beside[n]) for n in at]
                                        if beside else None, False))
        if got is not None:
            return got
    mk = BRepFilletAPI_MakeChamfer(shape)
    for number, e in enumerate(edge_list):
        if distance2 is None and angle is None:
            mk.Add(float(distance), e)
            continue
        face = beside[number] if beside else measured_face(shape, e, flip)
        if face is None:
            raise KernelError("a chamfer edge has no face beside it")
        if angle is not None:
            if not 0 < angle < 90:
                raise KernelError("a chamfer angle is between 0 and 90 "
                                  "degrees")
            mk.AddDA(float(distance), math.radians(float(angle)), e, face)
        else:
            if distance2 <= 0:
                raise KernelError("chamfer distances must be positive")
            mk.Add(float(distance), float(distance2), e, face)
    try:
        mk.Build()
        done = mk.IsDone()
    except Exception:                                   # noqa: BLE001
        done = False

    def too_large() -> KernelError:
        failed = KernelError("chamfer failed - distance %.3f is probably too "
                             "large" % distance)
        if search and distance2 is None:
            failed.largest, failed.largest_sure = largest_that_fits(
                lambda d: chamfer_h(shape, edge_list, d, None, angle, flip,
                                    False), distance,
                _edges_key("chamfer", shape, edge_list, round(distance, 9),
                           angle, flip), shape)
            if failed.largest is None:
                failed = KernelError(
                    "chamfer failed - not for its distance, %s"
                    % _which_will_not(
                        edge_list, distance * 0.01, "chamfer",
                        lambda e, d: chamfer_h(shape, [e], d, None, angle,
                                               flip, False)))
        return failed
    if not done:
        raise too_large()
    done, healed = check_h(mk.Shape(), "Chamfer")
    if not _still_a_body(shape, done):
        raise too_large()
    return done, algo_history(mk).then(healed)


def shell_out(shape: TopoDS_Shape, open_faces: Sequence[TopoDS_Face],
              thickness: float, unique: Sequence[TopoDS_Face] = (),
              unique_thickness: float = 0.0) -> TopoDS_Shape:
    """A wall put round the outside of a solid, which becomes the hollow:
    Inventor's Outside. Its corners are sharp, as Inventor's are."""
    from OCP.BRepOffset import BRepOffset_MakeOffset
    if thickness <= 0 or (unique and unique_thickness <= 0):
        raise KernelError("shell thicknesses must be positive")
    shape, given = _unified_with(shape, list(open_faces) + list(unique))
    open_faces, unique = (given[:len(open_faces)], given[len(open_faces):])
    before = volume(shape)

    def wall(result) -> bool:
        # solid, and round the body rather than in it
        if not is_valid(result) or not explore(result, TopAbs_SOLID) \
                or not sound(result) or volume(result) <= 0:
            return False
        inside = BRepAlgoAPI_Common(result, shape)
        return inside.IsDone() and abs(volume(inside.Shape())) < before * 1e-6

    if not open_faces and not unique:
        grown = _offset_solid(shape, thickness,
                              GeomAbs_JoinType.GeomAbs_Intersection) \
            or _offset_solid(shape, thickness, GeomAbs_JoinType.GeomAbs_Arc)
        if grown is not None:
            result = BRepAlgoAPI_Cut(grown, shape).Shape()
            if wall(result):
                return check(result, "Shell")
    else:
        for tolerance, intersect, join in (
                (1e-4, False, GeomAbs_JoinType.GeomAbs_Intersection),
                (1e-4, True, GeomAbs_JoinType.GeomAbs_Intersection),
                (1e-3, True, GeomAbs_JoinType.GeomAbs_Intersection),
                (1e-4, False, GeomAbs_JoinType.GeomAbs_Arc),
                (1e-3, True, GeomAbs_JoinType.GeomAbs_Arc)):
            try:
                mk = BRepOffset_MakeOffset()
                mk.Initialize(shape, thickness, tolerance,
                              BRepOffset_Mode.BRepOffset_Skin, intersect,
                              False, join, False, False)
                for f in open_faces:
                    mk.AddFace(f)
                for f in unique:
                    mk.SetOffsetOnFace(f, unique_thickness)
                mk.MakeThickSolid()
                if mk.IsDone() and wall(mk.Shape()):
                    return check(mk.Shape(), "Shell")
            except Exception:                           # noqa: BLE001
                continue
    raise KernelError("shell failed - this body will not take a wall on "
                      "its outside; try Inside")


def shell_unique(shape: TopoDS_Shape, open_faces: Sequence[TopoDS_Face],
                 thickness: float, unique: Sequence[TopoDS_Face],
                 unique_thickness: float) -> TopoDS_Shape:
    """A shell whose ``unique`` faces get a wall of their own (Inventor's
    unique face thickness: a thicker floor, a thinner lid seat)."""
    from OCP.BRepOffset import BRepOffset_MakeOffset
    if not unique:
        return shell(shape, open_faces, thickness)
    if thickness <= 0 or unique_thickness <= 0:
        raise KernelError("shell thicknesses must be positive")
    before = volume(shape)
    last_error = ""
    for tolerance, intersect, join in (
            (1e-4, False, GeomAbs_JoinType.GeomAbs_Arc),
            (1e-3, True, GeomAbs_JoinType.GeomAbs_Arc),
            (1e-4, True, GeomAbs_JoinType.GeomAbs_Intersection)):
        try:
            mk = BRepOffset_MakeOffset()
            mk.Initialize(shape, -thickness, tolerance,
                          BRepOffset_Mode.BRepOffset_Skin, intersect, False,
                          join, False, False)
            for f in open_faces:
                mk.AddFace(f)
            for f in unique:
                mk.SetOffsetOnFace(f, -unique_thickness)
            mk.MakeThickSolid()
            if not mk.IsDone():
                continue
            result = mk.Shape()
            if is_valid(result) and explore(result, TopAbs_SOLID)                     and 0 < volume(result) < before * (1 - 1e-6):
                return check(result, "Shell")
        except Exception as exc:
            last_error = str(exc)
    raise KernelError(
        "shell with a unique face thickness failed%s; try it without, or a "
        "thinner wall" % (": %s" % last_error if last_error else ""))


def shell(shape: TopoDS_Shape, open_faces: Sequence[TopoDS_Face],
          thickness: float) -> TopoDS_Shape:
    """Hollow a solid out, leaving ``open_faces`` removed.

    OCCT's thick-solid builder is fussy - whether it succeeds depends on the
    tolerance, whether self-intersections are resolved, and the join style.
    Rather than surface the first failure, work through the settings that are
    known to rescue awkward cases before giving up.
    """
    if abs(thickness) < 1e-9:
        raise KernelError("shell thickness is zero")
    t = abs(thickness)

    # A boolean's seams first: two coplanar faces with a line between them
    # is what the thick-solid builder trips over most, so they are merged,
    # and the faces to open followed to what they became.
    shape, open_faces = _unified_with(shape, list(open_faces))
    before = volume(shape)

    def hollowed(result) -> bool:
        # OCCT says Done and hands the solid back untouched more often than
        # it fails outright: only a solid that lost material is a shell
        if not is_valid(result) or not explore(result, TopAbs_SOLID):
            return False
        if not sound(result):
            return False
        after = volume(result)
        return (0 < after < before * (1 - 1e-6)
                and _walls_hold(shape, open_faces, result, t))

    for f in open_faces:
        if _face_plane(f) is None and len(explore(shape, TopAbs_FACE)) \
                - len(open_faces) > 0 and _wraps(f):
            raise KernelError("a face that goes right round the body cannot "
                              "be left open: pick a flat face, or cut the "
                              "body first")

    removed = TopTools_ListOfShape()
    for f in open_faces:
        removed.Append(f)

    attempts = (
        (1e-4, False, GeomAbs_JoinType.GeomAbs_Arc),
        (1e-4, True, GeomAbs_JoinType.GeomAbs_Arc),
        (1e-3, True, GeomAbs_JoinType.GeomAbs_Arc),
        (1e-3, True, GeomAbs_JoinType.GeomAbs_Intersection),
        (1e-5, True, GeomAbs_JoinType.GeomAbs_Intersection),
    )

    last_error = ""
    if open_faces:
        for tolerance, intersect, join in attempts:
            try:
                mk = BRepOffsetAPI_MakeThickSolid()
                mk.MakeThickSolidByJoin(shape, removed, -t, tolerance,
                                        BRepOffset_Mode.BRepOffset_Skin,
                                        intersect, False, join, False)
                mk.Build()
                if mk.IsDone() and hollowed(mk.Shape()):
                    return check(mk.Shape(), "Shell")
            except Exception as exc:
                last_error = str(exc)

    # The other way, which asks less of OCCT: the solid shrunk by the wall
    # is the cavity, reaching out through each open face, and the cavity
    # cut from the solid is the shell. With no face open it is a closed
    # hollow, which is the thick-solid builder's weakest case of all.
    for join in (GeomAbs_JoinType.GeomAbs_Arc,
                 GeomAbs_JoinType.GeomAbs_Intersection):
        inner = _offset_solid(shape, -t, join)
        if inner is None:
            continue
        cavity = inner
        for face in open_faces:
            mouth = _mouth(inner, face, t)
            if mouth is None:
                # left closed without a word it would look like a success
                last_error = "one of the open faces could not be opened"
                cavity = None
                break
            try:
                cavity = BRepAlgoAPI_Fuse(cavity, mouth).Shape()
            except Exception:
                pass
        if cavity is None:
            continue
        try:
            result = unify(BRepAlgoAPI_Cut(shape, cavity).Shape())
        except Exception as exc:
            last_error = str(exc)
            continue
        if hollowed(result):
            return check(result, "Shell")

    # A square running out into a circle: its corners fade on the way, and
    # neither way finds where the offset sides cross, however thin the wall
    from . import shellring
    result = shellring.shell(shape, open_faces, t)
    if result is not None and hollowed(result):
        return check(result, "Shell")

    raise KernelError(
        "shell failed - the wall is probably too thick for the smallest "
        "feature on the body%s" % (": %s" % last_error if last_error else ""))


def _wraps(face: TopoDS_Shape) -> bool:
    """Whether a curved face closes on itself all the way round."""
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    s = BRepAdaptor_Surface(TopoDS.Face_s(face))
    return ((s.IsUPeriodic() and s.LastUParameter() - s.FirstUParameter()
             > s.UPeriod() * (1 - 1e-6))
            or (s.IsVPeriodic() and s.LastVParameter() - s.FirstVParameter()
                > s.VPeriod() * (1 - 1e-6)))


def _walls_hold(shape: TopoDS_Shape, open_faces, result: TopoDS_Shape,
                t: float) -> bool:
    """Whether a shell's inside stays a wall away from its outside: every
    face it was given, tried at a point or two. A boss narrower than twice
    the wall came back with a wall a fifth of what was asked."""
    kept = [f for f in explore(shape, TopAbs_FACE)
            if not any(f.IsSame(o) for o in open_faces)]
    if not kept:
        return True
    outside, whole = compound(kept), compound(explore(shape, TopAbs_FACE))
    got = explore(result, TopAbs_FACE)
    spots = [0.5] if len(got) > 20 else [0.15, 0.5, 0.85]
    step = max(1, len(got) // 60)
    for face in got[::step]:
        for p in _face_points(face, spots):
            if distance_to_point(whole, p) < min(1e-3, t * 0.01):
                continue                    # the outside itself, or a rim
            if distance_to_point(outside, p) < t * 0.98 - 1e-4:
                return False
    return True


def on_face(face: TopoDS_Shape, p: Sequence[float]) -> bool:
    """Whether a point in the plane of a flat face is on it, its edge too."""
    from OCP.BRepClass import BRepClass_FaceClassifier
    return BRepClass_FaceClassifier(TopoDS.Face_s(face), pnt(p), 1e-7
                                    ).State() in (TopAbs_IN, TopAbs_ON)


def _face_points(face: TopoDS_Shape, spots):
    """Points on a face at these fractions of its spread, those that fall
    in a hole of it left out."""
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.BRepClass import BRepClass_FaceClassifier
    from OCP.BRepTools import BRepTools
    from OCP.gp import gp_Pnt2d
    f = TopoDS.Face_s(face)
    u0, u1, v0, v1 = BRepTools.UVBounds_s(f)
    surface = BRepAdaptor_Surface(f)
    for a in spots:
        for b in spots:
            u, v = u0 + (u1 - u0) * a, v0 + (v1 - v0) * b
            if BRepClass_FaceClassifier(f, gp_Pnt2d(u, v), 1e-7).State() \
                    != TopAbs_IN:
                continue
            p = surface.Value(u, v)
            yield (p.X(), p.Y(), p.Z())


def _unified_with(shape: TopoDS_Shape, keep: List[TopoDS_Face]):
    """``unify`` the shape, and the faces given as the faces they merged
    into; the shape as it was when that cannot be followed."""
    try:
        tool = ShapeUpgrade_UnifySameDomain(shape, True, True, False)
        tool.SetSafeInputMode(True)
        tool.Build()
        result = tool.Shape()
        if (not is_valid(result) or not explore(result, TopAbs_SOLID)
                or abs(_quick_size(result) - _quick_size(shape))
                > max(1e-6, abs(_quick_size(shape)) * 1e-9)):
            return shape, keep
        history = tool.History()
        faces_now: List[TopoDS_Face] = []
        for face in keep:
            if history.IsRemoved(face):
                return shape, keep
            made = list(history.Modified(face))
            for f in (made or [face]):
                f = TopoDS.Face_s(f)
                if not any(f.IsSame(g) for g in faces_now):
                    faces_now.append(f)
        return result, faces_now
    except Exception:
        return shape, keep


def _offset_solid(shape: TopoDS_Shape, by: float, join) -> Optional[TopoDS_Shape]:
    """The solid grown, or shrunk for a negative ``by``; None when OCCT
    cannot."""
    from OCP.BRepOffsetAPI import BRepOffsetAPI_MakeOffsetShape
    for tolerance in (1e-4, 1e-3):
        try:
            mk = BRepOffsetAPI_MakeOffsetShape()
            mk.PerformByJoin(shape, by, tolerance,
                             BRepOffset_Mode.BRepOffset_Skin, True, False,
                             join, False)
            if not mk.IsDone():
                continue
            out = mk.Shape()
            solids_ = explore(out, TopAbs_SOLID)
            if not solids_:
                # an offset of a solid's skin can come back as its shell
                from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeSolid
                from OCP.TopAbs import TopAbs_SHELL
                shells = explore(out, TopAbs_SHELL)
                if len(shells) != 1:
                    continue
                out = BRepBuilderAPI_MakeSolid(TopoDS.Shell_s(shells[0])).Shape()
            if volume(out) < 0:
                out.Reverse()
            if is_valid(out) and volume(out) > 1e-9:
                return out
        except Exception:
            continue
    return None


def _mouth(inner: TopoDS_Shape, face: TopoDS_Face, t: float
           ) -> Optional[TopoDS_Shape]:
    """What opens the cavity out through a flat face: the cavity's own face
    a wall in from it, pushed out past it."""
    plane = _face_plane(face)
    if plane is None:
        return None
    origin, normal = plane
    for candidate in faces(inner):
        other = _face_plane(candidate)
        if other is None:
            continue
        o2, n2 = other
        if sum(a * b for a, b in zip(normal, n2)) < 1 - 1e-6:
            continue
        gap = sum((a - b) * n for a, b, n in zip(origin, o2, normal))
        if abs(gap - t) > max(1e-4, t * 1e-4):
            continue
        from OCP.BRepPrimAPI import BRepPrimAPI_MakePrism
        reach = t * 1.5 + 1.0
        return BRepPrimAPI_MakePrism(
            candidate, vec([n * reach for n in normal])).Shape()
    return None


def _face_plane(face: TopoDS_Shape):
    """A flat face's point and outward normal; None when it is not flat."""
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.GeomAbs import GeomAbs_Plane
    from OCP.TopAbs import TopAbs_REVERSED
    face = TopoDS.Face_s(face)
    surface = BRepAdaptor_Surface(face)
    if surface.GetType() != GeomAbs_Plane:
        return None
    pln = surface.Plane()
    loc, d = pln.Location(), pln.Axis().Direction()
    n = [d.X(), d.Y(), d.Z()]
    if face.Orientation() == TopAbs_REVERSED:
        n = [-c for c in n]
    return (loc.X(), loc.Y(), loc.Z()), n


def common_volume(a: TopoDS_Shape, b: TopoDS_Shape) -> float:
    """How much two solids share; touching is nothing."""
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Common
    return volume(BRepAlgoAPI_Common(a, b).Shape())


def overlap(a: TopoDS_Shape, b: TopoDS_Shape
            ) -> Tuple[Optional[TopoDS_Shape], float]:
    """What two solids share and how much, (None, 0.0) when they do not.

    Two surfaces that lie on each other, a taper in its own taper or a
    hose in a sleeve of its size, can come back from the boolean as a
    whole part, or as a skin with no thickness to it.  So what it says is
    looked at: a piece no thicker than a skin is touching, and one with
    not a point of it in both parts is not there."""
    from OCP.BRepClass3d import BRepClass3d_SolidClassifier
    from OCP.TopAbs import TopAbs_IN
    try:
        common = boolean(a, b, "intersect")
    except KernelError as exc:
        if "removed all material" in str(exc):
            return None, 0.0
        raise
    if common is None or common.IsNull():
        return None, 0.0
    size = volume(common)
    if size <= 0.0:
        return None, 0.0
    sides = [[BRepClass3d_SolidClassifier(s) for s in solids(shape)]
             for shape in (a, b)]

    def inside(checks, point) -> bool:
        for check in checks:
            check.Perform(point, 1e-6)
            if check.State() == TopAbs_IN:
                return True
        return False

    real, left_out = [], False
    for piece in solids(common) or [common]:
        held = abs(volume(piece))
        if held <= 0.0:
            continue
        skin = 2.0 * held / max(surface_area(piece), 1e-12)
        there = skin > TOUCHING
        if there:
            own = [BRepClass3d_SolidClassifier(piece)]
            box = bounding_box(piece)
            seen = 0
            there = False
            # spread evenly, and the same ones every time (R3 sequence)
            for i in range(1, 200):
                p = gp_Pnt(*[box[k] + (box[k + 3] - box[k]) * (
                    (0.5 + i * step) % 1.0) for k, step in enumerate(
                        (0.8191725134, 0.6710436067, 0.5497004779))])
                if not inside(own, p):
                    continue
                seen += 1
                if inside(sides[0], p) and inside(sides[1], p):
                    there = True
                    break
                if seen >= 12:
                    break
            if not seen:
                # nothing of it was hit: thin, or a skin closed on itself.
                # Surfaces that near each other taken for one tell which
                there = _loose_common(a, b) > 1e-6
        if there:
            real.append(piece)
        else:
            left_out = True
    if not real:
        return None, 0.0
    if not left_out:
        return common, size
    kept = real[0] if len(real) == 1 else compound(real)
    return kept, volume(kept)


def _loose_common(a: TopoDS_Shape, b: TopoDS_Shape) -> float:
    """The volume two solids share when surfaces within a micron of each
    other are the same surface."""
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Common
    from OCP.TopTools import TopTools_ListOfShape
    one, two = TopTools_ListOfShape(), TopTools_ListOfShape()
    one.Append(a)
    two.Append(b)
    algo = BRepAlgoAPI_Common()
    algo.SetArguments(one)
    algo.SetTools(two)
    algo.SetFuzzyValue(1e-3)
    algo.Build()
    return volume(algo.Shape()) if algo.IsDone() else math.inf


TOUCHING = 2e-3         # mm: an overlap no thicker than this is touching


def translate(shape: TopoDS_Shape, delta: Sequence[float]) -> TopoDS_Shape:
    t = gp_Trsf()
    t.SetTranslation(vec(delta))
    return BRepBuilderAPI_Transform(shape, t, True).Shape()


def into_frame(shape: TopoDS_Shape, frame: SketchPlane) -> TopoDS_Shape:
    """The shape as it reads in ``frame``: what sits on the frame's origin
    lands on 0, 0, 0 with the frame's X and normal along X and Z."""
    t = gp_Trsf()
    t.SetTransformation(gp_Ax3(pnt(frame.origin), direction(frame.normal),
                               direction(frame.xdir)))
    return BRepBuilderAPI_Transform(shape, t, True).Shape()


def rotate(shape: TopoDS_Shape, axis_origin: Sequence[float],
           axis_dir: Sequence[float], angle_deg: float) -> TopoDS_Shape:
    t = gp_Trsf()
    t.SetRotation(gp_Ax1(pnt(axis_origin), direction(axis_dir)),
                  math.radians(angle_deg))
    return BRepBuilderAPI_Transform(shape, t, True).Shape()


def mirror(shape: TopoDS_Shape, plane: SketchPlane) -> TopoDS_Shape:
    t = gp_Trsf()
    t.SetMirror(gp_Ax2(pnt(plane.origin), direction(plane.normal),
                       direction(plane.xdir)))
    return BRepBuilderAPI_Transform(shape, t, True).Shape()


def scale(shape: TopoDS_Shape, factor: float,
          about: Sequence[float] = (0, 0, 0)) -> TopoDS_Shape:
    t = gp_Trsf()
    t.SetScale(pnt(about), float(factor))
    return BRepBuilderAPI_Transform(shape, t, True).Shape()


# -- primitives -------------------------------------------------------------


def box(dx: float, dy: float, dz: float,
        origin: Sequence[float] = (0, 0, 0), centred: bool = False) -> TopoDS_Shape:
    if min(dx, dy, dz) <= 0:
        raise KernelError("box dimensions must be positive")
    o = list(origin)
    if centred:
        o = [o[0] - dx / 2, o[1] - dy / 2, o[2] - dz / 2]
    return BRepPrimAPI_MakeBox(pnt(o), dx, dy, dz).Shape()


def cylinder(radius: float, height: float, origin: Sequence[float] = (0, 0, 0),
             axis: Sequence[float] = (0, 0, 1)) -> TopoDS_Shape:
    if radius <= 0 or height <= 0:
        raise KernelError("cylinder radius and height must be positive")
    ax2 = gp_Ax2(pnt(origin), direction(axis))
    return BRepPrimAPI_MakeCylinder(ax2, radius, height).Shape()


def cone(r1: float, r2: float, height: float,
         origin: Sequence[float] = (0, 0, 0),
         axis: Sequence[float] = (0, 0, 1)) -> TopoDS_Shape:
    if height <= 0 or (r1 <= 0 and r2 <= 0):
        raise KernelError("invalid cone dimensions")
    ax2 = gp_Ax2(pnt(origin), direction(axis))
    return BRepPrimAPI_MakeCone(ax2, r1, r2, height).Shape()


def sphere(radius: float, origin: Sequence[float] = (0, 0, 0)) -> TopoDS_Shape:
    if radius <= 0:
        raise KernelError("sphere radius must be positive")
    return BRepPrimAPI_MakeSphere(pnt(origin), radius).Shape()


def torus(r1: float, r2: float, origin: Sequence[float] = (0, 0, 0),
          axis: Sequence[float] = (0, 0, 1)) -> TopoDS_Shape:
    if r1 <= 0 or r2 <= 0:
        raise KernelError("torus radii must be positive")
    return BRepPrimAPI_MakeTorus(gp_Ax2(pnt(origin), direction(axis)),
                                 r1, r2).Shape()


# ==========================================================================
# emboss and engrave
# ==========================================================================


def thicken_face(face: TopoDS_Shape, thickness: float) -> TopoDS_Shape:
    """A solid of one face thickened along its own normal: outwards for a
    positive thickness, inwards for a negative one.  Curved faces too."""
    from OCP.BRepLib import BRepLib
    from OCP.BRepOffsetAPI import BRepOffsetAPI_MakeThickSolid
    maker = BRepOffsetAPI_MakeThickSolid()
    maker.MakeThickSolidBySimple(face, float(thickness))
    if not maker.IsDone():
        raise KernelError("could not thicken the face")
    shape = maker.Shape()
    for solid in explore(shape, TopAbs_SOLID):
        BRepLib.OrientClosedSolid_s(TopoDS.Solid_s(solid))
    if volume(shape) < 0:
        # a face that closes on itself comes out inside out.  Its shell is
        # turned and made a solid again: a solid merely marked reversed is
        # one a cut takes everything from
        from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeSolid
        turned = [BRepBuilderAPI_MakeSolid(
            TopoDS.Shell_s(shell.Reversed())).Solid()
            for shell in explore(shape, TopAbs_SHELL)]
        shape = turned[0] if len(turned) == 1 else compound(turned)
    return shape


def first_hit(shape: TopoDS_Shape, origin: Sequence[float],
              direction_: Sequence[float]
              ) -> Optional[Tuple[TopoDS_Face, Tuple[float, float, float]]]:
    """The first face of ``shape`` a ray from ``origin`` meets going along
    ``direction_``, and where; None when it meets nothing."""
    from OCP.BRepIntCurveSurface import BRepIntCurveSurface_Inter
    from OCP.gp import gp_Lin
    finder = BRepIntCurveSurface_Inter()
    finder.Init(shape, gp_Lin(pnt(origin), direction(direction_)), 1e-7)
    best = None
    while finder.More():
        w = finder.W()
        if w >= -1e-7 and (best is None or w < best[0]):
            p = finder.Pnt()
            best = (w, finder.Face(), (p.X(), p.Y(), p.Z()))
        finder.Next()
    if best is None:
        return None
    return best[1], best[2]


def ray_hits(shape: TopoDS_Shape, origin: Sequence[float],
             direction_: Sequence[float]) -> List[float]:
    """How far along a ray from ``origin`` it crosses ``shape``'s faces,
    nearest first."""
    from OCP.BRepIntCurveSurface import BRepIntCurveSurface_Inter
    from OCP.gp import gp_Lin
    finder = BRepIntCurveSurface_Inter()
    finder.Init(shape, gp_Lin(pnt(origin), direction(direction_)), 1e-7)
    found = []
    while finder.More():
        if finder.W() >= -1e-7:
            found.append(finder.W())
        finder.Next()
    return sorted(found)


def _affine_uv(plane_pts, uv_pts):
    """The affine map taking three points in space (on a plane) to three
    (u, v): as a function of a point in space."""
    import numpy as np
    a = np.array(plane_pts[0], dtype=float)
    e1 = np.array(plane_pts[1], dtype=float) - a
    e2 = np.array(plane_pts[2], dtype=float) - a
    gram = np.array([[e1 @ e1, e1 @ e2], [e1 @ e2, e2 @ e2]])
    inv = np.linalg.inv(gram)
    u0 = np.array(uv_pts[0], dtype=float)
    d1 = np.array(uv_pts[1], dtype=float) - u0
    d2 = np.array(uv_pts[2], dtype=float) - u0

    def mapped(p):
        r = np.array(p, dtype=float) - a
        s, t = inv @ np.array([r @ e1, r @ e2])
        return tuple(u0 + s * d1 + t * d2)
    return mapped


def wrap_to_cylinder(profile: TopoDS_Shape, plane: SketchPlane,
                     face: TopoDS_Shape) -> List[TopoDS_Face]:
    """The faces of a flat profile wrapped round a cylindrical face, as a
    label goes round a bottle: lengths across the axis become lengths
    round it, lengths along the axis stay.  The profile is taken where it
    lies square to the cylinder's nearest line."""
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.BRepLib import BRepLib
    from OCP.BRepTools import BRepTools_WireExplorer
    from OCP.ElSLib import ElSLib
    from OCP.Geom import Geom_CylindricalSurface
    from OCP.Geom2d import Geom2d_BSplineCurve
    from OCP.GeomAbs import GeomAbs_Cylinder
    from OCP.GeomConvert import GeomConvert
    from OCP.Geom import Geom_TrimmedCurve
    from OCP.TColgp import TColgp_Array1OfPnt2d
    from OCP.TColStd import TColStd_Array1OfReal
    from OCP.BRep import BRep_Tool
    from OCP.BRepTools import BRepTools
    from OCP.gp import gp_Pnt2d

    adaptor = BRepAdaptor_Surface(TopoDS.Face_s(face))
    if adaptor.GetType() != GeomAbs_Cylinder:
        raise KernelError("Wrap to Face needs a cylindrical face")
    cylinder = adaptor.Cylinder()
    radius = cylinder.Radius()
    axis = cylinder.Axis()
    ad = axis.Direction()
    axis_dir = (ad.X(), ad.Y(), ad.Z())
    loc = axis.Location()

    centre = shape_centre(profile)
    # where the profile's middle meets the cylinder, square to the axis
    meets = centre
    off = [centre[i] - loc.Coord(i + 1) for i in range(3)]
    along = sum(o * a for o, a in zip(off, axis_dir))
    off = [o - along * a for o, a in zip(off, axis_dir)]
    facing = sum(n * a for n, a in zip(plane.normal, axis_dir))
    facing = [n - facing * a for n, a in zip(plane.normal, axis_dir)]
    size = math.sqrt(sum(c * c for c in facing))
    sideways = 0.0
    if size > 1e-9 and abs(sum(o * f for o, f in zip(off, facing))) / size \
            < radius * (1.0 - 1e-6):
        # a sketch plane that cuts the cylinder, through its axis say: from
        # there every side is as near, and it goes on the one it looks at
        facing = [c / size for c in facing]
        meets = tuple(loc.Coord(i + 1) + along * axis_dir[i]
                      + radius * facing[i] for i in range(3))
        sideways = 1.0
    u0, v0 = ElSLib.Parameters_s(cylinder, pnt(meets))
    # the seam turned to the far side, so lettering that runs across where
    # the cylinder's own seam was is not cut in two and partly lost
    from OCP.gp import gp_Cylinder
    cylinder = gp_Cylinder(cylinder.Position().Rotated(axis, u0 - math.pi),
                           radius)
    u0, v0 = ElSLib.Parameters_s(cylinder, pnt(meets))
    # across the axis on the sketch plane is round it; along it is along
    across = [axis_dir[1] * plane.normal[2] - axis_dir[2] * plane.normal[1],
              axis_dir[2] * plane.normal[0] - axis_dir[0] * plane.normal[2],
              axis_dir[0] * plane.normal[1] - axis_dir[1] * plane.normal[0]]
    length = math.sqrt(sum(c * c for c in across))
    if length < 1e-9:
        raise KernelError("the sketch is square to the cylinder's axis, so "
                          "there is no way round it to wrap along")
    across = [c / length for c in across]
    # Which way round the cylinder u grows, against the way across the
    # sketch: a point further along ``across`` goes further round the same
    # way. Turning ``across`` itself to match u, as this once did, read the
    # sketch backwards whenever the two disagreed, and the text came out
    # mirrored (GitHub #17).
    # Read off the surface itself, not worked out from the axis: a
    # cylinder whose frame is left-handed, as an extruded circle's can
    # be, has u running the other way round.
    here = ElSLib.Value_s(u0, v0, cylinder)
    ahead = ElSLib.Value_s(u0 + 1e-4, v0, cylinder)
    du = (ahead.X() - here.X(), ahead.Y() - here.Y(), ahead.Z() - here.Z())
    way = (1.0 if du[0] * across[0] + du[1] * across[1]
           + du[2] * across[2] >= 0 else -1.0)
    # a sketch off to one side starts as far round as it is off
    u0 += way * sideways * sum(o * a for o, a in zip(off, across)) / radius

    def uv_of(p):
        r = [p[i] - centre[i] for i in range(3)]
        s = sum(r[i] * across[i] for i in range(3))
        h = sum((p[i] - loc.Coord(i + 1)) * axis_dir[i] for i in range(3))
        return (u0 + way * s / radius, h)

    a = centre
    b = tuple(centre[i] + across[i] for i in range(3))
    c = tuple(centre[i] + axis_dir[i] for i in range(3))
    flat = [tuple(p) for p in (a, b, c)]
    mapped = _affine_uv(flat, [uv_of(p) for p in flat])
    surface = Geom_CylindricalSurface(cylinder)

    def edge_on_cylinder(edge):
        from OCP.BRepAdaptor import BRepAdaptor_Curve
        reader = BRepAdaptor_Curve(TopoDS.Edge_s(edge))
        curve = reader.Curve().Curve()
        spline = GeomConvert.CurveToBSplineCurve_s(
            Geom_TrimmedCurve(curve, reader.FirstParameter(),
                              reader.LastParameter()))
        poles3 = spline.Poles()
        poles = TColgp_Array1OfPnt2d(1, poles3.Length())
        # the curve is in the edge's own place; a letter of text is moved
        # to where it stands by its location, and without it every letter
        # landed on the first one
        place = reader.Trsf()
        for i in range(1, poles3.Length() + 1):
            p = poles3.Value(i).Transformed(place)
            u, v = mapped((p.X(), p.Y(), p.Z()))
            poles.SetValue(i, gp_Pnt2d(u, v))
        weights = TColStd_Array1OfReal(1, poles3.Length())
        for i in range(1, poles3.Length() + 1):
            weights.SetValue(i, spline.Weight(i))
        curve2d = Geom2d_BSplineCurve(poles, weights, spline.Knots(),
                                      spline.Multiplicities(),
                                      spline.Degree(), spline.IsPeriodic())
        made = BRepBuilderAPI_MakeEdge(curve2d, surface,
                                       curve2d.FirstParameter(),
                                       curve2d.LastParameter())
        if not made.IsDone():
            raise KernelError("could not wrap a curve of the profile")
        out = made.Edge()
        BRepLib.BuildCurves3d_s(out)
        # The curve is read start to end whichever way the edge runs in
        # its loop; an edge the loop runs backwards has to be turned the
        # same way, or the loop no longer joins up and the letter comes
        # out an invalid face that the emboss loses (GitHub #17).
        from OCP.TopAbs import TopAbs_REVERSED
        if edge.Orientation() == TopAbs_REVERSED:
            out = TopoDS.Edge_s(out.Reversed())
        return out

    wrapped: List[TopoDS_Face] = []
    for flat_face in faces(profile):
        wires = explore(flat_face, TopAbs_WIRE)
        outer = BRepTools.OuterWire_s(TopoDS.Face_s(flat_face))
        built = []
        for wire in [outer] + [w for w in wires if not w.IsSame(outer)]:
            maker = BRepBuilderAPI_MakeWire()
            walker = BRepTools_WireExplorer(TopoDS.Wire_s(wire))
            while walker.More():
                maker.Add(edge_on_cylinder(walker.Current()))
                walker.Next()
            if not maker.IsDone():
                raise KernelError("could not wrap a loop of the profile")
            built.append(maker.Wire())
        def face_of(loops):
            made = BRepBuilderAPI_MakeFace(surface, loops[0], True)
            for hole in loops[1:]:
                made.Add(hole)
            if not made.IsDone():
                raise KernelError("could not wrap the profile")
            fixer = ShapeFix_Face(made.Face())
            fixer.FixOrientation()
            fixer.Perform()
            return TopoDS.Face_s(fixer.Face())

        letter = face_of(built)
        if _quick_size(letter, False) < 0:
            # A letter whose loops run the wrong way round makes a face
            # turned inside out: it thickens, but every boolean after it
            # treats it as a hole, and the letter vanished from the
            # emboss. The loops the other way round make it right.
            letter = face_of([TopoDS.Wire_s(w.Reversed()) for w in built])
        wrapped.append(letter)
    return wrapped


def emboss_tool(profile: TopoDS_Shape, plane: SketchPlane,
                face: TopoDS_Shape, depth: float, engrave: bool,
                towards: Sequence[float], wrap: bool = False
                ) -> TopoDS_Shape:
    """What Emboss adds, or Engrave takes away: the profile carried onto
    ``face`` and given ``depth``, out of the face or into it.

    Without ``wrap`` the profile is cast onto the face along ``towards``,
    the way Inventor's Emboss from Face is, so lettering on a curved face
    keeps its shape seen from the sketch.  With it the profile is wrapped
    round a cylindrical face, its widths becoming lengths round it.
    """
    if depth <= 0:
        raise KernelError("the depth must be more than nothing")
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.BRepLProp import BRepLProp_SLProps
    from OCP.TopAbs import TopAbs_REVERSED
    if wrap:
        letters = wrap_to_cylinder(profile, plane, face)
        layers = []
        for letter in letters:
            # the face's own normal, out of the cylinder or into it
            surface = BRepAdaptor_Surface(letter)
            u = (surface.FirstUParameter() + surface.LastUParameter()) / 2
            v = (surface.FirstVParameter() + surface.LastVParameter()) / 2
            props = BRepLProp_SLProps(surface, u, v, 1, 1e-6)
            n = props.Normal()
            if letter.Orientation() == TopAbs_REVERSED:
                n.Reverse()
            p = props.Value()
            axis = surface.Cylinder().Axis()
            radial = gp_Vec(axis.Location(), p)
            along = gp_Vec(axis.Direction())
            radial = radial - along.Multiplied(radial.Dot(along))
            outward = radial.Dot(gp_Vec(n)) > 0
            amount = depth if outward else -depth
            layers.append(thicken_face(letter, -amount if engrave
                                       else amount))
        return layers[0] if len(layers) == 1 else fuse_all(layers)

    box = bounding_box(compound([profile, face]))
    reach = 2.0 * math.dist(box[:3], box[3:]) + 1.0
    t = [float(c) for c in towards]
    start = [-c * reach for c in t]
    shifted = BRepBuilderAPI_Transform(
        profile, _translation(start), True).Shape()
    prism = extrude(shifted, t, 2.0 * reach)

    # a face's own normal points out of the part it bounds
    layer = thicken_face(face, -depth if engrave else depth)
    tool = boolean(prism, layer, "intersect")
    # The prism runs right through, so on a face that curves round, a
    # cylinder's, it meets the far side too.  Only the near side is
    # embossed: a piece is kept where the face is the first thing met
    # going from the sketch towards it.
    pieces = explore(tool, TopAbs_SOLID)
    if len(pieces) > 1:
        normal = [float(c) for c in plane.normal]
        flip = 1.0 if sum(a * b for a, b in zip(normal, t)) >= 0 else -1.0
        kept = []
        for piece in pieces:
            middle = shape_centre(piece)
            back = plane.distance_to(middle) * flip
            foot = [middle[i] - t[i] * back for i in range(3)]
            # of every place the ray crosses the face, the piece belongs to
            # the one it is nearest; it stays if that is the first
            crossings = ray_hits(face, foot, t)
            if not crossings:
                continue
            nearest = min(crossings, key=lambda w: abs(w - back))
            if nearest == crossings[0]:
                kept.append(piece)
        if not kept:
            raise KernelError("the profile does not meet the face")
        sides = [plane.distance_to(shape_centre(p)) for p in kept]
        if min(sides) < 0.0 < max(sides):
            # a sketch plane inside the part has a near side both ways: it
            # goes on the one the sketch looks at
            kept = [p for p, side in zip(kept, sides) if side > 0.0]
        tool = kept[0] if len(kept) == 1 else compound(kept)
    return tool


def _translation(offset: Sequence[float]) -> gp_Trsf:
    move = gp_Trsf()
    move.SetTranslation(vec(offset))
    return move


# ==========================================================================
# edge loops (double click on an edge)
# ==========================================================================


def _tangent_at(edge, vertex):
    """The unit tangent of an edge where it meets a vertex."""
    from OCP.BRepAdaptor import BRepAdaptor_Curve
    from OCP.gp import gp_Pnt, gp_Vec
    curve = BRepAdaptor_Curve(edge)
    t = BRep_Tool.Parameter_s(vertex, edge)
    p, v = gp_Pnt(), gp_Vec()
    curve.D1(t, p, v)
    length = v.Magnitude()
    if length < 1e-12:
        return None
    return (v.X() / length, v.Y() / length, v.Z() / length)


def edge_loop(shape, edge, angle_deg: float = 2.0) -> list:
    """The edges a double click on ``edge`` means: the smooth run of edges
    it is part of (meeting tangent, as a filleted outline does), or when it
    runs on its own, the closed loop round the face it bounds."""
    from OCP.TopTools import TopTools_IndexedDataMapOfShapeListOfShape
    from OCP.TopoDS import TopoDS
    from OCP.TopAbs import TopAbs_EDGE, TopAbs_FACE, TopAbs_VERTEX, TopAbs_WIRE

    if shape is None or edge is None or shape.IsNull() or edge.IsNull():
        return []
    edge = TopoDS.Edge_s(edge)
    by_vertex = TopTools_IndexedDataMapOfShapeListOfShape()
    TopExp.MapShapesAndAncestors_s(shape, TopAbs_VERTEX, TopAbs_EDGE,
                                   by_vertex)
    limit = math.cos(math.radians(angle_deg))
    chain = [edge]
    todo = [edge]
    while todo:
        here = todo.pop()
        ends = TopTools_IndexedMapOfShape()
        TopExp.MapShapes_s(here, TopAbs_VERTEX, ends)
        for i in range(1, ends.Extent() + 1):
            vertex = TopoDS.Vertex_s(ends.FindKey(i))
            if not by_vertex.Contains(vertex):
                continue
            others = [TopoDS.Edge_s(e) for e in
                      by_vertex.FindFromKey(vertex)
                      if not e.IsSame(here)
                      and not BRep_Tool.Degenerated_s(TopoDS.Edge_s(e))]
            # a seam meets itself; only a single neighbour can continue
            others = [e for e in others
                      if not any(e.IsSame(c) for c in chain)]
            if len(others) != 1:
                continue
            a = _tangent_at(here, vertex)
            b = _tangent_at(others[0], vertex)
            if a is None or b is None:
                continue
            if abs(sum(x * y for x, y in zip(a, b))) >= limit:
                chain.append(others[0])
                todo.append(others[0])
    if len(chain) > 1:
        return chain
    # on its own: the loop round the first face that has it
    by_edge = TopTools_IndexedDataMapOfShapeListOfShape()
    TopExp.MapShapesAndAncestors_s(shape, TopAbs_EDGE, TopAbs_FACE, by_edge)
    if not by_edge.Contains(edge):
        return chain
    for face in by_edge.FindFromKey(edge):
        wires = TopExp_Explorer(face, TopAbs_WIRE)
        while wires.More():
            wire = wires.Current()
            edges = []
            walk = TopExp_Explorer(wire, TopAbs_EDGE)
            while walk.More():
                edges.append(TopoDS.Edge_s(walk.Current()))
                walk.Next()
            if any(e.IsSame(edge) for e in edges):
                unique = []
                for e in edges:
                    if not any(e.IsSame(u) for u in unique):
                        unique.append(e)
                return unique
            wires.Next()
    return chain


# ==========================================================================
# simplify: the outside of a vendor model only
# ==========================================================================


def simplify_outside(shape, min_fraction: float = 0.0) -> Tuple:
    """A vendor model's outside, for designing round it: every solid's
    outer skin with its inner cavities dropped, and every solid that sits
    wholly inside another left out (a motor's windings inside its can, the
    pins inside a connector's shell). ``min_fraction`` also drops solids
    smaller than that share of the biggest (dust like screw threads).
    Returns (shape, solids kept, solids dropped)."""
    from OCP.BRepClass3d import BRepClass3d
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeSolid
    from OCP.TopAbs import TopAbs_SOLID
    from OCP.TopoDS import TopoDS

    solids = [TopoDS.Solid_s(s) for s in explore(shape, TopAbs_SOLID)]
    if not solids:
        return shape, 0, 0
    sized = sorted(((volume(s), s) for s in solids), key=lambda x: -x[0])
    biggest = sized[0][0] or 1.0
    kept: list = []
    dropped = 0
    for vol, solid in sized:
        if min_fraction and vol < biggest * min_fraction:
            dropped += 1
            continue
        box = bounding_box(solid)
        inside = False
        for _v, outer in kept:
            obox = bounding_box(outer)
            if all(obox[i] <= box[i] + 1e-6 for i in range(3)) and all(
                    obox[i + 3] >= box[i + 3] - 1e-6 for i in range(3)):
                centre = ((box[0] + box[3]) / 2, (box[1] + box[4]) / 2,
                          (box[2] + box[5]) / 2)
                if point_inside(outer, centre):
                    inside = True
                    break
        if inside:
            dropped += 1
            continue
        try:
            skin = BRepClass3d.OuterShell_s(solid)
            solid = BRepBuilderAPI_MakeSolid(skin).Solid()
        except Exception:
            pass
        kept.append((vol, solid))
    return compound([s for _v, s in kept]), len(kept), dropped
