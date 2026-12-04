"""Reading an SVG's outlines into a sketch: a logo, a laser cut drawn in
Inkscape, a panel's cut-outs.

Paths (every command, absolute and relative), lines, rectangles (rounded
too), circles, ellipses, polylines and polygons, in millimetres: the root's
width and height with their units against its viewBox, or 96 pixels to the
inch when it has none. Y is turned up, as a sketch has it. Straight pieces
stay lines, circular arcs and circles stay true, and Bezier curves become
splines through points on them. Translate and scale transforms are
followed; text is not read (convert it to paths first).

The result is a ``dxfprofile.Drawing``, so ``dxfprofile.into_sketch`` puts
it in a sketch with its ends joined.
"""

from __future__ import annotations

import math
import re
import xml.etree.ElementTree as ET
from typing import List, Optional, Tuple

from .dxfprofile import Drawing

Point = Tuple[float, float]
UNITS = {"mm": 1.0, "cm": 10.0, "in": 25.4, "pt": 25.4 / 72.0,
         "pc": 25.4 / 6.0, "px": 25.4 / 96.0, "": 25.4 / 96.0}
_NUMBER = re.compile(r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?")
_TOKEN = re.compile(r"[MmLlHhVvCcSsQqTtAaZz]|[-+]?(?:\d+\.?\d*|\.\d+)"
                    r"(?:[eE][-+]?\d+)?")
SAMPLES = 8


def _tag(element) -> str:
    return element.tag.rsplit("}", 1)[-1]


def _length(text: Optional[str]) -> Tuple[Optional[float], str]:
    if not text:
        return None, ""
    m = re.match(r"\s*([-+]?(?:\d+\.?\d*|\.\d+))\s*([a-z%]*)", text)
    if not m:
        return None, ""
    return float(m.group(1)), m.group(2)


def _transform(text: Optional[str]):
    """An SVG transform as (a, b, c, d, e, f), the 2x3 matrix."""
    out = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)
    if not text:
        return out
    for name, args in re.findall(r"(\w+)\s*\(([^)]*)\)", text):
        v = [float(x) for x in _NUMBER.findall(args)]
        if name == "translate":
            m = (1, 0, 0, 1, v[0], v[1] if len(v) > 1 else 0.0)
        elif name == "scale":
            sx = v[0]
            sy = v[1] if len(v) > 1 else sx
            m = (sx, 0, 0, sy, 0, 0)
        elif name == "rotate":
            a = math.radians(v[0])
            c, s = math.cos(a), math.sin(a)
            m = (c, s, -s, c, 0, 0)
            if len(v) == 3:
                cx, cy = v[1], v[2]
                m = _compose(_compose((1, 0, 0, 1, cx, cy), m),
                             (1, 0, 0, 1, -cx, -cy))
        elif name == "matrix" and len(v) == 6:
            m = tuple(v)
        else:
            continue
        out = _compose(out, m)
    return out


def _compose(m, n):
    a, b, c, d, e, f = m
    a2, b2, c2, d2, e2, f2 = n
    return (a * a2 + c * b2, b * a2 + d * b2, a * c2 + c * d2,
            b * c2 + d * d2, a * e2 + c * f2 + e, b * e2 + d * f2 + f)


class _Out:
    """Pieces in SVG space, put into the drawing in millimetres with Y up."""

    def __init__(self, drawing: Drawing, scale: float, offset: Point):
        self.drawing = drawing
        self.scale = scale
        self.offset = offset
        self.m = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)

    def p(self, x: float, y: float) -> Point:
        a, b, c, d, e, f = self.m
        X, Y = a * x + c * y + e, b * x + d * y + f
        return ((X - self.offset[0]) * self.scale,
                -(Y - self.offset[1]) * self.scale)

    def conformal(self) -> Optional[float]:
        """The transform's uniform scale when it keeps circles round."""
        a, b, c, d, _e, _f = self.m
        sx, sy = math.hypot(a, b), math.hypot(c, d)
        if abs(sx - sy) > 1e-9 * max(sx, 1.0) or abs(a * c + b * d) > 1e-9:
            return None
        return sx

    def line(self, a: Point, b: Point) -> None:
        pa, pb = self.p(*a), self.p(*b)
        if math.hypot(pb[0] - pa[0], pb[1] - pa[1]) > 1e-9:
            self.drawing.lines.append((pa, pb))

    def curve(self, pts: List[Point]) -> None:
        mapped = [self.p(*q) for q in pts]
        if len(mapped) > 1:
            self.drawing.splines.append(mapped)

    def circle(self, cx: float, cy: float, r: float) -> None:
        k = self.conformal()
        if k is None:
            self.curve([(cx + r * math.cos(t), cy + r * math.sin(t))
                        for t in (2 * math.pi * i / 24 for i in range(25))])
            return
        self.drawing.circles.append((self.p(cx, cy), r * k * self.scale))

    def arc(self, centre: Point, r: float, start: float, sweep: float):
        """A circular arc in SVG space: start and sweep in radians, the
        sweep positive the way SVG's angles run (clockwise on screen)."""
        k = self.conformal()
        if k is None or self.m[0] * self.m[3] - self.m[1] * self.m[2] < 0:
            n = max(4, int(abs(sweep) / (math.pi / 12)) + 1)
            self.curve([(centre[0] + r * math.cos(start + sweep * i / n),
                         centre[1] + r * math.sin(start + sweep * i / n))
                        for i in range(n + 1)])
            return
        c = self.p(*centre)
        # Y turned up mirrors the angles; a further rotation in the
        # transform turns them by its own angle
        turn = math.atan2(self.m[1], self.m[0])
        a0 = -(start + turn)
        a1 = -(start + sweep + turn)
        lo, hi = (a0, a1) if a1 > a0 else (a1, a0)
        self.drawing.arcs.append((c, r * k * self.scale, math.degrees(lo),
                                  math.degrees(hi)))


