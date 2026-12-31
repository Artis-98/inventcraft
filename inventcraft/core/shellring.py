"""The shell of a transition: a square that runs out into a circle.

A body lofted between two flat ends has a ring of sides, and where a square
becomes a circle the corners between them fade out on the way.  Two offset
sides are tangent there, and OpenCASCADE's offset does not find where they
cross, at any wall.

So the inside is worked out here.  Between two sides the inner corner is the
line of points a wall away from both, solved height by height; each inner
side is a surface through points a wall away from its outer one, and two
neighbours are given the same points along the corner they share.  Nothing
is cut, so there is nothing for a sliver or a notch to come from: the inner
sides, the rims and the outside are sewn into a solid.

None is the answer to a body of any other build, and to any doubt.
"""
from __future__ import annotations

from itertools import combinations
from typing import Any, List, Optional, Sequence, Tuple

import numpy as np

from OCP.BRep import BRep_Tool
from OCP.BRepAdaptor import BRepAdaptor_Curve, BRepAdaptor_Curve2d
from OCP.BRepBuilderAPI import (
    BRepBuilderAPI_MakeFace, BRepBuilderAPI_MakeSolid, BRepBuilderAPI_MakeWire,
    BRepBuilderAPI_Sewing)
from OCP.BRepLib import BRepLib
from OCP.BRepTools import BRepTools
from OCP.Geom import Geom_BSplineSurface
from OCP.TColgp import TColgp_Array2OfPnt
from OCP.TColStd import TColStd_Array1OfInteger, TColStd_Array1OfReal
from OCP.TopAbs import (TopAbs_EDGE, TopAbs_FACE, TopAbs_REVERSED,
                        TopAbs_SHELL)
from OCP.TopExp import TopExp
from OCP.TopoDS import TopoDS
from OCP.TopTools import (TopTools_IndexedDataMapOfShapeListOfShape,
                          TopTools_ListOfShape)
from OCP.gp import gp_Dir, gp_Pln, gp_Pnt, gp_Vec

ROWS, COLUMNS = 33, 17              # points up a side, and across it
MOST_SIDES = 24
SEW = 1e-4


class _Doubt(Exception):
    """Not a body this can do."""


class _Side:
    """One side: its surface, and which way round the ring runs on it."""

    def __init__(self, face, left, right, foot, wall: float):
        self.face = TopoDS.Face_s(face)
        self.surface = BRep_Tool.Surface_s(self.face)
        self.wall = wall if self.face.Orientation() == TopAbs_REVERSED \
            else -wall
        u0, u1, v0, v1 = BRepTools.UVBounds_s(self.face)
        spans = ((u0, u1), (v0, v1))
        left, right, foot = (self._trace(e) for e in (left, right, foot))
        for i in (0, 1):
            flat = 1e-6 * (spans[i][1] - spans[i][0])
            if np.ptp(left[:, i]) < flat and np.ptp(right[:, i]) < flat:
                break
        else:
            raise _Doubt("the corners are not lines of the surface")
        self.across_u = i == 0
        self.a0, self.a1 = left[0, i], right[0, i]
        low, high = spans[1 - i]
        self.c0 = foot[1, 1 - i]
        self.c1 = high if abs(self.c0 - low) < abs(self.c0 - high) else low

    def _trace(self, edge) -> np.ndarray:
        curve = BRepAdaptor_Curve2d(TopoDS.Edge_s(edge), self.face)
        a, b = curve.FirstParameter(), curve.LastParameter()
        return np.array([(q.X(), q.Y()) for q in (
            curve.Value(t) for t in (a, (a + b) / 2, b))])

    def inner(self, a: float, c: float) -> np.ndarray:
        """The point a wall inside the side, ``a`` round the ring and ``c``
        from end to end."""
        p, du, dv = gp_Pnt(), gp_Vec(), gp_Vec()
        u, v = (a, c) if self.across_u else (c, a)
        self.surface.D1(float(u), float(v), p, du, dv)
        n = du.Crossed(dv)
        size = n.Magnitude()
        if size < 1e-12:
            raise _Doubt("a point without a direction")
        by = self.wall / size
        return np.array((p.X() + n.X() * by, p.Y() + n.Y() * by,
                         p.Z() + n.Z() * by))


def shell(shape, open_faces: Sequence[Any], wall: float) -> Optional[Any]:
    """The body hollowed to this wall, open at the ends given; None when it
    is not two flat ends with a ring of sides between them."""
    try:
        return _shell(shape, list(open_faces), wall)
    except Exception:                                   # noqa: BLE001
        return None


