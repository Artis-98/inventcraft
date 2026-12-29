"""Sheet metal: a part of constant thickness, bent along cylinders.

Inventor's way.  A part is converted to sheet metal and keeps its file and
its features; it gains a thickness, a bend radius and a K-factor (Sheet
Metal Defaults), and the Sheet Metal tab.  A Face is a profile given the
thickness, a Flange bends a wall up from an edge, and the Flat Pattern
unrolls whatever the body has become, so the plate can be cut flat and
bent.

The flat pattern works on the body, not on the features that made it: one
side of the sheet, the A side, is followed from a base face across every
tangent edge, through planar faces and cylindrical bends; each bend is laid
flat at the length of its neutral fibre, ``(inner radius + K x thickness)
x angle``, and everything beyond it turns with it.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence, Tuple

from OCP.BRep import BRep_Tool
from OCP.BRepAdaptor import BRepAdaptor_Curve, BRepAdaptor_Surface
from OCP.BRepBuilderAPI import (BRepBuilderAPI_MakeFace,
                                BRepBuilderAPI_MakePolygon,
                                BRepBuilderAPI_Transform)
from OCP.BRepClass3d import BRepClass3d_SolidClassifier
from OCP.BRepLProp import BRepLProp_SLProps
from OCP.BRepPrimAPI import BRepPrimAPI_MakePrism, BRepPrimAPI_MakeRevol
from OCP.GeomAbs import GeomAbs_Cylinder, GeomAbs_Line, GeomAbs_Plane
from OCP.ShapeAnalysis import ShapeAnalysis_Surface
from OCP.TopAbs import (TopAbs_EDGE, TopAbs_FACE, TopAbs_IN, TopAbs_REVERSED,
                        TopAbs_SOLID, TopAbs_WIRE)
from OCP.TopExp import TopExp
from OCP.TopTools import TopTools_IndexedDataMapOfShapeListOfShape
from OCP.TopoDS import TopoDS, TopoDS_Shape
from OCP.gp import gp_Ax1, gp_Ax3, gp_Dir, gp_Pnt, gp_Trsf, gp_Vec

from . import kernel
from .kernel import KernelError

# Inventor's Default sheet metal style, as its API reports a new part's
DEFAULT_THICKNESS = "0.5"
DEFAULT_RADIUS = "Thickness"
DEFAULT_K = "0.44"


@dataclass
class SheetMetalDefaults:
    """Sheet Metal Defaults: what every sheet metal feature starts from.
    Expressions, so the thickness can be a parameter like any other."""

    thickness: str = DEFAULT_THICKNESS
    bend_radius: str = DEFAULT_RADIUS
    k_factor: str = DEFAULT_K
    # the base face picked when a body was converted (Inventor's A side):
    # the flat pattern lies on it.  A RefSet's list; empty for the biggest
    # flat face
    base: List[Any] = field(default_factory=list)
    # the Flat Pattern's own features, after the folded part's: Inventor
    # keeps a second tree there.  Each a FlatFeature
    flat_features: List[Any] = field(default_factory=list)
    # the corner gap of flanges meeting at a corner (Inventor's GapSize)
    gap: str = "Thickness"

    def to_dict(self) -> Dict[str, Any]:
        return {"thickness": self.thickness, "bend_radius": self.bend_radius,
                "k_factor": self.k_factor, "base": list(self.base),
                "gap": self.gap,
                "flat_features": [f.to_dict() for f in self.flat_features]}

    @classmethod
    def from_dict(cls, data: Optional[Dict[str, Any]]
                  ) -> Optional["SheetMetalDefaults"]:
        if not isinstance(data, dict):
            return None
        out = cls(str(data.get("thickness", DEFAULT_THICKNESS)),
                  str(data.get("bend_radius", DEFAULT_RADIUS)),
                  str(data.get("k_factor", DEFAULT_K)))
        out.base = list(data.get("base") or [])
        out.gap = str(data.get("gap", "Thickness"))
        out.flat_features = [FlatFeature.from_dict(f)
                             for f in data.get("flat_features") or []
                             if isinstance(f, dict)]
        return out


# ------------------------------------------------------------------ helpers


def _v(p) -> Tuple[float, float, float]:
    return (p.X(), p.Y(), p.Z())


def _dot(a, b) -> float:
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _cross(a, b):
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2],
            a[0] * b[1] - a[1] * b[0])


def _sub(a, b):
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def _add(a, b):
    return (a[0] + b[0], a[1] + b[1], a[2] + b[2])


def _mul(a, k):
    return (a[0] * k, a[1] * k, a[2] * k)


def _unit(a):
    n = math.sqrt(_dot(a, a)) or 1.0
    return (a[0] / n, a[1] / n, a[2] / n)


def face_normal(face, at: Sequence[float]) -> Tuple[float, float, float]:
    """The face's normal out of the solid, at the point nearest ``at``."""
    face = TopoDS.Face_s(face)
    surface = BRepAdaptor_Surface(face)
    uv = ShapeAnalysis_Surface(BRep_Tool.Surface_s(face)).ValueOfUV(
        gp_Pnt(*at), 1e-6)
    props = BRepLProp_SLProps(surface, uv.X(), uv.Y(), 1, 1e-6)
    n = props.Normal()
    if face.Orientation() == TopAbs_REVERSED:
        n.Reverse()
    return (n.X(), n.Y(), n.Z())


def _kind(face) -> Any:
    return BRepAdaptor_Surface(TopoDS.Face_s(face)).GetType()


def _edge_ends(edge):
    curve = BRepAdaptor_Curve(TopoDS.Edge_s(edge))
    return (_v(curve.Value(curve.FirstParameter())),
            _v(curve.Value(curve.LastParameter())))


def _is_line(edge) -> bool:
    return BRepAdaptor_Curve(TopoDS.Edge_s(edge)).GetType() == GeomAbs_Line


def _mid(edge):
    curve = BRepAdaptor_Curve(TopoDS.Edge_s(edge))
    return _v(curve.Value((curve.FirstParameter()
                           + curve.LastParameter()) / 2.0))


def _neighbours(solid):
    """{edge: [faces]} for every edge of the solid."""
    found = TopTools_IndexedDataMapOfShapeListOfShape()
    TopExp.MapShapesAndAncestors_s(solid, TopAbs_EDGE, TopAbs_FACE, found)
    return found


def _faces_of(found, edge) -> List[TopoDS_Shape]:
    index = found.FindIndex(edge)
    if not index:
        return []
    out = []
    for face in found.FindFromIndex(index):
        if not any(face.IsSame(o) for o in out):
            out.append(face)
    return out


def _tangent(found, face_a, face_b, edge) -> bool:
    at = _mid(edge)
    return _dot(face_normal(face_a, at), face_normal(face_b, at)) > 0.999


def _inside(solid, point) -> bool:
    classifier = BRepClass3d_SolidClassifier(solid, gp_Pnt(*point), 1e-7)
    return classifier.State() == TopAbs_IN


# ----------------------------------------------------------------- unfolding


@dataclass
class FlatPattern:
    """The sheet laid flat: its outline as faces on the XY plane, the bend
    lines down the middle of each bend, the thickness, and the flat solid."""

    faces: List[TopoDS_Shape] = field(default_factory=list)
    bends: List[Tuple[Tuple[float, float], Tuple[float, float], float]] = \
        field(default_factory=list)       # (start, end, angle in degrees)
    thickness: float = 0.0
    solid: Optional[TopoDS_Shape] = None
    # what each bend was, in the order of ``bends``: {"radius" (inside),
    # "angle", "allowance" (the arc the bend takes of the flat, at the
    # K-factor), "toward" ("front" when it folds toward the face the flat
    # lies on, "back" when away from it)}
    bend_info: List[Dict[str, Any]] = field(default_factory=list)
    # what of the part is not in it: material joined on without a bend,
    # another solid
    left_out: List[str] = field(default_factory=list)

    def outline(self) -> TopoDS_Shape:
        return (self.faces[0] if len(self.faces) == 1
                else kernel.compound(self.faces))

    def box(self) -> Tuple[float, float, float, float]:
        """(x min, y min, x max, y max) of the outline, exactly: a plain
        bounding box pads by the edges' tolerance."""
        from OCP.Bnd import Bnd_Box
        from OCP.BRepBndLib import BRepBndLib
        found = Bnd_Box()
        BRepBndLib.AddOptimal_s(self.outline(), found, False, False)
        lo, hi = found.CornerMin(), found.CornerMax()
        return (lo.X(), lo.Y(), hi.X(), hi.Y())

    def extents(self) -> Tuple[float, float]:
        x0, y0, x1, y1 = self.box()
        return (x1 - x0, y1 - y0)

    def bend_ways(self) -> List[str]:
        """Which way each bend folds, in the order of ``bends``: "up",
        toward the face the flat lies on, or "down", as the bend table
        calls them."""
        told = [info.get("toward", "front") for info in self.bend_info]
        told += ["front"] * (len(self.bends) - len(told))
        return ["up" if way == "front" else "down"
                for way in told[:len(self.bends)]]


def base_face(solid) -> TopoDS_Shape:
    """The biggest flat face: where Inventor's flat pattern lies by default.

    A flat plate has two, its front and its back, alike to the last decimal,
    and rounding must not say which is up: a pattern seen from behind is a
    mirrored part.  Of faces alike in area it is the one that looks the way
    an origin plane does, so what was sketched on one reads in the pattern
    as it did in the sketch."""
    flat = [f for f in kernel.faces(solid) if _kind(f) == GeomAbs_Plane]
    if not flat:
        raise KernelError("the body has no flat face to lay out from")
    areas = [kernel.face_area(f) for f in flat]
    most = max(areas)
    alike = [f for f, a in zip(flat, areas) if a >= most * (1 - 1e-6)]
    if len(alike) == 1:
        return alike[0]

    def rank(face):
        at = kernel.point_on_face(face) or kernel.shape_centre(face)
        n = face_normal(face, at)
        way = max(range(3), key=lambda i: round(abs(n[i]), 6))
        # the origin planes look along X, against Y, and along Z
        ahead = n[way] * (1, -1, 1)[way] > 0
        centre = kernel.shape_centre(face)
        return (ahead, way) + tuple(round(c, 4) for c in centre[::-1])
    return max(alike, key=rank)


def thickness_of(solid, base=None) -> float:
    """How thick the sheet is: from the base face straight through."""
    base = base if base is not None else base_face(solid)
    centre = kernel.point_on_face(base) or kernel.shape_centre(base)
    n = face_normal(base, centre)
    hits = kernel.ray_hits(solid, _add(centre, _mul(n, -1e-6)),
                           _mul(n, -1.0))
    if not hits:
        raise KernelError("could not measure the sheet's thickness")
    return hits[0] + 1e-6


def unfold(shape: TopoDS_Shape, k_factor: float = 0.44,
           base: Optional[TopoDS_Shape] = None,
           thickness: Optional[float] = None) -> FlatPattern:
    """Lay a sheet metal body flat.  See the module's description."""
    solids = kernel.explore(shape, TopAbs_SOLID)
    if not solids:
        raise KernelError("there is no solid to lay flat")
    solid = max(solids, key=kernel.volume) if base is None else next(
        (s for s in solids if any(f.IsSame(base) for f in kernel.faces(s))),
        solids[0])
    base = base if base is not None else base_face(solid)
    t = thickness if thickness is not None else thickness_of(solid, base)
    found = _neighbours(solid)

    centre = kernel.point_on_face(base) or kernel.shape_centre(base)
    normal = face_normal(base, centre)
    # the flat lies on the XY plane: the base face's plane, seen from its
    # outside, with Z its normal
    xdir = _unit(_cross(normal, (0.0, 0.0, 1.0))) if abs(normal[2]) < 0.9 \
        else _unit(_cross(normal, (1.0, 0.0, 0.0)))
    to_xy = gp_Trsf()
    # a point's coordinates in the base face's own frame: the base face
    # lands on XY, facing up.  (The two-frame form maps the other way, which
    # went unnoticed while every base face lay at height nought.)
    to_xy.SetTransformation(gp_Ax3(gp_Pnt(*centre), gp_Dir(*normal),
                                   gp_Dir(*xdir)))
    placed: Dict[int, gp_Trsf] = {}
    order: List[Tuple[TopoDS_Shape, gp_Trsf]] = []
    strips: List[TopoDS_Shape] = []
    bends = []
    infos: List[Dict[str, Any]] = []

    def key(face) -> int:
        return hash(face)

    def seen(face) -> bool:
        return any(face.IsSame(f) for f, _t in order)

    queue = [(base, gp_Trsf())]
    order.append((base, gp_Trsf()))
    while queue:
        face, where = queue.pop(0)
        for edge in kernel.explore(face, TopAbs_EDGE):
            for other in _faces_of(found, edge):
                if other.IsSame(face) or seen(other):
                    continue
                if not _tangent(found, face, other, edge):
                    continue
                kind = _kind(other)
                if kind == GeomAbs_Plane:
                    order.append((other, where))
                    queue.append((other, where))
                elif kind == GeomAbs_Cylinder and _kind(face) == GeomAbs_Plane:
                    made = _unbend(solid, found, face, other, edge, where, t,
                                   k_factor)
                    if made is None:
                        continue
                    children, child_where, strip, bend, info = made
                    order.append((other, where))      # marks it done
                    strips.append(strip)
                    bends.append(bend)
                    infos.append(info)
                    for child in children:
                        if not seen(child):
                            order.append((child, child_where))
                            queue.append((child, child_where))

    from .sheet import through_face
    flat_faces = []
    pockets = 0
    for face, where in order:
        if _kind(face) != GeomAbs_Plane:
            continue
        whole, closed = through_face(solid, TopoDS.Face_s(face))
        pockets += closed
        moved = BRepBuilderAPI_Transform(whole, where, True).Shape()
        flat_faces.append(moved)
    flat_faces.extend(strips)
    on_xy = _merge_flat([BRepBuilderAPI_Transform(f, to_xy, True).Shape()
                         for f in flat_faces])
    result = FlatPattern(faces=kernel.faces(on_xy), thickness=t)
    # Everything the walk reached, laid flat and given the thickness, is
    # the body again but for the small difference the bends make.  A
    # sharp corner, a bend that is not a cylinder, or a body that is not
    # one thickness leaves a great deal behind; Inventor will not lay
    # those flat, and neither does this.
    flat_area = sum(kernel.face_area(f) for f in result.faces)
    body = kernel.volume(solid)
    if body > 0 and abs(body - flat_area * t) > 0.03 * body:
        raise KernelError(
            "the body cannot be laid flat: it has a corner that is not a "
            "bend (sharp, or not round), or it is not all one thickness")
    result.bend_info = infos
    if pockets:
        result.left_out.append(
            "%d pocket%s not go through, and %s not in the flat pattern" % (
                pockets, " does" if pockets == 1 else "s do",
                "is" if pockets == 1 else "are"))
    # Under that much it is laid flat, but what is missing is said.  A bend
    # is a little more or less in the flat than in the part, at the
    # K-factor: taken back out, so a small lip shows for what it is
    laid = flat_area * t
    for strip, info in zip(strips, infos):
        r = info["radius"]
        laid += kernel.face_area(strip) * t * (
            (r + t / 2.0) / max(r + k_factor * t, 1e-9) - 1.0)
    missing = body - laid
    if missing > max(12.0 * t ** 3, 1e-4 * body):
        result.left_out.append(
            "%.4g mm3 of the part is not in the flat pattern: something is "
            "joined on without a bend" % missing)
    others = len(solids) - 1
    if others:
        result.left_out.append(
            "%d other solid%s in the part %s not in the flat pattern"
            % (others, "" if others == 1 else "s",
               "is" if others == 1 else "are"))
    for (a, b), angle in bends:
        pa = gp_Pnt(*a).Transformed(to_xy)
        pb = gp_Pnt(*b).Transformed(to_xy)
        result.bends.append(((pa.X(), pa.Y()), (pb.X(), pb.Y()), angle))
    try:
        result.solid = BRepPrimAPI_MakePrism(
            result.outline(), gp_Vec(0.0, 0.0, -t)).Shape()
    except Exception:
        result.solid = None
    return result


def _merge_flat(pieces: Sequence[TopoDS_Shape]) -> TopoDS_Shape:
    """Pieces lying on the XY plane, made into as few faces as they cover:
    the faces of the sheet and the strips of its bends become one outline,
    with no line left across a bend for a cutter to follow.

    Each piece is made again on one and the same plane first.  Turned flat
    from wherever it was, a piece may face up or down, and faces on
    planes that face opposite ways are never merged."""
    from OCP.BRepTools import BRepTools
    from OCP.ShapeFix import ShapeFix_Face
    from OCP.ShapeUpgrade import ShapeUpgrade_UnifySameDomain
    from OCP.gp import gp_Pln
    plane = gp_Pln(gp_Pnt(0.0, 0.0, 0.0), gp_Dir(0.0, 0.0, 1.0))
    remade = []
    for piece in pieces:
        for face in kernel.faces(piece):
            # a face turned over by a half bend comes back facing down; its
            # loops then run the wrong way round for an upward face, and
            # are turned back first
            at = kernel.point_on_face(face) or kernel.shape_centre(face)
            down = face_normal(face, at)[2] < 0
            outer = BRepTools.OuterWire_s(TopoDS.Face_s(face))

            def remake(turned, fix=True):
                maker = BRepBuilderAPI_MakeFace(
                    plane, TopoDS.Wire_s(outer.Reversed() if turned
                                         else outer), True)
                for wire in kernel.explore(face, TopAbs_WIRE):
                    if not wire.IsSame(outer):
                        maker.Add(TopoDS.Wire_s(wire.Reversed() if turned
                                                else wire))
                if not maker.IsDone():
                    return None
                if not fix:
                    return maker.Face()
                fixer = ShapeFix_Face(maker.Face())
                fixer.FixOrientation()
                fixer.Perform()
                return fixer.Face()

            made = remake(down)
            # The loops' direction is read from the face's normal, and
            # ShapeFix is trusted to put right what that gets wrong.  For a
            # plate with a round notch in its edge it does not: the face
            # came back inside out, its area negative, and the flat was
            # refused.  The area says which way round it really is.
            if made is not None and kernel.face_area(made) < 0:
                other = remake(not down, fix=False)
                if other is not None and kernel.face_area(other) > 0:
                    made = other
            if made is not None:
                remade.append(made)
    if not remade:
        raise KernelError("the flat pattern came out empty")
    merged = remade[0] if len(remade) == 1 else kernel.fuse_all(remade)
    unify = ShapeUpgrade_UnifySameDomain(merged, True, True, True)
    unify.Build()
    return unify.Shape()


def _has_cylinder(solid, location, axis_dir, radius: float) -> bool:
    """Whether the solid has a cylindrical face of this radius about this
    axis."""
    for face in kernel.faces(solid):
        if _kind(face) != GeomAbs_Cylinder:
            continue
        cylinder = BRepAdaptor_Surface(TopoDS.Face_s(face)).Cylinder()
        if abs(cylinder.Radius() - radius) > 1e-4:
            continue
        axis = cylinder.Axis()
        d = _v(axis.Direction())
        if abs(abs(_dot(d, axis_dir)) - 1.0) > 1e-6:
            continue
        off = _sub(_v(axis.Location()), location)
        across = _sub(off, _mul(axis_dir, _dot(off, axis_dir)))
        if math.sqrt(_dot(across, across)) < 1e-4:
            return True
    return False


