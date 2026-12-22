"""A solid carried through a map that is not a rigid move: bent, twisted.

OpenCASCADE has no such operation.  The solid is cut where the map changes
its rule, then every corner, edge and face is carried over and put back
together with the topology it had, so nothing is fused and nothing sewn, and
each face says which it came from.

What stays simple stays exact.  Beyond the bend a face is only moved; in the
bend a flat face along it becomes a true cylinder and a straight edge across
it a true arc, so a drawing still gives their radius.  Only what has no such
name, the wall of a hole through the bend, is a spline surface, fitted to a
hundred thousandth of a millimetre.
"""
from __future__ import annotations

import math
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

import numpy as np
from OCP.BRep import BRep_Builder, BRep_Tool
from OCP.BRepAdaptor import BRepAdaptor_Curve, BRepAdaptor_Surface
from OCP.BRepTools import BRepTools
from OCP.Geom import (Geom_BSplineCurve, Geom_BSplineSurface, Geom_Circle,
                      Geom_CylindricalSurface)
from OCP.Geom2d import Geom2d_TrimmedCurve
from OCP.Geom2dConvert import Geom2dConvert
from OCP.GeomAbs import (GeomAbs_C1, GeomAbs_C2, GeomAbs_Circle,
                         GeomAbs_Cone, GeomAbs_Cylinder, GeomAbs_Line,
                         GeomAbs_Plane, GeomAbs_Torus)
from OCP.gp import gp_Ax1, gp_Ax2, gp_Ax3, gp_Dir, gp_Pnt, gp_Pnt2d, gp_Trsf, gp_Vec
from OCP.TColgp import TColgp_Array1OfPnt, TColgp_Array2OfPnt
from OCP.TColStd import TColStd_Array1OfInteger, TColStd_Array1OfReal
from OCP.TopAbs import (TopAbs_EDGE, TopAbs_FACE, TopAbs_FORWARD,
                        TopAbs_VERTEX, TopAbs_WIRE)
from OCP.TopExp import TopExp
from OCP.TopoDS import (TopoDS, TopoDS_Edge, TopoDS_Face, TopoDS_Iterator,
                        TopoDS_Shell, TopoDS_Solid, TopoDS_Vertex,
                        TopoDS_Wire)
from OCP.TopTools import TopTools_IndexedMapOfShape

from . import kernel
from .kernel import History, KernelError

DEGREE = 5
FIT = 5e-6              # how near a fitted curve or surface is to the true one
MOST = 160              # the spans one may take to get there


def unit(v) -> np.ndarray:
    v = np.asarray(v, float)
    n = np.linalg.norm(v)
    if n < 1e-12:
        raise KernelError("a direction of no length")
    return v / n


# ------------------------------------------------------------------- maps


