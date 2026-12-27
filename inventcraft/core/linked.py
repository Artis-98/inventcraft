"""Parts tied by a gear, a belt, a rack, a screw, a cam or a linear
coupler: what each needs to be tied by, and dragging one with the others
following.

A link (asmtools.MotionLink) ties the values of two constraints: how far a
part has turned, or slid.  A part that has no constraint saying so is given
one here, measured from how it stands and holding nothing by itself.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, replace
from typing import Any, List, Optional, Tuple

import numpy as np

from . import constraints3d as c3
from . import asmtools, positions
from .constraints3d import Frame

NEAR = 1e-6


# ------------------------------------------------------------ what it stands at

def measured(doc, c) -> Optional[float]:
    """A constraint's value as the parts stand.  An angle about an axis is
    signed, so it goes on past half a turn."""
    if c.kind == c3.ANGLE and c.about:
        a, b = doc.world_frame(c.a), doc.world_frame(c.b)
        if a is None or b is None:
            return None
        held = doc.occurrence(c.a.occurrence)
        about = np.asarray(held.placement.apply_direction(tuple(c.about))
                           if held is not None else c.about, float)
        na, nb = np.asarray(a.direction), np.asarray(b.direction)
        return math.degrees(math.atan2(float(np.cross(na, nb) @ about),
                                       float(na @ nb)))
    if c.kind in (c3.MATE, c3.FLUSH):
        return positions.present_distance(doc, c)
    return asmtools.present_value(doc, c)


def tied(doc, c) -> bool:
    return any(c.id in (m.driver, m.driven) for m in doc.motions)


def told(doc, c) -> float:
    """The value a link holds a constraint at, whole turns and all."""
    scope = dict(doc.component_values or {})
    scope.update(doc.params.scope())
    return doc._driven(c, positions.doc_value(doc, c.offset), scope)


# --------------------------------------------------------- giving it a measure

def _resolved(doc) -> List[Any]:
    from .assembly import AssemblyReport
    saved = {c.id: c.error for c in doc.constraints}
    try:
        return doc._resolve_constraints(AssemblyReport())
    finally:
        for c in doc.constraints:
            c.error = saved.get(c.id, c.error)


def _moved_by(doc, held, occurrence_id: int, wanted):
    """Where a part goes when pushed to ``wanted``, the rest held still."""
    placements = {o.id: o.placement.copy() for o in doc.active()
                  if o.shape is not None}
    placements[occurrence_id] = wanted
    report = c3.solve(placements, held, [occurrence_id])
    return placements[occurrence_id] if report.ok else None


def slides(doc, held, occurrence_id: int) -> np.ndarray:
    """The directions a part is free to slide in, one to a row."""
    start = doc.occurrence(occurrence_id).placement
    if not held:
        return np.eye(3)
    went = []
    for axis in np.eye(3):
        to = _moved_by(doc, held, occurrence_id, start.translated(axis))
        went.append(np.zeros(3) if to is None else
                    np.asarray(to.position) - np.asarray(start.position))
    _u, size, rows = np.linalg.svd(np.array(went))
    return rows[size > 0.05]


def _base(doc, occurrence_id: int, line=None):
    """The part another is measured from: the one it is on the axis
    ``line`` (a point and a direction) with, or one that is grounded."""
    others = []
    for c in doc.constraints:
        ends = (c.a, c.b)
        ids = [e.occurrence for e in ends]
        if c.suppressed or occurrence_id not in ids:
            continue
        other = doc.occurrence(ids[1 - ids.index(occurrence_id)])
        if other is None or other.shape is None:
            continue
        if line is not None:
            frames = [doc.world_frame(e) for e in ends]
            if not all(f is not None and f.axial and np.linalg.norm(np.cross(
                    f.direction, line[1])) < 1e-4 and np.linalg.norm(np.cross(
                        np.asarray(f.origin) - line[0], line[1])) < 1e-3
                    for f in frames):
                continue
        others.append(other)
    if others or line is not None:
        return next((o for o in others if o.grounded),
                    others[0] if others else None)
    return next((o for o in doc.active()
                 if o.grounded and o.shape is not None), None)


def _end(doc, occurrence, kind: str, origin, direction):
    from .assembly import Attachment
    turn = occurrence.placement.matrix().T
    at = turn @ (np.asarray(origin, float)
                 - np.asarray(occurrence.placement.position, float))
    return Attachment(
        occurrence=occurrence.id, kind="face", ref=None,
        frame=Frame(kind, tuple(float(v) for v in at),
                    tuple(float(v) for v in turn @ direction), 0.0,
                    "flat face" if kind == c3.PLANE else "vertex"))


def _named(doc, word: str) -> str:
    taken = {c.name for c in doc.constraints}
    n = 1
    while "%s:%d" % (word, n) in taken:
        n += 1
    return "%s:%d" % (word, n)


def measure_turn(doc, pick):
    """What says how far the picked part has turned on the axis picked, for
    one that is on that axis with another; None when it is not.  It is not
    in the assembly yet."""
    from .assembly import AssemblyConstraint
    frame, part = doc.world_frame(pick), doc.occurrence(pick.occurrence)
    if frame is None or part is None or part.grounded or not frame.axial:
        return None
    axis = np.asarray(frame.direction, float)
    base = _base(doc, part.id, (np.asarray(frame.origin, float), axis))
    if base is None:
        return None
    x = np.eye(3)[int(np.argmin(np.abs(axis)))]
    x = x - float(x @ axis) * axis
    x = x / np.linalg.norm(x)
    c = AssemblyConstraint(
        kind=c3.ANGLE, name=_named(doc, "Turn"),
        a=_end(doc, base, c3.PLANE, frame.origin, x),
        b=_end(doc, part, c3.PLANE, frame.origin, x))
    c.style, c.offset, c.loose = "limit_angle", "0", True
    c.about = [float(v) for v in base.placement.matrix().T @ axis]
    return c


def turn_of(doc, pick):
    """What a link takes hold of for a part's turn, there or made now."""
    return positions.moving(doc, pick.occurrence, "turn") \
        or measure_turn(doc, pick)


