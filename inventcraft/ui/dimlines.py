"""How a sketch dimension is laid out: its line with an arrow at each end
and the value standing in a break in it, as Inventor draws one.

Only the arithmetic, on the sketch's own plane, so it can be checked with no
window.  Sizes on the screen (the arrows, the text) are given in pixels and
turned into the sketch's units by ``px``, the units in one pixel, so they
stay as they are at any zoom.
"""
from __future__ import annotations

import math
from typing import Callable, List, NamedTuple, Optional, Sequence, Tuple

UV = Tuple[float, float]

ARROW = 12.0        # how long an arrowhead is, pixels
ARROW_HALF = 3.0    # and how far it goes each side of the line
PAST = 7.0          # how far a witness line runs past the arrow
CLEAR = 9.0         # what an angle's leaves between itself and its line
PAD = 1.0           # round the value, in the break
TAIL = 10.0         # the least line behind an arrow drawn from outside
LOOSE = 35.0        # and what it has with no value at the end of it
ELBOW = 43.0        # from where a radius's line turns level to the middle
SHOULDER = 8.0      # of its value; the level piece itself no less than this


class Layout(NamedTuple):
    strokes: List[List[UV]]     # each a run of points, the arrows included
    text: UV                    # the middle of the value


class Text(NamedTuple):
    """The value's box, half its size, in pixels, and how many pixels right
    and up on the screen a step along the sketch's u and v goes."""
    half_width: float
    half_height: float
    u: UV
    v: UV

    def reach(self, way: UV) -> float:
        """How far from its middle the box goes along ``way``, padded, in
        the sketch's units."""
        right = abs(way[0] * self.u[0] + way[1] * self.v[0])
        up = abs(way[0] * self.u[1] + way[1] * self.v[1])
        return min((self.half_width + PAD) / max(right, 1e-12),
                   (self.half_height + PAD) / max(up, 1e-12))

    def corner(self, middle: UV) -> UV:
        """The box's bottom left on the screen, on the sketch."""
        det = self.u[0] * self.v[1] - self.v[0] * self.u[1]
        size = (math.hypot(*self.u) * math.hypot(*self.v)) or 1.0
        if abs(det) < 1e-3 * size:          # the sketch seen edge on
            return middle
        x, y = -self.half_width, -self.half_height
        return (middle[0] + (x * self.v[1] - y * self.v[0]) / det,
                middle[1] + (y * self.u[0] - x * self.u[1]) / det)

    def level(self, pixels: float) -> Optional[UV]:
        """So many pixels to the right on the screen, on the sketch; None
        for a sketch seen edge on."""
        det = self.u[0] * self.v[1] - self.v[0] * self.u[1]
        size = (math.hypot(*self.u) * math.hypot(*self.v)) or 1.0
        if abs(det) < 1e-3 * size:
            return None
        return pixels * self.v[1] / det, -pixels * self.u[1] / det

    def forward(self, way: UV) -> bool:
        """Is ``way`` to the right on the screen, or up if neither?"""
        right = way[0] * self.u[0] + way[1] * self.v[0]
        up = way[0] * self.u[1] + way[1] * self.v[1]
        return right > 0 if abs(right) > 0.05 * abs(up) else up > 0


def head(tip: UV, way: UV, px: float) -> List[UV]:
    """An arrowhead with its point at ``tip``, pointing ``way``."""
    back = (tip[0] - way[0] * ARROW * px, tip[1] - way[1] * ARROW * px)
    out = (-way[1] * ARROW_HALF * px, way[0] * ARROW_HALF * px)
    return [tip, (back[0] + out[0], back[1] + out[1]),
            (back[0] - out[0], back[1] - out[1]), tip]