class Bend:
    """Along a line: what is before it stays, a length of ``radius`` times
    ``angle`` after it goes round, and the rest is carried on straight.  The
    plane of the line keeps its length."""

    def __init__(self, at, along, toward, up, radius: float,
                 angle: float) -> None:
        self.o = np.asarray(at, float)
        self.u, self.n = unit(toward), unit(up)
        self.t = unit(along)
        self.r, self.a = float(radius), float(angle)
        self.length = self.r * self.a
        self.dir = self.u
        self.cuts = (0.0, self.length)

    def level(self, p) -> np.ndarray:
        return (np.asarray(p, float) - self.o) @ self.u

    def points(self, p) -> np.ndarray:
        q = np.asarray(p, float) - self.o
        u, w, t = q @ self.u, q @ self.n, q @ self.t
        th = np.clip(u, 0.0, self.length) / self.r
        over = np.where(u < 0, u, np.maximum(u - self.length, 0.0))
        rho = self.r - w
        x = rho * np.sin(th) + over * np.cos(th)
        y = self.r - rho * np.cos(th) + over * np.sin(th)
        return (self.o + np.multiply.outer(x, self.u)
                + np.multiply.outer(y, self.n) + np.multiply.outer(t, self.t))

    def rigid(self, s: float) -> gp_Trsf:
        """What happens to the plane at ``s``, which is only moved."""
        s = min(max(s, 0.0), self.length)
        shift = gp_Trsf()
        shift.SetTranslation(gp_Vec(*[float(c) for c in -s * self.u]))
        turn = gp_Trsf()
        turn.SetRotation(_ax1(self.o + self.r * self.n,
                              np.cross(self.u, self.n)), s / self.r)
        return turn.Multiplied(shift)

    def still(self, faces) -> TopTools_IndexedMapOfShape:
        return TopTools_IndexedMapOfShape()

    def check(self, slabs) -> None:
        top = 0.0
        for e in (e for s in slabs for e in kernel.edges(s)):
            if BRep_Tool.Degenerated_s(TopoDS.Edge_s(e)):
                continue
            c = BRepAdaptor_Curve(TopoDS.Edge_s(e))
            a, b = c.FirstParameter(), c.LastParameter()
            p = np.array([_np(c.Value(a + (b - a) * i / 8.0))
                          for i in range(9)])
            s = self.level(p)
            inside = (s >= -1e-6) & (s <= self.length + 1e-6)
            if inside.any():
                top = max(top, float(((p - self.o) @ self.n)[inside].max()))
        if top >= self.r - 1e-6:
            raise KernelError(
                "the radius of %.4g is too small: the material reaches %.4g "
                "over the bend line on the inside, and would fold over "
                "itself" % (self.r, top))

    def surface(self, face, adaptor):
        """The flat faces with a name of their own once bent: a cylinder,
        and how its two parameters come from the plane's; or None."""
        if adaptor.GetType() != GeomAbs_Plane:
            return None
        ax = adaptor.Plane().Position()
        x, y = _np(ax.XDirection()), _np(ax.YDirection())
        o = _np(ax.Location())
        normal = np.cross(x, y)
        if abs(abs(normal @ self.t) - 1) < 1e-9:
            return adaptor.Plane(), None        # its own plane still
        if abs(abs(normal @ self.n) - 1) > 1e-9:
            return None
        w = float((o - self.o) @ self.n)
        rho = self.r - w
        # U is the angle and V the way along the line; V is turned if that
        # is what keeps the face's inside its inside
        ax3 = gp_Ax3(_p(self.o + self.r * self.n),
                     _d(np.cross(-self.n, self.u)), _d(-self.n))
        z = _np(ax3.Direction())
        m = np.array([[x @ self.u / self.r, y @ self.u / self.r],
                      [x @ z, y @ z]])
        c = np.array([(o - self.o) @ self.u / self.r, (o - self.o) @ z])
        if np.linalg.det(m) < 0:
            ax3.ZReverse()
            m[1], c[1] = -m[1], -c[1]
        return Geom_CylindricalSurface(ax3, rho), (m, c)

    def curve(self, adaptor, first: float, last: float):
        """A straight edge across the bend as the arc it becomes: the
        curve, and its parameter as a + b times the old one; or None."""
        if adaptor.GetType() != GeomAbs_Line:
            return None
        line = adaptor.Line()
        d, o = _np(line.Direction()), _np(line.Location())
        along = float(d @ self.u)
        if abs(abs(along) - 1) > 1e-9:
            return None
        w = float((o - self.o) @ self.n)
        t = float((o - self.o) @ self.t)
        centre = self.o + self.r * self.n + t * self.t
        sign = 1.0 if along > 0 else -1.0
        # the arc run the way the edge ran
        z = np.cross(-self.n, self.u) * sign
        circle = Geom_Circle(gp_Ax2(_p(centre), _d(z), _d(-self.n)),
                             self.r - w)
        a = float((o - self.o) @ self.u) / self.r * sign
        return circle, a, 1.0 / self.r


