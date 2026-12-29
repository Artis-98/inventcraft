"""Looking at a part closely: what is picked, measured and named, and maps
painted over the part.

* ``readout``: one line about whatever is selected, for the status bar,
  with no command started: a face's area, an edge's length, two picks'
  distance, a whole set's total.
* ``named``: a measure that says what it measured: face to face, axis to
  axis, point to plane, and the least and the greatest distance.
* ``filled``: physical properties with something in it, 5 kg of filament
  on a spool, kept as the part's properties "Contents" and "Contents
  Mass".
* ``region`` and ``section``: a flat region's or a cut's area, centroid,
  second moments, principal axes and section moduli.
* maps, each a coloured mesh with a legend: ``draft`` against a pull
  direction, ``zebra`` stripes, ``curvature``, ``thickness`` of the wall.
* ``face_changes``: two revisions' faces matched, which are new, gone or
  the same.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np

from . import kernel

Vec = Tuple[float, float, float]


# ---------------------------------------------------------------- helpers

def _unit(v) -> np.ndarray:
    v = np.asarray(v, dtype=float)
    n = float(np.linalg.norm(v))
    return v / n if n > 1e-12 else v


def _num(v: float, digits: int = 4) -> str:
    if v is None:
        return "-"
    if abs(v) >= 10 ** digits:
        return "%.0f" % v
    text = ("%%.%dg" % (digits + 1)) % v
    return text


def _kind(shape) -> str:
    from OCP.TopAbs import (TopAbs_COMPOUND, TopAbs_EDGE, TopAbs_FACE,
                            TopAbs_SOLID, TopAbs_VERTEX)
    t = shape.ShapeType()
    return {TopAbs_VERTEX: "point", TopAbs_EDGE: "edge",
            TopAbs_FACE: "face", TopAbs_SOLID: "body",
            TopAbs_COMPOUND: "body"}.get(t, "shape")


def _frame(shape):
    from .constraints3d import frame_from_shape
    try:
        return frame_from_shape(shape)
    except Exception:                                   # noqa: BLE001
        return None


def closest(a, b) -> Optional[Tuple[float, Vec, Vec]]:
    from OCP.BRepExtrema import BRepExtrema_DistShapeShape
    try:
        probe = BRepExtrema_DistShapeShape(a, b)
        if not probe.IsDone() or probe.NbSolution() < 1:
            return None
        pa, pb = probe.PointOnShape1(1), probe.PointOnShape2(1)
        return (probe.Value(), (pa.X(), pa.Y(), pa.Z()),
                (pb.X(), pb.Y(), pb.Z()))
    except Exception:                                   # noqa: BLE001
        return None


def samples(shape, count: int = 400) -> np.ndarray:
    """Points on a shape: its corners, points along its curved edges and
    the nodes of its faces' mesh; what a farthest distance is looked for
    in."""
    from OCP.BRepAdaptor import BRepAdaptor_Curve
    from OCP.GeomAbs import GeomAbs_CurveType
    from OCP.TopAbs import TopAbs_EDGE, TopAbs_FACE, TopAbs_VERTEX
    from OCP.TopoDS import TopoDS
    pts: List[Vec] = []
    for v in kernel.explore(shape, TopAbs_VERTEX):
        pts.append(kernel.vertex_point(v))
    for e in kernel.explore(shape, TopAbs_EDGE):
        try:
            c = BRepAdaptor_Curve(TopoDS.Edge_s(e))
            if c.GetType() == GeomAbs_CurveType.GeomAbs_Line:
                continue                # its corners are the furthest of it
            # a round one is followed exactly from the nearest of these
            steps = 8 if c.GetType() == GeomAbs_CurveType.GeomAbs_Circle \
                else 64
            a, b = c.FirstParameter(), c.LastParameter()
            for k in range(1, steps):
                p = c.Value(a + (b - a) * k / steps)
                pts.append((p.X(), p.Y(), p.Z()))
        except Exception:                               # noqa: BLE001
            pass
    if kernel.explore(shape, TopAbs_FACE):
        try:
            nodes = mesh(shape, 0.5).points
            if len(nodes) > count:
                nodes = nodes[np.linspace(0, len(nodes) - 1, count)
                              .astype(int)]
            pts.extend(map(tuple, nodes))
        except Exception:                               # noqa: BLE001
            pass
    if not pts:
        pts.append(tuple(kernel.shape_centre(shape)))
    return np.asarray(pts, dtype=float)


# ------------------------------------------------------------ 49: readout

def describe(shape) -> Tuple[str, List[Tuple[str, float, str]]]:
    """What one pick is, and its own measures: (kind, [(name, value, unit
    kind)]), unit kind "length", "area", "volume" or "point"."""
    from OCP.TopoDS import TopoDS
    from .constraints3d import AXIS
    kind = _kind(shape)
    frame = _frame(shape)
    if kind == "point":
        return "Point", [("at", 0.0, "point")]
    if kind == "edge":
        out = [("Length", kernel.edge_length(TopoDS.Edge_s(shape)), "length")]
        if frame is not None and frame.kind == AXIS and frame.radius > 0:
            out.append(("Diameter", 2.0 * frame.radius, "length"))
            return "Circular edge", out
        return "Edge", out
    if kind == "face":
        out = [("Area", kernel.surface_area(shape), "area")]
        if frame is not None and frame.kind == AXIS and frame.radius > 0:
            out.append(("Diameter", 2.0 * frame.radius, "length"))
            return "Round face", out
        return "Face", out
    if kind == "body":
        return "Body", [("Volume", kernel.volume(shape), "volume")]
    return "Shape", []


def readout(shapes: Sequence[Any], unit: str = "mm") -> str:
    """One line about what is selected, as the status bar shows it with no
    command running: one pick's own measure, two picks' distance (and
    angle), or a set's total length or area."""
    from . import units as unitlib
    shapes = [s for s in shapes if s is not None and not s.IsNull()]
    if not shapes:
        return ""

    def length(v):
        return unitlib.length_text(v, unit, 5)

    def area(v):
        return unitlib.area_text(v, unit, 5)

    if len(shapes) == 1:
        kind, measures = describe(shapes[0])
        parts = []
        for name, value, sort in measures:
            if sort == "point":
                p = kernel.shape_centre(shapes[0])
                parts.append("X %s  Y %s  Z %s" % tuple(
                    unitlib.fmt(unitlib.to_unit(c, unit), 5) for c in p))
            elif sort == "area":
                parts.append("%s %s" % (name, area(value)))
            elif sort == "volume":
                parts.append("%s %s" % (name, unitlib.volume_text(
                    value, unit, 5)))
            else:
                parts.append("%s %s" % (name, length(value)))
        return "%s: %s" % (kind, ", ".join(parts))
    kinds = {_kind(s) for s in shapes}
    if len(shapes) == 2:
        found = named(shapes[0], shapes[1], farthest=False)
        text = "%s: %s" % (found["what"].capitalize(),
                           length(found["distance"]))
        if found.get("angle") is not None:
            text += ", angle %s°" % unitlib.fmt(found["angle"], 4)
        return text
    if kinds == {"edge"}:
        from OCP.TopoDS import TopoDS
        total = sum(kernel.edge_length(TopoDS.Edge_s(s)) for s in shapes)
        return "%d edges: total length %s" % (len(shapes), length(total))
    if kinds == {"face"}:
        total = sum(kernel.surface_area(s) for s in shapes)
        return "%d faces: total area %s" % (len(shapes), area(total))
    return "%d selected" % len(shapes)