def _unbend(solid, found, face, bend, edge, where: gp_Trsf, t: float,
            k: float):
    """Lay one bend flat: the strip it becomes, the face beyond it and how
    that face moves, and the bend line.  None for a bend it cannot read."""
    surface = BRepAdaptor_Surface(TopoDS.Face_s(bend))
    cylinder = surface.Cylinder()
    radius = cylinder.Radius()
    axis = cylinder.Axis()
    a_loc, a_dir = _v(axis.Location()), _v(axis.Direction())
    angle = abs(surface.LastUParameter() - surface.FirstUParameter())
    if angle < 1e-9 or angle > 2.0 * math.pi - 1e-6:
        return None

    # the far straight edge of the bend, and the face beyond it
    lines = [e for e in kernel.explore(bend, TopAbs_EDGE)
             if _is_line(e) and not e.IsSame(edge)]
    near_mid = _mid(edge)
    far = None
    off = _sub(near_mid, a_loc)
    r0 = _unit(_sub(off, _mul(a_dir, _dot(off, a_dir))))
    widest = 1e-6
    children: List[TopoDS_Shape] = []
    beyond = None

    def past(e):
        """The flat face that carries on from the bend across an edge."""
        return next((f for f in _faces_of(found, e)
                     if not f.IsSame(bend) and not f.IsSame(face)
                     and _kind(f) == GeomAbs_Plane
                     and _tangent(found, bend, f, e)), None)
    for e in lines:
        m = _mid(e)
        off = _sub(m, a_loc)
        radial = _sub(off, _mul(a_dir, _dot(off, a_dir)))
        if abs(math.sqrt(_dot(radial, radial)) - radius) > 1e-4:
            continue
        # the far edge is the one turned furthest from the near one: a
        # relief cut part way round leaves straight edges between.  One the
        # sheet carries on from comes first: a notch at the wall's foot
        # leaves a bare piece of the same edge beside it, as far round
        turned = math.acos(max(-1.0, min(1.0, _dot(_unit(radial), r0))))
        if turned < 1e-6:
            continue
        child = past(e)
        if child is not None:
            children.append(child)
            if beyond is None:
                beyond = e
        if turned > widest:
            widest, far = turned, e
    far = beyond if beyond is not None else far
    if far is None:
        return None

    # inner or outer side: material just outside this radius means inner
    mid_u = (surface.FirstUParameter() + surface.LastUParameter()) / 2.0
    mid_v = (surface.FirstVParameter() + surface.LastVParameter()) / 2.0
    p = _v(surface.Value(mid_u, mid_v))
    off = _sub(p, a_loc)
    radial = _unit(_sub(off, _mul(a_dir, _dot(off, a_dir))))
    inner = _inside(solid, _add(p, _mul(radial, t / 2.0)))
    r_inner = radius if inner else radius - t
    # The bend's other side must be the same cylinder a thickness further
    # in or out, about the same axis: a bend whose two sides do not share
    # a centre is not a bend of this sheet, and Inventor will not lay it
    # flat either
    other = radius - t if not inner else radius + t
    if not _has_cylinder(solid, a_loc, a_dir, other):
        raise KernelError(
            "a bend's inside and outside are not about the same centre, "
            "so it cannot be laid flat")
    length = angle * (r_inner + k * t)

    # which way is away from the face, in its plane, across the edge
    n_face = face_normal(face, near_mid)
    e0, e1 = _edge_ends(edge)
    d = _unit(_sub(e1, e0))
    # the bend's whole root, not only the part of it the face shares: a
    # bend relief or a notch beside it leaves the rest of the root on
    # another face, and the strip is still the bend's full length
    from OCP.BRep import BRep_Tool
    from OCP.TopAbs import TopAbs_VERTEX
    along = [0.0, _dot(_sub(e1, e0), d)]
    for vertex in kernel.explore(bend, TopAbs_VERTEX):
        rel = _sub(_v(BRep_Tool.Pnt_s(TopoDS.Vertex_s(vertex))), e0)
        off = _sub(rel, _mul(d, _dot(rel, d)))
        if _dot(off, off) < 1e-8:
            along.append(_dot(rel, d))
    e0, e1 = _add(e0, _mul(d, min(along))), _add(e0, _mul(d, max(along)))
    u = _unit(_cross(d, n_face))
    if _dot(_sub(p, near_mid), u) < 0:
        u = _mul(u, -1.0)

    # turn the far side back about the bend's axis until its edge lies on
    # the near one, then slide it out by the bend's flat length
    best = None
    for sign in (1.0, -1.0):
        turn = gp_Trsf()
        turn.SetRotation(gp_Ax1(gp_Pnt(*a_loc), gp_Dir(*a_dir)),
                         sign * angle)
        m = gp_Pnt(*_mid(far)).Transformed(turn)
        rel = _sub(_v(m), e0)
        miss = _sub(rel, _mul(d, _dot(rel, d)))
        gap = math.sqrt(_dot(miss, miss))
        if best is None or gap < best[0]:
            best = (gap, turn)
    turn = best[1]
    slide = gp_Trsf()
    slide.SetTranslation(gp_Vec(*_mul(u, length)))
    local = slide.Multiplied(turn)
    child_where = where.Multiplied(local)

    # the strip, between the near edge and where it has slid to; a bend
    # with a relief or a tear cut in it is unrolled as it is
    strip = _unrolled(bend, a_loc, a_dir, near_mid, p, e0, d, u,
                      length / angle, where)
    if strip is None:
        corners = [e0, e1, _add(e1, _mul(u, length)),
                   _add(e0, _mul(u, length))]
        poly = BRepBuilderAPI_MakePolygon()
        for c in corners:
            poly.Add(gp_Pnt(*c).Transformed(where))
        poly.Close()
        strip = BRepBuilderAPI_MakeFace(poly.Wire(), True).Face()
    half = _mul(u, length / 2.0)
    line = (_v(gp_Pnt(*_add(e0, half)).Transformed(where)),
            _v(gp_Pnt(*_add(e1, half)).Transformed(where)))
    # which way it folds: the axis on the outward side of the face the
    # walk came along (the front, the side the flat lies on) is a bend
    # toward the front
    front = _dot(_sub(a_loc, near_mid), n_face) > 0.0
    info = {"radius": r_inner, "angle": math.degrees(angle),
            "allowance": length, "toward": "front" if front else "back"}
    return children, child_where, strip, (line, math.degrees(angle)), info


def _unrolled(bend, a_loc, a_dir, near_mid, inside, e0, d, u, per_radian,
              where: gp_Trsf):
    """A bend's face laid flat as it is, every point at its distance along
    the axis and its turn times the flat length per radian: None for the
    plain bend, two straight edges and two arcs square across, which the
    strip's rectangle is exactly."""
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeEdge, \
        BRepBuilderAPI_MakeWire
    from OCP.BRepTools import BRepTools, BRepTools_WireExplorer
    from OCP.GeomAPI import GeomAPI_Interpolate
    from OCP.GeomAbs import GeomAbs_Circle
    from OCP.TColgp import TColgp_HArray1OfPnt
    from OCP.TopExp import TopExp

    def square_arc(edge):
        curve = BRepAdaptor_Curve(TopoDS.Edge_s(edge))
        if curve.GetType() != GeomAbs_Circle:
            return False
        return abs(abs(_dot(_v(curve.Circle().Axis().Direction()),
                            a_dir)) - 1.0) < 1e-6
    edges = kernel.explore(bend, TopAbs_EDGE)
    if len(edges) == 4 and all(_is_line(e) or square_arc(e) for e in edges):
        return None

    def radial(q):
        off = _sub(q, a_loc)
        return _unit(_sub(off, _mul(a_dir, _dot(off, a_dir))))
    r0 = radial(near_mid)
    turn_way = _cross(a_dir, r0)
    if _dot(radial(inside), turn_way) < 0:
        turn_way = _mul(turn_way, -1.0)

    def flat(q):
        rq = radial(q)
        angle = math.atan2(_dot(rq, turn_way), _dot(rq, r0))
        if angle < -0.5:
            angle += 2.0 * math.pi
        angle = max(angle, 0.0)
        return _add(_add(e0, _mul(d, _dot(_sub(q, e0), d))),
                    _mul(u, angle * per_radian))

    def wire_of(wire):
        made = BRepBuilderAPI_MakeWire()
        walk = BRepTools_WireExplorer(TopoDS.Wire_s(wire),
                                      TopoDS.Face_s(bend))
        while walk.More():
            edge = walk.Current()
            first = TopExp.FirstVertex_s(edge, True)
            last = TopExp.LastVertex_s(edge, True)
            a = flat(_v(BRep_Tool.Pnt_s(first)))
            b = flat(_v(BRep_Tool.Pnt_s(last)))
            if math.dist(a, b) > 1e-7:
                if _is_line(edge) or square_arc(edge):
                    made.Add(BRepBuilderAPI_MakeEdge(gp_Pnt(*a),
                                                     gp_Pnt(*b)).Edge())
                else:
                    curve = BRepAdaptor_Curve(TopoDS.Edge_s(edge))
                    t0, t1 = curve.FirstParameter(), curve.LastParameter()
                    if edge.Orientation() == TopAbs_REVERSED:
                        t0, t1 = t1, t0
                    steps = 24
                    pts = [a] + [flat(_v(curve.Value(t0 + (t1 - t0) * i /
                                                     steps)))
                                 for i in range(1, steps)] + [b]
                    arr = TColgp_HArray1OfPnt(1, len(pts))
                    for i, q in enumerate(pts):
                        arr.SetValue(i + 1, gp_Pnt(*q))
                    fit = GeomAPI_Interpolate(arr, False, 1e-7)
                    fit.Perform()
                    if fit.IsDone():
                        made.Add(BRepBuilderAPI_MakeEdge(
                            fit.Curve()).Edge())
                    else:
                        made.Add(BRepBuilderAPI_MakeEdge(
                            gp_Pnt(*a), gp_Pnt(*b)).Edge())
            walk.Next()
        if not made.IsDone():
            return None
        return made.Wire()

    outer = BRepTools.OuterWire_s(TopoDS.Face_s(bend))
    wire = wire_of(outer)
    if wire is None:
        return None
    maker = BRepBuilderAPI_MakeFace(wire, True)
    if not maker.IsDone():
        return None
    for other in kernel.explore(bend, TopAbs_WIRE):
        if other.IsSame(outer):
            continue
        hole = wire_of(other)
        if hole is not None:
            maker.Add(TopoDS.Wire_s(hole.Reversed()))
    from OCP.ShapeFix import ShapeFix_Face
    fixer = ShapeFix_Face(maker.Face())
    fixer.FixOrientation()
    fixer.Perform()
    return BRepBuilderAPI_Transform(fixer.Face(), where, True).Shape()


# -------------------------------------------------------------- the flange


# Inventor's Bend Position for a flange: inside the base face's extents
# (its default: the wall's outside lines up with the edge and the base is
# trimmed back by the bend), or bent from the adjacent face (the base is
# left whole and the bend starts at the edge)
INSIDE = "inside"
ADJACENT = "adjacent"

# Inventor's 2-Bend Relief, where two bends meet at a corner
TRIM_TO_BEND = "trim"
ROUND = "round"
SQUARE = "square"
TEAR = "tear"
RELIEFS = ((TRIM_TO_BEND, "Trim to Bend"), (ROUND, "Round"),
           (TEAR, "Tear"))
POSITIONS = (INSIDE, ADJACENT)


def setback(thickness: float, radius: float, angle_deg: float) -> float:
    """How far back from where the outer faces meet a bend begins."""
    if angle_deg >= 180.0 - 1e-9:
        return radius + thickness
    return (radius + thickness) * math.tan(math.radians(angle_deg) / 2.0)


def flange_tools(shape: TopoDS_Shape, edge: TopoDS_Shape, thickness: float,
                 radius: float, angle_deg: float, height: float,
                 flip: bool = False, position: str = INSIDE,
                 trim: Tuple[float, float] = (0.0, 0.0),
                 relief: Tuple[float, float] = (0.0, 0.0),
                 cut_short: Tuple[float, float] = (0.0, 0.0),
                 reach: Tuple[float, float] = (0.0, 0.0),
                 exact: bool = False
                 ) -> Tuple[Optional[TopoDS_Shape], TopoDS_Shape]:
    """A Flange as Inventor makes it, as (what to cut away, what to add).

    A bend of ``radius`` up from ``edge`` through ``angle_deg``, then a
    wall.  The height is Inventor's default: along the wall, from where the
    outer faces of the sheet and the wall would meet.  ``edge`` is a
    straight edge where a face of the sheet meets its thickness; the wall
    bends towards that face's side, or away with ``flip``.
    ``trim`` shortens the wall at each end of the edge, where it would run
    into another flange's at a corner.  ``relief`` shortens bend and wall
    alike, and ``cut_short`` the base's cut, where something is in the
    way: see :func:`end_reliefs`.
    """
    if not _is_line(edge):
        raise KernelError("a flange needs a straight edge")
    if thickness <= 0 or radius < 0 or height <= 0:
        raise KernelError("thickness and height must be more than 0")
    if not 0.0 < angle_deg <= 180.0:
        raise KernelError("the flange angle must be between 0 and 180")
    found = _neighbours(shape)
    beside = [f for f in _faces_of(found, edge) if _kind(f) == GeomAbs_Plane]
    if len(beside) < 2:
        raise KernelError("the edge must lie between two flat faces")
    e0, e1 = edge_ends_ordered(edge)
    # the sheet's face is the broad one; the other is the thickness
    sheet, side = sorted(beside, key=kernel.face_area, reverse=True)[:2]
    mid = _mid(edge)
    n = face_normal(sheet, mid)
    s = face_normal(side, mid)
    if abs(_dot(n, s)) > 1e-6:
        raise KernelError("the edge's faces must meet square")
    if flip:
        # the same edge on the other face of the sheet, bending the other way
        e0, e1 = _add(e0, _mul(n, -thickness)), _add(e1, _mul(n, -thickness))
        n = _mul(n, -1.0)
    d = _unit(_sub(e1, e0))
    back = setback(thickness, radius, angle_deg)

    cut = None
    if position == INSIDE:
        # the base gives up the length the bend takes
        c0 = _add(e0, _mul(d, cut_short[0]))
        c1 = _add(e1, _mul(d, -cut_short[1]))
        poly = BRepBuilderAPI_MakePolygon()
        for c in (c0, c1, _add(c1, _mul(s, -back)), _add(c0, _mul(s, -back))):
            poly.Add(gp_Pnt(*c))
        poly.Close()
        strip = BRepBuilderAPI_MakeFace(poly.Wire(), True).Face()
        # a hair wider than the sheet, so nothing is left on its faces
        lift = gp_Trsf()
        lift.SetTranslation(gp_Vec(*_mul(n, 1e-4)))
        strip = BRepBuilderAPI_Transform(strip, lift, True).Shape()
        cut = BRepPrimAPI_MakePrism(
            strip, gp_Vec(*_mul(n, -(thickness + 2e-4)))).Shape()
        e0, e1 = _add(e0, _mul(s, -back)), _add(e1, _mul(s, -back))

    # The end of the sheet, square across its thickness, less any trim at
    # a corner.  The wall stops at the trim; the bend stops there too, or
    # at its own setback where that is further, so two bends meeting at a
    # corner never touch (Inventor's corner, measured).
    def end_face(t0: float, t1: float):
        a0, a1 = _add(e0, _mul(d, t0)), _add(e1, _mul(d, -t1))
        if math.dist(e0, e1) - t0 - t1 <= 1e-6:
            raise KernelError("the flange is trimmed away at its corners")
        poly = BRepBuilderAPI_MakePolygon()
        for c in (a0, a1, _add(a1, _mul(n, -thickness)),
                  _add(a0, _mul(n, -thickness))):
            poly.Add(gp_Pnt(*c))
        poly.Close()
        return BRepBuilderAPI_MakeFace(poly.Wire(), True).Face()

    bend_back = setback(thickness, radius, angle_deg)
    bend_trim = tuple(max(x, bend_back) if x > 0 and not exact else
                      max(x, 0.0) for x in trim)
    # an end with material just past it, Inventor's bend relief: bend and
    # wall stop short by the relief, so nothing is left touching the bend
    bend_trim = tuple(max(b, r) for b, r in zip(bend_trim, relief))
    end = end_face(*bend_trim)
    # ``reach`` carries the straight wall alone on past the end of the
    # edge, the bend keeping its corner: where two flanges of one feature
    # lean and would otherwise not meet (see flanges)
    wall_start = end_face(*(-x if x > 0 else max(w, r)
                            for x, w, r in zip(reach, trim, relief)))

    a = math.radians(angle_deg)
    centre = _add(e0, _mul(n, radius))
    axis = gp_Ax1(gp_Pnt(*centre), gp_Dir(*d))
    sign = 1.0 if _dot(_v(gp_Vec(*s).Rotated(axis, a / 2)), n) > 0 else -1.0
    axis = gp_Ax1(gp_Pnt(*centre), gp_Dir(*_mul(d, sign)))
    pieces = []
    if radius + thickness > 0:
        pieces.append(BRepPrimAPI_MakeRevol(end, axis, a).Shape())
    turn = gp_Trsf()
    turn.SetRotation(axis, a)
    wall_end = BRepBuilderAPI_Transform(wall_start, turn, True).Shape()
    out = _v(gp_Vec(*s).Transformed(turn))
    straight = height - back
    if straight > 1e-6:
        pieces.append(BRepPrimAPI_MakePrism(
            wall_end, gp_Vec(*_mul(out, straight))).Shape())
    if not pieces:
        raise KernelError("the flange is too short for its bend")
    tool = pieces[0] if len(pieces) == 1 else kernel.fuse_all(pieces)
    return cut, tool


def edge_ends_ordered(edge) -> Tuple[Tuple[float, float, float],
                                     Tuple[float, float, float]]:
    """An edge's ends, first and last, the same way whatever its
    orientation: what ``trim`` counts from."""
    a, b = _edge_ends(edge)
    return (a, b) if a <= b else (b, a)


def flange_wall_tip(shape: TopoDS_Shape, edge: TopoDS_Shape,
                    thickness: float, radius: float, angle_deg: float,
                    flip: bool = False, position: str = INSIDE):
    """Where a flange's height is measured from, at the middle of its
    edge, and the way its wall runs: (base, direction), for the arrow that
    drags the height.  The base is where the outer faces meet, Inventor's
    height datum, so base + direction x height is the tip.  None when the
    edge is not one a flange can stand on."""
    found = _neighbours(shape)
    beside = [f for f in _faces_of(found, edge) if _kind(f) == GeomAbs_Plane]
    if len(beside) < 2:
        return None
    sheet, side = sorted(beside, key=kernel.face_area, reverse=True)[:2]
    mid = _mid(edge)
    n = face_normal(sheet, mid)
    s = face_normal(side, mid)
    if flip:
        mid = _add(mid, _mul(n, -thickness))
        n = _mul(n, -1.0)
    a = math.radians(angle_deg)
    # the wall runs as the side's normal does, turned up through the angle
    out = _add(_mul(s, math.cos(a)), _mul(n, math.sin(a)))
    base = _add(mid, _mul(n, -thickness))      # the outer face, at the edge
    if position == ADJACENT:
        base = _add(base, _mul(s, setback(thickness, radius, angle_deg)))
    return base, _unit(out)


