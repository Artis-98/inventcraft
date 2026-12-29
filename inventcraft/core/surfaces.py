"""The geometry behind the Surface panel: patches, quilts and what is made of
them.  Shapes in, shapes out; the features are in ``surfacefeat``.

A surface body, a quilt, is a shell or a compound of them with no solid in it.
"""
from __future__ import annotations

import math
from typing import Any, List, Optional, Sequence, Tuple

import numpy as np

from OCP.BRep import BRep_Tool
from OCP.BRepAdaptor import BRepAdaptor_Curve, BRepAdaptor_Surface
from OCP.BRepBuilderAPI import (BRepBuilderAPI_MakeEdge,
                                BRepBuilderAPI_MakeFace,
                                BRepBuilderAPI_MakeSolid,
                                BRepBuilderAPI_MakeWire,
                                BRepBuilderAPI_Sewing)
from OCP.BRepPrimAPI import BRepPrimAPI_MakePrism
from OCP.GeomAbs import GeomAbs_CurveType, GeomAbs_Shape, GeomAbs_SurfaceType
from OCP.TopAbs import (TopAbs_EDGE, TopAbs_FACE, TopAbs_REVERSED,
                        TopAbs_SHELL, TopAbs_SOLID)
from OCP.TopLoc import TopLoc_Location
from OCP.TopoDS import TopoDS, TopoDS_Shape
from OCP.TopTools import (TopTools_IndexedDataMapOfShapeListOfShape,
                          TopTools_ListOfShape)
from OCP.gp import gp_Pnt, gp_Vec

from . import kernel
from .kernel import KernelError

SAMPLES = 25            # points along a curved edge a ruled face follows


# ------------------------------------------------------------ what it is


def is_surface(shape: Optional[TopoDS_Shape]) -> bool:
    """Whether a body is a surface: faces, and no solid."""
    return shape is not None and not shape.IsNull() \
        and not kernel.explore(shape, TopAbs_SOLID) \
        and bool(kernel.explore(shape, TopAbs_FACE))


def area(shape: TopoDS_Shape) -> float:
    return sum(kernel.face_area(f) for f in kernel.faces(shape))


def _edge_faces(shape: TopoDS_Shape):
    from OCP.TopExp import TopExp
    out = TopTools_IndexedDataMapOfShapeListOfShape()
    TopExp.MapShapesAndAncestors_s(shape, TopAbs_EDGE, TopAbs_FACE, out)
    return out


def faces_of_edge(shape: TopoDS_Shape, edge: TopoDS_Shape) -> List[Any]:
    held = _edge_faces(shape)
    if not held.Contains(edge):
        return []
    return [TopoDS.Face_s(f) for f in held.FindFromKey(edge)]


def free_edges(shape: TopoDS_Shape) -> List[Any]:
    """The edges only one face has, once: what a closed quilt has none
    of.  A seam, twice on its own face, is not one."""
    held = _edge_faces(shape)
    out = []
    for i in range(1, held.Extent() + 1):
        edge = TopoDS.Edge_s(held.FindKey(i))
        if held.FindFromIndex(i).Extent() == 1 \
                and not BRep_Tool.Degenerated_s(edge):
            out.append(edge)
    return out


def quilt(shapes: Sequence[TopoDS_Shape], tolerance: float = 1e-4
          ) -> TopoDS_Shape:
    """Faces sewn where they meet, left a surface."""
    sew = BRepBuilderAPI_Sewing(float(tolerance))
    count = 0
    for shape in shapes:
        for face in kernel.explore(shape, TopAbs_FACE):
            sew.Add(face)
            count += 1
    if not count:
        raise KernelError("there are no surfaces")
    sew.Perform()
    out = sew.SewedShape()
    shells = kernel.explore(out, TopAbs_SHELL)
    loose = [f for f in kernel.explore(out, TopAbs_FACE)
             if not any(any(f.IsSame(g) for g in kernel.faces(s))
                        for s in shells)]
    pieces = [_facing(s) for s in shells] + [_shell(f) for f in loose]
    return pieces[0] if len(pieces) == 1 else kernel.compound(pieces)


def _shell(face: TopoDS_Shape) -> TopoDS_Shape:
    from OCP.BRep import BRep_Builder
    from OCP.TopoDS import TopoDS_Shell
    out, build = TopoDS_Shell(), BRep_Builder()
    build.MakeShell(out)
    build.Add(out, face)
    return out


def _facing(shell: TopoDS_Shape) -> TopoDS_Shape:
    """A shell whose faces all look the same way."""
    from OCP.ShapeFix import ShapeFix_Shell
    fix = ShapeFix_Shell()
    fix.FixFaceOrientation(TopoDS.Shell_s(shell))
    out = fix.Shell()
    return shell if out is None or out.IsNull() else out


# ---------------------------------------------------------------- stitch


def stitch(shapes: Sequence[TopoDS_Shape], tolerance: float = 0.01,
           solid: bool = True) -> TopoDS_Shape:
    """Stitch: quilts made one where their edges lie within the
    tolerance, and a solid of it when nothing is left open."""
    out = quilt(shapes, tolerance)
    if not solid:
        return out
    shells = kernel.explore(out, TopAbs_SHELL)
    made, left = [], []
    for shell in shells:
        (left if free_edges(shell) else made).append(shell)
    if not made:
        return out
    solids = [solid_of(shell) for shell in made]
    # a closed quilt inside another is a hole in it
    solids.sort(key=lambda s: -kernel.volume(s))
    whole = solids[0]
    for one in solids[1:]:
        inner = kernel.vertex_point(kernel.vertices(one)[0])
        cut = kernel.point_inside(whole, inner)
        whole = kernel.boolean(whole, one, "cut") if cut \
            else kernel.compound([whole, one])
    return whole if not left else kernel.compound([whole] + left)


def solid_of(shell: TopoDS_Shape) -> TopoDS_Shape:
    """The solid a closed quilt bounds, the right way out."""
    from OCP.BRepLib import BRepLib
    if free_edges(shell):
        raise KernelError("the surfaces leave %d open edge(s): there is no "
                          "inside to fill" % len(free_edges(shell)))
    out = BRepBuilderAPI_MakeSolid(TopoDS.Shell_s(shell)).Solid()
    BRepLib.OrientClosedSolid_s(out)
    if kernel.volume(out) < 0:
        out = BRepBuilderAPI_MakeSolid(
            TopoDS.Shell_s(shell.Reversed())).Solid()
    return out