def _shell(shape, open_faces, wall):
    from .kernel import _face_plane, explore

    faces = explore(shape, TopAbs_FACE)
    if not 5 <= len(faces) <= MOST_SIDES + 2:
        return None
    flat = [f for f in faces if _face_plane(f) is not None]
    for ends in combinations(flat, 2):
        if not all(any(f.IsSame(e) for e in ends) for f in open_faces):
            continue
        ring = _ring([f for f in faces if not any(
            f.IsSame(e) for e in ends)], *ends)
        if ring:
            break
    else:
        return None
    # each end's plane, looking in; a closed one leaves its wall
    planes = []
    for end in ends:
        point, out = (np.array(x, dtype=float) for x in _face_plane(end))
        is_open = any(end.IsSame(f) for f in open_faces)
        planes.append((point if is_open else point - out * wall, -out,
                       is_open, end))

    def height(p) -> float:
        low, high = ((p - at) @ way for at, way, _o, _e in planes)
        return low / (low + high)

    sides = [_Side(*one, wall) for one in ring]
    # closer together at the ends, where a corner fades
    rows = (1 - np.cos(np.linspace(0, np.pi, ROWS))) / 2
    corners = [_corner(sides[i - 1], sides[i], rows, height)
               for i in range(len(sides))]
    inner = [_inner_side(side, corners[i], corners[(i + 1) % len(sides)],
                         rows, height) for i, side in enumerate(sides)]
    return _solid(sides, inner, planes)


def _ring(sides, low, high) -> Optional[List[Tuple[Any, Any, Any, Any]]]:
    """The sides in order as (face, left edge, right edge, foot), each of
    four edges: one on either end, two shared with its neighbours."""
    from .kernel import explore

    feet, heads = explore(low, TopAbs_EDGE), explore(high, TopAbs_EDGE)
    if len(sides) < 3 or len(feet) != len(sides) or len(heads) != len(sides):
        return None
    todo = []
    for face in sides:
        edges = explore(face, TopAbs_EDGE)
        foot = [e for e in edges if any(e.IsSame(x) for x in feet)]
        head = [e for e in edges if any(e.IsSame(x) for x in heads)]
        rest = [e for e in edges if not any(e.IsSame(x)
                                            for x in foot + head)]
        if (len(foot), len(head), len(rest)) != (1, 1, 2):
            return None
        todo.append((face, rest, foot[0]))
    out, first = [], todo[0][1][0]
    left = first
    while todo:
        at = next((i for i, one in enumerate(todo)
                   if any(e.IsSame(left) for e in one[1])), None)
        if at is None:
            return None
        face, pair, foot = todo.pop(at)
        right = pair[1] if pair[0].IsSame(left) else pair[0]
        out.append((face, left, right, foot))
        left = right
    return out if left.IsSame(first) else None


def _corner(a: _Side, b: _Side, rows, height):
    """Where two sides' insides cross, at every height: what a and b are at,
    and the point."""
    span = np.array((a.a1 - a.a0, a.c1 - a.c0, b.a1 - b.a0, b.c1 - b.c0))
    size = np.linalg.norm(a.inner(a.a1, a.c1) - a.inner(a.a1, a.c0))
    up = np.array((0.0, 1.0, 0.0, 1.0))
    # in shares of the span, so that all four weigh the same
    base = np.array((a.a1, a.c0, b.a0, b.c0))
    x, last, out = np.zeros(4), 0.0, []

    def miss(y, row):
        at = base + y * span
        p, q = a.inner(at[0], at[1]), b.inner(at[2], at[3])
        return np.append(p - q, (height((p + q) / 2) - row) * size)

    step = np.eye(4) * 1e-6
    for row in rows:
        x = x + up * (row - last)
        last = row
        for _again in range(25):
            f = miss(x, row)
            if np.abs(f).max() < 1e-9:
                break
            slope = np.column_stack([(miss(x + h, row) - miss(x - h, row))
                                     / 2e-6 for h in step])
            # where the two are tangent any point along both will do: the
            # smallest move is taken
            x = x - np.linalg.lstsq(slope, f, rcond=1e-5)[0]
        if np.abs(miss(x, row)).max() > SEW / 2:
            raise _Doubt("two sides do not cross")
        at = base + x * span
        out.append((at, (a.inner(at[0], at[1]) + b.inner(at[2], at[3])) / 2))
    return out


def _inner_side(side: _Side, left, right, rows, height):
    """A side's inside, as a surface from corner to corner."""
    across = np.linspace(0, 1, COLUMNS)
    grid = np.zeros((len(rows), COLUMNS, 3))
    h = 1e-5 * (side.c1 - side.c0)
    for j, row in enumerate(rows):
        (from_at, grid[j, 0]), (to_at, grid[j, -1]) = left[j], right[j]
        a0, c0, a1, c1 = from_at[2], from_at[3], to_at[0], to_at[1]
        for m in range(1, COLUMNS - 1):
            a, c = a0 + (a1 - a0) * across[m], c0 + (c1 - c0) * across[m]
            for _again in range(15):
                p = side.inner(a, c)
                off = height(p) - row
                if abs(off) < 1e-11:
                    break
                c -= off * 2 * h / (height(side.inner(a, c + h))
                                    - height(side.inner(a, c - h)))
            else:
                raise _Doubt("a height is not reached")
            grid[j, m] = p
    return _through(grid, rows, across)


