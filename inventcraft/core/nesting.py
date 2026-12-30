"""Nesting: flat shapes laid out on sheets, close together, by their outline.

Two ways of it.  By **true shape** a part may lie in the bay of another, or
in a hole of it, turned as far as it is let.  By **straight cuts** every
part is its box and each cut goes from edge to edge of the piece it is made
in, which is all a panel saw or a guillotine can do.

How the true shape works.  Every outline is split into convex pieces.  Where
a piece B may not go beside a piece A already lying there is itself convex:
the set of half planes ``n . p < hA(n) + h-B(n) + gap`` over the normals of
both, ``h`` being how far a shape reaches along ``n``.  So whether a place is
free is a few products, with no polygon ever clipped, and two parts that fit
to the hair do fit.  The places worth trying are where two of those lines
cross.  A coarse grid only says where to look: a cell is struck out when all
of it is taken for certain, never because it might be.

The order the parts go down in decides most of it, so many are tried for the
time there is, the best kept.  Nothing here knows about OpenCASCADE or Qt.
"""

from __future__ import annotations

import heapq
import math
import random
import time
from dataclasses import dataclass, field
from typing import (Callable, Dict, Hashable, List, Optional, Sequence, Tuple)

import numpy as np

Point = Tuple[float, float]
Ring = Sequence[Point]

# how much of a touch is no overlap, in mm
TOUCH = 1e-6
# directions the parts are pushed in, one picked for each try
PUSHES = ((1.0, 0.02), (0.02, 1.0), (1.0, 0.3), (0.3, 1.0), (1.0, 1.0))
# lines two corners apart are rounded by at least this many
ROUNDING = math.radians(46.0)


@dataclass
class Item:
    """One part to lay down."""

    key: Hashable = 0
    # its outline, then its holes, each a ring of points not closed
    rings: Sequence[Ring] = ()
    # how it may lie, in degrees
    turns: Sequence[float] = (0.0, 90.0, 180.0, 270.0)
    # how far the points may be off the true curve
    slack: float = 0.0
    # parts with the same one are the same shape, and are worked out once
    shape: Hashable = None


@dataclass
class Stock:
    """Sheets of one size, already without the margin round them."""

    width: float = 0.0
    height: float = 0.0
    count: Optional[int] = None         # None: as many as it takes


@dataclass
class Placed:
    key: Hashable
    sheet: int
    x: float
    y: float
    turn: float


@dataclass
class Layout:
    """What came out."""

    placed: List[Placed] = field(default_factory=list)
    # which stock each sheet used was, by its place in the list given
    sheets: List[int] = field(default_factory=list)
    left_out: List[Hashable] = field(default_factory=list)
    # straight cuts: for every sheet, in order, (x0, y0, x1, y1)
    cuts: List[List[Tuple[float, float, float, float]]] = \
        field(default_factory=list)
    # the biggest piece left whole, (sheet, x0, y0, x1, y1)
    offcut: Optional[Tuple[int, float, float, float, float]] = None
    score: Tuple = ()
    tries: int = 0


class Cancelled(Exception):
    """Told to stop in the middle of a try."""


# ------------------------------------------------------------- shapes


def ring_area(ring: Ring) -> float:
    """Positive when it runs anticlockwise."""
    p = np.asarray(ring, float)
    q = np.roll(p, -1, axis=0)
    return float(np.sum(p[:, 0] * q[:, 1] - q[:, 0] * p[:, 1])) / 2.0


def shape_area(rings: Sequence[Ring]) -> float:
    return abs(ring_area(rings[0])) - sum(abs(ring_area(r))
                                          for r in rings[1:])


def _tidy(ring: Ring, anticlockwise: bool) -> List[Point]:
    """Without doubled points or points in the middle of a straight."""
    out: List[Point] = []
    for x, y in ring:
        if not out or math.hypot(x - out[-1][0], y - out[-1][1]) > 1e-7:
            out.append((float(x), float(y)))
    while len(out) > 1 and math.dist(out[0], out[-1]) <= 1e-7:
        out.pop()
    kept = []
    for i, b in enumerate(out):
        a, c = out[i - 1], out[(i + 1) % len(out)]
        reach = math.dist(a, b) * math.dist(b, c)
        if abs(_turn(a, b, c)) > 1e-9 * max(reach, 1e-9):
            kept.append(b)
    if len(kept) > 2 and (ring_area(kept) > 0) != anticlockwise:
        kept.reverse()
    return kept


def _turn(a: Point, b: Point, c: Point) -> float:
    return (b[0] - a[0]) * (c[1] - b[1]) - (b[1] - a[1]) * (c[0] - b[0])


def _in_triangle(p: Point, a: Point, b: Point, c: Point) -> bool:
    return (_turn(a, b, p) >= -1e-12 and _turn(b, c, p) >= -1e-12
            and _turn(c, a, p) >= -1e-12)


def _bridged(rings: Sequence[Ring]) -> List[Point]:
    """One ring of an outline and its holes, joined by a slit to each."""
    outer = _tidy(rings[0], True)
    holes = [h for h in (_tidy(r, False) for r in rings[1:]) if len(h) > 2]
    holes.sort(key=lambda h: max(p[0] for p in h), reverse=True)
    for hole in holes:
        k = max(range(len(hole)), key=lambda i: hole[i][0])
        m = hole[k]
        # the nearest edge straight out to the right, and of it the end
        # that is farther right; anything in the way is nearer in angle
        best, at, end = math.inf, None, -1
        n = len(outer)
        for i in range(n):
            a, b = outer[i], outer[(i + 1) % n]
            if (a[1] > m[1]) == (b[1] > m[1]) or a[1] == b[1]:
                if not (a[1] == m[1] and a[0] >= m[0]):
                    continue
                x = a[0]
            else:
                x = a[0] + (m[1] - a[1]) * (b[0] - a[0]) / (b[1] - a[1])
            if m[0] - 1e-12 <= x < best:
                best, at = x, (x, m[1])
                end = i if a[0] > b[0] or a[1] == m[1] else (i + 1) % n
        if at is None:
            continue                    # a hole that is not inside: no hole
        p = outer[end]
        if p != at:
            tri = (m, at, p) if _turn(m, at, p) > 0 else (m, p, at)
            near = (math.atan2(abs(p[1] - m[1]), p[0] - m[0]),
                    math.dist(p, m))
            for i in range(n):
                q = outer[i]
                if q == p or not _in_triangle(q, *tri):
                    continue
                a, c = outer[i - 1], outer[(i + 1) % n]
                if _turn(a, q, c) > 0 and q != p:
                    continue            # it sticks out: it hides nothing
                now = (math.atan2(abs(q[1] - m[1]), q[0] - m[0]),
                       math.dist(q, m))
                if now < near:
                    near, end = now, i
        # a point the slits already meet at stands there more than once:
        # the one whose corner the new slit is inside of
        same = [i for i in range(n) if outer[i] == outer[end]]
        for i in same:
            a, b, c = outer[i - 1], outer[i], outer[(i + 1) % n]
            wide = _turn(a, b, c) < 0
            left, right = _turn(a, b, m) > 0, _turn(b, c, m) > 0
            if (left or right) if wide else (left and right):
                end = i
                break
        outer = (outer[:end + 1] + hole[k:] + hole[:k + 1] + outer[end:])
    return outer