def _meetings(ends, limit: float = 0.0):
    """Where the picked edges meet, as {(edge, end): (other edge, its end,
    the corner)}: at an end they share, or, when both stop short of it by
    no more than ``limit``, where their two lines cross.  The tops of
    walls parted by a corner gap are such a pair: a flange on them meets
    at that corner as though they ran on to it."""
    out = {}
    for i in range(len(ends)):
        for j in range(i + 1, len(ends)):
            found = None
            for n in (0, 1):
                for m in (0, 1):
                    if math.dist(ends[i][n], ends[j][m]) < 1e-6:
                        found = (n, m, ends[i][n])
            if found is None and limit > 0.0:
                found = _lines_meet(ends[i], ends[j], limit)
            if found is not None:
                n, m, x = found
                out[(i, n)] = (j, m, x)
                out[(j, m)] = (i, n, x)
    return out


def _crossing(pa, da, pb, db):
    """Where two lines, through ``pa`` along ``da`` and ``pb`` along
    ``db``, cross; None where they are parallel or pass each other."""
    cross = _cross(da, db)
    denom = _dot(cross, cross)
    if denom < 1e-12:
        return None
    w = _sub(pb, pa)
    ta = _dot(_cross(w, db), cross) / denom
    tb = _dot(_cross(w, da), cross) / denom
    on_a = _add(pa, _mul(da, ta))
    if math.dist(on_a, _add(pb, _mul(db, tb))) > 1e-6:
        return None
    return on_a


def _lines_meet(a, b, limit: float):
    """Where the lines of two segments cross, if each segment's nearer end
    is within ``limit`` of it and short of it: (which end of a, which of
    b, the point)."""
    da = _sub(a[1], a[0])
    db = _sub(b[1], b[0])
    cross = _cross(da, db)
    denom = _dot(cross, cross)
    if denom < 1e-12:
        return None
    w = _sub(b[0], a[0])
    ta = _dot(_cross(w, db), cross) / denom
    tb = _dot(_cross(w, da), cross) / denom
    pa = _add(a[0], _mul(da, ta))
    pb = _add(b[0], _mul(db, tb))
    if math.dist(pa, pb) > 1e-6:
        return None                 # skew: they never meet
    n = 0 if math.dist(a[0], pa) < math.dist(a[1], pa) else 1
    m = 0 if math.dist(b[0], pb) < math.dist(b[1], pb) else 1
    if math.dist(a[n], pa) > limit or math.dist(b[m], pb) > limit:
        return None
    # the corner lies past both ends, not along either edge
    if (0.0 < ta < 1.0) or (0.0 < tb < 1.0):
        return None
    return n, m, pa


def corner_trims(edges: Sequence[TopoDS_Shape], thickness: float,
                 radius: float, angle_deg: float,
                 position: str = INSIDE,
                 gap: Optional[float] = None) -> List[Tuple[float, float]]:
    """How far each of several flanges stops short of a corner it shares
    with another, so their bends and walls do not run into each other.

    Inventor's rule, measured: the wall and its bend end the thickness
    plus the corner gap over root two from the corner, whatever the bend
    radius, leaving the gap between the walls across the mitre.  The gap
    is Inventor's GapSize, the thickness unless given.
    """
    gap = thickness if gap is None else gap
    trim = thickness + gap / math.sqrt(2.0)
    ends = [edge_ends_ordered(e) for e in edges]
    meet = _meetings(ends, _MEET * thickness)
    out = []
    for i, (a, b) in enumerate(ends):
        trims = []
        for n, point in enumerate((a, b)):
            if (i, n) in meet:
                # counted from the corner, which may lie past the end
                short = math.dist(point, meet[(i, n)][2])
                trims.append(max(trim - short, 0.0))
            else:
                trims.append(0.0)
        out.append((trims[0], trims[1]))
    return out


# how far short of a corner two picked edges may stop and still meet
# there, in sheet thicknesses
_MEET = 6.0


def corner_mitres(edges: Sequence[TopoDS_Shape], gap: float,
                  limit: float = 0.0):
    """For each flange's edge, the corners it shares with another as
    (which end, the corner, the way towards this flange's side).

    Two flanges of one feature have the same angle, height and sheet, so
    at a corner they are mirror images of each other across the plane
    through the corner that halves the angle between the two edges, the
    plane square to the difference of their directions.  Where the two
    walls meet lies in that plane, at any flange angle, so it is where
    each is cut: each keeps what is more than half the gap to its own
    side."""
    ends = [edge_ends_ordered(e) for e in edges]
    meet = _meetings(ends, limit)
    out = []
    for i, (a, b) in enumerate(ends):
        mine = []
        for n in (0, 1):
            other_end = b if n == 0 else a
            if (i, n) not in meet:
                continue
            j, m, point = meet[(i, n)]
            theirs = ends[j][1 - m]
            along = _unit(_sub(other_end, point))
            across = _unit(_sub(theirs, point))
            away = _sub(along, across)
            if math.sqrt(_dot(away, away)) < 1e-6:
                continue            # in line: no corner to mitre
            away = _unit(away)
            shifted = tuple(point[k] + away[k] * gap / 2.0
                            for k in range(3))
            mine.append((n, shifted, away))
        out.append(mine)
    return out


def _mitre_block(point, away, size: float = 1.0e5) -> TopoDS_Shape:
    """A block on the far side of the plane through ``point`` square to
    ``away``: what a mitre cuts off."""
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox
    from OCP.gp import gp_Ax2
    normal = gp_Dir(*[-c for c in away])
    ref = gp_Dir(1, 0, 0) if abs(normal.X()) < 0.9 else gp_Dir(0, 1, 0)
    xdir = normal.Crossed(ref)
    corner = gp_Pnt(*point).Translated(
        gp_Vec(xdir).Multiplied(-size / 2.0)).Translated(
        gp_Vec(normal.Crossed(xdir)).Multiplied(-size / 2.0))
    return BRepPrimAPI_MakeBox(gp_Ax2(corner, normal, xdir), size, size,
                               size).Shape()


def end_reliefs(shape: TopoDS_Shape, edge: TopoDS_Shape, thickness: float,
                radius: float, angle_deg: float, height: float,
                flip: bool = False, position: str = INSIDE,
                gap: Optional[float] = None
                ) -> Tuple[Tuple[float, float], Tuple[float, float]]:
    """How far a flange stops short at each end of its edge where it
    would run into the sheet: ((bend and wall, the base's cut), the same
    at the other end), each counted in from that end.

    The sheet can carry on past an end, where the edge runs into a rounded
    corner: a bend made the full length of the edge stands against it with
    nothing between.  Or a flange made before can stand in the way, its
    bend rising beside the edge or just past its end.  Either is a body
    that cannot be folded or laid flat.  Inventor puts a bend relief
    there; here the bend and wall stop the gap short of whatever is in the
    way, and the base is cut only up to it, leaving the same clearance.  A
    plain square corner has nothing past it and is left as it is.
    """
    gap = thickness if gap is None else gap
    none = ((0.0, 0.0), (0.0, 0.0))
    found = _neighbours(shape)
    beside = [f for f in _faces_of(found, edge) if _kind(f) == GeomAbs_Plane]
    if len(beside) < 2 or gap <= 0:
        return none
    sheet, side = sorted(beside, key=kernel.face_area, reverse=True)[:2]
    mid = _mid(edge)
    n = face_normal(sheet, mid)
    s = face_normal(side, mid)
    e0, e1 = edge_ends_ordered(edge)
    if flip:
        e0, e1 = _add(e0, _mul(n, -thickness)), _add(e1, _mul(n, -thickness))
        n = _mul(n, -1.0)
    d = _unit(_sub(e1, e0))
    length = math.dist(e0, e1)
    back = setback(thickness, radius, angle_deg)
    # across the edge, where the bend and wall stand: inside the sheet's
    # outline for Inside, outside it for Adjacent; a hair in from every
    # face that only touches
    eps = 1e-3
    s0, s1 = (-back + eps, -eps) if position == INSIDE else (eps, back - eps)
    rise = max(height, back) + thickness

    def found_in(t0, t1, n0, n1) -> List[Tuple[float, float]]:
        """Each piece of the sheet in a block along the edge from t0 to
        t1, between n0 and n1 off the sheet's face: its span along the
        edge."""
        poly = BRepBuilderAPI_MakePolygon()
        for t, q in ((t0, s0), (t1, s0), (t1, s1), (t0, s1)):
            poly.Add(gp_Pnt(*_add(_add(_add(e0, _mul(d, t)), _mul(s, q)),
                                  _mul(n, n0))))
        poly.Close()
        face = BRepBuilderAPI_MakeFace(poly.Wire(), True).Face()
        probe = BRepPrimAPI_MakePrism(face,
                                      gp_Vec(*_mul(n, n1 - n0))).Shape()
        try:
            common = kernel.boolean(shape, probe, "intersect")
        except Exception:
            return []
        if not kernel.is_valid(common):
            return []
        spans = []
        for piece in kernel.explore(common, TopAbs_SOLID):
            if kernel.volume(piece) <= 1e-6:
                continue
            box = kernel.bounding_box(piece)
            ts = [_dot(_sub((x, y, z), e0), d)
                  for x in (box[0], box[3]) for y in (box[1], box[4])
                  for z in (box[2], box[5])]
            spans.append((min(ts), max(ts)))
        return spans

    # the sheet itself just past each end, and anything standing above the
    # sheet anywhere along the edge or just past it
    # A bend standing above the sheet beside the edge is only seen once it
    # has risen off it, a little after it starts, so the cut stops half
    # the gap before it: the bend keeps all of its root, and the sheet it
    # stands on.  One just past the end has its root past the end too.
    in_way = [(t0, t1, 0.0) for t0, t1 in
              found_in(-gap, -eps, -thickness + eps, -eps)
              + found_in(length + eps, length + gap, -thickness + eps, -eps)]
    in_way += [(t0, t1, gap / 2.0) for t0, t1 in
               found_in(-gap, length + gap, eps, rise)]
    # each end's way is blocked from where the nearest thing in it begins
    blocked = [None, None]
    for t0, t1, margin in in_way:
        if (t0 + t1) / 2.0 > length / 2.0:
            here = length - t0 + margin if t0 < length - eps else 0.0
            blocked[1] = here if blocked[1] is None else max(blocked[1],
                                                             here)
        else:
            here = t1 + margin if t1 > eps else 0.0
            blocked[0] = here if blocked[0] is None else max(blocked[0],
                                                             here)
    return tuple((b + gap, b) if b is not None else (0.0, 0.0)
                 for b in blocked)


def flanges(shape: TopoDS_Shape, edges: Sequence[TopoDS_Shape],
            thickness: float, radius: float, angle_deg: float,
            height: float, flip: bool = False,
            position: str = INSIDE,
            gap: Optional[float] = None,
            corner: str = "meet", relief: str = TRIM_TO_BEND,
            relief_size: Optional[float] = None,
            k: float = 0.44) -> TopoDS_Shape:
    """The body with a flange on every edge, as one Flange feature makes
    them: worked out on the body as it was, then cut and added together.

    Where two bends meet at a shared corner, ``relief`` is the shape cut
    there, Inventor's 2-Bend Relief: Trim to Bend (each bend ended at the
    other's bend line), Round (a hole of ``relief_size`` through the ends
    of both bends, see round_place), or Tear (the gap between the walls
    carried down through the bends to the sheet).  Square, no longer
    offered, is made as Round.

    Edges picked together that share a corner meet there, at any flange
    angle, as Inventor's do: each wall and its bend is carried on past the
    end of its edge until it reaches its neighbour, and the two are parted
    by the corner gap where they meet.  At 90 degrees that is the corner
    it always was; leaning out, at 45 say, the walls no longer stop at the
    ends of their edges with nothing between them.  ``corner`` "square"
    is the old way, each stopped short at its own edge."""
    if relief == SQUARE:
        relief = ROUND          # Square is no longer offered
    trims = corner_trims(edges, thickness, radius, angle_deg, position, gap)
    size = relief_size if relief_size else relief_default(
        thickness, radius, angle_deg, k, relief)
    # square on, the corner is Inventor's as measured; only leaning walls,
    # in or out, are carried on to meet.  Edges on faces at an angle to each other, the tops of leaning walls
    # say, never meet square: their flanges meet at the mitre too
    flat_base = _one_plane(shape, edges, thickness, flip)
    gap_used = thickness if gap is None else gap
    meetings = _meetings([edge_ends_ordered(e) for e in edges],
                         _MEET * thickness)
    meet = corner != "square" and (abs(angle_deg - 90.0) > 1e-6
                                   or not flat_base)
    mitres = corner_mitres(edges, thickness if gap is None else gap,
                           _MEET * thickness) \
        if meet else [[] for _e in edges]
    # far enough on to reach any neighbour, whatever the angle
    reach = height + radius + 2.0 * thickness
    # Each corner is drawn in the flat, as it is cut: Trim to Bend a plain
    # square notch whose inside corner is where the two bend lines cross,
    # wall and bend ending together; Round and Square that notch with a
    # hole centred on its inside corner; Tear the walls parted by the gap
    # and the gap carried on, as wide, down through the bends to the
    # sheet, where the two bends run together.  Every cut stands square on
    # the sheet.
    # (the corner of the sheet between two bends is only drawn where they
    # bend from one flat face; elsewhere the mitre parts them, bends too)
    corners = _corner_frames(
        shape, edges, thickness, radius, angle_deg, flip, position, k) \
        if flat_base else []
    trims = [list(x) for x in trims]
    ahead = [[0.0, 0.0] for _e in edges]
    for c in corners:
        if meet:
            # the walls meet at the mitre, cut square across it; each
            # bend is carried on past the corner with its wall, and is cut
            # back from where that wall's end meets it
            c["wall"] = _mitre_wall(c, thickness if gap is None else gap)
            c["from"] = -reach - 1.0
            # the mitre ends the wall, the corner the bend: no trim
            trims[c["edge_i"]][c["end"]] = 0.0
        else:
            # the walls reach in to the miter gap, past where their bends
            # end.  The gap is between the walls, measured from where their
            # outsides meet: walls Adjacent to the edge stand that far out
            # past the sheet's corner, and reach on past its end to there
            out = setback(thickness, radius, angle_deg) \
                if position != INSIDE else 0.0
            c["wall"] = trims[c["edge_i"]][c["end"]] - out
            if out > 0.0:
                # made on past the end, and cut back square to the wall's
                # end below, bend and wall together
                trims[c["edge_i"]][c["end"]] = 0.0
                ahead[c["edge_i"]][c["end"]] = max(-c["wall"], 0.0) + out
                c["cut_at"] = c["wall"]
    trims = [tuple(x) for x in trims]
    made = []
    for e, trim, cuts in zip(edges, trims, mitres):
        ends = end_reliefs(shape, e, thickness, radius, angle_deg, height,
                           flip, position, gap)
        # a corner shared with another of these flanges is seen to by its
        # own trim, or the corner drawn for it; elsewhere the flange still
        # stops short of the sheet it would run into
        drawn = {(c["edge_i"], c["end"]) for c in corners}
        ends = [(0.0, 0.0) if t or (len(made), n) in drawn else end
                for n, (end, t) in enumerate(zip(ends, trim))]
        extend = tuple(reach if any(k == n for k, _p, _m in cuts)
                       else ahead[len(made)][n] for n in range(2))
        cut, tool = flange_tools(
            shape, e, thickness, radius, angle_deg, height, flip, position,
            trim, tuple(r for r, _c in ends), tuple(c for _r, c in ends),
            extend)
        for c in corners:
            if c["edge_i"] == len(made) and "cut_at" in c:
                tool = kernel.boolean(tool, _mitre_block(
                    _add(c["c"], _mul(c["dd"], c["cut_at"])), c["dd"]),
                    "cut")
            elif c["edge_i"] == len(made) and "from" in c:
                # carried on to meet, the bend goes on with its wall, for
                # the corner below to cut as it needs
                ends_k = edge_ends_ordered(e)
                upto = _dot(_sub(ends_k[c["end"]], _sub(
                    c["c"], _add(_mul(c["s"], -c["back"]),
                                 _mul(c["v0"], -c["r"])))), c["dd"])
                try:
                    tool = _one_face_each(kernel.fuse_all([
                        tool, _bend_band(c, c["from"], upto + 1e-3)]))
                except KernelError:
                    pass
        for end, point, away in cuts:
            # The mitre cuts the wall.  Where the corner below makes the
            # bend's end (see _corner_tool) that is all; elsewhere the
            # bend is cut square across half the gap short of the corner,
            # so the two bends never run into each other
            framed = [c for c in corners
                      if c["edge_i"] == len(made) and c["end"] == end]
            if framed:
                # the mitre drawn from the bend, as Corner Seam draws it
                fr = framed[0]
                fr["va"] = _turn(fr["v0"], fr["D"], fr["a"])
                fr["up"] = _cross(fr["D"], fr["va"])
                tool = _mitre_cut_wall(tool, fr, gap_used)
                continue
            stop = None
            whole = False
            if not framed and (len(made), end) in meetings:
                ends = edge_ends_ordered(e)
                j, m, corner_at = meetings[(len(made), end)]
                along = _unit(_sub(ends[1 - end], corner_at))
                theirs = edge_ends_ordered(edges[j])
                across = _unit(_sub(theirs[1 - m], corner_at))
                # never past the end of the edge it bends from: a bend
                # needs sheet to bend from
                short = max(gap_used / 2.0, math.dist(corner_at, ends[end]))
                if _folds_towards(shape, e, across, thickness, angle_deg,
                                  flip):
                    # folded in towards the other, the two bends turn into
                    # the same corner: this one stops clear of the other's
                    # whole bend, and half the gap more, cut square
                    clear = _bend_reach(shape, edges[j], corner_at, along,
                                        thickness, radius, angle_deg, flip,
                                        position)
                    if clear is None:
                        whole = True
                    else:
                        short = max(short, clear + gap_used / 2.0)
                if not whole:
                    stop = (_add(corner_at, _mul(along, short)), along)
            tool = _square_end(tool, shape, e, thickness, angle_deg, flip,
                               point, away, stop, whole)
        made.append((cut, tool))
    for stage in ("add", "cut"):
        for c in corners:
            cut, tool = made[c["edge_i"]]
            made[c["edge_i"]] = (cut, _corner_tool(tool, c, relief, size,
                                                   stage))
    if relief == TEAR:
        # the frames come in pairs, the two flanges of each corner
        floors = [_tear_floor(corners[n], corners[n + 1])
                  for n in range(0, len(corners) - 1, 2)]
        floors = [q for q in floors if q is not None]
        if floors:
            made.append((kernel.fuse_all(floors) if len(floors) > 1
                         else floors[0], None))
    body = shape
    cuts = [c for c, _t in made if c is not None]
    if cuts:
        body = kernel.boolean(body, cuts[0] if len(cuts) == 1
                              else kernel.fuse_all(cuts), "cut")
    adds = [t for _c, t in made if t is not None]
    body = kernel.boolean(body, adds[0] if len(adds) == 1
                          else kernel.fuse_all(adds), "join")
    if relief == SQUARE:
        holes = corner_reliefs(shape, edges, thickness, radius, angle_deg,
                               flip, position, relief, size)
    elif relief == ROUND:
        holes = [_round_in_sheet(c, size) for c in corners]
    else:
        holes = []
    if holes:
        # through the flat of the sheet, square to it; the bends and
        # walls already end square at its edge
        flat = kernel.boolean(shape, kernel.fuse_all(cuts), "cut") \
            if cuts else shape
        try:
            keep = kernel.boolean(kernel.fuse_all(holes)
                                  if len(holes) > 1 else holes[0], flat,
                                  "intersect")
        except KernelError:
            keep = None         # the hole does not reach into the sheet
        if keep is not None and kernel.volume(keep) > 1e-9:
            body = kernel.boolean(body, keep, "cut")
    body = _without_remnants(body, len(kernel.explore(shape, TopAbs_SOLID)))
    # the corners leave faces split that are one, and slivers of no size
    return _one_face_each(_no_slivers(body)) if corners else body


