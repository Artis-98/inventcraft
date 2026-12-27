"""Faces of a solid moved, turned or taken away, the faces round them run
on or cut back to meet them, as Inventor's Move Face and Delete Face do it.

Three ways, tried by what the picked faces are:

- faces that make a hole, a pocket or a boss of their own are taken away
  and put back where they go, reaching as far as the faces they start from;
- flat faces go one after another, each by the space between where it is and
  where it goes, shut in by the faces round it;
- a fillet beside them is taken off first and made again afterwards.

What fits none of them is refused with a reason, never half done.
"""
from __future__ import annotations

import math
from typing import Any, Callable, List, Optional, Sequence, Tuple

import numpy as np
from OCP.BRep import BRep_Tool
from OCP.BRepAdaptor import BRepAdaptor_Curve, BRepAdaptor_Surface
from OCP.BRepBuilderAPI import (
    BRepBuilderAPI_MakeFace, BRepBuilderAPI_MakeVertex)
from OCP.BRepExtrema import BRepExtrema_DistShapeShape
from OCP.BRepPrimAPI import BRepPrimAPI_MakePrism
from OCP.GeomAbs import GeomAbs_SurfaceType as Kind
from OCP.gp import gp_Dir, gp_Pln, gp_Pnt, gp_Vec
from OCP.ShapeAnalysis import ShapeAnalysis_Surface
from OCP.TopExp import TopExp
from OCP.TopoDS import TopoDS, TopoDS_Shape
from OCP.TopTools import TopTools_IndexedMapOfShape

from . import kernel, surfaces
from .kernel import KernelError

Place = Callable[[TopoDS_Shape], TopoDS_Shape]
_NEAR = 1e-5
_ROUND = (Kind.GeomAbs_Cylinder, Kind.GeomAbs_Torus, Kind.GeomAbs_Sphere)
_GONE = "nothing would be left of the solid"


class _Gone(KernelError):
    """What was cut back has nothing left of it."""


# -- looking at faces --------------------------------------------------------

def _kind(face):
    return BRepAdaptor_Surface(TopoDS.Face_s(face)).GetType()


def _off(face, point) -> float:
    """How far a point is from the surface a face lies on, past its edges."""
    lies = ShapeAnalysis_Surface(BRep_Tool.Surface_s(TopoDS.Face_s(face)))
    at = gp_Pnt(*(float(v) for v in point))
    lies.ValueOfUV(at, 1e-7)
    return float(lies.Gap())


def _points(edge) -> List[np.ndarray]:
    """Five points along an edge, the middle one third."""
    curve = BRepAdaptor_Curve(TopoDS.Edge_s(edge))
    out = []
    for u in np.linspace(curve.FirstParameter(), curve.LastParameter(), 5):
        p = curve.Value(float(u))
        out.append(np.array([p.X(), p.Y(), p.Z()]))
    return out


def _on(face, point) -> bool:
    return surfaces.nearest(face, point)[0] < _NEAR


def _touches(shape, point) -> bool:
    """Whether a point is on any face of a shape, asked all at once."""
    spot = BRepBuilderAPI_MakeVertex(
        gp_Pnt(*(float(v) for v in point))).Vertex()
    return any(BRepExtrema_DistShapeShape(spot, shell).Value() < _NEAR
               for shell in kernel.explore(shape, kernel.TopAbs_SHELL))


def _inside(face) -> np.ndarray:
    return np.asarray(surfaces.inside_point(TopoDS.Face_s(face)), float)


def _normal(face) -> Optional[np.ndarray]:
    n = kernel.face_normal(face)
    return None if n is None else np.asarray(n, float)


def _spots(face) -> List[np.ndarray]:
    out = [_inside(face)]
    for edge in kernel.edges(face):
        out += _points(edge)
    return out


def _stays(face, place: Place) -> bool:
    """Whether the surface of a face goes to itself: a top slid sideways."""
    moved = place(face)
    return all(_off(face, p) < _NEAR for p in _spots(moved))


