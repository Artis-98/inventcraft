"""What an airflow looks like: paths through the air, a coloured slice and
the pockets where it stays, each as plain coloured triangles.  No window
in here, so a picture for an agent is made of the same."""
from __future__ import annotations

from typing import List, Tuple

import numpy as np

from .airflow import STALE, AirResult
from .airflow_solver import FAN, FLUID, SIDES, VENT
from .study import Bands, _cut, ramp

SPEED, AGE, HEAT = "speed", "age", "heat"
TITLES = {SPEED: "Speed, m/s", AGE: "Age of the air, changes",
          HEAT: "Temperature, \u00b0C"}


def top_of(result: AirResult, what: str) -> float:
    """Where the colours end: the few fastest cubes do not set it."""
    if what == AGE:
        return 2 * STALE
    fluid = result.kind == FLUID
    top = result.summary["warm"]["high"] - result.summary["warm"]["air"] \
        if what == HEAT else float(np.percentile(np.linalg.norm(
            result.u[fluid], axis=1), 99))
    return _round(top)


def _round(top: float) -> float:
    """A round number to read beside the colours."""
    step = 10.0 ** np.floor(np.log10(max(top, 1e-9)))
    return float(np.ceil(top / step * 2) / 2 * step)


def _legend(top: float, count: int):
    levels = np.linspace(0, top, count + 1)
    paint = [ramp(i / max(1, count - 1)) for i in range(count)]
    return [(float(levels[i]), float(levels[i + 1]), paint[i])
            for i in range(count)]


def _paint(p, v, top: float, count: int = 12) -> Bands:
    """Triangles (n, 3, 3) with values (n, 3), cut into bands."""
    for level in np.linspace(0, top, count + 1)[1:-1]:
        p, v = _cut(p, v, level)
    which = np.clip((v.mean(1) / top * count).astype(int), 0, count - 1)
    legend = _legend(top, count)
    paint = np.array([c for _a, _b, c in legend])[which]
    return Bands(p.reshape(-1, 3), np.arange(len(p) * 3).reshape(-1, 3),
                 np.repeat(paint, 3, 0), legend, 0.0, top)


def at(result: AirResult, points: np.ndarray, field: np.ndarray
       ) -> np.ndarray:
    """A field read between the cubes, at (n, 3) points of the model."""
    from scipy.ndimage import map_coordinates
    where = ((points - result.low) / result.h - 0.5).T
    if field.ndim == 3:
        return map_coordinates(field, where, order=1, mode="nearest")
    return np.stack([map_coordinates(field[..., k], where, order=1,
                                     mode="nearest") for k in range(3)], 1)


def trails(result: AirResult, count: int = 150, seed: int = 1
           ) -> List[np.ndarray]:
    """Lines the air follows: most from where it comes in, the rest from
    anywhere in the space, so what only goes round in a corner shows."""
    rng = np.random.default_rng(seed)
    fluid = result.kind == FLUID
    enters = np.zeros(fluid.shape, bool)
    for c in SIDES:
        there = np.roll(np.isin(result.kind, (FAN, VENT)), tuple(c),
                        (0, 1, 2)) & fluid
        enters |= there & (result.u @ c > 0)
    first, rest = np.argwhere(enters), np.argwhere(fluid)
    many = min(len(first), int(count * 0.55))
    some = np.concatenate([
        first[rng.choice(len(first), many, replace=False)],
        rest[rng.choice(len(rest), count - many, replace=False)]])
    start = result.low + (some + 0.5 + rng.uniform(-0.3, 0.3, some.shape)) \
        * result.h
    size = float(np.max(result.kind.shape)) * result.h
    step = max(0.6 * result.h, size / 220)
    ahead = _follow(result, start, step, 420)
    back = _follow(result, start[many:], -step, 210)
    out = ahead[:many] + [np.concatenate([b[:0:-1], a]) for a, b in
                          zip(ahead[many:], back)]
    return [t for t in out if len(t) > 6]


def _follow(result, start, step: float, steps: int) -> List[np.ndarray]:
    p, live = start.copy(), np.ones(len(start), bool)
    kept, ends = [p.copy()], np.zeros(len(start), int)
    shape = np.array(result.kind.shape)

    def way(q):
        v = at(result, q, result.u)
        size = np.linalg.norm(v, axis=1)
        return v / np.maximum(size, 1e-12)[:, None], size
    for k in range(1, steps):
        use = np.flatnonzero(live)
        if not len(use):
            break
        v, size = way(p[use])
        w, _size = way(p[use] + 0.5 * step * v)
        new = p[use] + step * w
        cell = np.floor((new - result.low) / result.h).astype(int)
        inside = ((cell >= 0) & (cell < shape)).all(1)
        cell = np.clip(cell, 0, shape - 1)
        good = inside & (size > 1e-5) & (result.kind[tuple(cell.T)] == FLUID)
        live[use[~good]] = False
        p[use[good]] = new[good]
        ends[use[good]] = k
        kept.append(p.copy())
    whole = np.stack(kept, 1)
    return [whole[i, :ends[i] + 1] for i in range(len(start))]