def _one_plane(shape, edges, thickness: float, flip: bool) -> bool:
    """Whether the edges all lie on faces of one plane."""
    planes = []
    for e in edges:
        try:
            a, _b, n, _s = _sheet_edge(shape, e, thickness, flip)
        except KernelError:
            continue
        planes.append((n, _dot(a, n)))
    return all(abs(abs(_dot(n, planes[0][0])) - 1.0) < 1e-6
               and abs(abs(level) - abs(planes[0][1])) < 1e-4
               for n, level in planes[1:]) if planes else True


def _bend_reach(shape, edge, corner, along, thickness: float, radius: float,
                angle_deg: float, flip: bool, position: str):
    """How far ``along`` from ``corner`` a flange's bend on ``edge`` can
    reach at most: its axis, and its outside radius on."""
    try:
        e0, e1, n, s = _sheet_edge(shape, edge, thickness, flip)
    except KernelError:
        return None
    back = setback(thickness, radius, angle_deg) if position == INSIDE \
        else 0.0
    axis = _add(_add(e0, _mul(s, -back)), _mul(n, radius))
    return _dot(_sub(axis, corner), along) + radius + thickness


def _folds_towards(shape, edge, across, thickness: float, angle_deg: float,
                   flip: bool) -> bool:
    """Whether a flange on ``edge`` folds over towards ``across``, the way
    its neighbour at a corner runs."""
    try:
        _a, _b, n, s = _sheet_edge(shape, edge, thickness, flip)
    except KernelError:
        return False
    a = math.radians(angle_deg)
    up = _add(_mul(s, math.cos(a)), _mul(n, math.sin(a)))
    return _dot(up, across) > 1e-6


def _square_end(tool, shape, edge, thickness: float, angle_deg: float,
                flip: bool, point, away, stop=None, whole: bool = False):
    """A flange's wall cut off where it meets its neighbour, square to its
    own face, as a plasma or a laser cuts sheet: the cut is the plane
    through the line where the wall's middle meets the halfway plane
    (through ``point``, square to ``away``), standing square on the wall.
    A cut on the halfway plane itself would bevel the end, which no
    cutter can make."""
    try:
        _a, _b, n, s = _sheet_edge(shape, edge, thickness, flip)
    except KernelError:
        return kernel.boolean(tool, _mitre_block(point, away), "cut")
    d = _unit(_sub(*reversed(edge_ends_ordered(edge))))
    a = math.radians(angle_deg)
    up = _add(_mul(s, math.cos(a)), _mul(n, math.sin(a)))
    w = _unit(_cross(d, up))                  # square to the wall
    m = _sub(away, _mul(w, _dot(away, w)))   # the halfway plane's way,
    if math.sqrt(_dot(m, m)) < 1e-9:          # laid onto the wall
        return tool
    m = _unit(m)
    # the wall's middle: halfway between its two broad faces
    levels = []
    for f in kernel.faces(tool):
        if _kind(f) != GeomAbs_Plane:
            continue
        c = kernel.shape_centre(f)
        if abs(abs(_dot(face_normal(f, c), w)) - 1.0) < 1e-6:
            levels.append((kernel.face_area(f), _dot(c, w), c))
    if not levels:
        return tool
    # the wall's two broad faces, the largest: any other face that way
    # (a sliver of the sheet beside it) is not the wall
    levels.sort(key=lambda x: -x[0])
    # its other broad face is the sheet's thickness from the first
    other = [x for x in levels[1:]
             if abs(abs(x[1] - levels[0][1]) - thickness) < 1e-4]
    broad = [levels[0]] + (other[:1] or [
        x for x in levels[1:] if abs(x[1] - levels[0][1]) > 1e-6][:1])
    walls = [round(v, 6) for _a, v, _c in broad]
    levels = [(v, c) for _a, v, c in broad]
    mid = (min(v for v, _c in levels) + max(v for v, _c in levels)) / 2.0
    c = levels[0][1]
    on_wall = _add(c, _mul(w, mid - _dot(c, w)))
    along = _dot(d, away)
    if abs(along) < 1e-9:
        return tool
    x = _add(on_wall, _mul(d, _dot(_sub(point, on_wall), away) / along))
    # The gap is between the walls' inside corners, the nearest: the face
    # of the wall that leans towards the other comes half the thickness
    # times that lean nearer the halfway plane than the middle, so the
    # cut steps back by as much
    half_t = thickness / 2.0
    lean = abs(_dot(w, away))
    toward = _dot(m, away)
    if toward > 1e-9:
        x = _add(x, _mul(m, half_t * lean / toward))
    cutter = _mitre_block(x, m)
    # the wall only, from where its bend ends: the bend's own corner is
    # cut square to the sheet by the corner (see _corner_tool), which this
    # plane, slanting through the bend, would bevel
    bottom = None
    for f in kernel.faces(tool):
        if _kind(f) != GeomAbs_Plane:
            continue
        c = kernel.shape_centre(f)
        if abs(abs(_dot(face_normal(f, c), w)) - 1.0) < 1e-6 and \
                round(_dot(c, w), 6) in walls:
            for v in kernel.vertices(f):
                q = kernel.vertex_point(v)
                if bottom is None or _dot(q, up) < _dot(bottom, up):
                    bottom = q
    if bottom is not None and not whole:
        above = _mitre_block(bottom, _mul(up, -1.0))
        cutter = kernel.boolean(cutter, above, "intersect")
        if stop is not None:
            # the bend below: cut square across its run at ``stop``
            # (a point, the way away from the corner)
            below = _mitre_block(bottom, up)
            short = _mitre_block(stop[0], stop[1])
            try:
                cutter = kernel.fuse_all([cutter, kernel.boolean(
                    short, below, "intersect")])
            except KernelError:
                pass
    return kernel.boolean(tool, cutter, "cut")


def _shared_corners(edges: Sequence[TopoDS_Shape], limit: float = 0.0):
    """Each corner two of the edges share: (i, j, the corner, along i,
    along j), the directions pointing away from the corner.  With
    ``limit``, also where they stop short of it (see _meetings)."""
    ends = [edge_ends_ordered(e) for e in edges]
    out = []
    for (i, n), (j, m, p) in sorted(_meetings(ends, limit).items()):
        if j < i:
            continue
        oi, oj = ends[i][1 - n], ends[j][1 - m]
        out.append((i, j, p, _unit(_sub(oi, p)), _unit(_sub(oj, p))))
    return out


def _relief_centre(shape, edges, i, j, p, di, dj, thickness, radius,
                   angle_deg, flip, position):
    back = setback(thickness, radius, angle_deg) if position == INSIDE \
        else 0.0
    _a, _b, n, si = _sheet_edge(shape, edges[i], thickness, flip)
    _c, _d, _n, sj = _sheet_edge(shape, edges[j], thickness, flip)
    a = _add(p, _mul(si, -back))
    b = _add(p, _mul(sj, -back))
    cross = _cross(di, dj)
    denom = _dot(cross, cross)
    if denom < 1e-12:
        return None
    s_ = _dot(_cross(_sub(b, a), dj), cross) / denom
    return _add(a, _mul(di, s_)), n


def corner_reliefs(shape, edges, thickness: float, radius: float,
                   angle_deg: float, flip: bool, position: str,
                   kind: str, size: float) -> List[TopoDS_Shape]:
    """The 2-bend relief at each shared corner, as solids to cut from the
    flat of the sheet: a round hole or a square one of ``size``, centred
    where the two bend lines cross."""
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeCylinder
    from OCP.gp import gp_Ax2
    back = setback(thickness, radius, angle_deg) if position == INSIDE \
        else 0.0
    out = []
    for i, j, p, di, dj in _shared_corners(edges):
        try:
            _a, _b, n, si = _sheet_edge(shape, edges[i], thickness, flip)
            _c, _d, _n, sj = _sheet_edge(shape, edges[j], thickness, flip)
        except KernelError:
            continue
        # the bend lines: each edge moved in from the side by the setback;
        # where they cross, in the sheet's plane
        a = _add(p, _mul(si, -back))
        b = _add(p, _mul(sj, -back))
        # a + s di = b + u dj  ->  solve in the plane
        cross = _cross(di, dj)
        denom = _dot(cross, cross)
        if denom < 1e-12:
            continue
        w = _sub(b, a)
        s_ = _dot(_cross(w, dj), cross) / denom
        centre = _add(a, _mul(di, s_))
        # through the whole thickness, and a hair past both faces
        low = _add(centre, _mul(n, -(2.0 * thickness)))
        tall = 4.0 * thickness
        if kind == ROUND:
            out.append(BRepPrimAPI_MakeCylinder(
                gp_Ax2(gp_Pnt(*low), gp_Dir(*n)), size / 2.0, tall).Shape())
        else:
            half = size / 2.0
            corners = [_add(low, _add(_mul(di, x), _mul(dj, y)))
                       for x, y in ((-half, -half), (half, -half),
                                    (half, half), (-half, half))]
            poly = BRepBuilderAPI_MakePolygon()
            for c in corners:
                poly.Add(gp_Pnt(*c))
            poly.Close()
            face = BRepBuilderAPI_MakeFace(poly.Wire(), True).Face()
            out.append(BRepPrimAPI_MakePrism(
                face, gp_Vec(*_mul(n, tall))).Shape())
    return out


def _turn(v, axis, angle: float):
    """``v`` turned by ``angle`` about the unit ``axis`` (right hand)."""
    c, s = math.cos(angle), math.sin(angle)
    return _add(_add(_mul(v, c), _mul(_cross(axis, v), s)),
                _mul(axis, _dot(axis, v) * (1.0 - c)))


def _frame(centre, along, start, out, thickness: float, radius: float,
           angle_deg: float, k: float, **more) -> Dict[str, Any]:
    """A bend at a corner, to draw on: ``centre`` on its axis level with
    the corner, ``along`` the edge away from the corner, ``start`` the way
    from the axis to the sheet where the bend begins and ``out`` the
    sheet's outward way across the edge, where the bend has turned it at
    90 degrees.  A point of the bend is (x along, angle turned, radius)."""
    f = {"c": centre, "dd": along, "v0": start, "s": out,
         "D": _unit(_cross(start, out)), "r": radius, "t": thickness,
         "a": math.radians(angle_deg), "rn": radius + k * thickness}
    f.update(more)
    return f


def _bend_point(f, x: float, angle: float, rho: float):
    return _add(_add(f["c"], _mul(f["dd"], x)),
                _mul(_turn(f["v0"], f["D"], angle), rho))


# Round: how far the circle's centre sits off where the bend lines cross,
# towards the corner on the diagonal, as a share of the bend's flat length.
# The circle runs through the ends of both bends, and crosses the edge of
# the sheet at 60 degrees, so no sharp wedge of bend is left beside it.
ROUND_OFF = 1.0 / (1.0 + math.sqrt(3.0))


def relief_default(thickness: float, radius: float, angle_deg: float,
                   k: float = 0.44, relief: str = "square") -> float:
    """A Round or Square corner relief's size when none is given.  Square:
    as wide as the bend is long laid flat.  Round: the circle through the
    ends of both bends that meets the edge of the sheet at 60 degrees (see
    :func:`round_place`)."""
    flat = math.radians(angle_deg) * (radius + k * thickness)
    if relief == ROUND:
        flat *= 2.0 * math.hypot(ROUND_OFF, 1.0 - ROUND_OFF)
    return max(flat, thickness)


def round_place(flat: float, size: float) -> float:
    """Round: how far the centre of a circle of ``size`` sits off where the
    bend lines cross, along each, towards the corner, for a bend ``flat``
    long laid flat.  As near the crossing as still reaches the ends of
    both bends; a circle too small for that sits in the middle."""
    r = size / 2.0
    under = 2.0 * r * r - flat * flat
    if under < 0.0:
        return flat / 2.0
    return min(max((flat - math.sqrt(under)) / 2.0, 0.0), flat / 2.0)


def _corner_frames(shape, edges, thickness: float, radius: float,
                   angle_deg: float, flip: bool, position: str, k: float):
    """For each flange at each corner it shares with another: its bend's
    frame (see :func:`_frame`), which edge and end, ``xc`` how far along
    from the corner the other's bend line crosses its own, and what the
    diagonal between the two needs."""
    back = setback(thickness, radius, angle_deg) if position == INSIDE \
        else 0.0
    out = []
    for i, j, p, di, dj in _shared_corners(edges, _MEET * thickness):
        try:
            found = _relief_centre(shape, edges, i, j, p, di, dj, thickness,
                                   radius, angle_deg, flip, position)
        except KernelError:
            continue
        if found is None:
            continue
        cross_at, _n = found
        for kk, d_me, d_other in ((i, di, dj), (j, dj, di)):
            try:
                e0, e1, n, s = _sheet_edge(shape, edges[kk], thickness, flip)
            except KernelError:
                continue
            ends = edge_ends_ordered(edges[kk])
            end = 0 if math.dist(p, ends[0]) < math.dist(p, ends[1]) else 1
            at = e0 if end == 0 else e1
            # where the edge stops short of the corner: from the corner
            at = _sub(at, _mul(d_me, math.dist(p, ends[end])))
            m = _sub(d_me, d_other)
            if math.sqrt(_dot(m, m)) < 1e-9:
                continue
            m = _unit(m)
            out.append(_frame(
                _add(_add(at, _mul(s, -back)), _mul(n, radius)), d_me,
                _mul(n, -1.0), s, thickness, radius, angle_deg, k,
                edge_i=kk, end=end, xc=_dot(_sub(cross_at, p), d_me),
                back=back, ms=_dot(m, s), md=_dot(m, d_me)))
    return out


def _sector(f, x: float, a0: float, a1: float, rho0: float, rho1: float):
    """The slice of a bend's corner square across its axis at ``x``:
    turned from ``a0`` to ``a1``, from radius ``rho0`` out to ``rho1``."""
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeEdge, \
        BRepBuilderAPI_MakeWire
    from OCP.GC import GC_MakeArcOfCircle

    def at(angle, rho):
        return gp_Pnt(*_bend_point(f, x, angle, rho))

    mid = (a0 + a1) / 2.0
    wire = BRepBuilderAPI_MakeWire()
    wire.Add(BRepBuilderAPI_MakeEdge(at(a0, rho0), at(a0, rho1)).Edge())
    wire.Add(BRepBuilderAPI_MakeEdge(GC_MakeArcOfCircle(
        at(a0, rho1), at(mid, rho1), at(a1, rho1)).Value()).Edge())
    wire.Add(BRepBuilderAPI_MakeEdge(at(a1, rho1), at(a1, rho0)).Edge())
    if rho0 > 1e-9:
        wire.Add(BRepBuilderAPI_MakeEdge(GC_MakeArcOfCircle(
            at(a1, rho0), at(mid, rho0), at(a0, rho0)).Value()).Edge())
    return wire.Wire()


def _loft(f, xs, upto) -> Optional[TopoDS_Shape]:
    """What lies in a bend, at each x of ``xs``, from where it starts up
    to the angle ``upto(x)``: a cut square to the sheet all the way, since
    every slice is cut along the radius."""
    from OCP.BRepOffsetAPI import BRepOffsetAPI_ThruSections
    rho0 = max(f["r"] - 0.5 * f["t"], 0.0)
    rho1 = f["r"] + 1.5 * f["t"]
    maker = BRepOffsetAPI_ThruSections(True, False, 1e-6)
    for x in xs:
        maker.AddWire(_sector(f, x, -0.3, max(upto(x), 1e-4), rho0, rho1))
    maker.CheckCompatibility(False)
    maker.Build()
    if not maker.IsDone():
        return None
    return maker.Shape()


def _loft_band(f, xs, lo, hi) -> Optional[TopoDS_Shape]:
    """As :func:`_loft`, between the angles ``lo(x)`` and ``hi(x)``, both
    smooth over ``xs``; where they meet the slice is kept a hair wide."""
    from OCP.BRepOffsetAPI import BRepOffsetAPI_ThruSections
    rho0 = max(f["r"] - 0.5 * f["t"], 0.0)
    rho1 = f["r"] + 1.5 * f["t"]
    maker = BRepOffsetAPI_ThruSections(True, False, 1e-6)
    for x in xs:
        a0, a1 = lo(x), hi(x)
        if a1 < a0 + 1e-5:
            mid = (a0 + a1) / 2.0
            a0, a1 = mid - 5e-6, mid + 5e-6
        maker.AddWire(_sector(f, x, a0, a1, rho0, rho1))
    maker.CheckCompatibility(False)
    maker.Build()
    if not maker.IsDone():
        return None
    shape = maker.Shape()
    if kernel.volume(shape) < 0.0:
        from OCP.BRepLib import BRepLib
        from OCP.TopoDS import TopoDS
        solid = TopoDS.Solid_s(kernel.explore(shape, TopAbs_SOLID)[0])
        BRepLib.OrientClosedSolid_s(solid)
        shape = solid
    return shape


def _bend_piece(f, x0: float, x1: float) -> TopoDS_Shape:
    """The bend between ``x0`` and ``x1`` along from the corner."""
    r, t = f["r"], f["t"]
    poly = BRepBuilderAPI_MakePolygon()
    for x, rho in ((x0, r), (x1, r), (x1, r + t), (x0, r + t)):
        poly.Add(gp_Pnt(*_bend_point(f, x, 0.0, rho)))
    poly.Close()
    face = BRepBuilderAPI_MakeFace(poly.Wire(), True).Face()
    return BRepPrimAPI_MakeRevol(
        face, gp_Ax1(gp_Pnt(*f["c"]), gp_Dir(*f["D"])), f["a"]).Shape()


