"""Face Pattern: cells over a face, flat or curved.

Hexagons, squares, diamonds, triangles, circles, slots or Voronoi cells,
cut through the wall behind the face, sunk into it, raised from it, or the
webs between them raised as ribs.  Round a tube the cells close up on
themselves: their number round it is a whole one and the seam does not
show.

A face is laid out flat (its chart: millimetres round it and along it), the
cells are drawn there, and each goes back onto the face as a tool square to
the face at the cell's middle.  A tool's sides are flat and lean in to the
centre of the curve, so the webs stay webs all the way through the wall.
"""
from __future__ import annotations

import math
import random
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

import numpy as np

from . import kernel
from .features import BuildContext, Feature, FeatureError
from .naming import RefSet
from .printfeatures import _faces_op, _offset, _polygon_face, _rounded

Pt = Tuple[float, float]
Cell = List[Pt]

PATTERNS = (("hex", "Hexagons"), ("voronoi", "Voronoi"),
            ("square", "Squares"), ("diamond", "Diamonds"),
            ("triangle", "Triangles"), ("circle", "Circles"),
            ("slot", "Slots"))
MODES = (("through", "Cut through the wall"), ("recess", "Sink the cells"),
         ("raise", "Raise the cells"), ("ribs", "Raise the webs"))
MOST = 1200                 # cells; past this a build takes minutes
SLIVER = 0.15               # a cell left with less than this is left out


# -- the face laid out flat -------------------------------------------------


class Chart:
    """A face in millimetres: ``a`` across (round a cylinder), ``b`` along."""

    def __init__(self, face) -> None:
        from OCP.BRepAdaptor import BRepAdaptor_Surface
        from OCP.BRepTools import BRepTools
        from OCP.GeomAbs import GeomAbs_SurfaceType as S
        from OCP.TopAbs import TopAbs_REVERSED
        from OCP.TopoDS import TopoDS
        self.face = TopoDS.Face_s(face)
        self.surface = BRepAdaptor_Surface(self.face)
        self.kind = self.surface.GetType()
        self.flat = self.kind == S.GeomAbs_Plane
        self.sign = -1.0 if self.face.Orientation() == TopAbs_REVERSED \
            else 1.0
        u0, u1, v0, v1 = BRepTools.UVBounds_s(self.face)
        self.closed = (not self.flat and self.surface.IsUPeriodic()
                       and u1 - u0 > self.surface.UPeriod() - 1e-6)
        # the units: how long a step in u and in v is, half way along
        um, vm = (u0 + u1) / 2, (v0 + v1) / 2
        _p, du, dv = self._d1(um, vm)
        self.su = float(np.linalg.norm(du)) or 1.0
        self.sv = float(np.linalg.norm(dv)) or 1.0
        if self.kind == S.GeomAbs_Sphere:
            self.su = self.surface.Sphere().Radius()    # round its middle
        self.um, self.vm = um, vm
        self.a0, self.a1 = (u0 - um) * self.su, (u1 - um) * self.su
        self.b0, self.b1 = (v0 - vm) * self.sv, (v1 - vm) * self.sv
        self.period = self.surface.UPeriod() * self.su if self.closed \
            else 0.0
        self._sorter = None

    def _d1(self, u: float, v: float):
        from OCP.gp import gp_Pnt, gp_Vec
        p, du, dv = gp_Pnt(), gp_Vec(), gp_Vec()
        self.surface.D1(u, v, p, du, dv)
        return (np.array([p.X(), p.Y(), p.Z()]),
                np.array([du.X(), du.Y(), du.Z()]),
                np.array([dv.X(), dv.Y(), dv.Z()]))

    def at(self, a: float, b: float):
        """(point, across, out) there, or None where the face comes to a
        point, as a cone's tip and a ball's poles do."""
        p, du, dv = self._d1(self.um + a / self.su, self.vm + b / self.sv)
        n = np.cross(du, dv)
        size = float(np.linalg.norm(n))
        if size < 1e-9 * self.su * self.sv:
            return None
        return p, du / np.linalg.norm(du), n / size * self.sign

    def narrowed(self, a: float, b: float) -> float:
        """How long a millimetre across the chart is on the face there."""
        _p, du, _dv = self._d1(self.um + a / self.su, self.vm + b / self.sv)
        return float(np.linalg.norm(du)) / self.su

    def radius(self, a: float, b: float) -> float:
        """The tightest radius the face bulges out at there; 0 where it is
        flat or hollow."""
        from OCP.BRepLProp import BRepLProp_SLProps
        props = BRepLProp_SLProps(self.surface, self.um + a / self.su,
                                  self.vm + b / self.sv, 2, 1e-7)
        if self.flat or not props.IsCurvatureDefined():
            return 0.0
        # against the surface's own normal a bulge is negative
        most = max(-props.MinCurvature() * self.sign,
                   -props.MaxCurvature() * self.sign)
        return 1.0 / most if most > 1e-6 else 0.0

    def loops(self, step: float) -> List[List[Pt]]:
        """The face's outlines in the chart, points ``step`` apart or
        closer; of one that goes all the way round, without its seam."""
        from OCP.BRep import BRep_Tool
        from OCP.BRepAdaptor import BRepAdaptor_Curve2d
        from OCP.BRepTools import BRepTools_WireExplorer
        from OCP.TopAbs import TopAbs_REVERSED, TopAbs_WIRE
        from OCP.TopoDS import TopoDS
        out = []
        for wire in kernel.explore(self.face, TopAbs_WIRE):
            points: List[Pt] = []
            walk = BRepTools_WireExplorer(TopoDS.Wire_s(wire), self.face)
            while walk.More():
                edge = walk.Current()
                walk.Next()
                if self.closed and BRep_Tool.IsClosed_s(edge, self.face):
                    continue
                curve = BRepAdaptor_Curve2d(edge, self.face)
                t0, t1 = curve.FirstParameter(), curve.LastParameter()
                rough = [self._flat(curve.Value(t0 + (t1 - t0) * i / 16))
                         for i in range(17)]
                length = sum(math.dist(p, q)
                             for p, q in zip(rough, rough[1:]))
                n = max(1, min(4000, int(math.ceil(length / step))))
                run = [self._flat(curve.Value(t0 + (t1 - t0) * i / n))
                       for i in range(n + 1)]
                if edge.Orientation() == TopAbs_REVERSED:
                    run.reverse()
                points += run if self.closed else run[:-1]
            if points:
                out.append(points)
        return out

    def holds(self, p: Pt) -> bool:
        """Whether a point of the chart is on the face, not in a hole."""
        from OCP.BRepTopAdaptor import BRepTopAdaptor_FClass2d
        from OCP.gp import gp_Pnt2d
        from OCP.TopAbs import TopAbs_State
        if self._sorter is None:
            self._sorter = BRepTopAdaptor_FClass2d(self.face, 1e-7)
        return self._sorter.Perform(gp_Pnt2d(
            self.um + p[0] / self.su, self.vm + p[1] / self.sv), True) \
            == TopAbs_State.TopAbs_IN

    def _flat(self, p) -> Pt:
        return ((p.X() - self.um) * self.su, (p.Y() - self.vm) * self.sv)