def _triangles(ring: List[Point]) -> List[Tuple[Point, Point, Point]]:
    """Ears cut off one at a time, the fattest first."""
    left = list(range(len(ring)))
    out = []

    def ear(k: int) -> float:
        """How good an ear, below nought if it is none."""
        a, b, c = (ring[left[k - 1]], ring[left[k]],
                   ring[left[(k + 1) % len(left)]])
        twice = _turn(a, b, c)
        if twice <= 0:
            return -1.0
        for i in left:
            p = ring[i]
            if p != a and p != b and p != c and _in_triangle(p, a, b, c):
                return -1.0
        return twice / (max(math.dist(a, b), math.dist(b, c),
                            math.dist(c, a)) ** 2)

    worth = [ear(k) for k in range(len(left))]
    while len(left) > 3:
        k = max(range(len(left)), key=worth.__getitem__)
        a, b, c = (ring[left[k - 1]], ring[left[k]],
                   ring[left[(k + 1) % len(left)]])
        if worth[k] <= 0:
            # only slivers left: one of no area goes, nothing else may
            k = min(range(len(left)), key=lambda i: abs(_turn(
                ring[left[i - 1]], ring[left[i]],
                ring[left[(i + 1) % len(left)]])))
        else:
            out.append((a, b, c))
        del left[k], worth[k]
        for j in (k - 1, k % len(left)):
            j %= len(left)
            worth[j] = ear(j)
    if len(left) == 3 and _turn(*(ring[i] for i in left)) > 0:
        out.append(tuple(ring[i] for i in left))
    return out


def convex_pieces(rings: Sequence[Ring]) -> List[np.ndarray]:
    """The shape as convex pieces, anticlockwise, that cover it exactly."""
    ring = _bridged(rings)
    if len(ring) < 3:
        return []
    pieces: List[Optional[List[Point]]] = [
        list(t) for t in _triangles(ring)]
    # two pieces with a side in common become one where that is convex
    edges: Dict[Tuple[Point, Point], int] = {}
    for i, piece in enumerate(pieces):
        for a, b in zip(piece, piece[1:] + piece[:1]):
            edges[(a, b)] = i
    for a, b in sorted(edges, key=lambda e: -math.dist(*e)):
        i, j = edges.get((a, b), -1), edges.get((b, a), -1)
        if i < 0 or j < 0 or i == j:
            continue
        one, two = pieces[i], pieces[j]
        s, t = one.index(b), two.index(a)
        joined = one[s:] + one[:s] + (two[t:] + two[:t])[1:-1]
        n = len(joined)
        if any(_turn(joined[k - 1], joined[k], joined[(k + 1) % n])
               < -1e-9 for k in range(n)):
            continue
        pieces[i], pieces[j] = joined, None
        for c, d in zip(joined, joined[1:] + joined[:1]):
            edges[(c, d)] = i
        edges.pop((a, b), None)
        edges.pop((b, a), None)
    return [np.array(_tidy(p, True)) for p in pieces
            if p is not None and len(_tidy(p, True)) > 2]


def simpler(rings: Sequence[Ring], budget: float = 0.02,
            enough: int = 8) -> List[List[Point]]:
    """The shape with its small dents filled: never less than the shape,
    and no more than ``budget`` of its area on top.  Each dent is one more
    convex piece, and a gear or a round hole is little else.  ``enough``
    dents are left alone."""
    out = [_tidy(rings[0], True)] + [
        h for h in (_tidy(r, False) for r in rings[1:]) if len(h) > 2]
    left = budget * shape_area(out)

    def dent(ring, k):
        """What filling the corner ``k`` adds, or None where it is none."""
        a, b, c = ring[k - 1], ring[k], ring[(k + 1) % len(ring)]
        twice = _turn(a, b, c)
        return -twice / 2.0 if twice < 0 else None

    dents = [(d, r, ring[k]) for r, ring in enumerate(out)
             for k in range(len(ring))
             for d in (dent(ring, k),) if d is not None]
    many = len(dents)
    heapq.heapify(dents)
    while dents and many > enough:
        area, r, point = heapq.heappop(dents)
        ring = out[r]
        if point not in ring or len(ring) < 4:
            continue
        k = ring.index(point)
        now = dent(ring, k)
        if now is None or abs(now - area) > 1e-9 * max(1.0, area):
            if now is not None:
                heapq.heappush(dents, (now, r, point))
            continue
        if area > left:
            break
        a, c = ring[k - 1], ring[(k + 1) % len(ring)]
        if any(q not in (a, point, c) and _in_triangle(q, a, c, point)
               for other in out for q in other):
            continue                    # something stands in the dent
        left -= area
        many -= 1
        del ring[k]
        for q in (a, c):
            j = ring.index(q)
            d = dent(ring, j)
            if d is not None:
                heapq.heappush(dents, (d, r, q))
    return out


