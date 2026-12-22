"""The small pictures an assembly manual tells you things with: which tool
a step needs, that it takes two people, that plastic is not to be
overtightened.

``strokes(name)`` is a picture as lines and filled shapes in a square of
1 x 1, x to the right and y up; whoever draws it scales it.  Everything is
plain geometry, so it goes to PDF, SVG and DXF with the rest of the page.
"""
from __future__ import annotations

import math
from typing import List, Tuple

Point = Tuple[float, float]
Stroke = Tuple[str, float, List[Point]]     # "line" | "fill", width, points

NAMES = {"hex": "Hex key", "spanner": "Spanner", "torx": "Torx key",
         "screwdriver": "Screwdriver", "people": "Two people",
         "gentle": "Do not overtighten"}


def _arc(cx, cy, r, a0, a1, n=20) -> List[Point]:
    return [(cx + r * math.cos(math.radians(a0 + (a1 - a0) * k / n)),
             cy + r * math.sin(math.radians(a0 + (a1 - a0) * k / n)))
            for k in range(n + 1)]


def _turn(cx, cy, r, a0, a1, width=0.035) -> List[Stroke]:
    """An arc with an arrow head at its end: turn it this way."""
    line = _arc(cx, cy, r, a0, a1)
    end = math.radians(a1)
    sign = 1.0 if a1 > a0 else -1.0
    tx, ty = -math.sin(end) * sign, math.cos(end) * sign
    nx, ny = math.cos(end), math.sin(end)
    ex, ey = line[-1]
    return [("line", width, line), ("fill", 0.0, [
        (ex + tx * 0.13, ey + ty * 0.13),
        (ex + nx * 0.065, ey + ny * 0.065),
        (ex - nx * 0.065, ey - ny * 0.065)])]


def _ngon(cx, cy, r, n, turn=0.0) -> List[Point]:
    return [(cx + r * math.cos(math.radians(turn + 360.0 * k / n)),
             cy + r * math.sin(math.radians(turn + 360.0 * k / n)))
            for k in range(n)]


def _slanted(points: List[Point], angle: float) -> List[Point]:
    c, s = math.cos(math.radians(angle)), math.sin(math.radians(angle))
    return [(0.5 + (x - 0.5) * c - (y - 0.5) * s,
             0.5 + (x - 0.5) * s + (y - 0.5) * c) for x, y in points]


def _key(head: List[Point]) -> List[Stroke]:
    """An L key, and the end it has, big."""
    bend = _arc(0.32, 0.30, 0.12, 180, 270, 8)
    return [("line", 0.11, [(0.20, 0.92)] + bend + [(0.62, 0.18)]),
            ("line", 0.035, _arc(0.70, 0.62, 0.21, 0, 360, 40)),
            ("fill", 0.0, head)]


def _person(cx) -> List[Stroke]:
    return [("fill", 0.0, _arc(cx, 0.80, 0.105, 0, 360, 24)),
            ("fill", 0.0, [(cx - 0.15, 0.36)]
             + _arc(cx, 0.52, 0.15, 180, 0, 12) + [(cx + 0.15, 0.36)]),
            ("line", 0.09, [(cx - 0.075, 0.38), (cx - 0.075, 0.08)]),
            ("line", 0.09, [(cx + 0.075, 0.38), (cx + 0.075, 0.08)])]


def strokes(name: str) -> List[Stroke]:
    if name == "hex":
        return _key(_ngon(0.70, 0.62, 0.115, 6, 30))
    if name == "torx":
        star = []
        for k in range(12):
            star += _ngon(0.70, 0.62, 0.125 if k % 2 == 0 else 0.07, 12)[
                k:k + 1]
        return _key(star)
    if name == "spanner":
        # an open jaw with a hexagon in it, on a slanted handle
        jaw = _arc(0.5, 0.74, 0.215, 50, -230, 28)
        jaw += [(0.5 - 0.105, 0.74 + 0.15), (0.5 - 0.105, 0.74 - 0.04),
                (0.5, 0.74 - 0.10), (0.5 + 0.105, 0.74 - 0.04),
                (0.5 + 0.105, 0.74 + 0.15)]
        handle = [(0.42, 0.56), (0.44, 0.10)] + _arc(
            0.5, 0.10, 0.06, 180, 360, 8) + [(0.58, 0.56)]
        out = [("fill", 0.0, _slanted(jaw, -35)),
               ("fill", 0.0, _slanted(handle, -35))]
        return out + _turn(0.5, 0.5, 0.43, 170, 105)
    if name == "screwdriver":
        grip = [(0.40, 0.56), (0.40, 0.90)] + _arc(
            0.5, 0.90, 0.10, 180, 0, 10) + [(0.60, 0.56), (0.54, 0.50),
                                            (0.46, 0.50)]
        tip = [(0.46, 0.14), (0.54, 0.14), (0.515, 0.03), (0.485, 0.03)]
        return [("fill", 0.0, grip), ("line", 0.05, [(0.5, 0.52),
                                                     (0.5, 0.14)]),
                ("fill", 0.0, tip)] + _turn(0.5, 0.30, 0.26, 325, 220)
    if name == "people":
        return _person(0.29) + _person(0.71)
    if name == "gentle":
        # a screw head, a turn, and the bar that says no further
        return [("line", 0.045, _arc(0.44, 0.44, 0.20, 0, 360, 40)),
                ("fill", 0.0, _ngon(0.44, 0.44, 0.10, 6, 30))] \
            + _turn(0.44, 0.44, 0.33, 200, 60) \
            + [("line", 0.10, [(0.86, 0.94), (0.86, 0.50)]),
               ("fill", 0.0, _arc(0.86, 0.32, 0.065, 0, 360, 16))]
    return []
