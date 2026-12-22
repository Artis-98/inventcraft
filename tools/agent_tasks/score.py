"""What an agent left in a folder, scored out of 100 with no one looking.

A part: does it open and build (10), is it the right shape (50, by how much
of the two solids is shared, whichever way it was turned), is it one sound
solid (10), is it a tree of features with the parameter asked for (10), and
does changing that parameter give the right part again (20).
"""
from __future__ import annotations

import glob
import itertools
import os
import re
from typing import Any, Dict, List

from inventcraft.bridge.host import InProcessHost
from inventcraft.core import kernel

EXT = {"part": ".icpart", "assembly": ".icasm", "drawing": ".icdraw"}


def _turns():
    """The 24 ways to turn a part square to the axes."""
    import numpy as np
    out = []
    for order in itertools.permutations(range(3)):
        for signs in itertools.product((1, -1), repeat=3):
            m = np.zeros((3, 3))
            for row, (col, sign) in enumerate(zip(order, signs)):
                m[row, col] = sign
            if np.linalg.det(m) > 0:
                out.append(m)
    return out


def _turned(shape, m):
    from OCP.BRepBuilderAPI import BRepBuilderAPI_Transform
    from OCP.gp import gp_Trsf
    t = gp_Trsf()
    t.SetValues(*[float(v) for row in m for v in (*row, 0.0)])
    return BRepBuilderAPI_Transform(shape, t, True).Shape()


def _box(shape):
    b = kernel.bounding_box(shape)
    return [b[i + 3] - b[i] for i in range(3)], [
        (b[i + 3] + b[i]) / 2 for i in range(3)]


def likeness(shape, right) -> float:
    """Shared volume over all volume, the best of the 24 ways round."""
    want, middle = _box(right)
    vr, vs = kernel.volume(right), kernel.volume(shape)
    if vs <= 0:
        return 0.0
    tries = []
    for m in _turns():
        size, _c = _box(_turned(shape, m))
        tries.append((sum(abs(a - b) for a, b in zip(size, want)),
                      len(tries), m))
    tries.sort(key=lambda t: t[:2])
    # those that fill the same box; when none does, the nearest few
    fit = [t for t in tries if t[0] < 0.02 * sum(want)] or tries[:4]
    best = 0.0
    for _gap, _n, m in fit:
        s = _turned(shape, m)
        _size, c = _box(s)
        s = kernel.translate(s, [a - b for a, b in zip(middle, c)])
        try:
            shared = kernel.volume(kernel.boolean(s, right, "intersect"))
        except kernel.KernelError:
            shared = 0.0
        best = max(best, shared / max(vr + vs - shared, 1e-9))
        if best > 0.9995:
            break
    return min(best, 1.0)


def _points(alike: float) -> float:
    """Nothing for a box of the right size: half shared is where it
    starts, and only the exact shape gets it all."""
    if alike > 0.9985:
        return 1.0
    return 0.9 * max(0.0, (alike - 0.6) / 0.4)


def find_file(folder: str, task) -> str:
    ext = EXT[task.kind]
    named = os.path.join(folder, task.id + ext)
    if os.path.isfile(named):
        return named
    found = glob.glob(os.path.join(glob.escape(folder), "**", "*" + ext),
                      recursive=True)
    return max(found, key=os.path.getmtime) if found else ""


def score(task, folder: str) -> Dict[str, Any]:
    rows: List[Dict[str, Any]] = []

    def give(name, most, share, note=""):
        share = float(min(max(share, 0.0), 1.0))
        rows.append({"check": name, "most": most,
                     "points": round(most * share, 1), "note": note})
    path = find_file(folder, task)
    if not path:
        give("a file to look at", 100, 0, "no %s in the folder"
             % EXT[task.kind])
    else:
        try:
            {"part": _part, "assembly": _assembly,
             "drawing": _drawing}[task.kind](task, path, give)
        except Exception as exc:                        # noqa: BLE001
            give("could be read to the end", 0, 0, "%s: %s" % (
                type(exc).__name__, exc))
    total = round(sum(r["points"] for r in rows), 1)
    return {"task": task.id, "level": task.level, "score": total,
            "file": path, "checks": rows}