def turned(points: np.ndarray, degrees: float) -> np.ndarray:
    """Round the origin; a quarter turn to the last digit."""
    quarter = degrees / 90.0
    if abs(quarter - round(quarter)) < 1e-12:
        c, s = ((1, 0), (0, 1), (-1, 0), (0, -1))[int(round(quarter)) % 4]
    else:
        c, s = math.cos(math.radians(degrees)), math.sin(
            math.radians(degrees))
    return points @ np.array([[c, s], [-s, c]], float)


class _Shape:
    """One shape at one turn."""

    def __init__(self, pieces: Sequence[np.ndarray], outline: np.ndarray,
                 slack: float) -> None:
        self.pieces = pieces
        self.low = outline.min(axis=0)
        self.high = outline.max(axis=0)
        self.size = self.high - self.low
        self.slack = slack
        self.normals = []
        for p in pieces:
            d = np.roll(p, -1, axis=0) - p
            n = np.column_stack((d[:, 1], -d[:, 0]))
            self.normals.append(n / np.linalg.norm(n, axis=1)[:, None])


def _forbidden(a: _Shape, b: _Shape, gap: float
               ) -> Tuple[np.ndarray, np.ndarray]:
    """Where ``b`` may not be put from ``a``: for each pair of pieces the
    normals of a convex region and how far out it goes along them.  All as
    long as the longest, the short ones filled with their first line."""
    gap = gap + a.slack + b.slack
    found = []
    for pa, na in zip(a.pieces, a.normals):
        for pb, nb in zip(b.pieces, b.normals):
            n = np.concatenate((na, -nb))
            angle = np.arctan2(n[:, 1], n[:, 0])
            order = np.argsort(angle)
            n, angle = n[order], angle[order]
            step = np.diff(np.append(angle, angle[0] + 2 * math.pi))
            keep = step > 1e-9
            keep[-1] = keep[-1] or not keep.any()
            n, angle, step = n[keep], angle[keep], step[keep]
            if gap > 0:
                more = [ang + wide * k / count
                        for ang, wide in zip(angle, step)
                        for count in (int(math.ceil(wide / ROUNDING)),)
                        for k in range(1, count)]
                if more:
                    n = np.concatenate((n, np.column_stack(
                        (np.cos(more), np.sin(more)))))
            found.append((n, (n @ pa.T).max(axis=1)
                          + (n @ -pb.T).max(axis=1) + gap))
    most = max(len(n) for n, _h in found)
    normals = np.empty((len(found), most, 2))
    reach = np.empty((len(found), most))
    for i, (n, h) in enumerate(found):
        normals[i, :len(n)], reach[i, :len(n)] = n, h
        normals[i, len(n):], reach[i, len(n):] = n[0], h[0]
    return normals, reach


# ------------------------------------------------------ one sheet filling


