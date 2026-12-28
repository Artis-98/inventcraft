"""Checking an assembly: does it go together, does it move, will it hold.

* ``clearance``: the least gap between parts, every pair under a
  threshold, and how far one can move along an axis before it touches.
* ``sweep``: a constraint driven through its range, every clash on the
  way, and the least clearance of what moves.
* ``play``: what each part can still do (slide along, turn about) and the
  slack in its fits.
* ``order``: the order the parts go in, and which cannot go in once the
  ones before them are there.
* ``tool_access``: room above every screw head for the key or driver.
* ``fasteners``: thread engagement, washers, room round the head, holes
  that are too tight.
* ``tip_over``: centre of gravity, what it stands on and how far it
  tilts before it falls.
* ``thermal``: printed plastic too close to what gets hot.

Every check answers a list of ``Finding`` and lines to show; nothing here
changes the assembly.
"""

from __future__ import annotations

import math
import os
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np

from . import kernel
from .constraints3d import (
    BALL, INSERT, JOINTS, MATE, rotation_matrix)

Vec = Tuple[float, float, float]
FAR = 1e9


@dataclass
class Finding:
    level: str                  # "fault", "warning", "note", "ok"
    text: str
    components: List[str] = field(default_factory=list)
    at: Optional[Vec] = None
    value: Optional[float] = None

    def to_dict(self) -> Dict[str, Any]:
        out = {"level": self.level, "text": self.text,
               "components": list(self.components)}
        if self.at is not None:
            out["at"] = [round(float(c), 3) for c in self.at]
        if self.value is not None:
            out["value"] = round(float(self.value), 4)
        return out


@dataclass
class Report:
    kind: str
    findings: List[Finding] = field(default_factory=list)
    data: Dict[str, Any] = field(default_factory=dict)

    def add(self, level: str, text: str, components=(), at=None,
            value=None) -> Finding:
        f = Finding(level, text, list(components), at, value)
        self.findings.append(f)
        return f

    @property
    def faults(self) -> List[Finding]:
        return [f for f in self.findings if f.level == "fault"]

    def lines(self) -> List[str]:
        mark = {"fault": "x ", "warning": "! ", "note": "  ", "ok": "ok "}
        return [mark.get(f.level, "") + f.text for f in self.findings] \
            or ["Nothing to report."]

    def to_dict(self) -> Dict[str, Any]:
        out = {"kind": self.kind,
               "findings": [f.to_dict() for f in self.findings],
               "faults": len(self.faults)}
        for k, v in self.data.items():
            out[k] = v
        return out


# ---------------------------------------------------------------- helpers

def _unit(v) -> np.ndarray:
    v = np.asarray(v, dtype=float)
    n = float(np.linalg.norm(v))
    return v / n if n > 1e-12 else v


def axis_vector(axis: Any) -> np.ndarray:
    """"+X", "-z", "x" or [x, y, z]."""
    if isinstance(axis, str):
        text = axis.strip().upper()
        sign = -1.0 if text.startswith("-") else 1.0
        key = text.lstrip("+-")
        base = {"X": (1, 0, 0), "Y": (0, 1, 0), "Z": (0, 0, 1)}.get(key)
        if base is None:
            raise ValueError("an axis is X, Y, Z or [x, y, z], not %r" % axis)
        return sign * np.asarray(base, float)
    return _unit(axis)


def bodies(doc, ids: Optional[Sequence[int]] = None, welds: bool = False
           ) -> List[Tuple[Any, Any]]:
    """(occurrence, placed shape) of what is there and shown; ``welds``
    takes the beads in, which weigh and are never in the way."""
    out = []
    for o in doc.active():
        if o.shape is None or not o.visible or o.reference \
                or (o.weld and not welds):
            continue
        if ids is not None and o.id not in ids:
            continue
        placed = o.placed()
        if placed is not None:
            out.append((o, placed))
    return out


def _box_gap(a, b) -> float:
    gaps = [max(a[k] - b[k + 3], b[k] - a[k + 3], 0.0) for k in range(3)]
    return math.sqrt(sum(g * g for g in gaps))


def _closest(a, b):
    from OCP.BRepExtrema import BRepExtrema_DistShapeShape
    try:
        probe = BRepExtrema_DistShapeShape(a, b)
        if probe.IsDone() and probe.NbSolution():
            pa, pb = probe.PointOnShape1(1), probe.PointOnShape2(1)
            return probe.Value(), (pa.X(), pa.Y(), pa.Z()), \
                (pb.X(), pb.Y(), pb.Z())
    except Exception:                                   # noqa: BLE001
        pass
    return None


def _points(shape, count: int = 300) -> np.ndarray:
    from .inspection import samples
    return samples(shape, count)


class _Solid:
    """What asking many things of one placed solid needs, each worked out
    once and only when wanted."""

    def __init__(self, shape) -> None:
        self.shape = shape
        self.box = np.array(kernel.bounding_box(shape), float)
        self._points: Dict[int, np.ndarray] = {}
        self._inside = None

    def points(self, count: int) -> np.ndarray:
        if count not in self._points:
            self._points[count] = np.asarray(_points(self.shape, count),
                                             float).reshape(-1, 3)
        return self._points[count]

    def inside(self, p) -> bool:
        if self._inside is None:
            self._inside = kernel.inside_test(self.shape)
        return self._inside(tuple(p))

    def met_by(self, starts: np.ndarray, d: np.ndarray) -> np.ndarray:
        """Which of these rays go through its box at all."""
        near = np.zeros(len(starts))
        far = np.full(len(starts), np.inf)
        for k in range(3):
            lo, hi = self.box[k] - 1e-3, self.box[k + 3] + 1e-3
            if abs(d[k]) < 1e-12:
                out = (starts[:, k] < lo) | (starts[:, k] > hi)
                far[out] = -1.0
                continue
            a, b = (lo - starts[:, k]) / d[k], (hi - starts[:, k]) / d[k]
            near = np.maximum(near, np.minimum(a, b))
            far = np.minimum(far, np.maximum(a, b))
        return near <= far


def gap_along(moving, still, direction: Sequence[float],
              count: int = 300) -> float:
    """How far ``moving`` can go along ``direction`` before it touches
    ``still``; FAR when it never does.  Either may be a _Solid, kept by
    whoever asks about the same parts again and again."""
    d = _unit(direction)
    moving = moving if isinstance(moving, _Solid) else _Solid(moving)
    still = still if isinstance(still, _Solid) else _Solid(still)
    for k in range(3):
        # beside each other all the way, or already past
        if (d[k] <= 1e-9 and still.box[k] > moving.box[k + 3] + 0.1) or \
                (d[k] >= -1e-9 and still.box[k + 3] < moving.box[k] - 0.1):
            return FAR
    met = []
    back = 0.01
    for one, other, way in ((moving, still, d), (still, moving, -d)):
        points = one.points(count)
        starts = points - way * back
        for i in np.flatnonzero(other.met_by(starts, way)):
            hits = [h - back for h in kernel.ray_hits(
                other.shape, tuple(starts[i]), tuple(way)) if h >= 0.0]
            # a point already in the other part (a thread in its tapped
            # hole) says nothing about the way out
            if not hits or other.inside(points[i]):
                continue
            if kernel.distance_to_point(other.shape, tuple(
                    points[i])) < 1e-3 and not other.inside(
                        points[i] + 0.02 * way):
                continue                # slides along a face they share
            met.append(max(hits[0], 0.0))
    if not met:
        return FAR
    # A ray that runs along a face the two share meets its edge and stops
    # nothing: a block sliding on a plate is not blocked by the plate. Told
    # apart by going a little further and looking for shared material
    met.sort()
    before, tries = None, 0
    for i, g in enumerate(met):
        if i and g - met[i - 1] < 1e-3 and tries:
            continue
        if tries >= 8:
            return g
        tries += 1
        if before is None:
            before = _shared(moving.shape, still.shape)
        ahead = kernel.translate(moving.shape, tuple(
            float(c) for c in d * (g + 0.05)))
        if _shared(ahead, still.shape) > before + 1e-6:
            return g
    return FAR


