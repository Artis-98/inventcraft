"""Parts that only touch, in the solver's own process: they press on each
other, slide with friction and lift off; bolts are tightened first and the
loads come after.

The parts are meshed as one, with the same triangles on both sides of
where they touch.  There the mesh is taken apart, and between the two
sides of each triangle goes a very stiff spring that can push and rub but
not pull.  What it does not see is parts that are apart at the start and
meet later, or that slide so far that they touch somewhere else.
"""
from __future__ import annotations

import os
import time
from typing import Any, Dict, List, Tuple

import numpy as np

from . import solver as fe

# the springs between, against the material behind them
STIFF = 30.0
WEAK = 1e-7                             # of that, where they are apart
TURNS = 40
STAGES = 3                              # the loads come in as many steps


def _groups(m, job) -> np.ndarray:
    """Which bodies hang together for good: welded, or screwed in."""
    count = len(job["bodies"])
    head = list(range(count))

    def root(i):
        while head[i] != i:
            i = head[i]
        return i
    for a, b in job.get("tied", []):
        head[root(a)] = root(b)
    return np.array([root(i) for i in range(count)])


def _sides(m) -> Tuple[np.ndarray, np.ndarray]:
    """The two elements on either side of each triangle of the skin; -1
    where there is none."""
    keys: Dict[Tuple[int, ...], List[int]] = {}
    want = set(map(tuple, np.sort(m["tris"][:, :3], 1).tolist()))
    for skip in range(4):
        three = np.sort(m["tets"][:, [i for i in range(4) if i != skip]], 1)
        for e, key in enumerate(map(tuple, three.tolist())):
            if key in want:
                keys.setdefault(key, []).append(e)
    out = np.full((len(m["tris"]), 2), -1)
    for t, key in enumerate(map(tuple, np.sort(
            m["tris"][:, :3], 1).tolist())):
        some = keys.get(key, [])
        out[t, :len(some[:2])] = some[:2]
    return out


def split(m, job) -> Dict[str, np.ndarray]:
    """Take the mesh apart where bodies only touch.  ``pairs`` are the
    triangles there, as nodes of the one side and of the other; ``way``
    goes from the one to the other."""
    group = _groups(m, job)
    sides = _sides(m)
    of = group[m["body"]]
    # a copy of each node for every group that uses it
    n = len(m["x"])
    code = of[:, None] * n + m["tets"]
    used, where = np.unique(code, return_inverse=True)
    x = m["x"][used % n]
    tets = where.reshape(m["tets"].shape)
    at = {int(c): i for i, c in enumerate(used)}

    def copy(tris, g):
        return np.array([[at[int(gg * n + v)] for v in t]
                         for t, gg in zip(tris, g)], int).reshape(-1, 6)
    first, second = sides[:, 0], sides[:, 1]
    open_ = (second >= 0) & (of[first] != of[np.maximum(second, 0)])
    tris = copy(m["tris"], of[first])
    face, outer = m["face"].copy(), m["outer"].copy()
    outer[open_] = True
    one = tris[open_]
    two = copy(m["tris"][open_], of[second[open_]])
    # both sides are skin now, each looking out of its own
    out = dict(m, x=x, tets=tets)
    p = x[one[:, :3]]
    way = np.cross(p[:, 1] - p[:, 0], p[:, 2] - p[:, 0])
    turned = np.einsum("ti,ti->t", way, x[tets[first[open_], :4]].mean(1)
                       - p[:, 0]) > 0
    flip = [0, 2, 1, 3, 5, 4]
    one[turned] = one[turned][:, flip]
    two[turned] = two[turned][:, flip]
    tris[open_] = one
    out["tris"] = np.concatenate([tris, two[:, flip]])
    out["face"] = np.concatenate([face, face[open_]])
    out["outer"] = np.concatenate([outer, np.ones(len(two), bool)])
    out["pairs"] = (one, two)
    out["between"] = np.stack([m["body"][first[open_]],
                               m["body"][second[open_]]], 1)
    out["group"] = group
    return out