# -------------------------------------------------------- 50: named measure

def _what(shape) -> Tuple[str, Any]:
    """plane, axis, point, or the plain kind, and the frame."""
    from .constraints3d import AXIS, CIRCLE, PLANE, POINT
    kind = _kind(shape)
    frame = _frame(shape)
    if kind == "point":
        return "point", frame
    if frame is not None:
        if frame.kind == PLANE and kind == "face":
            return "plane", frame
        if frame.kind in (AXIS, CIRCLE):
            return "axis", frame
    return kind, frame


def _axis_gap(fa, fb) -> Tuple[float, bool]:
    """Distance between two axes, and whether they are parallel."""
    oa, da = np.asarray(fa.origin, float), _unit(fa.direction)
    ob, db = np.asarray(fb.origin, float), _unit(fb.direction)
    cross = np.cross(da, db)
    w = ob - oa
    if np.linalg.norm(cross) < 1e-9:
        return float(np.linalg.norm(w - np.dot(w, da) * da)), True
    return float(abs(np.dot(w, _unit(cross)))), False


def _rims(shape) -> List[Tuple[Any, Any, float]]:
    """(centre, direction, radius) of the whole circles round a shape."""
    from OCP.BRepAdaptor import BRepAdaptor_Curve
    from OCP.GeomAbs import GeomAbs_CurveType
    from OCP.TopAbs import TopAbs_EDGE
    from OCP.TopoDS import TopoDS
    out = []
    for edge in kernel.explore(shape, TopAbs_EDGE):
        try:
            curve = BRepAdaptor_Curve(TopoDS.Edge_s(edge))
            if curve.GetType() != GeomAbs_CurveType.GeomAbs_Circle or \
                    curve.LastParameter() - curve.FirstParameter() \
                    < 2.0 * math.pi - 1e-9:
                continue
            c = curve.Circle()
            at, way = c.Location(), c.Axis().Direction()
            out.append((np.array([at.X(), at.Y(), at.Z()]),
                        np.array([way.X(), way.Y(), way.Z()]), c.Radius()))
        except Exception:                               # noqa: BLE001
            continue
    return out


def _whole_balls(shape) -> List[Tuple[Any, Any, float]]:
    """(centre, None, radius) of the faces that go all round a ball."""
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.GeomAbs import GeomAbs_SurfaceType
    from OCP.TopAbs import TopAbs_FACE
    from OCP.TopoDS import TopoDS
    out = []
    for face in kernel.explore(shape, TopAbs_FACE):
        skin = BRepAdaptor_Surface(TopoDS.Face_s(face))
        if skin.GetType() != GeomAbs_SurfaceType.GeomAbs_Sphere:
            continue
        ball = skin.Sphere()
        if abs(kernel.surface_area(face) / (
                4.0 * math.pi * ball.Radius() ** 2) - 1.0) < 1e-6:
            at = ball.Location()
            out.append((np.array([at.X(), at.Y(), at.Z()]), None,
                        ball.Radius()))
    return out


def _arcs(shape) -> List[Tuple[Any, Any, float, Any]]:
    """(centre, direction, radius, how far round) of the round edges, that
    last a pair of a direction to start from and an angle, None for a whole
    circle."""
    from OCP.BRepAdaptor import BRepAdaptor_Curve
    from OCP.GeomAbs import GeomAbs_CurveType
    from OCP.TopAbs import TopAbs_EDGE
    from OCP.TopoDS import TopoDS
    out = []
    for edge in kernel.explore(shape, TopAbs_EDGE):
        curve = BRepAdaptor_Curve(TopoDS.Edge_s(edge))
        if curve.GetType() != GeomAbs_CurveType.GeomAbs_Circle:
            continue
        c = curve.Circle()
        at, way = c.Location(), c.Axis().Direction()
        centre = np.array([at.X(), at.Y(), at.Z()])
        turn = curve.LastParameter() - curve.FirstParameter()
        first = curve.Value(curve.FirstParameter())
        out.append((centre, np.array([way.X(), way.Y(), way.Z()]),
                    c.Radius(), None if turn > 2.0 * math.pi - 1e-9 else (
                        np.array([first.X(), first.Y(), first.Z()])
                        - centre, turn)))
    return out