class _Region:
    """Where one shape at one turn may still go on a sheet."""

    def __init__(self, sheet: "_SheetNow", shape: _Shape) -> None:
        self.sheet, self.shape = sheet, shape
        self.seen = 0                   # how many of the sheet's are in it
        # its own origin goes from here to here
        self.low = shape.slack - shape.low
        self.high = np.array((sheet.width, sheet.height)) - shape.high \
            - shape.slack
        self.fits = bool(np.all(self.high - self.low > -TOUCH))
        self.high = np.maximum(self.high, self.low)
        cell = self.cell = sheet.cell
        self.nx, self.ny = (max(1, int(math.ceil(v / cell - 1e-9)))
                            for v in self.high - self.low)
        self.free = np.ones((self.ny, self.nx), bool)
        # the best place in a cell, good until something lies down near it
        self.known = np.zeros((self.ny, self.nx), bool)
        self.spots = np.zeros((self.ny, self.nx, 3))
        # the lines of every pair, on the sheet, by how many each has
        self.lines: Dict[int, List[np.ndarray]] = {}
        self.held: Dict[int, Tuple[np.ndarray, np.ndarray]] = {}

    def catch_up(self) -> None:
        put = self.sheet.put
        while self.seen < len(put):
            other, x, y = put[self.seen]
            self.seen += 1
            normals, reach = self.sheet.forbidden(other, self.shape)
            reach = reach + normals @ np.array((x, y))
            many = normals.shape[1]
            old = self.held.get(many)
            self.held[many] = (normals, reach) if old is None else (
                np.concatenate((old[0], normals)),
                np.concatenate((old[1], reach)))
            self._strike(other, x, y, normals, reach)

    def _strike(self, other: _Shape, x: float, y: float,
                normals: np.ndarray, reach: np.ndarray) -> None:
        """Take out the cells that lie whole in one of these regions."""
        cell, room = self.cell, self.sheet.gap + other.slack \
            + self.shape.slack
        low = (np.array((x, y)) + other.low - self.shape.high - room
               - self.low) / cell
        high = (np.array((x, y)) + other.high - self.shape.low + room
                - self.low) / cell
        i0, i1 = max(0, int(low[0])), min(self.nx, int(high[0]) + 1)
        j0, j1 = max(0, int(low[1])), min(self.ny, int(high[1]) + 1)
        if i0 >= i1 or j0 >= j1:
            return
        self.known[j0:j1, i0:i1] = False
        # as far as the farthest corner of a cell from its middle; across
        # each row a convex region is one run of cells
        n = normals.reshape(-1, 2)
        limit = (reach - cell / 2.0 * np.abs(normals).sum(axis=2)
                 - TOUCH).reshape(-1)
        ys = self.low[1] + (np.arange(j0, j1) + 0.5) * cell
        left = limit[:, None] - n[:, 1, None] * ys[None, :]
        nx = n[:, 0, None]
        with np.errstate(divide="ignore", invalid="ignore"):
            at = (left / nx - self.low[0]) / cell - 0.5
        level = np.abs(nx) < 1e-12
        none = level & (left <= 0.0)
        first = np.where(level | (nx > 0), -np.inf, at)
        last = np.where(level | (nx < 0), np.inf, at)
        first[np.broadcast_to(none, first.shape)] = np.inf
        shape = (*reach.shape, j1 - j0)
        first = np.floor(first.reshape(shape).max(axis=1)) + 1.0
        last = np.ceil(last.reshape(shape).min(axis=1)) - 1.0
        first = np.clip(first, i0, i1).astype(int)
        last = np.clip(last, i0 - 1, i1 - 1).astype(int)
        pair, row = np.nonzero(last >= first)
        if not len(pair):
            return
        runs = np.zeros((j1 - j0, i1 - i0 + 1), int)
        np.add.at(runs, (row, first[pair, row] - i0), 1)
        np.add.at(runs, (row, last[pair, row] - i0 + 1), -1)
        self.free[j0:j1, i0:i1] &= np.cumsum(runs, axis=1)[:, :-1] <= 0

    def best(self, push: Sequence[float], stop: float = math.inf
             ) -> Optional[Tuple[float, float, float]]:
        """The free place farthest back along ``push``: (how far, x, y)."""
        if not self.fits:
            return None
        self.catch_up()
        rows, columns = np.nonzero(self.free)
        if not len(rows):
            return None
        px, py = push
        cell = self.cell
        ahead = (px * (self.low[0] + columns * cell)
                 + py * (self.low[1] + rows * cell))
        known = self.known[rows, columns]
        ahead[known] = self.spots[rows[known], columns[known], 0]
        found, value = None, stop
        # the first few, and the rest only if none of them did
        begin, many = 0, 64
        order = np.argpartition(ahead, many)[:many] \
            if len(ahead) > many else np.arange(len(ahead))
        order = order[np.argsort(ahead[order], kind="stable")]
        while True:
            for k in order[begin:]:
                if ahead[k] >= value - 1e-9:
                    return found
                self.sheet.tick()
                j, i = rows[k], columns[k]
                if self.known[j, i]:
                    at = tuple(self.spots[j, i].tolist())
                else:
                    at = self._in_cell(self.low[0] + i * cell,
                                       self.low[1] + j * cell, px, py)
                    if at is None:
                        self.free[j, i] = False
                    else:
                        self.known[j, i] = True
                        self.spots[j, i] = at
                if at is not None and at[0] < value - 1e-9:
                    found, value = at, at[0]
            if len(order) == len(ahead):
                return found
            begin, many = len(order), len(order) * 8
            whole = np.argsort(ahead, kind="stable")
            order = whole[:many]

    def _in_cell(self, x0: float, y0: float, px: float, py: float
                 ) -> Optional[Tuple[float, float, float]]:
        """The best free point of one cell, or None if it has none."""
        x1 = min(x0 + self.cell, float(self.high[0]))
        y1 = min(y0 + self.cell, float(self.high[1]))
        cx, cy = (x0 + x1) / 2.0, (y0 + y1) / 2.0
        rx, ry = (x1 - x0) / 2.0, (y1 - y0) / 2.0
        near, crossing = [], []
        for normals, reach in self.held.values():
            middle = normals[:, :, 0] * cx + normals[:, :, 1] * cy - reach
            wide = np.abs(normals[:, :, 0]) * rx \
                + np.abs(normals[:, :, 1]) * ry
            # a region counts unless one of its lines leaves all outside
            of = np.nonzero(((middle - wide) < -TOUCH).all(axis=1))[0]
            if not len(of):
                continue
            m, w = middle[of], wide[of]
            across = (m + w) > -TOUCH
            if not across.any(axis=1).all():
                return None             # one has the whole cell
            near.append((normals[of], reach[of]))
            crossing.append(np.concatenate(
                (normals[of][across], reach[of][across][:, None]), axis=1))
        corners = np.array(((x0, y0), (x1, y0), (x0, y1), (x1, y1)))
        if not near:
            return (px * x0 + py * y0, x0, y0)
        lines = np.concatenate(crossing + [np.array(
            ((-1.0, 0.0, -x0), (1.0, 0.0, x1),
             (0.0, -1.0, -y0), (0.0, 1.0, y1)))])
        if len(lines) > 12:
            lines = np.unique(np.round(lines, 9), axis=0)
        i, j = np.triu_indices(len(lines), 1)
        a, b = lines[i], lines[j]
        cross = a[:, 0] * b[:, 1] - a[:, 1] * b[:, 0]
        ok = np.abs(cross) > 1e-9
        a, b, cross = a[ok], b[ok], cross[ok]
        x = (a[:, 2] * b[:, 1] - b[:, 2] * a[:, 1]) / cross
        y = (a[:, 0] * b[:, 2] - b[:, 0] * a[:, 2]) / cross
        inside = ((x > x0 - TOUCH) & (x < x1 + TOUCH)
                  & (y > y0 - TOUCH) & (y < y1 + TOUCH))
        points = np.concatenate((corners, np.column_stack(
            (np.clip(x[inside], x0, x1), np.clip(y[inside], y0, y1)))))
        clear = np.ones(len(points), bool)
        for normals, reach in near:
            far = (normals @ points.T - reach[:, :, None]).max(axis=1)
            clear &= (far > -2.0 * TOUCH).all(axis=0)
        if not clear.any():
            return None
        points = points[clear]
        value = points @ np.array((px, py))
        k = int(np.argmin(value))
        return (float(value[k]), float(points[k, 0]), float(points[k, 1]))


class _SheetNow:
    """A sheet being filled."""

    def __init__(self, solver: "TrueShape", stock: int) -> None:
        self.stock = stock
        self.width = solver.stocks[stock].width
        self.height = solver.stocks[stock].height
        self.gap, self.cell = solver.gap, solver.cell
        self.forbidden, self.tick = solver.forbidden, solver.tick
        self.put: List[Tuple[_Shape, float, float]] = []
        self.regions: Dict[int, _Region] = {}

    def region(self, shape: _Shape) -> _Region:
        found = self.regions.get(id(shape))
        if found is None:
            found = self.regions[id(shape)] = _Region(self, shape)
        return found

    def add(self, shape: _Shape, x: float, y: float) -> None:
        self.put.append((shape, x, y))

    def offcut(self, roughly: bool = True
               ) -> Tuple[float, float, float, float]:
        """The biggest rectangle with nothing of any part's box in it, to
        a hundredth of the sheet or exactly."""
        boxes = np.array([
            (x + s.low[0] - self.gap, y + s.low[1] - self.gap,
             x + s.high[0] + self.gap, y + s.high[1] + self.gap)
            for s, x, y in self.put])
        if roughly and len(boxes) > 30:
            step = np.array((self.width, self.height)) / 100.0
            boxes = np.column_stack((np.floor(boxes[:, :2] / step) * step,
                                     np.ceil(boxes[:, 2:] / step) * step))
        return empty_box(self.width, self.height, boxes)