def paths(result: AirResult, count: int = 150, what: str = SPEED) -> Bands:
    """The trails as thin tubes, coloured, with heads that say which way."""
    top, read = _along(result, what)
    size = float(np.max(result.kind.shape)) * result.h
    thick = size * 0.0016
    points, tris, value, n = [], [], [], 0
    for line in _trails(result, count):
        line = np.concatenate([line[:-1:3], line[-1:]])
        if len(line) < 3:
            continue
        way = np.gradient(line, axis=0)
        way /= np.maximum(np.linalg.norm(way, axis=1), 1e-12)[:, None]
        # a side that is carried along, so the tube does not twist
        side = np.cross(way[0], np.eye(3)[np.abs(way[0]).argmin()])
        sides = []
        for w in way:
            side = side - w * (side @ w)
            side = side / max(np.linalg.norm(side), 1e-12)
            sides.append(side)
        a = np.array(sides)
        b = np.cross(way, a)
        v = read(line)
        ring = [a * np.cos(t) + b * np.sin(t)
                for t in (0, 2 * np.pi / 3, 4 * np.pi / 3)]
        points.append(np.stack([line + thick * r for r in ring], 1
                               ).reshape(-1, 3))
        value.append(np.repeat(v, 3))
        k = n + 3 * np.arange(len(line) - 1)[:, None]
        for i in range(3):
            j = (i + 1) % 3
            tris += [k + [[i, j, 3 + i]], k + [[j, 3 + j, 3 + i]]]
        n += 3 * len(line)
        for m in range(len(line) // 2, len(line), 26):
            points.append(np.concatenate([
                [line[m] + 3.2 * thick * r[m] for r in ring],
                [line[m] + 11 * thick * way[m]]]))
            value.append(np.repeat(v[m], 4))
            tris.append(n + np.array([[0, 1, 3], [1, 2, 3], [2, 0, 3],
                                      [0, 2, 1]]))
            n += 4
    legend = _legend(top, 12)
    if not points:
        return Bands(np.zeros((0, 3)), np.zeros((0, 3), int),
                     np.zeros((0, 3)), legend, 0.0, top)
    which = np.clip((np.concatenate(value) / top * 12).astype(int), 0, 11)
    out = Bands(np.concatenate(points), np.concatenate(tris),
                np.array([c for _a, _b, c in legend])[which], legend, 0.0,
                top)
    if what == HEAT:
        _warmer(out, result)
    return out


def _trails(result: AirResult, count: int) -> List[np.ndarray]:
    """The trails, followed once: to colour them again is quick then."""
    held = result.__dict__.setdefault("_trails", {})
    if count not in held:
        held[count] = trails(result, count)
    return held[count]


def _along(result: AirResult, what: str):
    """The top of the colours for the air alone, and what reads the field
    at points of it, with nothing of the walls mixed in."""
    if what != HEAT:
        field = result.age if what == AGE else np.linalg.norm(result.u,
                                                              axis=-1)
        return top_of(result, what), lambda p: at(result, p, field)
    fluid = (result.kind == FLUID).astype(float)
    rise = np.where(fluid > 0, np.nan_to_num(
        result.t - result.summary["warm"]["air"]), 0.0)
    # the parts, and the air that touches them, are far warmer than the
    # rest: on their colours all of it would be one blue
    top = _round(float(max(np.percentile(rise[fluid > 0], 97),
                           1.5 * result.summary["warm"]["leaves"]
                           - 1.5 * result.summary["warm"]["air"], 0.1)))
    return top, lambda p: at(result, p, rise) / np.maximum(
        at(result, p, fluid), 1e-6)


def moving(result: AirResult, frames: int, what: str = SPEED,
           count: int = 150) -> List[Bands]:
    """Heads that travel the trails as fast as the air does there: one
    picture after another, the last leading into the first."""
    top, read = _along(result, what)
    colours = np.array([c for _a, _b, c in _legend(top, 12)])
    speed = np.linalg.norm(result.u, axis=-1)
    size = float(np.max(result.kind.shape)) * result.h
    lines = []
    for line in _trails(result, count):
        v = np.maximum(at(result, line, speed), 1e-4)
        length = np.linalg.norm(np.diff(line, axis=0), axis=1)
        when = np.concatenate([[0], np.cumsum(length / (0.5 * (
            v[1:] + v[:-1])))])
        lines.append((line, when, read(line)))
    if not lines:
        return []
    # how long it is from one head to the next on a trail
    apart = float(np.median([w[-1] for _l, w, _v in lines])) / 6
    out = []
    for f in range(frames):
        at_, way, value = [], [], []
        for i, (line, when, v) in enumerate(lines):
            # not all in step
            t = np.arange((f / frames + i * 0.618) % 1.0 * apart, when[-1],
                          apart)[:60]
            if not len(t):
                continue
            here = np.stack([np.interp(t, when, line[:, k])
                             for k in range(3)], 1)
            j = np.clip(np.searchsorted(when, t), 1, len(line) - 1)
            at_.append(here)
            way.append(line[j] - line[j - 1])
            value.append(np.interp(t, when, v))
        p, d, v = np.concatenate(at_), np.concatenate(way), \
            np.concatenate(value)
        d /= np.maximum(np.linalg.norm(d, axis=1), 1e-12)[:, None]
        a = np.cross(d, np.eye(3)[np.abs(d).argmin(1)])
        a /= np.linalg.norm(a, axis=1)[:, None]
        b = np.cross(d, a)
        wide, long = size * 0.0055, size * 0.02
        ring = [p + wide * (a * np.cos(t) + b * np.sin(t))
                for t in (0, 2 * np.pi / 3, 4 * np.pi / 3)]
        points = np.stack(ring + [p + long * d], 1).reshape(-1, 3)
        tris = (4 * np.arange(len(p))[:, None, None] + np.array(
            [[0, 1, 3], [1, 2, 3], [2, 0, 3], [0, 2, 1]])).reshape(-1, 3)
        which = np.clip((v / top * 12).astype(int), 0, 11)
        out.append(Bands(points, tris, np.repeat(colours[which], 4, 0), [],
                         0.0, top))
    return out


def slice_at(result: AirResult, axis: int, part: float, what: str = SPEED
             ) -> Tuple[Bands, float]:
    """A coloured cut across the space, ``part`` of the way along; and
    where that is."""
    fluid = np.isfinite(result.t) if what == HEAT else result.kind == FLUID
    along = np.flatnonzero(fluid.any(tuple(k for k in range(3)
                                           if k != axis)))
    k = int(round(along[0] + part * (along[-1] - along[0])))
    here = np.take(fluid, k, axis)
    field = np.take(
        np.nan_to_num(result.t - result.summary["warm"]["air"])
        if what == HEAT else result.age if what == AGE
        else np.linalg.norm(result.u, axis=-1), k, axis).astype(float)
    # corners take the mean of the air round them, so it reaches the walls
    total = np.zeros((here.shape[0] + 1, here.shape[1] + 1))
    many = np.zeros_like(total)
    for i in (0, 1):
        for j in (0, 1):
            cut = (slice(i, i + here.shape[0]), slice(j, j + here.shape[1]))
            total[cut] += np.where(here, field, 0)
            many[cut] += here
    corner = total / np.maximum(many, 1)
    i, j = np.nonzero(here)
    b, c = [m for m in range(3) if m != axis]
    where = float(result.low[axis] + (k + 0.5) * result.h)

    def node(di, dj):
        p = np.zeros((len(i), 3))
        p[:, axis] = where
        p[:, b] = result.low[b] + (i + di) * result.h
        p[:, c] = result.low[c] + (j + dj) * result.h
        return p, corner[i + di, j + dj]
    q = [node(0, 0), node(1, 0), node(1, 1), node(0, 1)]
    p = np.concatenate([np.stack([q[m][0] for m in some], 1)
                        for some in ((0, 1, 2), (0, 2, 3))])
    v = np.concatenate([np.stack([q[m][1] for m in some], 1)
                        for some in ((0, 1, 2), (0, 2, 3))])
    top = top_of(result, what)
    out = _paint(p, np.minimum(v, top * 0.9999), top)
    if what == HEAT:
        _warmer(out, result)
    return out, where


def _warmer(bands: Bands, result: AirResult) -> None:
    """The colours stand for so much over the air: said in degrees."""
    air = result.summary["warm"]["air"]
    bands.legend = [(a + air, b + air, c) for a, b, c in bands.legend]
    bands.low, bands.high = bands.low + air, bands.high + air


def parts_inside(result: AirResult, top: float = 0.0) -> Bands:
    """The skin of every part that is wholly inside, by how warm it is;
    ``top`` over the air's own is where the colours end."""
    body, t = result.body, result.t
    outside = np.isnan(t)
    reached = np.zeros(int(body.max()) + 2, bool)
    for c in SIDES:
        on = np.roll(outside, tuple(c), (0, 1, 2)) & (body >= 0)
        reached[np.unique(body[on])] = True
    count = len(result.summary["warm"]["bodies"])
    inner = (body >= 0) & (body < count) & ~reached[body]
    rise = np.nan_to_num(t - result.summary["warm"]["air"])
    p, v = [np.zeros((0, 3, 3))], [np.zeros((0, 3))]
    h = result.h
    for c in SIDES:
        axis = int(np.abs(c).argmax())
        cells = np.argwhere(inner & (np.roll(body, tuple(-c), (0, 1, 2))
                                     != body))
        if not len(cells):
            continue
        a, b = [k for k in range(3) if k != axis]
        quad = np.repeat(cells[:, None].astype(float), 4, 1)
        quad[:, :, axis] += c[axis] > 0
        for m, (i, j) in enumerate(((0, 0), (1, 0), (1, 1), (0, 1))):
            quad[:, m, a] += i
            quad[:, m, b] += j
        quad = result.low + quad * h
        warm = np.repeat(rise[tuple(cells.T)][:, None], 3, 1)
        for some in ((0, 1, 2), (0, 2, 3)):
            p.append(quad[:, some])
            v.append(warm)
    top = top or top_of(result, HEAT)
    out = _paint(np.concatenate(p), np.minimum(np.concatenate(v),
                                               top * 0.9999), top)
    _warmer(out, result)
    return out


def pockets(result: AirResult, over: float = STALE
            ) -> Tuple[np.ndarray, np.ndarray]:
    """The skin round the air older than ``over``: points, triangles."""
    from scipy import ndimage
    fluid = result.kind == FLUID
    many = max(1, int(round((fluid.sum() / 4e5) ** (1 / 3))))
    age = np.where(fluid, result.age, 0.0)
    if many > 1:
        n = [s // many * many for s in age.shape]
        shape = (n[0] // many, many, n[1] // many, many, n[2] // many, many)
        age = age[:n[0], :n[1], :n[2]].reshape(shape).mean((1, 3, 5))
    old = age > over
    label, found = ndimage.label(old)
    if found:                           # not every speck
        size = ndimage.sum_labels(old, label, range(1, found + 1))
        old &= np.isin(label, 1 + np.flatnonzero(size >= 8))
    age = np.where(old, age, np.minimum(age, over * 0.999))
    f = np.pad(age, 1) - over
    # one point in every block of eight the skin goes through, in the
    # middle of where it crosses the block's edges
    n = tuple(s - 1 for s in f.shape)
    total, crossed = np.zeros(n + (3,)), np.zeros(n)
    step = np.eye(3, dtype=int)
    for a in range(3):
        b, c = [k for k in range(3) if k != a]
        for i in (0, 1):
            for j in (0, 1):
                off = i * step[b] + j * step[c]
                p = f[tuple(slice(o, o + m) for o, m in zip(off, n))]
                end = off + step[a]
                q = f[tuple(slice(o, o + m) for o, m in zip(end, n))]
                cuts = (p > 0) != (q > 0)
                t = np.where(cuts, p / np.where(cuts, p - q, 1), 0)
                crossed += cuts
                total += (off + t[..., None] * step[a]) * cuts[..., None]
    live = crossed > 0
    number = np.full(n, -1)
    number[live] = np.arange(live.sum())
    where = np.argwhere(live) + total[live] / crossed[live][:, None]
    tris = []
    for a in range(3):
        b, c = (a + 1) % 3, (a + 2) % 3
        cut = [slice(1, -1)] * 3
        cut[a] = slice(0, -1)
        nxt = list(cut)
        nxt[a] = slice(1, None)
        p, q = f[tuple(cut)] > 0, f[tuple(nxt)] > 0
        for one, turn in ((p & ~q, False), (~p & q, True)):
            i = np.argwhere(one) + 1
            i[:, a] -= 1
            quad = [number[tuple((i - s).T)] for s in (
                step[b] + step[c], step[c], 0 * step[b], step[b])]
            if turn:
                quad.reverse()
            for some in ((0, 1, 2), (0, 2, 3)):
                tris.append(np.stack([quad[m] for m in some], 1))
    h = result.h * many
    # padded by one, and values sit in the middle of the cubes
    return result.low + (where - 0.5) * h, np.concatenate(tris)