def _relief_cut(f, relief: str, size: float):
    """Round or Square: the part of the hole centred where the bend lines
    cross that lies in this flange, as (in the bend, in the wall), cut
    square to the sheet: in the flat it is a round or square hole of
    ``size``."""
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeCylinder
    from OCP.gp import gp_Ax2
    half = size / 2.0
    xc, rn, a = f["xc"], f["rn"], f["a"]
    # nothing of this flange lies nearer the corner than its bend line
    x_clip = xc - min(half, 0.5 * f["t"])
    rho0 = max(f["r"] - 0.5 * f["t"], 0.0)
    rho1 = f["r"] + 1.5 * f["t"]
    bend_cut = wall_cut = None
    if relief == ROUND:
        # in the flat the circle's centre sits off where the bend lines
        # cross, towards the corner on the diagonal (see round_place)
        cx, cs, half = _round_circle(f, size)
        # the circle's tip: its sections there still span the bend from
        # before it starts to the circle, so none is ever empty
        x_end = cx + half
        flat = a * rn

        def chord(x):
            return math.sqrt(max(half * half - (x - cx) ** 2, 0.0))

        def span(x0, x1, steps=16):
            # closer together towards both ends, where the circle turns
            return [x0 + (x1 - x0) * 0.5 * (1.0 - math.cos(math.pi * i / steps))
                    for i in range(steps + 1)]

        # Each loft runs only where its edge is one smooth curve, so none
        # bulges past the circle: up to the end of the bend where the
        # circle reaches past it, then up to the circle's far side, less
        # what lies below its near side past the bend line
        top = half * half - (flat - cs) ** 2
        x_top = cx + math.sqrt(top) if top > 0.0 else x_clip
        x_top = min(max(x_top, x_clip), x_end)
        low = cx + math.sqrt(max(half * half - cs * cs, 0.0))
        low = min(max(low, xc, x_top), x_end)

        def far(x):
            return min((cs + chord(x)) / rn, a)

        def near(x):
            return max((cs - chord(x)) / rn, 0.0)

        # three stretches, each a loft with smooth edges: up to the end
        # of the bend, then up to the circle's far side, then between
        # its near side and its far side, past where it leaves the sheet
        parts = []
        if x_top > x_clip + 1e-6:
            parts.append(_loft(f, [x_clip, x_top], lambda x: a))
        if low > x_top + 1e-6:
            parts.append(_loft(f, span(x_top, low), far))
        if x_end > low + 1e-6:
            parts.append(_loft_band(f, span(low, x_end), near, far))
        parts = [q for q in parts if q is not None]
        bend_cut = (kernel.compound(parts) if len(parts) > 1 else parts[0]) \
            if parts else None
    else:
        poly = BRepBuilderAPI_MakePolygon()
        for x, rho in ((x_clip, rho0), (xc + half, rho0), (xc + half, rho1),
                       (x_clip, rho1)):
            poly.Add(gp_Pnt(*_bend_point(f, x, -0.3, rho)))
        poly.Close()
        face = BRepBuilderAPI_MakeFace(poly.Wire(), True).Face()
        bend_cut = BRepPrimAPI_MakeRevol(
            face, gp_Ax1(gp_Pnt(*f["c"]), gp_Dir(*f["D"])),
            0.3 + min(half / rn, a)).Shape()
    allowance = a * rn
    reach = cs + half if relief == ROUND else half
    if reach > allowance + 1e-6:
        # the hole reaches past the bend into the wall: there it is cut
        # square to the wall, as laid flat
        va = _turn(f["v0"], f["D"], a)
        up = _cross(f["D"], va)

        def on_wall(x, w):
            return _add(_add(_add(f["c"], _mul(f["dd"], x)),
                             _mul(va, rho0)), _mul(up, w))
        depth = rho1 - rho0
        if relief == ROUND:
            hole = BRepPrimAPI_MakeCylinder(
                gp_Ax2(gp_Pnt(*on_wall(cx, cs - allowance)), gp_Dir(*va)),
                half, depth).Shape()
            # only this flange's wall: it reaches in to its trim, or a
            # mitred one leaning in further still as it rises
            box = (min(f.get("from", xc), f.get("wall", xc), xc),
                   cx + half + 1.0, 0.0, cs + half + 1.0)
        else:
            hole = None
            box = (x_clip, xc + half, 0.0, half - allowance)
        poly = BRepBuilderAPI_MakePolygon()
        for x, w in ((box[0], box[2]), (box[1], box[2]), (box[1], box[3]),
                     (box[0], box[3])):
            poly.Add(gp_Pnt(*on_wall(x, w)))
        poly.Close()
        face = BRepBuilderAPI_MakeFace(poly.Wire(), True).Face()
        block = BRepPrimAPI_MakePrism(face, gp_Vec(*_mul(va, depth))).Shape()
        try:
            wall_cut = kernel.boolean(hole, block, "intersect") \
                if hole is not None else block
        except KernelError:
            wall_cut = None     # the hole stops short of this wall
    return bend_cut, wall_cut


def _round_in_sheet(f, size: float) -> TopoDS_Shape:
    """Round: the circle as a cylinder square through the flat sheet the
    bend starts from, to be kept to the sheet."""
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeCylinder
    from OCP.gp import gp_Ax2
    cx, cs, half = _round_circle(f, size)
    t = f["t"]
    low = _add(_add(_add(f["c"], _mul(f["dd"], cx)),
                    _mul(f["s"], cs)), _mul(f["v0"], f["r"] - t))
    return BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(*low), gp_Dir(*f["v0"])),
                                    half, 3.0 * t).Shape()


def _round_circle(f, size: float):
    """Round, laid flat in a bend's frame: the circle's centre as (x along,
    s across from where the bend starts) and its radius.  Where the wall
    reaches nearer the corner than the bend line, as leaning walls that
    meet at a mitre do, the bend is cut back to its line beneath it and
    the circle grows just enough to take in that corner too, so none of
    it is left standing out of the hole."""
    flat = f["a"] * f["rn"]
    off = round_place(flat, size)
    cx, cs, half = f["xc"] - off, off, size / 2.0
    wall_x = f.get("wall", f["xc"])
    if wall_x < f["xc"]:
        half = max(half, math.hypot(wall_x - cx, flat - cs),
                   math.hypot(wall_x - cx, cs))
    return cx, cs, half


def _mitre_wall(f, gap: float) -> float:
    """Where a wall cut square across the mitre (see _square_end) meets
    the end of its bend, as x along from the corner: the middle of the
    wall half the gap off the plane halfway between the two flanges."""
    ms, md, t = f["ms"], f["md"], f["t"]
    if md < 1e-9:
        return 0.0
    rho = f["r"] + 0.5 * t
    lean = abs(ms * math.sin(f["a"]))
    return (0.5 * gap + 0.5 * t * lean + ms * f["back"]
            - ms * rho * math.sin(f["a"])) / md


def _tear_edge(f, wall: float):
    """Tear: where this bend ends, x along from the corner as a function of
    how far it has turned.  The gap between the walls carried on down
    through the bends at its width: each bend stands off the plane halfway
    between the two by as much as its wall does, measured where the bend
    lies nearest that plane, its inside, and is cut there square to the
    sheet.  At the top of the bend it meets the wall's end; at the bottom
    the gap ends on the sheet, square across.  None where the two do not
    lean together."""
    ms, md, back, r = f["ms"], f["md"], f["back"], f["r"]
    if md < 1e-9 or ms < 1e-9 or r < 1e-9:
        return None
    reach = min(f["a"], math.pi / 2.0)
    off = wall - ms * (back - r * math.sin(reach)) / md
    return lambda angle: ms * (back - r * math.sin(angle)) / md + off


def _tear_cut(f, wall: float):
    """Tear: what of this flange's bend lies inside the gap, and how far
    along the bend must reach for the gap's edge, (cutter, x)."""
    edge = _tear_edge(f, wall)
    if edge is None:
        return None, wall
    ms, md, r = f["ms"], f["md"], f["r"]
    top = edge(0.0)
    if top <= wall + 1e-6:
        return None, wall
    reach = min(f["a"], math.pi / 2.0)
    full = ms * f["back"] / md + (top - ms * f["back"] / md)

    def upto(x):
        u = (full - x) * md / (ms * r)
        return math.asin(max(0.0, min(u, math.sin(reach) * 0.999999)))
    steps = 16
    xs = [wall - 0.3] + [wall + (top - wall) * i / steps
                         for i in range(steps + 1)]
    return _loft(f, xs, upto), top


def _no_slivers(shape: TopoDS_Shape) -> TopoDS_Shape:
    """The shape less faces of next to no size, where that leaves it a
    valid solid of the same volume; otherwise as it was."""
    from OCP.ShapeFix import ShapeFix_FixSmallFace
    try:
        fix = ShapeFix_FixSmallFace()
        fix.Init(shape)
        fix.SetPrecision(1e-4)
        fix.Perform()
        result = fix.FixShape()
    except Exception:
        return shape
    if not kernel.is_valid(result) or not kernel.explore(result,
                                                         TopAbs_SOLID):
        return shape
    before = kernel.volume(shape)
    if abs(kernel.volume(result) - before) > 1e-6 * max(abs(before), 1.0):
        return shape
    return result


def _one_face_each(shape: TopoDS_Shape) -> TopoDS_Shape:
    """A bend carried on by a piece made on its own, made one face again,
    as the flat pattern needs it to lay the whole bend out.  The kernel's
    tidy-up holds back where the faces' tolerances differ a little; here
    the result is checked as a solid of the same volume instead."""
    from OCP.ShapeUpgrade import ShapeUpgrade_UnifySameDomain
    try:
        tool = ShapeUpgrade_UnifySameDomain(shape, True, True, False)
        tool.Build()
        result = tool.Shape()
    except Exception:
        return shape
    before = kernel.volume(shape)
    if not kernel.is_valid(result) or not kernel.explore(result,
                                                         TopAbs_SOLID):
        return shape
    if abs(kernel.volume(result) - before) > 1e-6 * max(abs(before), 1.0):
        return shape
    return result


def _tear_floor(fa, fb) -> Optional[TopoDS_Shape]:
    """Tear: the corner of the sheet between two bends' gap edges, cut off
    straight across, so the gap ends square on the sheet rather than on
    the point of its corner."""
    ea, eb = _tear_edge(fa, fa.get("wall", 0.0)), _tear_edge(
        fb, fb.get("wall", 0.0))
    if ea is None or eb is None:
        return None
    da, db = ea(0.0) - fa["xc"], eb(0.0) - fb["xc"]
    if da <= 1e-6 or db <= 1e-6:
        return None
    t = fa["t"]
    corner = _bend_point(fa, fa["xc"], 0.0, fa["r"] + t + 1e-3)
    up = _mul(fa["v0"], -1.0)
    poly = BRepBuilderAPI_MakePolygon()
    for q in (corner, _add(corner, _mul(fa["dd"], da)),
              _add(corner, _mul(fb["dd"], db))):
        poly.Add(gp_Pnt(*q))
    poly.Close()
    face = BRepBuilderAPI_MakeFace(poly.Wire(), True).Face()
    return BRepPrimAPI_MakePrism(face, gp_Vec(*_mul(up, t + 2e-3))).Shape()


def _corner_tool(tool, f, relief: str, size: float,
                 stage: str = "cut") -> TopoDS_Shape:
    """A flange's bend and wall with its corner made: see flanges.  Tear
    first adds the bends' pieces at every corner (``stage`` "add"), then
    cuts them, so each bend is one face before it is cut."""
    if stage == "cut" and "wall" in f:
        # the bend ends at the bend line (Tear: where its wall ends), the
        # wall above it reaches on
        start = f.get("from", f["wall"] - 1.0)
        # (and never past where its wall stops: no bend without a wall)
        end = f["wall"] if relief == TEAR else max(f["xc"], f["wall"])
        if end > start + 1e-6 and (relief != TEAR or "from" in f):
            bend = _loft(f, [start, end], lambda x: f["a"])
            if bend is not None:
                tool = kernel.boolean(tool, bend, "cut")
    if relief in (ROUND, SQUARE) and stage == "cut":
        for cutter in _relief_cut(f, relief, size):
            if cutter is not None:
                tool = kernel.boolean(tool, cutter, "cut")
        # the circle's tip, where its cut narrows to nothing, leaves faces
        # of no size that stop the part's faces being made one again
        tool = _no_slivers(tool)
    elif relief == TEAR and "wall" in f and stage == "add" and \
            "from" in f:
        pass                    # mitred: the bend already runs on past
    elif relief == TEAR and "wall" in f and stage == "add":
        bend_end = max(f["wall"], setback(f["t"], f["r"],
                                          math.degrees(f["a"]))
                       if f["back"] > 0 else 0.0)
        if bend_end > f["wall"] + 1e-6:
            tool = kernel.fuse_all([tool, _bend_piece(f, f["wall"],
                                                      bend_end)])
        # the piece and the bend it carries on are one face again, which
        # the flat pattern unrolls whole
        tool = _one_face_each(tool)
    elif relief == TEAR and "wall" in f:
        cutter, _top = _tear_cut(f, f["wall"])
        if cutter is not None:
            tool = kernel.boolean(tool, cutter, "cut")
    return tool


def _without_remnants(body: TopoDS_Shape, solids: int) -> TopoDS_Shape:
    """The body less any scraps a flange's cut left loose: a corner between
    two reliefs, cut off from the sheet.  Inventor's Minimum Remnant takes
    such a scrap away too.  ``solids`` is how many there were before."""
    pieces = kernel.explore(body, TopAbs_SOLID)
    if len(pieces) <= max(solids, 1):
        return body
    keep = sorted(pieces, key=kernel.volume, reverse=True)[:max(solids, 1)]
    return keep[0] if len(keep) == 1 else kernel.compound(keep)


def flange(shape: TopoDS_Shape, edge: TopoDS_Shape, thickness: float,
           radius: float, angle_deg: float, height: float,
           flip: bool = False, position: str = INSIDE) -> TopoDS_Shape:
    """The body with a flange on ``edge``: see :func:`flange_tools`."""
    cut, tool = flange_tools(shape, edge, thickness, radius, angle_deg,
                             height, flip, position)
    body = kernel.boolean(shape, cut, "cut") if cut is not None else shape
    return kernel.boolean(body, tool, "join")


# ------------------------------------------------------------------ strips
#
# A flange, and each kind of hem, is the end of the sheet carried on as a
# strip: a bend, a straight, another bend.  The strip is walked one step at
# a time from the cross-section at the end of the sheet; every bend turns
# towards the strip's inner side, which turns with it, so the steps curl
# the way the sheet does.


def _section(e0, e1, n, thickness):
    """The strip's cross-section: the inner edge e0-e1, the thickness
    behind it, away from ``n``."""
    poly = BRepBuilderAPI_MakePolygon()
    for c in (e0, e1, _add(e1, _mul(n, -thickness)),
              _add(e0, _mul(n, -thickness))):
        poly.Add(gp_Pnt(*c))
    poly.Close()
    return BRepBuilderAPI_MakeFace(poly.Wire(), True).Face()


def _walk(e0, e1, n, s, thickness: float, steps) -> List[TopoDS_Shape]:
    """The solids of a strip that starts at the section e0-e1 heading along
    ``s`` with its inner side towards ``n``.  ``steps`` are ("bend", angle
    in degrees, inner radius) and ("straight", length)."""
    d = _unit(_sub(e1, e0))
    pieces = []
    for step in steps:
        if step[0] == "straight":
            length = step[1]
            if length > 1e-9:
                pieces.append(BRepPrimAPI_MakePrism(
                    _section(e0, e1, n, thickness),
                    gp_Vec(*_mul(s, length))).Shape())
                e0, e1 = _add(e0, _mul(s, length)), _add(e1, _mul(s, length))
            continue
        _kind_, angle, radius = step
        a = math.radians(abs(angle))
        towards = n if angle >= 0 else _mul(n, -1.0)
        start = e0 if angle >= 0 else _add(e0, _mul(n, -thickness))
        centre = _add(start, _mul(towards, radius))
        axis = gp_Ax1(gp_Pnt(*centre), gp_Dir(*d))
        sign = 1.0 if _dot(_v(gp_Vec(*s).Rotated(axis, min(a, math.pi / 2)
                                                 / 2)), towards) > 0 else -1.0
        axis = gp_Ax1(gp_Pnt(*centre), gp_Dir(*_mul(d, sign)))
        pieces.append(BRepPrimAPI_MakeRevol(
            _section(e0, e1, n, thickness), axis, a).Shape())
        turn = gp_Trsf()
        turn.SetRotation(axis, a)
        e0 = _v(gp_Pnt(*e0).Transformed(turn))
        e1 = _v(gp_Pnt(*e1).Transformed(turn))
        n = _v(gp_Vec(*n).Transformed(turn))
        s = _v(gp_Vec(*s).Transformed(turn))
    return pieces


def _sheet_edge(shape, edge, thickness, flip):
    """For a straight edge where a face of the sheet meets its thickness:
    its ends, the sheet's face normal (the side a strip turns to) and the
    thickness face's outward normal, with ``flip`` taking the edge on the
    sheet's other face instead."""
    if not _is_line(edge):
        raise KernelError("it needs a straight edge")
    found = _neighbours(shape)
    beside = [f for f in _faces_of(found, edge) if _kind(f) == GeomAbs_Plane]
    if len(beside) < 2:
        raise KernelError("the edge must lie between two flat faces")
    sheet, side = sorted(beside, key=kernel.face_area, reverse=True)[:2]
    mid = _mid(edge)
    n = face_normal(sheet, mid)
    s = face_normal(side, mid)
    if abs(_dot(n, s)) > 1e-6:
        raise KernelError("the edge's faces must meet square")
    e0, e1 = edge_ends_ordered(edge)
    if flip:
        e0, e1 = _add(e0, _mul(n, -thickness)), _add(e1, _mul(n, -thickness))
        n = _mul(n, -1.0)
    return e0, e1, n, s


def _trim_back(e0, e1, n, s, thickness, back):
    """What the sheet gives up to a bend that starts ``back`` from its
    edge: the slab to cut, and the edge moved back."""
    poly = BRepBuilderAPI_MakePolygon()
    for c in (e0, e1, _add(e1, _mul(s, -back)), _add(e0, _mul(s, -back))):
        poly.Add(gp_Pnt(*c))
    poly.Close()
    strip = BRepBuilderAPI_MakeFace(poly.Wire(), True).Face()
    lift = gp_Trsf()
    lift.SetTranslation(gp_Vec(*_mul(n, 1e-4)))
    strip = BRepBuilderAPI_Transform(strip, lift, True).Shape()
    cut = BRepPrimAPI_MakePrism(
        strip, gp_Vec(*_mul(n, -(thickness + 2e-4)))).Shape()
    return cut, _add(e0, _mul(s, -back)), _add(e1, _mul(s, -back))


# Inventor's four hems, as its API names them, and what each one's two
# values are: Single and Double take a gap and a length, Teardrop and
# Rolled a radius and an angle.
SINGLE, DOUBLE, TEARDROP, ROLLED = "single", "double", "teardrop", "rolled"
HEMS = (SINGLE, DOUBLE, TEARDROP, ROLLED)