class Touch:
    """The springs between: three spots on each pair of triangles."""

    def __init__(self, m, job) -> None:
        import scipy.sparse as sp
        one, two = m["pairs"]
        skin = fe.Skin.__new__(fe.Skin)
        fake = {"x": m["x"], "tris": one, "face": np.zeros(len(one), int)}
        fe.Skin.__init__(skin, fake, [0])
        self.count = 3 * len(one)
        self.one, self.two = one, two
        n = 3 * len(m["x"])
        self.area = np.concatenate([a for _s, a, _n, _w in skin.spots])
        self.way = np.concatenate([v for _s, _a, v, _w in skin.spots])
        self.where = np.concatenate([w for *_x, w in skin.spots])
        self.pair = np.tile(np.arange(len(one)), 3)
        # how far the second side has moved from the first, at each spot
        self.shares = [s for s, _a, _n, _w in skin.spots]
        rows, cols, vals = [], [], []
        for k, (share, _a, _n, _w) in enumerate(skin.spots):
            spot = k * len(one) + np.arange(len(one))
            for tri, sign in ((two, 1.0), (one, -1.0)):
                for v in range(6):
                    for c in range(3):
                        rows.append(3 * spot + c)
                        cols.append(3 * tri[:, v] + c)
                        vals.append(np.full(len(spot), sign * share[v]))
        self.apart = sp.csr_matrix((np.concatenate(vals), (
            np.concatenate(rows), np.concatenate(cols))),
            shape=(3 * self.count, n))
        e = np.array([b["e"] for b in job["bodies"]])
        soft = e[m["between"]].min(1)
        size = np.sqrt(np.maximum(np.array(
            [a for _s, a, _n, _w in skin.spots]).sum(0), 1e-12))
        self.stiff = np.tile(STIFF * soft / size, 3)

    def stick(self, normal, along) -> Any:
        """The springs' stiffness: of each spot square to the face, and
        along it."""
        return self.apart.T @ self.blocks(normal, along) @ self.apart

    def blocks(self, normal, along) -> Any:
        import scipy.sparse as sp
        w = self.way
        blocks = (along[:, None, None] * (np.eye(3) - w[:, :, None]
                                          * w[:, None, :])
                  + normal[:, None, None] * w[:, :, None] * w[:, None, :])
        k = self.count
        base = 3 * np.arange(k)[:, None] + np.arange(3)
        return sp.csr_matrix((blocks.ravel(), (
            np.repeat(base, 3, 1).ravel(), np.tile(base, (1, 3)).ravel())),
            shape=(3 * k, 3 * k))


