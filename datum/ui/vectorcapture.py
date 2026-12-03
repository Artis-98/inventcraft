"""What the sheet painter draws, caught as lines, shapes and text.

DXF and DWG want geometry, not pictures, but an annotation is only ever
drawn: a dimension's lines, arrows and value, a balloon, a weld symbol all
come out of sheetpaint and nowhere else. So they are painted here into Qt's
SVG generator, which writes every stroke as a polyline, polygon, path,
circle or text element, and that is read straight back into sheet
millimetres. Whatever the screen and the PDF show, the DXF shows.
"""

from __future__ import annotations

import math
import re
import xml.etree.ElementTree as ET
from typing import Callable, List, Sequence, Tuple

from PySide6 import QtCore, QtGui
from PySide6.QtSvg import QSvgGenerator

from . import sheetpaint

SCALE = 20.0          # device units per millimetre while capturing
CURVE_STEPS = 12      # straight pieces per cubic curve

Point = Tuple[float, float]


def capture(draw: Callable[[QtGui.QPainter, "sheetpaint.Layout"], None],
            width: float, height: float) -> List[tuple]:
    """Run ``draw(painter, layout)`` and return what it drew, in sheet mm:

    ("line", a, b), ("poly", points, closed, filled), ("circle", c, r,
    filled) and ("text", at, height, text, degrees).
    """
    buffer = QtCore.QBuffer()
    buffer.open(QtCore.QIODevice.WriteOnly)
    generator = QSvgGenerator()
    generator.setOutputDevice(buffer)
    generator.setSize(QtCore.QSize(int(width * SCALE) + 1,
                                   int(height * SCALE) + 1))
    generator.setViewBox(QtCore.QRectF(0, 0, width * SCALE, height * SCALE))
    painter = QtGui.QPainter()
    if not painter.begin(generator):
        return []
    layout = sheetpaint.Layout(scale=SCALE, height=height)
    try:
        draw(painter, layout)
    finally:
        painter.end()
    return read_svg(bytes(buffer.data()), layout)


def _matrix(text: str):
    m = re.match(r"\s*matrix\(([^)]*)\)", text or "")
    if not m:
        return (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)
    values = [float(v) for v in re.split(r"[ ,]+", m.group(1).strip())]
    return tuple(values) if len(values) == 6 else (1.0, 0.0, 0.0, 1.0,
                                                   0.0, 0.0)


