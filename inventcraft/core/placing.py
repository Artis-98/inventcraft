"""A part inserted in this one, put where it goes by constraints.

SolidWorks' Insert Part: the body of another file comes in, is held to this
part's faces, edges, planes and axes as components are held in an assembly,
and is then joined, cut out or left as a solid.  The body and its link are
Derive's (derive.py); what is here is where it stands.

The constraints are the assembly's own, solved by the same solver, between
two things: this part, which is occurrence 0 and does not move, and the
inserted one, occurrence 1.  Each end is found again on the bodies as they
are now, so the inserted part follows both its own file and this part.
Whatever the constraints leave free stays as near as it can to where the
move and the turn put it.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field, replace
from typing import Any, Dict, List, Optional, Sequence

import numpy as np

from . import constraints3d as c3
from . import kernel
from .asm_work import ORIGIN_FRAMES
from .constraints3d import Frame, Placement, frame_from_shape

HERE, INSERTED = 0, 1
# an inserted part's own planes and axes, and this part's
OWN, PLANE, AXIS, POINT = "own:", "plane:", "axis:", "point:"
MOVES = ("dx", "dy", "dz")
TURNS = ("rx", "ry", "rz")


def new_constraint(feature, kind: str = c3.MATE):
    """Another one for ``feature``, to be told what it holds."""
    from .assembly import AssemblyConstraint
    taken = {c.id for c in feature.mates}
    number = next(n for n in range(1, len(taken) + 2) if n not in taken)
    c = AssemblyConstraint(id=number, kind=kind)
    c.a.occurrence, c.b.occurrence = INSERTED, HERE
    feature.mates.append(c)
    return c


def held(end) -> bool:
    """Whether an end has been given something to hold on to."""
    return end.ref is not None or bool(end.text)


def complete(c) -> bool:
    return held(c.a) and held(c.b)


def named_end(occurrence: int, text: str):
    """An end on a plane, an axis or a point by name."""
    from .assembly import Attachment
    frame = ORIGIN_FRAMES.get(
        "Center" if text in (POINT + "O", OWN + "O")
        else text.split(":", 1)[1], Frame())
    return Attachment(occurrence=occurrence, kind=text.split(":", 1)[0],
                      frame=frame, text=text)


def picked_end(occurrence: int, body, sub):
    """An end on a face, an edge or a corner of ``body``; None for one
    nothing can be held to, a free-form face."""
    from OCP.TopAbs import TopAbs_EDGE, TopAbs_FACE

    from .assembly import Attachment
    from .naming import RefSet
    frame = frame_from_shape(sub)
    if frame is None:
        return None
    kind = {TopAbs_FACE: "face", TopAbs_EDGE: "edge"}.get(
        sub.ShapeType(), "vertex")
    refs = RefSet()
    refs.capture_from(body, kind, [sub])
    return Attachment(occurrence=occurrence, kind=kind, ref=refs.refs[0],
                      frame=frame)


# --------------------------------------------------------- found again

def _pool(shape, kind: str):
    return (kernel.edges(shape) if kind == "edge" else kernel.vertices(shape)
            if kind == "vertex" else kernel.faces(shape))


def find(end, shape) -> Optional[Frame]:
    """What an end holds, on the body as it is now, or None when it is not
    there: a wrong face would put the part somewhere nobody asked for."""
    from .assembly import _refresh, _same_sort
    if shape is None:
        return None
    found = end.ref.resolve(shape)
    if found is not None and end.ref.resolved:
        frame = frame_from_shape(found)
        # by what made it, it is that face however it turned
        if frame is not None and frame.kind == end.frame.kind and (
                end.ref.via == "role" or _same_sort(end.frame, frame)):
            if end.kind != "vertex":
                _refresh(end.ref, shape, found)
            end.frame = frame
            return frame
    # moved too far to be told by its place: the one face that still looks
    # the same way, when there is only the one
    alike = []
    for sub in _pool(shape, end.kind) if end.kind != "vertex" else ():
        frame = frame_from_shape(sub)
        if frame is not None and _same_sort(end.frame, frame):
            alike.append((sub, frame))
    if len(alike) != 1:
        return None
    _refresh(end.ref, shape, alike[0][0])
    end.frame = alike[0][1]
    return end.frame


def named_frame(ctx, text: str) -> Optional[Frame]:
    """One of this part's planes, axes or points, as it is now."""
    what, name = text.split(":", 1)
    what += ":"
    if what == PLANE:
        plane = ctx.planes.get(name)
        return plane and Frame(c3.PLANE, tuple(plane.origin),
                               tuple(plane.normal), 0.0, "planar face")
    if what == AXIS:
        axis = ctx.axes.get(name)
        return axis and Frame(c3.AXIS, tuple(axis.origin),
                              tuple(axis.direction), 0.0, "straight edge")
    point = ctx.points.get(name)
    return point and Frame(c3.POINT, tuple(point), (0.0, 0.0, 1.0), 0.0,
                           "vertex")