class Bolt:
    """A bolt's shank between head and thread: a strain of its own that
    pulls it short."""

    def __init__(self, m, job, item) -> None:
        self.name, self.want = item["name"], float(item["value"])
        axis = np.array(item["axis"], float)
        centre, b = np.array(item["centre"], float), int(item["body"])
        middle = m["x"][m["tets"][:, :4]].mean(1)
        t = (middle - centre) @ axis
        off = np.linalg.norm(middle - centre - t[:, None] * axis, axis=1)
        low, high = item["span"]
        cut = 0.2 * (high - low)
        self.on = np.flatnonzero((m["body"] == b) & (off < item["radius"])
                                 & (t > low + cut) & (t < high - cut))
        if len(self.on) < 4:
            self.on = np.flatnonzero((m["body"] == b) & (t > low)
                                     & (t < high) & (off < item["radius"]))
        if not len(self.on):
            raise fe.CannotSolve(
                "%s: there is no shank between its head and its thread to "
                "stretch" % self.name)
        a = axis
        self.unit = np.array([a[0] ** 2, a[1] ** 2, a[2] ** 2,
                              2 * a[0] * a[1], 2 * a[1] * a[2],
                              2 * a[2] * a[0]])
        x, tets = m["x"], m["tets"][self.on]
        law = fe._elastic(job["bodies"][b]["e"], job["bodies"][b]["nu"])
        # stress along the axis, read as a strain of one would do work
        self.pull = law @ self.unit * -1.0
        self.force = np.zeros(3 * len(x))
        # the force in it: its stress along the axis over its volume, each
        # height given a weight, by those weights added up.  Weighing by
        # height alone, it comes out right however the stress is spread
        self.read, self.own = np.zeros(3 * len(x)), 0.0

        def dofs(t):
            return (3 * t[:, :, None] + np.arange(3)).reshape(len(t), 30)
        for at in fe.GAUSS:
            bb, det = fe._strain(x, tets, at)
            np.add.at(self.force, dofs(tets), np.einsum(
                "eki,k,e->ei", bb, self.pull, det / 24.0))
        shank = np.flatnonzero((m["body"] == b) & (
            ((m["x"][m["tets"]] - centre) @ axis).max(1) > low) & (
            ((m["x"][m["tets"]] - centre) @ axis).min(1) < high))
        own = np.isin(shank, self.on)
        tets, long = m["tets"][shank], (high - low) / 2
        for at in fe.GAUSS:
            bb, det = fe._strain(x, tets, at)
            share = np.array([at[k] * (2 * at[k] - 1) for k in range(4)]
                             + [4 * at[i] * at[j] for i, j in fe.EDGES])
            t = (np.einsum("eni,n->ei", x[tets], share) - centre) @ axis
            w = np.where((t > low) & (t < high), np.sin(
                np.pi * (t - low) / (high - low)) ** 2, 0.0) * det / 24.0
            np.add.at(self.read, dofs(tets), np.einsum(
                "eki,k,e->ei", bb, self.unit @ law, w))
            self.own += float(w[own].sum() * (self.unit @ law @ self.unit))
        self.read /= long
        self.own /= long

    # the shank is given a strain of -e: it wants to be shorter, so it is
    # pulled; ``force`` is what that does to the nodes for e = 1
    def tension(self, u, e) -> float:
        return float(self.read @ u + e * self.own)


def solve(folder: str, job: Dict[str, Any], say) -> Dict[str, Any]:
    started = time.time()
    say("Meshing")
    m = fe.make_mesh(folder, job)
    fe._outward(m)
    say("Taking the parts apart where they touch")
    m = split(m, job)
    one, _two = m["pairs"]
    if not len(one) and not job.get("tied"):
        raise fe.CannotSolve("no parts touch each other here, so there is "
                             "nothing to press or slide")
    x = m["x"]
    ways, support_nodes = fe._held(m, job)
    f, notes = fe._forces(m, job)
    bolts = [Bolt(m, job, b) for b in job.get("bolts", [])]
    if not np.abs(f).max() > 0 and not bolts:
        raise fe.CannotSolve("nothing pushes on it: add a load or tighten "
                             "a bolt")
    touch = Touch(m, job)
    k = fe._stiffness(m, job)
    p = fe._free(x, ways)
    # a part nothing holds but its neighbours must not drift off while it
    # is not settled yet which of them it touches
    soft = 1e-7 * float(k.diagonal().max())
    import scipy.sparse as sp
    base = (p.T @ k @ p + soft * sp.identity(p.shape[1])).tocsr()
    base.soft = soft
    got = _settle(m, job, p, base, f.ravel(), touch, bolts, say)
    u, e, press, rub, slid, settled = got
    if not settled:
        notes.append("it did not settle all the way which places touch: "
                     "take the numbers as rough")
    own = np.zeros((len(m["tets"]), 6))
    between = (touch.apart.T @ (
        (touch.way * press[:, None] - rub) * touch.area[:, None]).ravel())
    pull = k @ u - f.ravel() - between
    for bolt, strain in zip(bolts, e):
        own[bolt.on] = -strain * bolt.unit
        pull = pull - strain * bolt.force
    say("Stresses")
    pressure, gap = _on_nodes(m, touch, press, u)
    summary = fe.tell(
        folder, job, m, u, f, pull.reshape(-1, 3), support_nodes, notes,
        0.0, started, own, pressure=pressure.astype(np.float32),
        gap=gap.astype(np.float32))
    summary["bolts"] = [{
        "name": b.name, "tightened": b.want, "loaded": b.tension(u, s)}
        for b, s in zip(bolts, e)]
    summary["joints"] = _joints(m, job, touch, press, rub, slid, u)
    return summary


