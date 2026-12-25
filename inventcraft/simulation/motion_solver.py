"""Motion with forces: stiff parts, held by the assembly's own constraints,
going where gravity, springs, motors and each other take them.

Every part is stiff and has six ways to move.  A constraint takes some of
them away and is held to exactly at the end of every step (SHAKE), and so
is its speed (RATTLE), which keeps the energy of a swinging thing for as
long as one cares to watch.  What only holds one way, two parts touching,
a stop, a motor with no more torque to give, friction, is solved for
together after that.

Lengths are mm, masses tonnes, forces N, time s.
"""
from __future__ import annotations

import math
import os
import time
from typing import Any, Dict, List, Optional, Tuple

import numpy as np

MOTION = "motion"
ALIGN, DOT, CROSS, PERP, ALONG, POINT, APART, ANGLE = range(8)
WIDE = {ALIGN: 3, DOT: 1, CROSS: 3, PERP: 3, ALONG: 1, POINT: 3, APART: 1,
        ANGLE: 1}
MOST = 1e30
EYE = np.eye(3)


def skew(v: np.ndarray) -> np.ndarray:
    return np.array([[0, -v[2], v[1]], [v[2], 0, -v[0]], [-v[1], v[0], 0]])


def beside(d) -> np.ndarray:
    """A direction square to d, a unit long."""
    u = cross(d, EYE[int(np.abs(d).argmin())])
    return u / math.sqrt(float(u @ u))


def cross(a, b) -> np.ndarray:
    return np.array([a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2],
                     a[0] * b[1] - a[1] * b[0]])


def turned(w: np.ndarray) -> np.ndarray:
    """The rotations of (n, 3) rotation vectors."""
    angle = np.sqrt(_dot(w, w))
    small = angle < 1e-8
    a = np.where(small, 1.0, angle)
    s = np.where(small, 1.0, np.sin(a) / a)[:, None, None]
    c = np.where(small, 0.5, (1 - np.cos(a)) / a ** 2)[:, None, None]
    k = np.zeros((len(w), 3, 3))
    k[:, 0, 1], k[:, 0, 2], k[:, 1, 2] = -w[:, 2], w[:, 1], -w[:, 0]
    k[:, 1, 0], k[:, 2, 0], k[:, 2, 1] = w[:, 2], -w[:, 1], w[:, 0]
    return EYE + s * k + c * (k @ k)