def _beside(shape, face, held=None) -> List[Any]:
    """The faces that share an edge with one."""
    held = held or surfaces._edge_faces(shape)
    out: List[Any] = []
    for edge in kernel.edges(face):
        if not held.Contains(edge):
            continue
        for other in map(TopoDS.Face_s, held.FindFromKey(edge)):
            if not other.IsSame(face) and not any(
                    other.IsSame(o) for o in out):
                out.append(other)
    return out


def _has(faces, face) -> bool:
    return any(face.IsSame(f) for f in faces)


def _again(shape, face) -> Optional[Any]:
    """A face as it is in a shape that has changed since: on the same
    surface, looking the same way, nearest to where it was."""
    p = _inside(face)
    n = surfaces._normal_at(TopoDS.Face_s(face), p)
    best = None
    for other in kernel.faces(shape):
        if _kind(other) != _kind(face) or _off(face, _inside(other)) > _NEAR:
            continue
        gap, foot, _ = surfaces.nearest(other, p)
        if surfaces._normal_at(TopoDS.Face_s(other), foot) @ n < 0 \
                and gap < _NEAR:
            continue
        if best is None or gap < best[0]:
            best = (gap, other)
    return best[1] if best else None


# -- one flat face -----------------------------------------------------------

def _plane(point, normal, reach: float):
    return BRepBuilderAPI_MakeFace(
        gp_Pln(gp_Pnt(*(float(v) for v in point)),
               gp_Dir(*(float(v) for v in normal))),
        -reach, reach, -reach, reach).Face()


def _wide(face, reach: float):
    """A face run on past its edges, a round one along its axis only."""
    if _kind(face) == Kind.GeomAbs_Plane:
        return _plane(_inside(face), _normal(face), reach)
    if _kind(face) == Kind.GeomAbs_Sphere:
        return TopoDS.Face_s(face)
    return surfaces._grown(TopoDS.Face_s(face), (2, 3), reach)


def _between(shape, face, point, normal, reach):
    """The spaces between a flat face and the plane it goes to, shut in by
    the faces round it: those outside the solid, and those inside it, each
    with whether it reaches that plane."""
    n = _normal(face)
    round_it = [_wide(f, reach) for f in _beside(shape, face)]
    goal = _plane(point, normal, reach)
    spaces = surfaces.cells([_wide(face, reach), goal] + round_it)
    out, into = [], []
    for space in spaces:
        # one that walls leaning together shut in on the far side is not
        # on the way there
        heart = surfaces._heart(space)
        if ((heart - _inside(face)) @ n > 0) \
                == ((heart - point) @ normal > 0):
            continue
        ends = False
        touches = 0
        for side in kernel.faces(space):
            p = _inside(side)
            m = _normal(side)
            if m is None:
                continue
            if abs((p - point) @ normal) < _NEAR and abs(m @ normal) > .9999:
                ends = True
            elif abs(m @ n) > .9999 and _on(face, p):
                touches = -1 if m @ n > 0 else 1
        if touches:
            (out if touches > 0 else into).append((space, ends))
    return out, into


def _reach(shape, *points) -> float:
    box = kernel.bounding_box(shape)
    size = math.dist(box[:3], box[3:])
    middle = np.array([(box[i] + box[i + 3]) / 2 for i in range(3)])
    return 3.0 * (size + max([float(np.linalg.norm(np.asarray(p) - middle))
                              for p in points] or [0.0])) + 1.0


def _apply(shape, add, away):
    try:
        for space in add:
            shape = kernel.boolean(shape, space, "join")
        for space in away:
            shape = kernel.boolean(shape, space, "cut")
    except KernelError as exc:
        raise _Gone(_GONE) from exc
    if not kernel.explore(shape, kernel.TopAbs_SOLID) \
            or kernel.volume(shape) < 1e-9:
        raise _Gone(_GONE)
    return shape


