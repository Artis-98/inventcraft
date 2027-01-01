"""The mesh and the answer of a static study, in a process of its own.

Run as ``python -m inventcraft.simulation.solver <folder>``: reads
``job.json`` and ``shape.brep`` there, writes ``result.npz`` and
``result.json``.  A process of its own because Netgen brings its own copy
of OpenCASCADE, which cannot be in one program with InventCraft's; so
nothing here may import the geometry kernel, and nothing outside imports
this for its solver.

Linear and static: small displacements, materials that spring back.  Ten
node tetrahedra; millimetres, newtons, megapascals, tonnes.  Where a node
is held, only the directions it is free in become unknowns, so a slope or
a cylinder can be held square to itself without springs standing in.
"""
from __future__ import annotations

import json
import os
import platform
import sys
import time
from typing import Any, Dict, List, Tuple

import numpy as np

# corner pairs of the six middle nodes, as Netgen orders them
EDGES = ((0, 1), (0, 2), (0, 3), (1, 2), (1, 3), (2, 3))
TRI_EDGES = ((1, 2), (0, 2), (0, 1))
MOST_ELEMENTS = 400000
CHUNK = 8000

_A, _B = 0.5854101966249685, 0.1381966011250105
GAUSS = [np.array([_A if i == k else _B for i in range(4)])
         for k in range(4)]


class CannotSolve(Exception):
    """The study has no answer as it is set up; the words say why."""


def _slopes(at) -> np.ndarray:
    corner = np.array([[-1, -1, -1], [1, 0, 0], [0, 1, 0], [0, 0, 1.0]])
    out = [(4 * at[i] - 1) * corner[i] for i in range(4)]
    out += [4 * (at[i] * corner[j] + at[j] * corner[i]) for i, j in EDGES]
    return np.array(out)


def _elastic(e: float, nu: float) -> np.ndarray:
    lam = e * nu / ((1 + nu) * (1 - 2 * nu))
    mu = e / (2 * (1 + nu))
    d = np.zeros((6, 6))
    d[:3, :3] = lam
    d[range(3), range(3)] += 2 * mu
    d[range(3, 6), range(3, 6)] = mu
    return d


def _strain(x, tets, at) -> Tuple[np.ndarray, np.ndarray]:
    """Strain from displacement, xx yy zz xy yz zx, and the volume scale,
    at one point of every element."""
    slope = _slopes(at)
    jac = np.einsum("eni,nj->eij", x[tets], slope)
    det = np.linalg.det(jac)
    g = np.einsum("nj,eji->eni", slope, np.linalg.inv(jac))
    b = np.zeros((len(tets), 6, 30))
    for k in range(10):
        c = 3 * k
        gx, gy, gz = g[:, k, 0], g[:, k, 1], g[:, k, 2]
        b[:, 0, c], b[:, 1, c + 1], b[:, 2, c + 2] = gx, gy, gz
        b[:, 3, c], b[:, 3, c + 1] = gy, gx
        b[:, 4, c + 1], b[:, 4, c + 2] = gz, gy
        b[:, 5, c], b[:, 5, c + 2] = gz, gx
    return b, det


# --------------------------------------------------------------------- mesh


def _libraries() -> None:
    """In a packaged InventCraft, the OpenCASCADE Netgen uses, loaded from
    the netgen folder (tools/simulation_bundle.py puts it there). Windows
    looks in that folder by itself."""
    if not getattr(sys, "frozen", False) or sys.platform == "win32":
        return
    import ctypes
    import glob
    top = getattr(sys, "_MEIPASS", "")
    left = sorted(glob.glob(os.path.join(top, "netgen", "libTK*")))
    if sys.platform == "darwin" and platform.machine() == "x86_64":
        # there they are in the top folder, maybe beside links to OCP's own
        others = {os.path.basename(p) for p in glob.glob(
            os.path.join(top, "OCP", ".dylibs", "libTK*"))}
        left = sorted(p for p in glob.glob(os.path.join(top, "libTK*"))
                      if os.path.basename(p) not in others)
    # in whichever order they will go: each needs some of the others
    while left:
        again = []
        for path in left:
            try:
                ctypes.CDLL(path, mode=ctypes.RTLD_GLOBAL)
            except OSError:
                again.append(path)
        if len(again) == len(left):
            return              # the import after this says what is wrong
        left = again


# what the mesh has to say of itself, told with the study's own notes
REMARKS: List[str] = []


def _narrowest(shape, count: int = 2) -> List[str]:
    """The faces that are long and thin: what a mesher trips over."""
    found = []
    for face in shape.shape.faces:
        try:
            area = float(face.mass)
            around = sum(float(e.mass) for e in face.edges)
            if area > 0 and around > 0:
                found.append((2.0 * area / around, area, around,
                              tuple(face.center)))
        except Exception:                               # noqa: BLE001
            continue
    found.sort(key=lambda f: f[0])
    return ["a face about %.2g mm wide and %.3g mm long round (%.1f, %.1f, "
            "%.1f)" % (wide, around / 2.0, *at)
            for wide, _area, around, at in found[:count]
            if around > 20 * wide]


