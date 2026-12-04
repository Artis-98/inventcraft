"""A DXF drawing read into a sketch as true geometry, for profiles.

Reads the geometry a 2D outline is made of, from the ENTITIES section:
LINE, ARC, CIRCLE, LWPOLYLINE (with its arcs, the bulges), POLYLINE with
its VERTEXes, ELLIPSE is skipped (rare in profiles), SPLINE through its fit
points or, failing those, its control points. Text, dimensions, hatches
and blocks are left out: they are a drawing's annotation, not a profile.

The units come from the header ($INSUNITS) and are turned into
millimetres; a file that does not say is taken as millimetres.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import List, Tuple

Point = Tuple[float, float]

# $INSUNITS -> millimetres
UNITS = {0: 1.0, 1: 25.4, 2: 304.8, 4: 1.0, 5: 10.0, 6: 1000.0}


@dataclass
class Drawing:
    lines: List[Tuple[Point, Point]] = field(default_factory=list)
    arcs: List[Tuple[Point, float, float, float]] = field(
        default_factory=list)                    # centre, r, start, end deg
    circles: List[Tuple[Point, float]] = field(default_factory=list)
    splines: List[List[Point]] = field(default_factory=list)
    scale: float = 1.0

    @property
    def count(self) -> int:
        return (len(self.lines) + len(self.arcs) + len(self.circles)
                + len(self.splines))

    def bounds(self):
        xs, ys = [], []
        for a, b in self.lines:
            xs += [a[0], b[0]]
            ys += [a[1], b[1]]
        for c, r, *_ in self.arcs:
            xs += [c[0] - r, c[0] + r]
            ys += [c[1] - r, c[1] + r]
        for c, r in self.circles:
            xs += [c[0] - r, c[0] + r]
            ys += [c[1] - r, c[1] + r]
        for pts in self.splines:
            xs += [p[0] for p in pts]
            ys += [p[1] for p in pts]
        if not xs:
            return (0.0, 0.0, 0.0, 0.0)
        return (min(xs), min(ys), max(xs), max(ys))


def _pairs(text: str):
    lines = text.splitlines()
    for i in range(0, len(lines) - 1, 2):
        yield lines[i].strip(), lines[i + 1].strip()


def _bulge_arc(a: Point, b: Point, bulge: float):
    """The arc a polyline's bulge makes between two vertices: centre,
    radius, start and end angles (degrees, anticlockwise)."""
    chord = math.hypot(b[0] - a[0], b[1] - a[1])
    if chord < 1e-12:
        return None
    angle = 4.0 * math.atan(bulge)
    radius = chord / (2.0 * math.sin(abs(angle) / 2.0))
    mx, my = (a[0] + b[0]) / 2.0, (a[1] + b[1]) / 2.0
    # from the chord's middle to the centre
    h = radius * math.cos(abs(angle) / 2.0)
    nx, ny = -(b[1] - a[1]) / chord, (b[0] - a[0]) / chord
    side = 1.0 if (bulge > 0) == (abs(angle) < math.pi) else -1.0
    cx, cy = mx + side * nx * h, my + side * ny * h
    start = math.degrees(math.atan2(a[1] - cy, a[0] - cx))
    end = math.degrees(math.atan2(b[1] - cy, b[0] - cx))
    if bulge < 0:
        start, end = end, start
    return (cx, cy), abs(radius), start, end


def read(path: str) -> Drawing:
    with open(path, encoding="utf-8", errors="replace") as handle:
        text = handle.read()
    out = Drawing()
    pairs = list(_pairs(text))
    # units from the header
    for i, (code, value) in enumerate(pairs):
        if code == "9" and value == "$INSUNITS" and i + 1 < len(pairs):
            try:
                out.scale = UNITS.get(int(pairs[i + 1][1]), 1.0)
            except ValueError:
                pass
            break
    s = out.scale
    in_entities = False
    current = None
    data: dict = {}
    vertices: List[Tuple[Point, float]] = []
    poly_vertices: List[Tuple[Point, float]] = []
    poly_closed = False
    in_polyline = False

    def finish():
        nonlocal vertices, poly_vertices, in_polyline, poly_closed
        kind = current
        if kind == "LINE":
            out.lines.append(((data.get("10", 0) * s, data.get("20", 0) * s),
                              (data.get("11", 0) * s, data.get("21", 0) * s)))
        elif kind == "ARC":
            out.arcs.append(((data.get("10", 0) * s, data.get("20", 0) * s),
                             data.get("40", 0) * s, data.get("50", 0),
                             data.get("51", 0)))
        elif kind == "CIRCLE":
            out.circles.append(((data.get("10", 0) * s,
                                 data.get("20", 0) * s),
                                data.get("40", 0) * s))
        elif kind == "LWPOLYLINE":
            _add_polyline(out, [((v[0][0] * s, v[0][1] * s), v[1])
                                for v in vertices],
                          bool(int(data.get("70", 0)) & 1))
        elif kind == "SPLINE":
            pts = data.get("fit") or data.get("ctrl") or []
            if len(pts) >= 2:
                out.splines.append([(x * s, y * s) for x, y in pts])
        elif kind == "VERTEX" and in_polyline:
            poly_vertices.append(((data.get("10", 0) * s,
                                   data.get("20", 0) * s),
                                  data.get("42", 0.0)))
        elif kind == "POLYLINE":
            in_polyline = True
            poly_closed = bool(int(data.get("70", 0)) & 1)
            poly_vertices = []
        elif kind == "SEQEND" and in_polyline:
            _add_polyline(out, poly_vertices, poly_closed)
            in_polyline = False

    for code, value in pairs:
        if code == "0":
            if current is not None and in_entities:
                finish()
            if value == "SECTION":
                current = None
                continue
            if value == "ENDSEC":
                in_entities = False
                current = None
                continue
            current = value
            data = {}
            vertices = []
            continue
        if code == "2" and current is None:
            in_entities = value == "ENTITIES"
            continue
        if not in_entities or current is None:
            continue
        try:
            number = float(value)
        except ValueError:
            continue
        if current == "LWPOLYLINE":
            if code == "10":
                vertices.append([[number, 0.0], 0.0])
            elif code == "20" and vertices:
                vertices[-1][0][1] = number
            elif code == "42" and vertices:
                vertices[-1][1] = number
            elif code == "70":
                data["70"] = number
            continue
        if current == "SPLINE":
            key = {"10": "ctrl", "11": "fit"}.get(code)
            if key:
                data.setdefault(key, []).append([number, 0.0])
            elif code in ("20", "21"):
                key = "ctrl" if code == "20" else "fit"
                if data.get(key):
                    data[key][-1][1] = number
            continue
        data[code] = number
    if current is not None and in_entities:
        finish()
    return out


def _add_polyline(out: Drawing, pts, closed: bool) -> None:
    """Vertices ((x, y) in mm, bulge) as lines and arcs."""
    if len(pts) < 2:
        return
    count = len(pts) if closed else len(pts) - 1
    for i in range(count):
        a, bulge = pts[i]
        b = pts[(i + 1) % len(pts)][0]
        if abs(bulge) > 1e-12:
            arc = _bulge_arc(a, b, bulge)
            if arc is not None:
                out.arcs.append(arc)
                continue
        if math.hypot(b[0] - a[0], b[1] - a[1]) > 1e-12:
            out.lines.append((a, b))


def into_sketch(sketch, drawing: Drawing, at: Point = (0.0, 0.0),
                construction: bool = False) -> List[int]:
    """The drawing's geometry added to a sketch, moved by ``at``; ends that
    meet are joined, so outlines close into regions. The entity ids."""
    ox, oy = at
    ids: List[int] = []
    for a, b in drawing.lines:
        ids.append(sketch.add_line((a[0] + ox, a[1] + oy),
                                   (b[0] + ox, b[1] + oy), construction))
    for (cx, cy), r, start, end in drawing.arcs:
        if end <= start:
            end += 360.0
        ids.append(sketch.add_arc((cx + ox, cy + oy), r, math.radians(start),
                                  math.radians(end), construction))
    for (cx, cy), r in drawing.circles:
        ids.append(sketch.add_circle((cx + ox, cy + oy), r, construction))
    for pts in drawing.splines:
        closed = math.hypot(pts[0][0] - pts[-1][0],
                            pts[0][1] - pts[-1][1]) < 1e-6
        ids.append(sketch.add_spline([(x + ox, y + oy) for x, y in pts],
                                     construction, closed))
    _join_ends(sketch, ids)
    return ids


def _join_ends(sketch, ids: List[int], tol: float = 1e-6) -> None:
    """Ends that sit on each other made one point, held coincident."""
    ends = []
    for eid in ids:
        ent = sketch.entities.get(eid)
        if ent is None or ent.kind in ("circle",):
            continue
        pts = ent.points[1:] if ent.kind == "arc" else (
            ent.points if ent.kind == "line" else ent.points[:1]
            + ent.points[-1:])
        ends += pts
    for i, p in enumerate(ends):
        a = sketch.points[p]
        for q in ends[i + 1:]:
            b = sketch.points[q]
            if math.hypot(a.x - b.x, a.y - b.y) < tol:
                sketch.add_constraint("coincident", points=[p, q])