class Twist:
    """Round an axis: nothing at ``start`` along it, all of ``angle`` at
    ``end``, and evenly between."""

    def __init__(self, at, axis, start: float, end: float,
                 angle: float) -> None:
        self.o, self.d = np.asarray(at, float), unit(axis)
        self.dir = self.d
        self.s0, self.s1, self.a = float(start), float(end), float(angle)
        if self.s1 - self.s0 < 1e-6:
            raise KernelError("the twist needs a length to turn over")
        self.rate = self.a / (self.s1 - self.s0)
        self.cuts = (self.s0, self.s1)

    def level(self, p) -> np.ndarray:
        return (np.asarray(p, float) - self.o) @ self.d

    def turn(self, s):
        return (np.clip(s, self.s0, self.s1) - self.s0) * self.rate

    def points(self, p) -> np.ndarray:
        q = np.asarray(p, float) - self.o
        s = q @ self.d
        a = self.turn(s)
        flat = q - np.multiply.outer(s, self.d)
        side = np.cross(self.d, flat)
        return (self.o + np.multiply.outer(s, self.d)
                + flat * np.cos(a)[..., None] + side * np.sin(a)[..., None])

    def rigid(self, s: float) -> gp_Trsf:
        out = gp_Trsf()
        out.SetRotation(_ax1(self.o, self.d), float(self.turn(s)))
        return out

    def check(self, slabs) -> None:
        pass

    def surface(self, face, adaptor):
        return None

    def curve(self, adaptor, first, last):
        return None

    def still(self, faces) -> TopTools_IndexedMapOfShape:
        """What a twist does nothing to: a round face about the axis with
        nothing but whole circles round it, a bore through the middle, say.
        It is left as it is, its seam straight, where carrying it over would
        wind the seam round and round it."""
        def about(e) -> bool:
            c = BRepAdaptor_Curve(TopoDS.Edge_s(e))
            if c.GetType() != GeomAbs_Circle:
                return False
            ax = c.Circle().Axis()
            return c.LastParameter() - c.FirstParameter() > 6.28318 \
                and self._on_axis(ax)

        def square(f) -> bool:
            s = BRepAdaptor_Surface(TopoDS.Face_s(f))
            return s.GetType() == GeomAbs_Plane and np.linalg.norm(np.cross(
                _np(s.Plane().Axis().Direction()), self.d)) < 1e-9

        by_edge: Dict[int, List[int]] = {}
        seen = TopTools_IndexedMapOfShape()
        good = set()
        for n, f in enumerate(faces):
            face = TopoDS.Face_s(f.Oriented(TopAbs_FORWARD))
            s = BRepAdaptor_Surface(face)
            axis = {GeomAbs_Cylinder: lambda: s.Cylinder().Axis(),
                    GeomAbs_Cone: lambda: s.Cone().Axis(),
                    GeomAbs_Torus: lambda: s.Torus().Axis()}.get(s.GetType())
            whole = axis is not None and self._on_axis(axis())
            for e in kernel.edges(f):
                by_edge.setdefault(seen.Add(e), []).append(n)
                one = TopoDS.Edge_s(e)
                whole = whole and not BRep_Tool.Degenerated_s(one) and (
                    BRep_Tool.IsClosed_s(one, face) or about(e))
            if whole:
                good.add(n)
        # the face next to it has to take the circle as it is, too
        while True:
            bad = {n for group in by_edge.values() for n in group
                   if n in good and any(o not in good and not square(faces[o])
                                        for o in group)}
            if not bad:
                break
            good -= bad
        out = TopTools_IndexedMapOfShape()
        for n in good:
            TopExp.MapShapes_s(faces[n], out)
        return out

    def _on_axis(self, ax) -> bool:
        return (np.linalg.norm(np.cross(_np(ax.Direction()), self.d)) < 1e-9
                and np.linalg.norm(np.cross(_np(ax.Location()) - self.o,
                                            self.d)) < 1e-7)


