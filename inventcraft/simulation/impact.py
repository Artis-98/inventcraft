"""A drop onto a hard floor, in the solver's own process.

The model comes down at the speed it has fallen to and is followed through
the time it touches, in steps short enough for the shock to run through it.
The floor gives nothing, does not rub and takes no energy, and the model
only springs: both make the stresses too high rather than too low.
"""
from __future__ import annotations

import time
from typing import Any, Dict, List

import numpy as np

from . import contact
from . import solver as fe

MOST = 700                              # nodes that may touch the floor
STEPS = 700
FRAMES = 24
CALM = -0.3                             # damps only the quickest ringing


def _floor(m, down) -> tuple:
    """The nodes that may touch, and how high each is over the floor."""
    skin = np.unique(m["tris"])
    x = m["x"][skin]
    high = (x @ down).max() - x @ down
    size = float((m["x"].max(0) - m["x"].min(0)).max())
    order = np.argsort(high)[:MOST]
    order = order[high[order] <= max(0.06 * size, 1.0)]
    return skin[order], np.maximum(high[order], 0.0)


def _rests(give, free, was):
    """How hard each node is pushed back by a floor it may not go through:
    ``free`` is how high it would be with no floor."""
    on = was.copy()
    push = np.zeros(len(free))
    for _turn in range(60):
        push[:] = 0.0
        some = np.flatnonzero(on)
        if len(some):
            push[some] = np.linalg.solve(give[np.ix_(some, some)],
                                         -free[some])
        gap = free + give @ push
        most = max(np.abs(push).max(), 1e-30)
        new = np.where(on, push > 1e-9 * most, gap < -1e-12)
        if np.array_equal(new, on):
            break
        on = new
    return np.maximum(push, 0.0), on