def grown(frame: Frame, factor: float, about: Sequence[float]) -> Frame:
    """A frame on the inserted body, as big as it comes in."""
    return replace(frame, origin=tuple(
        c + factor * (o - c) for o, c in zip(frame.origin, about)),
        radius=frame.radius * factor)


# ------------------------------------------------------------- the solve

@dataclass
class Stand:
    """Where the constraints put it."""
    placement: Placement = field(default_factory=Placement)
    free: int = 6                       # the ways it can still move
    wrong: List[str] = field(default_factory=list)


def start_of(moves: Sequence[float], turns: Sequence[float]) -> Placement:
    """Turned about X, then Y, then Z, through its own origin, then moved."""
    out = Placement()
    for i, angle in enumerate(turns):
        way = [0.0, 0.0, 0.0]
        way[i] = math.radians(angle)
        out = Placement(out.position, list(c3.compose(way, out.rotation)))
    return out.translated(moves)


def turns_of(matrix) -> List[float]:
    """The degrees about X, then Y, then Z that make a rotation: what
    start_of() is told, read back."""
    m = np.asarray(matrix, dtype=float)
    y = math.asin(max(-1.0, min(1.0, -m[2, 0])))
    if abs(m[2, 0]) < 1.0 - 1e-9:
        x = math.atan2(m[2, 1], m[2, 2])
        z = math.atan2(m[1, 0], m[0, 0])
    else:                       # looking straight along Z: X alone says it
        x = math.atan2(-m[1, 2], m[1, 1])
        z = 0.0
    return [math.degrees(v) for v in (x, y, z)]


def turned_about(place: Placement, axis: int, degrees: float,
                 pivot: Sequence[float]):
    """``place`` turned about X, Y or Z (``axis`` 0, 1 or 2) through a
    point, as the moves and the turns that put it there."""
    way = [0.0, 0.0, 0.0]
    way[axis] = math.radians(degrees)
    by = c3.rotation_matrix(way)
    middle = np.asarray(pivot, dtype=float)
    where = middle + by @ (np.asarray(place.position, dtype=float) - middle)
    return [float(v) for v in where], turns_of(by @ place.matrix())


class _Pair:
    """The two as the little assembly the assembly's own helpers read."""

    class _Part:
        def __init__(self, shape, placement):
            self.shape, self.placement = shape, placement

    def __init__(self, body, here, placement, constraints=()):
        self._parts = {INSERTED: self._Part(body, placement),
                       HERE: self._Part(here, Placement())}
        self.constraints = list(constraints)

    def occurrence(self, number: int):
        return self._parts.get(number)


def seat(c, body, here) -> None:
    """An Insert just picked goes in rather than out: a round edge's own
    axis runs whichever way it was drawn."""
    from .positions import outward
    pair = _Pair(body, here, Placement())
    ends = outward(pair, c.a), outward(pair, c.b)
    if c.kind == c3.INSERT and all(ends):
        c.flip = ends[0] * ends[1] < 0