def _upright(face, n) -> bool:
    """Whether a face runs straight along a direction."""
    own = _normal(face)
    if own is not None:
        return abs(own @ n) < 1e-9
    s = BRepAdaptor_Surface(TopoDS.Face_s(face))
    if s.GetType() != Kind.GeomAbs_Cylinder:
        return False
    d = s.Cylinder().Axis().Direction()
    return abs(np.array([d.X(), d.Y(), d.Z()]) @ n) > 1 - 1e-12


def to_plane(shape, face, point, normal) -> TopoDS_Shape:
    """A flat face put on another plane, the faces round it following."""
    point = np.asarray(point, float)
    normal = np.asarray(normal, float) / np.linalg.norm(normal)
    n = _normal(face)
    if n is None:
        raise KernelError("only flat faces can go there one by one")
    if n @ normal < 0:
        normal = -normal
    if n @ normal < 1e-3:
        raise KernelError("a face cannot be turned that far")
    if n @ normal > 1 - 1e-12 and abs((_inside(face) - point) @ n) < 1e-9:
        return shape
    if n @ normal > 1 - 1e-12 and all(_upright(f, n)
                                      for f in _beside(shape, face)):
        # walls straight up from it: the space is the face itself, drawn on
        by = float((point - _inside(face)) @ n)
        if by > 0:
            # an offset leaves no seam where it began, when it is right
            try:
                grown = kernel.offset_faces(shape, [face], by)
                want = kernel.volume(shape) + kernel.face_area(face) * by
                if abs(kernel.volume(grown) - want) < 1e-6 * want:
                    return grown
            except KernelError:
                pass
        space = BRepPrimAPI_MakePrism(face, gp_Vec(*(n * by))).Shape()
        return kernel.unify(_apply(shape, [space] if by > 0 else [],
                                   [space] if by < 0 else []))
    out, into = _between(shape, face, point, normal, _reach(shape, point))
    if not out and not into:
        raise KernelError("the faces round it do not meet it there")
    return kernel.unify(
        _apply(shape, [s for s, _ in out], [s for s, _ in into]))


# -- a hole, a pocket or a boss ----------------------------------------------

def _feature(shape, faces) -> Optional[Tuple[Any, Any, Any]]:
    """The solid without what the faces make, the space they took out of
    it and the material they put on; None when they are not all of it."""
    try:
        plain = kernel.remove_faces(shape, faces)
    except KernelError:
        return None
    if any(not _touches(plain, _inside(f))
           for f in kernel.faces(shape) if not _has(faces, f)):
        return None                     # something else went with them

    def left(a, b):
        try:
            got = kernel.boolean(a, b, "cut")
        except KernelError:
            return None
        return got if kernel.volume(got) > 1e-9 else None

    hollow, boss = left(plain, shape), left(shape, plain)
    if hollow is None and boss is None:
        return None
    return plain, hollow, boss


def _put(shape, faces, place: Place) -> Optional[TopoDS_Shape]:
    found = _feature(shape, faces)
    if found is None:
        return None
    plain, hollow, boss = found
    for tool, how in ((hollow, "cut"), (boss, "join")):
        if tool is None:
            continue
        moved = place(tool)
        for cap in kernel.faces(tool):
            if any(_on(f, _inside(cap)) for f in faces) \
                    or _stays(cap, place):
                continue
            # it still starts from where it did, higher or deeper as it is
            if _normal(cap) is None:
                raise KernelError("faces that start from a round one can "
                                  "only be moved along it")
            now = _again(moved, place(cap))
            if now is None:
                raise KernelError("those faces cannot be moved that far")
            try:
                moved = to_plane(moved, now, _inside(cap), _normal(cap))
            except _Gone:
                moved = None            # moved right out of the solid
                break
        if moved is not None:
            plain = kernel.boolean(plain, moved, how)
    return plain


# -- fillets beside them -----------------------------------------------------

def _smooth(a, b) -> bool:
    """Whether two faces run into each other with no corner."""
    mine = TopTools_IndexedMapOfShape()
    TopExp.MapShapes_s(a, kernel.TopAbs_EDGE, mine)
    for edge in kernel.edges(b):
        if not mine.Contains(edge):
            continue
        p = _points(edge)[2]
        na = surfaces._normal_at(TopoDS.Face_s(a), p)
        nb = surfaces._normal_at(TopoDS.Face_s(b), p)
        if na @ nb > 1 - 1e-6:
            return True
    return False