# --------------------------------------------------------- boundary patch


def loops(edges: Sequence[TopoDS_Shape], tolerance: float = 1e-3
          ) -> List[Any]:
    """The closed wires picked edges make; an open one is refused."""
    from OCP.ShapeAnalysis import ShapeAnalysis_FreeBounds
    from OCP.TopTools import TopTools_HSequenceOfShape
    given = TopTools_HSequenceOfShape()
    for edge in edges:
        given.Append(edge)
    got = TopTools_HSequenceOfShape()
    ShapeAnalysis_FreeBounds.ConnectEdgesToWires_s(given, tolerance, False,
                                                   got)
    out = []
    for i in range(1, got.Length() + 1):
        wire = TopoDS.Wire_s(got.Value(i))
        ends = _open_ends(wire)
        if ends > tolerance * 2:
            raise KernelError("the edges do not close: there is a gap of "
                              "%.4g mm" % ends)
        out.append(wire)
    return out


def _open_ends(wire) -> float:
    from OCP.TopExp import TopExp
    from OCP.TopoDS import TopoDS_Vertex
    a, b = TopoDS_Vertex(), TopoDS_Vertex()
    TopExp.Vertices_s(wire, a, b)
    if a.IsNull() or b.IsNull():
        return 0.0
    return BRep_Tool.Pnt_s(a).Distance(BRep_Tool.Pnt_s(b))


def patch(edges: Sequence[TopoDS_Shape], beside: Sequence[Any] = (),
          condition: str = "contact") -> TopoDS_Shape:
    """A surface over each closed loop of edges.
    ``beside`` is the face next to each edge, or None, which a "tangent"
    or "smooth" patch leaves in line with."""
    if not edges:
        raise KernelError("pick the edges round the opening")
    beside = list(beside) + [None] * (len(edges) - len(beside))
    order = {"contact": GeomAbs_Shape.GeomAbs_C0,
             "tangent": GeomAbs_Shape.GeomAbs_G1,
             # OpenCASCADE counts the order: 2 is curvature, and C1's place
             "smooth": GeomAbs_Shape.GeomAbs_C1}.get(condition)
    if order is None:
        raise KernelError("a patch meets its edges in contact, tangent or "
                          "smooth, not %r" % condition)
    out = []
    for wire in loops(edges):
        if condition == "contact":
            flat = BRepBuilderAPI_MakeFace(wire, True)
            if flat.IsDone():
                out.append(flat.Face())
                continue
        out.append(_filled(wire, edges, beside, order))
    return quilt(out)


def _filled(wire, edges, beside, order):
    from OCP.BRepOffsetAPI import BRepOffsetAPI_MakeFilling
    made = BRepOffsetAPI_MakeFilling()
    contact = GeomAbs_Shape.GeomAbs_C0
    if order != contact:
        for spot in _crown(wire, edges, beside):
            made.Add(gp_Pnt(*[float(c) for c in spot]))
    for edge in kernel.explore(wire, TopAbs_EDGE):
        edge = TopoDS.Edge_s(edge)
        face = next((f for e, f in zip(edges, beside)
                     if e.IsSame(edge) and f is not None), None)
        if face is None or order == contact:
            made.Add(edge, contact, True)
        else:
            made.Add(edge, TopoDS.Face_s(face), order, True)
    why = ("no surface fits those edges" if order == contact else
           "no surface can be in line with every face round that opening. "
           "Faces that meet at a sharp corner there cannot both be "
           "followed: round the corner, or use contact")
    try:
        made.Build()
        done = made.IsDone()
    except Exception as exc:                            # noqa: BLE001
        raise KernelError(why) from exc
    faces = kernel.explore(made.Shape(), TopAbs_FACE) if done else []
    if not faces:
        raise KernelError(why)
    if order != contact and _off_line(faces[0], wire, edges,
                                      beside) > OFF_LINE:
        raise KernelError(why)
    return faces[0]


OFF_LINE = 5.0          # degrees a patch in line may be out by


def _off_line(patched, wire, edges, beside) -> float:
    """The most a patch leans away from its neighbours, in degrees, at
    three places on each edge."""
    patched = TopoDS.Face_s(patched)
    worst = 0.0
    for edge in kernel.explore(wire, TopAbs_EDGE):
        face = next((f for e, f in zip(edges, beside)
                     if e.IsSame(edge) and f is not None), None)
        if face is None:
            continue
        curve = BRepAdaptor_Curve(TopoDS.Edge_s(edge))
        a, b = curve.FirstParameter(), curve.LastParameter()
        for part in (0.25, 0.5, 0.75):
            p = curve.Value(a + (b - a) * part)
            at = (p.X(), p.Y(), p.Z())
            lean = abs(float(np.dot(_normal_at(patched, at),
                                    _normal_at(TopoDS.Face_s(face), at))))
            worst = max(worst, float(np.degrees(np.arccos(min(lean, 1.0)))))
    return worst


def _crown(wire, edges, beside) -> List[np.ndarray]:
    """Where the middle of a patch in line with its neighbours rises to.

    Left to itself the solver answers walls standing square to the
    opening with a flat lid: its slope there is nothing, which is in line
    with anything.  The arc that leaves the edge at the wall's own slope
    and is level in the middle rises by the radius times tan(slope / 2),
    exact for a round opening.  No points when the neighbours lie flat
    or disagree, since the edges then say enough."""
    spots, ways, weights = [], [], []
    for edge in kernel.explore(wire, TopAbs_EDGE):
        face = next((f for e, f in zip(edges, beside)
                     if e.IsSame(edge) and f is not None), None)
        curve = BRepAdaptor_Curve(TopoDS.Edge_s(edge))
        ends = np.linspace(curve.FirstParameter(), curve.LastParameter(), 17)
        size = kernel.edge_length(edge) / 16.0
        for u in (ends[:-1] + ends[1:]) / 2.0:
            p, v = gp_Pnt(), gp_Vec()
            curve.D1(float(u), p, v)
            at = np.array([p.X(), p.Y(), p.Z()])
            spots.append(at)
            weights.append(size)
            ways.append(np.zeros(3) if face is None else _outward(
                TopoDS.Face_s(face), edge, at, _unit([v.X(), v.Y(), v.Z()])))
    spots, ways = np.array(spots), np.array(ways)
    weights = np.array(weights) / sum(weights)
    middle, mean = weights @ spots, weights @ ways
    if np.linalg.norm(mean) < 0.05:
        return []
    up = _unit(mean)
    inward = middle - spots
    inward -= np.outer(inward @ up, up)
    reach = np.linalg.norm(inward, axis=1)
    level = weights @ (np.einsum("ij,ij->i", ways, inward)
                       / np.maximum(reach, 1e-9))
    rise = float(weights @ (ways @ up))
    height = (weights @ reach) * min(rise / max(1.0 + level, 1e-6), 2.0)
    return [middle + up * height]