def empty_box(width: float, height: float,
              boxes: Sequence[Sequence[float]]
              ) -> Tuple[float, float, float, float]:
    """The biggest rectangle of a sheet clear of all the boxes."""
    b = np.array(boxes, float).reshape(-1, 4)
    xs = np.unique(np.clip(np.concatenate(
        ((0.0, width), b[:, 0], b[:, 2])), 0.0, width))
    ys = np.unique(np.clip(np.concatenate(
        ((0.0, height), b[:, 1], b[:, 3])), 0.0, height))
    taken = np.zeros((len(ys) - 1, len(xs) - 1), bool)
    for x0, y0, x1, y1 in b:
        taken[np.searchsorted(ys, y0):np.searchsorted(ys, y1),
              np.searchsorted(xs, x0):np.searchsorted(xs, x1)] = True
    wide = np.diff(xs)
    best, found = 0.0, (0.0, 0.0, 0.0, 0.0)
    for low in range(len(ys) - 1):
        if (ys[-1] - ys[low]) * width <= best:
            break
        clear = np.ones(len(wide), bool)
        for high in range(low, len(ys) - 1):
            clear &= ~taken[high]
            if not clear.any():
                break
            tall = ys[high + 1] - ys[low]
            # the widest run of clear columns
            total = np.concatenate(((0.0,), np.cumsum(np.where(clear, wide,
                                                               0.0))))
            since = np.maximum.accumulate(np.concatenate(
                ((0.0,), np.where(clear, 0.0, total[1:]))))
            k = int(np.argmax(total - since))
            run = total[k] - since[k]
            if run * tall > best:
                best = float(run * tall)
                found = (float(xs[k] - run), float(ys[low]), float(xs[k]),
                         float(ys[high + 1]))
    return found


def _box_area(box: Sequence[float]) -> float:
    return max(0.0, box[2] - box[0]) * max(0.0, box[3] - box[1])


# ------------------------------------------------------------- the search


class _Search:
    """Try after try until the time is up, the best one kept."""

    def __init__(self, items: Sequence[Item], stocks: Sequence[Stock],
                 gap: float = 0.0, seed: int = 1) -> None:
        self.items, self.stocks = list(items), list(stocks)
        self.gap = max(0.0, gap)
        self.random = random.Random(seed)
        self.cancelled: Callable[[], bool] = lambda: False
        self.best: Optional[Layout] = None
        self._ticks = 0

    def tick(self) -> None:
        self._ticks += 1
        if self._ticks % 64 == 0 and self.cancelled():
            raise Cancelled()

    def sizes(self) -> List[float]:
        """What the order starts from, one figure for each item."""
        raise NotImplementedError

    def attempt(self, order: Sequence[int], first: bool) -> Optional[Layout]:
        raise NotImplementedError

    def start(self, seconds: float, progress) -> None:
        """Anything to begin from that is quicker to come by."""

    def run(self, seconds: float = 10.0,
            progress: Optional[Callable[[Layout], None]] = None,
            cancelled: Optional[Callable[[], bool]] = None,
            tries: Optional[int] = None) -> Layout:
        """The best layout found.  The first try is always finished, unless
        it is told to stop: then what there is comes back, maybe nothing."""
        if cancelled is not None:
            self.cancelled = cancelled
        begun = time.monotonic()
        if not self.items or not self.stocks:
            return Layout(left_out=[i.key for i in self.items])
        self.start(seconds, progress)
        size = self.sizes()
        held = sorted(range(len(self.items)), key=lambda i: -size[i])
        done = 0
        best_order = held
        while True:
            order = held if done == 0 else self._another(best_order, size,
                                                         done)
            try:
                found = self.attempt(order, done == 0)
            except Cancelled:
                break
            done += 1
            if found is not None and (self.best is None
                                      or found.score < self.best.score):
                self.best, best_order = found, order
                if progress is not None:
                    found.tries = done
                    progress(found)
            if (tries is not None and done >= tries) or self.cancelled() \
                    or (tries is None and time.monotonic() - begun
                        >= seconds):
                break
        if self.best is None:
            return Layout(left_out=[i.key for i in self.items])
        self.best.tries = done
        self.finish(self.best)
        return self.best

    def finish(self, best: Layout) -> None:
        """What is only worth working out for the one kept."""

    def _another(self, best: Sequence[int], size: Sequence[float],
                 done: int) -> List[int]:
        rnd = self.random
        if done % 3 == 0:               # afresh, big ones still ahead
            spread = rnd.uniform(0.05, 0.6)
            worth = [s * rnd.uniform(1.0 - spread, 1.0 + spread)
                     for s in size]
            return sorted(range(len(size)), key=lambda i: -worth[i])
        order = list(best)              # the best one, a little changed
        for _ in range(rnd.randint(1, 3)):
            i, j = rnd.randrange(len(order)), rnd.randrange(len(order))
            if rnd.random() < 0.5:
                order[i], order[j] = order[j], order[i]
            else:
                order.insert(j, order.pop(i))
        return order

    def _stock_order(self) -> List[int]:
        """The sizes of sheet in the order they are reached for."""
        order = list(range(len(self.stocks)))
        if len(order) > 1:
            way = self.random.random()
            if way < 0.4:
                order.sort(key=lambda i: -self.stocks[i].width
                           * self.stocks[i].height)
            elif way < 0.7:
                order.sort(key=lambda i: self.stocks[i].width
                           * self.stocks[i].height)
            else:
                self.random.shuffle(order)
        return order

    def _score(self, sheets: Sequence[int], left_out: float,
               offcut: float) -> Tuple:
        """Everything on first, then the least sheet, then the biggest
        piece left over."""
        return (round(left_out, 3), round(sum(
            self.stocks[s].width * self.stocks[s].height for s in sheets), 3),
            len(sheets), -round(offcut, 3))