# -- the cells ----------------------------------------------------------------


def _regular(cx: float, cy: float, r: float, n: int, first: float) -> Cell:
    return [(cx + r * math.cos(math.radians(first + 360.0 * k / n)),
             cy + r * math.sin(math.radians(first + 360.0 * k / n)))
            for k in range(n)]


def _rows(a0, a1, b0, b1, dx, dy, period):
    """Middles in staggered rows: (i, j, x, y)."""
    if period:
        cols, x0 = int(round(period / dx)), a0
    else:
        cols = int((a1 - a0) / dx) + 3
        x0 = (a0 + a1) / 2 - (cols - 1) * dx / 2
    rows = int((b1 - b0) / dy) + 3
    rows += 1 - rows % 2        # an odd number: one down the middle
    y0 = (b0 + b1) / 2 - (rows - 1) * dy / 2
    for j in range(rows):
        for i in range(cols):
            yield i, j, x0 + i * dx, y0 + j * dy


def cells(pattern: str, box, cell: float, web: float, period: float = 0.0,
          seed: int = 1) -> List[Cell]:
    """The cells over ``box`` (a0, a1, b0, b1), corners anticlockwise.
    With a ``period`` they close up on themselves across it, made a little
    larger or smaller so that a whole number goes round."""
    a0, a1, b0, b1 = box
    out: List[Cell] = []

    def fit(step: float) -> float:
        return period / max(3, round(period / step)) if period else step

    if pattern == "voronoi":
        return _voronoi(box, cell + web, web, period, seed)
    if pattern in ("hex", "circle"):
        dx = fit(cell + web)
        across = dx - web
        for i, j, x, y in _rows(a0, a1, b0, b1, dx,
                                dx * math.sqrt(3) / 2, period):
            x += dx / 2 if j % 2 else 0.0
            out.append(_regular(x, y, across / math.sqrt(3), 6, 30.0)
                       if pattern == "hex"
                       else _regular(x, y, across / 2, 48, 0.0))
    elif pattern == "square":
        dx = fit(cell + web)
        for i, j, x, y in _rows(a0, a1, b0, b1, dx, dx, period):
            out.append(_regular(x, y, (dx - web) / math.sqrt(2), 4, 45.0))
    elif pattern == "diamond":
        dx = fit((cell + web) * math.sqrt(2))
        across = dx / math.sqrt(2) - web
        for i, j, x, y in _rows(a0, a1, b0, b1, dx, dx / 2, period):
            x += dx / 2 if j % 2 else 0.0
            out.append(_regular(x, y, across / math.sqrt(2), 4, 0.0))
    elif pattern == "triangle":
        side = fit(cell + web * math.sqrt(3))
        high = side * math.sqrt(3) / 2
        r = (side - web * math.sqrt(3)) / math.sqrt(3)
        for i, j, x, y in _rows(a0, a1, b0, b1, side, high, period):
            x += side / 2 if j % 2 else 0.0
            out.append(_regular(x, y - high / 6, r, 3, 90.0))
            out.append(_regular(x + side / 2, y + high / 6, r, 3, 270.0))
    elif pattern == "slot":
        dx = fit(cell + web)
        w, long = dx - web, 4.0 * (dx - web)
        for i, j, x, y in _rows(a0, a1, b0, b1, dx, long + web, period):
            # every other one half a slot along
            y += (long + web) / 2 if i % 2 else 0.0
            out.append([(x - w / 2, y - long / 2), (x + w / 2, y - long / 2),
                        (x + w / 2, y + long / 2), (x - w / 2, y + long / 2)])
    else:
        raise ValueError("no pattern %r" % pattern)
    return out