def slide_of(doc, pick, along=None):
    """What a link takes hold of for a part's slide: the distance along the
    way picked; or the one way it is still free to go, rather than a
    distance that only keeps its height."""
    there = positions.moving(doc, pick.occurrence, "slide")
    if there is None or there.loose or tied(doc, there):
        return there or measure_slide(doc, pick, along)
    said = doc.world_frame(pick)
    for c in reversed(doc.constraints):
        if c.suppressed or pick.occurrence not in (
                c.a.occurrence, c.b.occurrence) or not positions.spaced(c):
            continue
        runs = next((f for f in (doc.world_frame(c.a), doc.world_frame(c.b))
                     if f is not None and f.kind == c3.PLANE), None)
        if runs is not None and said.kind != c3.POINT and abs(float(np.dot(
                said.direction, runs.direction))) > 0.999:
            return c
    edge = pick.frame.kind == c3.AXIS and not pick.frame.radius
    made = measure_slide(doc, pick, along, only=not edge)
    return made if made is not None or edge else there


def measure_slide(doc, pick, along=None, only: bool = False):
    """The same for how far it has slid: the one way it is free to, or the
    way the pick says when it has more, unless ``only`` the first will do.
    ``along`` says which way counts as forward; None when nothing says
    which way it slides."""
    from .assembly import AssemblyConstraint
    frame, part = doc.world_frame(pick), doc.occurrence(pick.occurrence)
    if frame is None or part is None or part.grounded:
        return None
    held = [r for r in _resolved(doc) if part.id in (r.occ_a, r.occ_b)]
    ways = slides(doc, held, part.id)
    said = np.asarray(frame.direction, float)
    if len(ways) == 1:
        way = ways[0]
    elif not only and len(ways) and frame.kind != c3.POINT \
            and np.linalg.norm(ways @ said) > 0.999:
        way = said
    else:
        return None
    base = _base(doc, part.id) if held else next(
        (o for o in doc.active() if o.grounded and o.shape is not None), None)
    if base is None:
        return None
    ahead = float(way @ (said if along is None else along))
    if abs(ahead) < 1e-6:
        ahead = float(way[int(np.argmax(np.abs(way)))])
    way = way if ahead > 0 else -way
    c = AssemblyConstraint(
        kind=c3.MATE, name=_named(doc, "Slide"),
        a=_end(doc, base, c3.PLANE, frame.origin, way),
        b=_end(doc, part, c3.POINT, frame.origin, way))
    c.style, c.offset, c.loose = "limit_distance", "0", True
    return c