class TrueShape(_Search):
    """Nesting by the outline."""

    def __init__(self, items: Sequence[Item], stocks: Sequence[Stock],
                 gap: float = 0.0, seed: int = 1,
                 kept: Sequence[Placed] = (),
                 opened: Sequence[int] = ()) -> None:
        """``kept``: items that lie where they are and stay there, on the
        first sheets, ``opened`` saying which stock each of those is."""
        super().__init__(items, stocks, gap, seed)
        self.opened = list(opened)
        self._pieces: Dict[Hashable, List[np.ndarray]] = {}
        self._shapes: Dict[Tuple[Hashable, float], _Shape] = {}
        self._turns: Dict[Hashable, List[float]] = {}
        self._pairs: Dict[Tuple[int, int], Tuple[np.ndarray,
                                                 np.ndarray]] = {}
        by_key = {item.key: item for item in self.items}
        # a hole nothing goes in is as good as filled
        self._smallest = min((self._across(i) for i in self.items),
                             default=0.0)
        self.kept = [(p, self.shape(by_key[p.key], p.turn))
                     for p in kept if p.key in by_key]
        still = {p.key for p, _s in self.kept}
        self.fixed = still
        self.items = [i for i in self.items if i.key not in still]
        self.seed = seed
        self.area = [shape_area(i.rings) for i in self.items]
        self.cell = 1.0
        if self.stocks:
            longest = max(max(s.width, s.height) for s in self.stocks)
            small = min((float(self.shape(i, i.turns[0]).size.min())
                         for i in self.items), default=longest)
            self.cell = min(longest / 100.0, max(longest / 300.0,
                                                 small / 3.0))

    @staticmethod
    def _across(item: Item) -> float:
        """How narrow it is, the narrowest way."""
        p = np.array(item.rings[0], float)
        way = np.radians(np.arange(0.0, 180.0, 7.5))
        reach = p @ np.array((np.cos(way), np.sin(way)))
        return float(np.ptp(reach, axis=0).min()) * 0.98

    def _ways(self, item: Item) -> List[float]:
        """Its turns, without those it looks the same in."""
        name = (item.shape if item.shape is not None else ("own", item.key),
                tuple(item.turns))
        found = self._turns.get(name)
        if found is None:
            found, seen = [], set()
            for turn in item.turns:
                look = []
                p = turned(np.array(item.rings[0], float), turn)
                low = p.min(axis=0)
                for ring in item.rings:
                    q = np.round(turned(np.array(ring, float), turn) - low,
                                 3) + 0.0
                    look.append(tuple(sorted(map(tuple, q.tolist()))))
                look = tuple(look)
                if look not in seen:
                    seen.add(look)
                    found.append(turn)
            self._turns[name] = found
        return found

    def _worked(self, item: Item) -> List[np.ndarray]:
        least = self._smallest + 2.0 * self.gap
        return convex_pieces(simpler([item.rings[0]] + [
            r for r in item.rings[1:]
            if min(np.ptp(np.array(r, float), axis=0)) >= least]))

    def shape(self, item: Item, turn: float) -> _Shape:
        name = item.shape if item.shape is not None else ("own", item.key)
        found = self._shapes.get((name, turn))
        if found is None:
            pieces = self._pieces.get(name)
            if pieces is None:
                pieces = self._pieces[name] = self._worked(item)
                if not pieces:
                    raise ValueError("%s has no outline" % (item.key,))
            found = self._shapes[(name, turn)] = _Shape(
                [turned(p, turn) for p in pieces],
                turned(np.array(item.rings[0], float), turn), item.slack)
        return found

    def start(self, seconds: float, progress) -> None:
        # laid out by boxes is laid out well enough to begin from, and with
        # square parts it is hard to better
        if self.kept:
            return
        boxes = StraightCuts(self.items, self.stocks, self.gap, self.seed)
        found = boxes.run(min(2.0, 0.1 * seconds), None, self.cancelled)
        if found.placed:
            found.cuts = []
            self.best = found
            if progress is not None:
                progress(found)

    def forbidden(self, a: _Shape, b: _Shape
                  ) -> Tuple[np.ndarray, np.ndarray]:
        found = self._pairs.get((id(a), id(b)))
        if found is None:
            found = self._pairs[(id(a), id(b))] = _forbidden(a, b, self.gap)
        return found

    def sizes(self) -> List[float]:
        return [float(np.prod(self.shape(i, i.turns[0]).size))
                for i in self.items]

    def attempt(self, order: Sequence[int], first: bool) -> Optional[Layout]:
        push = PUSHES[0] if first else self.random.choice(PUSHES)
        far = first or self.random.random() < 0.7
        stock_order = self._stock_order()
        if first:
            stock_order = list(range(len(self.stocks)))
        sheets: List[_SheetNow] = []
        used = [0] * len(self.stocks)
        for s in self.opened:
            sheets.append(_SheetNow(self, s))
            used[s] += 1
        for p, shape in self.kept:
            sheets[p.sheet].add(shape, p.x, p.y)
        out = Layout()
        missed, full = 0.0, set()
        # a shape that no longer went on a sheet will not go there later
        for index in order:
            item = self.items[index]
            name = item.shape if item.shape is not None else ("own",
                                                              item.key)
            name = (name, tuple(item.turns))
            done = False
            for at, sheet in enumerate(sheets):
                if (at, name) in full:
                    continue
                if self._lay(sheet, at, item, push, far, out):
                    done = True
                    break
                full.add((at, name))
            if done:
                continue
            for s in stock_order:
                stock = self.stocks[s]
                if stock.count is not None and used[s] >= stock.count:
                    continue
                sheet = _SheetNow(self, s)
                if self._lay(sheet, len(sheets), item, push, far, out):
                    sheets.append(sheet)
                    used[s] += 1
                    done = True
                    break
            if not done:
                out.left_out.append(item.key)
                missed += self.area[index]
            elif self.best is not None and self._score(
                    [s.stock for s in sheets], missed, math.inf) \
                    > self.best.score:
                return None             # worse already
        out.sheets = [s.stock for s in sheets]
        if self.best is None or self._score(out.sheets, missed, math.inf) \
                <= self.best.score:
            left = [(i, *s.offcut()) for i, s in enumerate(sheets)]
            if left:
                out.offcut = max(left, key=lambda b: _box_area(b[1:]))
        out.score = self._score(out.sheets, missed, _box_area(
            out.offcut[1:]) if out.offcut else 0.0)
        return out

    def finish(self, best: Layout) -> None:
        by_key = {i.key: i for i in self.items}
        left = []
        for at, stock in enumerate(best.sheets):
            sheet = _SheetNow(self, stock)
            for p, shape in self.kept:
                if p.sheet == at:
                    sheet.add(shape, p.x, p.y)
            for p in best.placed:
                if p.sheet == at:
                    sheet.add(self.shape(by_key[p.key], p.turn), p.x, p.y)
            left.append((at, *sheet.offcut(False)))
        if left:
            best.offcut = max(left, key=lambda b: _box_area(b[1:]))

    def _lay(self, sheet: _SheetNow, at: int, item: Item,
             push: Sequence[float], far: bool, out: Layout) -> bool:
        best = None
        for turn in self._ways(item):
            shape = self.shape(item, turn)
            corner = shape.high if far else shape.low
            ahead = push[0] * corner[0] + push[1] * corner[1]
            found = sheet.region(shape).best(
                push, math.inf if best is None else best[0] - ahead)
            if found is not None:
                best = (found[0] + ahead, found[1], found[2], turn, shape)
        if best is None:
            return False
        _value, x, y, turn, shape = best
        sheet.add(shape, x, y)
        out.placed.append(Placed(item.key, at, x, y, turn))
        return True