def _bezier(p0, p1, p2, p3=None) -> List[Point]:
    out = []
    for i in range(SAMPLES + 1):
        t = i / SAMPLES
        u = 1 - t
        if p3 is None:
            out.append((u * u * p0[0] + 2 * u * t * p1[0] + t * t * p2[0],
                        u * u * p0[1] + 2 * u * t * p1[1] + t * t * p2[1]))
        else:
            out.append((u ** 3 * p0[0] + 3 * u * u * t * p1[0]
                        + 3 * u * t * t * p2[0] + t ** 3 * p3[0],
                        u ** 3 * p0[1] + 3 * u * u * t * p1[1]
                        + 3 * u * t * t * p2[1] + t ** 3 * p3[1]))
    return out


def _arc_centre(p0, rx, ry, phi, large, sweep, p1):
    """SVG's endpoint arc as centre, radii, start angle and sweep (F.6.5)."""
    if rx == 0 or ry == 0:
        return None
    rx, ry = abs(rx), abs(ry)
    c, s = math.cos(phi), math.sin(phi)
    dx, dy = (p0[0] - p1[0]) / 2.0, (p0[1] - p1[1]) / 2.0
    x1, y1 = c * dx + s * dy, -s * dx + c * dy
    lam = (x1 / rx) ** 2 + (y1 / ry) ** 2
    if lam > 1:
        rx, ry = rx * math.sqrt(lam), ry * math.sqrt(lam)
    num = rx * rx * ry * ry - rx * rx * y1 * y1 - ry * ry * x1 * x1
    den = rx * rx * y1 * y1 + ry * ry * x1 * x1
    k = math.sqrt(max(0.0, num / den)) if den else 0.0
    if large == sweep:
        k = -k
    cx1, cy1 = k * rx * y1 / ry, -k * ry * x1 / rx
    cx = c * cx1 - s * cy1 + (p0[0] + p1[0]) / 2.0
    cy = s * cx1 + c * cy1 + (p0[1] + p1[1]) / 2.0

    def angle(ux, uy, vx, vy):
        a = math.atan2(ux * vy - uy * vx, ux * vx + uy * vy)
        return a
    t1 = angle(1, 0, (x1 - cx1) / rx, (y1 - cy1) / ry)
    dt = angle((x1 - cx1) / rx, (y1 - cy1) / ry,
               (-x1 - cx1) / rx, (-y1 - cy1) / ry)
    if not sweep and dt > 0:
        dt -= 2 * math.pi
    elif sweep and dt < 0:
        dt += 2 * math.pi
    return (cx, cy), rx, ry, t1, dt


