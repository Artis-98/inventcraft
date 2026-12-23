"""Shape optimisation: where the material does any good.

The solid is divided into small tetrahedra, each with a density between
nothing and full.  Again and again the loads are put on, and material is
moved from where it is hardly strained to where it is strained most, until
as much is left as was asked for (SIMP, with the densities averaged over a
small neighbourhood so nothing comes out thinner than can be made, and
Bendsoe and Sigmund's update).  What is held or pushed on stays.

Plain four node elements, and many of them: they only have to tell good
places from bad.  How strong the shape is, is for a stress study of it.
"""
from __future__ import annotations

import os
import time
from typing import Any, Dict, List, Tuple

import numpy as np

from . import solver as fe

SHAPE = "shape"
ELEMENTS = 80000                        # asked for at fineness 1
WEAK = 1e-4                             # what nothing is worth, to a full one
ROUNDS = 45
HARD = 3.0                              # how badly half full pays


class Block:
    """The mesh of four node elements, its loads and what holds it."""

    def __init__(self, m, job) -> None:
        import scipy.sparse as sp
        corner = np.unique(m["tets"][:, :4])
        number = np.full(len(m["x"]), -1)
        number[corner] = np.arange(len(corner))
        self.x = m["x"][corner]
        self.tets = number[m["tets"][:, :4]]
        self.body = m["body"]
        self.tris, self.face = number[m["tris"][:, :3]], m["face"]
        self.outer = m["outer"]
        f, self.notes = fe._forces(m, job)
        # what is on the middle of an edge goes half to each of its ends
        f = f.copy()
        done = np.zeros(len(m["x"]), bool)
        for k, (i, j) in enumerate(fe.EDGES):
            mid, at = np.unique(m["tets"][:, 4 + k], return_index=True)
            new = ~done[mid]
            mid, at = mid[new], at[new]
            done[mid] = True
            for end in (i, j):
                np.add.at(f, m["tets"][at, end], f[mid] / 2)
        self.f = f[corner].ravel()
        ways, _nodes = fe._held(m, job)
        ways = {int(number[n]): w for n, w in ways.items() if number[n] >= 0}
        self.free = fe._free(self.x, ways)
        self.rigid = self.free.T @ fe._rigid(self.x)
        p = self.x[self.tets]
        edge = np.stack([p[:, k] - p[:, 0] for k in (1, 2, 3)], 1)
        self.volume = np.abs(np.linalg.det(edge)) / 6
        slope = np.linalg.inv(edge)                     # (e, xyz, 3)
        slope = np.concatenate([-slope.sum(2, keepdims=True), slope], 2)
        b = np.zeros((len(p), 6, 12))
        for k in range(4):
            gx, gy, gz = slope[:, 0, k], slope[:, 1, k], slope[:, 2, k]
            b[:, 0, 3 * k] = b[:, 3, 3 * k + 1] = b[:, 5, 3 * k + 2] = gx
            b[:, 1, 3 * k + 1] = b[:, 3, 3 * k] = b[:, 4, 3 * k + 2] = gy
            b[:, 2, 3 * k + 2] = b[:, 4, 3 * k + 1] = b[:, 5, 3 * k] = gz
        law = np.array([fe._elastic(o["e"], o["nu"]) for o in job["bodies"]
                        ])[self.body]
        self.k = np.einsum("eki,ekl,elj,e->eij", b, law, b, self.volume,
                           optimize=True)
        self.dof = (3 * self.tets[:, :, None] + np.arange(3)
                    ).reshape(-1, 12)
        self.rows = np.repeat(self.dof, 12, 1).ravel()
        self.cols = np.tile(self.dof, (1, 12)).ravel()
        self.sp, self.u = sp, None
        # what touches a load or a support stays
        kept = np.zeros(len(self.x), bool)
        for item in job["constraints"] + job["loads"]:
            if item.get("faces"):
                kept[np.unique(self.tris[np.isin(self.face,
                                                 item["faces"])])] = True
            else:
                on = fe._near_line(m, item, job["size"])
                kept[number[np.flatnonzero(on & (number >= 0))]] = True
        self.fixed = kept[self.tets].any(1)
        self.job = job

    def solve(self, stiff, near: float = 1e-5) -> np.ndarray:
        """How it moves, each element worth ``stiff`` of a full one."""
        n = 3 * len(self.x)
        k = self.sp.csr_matrix(((self.k * stiff[:, None, None]).ravel(),
                                (self.rows, self.cols)), shape=(n, n))
        a = (self.free.T @ k @ self.free).tocsr()
        a.sort_indices()
        f = self.free.T @ self.f
        size = float(np.linalg.norm(f))
        x = self.u
        ml = fe._grids(a, self.rigid)
        for _turn in range(3):
            x = ml.solve(f, x0=x, tol=near, accel="cg", maxiter=150)
            if np.linalg.norm(a @ x - f) <= 3 * near * size:
                break
        else:
            import scipy.sparse.linalg as sl
            x = sl.splu(a.tocsc(), permc_spec="MMD_AT_PLUS_A",
                        diag_pivot_thresh=0.0,
                        options={"SymmetricMode": True}).solve(f)
            if not np.isfinite(x).all():
                raise fe.CannotSolve("no balance was found: something is "
                                     "barely held")
        self.u = x
        return self.free @ x

    def work(self, u) -> np.ndarray:
        """Each element's share, were it full."""
        e = u[self.dof]
        return np.einsum("ei,eij,ej->e", e, self.k, e)


