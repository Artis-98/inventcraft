"""Past the yield strength, in the solver's own process: how far it bends,
how much of that stays when the load is taken off again, and what stress is
left inside.

The usual theory of metals (von Mises, J2): up to its yield strength it
springs back, past it it flows, and grows a little stronger as it does.
The load is put on in steps, each one balanced by Newton's way, then taken
off.  Bends are taken to be small against the size of the part.
"""
from __future__ import annotations

import time
from typing import Any, Dict, Tuple

import numpy as np

from . import solver as fe

STEPS = 8
TURNS = 14
SAME = np.array([1.0, 1, 1, 0, 0, 0])
HALF = np.array([1.0, 1, 1, .5, .5, .5])


class Metal:
    """What each element is made of, and how it flows."""

    def __init__(self, m, job) -> None:
        some = job["bodies"]
        e = np.array([b["e"] for b in some], float)
        nu = np.array([b["nu"] for b in some], float)
        self.g = (e / (2 * (1 + nu)))[m["body"]]
        self.k = (e / (3 * (1 - 2 * nu)))[m["body"]]
        # nothing on record: it never yields
        self.y = np.array([b["yield"] if b.get("yield") else 1e12
                           for b in some], float)[m["body"]]
        self.h = np.array([b.get("harden") or 0.0
                           for b in some], float)[m["body"]]

    def flow(self, strain, plastic, eq):
        """The stress for a strain, one point an element, with what flowed
        before; and what flows now and how stiff it still is."""
        g, k = self.g, self.k
        el = strain - plastic
        vol = el[:, :3].sum(1)
        dev = 2 * g[:, None] * HALF * (el - vol[:, None] / 3 * SAME)
        size = np.sqrt((dev[:, :3] ** 2).sum(1) + 2 * (dev[:, 3:] ** 2
                                                       ).sum(1))
        mises = np.sqrt(1.5) * size
        over = mises - (self.y + self.h * eq)
        flows = over > 1e-9 * self.y
        d = np.where(flows, over / (3 * g + self.h), 0.0)
        n = dev / np.maximum(size, 1e-30)[:, None]
        less = np.where(flows, 1 - 3 * g * d / np.maximum(mises, 1e-30), 1.0)
        stress = (k * vol)[:, None] * SAME + less[:, None] * dev
        # strain of shear is counted twice, stress once
        twice = 1.0 / HALF
        now = plastic + (np.sqrt(1.5) * d)[:, None] * n * twice
        law = (k[:, None, None] * np.outer(SAME, SAME)
               + (2 * g * less)[:, None, None]
               * (np.diag(HALF) - np.outer(SAME, SAME) / 3))
        extra = np.where(flows, 6 * g ** 2 * (
            d / np.maximum(mises, 1e-30) - 1 / (3 * g + self.h)), 0.0)
        law = law + extra[:, None, None] * n[:, :, None] * n[:, None, :]
        return stress, now, eq + d, law


class Shape:
    """The strains of a mesh, worked out once."""

    def __init__(self, m) -> None:
        x, tets = m["x"], m["tets"]
        self.n = 3 * len(x)
        self.dof = (3 * tets[:, :, None] + np.arange(3)).reshape(
            len(tets), 30)
        self.b, self.w = [], []
        for at in fe.GAUSS:
            b, det = fe._strain(x, tets, at)
            self.b.append(b.astype(np.float64))
            self.w.append(det / 24.0)
        import scipy.sparse as sp
        row = np.repeat(self.dof, 30, 1).ravel()
        col = np.tile(self.dof, (1, 30)).ravel()
        flat = row.astype(np.int64) * self.n + col
        self.spots, self.into = np.unique(flat, return_inverse=True)
        self.into = self.into.ravel()
        del flat, row, col
        self.cols = (self.spots % self.n).astype(np.int32)
        self.starts = np.searchsorted(self.spots, np.arange(
            self.n + 1, dtype=np.int64) * self.n)
        self.sp = sp

    def stiff(self, laws):
        k = 0
        for b, w, law in zip(self.b, self.w, laws):
            db = np.matmul(law, b)
            k = k + np.matmul(b.transpose(0, 2, 1), db) * w[:, None, None]
        data = np.bincount(self.into, k.ravel(), len(self.spots))
        return self.sp.csr_matrix((data, self.cols, self.starts),
                                  shape=(self.n, self.n))

    def push(self, stress) -> np.ndarray:
        """What the stresses pull the nodes with."""
        f = np.zeros(self.n)
        for b, w, s in zip(self.b, self.w, stress):
            f += np.bincount(self.dof.ravel(), (np.einsum(
                "eki,ek->ei", b, s) * w[:, None]).ravel(), self.n)
        return f


def _walk(shape: Shape, metal: Metal, p, state, f, turner, say, words
          ) -> Tuple[Any, bool]:
    """From one balance to that under another load; the state after, or
    where it got to and that it did not get there."""
    u, plastic, eq, _s = state
    old_p, old_eq = plastic, eq
    aim = max(float(np.linalg.norm(p.T @ f)), 1e-9)
    ref = max(aim, turner["ref"])
    stress = laws = None
    last = np.inf
    for turn in range(TURNS):
        say("%s: turn %d" % (words, turn + 1))
        now = [metal.flow(np.einsum("eki,ei->ek", b, u[shape.dof]),
                          pl, q) for b, pl, q in zip(shape.b, old_p, old_eq)]
        stress, plastic, eq, laws = (list(v) for v in zip(*now))
        left = p.T @ (f - shape.push(stress))
        size = float(np.linalg.norm(left)) / ref
        if not np.isfinite(size) or (turn > 3 and size > 5 * last):
            return None, False
        if size < 1e-5:
            return (u, plastic, eq, stress), True
        last = min(last, size)
        a = (p.T @ shape.stiff(laws) @ p).tocsr()
        a.sort_indices()
        try:
            step = turner["solve"](a, left)
        except fe.CannotSolve:
            return None, False
        u = u + p @ step
        if np.abs(u).max() > 2 * turner["size"]:
            return None, False
    return None, False