def _mesh_of(shape, job: Dict[str, Any]):
    """The mesh, finer where the size asked for will not go: a face much
    narrower than the elements round it can stop the mesher at one size
    and not at the next."""
    size, why = float(job["size"]), ""
    for share in (1.0, 0.7, 0.5, 0.35):
        try:
            mesh = shape.GenerateMesh(
                maxh=size * share, grading=0.35,
                curvaturesafety=float(job.get("curvature", 2.0)))
        except Exception as exc:                        # noqa: BLE001
            why = why or str(exc)
            continue
        many = len(mesh.Elements3D())
        if share < 1.0 and many > MOST_ELEMENTS:
            break
        if share < 1.0 and many:
            REMARKS.append(
                "it would not mesh at %.3g mm, so the elements are at most "
                "%.3g mm" % (size, size * share))
        return mesh
    thin = _narrowest(shape)
    raise CannotSolve(
        "the shape could not be meshed (%s)%s" % (why, (
            ": in the way is most likely %s. Make it wider or take it away, "
            "or try another fineness" % " or ".join(thin)) if thin else
            ": try another fineness"))


def make_mesh(folder: str, job: Dict[str, Any]) -> Dict[str, np.ndarray]:
    _libraries()
    from . import mesher
    mesher.prepare()
    from netgen.occ import OCCGeometry

    shape = OCCGeometry(os.path.join(folder, "shape.brep"))
    mesh = _mesh_of(shape, job)
    if len(mesh.Elements3D()) > MOST_ELEMENTS:
        raise CannotSolve(
            "%d elements is more than this can take (%d): use a coarser "
            "mesh, or leave out small parts and fine detail"
            % (len(mesh.Elements3D()), MOST_ELEMENTS))
    mesh.SecondOrder()
    x = np.array([p.p for p in mesh.Points()], float)
    solids = mesh.Elements3D()
    tets = np.array([[v.nr - 1 for v in e.points] for e in solids], int)
    body = np.array([e.index - 1 for e in solids], int)
    if not len(tets):
        raise CannotSolve("the shape has no solid in it to mesh")
    skin = mesh.Elements2D()
    tris = np.array([[v.nr - 1 for v in e.points] for e in skin], int)
    face = np.array([e.index - 1 for e in skin], int)
    # one way round for all: a positive volume
    corners = x[tets[:, :4]]
    volume = np.einsum("ei,ei->e", np.cross(
        corners[:, 1] - corners[:, 0], corners[:, 2] - corners[:, 0]),
        corners[:, 3] - corners[:, 0])
    if (volume < 0).any():
        turn = [0, 2, 1, 3, 5, 4, 6, 7, 9, 8]
        tets[volume < 0] = tets[volume < 0][:, turn]
    # a middle node on a tight curve can fold its element: put straight
    for _ in range(3):
        bad = np.zeros(len(tets), bool)
        for at in GAUSS + list(np.eye(4)):
            jac = np.einsum("eni,nj->eij", x[tets], _slopes(at))
            bad |= np.linalg.det(jac) <= 0
        if not bad.any():
            break
        for k, (i, j) in enumerate(EDGES):
            x[tets[bad, 4 + k]] = (x[tets[bad, i]] + x[tets[bad, j]]) / 2.0
    else:
        raise CannotSolve("the mesh folded over itself: try a finer one")
    return {"x": x, "tets": tets, "body": body, "tris": tris, "face": face}


def _outward(m) -> None:
    """Turn the skin's triangles to look out of the solid they are on."""
    x, tris, tets = m["x"], m["tris"], m["tets"]
    keys: Dict[Tuple[int, ...], int] = {}
    twice = set()
    for skip in range(4):
        three = np.sort(tets[:, [i for i in range(4) if i != skip]], axis=1)
        for e, key in enumerate(map(tuple, three.tolist())):
            if key in keys:
                twice.add(key)
            keys[key] = tets[e, skip]
    ordered = np.sort(tris[:, :3], axis=1)
    rows = list(map(tuple, ordered.tolist()))
    inside = np.array([keys.get(t, -1) for t in rows])
    # a face with material on both sides is one two bodies share
    m["outer"] = np.array([t not in twice for t in rows])
    p = x[tris[:, :3]]
    normal = np.cross(p[:, 1] - p[:, 0], p[:, 2] - p[:, 0])
    wrong = np.einsum("ti,ti->t", normal, x[inside] - p[:, 0]) > 0
    tris[wrong] = tris[wrong][:, [0, 2, 1, 3, 5, 4]]