class Balance:
    """Finds the balance for one set of springs after another.  What was
    worked out for one set is a good start for the next: only when that
    takes long is it done afresh."""

    def __init__(self, base, rigid) -> None:
        self.base, self.rigid = base, rigid
        self.done, self.a = None, None

    def use(self, more) -> None:
        self.a = (self.base + more).tocsr()
        self.a.sort_indices()
        self.fresh = False
        if self.a.shape[0] >= APART:
            self.done = fe._turner(self.a, self.rigid)
            self.fresh = True

    def springs(self, normal, along) -> None:
        self.use(self.p.T @ self.touch.stick(normal, along) @ self.p)

    def _afresh(self) -> None:
        import scipy.sparse.linalg as sl
        self.fresh = True
        try:
            self.done = sl.splu(
                self.a.tocsc(), permc_spec="MMD_AT_PLUS_A",
                diag_pivot_thresh=0.0,
                options={"SymmetricMode": True}).solve
        except (MemoryError, RuntimeError):
            self.done = fe._turner(self.a, self.rigid)

    def __call__(self, f, start=None, near: float = 1e-9):
        import scipy.sparse.linalg as sl
        if not np.any(f):
            return np.zeros(len(f))
        if self.done is None:
            self._afresh()
        if self.fresh:
            u = self.done(f)
            return u + self.done(f - self.a @ u)
        n = len(f)
        u, bad = sl.cg(self.a, f, x0=start, rtol=near, maxiter=120,
                       M=sl.LinearOperator((n, n), matvec=self.done))
        if bad:
            self._afresh()
            return self(f)
        return u


APART = 90000                           # unknowns, taken apart in one go
MANY = 9000                             # of them where parts touch


def halves(a, x, last=None) -> np.ndarray:
    """An order to take the balance apart in, that fills in little: cut in
    two by the unknowns between the halves, those last, and each half again.
    ``x``: where each unknown is; ``last``: those to come after all else."""
    order = []
    free = np.ones(a.shape[0], bool)
    if last is not None:
        free[last] = False
    mark = np.zeros(a.shape[0], np.int8)

    def cut(some) -> None:
        if len(some) < 150:
            order.append(some)
            return
        p = x[some]
        t = p[:, int((p.max(0) - p.min(0)).argmax())]
        right = t > np.median(t)
        if not right.any() or right.all():
            order.append(some)
            return
        one, two = some[~right], some[right]
        mark[two] = 1
        rows = a[one]
        near = np.add.reduceat(
            np.append(mark[rows.indices], 0), rows.indptr[:-1]) > 0
        near &= np.diff(rows.indptr) > 0
        mark[two] = 0
        cut(one[~near])
        cut(two)
        order.append(one[near])
    cut(np.flatnonzero(free))
    if last is not None:
        order.append(np.asarray(last))
    return np.concatenate(order)


