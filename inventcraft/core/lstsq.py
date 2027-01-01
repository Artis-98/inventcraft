"""Damped least squares, shared by the 2D and 3D constraint solvers.

A sketch and an assembly pose the same question in different variables: here
is a vector of residuals that should all be zero, and here is where we are
now - find the nearest state that satisfies them.  Levenberg-Marquardt is the
right tool for both, so it lives here once rather than in each solver.

The Jacobian is numeric on purpose.  Hand-written derivatives for every
constraint type would be faster, but they are also the classic place for a
solver to go quietly wrong.  Its cost, one evaluation for every unknown, does
show in a big sketch; there the caller says which unknowns each residual looks
at, and unknowns no residual shares are nudged together (see ``Sparsity``).
The numbers that come out are the very same.
"""

from __future__ import annotations

import math
from typing import Callable, Iterable, List, Optional, Sequence

import numpy as np

# how much a single step may move the state, relative to the state itself;
# without this a degenerate system can throw the geometry to infinity on the
# first iteration and never come back
STEP_LIMIT_FLOOR = 10.0


# from how many unknowns on they are taken part by part
MANY = 200


def _damped(JtJ: np.ndarray, Jtr: np.ndarray, lam: float) -> np.ndarray:
    held = JtJ + lam * np.eye(len(Jtr))
    try:
        return np.linalg.solve(held, -Jtr)
    except np.linalg.LinAlgError:
        return -np.linalg.pinv(held) @ Jtr


class Sparsity:
    """Which unknowns each residual looks at, and the unknowns sorted into
    bunches where no two are looked at by the same one.

    Nudging a whole bunch at once then changes each residual by one unknown
    only, so one evaluation gives as many columns as the bunch has.
    """

    def __init__(self, rows: Sequence[Iterable[int]], n: int) -> None:
        self.rows, self.n = len(rows), n
        self.looks = rows
        self._parts = None
        looked = [[] for _ in range(n)]
        for row, unknowns in enumerate(rows):
            for i in set(unknowns):
                looked[i].append(row)
        # the most looked at first, which leaves the fewest bunches
        order = sorted((i for i in range(n) if looked[i]),
                       key=lambda i: -len(looked[i]))
        taken: List[np.ndarray] = []
        members: List[List[int]] = []
        for i in order:
            mine = looked[i]
            for used, bunch in zip(taken, members):
                if not used[mine].any():
                    break
            else:
                used, bunch = np.zeros(self.rows, dtype=bool), []
                taken.append(used)
                members.append(bunch)
            used[mine] = True
            bunch.append(i)
        # for each bunch: its unknowns, and every (residual, unknown) it fills
        self.bunches = [
            (np.array(bunch),
             np.array([row for i in bunch for row in looked[i]]),
             np.array([i for i in bunch for _ in looked[i]]))
            for bunch in members]


    def parts(self):
        """The unknowns and residuals sorted into parts that have nothing to
        do with each other, as (residuals, unknowns) of each.  An unknown no
        residual looks at is in none of them."""
        if self._parts is None:
            root = list(range(self.n))

            def top(i):
                while root[i] != i:
                    root[i] = root[root[i]]
                    i = root[i]
                return i
            used = set()
            for unknowns in self.looks:
                unknowns = list(unknowns)
                used.update(unknowns)
                for i in unknowns[1:]:
                    root[top(i)] = top(unknowns[0])
            found = {}
            for i in sorted(used):
                found.setdefault(top(i), ([], []))[1].append(i)
            for row, unknowns in enumerate(self.looks):
                unknowns = list(unknowns)
                if unknowns:
                    found[top(unknowns[0])][0].append(row)
            self._parts = [(np.array(r), np.array(c))
                           for r, c in found.values()]
        return self._parts


def jacobian(fn: Callable[[np.ndarray], np.ndarray], x: np.ndarray,
             r0: np.ndarray, sparsity: Optional[Sparsity] = None
             ) -> np.ndarray:
    """Forward-difference Jacobian of ``fn`` at ``x``, given ``fn(x) == r0``."""
    n = len(x)
    m = len(r0)
    J = np.zeros((m, n))
    if sparsity is not None and sparsity.rows == m and sparsity.n == n \
            and len(sparsity.bunches) < n:
        steps = 1e-6 * np.maximum(1.0, np.abs(x))
        for bunch, rows, columns in sparsity.bunches:
            xp = x.copy()
            xp[bunch] += steps[bunch]
            rp = fn(xp)
            if len(rp) != m:
                break               # a residual came or went: one at a time
            J[rows, columns] = (rp - r0)[rows] / steps[columns]
        else:
            return J
        J[:] = 0.0
    for i in range(n):
        h = 1e-6 * max(1.0, abs(float(x[i])))
        xp = x.copy()
        xp[i] += h
        rp = fn(xp)
        if len(rp) != m:
            continue
        J[:, i] = (rp - r0) / h
    return J


