"""Vibration and buckling, in the solver's own process: the same mesh and
supports as a static study, asked for its own shapes.

Vibration: the ways it rings, K v = w2 M v.  Buckling: how many times the
loads until it gives way sideways, K v = f (-G) v, with G what the stress
of those loads does to its stiffness.
"""
from __future__ import annotations

import os
import time
from typing import Any, Dict, List, Tuple

import numpy as np

from . import solver as fe

VIBRATION, BUCKLING = "vibration", "buckling"


def _times(ij, k, n):
    """Element matrices of one number a node, spread to its x, y and z."""
    import scipy.sparse as sp
    rows = np.repeat(ij, 10, 1).ravel()
    cols = np.tile(ij, (1, 10)).ravel()
    one = sp.csr_matrix((k.ravel(), (rows, cols)), shape=(n, n))
    return sp.kron(one, sp.identity(3), format="csr")


def mass(m, job):
    """The mass matrix, exact for a straight-sided element: tonnes."""
    x, tets = m["x"], m["tets"]
    corner = x[tets[:, :4]]
    volume = np.abs(np.einsum("ei,ei->e", np.cross(
        corner[:, 1] - corner[:, 0], corner[:, 2] - corner[:, 0]),
        corner[:, 3] - corner[:, 0])) / 6.0
    c = np.zeros((10, 10))
    c[:4, :4] = 1 + 5 * np.eye(4)
    for a, (i, j) in enumerate(fe.EDGES):
        for k in range(4):
            c[k, 4 + a] = c[4 + a, k] = -4 if k in (i, j) else -6
        for b, other in enumerate(fe.EDGES):
            shared = len({i, j} & set(other))
            c[4 + a, 4 + b] = (8, 16, 32)[shared]
    heavy = volume * np.array([b["density"] for b in job["bodies"]])[
        m["body"]]
    return _times(tets, heavy[:, None, None] * c / 420.0, len(x)), \
        float(heavy.sum())


def _geometric(m, job, u):
    """What the stress of a load does to the stiffness."""
    x, tets, body = m["x"], m["tets"], m["body"]
    laws = np.array([fe._elastic(b["e"], b["nu"]) for b in job["bodies"]])
    out = None
    for start in range(0, len(tets), fe.CHUNK):
        some = tets[start:start + fe.CHUNK]
        dof = (3 * some[:, :, None] + np.arange(3)).reshape(len(some), 30)
        k = 0
        for at in fe.GAUSS:
            b, det = fe._strain(x, some, at)
            s = np.einsum("ekl,el->ek", laws[body[start:start + fe.CHUNK]],
                          np.einsum("eki,ei->ek", b, u[dof]))
            full = np.empty((len(some), 3, 3))
            for (i, j), v in zip(((0, 0), (1, 1), (2, 2), (0, 1), (1, 2),
                                  (0, 2)), s.T):
                full[:, i, j] = full[:, j, i] = v
            # the slopes of the shape functions are in the strain's rows
            g = np.stack([b[:, 0, 0::3], b[:, 1, 1::3], b[:, 2, 2::3]], 2)
            k = k + np.einsum("eni,eij,emj,e->enm", g, full, g, det / 24.0,
                              optimize=True)
        part = _times(some, k, len(x))
        out = part if out is None else out + part
    return out


def _loose(m, ways) -> np.ndarray:
    """The ways the whole of it moves without bending, one a column."""
    import scipy.sparse as sp
    from scipy.sparse.csgraph import connected_components
    x, tets = m["x"], m["tets"]
    a = np.repeat(tets[:, :1], 9, 1).ravel()
    count, piece = connected_components(sp.coo_matrix((
        np.ones(len(a)), (a, tets[:, 1:].ravel())),
        shape=(len(x), len(x))), directed=False)
    if count > 1 and not ways:
        raise fe.CannotSolve(
            "it is in %d pieces that do not touch: hold each of them, or "
            "see that the parts touch" % count)
    out = []
    for p in range(count):
        mine = np.where(piece == p)[0]
        rigid = fe._rigid(x[mine])
        rows = [way @ rigid[3 * at:3 * at + 3] for at, n in enumerate(mine)
                for way in ways.get(n, ())]
        if rows:
            _u, s, vt = np.linalg.svd(np.array(rows), full_matrices=True)
            rigid = rigid @ vt[int((s > 1e-5 * s[0]).sum()):].T
        some = np.zeros((3 * len(x), rigid.shape[1]))
        some[(3 * mine[:, None] + np.arange(3)).ravel()] = rigid
        out.append(some)
    return np.hstack(out)


def _without(mm, ways):
    """The mass as it looks to a shape that has none of ``ways`` in it, so
    that none of them is found.  Looked for with the others, six alike
    came out as five now and then, and a real one was dropped for the
    sixth."""
    import scipy.sparse.linalg as sl
    pull = mm @ ways
    # as heavy as one each, and none in another
    pull = pull @ np.linalg.inv(np.linalg.cholesky(ways.T @ pull)).T
    return sl.LinearOperator(mm.shape, dtype=float, matvec=lambda v: (
        mm @ np.ravel(v) - pull @ (pull.T @ np.ravel(v))))