def _spread(length: float, at: float, reach: Callable[[float], float],
            px: float, forward: bool = True, first_arrow: bool = True):
    """Share out a dimension line ``length`` long with its value wanted
    ``at`` so far along it: (the parts of it drawn, the arrows as (where,
    which way: 1 or -1), where the value goes).

    As Inventor does: the arrows are between the ends as long as the two of
    them fit, the value over them if it has to be, and else point in from
    outside.  The value stays where it was put, unless the ends are too
    close together for even half of it.
    """
    arrow = ARROW * px
    least = arrow + 2.0 * px
    front = least if first_arrow else 0.0
    gap = reach(at)
    inside = length >= (2.0 if first_arrow else 1.0) * arrow
    if 0.0 <= at <= length:
        low, high = front + gap, length - least - gap
        if low <= high:
            # over an arrow it stops short of it, on the side it was put
            at = min(max(at, low), high)
        elif length < gap:
            # out on the side it was put; from the middle, the way one reads
            if abs(at - length / 2.0) > px / 2.0:
                forward = at > length / 2.0
            at = length if forward else 0.0
            clear = (0.0 if inside else arrow) + TAIL * px
            at = (length + clear + reach(length + clear) if forward
                  else -clear - reach(-clear))
    if inside:
        arrows = [(length, 1)] + ([(0.0, -1)] if first_arrow else [])
    else:
        arrows = [(length, -1)] + ([(0.0, 1)] if first_arrow else [])
    gap = reach(at)
    parts = [(0.0, length)]
    if at > length:
        parts.append((length, at - gap))
    elif not inside:
        parts.append((length, length + arrow + LOOSE * px))
    if at < 0.0:
        parts.append((at + gap, 0.0))
    elif not inside and first_arrow:
        parts.append((-arrow - LOOSE * px, 0.0))
    # broken for the value
    out = []
    for a, b in parts:
        if a < at < b:
            out += [(a, at - gap), (at + gap, b)]
        else:
            out.append((a, b))
    return out, arrows, at


def _between(a: UV, b: UV) -> Tuple[UV, float]:
    length = math.hypot(b[0] - a[0], b[1] - a[1])
    if length < 1e-12:
        return (1.0, 0.0), 0.0
    return ((b[0] - a[0]) / length, (b[1] - a[1]) / length), length


def _witness(point: UV, end: UV, px: float) -> List[List[UV]]:
    """From what is measured out to the dimension line, and a bit past."""
    way, length = _between(point, end)
    if length <= 1e-9:
        return []
    return [[point,
             (end[0] + way[0] * PAST * px, end[1] + way[1] * PAST * px)]]


def _straight(start: UV, way: UV, length: float, at: float, text: Text,
              px: float, first_arrow: bool = True) -> Layout:
    def spot(s):
        return (start[0] + way[0] * s, start[1] + way[1] * s)
    parts, arrows, at = _spread(length, at, lambda _s: text.reach(way), px,
                                text.forward(way), first_arrow)
    strokes = [[spot(a), spot(b)] for a, b in parts if b - a > 1e-9]
    strokes += [head(spot(s), (way[0] * d, way[1] * d), px)
                for s, d in arrows]
    return _broken(strokes, spot(at), text)


def _broken(strokes: List[List[UV]], middle: UV, text: Text) -> Layout:
    """The strokes with whatever runs behind the value left out, so on a
    short dimension it can stand over the arrows."""
    out = []
    for stroke in strokes:
        whole, pieces = True, []
        for a, b in zip(stroke, stroke[1:]):
            low, high = 0.0, 1.0
            for k, half in ((0, text.half_width), (1, text.half_height)):
                def side(p):
                    return ((p[0] - middle[0]) * text.u[k]
                            + (p[1] - middle[1]) * text.v[k])
                p, q = side(a), side(b)
                if abs(q - p) < 1e-9:
                    if abs(p) >= half:
                        high = -1.0
                    continue
                ends = sorted(((-half - p) / (q - p), (half - p) / (q - p)))
                low, high = max(low, ends[0]), min(high, ends[1])
            if high - low <= 1e-6:
                pieces.append([a, b])
                continue
            whole = False

            def spot(t):
                return (a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t)
            if low > 1e-6:
                pieces.append([a, spot(low)])
            if high < 1.0 - 1e-6:
                pieces.append([spot(high), b])
        out += [stroke] if whole else pieces
    return Layout(out, middle)


