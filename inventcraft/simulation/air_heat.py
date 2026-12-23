"""How warm the parts and the air get in an enclosure, once the flow is
known: heat goes through the solids, into the air that passes them, and out
with it.

On the cubes of the flow, one temperature a cube.  The air takes heat over
the half cube next to a face, so a grid too rough for the thin layer of air
on a surface says so by not agreeing with the finer one.  Fans only: warm
air rising by itself is not in it, nor what a face radiates inside.
"""
from __future__ import annotations

from typing import Any, Dict, Sequence

import numpy as np

AIR = 0.026                             # W/mK
HOLDS = 1.19 * 1006.0                   # J/m3K, of air at 22 degrees
AXES = (0, 1, 2)


def _pairs(shape, axis):
    """Two slices: each cube, and the next one along the axis."""
    a = [slice(None)] * 3
    b = [slice(None)] * 3
    a[axis], b[axis] = slice(None, -1), slice(1, None)
    return tuple(a), tuple(b)


def _balanced(fluid, fans, vents, u):
    """The flow through every face between two cubes, m/s, with as much out
    of each cube as goes in: the mean of a flow on a grid is a little off,
    and heat would be made or lost there."""
    import scipy.sparse as sp
    from . import solver as fe
    open_ = fans | vents
    number = np.full(fluid.shape, -1, "i8")
    number[fluid] = np.arange(int(fluid.sum()))
    n = int(fluid.sum())
    faces, rows, cols, vals = [], [], [], []
    extra, diagonal = np.zeros(n), np.zeros(n)
    blown = drawn = 0.0
    for axis in AXES:
        a, b = _pairs(fluid.shape, axis)
        both = fluid[a] & fluid[b]
        # through an opening: as fast as the air beside it, or as driven
        ends = (fluid[a] & open_[b]) | (open_[a] & fluid[b])
        v = np.zeros(both.shape)
        v[both] = 0.5 * (u[a][both][:, axis] + u[b][both][:, axis])
        driven = fans[a][ends] | fans[b][ends]
        v[ends] = np.where(fluid[a][ends] == driven, u[b][ends][:, axis],
                           u[a][ends][:, axis])
        out = v[ends] * np.where(fluid[a][ends], 1.0, -1.0)
        blown -= float(out[driven].sum())
        drawn += float(out[~driven].sum())
        faces.append(v)
    # the speed beside a vent is a little off: what the fans bring leaves
    if drawn * blown > 0:
        for axis in AXES:
            a, b = _pairs(fluid.shape, axis)
            faces[axis][(fluid[a] & vents[b]) | (vents[a] & fluid[b])] \
                *= blown / drawn
    for axis in AXES:
        a, b = _pairs(fluid.shape, axis)
        both = fluid[a] & fluid[b]
        ends = (fluid[a] & open_[b]) | (open_[a] & fluid[b])
        v = faces[axis]
        i, j = number[a][both], number[b][both]
        rows += [i, j]
        cols += [j, i]
        vals += [-np.ones(len(i))] * 2
        np.add.at(diagonal, i, 1.0)
        np.add.at(diagonal, j, 1.0)
        for side, sign in ((a, 1.0), (b, -1.0)):
            on = (both | ends) & fluid[side]
            np.add.at(extra, number[side][on], sign * v[on])
    # what the openings leave over is shared by every cube, next to nothing
    extra -= extra.mean()
    m = sp.csr_matrix((np.concatenate(vals + [diagonal + 1e-7]), (
        np.concatenate(rows + [np.arange(n)]),
        np.concatenate(cols + [np.arange(n)]))), shape=(n, n))
    p = fe._grids(m, np.ones((n, 1))).solve(-extra, tol=1e-6, accel="cg",
                                            maxiter=200)
    for axis in AXES:
        a, b = _pairs(fluid.shape, axis)
        both = fluid[a] & fluid[b]
        faces[axis][both] += (p[number[a][both]] - p[number[b][both]])
    return faces