# ----------------------------------------------------------- straight cuts


class StraightCuts(_Search):
    """Every part as its box, every cut from edge to edge."""

    def __init__(self, items: Sequence[Item], stocks: Sequence[Stock],
                 gap: float = 0.0, seed: int = 1) -> None:
        super().__init__(items, stocks, gap, seed)
        self.boxes = []
        for item in self.items:
            ring = np.array(item.rings[0], float)
            ways: Dict[Tuple[float, float], Tuple] = {}
            for turn in item.turns:
                p = turned(ring, turn)
                low, high = p.min(axis=0) - item.slack, \
                    p.max(axis=0) + item.slack
                size = (round(float(high[0] - low[0]), 6),
                        round(float(high[1] - low[1]), 6))
                ways.setdefault(size, (size[0], size[1], turn, float(low[0]),
                                       float(low[1])))
            # only what is no bigger both ways than another is worth trying
            self.boxes.append([w for s, w in ways.items() if not any(
                o != s and o[0] <= s[0] and o[1] <= s[1] for o in ways)])

    def sizes(self) -> List[float]:
        return [b[0][0] * b[0][1] for b in self.boxes]

    def attempt(self, order: Sequence[int], first: bool) -> Optional[Layout]:
        rnd = self.random
        self.tick()
        rule = 0 if first else rnd.randrange(4)
        lean = rnd.choice((0.0, 0.5, 0.5, 1.0))
        slip = 0.0 if first else rnd.choice((0.0, 0.1, 0.25))
        stock_order = list(range(len(self.stocks))) if first \
            else self._stock_order()
        used = [0] * len(self.stocks)
        out = Layout()
        free: List[Tuple[int, float, float, float, float]] = []
        missed, gap = 0.0, self.gap
        for index in order:
            ways = self.boxes[index]
            place = self._choose(ways, free, rule, slip)
            if place is None:
                for s in stock_order:
                    stock = self.stocks[s]
                    if stock.count is not None and used[s] >= stock.count:
                        continue
                    whole = (len(out.sheets), 0.0, 0.0, stock.width,
                             stock.height)
                    if self._choose(ways, [whole], rule, 0.0) is None:
                        continue
                    used[s] += 1
                    out.sheets.append(s)
                    out.cuts.append([])
                    free.append(whole)
                    place = self._choose(ways, free, rule, 0.0)
                    break
            if place is None:
                out.left_out.append(self.items[index].key)
                missed += ways[0][0] * ways[0][1]
                continue
            k, (w, h, turn, lx, ly) = place
            at, x, y, fw, fh = free.pop(k)
            out.placed.append(Placed(self.items[index].key, at, x - lx,
                                     y - ly, turn))
            right, above = fw - w - gap, fh - h - gap
            across = rnd.random() < 0.5 if lean == 0.5 else lean > 0.5
            if rule == 3:               # what leaves the bigger piece whole
                across = fw * max(above, 0.0) >= fh * max(right, 0.0)
            cuts = out.cuts[at]
            if across:
                if fh - h > TOUCH:
                    cuts.append((x, y + h, x + fw, y + h))
                if fw - w > TOUCH:
                    cuts.append((x + w, y, x + w, y + h))
                rest = ((at, x + w + gap, y, right, h),
                        (at, x, y + h + gap, fw, above))
            else:
                if fw - w > TOUCH:
                    cuts.append((x + w, y, x + w, y + fh))
                if fh - h > TOUCH:
                    cuts.append((x, y + h, x + w, y + h))
                rest = ((at, x + w + gap, y, right, fh),
                        (at, x, y + h + gap, w, above))
            free.extend(r for r in rest if r[3] > TOUCH and r[4] > TOUCH)
        if free:
            at, x, y, w, h = max(free, key=lambda r: r[3] * r[4])
            out.offcut = (at, x, y, x + w, y + h)
        out.score = self._score(out.sheets, missed, _box_area(
            out.offcut[1:]) if out.offcut else 0.0)
        return out

    def _choose(self, ways, free, rule: int, slip: float):
        options = []
        for k, (at, x, y, fw, fh) in enumerate(free):
            for way in ways:
                w, h = way[0], way[1]
                if w > fw + TOUCH or h > fh + TOUCH:
                    continue
                worth = (min(fw - w, fh - h) if rule == 0
                         else fw * fh - w * h if rule in (1, 3)
                         else y * 1e4 + x)
                options.append((at, worth, k, way))
        if not options:
            return None
        # a sheet begun before the next one is touched
        options.sort(key=lambda o: o[:3])
        pick = 0
        if slip and self.random.random() < slip:
            pick = self.random.randrange(min(3, len(options)))
        return options[pick][2], options[pick][3]