def hem_defaults(kind: str) -> Tuple[str, str]:
    """A new hem's two values, as Inventor gives them."""
    return {SINGLE: ("Thickness * 0.5", "Thickness * 4"),
            DOUBLE: ("Thickness * 0.5", "Thickness * 4"),
            # Inventor's own goes on to 300, where a radius of the
            # thickness already touches the sheet it comes back to
            TEARDROP: ("Thickness", "290"),
            ROLLED: ("Thickness", "180")}[kind]


def hem_turn(kind: str, thickness: float, radius: float,
             angle: float) -> float:
    """How far a Teardrop or Rolled hem can turn, up to ``angle``: past
    that its end runs into the sheet, a quarter of the thickness kept."""
    if kind not in (TEARDROP, ROLLED) or angle <= 180.0:
        return angle
    c = (radius - thickness / 4.0) / (radius + thickness)
    if not 0.0 <= c < 1.0:
        return min(angle, 270.0) if c < 0.0 else angle
    return min(angle, 360.0 - math.degrees(math.acos(c)))


def hem_steps(kind: str, thickness: float, first: float, second: float):
    """(setback, steps) for a hem, read from Inventor's own: the sheet is
    trimmed back by the bend, then folded back over its face.

    Single: a half turn of inner radius gap / 2, then a return reaching
    ``length`` from the edge.  Double: a quarter turn, a rise of thickness
    plus gap, a quarter turn, the top layer to ``length``, a half turn and
    the middle layer back.  Teardrop: a turn of ``angle`` at ``radius`` and
    a short straight that stops a quarter of the thickness off the face it
    comes back to.  Rolled: the turn alone.
    """
    t = thickness
    if kind == SINGLE:
        gap, length = first, second
        if gap <= 0 or length <= 0:
            raise KernelError("a hem's gap and length must be more than 0")
        r = gap / 2.0
        back = r + t
        return back, [("bend", 180.0, r), ("straight", length - back)]
    if kind == DOUBLE:
        gap, length = first, second
        if gap <= 0 or length <= 0:
            raise KernelError("a hem's gap and length must be more than 0")
        r = gap / 2.0
        back = r + t
        layer = length - 2.0 * back
        if layer < -1e-9:
            raise KernelError("a double hem needs a length of at least "
                              "%.3f" % (2.0 * back))
        return back, [("bend", 90.0, r), ("straight", t + gap),
                      ("bend", 90.0, r), ("straight", layer),
                      ("bend", 180.0, r), ("straight", layer)]
    if kind in (TEARDROP, ROLLED):
        r, angle = first, second
        if r <= 0 or not 0 < angle < 360:
            raise KernelError("a hem's radius must be more than 0 and its "
                              "angle between 0 and 360")
        back = r + t
        angle = hem_turn(kind, t, r, angle)
        steps = [("bend", angle, r)]
        if kind == TEARDROP:
            # past the half turn the strip heads back at the sheet: it
            # runs on until its nearest corner is t / 4 off the sheet's face
            a = math.radians(angle)
            # that corner, measured from the sheet's face, at the bend's
            # end (the strip's outside once it is past three quarters round)
            # and how fast the straight closes on it
            c = math.cos(a)
            height = r - (r + t if c > 0 else r) * c
            closing = math.sin(a) * -1.0
            if angle > 180 and closing > 1e-9:
                run = (height - t / 4.0) / closing
                if run > 1e-9:
                    steps.append(("straight", run))
        return back, steps
    raise KernelError("there is no %s hem" % kind)


def hem_tools(shape: TopoDS_Shape, edge: TopoDS_Shape, kind: str,
              thickness: float, first: float, second: float,
              flip: bool = False) -> Tuple[TopoDS_Shape, TopoDS_Shape]:
    """A Hem as Inventor makes it, as (what to cut away, what to add)."""
    e0, e1, n, s = _sheet_edge(shape, edge, thickness, flip)
    back, steps = hem_steps(kind, thickness, first, second)
    cut, e0, e1 = _trim_back(e0, e1, n, s, thickness, back)
    pieces = _walk(e0, e1, n, s, thickness, steps)
    tool = pieces[0] if len(pieces) == 1 else kernel.fuse_all(pieces)
    return cut, tool


def hem(shape: TopoDS_Shape, edge: TopoDS_Shape, kind: str,
        thickness: float, first: float, second: float,
        flip: bool = False) -> TopoDS_Shape:
    cut, tool = hem_tools(shape, edge, kind, thickness, first, second, flip)
    return kernel.boolean(kernel.boolean(shape, cut, "cut"), tool, "join")


# ---------------------------------------------------------- contour flange


def contour_steps(points, thickness: float, radius: float,
                  flip: bool = False):
    """A Contour Flange's open path as strip steps, Inventor's way: the
    path is one face of the sheet and the thickness goes to the outside of
    its first corner (the other way with ``flip``); every corner is bent
    at the bend radius on its inner side, the path's side or the far one.

    ``points`` are the path's corners in order, in 3D on one plane, whose
    normal is ``normal``.  Returns (start, first direction, the side the
    material is not on, steps)."""
    pts = [tuple(float(c) for c in p) for p in points]
    if len(pts) < 2:
        raise KernelError("a contour flange needs a path of one line or more")
    dirs = []
    lengths = []
    for a, b in zip(pts, pts[1:]):
        v = _sub(b, a)
        length = math.sqrt(_dot(v, v))
        if length < 1e-9:
            raise KernelError("the path has a line of no length")
        dirs.append(_mul(v, 1.0 / length))
        lengths.append(length)
    if len(dirs) > 1:
        normal = _unit(_cross(dirs[0], dirs[1]))
    else:
        raise KernelError("a contour flange needs a path with a corner, or "
                          "a plane to stand on")
    # the side away from the material: towards the first corner's inside
    away = _unit(_cross(normal, dirs[0]))
    if flip:
        away = _mul(away, -1.0)
    steps = []
    turns = []
    for i in range(1, len(dirs)):
        c = _dot(dirs[i - 1], dirs[i])
        turn = math.degrees(math.acos(max(-1.0, min(1.0, c))))
        if turn < 1e-6:
            turns.append((0.0, 0.0))
            continue
        side = _dot(_cross(dirs[i - 1], dirs[i]), normal)
        # whether this corner turns to the path's side (away from the
        # material), as the first does unless flipped
        left = side > 0
        first_left = _dot(_cross(dirs[0], dirs[1]), normal) > 0 \
            if len(dirs) > 1 else True
        to_path = (left == first_left) != flip
        tangent = (radius if to_path else radius + thickness) \
            * math.tan(math.radians(turn) / 2.0)
        turns.append((turn if to_path else -turn, tangent))
    for i, length in enumerate(lengths):
        before = turns[i - 1][1] if i > 0 else 0.0
        after = turns[i][1] if i < len(turns) else 0.0
        run = length - before - after
        if run < -1e-6:
            raise KernelError("a line of the path is too short for the "
                              "bends at its ends")
        steps.append(("straight", max(0.0, run)))
        if i < len(turns) and turns[i][0]:
            steps.append(("bend", turns[i][0], radius))
    return pts[0], dirs[0], away, normal, steps


def contour_flange(points, width: float, thickness: float, radius: float,
                   flip: bool = False, direction: str = "positive"
                   ) -> TopoDS_Shape:
    """Inventor's Contour Flange: an open path drawn on a plane, given the
    thickness, bent at its corners, and run ``width`` along the plane's
    normal: "positive", "negative" or "symmetric"."""
    if width <= 0:
        raise KernelError("the width must be more than 0")
    start, first, away, normal, steps = contour_steps(points, thickness,
                                                      radius, flip)
    if direction == "negative":
        e0, e1 = _add(start, _mul(normal, -width)), start
    elif direction == "symmetric":
        e0 = _add(start, _mul(normal, -width / 2.0))
        e1 = _add(start, _mul(normal, width / 2.0))
    else:
        e0, e1 = start, _add(start, _mul(normal, width))
    pieces = _walk(e0, e1, away, first, thickness, steps)
    return pieces[0] if len(pieces) == 1 else kernel.fuse_all(pieces)


# ------------------------------------------------------------- corner seam


def _wall_of(shape, found, edge, h):
    """The broad flat face beside an edge, square to ``h``: the wall the
    edge ends."""
    faces = [f for f in _faces_of(found, edge) if _kind(f) == GeomAbs_Plane]
    walls = [f for f in faces
             if abs(_dot(face_normal(f, _mid(edge)), h)) < 1e-6]
    if not walls:
        raise KernelError("the edge is not the end of a wall")
    return max(walls, key=kernel.face_area)


def corner_seam(shape: TopoDS_Shape, edge_a: TopoDS_Shape,
                edge_b: TopoDS_Shape, thickness: float, radius: float,
                gap: Optional[float] = None, relief: str = "trim",
                relief_size: Optional[float] = None,
                k: float = 0.44) -> TopoDS_Shape:
    """Inventor's Corner Seam on two flanges that meet at a corner: the
    open corner between their walls made as one Flange on both edges
    makes it, each wall stopping the thickness plus the gap over root two
    from the corner, its bend at its own setback if that is further, and
    the corner of the sheet they bend from kept square.

    ``edge_a`` and ``edge_b`` are the ends of the two walls, picked as in
    Inventor: straight, parallel, one on each wall.
    """
    if relief == SQUARE:
        relief = ROUND          # Square is no longer offered
    if not (_is_line(edge_a) and _is_line(edge_b)):
        raise KernelError("a corner seam needs two straight edges")
    gap = thickness if gap is None else gap
    a0, a1 = _edge_ends(edge_a)
    b0, b1 = _edge_ends(edge_b)
    h = _unit(_sub(a1, a0))
    found = _neighbours(shape)
    try:
        return _seam_rebuilt(shape, found, edge_a, edge_b, thickness,
                             radius, gap, relief, relief_size, k)
    except KernelError:
        pass                    # not two plain flanges: as before
    if abs(abs(_dot(h, _unit(_sub(b1, b0)))) - 1.0) > 1e-6:
        # walls at an angle have end edges that lean apart
        return _seam_leaning(shape, found, edge_a, edge_b, thickness, gap)
    wall_a = _wall_of(shape, found, edge_a, h)
    wall_b = _wall_of(shape, found, edge_b, h)
    wa = face_normal(wall_a, _mid(edge_a))
    wb = face_normal(wall_b, _mid(edge_b))
    if abs(_dot(wa, wb)) > 1e-6:
        # flanges at an angle: carried on and parted where they meet
        return _seam_leaning(shape, found, edge_a, edge_b, thickness, gap)
    # the walls rise along +h from the sheet they bend from
    box = kernel.bounding_box(shape)
    corners = [(x, y, z) for x in (box[0], box[3]) for y in (box[1], box[4])
               for z in (box[2], box[5])]
    low = min(_dot(c, h) for c in corners)
    high = max(_dot(c, h) for c in corners)
    if _dot(_mid(edge_a), h) - low < (high - _dot(_mid(edge_a), h)):
        h = _mul(h, -1.0)
        low, high = -high, -low
    # the box pads by the tolerance: the sheet's outside exactly, so the
    # bends put back below lie on the same cylinders as the rest
    levels = [_dot(kernel.shape_centre(f), h) for f in kernel.faces(shape)
              if _kind(f) == GeomAbs_Plane and abs(abs(_dot(face_normal(
                  f, kernel.shape_centre(f)), h)) - 1.0) < 1e-9]
    near = [v for v in levels if abs(v - low) < 1e-3]
    if near:
        low = min(near)
    # each wall's outside: the face of its two that is away from the part
    ma, mb = _mid(edge_a), _mid(edge_b)
    middle = kernel.volume_and_centre(shape)[1]

    def outside(wall_normal, here, there, wall_face):
        if _dot(_sub(middle, here), wall_normal) > 0:
            wall_normal = _mul(wall_normal, -1.0)
        plane_at = _dot(here, wall_normal)
        # the wall's outer face is the one of its pair further out
        best = plane_at
        for f in kernel.faces(shape):
            if _kind(f) != GeomAbs_Plane:
                continue
            c = kernel.shape_centre(f)
            if abs(_dot(face_normal(f, c), wall_normal) - 1.0) < 1e-6 \
                    and abs(_dot(c, wall_normal) - plane_at) <= thickness \
                    + 1e-6 and math.dist(c, here) < 4 * (high - low) + 1:
                best = max(best, _dot(c, wall_normal))
        return wall_normal, best

    na, pa = outside(wa, ma, mb, wall_a)
    nb, pb = outside(wb, mb, ma, wall_b)
    # the corner where the outsides and the sheet's outside meet
    # solve x.na = pa, x.nb = pb, x.h = low
    m = [na, nb, h]
    rhs = [pa, pb, low]
    det = _dot(m[0], _cross(m[1], m[2]))
    if abs(det) < 1e-12:
        raise KernelError("the corner cannot be found")
    c = _mul(_add(_add(_mul(_cross(m[1], m[2]), rhs[0]),
                       _mul(_cross(m[2], m[0]), rhs[1])),
                  _mul(_cross(m[0], m[1]), rhs[2])), 1.0 / det)
    # along each wall, into the part
    ua = _mul(nb, -1.0)          # wall a runs away from wall b's outside
    ub = _mul(na, -1.0)
    trim = thickness + gap / math.sqrt(2.0)
    back = setback(thickness, radius, 90.0)
    span = high - low
    # the 2-bend relief, drawn in the flat as Flange draws it: each bend
    # in the frame of its own corner
    size = relief_size if relief_size else relief_default(
        thickness, radius, 90.0, k, relief)
    frames = []
    for along, other, out in ((ua, ub, na), (ub, ua, nb)):
        m = _unit(_sub(along, other))
        frames.append(_frame(
            _add(_add(c, _mul(h, thickness + radius)), _mul(out, -back)),
            along, _mul(h, -1.0), out, thickness, radius, 90.0, k,
            xc=back, back=back, ms=_dot(m, out), md=_dot(m, along)))
    for f in frames:
        f["wall"] = trim
    reach_on = back + size / 2.0 if relief == SQUARE else 0.0
    if relief == ROUND:
        reach_on = back + size / 2.0 - round_place(
            frames[0]["a"] * frames[0]["rn"], size)
    if relief == TEAR:
        # the gap is carried down to the sheet: the bends are made again
        # out to where its edge reaches at the bottom
        reach_on = _tear_cut(frames[0], trim)[1]
    # A flange made after the other stops short of it, the bend relief
    # (see end_reliefs).  The seam closes the corner as one Flange on both
    # edges makes it, so each is first carried back to where it would
    # start there; the cut and the fills below then make that corner.
    shape = _unrelieved(shape, c, ua, ub, edge_a, thickness, back)
    shape = _unrelieved(shape, c, ub, ua, edge_b, thickness, back)

    def block(u0, u1, v0, v1, h0, h1):
        corners = []
        for uu, vv in ((u0, v0), (u1, v0), (u1, v1), (u0, v1)):
            corners.append(_add(_add(_add(c, _mul(ua, uu)), _mul(ub, vv)),
                                _mul(h, h0)))
        poly = BRepBuilderAPI_MakePolygon()
        for q in corners:
            poly.Add(gp_Pnt(*q))
        poly.Close()
        face = BRepBuilderAPI_MakeFace(poly.Wire(), True).Face()
        return BRepPrimAPI_MakePrism(face, gp_Vec(*_mul(h, h1 - h0))).Shape()

    # the bends stop at their own setback when that is further than the
    # walls' trim, so the two never meet; the walls stop at the trim
    bend_trim = max(trim, back, reach_on)
    rise = radius + thickness
    cutter = kernel.fuse_all([
        block(-1.0, bend_trim, -1.0, bend_trim, -1.0, rise),
        block(-1.0, trim, -1.0, trim, rise, span + 1.0)])
    if bend_trim > back + 1e-9:
        # the corner of the sheet the two bend from stays
        cutter = kernel.boolean(
            cutter, block(back, bend_trim, back, bend_trim, -1.0, thickness),
            "cut")
    result = kernel.boolean(shape, cutter, "cut")
    if trim < back - 1e-9:
        # Above its bend a wall reaches in to the trim, past where a flange
        # made on its own could start it: the seam carries each wall on to
        # there, as the same corner made in one Flange has it
        def top(edge):
            return max(_dot(q, h) for q in _edge_ends(edge)) - low
        fills = [block(trim, back, 0.0, thickness, rise, top(edge_a)),
                 block(0.0, thickness, trim, back, rise, top(edge_b))]
        result = kernel.boolean(result, kernel.fuse_all(fills), "join")
    # the bends put back into the corner, each made on its own, so a cut
    # in one never reaches the other
    pieces = []
    for f in frames:
        if relief == TEAR:
            end = max(back, reach_on)
            if end > trim + 1e-6:
                piece = _bend_piece(f, trim, end)
                cutter, _top = _tear_cut(f, trim)
                if cutter is not None:
                    piece = kernel.boolean(piece, cutter, "cut")
                pieces.append(piece)
            f["wall"] = trim
        elif relief in (ROUND, SQUARE) and bend_trim > back + 1e-6:
            piece = _bend_piece(f, back, bend_trim)
            bend_cut, wall_cut = _relief_cut(f, relief, size)
            if bend_cut is not None:
                try:
                    piece = kernel.boolean(piece, bend_cut, "cut")
                except KernelError:
                    # a square relief as long as the bend takes all of it
                    piece = None
            if wall_cut is not None:
                result = kernel.boolean(result, wall_cut, "cut")
            pieces.append(piece)
    pieces = [q for q in pieces if q is not None and kernel.volume(q) > 1e-9]
    if relief == TEAR:
        floor = _tear_floor(frames[0], frames[1])
        if floor is not None:
            result = kernel.boolean(result, floor, "cut")
    if pieces:
        result = _one_face_each(kernel.boolean(
            result, kernel.fuse_all(pieces) if len(pieces) > 1
            else pieces[0], "join"))
    if relief in (ROUND, SQUARE):
        from OCP.BRepPrimAPI import BRepPrimAPI_MakeCylinder
        from OCP.gp import gp_Ax2
        off = round_place(frames[0]["a"] * frames[0]["rn"], size) \
            if relief == ROUND else 0.0
        centre = _add(_add(c, _mul(ua, back - off)), _mul(ub, back - off))
        if relief == ROUND:
            hole = BRepPrimAPI_MakeCylinder(
                gp_Ax2(gp_Pnt(*_add(centre, _mul(h, -1.0))), gp_Dir(*h)),
                size / 2.0, thickness + 2.0).Shape()
        else:
            hole = block(back - size / 2.0, back + size / 2.0,
                         back - size / 2.0, back + size / 2.0, -1.0,
                         thickness + 1.0)
        # in the flat of the sheet only, square through it
        flat = block(back, bend_trim + 1.0, back, bend_trim + 1.0, -0.5,
                     thickness + 0.5)
        try:
            hole = kernel.boolean(hole, flat, "intersect")
        except KernelError:
            hole = None         # the hole does not reach into the sheet
        if hole is not None and kernel.volume(hole) > 1e-9:
            result = kernel.boolean(result, hole, "cut")
    return result