def _basis(at: np.ndarray, knots: np.ndarray) -> np.ndarray:
    """The cubic B-splines of these knots, at these places: a row a place."""
    count = len(knots) - 4
    spans = np.clip(np.searchsorted(knots, at, side="right") - 1, 3,
                    count - 1)
    out = np.zeros((len(at), count))
    for i, (x, k) in enumerate(zip(at, spans)):
        n = np.array([1.0])
        for d in range(1, 4):
            right = knots[k + 1:k + d + 1]
            left = knots[k + 1 - d:k + 1]
            part = n / (right - left)
            n = np.append(part * (right - x), 0.0)
            n[1:] += part * (x - left)
        out[i, k - 3:k + 1] = n
    return out


def _through(grid: np.ndarray, rows: np.ndarray, across: np.ndarray):
    """The cubic surface through a grid of points.  Its first and last
    columns make its edges and nothing else does, so two surfaces with the
    same column there have the same edge."""
    poles = grid
    held = []
    for axis, at in ((0, rows), (1, across)):
        knots = np.concatenate(([at[0]] * 4, at[2:-2], [at[-1]] * 4))
        poles = np.moveaxis(np.linalg.solve(
            _basis(at, knots), np.moveaxis(poles, axis, 0).reshape(
                len(at), -1)).reshape(np.moveaxis(poles, axis, 0).shape),
            0, axis)
        values, times = np.unique(knots, return_counts=True)
        k = TColStd_Array1OfReal(1, len(values))
        m = TColStd_Array1OfInteger(1, len(values))
        for i, (value, many) in enumerate(zip(values, times), 1):
            k.SetValue(i, float(value))
            m.SetValue(i, int(many))
        held.append((k, m))
    net = TColgp_Array2OfPnt(1, poles.shape[0], 1, poles.shape[1])
    for i in range(poles.shape[0]):
        for j in range(poles.shape[1]):
            net.SetValue(i + 1, j + 1, gp_Pnt(*map(float, poles[i, j])))
    (ku, mu), (kv, mv) = held
    return Geom_BSplineSurface(net, ku, kv, mu, mv, 3, 3)


def _loose(shape) -> List[Any]:
    """The edges with a face on one side only."""
    held = TopTools_IndexedDataMapOfShapeListOfShape()
    TopExp.MapShapesAndAncestors_s(shape, TopAbs_EDGE, TopAbs_FACE, held)
    return [TopoDS.Edge_s(held.FindKey(i))
            for i in range(1, held.Extent() + 1)
            if held.FindFromIndex(i).Extent() == 1]


def _middle(edge) -> np.ndarray:
    curve = BRepAdaptor_Curve(edge)
    p = curve.Value((curve.FirstParameter() + curve.LastParameter()) / 2)
    return np.array((p.X(), p.Y(), p.Z()))


def _sewn(faces):
    sewing = BRepBuilderAPI_Sewing(SEW)
    for face in faces:
        sewing.Add(face)
    sewing.Perform()
    return sewing.SewedShape()


def _solid(sides, inner, planes):
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut

    from .kernel import explore, volume

    tube = _sewn([BRepBuilderAPI_MakeFace(s, 1e-6).Face() for s in inner])
    faces = [s.face for s in sides] + explore(tube, TopAbs_FACE)
    loose = _loose(tube)
    for at, way, is_open, end in planes:
        rim = TopTools_ListOfShape()
        for edge in loose:
            if abs((_middle(edge) - at) @ way) < SEW:
                rim.Append(edge)
        wire = BRepBuilderAPI_MakeWire()
        wire.Add(rim)
        lid = BRepBuilderAPI_MakeFace(gp_Pln(gp_Pnt(*map(float, at)), gp_Dir(
            *map(float, way))), wire.Wire(), True).Face()
        if is_open:
            faces += explore(BRepAlgoAPI_Cut(end, lid).Shape(), TopAbs_FACE)
        else:
            faces += [lid, end]
    whole = _sewn(faces)
    skins = []
    for skin in explore(whole, TopAbs_SHELL):
        body = BRepBuilderAPI_MakeSolid(TopoDS.Shell_s(skin)).Solid()
        BRepLib.OrientClosedSolid_s(body)
        skins.append(body)
    if _loose(whole) or len(skins) != (
            1 if any(is_open for _a, _w, is_open, _e in planes) else 2):
        return None
    if len(skins) == 1:
        return skins[0]
    # closed all round: the inside is a hollow in the outside
    hollow, body = sorted(skins, key=volume)
    made = BRepBuilderAPI_MakeSolid(
        TopoDS.Shell_s(explore(body, TopAbs_SHELL)[0]))
    made.Add(TopoDS.Shell_s(explore(hollow, TopAbs_SHELL)[0].Reversed()))
    return made.Solid()