def _np(v) -> np.ndarray:
    return np.array([v.X(), v.Y(), v.Z()])


def _p(v) -> gp_Pnt:
    return gp_Pnt(*[float(c) for c in v])


def _d(v) -> gp_Dir:
    return gp_Dir(*[float(c) for c in v])


def _ax1(at, along) -> gp_Ax1:
    return gp_Ax1(_p(at), _d(along))


# ---------------------------------------------------------------- fitting


def _basis(knots: np.ndarray, x: np.ndarray, p: int) -> np.ndarray:
    """Every B-spline of degree ``p`` at every ``x``."""
    x = np.clip(x, knots[0], knots[-1])
    n = len(knots) - p - 1
    span = np.clip(np.searchsorted(knots, x, side="right") - 1, p, n - 1)
    out = np.zeros((len(x), n))
    vals = np.zeros((len(x), p + 1))
    vals[:, 0] = 1.0
    left, right = np.zeros((len(x), p + 1)), np.zeros((len(x), p + 1))
    for j in range(1, p + 1):
        left[:, j] = x - knots[span + 1 - j]
        right[:, j] = knots[span + j] - x
        saved = np.zeros(len(x))
        for r in range(j):
            temp = vals[:, r] / (right[:, r + 1] + left[:, j - r])
            vals[:, r] = saved + right[:, r + 1] * temp
            saved = left[:, j - r] * temp
        vals[:, j] = saved
    rows = np.arange(len(x))
    for j in range(p + 1):
        out[rows, span - p + j] = vals[:, j]
    return out


class _Axis:
    """One parameter's knots: the ends, where the shape itself breaks, and
    as many evenly between as the fit turns out to need."""

    def __init__(self, a: float, b: float, breaks: Dict[float, int],
                 spans: int = 2) -> None:
        self.a, self.b, self.breaks = a, b, breaks
        self.spans = spans
        self.make()

    def make(self) -> None:
        marks = [self.a, *sorted(self.breaks), self.b]
        self.knots, self.mults = [self.a], [DEGREE + 1]
        whole = self.b - self.a
        for lo, hi in zip(marks, marks[1:]):
            n = max(1, int(math.ceil(self.spans * (hi - lo) / whole - 1e-9)))
            for i in range(1, n):
                self.knots.append(lo + (hi - lo) * i / n)
                self.mults.append(1)
            self.knots.append(hi)
            self.mults.append(self.breaks.get(hi, DEGREE + 1))
        self.flat = np.repeat(self.knots, self.mults).astype(float)
        n = len(self.flat) - DEGREE - 1
        # where it is measured: one place for each pole
        self.at = np.array([self.flat[i + 1:i + DEGREE + 1].mean()
                            for i in range(n)])
        self.back = np.linalg.inv(_basis(self.flat, self.at, DEGREE))
        k = np.array(self.knots)
        self.probe = np.sort(np.concatenate(
            [k[:-1] + (k[1:] - k[:-1]) * f for f in (0.31, 0.77)]))
        self.probed = _basis(self.flat, self.probe, DEGREE)

    def finer(self) -> bool:
        if self.spans >= MOST:
            return False
        self.spans *= 2
        self.make()
        return True

    def arrays(self):
        k = TColStd_Array1OfReal(1, len(self.knots))
        m = TColStd_Array1OfInteger(1, len(self.knots))
        for i, (a, b) in enumerate(zip(self.knots, self.mults), 1):
            k.SetValue(i, float(a))
            m.SetValue(i, int(b))
        return k, m