def _on_arc(arc, point) -> bool:
    centre, way, _radius, part = arc
    if part is None:
        return True
    start, turn = part
    off = point - centre
    angle = math.atan2(float(np.dot(np.cross(start, off), way)),
                       float(np.dot(start, off))) % (2.0 * math.pi)
    return angle <= turn + 1e-9


def _farther(a, b, p, q):
    """The two points tried that lie the furthest apart, moved on along
    the round edges and balls they are on or near to where the distance is
    truly the greatest: (distance, point, point)."""
    p, q = np.asarray(p, float), np.asarray(q, float)
    best = float(np.linalg.norm(p - q))
    rounds = [_arcs(s) + [ball + (None,) for ball in _whole_balls(s)]
              for s in (a, b)]
    for _ in range(50):
        was = best
        for arc in rounds[1]:
            spot = _across(arc[:3], p)
            far = float(np.linalg.norm(p - spot))
            if far > best and _on_arc(arc, spot):
                best, q = far, spot
        for arc in rounds[0]:
            spot = _across(arc[:3], q)
            far = float(np.linalg.norm(q - spot))
            if far > best and _on_arc(arc, spot):
                best, p = far, spot
        if best - was < 1e-10:
            break
    return best, p, q


def _across(rim, point):
    """The point of a circle, or of a ball, the furthest from another
    point."""
    centre, way, radius = rim
    off = point - centre
    if way is None:                     # a ball
        way = np.array([0.0, 0.0, 1.0])
    else:
        off = off - np.dot(off, way) * way
    size = float(np.linalg.norm(off))
    if size < 1e-9:                     # over the middle: any will do
        off = np.cross(way, [1.0, 0.0, 0.0] if abs(way[0]) < 0.9
                       else [0.0, 1.0, 0.0])
        size = float(np.linalg.norm(off))
    return centre - off * (radius / size)


def _farthest_round(a, b, most: int = 6):
    """The greatest distance between the circles of two shapes, exactly:
    the points tried along them stop a little short of it."""
    best = None
    for ra in _rims(a)[:most]:
        for rb in _rims(b)[:most]:
            p = _across(ra, rb[0])
            for _ in range(50):
                q = _across(rb, p)
                step, p = p, _across(ra, q)
                if np.linalg.norm(step - p) < 1e-9:
                    break
            d = float(np.linalg.norm(p - q))
            if best is None or d > best[0]:
                best = (d, p, q)
    return best


def named(a, b, farthest: bool = True) -> Dict[str, Any]:
    """Two picks measured, saying what was measured: face to face, axis to
    axis, point to plane...; the least distance, and with ``farthest`` the
    greatest too, each with the points it runs between."""
    ka, fa = _what(a)
    kb, fb = _what(b)
    out: Dict[str, Any] = {"what": "%s to %s" % (ka, kb),
                           "a": ka, "b": kb}
    near = closest(a, b)
    if near is not None:
        out["distance"] = near[0]
        out["min"] = {"distance": near[0], "from": near[1], "to": near[2]}
    else:
        out["distance"] = float("nan")
    if ka == kb == "plane":
        da, db = _unit(fa.direction), _unit(fb.direction)
        if abs(abs(float(np.dot(da, db))) - 1.0) < 1e-6:
            gap = abs(float(np.dot(np.asarray(fb.origin) -
                                   np.asarray(fa.origin), da)))
            out["what"] = "face to face"
            out["parallel"] = True
            out["gap"] = gap
        else:
            out["what"] = "face to face, at an angle"
            out["angle"] = math.degrees(math.acos(max(-1.0, min(
                1.0, abs(float(np.dot(da, db)))))))
    elif ka == kb == "axis":
        gap, parallel = _axis_gap(fa, fb)
        out["what"] = "axis to axis"
        out["axis_distance"] = gap
        out["parallel"] = parallel
        if not parallel:
            out["angle"] = math.degrees(math.acos(min(1.0, abs(float(
                np.dot(_unit(fa.direction), _unit(fb.direction)))))))
    elif {ka, kb} == {"point", "plane"}:
        pf = fa if ka == "plane" else fb
        pt = kernel.shape_centre(b if ka == "plane" else a)
        out["what"] = "point to plane"
        out["gap"] = abs(float(np.dot(np.asarray(pt) - np.asarray(
            pf.origin), _unit(pf.direction))))
    elif {ka, kb} == {"point", "axis"}:
        af = fa if ka == "axis" else fb
        pt = np.asarray(kernel.shape_centre(b if ka == "axis" else a))
        d = _unit(af.direction)
        w = pt - np.asarray(af.origin)
        out["what"] = "point to axis"
        out["gap"] = float(np.linalg.norm(w - np.dot(w, d) * d))
    elif {ka, kb} == {"axis", "plane"}:
        af = fa if ka == "axis" else fb
        pf = fb if ka == "axis" else fa
        d, n = _unit(af.direction), _unit(pf.direction)
        if abs(float(np.dot(d, n))) < 1e-6:
            out["what"] = "axis to plane"
            out["gap"] = abs(float(np.dot(np.asarray(af.origin) -
                                          np.asarray(pf.origin), n)))
            out["parallel"] = True
        else:
            out["what"] = "axis through plane"
            out["angle"] = 90.0 - math.degrees(math.acos(min(
                1.0, abs(float(np.dot(d, n))))))
    elif ka == kb == "point":
        out["what"] = "point to point"
    if farthest:
        pa, pb = samples(a), samples(b)
        far, p, q = -1.0, pa[0], pb[0]
        for k in range(0, len(pa), 256):        # a few at a time, for room
            d = np.linalg.norm(pa[k:k + 256, None, :] - pb[None, :, :],
                               axis=2)
            i, j = np.unravel_index(int(np.argmax(d)), d.shape)
            if d[i, j] > far:
                far, p, q = float(d[i, j]), pa[k + i], pb[j]
        try:
            far, p, q = _farther(a, b, p, q)
        except Exception:                               # noqa: BLE001
            pass
        out["max"] = {"distance": float(far),
                      "from": tuple(map(float, p)), "to": tuple(map(float, q))}
        round_ = _farthest_round(a, b)
        if round_ is not None and round_[0] > out["max"]["distance"]:
            out["max"] = {"distance": round_[0], "from": tuple(round_[1]),
                          "to": tuple(round_[2])}
    return out