def minimise(fn: Callable[[np.ndarray], np.ndarray], x: np.ndarray,
             max_iter: int = 60, sparsity: Optional[Sparsity] = None
             ) -> np.ndarray:
    """Levenberg-Marquardt least squares on the residual function ``fn``."""
    r = fn(x)
    if r.size == 0:
        return x
    n = len(x)
    err = float(r @ r)
    spent = 0
    # a big drawing is mostly pieces that have nothing to do with each
    # other, and the same step comes out of them one by one
    apart = sparsity.parts() if sparsity is not None and n > MANY \
        and sparsity.rows == r.size and sparsity.n == n else None

    # LM abandons a solve by letting its damping run away, and hands back a
    # point where every step it can still take is microscopic - short of the
    # answer rather than at it.  Resetting the damping and carrying on from
    # the same point is usually all that is needed, so the descent gets a few
    # fresh starts.  They share one iteration budget: a stall costs about
    # eight residual evaluations, not the whole allowance.
    for _attempt in range(5):
        lam = 1e-3
        started = err
        stalled = False
        won = 0

        while spent < max_iter and not stalled:
            spent += 1
            if math.sqrt(err / r.size) < 1e-12:
                return x

            J = jacobian(fn, x, r, sparsity)
            if apart is None:
                JtJ = J.T @ J
                Jtr = J.T @ r
            else:
                small = [(cols, J[np.ix_(rows, cols)], r[rows])
                         for rows, cols in apart]
                small = [(cols, j.T @ j, j.T @ q) for cols, j, q in small]

            # Damping is a flat lam*I, which assumes one unit of every
            # unknown counts for about as much as one unit of any other.
            # That is the caller's job to arrange - see the assembly
            # solver, which works in scaled variables for exactly this
            # reason - because weighting the damping by each column's own
            # sensitivity instead changes which solution a soft-anchored
            # drag settles on, and dragging has to stay predictable.
            stalled = True
            for _try in range(8):
                if apart is None:
                    step = _damped(JtJ, Jtr, lam)
                else:
                    step = np.zeros(n)
                    for cols, a, b in small:
                        step[cols] = _damped(a, b, lam)
                norm = float(np.linalg.norm(step))
                limit = max(STEP_LIMIT_FLOOR,
                            0.5 * float(np.linalg.norm(x)) + STEP_LIMIT_FLOOR)
                if norm > limit:
                    step *= limit / norm
                xn = x + step
                rn = fn(xn)
                en = float(rn @ rn)
                if en < err:
                    # A step taken almost undamped that wins nothing is the
                    # bottom, however far above zero that is: a pull towards
                    # where the parts were never gets to zero, and going on
                    # polishing it was most of a solve.
                    settled = lam <= 1e-3 and err - en <= 1e-10 * err \
                        and norm <= 1e-6 * (1.0 + float(np.linalg.norm(x)))
                    x, r, err = xn, rn, en
                    if settled:
                        return x
                    # let go quicker once it is plainly going downhill: a
                    # big assembly's turns are worth little a unit, and the
                    # damping held them back for a dozen steps
                    won += 1
                    lam = max(lam * (0.4 if won < 3 else 0.1), 1e-9)
                    stalled = False
                    break
                lam *= 6.0
                won = 0

        if spent >= max_iter or err >= started:
            break
    return x


def degrees_of_freedom(J: np.ndarray, n: int) -> int:
    """How many ways the system can still move, from the Jacobian's rank.

    The threshold is relative to the largest singular value rather than
    absolute.  A finite-difference Jacobian carries roughly the square root
    of machine epsilon in error, so a genuinely null direction shows up as a
    singular value near 1e-6, not near zero - an absolute cut-off counts it
    as rank and reports a free assembly as fully constrained.
    """
    if J.size == 0:
        return n
    try:
        singular = np.linalg.svd(J, compute_uv=False)
    except np.linalg.LinAlgError:
        return n
    if singular.size == 0:
        return n
    rank = int(np.count_nonzero(singular > float(singular[0]) * 1e-6))
    return max(0, n - rank)