def _breaks(count, fill, a: float, b: float) -> Dict[float, int]:
    """Where a curve or a surface is not smooth itself, and how much of a
    break the fit may have there."""
    out: Dict[float, int] = {}
    for cont, mult in ((GeomAbs_C2, DEGREE - 1), (GeomAbs_C1, DEGREE)):
        try:
            n = count(cont)
            if n < 2:
                continue
            arr = TColStd_Array1OfReal(1, n + 1)
            fill(arr, cont)
        except Exception:                               # noqa: BLE001
            continue
        gap = 1e-7 * (b - a)
        for i in range(2, n + 1):
            v = arr.Value(i)
            if a + gap < v < b - gap:
                out[v] = mult
    return out


def fit_curve(warp, adaptor, a: float, b: float) -> Tuple[Any, float]:
    ax = _Axis(a, b, _breaks(adaptor.NbIntervals, adaptor.Intervals, a, b))

    def true(at):
        return warp.points(np.array([_np(adaptor.Value(float(t)))
                                     for t in at]))
    while True:
        poles = ax.back @ true(ax.at)
        off = float(np.abs(ax.probed @ poles - true(ax.probe)).max())
        if off < FIT or not ax.finer():
            break
    arr = TColgp_Array1OfPnt(1, len(poles))
    for i, p in enumerate(poles, 1):
        arr.SetValue(i, _p(p))
    k, m = ax.arrays()
    return Geom_BSplineCurve(arr, k, m, DEGREE), off


def fit_surface(warp, adaptor, box) -> Tuple[Any, float]:
    u0, u1, v0, v1 = box
    au = _Axis(u0, u1, _breaks(adaptor.NbUIntervals, adaptor.UIntervals,
                               u0, u1))
    av = _Axis(v0, v1, _breaks(adaptor.NbVIntervals, adaptor.VIntervals,
                               v0, v1))

    def true(us, vs):
        flat = np.array([_np(adaptor.Value(float(u), float(v)))
                         for u in us for v in vs])
        return warp.points(flat).reshape(len(us), len(vs), 3)
    while True:
        poles = np.einsum("ij,jkc,lk->ilc", au.back, true(au.at, av.at),
                          av.back)
        # each way on its own, so only the one that needs it gets finer
        off_u = float(np.abs(np.einsum("ij,jkc->ikc", au.probed, np.einsum(
            "jkc,lk->jlc", poles, _basis(av.flat, av.at, DEGREE)))
            - true(au.probe, av.at)).max())
        off_v = float(np.abs(np.einsum("jkc,lk->jlc", np.einsum(
            "ij,jkc->ikc", _basis(au.flat, au.at, DEGREE), poles), av.probed)
            - true(au.at, av.probe)).max())
        finer = False
        if off_u >= FIT:
            finer = au.finer() or finer
        if off_v >= FIT:
            finer = av.finer() or finer
        if not finer:
            break
    arr = TColgp_Array2OfPnt(1, poles.shape[0], 1, poles.shape[1])
    for i in range(poles.shape[0]):
        for j in range(poles.shape[1]):
            arr.SetValue(i + 1, j + 1, _p(poles[i, j]))
    ku, mu = au.arrays()
    kv, mv = av.arrays()
    return (Geom_BSplineSurface(arr, ku, kv, mu, mv, DEGREE, DEGREE),
            max(off_u, off_v))


# ----------------------------------------------------------- the carrying


class _Edge:
    def __init__(self, edge, a=0.0, b=1.0, first=0.0, last=1.0, tol=FIT):
        self.edge, self.a, self.b = edge, a, b
        self.first, self.last, self.tol = first, last, tol