def _shared(a, b) -> float:
    try:
        return kernel.overlap(a, b)[1]
    except Exception:                                   # noqa: BLE001
        return 0.0


# ---------------------------------------------------- 93: interference

def interference(doc, min_volume: float = 0.01, allow=None,
                 budget: float = 60.0) -> Report:
    """Which parts share volume, and how much (the agent's check)."""
    from ..bridge import ops as _ops                    # noqa: F401
    from ..bridge.assembly_ops import find_interference
    found = find_interference(doc, min_volume=min_volume, allow=allow,
                              budget=budget)
    report = Report("interference", data={
        "complete": bool(found.get("complete", True))})
    # a screw's thread in its tapped hole overlaps by its thread's depth
    # all the way down: meant, and said so rather than counted
    for text in (found.get("threads") or {}).get("pairs", []):
        report.add("note", "%s: a thread in its tapped hole" % text,
                   text.split(" / "))
    for p in found.get("pairs", []):
        report.add("fault", "%s and %s overlap by %s mm3" % (
            p["a"], p["b"], p["volume_mm3"]), [p["a"], p["b"]],
            tuple(p.get("at") or (0, 0, 0)), p["volume_mm3"])
    for p in found.get("expected", []):
        report.add("note", "%s and %s overlap, as allowed" % (p["a"], p["b"]),
                   [p["a"], p["b"]], tuple(p.get("at") or (0, 0, 0)))
    if not report.faults:
        report.add("ok", "No two parts overlap%s." % (
            " but for threads" if report.findings else ""))
    report.data["pairs"] = found.get("pairs", [])
    return report


# -------------------------------------------------------- 94: clearance

def clearance(doc, threshold: float = 1.0,
              ids: Optional[Sequence[int]] = None,
              axis: Any = None, budget: float = 60.0,
              start: int = 0) -> Report:
    """Every pair closer than ``threshold`` (touching ones apart), or with
    ``axis`` how far each picked part can move along it before it meets
    another."""
    report = Report("clearance")
    live = bodies(doc)
    if axis is not None:
        d = axis_vector(axis)
        live = [(o, _Solid(s)) for o, s in live]
        moving = [(o, s) for o, s in live if ids is None or o.id in ids]
        for o, s in moving:
            best, by = FAR, None
            for other, t in live:
                if other.id == o.id:
                    continue
                g = gap_along(s, t, d)
                if g < best:
                    best, by = g, other
            if by is None:
                report.add("note", "%s can move along %s freely" % (
                    o.label, _axis_name(d)), [o.label])
            else:
                report.add("warning" if best < threshold else "note",
                           "%s can move %.3f mm along %s, then meets %s"
                           % (o.label, best, _axis_name(d), by.label),
                           [o.label, by.label], value=best)
        return report
    boxes = {o.id: kernel.bounding_box(s) for o, s in live}
    # the pairs whose boxes come that close, in a fixed order, measured
    # until ``budget`` seconds are gone: a whole machine has thousands,
    # and a check that runs out says where to go on from
    near = []
    for i, (oa, a) in enumerate(live):
        for ob, b in live[i + 1:]:
            if ids is not None and oa.id not in ids and ob.id not in ids:
                continue
            if _box_gap(boxes[oa.id], boxes[ob.id]) > threshold:
                continue
            near.append((oa, a, ob, b))
    import time as _time
    began = _time.perf_counter()
    pairs = []
    at = max(0, int(start or 0))
    while at < len(near):
        if at > start and budget and _time.perf_counter() - began > budget:
            break
        oa, a, ob, b = near[at]
        at += 1
        got = _closest(a, b)
        if got is None or got[0] > threshold:
            continue
        pairs.append((got[0], oa, ob, got))
    pairs.sort(key=lambda p: p[0])
    report.data["complete"] = at >= len(near)
    report.data["pairs_checked"] = at
    report.data["pairs"] = len(near)
    if at < len(near):
        report.data["next_start"] = at
        report.add("warning", "Checked %d of %d close pairs in the time "
                   "given; run it again to go on from there" % (at,
                                                               len(near)))
    touching = 0
    for gap, oa, ob, got in pairs:
        middle = tuple((got[1][k] + got[2][k]) / 2 for k in range(3))
        if gap < 1e-4:
            touching += 1
            report.add("note", "%s touches %s" % (oa.label, ob.label),
                       [oa.label, ob.label], middle, 0.0)
        else:
            report.add("warning", "%s is %.3f mm from %s" % (
                oa.label, gap, ob.label), [oa.label, ob.label], middle, gap)
    if not pairs:
        report.add("ok", "No two parts are closer than %g mm." % threshold)
    report.data.update({"threshold": threshold, "touching": touching,
                        "close": len(pairs) - touching})
    return report


def _axis_name(d: np.ndarray) -> str:
    for name, v in (("+X", (1, 0, 0)), ("-X", (-1, 0, 0)),
                    ("+Y", (0, 1, 0)), ("-Y", (0, -1, 0)),
                    ("+Z", (0, 0, 1)), ("-Z", (0, 0, -1))):
        if np.dot(d, v) > 0.9999:
            return name
    return "(%.3g, %.3g, %.3g)" % tuple(d)


# ---------------------------------------------------- 95: motion sweep