# ------------------------------------------------------ along an edge


def _unit(v) -> np.ndarray:
    v = np.asarray(v, float)
    size = float(np.linalg.norm(v))
    if size < 1e-12:
        raise KernelError("a direction has no length")
    return v / size


def _normal_at(face, point) -> np.ndarray:
    """A face's outward normal where it comes nearest a point."""
    from OCP.BRepLProp import BRepLProp_SLProps
    from OCP.ShapeAnalysis import ShapeAnalysis_Surface
    from OCP.gp import gp_Pnt2d  # noqa: F401 - the type ValueOfUV answers
    at = ShapeAnalysis_Surface(BRep_Tool.Surface_s(face)).ValueOfUV(
        gp_Pnt(*[float(c) for c in point]), 1e-6)
    props = BRepLProp_SLProps(BRepAdaptor_Surface(face), at.X(), at.Y(), 1,
                              1e-9)
    if not props.IsNormalDefined():
        raise KernelError("the face has no normal at that edge")
    n = props.Normal()
    sign = -1.0 if face.Orientation() == TopAbs_REVERSED else 1.0
    return sign * np.array([n.X(), n.Y(), n.Z()])


def _along(edge, count: int = SAMPLES):
    """(point, tangent) pairs along an edge; two of them for a line."""
    curve = BRepAdaptor_Curve(TopoDS.Edge_s(edge))
    straight = curve.GetType() == GeomAbs_CurveType.GeomAbs_Line
    a, b = curve.FirstParameter(), curve.LastParameter()
    out = []
    for u in np.linspace(a, b, 2 if straight else count):
        p, v = gp_Pnt(), gp_Vec()
        curve.D1(float(u), p, v)
        out.append((np.array([p.X(), p.Y(), p.Z()]),
                    _unit([v.X(), v.Y(), v.Z()])))
    return out, straight


def _outward(face, edge, point, tangent) -> np.ndarray:
    """From an edge away from its face, in the face's own plane there."""
    n = _normal_at(face, point)
    side = _unit(np.cross(tangent, n))
    from OCP.BRepClass import BRepClass_FaceClassifier
    from OCP.TopAbs import TopAbs_IN, TopAbs_ON
    size = max(kernel.edge_length(edge) * 1e-3, 1e-3)
    ask = BRepClass_FaceClassifier()
    ask.Perform(TopoDS.Face_s(face), gp_Pnt(*(point + side * size)),
                size * 0.2)
    return -side if ask.State() in (TopAbs_IN, TopAbs_ON) else side


def _curve_through(points) -> Any:
    """An edge through points: a line for two, else one smooth curve."""
    from OCP.GeomAPI import GeomAPI_Interpolate
    from OCP.TColgp import TColgp_HArray1OfPnt
    if len(points) == 2:
        return BRepBuilderAPI_MakeEdge(gp_Pnt(*points[0]),
                                       gp_Pnt(*points[1])).Edge()
    closed = np.linalg.norm(points[0] - points[-1]) < 1e-6
    use = points[:-1] if closed else points
    held = TColgp_HArray1OfPnt(1, len(use))
    for i, p in enumerate(use):
        held.SetValue(i + 1, gp_Pnt(*[float(c) for c in p]))
    made = GeomAPI_Interpolate(held, closed, 1e-7)
    made.Perform()
    if not made.IsDone():
        raise KernelError("no curve goes through the far side of an edge")
    return BRepBuilderAPI_MakeEdge(made.Curve()).Edge()


KINDS = ("normal", "tangent", "vector")