def _cut_half(poly: Cell, nx: float, ny: float, d: float) -> Cell:
    """What of a convex polygon has x*nx + y*ny <= d."""
    out: Cell = []
    for (px, py), (qx, qy) in zip(poly, poly[1:] + poly[:1]):
        p, q = px * nx + py * ny - d, qx * nx + qy * ny - d
        if p <= 0:
            out.append((px, py))
        if (p < 0 < q) or (q < 0 < p):
            t = p / (p - q)
            out.append((px + (qx - px) * t, py + (qy - py) * t))
    return out


def area(poly: Cell) -> float:
    return 0.5 * sum(x0 * y1 - x1 * y0 for (x0, y0), (x1, y1)
                     in zip(poly, poly[1:] + poly[:1]))


def middle(poly: Cell) -> Pt:
    whole = area(poly)
    if abs(whole) < 1e-12:
        return (sum(p[0] for p in poly) / len(poly),
                sum(p[1] for p in poly) / len(poly))
    x = y = 0.0
    for (x0, y0), (x1, y1) in zip(poly, poly[1:] + poly[:1]):
        cross = x0 * y1 - x1 * y0
        x += (x0 + x1) * cross
        y += (y0 + y1) * cross
    return x / (6 * whole), y / (6 * whole)


def _voronoi(box, pitch: float, web: float, period: float, seed: int
             ) -> List[Cell]:
    a0, a1, b0, b1 = box
    if not period:              # past the edges, for whole cells there
        a0, a1 = a0 - pitch, a1 + pitch
    b0, b1 = b0 - pitch, b1 + pitch
    wide = period or a1 - a0
    cols = max(3, int(round(wide / pitch)))
    rows = max(3, int(round((b1 - b0) / (pitch * 0.87))))
    if cols * rows > 4 * MOST:
        raise ValueError("too many")
    rng = random.Random(seed)
    seeds = [(a0 + (i + 0.5 + rng.uniform(-0.5, 0.5)) * wide / cols,
              b0 + (j + 0.5 + rng.uniform(-0.5, 0.5)) * (b1 - b0) / rows)
             for j in range(rows) for i in range(cols)]

    def diagram(gap: float) -> List[Cell]:
        pts = np.array(seeds)
        if period:
            pts = np.concatenate([pts, pts + (period, 0), pts - (period, 0)])
        found = []
        for k, (x, y) in enumerate(seeds):
            reach = 3.0 * pitch
            poly = [(x - reach, y - reach), (x + reach, y - reach),
                    (x + reach, y + reach), (x - reach, y + reach)]
            if not period:
                for nx, d in ((1.0, a1 + pitch), (-1.0, pitch - a0)):
                    poly = _cut_half(poly, nx, 0.0, d)
            for ny, d in ((1.0, b1 + pitch), (-1.0, pitch - b0)):
                poly = _cut_half(poly, 0.0, ny, d)
            gone = pts - (x, y)
            far = np.hypot(gone[:, 0], gone[:, 1])
            for m in np.argsort(far)[1:40]:
                dist = float(far[m])
                if dist > 2 * reach or not poly:
                    break
                if dist < 1e-9:
                    continue
                nx, ny = gone[m] / dist
                poly = _cut_half(poly, float(nx), float(ny), float(
                    x * nx + y * ny + dist / 2 - gap / 2))
            found.append(poly)
        return found

    # evened out a little, or a few cells come out as splinters
    for _ in range(2):
        seeds = [middle(p) if len(p) > 2 else s
                 for p, s in zip(diagram(0.0), seeds)]
    return [p for p in diagram(web)
            if len(p) > 2 and area(p) > SLIVER * pitch * pitch * 0.5]