def sweep(doc, constraint_id: int, start: float, end: float,
          steps: int = 20) -> Report:
    """Drive a constraint through its range: the clashes on the way (new
    ones, not those there at rest) and the least clearance of what
    moves."""
    from .asmtools import Inside, against, drive, pose, same_pose
    c = constraint_id if isinstance(constraint_id, Inside) \
        else doc.constraint(constraint_id)
    if c is None:
        raise ValueError("no constraint %s" % constraint_id)
    done = drive(doc, constraint_id, start, end, steps, collisions=True)
    report = Report("sweep", data={"constraint": c.name or str(c.id),
                                   "steps": len(done)})
    stuck = [st for st in done if st.unmet]
    if stuck:
        report.data["cannot_reach"] = [_g(st.value) for st in stuck]
        report.add("fault", "It cannot get to %s: %s does not go there"
                   % (", ".join(_g(st.value) for st in stuck[:6])
                      + (" and %d more" % (len(stuck) - 6)
                         if len(stuck) > 6 else ""), c.name),
                   list(stuck[0].unmet))
        done = [st for st in done if not st.unmet]
    if not done:
        return report
    first = done[0].placements
    moving = {oid for st in done for oid, p in st.placements.items()
              if oid in first and (
                  np.linalg.norm(np.subtract(p.position, first[oid].position))
                  > 1e-6 or np.linalg.norm(np.subtract(
                      p.rotation, first[oid].rotation)) > 1e-6)}
    moving |= {oid for st in done for oid, s in st.shapes.items()
               if s is not done[0].shapes.get(oid)}
    names = {o.id: o.label for o in doc.active()}
    at_rest = {(a, b) for a, b, _v in done[0].clashes}
    # what overlaps where it starts is not something it runs into, and is
    # not to be passed over either
    for a, b, v in done[0].clashes:
        report.add("fault", "%s and %s overlap already at %s, where it "
                   "starts (%.3g mm3)" % (a, b, _g(done[0].value), v),
                   [a, b], value=v)
    seen: Dict[Tuple[str, str], Dict[str, Any]] = {}
    for st in done:
        for a, b, v in st.clashes:
            if (a, b) in at_rest:
                continue
            got = seen.setdefault((a, b), {"from": st.value, "to": st.value,
                                           "most": v})
            got["to"] = st.value
            got["most"] = max(got["most"], v)
    for (a, b), got in seen.items():
        report.add("fault", "%s runs into %s from %s to %s (up to %.3g mm3)"
                   % (a, b, _g(got["from"]), _g(got["to"]), got["most"]),
                   [a, b], value=got["most"])
    report.data["moving"] = sorted(names.get(i, str(i)) for i in moving)
    # the least clearance of the moving parts over the sweep
    if moving and len(done) > 1:
        saved = {o.id: o.placement.copy() for o in doc.active()}
        bodies_now = {o.id: o.shape for o in doc.active()}
        least = (FAR, None, None, None)
        # two parts that have not moved against each other are as far
        # apart as they were, and two whose boxes are further apart than
        # the least so far cannot beat it
        poses: Dict[Tuple[int, int], Any] = {}
        try:
            for st in done:
                for o in doc.active():
                    if o.id in st.placements:
                        o.placement = st.placements[o.id].copy()
                    if o.id in st.shapes:
                        o.shape = st.shapes[o.id]
                live = bodies(doc)
                boxes = {o.id: kernel.bounding_box(b) for o, b in live}
                frames = {o.id: pose(o.placement) for o, _b in live}
                near = []
                for oa, a in live:
                    if oa.id not in moving:
                        continue
                    for ob, b in live:
                        if ob.id == oa.id or (ob.id in moving
                                              and ob.id < oa.id):
                            continue
                        gap = _box_gap(boxes[oa.id], boxes[ob.id])
                        if gap < least[0]:
                            near.append((gap, oa, a, ob, b))
                for gap, oa, a, ob, b in sorted(near, key=lambda n: n[0]):
                    if gap >= least[0]:
                        break
                    held = against(frames[oa.id], frames[ob.id])
                    was = poses.get((oa.id, ob.id))
                    if was and same_pose(was[0], held) \
                            and was[1] is oa.shape and was[2] is ob.shape:
                        continue
                    poses[(oa.id, ob.id)] = (held, oa.shape, ob.shape)
                    got = _closest(a, b)
                    if got is not None and 1e-4 < got[0] < least[0]:
                        least = (got[0], oa.label, ob.label, st.value)
        finally:
            for o in doc.active():
                if o.id in saved:
                    o.placement = saved[o.id]
                    o.shape = bodies_now[o.id]
        if least[1] is not None:
            report.data["least_clearance"] = least[0]
            report.add("note", "Least clearance %.3f mm, %s to %s at %s"
                       % (least[0], least[1], least[2], _g(least[3])),
                       [least[1], least[2]], value=least[0])
    if not seen:
        report.add("ok" if not at_rest else "note",
                   "Nothing%s runs into anything from %s to %s."
                   % (" else" if at_rest else "", _g(start), _g(end)))
    return report


def _g(v: float) -> str:
    """A length or angle in four figures, a rounding error as nought."""
    return "%.4g" % (v if abs(v) >= 5e-7 else 0.0)


# --------------------------------------------------------- 96: play

def _world_freedom(doc):
    """Per free component, the motions the constraints allow, in world
    terms: (translation basis, rotation basis, origin)."""
    from . import lstsq
    from .asm_work import fixed_placements
    from .assembly import AssemblyReport
    from .constraints3d import _rows, _turn, unlimited
    from .rigid import holds
    led = holds(doc)
    saved = {c.id: c.error for c in doc.constraints}
    resolved = doc._resolve_constraints(AssemblyReport())
    for c in doc.constraints:
        c.error = saved.get(c.id, c.error)
    placements = {o.id: o.placement.copy() for o in doc.active()
                  if o.shape is not None}
    # what holds on to the assembly's own planes and axes holds too
    fixed_placements(placements, resolved)
    free = [o.id for o in doc.active()
            if o.shape is not None and not o.grounded and not o.pattern
            and o.id not in led]
    index = {oid: i for i, oid in enumerate(free)}
    base = {oid: (np.asarray(p.position, float), p.matrix())
            for oid, p in placements.items()}
    live = [c for c in resolved
            if c.occ_a in placements and c.occ_b in placements]
    prepared = [(c, np.asarray(c.frame_a.origin, float),
                 np.asarray(c.frame_a.direction, float),
                 np.asarray(c.frame_b.origin, float),
                 np.asarray(c.frame_b.direction, float)) for c in live]

    def residuals(v: np.ndarray) -> np.ndarray:
        current = dict(base)
        for oid, i in index.items():
            p0, r0 = base[oid]
            current[oid] = (p0 + v[6 * i:6 * i + 3],
                            rotation_matrix(v[6 * i + 3:6 * i + 6]) @ r0)
        rows: List[float] = []
        for c, ao, ad, bo, bd in prepared:
            pa, ra = current[c.occ_a]
            pb, rb = current[c.occ_b]
            c = unlimited(c)
            rows.extend(_rows(c, ra @ ao + pa, ra @ ad, rb @ bo + pb,
                              rb @ bd, _turn(c, ra, rb)))
        return np.asarray(rows, float) if rows else np.zeros(0)

    out = {}
    x = np.zeros(6 * len(free))
    r0 = residuals(x)
    if r0.size == 0 or not free:
        for oid in free:
            out[oid] = (np.eye(3), np.eye(3), base[oid][0])
        return out
    J = lstsq.jacobian(residuals, x, r0)
    _u, s, vt = np.linalg.svd(J, full_matrices=True)
    rank = int(np.count_nonzero(s > float(s[0]) * 1e-6)) if s.size else 0
    null = vt[rank:].T
    for oid, i in index.items():
        block = null[6 * i:6 * i + 6, :]
        bt, br = block[:3], block[3:]
        rot = _basis(br)
        # translations: the combinations that do not turn it
        if br.shape[1]:
            _u2, s2, v2 = np.linalg.svd(br, full_matrices=True)
            k = int(np.count_nonzero(s2 > 1e-6))
            keep = v2[k:].T
            trans = _basis(bt @ keep) if keep.shape[1] else np.zeros((3, 0))
        else:
            trans = np.zeros((3, 0))
        out[oid] = (trans, rot, base[oid][0], bt, br)
    return out


def _basis(m: np.ndarray, tol: float = 1e-4) -> np.ndarray:
    if m.size == 0 or m.shape[1] == 0:
        return np.zeros((3, 0))
    u, s, _v = np.linalg.svd(m, full_matrices=False)
    return u[:, s > tol * max(1.0, float(s[0]) if s.size else 1.0)]