class Skin:
    """Areas, normals and shares of the nodes, over some of the faces."""

    def __init__(self, m, faces) -> None:
        self.tris = m["tris"][np.isin(m["face"], list(faces))]
        corner = np.array([[-1, -1], [1, 0], [0, 1.0]])
        self.spots = []
        for u, w in ((1 / 6, 1 / 6), (2 / 3, 1 / 6), (1 / 6, 2 / 3)):
            at = np.array([1 - u - w, u, w])
            share = np.array([at[k] * (2 * at[k] - 1) for k in range(3)]
                             + [4 * at[p] * at[q] for p, q in TRI_EDGES])
            slope = np.array(
                [(4 * at[k] - 1) * corner[k] for k in range(3)]
                + [4 * (at[p] * corner[q] + at[q] * corner[p])
                   for p, q in TRI_EDGES])
            jac = np.einsum("tni,nj->tij", m["x"][self.tris], slope)
            normal = np.cross(jac[:, :, 0], jac[:, :, 1])
            size = np.linalg.norm(normal, axis=1)
            where = np.einsum("tni,n->ti", m["x"][self.tris], share)
            self.spots.append((share, size / 6.0,
                               normal / np.maximum(size, 1e-30)[:, None],
                               where))

    @property
    def area(self) -> float:
        return float(sum(a.sum() for _s, a, _n, _w in self.spots))

    def push(self, f, traction) -> None:
        """Add a traction (normal, where -> N/mm2) to the nodes' forces."""
        for share, area, normal, where in self.spots:
            t = traction(normal, where) * area[:, None]
            for k in range(6):
                np.add.at(f, self.tris[:, k], t * share[k])


# --------------------------------------------------------- what holds and pulls


def _near_line(m, item, size) -> np.ndarray:
    """The nodes on an edge, given as points along it."""
    x = m["x"]
    out = np.zeros(len(x), bool)
    skin = np.unique(m["tris"])
    for line in item.get("edges", []):
        pts = np.array(line, float)
        best = np.full(len(skin), np.inf)
        for a, b in zip(pts[:-1], pts[1:]):
            d = b - a
            t = np.clip(((x[skin] - a) @ d) / max(d @ d, 1e-30), 0, 1)
            best = np.minimum(best, np.linalg.norm(
                x[skin] - a - t[:, None] * d, axis=1))
        length = np.linalg.norm(np.diff(pts, axis=0), axis=1).sum()
        out[skin[best < max(1e-4, length * 2e-4)]] = True
    for point in item.get("points", []):
        out[skin[np.argmin(np.linalg.norm(x[skin] - point, axis=1))]] = True
    return out