def _inside(p: Pt, loops: List[List[Pt]]) -> bool:
    hit = False
    for loop in loops:
        for (x0, y0), (x1, y1) in zip(loop, loop[1:] + loop[:1]):
            if (y0 > p[1]) != (y1 > p[1]) and p[0] < x0 + (
                    p[1] - y0) * (x1 - x0) / (y1 - y0):
                hit = not hit
    return hit


def _sampled(poly: Cell, step: float) -> np.ndarray:
    out = []
    for p, q in zip(poly, poly[1:] + poly[:1]):
        n = max(1, int(math.ceil(math.dist(p, q) / step)))
        out += [(p[0] + (q[0] - p[0]) * i / n, p[1] + (q[1] - p[1]) * i / n)
                for i in range(n)]
    return np.array(out)


# -- on the face ---------------------------------------------------------------


def _outline(face) -> Cell:
    """The corners of a flat face lying in the chart, its outside."""
    from OCP.BRepTools import BRepTools, BRepTools_WireExplorer
    walk = BRepTools_WireExplorer(BRepTools.OuterWire_s(face), face)
    out = []
    while walk.More():
        p = kernel.vertex_point(walk.CurrentVertex())
        out.append((p[0], p[1]))
        walk.Next()
    return out if area(out) > 0 else out[::-1]


def _laid(chart: Chart, drawn: List[Cell], margin: float, step: float,
          partial: bool) -> List[Tuple[Cell, Optional[Any]]]:
    """The cells that are on the face, ``margin`` in from its edges: whole
    where they can be, cut to it where they cannot (or left out). With each
    the exact flat face it was cut to, on a flat face."""
    loops = chart.loops(step)
    out: List[Tuple[Cell, Optional[Any]]] = []
    # part of a circle, off a flat face, would be a circle of flats
    round_ = len(drawn[0]) == 48 if drawn else False
    partial = partial and (chart.flat or not round_)
    if chart.closed:
        # its rims are cut to; whatever else there is, a hole or a rim on
        # the slant, is kept clear of by whole cells
        lo, hi = chart.b0 + margin, chart.b1 - margin
        border = [p for loop in loops for p in loop
                  if chart.b0 + 0.01 < p[1] < chart.b1 - 0.01]
        near = np.array(border + [(x + s, y) for x, y in border
                                  for s in (chart.period, -chart.period)]
                        ).reshape(-1, 2)
        for poly in drawn:
            whole = area(poly)
            cut = _cut_half(_cut_half(poly, 0.0, 1.0, hi), 0.0, -1.0, -lo)
            if len(cut) < 3 or area(cut) < SLIVER * whole:
                continue
            if not partial and area(cut) < 0.999 * whole:
                continue
            if len(near) and (_least(cut, near, step) < margin
                              or not chart.holds(middle(cut))):
                continue
            out.append((cut, None))
        return out

    border = np.array([p for loop in loops for p in loop])
    region = None
    for poly in drawn:
        inside = _inside(middle(poly), loops)
        least = _least(poly, border, step)
        if least >= margin:
            if inside:
                out.append((poly, None))
            continue
        if not partial:
            continue
        if region is None:
            region = _region(chart, loops, margin)
        if region is False:
            continue
        if chart.flat:
            whole = _polygon_face([_on(chart, p) for p in poly]) \
                if not round_ else _disc(chart, poly)
        else:
            whole = _polygon_face([(x, y, 0.0) for x, y in poly])
        for piece in _faces_op(whole, region, "common"):
            if abs(kernel.face_area(piece)) < SLIVER * area(poly):
                continue
            if chart.flat:
                out.append((poly, piece))
            else:
                out.append((_outline(piece), None))
    return out