def spread(block: Block, radius: float):
    """The matrix that averages a density over what is near it."""
    import scipy.sparse as sp
    from scipy.spatial import cKDTree
    middle = block.x[block.tets].mean(1)
    near = cKDTree(middle).sparse_distance_matrix(
        cKDTree(middle), radius, output_type="coo_matrix").tocoo()
    n = len(middle)
    w = (radius - near.data) * block.volume[near.col]
    out = sp.csr_matrix((np.concatenate([w, radius * block.volume]), (
        np.concatenate([near.row, np.arange(n)]),
        np.concatenate([near.col, np.arange(n)]))), shape=(n, n))
    return sp.diags(1 / np.asarray(out.sum(1)).ravel()) @ out


def search(block: Block, keep: float, radius: float, say=lambda t: None,
           rounds: int = ROUNDS) -> Tuple[np.ndarray, List[float]]:
    """The densities, and how it gave at each round."""
    h, v = spread(block, radius), block.volume
    fixed = block.fixed
    whole = float(v.sum())
    must = float(v[fixed].sum()) / whole
    if must >= keep:
        raise fe.CannotSolve(
            "%.0f%% of it is held or pushed on and has to stay: keep more "
            "than that" % (100 * must))
    x = np.full(len(v), keep)
    x[fixed] = 1.0
    gives: List[float] = []
    for turn in range(rounds):
        hard = min(HARD, 1.0 + turn * 0.2)
        full = np.where(fixed, 1.0, h @ x)
        u = block.solve(WEAK + (1 - WEAK) * full ** hard,
                        1e-4 if turn < rounds - 8 else 1e-5)
        part = block.work(u)
        gives.append(float(((WEAK + (1 - WEAK) * full ** hard) * part).sum()))
        gain = hard * (1 - WEAK) * full ** (hard - 1) * part
        gain[fixed] = 0.0
        gain = h.T @ gain
        cost = h.T @ np.where(fixed, 0.0, v)
        low, high = 0.0, float((gain / np.maximum(cost, 1e-300)).max()) * 4
        want = keep * whole - float(v[fixed].sum())
        for _half in range(60):
            price = (low + high) / 2
            new = np.clip(x * np.sqrt(gain / np.maximum(price * cost,
                                                        1e-300)),
                          np.maximum(0.0, x - 0.2), np.minimum(1.0, x + 0.2))
            new[fixed] = 1.0
            if float((v * (h @ new))[~fixed].sum()) > want:
                low = price
            else:
                high = price
        moved = float(np.abs(new - x).max())
        x = new
        say("Moving material, %d%%" % (100 * (turn + 1) // rounds))
        if turn > 20 and moved < 0.02:
            break
    return np.where(fixed, 1.0, h @ x), gives


def skin(block: Block, full: np.ndarray, keep: float
         ) -> Tuple[np.ndarray, np.ndarray, float]:
    """The surface of what is left: points, triangles, and the density it
    was cut at, so that it holds as much as was asked for."""
    n = len(block.x)
    total, weight = np.zeros(n), np.zeros(n)
    for k in range(4):
        np.add.at(total, block.tets[:, k], full * block.volume)
        np.add.at(weight, block.tets[:, k], block.volume)
    at = total / np.maximum(weight, 1e-300)
    # what is held and pushed on stays to its very edge
    at[np.unique(block.tets[block.fixed])] = 1.0
    whole = float(block.volume.sum())
    low, high = 0.0, 1.0
    for _half in range(30):
        level = (low + high) / 2
        if _held_volume(at[block.tets], block.volume, level) > keep * whole:
            low = level
        else:
            high = level
    level = (low + high) / 2
    at = np.where(np.abs(at - level) < 1e-6, level + 1e-6, at)
    points, tris = _surface(block, at, level)
    return points, tris, level


def _held_volume(at, volume, level) -> float:
    """How much of each tetrahedron is over the level, exactly."""
    a = np.sort(at, axis=1)[:, ::-1] - level
    over = (a > 0).sum(1)
    out = np.where(over == 4, 1.0, 0.0)

    def tip(p, q, r, s):
        return p ** 3 / ((p - q) * (p - r) * (p - s))
    one = over == 1
    out[one] = tip(*a[one].T)
    three = over == 3
    out[three] = 1 - tip(*(-a[three][:, ::-1]).T)
    two = over == 2
    if two.any():
        p, q, r, s = a[two].T
        close = np.abs(p - q) < 1e-9
        p = np.where(close, p + 1e-6, p)
        out[two] = tip(p, q, r, s) + tip(q, p, r, s)
    return float((np.clip(out, 0, 1) * volume).sum())


def _surface(block, at, level):
    """The cut through the elements, and the block's own skin where it is
    full, sharing their corners."""
    n = len(block.x)
    over = at > level
    count = over[block.tets].sum(1)
    made: List[np.ndarray] = []                 # triangles of (a, b) edges
    x = block.x

    def add(some, a, b, c):
        made.append(np.stack([np.stack(e, 1) for e in (a, b, c)], 1))
    tri_in: List[np.ndarray] = []               # a point inside, to turn by
    for alone in (1, 3):
        some = block.tets[count == alone]
        if len(some):
            odd = over[some] if alone == 1 else ~over[some]
            k = odd.argmax(1)
            t = np.take_along_axis(some, (k[:, None] + np.arange(4)) % 4, 1)
            add(t, (t[:, 0], t[:, 1]), (t[:, 0], t[:, 2]), (t[:, 0], t[:, 3]))
            tri_in.append(x[some[over[some]].reshape(len(some), alone)
                            ].mean(1))
    some = block.tets[count == 2]
    if len(some):
        order = np.argsort(~over[some], axis=1, kind="stable")
        t = np.take_along_axis(some, order, 1)
        p, q, r, s = t.T
        inside = (x[p] + x[q]) / 2
        add(t, (p, r), (p, s), (q, s))
        add(t, (p, r), (q, s), (q, r))
        tri_in += [inside, inside]
    # its own skin, cut along the same edges
    own: List[np.ndarray] = []
    for t in (block.tris[block.outer],):
        c = over[t].sum(1)
        whole = t[c == 3]
        own.append(np.stack([whole, whole], 2))
        for alone in (1, 2):
            some = t[c == alone]
            if not len(some):
                continue
            odd = over[some] if alone == 1 else ~over[some]
            k = odd.argmax(1)
            p, q, r = np.take_along_axis(
                some, (k[:, None] + np.arange(3)) % 3, 1).T
            if alone == 1:
                own.append(np.stack([np.stack(e, 1) for e in (
                    (p, p), (p, q), (p, r))], 1))
            else:
                own.append(np.stack([np.stack(e, 1) for e in (
                    (p, q), (q, q), (r, r))], 1))
                own.append(np.stack([np.stack(e, 1) for e in (
                    (p, q), (r, r), (p, r))], 1))
    cut = np.concatenate(made) if made else np.zeros((0, 3, 2), int)
    own_ = np.concatenate(own) if own else np.zeros((0, 3, 2), int)
    every = np.sort(np.concatenate([cut, own_]).reshape(-1, 2), 1)
    if not len(every):
        raise fe.CannotSolve("nothing was left of it: keep more")
    key, back = np.unique(every[:, 0].astype(np.int64) * n + every[:, 1],
                          return_inverse=True)
    a, b = key // n, key % n
    va, vb = at[a], at[b]
    s = np.where(a == b, 0.0, (level - va) / np.where(a == b, 1.0, vb - va))
    points = x[a] + s[:, None] * (x[b] - x[a])
    tris = back.reshape(-1, 3)
    # the cut's triangles face away from what is full
    if len(cut):
        c = tris[:len(cut)]
        way = np.cross(points[c[:, 1]] - points[c[:, 0]],
                       points[c[:, 2]] - points[c[:, 0]])
        out = points[c].mean(1) - np.concatenate(tri_in)
        turn = np.einsum("ij,ij->i", way, out) < 0
        tris[:len(cut)][turn] = c[turn][:, [0, 2, 1]]
    # the cut is smoothed; the block's own skin stays where it was drawn
    still = np.zeros(len(points), bool)
    still[np.unique(tris[len(cut):])] = True
    return _smooth(points, tris, still), tris


def _smooth(points, tris, still, turns: int = 12):
    """Evened out, a step in and a step out, so it does not shrink."""
    import scipy.sparse as sp
    n = len(points)
    i = tris[:, [0, 1, 2, 1, 2, 0]].ravel()
    j = tris[:, [1, 2, 0, 0, 1, 2]].ravel()
    net = sp.csr_matrix((np.ones(len(i)), (i, j)), shape=(n, n))
    net.data[:] = 1.0
    mean = sp.diags(1 / np.maximum(np.asarray(net.sum(1)).ravel(), 1)) @ net
    p = points.copy()
    for _turn in range(turns):
        for step in (0.5, -0.52):
            new = p + step * (mean @ p - p)
            p[~still] = new[~still]
    return p


def solve(folder: str, job: Dict[str, Any], say) -> Dict[str, Any]:
    started = time.time()
    say("Meshing")
    m = fe.make_mesh(folder, job)
    fe._outward(m)
    say("Checking supports")
    ways, _nodes = fe._held(m, job)
    fe._check_held(m, ways, job)
    block = Block(m, job)
    if not np.abs(block.f).max() > 0:
        raise fe.CannotSolve("nothing pushes on it: add a load")
    keep = float(job["keep"])
    first = block.solve(np.ones(len(block.tets)))
    gave = float(block.f @ first)
    block.u = None
    radius = max(float(job.get("thin") or 0.0) / 2, 1.2 * job["size"])
    full, gives = search(block, keep, radius, say)
    say("Drawing it")
    points, tris, level = skin(block, full, keep)
    # as cut: full or nothing
    held = full > level
    block.u = None
    after = float(block.f @ block.solve(np.where(held, 1.0, WEAK)))
    import scipy.sparse as sp
    from scipy.sparse.csgraph import connected_components
    pairs = tris[:, [0, 1, 1, 2]].reshape(-1, 2)
    pieces, piece = connected_components(sp.coo_matrix((
        np.ones(len(pairs)), pairs.T), shape=(len(points),) * 2), False)
    at = np.bincount(piece[tris[:, 0]], minlength=pieces)
    big = at >= 0.02 * at.max()
    tris = tris[big[piece[tris[:, 0]]]]
    used, back = np.unique(tris, return_inverse=True)
    points, tris = points[used], back.reshape(-1, 3)
    a, b, c = (points[tris[:, k]] for k in range(3))
    volume = float(np.einsum("ij,ij->i", a, np.cross(b, c)).sum() / 6)
    dense = np.array([o["density"] for o in job["bodies"]])[block.body]
    np.savez_compressed(os.path.join(folder, "result.npz"),
                        x=points.astype("f4"), tris=tris.astype("i4"))
    return {"what": SHAPE, "elements": len(block.tets),
            "nodes": len(block.x), "rounds": len(gives), "gives": gives,
            "keep": keep, "kept": volume / float(block.volume.sum()),
            "weight": float((dense * block.volume).sum()),
            "stiff": gave / after, "pieces": int(big.sum()),
            "thin": 2 * radius, "notes": block.notes,
            "seconds": round(time.time() - started, 1)}