def ends_with(a, x, on):
    """The balance ``a`` taken apart with the unknowns ``on`` left to the
    last: what answers a push, and the small matrix that is left between
    those when all others follow them."""
    import scipy.sparse.linalg as sl
    turn = halves(a, x, on)
    lu = sl.splu(a[turn][:, turn].tocsc(), permc_spec="NATURAL",
                 diag_pivot_thresh=0.0, options={"SymmetricMode": True})
    k, n = len(on), len(turn)
    at = lu.perm_c[n - k:]
    if at.min() != n - k or not np.array_equal(lu.perm_c, lu.perm_r):
        raise ValueError("those asked for are not the last")
    at = at - (n - k)
    rest = lu.L[n - k:, n - k:].toarray() @ lu.U[n - k:, n - k:].toarray()

    def done(f):
        out = np.empty(n)
        out[turn] = lu.solve(f[turn])
        return out
    return done, rest[np.ix_(at, at)]


class Between(Balance):
    """The same, much quicker where not too much touches: the parts are
    taken apart once, stuck together everywhere, with the nodes that touch
    left to the last.  What is left of it by then is small, and is all that
    another set of springs changes."""

    def __init__(self, base, rigid, p, touch, x) -> None:
        super().__init__(base, rigid)
        self.p, self.touch = p, touch
        apart = self._pairs(p.shape[0])
        self.reach = (apart @ p).tocsr()
        self.on = np.unique(self.reach.indices)
        stiff = touch.stiff * touch.area
        self.stuck = stiff
        a = (base + p.T @ touch.stick(stiff, stiff) @ p).tocsr()
        a.sort_indices()
        where = x[(p.T.tocsr().indices[p.T.tocsr().indptr[:-1]]) // 3]
        self.done, rest = ends_with(a, where, self.on)
        # how far each pair of nodes comes apart for a push between any
        # other pair
        from scipy.linalg import cho_factor, cho_solve
        short = self.reach[:, self.on]
        self.give = short @ cho_solve(
            cho_factor(rest), short.T.toarray())

    def _pairs(self, n: int):
        """How far the pairs of nodes that touch are apart, out of how all
        moves; and how far each spot is, out of the pairs."""
        import scipy.sparse as sp
        touch = self.touch
        many = len(touch.one)
        both = np.stack([touch.one.ravel(), touch.two.ravel()], 1)
        pairs, col = np.unique(both, axis=0, return_inverse=True)
        col, k = col.reshape(many, 6), len(pairs)
        rows = np.tile(np.arange(3 * k), 2)
        ends = (3 * pairs.T[:, :, None] + np.arange(3)).ravel()
        apart = sp.csr_matrix((np.repeat([-1.0, 1.0], 3 * k), (rows, ends)),
                              shape=(3 * k, n))
        # where each triangle's 18 by 18 goes in the whole
        dof = (3 * col[:, :, None] + np.arange(3)).reshape(many, 18)
        flat = (dof[:, :, None].astype(np.int64) * (3 * k)
                + dof[:, None, :]).ravel()
        self.spots, self.into = np.unique(flat, return_inverse=True)
        self.into = self.into.ravel()
        return apart

    def _changed(self, normal, along):
        """What other springs add, between the pairs."""
        import scipy.sparse as sp
        touch, r = self.touch, self.reach.shape[0]
        many, w = len(touch.one), touch.way
        by = (along[:, None, None] * (np.eye(3) - w[:, :, None]
                                      * w[:, None, :])
              + normal[:, None, None] * w[:, :, None] * w[:, None, :])
        whole = sum(np.einsum(
            "i,j,tab->tiajb", share, share, by[g * many:(g + 1) * many])
            for g, share in enumerate(touch.shares))
        data = np.bincount(self.into, whole.reshape(-1), len(self.spots))
        keep_ = data != 0
        at = self.spots[keep_]
        return sp.csr_matrix((data[keep_], (at // r, at % r)), shape=(r, r))

    def springs(self, normal, along) -> None:
        from scipy.linalg import lu_factor
        self.less = self._changed(normal - self.stuck, along - self.stuck)
        # only those whose springs are not as they were to begin with
        self.odd = np.flatnonzero(np.diff(self.less.indptr))
        self.less = self.less[self.odd][:, self.odd]
        a = (self.less @ self.give[np.ix_(self.odd, self.odd)].T).T
        a[np.diag_indices(len(a))] += 1.0
        self.small = lu_factor(a, overwrite_a=True, check_finite=False)

    def __call__(self, f, start=None, near: float = 1e-9):
        from scipy.linalg import lu_solve
        u = self.done(f)
        if not len(self.odd):
            return u
        d = np.zeros(self.reach.shape[0])
        d[self.odd] = self.less @ lu_solve(
            self.small, (self.reach @ u)[self.odd], check_finite=False)
        return self.done(f - self.reach.T @ d)


def _settle(m, job, p, base, f, touch, bolts, say):
    """Which spots press, which rub and which are apart, found by trying:
    each turn is a balance with what the last one said.  A spot that slips
    is a spring as soft as makes it rub with no more than it can."""
    mu = float(job.get("friction", 0.15))
    w, area, stiff = touch.way, touch.area, touch.stiff
    count = touch.count

    def flat(v):
        return v - (v * w).sum(1)[:, None] * w
    drag = np.zeros((count, 3))         # how they rubbed a stage ago
    then = np.zeros((count, 3))         # and how far they had gone
    press, hold = np.ones(count), np.ones(count)
    rub, slid = np.zeros((count, 3)), np.zeros(count)
    e, u, q = np.zeros(len(bolts)), np.zeros(len(f)), None
    rigid = p.T @ fe._rigid(m["x"])
    balance = None
    if p.shape[1] < APART and 0 < 6 * len(np.unique(touch.one)) < MANY:
        say("Taking the parts apart")
        try:
            balance = Between(base, rigid, p, touch, m["x"])
        except (MemoryError, RuntimeError, ValueError):
            pass
    if balance is None:
        balance = Balance(base, rigid)
        balance.p, balance.touch = p, touch
    settled = True
    stages: List[Tuple[str, float]] = []
    if bolts:
        stages.append(("Tightening the bolts", 0.0))
    if np.abs(f).max() > 0:
        stages += [("The load, step %d of %d" % (i + 1, STAGES),
                    (i + 1) / STAGES) for i in range(STAGES)]
    was, each, ways = None, [], [None] * len(bolts)
    for stage, (words, share) in enumerate(stages):
        tighten = bool(bolts) and stage == 0
        grows, near = 1.0, 1e-5
        for turn in range(TURNS):
            say("%s: turn %d" % (words, turn + 1))
            on = press > 0
            normal = np.where(on, stiff, WEAK * stiff)
            along = np.where(on, np.maximum(hold, WEAK), WEAK) * stiff
            key = (normal.tobytes(), along.tobytes())
            if key != was:
                balance.springs(normal * area, along * area)
                was = key
                ways = [balance(p.T @ b.force, w0, near)
                        for b, w0 in zip(bolts, ways)]
                each = [p @ v for v in ways]
            # what the springs do that does not hang on this step
            fixed = np.where(on, hold, 0.0)[:, None] * drag \
                - along[:, None] * then
            before = u
            q = balance(p.T @ (share * f - touch.apart.T @ (
                fixed * area[:, None]).ravel()), q, near)
            u = p @ q
            if bolts:
                if tighten:
                    # each as tight as it is to be, all at once
                    e = np.linalg.solve(
                        np.array([[b.read @ v + (b.own if i == j else 0.0)
                                   for j, v in enumerate(each)]
                                  for i, b in enumerate(bolts)]),
                        [b.want - b.read @ u for b in bolts])
                u = u + sum(s * v for s, v in zip(e, each))
            apart = (touch.apart @ u).reshape(-1, 3)
            old, old_rub = np.where(on, press, 0.0), rub
            # what the springs did in this balance
            real = fixed + along[:, None] * flat(apart)
            press = np.maximum(-stiff * (apart * w).sum(1), 0.0)
            most = max(float(press.max(initial=0.0)), 1e-12)
            press[press < 1e-9 * most] = 0.0
            # along the face: as far as it holds, or it slips
            step = flat(apart) - then
            trial = drag + stiff[:, None] * step
            size, top = np.linalg.norm(trial, axis=1), mu * press
            hold = np.where(size > top, top / np.maximum(size, 1e-30), 1.0)
            rub = trial * hold[:, None]
            change = max(float(np.abs(press - old).max(initial=0.0)),
                         float(np.abs(rub - old_rub).max(initial=0.0))
                         ) / most
            far = float(np.abs(u).max())
            moved = float(np.abs(u - before).max()) / max(far, 1e-30)
            grows = far / max(float(np.abs(before).max()), 1e-30)
            if turn and change < 1e-2 and moved < 1e-2:
                if near < 1e-8:
                    break
                near, was = 1e-9, None      # once more, properly
        else:
            settled = False
            if grows > 1.005:
                # it only goes on sliding
                _loose(m, job, u)
        # what hangs on nothing hangs on the weak springs
        away = press <= 0
        weak = np.abs(base.soft * q).sum() + float((
            WEAK * stiff[away] * area[away]
            * np.linalg.norm(apart[away], axis=1)).sum())
        push = np.abs(share * f).sum() + sum(b.want for b in bolts)
        if weak > 0.02 * push:
            _loose(m, job, u)
        slid = np.where((hold < 1) & (press > 0), np.maximum(
            slid, np.linalg.norm(step, axis=1)), slid)
        drag, then = rub.copy(), flat(apart)
    return u, e, press, np.where(press[:, None] > 0, real, 0.0), slid, \
        settled


def _loose(m, job, u) -> None:
    moved = np.linalg.norm(u.reshape(-1, 3), axis=1)
    b = int(m["body"][(m["tets"] == int(moved.argmax())).any(1)][0])
    raise fe.CannotSolve(
        "%s comes loose: nothing stops it. Hold it, tighten a bolt that "
        "goes through it, glue it, or give the faces more friction"
        % job["bodies"][b]["name"])


def _on_nodes(m, touch, press, u):
    """How hard and how far open, brought from the spots to the nodes."""
    n = len(m["x"])
    one, two = m["pairs"]
    gap = np.maximum((((touch.apart @ u).reshape(-1, 3)) * touch.way
                      ).sum(1), 0.0)
    out = []
    for value in (press, gap):
        total, share = np.zeros(n), np.zeros(n)
        for tri in (one, two):
            for v in range(6):
                np.add.at(total, tri[touch.pair, v], value * touch.area)
                np.add.at(share, tri[touch.pair, v], touch.area)
        out.append(total / np.maximum(share, 1e-30))
    return out


def _joints(m, job, touch, press, rub, slid, u) -> List[Dict[str, Any]]:
    """Each two bodies that touch: how hard, how much of it still does,
    whether it slips."""
    out = []
    between = np.sort(m["between"], 1)
    gap = ((touch.apart @ u).reshape(-1, 3) * touch.way).sum(1)
    for a, b in np.unique(between, axis=0):
        on = (between[touch.pair] == (a, b)).all(1)
        area = touch.area[on]
        closed = press[on] > 0
        force = float((press[on] * area).sum())
        # each spot counts from its own first side
        turn = np.where(m["between"][touch.pair[on], 0] == a, 1.0, -1.0)
        side = float(np.linalg.norm(
            (rub[on] * (area * turn)[:, None]).sum(0)))
        out.append({
            "a": job["bodies"][a]["name"], "b": job["bodies"][b]["name"],
            "force": force, "side": side,
            "closed": float(area[closed].sum() / area.sum()),
            "most": float(press[on].max()),
            "opens": float(max(gap[on].max(), 0.0)),
            # it slides when it rubs with all it can; that some of its edge
            # creeps a little is no sliding
            "slips": float(slid[on].max()) if side > 0.95 * float(
                job.get("friction", 0.15)) * force > 0 else 0.0})
    return out
