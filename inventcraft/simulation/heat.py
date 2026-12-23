"""Heat in solid parts once it has settled, in the solver's own process:
the same mesh as a static study, one unknown a node, its temperature.

Watts, millimetres, degrees Celsius.  Heat goes in through faces or all
through a body; it goes out where a temperature is held and into the air,
so much a square metre for every degree the face is warmer than the air.
"""
from __future__ import annotations

import os
import time
from typing import Any, Dict, List

import numpy as np

from . import solver as fe

# six points on a triangle, exact for what a curved-sided one asks
_A, _B, _WA, _WB = 0.445948490915965, 0.091576213509771, \
    0.223381589678011, 0.109951743655322
SPOTS = [(p, w) for a, w in ((_A, _WA), (_B, _WB))
         for p in ((a, a), (1 - 2 * a, a), (a, 1 - 2 * a))]


def _skin(m, tris):
    """(shares of the six nodes, area at each spot) over these triangles."""
    corner = np.array([[-1, -1], [1, 0], [0, 1.0]])
    for (u, w), weight in SPOTS:
        at = np.array([1 - u - w, u, w])
        share = np.array([at[k] * (2 * at[k] - 1) for k in range(3)]
                         + [4 * at[p] * at[q] for p, q in fe.TRI_EDGES])
        slope = np.array(
            [(4 * at[k] - 1) * corner[k] for k in range(3)]
            + [4 * (at[i] * corner[j] + at[j] * corner[i])
               for i, j in fe.TRI_EDGES])
        jac = np.einsum("tni,nj->tij", m["x"][tris], slope)
        size = np.linalg.norm(np.cross(jac[:, :, 0], jac[:, :, 1]), axis=1)
        yield share, size * weight / 2.0


def _over(m, tris) -> np.ndarray:
    """Each node's share of the area of these triangles."""
    out = np.zeros(len(m["x"]))
    for share, area in _skin(m, tris):
        for k in range(6):
            np.add.at(out, tris[:, k], area * share[k])
    return out


def _sparse(rows, k, n):
    import scipy.sparse as sp
    wide = rows.shape[1]
    return sp.csr_matrix((k.ravel(), (
        np.repeat(rows, wide, 1).ravel(),
        np.tile(rows, (1, wide)).ravel())), shape=(n, n))


def _slope(x, tets, at):
    slope = fe._slopes(at)
    jac = np.einsum("eni,nj->eij", x[tets], slope)
    return np.einsum("nj,eji->eni", slope, np.linalg.inv(jac)), \
        np.abs(np.linalg.det(jac)) / 24.0