class _Carrier:
    def __init__(self, warp, still) -> None:
        self.warp = warp
        self.still = still
        self.make = BRep_Builder()
        self.verts = TopTools_IndexedMapOfShape()
        self.new_verts: List[TopoDS_Vertex] = []
        self.edges = TopTools_IndexedMapOfShape()
        self.new_edges: List[_Edge] = []

    def place(self, points) -> Optional[gp_Trsf]:
        """The move, for points all only moved: all on one plane across the
        map, or all where it is over or has not begun."""
        s = self.warp.level(points)
        lo, hi = float(s.min()), float(s.max())
        a, b = self.warp.cuts
        if hi - lo < 1e-6 or hi <= a + 1e-6 or lo >= b - 1e-6:
            return self.warp.rigid((lo + hi) / 2)
        return None

    def vertex(self, v):
        i = self.verts.FindIndex(v)
        if i:
            return self.new_verts[i - 1]
        self.verts.Add(v)
        p = np.array(kernel.vertex_point(v))
        if not self.still.Contains(v):
            p = self.warp.points(p)
        new = TopoDS_Vertex()
        self.make.MakeVertex(new, _p(p), max(
            1e-7, BRep_Tool.Tolerance_s(TopoDS.Vertex_s(v))))
        self.new_verts.append(new)
        return new

    def edge(self, e) -> _Edge:
        i = self.edges.FindIndex(e)
        if i:
            return self.new_edges[i - 1]
        self.edges.Add(e)
        e = TopoDS.Edge_s(e.Oriented(TopAbs_FORWARD))
        new = TopoDS_Edge()
        old = BRep_Tool.Tolerance_s(e)
        if BRep_Tool.Degenerated_s(e):
            self.make.MakeEdge(new)
            self.make.Degenerated(new, True)
            held = _Edge(new, tol=old)
            held.first, held.last = BRep_Tool.Range_s(e)
        else:
            c = BRepAdaptor_Curve(e)
            first, last = c.FirstParameter(), c.LastParameter()
            pts = np.array([_np(c.Value(first + (last - first) * k / 12.0))
                            for k in range(13)])
            move = gp_Trsf() if self.still.Contains(e) else self.place(pts)
            named = None if move is not None else self.warp.curve(
                c, first, last)
            tol = max(old, 1e-7)
            if move is not None:
                curve = BRep_Tool.Curve_s(e, 0.0, 1.0).Transformed(move)
                held = _Edge(new, 0.0, 1.0, first, last, tol)
            elif named is not None:
                curve, a, b = named
                held = _Edge(new, a, b, a + b * first, a + b * last, tol)
            else:
                curve, off = fit_curve(self.warp, c, first, last)
                held = _Edge(new, 0.0, 1.0, first, last,
                             max(tol, 2 * off))
            self.make.MakeEdge(new, curve, held.tol)
            self.make.Range(new, held.first, held.last)
        it = TopoDS_Iterator(e, False, True)
        while it.More():
            v = it.Value()
            self.make.Add(new, self.vertex(v).Oriented(v.Orientation()))
            it.Next()
        self.new_edges.append(held)
        return held

    def on_face(self, e, face, held: _Edge, change):
        """The edge drawn on the new face: as it was on the old one, unless
        that face or that edge counts differently now."""
        c, first, last = _pcurve(e, face)
        if change is None and held.a == 0.0 and held.b == 1.0:
            return c
        c = Geom2dConvert.CurveToBSplineCurve_s(
            Geom2d_TrimmedCurve(c, first, last))
        if change is not None:
            m, at = change
            for i in range(1, c.NbPoles() + 1):
                p = c.Pole(i)
                q = m @ np.array([p.X(), p.Y()]) + at
                c.SetPole(i, gp_Pnt2d(float(q[0]), float(q[1])))
        if held.a != 0.0 or held.b != 1.0:
            for_ = [held.a + held.b * c.Knot(i)
                    for i in range(1, c.NbKnots() + 1)]
            arr = TColStd_Array1OfReal(1, len(for_))
            for i, k in enumerate(for_, 1):
                arr.SetValue(i, k)
            c.SetKnots(arr)
        return c

    def face(self, f) -> TopoDS_Face:
        flat = TopoDS.Face_s(f.Oriented(TopAbs_FORWARD))
        s = BRepAdaptor_Surface(flat, True)
        pts = []
        for e in kernel.edges(flat):
            if BRep_Tool.Degenerated_s(TopoDS.Edge_s(e)):
                continue
            c = BRepAdaptor_Curve(TopoDS.Edge_s(e))
            a, b = c.FirstParameter(), c.LastParameter()
            pts += [_np(c.Value(a + (b - a) * k / 8.0)) for k in range(9)]
        box = (s.FirstUParameter(), s.LastUParameter(),
               s.FirstVParameter(), s.LastVParameter())
        for i in range(1, 4):
            for j in range(1, 4):
                pts.append(_np(s.Value(box[0] + (box[1] - box[0]) * i / 4,
                                       box[2] + (box[3] - box[2]) * j / 4)))
        move = gp_Trsf() if self.still.Contains(f) \
            else self.place(np.array(pts))
        change, off, plane = None, 0.0, False
        surface = BRep_Tool.Surface_s(flat)
        if move is not None:
            surface = surface.Transformed(move)
            plane = s.GetType() == GeomAbs_Plane
        else:
            named = self.warp.surface(flat, s)
            if named is not None:
                made, change = named
                if change is None:
                    plane = True            # the plane it was
                else:
                    surface = made
            else:
                surface, off = fit_surface(self.warp, s, box)
        new = TopoDS_Face()
        self.make.MakeFace(new, surface, max(
            1e-7, off, BRep_Tool.Tolerance_s(flat)))
        done = TopTools_IndexedMapOfShape()
        wires = TopoDS_Iterator(flat, False, True)
        while wires.More():
            w = wires.Value()
            wires.Next()
            if w.ShapeType() != TopAbs_WIRE:
                continue
            wire = TopoDS_Wire()
            self.make.MakeWire(wire)
            it = TopoDS_Iterator(w, False, True)
            while it.More():
                e = it.Value()
                it.Next()
                held = self.edge(e)
                self.make.Add(wire, held.edge.Oriented(e.Orientation()))
                if done.Contains(e):
                    continue
                done.Add(e)
                if plane:
                    continue        # a flat face needs none drawn
                on = TopoDS.Edge_s(e.Oriented(TopAbs_FORWARD))
                tol = held.tol + 2 * off
                one = self.on_face(on, flat, held, change)
                if BRep_Tool.IsClosed_s(on, flat):
                    two = self.on_face(TopoDS.Edge_s(on.Reversed()), flat,
                                       held, change)
                    self.make.UpdateEdge(held.edge, one, two, new, tol)
                else:
                    self.make.UpdateEdge(held.edge, one, new, tol)
                self.make.Range(held.edge, new, held.first, held.last)
            wire.Closed(True)
            self.make.Add(new, wire.Oriented(w.Orientation()))
        self.make.NaturalRestriction(new, False)
        return TopoDS.Face_s(new.Oriented(f.Orientation()))