def _numbers(text: str) -> List[float]:
    return [float(v) for v in re.findall(
        r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?", text or "")]


def _filled(element, inherited: bool) -> bool:
    fill = element.get("fill")
    if fill is None:
        return inherited
    fill = fill.strip().lower()
    # white is the paper showing through, not ink
    return fill not in ("none", "#ffffff", "white", "transparent")


def read_svg(data: bytes, layout: "sheetpaint.Layout") -> List[tuple]:
    out: List[tuple] = []
    root = ET.fromstring(data)

    def strip(tag: str) -> str:
        return tag.rsplit("}", 1)[-1]

    def walk(node, m, filled, font_size, family):
        for child in node:
            tag = strip(child.tag)
            if tag in ("defs", "title", "desc"):
                continue
            cm = m
            if child.get("transform"):
                a = _matrix(child.get("transform"))
                cm = (m[0] * a[0] + m[2] * a[1], m[1] * a[0] + m[3] * a[1],
                      m[0] * a[2] + m[2] * a[3], m[1] * a[2] + m[3] * a[3],
                      m[0] * a[4] + m[2] * a[5] + m[4],
                      m[1] * a[4] + m[3] * a[5] + m[5])
            fill = _filled(child, filled)
            size = float(child.get("font-size", font_size) or font_size)
            fam = child.get("font-family", family) or family

            def at(x: float, y: float) -> Point:
                dx = cm[0] * x + cm[2] * y + cm[4]
                dy = cm[1] * x + cm[3] * y + cm[5]
                return layout.to_sheet(dx, dy)

            if tag == "g":
                walk(child, cm, fill, size, fam)
            elif tag in ("polyline", "polygon"):
                v = _numbers(child.get("points"))
                pts = [at(v[i], v[i + 1]) for i in range(0, len(v) - 1, 2)]
                closed = tag == "polygon"
                _add_poly(out, pts, closed, fill and closed)
            elif tag == "line":
                out.append(("line", at(float(child.get("x1", 0)),
                                       float(child.get("y1", 0))),
                            at(float(child.get("x2", 0)),
                               float(child.get("y2", 0)))))
            elif tag == "rect":
                x, y = float(child.get("x", 0)), float(child.get("y", 0))
                w, h = float(child.get("width", 0)), float(
                    child.get("height", 0))
                pts = [at(x, y), at(x + w, y), at(x + w, y + h),
                       at(x, y + h)]
                _add_poly(out, pts, True, fill)
            elif tag in ("circle", "ellipse"):
                cx, cy = float(child.get("cx", 0)), float(child.get("cy", 0))
                rx = float(child.get("r", child.get("rx", 0)))
                ry = float(child.get("r", child.get("ry", rx)))
                centre = at(cx, cy)
                if abs(rx - ry) < 1e-6:
                    edge = at(cx + rx, cy)
                    r = math.hypot(edge[0] - centre[0], edge[1] - centre[1])
                    out.append(("circle", centre, r, fill))
                else:
                    pts = [at(cx + rx * math.cos(t), cy + ry * math.sin(t))
                           for t in (2 * math.pi * i / 48
                                     for i in range(48))]
                    _add_poly(out, pts, True, fill)
            elif tag == "path":
                for pts, closed in _path(child.get("d", "")):
                    _add_poly(out, [at(x, y) for x, y in pts], closed,
                              fill and closed)
            elif tag == "text":
                content = "".join(child.itertext())
                if not content.strip():
                    continue
                x, y = float(child.get("x", 0)), float(child.get("y", 0))
                base = at(x, y)
                ahead = at(x + 100.0, y)
                degrees = math.degrees(math.atan2(ahead[1] - base[1],
                                                  ahead[0] - base[0]))
                up = at(x, y - size)
                em = math.hypot(up[0] - base[0], up[1] - base[1])
                out.append(("text", base,
                            em * sheetpaint.cap_ratio(fam.strip("'\" ")),
                            content, degrees))

    walk(root, (1.0, 0.0, 0.0, 1.0, 0.0, 0.0), False, 12.0,
         sheetpaint.drawing_font())
    return out


def _add_poly(out: List[tuple], pts: Sequence[Point], closed: bool,
              filled: bool) -> None:
    if len(pts) < 2:
        return
    if len(pts) == 2 and not filled:
        out.append(("line", pts[0], pts[1]))
        return
    out.append(("poly", list(pts), closed, filled))


def _path(d: str):
    """A Qt path's M, L, C and Z commands, absolute, as polylines."""
    tokens = re.findall(r"[MLCZmlcz]|[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?",
                        d or "")
    shapes = []
    pts: List[Point] = []
    i, cmd = 0, None
    while i < len(tokens):
        t = tokens[i]
        if t.isalpha():
            cmd = t.upper()
            i += 1
            if cmd == "Z":
                if len(pts) >= 2:
                    shapes.append((pts, True))
                pts = []
            continue
        if cmd == "M":
            if len(pts) >= 2:
                shapes.append((pts, False))
            pts = [(float(tokens[i]), float(tokens[i + 1]))]
            i += 2
            cmd = "L"
        elif cmd == "L":
            pts.append((float(tokens[i]), float(tokens[i + 1])))
            i += 2
        elif cmd == "C":
            p0 = pts[-1] if pts else (0.0, 0.0)
            c = [float(v) for v in tokens[i:i + 6]]
            i += 6
            for s in range(1, CURVE_STEPS + 1):
                u = s / CURVE_STEPS
                a, b, cc, dd = ((1 - u) ** 3, 3 * u * (1 - u) ** 2,
                                3 * u * u * (1 - u), u ** 3)
                pts.append((a * p0[0] + b * c[0] + cc * c[2] + dd * c[4],
                            a * p0[1] + b * c[1] + cc * c[3] + dd * c[5]))
        else:
            i += 1
    if len(pts) >= 2:
        shapes.append((pts, False))
    return shapes