def _flange_at(shape, found, edge, thickness: float, radius: float):
    """What a flange is, read off the part at the end of its wall: the
    bend's axis and its way along, the sheet it bends from, how far it
    turns and how high its wall stands.  ``edge`` is one of the wall's end
    edges.  A dict, or a KernelError where it is not a plain flange."""
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.GeomAbs import GeomAbs_Cylinder
    planes = sorted((f for f in _faces_of(found, edge)
                     if _kind(f) == GeomAbs_Plane),
                    key=kernel.face_area, reverse=True)
    if len(planes) < 2:
        raise KernelError("the edge is not the end of a wall")
    broad, end = planes[0], planes[1]
    here = _mid(edge)
    # along the flange, away from the corner: into the material from the
    # end face
    d = _mul(face_normal(end, kernel.shape_centre(end)), -1.0)
    end_at = _dot(kernel.shape_centre(end), d)
    # the bend: the cylinder along d whose axis is nearest the wall's end
    best = None
    for f in kernel.faces(shape):
        if _kind(f) != GeomAbs_Cylinder:
            continue
        cyl = BRepAdaptor_Surface(TopoDS.Face_s(f)).Cylinder()
        ax = cyl.Axis()
        a_dir = (ax.Direction().X(), ax.Direction().Y(), ax.Direction().Z())
        if abs(abs(_dot(a_dir, d)) - 1.0) > 1e-6:
            continue
        if abs(cyl.Radius() - radius) > 1e-4 and \
                abs(cyl.Radius() - radius - thickness) > 1e-4:
            continue
        loc = (ax.Location().X(), ax.Location().Y(), ax.Location().Z())
        b = kernel.bounding_box(f)
        # it must reach the wall's end, and lie next to the wall
        lo = min(_dot((x, y, z), d) for x in (b[0], b[3])
                 for y in (b[1], b[4]) for z in (b[2], b[5]))
        if lo > end_at + 1e-3:
            continue
        off = _sub(here, loc)
        off = _sub(off, _mul(d, _dot(off, d)))
        dist = math.sqrt(_dot(off, off))
        if best is None or dist < best[0]:
            best = (dist, loc)
    if best is None:
        raise KernelError("no bend found next to that wall")
    axis = best[1]
    return {"d": d, "axis": axis, "broad": broad, "end": end,
            "end_at": end_at, "edge": edge}


def _plate_of(shape, da, db):
    """The sheet two flanges bend from: its largest face square to both
    their runs, as (a point on it, its normal)."""
    n = _unit(_cross(da, db))
    best = None
    for f in kernel.faces(shape):
        if _kind(f) != GeomAbs_Plane:
            continue
        c = kernel.shape_centre(f)
        if abs(abs(_dot(face_normal(f, c), n)) - 1.0) > 1e-6:
            continue
        area = kernel.face_area(f)
        if best is None or area > best[0]:
            best = (area, c)
    if best is None:
        raise KernelError("the two flanges do not bend from one sheet")
    return best[1], n


def _seam_rebuilt(shape, found, edge_a, edge_b, thickness: float,
                  radius: float, gap: float, relief: str,
                  relief_size: Optional[float], k: float) -> TopoDS_Shape:
    """Corner Seam on two flanges made apart: the corner made again as one
    Flange on both edges makes it.  Each flange is read off the part (see
    _flange_at); near the corner both are taken away, the sheet between
    their bends is put back where the later one's relief cut it, and the
    two are made again, carried on through the corner and cut there by the
    same corner Flange draws, at any angle: the walls parted by the gap
    between their inside corners, the bends by Trim to Bend, Round or
    Tear."""
    t, r = thickness, radius
    fa = _flange_at(shape, found, edge_a, t, r)
    fb = _flange_at(shape, found, edge_b, t, r)
    plate_at, n = _plate_of(shape, fa["d"], fb["d"])
    for f in (fa, fb):
        d, axis = f["d"], f["axis"]
        side = _dot(_sub(axis, plate_at), n)
        n_side = n if side > 0 else _mul(n, -1.0)
        v0 = _mul(n_side, -1.0)
        s_out = _unit(_cross(d, n))
        if _dot(_sub(plate_at, axis), s_out) > 0:
            s_out = _mul(s_out, -1.0)
        nw = face_normal(f["broad"], _mid(f["edge"]))
        a = math.atan2(_dot(nw, s_out), _dot(nw, v0))
        if a <= 1e-9:
            a += math.pi
        f.update(n_side=n_side, v0=v0, s=s_out, a=a,
                 back=setback(t, r, math.degrees(a)))
    # the corner: where the sheet's edges, each the setback out from its
    # bend's start, run into each other
    lines = []
    for f in (fa, fb):
        p0 = _add(_add(f["axis"], _mul(f["s"], f["back"])),
                  _mul(f["n_side"], -r))
        lines.append((p0, _add(p0, f["d"])))
    corner = _crossing(lines[0][0], fa["d"], lines[1][0], fb["d"])
    if corner is None:
        # parallel or skew: nothing to make one corner of
        raise KernelError("these two flanges do not meet at a corner")
    # both run away from the corner
    for f in (fa, fb):
        if _dot(_sub(_mid(f["edge"]), corner), f["d"]) < -1e-6:
            raise KernelError("the edges picked are not the walls' ends "
                              "at the corner they share")
    starts = [(_sub(corner, _mul(f["s"], f["back"])), f["d"])
              for f in (fa, fb)]
    cross = _crossing(starts[0][0], starts[0][1], starts[1][0], starts[1][1])
    if cross is None:
        raise KernelError("these two flanges do not meet at a corner")
    m = _unit(_sub(fa["d"], fb["d"]))
    built = []
    for i, (f, other) in enumerate(((fa, fb), (fb, fa))):
        mm = m if i == 0 else _mul(m, -1.0)
        c = _add(_sub(corner, _mul(f["s"], f["back"])),
                 _mul(f["n_side"], r))
        fr = _frame(c, f["d"], f["v0"], f["s"], t, r, math.degrees(f["a"]),
                    k, edge_i=i, end=0, xc=_dot(_sub(cross, corner), f["d"]),
                    back=f["back"], ms=_dot(mm, f["s"]),
                    md=_dot(mm, f["d"]))
        va = _turn(fr["v0"], fr["D"], fr["a"])
        up = _cross(fr["D"], va)
        # the wall's height, from its broad face
        base = _add(c, _mul(va, r))
        tops = [_dot(_sub(kernel.vertex_point(v), base), up)
                for v in kernel.vertices(f["broad"])]
        if max(tops) < -min(tops):
            up = _mul(up, -1.0)
            tops = [-x for x in tops]
        fr["up"], fr["va"], fr["height"] = up, va, max(tops)
        built.append(fr)
    fa_fr, fb_fr = built
    meet = any(abs(fr["a"] - math.pi / 2.0) > 1e-6 for fr in built) or \
        abs(abs(_dot(fa["d"], fb["d"]))) > 1e-6
    # how far out from the corner it is all made again: past where either
    # flange ends there and past anything the corner cuts
    reach = max(fr["height"] for fr in built) + r + 3.0 * t
    zone = max(_dot(_sub(_mid(f["edge"]), corner), f["d"])
               for f in (fa, fb)) + reach
    size = relief_size if relief_size else relief_default(
        t, r, math.degrees(fa_fr["a"]), k, relief)

    def piece(fr, x0, x1, grow=0.0):
        """The flange, bend and wall, from x0 to x1 along."""
        bend = _bend_band(fr, x0, x1, grow)
        wall = _wall_band(fr, x0, x1, grow)
        return kernel.fuse_all([bend, wall])

    # 1. both flanges away near the corner
    result = shape
    for fr in built:
        result = kernel.boolean(result, piece(fr, -reach, zone),
                                "cut")
    # ... and the sheet each bend takes the place of, out from where it
    # starts: the later flange, cut short, left it standing at the corner
    for fr, f in ((fa_fr, fa), (fb_fr, fb)):
        start = _sub(fr["c"], _mul(f["n_side"], r))
        out = _mul(f["s"], zone + reach)
        quad = [_add(start, _mul(fr["dd"], -reach)),
                _add(start, _mul(fr["dd"], zone)),
                _add(_add(start, _mul(fr["dd"], zone)), out),
                _add(_add(start, _mul(fr["dd"], -reach)), out)]
        poly = BRepBuilderAPI_MakePolygon()
        for q in quad:
            poly.Add(gp_Pnt(*_add(q, _mul(f["n_side"], 1e-3))))
        poly.Close()
        face = BRepBuilderAPI_MakeFace(poly.Wire(), True).Face()
        slab = BRepPrimAPI_MakePrism(
            face, gp_Vec(*_mul(f["n_side"], -(t + 2e-3)))).Shape()
        try:
            result = kernel.boolean(result, slab, "cut")
        except KernelError:
            pass
    # 2. the sheet between the two bends put back
    pa, pb = fa_fr["dd"], fb_fr["dd"]
    level = _mul(fa["n_side"], -t)
    quad = [cross, _add(cross, _mul(pa, zone)),
            _add(_add(cross, _mul(pa, zone)), _mul(pb, zone)),
            _add(cross, _mul(pb, zone))]
    poly = BRepBuilderAPI_MakePolygon()
    for q in quad:
        poly.Add(gp_Pnt(*q))
    poly.Close()
    face = BRepBuilderAPI_MakeFace(poly.Wire(), True).Face()
    sheet = BRepPrimAPI_MakePrism(face, gp_Vec(*level)).Shape()
    result = kernel.boolean(result, sheet, "join")
    # 3. the two made again through the corner, and the corner cut
    gap_used = t if gap is None else gap
    tools = []
    for fr in built:
        if meet:
            fr["wall"] = _mitre_wall(fr, gap_used)
            fr["from"] = -reach - 1.0
            tool = piece(fr, -reach, zone)
            tool = _mitre_cut_wall(tool, fr, gap_used)
        else:
            fr["wall"] = t + gap_used / math.sqrt(2.0)
            tool = piece(fr, fr["wall"], zone)
        tools.append(tool)
    for stage in ("add", "cut"):
        tools = [_corner_tool(tool, fr, relief, size, stage)
                 for tool, fr in zip(tools, built)]
    result = kernel.boolean(result, kernel.fuse_all(tools), "join")
    if relief == ROUND:
        holes = [_round_in_sheet(fr, size) for fr in built]
        try:
            keep = kernel.boolean(kernel.fuse_all(holes), sheet,
                                  "intersect")
        except KernelError:
            keep = None
        if keep is not None and kernel.volume(keep) > 1e-9:
            result = kernel.boolean(result, keep, "cut")
    if relief == TEAR:
        floor = _tear_floor(fa_fr, fb_fr)
        if floor is not None:
            result = kernel.boolean(result, floor, "cut")
    return _one_face_each(_no_slivers(result))


def _bend_band(f, x0: float, x1: float, grow: float = 0.0):
    """A bend from x0 to x1 along, a hair larger all round by ``grow``."""
    r, t = f["r"], f["t"]
    poly = BRepBuilderAPI_MakePolygon()
    for x, rho in ((x0, r - grow), (x1, r - grow), (x1, r + t + grow),
                   (x0, r + t + grow)):
        poly.Add(gp_Pnt(*_bend_point(f, x, -grow / max(r, 1e-3), rho)))
    poly.Close()
    face = BRepBuilderAPI_MakeFace(poly.Wire(), True).Face()
    turn = f["a"] + 2.0 * grow / max(r, 1e-3)
    return BRepPrimAPI_MakeRevol(
        face, gp_Ax1(gp_Pnt(*f["c"]), gp_Dir(*f["D"])), turn).Shape()


def _wall_band(f, x0: float, x1: float, grow: float = 0.0):
    """A flange's wall from x0 to x1 along: from where its bend ends up to
    its height."""
    r, t = f["r"], f["t"]
    va, up = f["va"], f["up"]
    corners = []
    for x, rho in ((x0, r - grow), (x1, r - grow), (x1, r + t + grow),
                   (x0, r + t + grow)):
        corners.append(_add(_add(f["c"], _mul(f["dd"], x)), _mul(va, rho)))
    poly = BRepBuilderAPI_MakePolygon()
    for q in corners:
        poly.Add(gp_Pnt(*q))
    poly.Close()
    face = BRepBuilderAPI_MakeFace(poly.Wire(), True).Face()
    return BRepPrimAPI_MakePrism(
        face, gp_Vec(*_mul(up, f["height"] + grow))).Shape()


def _mitre_cut_wall(tool, f, gap: float):
    """A flange's wall cut square across where it meets its neighbour's,
    the gap between their inside corners (see _mitre_wall); the bend below
    is left to the corner."""
    va, up = f["va"], f["up"]
    rho = f["r"] + 0.5 * f["t"]
    at = _add(_add(f["c"], _mul(f["dd"], f["wall"])), _mul(va, rho))
    # the halfway plane's way, laid onto the wall
    away = _unit(_add(_mul(f["s"], f["ms"]), _mul(f["dd"], f["md"])))
    w = _sub(away, _mul(va, _dot(away, va)))
    if math.sqrt(_dot(w, w)) < 1e-9:
        return tool
    w = _unit(w)
    if _dot(w, f["dd"]) < 0:
        w = _mul(w, -1.0)
    # the cut passes through the wall's middle at its foot, square to it
    cutter = kernel.boolean(_mitre_block(at, w),
                            _mitre_block(_add(f["c"], _mul(va, rho)),
                                         _mul(up, -1.0)), "intersect")
    return kernel.boolean(tool, cutter, "cut")


def _seam_leaning(shape, found, edge_a, edge_b, thickness: float,
                  gap: float) -> TopoDS_Shape:
    """Corner Seam on two walls that do not meet square, flanges at 45 or
    120 degrees: each wall is carried straight on past its end, and the
    two are parted by ``gap`` along the plane halfway between them, as
    one Flange on both edges meets them.  The bends keep their corner."""
    middle = kernel.volume_and_centre(shape)[1]

    def wall(edge):
        faces = sorted((f for f in _faces_of(found, edge)
                        if _kind(f) == GeomAbs_Plane),
                       key=kernel.face_area, reverse=True)
        if len(faces) < 2:
            raise KernelError("the edge is not the end of a wall")
        broad, end = faces[0], faces[1]
        here = _mid(edge)
        out = face_normal(broad, here)
        # the wall's middle plane, its normal out of the part
        if _dot(_sub(middle, kernel.shape_centre(broad)), out) > 0:
            out = _mul(out, -1.0)
            level = _dot(here, out) + thickness / 2.0
        else:
            level = _dot(here, out) - thickness / 2.0
        return broad, end, out, level

    broad_a, end_a, na, la = wall(edge_a)
    broad_b, end_b, nb, lb = wall(edge_b)
    lean = _sub(na, nb)
    size = math.sqrt(_dot(lean, lean))
    if size < 1e-6:
        raise KernelError("the two walls are parallel")
    away = _mul(lean, 1.0 / size)

    def side(x):
        # positive on wall a's side of the halfway plane, in mm
        return ((_dot(x, na) - la) - (_dot(x, nb) - lb)) / size

    reach = math.dist(_mid(edge_a), _mid(edge_b)) * 2.0 + 4.0 * thickness
    pieces = []
    for end, sign, wn in ((end_a, 1.0, na), (end_b, -1.0, nb)):
        c = kernel.shape_centre(end)
        push = face_normal(end, c)
        slab = BRepPrimAPI_MakePrism(end, gp_Vec(*_mul(push, reach))).Shape()
        # keep only what is more than half the gap on its own side, cut
        # square to the wall: the halfway plane's way laid onto the wall
        target = sign * gap / 2.0
        m = _sub(away, _mul(wn, _dot(away, wn)))
        if math.sqrt(_dot(m, m)) < 1e-9:
            continue
        m = _unit(m)
        rate = _dot(m, away)
        if abs(rate) < 1e-9:
            continue
        at = _add(c, _mul(m, (target - side(c)) / rate))
        try:
            slab = kernel.boolean(slab, _mitre_block(at, _mul(m, sign)),
                                  "cut")
        except KernelError:
            continue            # already at or past the halfway plane
        pieces.append(slab)
    if not pieces:
        raise KernelError(
            "these walls lean in over the sheet and already reach past "
            "each other at the corner; a corner seam for that is not done "
            "yet. Picking both edges in one Flange makes the corner")
    return kernel.boolean(shape, kernel.fuse_all(pieces) if len(pieces) > 1
                          else pieces[0], "join")


def _unrelieved(shape, corner, u, v, edge, thickness: float, back: float):
    """A flange's wall and bend carried on towards a corner, from where
    a bend relief stopped them to the bend's setback from it: its end, the
    faces square across its run at the end edge, pushed out.  ``u`` runs
    along the flange away from the corner, ``v`` across it, inwards from
    its wall's outside."""
    at = _dot(_sub(_mid(edge), corner), u)
    if at <= back + 1e-6:
        return shape
    pieces = []
    for face in kernel.faces(shape):
        if _kind(face) != GeomAbs_Plane:
            continue
        centre = kernel.shape_centre(face)
        rel = _sub(centre, corner)
        if abs(_dot(rel, u) - at) > 1e-6 \
                or abs(abs(_dot(face_normal(face, centre), u)) - 1.0) > 1e-6 \
                or _dot(rel, v) > back + thickness + 1e-6:
            continue
        pieces.append(BRepPrimAPI_MakePrism(
            face, gp_Vec(*_mul(u, -(at - back)))).Shape())
    if not pieces:
        return shape
    return kernel.boolean(shape, pieces[0] if len(pieces) == 1
                          else kernel.fuse_all(pieces), "join")


# ------------------------------------------------------------------- fold


def _half_space(origin, normal, size):
    """A big box on the side of a plane its normal points to."""
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeHalfSpace
    from OCP.gp import gp_Pln
    plane = BRepBuilderAPI_MakeFace(
        gp_Pln(gp_Pnt(*origin), gp_Dir(*normal))).Face()
    reference = gp_Pnt(*_add(origin, _mul(normal, 1.0)))
    return BRepPrimAPI_MakeHalfSpace(plane, reference).Solid()