def _radius(face) -> Optional[float]:
    s = BRepAdaptor_Surface(TopoDS.Face_s(face))
    if s.GetType() == Kind.GeomAbs_Cylinder:
        return s.Cylinder().Radius()
    if s.GetType() == Kind.GeomAbs_Torus:
        return s.Torus().MinorRadius()
    if s.GetType() == Kind.GeomAbs_Sphere:
        return s.Sphere().Radius()
    return None


def _blends(shape, faces) -> List[Any]:
    """The fillets these faces run into, and the ones of the same radius
    those meet at a corner: they were made together, and go back together."""
    out: List[Any] = []
    todo = list(faces)
    while todo:
        one = todo.pop()
        for other in _beside(shape, one):
            if _has(faces, other) or _has(out, other) \
                    or _kind(other) not in _ROUND:
                continue
            if not _has(out, one):
                if not _smooth(one, other):
                    continue
            elif abs(_radius(one) - _radius(other)) > 1e-6 or sum(
                    _smooth(other, f)
                    for f in _beside(shape, other)) < 2:
                continue
            out.append(other)
            todo.append(other)
    return out


def _rounded_again(shape, before, blends, faces, place):
    """The fillets that were taken off made again, between the same faces."""
    shape = kernel.unify(shape)
    by_radius: dict = {}
    for blend in blends:
        beside = [f for f in _beside(before, blend)
                  if not _has(blends, f) and _smooth(blend, f)]
        if len(beside) < 2:
            continue                    # a corner: it comes with the edges
        if len(beside) > 2:
            raise KernelError("the fillet beside them cannot be made again: "
                              "pick it too, or take it off first")
        ends = [place(f) if _has(faces, f) else f for f in beside]
        middle = _inside(blend)
        best = None
        for edge in kernel.edges(shape):
            spots = _points(edge)
            if any(_off(f, p) > _NEAR for f in ends for p in spots):
                continue
            gap = float(np.linalg.norm(spots[2] - middle))
            if best is None or gap < best[0]:
                best = (gap, edge)
        if best is None:
            raise KernelError("the fillet beside them has no edge to go "
                              "back on")
        by_radius.setdefault(round(_radius(blend), 6), []).append(best[1])
    for radius, edges in by_radius.items():
        now = []
        for edge in edges:
            p = _points(edge)[2]
            now.append(min(kernel.edges(shape), key=lambda e: float(
                np.linalg.norm(_points(e)[2] - p))))
        shape = kernel.fillet(shape, now, radius)
    return shape


# -- what the feature calls --------------------------------------------------

def _slide(faces, move) -> np.ndarray:
    """A move without the part of it that leaves every face in place: a
    hole's wall along its axis, a pocket's walls up and down."""
    move = np.asarray(move, float)
    along: List[np.ndarray] = []
    flats = [n for n in map(_normal, faces) if n is not None]
    for face in faces:
        s = BRepAdaptor_Surface(TopoDS.Face_s(face))
        if s.GetType() == Kind.GeomAbs_Cylinder:
            d = s.Cylinder().Axis().Direction()
            along.append(np.array([d.X(), d.Y(), d.Z()]))
    for other in flats[1:]:
        cross = np.cross(flats[0], other)
        if np.linalg.norm(cross) > 1e-6:
            along.append(cross / np.linalg.norm(cross))
    if len(flats) == len(faces) and all(
            np.linalg.norm(np.cross(flats[0], n)) < 1e-9 for n in flats):
        return flats[0] * float(move @ flats[0])
    for d in along:
        if all(_stays(f, lambda s: kernel.translate(s, tuple(d)))
               for f in faces):
            return move - d * float(move @ d)
    return move