def solve(folder: str, job: Dict[str, Any], say) -> Dict[str, Any]:
    import scipy.sparse.linalg as sl
    from scipy.sparse.csgraph import connected_components

    started = time.time()
    say("Meshing")
    m = fe.make_mesh(folder, job)
    fe._outward(m)
    x, tets, tris, face = m["x"], m["tets"], m["tris"], m["face"]
    n = len(x)
    say("Solving %d elements" % len(tets))
    carries = np.array([b["conductivity"] for b in job["bodies"]]) / 1000.0
    k = None
    volume = np.zeros(n)
    of_body = np.zeros(len(job["bodies"]))
    share_in: Dict[int, np.ndarray] = {
        b: np.zeros(n) for i in job["heat"] for b in i.get("bodies", ())}
    for at in fe.GAUSS:
        share = np.array([at[i] * (2 * at[i] - 1) for i in range(4)]
                         + [4 * at[i] * at[j] for i, j in fe.EDGES])
        for start in range(0, len(tets), fe.CHUNK):
            s = slice(start, start + fe.CHUNK)
            g, size = _slope(x, tets[s], at)
            part = _sparse(tets[s], np.einsum(
                "eni,emi,e->enm", g, g, size * carries[m["body"][s]],
                optimize=True), n)
            k = part if k is None else k + part
            np.add.at(of_body, m["body"][s], size)
            for b, into in share_in.items():
                mine = m["body"][s] == b
                for i in range(10):
                    np.add.at(into, tets[s][mine, i], size[mine] * share[i])
    f = np.zeros(n)
    fixed = np.full(n, np.nan)
    said_faces = set()
    into, notes, air = [], [], []
    for item in job["heat"]:
        said_faces |= set(item["faces"]) if not item.get("bodies") else set()
        mine = tris[np.isin(face, item["faces"])]
        if not len(mine):
            raise fe.CannotSolve("%s is on a face with no mesh"
                                 % item["name"])
        if item["kind"] == "temperature":
            fixed[np.unique(mine)] = item["value"]
        elif item["kind"] == "heat":
            if item.get("bodies"):
                whole = sum(of_body[b] for b in item["bodies"])
                for b in item["bodies"]:
                    f += share_in[b] * item["value"] / whole
            else:
                on = _over(m, mine)
                f += on * item["value"] / on.sum()
            into.append(item["value"])
        else:
            air.append((item["name"], mine, item["value"], item["air"]))
    if job.get("still", 0) > 0:
        rest = tris[m["outer"] & ~np.isin(face, list(said_faces))]
        if len(rest):
            air.append(("The air around it", rest, job["still"], job["air"]))
    taken = []
    for name, mine, h, around in air:
        h = h * 1e-6                            # W/m2K to W/mm2K
        for share, area in _skin(m, mine):
            k = k + _sparse(mine, np.einsum(
                "n,m,t->tnm", share, share, area * h), n)
        on = _over(m, mine) * h
        f += on * around
        taken.append((name, on, around))
    held = ~np.isnan(fixed)
    way_out = held.copy()
    for _name, on, _around in taken:
        way_out |= on != 0
    count, piece = connected_components(k, directed=False)
    for p in range(count):
        if not way_out[piece == p].any():
            names = sorted({job["bodies"][b]["name"] for b in np.unique(
                m["body"][piece[tets[:, 0]] == p])})
            if names:
                raise fe.CannotSolve(
                    "nothing takes the heat out of %s: hold a face at a "
                    "temperature, or let the air cool it" % ", ".join(names))
    free = np.where(~held)[0]
    t = np.where(held, fixed, 0.0)
    left = 0.0
    if len(free):
        a = k[free][:, free].tocsr()
        a.sort_indices()
        b = f[free] - (k[free] @ t)
        if len(free) < int(os.environ.get("INVENTCRAFT_DIRECT", 100000)):
            t[free] = sl.splu(a.tocsc(), permc_spec="MMD_AT_PLUS_A",
                              diag_pivot_thresh=0.0,
                              options={"SymmetricMode": True}).solve(b)
        else:
            t[free] = fe._grids(a, np.ones((len(free), 1))).solve(
                b, tol=1e-10, accel="cg", maxiter=1500)
        left = float(np.linalg.norm(a @ t[free] - b)
                     / max(np.linalg.norm(b), 1e-30))
        if not np.isfinite(t).all() or left > 1e-4:
            raise fe.CannotSolve("the heat did not settle: a part is far "
                                 "thinner than the mesh")
    out: List[Dict[str, Any]] = []
    pull = k @ t - f
    done = np.zeros(n, bool)
    for item in job["heat"]:
        if item["kind"] == "temperature":
            on = np.zeros(n, bool)
            on[np.unique(tris[np.isin(face, item["faces"])])] = True
            on &= ~done
            done |= on
            # what has to be put in to keep it there, so less than nothing
            # when it draws heat off
            out.append({"name": item["name"], "watts": -float(
                pull[on].sum())})
    for name, on, around in taken:
        out.append({"name": name, "watts": float(on @ (t - around))})
    # how much goes through, and which way: each body's own, averaged
    flow = np.zeros((n, 3))
    weight = np.zeros(n)
    for start in range(0, len(tets), fe.CHUNK):
        some = tets[start:start + fe.CHUNK]
        body = m["body"][start:start + fe.CHUNK]
        g, size = _slope(x, some, np.full(4, 0.25))
        q = -np.einsum("eni,en->ei", g, t[some]) * carries[body][:, None]
        for i in range(10):
            np.add.at(flow, some[:, i], q * size[:, None])
            np.add.at(weight, some[:, i], size)
    flow /= np.maximum(weight, 1e-300)[:, None]
    bodies = []
    for b, known in enumerate(job["bodies"]):
        mine = np.unique(tets[m["body"] == b])
        if len(mine):
            bodies.append({
                "name": known["name"], "material": known["material"],
                "high": float(t[mine].max()), "low": float(t[mine].min()),
                "at": x[mine[t[mine].argmax()]].tolist(),
                "softens": known.get("softens", 0.0)})
    node_body = np.zeros(n, int)
    node_body[tets] = m["body"][:, None]
    np.savez_compressed(
        os.path.join(folder, "result.npz"), x=x.astype("f4"),
        t=t.astype("f4"), flow=(flow * 1000).astype("f4"),
        tris=tris.astype("i4"), outer=m["outer"], face=face.astype("i4"),
        body=node_body.astype("i4"))
    top = int(t.argmax())
    return {"what": "heat", "nodes": n, "elements": len(tets),
            "high": float(t[top]), "high_at": x[top].tolist(),
            "low": float(t.min()), "watts": float(sum(into)), "out": out,
            "bodies": bodies, "unbalanced": left, "notes": notes,
            "seconds": round(time.time() - started, 2)}