def ruled(shape: TopoDS_Shape, edges: Sequence[TopoDS_Shape],
          distance: float, kind: str = "normal", angle: float = 0.0,
          vector: Sequence[float] = (0, 0, 1), flip: bool = False,
          faces: Sequence[Any] = (), whole: bool = True) -> TopoDS_Shape:
    """Ruled surface: straight out from edges by a distance,
    square to the face beside each one, in line with it, or along a
    vector, turned about the edge by an angle in degrees.  ``whole`` False
    is as it was up to 0.6.8, for the files made with it: each edge went
    from the first face beside it, whichever that was."""
    if kind not in KINDS:
        raise KernelError("a ruled surface is normal, tangent or vector, "
                          "not %r" % kind)
    if abs(distance) < 1e-9:
        raise KernelError("the distance must be more than nothing")
    runs = []
    faces = list(faces) + [None] * (len(edges) - len(faces))
    if whole and kind != "vector":
        faces = _one_side(shape, edges, faces)
    for edge, face in zip(edges, faces):
        edge = TopoDS.Edge_s(edge)
        beside = faces_of_edge(shape, edge)
        if face is None and beside:
            face = beside[0]
        if face is None and kind != "vector":
            raise KernelError("an edge has no face beside it to go from")
        spots, straight = _along(edge)
        # out of the face is one side all along the edge: asked once, in
        # the middle, and carried
        ways = []
        middle = spots[len(spots) // 2]
        if straight:
            middle = ((spots[0][0] + spots[1][0]) / 2, spots[0][1])
        hand = 1.0
        if kind != "vector":
            out = _outward(face, edge, *middle)
            hand = 1.0 if float(out @ np.cross(
                middle[1], _normal_at(face, middle[0]))) > 0 else -1.0
        for p, t in spots:
            if kind == "vector":
                way = _unit(vector)
                square = np.cross(t, way)
            else:
                n = _normal_at(face, p)
                away = hand * _unit(np.cross(t, n))
                way, square = (n, away) if kind == "normal" else (away, n)
            if angle:
                a = math.radians(angle)
                way = _unit(way * math.cos(a) + _unit(square) * math.sin(a))
            ways.append(-way if flip else way)
        runs.append([edge, [p for p, _t in spots], ways, straight])
    _mitre(runs)
    out = []
    for edge, points, ways, _straight in runs:
        if all(np.linalg.norm(w - ways[0]) < 1e-9 for w in ways):
            out.append(BRepPrimAPI_MakePrism(edge, gp_Vec(
                *[float(c) * distance for c in ways[0]])).Shape())
            continue
        ends = [p + w * distance for p, w in zip(points, ways)]
        if max(np.linalg.norm(p - ends[0]) for p in ends) < 1e-6:
            raise KernelError("the surface closes to a point at that "
                              "distance: use a shorter one")
        far = _curve_through(ends)
        from OCP.BRepFill import BRepFill
        near = _curve_through(points) if _backwards(edge, points) else edge
        face = BRepFill.Face_s(TopoDS.Edge_s(near), TopoDS.Edge_s(far))
        if face.IsNull():
            raise KernelError("no ruled surface goes along that edge")
        out.append(face)
    return quilt(out, 1e-4)


def _one_side(shape, edges, faces) -> List[Any]:
    """The face each edge goes from, where none was said.  The first one
    beside it, which on a rounded block is the lid for some edges of its
    rim and the wall for others: then all go from the face they share, not
    half of them up and half of them sideways."""
    loose = [i for i, f in enumerate(faces) if f is None]
    beside = {i: faces_of_edge(shape, TopoDS.Edge_s(edges[i]))
              for i in loose}
    if len(loose) < 2 or not all(beside.values()):
        return faces
    shared = [f for f in beside[loose[0]]
              if all(any(f.IsSame(g) for g in beside[i]) for i in loose)]
    if len(shared) != 1:
        return faces
    first = [beside[i][0].IsSame(shared[0]) for i in loose]
    if any(first) and not all(first):
        faces = [shared[0] if i in beside else f
                 for i, f in enumerate(faces)]
    return faces


def _backwards(edge, points) -> bool:
    return edge.Orientation() == TopAbs_REVERSED


def _mitre(runs) -> None:
    """Where two straight edges meet, both strips end on the one corner."""
    ends = []
    for i, (_e, points, ways, straight) in enumerate(runs):
        if straight:
            ends += [(i, 0, points[0]), (i, -1, points[-1])]
    for k, (i, a, p) in enumerate(ends):
        for j, b, q in ends[k + 1:]:
            if i == j or np.linalg.norm(p - q) > 1e-5:
                continue
            u, v = runs[i][2][a], runs[j][2][b]
            c = float(u @ v)
            if c > 1 - 1e-9 or c < -0.95:
                continue
            both = (u + v) / (1.0 + c)
            runs[i][2][a] = both
            runs[j][2][b] = both.copy()


# --------------------------------------------------------- offset, thicken


def offset(shape: TopoDS_Shape, distance: float) -> TopoDS_Shape:
    """Surfaces moved along their normals, corners kept corners; a copy of
    them in place for nothing."""
    from OCP.BRepBuilderAPI import BRepBuilderAPI_Copy
    if abs(distance) < 1e-9:
        return quilt([BRepBuilderAPI_Copy(shape).Shape()])
    return quilt([_moved(one, distance, False) for one in _pieces(shape)])


def thicken(shape: TopoDS_Shape, distance: float, side: str = "out"
            ) -> TopoDS_Shape:
    """A solid of surfaces given a thickness: "out" along their normals,
    "in" against them, or "both", half each way."""
    if distance <= 1e-9:
        raise KernelError("the thickness must be more than nothing")
    out = []
    for piece in _pieces(shape):
        amount = -distance if side == "in" else distance
        if side == "both":
            piece = kernel.explore(offset(piece, -distance / 2),
                                   TopAbs_SHELL)[0]
        out.append(_moved(piece, amount, True))
    whole = out[0]
    for one in out[1:]:
        whole = kernel.boolean(whole, one, "join")
    return whole


def _pieces(shape) -> List[Any]:
    sewn = quilt([shape])
    return kernel.explore(sewn, TopAbs_SHELL)


def _moved(shell, distance: float, solid: bool):
    from OCP.BRepOffset import (BRepOffset_MakeOffset, BRepOffset_Mode)
    from OCP.GeomAbs import GeomAbs_JoinType
    if solid and len(kernel.faces(shell)) == 1:
        try:
            got = kernel.thicken_face(kernel.faces(shell)[0], distance)
            if kernel.volume(got) > 0 and kernel.sound(got):
                return got
        except KernelError:
            pass
    maker = BRepOffset_MakeOffset()
    maker.Initialize(shell, float(distance), 1e-4,
                     BRepOffset_Mode.BRepOffset_Skin, True, False,
                     GeomAbs_JoinType.GeomAbs_Intersection, solid, False)
    try:
        maker.MakeOffsetShape()
        done = maker.IsDone()
    except Exception as exc:                            # noqa: BLE001
        raise KernelError("the surfaces cannot be moved %.4g mm"
                          % distance) from exc
    if not done:
        raise KernelError("the surfaces cannot be moved %.4g mm: a corner "
                          "or a curve is tighter than that" % distance)
    out = maker.Shape()
    if not solid:
        return out
    solids = kernel.explore(out, TopAbs_SOLID)
    if not solids:
        shells = kernel.explore(out, TopAbs_SHELL)
        if not shells:
            raise KernelError("the surfaces cannot be thickened")
        solids = [solid_of(shells[0])]
    return _outside_out(solids[0])


def _outside_out(solid):
    from OCP.BRepLib import BRepLib
    solid = TopoDS.Solid_s(solid)
    BRepLib.OrientClosedSolid_s(solid)
    if kernel.volume(solid) < 0:
        shells = kernel.explore(solid, TopAbs_SHELL)
        solid = BRepBuilderAPI_MakeSolid(
            TopoDS.Shell_s(shells[0].Reversed())).Solid()
    return solid


# ------------------------------------------------------------ split, trim


def _list(shapes) -> TopTools_ListOfShape:
    out = TopTools_ListOfShape()
    for shape in shapes:
        out.Append(shape)
    return out


def split(shape: TopoDS_Shape, tools: Sequence[TopoDS_Shape]
          ) -> TopoDS_Shape:
    """A shape cut apart by others, nothing taken away."""
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Splitter
    maker = BRepAlgoAPI_Splitter()
    maker.SetArguments(_list([shape]))
    maker.SetTools(_list(tools))
    maker.SetRunParallel(True)
    maker.Build()
    if not maker.IsDone():
        raise KernelError("the surface could not be cut there")
    return maker.Shape()


def big_plane(origin, normal, shape: TopoDS_Shape) -> TopoDS_Shape:
    """A flat face reaching past a shape all round."""
    from OCP.gp import gp_Dir, gp_Pln
    box = kernel.bounding_box(shape)
    middle = np.array([(box[i] + box[i + 3]) / 2 for i in range(3)])
    n, o = _unit(normal), np.asarray(origin, float)
    middle = middle - n * float((middle - o) @ n)
    size = math.dist(box[:3], box[3:]) + 1.0
    return BRepBuilderAPI_MakeFace(
        gp_Pln(gp_Pnt(*middle), gp_Dir(*n)), -size, size, -size, size).Face()


def nearest(shape: TopoDS_Shape, point) -> Tuple[float, np.ndarray, Any]:
    """(distance, where, on which face) of a shape nearest a point."""
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeVertex
    from OCP.BRepExtrema import BRepExtrema_DistShapeShape
    vertex = BRepBuilderAPI_MakeVertex(
        gp_Pnt(*[float(c) for c in point])).Vertex()
    best = None
    for face in kernel.faces(shape):
        ask = BRepExtrema_DistShapeShape(vertex, face)
        if not ask.IsDone() or not ask.NbSolution():
            continue
        if best is None or ask.Value() < best[0] - 1e-9:
            p = ask.PointOnShape2(1)
            best = (ask.Value(), np.array([p.X(), p.Y(), p.Z()]), face)
    if best is None:
        raise KernelError("there is no surface there")
    return best


def inside_point(face) -> np.ndarray:
    """A point on a face, well inside its edges, which its centre need
    not be."""
    from OCP.BRepGProp import BRepGProp_Face
    from OCP.BRepTools import BRepTools
    from OCP.BRepTopAdaptor import BRepTopAdaptor_FClass2d
    from OCP.TopAbs import TopAbs_IN
    from OCP.gp import gp_Pnt2d
    face = TopoDS.Face_s(face)
    u0, u1, v0, v1 = BRepTools.UVBounds_s(face)
    ask = BRepTopAdaptor_FClass2d(face, 1e-7)
    surface = BRepAdaptor_Surface(face)
    # the spot with the most room round it, on a coarse then finer grid
    for n in (5, 9, 17, 33, 65):
        us = u0 + (np.arange(n) + 0.5) / n * (u1 - u0)
        vs = v0 + (np.arange(n) + 0.5) / n * (v1 - v0)
        hit = np.array([[ask.Perform(gp_Pnt2d(float(u), float(v)))
                         == TopAbs_IN for v in vs] for u in us])
        if not hit.any():
            continue
        room = hit.astype(int)
        pad = np.pad(hit, 1)
        for du in (-1, 0, 1):
            for dv in (-1, 0, 1):
                room += pad[1 + du:n + 1 + du, 1 + dv:n + 1 + dv] & hit
        i, j = np.unravel_index(int(room.argmax()), room.shape)
        p = surface.Value(float(us[i]), float(vs[j]))
        return np.array([p.X(), p.Y(), p.Z()])
    return np.array(kernel.shape_centre(face))


def side_of(tool: TopoDS_Shape, point) -> int:
    """Which side of a surface a point is on: 1 where its normal points,
    -1 behind, 0 on it."""
    gap, foot, face = nearest(tool, point)
    if gap < 1e-6:
        return 0
    return 1 if float((np.asarray(point, float) - foot)
                      @ _normal_at(face, foot)) > 0 else -1


def halves(shape: TopoDS_Shape, tool: TopoDS_Shape
           ) -> Tuple[List[TopoDS_Shape], List[TopoDS_Shape]]:
    """The solids a surface cuts a solid into: those on the side it faces,
    and those behind it.  One in all means it does not reach right across."""
    front: List[TopoDS_Shape] = []
    back: List[TopoDS_Shape] = []
    for piece in kernel.split_pieces(shape, [tool]):
        side = 0.0
        for face in kernel.faces(piece):
            # one the cut made lies on the surface, and looks out of the
            # piece: away from the side the piece is on
            at = inside_point(face)
            gap, foot, on = nearest(tool, at)
            if gap > 1e-5:
                continue
            side = -float(_normal_at(face, at) @ _normal_at(on, foot))
            if abs(side) > 0.5:
                break
        (front if side > 0 else back).append(piece)
    return front, back


def trim(shape: TopoDS_Shape, tool: TopoDS_Shape, flip: bool = False,
         at: Sequence[Sequence[float]] = ()) -> TopoDS_Shape:
    """Trim: cut by a surface or a plane, and the pieces
    on one side of it taken away; ``at`` names them by points on them
    instead."""
    pieces = kernel.explore(split(shape, [tool]), TopAbs_FACE)
    if len(pieces) <= len(kernel.faces(shape)):
        raise KernelError("the cutting tool does not cut the surface apart")
    if len(at):
        gone = [min(range(len(pieces)), key=lambda i: nearest(
            pieces[i], p)[0]) for p in at]
        keep = [p for i, p in enumerate(pieces) if i not in gone]
    else:
        away = -1 if flip else 1
        keep = [p for p in pieces
                if side_of(tool, inside_point(p)) != away]
    if not keep:
        raise KernelError("nothing would be left of the surface")
    if len(keep) == len(pieces):
        raise KernelError("there is nothing of the surface on that side")
    return quilt(keep)


# ----------------------------------------------------------------- extend


def extend(shape: TopoDS_Shape, edges: Sequence[TopoDS_Shape],
           distance: float, whole: bool = True) -> TopoDS_Shape:
    """Extend: a surface made longer past its open
    edges, on the surface it is when it can go on, else straight on.
    ``whole`` False is as it was up to 0.6.8, for the files made with it:
    an edge that could not grow stayed as it was, and nobody was told."""
    if distance <= 1e-9:
        raise KernelError("the distance must be more than nothing")
    open_ = free_edges(shape)
    strips = []
    grown = {}
    faces = kernel.faces(shape)
    for edge in edges:
        if not any(edge.IsSame(e) for e in open_):
            raise KernelError("only an open edge of a surface can be "
                              "extended")
        face = next(iter(faces_of_edge(shape, edge)))
        at = next(i for i, f in enumerate(faces) if f.IsSame(face))
        side = _natural_side(face, edge)
        if side is None:
            strips.append((edge, face))
        else:
            grown.setdefault(at, {})[side] = edge
    out = []
    for i, face in enumerate(faces):
        if i not in grown:
            out.append(face)
        elif whole and BRepAdaptor_Surface(TopoDS.Face_s(face)).GetType() == \
                GeomAbs_SurfaceType.GeomAbs_SurfaceOfExtrusion:
            out.append(face)
            out += _run_on(face, grown[i], distance)
        else:
            out.append(_grown(face, list(grown[i]), distance, whole))
    if strips:
        out.append(ruled(shape, [e for e, _f in strips], distance,
                         "tangent", faces=[f for _e, f in strips]))
    sewn = quilt(out, 1e-4)
    try:
        made = quilt([kernel.unify(sewn)])
    except (KernelError, AttributeError):
        made = sewn
    if whole:
        left = still_open(made, edges)
        if left:
            raise KernelError("%d of the edges cannot be extended" % left)
    return made


def still_open(shape, edges) -> int:
    """How many of these edges are open edges yet, where they were."""
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeVertex
    from OCP.BRepExtrema import BRepExtrema_DistShapeShape
    rim = kernel.compound(free_edges(shape))
    count = 0
    for edge in edges:
        spots, _straight = _along(TopoDS.Edge_s(edge))
        middle = (spots[0][0] + spots[1][0]) / 2 if len(spots) == 2 \
            else spots[len(spots) // 2][0]
        near = BRepExtrema_DistShapeShape(
            BRepBuilderAPI_MakeVertex(gp_Pnt(*map(float, middle))).Vertex(),
            rim)
        count += near.IsDone() and near.Value() < 1e-6
    return count


def _natural_side(face, edge) -> Optional[int]:
    """Which side of its surface's own rectangle an edge is, 0 to 3 for
    u min, u max, v min, v max; None when the face is no such rectangle."""
    from OCP.BRepTools import BRepTools
    from OCP.gp import gp_Pnt2d
    face, edge = TopoDS.Face_s(face), TopoDS.Edge_s(edge)
    if BRepAdaptor_Surface(face).GetType() == \
            GeomAbs_SurfaceType.GeomAbs_Plane:
        return None             # a strip is exact, whatever its outline
    bounds = BRepTools.UVBounds_s(face)
    span = (bounds[1] - bounds[0], bounds[3] - bounds[2])
    found = None
    for one in kernel.edges(face):
        one = TopoDS.Edge_s(one)
        first = last = 0.0
        got = BRep_Tool.CurveOnSurface_s(one, face, first, last)
        curve = got[0] if isinstance(got, tuple) else got
        if curve is None:
            return None
        a, b = BRep_Tool.Range_s(one, face) if hasattr(
            BRep_Tool, "Range_s") else (first, last)
        spots = [curve.Value(a + (b - a) * k / 4) for k in range(5)]
        side = None
        for k in range(4):
            where = [p.X() if k < 2 else p.Y() for p in spots]
            if all(abs(w - bounds[k]) < 1e-6 * max(span[k // 2], 1.0)
                   for w in where):
                side = k
        if side is None:
            return None
        if one.IsSame(edge):
            found = side
    return found


def _run_on(face, sides, distance: float) -> List[Any]:
    """What an extruded curve is made longer by, straight on past each of
    ``sides`` ({side: edge}), and the corner between two that meet.  Growing
    the face itself gave it back as it was."""
    from OCP.BRepTools import BRepTools
    face = TopoDS.Face_s(face)
    bounds = BRepTools.UVBounds_s(face)
    skin = BRepAdaptor_Surface(face)
    ways, out = {}, []
    for side, edge in sides.items():
        uv = [(bounds[0] + bounds[1]) / 2, (bounds[2] + bounds[3]) / 2]
        uv[side // 2] = bounds[side]
        du, dv = gp_Vec(), gp_Vec()
        skin.D1(uv[0], uv[1], gp_Pnt(), du, dv)
        way = (du, dv)[side // 2]
        if way.Magnitude() < 1e-12:
            raise KernelError("the surface has no direction to go on in "
                              "there")
        way.Normalize()
        way.Multiply(distance if side % 2 else -distance)
        ways[side] = way
        out.append(BRepPrimAPI_MakePrism(edge, way).Shape())
    for a in (0, 1):
        for b in (2, 3):
            if a in ways and b in ways:
                p = skin.Value(bounds[a], bounds[b])
                side = BRepBuilderAPI_MakeEdge(
                    p, p.Translated(ways[a])).Edge()
                out.append(BRepPrimAPI_MakePrism(side, ways[b]).Shape())
    return out


def _grown(face, sides, distance: float, whole: bool = True):
    from OCP.BRepLib import BRepLib
    from OCP.TopoDS import TopoDS_Face
    if whole:
        on = _round_on(TopoDS.Face_s(face), sides, distance)
        if on is not None:
            return on
    out = TopoDS_Face()
    BRepLib.ExtendFace_s(TopoDS.Face_s(face), float(distance),
                         0 in sides, 1 in sides, 2 in sides, 3 in sides, out)
    if out.IsNull():
        raise KernelError("the surface cannot be extended there")
    if out.Orientation() != face.Orientation():
        out = TopoDS.Face_s(out.Oriented(face.Orientation()))
    return out


def _round_on(face, sides, distance: float):
    """A face grown round the axis it turns about, or over a ball, by the
    distance along it; None where it is no such face.  Growing it the usual
    way measured straight across, so a small radius got too much, and a side
    at the surface's own zero angle did not move at all."""
    from OCP.BRepTools import BRepTools
    skin = BRepAdaptor_Surface(face)
    ball = skin.GetType() == GeomAbs_SurfaceType.GeomAbs_Sphere
    turns = (skin.IsUPeriodic(), skin.IsVPeriodic())
    if not any(turns[side // 2] or ball for side in sides):
        return None
    was = BRepTools.UVBounds_s(face)
    now, others = list(was), []
    for side in sides:
        way = side // 2
        if not turns[way] and not ball:
            others.append(side)
            continue
        fast = 0.0              # the widest place along the edge counts
        for part in range(5):
            uv = [0.0, 0.0]
            uv[way] = was[side]
            low, high = was[2 - 2 * way], was[3 - 2 * way]
            uv[1 - way] = low + (high - low) * part / 4
            du, dv = gp_Vec(), gp_Vec()
            skin.D1(uv[0], uv[1], gp_Pnt(), du, dv)
            fast = max(fast, (du, dv)[way].Magnitude())
        if fast < 1e-12:
            raise KernelError("the surface cannot be extended there")
        step = distance / fast
        now[side] += step if side % 2 else -step
    for way in (0, 1):
        low, high = 2 * way, 2 * way + 1
        if ball and way:
            now[low] = max(now[low], -math.pi / 2)
            now[high] = min(now[high], math.pi / 2)
        elif turns[way]:
            full = skin.VPeriod() if way else skin.UPeriod()
            over = now[high] - now[low] - full
            if over > 0:                    # once round and no further
                a, b = was[low] - now[low], now[high] - was[high]
                now[low] += over * a / (a + b)
                now[high] -= over * b / (a + b)
    made = BRepBuilderAPI_MakeFace(BRep_Tool.Surface_s(face), *now, 1e-7)
    if not made.IsDone():
        raise KernelError("the surface cannot be extended there")
    out = made.Face()
    if out.Orientation() != face.Orientation():
        out = TopoDS.Face_s(out.Oriented(face.Orientation()))
    return _grown(out, others, distance, False) if others else out


def extend_to(shape: TopoDS_Shape, edges: Sequence[TopoDS_Shape],
              tool: TopoDS_Shape, whole: bool = True) -> TopoDS_Shape:
    """A surface run on past its edges until it meets a plane or another
    surface, and cut off there."""
    a, b = kernel.bounding_box(shape), kernel.bounding_box(tool)
    lo = [min(a[i], b[i]) for i in range(3)]
    hi = [max(a[i + 3], b[i + 3]) for i in range(3)]
    grown = extend(shape, edges, max(math.dist(lo, hi), 1.0), whole)
    middle = inside_point(faces_of_edge(shape, edges[0])[0])
    pieces = kernel.explore(split(grown, [tool]), TopAbs_FACE)
    if len(pieces) <= len(kernel.faces(grown)):
        raise KernelError("the surface does not reach that far")
    home = side_of(tool, middle)
    keep = [p for p in pieces if side_of(tool, inside_point(p)) == home]
    if not keep:
        raise KernelError("the surface is all on the far side of that")
    made = quilt(keep)
    if whole and _runs_past(shape, grown, made):
        raise KernelError("the surface does not meet it past that edge: it "
                          "lies the other way")
    return made


def _runs_past(shape, grown, made) -> bool:
    """Whether some of the far end of what was grown is still there after
    the cut: an edge whose run never met what it was to go up to."""
    from OCP.BRepExtrema import BRepExtrema_DistShapeShape
    for edge in free_edges(grown):
        apart = BRepExtrema_DistShapeShape(edge, shape)
        if not apart.IsDone() or apart.Value() < 1e-6:
            continue                    # a side of it, from the old edge on
        spots, _straight = _along(TopoDS.Edge_s(edge))
        middle = (spots[0][0] + spots[-1][0]) / 2 if len(spots) == 2 \
            else spots[len(spots) // 2][0]
        if nearest(made, middle)[0] < 1e-6:
            return True
    return False


# ----------------------------------------------------------------- sculpt


def cells(shapes: Sequence[TopoDS_Shape]) -> List[Any]:
    """Every closed space faces shut in between them."""
    from OCP.BOPAlgo import BOPAlgo_MakerVolume
    maker = BOPAlgo_MakerVolume()
    maker.SetArguments(_list([f for s in shapes
                              for f in kernel.explore(s, TopAbs_FACE)]))
    maker.SetIntersect(True)
    maker.SetRunParallel(True)
    maker.Perform()
    if maker.HasErrors():
        return []
    return [s for s in kernel.explore(maker.Shape(), TopAbs_SOLID)
            if kernel.volume(s) > 1e-9]


def _in_solid(solid, cell) -> bool:
    """Whether a cell cut out by a solid's own faces is of that solid."""
    try:
        common = kernel.boolean(solid, cell, "intersect")
    except KernelError:
        return False
    return kernel.volume(common) > 0.5 * kernel.volume(cell)


def sculpt(surfaces: Sequence[TopoDS_Shape], solid=None,
           operation: str = "new", flip: bool = False) -> TopoDS_Shape:
    """The space surfaces shut in, between themselves or
    with a solid, made solid ("new"), added to it ("join") or taken from
    it ("cut", the side the surfaces face, or the other when flipped)."""
    if not surfaces:
        raise KernelError("pick the surfaces")
    if operation == "new" or solid is None:
        got = cells(surfaces)
        if not got:
            raise KernelError("the surfaces shut nothing in")
        whole = got[0]
        for one in got[1:]:
            whole = kernel.boolean(whole, one, "join")
        return whole
    everything = cells(list(surfaces) + [solid])
    if operation == "join":
        extra = [c for c in everything if not _in_solid(solid, c)]
        if not extra:
            raise KernelError("the surfaces shut nothing in with the solid")
        whole = solid
        for one in extra:
            whole = kernel.boolean(whole, one, "join")
        return whole
    inside = [c for c in everything if _in_solid(solid, c)]
    tool = kernel.compound(list(surfaces))
    away = -1 if flip else 1
    keep = [c for c in inside if side_of(tool, _heart(c)) != away]
    if len(inside) < 2:
        raise KernelError("the surfaces do not cut through the solid")
    if not keep:
        raise KernelError("nothing would be left of the solid")
    if len(keep) == len(inside):
        raise KernelError("there is nothing of the solid on that side")
    whole = keep[0]
    for one in keep[1:]:
        whole = kernel.boolean(whole, one, "join")
    return whole


def _heart(solid) -> np.ndarray:
    """A point inside a solid: its centre, or in from its widest face."""
    from OCP.BRepClass3d import BRepClass3d_SolidClassifier
    from OCP.TopAbs import TopAbs_IN
    ask = BRepClass3d_SolidClassifier(solid)
    spots = [np.array(kernel.shape_centre(solid))]
    size = kernel.volume(solid) ** (1 / 3)
    for face in sorted(kernel.faces(solid),
                       key=lambda f: -kernel.face_area(f))[:6]:
        p = inside_point(face)
        for k in (0.2, 0.05, 0.01):
            spots.append(p - _normal_at(TopoDS.Face_s(face), p) * size * k)
    for p in spots:
        ask.Perform(gp_Pnt(*[float(c) for c in p]), 1e-7)
        if ask.State() == TopAbs_IN:
            return p
    return spots[0]


# ----------------------------------------------------------- replace face


def replace_faces(solid: TopoDS_Shape, faces: Sequence[Any],
                  tool: TopoDS_Shape) -> TopoDS_Shape:
    """Replace face: faces of a solid given up for a surface,
    the faces round them run on, or cut back, to meet it."""
    reach = 0.0
    alignment = 0.0
    for face in faces:
        face = TopoDS.Face_s(face)
        p = inside_point(face)
        n = _normal_at(face, p)
        # Keep the inward side of the replacement, even when it passes
        # the old centre. Use the best aligned face for a multi-face pick.
        _, foot, patch = nearest(tool, p)
        dot = float(n @ _normal_at(patch, foot))
        if abs(dot) > abs(alignment):
            alignment = dot
        for spot in [np.array(kernel.vertex_point(v))
                     for v in kernel.vertices(tool)] + [
                np.array(_corner(tool, k)) for k in range(8)]:
            reach = max(reach, float((spot - p) @ n))
    grown = solid
    if reach > 1e-6:
        grown = kernel.offset_faces(solid, list(faces), reach + 1.0)
    pieces = kernel.explore(split(grown, [tool]), TopAbs_SOLID)
    if len(pieces) < 2:
        raise KernelError("the surface does not reach across the solid: "
                          "extend it first")
    if abs(alignment) < 1e-9:
        raise KernelError("the surface does not face the selected faces")
    home = -1 if alignment > 0 else 1
    keep = [p for p in pieces if side_of(tool, _heart(p)) == home]
    if not keep or len(keep) == len(pieces):
        raise KernelError("the surface does not cut across those faces")
    return max(keep, key=kernel.volume) if len(keep) == 1 \
        else kernel.fuse_all(keep)


def _corner(shape, k: int):
    box = kernel.bounding_box(shape)
    return [box[i + 3 * ((k >> i) & 1)] for i in range(3)]


# ---------------------------------------------------- open a solid, repair


def without_faces(shape: TopoDS_Shape, faces: Sequence[Any]
                  ) -> TopoDS_Shape:
    """Delete Face, not healed: what is left of a body, a surface."""
    keep = [f for f in kernel.faces(shape)
            if not any(f.IsSame(g) for g in faces)]
    if len(keep) == len(kernel.faces(shape)):
        raise KernelError("those faces are not of this body")
    if not keep:
        raise KernelError("nothing would be left of the body")
    return quilt(keep)


def faults(shape: TopoDS_Shape) -> List[str]:
    """What is wrong with a body, in words; nothing when it is sound."""
    from OCP.BRepCheck import BRepCheck_Analyzer
    out = []
    check = BRepCheck_Analyzer(shape)
    if not check.IsValid():
        for kind, what in ((kernel.faces, "face"), (kernel.edges, "edge")):
            bad = sum(1 for s in kind(shape) if not check.IsValid(s))
            if bad:
                out.append("%d faulty %s%s" % (bad, what,
                                               "" if bad == 1 else "s"))
        if not out:
            out.append("the shell does not hold together")
    for solid in kernel.explore(shape, TopAbs_SOLID):
        loose = len(free_edges(solid))
        if loose:
            out.append("a solid with %d open edges" % loose)
    return out


def repair(shape: TopoDS_Shape, tolerance: float = 0.01) -> TopoDS_Shape:
    """Repair: bad faces and edges mended, small gaps
    sewn, and a solid again when it closes."""
    from OCP.ShapeFix import ShapeFix_Shape
    was_solid = not is_surface(shape)
    fix = ShapeFix_Shape(shape)
    fix.SetPrecision(1e-6)
    fix.SetMaxTolerance(float(tolerance))
    fix.Perform()
    out = fix.Shape()
    if faults(out) or (was_solid and is_surface(out)):
        out = stitch([out], tolerance, was_solid)
        fix = ShapeFix_Shape(out)
        fix.SetMaxTolerance(float(tolerance))
        fix.Perform()
        out = fix.Shape()
    if was_solid and is_surface(out):
        raise KernelError("the faces do not close within %.4g mm"
                          % tolerance)
    return out


# --------------------------------------------------- the surface of a tool


def swept_line(wire: TopoDS_Shape, move: Sequence[float],
               start: Sequence[float] = (0, 0, 0)) -> TopoDS_Shape:
    """An open or closed line pushed along: Extrude, output a surface."""
    if any(abs(c) > 1e-12 for c in start):
        wire = kernel.translate(wire, [float(c) for c in start])
    if math.sqrt(sum(float(c) ** 2 for c in move)) < 1e-9:
        raise KernelError("the distance must be more than nothing")
    return quilt([BRepPrimAPI_MakePrism(
        wire, gp_Vec(*[float(c) for c in move])).Shape()])


def turned_line(wire: TopoDS_Shape, origin, axis, angle: float
                ) -> TopoDS_Shape:
    """A line turned about an axis: Revolve, output a surface."""
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeRevol
    from OCP.gp import gp_Ax1, gp_Dir
    about = gp_Ax1(gp_Pnt(*[float(c) for c in origin]),
                   gp_Dir(*[float(c) for c in axis]))
    if abs(abs(angle) - 360.0) < 1e-9:
        made = BRepPrimAPI_MakeRevol(wire, about)
    else:
        made = BRepPrimAPI_MakeRevol(wire, about, math.radians(angle))
    return quilt([made.Shape()])


def sides_of(tool: TopoDS_Shape, tags=None, fid: int = 0) -> TopoDS_Shape:
    """A solid a profile was swept into, without its two ends: what the
    sweep makes when a surface is asked for.  Once all the way round has
    no ends, and is kept whole."""
    ends = []
    if tags is not None:
        for role in ("start", "end"):
            ends += tags.faces_for("%d:%s" % (fid, role))
    left = [f for f in kernel.faces(tool)
            if not any(f.IsSame(e) for e in ends)]
    return quilt(left or [tool])


def open_line(ctx, feature):
    """(wire, plane) of the sketch's open line, or None when it has a
    closed profile, or nothing drawn."""
    sketch = ctx.sketches.get(feature.sketch_id)
    if sketch is None:
        return None
    try:
        if kernel.sketch_regions(sketch):
            return None
        wire = kernel.open_chain_wire(sketch)
    except KernelError:
        return None
    return None if wire is None else (wire, sketch.plane)