def temperatures(fluid, body, fans, vents, u, h: float,
                 carries: Sequence[float], power: Sequence[float],
                 air: float, still: float = 10.0) -> Dict[str, Any]:
    """``fluid``: the cubes of moving air; ``body``: whose solid a cube is,
    -1 for none; ``fans``, ``vents``: the cubes of those; ``u``: m/s, in the
    fans' too; ``h``: mm; ``power``: watts of each body."""
    import pyamg
    import scipy.sparse as sp
    import scipy.sparse.linalg as sl

    open_ = fans | vents
    solid = body >= 0
    mine = fluid | solid
    number = np.full(fluid.shape, -1, "i8")
    n = int(mine.sum())
    number[mine] = np.arange(n)
    size = h / 1000.0
    k = np.full(fluid.shape, AIR)
    k[solid] = np.asarray(carries, float)[body[solid]]
    faces = _balanced(fluid, fans, vents, u)
    rows, cols, vals = [], [], []
    diagonal, f = np.zeros(n), np.zeros(n)
    shed = np.zeros(n)
    gone = np.zeros(n)
    for axis in AXES:
        a, b = _pairs(fluid.shape, axis)
        both = mine[a] & mine[b]
        i, j = number[a][both], number[b][both]
        g = size * 2.0 * k[a][both] * k[b][both] / (k[a][both] + k[b][both])
        ahead = np.where(fluid[a][both] & fluid[b][both],
                         faces[axis][both], 0.0) * HOLDS * size * size
        # what flows carries the warmth of where it comes from
        for one, other, way in ((i, j, -ahead), (j, i, ahead)):
            into = np.maximum(way, 0.0)
            rows.append(one)
            cols.append(other)
            vals.append(-(g + into))
            np.add.at(diagonal, one, g + into)
        for side, off, way in ((a, b, -1.0), (b, a, 1.0)):
            on = fluid[side] & open_[off]
            i = number[side][on]
            v = way * faces[axis][on] * HOLDS * size * size
            np.add.at(diagonal, i, np.maximum(v, 0.0))
            np.add.at(f, i, np.maximum(v, 0.0) * air)
            np.add.at(gone, i, np.maximum(-v, 0.0))
            # a face to the open: neither solid nor the air inside
            on = solid[side] & ~mine[off] & ~open_[off]
            i = number[side][on]
            np.add.at(shed, i, still * size * size)
    diagonal += shed
    f += shed * air
    count = np.bincount(body[solid], minlength=len(power))
    heat = np.asarray(power, float) / np.maximum(count, 1)
    f[number[solid]] += heat[body[solid]]
    m = sp.csr_matrix((np.concatenate(vals + [diagonal]), (
        np.concatenate(rows + [np.arange(n)]),
        np.concatenate(cols + [np.arange(n)]))), shape=(n, n))
    m.sort_indices()
    # as degrees above the air, so nothing at all is an answer to start from
    b = f - m @ np.full(n, air)
    ml = pyamg.smoothed_aggregation_solver(
        m, symmetry="nonsymmetric", strength=("symmetric", {"theta": 0.1}),
        smooth=None, max_coarse=300, coarse_solver="splu",
        presmoother=("gauss_seidel", {"sweep": "symmetric"}),
        postsmoother=("gauss_seidel", {"sweep": "symmetric"}))
    left: list = []
    t = ml.solve(b, tol=1e-7, accel="bicgstab", maxiter=200, residuals=left)
    out = np.full(fluid.shape, np.nan)
    out[mine] = t + air
    return {"t": out, "vented": float(gone @ t),
            # how much warmer than it came in the air is that goes
            "leaves": float(gone @ t / max(gone.sum(), 1e-30)),
            "shed": float(shed @ t),
            "left": float(np.linalg.norm(m @ t - b)
                          / max(np.linalg.norm(b), 1e-30)),
            "turns": len(left)}