def solve(folder: str, job: Dict[str, Any], say) -> Dict[str, Any]:
    started = time.time()
    say("Meshing")
    m = fe.make_mesh(folder, job)
    fe._outward(m)
    x = m["x"]
    say("Checking supports")
    ways, support_nodes = fe._held(m, job)
    fe._check_held(m, ways, job)
    f, notes = fe._forces(m, job)
    if not np.abs(f).max() > 0:
        raise fe.CannotSolve("nothing pushes on it: add a load")
    f = f.ravel()
    p = fe._free(x, ways)
    shape, metal = Shape(m), Metal(m, job)
    rigid = p.T @ fe._rigid(x)
    size = float((x.max(0) - x.min(0)).max())

    def balance(a, left):
        return fe._solve(a, left, rigid)[0]
    turner = {"solve": balance, "size": size,
              "ref": float(np.linalg.norm(p.T @ f))}
    count = len(m["tets"])
    state = (np.zeros(3 * len(x)), [np.zeros((count, 6)) for _ in range(4)],
             [np.zeros(count) for _ in range(4)], None)
    # straight to where it just begins to yield, as it is all one up to there
    say("How far it goes before it yields")
    law = [metal.flow(np.zeros((count, 6)), pl, q)[3]
           for pl, q in zip(state[1], state[2])]
    a = (p.T @ shape.stiff(law) @ p).tocsr()
    a.sort_indices()
    whole = p @ balance(a, p.T @ f)
    most = 0.0
    for b, one in zip(shape.b, law):
        s = np.einsum("ekl,el->ek", one, np.einsum(
            "eki,ei->ek", b, whole[shape.dof]))
        most = max(most, float((fe._mises(s) / metal.y).max()))
    first = min(1.0, 1.0 / max(most, 1e-12))
    share, step, held = 0.0, max(first, 1e-3), 0.0
    curve = [(0.0, 0.0)]
    spring = float(np.linalg.norm(whole.reshape(-1, 3), axis=1).max())
    bends = 0
    while share < 1.0:
        to = min(1.0, share + step)
        got, fine = _walk(shape, metal, p, state, to * f, turner, say,
                          "%.0f%% of the load" % (100 * to))
        moved = 0.0 if got is None else float(np.linalg.norm(
            got[0].reshape(-1, 3), axis=1).max())
        if fine and moved > max(0.25 * size, 4 * spring * to):
            fine = False
        if fine:
            state, share, held = got, to, to
            curve.append((to, moved))
            step = max((1.0 - first) / STEPS, 0.02) if share >= first \
                else step
            continue
        step /= 2
        bends += 1
        if step < 0.01 or bends > 7:
            break
    if held <= 0:
        raise fe.CannotSolve("no balance was found")
    u, plastic, eq, stress = state
    breaks = share < 1.0
    under = u.copy()
    top_stress = np.stack(stress, 1)
    pull = shape.push(stress) - held * f
    say("Taking the load off")
    # it springs back as one: unless it yields backwards, in one step
    after, fine = _walk(shape, metal, p, state, 0.0 * f, turner, say,
                        "Taking the load off")
    if not fine:
        notes.append("the load could not be followed all the way off: what "
                     "stays is taken as if it sprang back fully")
        after = (u - held * whole, plastic, eq, [
            s - held * np.einsum("ekl,el->ek", one, np.einsum(
                "eki,ei->ek", b, whole[shape.dof]))
            for s, b, one in zip(stress, shape.b, law)])
    stays = after[0].reshape(-1, 3)
    say("Stresses")
    rest = fe._stresses(m, job, after[0], np.stack(after[3], 1))[1]
    strain = _on_nodes(m, np.stack(after[2], 1))
    job["held"] = held
    summary = fe.tell(
        folder, job, m, under, held * f.reshape(-1, 3), pull.reshape(-1, 3),
        support_nodes, notes, 0.0, started, top_stress,
        stays=stays.astype(np.float32), rest=rest.astype(np.float32),
        strain=(100 * strain).astype(np.float32))
    bent = np.linalg.norm(stays, axis=1)
    summary.update(
        held=held, breaks=breaks, first=1.0 / max(most, 1e-12),
        stays=float(bent.max()), stays_at=x[int(bent.argmax())].tolist(),
        flowed=float(100 * strain.max()), rests=float(rest.max()),
        curve=curve, yielded=float(sum(
            w[q > 1e-9].sum() for w, q in zip(shape.w, after[2]))
            / sum(w.sum() for w in shape.w)))
    return summary


def _on_nodes(m, points) -> np.ndarray:
    """A number at each element's four points, brought to the nodes."""
    out, share = np.zeros(len(m["x"])), np.zeros(len(m["x"]))
    for k in range(10):
        # the corner nearest a point, or the two a middle node is between
        near = points[:, k] if k < 4 else points[:, list(
            fe.EDGES[k - 4])].mean(1)
        np.add.at(out, m["tets"][:, k], near)
        np.add.at(share, m["tets"][:, k], 1.0)
    return out / np.maximum(share, 1.0)