def _in_sight(m, way) -> List[np.ndarray]:
    """For each spot of the whole skin, whether what blows along ``way``
    meets it first: nothing of the model stands before it."""
    skin = Skin(m, np.unique(m["face"]))
    side = np.eye(3)[int(np.abs(way).argmin())]
    a = np.cross(way, side)
    a /= np.linalg.norm(a)
    b = np.cross(way, a)
    x = m["x"]
    flat = np.stack([x @ a, x @ b], 1)
    low = flat[np.unique(skin.tris)].min(0)
    fine = np.ptp(flat[np.unique(skin.tris)], axis=0).max() / 1000.0
    wide = int(np.ptp(flat[np.unique(skin.tris)], axis=0)[1] / fine) + 3
    first = np.full((1003, wide), np.inf)
    size = np.linalg.norm(flat[skin.tris[:, [1, 2, 0]]]
                          - flat[skin.tris[:, [0, 1, 2]]], axis=2).max(1)
    steps = 2 ** np.ceil(np.log2(np.maximum(size / fine * 1.5, 1))
                         ).astype(int)
    for n in np.unique(steps):
        i, j = np.meshgrid(np.arange(n + 1), np.arange(n + 1))
        inside = i + j <= n
        u, w = i[inside] / n, j[inside] / n
        at = np.stack([1 - u - w, u, w])
        share = np.stack([at[k] * (2 * at[k] - 1) for k in range(3)]
                         + [4 * at[p] * at[q] for p, q in TRI_EDGES])
        some = skin.tris[steps == n]
        for k in range(0, len(some), max(1, 1000000 // share.shape[1])):
            p = np.einsum("tni,ns->tsi", x[some[k:k + max(
                1, 1000000 // share.shape[1])]], share).reshape(-1, 3)
            cell = ((np.stack([p @ a, p @ b], 1) - low) / fine + 0.5
                    ).astype(int)
            cell = np.clip(cell, 0, (1002, wide - 1))
            np.minimum.at(first, (cell[:, 0], cell[:, 1]), p @ way)
    out = []
    for _s, _area, n, where in skin.spots:
        cell = ((np.stack([where @ a, where @ b], 1) - low) / fine + 0.5
                ).astype(int)
        cell = np.clip(cell, 0, (1002, wide - 1))
        facing = -(n @ way)
        # a slope is met over a stretch of depth within one cell
        slack = fine * (2 + 2 / np.maximum(facing, 0.02))
        out.append((facing > 1e-6) & (
            where @ way <= first[cell[:, 0], cell[:, 1]] + slack))
    return out


def _wind(m, f, load) -> str:
    """Pushes on what it meets and pulls on what is behind, six parts to
    four, so that all of it comes to the shape's factor."""
    way = np.array(load["way"], float)
    skin = Skin(m, np.unique(m["face"]))
    whole = load["push"] * load["factor"]
    seen = 0.0
    for sign, part in ((1.0, 0.6), (-1.0, 0.4)):
        sight = _in_sight(m, sign * way)
        across = sum(float((area * np.abs(n @ way))[on].sum())
                     for (_s, area, n, _w), on in zip(skin.spots, sight))
        if across <= 0:
            raise CannotSolve("%s meets nothing" % load["name"])
        # both sides stand for the same outline
        seen = across if sign > 0 else seen
        for (share, area, n, _w), on in zip(skin.spots, sight):
            t = -sign * n * (area * on * whole * part * seen / across
                             )[:, None]
            for k in range(6):
                np.add.at(f, skin.tris[:, k], t * share[k])
    return "%s meets %.3g m2 of it and pushes with %.4g N; its gusts, and " \
        "the pull on the sides it blows along, are left out" % (
            load["name"], seen * 1e-6, whole * seen)


def _water(m, f, load) -> str:
    down = np.array(load["down"], float)
    skin = Skin(m, load["faces"])
    if skin.area <= 0:
        raise CannotSolve("%s is on a face with no mesh" % load["name"])
    top = (m["x"][np.unique(skin.tris)] @ down).max() - load["depth"]
    skin.push(f, lambda n, w: -n * (load["per"] * np.maximum(
        0.0, w @ down - top))[:, None])
    return "%s stands %.4g mm deep: %.3g MPa at the bottom" % (
        load["name"], load["depth"], load["per"] * load["depth"])


def _forces(m, job) -> Tuple[np.ndarray, List[str]]:
    x = m["x"]
    f = np.zeros((len(x), 3))
    notes: List[str] = []
    for load in job["loads"]:
        kind, vector = load["kind"], np.array(
            load.get("vector", (0, 0, 0)), float)
        faces = load.get("faces", [])
        before = f.copy()
        if kind in ("wind", "water"):
            notes.append((_wind if kind == "wind" else _water)(m, f, load))
        elif faces:
            skin = Skin(m, faces)
            if skin.area <= 0:
                raise CannotSolve("%s is on a face with no mesh"
                                  % load["name"])
            if kind == "pressure":
                skin.push(f, lambda n, w: -float(load["value"]) * n)
            elif kind == "moment":
                centre = np.array(load["centre"], float)
                size = np.linalg.norm(vector)
                axis = vector / size

                def round_(n, w):
                    return np.cross(axis, w - centre)
                polar = sum(float((area * (round_(n, w) ** 2).sum(1)).sum())
                            for _s, area, n, w in skin.spots)
                skin.push(f, lambda n, w: round_(n, w) * size / polar)
            elif kind == "bearing":
                size = np.linalg.norm(vector)
                way = vector / size

                def pressed(n, w):
                    # only the half of the bore the pin presses on, most in
                    # the middle of it; the bore's outward is to its axis
                    return np.maximum(0.0, -(n @ way))
                whole = sum(float((area * pressed(n, w) * -(n @ way)).sum())
                            for _s, area, n, w in skin.spots)
                if whole <= 1e-3 * skin.area:
                    raise CannotSolve("%s does not press on its hole"
                                      % load["name"])
                skin.push(f, lambda n, w: -n * pressed(n, w)[:, None]
                          * size / whole)
            else:
                skin.push(f, lambda n, w: np.broadcast_to(
                    vector / skin.area, n.shape))
        else:
            on = np.where(_near_line(m, load, job["size"]))[0]
            if not len(on):
                raise CannotSolve("%s is on nothing in the mesh"
                                  % load["name"])
            weight = _shares(x, on, load)
            f[on] += weight[:, None] * vector
            notes.append("%s is on an edge or a corner: the stress right "
                         "under it means nothing, it grows with a finer "
                         "mesh" % load["name"])
        load["applied"] = (f - before).sum(0).tolist()
    g = np.array(job.get("gravity") or (0, 0, 0), float)
    if g.any():
        weigh = np.zeros(len(x))
        for at in GAUSS:
            share = np.array([at[i] * (2 * at[i] - 1) for i in range(4)]
                             + [4 * at[i] * at[j] for i, j in EDGES])
            jac = np.einsum("eni,nj->eij", x[m["tets"]], _slopes(at))
            mass = np.abs(np.linalg.det(jac)) / 24.0 * np.array(
                [b["density"] for b in job["bodies"]])[m["body"]]
            for k in range(10):
                np.add.at(weigh, m["tets"][:, k], mass * share[k])
        f += weigh[:, None] * g
        job["weight"] = float(weigh.sum() * np.linalg.norm(g))
    return f, notes


def _shares(x, on, load) -> np.ndarray:
    """What part of a load each node of an edge takes, by the length of
    edge that is its own."""
    lines = load.get("edges", [])
    if not lines or len(on) < 2:
        return np.full(len(on), 1.0 / len(on))
    pts = np.concatenate([np.array(line, float) for line in lines])
    # each short piece of the edge goes to the node nearest it
    fine = []
    for line in lines:
        p = np.array(line, float)
        for a, b in zip(p[:-1], p[1:]):
            n = max(2, int(400 / max(1, len(pts))) + 2)
            t = (np.arange(n) + 0.5) / n
            fine.append((a + t[:, None] * (b - a),
                         np.full(n, np.linalg.norm(b - a) / n)))
    where = np.concatenate([a for a, _ in fine])
    length = np.concatenate([b for _, b in fine])
    out = np.zeros(len(on))
    for start in range(0, len(where), 2000):
        near = np.argmin(np.linalg.norm(
            where[start:start + 2000, None] - x[on][None], axis=2), axis=1)
        np.add.at(out, near, length[start:start + 2000])
    return out / out.sum()


def _held(m, job) -> Tuple[Dict[int, List[np.ndarray]], List[np.ndarray]]:
    """The directions each node is held in, and each support's nodes."""
    x = m["x"]
    ways: Dict[int, List[np.ndarray]] = {}
    nodes = []
    for item in job["constraints"]:
        kind = item["kind"]
        picked = np.zeros(len(x), bool)
        if item.get("faces"):
            skin = Skin(m, item["faces"])
            picked[np.unique(skin.tris)] = True
        picked |= _near_line(m, item, job["size"])
        on = np.where(picked)[0]
        if not len(on):
            raise CannotSolve("%s holds nothing in the mesh" % item["name"])
        nodes.append(on)
        if kind == "fixed":
            for n in on:
                ways.setdefault(n, []).extend(np.eye(3))
        elif kind == "frictionless":
            normal = np.zeros((len(x), 3))
            for share, area, way, _w in skin.spots:
                for k in range(6):
                    np.add.at(normal, skin.tris[:, k], way * area[:, None])
            for face in item["faces"]:
                # a face at a time, so where two meet both hold
                one = Skin(m, [face])
                normal[:] = 0
                for share, area, way, _w in one.spots:
                    for k in range(6):
                        np.add.at(normal, one.tris[:, k],
                                  way * area[:, None])
                for n in np.unique(one.tris):
                    v = normal[n]
                    ways.setdefault(n, []).append(v / np.linalg.norm(v))
        elif kind == "pin":
            axis = np.array(item["axis"], float)
            axis /= np.linalg.norm(axis)
            centre = np.array(item["centre"], float)
            for n in on:
                out = x[n] - centre
                out = out - (out @ axis) * axis
                if item.get("radial", True):
                    ways.setdefault(n, []).append(
                        out / max(np.linalg.norm(out), 1e-30))
                if item.get("axial", True):
                    ways.setdefault(n, []).append(axis)
                if item.get("tangential", False):
                    ways.setdefault(n, []).append(
                        np.cross(axis, out / max(np.linalg.norm(out),
                                                 1e-30)))
        elif kind == "directions":
            for n in on:
                ways.setdefault(n, []).extend(
                    np.array(w, float) / np.linalg.norm(w)
                    for w in item["ways"])
        else:
            raise CannotSolve("no support of the kind %r" % kind)
    return ways, nodes


def _free(x, ways):
    """The unknowns: for every node the directions it may move in, as the
    columns of a sparse matrix from them to displacements."""
    import scipy.sparse as sp

    free_all = np.ones(len(x), bool)
    rows, cols, vals = [], [], []
    held = {}
    for n, some in ways.items():
        free_all[n] = False
        _u, s, vt = np.linalg.svd(np.array(some))
        rank = int((s > 1e-6 * max(s[0], 1e-30)).sum())
        held[n] = vt[rank:]
    loose = np.where(free_all)[0]
    dof = (3 * loose[:, None] + np.arange(3)).ravel()
    rows.append(dof)
    cols.append(np.arange(len(dof)))
    vals.append(np.ones(len(dof)))
    at = len(dof)
    for n, basis in held.items():
        for way in basis:
            rows.append(3 * n + np.arange(3))
            cols.append(np.full(3, at))
            vals.append(way)
            at += 1
    return sp.csr_matrix((np.concatenate(vals), (
        np.concatenate(rows), np.concatenate(cols))), shape=(3 * len(x), at))


def _rigid(x) -> np.ndarray:
    """Moving along and turning about each axis, as displacements."""
    r = np.zeros((3 * len(x), 6))
    r[0::3, 0] = r[1::3, 1] = r[2::3, 2] = 1.0
    c = x - x.mean(0)
    c = c / max(np.abs(c).max(), 1e-30)
    r[1::3, 3], r[2::3, 3] = -c[:, 2], c[:, 1]
    r[0::3, 4], r[2::3, 4] = c[:, 2], -c[:, 0]
    r[0::3, 5], r[1::3, 5] = -c[:, 1], c[:, 0]
    return r


MOVES = ("slide along X", "slide along Y", "slide along Z",
         "turn about X", "turn about Y", "turn about Z")


def _check_held(m, ways, job) -> None:
    """Every piece that hangs together has to be held against sliding and
    turning; say which are not, and how they get away."""
    import scipy.sparse as sp
    from scipy.sparse.csgraph import connected_components

    x, tets = m["x"], m["tets"]
    a = np.repeat(tets[:, :1], 9, 1).ravel()
    graph = sp.coo_matrix((np.ones(len(a)), (a, tets[:, 1:].ravel())),
                          shape=(len(x), len(x)))
    count, piece = connected_components(graph, directed=False)
    said = []
    for p in range(count):
        mine = np.where(piece == p)[0]
        rigid = _rigid(x[mine])
        rows = []
        for at, n in enumerate(mine):
            for way in ways.get(n, ()):
                rows.append(way @ rigid[3 * at:3 * at + 3])
        if rows:
            # six rows say as much as the thousands of a big face
            few = np.linalg.qr(np.concatenate(
                [np.array(rows), np.zeros((6, 6))]), mode="r")
            _u, s, vt = np.linalg.svd(few)
            rank = int((s > 1e-5 * s[0]).sum())
            loose = vt[rank:]
        else:
            loose = np.eye(6)
        if not len(loose):
            continue
        ways_out = [MOVES[k] for k in range(6)
                    if np.linalg.norm(loose[:, k]) > 0.5]
        bodies = sorted({int(b) for b in m["body"][piece[tets[:, 0]] == p]})
        names = [job["bodies"][b]["name"] for b in bodies]
        said.append("%s can still %s" % (
            ", ".join(names[:3]) + (" and %d more" % (len(names) - 3)
                                    if len(names) > 3 else ""),
            " and ".join(ways_out) or "move"))
    if said:
        raise CannotSolve("not held: " + "; ".join(said[:4])
                          + ". Add a support, or see that the parts touch")


# ------------------------------------------------------------------- solving


def _stiffness(m, job):
    import scipy.sparse as sp

    x, tets, body = m["x"], m["tets"], m["body"]
    laws = np.array([_elastic(b["e"], b["nu"]) for b in job["bodies"]])
    n = 3 * len(x)
    total = sp.csr_matrix((n, n))
    for start in range(0, len(tets), CHUNK):
        some = tets[start:start + CHUNK]
        law = laws[body[start:start + CHUNK]]
        k = 0
        for at in GAUSS:
            b, det = _strain(x, some, at)
            db = np.einsum("ekl,elj->ekj", law, b)
            k = k + np.einsum("eki,ekj,e->eij", b, db, det / 24.0,
                              optimize=True)
        dof = (3 * some[:, :, None] + np.arange(3)).reshape(len(some), 30)
        total = total + sp.csr_matrix(
            (k.ravel(), (np.repeat(dof, 30, 1).ravel(),
                         np.tile(dof, (1, 30)).ravel())), shape=(n, n))
    return total


def _grids(a, rigid):
    """Coarser and coarser copies of the mesh, which make the balance of a
    big one quick to find.  Weighed row by row: PyAMG's own way guesses at
    a number from a random start, and stalls when the guess is poor.  Its
    usual last step takes ten seconds for what splu does in none."""
    import pyamg
    return pyamg.smoothed_aggregation_solver(
        a, B=rigid, max_coarse=500, coarse_solver="splu",
        smooth=("jacobi", {"weighting": "local"}),
        strength=("symmetric", {"theta": 0.0}))


# past this many unknowns taking the balance apart may not fit in memory
APART = 400000


def _turner(a, rigid, turns: int = 150, near: float = 1e-8):
    """What finds the balance for one push after another.  Turn by turn, as
    a thick part settles in thirty; a thin plate hardly settles at all that
    way, and is quick to take apart in one go, being thin.  Which of the
    two is settled by the first push and kept: a search for shapes loses
    some when what answers it changes halfway."""
    import scipy.sparse.linalg as sl
    ml, held, good = _grids(a, rigid), [], []

    def turn(f):
        f = np.ravel(f)
        size = max(float(np.linalg.norm(f)), 1e-300)
        if not held:
            u = ml.solve(f, tol=1e-9, accel="cg", maxiter=turns)
            if good or np.linalg.norm(a @ u - f) <= near * size:
                good.append(1)
                return u
            if len(f) <= APART:
                try:
                    held.append(sl.splu(
                        a.tocsc(), permc_spec="MMD_AT_PLUS_A",
                        diag_pivot_thresh=0.0,
                        options={"SymmetricMode": True}).solve)
                except (MemoryError, RuntimeError):
                    pass
            if not held:
                # again from where it got to: one long run falls apart
                for _again in range(9):
                    u = ml.solve(f, x0=u, tol=1e-9, accel="cg",
                                 maxiter=turns)
                    if np.linalg.norm(a @ u - f) <= max(near, 1e-6) * size:
                        break
                return u
        u = held[0](f)
        return u + held[0](f - a @ u)
    return turn


def _solve(a, f, rigid) -> Tuple[np.ndarray, float]:
    """The displacements, and how far from exact the balance is left."""
    import scipy.sparse.linalg as sl

    size = float(np.linalg.norm(f))
    if size == 0:
        return np.zeros(len(f)), 0.0
    if len(f) < 9000:
        u = sl.spsolve(a.tocsc(), f)
    else:
        u = _turner(a, rigid)(f)
    left = float(np.linalg.norm(a @ u - f)) / size
    if not np.isfinite(u).all() or left > 1e-4:
        raise CannotSolve("no balance was found: something is barely held, "
                          "or a part is far thinner than the mesh")
    return u, left


def _mises(s) -> np.ndarray:
    a, b, c, xy, yz, zx = s.T
    return np.sqrt(0.5 * ((a - b) ** 2 + (b - c) ** 2 + (c - a) ** 2)
                   + 3 * (xy ** 2 + yz ** 2 + zx ** 2))


def _stresses(m, job, u, own=None):
    """Stress at the nodes, averaged within each body, and how far the
    elements disagree with that average: the usual guess at the error.
    ``own``: strain of each element that is no stretching, as a tightened
    bolt has it; or, given (elements, 4, 6), the stresses themselves."""
    x, tets, body = m["x"], m["tets"], m["body"]
    laws = np.array([_elastic(b["e"], b["nu"]) for b in job["bodies"]])
    soft = np.linalg.inv(laws)
    dof = (3 * tets[:, :, None] + np.arange(3)).reshape(len(tets), 30)
    points = np.zeros((len(tets), 4, 6))
    dets = np.zeros((len(tets), 4))
    for start in range(0, len(tets), CHUNK):
        s = slice(start, start + CHUNK)
        for k, at in enumerate(GAUSS):
            b, det = _strain(x, tets[s], at)
            strain = np.einsum("eki,ei->ek", b, u[dof[s]])
            if own is not None and own.ndim == 2:
                strain = strain - own[s]
            points[s, k] = np.einsum("ekl,el->ek", laws[body[s]], strain)
            dets[s, k] = det / 24.0
    if own is not None and own.ndim == 3:
        points = own
    out_to = np.linalg.inv(np.array(GAUSS))
    corner = np.einsum("ik,ekj->eij", out_to, points)
    nodal = np.concatenate([corner] + [
        ((corner[:, i] + corner[:, j]) / 2)[:, None] for i, j in EDGES], 1)
    count = len(job["bodies"])
    stress = np.zeros((len(x), 6))
    mises = np.full(len(x), -1.0)
    off = whole = 0.0
    # a node of two bodies has a stress in each: the worse one is shown
    for b in range(count):
        mine = body == b
        if not mine.any():
            continue
        total, times = np.zeros((len(x), 6)), np.zeros(len(x))
        for k in range(10):
            np.add.at(total, tets[mine, k], nodal[mine, k])
            np.add.at(times, tets[mine, k], 1.0)
        on = times > 0
        mean = np.zeros_like(total)
        mean[on] = total[on] / times[on][:, None]
        own = _mises(mean)
        better = on & (own > mises)
        stress[better], mises[better] = mean[better], own[better]
        for k, at in enumerate(GAUSS):
            share = np.array([at[i] * (2 * at[i] - 1) for i in range(4)]
                             + [4 * at[i] * at[j] for i, j in EDGES])
            smooth = np.einsum("n,enk->ek", share, mean[tets[mine]])
            gap = points[mine, k] - smooth
            off += float(np.einsum("ei,ij,ej,e->", gap, soft[b], gap,
                                   dets[mine, k]))
            whole += float(np.einsum("ei,ij,ej,e->", smooth, soft[b], smooth,
                                     dets[mine, k]))
    error = float(np.sqrt(off / whole)) if whole > 0 else 0.0
    return stress, np.maximum(mises, 0.0), error


def run(folder: str, say=lambda text: None) -> Dict[str, Any]:
    with open(os.path.join(folder, "job.json"), encoding="utf-8") as fh:
        job = json.load(fh)
    if job.get("what") == "air":
        from . import airflow_solver
        return airflow_solver.run(folder, job, say)
    if job.get("what") in ("vibration", "buckling"):
        from . import modes
        return modes.solve(folder, job, say)
    if job.get("what") == "live":
        from . import live
        return live.serve(folder, job)
    if job.get("what") == "motion":
        from . import motion_solver
        return motion_solver.solve(folder, job, say)
    if job.get("what") == "heat":
        from . import heat
        return heat.solve(folder, job, say)
    if job.get("what") == "contact":
        from . import contact
        return contact.solve(folder, job, say)
    if job.get("what") == "drop":
        from . import impact
        return impact.solve(folder, job, say)
    if job.get("what") == "permanent":
        from . import yielding
        return yielding.solve(folder, job, say)
    if job.get("what") == "shape":
        from . import lighten
        return lighten.solve(folder, job, say)
    started = time.time()
    say("Meshing")
    m = make_mesh(folder, job)
    _outward(m)
    x = m["x"]
    say("Checking supports")
    ways, support_nodes = _held(m, job)
    _check_held(m, ways, job)
    f, notes = _forces(m, job)
    if not np.abs(f).max() > 0:
        raise CannotSolve("nothing pushes on it: add a load")
    say("Solving %d elements" % len(m["tets"]))
    k = _stiffness(m, job)
    p = _free(x, ways)
    a = (p.T @ k @ p).tocsr()
    a.sort_indices()
    free, left = _solve(a, p.T @ f.ravel(), p.T @ _rigid(x))
    u = p @ free
    say("Stresses")
    pull = (k @ u - f.ravel()).reshape(-1, 3)
    return tell(folder, job, m, u, f, pull, support_nodes, notes, left,
                started)


def tell(folder: str, job: Dict[str, Any], m, u, f, pull, support_nodes,
         notes: List[str], left: float, started: float, own=None,
         **more) -> Dict[str, Any]:
    """The answer written down: ``pull`` is what the supports hold with,
    ``more`` whatever else there is to say of each node."""
    x = m["x"]
    stress, mises, error = _stresses(m, job, u, own)
    held = np.zeros(len(x), bool)
    reactions = []
    taken = np.zeros(len(x), bool)
    for item, on in zip(job["constraints"], support_nodes):
        # a node of two supports counts for the first
        mine = on[~taken[on]]
        taken[on] = held[on] = True
        reactions.append({"name": item["name"],
                          "force": pull[mine].sum(0).tolist()})
    # the edge of a support or of a point load is where a peak is not to be
    # believed: the highest stress a little away from them is given as well
    near = held.copy()
    for load in job["loads"]:
        if not load.get("faces"):
            near |= _near_line(m, load, job["size"])
    touching = near[m["tets"]].any(1)
    away = np.ones(len(x), bool)
    away[np.unique(m["tets"][touching])] = False
    moved = np.linalg.norm(u.reshape(-1, 3), axis=1)
    peak = int(mises.argmax())
    summary: Dict[str, Any] = {
        "nodes": len(x), "elements": len(m["tets"]),
        "seconds": round(time.time() - started, 2),
        "max_stress": float(mises[peak]), "max_stress_at": x[peak].tolist(),
        "peak_at_support": bool(near[peak]),
        "max_displacement": float(moved.max()),
        "max_displacement_at": x[int(moved.argmax())].tolist(),
        "applied": f.sum(0).tolist(), "weight": job.get("weight", 0.0),
        "reactions": reactions, "unbalanced": left, "error": error,
        "loads": [{"name": o["name"], "force": o["applied"]}
                  for o in job["loads"]],
        "notes": notes}
    if away.any():
        best = int(np.where(away, mises, -1).argmax())
        summary["max_stress_away"] = float(mises[best])
        summary["max_stress_away_at"] = x[best].tolist()
    bodies = []
    for b, held_by in enumerate(job["bodies"]):
        mine = np.unique(m["tets"][m["body"] == b])
        if not len(mine):
            continue
        top = int(mine[mises[mine].argmax()])
        strength = float(held_by.get("yield") or 0.0)
        bodies.append({
            "name": held_by["name"], "material": held_by["material"],
            "max_stress": float(mises[top]), "at": x[top].tolist(),
            "yield": strength, "safety": (
                float(strength / mises[top]) if strength > 0
                and mises[top] > 0 else None)})
    summary["bodies"] = bodies
    node_body = np.zeros(len(x), int)
    node_body[m["tets"]] = m["body"][:, None]
    np.savez_compressed(
        os.path.join(folder, "result.npz"), x=x.astype(np.float32),
        u=u.reshape(-1, 3).astype(np.float32),
        stress=stress.astype(np.float32), mises=mises.astype(np.float32),
        tris=m["tris"].astype(np.int32), outer=m["outer"], face=m["face"].astype(np.int32),
        body=node_body.astype(np.int32), away=away, **more)
    return summary


def main(argv: List[str]) -> int:
    folder = argv[0]

    def say(text: str) -> None:
        print("STEP " + text, flush=True)
    try:
        REMARKS.clear()
        out = {"ok": True, **run(folder, say)}
        if REMARKS and isinstance(out.get("notes"), list):
            out["notes"] = out["notes"] + REMARKS
    except CannotSolve as exc:
        out = {"ok": False, "why": str(exc)}
    except MemoryError:
        out = {"ok": False, "why": "this needs more memory than there is: "
                                   "use a coarser mesh"}
    except Exception as exc:                            # noqa: BLE001
        out = {"ok": False, "why": "%s: %s" % (type(exc).__name__, exc)}
    with open(os.path.join(folder, "result.json"), "w",
              encoding="utf-8") as fh:
        json.dump(out, fh)
    return 0 if out["ok"] else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