# ------------------------------------------------------------- the proof


def _edges(rings: Sequence[np.ndarray]) -> Tuple[np.ndarray, np.ndarray]:
    return (np.concatenate(rings), np.concatenate(
        [np.roll(r, -1, axis=0) for r in rings]))


def _within(point: np.ndarray, rings: Sequence[np.ndarray]) -> bool:
    inside = False
    for ring in rings:
        a, b = ring, np.roll(ring, -1, axis=0)
        up = (a[:, 1] > point[1]) != (b[:, 1] > point[1])
        a, b = a[up], b[up]
        x = a[:, 0] + (point[1] - a[:, 1]) * (b[:, 0] - a[:, 0]) \
            / (b[:, 1] - a[:, 1])
        inside ^= bool(np.count_nonzero(x > point[0]) % 2)
    return inside


def distance(one: Sequence[np.ndarray], two: Sequence[np.ndarray]) -> float:
    """Between two shapes with holes; nought or less if they meet."""
    a0, a1 = _edges(one)
    b0, b1 = _edges(two)
    # two sides that cross
    da, db = a1 - a0, b1 - b0
    d = b0[None, :, :] - a0[:, None, :]
    cross = da[:, None, 0] * db[None, :, 1] - da[:, None, 1] * db[None, :, 0]
    with np.errstate(divide="ignore", invalid="ignore"):
        s = (d[..., 0] * db[None, :, 1] - d[..., 1] * db[None, :, 0]) / cross
        t = (d[..., 0] * da[:, None, 1] - d[..., 1] * da[:, None, 0]) / cross
        # sides that lie along each other touch, and so do two that meet
        # at an end of either: they have crossed when one is well past
        # the other, not by the last digit
        la, lb = np.hypot(*da.T)[:, None], np.hypot(*db.T)[None, :]
        deep = np.minimum(np.minimum(s, 1.0 - s) * la,
                          np.minimum(t, 1.0 - t) * lb) \
            * np.abs(cross) / (la * lb)
        if bool((deep > 1e-4).any()):
            return -1.0
    if _within(_inner(two), one) or _within(_inner(one), two):
        return -1.0

    def to_sides(p, q0, q1):
        way = q1 - q0
        k = np.clip((((p[:, None, :] - q0[None]) * way[None]).sum(axis=2)
                     / np.maximum((way ** 2).sum(axis=1), 1e-30)), 0.0, 1.0)
        near = q0[None] + k[..., None] * way[None]
        return float(np.sqrt(((p[:, None, :] - near) ** 2).sum(axis=2).min()))
    apart = min(to_sides(a0, b0, b1), to_sides(b0, a0, a1))
    # Aligned edges can hide overlap: no edges cross strictly and neither
    # interior sample has to lie inside the other part. Resolve contact
    # using separating axes on the actual material, excluding the holes.
    if apart <= 1e-4 and _shared_material(one, two):
        return -1.0
    return apart


def _shared_material(one, two):
    def pieces(rings):
        return convex_pieces([[tuple(p) for p in r] for r in rings])

    def separated(a, b):
        # Convex pieces are anticlockwise. Contact on a supporting line
        # is legal, with the same numerical allowance as for crossings.
        sides = np.roll(a, -1, axis=0) - a
        normals = np.column_stack((sides[:, 1], -sides[:, 0]))
        limits = (normals * a).sum(axis=1) - 1e-4 * np.linalg.norm(sides, axis=1)
        return bool(((normals @ b.T).min(axis=1) >= limits).any())

    left, right = pieces(one), pieces(two)
    return any(not separated(a, b) and not separated(b, a)
               for a in left for b in right)


def _inner(rings: Sequence[np.ndarray]) -> np.ndarray:
    """A point well inside a shape."""
    pieces = convex_pieces([[tuple(p) for p in r] for r in rings])
    return max(pieces, key=lambda p: ring_area(p)).mean(axis=0)


def problems(layout: Layout, items: Sequence[Item], stocks: Sequence[Stock],
             gap: float = 0.0, tolerance: float = 1e-3) -> List[str]:
    """What is wrong with a layout, worked out another way than it was
    made: by the distance between the sides of the outlines themselves."""
    by_key = {i.key: i for i in items}
    out, on = [], {}
    seen = set()
    for p in layout.placed:
        if p.key in seen:
            out.append("%s is there twice" % (p.key,))
        seen.add(p.key)
        item = by_key[p.key]
        if p.turn not in item.turns:
            out.append("%s is turned %g, which it may not be"
                       % (p.key, p.turn))
        rings = [turned(np.array(r, float), p.turn) + (p.x, p.y)
                 for r in item.rings]
        stock = stocks[layout.sheets[p.sheet]]
        low, high = rings[0].min(axis=0), rings[0].max(axis=0)
        if low.min() < -tolerance or high[0] > stock.width + tolerance \
                or high[1] > stock.height + tolerance:
            out.append("%s hangs over sheet %d" % (p.key, p.sheet + 1))
        on.setdefault(p.sheet, []).append((p.key, rings, low, high))
    for lying in on.values():
        for i, (ka, ra, la, ha) in enumerate(lying):
            for kb, rb, lb, hb in lying[i + 1:]:
                if np.any(la - gap > hb) or np.any(lb - gap > ha):
                    continue
                apart = distance(ra, rb)
                if apart < gap - tolerance:
                    out.append("%s and %s are %.3f apart" % (ka, kb, apart))
    for i, stock in enumerate(stocks):
        if stock.count is not None \
                and layout.sheets.count(i) > stock.count:
            out.append("more sheets of size %d than there are" % (i + 1))
    missing = {i.key for i in items} - seen - set(layout.left_out)
    if missing:
        out.append("not accounted for: %s" % sorted(map(str, missing)))
    return out