def solve(folder: str, job: Dict[str, Any], say) -> Dict[str, Any]:
    from . import modes
    import scipy.sparse as sp
    started = time.time()
    say("Meshing")
    m = fe.make_mesh(folder, job)
    fe._outward(m)
    x = m["x"]
    n = 3 * len(x)
    down = np.array(job["down"], float)
    speed, g = float(job["speed"]), float(job["g"])
    on, high = _floor(m, down)
    # one unknown square to the floor for each node that may touch, so the
    # whole is turned until the floor lies square
    side = np.eye(3)[int(np.abs(down).argmin())]
    a1 = np.cross(down, side)
    a1 /= np.linalg.norm(a1)
    turn = np.stack([a1, np.cross(down, a1), down], 1)
    spin = sp.kron(sp.identity(len(x)), sp.csr_matrix(turn), format="csr")
    k = (spin.T @ fe._stiffness(m, job) @ spin).tocsr()
    mass = modes.mass(m, job)[0].tocsr()
    want = 3 * on + 2
    way = np.tile((0.0, 0.0, 1.0), len(x))
    weight = float(way @ (mass @ way))
    # how long a shock takes through it
    quick = max(np.sqrt(b["e"] / b["density"]) for b in job["bodies"])
    size = float((x.max(0) - x.min(0)).max())
    dt = max(0.4 * float(job["size"]), size / 80) / quick
    beta, gamma = (1 - CALM) ** 2 / 4, 0.5 - CALM
    where = np.repeat(x, 3, 0)
    share = (mass @ way)[2::3] / weight

    def ready(dt):
        say("Getting ready")
        a = (mass / (beta * dt * dt) + (1 + CALM) * k).tocsr()
        a.sort_indices()
        back, rest = contact.ends_with(a, where, want)
        return back, np.linalg.inv(rest)
    try:
        back, give = ready(dt)
    except (MemoryError, RuntimeError, ValueError):
        raise fe.CannotSolve("this mesh is too fine to drop: use a coarser "
                             "one") from None
    # the strains, once: which stress is highest is asked at every step
    dof = (3 * m["tets"][:, :, None] + np.arange(3)).reshape(-1, 30)
    laws = np.array([fe._elastic(b["e"], b["nu"]) for b in job["bodies"]])
    pull = [np.einsum("ekl,elj->ekj", laws[m["body"]], fe._strain(
        x, m["tets"], at)[0]).astype(np.float32) for at in fe.GAUSS]
    u, v, a = np.zeros(n), speed * way, g * way
    f = g * (mass @ way)
    clock, hit, idle = 0.0, np.zeros(len(on), bool), 0
    ever = np.zeros((len(m["tets"]), 4), np.float32)
    peak, at_peak, when, force_peak = 0.0, u, 0.0, 0.0
    if not hit.any():
        hit = high <= 1e-9 * size
    told: List[tuple] = []
    seen: List[tuple] = []
    push_time = 0.0
    for step in range(STEPS):
        if step and step % 120 == 0:
            dt *= 2
            back, give = ready(dt)
        guess = u + dt * v + dt * dt * (0.5 - beta) * a
        rhs = f + mass @ guess / (beta * dt * dt) + CALM * (k @ u)
        free = back(rhs)
        # the floor is at ``high`` below each; pushing back goes up
        push, hit = _rests(give, high - free[want], hit)
        if push.any():
            more = np.zeros(n)
            more[want] = -push
            new = free + back(more)
        else:
            new = free
        next_a = (new - guess) / (beta * dt * dt)
        v = v + dt * ((1 - gamma) * a + gamma * next_a)
        u, a = new, next_a
        clock += dt
        force = float(push.sum())
        push_time += force * dt
        # over a few steps: the first alone has the nodes' own weight stop
        # dead in no time, which is a matter of the mesh
        force_peak = max(force_peak, (force + sum(
            t[1] for t in told[-3:])) / 4)
        real = spin @ u
        top = 0.0
        for j, d in enumerate(pull):
            s = np.einsum("eki,ei->ek", d, real[dof].astype(np.float32))
            mises = fe._mises(s)
            ever[:, j] = np.maximum(ever[:, j], mises)
            top = max(top, float(mises.max()))
        if top > peak:
            peak, at_peak, when = top, real.copy(), clock
        told.append((clock, force, top))
        seen.append((clock, real.astype(np.float32)))
        if len(seen) > 3 * FRAMES:
            # every other one: as many again as it gets longer
            seen = seen[::2]
        if step % 10 == 0:
            say("%.3g ms after it hits" % (clock * 1000))
        idle = idle + 1 if force == 0 else 0
        if idle > max(12, 0.2 * step):
            break
    say("Stresses")
    leaves = -float(way @ (mass @ v)) / weight
    pick = np.unique(np.linspace(0, len(seen) - 1, FRAMES).round().astype(
        int))
    # its fall itself is taken out: how it bends is what is looked at
    def bent(real):
        flat = real.reshape(-1, 3)
        return flat - np.outer(np.ones(len(flat)), down) * float(
            (flat @ down) @ share)
    summary = fe.tell(
        folder, job, m, bent(at_peak).ravel(), np.zeros((len(x), 3)),
        np.zeros((len(x), 3)), [], ["the floor is taken as hard as can be, "
                                    "and the model only to spring: a real "
                                    "one is hit a little less"], 0.0,
        started,
        ever=np.maximum(_worst(m, ever), 0.0).astype(np.float32),
        frames=np.array([bent(seen[i][1]) for i in pick], np.float32),
        times=np.array([seen[i][0] for i in pick], np.float32))
    touches = [t for t, p, _s in told if p > 0]
    summary.update(
        speed=speed, height=job["height"], mass=weight, when=when,
        force=force_peak, push=push_time, rebound=leaves,
        slows=force_peak / weight / 9810.0,
        lasts=(touches[-1] - touches[0] + dt) if touches else 0.0,
        over=clock, story=told[::max(1, len(told) // 200)])
    return summary


def _worst(m, points) -> np.ndarray:
    """The highest each node's elements ever had, evened out."""
    from .yielding import _on_nodes
    return _on_nodes(m, points)