def named_lines(found: Dict[str, Any], unit: str = "mm") -> List[str]:
    from . import units as unitlib

    def length(v):
        return unitlib.length_text(v, unit, 6)
    out = ["%s" % found["what"].capitalize()]
    if "gap" in found:
        out.append("    Gap      %s" % length(found["gap"]))
    if "axis_distance" in found:
        out.append("    Between the axes %s%s" % (
            length(found["axis_distance"]),
            "" if found.get("parallel") else " (they cross at an angle)"))
    if "min" in found:
        out.append("    Minimum  %s" % length(found["min"]["distance"]))
    if "max" in found:
        out.append("    Maximum  %s" % length(found["max"]["distance"]))
    if found.get("angle") is not None:
        out.append("    Angle    %s deg" % unitlib.fmt(found["angle"], 4))
    return out


# -------------------------------------------------- 52: filled properties

CONTENTS = "Contents"
CONTENTS_MASS = "Contents Mass"
CONTENTS_CENTRE = "Contents Centre"


def grams(text: Any) -> Optional[float]:
    """A mass as typed: "5 kg", "750 g", "1.2kg", "2 lb"; a bare number is
    grams. None when it says nothing."""
    if text is None:
        return None
    if isinstance(text, (int, float)):
        return float(text)
    m = re.match(r"\s*([-+]?\d+(?:[.,]\d+)?)\s*([a-zA-Z]*)\s*$", str(text))
    if not m:
        return None
    value = float(m.group(1).replace(",", "."))
    unit = m.group(2).lower()
    scale = {"": 1.0, "g": 1.0, "kg": 1000.0, "mg": 0.001, "t": 1e6,
             "lb": 453.59237, "lbs": 453.59237, "oz": 28.349523125}
    if unit not in scale:
        return None
    return value * scale[unit]


def contents(doc) -> Optional[Tuple[str, float, Optional[Vec]]]:
    """What is in the part, as its properties say: (name, grams, centre
    or None for the part's own centre)."""
    props = getattr(doc, "properties", None) or {}
    g = grams(props.get(CONTENTS_MASS))
    if not g:
        return None
    centre = None
    text = props.get(CONTENTS_CENTRE, "")
    if text:
        try:
            values = [float(v) for v in re.split(r"[,\s;]+", str(text).strip())
                      if v]
            if len(values) == 3:
                centre = tuple(values)
        except ValueError:
            centre = None
    return (str(props.get(CONTENTS, "") or "Contents"), g, centre)


def set_contents(doc, name: str, mass: Any,
                 centre: Optional[Sequence[float]] = None) -> None:
    """Fill the part: ``mass`` as typed ("5 kg"), nothing or 0 empties it."""
    props = doc.properties
    g = grams(mass)
    if not g:
        for key in (CONTENTS, CONTENTS_MASS, CONTENTS_CENTRE):
            props.pop(key, None)
        return
    props[CONTENTS] = name or "Contents"
    props[CONTENTS_MASS] = str(mass) if not isinstance(
        mass, (int, float)) else "%g g" % mass
    if centre is not None:
        props[CONTENTS_CENTRE] = "%g, %g, %g" % tuple(centre)
    else:
        props.pop(CONTENTS_CENTRE, None)


def filled(doc, props: Dict[str, Any]) -> Dict[str, Any]:
    """Physical properties with the contents in: ``mass_g`` and
    ``centre`` become the filled ones, the empty ones kept beside them."""
    held = contents(doc)
    if not held or not props or "mass_g" not in props:
        return props
    name, g, centre = held
    out = dict(props)
    empty, c0 = float(props["mass_g"]), props.get("centre") or (0, 0, 0)
    at = centre if centre is not None else c0
    total = empty + g
    out["empty_mass_g"] = empty
    out["empty_centre"] = tuple(c0)
    out["contents"] = name
    out["contents_g"] = g
    out["mass_g"] = total
    out["centre"] = tuple((empty * c0[k] + g * at[k]) / total
                          for k in range(3)) if total else tuple(c0)
    return out


# ---------------------------------------- 53: region and section properties

@dataclass
class SectionProperties:
    area: float = 0.0
    perimeter: float = 0.0
    centroid: Vec = (0.0, 0.0, 0.0)
    normal: Vec = (0.0, 0.0, 1.0)
    u: Vec = (1.0, 0.0, 0.0)            # the in-plane axes Iuu, Ivv are about
    v: Vec = (0.0, 1.0, 0.0)
    iuu: float = 0.0                    # mm4, about the centroid
    ivv: float = 0.0
    iuv: float = 0.0
    i1: float = 0.0                     # principal
    i2: float = 0.0
    angle: float = 0.0                  # degrees from u to the first
    polar: float = 0.0
    zu: float = 0.0                     # section moduli, mm3
    zv: float = 0.0
    ru: float = 0.0                     # radii of gyration
    rv: float = 0.0
    pieces: int = 0

    def to_dict(self) -> Dict[str, Any]:
        return {k: (list(v) if isinstance(v, tuple) else v)
                for k, v in self.__dict__.items()}

    def lines(self, unit: str = "mm") -> List[str]:
        return [
            "Area            %s mm2" % _num(self.area, 6),
            "Perimeter       %s mm" % _num(self.perimeter, 6),
            "Centroid        %s, %s, %s" % tuple(_num(c, 6)
                                                for c in self.centroid),
            "Iu, Iv          %s, %s mm4" % (_num(self.iuu, 6),
                                            _num(self.ivv, 6)),
            "Iuv             %s mm4" % _num(self.iuv, 6),
            "Principal I1, I2 %s, %s mm4 at %s deg" % (
                _num(self.i1, 6), _num(self.i2, 6), _num(self.angle, 4)),
            "Polar J         %s mm4" % _num(self.polar, 6),
            "Section modulus Zu %s, Zv %s mm3" % (_num(self.zu, 6),
                                                  _num(self.zv, 6)),
            "Radius of gyration ru %s, rv %s mm" % (_num(self.ru, 5),
                                                    _num(self.rv, 5)),
        ]