def _turn_axis(bt, br, axis, origin) -> Vec:
    """Where a turn about ``axis`` passes: from the motion that turns it,
    the point that stays still."""
    try:
        coeff, *_ = np.linalg.lstsq(br, axis, rcond=None)
        w = br @ coeff
        v = bt @ coeff
        n2 = float(np.dot(w, w))
        if n2 < 1e-12:
            return tuple(origin)
        c = np.asarray(origin) + np.cross(w, v) / n2
        return tuple(float(t) for t in c)
    except Exception:                                   # noqa: BLE001
        return tuple(origin)


def play(doc) -> Report:
    """What each part can still do, and the slack in its round fits: a
    5 mm pin in a 5.2 mm hole has 0.1 mm of radial play."""
    report = Report("play")
    names = {o.id: o.label for o in doc.active()}
    try:
        motions = _world_freedom(doc)
    except Exception as exc:                            # noqa: BLE001
        motions = {}
        report.add("warning", "The motions could not be worked out: %s" % exc)
    details = {}
    for oid, got in motions.items():
        trans, rot = got[0], got[1]
        words = []
        for k in range(trans.shape[1]):
            words.append("slides along %s" % _axis_name(_sign(trans[:, k])))
        for k in range(rot.shape[1]):
            axis = _sign(rot[:, k])
            through = _turn_axis(got[3], got[4], axis, got[2]) \
                if len(got) > 3 else tuple(got[2])
            words.append("turns about %s through (%s)" % (
                _axis_name(axis), ", ".join(_g(c) for c in through)))
        dof = trans.shape[1] + rot.shape[1]
        details[names.get(oid, str(oid))] = {"dof": dof, "motions": words}
        if dof == 0:
            continue
        report.add("note", "%s: %d free: %s" % (
            names.get(oid, str(oid)), dof, "; ".join(words)),
            [names.get(oid, str(oid))], value=dof)
    # the slack in round fits
    from .assembly import AssemblyReport
    saved = {c.id: c.error for c in doc.constraints}
    try:
        resolved = doc._resolve_constraints(AssemblyReport())
    finally:
        for c in doc.constraints:
            c.error = saved.get(c.id, c.error)
    for rc in resolved:
        ra, rb = rc.frame_a.radius, rc.frame_b.radius
        if not (ra > 0 and rb > 0):
            continue
        ka = _round_kind(doc.occurrence(rc.occ_a), rc.frame_a)
        kb = _round_kind(doc.occurrence(rc.occ_b), rc.frame_b)
        if {ka, kb} != {"bore", "shaft"}:
            continue                    # two holes lined up, not a fit
        slack = (ra - rb) if ka == "bore" else (rb - ra)
        a, b = names.get(rc.occ_a, "?"), names.get(rc.occ_b, "?")
        if slack < -1e-6:
            report.add("warning", "%s in %s: %.3f mm interference on the "
                       "radius, a press fit" % (a, b, -slack), [a, b],
                       value=slack)
            continue
        if slack < 1e-6:
            report.add("note", "%s in %s: line to line, %.3f mm, no play"
                       % (a, b, 2 * min(ra, rb)), [a, b], value=0.0)
            continue
        report.add("note", "%s in %s: %.3f mm radial play (%.3f on the "
                   "diameter)" % (a, b, slack, 2 * slack), [a, b],
                   value=slack)
    if not report.findings:
        report.add("ok", "Everything is held, with no play in its fits.")
    report.data["components"] = details
    return report


def _round_kind(occ, frame) -> str:
    """Whether a round frame is a hole (material outside its radius) or a
    shaft (material inside), tried on the part itself."""
    if occ is None or occ.shape is None or frame.radius <= 0:
        return ""
    o = np.asarray(frame.origin, float)
    d = _unit(frame.direction)
    u = _unit(np.cross(d, [1, 0, 0] if abs(d[0]) < 0.9 else [0, 1, 0]))
    step = min(0.05, frame.radius * 0.2)
    for along in (-0.3, 0.3, -1.0, 1.0):
        for k in range(4):
            t = k * math.pi / 2
            w = math.cos(t) * u + math.sin(t) * np.cross(d, u)
            base = o + d * along
            outside = kernel.point_inside(occ.shape, tuple(
                base + w * (frame.radius + step)))
            inside = kernel.point_inside(occ.shape, tuple(
                base + w * (frame.radius - step)))
            if outside and not inside:
                return "bore"
            if inside and not outside:
                return "shaft"
    return ""


def _sign(v: np.ndarray) -> np.ndarray:
    """A direction turned to point the positive way of its largest part."""
    v = _unit(v)
    i = int(np.argmax(np.abs(v)))
    return v if v[i] >= 0 else -v


# ---------------------------------------------------- 98: order check

def _approach(doc, oid: int, placed: Dict[int, Any]) -> Optional[np.ndarray]:
    """The way a part comes in: out of the hole it is inserted in, off
    the face it is mated to; None when nothing says."""
    from .assembly import AssemblyReport
    saved = {c.id: c.error for c in doc.constraints}
    try:
        resolved = doc._resolve_constraints(AssemblyReport())
    finally:
        for c in doc.constraints:
            c.error = saved.get(c.id, c.error)
    pick = None
    for rc in resolved:
        if oid not in (rc.occ_a, rc.occ_b):
            continue
        other = rc.occ_b if rc.occ_a == oid else rc.occ_a
        if other not in placed:
            continue
        frame = rc.frame_b if rc.occ_a == oid else rc.frame_a
        occ = doc.occurrence(other)
        if occ is None:
            continue
        d = np.asarray(occ.placement.apply_direction(frame.direction))
        if rc.kind == INSERT or rc.kind in JOINTS and rc.kind != BALL:
            return _unit(d)
        if rc.kind == MATE and pick is None:
            pick = _unit(d)
    return pick


def order(doc, sequence: Optional[Sequence[int]] = None,
          travel: float = 0.0) -> Report:
    """Put the parts in one by one (grounded first, then in the order of
    the constraints that hold each to what is there): each comes in along
    the way it is inserted or mated, and is blocked when a part already
    there is in its path."""
    report = Report("order")
    live = {o.id: (o, s) for o, s in bodies(doc)}
    if sequence is None:
        sequence = assembly_sequence(doc)
    there: Dict[int, Any] = {}
    steps = []
    solids = {oid: _Solid(shape) for oid, (_o, shape) in live.items()}
    for oid in sequence:
        if oid not in live:
            continue
        o, shape = live[oid]
        if not there:
            there[oid] = shape
            steps.append(o.label)
            continue
        d = _approach(doc, oid, there)
        if d is None:
            report.add("note", "%s: nothing says which way it goes in"
                       % o.label, [o.label])
            there[oid] = shape
            steps.append(o.label)
            continue
        box = kernel.bounding_box(shape)
        reach = travel or 2.0 * math.dist(box[:3], box[3:]) + 10.0
        def in_the_way(way):
            found = []
            for other_id in there:
                g = gap_along(solids[oid], solids[other_id], way)
                if g < reach and g < FAR and g > 1e-3:
                    # it would have to pass through to get there
                    found.append((live[other_id][0].label, g))
            return found
        blocked = in_the_way(d)
        if blocked and not in_the_way(-d):
            # the picked face or axis looks one way or the other as it
            # happens to: the part goes in from the other side
            blocked = []
        if blocked:
            report.add("fault", "%s cannot go in along %s: %s %s in the "
                       "way" % (o.label, _axis_name(d), ", ".join(
                           n for n, _g2 in blocked),
                           "is" if len(blocked) == 1 else "are"),
                       [o.label] + [n for n, _g2 in blocked])
        steps.append(o.label)
        there[oid] = shape
    report.data["sequence"] = steps
    if not report.faults:
        report.add("ok", "Every part can go in, in this order: %s"
                   % ", ".join(steps))
    return report