def linear(a: UV, b: UV, first: UV, second: UV, wanted: UV, text: Text,
           px: float) -> Layout:
    """Between two points ``a`` and ``b``, drawn from ``first`` to
    ``second``, the value as near ``wanted`` as its line goes."""
    way, length = _between(first, second)
    at = ((wanted[0] - first[0]) * way[0] + (wanted[1] - first[1]) * way[1])
    drawn = _straight(first, way, length, at, text, px)
    return Layout(_witness(a, first, px) + _witness(b, second, px)
                  + drawn.strokes, drawn.text)


def radial(centre: UV, radius: float, offset: UV, text: Text, px: float,
           across: bool) -> Layout:
    """A radius, or a diameter when ``across``.  With its value inside the
    circle the line runs out from the centre, or right across, to the rim.
    With it outside, the line ends in a level piece the value stands at the
    end of: a diameter still goes right across, an arrow at each side, and
    a radius has an arrow come in to the rim."""
    reach = math.hypot(*offset)
    way = (offset[0] / reach, offset[1] / reach) if reach > 1e-12 \
        else (1.0, 0.0)
    gap = text.reach(way)
    if reach < radius:
        start = -radius if across else 0.0
        front = (ARROW + 2.0) * px if across else 0.0
        low, high = start + front + gap, radius - (ARROW + 2.0) * px - gap
        if low <= high:
            return _straight(
                (centre[0] + way[0] * start, centre[1] + way[1] * start),
                way, radius - start,
                min(max(reach, low), high) - start, text, px, across)
    led = _led_out(centre, radius, offset, text, px, across)
    if led is not None:
        return led
    arrow = ARROW * px
    reach = max(reach, radius + arrow + TAIL * px + gap)

    def spot(s):
        return (centre[0] + way[0] * s, centre[1] + way[1] * s)
    return Layout([[spot(radius + arrow), spot(reach - gap)],
                   head(spot(radius), (-way[0], -way[1]), px)], spot(reach))


def _led_out(centre: UV, radius: float, offset: UV, text: Text,
             px: float, across: bool) -> Optional[Layout]:
    """With its value outside the circle, as Inventor draws it."""
    right = offset[0] * text.u[0] + offset[1] * text.v[0]
    side = 1.0 if right >= 0.0 else -1.0
    half = text.half_width + PAD
    beside = text.level(side * half)
    level = text.level(side * max(ELBOW - half, SHOULDER))
    if beside is None or level is None:
        return None
    # a circle too small for its arrows has them come in from outside
    inside = across and 2.0 * radius >= 3.0 * ARROW * px
    least = radius + (TAIL if inside else ARROW + TAIL) * px
    # where the line turns level, from the centre
    turn = (offset[0] - beside[0] - level[0], offset[1] - beside[1] - level[1])
    if (math.hypot(*turn) < least
            or turn[0] * offset[0] + turn[1] * offset[1] <= 0.0):
        # too near for the level piece: straight towards the value, which
        # moves out to leave room for it
        turn = offset
    reach = math.hypot(*turn)
    if reach < 1e-12:
        turn, reach = level, math.hypot(*level)
    way = (turn[0] / reach, turn[1] / reach)
    back = (-way[0], -way[1])
    reach = max(reach, least)

    def spot(s):
        return (centre[0] + way[0] * s, centre[1] + way[1] * s)
    turn = spot(reach)
    end = (turn[0] + level[0], turn[1] + level[1])
    near, far = spot(radius), spot(-radius)
    if inside:
        strokes = [[far, turn, end], head(near, way, px), head(far, back, px)]
    else:
        strokes = [[near, turn, end], head(near, back, px)]
        if across:
            strokes += [[spot(-radius - (ARROW + LOOSE) * px), far],
                        head(far, way, px)]
    return Layout(strokes, (end[0] + beside[0], end[1] + beside[1]))