def _pcurve(e, face):
    first, last = BRep_Tool.Range_s(e)
    c = BRep_Tool.CurveOnSurface_s(e, face, first, last)
    if c is None:
        raise KernelError("an edge is not drawn on its face")
    return c, first, last


def _slabs(shape, warp) -> Tuple[List[Any], History]:
    """The solid cut across where the map changes its rule; the pieces
    share the faces between them."""
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Splitter
    from OCP.TopTools import TopTools_ListOfShape
    levels = [float(warp.level(kernel.vertex_point(v)))
              for v in kernel.vertices(shape)]
    box = kernel.exact_bounding_box(shape)
    corners = np.array([[box[i], box[j], box[k]] for i in (0, 3)
                        for j in (1, 4) for k in (2, 5)])
    s = warp.level(corners)
    lo, hi = float(min(s.min(), min(levels, default=0))), float(
        max(s.max(), max(levels, default=0)))
    tools = [kernel.plane_face(shape, tuple(warp.o + c * warp.dir),
                               tuple(warp.dir))
             for c in warp.cuts if lo + 1e-6 < c < hi - 1e-6]
    if not tools:
        return kernel.solids(shape), History.identity()
    args, cutters = TopTools_ListOfShape(), TopTools_ListOfShape()
    args.Append(shape)
    for t in tools:
        cutters.Append(t)
    algo = BRepAlgoAPI_Splitter()
    algo.SetArguments(args)
    algo.SetTools(cutters)
    algo.Build()
    if not algo.IsDone():
        raise KernelError("the solid could not be cut at the bend's ends")
    return kernel.solids(algo.Shape()), kernel.algo_history(algo)