def _placed(shape, faces, place: Place) -> TopoDS_Shape:
    faces = list(faces)
    if all(_stays(f, place) for f in faces):
        return shape
    blends = _blends(shape, faces)
    before = shape
    old = faces
    if blends:
        try:
            shape = kernel.remove_faces(shape, blends)
        except KernelError as exc:
            raise KernelError("the fillet beside them cannot be taken off: "
                              "pick it too") from exc
        faces = [_again(shape, f) for f in faces]
        if any(f is None for f in faces):
            raise KernelError("the fillet beside them cannot be taken off: "
                              "pick it too")
    # a floor that stays on its plane goes along with the walls round it
    whole = list(faces)
    held = surfaces._edge_faces(shape)
    for face in kernel.faces(shape):
        if not _has(faces, face) and all(
                _has(faces, f) for f in _beside(shape, face, held)) \
                and _stays(face, place):
            whole.append(face)
    done = _put(shape, whole, place)
    if done is None:
        if any(_normal(f) is None for f in faces):
            raise KernelError("those faces make nothing that can be moved")
        middle = np.mean([_inside(f) for f in faces], axis=0)

        def first(face):
            step = _inside(place(face)) - _inside(face)
            return -float((step @ _normal(face))
                          * (_inside(face) - middle) @ _normal(face))
        done = shape
        for face in sorted(faces, key=first):
            goal = place(face)
            now = _again(done, face)
            if now is None:
                raise KernelError("those faces cannot be moved that far")
            done = to_plane(done, now, _inside(goal), _normal(goal))
    if blends:
        done = _rounded_again(done, before, blends, old, place)
    return done


def _finished(shape) -> TopoDS_Shape:
    solids = kernel.explore(shape, kernel.TopAbs_SOLID)
    if not solids:
        raise _Gone(_GONE)
    whole = solids[0] if len(solids) == 1 else kernel.compound(solids)
    return kernel.check(kernel.unify(whole), "Direct Edit")


def move(shape, faces, by: Sequence[float]) -> TopoDS_Shape:
    step = _slide(faces, by)
    if np.linalg.norm(step) < 1e-9:
        return shape
    return _finished(_placed(
        shape, faces, lambda s: kernel.translate(s, tuple(step))))


def turn(shape, faces, centre, axis, angle: float) -> TopoDS_Shape:
    return _finished(_placed(
        shape, faces, lambda s: kernel.rotate(s, centre, axis, angle)))


def rounded(shape, faces) -> bool:
    """Whether a flat one of these faces runs into a fillet."""
    return bool(_blends(shape, [f for f in faces if _normal(f) is not None]))


def replace(shape, faces, tool) -> TopoDS_Shape:
    """Flat faces put on the flat face ``tool``."""
    n = _normal(tool)
    if n is None or any(_normal(f) is None for f in faces):
        raise KernelError("only flat faces can go there one by one")
    done = shape
    for face in faces:
        now = _again(done, face)
        if now is not None:
            done = to_plane(done, now, _inside(tool), n)
    return _finished(done)


def delete(shape, faces) -> TopoDS_Shape:
    """Faces taken away, the ones round them run on until they meet: a wall
    of a pocket gone, the pocket runs out through the side."""
    found = _feature(shape, faces)
    if found is not None:
        return found[0]
    refuse = KernelError("those faces cannot be taken away: the faces round "
                         "them do not close the gap")
    if len(faces) != 1 or _normal(faces[0]) is None:
        raise refuse
    face = faces[0]
    n = _normal(face)
    far = _reach(shape)
    out, _ = _between(shape, face, _inside(face) + n * far, n, 3 * far)
    if out and not any(ends for _, ends in out):
        return _finished(_apply(shape, [s for s, _ in out], []))
    _, into = _between(shape, face, _inside(face) - n * far, n, 3 * far)
    if not into:
        raise refuse
    try:
        done = _finished(_apply(shape, [], [s for s, _ in into]))
    except KernelError:
        raise refuse from None
    if any(_again(done, f) is None for f in _beside(shape, face)):
        raise refuse                    # it took its neighbours along
    return done