def stand(ctx, mates, body, here, factor: float, about: Sequence[float],
          start: Placement, say) -> Stand:
    """``mates`` solved from ``start``.  ``say(c)`` is what one is called
    where something is wrong with it."""
    from .asmtools import turn_axis
    out = Stand(start.copy())
    ready = []
    for c in mates:
        c.error = ""
        if c.suppressed or not complete(c):
            continue
        if c.a.ref is not None:
            a = find(c.a, body)
        else:
            a = c.a.frame
        b = find(c.b, here) if c.b.ref is not None else named_frame(
            ctx, c.b.text)
        if a is None or b is None:
            c.error = "the geometry it held on to is gone"
        elif not c3.compatible(a, b, c.kind):
            c.error = c3.describe(c.kind, a, b)
        if c.error:
            out.wrong.append("%s: %s" % (say(c), c.error))
            continue
        c.a.frame, c.b.frame = a, b
        ready.append((c, grown(a, factor, about), b))
    pair = _Pair(body, here, start, [c for c, _a, _b in ready])
    asked = []
    for c, a, b in ready:
        value = ctx.evaluate(c.offset or "0", say(c))
        if c.kind == c3.ANGLE and not c.about:
            # measured one way round, so that it has the one answer
            c.about = turn_axis(pair, c)
        asked.append(c3.ResolvedConstraint(
            id=c.id, kind=c.kind, occ_a=INSERTED, occ_b=HERE, frame_a=a,
            frame_b=b, flip=c.flip,
            offset=-value if c.flip and c.kind == c3.ANGLE else value,
            about=tuple(c.about) if c.about and c.kind == c3.ANGLE
            else None))
    if not asked:
        return out
    start = turned_over(start, asked)
    # solved as if it began unturned: near a half turn the solver's own
    # way of writing one leaves it a hair askew
    first = start.matrix()
    places = {HERE: Placement(), INSERTED: Placement(list(start.position))}
    report = c3.solve(places, [_turned(c, first) for c in asked], [INSERTED])
    got = places[INSERTED]
    out.placement, out.free = Placement(got.position, [
        float(v) for v in c3.rotation_vector(got.matrix() @ first)]), \
        report.dof
    if not report.ok:
        bad = set(report.unsatisfied)
        for c, _a, _b in ready:
            if c.id in bad:
                c.error = "it cannot be met together with the others"
                out.wrong.append("%s: %s" % (say(c), c.error))
    elif out.free:
        settle(out.placement, start, asked)
    return out


def _turned(c, by: np.ndarray):
    """A constraint with the inserted part's end turned already."""
    def way(v):
        return tuple(float(x) for x in by @ np.asarray(v, dtype=float))
    return replace(c, frame_a=replace(
        c.frame_a, origin=way(c.frame_a.origin),
        direction=way(c.frame_a.direction)),
        about=way(c.about) if c.about else None)


def turned_over(start: Placement, asked) -> Placement:
    """``start``, turned so its faces look the way they are wanted, by the
    least turn there is.

    Left to the solver, a part with a quarter turn to make came out some
    degrees askew on the face it lies on, and one that looks right away from
    where it is wanted, where no way is better than another, turned over and
    askew.  That one goes over about the middle of the face that was picked,
    square to itself."""
    at, first = start.copy(), None
    for c in asked:
        a, b = c.frame_a, c.frame_b
        flat = a.kind == c3.PLANE and b.kind == c3.PLANE
        if not (c.kind in (c3.MATE, c3.FLUSH) and flat
                or c.kind == c3.INSERT and a.axial and b.axial):
            continue
        way = np.asarray(at.apply_direction(a.direction), dtype=float)
        # a mate and a flush have no other way round: what their flip says,
        # left over from another kind, the solver does not look at either
        along = c.kind == c3.FLUSH or c.kind == c3.INSERT and c.flip
        want = np.asarray(b.direction, dtype=float) * (1.0 if along else -1.0)
        turn = None
        if way @ want < -1.0 + 1e-6:
            if first is None:
                n = max((np.cross(way, np.cross(own, way))
                         for own in at.matrix().T),
                        key=lambda v: float(np.linalg.norm(v)))
                n = n / np.linalg.norm(n)
            elif abs(first @ way) < 1e-6:
                n = first               # the first one stays as it is
            else:
                continue
            turn = c3.rotation_matrix(n * math.pi)
        elif way @ want < 1.0 - 1e-9:
            if first is None:
                n = np.cross(way, want)
                angle = math.atan2(float(np.linalg.norm(n)), way @ want)
                n = n / np.linalg.norm(n)
            else:
                # only about what the first one leaves
                n = first
                here, there = (v - (v @ n) * n for v in (way, want))
                if min(np.linalg.norm(here), np.linalg.norm(there)) < 1e-6:
                    continue
                angle = math.atan2(float(n @ np.cross(here, there)),
                                   float(here @ there))
            turn = c3.rotation_matrix(n * angle)
        if turn is not None:
            middle = np.asarray(at.apply_point(a.origin), dtype=float)
            where = middle + turn @ (np.asarray(at.position) - middle)
            at = Placement([float(v) for v in where], [float(v) for v in
                           c3.rotation_vector(turn @ at.matrix())])
        if first is None:
            first = want
    return at