def tidy(doc) -> None:
    """Measures no link goes by any more, which hold nothing, go."""
    doc.constraints = [
        c for c in doc.constraints
        if not (c.style in positions.LIMITED and c.loose and c.a.ref is None
                and c.b.ref is None and not c.low and not c.high
                and not c.a.faces and not c.b.faces and not tied(doc, c))]


# -------------------------------------------------------------------- dragging

@dataclass
class End:
    constraint: Any
    chain: List[Any]                    # the links down to it from the root
    root: Any
    last: float
    begun: float                        # where it was when it was picked up


def _chain(doc, c) -> Optional[Tuple[Any, List[Any]]]:
    """The constraint a link's value begins at and the links from there;
    None when it cannot be turned back from this end: a cam is not moved by
    its follower, and a value that is worked out is not dragged away."""
    links: List[Any] = []
    while len(links) < 9:
        by = asmtools.driving(doc, c)
        if by is None:
            try:
                float(c.offset or "0")
            except ValueError:
                return None
            return c, links[::-1]
        if by.kind == "cam":
            return None
        links.append(by)
        c = doc.constraint(by.driver)
    return None


class LinkedDrag:
    """A drag of a part whose turn or slide a link ties to another's."""

    def __init__(self, doc, occurrence_id: int, resolved) -> None:
        self.doc, self.occurrence = doc, occurrence_id
        self.ends: List[End] = []
        dof = None
        for r in resolved:
            c = doc.constraint(r.id)
            if c is None or occurrence_id not in (r.occ_a, r.occ_b) \
                    or not tied(doc, c):
                continue
            other = doc.occurrence(r.occ_b if r.occ_a == occurrence_id
                                   else r.occ_a)
            if other is not None and not other.grounded:
                if dof is None:
                    dof = doc.freedom().dof
                if dof.get(other.id, 6) > 0:
                    continue            # it is the other that this turns
            found = _chain(doc, c)
            if found is not None:
                self.ends.append(End(c, found[1], found[0],
                                     *[told(doc, c)] * 2))
        mine = {e.constraint.id for e in self.ends}
        self.held = [replace(r, loose=True) if r.id in mine else r
                     for r in resolved
                     if occurrence_id in (r.occ_a, r.occ_b)]

    def _root(self, end: End, value: float) -> float:
        """What the root has to be for this end to be at ``value``."""
        for by in reversed(end.chain):
            zero = asmtools.motion_value(self.doc, by, 0.0)
            one = asmtools.motion_value(self.doc, by, 1.0)
            if abs(one - zero) < 1e-12:
                return positions.doc_value(self.doc, end.root.offset)
            value = (value - zero) / (one - zero)
        return value

    def _within(self, root, value: float) -> bool:
        """Whether everything it drives is inside its own limits there."""
        root.offset = "%.9g" % value
        return all(abs(asmtools.clamp(self.doc, c, v) - v) < 1e-6
                   for c in self.doc.constraints
                   if (c.low or c.high) and tied(self.doc, c)
                   for v in (told(self.doc, c),))

    def carry(self, before) -> bool:
        """The part has been moved: the rest brought along, or everything
        put back ``before`` when it cannot be."""
        doc, pulled = self.doc, None
        for end in self.ends:
            now = measured(doc, end.constraint)
            if now is None:
                continue
            by = now - end.last
            if c3.unit_of(end.constraint.kind) == "deg":
                by = math.remainder(by, 360.0)
            # a screw turns and slides: it is pulled by whichever has gone
            # from where it was picked up, the other only follows
            far = abs(end.last + by - end.begun)
            if abs(by) > NEAR and (pulled is None or far > pulled[2]):
                pulled = end, by, far
        if pulled is None:
            return True
        end, by, _far = pulled
        root, stood = end.root, end.root.offset
        begun = positions.doc_value(doc, stood)
        wanted = self._root(end, end.last + by)
        if not self._within(root, wanted):
            # as far as the first of them that comes to its stop
            low, high = 0.0, 1.0
            for _try in range(24):
                half = (low + high) / 2.0
                if self._within(root, begun + (wanted - begun) * half):
                    low = half
                else:
                    high = half
            root.offset = "%.9g" % (begun + (wanted - begun) * low)
        doc.resolve()
        if asmtools.unmet(doc):
            root.offset = stood
            for o in doc.occurrences:
                if o.id in before:
                    o.placement = before[o.id].copy()
            doc.resolve()
            return False
        for each in self.ends:
            each.last = told(doc, each.constraint)
        return True