def fold(shape: TopoDS_Shape, plane_origin, plane_normal, p0, p1,
         thickness: float, radius: float, angle_deg: float, k: float,
         flip_side: bool = False, flip_direction: bool = False
         ) -> TopoDS_Shape:
    """Inventor's Fold: the sheet bent along a line drawn on its face.

    The line is the bend's centre line, Inventor's default: the bend takes
    half its flat length from each side, so the flat pattern is the sheet
    as it was.  The side of the line to the left of p0 -> p1, seen from the
    face, turns towards the face's outside, unless flipped.
    """
    if not 0 < angle_deg <= 180:
        raise KernelError("a fold's angle must be between 0 and 180")
    if thickness <= 0 or radius < 0:
        raise KernelError("thickness and radius must be more than 0")
    n = _unit(plane_normal)
    d = _sub(p1, p0)
    d = _sub(d, _mul(n, _dot(d, n)))
    if math.sqrt(_dot(d, d)) < 1e-9:
        raise KernelError("the fold line has no length")
    d = _unit(d)
    # n points out of the sheet, away from its material
    probe = _add(_add(p0, _mul(_sub(p1, p0), 0.5)), _mul(n, -thickness / 2))
    solids = kernel.explore(shape, TopAbs_SOLID)
    if not any(_inside(sol, probe) for sol in solids):
        n = _mul(n, -1.0)
    face_point = _add(p0, _mul(n, _dot(_sub(plane_origin, p0), n)))
    u = _cross(n, d)
    if flip_side:
        u = _mul(u, -1.0)
    towards = _mul(n, -1.0) if flip_direction else n
    a = math.radians(angle_deg)
    allowance = a * (radius + k * thickness)
    half = allowance / 2.0

    near = _add(face_point, _mul(u, -half))
    far = _add(face_point, _mul(u, half))
    box = kernel.bounding_box(shape)
    size = 4.0 * math.dist(box[:3], box[3:]) + 10.0
    keep = kernel.boolean(shape, _half_space(near, _mul(u, -1.0), size),
                          "intersect")
    moving = kernel.boolean(shape, _half_space(far, u, size), "intersect")

    # the bend: the cut face of what stays, turned about the bend's axis
    inner = face_point if not flip_direction \
        else _add(face_point, _mul(n, -thickness))
    axis_point = _add(_add(inner, _mul(u, -half)), _mul(towards, radius))
    axis = gp_Ax1(gp_Pnt(*axis_point), gp_Dir(*d))
    sign = 1.0 if _dot(_v(gp_Vec(*u).Rotated(axis, 0.1)), towards) > 0 \
        else -1.0
    axis = gp_Ax1(gp_Pnt(*axis_point), gp_Dir(*_mul(d, sign)))
    sections = [f for f in kernel.faces(keep)
                if _kind(f) == GeomAbs_Plane
                and abs(_dot(face_normal(f, kernel.shape_centre(f)), u)
                        - 1.0) < 1e-6
                and abs(_dot(_sub(kernel.shape_centre(f), near), u)) < 1e-6]
    if not sections:
        raise KernelError("the fold line does not cross the sheet")
    pieces = [keep]
    for face in sections:
        pieces.append(BRepPrimAPI_MakeRevol(face, axis, a).Shape())
    move = gp_Trsf()
    move.SetTranslation(gp_Vec(*_mul(u, -allowance)))
    turn = gp_Trsf()
    turn.SetRotation(axis, a)
    placed = BRepBuilderAPI_Transform(moving, turn.Multiplied(move),
                                      True).Shape()
    pieces.append(placed)
    result = kernel.fuse_all(pieces)
    try:
        from OCP.ShapeUpgrade import ShapeUpgrade_UnifySameDomain
        unify = ShapeUpgrade_UnifySameDomain(result, True, True, True)
        unify.Build()
        result = unify.Shape()
    except Exception:
        pass
    return result


# ------------------------------------------------------------- the document


def measure(doc, base_face=None) -> Optional[float]:
    """The thickness of the part's body, from a base face as Inventor
    takes it when a body is converted, or from its biggest flat face."""
    shape = getattr(doc, "shape", None)
    if shape is None or not kernel.is_valid(shape):
        return None
    solids = kernel.explore(shape, TopAbs_SOLID)
    if base_face is not None:
        solid = next((sol for sol in solids
                      if any(f.IsSame(base_face) for f in kernel.faces(sol))),
                     None)
        if solid is None:
            raise KernelError("that face is not on the body")
        return thickness_of(solid, base_face)
    return thickness_of(max(solids, key=kernel.volume))


def convert(doc, thickness: Optional[str] = None, base_face=None,
            bend_radius: Optional[str] = None,
            k_factor: Optional[str] = None) -> SheetMetalDefaults:
    """Convert to Sheet Metal: the part keeps its file and its features
    and gains Sheet Metal Defaults, with the Thickness and BendRadius
    parameters every sheet metal feature reads.

    A part with a body already, a STEP file opened, is converted from a
    base face, as Inventor asks for one: its thickness is measured from
    there and the flat pattern lies on it.  Without one, the biggest flat
    face; an empty part starts at Inventor's default thickness.
    """
    if doc.sheet_metal is not None:
        return doc.sheet_metal
    if thickness is None:
        thickness = DEFAULT_THICKNESS if doc.units != "in" else "0.12"
        try:
            measured = measure(doc, base_face)
            if measured is not None:
                thickness = ("%.4f" % measured).rstrip("0").rstrip(".")
        except (KernelError, ValueError):
            pass
    base = []
    if base_face is not None:
        from .naming import RefSet
        refs = RefSet()
        refs.capture_from(doc.shape, "face", [base_face])
        base = refs.to_list()
    names = set(doc.params.names())
    # the part's material says how tight it bends and its K-factor: a
    # stainless part starts at 1.5 t, 6061 at 2.5 t (sheetrules)
    from .sheetrules import rules_for
    rules = rules_for(getattr(doc, "material", ""))
    radius = "Thickness" if abs(rules.min_radius - 1.0) < 1e-9         else "Thickness * %g" % rules.min_radius
    if k_factor is None and getattr(doc, "material", "") not in ("",
                                                                 "Generic"):
        k_factor = "%g" % rules.k_factor
    if "Thickness" not in names:
        doc.params.add("Thickness", thickness, doc.units,
                       "Sheet metal thickness")
    if "BendRadius" not in names:
        doc.params.add("BendRadius", radius, doc.units,
                       "Sheet metal bend radius")
    else:
        doc.params.set_expression("Thickness", thickness)
    if bend_radius is not None:
        doc.params.set_expression("BendRadius", bend_radius)
    doc.sheet_metal = SheetMetalDefaults("Thickness", "BendRadius",
                                         k_factor or DEFAULT_K)
    doc.sheet_metal.base = base
    doc.modified = True
    return doc.sheet_metal


def convert_to_standard(doc) -> None:
    """Convert to Standard Part: the features stay, the Sheet Metal tab
    goes, and the flat pattern with it."""
    doc.sheet_metal = None
    doc.modified = True


def flat_pattern(doc, features=None) -> FlatPattern:
    """The part's body laid flat with its K-factor, and the flat's own
    features on it: those of the part, or the ``features`` given."""
    if doc.sheet_metal is None:
        raise KernelError("the part is not sheet metal")
    shape = getattr(doc, "shape", None)
    if shape is None or not kernel.is_valid(shape):
        raise KernelError("there is no body to lay flat yet")
    scope = doc.parameter_scope()
    from .params import evaluate
    k = float(evaluate(doc.sheet_metal.k_factor, scope))
    t = float(evaluate(doc.sheet_metal.thickness, scope))
    if not 0.0 <= k <= 1.0:
        raise KernelError("the K-factor must be between 0 and 1")
    base = None
    if doc.sheet_metal.base:
        from .naming import RefSet
        found = RefSet.from_list(doc.sheet_metal.base).resolve_all(shape)[0]
        if not found:
            raise KernelError("the base face it was converted from is gone; "
                              "convert it again")
        base = found[0]
    flat = unfold(shape, k, base=base, thickness=t)
    if features is None:
        features = doc.sheet_metal.flat_features
    return with_features(flat, features, scope)


def with_features(flat: FlatPattern, features, scope) -> FlatPattern:
    """``flat`` with these features on it, one after the other; one that
    fails says so in its ``error`` and is left out."""
    for feature in features:
        if feature.suppressed:
            continue
        feature.error = ""
        try:
            flat = feature.apply(flat, scope)
        except (KernelError, ValueError) as exc:
            feature.error = str(exc)
    return flat


def flat_to_dxf(flat: FlatPattern, path: str, bend_lines: bool = True,
                units: str = "mm") -> str:
    """The flat pattern as a DXF to cut from, the way Inventor writes one:
    the outline and any holes on layer OUTER_PROFILE, and, when wanted,
    each bend's centre line on BEND_CENTERLINE, to be marked rather than
    cut.  Laid with its lower left corner on the origin."""
    from . import dxf
    from .sketch import SketchPlane
    x0, y0, _x1, _y1 = flat.box()
    plane = SketchPlane((x0, y0, 0.0), (0.0, 0.0, 1.0), (1.0, 0.0, 0.0))
    document = dxf.DxfDocument(units)
    for edge in kernel.explore(flat.outline(), TopAbs_EDGE):
        dxf._write_edge(document, TopoDS.Edge_s(edge), plane,
                        "OUTER_PROFILE")
    if bend_lines:
        for a, b, _angle in flat.bends:
            document.line((a[0] - x0, a[1] - y0), (b[0] - x0, b[1] - y0),
                          "BEND_CENTERLINE")
    return document.save(path)


# ------------------------------------------------------- the flat's features


@dataclass
class FlatFeature:
    """A feature of the Flat Pattern's own tree, applied to the sheet laid
    flat after everything the folded part does.  Only the Bend Perforation
    so far."""

    kind: str = "perforation"
    name: str = "Bend Perforation"
    suppressed: bool = False
    # Bend Perforation: slots down each bend line, with bridges of sheet
    # between them, so a plate cut flat can be bent by hand along them
    bends: str = "all"              # "all", or bend numbers "1, 3"
    # trapezoid (the default: cuts along the line, their ends angled off
    # it, open trapezoids whose tops all lie on the line), zigzag (V
    # shaped), straight, or custom (one repeat drawn in a sketch)
    style: str = "trapezoid"
    width: str = "1.5"              # the slot, as the cutter leaves it
    slot: str = "20"                # each slot's length along the bend
    bridge: str = "3"               # the sheet left between two slots
    margin: str = "Thickness * 2"   # sheet left whole at each end
    depth: str = "Thickness"        # how far a zigzag reaches off the line
    leg: str = "Thickness * 2"      # a trapezoid's angled ends, how long
    angle: str = "45"               # and at what angle to the line
    alternate: bool = True          # every other one to the other side
    # a custom pattern: one repeat, as polylines (u along the bend from 0,
    # v across it, the bend line at v = 0), taken from a sketch
    custom: List[List[Tuple[float, float]]] = field(default_factory=list)
    error: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {"kind": self.kind, "name": self.name,
                "suppressed": self.suppressed, "bends": self.bends,
                "style": self.style, "width": self.width, "slot": self.slot,
                "bridge": self.bridge, "margin": self.margin,
                "depth": self.depth, "leg": self.leg, "angle": self.angle,
                "alternate": self.alternate,
                "custom": [[list(p) for p in line] for line in self.custom]}

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "FlatFeature":
        out = cls()
        for key in ("kind", "name", "bends", "style", "width", "slot",
                    "bridge", "margin", "depth", "leg", "angle"):
            if key in data:
                setattr(out, key, str(data[key]))
        out.suppressed = bool(data.get("suppressed", False))
        out.alternate = bool(data.get("alternate", True))
        out.custom = [[(float(p[0]), float(p[1])) for p in line]
                      for line in data.get("custom") or [] if len(line) >= 2]
        return out

    def chosen(self, count: int) -> List[int]:
        """Which bends, by index from 0."""
        text = (self.bends or "all").strip().lower()
        if text == "all":
            return list(range(count))
        out = []
        for part in text.replace(";", ",").split(","):
            part = part.strip()
            if not part:
                continue
            number = int(part)
            if not 1 <= number <= count:
                raise ValueError("there is no bend %d; the flat has %d"
                                 % (number, count))
            out.append(number - 1)
        return out

    def cell(self, length: float, scope: Dict[str, float]
             ) -> List[List[Tuple[float, float]]]:
        """One repeat of the pattern, ``length`` along the bend, as
        polylines: u along it from 0, v across, the bend line at v = 0."""
        from .params import evaluate
        if self.style == "custom":
            if not self.custom:
                raise ValueError("the custom pattern is empty: take one from "
                                 "a sketch")
            return [list(line) for line in self.custom]
        if self.style == "straight":
            return [[(0.0, 0.0), (length, 0.0)]]
        if self.style == "zigzag":
            depth = float(evaluate(self.depth, scope))
            return [[(0.0, depth), (length / 2.0, -depth), (length, depth)]]
        leg = float(evaluate(self.leg, scope))
        angle = math.radians(float(evaluate(self.angle, scope)))
        du, dv = leg * math.cos(angle), leg * math.sin(angle)
        # the top along the line; each end turned off it, away from the
        # middle, so the cut is a trapezoid without its base
        return [[(-du, dv), (0.0, 0.0), (length, 0.0), (length + du, dv)]]

    def slots(self, flat: FlatPattern, scope: Dict[str, float]
              ) -> List[TopoDS_Shape]:
        """The slots, as faces on the flat."""
        from .params import evaluate
        width = float(evaluate(self.width, scope))
        slot = float(evaluate(self.slot, scope))
        bridge = float(evaluate(self.bridge, scope))
        margin = float(evaluate(self.margin, scope))
        if width <= 0 or slot <= 0 or bridge <= 0 or margin < 0:
            raise ValueError("the slot, its width and the bridges must be "
                             "more than 0")
        if self.style == "custom":
            if not self.custom:
                raise ValueError("the custom pattern is empty: take one "
                                 "from a sketch")
            us = [u for line in self.custom for u, _v in line]
            fixed = max(us) - min(us)
            if fixed <= 1e-9:
                raise ValueError("the custom pattern has no length along "
                                 "the bend")
        faces = []
        for index in self.chosen(len(flat.bends)):
            a, b, _angle = flat.bends[index]
            length = math.dist(a, b)
            usable = length - 2.0 * margin
            each = fixed if self.style == "custom" else slot
            if usable < each * 0.5:
                raise ValueError("bend %d is too short for its margins"
                                 % (index + 1))
            count = max(1, int((usable + bridge) // (each + bridge)))
            if self.style == "custom":
                # a drawn repeat keeps its size: the set is centred
                lead = margin + (usable - count * each
                                 - (count - 1) * bridge) / 2.0
            else:
                # a built in one stretches to fill the bend evenly
                each = (usable - (count - 1) * bridge) / count
                lead = margin
            along = ((b[0] - a[0]) / length, (b[1] - a[1]) / length)
            across = (-along[1], along[0])
            shape = self.cell(each, scope)
            u0 = min(u for line in shape for u, _v in line) \
                if self.style == "custom" else 0.0
            for i in range(count):
                start = lead + i * (each + bridge)
                side = -1.0 if (self.alternate and i % 2) else 1.0
                for line in shape:
                    points = []
                    for u, v in line:
                        at = start + (u - u0)
                        points.append((a[0] + along[0] * at
                                       + across[0] * v * side,
                                       a[1] + along[1] * at
                                       + across[1] * v * side))
                    faces.append(_slot_face(points, width))
        return faces

    def apply(self, flat: FlatPattern, scope: Dict[str, float]
              ) -> FlatPattern:
        faces = self.slots(flat, scope)
        if not faces:
            return flat
        cutter = faces[0] if len(faces) == 1 else kernel.compound(faces)
        outline = _cut_faces(flat.outline(), cutter)
        out = FlatPattern(faces=kernel.faces(outline), bends=list(flat.bends),
                          left_out=list(flat.left_out),
                          bend_info=list(flat.bend_info),
                          thickness=flat.thickness)
        try:
            out.solid = BRepPrimAPI_MakePrism(
                out.outline(), gp_Vec(0.0, 0.0, -flat.thickness)).Shape()
        except Exception:
            out.solid = None
        return out


def _slot_face(points, width: float) -> TopoDS_Shape:
    """A slot round a polyline on XY, ``width`` across, its ends round as
    a cutter leaves them."""
    from OCP.BRepOffsetAPI import BRepOffsetAPI_MakeOffset
    from OCP.GeomAbs import GeomAbs_Arc
    if len(points) == 2:
        # one straight line gives an offset no plane to work in: the
        # rounded slot is drawn as it is, two lines and two half circles
        from OCP.BRepBuilderAPI import (BRepBuilderAPI_MakeEdge,
                                        BRepBuilderAPI_MakeWire)
        from OCP.GC import GC_MakeArcOfCircle
        (x0, y0), (x1, y1) = points
        length = math.hypot(x1 - x0, y1 - y0)
        ux, uy = (x1 - x0) / length, (y1 - y0) / length
        nx, ny = -uy * width / 2.0, ux * width / 2.0
        r = width / 2.0
        a = gp_Pnt(x0 + nx, y0 + ny, 0.0)
        b = gp_Pnt(x1 + nx, y1 + ny, 0.0)
        c = gp_Pnt(x1 - nx, y1 - ny, 0.0)
        d = gp_Pnt(x0 - nx, y0 - ny, 0.0)
        tip1 = gp_Pnt(x1 + ux * r, y1 + uy * r, 0.0)
        tip0 = gp_Pnt(x0 - ux * r, y0 - uy * r, 0.0)
        wire = BRepBuilderAPI_MakeWire()
        wire.Add(BRepBuilderAPI_MakeEdge(a, b).Edge())
        wire.Add(BRepBuilderAPI_MakeEdge(
            GC_MakeArcOfCircle(b, tip1, c).Value()).Edge())
        wire.Add(BRepBuilderAPI_MakeEdge(c, d).Edge())
        wire.Add(BRepBuilderAPI_MakeEdge(
            GC_MakeArcOfCircle(d, tip0, a).Value()).Edge())
        return BRepBuilderAPI_MakeFace(wire.Wire(), True).Face()
    poly = BRepBuilderAPI_MakePolygon()
    for x, y in points:
        poly.Add(gp_Pnt(x, y, 0.0))
    wire = poly.Wire()
    maker = BRepOffsetAPI_MakeOffset()
    maker.Init(GeomAbs_Arc, False)
    maker.AddWire(wire)
    maker.Perform(width / 2.0)
    if not maker.IsDone():
        raise KernelError("could not draw a slot")
    loops = kernel.explore(maker.Shape(), TopAbs_WIRE)
    if not loops:
        raise KernelError("could not draw a slot")
    return BRepBuilderAPI_MakeFace(TopoDS.Wire_s(loops[0]), True).Face()


def _cut_faces(outline: TopoDS_Shape, cutter: TopoDS_Shape) -> TopoDS_Shape:
    """Flat faces less flat faces, on one plane."""
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut
    algo = BRepAlgoAPI_Cut(outline, cutter)
    if not algo.IsDone():
        raise KernelError("the slots could not be cut")
    return algo.Shape()


def pattern_from_sketch(sketch) -> List[List[Tuple[float, float]]]:
    """One repeat of a custom perforation, drawn in a sketch: its lines,
    chained into polylines, the sketch's X along the bend and its X axis
    the bend line itself."""
    closed, chains = kernel._chains(sketch)
    out = []
    for chain, loop in [(c, False) for c in chains] + [(c, True)
                                                      for c in closed]:
        if any(sketch.entities[e].kind != "line" for e in chain):
            raise KernelError("a perforation pattern is drawn in lines only")
        ends = [tuple(sketch.entities[e].points[:2]) for e in chain]
        if len(ends) == 1:
            order = list(ends[0])
        else:
            first, second = ends[0], ends[1]
            order = ([first[1], first[0]] if first[0] in second
                     else [first[0], first[1]])
            for p, q in ends[1:]:
                order.append(q if p == order[-1] else p)
        points = [(sketch.points[p].x, sketch.points[p].y) for p in order]
        if loop and points[0] != points[-1]:
            points.append(points[0])
        out.append(points)
    if not out:
        raise KernelError("the sketch has no lines to take a pattern from")
    return out