def _plane_axes(normal) -> Tuple[np.ndarray, np.ndarray]:
    n = _unit(normal)
    ref = np.array([1.0, 0.0, 0.0]) if abs(n[0]) < 0.9 \
        else np.array([0.0, 1.0, 0.0])
    if abs(n[2]) < 0.9 and abs(n[0]) < 0.9:
        ref = np.array([1.0, 0.0, 0.0])
    u = _unit(ref - np.dot(ref, n) * n)
    return u, np.cross(n, u)


def region(faces: Sequence[Any], normal: Optional[Sequence[float]] = None,
           u_axis: Optional[Sequence[float]] = None) -> SectionProperties:
    """A flat region's properties: one face or several in one plane (a
    sketch's region, a cut through a part)."""
    from OCP.BRepGProp import BRepGProp
    from OCP.GProp import GProp_GProps
    from OCP.TopAbs import TopAbs_EDGE
    faces = [f for f in faces if f is not None and not f.IsNull()]
    if not faces:
        raise ValueError("no region to measure")
    if normal is None:
        normal = kernel.face_normal(faces[0])
        if normal is None:
            raise ValueError("region properties are for flat regions")
    n = _unit(normal)
    if u_axis is not None:
        u = _unit(np.asarray(u_axis, float) - np.dot(u_axis, n) * n)
        v = np.cross(n, u)
    else:
        u, v = _plane_axes(n)
    total = GProp_GProps()
    perimeter = 0.0
    for f in faces:
        g = GProp_GProps()
        BRepGProp.SurfaceProperties_s(f, g)
        total.Add(g)
        for e in kernel.explore(f, TopAbs_EDGE):
            perimeter += kernel.edge_length(e)
    area = total.Mass()
    c = total.CentreOfMass()
    centroid = np.array([c.X(), c.Y(), c.Z()])
    m = total.MatrixOfInertia()
    inertia = np.array([[m.Value(i, j) for j in (1, 2, 3)]
                        for i in (1, 2, 3)])
    # the second moment tensor S = integral of r r^T: I = tr(S) - S
    s = np.trace(inertia) / 2.0 * np.eye(3) - inertia
    iuu = float(v @ s @ v)              # about u: the spread along v
    ivv = float(u @ s @ u)
    iuv = float(u @ s @ v)
    mean, half = (iuu + ivv) / 2.0, math.hypot((iuu - ivv) / 2.0, iuv)
    angle = 0.5 * math.degrees(math.atan2(-2.0 * iuv, iuu - ivv))
    # how far the region reaches from its centroid, for the moduli
    pts = np.concatenate([samples(f, 200) for f in faces])
    rel = pts - centroid
    cu = float(np.max(np.abs(rel @ v))) if len(rel) else 0.0
    cv = float(np.max(np.abs(rel @ u))) if len(rel) else 0.0
    return SectionProperties(
        area=area, perimeter=perimeter, centroid=tuple(centroid),
        normal=tuple(n), u=tuple(u), v=tuple(v), iuu=iuu, ivv=ivv,
        iuv=iuv, i1=mean + half, i2=mean - half, angle=angle,
        polar=iuu + ivv, zu=iuu / cu if cu > 1e-9 else 0.0,
        zv=ivv / cv if cv > 1e-9 else 0.0,
        ru=math.sqrt(iuu / area) if area > 0 else 0.0,
        rv=math.sqrt(ivv / area) if area > 0 else 0.0, pieces=len(faces))


def section_faces(shape, origin: Sequence[float],
                  normal: Sequence[float]) -> List[Any]:
    """Where a plane cuts a solid: the faces of the cut."""
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Common
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace
    from OCP.gp import gp_Pln
    box = kernel.bounding_box(shape)
    reach = 2.0 * math.dist(box[:3], box[3:]) + 10.0
    plane = gp_Pln(kernel.pnt(origin), kernel.direction(normal))
    face = BRepBuilderAPI_MakeFace(plane, -reach, reach, -reach,
                                   reach).Face()
    common = BRepAlgoAPI_Common(shape, face)
    common.Build()
    if not common.IsDone():
        return []
    return list(kernel.faces(common.Shape()))


def section(shape, origin: Sequence[float], normal: Sequence[float],
            u_axis: Optional[Sequence[float]] = None) -> SectionProperties:
    """The properties of the cut a plane makes through a solid: a beam's
    cross section, a shaft's."""
    faces = section_faces(shape, origin, normal)
    if not faces:
        raise ValueError("the plane does not cut the part")
    return region(faces, normal, u_axis)


# ------------------------------------------------------------------ maps

@dataclass
class Mesh:
    """A part as triangles with what is known at each node."""
    points: np.ndarray                  # (n, 3)
    triangles: np.ndarray               # (m, 3) node indices
    normals: np.ndarray                 # (n, 3) outward, from the surface
    curvature: np.ndarray               # (n,) mean, 1/mm, + convex
    gaussian: np.ndarray                # (n,)
    face: np.ndarray                    # (n,) which face each node is on
    faces: list = field(default_factory=list)