def _path(out: _Out, d: str) -> None:
    tokens = _TOKEN.findall(d)
    i = 0
    cmd = None
    cur = start = (0.0, 0.0)
    last_ctrl = None
    last_cmd = ""

    def nums(n):
        nonlocal i
        vals = [float(t) for t in tokens[i:i + n]]
        i += n
        return vals

    while i < len(tokens):
        if tokens[i].isalpha():
            cmd = tokens[i]
            i += 1
            if cmd in "Zz":
                out.line(cur, start)
                cur = start
                last_cmd = cmd
                continue
        if cmd is None:
            break
        rel = cmd.islower()
        C = cmd.upper()
        ox, oy = cur if rel else (0.0, 0.0)
        try:
            if C == "M":
                x, y = nums(2)
                cur = start = (ox + x, oy + y)
                cmd = "l" if rel else "L"
                last_ctrl = None
            elif C == "L":
                x, y = nums(2)
                nxt = (ox + x, oy + y)
                out.line(cur, nxt)
                cur = nxt
            elif C == "H":
                (x,) = nums(1)
                nxt = ((cur[0] + x) if rel else x, cur[1])
                out.line(cur, nxt)
                cur = nxt
            elif C == "V":
                (y,) = nums(1)
                nxt = (cur[0], (cur[1] + y) if rel else y)
                out.line(cur, nxt)
                cur = nxt
            elif C in "CS":
                if C == "C":
                    x1, y1, x2, y2, x, y = nums(6)
                    c1 = (ox + x1, oy + y1)
                else:
                    x2, y2, x, y = nums(4)
                    c1 = (2 * cur[0] - last_ctrl[0],
                          2 * cur[1] - last_ctrl[1]) \
                        if last_ctrl and last_cmd in "CcSs" else cur
                c2, end = (ox + x2, oy + y2), (ox + x, oy + y)
                out.curve(_bezier(cur, c1, c2, end))
                last_ctrl, cur = c2, end
            elif C in "QT":
                if C == "Q":
                    x1, y1, x, y = nums(4)
                    c1 = (ox + x1, oy + y1)
                else:
                    x, y = nums(2)
                    c1 = (2 * cur[0] - last_ctrl[0],
                          2 * cur[1] - last_ctrl[1]) \
                        if last_ctrl and last_cmd in "QqTt" else cur
                end = (ox + x, oy + y)
                out.curve(_bezier(cur, c1, end))
                last_ctrl, cur = c1, end
            elif C == "A":
                rx, ry, rot, large, sweep, x, y = nums(7)
                end = (ox + x, oy + y)
                found = _arc_centre(cur, rx, ry, math.radians(rot),
                                    int(large), int(sweep), end)
                if found is None:
                    out.line(cur, end)
                else:
                    centre, rx2, ry2, t1, dt = found
                    if abs(rx2 - ry2) < 1e-9 * max(rx2, 1.0):
                        out.arc(centre, rx2, t1, dt)
                    else:
                        phi = math.radians(rot)
                        n = max(6, int(abs(dt) / (math.pi / 12)) + 1)
                        pts = []
                        for k in range(n + 1):
                            t = t1 + dt * k / n
                            ex, ey = rx2 * math.cos(t), ry2 * math.sin(t)
                            pts.append((centre[0] + ex * math.cos(phi)
                                        - ey * math.sin(phi),
                                        centre[1] + ex * math.sin(phi)
                                        + ey * math.cos(phi)))
                        out.curve(pts)
                cur = end
                last_ctrl = None
            else:
                i += 1
        except ValueError:
            break
        last_cmd = cmd


def _shape(out: _Out, el) -> None:
    tag = _tag(el)
    g = lambda k, d=0.0: float(_length(el.get(k))[0] or d)  # noqa: E731
    if tag == "path":
        _path(out, el.get("d", ""))
    elif tag == "line":
        out.line((g("x1"), g("y1")), (g("x2"), g("y2")))
    elif tag == "rect":
        x, y, w, h = g("x"), g("y"), g("width"), g("height")
        rx = el.get("rx") or el.get("ry")
        r = min(float(_length(rx)[0] or 0.0), w / 2.0, h / 2.0)
        if r <= 0:
            pts = [(x, y), (x + w, y), (x + w, y + h), (x, y + h), (x, y)]
            for a, b in zip(pts, pts[1:]):
                out.line(a, b)
        else:
            out.line((x + r, y), (x + w - r, y))
            out.line((x + w, y + r), (x + w, y + h - r))
            out.line((x + w - r, y + h), (x + r, y + h))
            out.line((x, y + h - r), (x, y + r))
            hp = math.pi / 2
            out.arc((x + w - r, y + r), r, -hp, hp)
            out.arc((x + w - r, y + h - r), r, 0.0, hp)
            out.arc((x + r, y + h - r), r, hp, hp)
            out.arc((x + r, y + r), r, math.pi, hp)
    elif tag == "circle":
        out.circle(g("cx"), g("cy"), g("r"))
    elif tag == "ellipse":
        cx, cy, rx, ry = g("cx"), g("cy"), g("rx"), g("ry")
        if abs(rx - ry) < 1e-9:
            out.circle(cx, cy, rx)
        else:
            out.curve([(cx + rx * math.cos(t), cy + ry * math.sin(t))
                       for t in (2 * math.pi * i / 32 for i in range(33))])
    elif tag in ("polyline", "polygon"):
        v = [float(n) for n in _NUMBER.findall(el.get("points", ""))]
        pts = list(zip(v[0::2], v[1::2]))
        if tag == "polygon" and pts:
            pts.append(pts[0])
        for a, b in zip(pts, pts[1:]):
            out.line(a, b)


def _walk(out: _Out, el, matrix) -> None:
    tag = _tag(el)
    if tag in ("defs", "symbol", "clipPath", "mask", "metadata", "title",
               "desc", "style", "text", "pattern", "marker"):
        return
    here = _compose(matrix, _transform(el.get("transform")))
    out.m = here
    _shape(out, el)
    for child in el:
        _walk(out, child, here)
        out.m = here


def read(path: str) -> Drawing:
    """The SVG's outlines, in millimetres, Y up."""
    root = ET.parse(path).getroot()
    width, wu = _length(root.get("width"))
    height, hu = _length(root.get("height"))
    box = [float(v) for v in _NUMBER.findall(root.get("viewBox") or "")]
    scale = UNITS.get("px")
    offset = (0.0, 0.0)
    if len(box) == 4 and box[2] > 0:
        offset = (box[0], box[1])
        if width and wu in UNITS:
            scale = width * UNITS[wu] / box[2]
    elif width and wu in UNITS:
        scale = UNITS[wu]
    drawing = Drawing()
    drawing.scale = scale
    out = _Out(drawing, scale, offset)
    _walk(out, root, (1.0, 0.0, 0.0, 1.0, 0.0, 0.0))
    return drawing