class Skin:
    """A part's surface: how far a point is outside of it, and which way
    is out."""

    def __init__(self, points: np.ndarray, tris: np.ndarray,
                 rough: bool = False) -> None:
        """``rough``: fewer points and triangles, to keep up with a hand."""
        self.low, self.high = points.min(0), points.max(0)
        size = float((self.high - self.low).max())
        p = points[tris]
        area = 0.5 * np.linalg.norm(np.cross(p[:, 1] - p[:, 0],
                                             p[:, 2] - p[:, 0]), axis=1)
        p = p[area > 1e-9 * size * size]
        # what it is made of stays whole; cut small it gives the points
        # that can touch
        whole, limit = p, max(size / 10, math.sqrt(area.sum() / 1200))
        for _turn in range(24):
            edge = np.linalg.norm(p[:, [1, 2, 0]] - p, axis=2)
            long = edge.max(1) > limit
            if not long.any() or len(p) > 30000:
                break
            some, k = p[long], edge[long].argmax(1)
            q = np.take_along_axis(some, ((k[:, None] + np.arange(3)) % 3
                                          )[:, :, None], 1)
            m = (q[:, 0] + q[:, 1]) / 2
            p = np.concatenate([p[~long], np.stack([q[:, 0], m, q[:, 2]], 1),
                                np.stack([m, q[:, 1], q[:, 2]], 1)])
        cut, self.p = p, whole
        n = np.cross(whole[:, 1] - whole[:, 0], whole[:, 2] - whole[:, 0])
        self.n = n / np.linalg.norm(n, axis=1)[:, None]
        self.edges = _edges(whole)
        self.lows = whole.min(1) - 1e-6 * size
        self.highs = whole.max(1) + 1e-6 * size
        self.cell = size / 40
        self.known: Dict[Tuple, Tuple[np.ndarray, float]] = {}
        # what of it can touch something: its corners, and its skin evenly
        corners = np.unique(np.round(points[np.unique(tris)], 6), axis=0)
        rest = np.unique(np.round(cut.reshape(-1, 3), 6), axis=0)
        cell = size / (3 if len(whole) <= 60 else 5 if rough else 7)
        keys = np.floor((rest - self.low) / max(cell, 1e-9)).astype(int)
        _u, first = np.unique(keys, axis=0, return_index=True)
        if len(corners) > (150 if rough else 1200):
            keys = np.floor((corners - self.low) / (size / (
                10 if rough else 40))).astype(int)
            _u, at = np.unique(keys, axis=0, return_index=True)
            corners = corners[at]
        self.points = np.unique(np.concatenate([corners, rest[first]]),
                                axis=0)
        self.thin = float((self.high - self.low).min())

    def outside(self, x: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
        """How far each point is outside, less than nothing inside, and
        the way out."""
        if len(self.p) <= 24:
            many = len(self.p)
            return self._nearest(x, np.repeat(np.arange(len(x)), many),
                                 np.tile(np.arange(many), len(x)))
        lists = [c[0] for c in self._cells(x)]
        return self._nearest(x, np.repeat(np.arange(len(x)), [
            len(c) for c in lists]), np.concatenate(lists))

    def worth(self, x: np.ndarray, room: float, deep: float):
        """Which of these points can be nearer than ``room``, or inside and
        not more than ``deep``; the triangles to look at for each of those,
        and how near and on which side all are at the least."""
        if len(self.p) <= 24:
            every = np.arange(len(self.p))
            return (np.arange(len(x)), [every] * len(x),
                    np.zeros(len(x)), np.ones(len(x)))
        cells = self._cells(x)
        middle = (np.floor(x / self.cell) + 0.5) * self.cell
        far = np.array([c[1] for c in cells])
        least = np.abs(far) - np.sqrt(((x - middle) ** 2).sum(1))
        side = np.sign(far)
        look = np.flatnonzero(least < np.where(side > 0, room, deep))
        return look, [cells[k][0] for k in look], least, side

    def _cells(self, x: np.ndarray) -> List[Tuple[np.ndarray, float]]:
        """For the little cube each point is in: the triangles that can be
        the nearest to anything in it, and how far its middle is outside.
        Remembered: things that touch do so in the same places."""
        keys = list(map(tuple, np.floor(x / self.cell).astype(int).tolist()))
        known = self.known
        new = [k for k in dict.fromkeys(keys) if k not in known]
        if new:
            if len(known) > 60000:
                known.clear()
                new = list(dict.fromkeys(keys))
            # found among those of the big cube it is in
            bigs = [(a // 6, b // 6, c // 6, 6) for a, b, c in new]
            fresh = [k for k in dict.fromkeys(bigs) if k not in known]
            if fresh:
                every = np.arange(len(self.p))
                known.update(zip(fresh, self._made(
                    (np.array(fresh)[:, :3] + 0.5) * 6 * self.cell,
                    6 * self.cell, [every] * len(fresh))))
            known.update(zip(new, self._made(
                (np.array(new) + 0.5) * self.cell, self.cell,
                [known[b][0] for b in bigs])))
        return [known[k] for k in keys]

    def _made(self, c: np.ndarray, wide: float, lists: List[np.ndarray]
              ) -> List[Tuple[np.ndarray, float]]:
        """The cubes round the middles c, each from its own list."""
        out: List[Tuple[np.ndarray, float]] = []
        at = 0
        while at < len(lists):
            # as many at once as fit in the processor's own memory
            upto, many = at, 0
            while upto < len(lists) and (many < 40000 or upto == at):
                many += len(lists[upto])
                upto += 1
            out += self._made_some(c[at:upto], wide, lists[at:upto])
            at = upto
        return out

    def _made_some(self, c, wide, lists):
        t = np.concatenate(lists)
        i = np.repeat(np.arange(len(lists)), [len(k) for k in lists])
        low, high = self.lows[t] - c[i], c[i] - self.highs[t]
        off = np.maximum(np.maximum(low, high), 0)
        least = np.sqrt(_dot(off, off))
        # the nearest is no further than the far corner of any one's box
        most = np.maximum(np.abs(low), np.abs(high))
        first = np.searchsorted(i, np.arange(len(lists)))
        best = np.sqrt(np.minimum.reduceat(_dot(most, most), first))
        some = least <= best[i] + wide * 1.7321
        t, i = t[some], i[some]
        first = np.searchsorted(i, np.arange(len(lists)))
        off = _off(c[i], self.edges, t)
        far = np.sqrt(_dot(off, off))
        best = np.minimum.reduceat(far, first)
        tied = far <= best[i] + 1e-5 * (1 + best[i])
        n = np.add.reduceat(self.n[t] * tied[:, None], first, axis=0)
        hit = np.flatnonzero(tied)
        way = off[hit[np.searchsorted(i[hit], np.arange(len(lists)))]]
        inside = _dot(way, n) < -0.1 * best * np.sqrt(_dot(n, n))
        # nearest to a point r from the middle: at most 2 r further from
        # the middle than the middle's own nearest
        keep = far <= best[i] + wide * 1.7321 + 1e-4 * self.cell
        ends = np.cumsum(np.bincount(i[keep], minlength=len(lists)))[:-1]
        return list(zip(np.split(t[keep], ends),
                        np.where(inside, -best, best).tolist()))

    def _nearest(self, x: np.ndarray, i: np.ndarray, t: np.ndarray):
        return _nearest(self.edges, self.n, x, i, t)


def _dot(u: np.ndarray, v: np.ndarray) -> np.ndarray:
    return np.einsum("ij,ij->i", u, v)


def _edges(tris: np.ndarray) -> Tuple[np.ndarray, ...]:
    """What finding the nearest point of a triangle asks of the triangle
    alone, worked out once: a corner, the two edges from it, and those by
    each other."""
    a = tris[:, 0]
    ab, ac = tris[:, 1] - a, tris[:, 2] - a
    return a, ab, ac, np.stack([_dot(ab, ab), _dot(ab, ac), _dot(ac, ac)])


def _nearest(edges: Tuple[np.ndarray, ...], normals: np.ndarray,
             x: np.ndarray, i: np.ndarray, t: np.ndarray):
    """The nearest of the triangles t each point i of x is offered; i
    goes up from 0 and leaves none out."""
    off = _off(x[i], edges, t)
    far = np.sqrt(_dot(off, off))
    first = np.searchsorted(i, np.arange(len(x)))
    best = np.minimum.reduceat(far, first)
    # an edge or a corner: the triangles that meet there, together
    tied = far <= best[i] + 1e-5 * (1 + best[i])
    n = np.add.reduceat(normals[t] * tied[:, None], first, axis=0)
    n /= np.maximum(np.sqrt(_dot(n, n)), 1e-12)[:, None]
    hit = np.flatnonzero(tied)
    pick = hit[np.searchsorted(i[hit], np.arange(len(x)))]
    way = off[pick]
    # level with a face and past its edge is outside, whichever way it
    # was rounded
    side = np.where(_dot(way, n) >= -0.1 * best, 1.0, -1.0)
    clear = best > 1e-6
    out = np.where(clear[:, None], side[:, None] * way
                   / np.maximum(best, 1e-12)[:, None], n)
    return side * best, out


def _around(w: np.ndarray, r: np.ndarray) -> np.ndarray:
    """w x r, for many r."""
    return r @ np.array([[0.0, w[2], -w[1]], [-w[2], 0.0, w[0]],
                         [w[1], -w[0], 0.0]])


def _off(p: np.ndarray, edges: Tuple[np.ndarray, ...], t: np.ndarray
         ) -> np.ndarray:
    """From the nearest point of each triangle t to p (Ericson), found as
    how far along its two edges that is."""
    a, ab, ac, (aa, m, cc) = edges
    ab, ac, aa, m, cc = ab[t], ac[t], aa[t], m[t], cc[t]
    ap = p - a[t]
    d1, d2 = _dot(ab, ap), _dot(ac, ap)
    d3, d4, d5, d6 = d1 - aa, d2 - m, d1 - m, d2 - cc
    va, vb, vc = d3 * d6 - d5 * d4, d5 * d2 - d1 * d6, d1 * d4 - d3 * d2

    def over(u, v):
        return u / np.where(np.abs(v) < 1e-300, 1e-300, v)
    whole = va + vb + vc
    v, w = over(vb, whole), over(vc, whole)

    def put(when, one, two):
        v[when] = one if np.isscalar(one) else one[when]
        w[when] = two if np.isscalar(two) else two[when]
    along = over(d4 - d3, (d4 - d3) + (d5 - d6))
    put((va <= 0) & (d4 >= d3) & (d5 >= d6), 1.0 - along, along)
    put((vb <= 0) & (d2 >= 0) & (d6 <= 0), 0.0, over(d2, d2 - d6))
    put((d6 >= 0) & (d5 <= d6), 0.0, 1.0)
    put((vc <= 0) & (d1 >= 0) & (d3 <= 0), over(d1, d1 - d3), 0.0)
    put((d3 >= 0) & (d4 <= d3), 1.0, 0.0)
    put((d1 <= 0) & (d2 <= 0), 0.0, 0.0)
    return ap - v[:, None] * ab - w[:, None] * ac


def _skews(v: np.ndarray) -> np.ndarray:
    out = np.zeros(v.shape + (3,))
    out[:, 0, 1], out[:, 0, 2], out[:, 1, 2] = -v[:, 2], v[:, 1], -v[:, 0]
    out[:, 1, 0], out[:, 2, 0], out[:, 2, 1] = v[:, 2], -v[:, 1], v[:, 0]
    return out


class _Many:
    """The rows of one sort, all worked out together: what World.value and
    World.slope say of each."""

    def __init__(self, kind: int, rows: List[Dict[str, Any]],
                 at: List[int], size: float) -> None:
        self.kind, self.size = kind, size
        self.a, self.b = (np.array([r[k] for r in rows]) for k in "ab")
        self.oa, self.ob, self.da, self.db = (np.array(
            [r[k] for r in rows], float) for k in ("oa", "ob", "da", "db"))
        self.offset = np.array([r["offset"] for r in rows], float)
        self.s = np.array([r["s"] for r in rows], float)[:, None]
        wide = WIDE[kind]
        self.where = (np.array(at)[:, None] + np.arange(wide))

    def _ends(self, x, R):
        Ra, Rb = R[self.a], R[self.b]

        def turn(M, v):
            return (M @ v[:, :, None])[:, :, 0]
        ra, rb = turn(Ra, self.oa), turn(Rb, self.ob)
        return (ra, rb, x[self.b] + rb - x[self.a] - ra, turn(Ra, self.da),
                turn(Rb, self.db))

    def value(self, x, R) -> np.ndarray:
        _ra, _rb, d, da, db = self._ends(x, R)
        kind = self.kind
        if kind == ALIGN:
            return self.size * (da + self.s * db)
        if kind == DOT:
            return self.size * (da * db).sum(1)[:, None]
        if kind == CROSS:
            return self.size * np.cross(da, db)
        if kind == POINT:
            return d
        along = (d * da).sum(1)
        if kind == ALONG:
            return (along - self.offset)[:, None]
        side = d - along[:, None] * da
        if kind == PERP:
            return side
        return (np.linalg.norm(side, axis=1) - self.offset)[:, None]

    def slope(self, x, R) -> Tuple[np.ndarray, np.ndarray]:
        ra, rb, d, da, db = self._ends(x, R)
        kind, n = self.kind, len(self.a)
        wide = WIDE[kind]
        A, B = np.zeros((n, wide, 6)), np.zeros((n, wide, 6))
        eye = np.eye(3)
        if kind in (ALIGN, DOT, CROSS):
            if kind == ALIGN:
                by_a, by_b = eye[None], self.s[:, :, None] * eye
            elif kind == DOT:
                by_a, by_b = db[:, None], da[:, None]
            else:
                by_a, by_b = -_skews(db), _skews(da)
            A[:, :, 3:] = -self.size * by_a @ _skews(da)
            B[:, :, 3:] = -self.size * by_b @ _skews(db)
            return A, B
        along = (d * da).sum(1)
        if kind == PERP:
            by_d = eye - da[:, :, None] * da[:, None]
            by_a = -da[:, :, None] * d[:, None] \
                - along[:, None, None] * eye
        elif kind == ALONG:
            by_d, by_a = da[:, None], d[:, None]
        elif kind == POINT:
            by_d, by_a = np.tile(eye, (n, 1, 1)), np.zeros((n, 3, 3))
        else:
            side = d - along[:, None] * da
            way = side / np.maximum(np.linalg.norm(side, axis=1),
                                    1e-9)[:, None]
            by_d, by_a = way[:, None], (-along[:, None] * way)[:, None]
        A[:, :, :3], B[:, :, :3] = -by_d, by_d
        A[:, :, 3:] = by_d @ _skews(ra) - by_a @ _skews(da)
        B[:, :, 3:] = -by_d @ _skews(rb)
        return A, B


class World:
    """The parts, what holds them, and how they are going."""

    def __init__(self, job: Dict[str, Any],
                 meshes: Optional[Dict[str, np.ndarray]] = None) -> None:
        some = job["bodies"]
        n = self.n = len(some)
        self.job = job
        self.x = np.array([b["centre"] for b in some], float).reshape(n, 3)
        self.start = self.x.copy()
        self.R = np.tile(np.eye(3), (n, 1, 1))
        self.fixed = np.array([bool(b.get("fixed")) for b in some])
        self.mass = np.array([max(b["mass"], 1e-12) for b in some])
        self.one = np.where(self.fixed, 0.0, 1.0 / self.mass)
        inertia = np.array([b["inertia"] for b in some], float
                           ).reshape(n, 3, 3)
        self.I0 = inertia = inertia.copy()
        self.Iinv0 = np.zeros_like(inertia)
        for i in range(n):
            if not self.fixed[i]:
                # a thread of a part still has some way of resisting
                least = 1e-6 * max(np.trace(inertia[i]), 1e-15)
                self.I0[i] += least * np.eye(3)
                self.Iinv0[i] = np.linalg.inv(self.I0[i])
        self.v, self.w = np.zeros((n, 3)), np.zeros((n, 3))
        for i, b in enumerate(some):
            if not self.fixed[i]:
                self.v[i] = b.get("v", (0, 0, 0))
                self.w[i] = b.get("w", (0, 0, 0))
        self.g = np.array(job.get("gravity") or (0, 0, 0), float)
        self.t = 0.0
        self.size = float(job.get("size") or 100.0)
        self.rows = [self._row(r) for r in job.get("rows", [])]
        self.hard = [r for r in self.rows if not r.get("soft")]
        self.soft = [r for r in self.rows if r.get("soft")]
        for r in self.rows:
            if r["type"] == ANGLE:
                r["was"] = r.get("begin", 0.0)
        # a link's two values: a row of two rows
        for r in self.soft + self.hard:
            if "other" in r:
                r["other"] = self._row(r["other"])
                r["other"]["was"] = r["other"].get("begin", 0.0)
        # those of one sort are worked out together, the few others one by
        # one: (row, where it goes)
        self.odd: List[Tuple[Dict[str, Any], int]] = []
        sorts: Dict[int, Tuple[list, list]] = {}
        self.many_wide = 0
        for r in self.hard:
            if "link" in r or r["type"] == ANGLE:
                self.odd.append((r, self.many_wide))
            else:
                some = sorts.setdefault(r["type"], ([], []))
                some[0].append(r)
                some[1].append(self.many_wide)
            self.many_wide += WIDE[r["type"]]
        self.many = [_Many(k, *some, self.size)
                     for k, some in sorts.items()]
        self.springs, self.forces = job.get("springs", []), \
            job.get("forces", [])
        self.motors = [self._local(dict(m)) for m in job.get("motors", [])]
        self.springs = [self._local(dict(s)) for s in self.springs]
        self.forces = [dict(f, at=np.array(f["at"], float)
                            - self.start[f["body"]],
                            force=np.array(f["force"], float))
                       for f in self.forces]
        self.rub = float(job.get("friction", 0.0))
        self.bounce = float(job.get("bounce", 0.0))
        self.slip = float(job.get("slip", 0.3))
        self.skins: List[Optional[Skin]] = [None] * n
        if meshes:
            for i in range(n):
                if "p%d" % i in meshes:
                    self.skins[i] = Skin(meshes["p%d" % i] - self.start[i],
                                         meshes["t%d" % i])
        self.pairs = [tuple(p) for p in job.get("pairs", [])
                      if self.skins[p[0]] and self.skins[p[1]]]
        self.floor = job.get("floor")
        # pairs with a joint between them, and the axles they share: they
        # bump too, but not where the joint itself holds them
        self.joined: Dict[Tuple[int, int], List[Tuple]] = {
            tuple(p): [] for p in job.get("joined", [])}
        for j in job.get("rubs", []):
            pair = min(j["a"], j["b"]), max(j["a"], j["b"])
            if j["way"] == "axle" and pair in self.joined:
                self.joined[pair].append((
                    j["a"], np.array(j["oa"], float) - self.start[j["a"]],
                    np.array(j["da"], float)))
        self.measure()
        self.push: Dict[int, float] = {}        # each constraint's force now
        self.near, self.quick, self.rush = math.inf, 0.0, 0.0
        self._seen: Dict[Tuple[int, int], Tuple] = {}
        self.haste = 0.0
        self.fine = 1e-9                        # how exactly joints hold
        # a hand on a part: (part, where on it, where to, how hard at most)
        self.hand: Optional[Tuple[int, np.ndarray, np.ndarray, float]] = None
        self.hits: Dict[Tuple[int, int], Tuple[float, float]] = {}
        self._held: Dict[int, np.ndarray] = {}
        self._K = None

    def measure(self) -> None:
        self._seen = {}
        some = [s for s in self.skins if s is not None]
        count = np.cumsum([0] + [0 if s is None else len(s.p)
                                 for s in self.skins])
        self._first = count[:-1]
        self._edges = tuple(np.concatenate(v, axis=-1 if k == 3 else 0)
                            for k, v in enumerate(zip(*(
                                s.edges for s in some)))) if some else None
        self._normals = np.concatenate([s.n for s in some]) \
            if some else None
        self._sizes()

    def _sizes(self) -> None:
        """How far each part reaches, and its box: after its skin."""
        self.reach = np.array([0.0 if s is None else float(np.linalg.norm(
            s.points, axis=1).max()) for s in self.skins])
        some = [np.zeros((2, 3)) if s is None else np.array([s.low, s.high])
                for s in self.skins]
        self.middle = np.array([(a + b) / 2 for a, b in some]
                               ).reshape(self.n, 3)
        self.half = np.array([(b - a) / 2 for a, b in some]
                             ).reshape(self.n, 3)

    # -- what holds them

    def _local(self, r: Dict[str, Any]) -> Dict[str, Any]:
        for end in "ab":
            i = r[end]
            if "o" + end in r:
                r["o" + end] = np.array(r["o" + end], float) - self.start[i]
            if "d" + end in r:
                r["d" + end] = np.array(r["d" + end], float)
        return r

    def _row(self, r: Dict[str, Any]) -> Dict[str, Any]:
        r = self._local(dict(r))
        if r.get("about") is not None:
            r["about"] = np.array(r["about"], float)
        r.setdefault("offset", 0.0)
        r.setdefault("s", 1.0)
        return r

    def _ends(self, r, x, R):
        a, b = r["a"], r["b"]
        ra, rb = R[a] @ r["oa"], R[b] @ r["ob"]
        return (ra, rb, x[b] + rb - x[a] - ra, R[a] @ r["da"],
                R[b] @ r["db"])

    def value(self, r, x, R, keep: bool = False):
        """How far off a row is: in mm, a direction by the model's size."""
        kind = r["type"]
        _ra, _rb, d, da, db = self._ends(r, x, R)
        L = self.size
        if kind == ALIGN:
            return L * (da + r["s"] * db)
        if kind == DOT:
            return np.array([L * float(da @ db)])
        if kind == CROSS:
            return L * cross(da, db)
        if kind == PERP:
            return d - (d @ da) * da
        if kind == ALONG:
            return np.array([float(d @ da) - r["offset"]])
        if kind == POINT:
            return d
        if kind == APART:
            return np.array([float(np.linalg.norm(d - (d @ da) * da))
                             - r["offset"]])
        return np.array([L * (self.angle(r, da, db, R, keep) - r["offset"])])

    def angle(self, r, da, db, R, keep=False) -> float:
        """The angle now, counted on past a full turn."""
        c = cross(da, db)
        if r.get("about") is None:
            return math.atan2(float(np.linalg.norm(c)), float(da @ db))
        now = math.atan2(float(c @ (R[r["a"]] @ r["about"])), float(da @ db))
        was = r["was"]
        now += 2 * math.pi * round((was - now) / (2 * math.pi))
        if keep:
            r["was"] = now
        return now

    def slope(self, r, x, R) -> Tuple[np.ndarray, np.ndarray]:
        """How a row changes with the speeds of its two parts, 6 each."""
        kind = r["type"]
        ra, rb, d, da, db = self._ends(r, x, R)
        L, eye = self.size, np.eye(3)
        w = WIDE[kind]
        A, B = np.zeros((w, 6)), np.zeros((w, 6))
        if kind in (ALIGN, DOT, CROSS):
            if kind == ALIGN:
                by_a, by_b = eye, r["s"] * eye
            elif kind == DOT:
                by_a, by_b = db[None], da[None]
            else:
                by_a, by_b = -skew(db), skew(da)
            # a direction turns as w x d
            A[:, 3:], B[:, 3:] = -L * by_a @ skew(da), -L * by_b @ skew(db)
            return A, B
        if kind == ANGLE:
            if r.get("about") is not None:
                n = R[r["a"]] @ r["about"]
            else:
                n = cross(da, db)
                n = n / max(float(np.linalg.norm(n)), 1e-9)
            A[0, 3:], B[0, 3:] = -L * n, L * n
            return A, B
        if kind == PERP:
            by_d = eye - np.outer(da, da)
            by_a = -np.outer(da, d) - (d @ da) * eye
        elif kind == ALONG:
            by_d, by_a = da[None], d[None]
        elif kind == POINT:
            by_d, by_a = eye, np.zeros((3, 3))
        else:
            p = d - (d @ da) * da
            n = p / max(float(np.linalg.norm(p)), 1e-9)
            by_d, by_a = n[None], -(d @ da) * n[None]
        A[:, :3], B[:, :3] = -by_d, by_d
        A[:, 3:] = by_d @ skew(ra) - by_a @ skew(da)
        B[:, 3:] = -by_d @ skew(rb)
        return A, B

    def _linked(self, r):
        """A link: what the driven value has to be, and its slope."""
        o = r["other"]
        kind, k = r["link"], r["ratio"]
        now = o["now"]
        if kind == "cam":
            return k * (1 - math.cos(now)) / 2 + r["shift"], \
                k * math.sin(now) / 2
        return k * now + r["shift"], k

    def _measure(self, r, x, R, keep=False) -> float:
        """An offset in mm or an angle in radians, as it stands."""
        _a, _b, d, da, db = self._ends(r, x, R)
        return float(d @ da) if r["type"] == ALONG \
            else self.angle(r, da, db, R, keep)

    def off(self, x, R, keep=False) -> np.ndarray:
        out = np.zeros(self.many_wide)
        for g in self.many:
            out[g.where] = g.value(x, R)
        for r, at in self.odd:
            if "link" in r:
                o = r["other"]
                o["now"] = self._measure(o, x, R, keep)
                unit = self.size if r["type"] == ANGLE else 1.0
                out[at] = unit * (self._measure(r, x, R, keep)
                                  - self._linked(r)[0])
            else:
                out[at:at + WIDE[r["type"]]] = self.value(r, x, R, keep)
        return out

    def jacobian(self, x, R) -> np.ndarray:
        J = np.zeros((self.many_wide, 6 * self.n))
        parts = J.reshape(self.many_wide, self.n, 6)
        for g in self.many:
            A, B = g.slope(x, R)
            parts[g.where, g.a[:, None]] = A
            parts[g.where, g.b[:, None]] = B
        for r, at in self.odd:
            A, B = self.slope(r, x, R)
            w = len(A)
            J[at:at + w, 6 * r["a"]:6 * r["a"] + 6] += A
            J[at:at + w, 6 * r["b"]:6 * r["b"] + 6] += B
            if "link" in r:
                o = r["other"]
                o["now"] = self._measure(o, x, R)
                k = self._linked(r)[1]
                if o["type"] == ANGLE:
                    k /= self.size
                if r["type"] == ANGLE:
                    k *= self.size
                A, B = self.slope(o, x, R)
                J[at, 6 * o["a"]:6 * o["a"] + 6] -= k * A[0]
                J[at, 6 * o["b"]:6 * o["b"] + 6] -= k * B[0]
        return J

    def go(self, h: float) -> float:
        """A step, or a shorter one if that is too long for how fast it
        goes; how long it was."""
        some = self.rows + [r["other"] for r in self.rows if "other" in r]
        for _turn in range(8):
            was = self.x, self.R, self.v, self.w, self.t
            angles = [r.get("was") for r in some]
            try:
                self.step(h)
                return h
            except (TooFast, np.linalg.LinAlgError):
                self.x, self.R, self.v, self.w, self.t = was
                for r, a in zip(some, angles):
                    if a is not None:
                        r["was"] = a
                self._K = None
                h /= 4
        raise RuntimeError("things went too fast to follow at %.3g s"
                           % self.t)

    # -- forces

    def weights(self, R) -> np.ndarray:
        """What a push does to each part's speed, turned as it is."""
        return R @ self.Iinv0 @ R.transpose(0, 2, 1)

    def by_mass(self, J: np.ndarray, spin: np.ndarray) -> np.ndarray:
        """J times the inverse of the masses."""
        m = J.reshape(len(J), self.n, 6)
        out = np.empty_like(m)
        out[:, :, :3] = m[:, :, :3] * self.one[None, :, None]
        out[:, :, 3:] = np.einsum("mni,nij->mnj", m[:, :, 3:], spin)
        return out.reshape(len(J), -1)

    def pushes(self, x, R, v, w) -> np.ndarray:
        f = np.zeros((self.n, 6))
        f[:, :3] = self.mass[:, None] * self.g
        for s in self.springs:
            a, b = s["a"], s["b"]
            ra, rb = R[a] @ s["oa"], R[b] @ s["ob"]
            d = x[b] + rb - x[a] - ra
            far = float(np.linalg.norm(d))
            if far < 1e-9:
                continue
            n = d / far
            fast = float(n @ (v[b] + cross(w[b], rb) - v[a]
                              - cross(w[a], ra)))
            pull = s["stiff"] * (far - s["rest"]) + s["damp"] * fast
            s["now"] = pull
            for i, r, sign in ((a, ra, 1.0), (b, rb, -1.0)):
                f[i, :3] += sign * pull * n
                f[i, 3:] += sign * pull * cross(r, n)
        for one in self.forces:
            i = one["body"]
            if one.get("until") and self.t >= one["until"]:
                continue
            push = R[i] @ one["force"] if one.get("turns") else one["force"]
            f[i, :3] += push
            f[i, 3:] += cross(R[i] @ one["at"], push)
        return f

    def energy(self) -> float:
        """N mm: of going, of height, and in the springs."""
        L = self.R.transpose(0, 2, 1) @ self.w[:, :, None]
        out = 0.5 * float((self.mass * (self.v ** 2).sum(1))[
            ~self.fixed].sum())
        out += 0.5 * float((L.transpose(0, 2, 1) @ self.I0 @ L)[
            ~self.fixed].sum())
        out -= float((self.mass[:, None] * self.g * (self.x - self.start))[
            ~self.fixed].sum())
        for s in self.springs:
            a, b = s["a"], s["b"]
            far = np.linalg.norm(self.x[b] + self.R[b] @ s["ob"]
                                 - self.x[a] - self.R[a] @ s["oa"])
            out += 0.5 * s["stiff"] * float(far - s["rest"]) ** 2
        return out

    # -- a step

    def drift(self, v, w, h):
        """Where they get to, and their spin there: what turns freely
        keeps its momentum, not its speed."""
        x = self.x + h * v
        L = self.R @ (self.I0 @ (self.R.transpose(0, 2, 1) @ w[:, :, None]))
        now = w
        for turn in range(3):
            R = turned(h * now) @ self.R
            then = np.where(self.fixed[:, None], 0.0,
                            (self.weights(R) @ L)[:, :, 0])
            if turn < 2:
                now = (w + then) / 2
        return x, R, then

    def _factor(self, J, spin):
        from scipy.linalg import cho_factor
        JW = self.by_mass(J, spin)
        K = JW @ J.T
        # a row said twice shares its force out evenly
        K[np.diag_indices(len(K))] += 1e-10 * max(np.trace(K) / max(
            len(K), 1), 1e-30)
        return J, JW, cho_factor(K, check_finite=False)

    def step(self, h: float) -> None:
        from scipy.linalg import cho_solve
        f = self.pushes(self.x, self.R, self.v, self.w)
        spin = self.weights(self.R)
        v = self.v + h / 2 * f[:, :3] * self.one[:, None]
        w = self.w + h / 2 * (spin @ f[:, 3:, None])[:, :, 0]
        held = None
        if self.hard:
            if self._K is None:
                self._K = self._factor(self.jacobian(self.x, self.R), spin)
            J, JW, K = self._K
            total = np.zeros(len(J))
            for _turn in range(12):
                x, R, then = self.drift(v, w, h)
                off = self.off(x, R)
                if np.abs(off).max() < self.fine * self.size:
                    break
                more = -cho_solve(K, off, check_finite=False) / h
                total += more
                vw = (more @ JW).reshape(self.n, 6)
                v, w = v + vw[:, :3], w + vw[:, 3:]
            if not np.isfinite(off).all() or np.abs(off).max() \
                    > 0.02 * self.size:
                raise TooFast()
            held = total
            self.off(x, R, True)
        else:
            x, R, then = self.drift(v, w, h)
        self.x, self.R, w = x, R, then
        self.t += h
        f = self.pushes(x, R, v, w)
        spin = self.weights(R)
        v = v + h / 2 * f[:, :3] * self.one[:, None]
        w = w + h / 2 * (spin @ f[:, 3:, None])[:, :, 0]
        vw = np.concatenate([v, w], 1).ravel()
        if self.hard:
            J, JW, K = self._K = self._factor(self.jacobian(x, R), spin)
            more = -cho_solve(K, J @ vw, check_finite=False)
            held = held + more
            vw = vw + more @ JW
        # what is on its way in the next half step counts too, or a thing
        # at rest would creep by it
        kick = h / 2 * np.concatenate([
            f[:, :3] * self.one[:, None], (spin @ f[:, 3:, None])[:, :, 0]],
            1).ravel()
        if self.hard:
            kick = kick - cho_solve(K, J @ kick, check_finite=False) @ JW
        vw, extra = self._one_way(vw, kick, spin, h)
        if extra is not None and held is not None:
            held = held + extra
        self.v, self.w = vw.reshape(self.n, 6)[:, :3], \
            vw.reshape(self.n, 6)[:, 3:]
        if held is not None:
            self._told(held / h)

    def _told(self, force: np.ndarray) -> None:
        """Each constraint's force: what its rows push the part with."""
        from scipy.linalg import cho_solve
        self.push = {}
        self.about: Dict[int, np.ndarray] = {}
        at = 0
        J, JW, K = self._K
        # Where parts are held twice over, a triangle of hinges say, two
        # joints can push against each other by any amount and nothing
        # moves. A misfit of a thousandth of a millimetre then came out as
        # tonnes. Of all the forces that hold the parts as they are held,
        # the least is told: what the load itself asks of them.
        asked, force = JW @ (force @ J), np.zeros(len(force))
        for _turn in range(5):
            # over again for what the little added to K keeps back, which
            # is a few hundredths where a light part holds a heavy one
            force += cho_solve(K, asked - JW @ (force @ J),
                               check_finite=False)
        for r in self.hard:
            w = WIDE[r["type"]]
            on = force[at:at + w] @ J[at:at + w, 6 * r["b"]:6 * r["b"] + 3]
            self.about[r["con"]] = self.about.get(
                r["con"], np.zeros(3)) + on
            at += w
        self.push = {c: float(np.linalg.norm(p))
                     for c, p in self.about.items()}

    # -- what holds one way only

    def _one_way(self, vw, kick, spin, h):
        """Motors, stops, friction and touching parts, all at once."""
        rows, aim, low, high, rubs = [], [], [], [], []

        def add(a, A, b, B, want, lo, hi, on=-1):
            row = np.zeros(6 * self.n)
            if a >= 0:
                row[6 * a:6 * a + 6] += A
            row[6 * b:6 * b + 6] += B
            rows.append(row)
            aim.append(want)
            low.append(lo * h)
            high.append(hi * h)
            rubs.append(on)
            return len(rows) - 1
        x, R = self.x, self.R
        for m in self.motors:
            d = R[m["a"]] @ m["da"]
            A, B = np.zeros(6), np.zeros(6)
            if m["turns"]:
                A[3:], B[3:] = -d, d
            else:
                ra, rb = R[m["a"]] @ m["oa"], R[m["b"]] @ m["ob"]
                A[:3], B[:3] = -d, d
                off = x[m["b"]] + rb - x[m["a"]] - ra
                A[3:] = -cross(ra, d) - cross(off, d) * 0 - cross(d, off) * 0
                B[3:] = cross(rb, d)
            most = m["most"] or MOST
            speed = m["speed"] * min(1.0, self.t / m["ramp"]) \
                if m.get("ramp") else m["speed"]
            m["row"] = add(m["a"], A, m["b"], B, speed, -most, most)
        for r in self.soft:
            now = self._measure(r, x, R, True)
            unit = 1.0 / self.size if r["type"] == ANGLE else 1.0
            A, B = self.slope(r, x, R)
            for end, sign in ((r.get("low"), 1.0), (r.get("high"), -1.0)):
                if end is None:
                    continue
                room = sign * (now - end)
                fast = sign * unit * float(
                    A[0] @ vw[6 * r["a"]:6 * r["a"] + 6]
                    + B[0] @ vw[6 * r["b"]:6 * r["b"] + 6])
                if room + fast * h > 0:
                    continue
                back = -self.bounce * fast if fast < -50 * h * 9810 * unit \
                    / 10 else 0.0
                add(r["a"], sign * unit * A[0], r["b"], sign * unit * B[0],
                    max(back, min(-0.2 * room / h, 0.5 * self.size * unit)),
                    0.0, MOST)
        if self.rub > 0:
            self._joint_friction(add)
        self.haste = 0.0
        if self.hand is not None:
            i, on, to, most = self.hand
            r_ = R[i] @ on
            # there in a tenth of a second, never faster than it can stop
            want = (to - x[i] - r_) / max(0.08, 2 * h)
            fast = float(np.linalg.norm(want))
            most_fast = 8 * self.size
            want *= min(1.0, most_fast / max(fast, 1e-9))
            # the parts may be this much faster at the end of the step
            self.haste = min(fast, most_fast)
            for k, u in enumerate(np.eye(3)):
                B = np.concatenate([u, cross(r_, u)])
                add(-1, None, i, B, want[k], -most, most)
        self._touching(add, vw + kick, h)
        if not rows:
            return vw, None
        G = np.array(rows)
        GW = self.by_mass(G, spin)
        A = GW @ G.T
        extra = None
        if self.hard:
            from scipy.linalg import cho_solve
            J, JW, K = self._K
            C = GW @ J.T
            KC = cho_solve(K, C.T, check_finite=False)
            free = np.diag(A).copy()
            A = A - C @ KC
            for on, a_, b_, _at, _gap in self._now:
                if (a_, b_) in self.joined and A[on, on] < 1e-3 * free[on]:
                    # their joint holds them this way already
                    high[on] = 0.0
        b = np.array(aim) - G @ (vw + kick)
        push = _bounded(A, b, np.array(low), np.array(high),
                        np.array(rubs), self.slip)
        vw = vw + push @ GW
        if self.hard:
            extra = -KC @ push
            vw = vw + extra @ JW
        self._note(push, rubs, h)
        for m in self.motors:
            m["now"] = float(push[m["row"]]) / h
        return vw, extra

    def _joint_friction(self, add) -> None:
        """An axle rubs by what it carries, a slide too."""
        x, R = self.x, self.R
        for j in self.job.get("rubs", []):
            load = getattr(self, "about", {}).get(j["con"])
            if load is None:
                continue
            d = R[j["a"]] @ np.array(j["da"])
            side = load - (load @ d) * d
            if j["way"] == "axle":
                most = self.rub * float(np.linalg.norm(side)) * j["radius"]
                A, B = np.zeros(6), np.zeros(6)
                A[3:], B[3:] = -d, d
                add(j["a"], A, j["b"], B, 0.0, -most, most)
                most, ways = self.rub * float(np.linalg.norm(side)), [d]
            else:
                most = self.rub * abs(float(load @ d))
                u = beside(d)
                ways = [u, cross(d, u)]
            ra = R[j["a"]] @ (np.array(j["oa"]) - self.start[j["a"]])
            rb = x[j["a"]] + ra - x[j["b"]]
            for u in ways:
                A, B = np.zeros(6), np.zeros(6)
                A[:3], A[3:] = -u, -cross(ra, u)
                B[:3], B[3:] = u, cross(rb, u)
                add(j["a"], A, j["b"], B, 0.0, -most, most)

    def _touching(self, add, vw, h) -> None:
        self._now: List[Tuple[int, int, int, np.ndarray, float]] = []
        self.near, self.quick, self.rush = math.inf, 0.0, 0.0
        V = vw.reshape(self.n, 6)
        fast = np.linalg.norm(V[:, :3], axis=1) \
            + np.linalg.norm(V[:, 3:], axis=1) * self.reach
        if self.floor is not None:
            for i in np.flatnonzero(~self.fixed):
                skin = self.skins[i]
                if skin is None:
                    continue
                n = np.array(self.floor["way"], float)
                high = float((self.x[i] - self.floor["at"]) @ n)
                room = fast[i] * h * 2 + 0.01
                if high - self.reach[i] > room + fast[i] * 0.01:
                    continue
                p = skin.points @ self.R[i].T
                gap = high + p @ n
                self._close(gap, np.full(len(gap), fast[i]))
                on = gap < room
                if on.any():
                    self._contact(add, V, h, -1, i, p[on] + self.x[i],
                                  np.tile(n, (int(on.sum()), 1)), gap[on])
        # where they will be by the end of the step: what slides flush past
        # an edge now is past it then, and what would be inside shows
        X = self.x + h * V[:, :3]
        T = turned(h * V[:, 3:]) @ self.R if self.pairs else self.R
        if self.pairs:
            half = (np.abs(T) @ self.half[:, :, None])[:, :, 0]
            middle = X + (T @ self.middle[:, :, None])[:, :, 0]
            i, j = np.array(self.pairs).T
            apart = (np.abs(middle[i] - middle[j]) - half[i] - half[j]
                     ).max(1)
        # first what to look at, of all of them, then all of it at once
        asked, lists, points = [], [], []
        for pair, apart in zip(self.pairs, apart if self.pairs else ()):
            a, b = pair
            quick = fast[a] + fast[b] + self.haste
            if self.fixed[a] and self.fixed[b]:
                continue
            room = self.haste * h * 2 + 0.05 + 0.02 * quick * h
            if apart > room + quick * 0.01:
                continue
            for i, j in ((a, b), (b, a)):
                # the points of j, seen from i
                one, two = self.skins[i], self.skins[j]
                p = two.points @ T[j].T + X[j]
                q = (p - X[i]) @ T[i]
                close = room + quick * 0.01
                on = ((q > one.low - close) & (q < one.high + close)).all(1)
                for k, at, d in self.joined.get(pair, ()):
                    # on or in the axle itself: the joint sees to that
                    off = p - X[k] - T[k] @ at
                    d = T[k] @ d
                    on &= (off * off).sum(1) - (off @ d) ** 2 > (
                        0.02 * self.size) ** 2
                if not on.any():
                    continue
                # never in deeper than half of it: that is through it
                deep = 0.5 * min(one.thin, two.thin) + 1.0
                # a point cannot have come nearer than it has moved, so
                # most need no looking at
                seen, side, least = self._seen.setdefault((i, j), (
                    np.zeros_like(q), np.ones(len(q)), np.full(
                        len(q), -math.inf)))
                left = least - np.sqrt(((q - seen) ** 2).sum(1))
                look = np.flatnonzero(on & (left < np.where(
                    side > 0, room, deep)))
                if pair not in self.joined:
                    # how fast each goes by the other, where it is
                    go = V[j, :3] - V[i, :3] + _around(
                        V[j, 3:], p - X[j]) - _around(V[i, 3:], p - X[i])
                    go = np.sqrt((go * go).sum(1)) + self.haste
                    self._close(left[on & (left > 0)], go[on & (left > 0)],
                                min(one.thin, two.thin))
                else:
                    go = None
                if not len(look):
                    continue
                some, those, bound, sign = one.worth(q[look], room, deep)
                seen[look], side[look], least[look] = q[look], sign, bound
                look = look[some]
                if not len(look):
                    continue
                asked.append((pair, i, j, p, look, room, deep, go))
                points.append(q[look])
                lists += [t + self._first[i] for t in those]
        found: Dict[Tuple[int, int], List] = {}
        if asked:
            gaps, ways = _nearest(
                self._edges, self._normals, np.concatenate(points),
                np.repeat(np.arange(len(lists)), [len(t) for t in lists]),
                np.concatenate(lists))
        done = 0
        for pair, i, j, p, look, room, deep, go in asked:
            gap, way = (v[done:done + len(look)] for v in (gaps, ways))
            done += len(look)
            _q, side, least = self._seen[(i, j)]
            side[look], least[look] = np.sign(gap), np.abs(gap)
            if go is not None:
                self._close(np.abs(gap), go[look], min(
                    self.skins[i].thin, self.skins[j].thin))
            ok = (gap < room) & (gap > -deep)
            if ok.any():
                # from a to b
                found.setdefault(pair, []).append((
                    p[look][ok], (way[ok] @ T[i].T) * (
                        1.0 if i == pair[0] else -1.0), gap[ok]))
        for (a, b), some in found.items():
            p, n, gap = (np.concatenate(v) for v in zip(*some))
            # faces that slide flush must not catch on each other's edges
            gap = gap + self.size * (0.003 if (a, b) in self.joined
                                     else 0.0002)
            for i, at, d in self.joined.get((a, b), ()):
                # what does not get in the way of the axle turning
                at, d = X[i] + T[i] @ at, T[i] @ d
                on = np.abs(np.cross(p - at, n) @ d) > 0.02 * self.size
                p, n, gap = p[on], n[on], gap[on]
            if len(p):
                self._contact(add, V, h, a, b, p, n, gap, True)

    def _close(self, gap: np.ndarray, fast: np.ndarray,
               thin: float = math.inf) -> None:
        """How soon two parts may meet, how fast that is, and how many
        times a second it would go through the thinner of the two; there
        is no going through a floor."""
        if not len(gap):
            return
        soon = np.maximum(gap, 0.0) / np.maximum(fast, 1e-9)
        k = int(soon.argmin())
        if soon[k] < self.near:
            self.near = float(soon[k])
        most = float(fast[soon < 0.03].max(initial=0.0))
        self.quick = max(self.quick, most)
        self.rush = max(self.rush, most / max(thin, 1e-9))


    def _contact(self, add, V, h, a, b, p, n, gap, then=False) -> None:
        """The few points that say how two parts touch, each of them kept
        from going in and rubbing.  ``then``: the gaps are those at the end
        of the step."""
        left = np.arange(len(p))
        chosen: List[int] = []
        for _side in range(3):
            if not len(left):
                break
            first = left[gap[left].argmin()]
            same = left[(n[left] @ n[first]) > 0.9]
            some = [first]
            far = np.linalg.norm(p[same] - p[first], axis=1)
            low = gap[same] < gap[first] + max(0.05, h * 200)
            for _more in range(3):
                score = np.where(low, far, -1.0)
                k = int(score.argmax())
                if score[k] < 1e-3 * self.size:
                    break
                some.append(same[k])
                far = np.minimum(far, np.linalg.norm(p[same] - p[same[k]],
                                                     axis=1))
            chosen += some
            left = left[(n[left] @ n[first]) <= 0.9]
        for k in chosen:
            way, at = n[k], p[k]
            rb = at - self.x[b]
            ra = at - self.x[a] if a >= 0 else None

            def speed(u):
                s = float(u @ V[b, :3] + cross(rb, u) @ V[b, 3:])
                return s if a < 0 else s - float(
                    u @ V[a, :3] + cross(ra, u) @ V[a, 3:])

            def both(u):
                B = np.concatenate([u, cross(rb, u)])
                return (None if a < 0 else -np.concatenate(
                    [u, cross(ra, u)])), B
            into = speed(way)
            if then:
                want = into - gap[k] / h
                if want > 0:
                    # in already: out again, but not with a jolt
                    want = min(0.2 * want, 500.0)
            elif gap[k] + into * h > 0:
                continue
            else:
                want = -max(gap[k], 0.0) / h
                if gap[k] < 0:
                    want = min(0.2 * -gap[k] / h, 500.0)
            if into < -100 and self.bounce > 0 and (
                    not then or gap[k] < 0):
                want = max(want, -self.bounce * into)
            A, B = both(way)
            on = add(a, A, b, B, want, 0.0, MOST)
            self._now.append((on, a, b, at, float(gap[k])))
            u = beside(way)
            for side in (u, cross(way, u)):
                A, B = both(side)
                add(a, A, b, B, 0.0, 0.0, 0.0, on)

    def _note(self, push, rubs, h) -> None:
        """The hardest each two have hit each other."""
        sums: Dict[Tuple[int, int], float] = {}
        for on, a, b, _at, _gap in getattr(self, "_now", ()):
            sums[a, b] = sums.get((a, b), 0.0) + float(push[on])
        for pair, hit in sums.items():
            if hit > self.hits.get(pair, (0.0, 0.0))[0]:
                self.hits[pair] = (hit, self.t)


class TooFast(Exception):
    """This step was too long for how fast things go."""


def _bounded(A, b, low, high, rubs, slip) -> np.ndarray:
    """x with A x = b as near as its bounds let it: accelerated projected
    gradients, friction held under what presses there."""
    size = np.sqrt(np.maximum(np.diag(A), 1e-30))
    A = A / size[:, None] / size
    A[np.diag_indices(len(A))] += 1e-6
    b, low, high = b / size, low * size, high * size
    rub = rubs >= 0
    on = rubs[rub]
    ratio = slip * size[rub] / size[on] if rub.any() else None

    def inside(x):
        x = np.clip(x, low, high) if not rub.any() else np.where(
            rub, x, np.clip(x, low, high))
        if rub.any():
            most = ratio * x[on]
            x[rub] = np.clip(x[rub], -most, most)
        return x
    # which of them are at their bounds is guessed, solved for and guessed
    # better, which is nearly always right after a few turns
    state = np.zeros(len(b), int)
    partner = np.where(rub, rubs, 0)
    k = np.zeros(len(b))
    if rub.any():
        k[rub] = ratio
    seen = set()
    for _turn in range(25):
        M, want = A.copy(), b.copy()
        at = np.flatnonzero(state)
        M[at] = 0.0
        M[at, at] = 1.0
        want[at] = np.where(state[at] < 0, low[at], high[at])
        some = at[rub[at]]
        M[some, partner[some]] -= state[some] * k[some]
        want[some] = 0.0
        try:
            x = np.linalg.solve(M, want)
        except np.linalg.LinAlgError:
            break
        most = np.where(rub, k * np.maximum(x[partner], 0.0), high)
        least = np.where(rub, -most, low)
        slack, near = A @ x - b, 1e-7 * (1e-12 + np.abs(x).max())
        new = np.where(state == 0, np.where(x > most + near, 1, np.where(
            x < least - near, -1, 0)), np.where(
                state * slack > 1e-9 * (1 + np.abs(b).max()), 0, state))
        if (new == state).all():
            return inside(x) / size
        state = new
        if state.tobytes() in seen:
            break
        seen.add(state.tobytes())
    # which of them hold is mostly settled at once
    big = float(np.linalg.norm(A, 2))
    # from nothing: each turn then only ever takes energy out
    x = inside(np.zeros(len(b)))
    y, t = x.copy(), 1.0
    for _turn in range(250):
        new = inside(y - (A @ y - b) / big)
        if (y - new) @ (new - x) > 0:
            t = 1.0
        more = (1 + math.sqrt(1 + 4 * t * t)) / 2
        y = new + (t - 1) / more * (new - x)
        done = np.abs(new - x).max() < 1e-6 * (1e-12 + np.abs(new).max())
        x, t = new, more
        if done:
            break
    return x / size


def run(world: World, length: float, frames: int, say=lambda t: None,
        most: float = 0.0) -> Dict[str, np.ndarray]:
    """Go for ``length`` seconds, and keep ``frames`` pictures of it."""
    n = world.n
    out = {"t": np.linspace(0, length, frames + 1),
           "x": np.zeros((frames + 1, n, 3)),
           "R": np.zeros((frames + 1, n, 3, 3)),
           "v": np.zeros((frames + 1, n, 3)),
           "w": np.zeros((frames + 1, n, 3)),
           "energy": np.zeros(frames + 1)}
    cons = sorted({r["con"] for r in world.hard})
    push = np.zeros((frames + 1, len(cons)))
    drive = np.zeros((frames + 1, len(world.motors)))
    pull = np.zeros((frames + 1, len(world.springs)))

    def keep(k):
        out["x"][k], out["R"][k] = world.x, world.R
        out["v"][k], out["w"][k] = world.v, world.w
        out["energy"][k] = world.energy()
    keep(0)
    touches = bool(world.pairs) or world.floor is not None
    most = most or (1e-3 if world.soft else 2e-3)
    told = time.monotonic()
    for k in range(1, frames + 1):
        end = out["t"][k]
        while world.t < end - 1e-9:
            spin = float(np.linalg.norm(world.w, axis=1).max(initial=0.0))
            h = min(most, 0.04 / max(spin, 1e-9))
            if touches and world.near < 4 * h and world.quick * h > 0.2:
                h = min(h, most / 4)
            left = end - world.t
            h = left / math.ceil(left / h - 1e-9)
            world.go(h)
            for j, c in enumerate(cons):
                push[k, j] = max(push[k, j], world.push.get(c, 0.0))
            for j, m in enumerate(world.motors):
                now = m.get("now", 0.0)
                if abs(now) > abs(drive[k, j]):
                    drive[k, j] = now
        for j, s in enumerate(world.springs):
            pull[k, j] = s.get("now", 0.0)
        keep(k)
        if time.monotonic() - told > 0.3:
            told = time.monotonic()
            say("%.1f of %.3g s" % (world.t, length))
    if len(push) > 1:
        push[0], drive[0], pull[0] = push[1], drive[1], pull[1]
    out.update(push=push, cons=np.array(cons, int), drive=drive, pull=pull)
    return out


def _stuck(world: World, pair: Tuple[int, int]) -> bool:
    """Whether two parts with a joint between them are in each other, and
    where it would keep the joint from going."""
    from scipy.linalg import cho_solve
    was, world.pairs = world.pairs, [pair]
    floor, world.floor = world.floor, None
    rows: List[np.ndarray] = []

    def add(a, A, b, B, *_more):
        row = np.zeros(6 * world.n)
        row[6 * a:6 * a + 6] += A
        row[6 * b:6 * b + 6] += B
        rows.append(row)
        return len(rows) - 1
    try:
        world._touching(add, np.zeros(6 * world.n), 1e-3)
    finally:
        world.pairs, world.floor = was, floor
    if not rows:
        return False
    spin = world.weights(world.R)
    G = np.array(rows)
    GW = world.by_mass(G, spin)
    A = np.einsum("ij,ij->i", GW, G)
    J, _JW, K = world._factor(world.jacobian(world.x, world.R), spin)
    C = GW @ J.T
    left = A - np.einsum("ij,ji->i", C, cho_solve(K, C.T))
    return any(gap < 0 and left[on] > 1e-3 * A[on]
               for on, _a, _b, _at, gap in world._now)


def _overlaps(world: World) -> List[str]:
    """Pairs that are in each other from the start are left to go through
    each other: a press fit, or a screw drawn in a smaller hole."""
    kept, some = [], 0
    for a, b in world.pairs:
        if (a, b) in world.joined:
            if _stuck(world, (a, b)):
                some += 1
            else:
                kept.append((a, b))
            continue
        deep = 0.0
        for i, j in ((a, b), (b, a)):
            one = world.skins[i]
            q = (world.skins[j].points @ world.R[j].T + world.x[j]
                 - world.x[i]) @ world.R[i]
            on = ((q > one.low - 0.1) & (q < one.high + 0.1)).all(1)
            if on.any():
                deep = min(deep, float(one.outside(q[on])[0].min()))
        if deep < -0.05:
            some += 1
        else:
            kept.append((a, b))
    world.pairs = kept
    return ["%d pair%s of parts overlap from the start and do not bump into "
            "each other" % (some, "" if some == 1 else "s")] if some else []


def solve(folder: str, job: Dict[str, Any], say) -> Dict[str, Any]:
    started = time.time()
    path = os.path.join(folder, "skins.npz")
    meshes = {}
    if os.path.exists(path):
        with np.load(path) as data:
            meshes = {k: data[k] for k in data.files}
    say("Getting ready")
    world = World(job, meshes)
    notes = _overlaps(world)
    got = run(world, float(job["length"]), int(job["frames"]), say)
    np.savez_compressed(os.path.join(folder, "result.npz"), **{
        k: v.astype("f4") if v.dtype.kind == "f" else v
        for k, v in got.items()})
    return {"what": MOTION, "notes": notes, "hits": [
        [int(a), int(b), float(hit), float(when)] for (a, b), (hit, when) in world.hits.items()],
        "seconds": round(time.time() - started, 1)}


