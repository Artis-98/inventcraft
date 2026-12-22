"""3D Sketch: curves in space, for sweeps, pipes, cables and wires.

A curve is a plain dict, so it is in the file as it reads:

    line      points, bend (a radius at every corner), closed
    spline    points it goes through, closed, smooth (its ends leave
              whatever curve they touch the way that one arrives)
    arc       three points: start, on the way, end
    helix     round an axis from one point: pitch, turns, taper, left
    include   an edge of the part, or a curve of a sketch, as it is
    meet      where two faces or planes cross
    project   a sketch's curve carried along its normal onto a face

A point is ``{"x", "y", "z"}``, expressions, measured from the origin, from
``"from": "last"`` the point before it, or from ``"ref"``, a corner, a
sketch point, a work point or a round edge's centre, which it then follows.

What a build works out is kept in ``solved``: numbers only, so it is in the
file, survives a rebuild elsewhere, and is what is drawn and what a Sweep
runs along.  A solved curve is ``{"id", "of", "kind", ...}``; ``id`` is
steady as long as the curve keeps its corners.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np

from . import kernel
from .features import (BuildContext, Feature, FeatureError, KernelError,
                       pick_frame)

KINDS = {"line": "Line", "spline": "Spline", "arc": "Arc",
         "helix": "Helical Curve", "include": "Included Geometry",
         "meet": "Intersection Curve", "project": "Projected Curve"}
# how many ids one curve may use: a line's legs and its bends
STEP = 1000
TOUCH = 1e-4

Point = Tuple[float, float, float]


# ---------------------------------------------------------------- numbers

def _round(p) -> List[float]:
    return [round(float(c), 9) + 0.0 for c in p]


def edge_of(solved: Dict[str, Any]):
    """The edge a solved curve stands for."""
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeEdge
    from OCP.GC import GC_MakeArcOfCircle
    from OCP.gp import gp_Pnt
    kind = solved["kind"]
    if kind == "line":
        return BRepBuilderAPI_MakeEdge(gp_Pnt(*solved["a"]),
                                       gp_Pnt(*solved["b"])).Edge()
    if kind == "arc":
        made = GC_MakeArcOfCircle(*(gp_Pnt(*solved[k]) for k in "amb"))
        if not made.IsDone():
            raise KernelError("three points in a line make no arc")
        return BRepBuilderAPI_MakeEdge(made.Value()).Edge()
    from OCP.Geom import Geom_BSplineCurve
    from OCP.TColgp import TColgp_Array1OfPnt
    from OCP.TColStd import TColStd_Array1OfInteger, TColStd_Array1OfReal
    poles = TColgp_Array1OfPnt(1, len(solved["poles"]))
    weights = TColStd_Array1OfReal(1, len(solved["poles"]))
    given = solved.get("weights") or [1.0] * len(solved["poles"])
    for i, (p, w) in enumerate(zip(solved["poles"], given), 1):
        poles.SetValue(i, gp_Pnt(*p))
        weights.SetValue(i, w)
    knots = TColStd_Array1OfReal(1, len(solved["knots"]))
    mults = TColStd_Array1OfInteger(1, len(solved["knots"]))
    for i, (u, m) in enumerate(zip(solved["knots"], solved["mults"]), 1):
        knots.SetValue(i, u)
        mults.SetValue(i, m)
    return BRepBuilderAPI_MakeEdge(Geom_BSplineCurve(
        poles, weights, knots, mults, solved["degree"])).Edge()


def solved_of(edge) -> Dict[str, Any]:
    """An edge as numbers: a line and an arc as themselves, anything else
    as its spline, which is exact."""
    from OCP.BRepAdaptor import BRepAdaptor_Curve
    from OCP.BRep import BRep_Tool
    from OCP.Geom import Geom_TrimmedCurve
    from OCP.GeomAbs import GeomAbs_Circle, GeomAbs_Line
    from OCP.GeomConvert import GeomConvert
    from OCP.TopoDS import TopoDS
    e = TopoDS.Edge_s(edge)
    c = BRepAdaptor_Curve(e)
    u, v = c.FirstParameter(), c.LastParameter()

    def at(t):
        p = c.Value(t)
        return _round((p.X(), p.Y(), p.Z()))
    if c.GetType() == GeomAbs_Line:
        return {"kind": "line", "a": at(u), "b": at(v)}
    if c.GetType() == GeomAbs_Circle and v - u < 2 * math.pi - 1e-9:
        return {"kind": "arc", "a": at(u), "m": at((u + v) / 2), "b": at(v)}
    first, last = 0.0, 0.0
    curve = BRep_Tool.Curve_s(e, first, last)
    s = GeomConvert.CurveToBSplineCurve_s(Geom_TrimmedCurve(curve, u, v))
    if s.IsPeriodic():
        s.SetNotPeriodic()
    n = s.NbPoles()
    out = {"kind": "curve", "degree": s.Degree(),
           "poles": [_round((s.Pole(i).X(), s.Pole(i).Y(), s.Pole(i).Z()))
                     for i in range(1, n + 1)],
           "knots": [s.Knot(i) for i in range(1, s.NbKnots() + 1)],
           "mults": [s.Multiplicity(i) for i in range(1, s.NbKnots() + 1)]}
    if s.IsRational():
        out["weights"] = [s.Weight(i) for i in range(1, n + 1)]
    return out


def ends(solved: Dict[str, Any]) -> List[Tuple[Point, Point]]:
    """Where a solved curve starts and stops, and which way it leaves the
    curve there: ((point, outward direction) twice)."""
    from OCP.BRepAdaptor import BRepAdaptor_Curve
    from OCP.gp import gp_Pnt, gp_Vec
    c = BRepAdaptor_Curve(edge_of(solved))
    out = []
    for t, sign in ((c.FirstParameter(), -1.0), (c.LastParameter(), 1.0)):
        p, v = gp_Pnt(), gp_Vec()
        c.D1(t, p, v)
        n = v.Magnitude() or 1.0
        out.append(((p.X(), p.Y(), p.Z()),
                    tuple(sign * a / n for a in (v.X(), v.Y(), v.Z()))))
    return out


def length_of(solved: Dict[str, Any]) -> float:
    from OCP.BRepGProp import BRepGProp
    from OCP.GProp import GProp_GProps
    props = GProp_GProps()
    BRepGProp.LinearProperties_s(edge_of(solved), props)
    return props.Mass()


# ------------------------------------------------------------------ making

def polyline(points: Sequence[Point], bend: float, closed: bool
             ) -> List[Tuple[int, Dict[str, Any]]]:
    """(id, solved) of the legs and bends: a leg is its own number from 1,
    the bend at the end of leg n is 500 + n."""
    pts = [np.array(p, float) for p in points]
    n = len(pts)
    legs = n if closed else n - 1
    for i in range(legs):
        if np.linalg.norm(pts[(i + 1) % n] - pts[i]) < 1e-7:
            raise KernelError("points %d and %d are the same place"
                              % (i + 1, (i + 1) % n + 1))
    unit = [(pts[(i + 1) % n] - pts[i])
            / np.linalg.norm(pts[(i + 1) % n] - pts[i]) for i in range(legs)]
    back = [0.0] * n
    corners = range(n) if closed else range(1, n - 1)
    turns = {}
    for i in corners if bend > 0 else ():
        u, v = unit[(i - 1) % legs], unit[i]
        turn = math.acos(max(-1.0, min(1.0, float(u @ v))))
        if turn < 1e-7:
            continue
        if turn > math.pi - 1e-4:
            raise KernelError("it turns straight back at point %d, where "
                              "nothing can bend" % (i + 1))
        turns[i] = turn
        back[i] = bend * math.tan(turn / 2)
    out = []
    for i in range(legs):
        j = (i + 1) % n
        long = float(np.linalg.norm(pts[j] - pts[i]))
        if long - back[i] - back[j] < -1e-7:
            raise KernelError(
                "between points %d and %d there is %.4g and the bends at "
                "radius %.4g take %.4g: a smaller bend or a longer line"
                % (i + 1, j + 1, long, bend, back[i] + back[j]))
        a = pts[i] + unit[i] * back[i]
        b = pts[j] - unit[i] * back[j]
        if np.linalg.norm(b - a) > 1e-7:
            out.append((i + 1, {"kind": "line", "a": _round(a),
                                "b": _round(b)}))
        if j in turns:
            u, v = unit[i], unit[j]
            c = pts[j] + v * back[j]
            into = (v - u) / np.linalg.norm(v - u)
            centre = pts[j] + into * bend / math.cos(turns[j] / 2)
            out.append((501 + i, {"kind": "arc", "a": _round(b),
                                  "m": _round(centre - into * bend),
                                  "b": _round(c)}))
    return out


def spline(points: Sequence[Point], closed: bool = False,
           start: Optional[Point] = None, stop: Optional[Point] = None):
    """The edge of a smooth curve through the points; ``start`` and
    ``stop`` the ways it leaves and arrives."""
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeEdge
    from OCP.GeomAPI import GeomAPI_Interpolate
    from OCP.TColgp import TColgp_Array1OfVec, TColgp_HArray1OfPnt
    from OCP.TColStd import TColStd_HArray1OfBoolean
    from OCP.gp import gp_Pnt, gp_Vec
    held = TColgp_HArray1OfPnt(1, len(points))
    for i, p in enumerate(points, 1):
        held.SetValue(i, gp_Pnt(*p))
    try:
        fit = GeomAPI_Interpolate(held, closed, 1e-7)
        if not closed and (start or stop):
            n = len(points)
            ways = TColgp_Array1OfVec(1, n)
            flags = TColStd_HArray1OfBoolean(1, n)
            for i in range(1, n + 1):
                ways.SetValue(i, gp_Vec(1, 0, 0))
                flags.SetValue(i, False)
            for i, way in ((1, start), (n, stop)):
                if way:
                    ways.SetValue(i, gp_Vec(*way))
                    flags.SetValue(i, True)
            fit.Load(ways, flags, True)
        fit.Perform()
    except Exception as exc:                                # noqa: BLE001
        raise KernelError("no spline goes through those points") from exc
    if not fit.IsDone():
        raise KernelError("no spline goes through those points")
    return BRepBuilderAPI_MakeEdge(fit.Curve()).Edge()


def _apart(points: Sequence[Point]) -> None:
    for i, (a, b) in enumerate(zip(points, points[1:]), 1):
        if math.dist(a, b) < 1e-7:
            raise KernelError("points %d and %d are the same place"
                              % (i, i + 1))


# ---------------------------------------------------------------- the feature

@dataclass
class Sketch3DFeature(Feature):
    type_name: str = "sketch3d"
    icon: str = "sketch3d"
    name: str = "3D Sketch"
    curves: List[Dict[str, Any]] = field(default_factory=list)
    solved: List[Dict[str, Any]] = field(default_factory=list)

    # -- what it hangs on

    def refs(self):
        for curve in self.curves:
            for point in curve.get("points") or ():
                if isinstance(point.get("ref"), dict):
                    yield point["ref"]
            for key in ("ref", "a", "b", "axis_ref", "face"):
                if isinstance(curve.get(key), dict):
                    yield curve[key]

    def depends_on(self) -> List[int]:
        out = {int(r[k]) for r in self.refs() for k in ("sketch", "sketch3d")
               if k in r}
        return sorted(out - {self.id})

    # -- building

    def _point(self, ctx, point, before, what) -> Point:
        base = (0.0, 0.0, 0.0)
        if isinstance(point.get("ref"), dict):
            base = tuple(pick_frame(ctx, point["ref"], what).origin)
        elif point.get("from") == "last" and before is not None:
            base = before
        return tuple(base[i] + ctx.evaluate(str(point.get(axis) or "0"),
                                            "%s %s" % (what, axis.upper()))
                     for i, axis in enumerate("xyz"))

    def points_of(self, ctx, curve, what) -> List[Point]:
        out: List[Point] = []
        for n, point in enumerate(curve.get("points") or (), 1):
            out.append(self._point(ctx, point, out[-1] if out else None,
                                   "%s point %d" % (what, n)))
        return out

    def _shape(self, ctx, ref, what):
        """A pick as geometry: a face, an edge, a plane as a big face."""
        from .naming import ShapeRef
        if "sketch" in ref and "entity" in ref:
            sketch = ctx.sketches.get(int(ref["sketch"]))
            edge = kernel._sketch_edge(sketch, int(ref["entity"])) \
                if sketch is not None \
                and int(ref["entity"]) in sketch.entities else None
            if edge is None:
                raise FeatureError("%s: the sketch curve it was made from "
                                   "is gone" % what)
            return edge
        if "sketch3d" in ref and "curve" in ref:
            return curve_edge(ctx, ref["sketch3d"], ref["curve"], what)
        if "plane" in ref:
            from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace
            from OCP.gp import gp_Dir, gp_Pln, gp_Pnt
            plane = ctx.planes.get(ref["plane"])
            if plane is None:
                raise FeatureError("%s: plane %s is gone"
                                   % (what, ref["plane"]))
            reach = 1000.0
            if ctx.shape is not None:
                box = kernel.bounding_box(ctx.shape)
                reach += 4 * max(abs(c) for c in box) + 4 * max(
                    abs(c) for c in plane.origin)
            return BRepBuilderAPI_MakeFace(
                gp_Pln(gp_Pnt(*plane.origin), gp_Dir(*plane.normal)),
                -reach, reach, -reach, reach).Face()
        kind = next((k for k in ("face", "edge") if k in ref), None)
        found = ShapeRef.from_dict(ref[kind]).rebind(ctx.shape) \
            if kind and ctx.shape is not None else None
        if found is None:
            raise FeatureError("%s: the %s it was made from is gone"
                               % (what, kind or "geometry"))
        return found

    def _make(self, ctx, curve, what) -> List[Tuple[int, Dict[str, Any]]]:
        kind = curve.get("kind")
        if kind in ("line", "spline", "arc"):
            points = self.points_of(ctx, curve, what)
            closed = bool(curve.get("closed"))
            need = 3 if kind == "arc" or closed else 2
            if len(points) < need:
                raise FeatureError("%s: needs %d points and has %d"
                                   % (what, need, len(points)))
            if kind == "line":
                bend = ctx.evaluate(str(curve.get("bend") or "0"),
                                    "%s bend radius" % what)
                if bend < 0:
                    raise FeatureError("%s: a bend radius below nothing"
                                       % what)
                return polyline(points, bend, closed)
            _apart(points)
            if kind == "arc":
                if len(points) != 3:
                    raise FeatureError("%s: an arc is three points, not %d"
                                       % (what, len(points)))
                made = {"kind": "arc", "a": _round(points[0]),
                        "m": _round(points[1]), "b": _round(points[2])}
                edge_of(made)
                return [(1, made)]
            return [(1, solved_of(spline(points, closed)))]
        if kind == "helix":
            point = (self.points_of(ctx, curve, what) or [None])[0]
            if point is None:
                raise FeatureError("%s: needs the point it starts from"
                                   % what)
            if isinstance(curve.get("axis_ref"), dict):
                frame = pick_frame(ctx, curve["axis_ref"], what)
                origin, way = frame.origin, frame.direction
            else:
                name = str(curve.get("axis") or "Z")
                axis = ctx.axes.get(name)
                if axis is None:
                    raise FeatureError("%s: axis %s is gone" % (what, name))
                origin, way = axis.origin, axis.direction
            if curve.get("flip"):
                way = tuple(-c for c in way)

            def number(key, default):
                return ctx.evaluate(str(curve.get(key) or default),
                                    "%s %s" % (what, key))
            wire = kernel.coil_path(point, origin, way, number("pitch", "10"),
                                    number("turns", "5"),
                                    number("taper", "0"),
                                    bool(curve.get("left")))
            return [(1, solved_of(kernel.edges(wire)[0]))]
        if kind == "include":
            return [(1, solved_of(self._shape(ctx, curve.get("ref") or {},
                                              what)))]
        if kind == "meet":
            from OCP.BRepAlgoAPI import BRepAlgoAPI_Section
            cut = BRepAlgoAPI_Section(
                self._shape(ctx, curve.get("a") or {}, what),
                self._shape(ctx, curve.get("b") or {}, what), False)
            cut.Approximation(True)
            cut.Build()
            found = kernel.edges(cut.Shape()) if cut.IsDone() else []
            if not found:
                raise FeatureError("%s: the two do not cross" % what)
            return _numbered(found)
        if kind == "project":
            from OCP.BRepProj import BRepProj_Projection
            from OCP.gp import gp_Dir
            ref = curve.get("ref") or {}
            sketch = ctx.sketches.get(int(ref.get("sketch", 0)))
            edge = self._shape(ctx, ref, what)
            if sketch is None:
                raise FeatureError("%s: only a 2D sketch's curve can be "
                                   "carried onto a face" % what)
            cast = BRepProj_Projection(
                edge, self._shape(ctx, curve.get("face") or {}, what),
                gp_Dir(*sketch.plane.normal))
            near = []
            while cast.More():
                wire = cast.Current()
                near.append((kernel.distance_to_point(
                    wire, tuple(sketch.plane.origin)), len(near), wire))
                cast.Next()
            if not near:
                raise FeatureError("%s: it misses the face" % what)
            # through a tube it lands twice: the near one, or the far
            near.sort(key=lambda t: t[:2])
            return _numbered(kernel.edges(
                near[-1 if curve.get("far") else 0][2]))
        raise FeatureError("%s: no curve of kind %r" % (what, kind))

    def build(self, ctx: BuildContext) -> None:
        self.number()
        solved: List[Dict[str, Any]] = []
        later = []
        for curve in self.curves:
            what = "%s, %s %d" % (self.name, KINDS.get(
                curve.get("kind"), "curve"), curve["id"])
            try:
                for n, made in self._make(ctx, curve, what):
                    solved.append(dict(made, id=curve["id"] * STEP + n,
                                       of=curve["id"]))
            except KernelError as exc:
                raise FeatureError("%s: %s" % (what, exc)) from exc
            # its own curves are there for the ones after it
            ctx.curves[self.id] = solved
            if curve.get("kind") == "spline" and curve.get("smooth") \
                    and not curve.get("closed"):
                later.append((curve, what))
        for curve, what in later:
            points = self.points_of(ctx, curve, what)
            ways = []
            for p in (points[0], points[-1]):
                ways.append(next(
                    (way for other in solved if other["of"] != curve["id"]
                     for q, way in ends(other) if math.dist(p, q) < TOUCH),
                    None))
            if any(ways):
                edge = spline(points, False, ways[0], ways[1] and tuple(
                    -c for c in ways[1]))
                at = next(i for i, s in enumerate(solved)
                          if s["of"] == curve["id"])
                solved[at] = dict(solved_of(edge), id=solved[at]["id"],
                                  of=curve["id"])
        self.solved = solved
        ctx.curves[self.id] = solved

    def number(self) -> None:
        """Every curve its number, which it keeps."""
        used = {int(c["id"]) for c in self.curves if c.get("id")}
        for curve in self.curves:
            if not curve.get("id"):
                curve["id"] = max(used, default=0) + 1
                used.add(curve["id"])

    # -- the rest

    LENGTHS = ("bend", "pitch")
    NUMBERS = ("turns", "taper")

    def each_text(self, change) -> None:
        """Every expression in it through ``change(text, is a length)``."""
        for curve in self.curves:
            for point in curve.get("points") or ():
                for axis in "xyz":
                    if axis in point:
                        point[axis] = change(str(point[axis]), True)
            for key in self.LENGTHS + self.NUMBERS:
                if key in curve:
                    curve[key] = change(str(curve[key]), key in self.LENGTHS)

    def length(self) -> float:
        return sum(length_of(s) for s in self.solved)

    def summary(self) -> str:
        counts: Dict[str, int] = {}
        for curve in self.curves:
            label = KINDS.get(curve.get("kind"), "curve").lower()
            counts[label] = counts.get(label, 0) + 1
        return "%s: %s" % (self.name, ", ".join(
            "%d %s" % (n, k) for k, n in counts.items()) or "empty")

    def field_dict(self) -> Dict[str, Any]:
        return {"curves": [dict(c) for c in self.curves],
                "solved": [dict(s) for s in self.solved]}

    def load_fields(self, data: Dict[str, Any]) -> None:
        import copy
        self.curves = [copy.deepcopy(c) for c in data.get("curves") or []
                       if isinstance(c, dict)]
        self.solved = [copy.deepcopy(s) for s in data.get("solved") or []
                       if isinstance(s, dict)]


def _numbered(found) -> List[Tuple[int, Dict[str, Any]]]:
    return [(n, solved_of(e)) for n, e in enumerate(found, 1)]


# ------------------------------------------------------- for other features

def curve_edge(ctx, sid, cid, what):
    held = getattr(ctx, "curves", {}).get(int(sid)) or []
    found = next((s for s in held if s["id"] == int(cid)), None)
    if found is None:
        raise FeatureError("%s: a curve of its 3D sketch is gone" % what)
    return edge_of(found)


def path_wire(ctx, sid, what):
    """The whole of a 3D sketch as a path."""
    return kernel.chain_wire([edge_of(s) for s in ctx.curves.get(
        int(sid)) or []])


def frame(ctx, ref: Dict[str, Any], name: str):
    """A pick on a 3D sketch, for the work features: ``{"sketch3d",
    "curve", "end"}`` is the way the curve goes at that end of it, 0 or 1,
    and with ``"point": true`` just the end itself.  No curve: the sketch's
    own start or end, its first curve's or its last's."""
    from . import constraints3d as c3d
    held = getattr(ctx, "curves", {}).get(int(ref["sketch3d"])) or []
    if not ref.get("curve"):
        found = held[-1 if ref.get("end") else 0] if held else None
    else:
        found = next((s for s in held if s["id"] == int(ref["curve"])), None)
    if found is None:
        raise FeatureError("%s: a curve of the 3D sketch it was made from "
                           "is gone" % name)
    at, way = ends(found)[1 if ref.get("end") else 0]
    if ref.get("point"):
        return c3d.Frame(c3d.POINT, at, (0.0, 0.0, 1.0), 0.0, "")
    return c3d.Frame(c3d.AXIS, at, way, 0.0, "")


CURVE_FEATURES = (Sketch3DFeature,)


def _register() -> None:
    from . import features
    for cls in CURVE_FEATURES:
        features.FEATURE_TYPES.setdefault(cls.type_name, cls)


_register()