def mesh(shape, deflection: float = 0.2, angle: float = 0.35) -> Mesh:
    """The part meshed, each node with its surface's true normal and
    curvature (not the triangles': a zebra drawn from those shows the
    mesh, not the surface)."""
    from OCP.BRep import BRep_Tool
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.BRepBuilderAPI import BRepBuilderAPI_Copy
    from OCP.BRepLProp import BRepLProp_SLProps
    from OCP.BRepMesh import BRepMesh_IncrementalMesh
    from OCP.TopAbs import TopAbs_REVERSED
    from OCP.TopLoc import TopLoc_Location
    from OCP.TopoDS import TopoDS

    work = BRepBuilderAPI_Copy(shape, True, False).Shape()
    BRepMesh_IncrementalMesh(work, max(deflection, 1e-3), False, angle, True)
    pts, nrm, cur, gau, which, tris, faces = [], [], [], [], [], [], []
    base = 0
    for face in kernel.faces(work):
        f = TopoDS.Face_s(face)
        loc = TopLoc_Location()
        net = BRep_Tool.Triangulation_s(f, loc)
        if net is None or not net.NbTriangles():
            continue
        move = loc.Transformation()
        flip = f.Orientation() == TopAbs_REVERSED
        surface = BRepAdaptor_Surface(f)
        probe = BRepLProp_SLProps(surface, 2, 1e-6)
        count = net.NbNodes()
        for i in range(1, count + 1):
            p = net.Node(i).Transformed(move)
            pts.append((p.X(), p.Y(), p.Z()))
            n, h, k = (0.0, 0.0, 1.0), 0.0, 0.0
            try:
                if net.HasUVNodes():
                    uv = net.UVNode(i)
                    probe.SetParameters(uv.X(), uv.Y())
                    if probe.IsNormalDefined():
                        d = probe.Normal()
                        n = (d.X(), d.Y(), d.Z())
                    if probe.IsCurvatureDefined():
                        h = probe.MeanCurvature()
                        k = probe.GaussianCurvature()
            except Exception:                           # noqa: BLE001
                pass
            if flip:
                n = (-n[0], -n[1], -n[2])
                h = -h
            nrm.append(n)
            # OCCT's mean curvature is positive bending towards its
            # normal: the outside of a ball reads negative; turn it so
            # convex is positive
            cur.append(-h)
            gau.append(k)
            which.append(len(faces))
        t = np.array([net.Triangle(i).Get()
                      for i in range(1, net.NbTriangles() + 1)],
                     dtype=np.int64) - 1 + base
        if flip:
            t = t[:, ::-1]
        tris.append(t)
        faces.append(f)
        base += count
    if not tris:
        raise ValueError("the part has no faces")
    return Mesh(np.asarray(pts, float), np.concatenate(tris),
                np.asarray(nrm, float), np.asarray(cur, float),
                np.asarray(gau, float), np.asarray(which), faces)


@dataclass
class Map:
    """An analysis painted on the part: a colour per node, a legend, and
    what it found in words."""
    kind: str
    mesh: Mesh
    values: np.ndarray
    colours: np.ndarray                 # (n, 3) 0..1
    legend: List[Tuple[str, Tuple[float, float, float]]]
    summary: Dict[str, Any] = field(default_factory=dict)

    def lines(self) -> List[str]:
        return [str(v) for v in self.summary.get("lines", [])]


def ramp(t: np.ndarray) -> np.ndarray:
    """0 to 1 as blue, cyan, green, yellow, red."""
    t = np.clip(np.asarray(t, float), 0.0, 1.0)
    stops = np.array([[0.13, 0.33, 0.9], [0.1, 0.75, 0.9], [0.2, 0.75, 0.3],
                      [0.95, 0.85, 0.15], [0.9, 0.2, 0.15]])
    x = t * (len(stops) - 1)
    i = np.minimum(x.astype(int), len(stops) - 2)
    f = (x - i)[:, None]
    return stops[i] * (1 - f) + stops[i + 1] * f


GOOD = (0.22, 0.72, 0.3)
BAD = (0.9, 0.2, 0.15)
WARN = (0.95, 0.78, 0.15)
UNDER = (0.25, 0.4, 0.9)


def draft(shape, pull: Sequence[float] = (0.0, 0.0, 1.0),
          minimum: float = 1.0, m: Optional[Mesh] = None) -> Map:
    """Draft against a pull direction: green where a face leans out of the
    mould by ``minimum`` degrees or more, yellow under that (a wall that
    will drag), blue where it leans the other way (an undercut on this
    side of the parting), grey where it faces the pull (a floor or a top).
    """
    m = m or mesh(shape)
    p = _unit(pull)
    angle = np.degrees(np.arcsin(np.clip(m.normals @ p, -1.0, 1.0)))
    colours = np.empty((len(angle), 3))
    flat = np.abs(angle) >= 89.5
    good = (angle >= minimum) & ~flat
    weak = (np.abs(angle) < minimum)
    under = (angle <= -minimum) & ~flat
    colours[:] = (0.75, 0.75, 0.75)
    colours[good] = GOOD
    colours[weak] = WARN
    colours[under] = UNDER
    faces_weak = sorted({int(m.face[i]) for i in np.nonzero(weak)[0]})
    faces_under = sorted({int(m.face[i]) for i in np.nonzero(under)[0]})
    lines = ["Pull %s, at least %s deg" % (tuple(round(float(c), 3) for c in p),
                                           _num(minimum))]
    lines.append("%d face(s) with too little draft" % len(faces_weak))
    lines.append("%d face(s) leaning the wrong way" % len(faces_under))
    return Map("draft", m, angle, colours,
               [(">= %s deg" % _num(minimum), GOOD),
                ("under %s deg" % _num(minimum), WARN),
                ("undercut", UNDER), ("faces the pull", (0.75, 0.75, 0.75))],
               {"weak_faces": faces_weak, "undercut_faces": faces_under,
                "lines": lines})