def _most(a, b, count: int, near, direct: int = 100000
          ) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """The largest mu of a v = mu b v, b stiff and positive, and how far
    each shape is from settled."""
    import scipy.sparse.linalg as sl
    n = a.shape[0]
    direct = int(os.environ.get("INVENTCRAFT_DIRECT", direct))
    if count + 2 >= n:
        raise fe.CannotSolve("too coarse a mesh for %d shapes" % count)
    if n < direct:
        # taken apart once, then every one of the many turns is quick
        turn = sl.splu(b.tocsc(), permc_spec="MMD_AT_PLUS_A",
                       diag_pivot_thresh=0.0,
                       options={"SymmetricMode": True}).solve
    else:
        turn = fe._turner(b, near, 400, 1e-6)
    mu, v = sl.eigsh(a, count, b, which="LA", tol=1e-6, maxiter=25,
                     Minv=sl.LinearOperator(b.shape, turn, dtype=float),
                     v0=np.random.default_rng(1).standard_normal(n),
                     ncv=min(n - 1, max(2 * count + 4, 20)))
    order = np.argsort(-mu)[:count]
    mu, v = mu[order], v[:, order]
    # turned once more: a shape that settled comes back as itself
    off = []
    for i in range(len(mu)):
        again = np.ravel(turn(a @ v[:, i]))
        off.append(float(np.linalg.norm(again - mu[i] * v[:, i])
                         / max(np.linalg.norm(again), 1e-300)))
        v[:, i] = again
    return mu, v, np.array(off)


def solve(folder: str, job: Dict[str, Any], say) -> Dict[str, Any]:
    import scipy.sparse.linalg as sl
    started = time.time()
    count = int(job.get("count", 6))
    say("Meshing")
    m = fe.make_mesh(folder, job)
    fe._outward(m)
    x = m["x"]
    say("Checking supports")
    ways, _nodes = fe._held(m, job)
    notes: List[str] = []
    say("Building %d elements" % len(m["tets"]))
    p = fe._free(x, ways)
    k = (p.T @ fe._stiffness(m, job) @ p).tocsr()
    near = p.T @ fe._rigid(x)
    said: Dict[str, Any] = {}
    if job["what"] == VIBRATION:
        whole, heavy = mass(m, job)
        mm = (p.T @ whole @ p).tocsr()
        rigid = p.T @ _loose(m, ways)
        loose = rigid.shape[1]
        shift = 0.0
        if loose:
            # nothing stops it: made a little stiff everywhere, and that
            # taken off again
            size = float((x.max(0) - x.min(0)).max())
            shift = min(b["e"] / b["density"] for b in job["bodies"]) \
                / (10 * size) ** 2
            k = (k + shift * mm).tocsr()
        say("Looking for %d ways it rings" % count)
        k.sort_indices()
        try:
            mu, v, off = _most(_without(mm, rigid) if loose else mm, k,
                               count, near)
        except sl.ArpackNoConvergence:
            raise fe.CannotSolve("the shapes it rings in did not settle: "
                                 "ask for fewer") from None
        value = np.sqrt(np.maximum(1.0 / mu - shift, 0.0)) / (2 * np.pi)
        # which way the weight goes in each: the way it is best shaken
        rows = []
        for u, a in zip(mu, v.T):
            full = p @ a
            pull = whole @ full
            total = float(full @ pull)
            rows.append([float(pull[i::3].sum() ** 2 / total / heavy)
                         for i in range(3)])
        said.update(mass=heavy, loose=loose, share=rows)
    else:
        fe._check_held(m, ways, job)
        f, notes = fe._forces(m, job)
        if not np.abs(f).max() > 0:
            raise fe.CannotSolve("nothing pushes on it: add a load")
        say("Solving the load")
        k.sort_indices()
        free, _left = fe._solve(k, p.T @ f.ravel(), near)
        g = -(p.T @ _geometric(m, job, p @ free) @ p).tocsr()
        say("Looking for %d ways it gives" % count)
        # those it does not find may be ones that are not there
        for some in (count, 1) if count > 1 else (1,):
            try:
                mu, v, off = _most(g, k, some, near)
                break
            except sl.ArpackNoConvergence:
                pass
        else:
            raise fe.CannotSolve("no way was found for it to buckle: these "
                                 "loads mostly pull on it")
        if some < count:
            notes.append("only the first shape was found")
        good = mu > 1e-9 * max(abs(mu).max(), 1e-30)
        if not good.any():
            raise fe.CannotSolve("these loads only pull on it: nothing "
                                 "buckles")
        mu, v, off = mu[good], v[:, good], off[good]
        value = 1.0 / mu
    # a shape that did not settle is not told
    sure = off < 0.01
    if not sure[:1].all():
        raise fe.CannotSolve("no shape was found that holds still: "
                             "something is barely held, or a part is far "
                             "thinner than the mesh")
    if not sure.all():
        last = int(np.argmin(sure))
        value, v = value[:last], v[:, :last]
        said["share"] = said.get("share", [])[:last]
    shapes = []
    for a in v.T:
        u = (p @ a).reshape(-1, 3)
        far = int(np.linalg.norm(u, axis=1).argmax())
        # as big as one, and the same way round every time
        u = u / np.linalg.norm(u[far])
        shapes.append(u * np.sign(u[far][np.abs(u[far]).argmax()]))
    node_body = np.zeros(len(x), int)
    node_body[m["tets"]] = m["body"][:, None]
    np.savez_compressed(
        os.path.join(folder, "result.npz"), x=x.astype("f4"),
        shapes=np.array(shapes, "f4"), tris=m["tris"].astype("i4"),
        outer=m["outer"], face=m["face"].astype("i4"),
        body=node_body.astype("i4"))
    return {**said, "what": job["what"], "values": [float(a) for a in value],
            "nodes": len(x), "elements": len(m["tets"]), "notes": notes,
            "seconds": round(time.time() - started, 2)}