def assembly_sequence(doc) -> List[int]:
    """Grounded parts first, then each part once something it is
    constrained to is in, in the order of the browser."""
    active = [o for o in doc.active() if o.shape is not None]
    done: List[int] = [o.id for o in active if o.grounded]
    if not done and active:
        done.append(active[0].id)
    links: Dict[int, set] = {}
    for c in doc.constraints:
        if getattr(c, "suppressed", False):
            continue
        a, b = c.a.occurrence, c.b.occurrence
        links.setdefault(a, set()).add(b)
        links.setdefault(b, set()).add(a)
    while len(done) < len(active):
        added = False
        for o in active:
            if o.id in done:
                continue
            if links.get(o.id, set()) & set(done):
                done.append(o.id)
                added = True
        if not added:
            done += [o.id for o in active if o.id not in done]
    return done


# ------------------------------------------- fasteners in the assembly

HEADED = ("socket_head", "hex_bolt", "pan", "countersunk", "cheese",
          "dome", "square_bolt", "shoulder", "button")
NUTS = ("nut", "lock_nut", "square_nut", "cap_nut")


@dataclass
class Fastener:
    occurrence: Any
    family: Any
    size: str
    d: float
    length: float
    head: float                 # head diameter (across corners for hex)
    head_height: float
    top: np.ndarray             # top of the head, world
    under: np.ndarray           # under the head, where the shank starts
    axis: np.ndarray            # down the shank


_PART_INFO: Dict[Tuple[str, float], Dict[str, Any]] = {}


def part_info(path: Optional[str]) -> Dict[str, Any]:
    """A part file's material, properties and library spec, read once."""
    if not path or not os.path.exists(path):
        return {}
    key = (os.path.normcase(os.path.abspath(path)), os.path.getmtime(path))
    if key not in _PART_INFO:
        info: Dict[str, Any] = {}
        try:
            from .document import Document
            from .fileformat import ASSEMBLY, read
            if read(path).manifest.type == ASSEMBLY:
                info = {"assembly": True}
            else:
                # read, not built: only what it says of itself is wanted
                d = Document.load(path, build=False)
                info = {"material": d.material, "density": d.density,
                        "properties": dict(d.properties),
                        "spec": dict(d.standard_part or {}),
                        "doc": d}
        except Exception:                               # noqa: BLE001
            info = {}
        _PART_INFO[key] = info
    return _PART_INFO[key]


def _path(doc, o) -> Optional[str]:
    try:
        return doc.component_path(o)
    except Exception:                                   # noqa: BLE001
        return None


def fasteners_in(doc) -> List[Fastener]:
    from . import standard_parts as sp
    out = []
    for o in doc.active():
        if o.shape is None:
            continue
        spec = part_info(_path(doc, o)).get("spec") or {}
        if not spec.get("family"):
            continue
        try:
            fam = sp.family(spec["family"])
            dims = fam.row(spec["size"])
        except Exception:                               # noqa: BLE001
            continue
        if fam.kind not in HEADED:
            continue
        d = dims.get("d", 0.0)
        if fam.kind in ("hex_bolt", "square_bolt"):
            head = dims.get("s", 1.7 * d) * 1.155
            height = dims.get("k", 0.7 * d)
        else:
            head = dims.get("dk", 1.8 * d)
            height = dims.get("k", d)
        if fam.kind == "countersunk":
            height = 0.0
        p = o.placement
        out.append(Fastener(
            o, fam, spec["size"], d, float(spec.get("length", 0.0)), head,
            height, np.asarray(p.apply_point((0.0, 0.0, height))),
            np.asarray(p.apply_point((0.0, 0.0, 0.0))),
            _unit(p.apply_direction((0.0, 0.0, -1.0)))))
    return out


def in_thread(common, fastener) -> bool:
    """An overlap that is only a screw's thread in the hole tapped for it:
    a sleeve round the screw's axis, inside its nominal diameter and clear
    of its core. A screw that runs into solid metal overlaps at its core,
    and a head sunk into a part overlaps outside the thread."""
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeEdge
    from OCP.gp import gp_Pnt
    try:
        here = common.Moved(
            fastener.occurrence.placement.location().Inverted())
        box = kernel.exact_bounding_box(here)
        r = fastener.d / 2.0
        if max(abs(box[0]), abs(box[1]), abs(box[3]), abs(box[4])) \
                > r * 1.02 + 1e-3 or box[5] > 1e-3:
            return False
        core = BRepBuilderAPI_MakeEdge(
            gp_Pnt(0, 0, box[2] - 1), gp_Pnt(0, 0, box[5] + 1)).Edge()
        return kernel.distance_between(here, core) >= 0.72 * r
    except Exception:                                   # noqa: BLE001
        return False


# ------------------------------------------------- 99: tool access

def tool_access(doc, tool_length: float = 0.0) -> Report:
    """Room above every screw head for its key or driver: a column the
    size of the head, ``tool_length`` long (the screw's own length plus 40
    mm when 0), straight up its axis."""
    from .leaves import flat
    report = Report("tool_access")
    doc = flat(doc)
    live = bodies(doc)
    found = fasteners_in(doc)
    if not found:
        report.add("note", "No screws or bolts from the library here.")
        return report
    for f in found:
        need = tool_length or max(40.0, f.length + 40.0)
        up = -f.axis
        u = _unit(np.cross(up, [1, 0, 0] if abs(up[0]) < 0.9 else [0, 1, 0]))
        v = np.cross(up, u)
        r = f.head / 2.0 * 0.9
        rays = [f.top] + [f.top + r * (math.cos(t) * u + math.sin(t) * v)
                          for t in np.linspace(0, 2 * math.pi, 8,
                                               endpoint=False)]
        best, by = FAR, None
        for other, shape in live:
            if other.id == f.occurrence.id:
                continue
            for p in rays:
                hits = kernel.ray_hits(shape, tuple(p + up * 0.02),
                                       tuple(up))
                if hits and hits[0] < best:
                    best, by = hits[0], other.label
        name = f.occurrence.label
        if by is None or best >= need:
            report.add("ok", "%s: room for the tool" % name, [name])
        else:
            report.add("fault" if best < 15.0 else "warning",
                       "%s: only %.1f mm above the head before %s; a %s "
                       "needs %.0f" % (name, best, by, _tool(f), need),
                       [name, by], tuple(f.top), best)
    return report


def _tool(f: Fastener) -> str:
    if f.family.drive in ("hex", "torx"):
        return "key"
    if f.family.kind in ("hex_bolt", "square_bolt"):
        return "socket"
    return "driver"


# --------------------------------------------- 100: fastener check