def zebra(shape, view: Sequence[float] = (0.0, -1.0, 0.0),
          stripes: int = 14, m: Optional[Mesh] = None,
          up: Optional[Sequence[float]] = None) -> Map:
    """Zebra stripes: a room of light bars reflected in the surface. Where
    the stripes run on unbroken from face to face the surfaces are
    smooth; a kink is a crease in tangency, a jump is an edge."""
    m = m or mesh(shape, 0.08, 0.2)
    d = _unit(view)
    n = m.normals
    r = d[None, :] - 2.0 * (n @ d)[:, None] * n
    # the bars run across the screen: their spread is along the view's up
    if up is not None:
        up = _unit(np.asarray(up, float) - np.dot(up, d) * d)
    else:
        up = np.array([0.0, 0.0, 1.0]) if abs(d[2]) < 0.9 \
            else np.array([1.0, 0.0, 0.0])
        up = _unit(up - np.dot(up, d) * d)
    def stripe(normals):
        rr = d[None, :] - 2.0 * (normals @ d)[:, None] * normals
        return np.arcsin(np.clip(rr @ up, -1.0, 1.0)) / math.pi + 0.5

    # each triangle is drawn one colour, so the ones a stripe's edge runs
    # through are split, twice, to keep the edge from stepping
    for _round in range(2):
        m = _split_across(m, np.floor(stripe(m.normals) * stripes))
    t = stripe(m.normals)
    band = np.floor(t * stripes).astype(int) % 2
    colours = np.where(band[:, None] == 0, 0.08, 0.96) * np.ones((1, 3))
    return Map("zebra", m, t, colours,
               [("stripes", (0.08, 0.08, 0.08)), ("", (0.96, 0.96, 0.96))],
               {"lines": ["Stripes reflected from %s." % _seen_from(d),
                          "Smooth where the stripes run on across an edge; "
                          "a kink or a jump in them is a crease.",
                          "Turn the view and run it again to see other "
                          "faces."]})


def _seen_from(d) -> str:
    """Which way a direction looks, in words: "the front", "above and to
    the right", for a person rather than a vector."""
    d = np.asarray(d, float)
    n = np.linalg.norm(d)
    if n < 1e-12:
        return "the view"
    d = -d / n                      # from the eye's side
    words = []
    for k, (pos, neg) in enumerate((("the right", "the left"),
                                    ("behind", "the front"),
                                    ("above", "below"))):
        if abs(d[k]) > 0.38:
            words.append(pos if d[k] > 0 else neg)
    if not words:
        return "the view"
    if len(words) == 1:
        return words[0]
    return ", ".join(words[:-1]) + " and " + words[-1]


def _split_across(m: Mesh, band: np.ndarray, limit: int = 120000) -> Mesh:
    """The triangles whose corners lie in different bands, each split in
    four at its edges' middles (normals averaged and made unit again);
    the rest as they were."""
    tris = m.triangles
    mixed = (band[tris[:, 0]] != band[tris[:, 1]]) | \
        (band[tris[:, 1]] != band[tris[:, 2]])
    if not np.any(mixed) or len(tris) + 3 * int(np.sum(mixed)) > limit:
        return m
    pts, nrm = list(m.points), list(m.normals)
    cur, gau, face = list(m.curvature), list(m.gaussian), list(m.face)
    middle: Dict[Tuple[int, int], int] = {}

    def mid(a: int, b: int) -> int:
        key = (a, b) if a < b else (b, a)
        if key not in middle:
            middle[key] = len(pts)
            pts.append((m.points[a] + m.points[b]) / 2.0)
            n = m.normals[a] + m.normals[b]
            nrm.append(n / (np.linalg.norm(n) or 1.0))
            cur.append((m.curvature[a] + m.curvature[b]) / 2.0)
            gau.append((m.gaussian[a] + m.gaussian[b]) / 2.0)
            face.append(m.face[a])
        return middle[key]

    out = [t for t in tris[~mixed]]
    for a, b, c in tris[mixed]:
        ab, bc, ca = mid(a, b), mid(b, c), mid(c, a)
        out += [(a, ab, ca), (ab, b, bc), (ca, bc, c), (ab, bc, ca)]
    return Mesh(np.asarray(pts, float), np.asarray(out, dtype=np.int64),
                np.asarray(nrm, float), np.asarray(cur, float),
                np.asarray(gau, float), np.asarray(face), m.faces)


def curvature(shape, kind: str = "mean", m: Optional[Mesh] = None) -> Map:
    """Curvature: red the tightest convex, blue the tightest concave,
    green flat. ``kind`` mean or gaussian."""
    m = m or mesh(shape, 0.1, 0.25)
    values = m.curvature if kind == "mean" else m.gaussian
    top = float(np.percentile(np.abs(values), 98)) if len(values) else 0.0
    top = top if top > 1e-9 else 1.0
    colours = ramp(0.5 + 0.5 * np.clip(values / top, -1.0, 1.0))
    curved = np.abs(m.curvature) > 1e-6
    tight = float(np.max(np.abs(m.curvature))) if len(values) else 0.0
    lines = ["%s curvature" % kind.capitalize()]
    if tight > 1e-9:
        lines.append("Tightest radius %s mm" % _num(1.0 / tight))
    lines.append("%d%% of the surface is curved" % round(
        100.0 * float(np.mean(curved)) if len(values) else 0.0))
    radius = ("R %s" % _num(1.0 / top)) if kind == "mean" else _num(top)
    return Map("curvature", m, values, colours,
               [("convex, %s" % radius, tuple(ramp(np.array([1.0]))[0])),
                ("flat", tuple(ramp(np.array([0.5]))[0])),
                ("concave, %s" % radius, tuple(ramp(np.array([0.0]))[0]))],
               {"tightest_radius": (1.0 / tight) if tight > 1e-9 else None,
                "lines": lines})


