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


def skew(v: np.ndarray) -> np.ndarray:
    return np.array([[0, -v[2], v[1]], [v[2], 0, -v[0]], [-v[1], v[0], 0]])


def cross(a, b) -> np.ndarray:
    return np.array([a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2],
                     a[0] * b[1] - a[1] * b[0]])


def turned(w: np.ndarray) -> np.ndarray:
    """The rotations of (n, 3) rotation vectors."""
    angle = np.linalg.norm(w, axis=1)
    small = angle < 1e-8
    a = np.where(small, 1.0, angle)
    s = np.where(small, 1.0, np.sin(a) / a)[:, None, None]
    c = np.where(small, 0.5, (1 - np.cos(a)) / a ** 2)[:, None, None]
    k = np.zeros((len(w), 3, 3))
    k[:, 0, 1], k[:, 0, 2], k[:, 1, 2] = -w[:, 2], w[:, 1], -w[:, 0]
    k[:, 1, 0], k[:, 2, 0], k[:, 2, 1] = w[:, 2], -w[:, 1], w[:, 0]
    return np.eye(3) + s * k + c * (k @ k)


class Skin:
    """A part's surface: how far a point is outside of it, and which way
    is out."""

    def __init__(self, points: np.ndarray, tris: np.ndarray) -> None:
        from scipy.spatial import cKDTree
        self.low, self.high = points.min(0), points.max(0)
        size = float((self.high - self.low).max())
        p = points[tris]
        area = 0.5 * np.linalg.norm(np.cross(p[:, 1] - p[:, 0],
                                             p[:, 2] - p[:, 0]), axis=1)
        p = p[area > 1e-9 * size * size]
        # small enough that the nearest is among the few nearest middles
        limit = max(size / 24, math.sqrt(area.sum() / 6000))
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
        self.p = p
        n = np.cross(p[:, 1] - p[:, 0], p[:, 2] - p[:, 0])
        self.n = n / np.linalg.norm(n, axis=1)[:, None]
        self.tree = cKDTree(p.mean(1))
        # what of it can touch something: its corners, and its skin evenly
        corners = np.unique(np.round(points[np.unique(tris)], 6), axis=0)
        rest = np.unique(np.round(p.reshape(-1, 3), 6), axis=0)
        cell = size / 9
        keys = np.floor((rest - self.low) / max(cell, 1e-9)).astype(int)
        _u, first = np.unique(keys, axis=0, return_index=True)
        if len(corners) > 1200:
            keys = np.floor((corners - self.low) / (size / 40)).astype(int)
            _u, at = np.unique(keys, axis=0, return_index=True)
            corners = corners[at]
        self.points = np.unique(np.concatenate([corners, rest[first]]),
                                axis=0)
        self.thin = float((self.high - self.low).min())
        self.round = float(np.linalg.norm(
            p - p.mean(1, keepdims=True), axis=2).max())

    def outside(self, x: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
        """How far each point is outside, less than nothing inside, and
        the way out."""
        k = min(10, len(self.p))
        _d, near = self.tree.query(x, k=k)
        near = near.reshape(len(x), k)
        a, b, c = (self.p[near, i] for i in range(3))
        at = _closest(x[:, None, :], a, b, c)
        off = x[:, None, :] - at
        far = np.linalg.norm(off, axis=2)
        best = far.min(1)
        # an edge or a corner: the triangles that meet there, together
        tied = far <= best[:, None] + 1e-7 * (1 + best[:, None])
        n = (self.n[near] * tied[:, :, None]).sum(1)
        n /= np.maximum(np.linalg.norm(n, axis=1), 1e-12)[:, None]
        pick = far.argmin(1)
        way = off[np.arange(len(x)), pick]
        side = np.where((way * n).sum(1) >= 0, 1.0, -1.0)
        clear = best > 1e-6
        out = np.where(clear[:, None], side[:, None] * way
                       / np.maximum(best, 1e-12)[:, None], n)
        return side * best, out


def _closest(p, a, b, c):
    """The nearest point of each triangle (Ericson)."""
    ab, ac, ap = b - a, c - a, p - a

    def dot(u, v):
        return (u * v).sum(-1)
    d1, d2 = dot(ab, ap), dot(ac, ap)
    bp, cp = p - b, p - c
    d3, d4, d5, d6 = dot(ab, bp), dot(ac, bp), dot(ab, cp), dot(ac, cp)
    va, vb, vc = d3 * d6 - d5 * d4, d5 * d2 - d1 * d6, d1 * d4 - d3 * d2

    def over(u, v):
        return u / np.where(np.abs(v) < 1e-300, 1e-300, v)
    whole = over(np.ones_like(va), va + vb + vc)
    v, w = vb * whole, vc * whole
    out = a + v[..., None] * ab + w[..., None] * ac

    def put(when, what):
        nonlocal out
        out = np.where(when[..., None], what, out)
    t = over(d4 - d3, (d4 - d3) + (d5 - d6))
    put((va <= 0) & (d4 - d3 >= 0) & (d5 - d6 >= 0),
        b + t[..., None] * (c - b))
    put((vb <= 0) & (d2 >= 0) & (d6 <= 0),
        a + over(d2, d2 - d6)[..., None] * ac)
    put((d6 >= 0) & (d5 <= d6), np.broadcast_to(c, out.shape))
    put((vc <= 0) & (d1 >= 0) & (d3 <= 0),
        a + over(d1, d1 - d3)[..., None] * ab)
    put((d3 >= 0) & (d4 <= d3), np.broadcast_to(b, out.shape))
    put((d1 <= 0) & (d2 <= 0), np.broadcast_to(a, out.shape))
    return out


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
        self.reach = np.array([0.0 if s is None else float(np.linalg.norm(
            s.points, axis=1).max()) for s in self.skins])
        self.push: Dict[int, float] = {}        # each constraint's force now
        self.near, self.quick = math.inf, 0.0
        self.hits: Dict[Tuple[int, int], Tuple[float, float]] = {}
        self._held: Dict[int, np.ndarray] = {}
        self._K = None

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
        out = []
        for r in self.hard:
            if "link" in r:
                o = r["other"]
                o["now"] = self._measure(o, x, R, keep)
                unit = self.size if r["type"] == ANGLE else 1.0
                out.append(np.array([unit * (self._measure(r, x, R, keep)
                                             - self._linked(r)[0])]))
            else:
                out.append(self.value(r, x, R, keep))
        return np.concatenate(out) if out else np.zeros(0)

    def jacobian(self, x, R) -> np.ndarray:
        m = sum(WIDE[r["type"]] for r in self.hard)
        J, at = np.zeros((m, 6 * self.n)), 0
        for r in self.hard:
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
            at += w
        return J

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
                if np.abs(off).max() < 1e-9 * self.size:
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
        self.push = {}
        self.about: Dict[int, np.ndarray] = {}
        at = 0
        J = self._K[0]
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
            A = A - C @ KC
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
                u = np.cross(d, np.eye(3)[int(np.abs(d).argmin())])
                u /= np.linalg.norm(u)
                ways = [u, np.cross(d, u)]
            ra = R[j["a"]] @ (np.array(j["oa"]) - self.start[j["a"]])
            rb = x[j["a"]] + ra - x[j["b"]]
            for u in ways:
                A, B = np.zeros(6), np.zeros(6)
                A[:3], A[3:] = -u, -cross(ra, u)
                B[:3], B[3:] = u, cross(rb, u)
                add(j["a"], A, j["b"], B, 0.0, -most, most)

    def _touching(self, add, vw, h) -> None:
        self._now: List[Tuple[int, int, int, np.ndarray]] = []
        self.near, self.quick = math.inf, 0.0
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
                self._close(float(gap.min()), fast[i])
                on = gap < room
                if on.any():
                    self._contact(add, V, h, -1, i, p[on] + self.x[i],
                                  np.tile(n, (int(on.sum()), 1)), gap[on])
        for a, b in self.pairs:
            apart = np.linalg.norm(self.x[a] - self.x[b])
            quick = fast[a] + fast[b]
            if self.fixed[a] and self.fixed[b]:
                continue
            room = quick * h * 2 + 0.01
            if apart - self.reach[a] - self.reach[b] > room + quick * 0.01:
                continue
            spots, ways, gaps = [], [], []
            for i, j, sign in ((a, b, -1.0), (b, a, 1.0)):
                # the points of j, seen from i
                one, two = self.skins[i], self.skins[j]
                p = two.points @ self.R[j].T + self.x[j]
                q = (p - self.x[i]) @ self.R[i]
                close = room + quick * 0.01
                on = ((q > one.low - close) & (q < one.high + close)).all(1)
                if not on.any():
                    continue
                # those far from its skin, in a hollow of it say, not at all
                some = np.flatnonzero(on)
                far = one.tree.query(q[some], distance_upper_bound=one.round
                                     + close + min(one.thin, two.thin) / 2)[0]
                on[some[~np.isfinite(far)]] = False
                if not on.any():
                    continue
                gap, way = one.outside(q[on])
                self._close(float(np.abs(gap).min()), quick)
                # never in deeper than half of it: that is through it
                ok = (gap < room) & (gap > -0.5 * min(one.thin, two.thin)
                                     - 1.0)
                if ok.any():
                    spots.append(p[on][ok])
                    # from a to b
                    ways.append(-sign * (way[ok] @ self.R[i].T))
                    gaps.append(gap[ok])
            if spots:
                self._contact(add, V, h, a, b, np.concatenate(spots),
                              np.concatenate(ways), np.concatenate(gaps))

    def _close(self, gap: float, fast: float) -> None:
        """How soon two parts may meet, and how fast that is."""
        soon = max(gap, 0.0) / max(fast, 1e-9)
        if soon < self.near:
            self.near, self.quick = soon, fast

    def _contact(self, add, V, h, a, b, p, n, gap) -> None:
        """The few points that say how two parts touch, each of them kept
        from going in and rubbing."""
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
            if gap[k] + into * h > 0:
                continue
            want = -max(gap[k], 0.0) / h
            if gap[k] < 0:
                want = min(0.2 * -gap[k] / h, 500.0)
            if into < -100 and self.bounce > 0:
                want = max(want, -self.bounce * into)
            A, B = both(way)
            on = add(a, A, b, B, want, 0.0, MOST)
            self._now.append((on, a, b, at))
            u = np.cross(way, np.eye(3)[int(np.abs(way).argmin())])
            u /= np.linalg.norm(u)
            for side in (u, np.cross(way, u)):
                A, B = both(side)
                add(a, A, b, B, 0.0, 0.0, 0.0, on)

    def _note(self, push, rubs, h) -> None:
        """The hardest each two have hit each other."""
        sums: Dict[Tuple[int, int], float] = {}
        for on, a, b, _at in getattr(self, "_now", ()):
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
    A[np.diag_indices(len(A))] += 1e-9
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
    x = inside(np.linalg.lstsq(A, b, rcond=1e-9)[0])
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
    most = most or (1e-3 if touches or world.soft else 2e-3)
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
            for _turn in range(8):
                was = (world.x, world.R, world.v, world.w, world.t,
                       [r.get("was") for r in world.rows])
                try:
                    world.step(h)
                    break
                except TooFast:
                    (world.x, world.R, world.v, world.w, world.t,
                     some) = was
                    for r, a in zip(world.rows, some):
                        if a is not None:
                            r["was"] = a
                    world._K = None
                    h /= 4
            else:
                raise RuntimeError("things went too fast to follow at "
                                   "%.3g s" % world.t)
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


def _overlaps(world: World) -> List[str]:
    """Pairs that are in each other from the start are left to go through
    each other: a press fit, or a screw drawn in a smaller hole."""
    kept, some = [], 0
    for a, b in world.pairs:
        deep = 0.0
        for i, j in ((a, b), (b, a)):
            one = world.skins[i]
            q = world.skins[j].points + world.x[j] - world.x[i]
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