def _least(poly: Cell, border: np.ndarray, step: float) -> float:
    """How near a cell comes to the border: 0 when that is inside it."""
    points = _sampled(poly, step)
    lo, hi = points.min(axis=0), points.max(axis=0)
    room = float(max(hi - lo)) + 1.0
    close = border[np.all((border > lo - room) & (border < hi + room),
                          axis=1)]
    if not len(close):
        return room
    for p in close[::max(1, len(close) // 40)]:
        if _inside((float(p[0]), float(p[1])), [poly]):
            return 0.0
    gone = points[:, None, :] - close[None, :, :]
    return float(np.sqrt((gone ** 2).sum(axis=2)).min())


def _disc(chart: Chart, poly: Cell):
    from OCP.BRepBuilderAPI import (BRepBuilderAPI_MakeEdge,
                                    BRepBuilderAPI_MakeFace,
                                    BRepBuilderAPI_MakeWire)
    from OCP.gp import gp_Ax2, gp_Circ
    centre, _x, n = chart.at(*middle(poly))
    ring = gp_Circ(gp_Ax2(kernel.pnt(tuple(map(float, centre))),
                          kernel.direction(tuple(map(float, n)))),
                   math.dist(poly[0], poly[24]) / 2)
    return BRepBuilderAPI_MakeFace(BRepBuilderAPI_MakeWire(
        BRepBuilderAPI_MakeEdge(ring).Edge()).Wire(), True).Face()


def _on(chart: Chart, p: Pt):
    return chart.at(p[0], p[1])[0]


def _region(chart: Chart, loops, margin: float):
    """Where cells may be, as a flat face: the face itself drawn in by the
    margin, or a curved one's outline in the chart."""
    if chart.flat:
        face = chart.face
    else:
        from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace
        order = sorted(loops, key=lambda w: -abs(area(w)))
        face = _polygon_face([(x, y, 0.0) for x, y in order[0]])
        for hole in order[1:]:
            wire = kernel.MakePolygon()
            turned = hole if (area(hole) > 0) != (area(order[0]) > 0) \
                else hole[::-1]
            for x, y in turned:
                wire.Add(kernel.pnt((x, y, 0.0)))
            wire.Close()
            made = BRepBuilderAPI_MakeFace(face, wire.Wire())
            if made.IsDone():
                face = made.Face()
        face = kernel._fixed_face(face)
    got = _offset(face, -margin) if margin > 1e-9 else face
    return got if got is not None else False


def _corners(points: np.ndarray, radius: float):
    """A flat polygon's outline with its corners rounded, as a list of
    straight (p, q) and arc (p, mid, q) runs in the plane."""
    n = len(points)
    into, out_of, arcs = [], [], []
    for i in range(n):
        p, c, q = points[i - 1], points[i], points[(i + 1) % n]
        a, b = p - c, q - c
        la, lb = float(np.linalg.norm(a)), float(np.linalg.norm(b))
        turn = math.pi
        if la > 1e-9 and lb > 1e-9:
            turn = math.acos(max(-1.0, min(1.0, float(a @ b) / la / lb)))
        convex = (c - p)[0] * (q - c)[1] - (c - p)[1] * (q - c)[0] > 0
        if radius <= 1e-6 or not convex or math.pi - turn < 0.3:
            into.append(c), out_of.append(c), arcs.append(None)
            continue
        back = min(radius / math.tan(turn / 2), 0.499 * la, 0.499 * lb)
        r = back * math.tan(turn / 2)
        a, b = a / la, b / lb
        half = (a + b) / np.linalg.norm(a + b)
        into.append(c + a * back)
        out_of.append(c + b * back)
        arcs.append(c + half * (r / math.sin(turn / 2) - r))
    runs = []
    for i in range(n):
        if arcs[i] is not None:
            runs.append((into[i], arcs[i], out_of[i]))
        k = (i + 1) % n
        if np.linalg.norm(into[k] - out_of[i]) > 1e-6:
            runs.append((out_of[i], into[k]))
    return runs


def _solid(runs, place, top: float, bottom: float, lean: float):
    """The tool of one cell: its outline ``top`` above the face's plane to
    ``bottom`` below, its sides leaning in to a point ``lean`` below (0:
    straight down)."""
    from OCP.BRepBuilderAPI import (BRepBuilderAPI_MakeEdge,
                                    BRepBuilderAPI_MakeFace,
                                    BRepBuilderAPI_MakeSolid,
                                    BRepBuilderAPI_MakeWire,
                                    BRepBuilderAPI_Sewing)
    from OCP.BRepFill import BRepFill
    from OCP.BRepLib import BRepLib
    from OCP.GC import GC_MakeArcOfCircle
    from OCP.TopAbs import TopAbs_SHELL
    from OCP.TopoDS import TopoDS

    def level(h: float):
        k = (lean + h) / lean if lean else 1.0
        edges = []
        for run in runs:
            p = [kernel.pnt(tuple(map(float, place(q * k, h)))) for q in run]
            edges.append(BRepBuilderAPI_MakeEdge(p[0], p[1]).Edge()
                         if len(p) == 2 else BRepBuilderAPI_MakeEdge(
                             GC_MakeArcOfCircle(p[0], p[1], p[2]).Value()
                         ).Edge())
        wire = BRepBuilderAPI_MakeWire()
        for e in edges:
            wire.Add(e)
        return edges, BRepBuilderAPI_MakeFace(wire.Wire(), True).Face()

    if not lean:
        _e, face = level(-bottom)
        up = place(np.zeros(2), 1.0) - place(np.zeros(2), 0.0)
        return kernel.extrude(face, tuple(map(float, up)), top + bottom)
    high, lid = level(top)
    low, floor = level(-bottom)
    sew = BRepBuilderAPI_Sewing(1e-5)
    sew.Add(lid)
    sew.Add(floor)
    for run, a, b in zip(runs, high, low):
        if len(run) == 2:
            k0, k1 = (lean + top) / lean, (lean - bottom) / lean
            sew.Add(_polygon_face([place(run[0] * k0, top),
                                   place(run[1] * k0, top),
                                   place(run[1] * k1, -bottom),
                                   place(run[0] * k1, -bottom)]))
        else:
            sew.Add(BRepFill.Face_s(a, b))
    sew.Perform()
    shells = list(kernel.explore(sew.SewedShape(), TopAbs_SHELL))
    if len(shells) != 1:
        raise kernel.KernelError("a cell did not close")
    solid = BRepBuilderAPI_MakeSolid(TopoDS.Shell_s(shells[0])).Solid()
    BRepLib.OrientClosedSolid_s(solid)
    return solid


def _drilled(place, radius: float, top: float, bottom: float, lean: float):
    """The tool of a round cell: a cylinder, or a cone that leans in."""
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeCone, BRepPrimAPI_MakeCylinder
    from OCP.gp import gp_Ax2
    low = place(np.zeros(2), -bottom)
    seat = gp_Ax2(kernel.pnt(tuple(map(float, low))), kernel.direction(tuple(
        map(float, place(np.zeros(2), 1.0) - place(np.zeros(2), 0.0)))))
    if not lean:
        return BRepPrimAPI_MakeCylinder(seat, radius, top + bottom).Solid()
    return BRepPrimAPI_MakeCone(
        seat, radius * (lean - bottom) / lean, radius * (lean + top) / lean,
        top + bottom).Solid()


def _layer(face, thickness: float):
    """The face given a thickness. One that goes all the way round is done
    in two halves: thickened whole, its seam comes out as edges that lie on
    each other, and a cut takes everything from such a solid."""
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Splitter
    from OCP.TopTools import TopTools_ListOfShape
    chart = Chart(face)
    if not chart.closed:
        return kernel.thicken_face(face, thickness)
    middle_, across, _out = chart.at(0.0, 0.0)
    split = BRepAlgoAPI_Splitter()
    whole, by = TopTools_ListOfShape(), TopTools_ListOfShape()
    whole.Append(face)
    by.Append(kernel._cutting_face(face, tuple(map(float, middle_)),
                                   tuple(map(float, across))))
    split.SetArguments(whole)
    split.SetTools(by)
    split.SetNonDestructive(True)
    split.Build()
    halves = [kernel.thicken_face(f, thickness)
              for f in kernel.faces(split.Shape())]
    if len(halves) < 2:
        raise kernel.KernelError("could not thicken the face")
    return kernel.boolean_many(halves[0], halves[1:], "join")


class _Wall:
    """How thick the part is behind a face, asked many times."""

    def __init__(self, body) -> None:
        from OCP.IntCurvesFace import IntCurvesFace_ShapeIntersector
        self.finder = IntCurvesFace_ShapeIntersector()
        self.finder.Load(body, 1e-6)

    def hits(self, start, way) -> List[float]:
        from OCP.gp import gp_Lin
        self.finder.Perform(gp_Lin(kernel.pnt(tuple(map(float, start))),
                                   kernel.direction(tuple(map(float, way)))),
                            0.0, 1e6)
        found = sorted(self.finder.WParameter(i + 1)
                       for i in range(self.finder.NbPnt()))
        # a ray through an edge meets both its faces
        out: List[float] = []
        for w in found:
            if not out or w - out[-1] > 1e-5:
                out.append(w)
        return out


# -- the feature ----------------------------------------------------------------


@dataclass
class FacePatternFeature(Feature):
    """Cells over a face, flat or curved: cut through the wall, sunk,
    raised, or their webs raised."""

    type_name: str = "face_pattern"
    icon: str = "face_pattern"
    name: str = "Face Pattern"
    refs: RefSet = field(default_factory=lambda: RefSet())
    pattern: str = "hex"
    mode: str = "through"
    cell: str = "10"            # across a cell's flats
    web: str = "2"              # between two cells
    margin: str = "4"           # from the face's edges
    corner: str = "0"
    depth: str = "1"            # all but through
    angle: str = "0"
    partial: bool = True
    seed: int = 1
    # worked out by a build, for the summary
    count: int = field(default=0, repr=False, compare=False)

    def build(self, ctx: BuildContext) -> None:
        body = ctx.require_shape(self.name)
        found, _lost = self.refs.resolve_all(body)
        if not found:
            raise FeatureError("%s: pick a face" % self.name)
        say = "%s: %%s" % self.name

        def number(what: str) -> float:
            return ctx.evaluate(getattr(self, what), "%s %s" % (
                self.name, what))
        cell, web, margin = number("cell"), number("web"), number("margin")
        corner, depth = max(0.0, number("corner")), number("depth")
        angle = number("angle")
        if cell <= 0 or web <= 0:
            raise FeatureError(say % "give it a cell and a web")
        if margin < 0:
            raise FeatureError(say % "the margin cannot be less than nothing")
        if self.mode != "through" and depth <= 0:
            raise FeatureError(say % "give it a depth")
        self.count = 0
        for face in found:
            try:
                tools = self._tools(body, face, cell, web, margin, corner,
                                    depth, angle)
                tool = tools[0] if len(tools) == 1 else kernel.compound(tools)
                if self.mode != "through":
                    layer = _layer(
                        face, -depth if self.mode == "recess" else depth)
                    tool = kernel.boolean(
                        layer, tool,
                        "cut" if self.mode == "ribs" else "intersect")
            except (ValueError, kernel.KernelError) as exc:
                raise FeatureError(say % exc)
            self.count += len(tools)
            ctx.apply(tool, "join" if self.mode in ("raise", "ribs")
                      else "cut", self.id, targets=self.solids)

    def _tools(self, body, face, cell, web, margin, corner, depth, angle):
        chart = Chart(face)
        turned = abs(angle) % 360.0 > 1e-6
        if chart.closed and turned:
            raise ValueError("round a whole tube the cells cannot be turned: "
                             "they would not meet up; leave the angle 0")
        a0, a1, b0, b1 = chart.a0, chart.a1, chart.b0, chart.b1
        size = (a1 - a0) * (b1 - b0) / (cell + web) ** 2 / (
            4.0 if self.pattern == "slot" else 1.0)
        if size > 3 * MOST:
            raise ValueError("about %d cells is more than %d; make them "
                             "larger" % (size, MOST))
        if turned:
            # drawn on a box that covers the face turned either way
            mx, my = (a0 + a1) / 2, (b0 + b1) / 2
            half = math.hypot(a1 - a0, b1 - b0) / 2
            c, s = math.cos(math.radians(angle)), math.sin(
                math.radians(angle))
            drawn = [[(mx + x * c - y * s, my + x * s + y * c)
                      for x, y in poly] for poly in cells(
                          self.pattern, (-half, half, -half, half), cell,
                          web, 0.0, self.seed)]
        else:
            drawn = cells(self.pattern, (a0, a1, b0, b1), cell, web,
                          chart.period, self.seed)
        if self.pattern == "slot" and not corner:
            corner = cell / 2 * 0.999
        laid = _laid(chart, drawn, margin, max(0.1, min(cell, 20.0) / 8),
                     self.partial)
        if not laid:
            raise ValueError("no cell fits inside the margins; make the "
                             "cells or the margin smaller")
        if len(laid) > MOST:
            raise ValueError("%d cells is more than %d; make them larger"
                             % (len(laid), MOST))
        wall = _Wall(body)
        tools = []
        for poly, exact in laid:
            tool = self._tool(chart, wall, poly, exact, web, corner, depth)
            if tool is not None:
                tools.append(tool)
        if not tools:
            raise ValueError("no cell fits on the face")
        return tools

    def _tool(self, chart, wall, poly, exact, web, corner, depth):
        a, b = middle(poly)
        seat = chart.at(a, b)
        if seat is None or chart.narrowed(a, b) < 0.5:
            return None         # up at a ball's pole they would be slivers
        centre, x, n = seat
        y = np.cross(n, x)
        lifted = [chart.at(*p) for p in poly]
        if any(p is None for p in lifted):
            return None
        gone = np.array([p[0] for p in lifted]) - centre
        points = np.stack([gone @ x, gone @ y], axis=1)
        heights = gone @ n
        if area([tuple(p) for p in points]) < 0:
            points, heights = points[::-1], heights[::-1]
        out = chart.radius(a, b)
        if out and float(np.abs(points).max()) > 0.8 * out:
            raise ValueError("the cells are too large for a curve of %.1f "
                             "mm; make them smaller" % out)
        top = float(max(0.0, heights.max())) + 0.3
        if self.mode == "through":
            some = [np.zeros(2)] + list(points[::max(1, len(points) // 6)])
            deep, room = 0.0, 1.0
            through = []
            for q in some:
                hits = wall.hits(centre + x * q[0] * 0.98 + y * q[1] * 0.98
                                 + n * top, -n)
                if len(hits) < 2:
                    continue
                through.append(hits)
            # one that runs down inside a wall standing behind the face, at
            # its edge, says how deep that wall is and not how thick this
            thin = min((h[1] - h[0] for h in through), default=0.0)
            for hits in through:
                if hits[1] - hits[0] > 2.5 * thin + 0.05:
                    continue
                deep = max(deep, hits[1] - top)
                if len(hits) > 2:
                    room = min(room, (hits[2] - hits[1]) / 2)
            if deep <= 0:
                return None
            if out and deep > 0.9 * out:
                raise ValueError("there is no wall behind the face, it is "
                                 "solid: sink the cells to a depth instead")
            bottom = deep + room
        else:
            fall = float(max(0.0, -heights.min()))
            if self.mode == "recess":
                bottom = fall + depth + 0.3
            else:
                bottom, top = fall + 0.3, top + depth
        if self.mode == "recess" and out and depth > 0.9 * out:
            raise ValueError("too deep for a curve of %.1f mm" % out)
        lean = out if out and bottom < 0.98 * out else 0.0

        def place(q, h):
            return centre + x * q[0] + y * q[1] + n * h

        if exact is not None:
            piece = _rounded(exact, corner)
            if piece is None:
                return None
            low = kernel.translate(piece, tuple(map(float, -n * bottom)))
            return kernel.extrude(low, tuple(map(float, n)), top + bottom)
        if self.pattern == "circle":
            return _drilled(place, math.dist(poly[0], poly[24]) / 2, top,
                            bottom, lean)
        return _solid(_corners(points, corner), place, top, bottom, lean)

    def summary(self) -> str:
        return "%s: %s%s of %s, webs %s" % (
            self.name, "%d " % self.count if self.count else "",
            "Voronoi cells" if self.pattern == "voronoi" else
            dict(PATTERNS).get(self.pattern, self.pattern).lower(),
            self.cell, self.web)

    TEXTS = (("cell", "10"), ("web", "2"), ("margin", "4"), ("corner", "0"),
             ("depth", "1"), ("angle", "0"))

    def field_dict(self) -> Dict[str, Any]:
        return {"refs": self.refs.to_list(), "pattern": self.pattern,
                "mode": self.mode, "seed": self.seed,
                "partial": self.partial,
                **{k: getattr(self, k) for k, _d in self.TEXTS}}

    def load_fields(self, data: Dict[str, Any]) -> None:
        self.refs = RefSet.from_list(data.get("refs", []))
        self.pattern = str(data.get("pattern", "hex"))
        self.mode = str(data.get("mode", "through"))
        if self.pattern not in dict(PATTERNS):
            self.pattern = "hex"
        if self.mode not in dict(MODES):
            self.mode = "through"
        self.seed = int(data.get("seed", 1) or 1)
        self.partial = bool(data.get("partial", True))
        for key, default in self.TEXTS:
            setattr(self, key, str(data.get(key, default)))


def _register() -> None:
    from . import features
    features.FEATURE_TYPES.setdefault(FacePatternFeature.type_name,
                                      FacePatternFeature)


_register()