def _part(task, path, give):
    host = InProcessHost()
    doc = host.call("open_document", {"path": path})["doc"]
    d = host.workspace.get(doc).document
    d.rebuild()
    errors = list(d.last_report.errors)
    give("opens and builds", 10, 0 if errors else 1, "; ".join(
        str(e) for e in errors[:2]))
    if d.shape is None:
        give("the right shape", 50, 0, "there is no solid")
        return
    alike = likeness(d.shape, task.shape())
    give("the right shape", 50, _points(alike), "%.1f %% shared"
         % (100 * alike))
    solids = len(kernel.solids(d.shape))
    give("one sound solid", 10, solids == 1 and kernel.is_valid(d.shape),
         "" if solids == 1 else "%d solids" % solids)
    if task.turn is None:
        return
    name, value = task.turn
    kinds = [f.type_name for f in d.features]
    dumb = [k for k in kinds if k in ("import", "stored_body", "code")]
    known = {n.lower(): n for n in d.params.names()}
    give("a tree with the parameter", 10,
         (0.5 if len(kinds) > 1 and not dumb else 0)
         + (0.5 if name.lower() in known else 0),
         ("made of %s" % ", ".join(dumb) if dumb else "")
         + ("" if name.lower() in known else " no parameter %s" % name))
    if name.lower() not in known:
        give("follows a change", 20, 0, "nothing to change")
        return
    d.params.set_expression(known[name.lower()], str(value))
    d.rebuild()
    if d.last_report.errors or d.shape is None:
        give("follows a change", 20, 0, "%s = %g breaks it: %s" % (
            name, value, "; ".join(str(e) for e in list(
                d.last_report.errors)[:2])))
        return
    after = likeness(d.shape, task.shape(**{name: value}))
    give("follows a change", 20, _points(after), "%s = %g: %.1f %% shared"
         % (name, value, 100 * after))


def _assembly(task, path, give):
    host = InProcessHost()
    doc = host.call("open_document", {"path": path})["doc"]
    d = host.workspace.get(doc).document
    got = host.call("assembly_check", {"doc": doc})
    count = got["components"]
    give("every part placed", 20, count == task.needs["components"],
         "%d components" % count)
    shapes = [o.placed() for o in d.occurrences]
    shapes = [s for s in shapes if s is not None]
    alike = 0.0
    if shapes:
        whole = shapes[0]
        for s in shapes[1:]:
            whole = kernel.boolean(whole, s, "join")
        alike = likeness(whole, task.shape())
    give("the right shape, put together", 40, _points(alike),
         "%.1f %% shared" % (100 * alike))
    inter = got.get("interference") or {}
    pairs = inter.get("pairs") or inter.get("clashes") or []
    give("nothing overlaps", 20, not pairs, "%d overlap(s)" % len(pairs)
         if pairs else "")
    free = got["dof"]
    # fixing every part where it stands is not holding them together
    fixed = sum(1 for o in d.occurrences if o.grounded)
    give("held by its constraints", 20, not got["failed"] and fixed <= 1
         and free <= task.needs["free"], "%d freedom(s) left" % free
         + (", %d fixed in place" % fixed if fixed > 1 else "")
         + (", %d constraint(s) fail" % len(got["failed"])
            if got["failed"] else ""))


def _drawing(task, path, give):
    from inventcraft.bridge import drawing_ops
    host = InProcessHost()
    doc = host.call("open_document", {"path": path})["doc"]
    d = host.workspace.get(doc).document
    views = [v for sh in d.sheets for v in sh.views]
    give("views", 25, len(views) / task.needs["views"], "%d view(s)"
         % len(views))
    values = []
    for sh in d.sheets:
        for n in sh.annotations:
            info = drawing_ops._note_info(d, sh, n)
            if isinstance(info.get("value"), (int, float)):
                values.append(info["value"])
            elif info.get("text"):
                # a hole note: its diameters, not its count
                values += [float(v) for v in re.findall(
                    "[\u2300\u00d8]\\s*(\\d+(?:\\.\\d+)?)",
                    str(info["text"]))]
    missing = [s for s in task.needs["sizes"] if not any(
        abs(v - s) < 0.01 or abs(v - s / 2) < 0.01 and s == 6
        for v in values)]
    want = len(task.needs["sizes"])
    give("the sizes to make it by", 45, (want - len(missing)) / want,
         "missing %s" % ", ".join("%g" % m for m in missing)
         if missing else "")
    beside = glob.glob(os.path.join(glob.escape(os.path.dirname(path)),
                                    "*.icpart"))
    alike = 0.0
    if beside:
        other = InProcessHost()
        part = other.call("open_document", {"path": beside[0]})["doc"]
        shape = other.workspace.get(part).document.shape
        alike = likeness(shape, task.shape()) if shape is not None else 0
    give("of the right part", 30, _points(alike), "%.1f %% shared"
         % (100 * alike) if beside else "no part beside the drawing")