# least length of thread in a tapped hole, in diameters, by material
ENGAGEMENT = {"Steel": 1.0, "Stainless": 1.0, "Brass": 1.5, "Copper": 1.5,
              "Aluminium": 1.5, "Aluminum": 1.5, "Plastic": 2.0, "PLA": 2.0,
              "PETG": 2.0, "ABS": 2.0, "Nylon": 2.0, "Wood": 2.5,
              "Plywood": 2.5, "MDF": 3.0}


def _engagement_for(material: str) -> float:
    for key, value in ENGAGEMENT.items():
        if key.lower() in (material or "").lower():
            return value
    return 1.5


def _soft(material: str) -> bool:
    m = (material or "").lower()
    return any(k in m for k in ("pla", "petg", "abs", "nylon", "plastic",
                                "wood", "mdf", "plywood", "asa", "pom",
                                "acrylic", "aluminium", "aluminum"))


def _spans(shape, origin, d, length, inside_of=None
           ) -> List[Tuple[float, float]]:
    """Where along a line from ``origin`` it is inside ``shape``;
    ``inside_of`` is its kernel.inside_test, when many lines are asked."""
    hits = kernel.ray_hits(shape, tuple(origin), tuple(d))
    at = tuple(origin + d * 1e-3)
    inside = inside_of(at) if inside_of is not None \
        else kernel.point_inside(shape, at)
    spans, start = [], 0.0 if inside else None
    if inside:
        # starting on its face: that face is where the span begins
        hits = [h for h in hits if h > 1e-6]
    for h in hits:
        if start is None:
            start = h
        else:
            if h - start > 1e-4:
                spans.append((start, min(h, length)))
            start = None
    if start is not None:
        spans.append((start, length))
    return [(a, b) for a, b in spans if a < length]


def _radial(shape, centre, axis, rays: int = 8) -> float:
    """From the axis out, how far to the nearest wall of ``shape``."""
    u = _unit(np.cross(axis, [1, 0, 0] if abs(axis[0]) < 0.9 else [0, 1, 0]))
    v = np.cross(axis, u)
    best = FAR
    for t in np.linspace(0, 2 * math.pi, rays, endpoint=False):
        dirn = math.cos(t) * u + math.sin(t) * v
        hits = kernel.ray_hits(shape, tuple(centre), tuple(dirn))
        if hits:
            best = min(best, hits[0])
    return best


def _insert_hint(f: Fastener, info: Dict[str, Any]) -> str:
    """The insert a screw into printed plastic wants."""
    if not _soft(info.get("material", "")) or (
            info.get("spec") or {}).get("family"):
        return ""
    from . import standard_parts as sp
    try:
        row = sp.family("heat-insert").row(f.size)
    except Exception:                                   # noqa: BLE001
        return ""
    return (": set an %s heat-set insert there, in a hole %g mm and %g "
            "deep" % (f.size, row["hole"], row["length"] + 1.0))


def fastener_check(doc) -> Report:
    """Every screw and bolt: what it clamps, how much thread it has in
    its nut or tapped hole, whether a washer is under its head on a soft
    part, room round the head, and holes too tight for it."""
    from .leaves import flat
    report = Report("fasteners")
    doc = flat(doc)
    live = bodies(doc)
    nuts = {}
    washers = {}
    from . import standard_parts as sp
    for o, _s in live:
        spec = part_info(_path(doc, o)).get("spec") or {}
        if spec.get("family"):
            try:
                kind = sp.family(spec["family"]).kind
            except Exception:                           # noqa: BLE001
                continue
            if kind in NUTS:
                nuts[o.id] = spec
            elif kind == "washer":
                washers[o.id] = spec
    found = fasteners_in(doc)
    if not found:
        report.add("note", "No screws or bolts from the library here.")
        return report
    placed = live
    boxes = np.array([kernel.bounding_box(s) for _o, s in placed])
    tests: Dict[int, Any] = {}
    for f in found:
        # only the parts near enough to be met: asking every part of a
        # machine about every screw took a minute on a hundred parts
        reach = max(0.8 * f.d, f.d / 2.0 + 1.0, f.head / 2.0 + 0.3) + 0.1
        ends = np.array([f.under - f.axis * f.head_height,
                         f.under + f.axis * f.length])
        lo, hi = ends.min(axis=0) - reach, ends.max(axis=0) + reach
        near_it = np.all((boxes[:, :3] <= hi) & (boxes[:, 3:] >= lo), axis=1)
        live = [placed[i] for i in np.flatnonzero(near_it)]
        name = f.occurrence.label
        # the shank's own axis runs down the holes, through no material:
        # look a little way out, where the parts round the hole are
        crossed = []
        r = max(0.8 * f.d, f.d / 2.0 + 1.0)
        u = _unit(np.cross(f.axis, [1, 0, 0] if abs(f.axis[0]) < 0.9
                           else [0, 1, 0]))
        v = np.cross(f.axis, u)
        for o, shape in live:
            if o.id == f.occurrence.id:
                continue
            got: Dict[int, Tuple[float, float]] = {}
            spans = []
            # and close in, for an insert or a nut thinner than that
            for out in (r, f.d / 2.0 + 0.3):
                for t in np.linspace(0, 2 * math.pi, 4, endpoint=False):
                    start = f.under + out * (math.cos(t) * u
                                             + math.sin(t) * v)
                    if o.id not in tests:
                        tests[o.id] = kernel.inside_test(shape)
                    spans += _spans(shape, start, f.axis, f.length,
                                    tests[o.id])
            # one stretch per part per run of material
            spans.sort()
            for a, b in spans:
                if crossed and crossed[-1][2] is o and a <= crossed[-1][1]                         + 1e-3:
                    prev = crossed[-1]
                    crossed[-1] = (prev[0], max(prev[1], b), o, shape)
                else:
                    crossed.append((a, b, o, shape))
            del got
        crossed.sort(key=lambda c: c[0])
        # a washer's or a plate's span starts under the head; anything
        # starting past the screw's end it does not reach
        crossed = [c for c in crossed if c[0] < f.length - 1e-3]
        if not crossed:
            report.add("warning", "%s holds nothing: its shank is in no "
                       "part" % name, [name], tuple(f.under))
            continue
        # under the head
        first = crossed[0][2]
        first_info = part_info(_path(doc, first))
        if f.family.kind not in ("countersunk",):
            if first.id not in washers and _soft(
                    first_info.get("material", "")):
                report.add("warning", "%s bears straight on %s (%s): put "
                           "a washer under the head" % (
                               name, first.label, first_info.get(
                                   "material", "")), [name, first.label],
                           tuple(f.under))
        # what it ends in: the last part with a hole its thread bites
        # into, which need not be the last it passes (a slot nut has the
        # profile's own web behind it)
        def bites(c) -> bool:
            wall = _radial(c[3], f.under + f.axis * (
                (c[0] + min(c[1], f.length)) / 2.0), f.axis)
            if 0.72 * f.d / 2.0 <= wall < f.d / 2.0 - 1e-3:
                return True
            # library parts model their threads at the nominal size
            return bool((part_info(_path(doc, c[2])).get("spec") or {}
                         ).get("family")) and c[2].id not in washers \
                and abs(wall - f.d / 2.0) <= 0.01 * f.d
        into = crossed[-1]
        if into[2].id not in nuts:
            into = next((c for c in reversed(crossed) if bites(c)), into)
        last_a, last_b, last, last_shape = into
        held = min(last_b, f.length) - last_a
        if last.id in nuts:
            beyond = f.length - last_b
            if beyond < 0.5 * f.d * 0.4:
                report.add("fault", "%s ends %.1f mm %s the face of %s: "
                           "use a longer one" % (
                               name, abs(beyond),
                               "short of" if beyond < 0 else "past",
                               last.label), [name, last.label],
                           tuple(f.under + f.axis * last_b), beyond)
            else:
                report.add("ok", "%s: through %s with %.1f mm to spare"
                           % (name, last.label, beyond), [name])
        elif (part_info(_path(doc, last)).get("spec") or {}).get(
                "family") and bites(into):
            report.add("ok", "%s: %.1f mm into the thread of %s" % (
                name, held, last.label), [name, last.label])
        else:
            wall = _radial(last_shape, f.under + f.axis * (
                (last_a + last_b) / 2.0), f.axis)
            if wall < f.d / 2.0 - 1e-3:
                material = part_info(_path(doc, last)).get("material", "")
                need = _engagement_for(material) * f.d
                level = "ok" if held >= need - 1e-6 else "fault"
                report.add(level, "%s: %.1f mm of thread in %s (%s), %s "
                           "%.1f" % (name, held, last.label, material or
                                     "its material",
                                     "at least" if level == "ok" else
                                     "needs", need), [name, last.label],
                           tuple(f.under + f.axis * last_a), held)
            elif f.length > last_b + 0.5:
                report.add("note", "%s comes out of %s by %.1f mm with "
                           "no nut" % (name, last.label,
                                       f.length - last_b),
                           [name, last.label])
            else:
                report.add("warning", "%s sits in a clearance hole in %s "
                           "with nothing to thread into%s" % (
                               name, last.label, _insert_hint(
                                   f, part_info(_path(doc, last)))),
                           [name, last.label])
        # holes too tight in what it passes through
        for a, b, o, shape in crossed:
            if o.id in nuts or o.id in washers or o.id == last.id:
                continue
            wall = _radial(shape, f.under + f.axis * ((a + b) / 2.0),
                           f.axis)
            if wall < f.d / 2.0 - 1e-3:
                report.add("fault", "%s: the hole in %s is %.2f mm, under "
                           "the %.1f mm shank" % (name, o.label, 2 * wall,
                                                  f.d), [name, o.label],
                           tuple(f.under + f.axis * a))
        # room round the head
        if f.head_height > 0:
            mid = f.under - f.axis * (f.head_height / 2.0)
            room = FAR
            near = None
            for o, shape in live:
                if o.id == f.occurrence.id:
                    continue
                wall = _radial(shape, mid, f.axis, 12)
                if wall < room:
                    room, near = wall, o.label
            if near is not None and room < f.head / 2.0 + 0.2:
                report.add("fault" if room < f.head / 2.0 else "warning",
                           "%s: the head (%.1f mm) has %.2f mm round it in "
                           "%s" % (name, f.head, room - f.head / 2.0, near),
                           [name, near], tuple(mid))
    return report