def squared(placements: Dict[int, Placement], constraints, free) -> None:
    """In an assembly: a part one constraint is all there is to hold, not
    yet where that wants it, turned square before the rest is solved.  One
    held by more, or in place already, is left as it is."""
    held: Dict[int, int] = {}
    for c in constraints:
        for number in {c.occ_a, c.occ_b}:
            held[number] = held.get(number, 0) + 1
    loose = {n for n in free if held.get(n) == 1 and n in placements}
    for c in constraints:
        if c.occ_a == c.occ_b or c.occ_a not in placements \
                or c.occ_b not in placements:
            continue
        # of two parts held by nothing else, the one picked first moves
        if c.occ_a in loose:
            moves, stays, own, other = c.occ_a, c.occ_b, c.frame_a, c.frame_b
        elif c.occ_b in loose:
            moves, stays, own, other = c.occ_b, c.occ_a, c.frame_b, c.frame_a
        else:
            continue
        at = placements[stays]
        there = replace(
            other, origin=tuple(at.apply_point(other.origin)),
            direction=tuple(at.apply_direction(other.direction)))
        asked = replace(c, frame_a=own, frame_b=there)
        put = turned_over(placements[moves], [asked])
        # one that meets it, but for what an older solver left, has no turn
        # to make: what a file says stays where it is
        if abs(put.matrix() - placements[moves].matrix()).max() > 1e-3:
            placements[moves] = _brought(put, asked)


def _brought(put: Placement, c) -> Placement:
    """Moved, without turning, the shortest way to where ``c`` is met: the
    solver has nothing left to do, and leaves no hair of a turn behind."""
    turned, still = put.matrix(), c3.rotation_matrix(np.zeros(3))
    ao, ad, bo, bd = (np.asarray(v, dtype=float) for v in (
        c.frame_a.origin, c.frame_a.direction,
        c.frame_b.origin, c.frame_b.direction))

    def off(at):
        return np.asarray(c3._rows(c, turned @ ao + at, turned @ ad, bo, bd,
                                   c3._turn(c, turned, still)), dtype=float)

    at = np.asarray(put.position, dtype=float)
    slopes = np.array([(off(at + step) - off(at - step)) / 2.0
                       for step in np.eye(3)]).T
    there = at - np.linalg.pinv(slopes, rcond=1e-9) @ off(at)
    if abs(off(there)).max() > 1e-6:
        return put
    return Placement([float(v) for v in there], list(put.rotation))


def settle(placement: Placement, start: Placement, asked) -> None:
    """Back to where it started, every way the constraints leave open.

    The solver stops at the first place that meets them, a little to one
    side of where the part was; a top brought level has no reason to move
    it across."""
    turned = placement.matrix()
    still = c3.rotation_matrix(np.zeros(3))
    ends = [(c, turned @ np.asarray(c.frame_a.origin, dtype=float),
             turned @ np.asarray(c.frame_a.direction, dtype=float),
             np.asarray(c.frame_b.origin, dtype=float),
             np.asarray(c.frame_b.direction, dtype=float))
            for c in asked]

    def off(at):
        return np.asarray([r for c, ao, ad, bo, bd in ends for r in c3._rows(
            c, ao + at, ad, bo, bd, c3._turn(c, turned, still))],
            dtype=float)

    at = np.asarray(placement.position, dtype=float)
    now = off(at)
    slopes = np.array([(off(at + step) - off(at - step)) / 2e-3
                       for step in np.eye(3) * 1e-3]).T
    _u, sizes, ways = np.linalg.svd(slopes)
    held = int((sizes > 1e-6).sum())
    loose = ways[held:]
    there = at + loose.T @ (loose @ (
        np.asarray(start.position, dtype=float) - at))
    # one that is not the same all along, a tangent to a ball, stays put
    if len(loose) and np.abs(off(there) - now).max() < 1e-6:
        placement.position = [float(v) for v in there]


# --------------------------------------------- kept with the feature

def each_text(feature, change) -> None:
    """Every expression of the constraints put through ``change(text,
    length)``, where ``length`` says it is one and not an angle."""
    for c in feature.mates:
        c.offset = change(c.offset, c.kind != c3.ANGLE)


def rescaled(feature, f: float) -> None:
    """This part grown f times: its own ends of the constraints with it.
    The inserted part's are in its file's size, and stay."""
    from .rescale import _scale_ref
    for c in feature.mates:
        if c.b.ref is not None:
            _scale_ref(c.b.ref, f)
        c.b.frame = grown(c.b.frame, f, (0.0, 0.0, 0.0))


def to_list(mates) -> List[Dict[str, Any]]:
    return [c.to_dict() for c in mates if complete(c)]


def from_list(data) -> List[Any]:
    from .assembly import AssemblyConstraint
    return [AssemblyConstraint.from_dict(d) for d in data or ()]