def thickness(shape, minimum: float = 1.2, maximum: float = 0.0,
              m: Optional[Mesh] = None, limit: int = 2500) -> Map:
    """Wall thickness: from each point of the surface straight in, how far
    to the far side. Red under ``minimum``, then a scale up to
    ``maximum`` (the thickest found when 0)."""
    m = m or mesh(shape, 0.6, 0.5)
    n = len(m.points)
    pick = np.arange(n) if n <= limit else np.linspace(
        0, n - 1, limit).astype(int)
    got = np.full(n, np.nan)
    # A flat face may have vertices only at its corners. At a corner
    # a normal ray can run down an adjoining wall. Sample inside an
    # incident triangle as well, never across a hole in the face.
    origins = m.points.copy()
    if m.faces:
        flat = np.array([kernel.face_normal(f) is not None for f in m.faces])
        triangles = m.triangles[flat[m.face[m.triangles[:, 0]]]]
        if len(triangles):
            points = m.points[triangles]
            area = np.linalg.norm(np.cross(points[:, 1] - points[:, 0],
                                           points[:, 2] - points[:, 0]), axis=1)
            # Prefer the largest incident triangle over narrow slivers.
            order = np.argsort(-area, kind="stable")
            nodes, first = np.unique(triangles[order].ravel(), return_index=True)
            origins[nodes] = points[order[first // 3]].mean(axis=1)
    for i in pick:
        p, d = origins[i], -m.normals[i]
        if not np.any(d):
            continue
        # A centroid can miss the thin end of a taper. Keep the shorter
        # valid measurement, casting just once for unchanged origins.
        samples = (p,) if np.array_equal(p, m.points[i]) else (m.points[i], p)
        for origin in samples:
            hits = kernel.ray_hits(shape, tuple(origin + d * 1e-3), tuple(d))
            for hit in hits:
                if hit > 2e-3:
                    got[i] = np.fmin(got[i], hit + 1e-3)
                    break
    # A rim has several face-local copies of the same vertex. Use the
    # shortest incident wall there rather than the length of the rim.
    if m.faces and len(pick):
        _, group = np.unique(m.points[pick], axis=0, return_inverse=True)
        local = np.full(len(pick), np.nan)
        np.fmin.at(local, group.ravel(), got[pick])
        got[pick] = local[group.ravel()]
    # nodes not sampled take their nearest sampled neighbour's
    if len(pick) < n:
        known = pick[~np.isnan(got[pick])]
        if len(known):
            for i in range(n):
                if np.isnan(got[i]):
                    j = known[np.argmin(np.linalg.norm(
                        m.points[known] - m.points[i], axis=1))]
                    got[i] = got[j]
    values = np.nan_to_num(got, nan=float(np.nanmax(got))
                           if np.any(~np.isnan(got)) else 0.0)
    top = maximum or (float(np.max(values)) if len(values) else 1.0)
    span = max(top - minimum, 1e-6)
    colours = ramp(1.0 - np.clip((values - minimum) / span, 0.0, 1.0)
                   * 0.75 - 0.25)
    thin = values < minimum
    colours[thin] = BAD
    lines = []
    if np.any(~np.isnan(got)):
        i = int(np.nanargmin(got))
        lines.append("Thinnest %s mm at %s" % (
            _num(float(got[i])), tuple(round(float(c), 2)
                                       for c in m.points[i])))
    lines.append("%d%% of the surface under %s mm" % (
        round(100.0 * float(np.mean(thin))) if n else 0, _num(minimum)))
    thin_faces = sorted({int(m.face[i]) for i in np.nonzero(thin)[0]})
    return Map("thickness", m, values, colours,
               [("under %s mm" % _num(minimum), BAD),
                ("%s mm" % _num(minimum), tuple(ramp(np.array([0.75]))[0])),
                ("%s mm" % _num(top), tuple(ramp(np.array([0.0]))[0]))],
               {"thinnest": float(np.nanmin(got)) if np.any(~np.isnan(got))
                else None, "thin_faces": thin_faces, "lines": lines})


def analyse(shape, kind: str, **args) -> Map:
    return {"draft": draft, "zebra": zebra, "curvature": curvature,
            "thickness": thickness}[kind](shape, **args)


# ------------------------------------------------- 58: revisions' faces

def _signature(face) -> Tuple[str, float, Vec]:
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    try:
        t = str(BRepAdaptor_Surface(face).GetType()).split(".")[-1]
    except Exception:                                   # noqa: BLE001
        t = "?"
    return t, kernel.surface_area(face), tuple(kernel.shape_centre(face))


def face_changes(before, after, tolerance: float = 1e-3) -> Dict[str, Any]:
    """Two solids' faces matched by kind, area and place: which are the
    same, which are new in ``after`` and which are gone from ``before``."""
    a = [(f, _signature(f)) for f in kernel.faces(before)] if before else []
    b = [(f, _signature(f)) for f in kernel.faces(after)] if after else []
    used = set()
    same, gone = [], []
    for fa, (ta, aa, ca) in a:
        match = None
        for j, (fb, (tb, ab, cb)) in enumerate(b):
            if j in used or ta != tb:
                continue
            scale = max(1.0, abs(aa))
            if abs(aa - ab) <= tolerance * scale and \
                    math.dist(ca, cb) <= tolerance * max(1.0, math.sqrt(
                        scale)):
                match = j
                break
        if match is None:
            gone.append(fa)
        else:
            used.add(match)
            same.append(b[match][0])
    new = [fb for j, (fb, _s) in enumerate(b) if j not in used]
    return {"same": same, "new": new, "gone": gone,
            "lines": ["%d face(s) new, %d gone, %d the same"
                      % (len(new), len(gone), len(same))]}