# ---------------------------------------------- 101: tip-over and COG

def _mass_and_centre(doc, o, shape) -> Tuple[float, np.ndarray]:
    from .inspection import contents
    info = part_info(_path(doc, o))
    density = float(info.get("density") or 1.0)
    vol, c = kernel.volume_and_centre(shape)
    grams = vol / 1000.0 * density
    centre = np.asarray(c, float)
    if info.get("doc") is not None:
        held = contents(info["doc"])
        if held:
            name, g, at = held
            at_w = np.asarray(o.placement.apply_point(at)) if at is not None \
                else centre
            centre = (centre * grams + at_w * g) / (grams + g)
            grams += g
    return grams, centre


def centre_of_gravity(doc) -> Tuple[float, np.ndarray]:
    from .leaves import flat
    doc = flat(doc)             # each part by its own material
    total, moment = 0.0, np.zeros(3)
    for o, shape in bodies(doc, welds=True):
        try:
            g, c = _mass_and_centre(doc, o, shape)
        except Exception:                               # noqa: BLE001
            continue
        total += g
        moment += g * c
    if total <= 0:
        raise ValueError("nothing to weigh")
    return total, moment / total


def _hull(points: np.ndarray) -> np.ndarray:
    pts = sorted(set(map(tuple, np.round(points, 6))))
    if len(pts) <= 2:
        return np.asarray(pts)

    def cross(o, a, b):
        return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])
    lower, upper = [], []
    for p in pts:
        while len(lower) >= 2 and cross(lower[-2], lower[-1], p) <= 0:
            lower.pop()
        lower.append(p)
    for p in reversed(pts):
        while len(upper) >= 2 and cross(upper[-2], upper[-1], p) <= 0:
            upper.pop()
        upper.append(p)
    return np.asarray(lower[:-1] + upper[:-1])


def tip_over(doc, down: Any = "-Z", tolerance: float = 0.2) -> Report:
    """Where its centre of gravity is, what it stands on (the lowest
    points, ``tolerance`` deep), and how far it can be tilted each way
    before it falls over."""
    report = Report("tip_over")
    g = axis_vector(down)
    mass, cog = centre_of_gravity(doc)
    up = -g
    u = _unit(np.cross(up, [1, 0, 0] if abs(up[0]) < 0.9 else [0, 1, 0]))
    v = np.cross(up, u)
    pts = np.concatenate([_points(s, 400) for _o, s in bodies(doc)])
    height = pts @ up
    low = float(np.min(height))
    feet = pts[height <= low + tolerance]
    flat = np.stack([feet @ u, feet @ v], axis=1)
    hull = _hull(flat)
    c2 = np.array([cog @ u, cog @ v])
    h = float(cog @ up - low)
    report.data.update({"mass_g": mass, "cog": [float(c) for c in cog],
                        "cog_height": h})
    report.add("note", "Mass %.4g g, centre of gravity at (%s), %.4g mm "
               "above what it stands on" % (
                   mass, ", ".join(_g(c) for c in cog), h),
               at=tuple(cog), value=mass)
    if len(hull) < 3:
        report.add("fault", "It stands on a point or an edge: it will "
                   "fall over")
        report.data["stable"] = False
        return report
    inside = True
    worst = (FAR, None)
    for i in range(len(hull)):
        a, b = hull[i], hull[(i + 1) % len(hull)]
        edge = b - a
        normal = np.array([edge[1], -edge[0]])
        normal = normal / (np.linalg.norm(normal) or 1.0)
        dist = float(np.dot(a - c2, normal))
        if dist < 0:
            inside = False
        angle = math.degrees(math.atan2(dist, h)) if h > 1e-9 else 90.0
        if angle < worst[0]:
            way = normal[0] * u + normal[1] * v
            worst = (angle, way)
    report.data["stable"] = inside
    if not inside:
        report.add("fault", "Its centre of gravity is outside what it "
                   "stands on: it falls over")
        return report
    report.data["tip_angle"] = worst[0]
    level = "ok" if worst[0] >= 15.0 else "warning"
    report.add(level, "It tips over when tilted %.1f deg towards %s" % (
        worst[0], _axis_name(_sign(worst[1]) * np.sign(
            float(np.dot(worst[1], _sign(worst[1])))))), value=worst[0])
    return report