def carry(shape, warp) -> Tuple[Any, History]:
    """The solid through the map, and what became of each of its faces."""
    slabs, cut = _slabs(shape, warp)
    if not slabs:
        raise KernelError("there is no solid to work on")
    warp.check(slabs)
    # a face between two pieces is inside the solid: left out
    seen = TopTools_IndexedMapOfShape()
    count: List[int] = []
    held: List[Any] = []
    for solid in slabs:
        for f in kernel.explore(solid, TopAbs_FACE):
            i = seen.FindIndex(f)
            if i:
                count[i - 1] += 1
            else:
                seen.Add(f)
                count.append(1)
                held.append(f)
    maker = _Carrier(warp, warp.still(
        [f for f, n in zip(held, count) if n == 1]))
    made: List[Optional[Any]] = [
        maker.face(f) if n == 1 else None for f, n in zip(held, count)]
    result = _solid([f for f in made if f is not None], maker.make)
    BRepTools.Update_s(result)
    if not kernel.is_valid(result):
        result2 = kernel.heal(result)
        if not kernel.is_valid(result2):
            raise KernelError("the result would not be a sound solid: the "
                              "material may fold over itself")
        history = History(image=None)
        return result2, history

    def image(face):
        out = []
        for piece in cut.image(face):
            i = seen.FindIndex(piece)
            if i and made[i - 1] is not None:
                out.append(made[i - 1])
        return out
    joined, tidy = kernel.unify_h(result)
    return joined, History(image=image).then(tidy)


def _solid(new_faces, make):
    """The faces, joined where they share an edge, as solids again; what is
    hollow inside one stays hollow."""
    owner: Dict[int, int] = {}
    edges = TopTools_IndexedMapOfShape()
    group = list(range(len(new_faces)))

    def top(i):
        while group[i] != i:
            group[i] = group[group[i]]
            i = group[i]
        return i
    for n, f in enumerate(new_faces):
        for e in kernel.explore(f, TopAbs_EDGE):
            i = edges.Add(e)
            if i in owner:
                group[top(n)] = top(owner[i])
            else:
                owner[i] = n
    lumps: Dict[int, List[Any]] = {}
    for n, f in enumerate(new_faces):
        lumps.setdefault(top(n), []).append(f)
    outer, hollow = [], []
    for part in lumps.values():
        shell = TopoDS_Shell()
        make.MakeShell(shell)
        for f in part:
            make.Add(shell, f)
        shell.Closed(True)
        solid = TopoDS_Solid()
        make.MakeSolid(solid)
        make.Add(solid, shell)
        (outer if _signed(solid) > 0 else hollow).append((solid, shell))
    if not outer:
        raise KernelError("the result has no inside")
    for solid, shell in hollow:
        p = kernel.vertex_point(kernel.vertices(shell)[0])
        home = next((s for s, _ in outer if kernel.point_inside(s, p)),
                    outer[0][0])
        make.Add(home, shell)
    if len(outer) == 1:
        return outer[0][0]
    return kernel.compound([s for s, _ in outer])


def _signed(solid) -> float:
    from OCP.BRepGProp import BRepGProp
    from OCP.GProp import GProp_GProps
    props = GProp_GProps()
    BRepGProp.VolumeProperties_s(solid, props)
    return props.Mass()