def drag_of(doc, occurrence_id: int, resolved=None) -> Optional[LinkedDrag]:
    """The linked drag of a part, or None for one no link moves."""
    if not doc.motions:
        return None
    from .rigid import holds
    occurrence_id = holds(doc).get(occurrence_id, (occurrence_id,))[0]
    made = LinkedDrag(doc, occurrence_id,
                      _resolved(doc) if resolved is None else resolved)
    return made if made.ends else None


def struck(doc, occurrence_id: int, ray) -> Optional[np.ndarray]:
    """Where a ray first meets a part: what the cursor took hold of."""
    from OCP.IntCurvesFace import IntCurvesFace_ShapeIntersector
    from OCP.gp import gp_Dir, gp_Lin, gp_Pnt
    shape = doc.occurrence(occurrence_id).placed()
    if shape is None:
        return None
    meets = IntCurvesFace_ShapeIntersector()
    meets.Load(shape, 1e-6)
    meets.Perform(gp_Lin(gp_Pnt(*ray[0]), gp_Dir(*ray[1])),
                  -math.inf, math.inf)
    if not meets.IsDone() or not meets.NbPnt():
        return None
    first = min(range(1, meets.NbPnt() + 1), key=meets.WParameter)
    p = meets.Pnt(first)
    return np.array([p.X(), p.Y(), p.Z()])


def turns_about(doc, occurrence_id: int, held):
    """The axis, a point and a direction, of a part that can do nothing but
    turn; None for any other."""
    part = doc.occurrence(occurrence_id)
    placements = {o.id: o.placement.copy() for o in doc.active()
                  if o.shape is not None}
    if part is None or occurrence_id not in placements or c3.freedom(
            placements, held, [occurrence_id]).dof.get(occurrence_id) != 1:
        return None
    start = part.placement
    best = None
    for axis in np.eye(3):
        to = _moved_by(doc, held, occurrence_id,
                       start.rotated(axis * 0.2, start.position))
        if to is None:
            continue
        turn = to.matrix() @ start.matrix().T
        w = np.asarray(c3.rotation_vector(turn), float)
        if best is None or np.linalg.norm(w) > np.linalg.norm(best[0]):
            best = w, turn, to
    if best is None or np.linalg.norm(best[0]) < 1e-3:
        return None
    w, turn, to = best
    # the points that stay put: (I - turn) p = to - turn start
    shift = np.asarray(to.position) - turn @ np.asarray(start.position)
    point = np.linalg.lstsq(np.eye(3) - turn, shift, rcond=1e-6)[0]
    return point, w / np.linalg.norm(w)