# -------------------------------------------------- 126: thermal hints

# what gets hot, by words in its name, description or category (deg C)
HOT = (("hotend", 250.0), ("heater", 200.0), ("nozzle", 250.0),
       ("heat bed", 100.0), ("heatbed", 100.0), ("heated bed", 100.0),
       ("bed", 60.0), ("nema", 65.0), ("stepper", 65.0), ("motor", 65.0),
       ("power supply", 60.0), ("psu", 60.0), ("mosfet", 70.0),
       ("regulator", 70.0), ("led", 60.0), ("raspberry", 70.0))
# where a printed plastic starts to soften (deg C), and what to use instead
SOFTENS = (("pla", 55.0), ("petg", 75.0), ("abs", 95.0), ("asa", 95.0),
           ("tpu", 60.0), ("nylon", 70.0), ("pc", 130.0),
           ("acrylic", 85.0), ("pom", 100.0))
BETTER = (("PETG", 75.0), ("ASA", 95.0), ("ABS", 95.0), ("PC", 130.0))


def _temperature(info: Dict[str, Any], label: str) -> Optional[float]:
    props = info.get("properties") or {}
    for key in ("Temperature", "Max Temperature", "Operating Temperature"):
        if props.get(key):
            try:
                return float(str(props[key]).split()[0].replace("C", ""))
            except ValueError:
                pass
    words = " ".join([label, str(props.get("Description", "")),
                      str(props.get("Category", ""))]).lower()
    for key, t in HOT:
        if key in words:
            return t
    return None


def _softens(material: str) -> Optional[float]:
    m = (material or "").lower()
    for key, t in SOFTENS:
        if m == key or m.startswith(key + " ") or m.startswith(key + ",") \
                or (" " + key) in m or m.startswith(key):
            return t
    return None


def _material_softens(name: str) -> Optional[float]:
    """Where a material softens: the material library's figure, then the
    name's."""
    try:
        from .materials import library
        m = library().material(name)
        if m is not None and m.name == name and m.softens:
            return m.softens
    except Exception:                                   # noqa: BLE001
        pass
    return _softens(name)


def thermal(doc, reach: float = 5.0) -> Report:
    """Printed plastic close to something hot: a PLA bracket on a stepper
    motor, a PETG clip on a heated bed. ``reach`` is how close counts."""
    report = Report("thermal")
    live = bodies(doc)
    infos = {o.id: part_info(_path(doc, o)) for o, _s in live}
    hot = [(o, s, _temperature(infos[o.id], o.label)) for o, s in live]
    hot = [(o, s, t) for o, s, t in hot if t is not None]
    soft = [(o, s, _material_softens(infos[o.id].get("material", "")))
            for o, s in live]
    soft = [(o, s, t) for o, s, t in soft if t is not None]
    if not hot:
        report.add("note", "Nothing here is known to get hot. A part's "
                   "property Temperature marks one that does.")
        return report
    boxes = {o.id: kernel.bounding_box(s) for o, s in live}
    for ho, hs, ht in hot:
        for so, ss, st in soft:
            if so.id == ho.id or st >= ht - 5.0:
                continue
            if _box_gap(boxes[ho.id], boxes[so.id]) > reach:
                continue
            got = _closest(hs, ss)
            if got is None or got[0] > reach:
                continue
            material = infos[so.id].get("material", "")
            better = next((n for n, t in BETTER if t >= ht + 5.0), None)
            report.add("warning" if got[0] > 0.5 else "fault",
                       "%s (%s, soft from about %.0f C) is %s %s, which "
                       "runs to about %.0f C%s" % (
                           so.label, material, st,
                           "against" if got[0] <= 0.5 else
                           "%.1f mm from" % got[0], ho.label, ht,
                           (": print it in %s" % better) if better else
                           ": keep plastic away from it"),
                       [so.label, ho.label], got[1], got[0])
    if not report.findings:
        report.add("ok", "No printed plastic sits close to anything hot.")
    return report


def drag_sweep(doc, occurrence_id: int, move: Sequence[float],
               steps: int = 20, min_volume: float = 0.01) -> Report:
    """A part pushed along ``move`` (mm, in the assembly) in ``steps``: what
    it runs into on the way, and how far it gets before the first touch.
    Nothing is left moved."""
    from OCP.gp import gp_Trsf, gp_Vec
    from OCP.TopLoc import TopLoc_Location
    report = Report("sweep")
    occ = doc.occurrence(occurrence_id)
    if occ is None or occ.placed() is None:
        report.add("fault", "No such part to sweep.")
        return report
    length = math.sqrt(sum(float(c) ** 2 for c in move))
    if length < 1e-9:
        report.add("note", "Drag it somewhere first.")
        return report
    others = [o for o in doc.active() if o.id != occ.id
              and o.placed() is not None]
    base = occ.placed()
    x0, y0, z0, x1, y1, z1 = kernel.bounding_box(base)
    first = None
    hit = {}
    for i in range(1, max(1, int(steps)) + 1):
        t = i / float(steps)
        v = [float(c) * t for c in move]
        tr = gp_Trsf()
        tr.SetTranslation(gp_Vec(*v))
        moved = base.Moved(TopLoc_Location(tr))
        box = (x0 + v[0], y0 + v[1], z0 + v[2], x1 + v[0], y1 + v[1],
               z1 + v[2])
        for o in others:
            b = kernel.bounding_box(o.placed())
            if any(box[k] > b[k + 3] or b[k] > box[k + 3]
                   for k in range(3)):
                continue
            try:
                common, vol = kernel.overlap(moved, o.placed())
            except Exception:                           # noqa: BLE001
                continue
            if vol > min_volume and o.label not in hit:
                hit[o.label] = (length * t, vol,
                                kernel.shape_centre(common))
                if first is None:
                    first = length * t
    for label, (at, vol, centre) in sorted(hit.items(),
                                           key=lambda kv: kv[1][0]):
        report.add("fault", "%s hits %s after %.1f mm (%.1f mm3)"
                   % (occ.label, label, at, vol), [occ.label, label],
                   centre, vol)
    if not hit:
        report.add("ok", "%s moves %.1f mm without touching anything."
                   % (occ.label, length), [occ.label])
    report.data["free_travel"] = first if first is not None else length
    return report


def all_checks(doc) -> Report:
    """Interference, play, fasteners, tool access, thermal and tip-over in
    one go, each finding said with the check it came from."""
    report = Report("all")
    for name, fn in (("Interference", interference), ("Play", play),
                     ("Fasteners", fastener_check),
                     ("Tool access", tool_access), ("Thermal", thermal),
                     ("Tip-over", tip_over)):
        try:
            got = fn(doc)
        except Exception as exc:                        # noqa: BLE001
            report.add("warning", "%s: could not run (%s)" % (name, exc))
            continue
        for f in got.findings:
            report.findings.append(Finding(f.level, "%s: %s" % (name,
                                                                f.text),
                                           list(f.components), f.at,
                                           f.value))
        if "cog" in got.data:
            report.data["cog"] = got.data["cog"]
    return report


CHECKS = {"interference": interference, "clearance": clearance,
          "sweep": sweep, "play": play, "order": order,
          "tool_access": tool_access, "fasteners": fastener_check,
          "tip_over": tip_over, "thermal": thermal, "all": all_checks}