def ring(centre: UV, inner: float, outer: float, offset: UV, text: Text,
         px: float) -> Layout:
    """The gap between two circles with one centre, along one ray."""
    reach = math.hypot(*offset)
    way = (offset[0] / reach, offset[1] / reach) if reach > 1e-12 \
        else (1.0, 0.0)
    return _straight((centre[0] + way[0] * inner, centre[1] + way[1] * inner),
                     way, outer - inner, reach - inner, text, px)


def crossing(a: Sequence[UV], b: Sequence[UV]) -> Optional[UV]:
    """Where two lines, run on, cross; None when they are parallel."""
    u, _ = _between(*a)
    v, _ = _between(*b)
    cross = u[0] * v[1] - u[1] * v[0]
    if abs(cross) < 1e-9:
        return None
    t = ((b[0][0] - a[0][0]) * v[1] - (b[0][1] - a[0][1]) * v[0]) / cross
    return (a[0][0] + u[0] * t, a[0][1] + u[1] * t)


def angle(corner: UV, start: float, sweep: float,
          sides: Sequence[Optional[Sequence[UV]]], wanted: UV, text: Text,
          px: float) -> Layout:
    """An angle of ``sweep`` radians anticlockwise from the direction
    ``start``, on an arc through ``wanted``.

    ``sides`` are the two lines, to run on out to the arc where they stop
    short of it; None for the horizontal a lone line is measured from.
    """
    dx, dy = wanted[0] - corner[0], wanted[1] - corner[1]
    radius = math.hypot(dx, dy)
    turn = 2.0 * math.pi
    if radius < 1e-9:                       # never placed
        radius, at = 45.0 * px, sweep / 2.0
    else:
        at = (math.atan2(dy, dx) - start) % turn
        # the angle opposite measures the same: the one the value is by
        middle = abs((at - sweep / 2.0 + math.pi) % turn - math.pi)
        if None not in sides and middle > math.pi / 2.0:
            start += math.pi
            at = (at - math.pi) % turn
        if at > sweep and at - sweep > turn - at:
            at -= turn                      # nearer the start, going back
    radius = max(radius, 25.0 * px)

    def spot(s, r=radius):
        a = start + s / radius
        return (corner[0] + r * math.cos(a), corner[1] + r * math.sin(a))

    def along(s):
        a = start + s / radius
        return (-math.sin(a), math.cos(a))

    parts, arrows, at = _spread(sweep * radius, at * radius,
                                lambda s: text.reach(along(s)), px)
    strokes = []
    for a, b in parts:
        if b - a > 1e-9:
            steps = max(1, int(math.ceil((b - a) / radius
                                         / math.radians(4.0))))
            strokes.append([spot(a + (b - a) * i / steps)
                            for i in range(steps + 1)])
    for s, d in arrows:
        # turned to the chord of the arc it lies on, or it leans off it
        way = along(s - d * ARROW * px / 2.0)
        strokes.append(head(spot(s), (way[0] * d, way[1] * d), px))
    for s, side in ((0.0, sides[0]), (sweep * radius, sides[1])):
        ray = (math.cos(start + s / radius), math.sin(start + s / radius))
        if side is None:
            low = high = 0.0
        else:
            reach = [(p[0] - corner[0]) * ray[0] + (p[1] - corner[1]) * ray[1]
                     for p in side]
            low, high = min(reach), max(0.0, max(reach))
        if high + CLEAR * px < radius:
            ends = (high + (CLEAR * px if side is not None else 0.0),
                    radius + PAST * px)
        elif low - CLEAR * px > radius:
            ends = (radius - PAST * px, low - CLEAR * px)
        else:
            continue
        strokes.append([(corner[0] + ray[0] * r, corner[1] + ray[1] * r)
                        for r in ends])
    return _broken(strokes, spot(at), text)
