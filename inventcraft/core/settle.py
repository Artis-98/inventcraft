"""Where a sketch goes when a constraint is put on it, or a dimension's
value is changed.

The equations alone leave that open, and the nearest answer shares the move
out between everything they mention: a line and a circle made tangent both
moved, and the circle grew.  Inventor leaves the first of the two where it
is and brings the other to it, whole.  So the same equations are solved with
more held than they ask for, and with less each time they cannot be met:
first the shape of everything, then only the way the lines run, their
lengths, the radii, and at last nothing.
"""
from __future__ import annotations

import math
import time
from typing import Dict, List, Optional, Set

# how long to look for the best of them before taking the nearest answer
PATIENCE = 1.5
MET = 1e-6
ITERATIONS = 25

SHAPES = ("whole", "ways", "lengths", "radii", "")


class Held:
    """What is kept as it was drawn, as residuals beside the sketch's own."""

    def __init__(self, sketch, stay: Set[int], shape: str, sized: Set[int],
                 level: Set[int] = frozenset(), upright: Set[int] = frozenset()
                 ) -> None:
        s = sketch
        self.points = [(p, s.points[p].x, s.points[p].y) for p in stay
                       if p in s.points]
        self.xs = [(p, s.points[p].x) for p in upright if p in s.points]
        self.ys = [(p, s.points[p].y) for p in level if p in s.points]
        self.radii = [(e.id, e.radius) for e in s.entities.values()
                      if shape and e.kind in ("circle", "arc", "ellipse")
                      and e.id not in sized]
        self.lines = []
        self.shape = shape
        for e in s.entities.values():
            if e.kind != "line" or shape in ("", "radii"):
                continue
            if shape == "ways" and e.construction:
                continue        # a diagonal turns as its rectangle widens
            a, b = s.points[e.points[0]], s.points[e.points[1]]
            dx, dy = b.x - a.x, b.y - a.y
            long = math.hypot(dx, dy)
            if long > 1e-9 and not (shape == "lengths" and e.id in sized):
                self.lines.append((a.id, b.id, dx, dy, long,
                                   shape == "whole" and e.id not in sized))

    def rows(self, P, R) -> List[float]:
        out: List[float] = []
        for p, x, y in self.points:
            px, py = P(p)
            out += [px - x, py - y]
        out += [P(p)[0] - x for p, x in self.xs]
        out += [P(p)[1] - y for p, y in self.ys]
        out += [R(e) - r for e, r in self.radii]
        for a, b, dx, dy, long, whole in self.lines:
            (ax, ay), (bx, by) = P(a), P(b)
            ex, ey = bx - ax, by - ay
            if whole:
                out += [ex - dx, ey - dy]
            elif self.shape == "lengths":
                out.append(math.hypot(ex, ey) - long)
            else:
                out.append((ex * dy - ey * dx) / long)
        return out


    def reach(self):
        """What each of those rows looks at, in their order: (points,
        entities)."""
        out = [([p], []) for p, _x, _y in self.points for _ in range(2)]
        out += [([p], []) for p, _x in self.xs]
        out += [([p], []) for p, _y in self.ys]
        out += [([], [e]) for e, _r in self.radii]
        for a, b, _dx, _dy, _long, whole in self.lines:
            out += [([a, b], [])] * (2 if whole else 1)
        return out


def _line_between(s, a: int, b: int) -> Optional[int]:
    return next((e.id for e in s.entities.values() if e.kind == "line"
                 and set(e.points) == {a, b}), None)


def _tries(s, c):
    """What stays for a constraint, best first: ``(points, sized, level,
    upright)``.  The points that stay; what it gives a new size; and the
    points that keep their height, or how far along they are."""
    ents = [s.entities[e] for e in c.entities if e in s.entities]
    pts = list(c.points)
    kind = c.kind
    out = []

    def ends(ent):
        return set(ent.points)

    if kind in ("parallel", "perpendicular", "collinear") and len(ents) > 1:
        out.append((ends(ents[0]), set()))
    elif kind == "equal" and len(ents) > 1:
        sized = {ents[1].id}
        out.append((ends(ents[0]) | {ents[1].points[0]}, sized))
        out.append((ends(ents[0]), sized))
    elif kind in ("tangent", "concentric") and len(ents) > 1:
        # a line stays whichever was picked first
        first = next((e for e in ents if e.kind == "line"), ents[0])
        out.append((ends(first), set()))
    elif kind == "coincident" and len(pts) > 1:
        out.append((set(s.points) - {pts[1]}, set()))
        out.append(({pts[0]}, set()))
    elif kind in ("horizontal", "vertical") and len(pts) > 1:
        out.append(({pts[0]}, set()))
    elif kind == "point_on" and pts:
        out.append(({pts[0]}, set()))
    elif kind == "midpoint" and ents:
        out.append((ends(ents[0]), set()))
    elif kind == "symmetric" and ents:
        stay = ends(ents[-1])
        if pts:
            out.append((stay | {pts[0]}, set()))
        else:
            out.append((stay | ends(ents[0]),
                        {ents[1].id} if ents[1].kind != "line" else set()))
        out.append((stay, set()))
    elif kind in ("radius", "diameter") and ents:
        out.append(({ents[0].points[0]}, {ents[0].id}))
    elif kind == "radial_gap" and len(ents) > 1:
        out.append((set(), {ents[1].id}))
    elif kind == "angle" and ents:
        # the second line stays, and the first swings on its start
        if len(ents) > 1:
            out.append((ends(ents[1]) | {ents[0].points[0]}, set()))
            out.append((ends(ents[1]), set()))
        out.append(({ents[0].points[0]}, set()))
    elif kind in ("distance", "distance_x", "distance_y") and len(pts) > 1:
        line = _line_between(s, *pts[:2])
        sized = {line} if line is not None else set()
        first = pts[0]
        if kind == "distance":
            a, b = s.points[pts[0]], s.points[pts[1]]
            if line is not None and (b.x, b.y) < (a.x, a.y):
                first = pts[1]
        level = {pts[1]} if line is not None and kind == "distance_x" else ()
        upright = {pts[1]} if line is not None and kind == "distance_y" \
            else ()
        out.append(({first}, sized, set(level), set(upright)))
    elif kind == "distance_pl" and len(pts) > 2:
        line = _line_between(s, pts[1], pts[2])
        # two lines, or a circle and a line: the line measured from stays;
        # a point of something else: the point does
        a, b = s.points[pts[1]], s.points[pts[2]]
        dx, dy = b.x - a.x, b.y - a.y
        beside = any(
            (e.kind in ("circle", "arc") and e.points[0] == pts[0])
            or (e.kind == "line" and pts[0] in e.points and abs(
                (s.points[e.points[1]].x - s.points[e.points[0]].x) * dy
                - (s.points[e.points[1]].y - s.points[e.points[0]].y) * dx)
                <= 1e-6 * (dx * dx + dy * dy))
            for e in s.entities.values() if e.id != line)
        one, other = {pts[1], pts[2]}, {pts[0]}
        out.append((one if beside else other, set()))
        out.append((other if beside else one, set()))
    sized = out[-1][1] if out else set()
    out.append((set(), sized))
    return [t + (set(),) * (4 - len(t)) for t in out]


def _part(sketch, c):
    """The piece of a sketch that a constraint can move: what it is on, and
    all that is tied to that.  Held points tie nothing together."""
    from .sketch import Sketch
    if sketch.patterns or sketch.projections:
        return sketch
    parent: Dict[object, object] = {}

    def root(k):
        while parent.setdefault(k, k) != k:
            parent[k] = parent[parent[k]]
            k = parent[k]
        return k

    def keys(points, entities):
        out = [("e", e) for e in entities]
        for e in entities:
            ent = sketch.entities.get(e)
            points = list(points) + (list(ent.points) if ent else [])
        return out + [("p", p) for p in points if p in sketch.points
                      and not sketch.points[p].fixed]

    groups = [keys(e.points, [e.id]) for e in sketch.entities.values()]
    groups += [keys(k.points, k.entities)
               for k in sketch.constraints.values()]
    for group in groups:
        for k in group[1:]:
            parent[root(k)] = root(group[0])
    mine = {root(k) for k in keys(c.points, c.entities)}
    part = Sketch.__new__(Sketch)
    part.__dict__ = dict(sketch.__dict__)
    part.entities = {i: e for i, e in sketch.entities.items()
                     if root(("e", i)) in mine}
    part.constraints = {
        i: k for i, k in sketch.constraints.items()
        if any(root(q) in mine for q in keys(k.points, k.entities))}
    wanted = {p for e in part.entities.values() for p in e.points}
    wanted |= {p for k in part.constraints.values() for p in k.points}
    part.points = {i: p for i, p in sketch.points.items() if i in wanted}
    return part


def settle(sketch, cid: int, scope: Optional[Dict[str, float]] = None
           ) -> bool:
    """Solve a sketch one of whose constraints is new or has a new value,
    moving what Inventor would.  True when it converged."""
    c = sketch.constraints.get(cid)
    if c is None or not c.driving:
        return sketch.solve(scope)
    s = _part(sketch, c)
    whole, scope = scope, sketch.dimension_scope(scope)
    points = {p.id: (p.x, p.y) for p in s.points.values()}
    radii = {e.id: e.radius for e in s.entities.values()}

    def back() -> None:
        for pid, (x, y) in points.items():
            s.points[pid].x, s.points[pid].y = x, y
        for eid, r in radii.items():
            s.entities[eid].radius = r

    was = sizes(s)
    begun = time.perf_counter()
    try:
        tries = _tries(s, c)
    except (KeyError, IndexError):
        tries = []
    for stay, sized, level, upright in tries:
        for shape in SHAPES:
            if time.perf_counter() - begun > PATIENCE:
                break
            if not (stay or shape):
                continue
            s._held = Held(s, stay, shape, sized, level, upright)
            try:
                good = s.solve(scope, max_iter=ITERATIONS)
            finally:
                s._held = None
            if good and not crushed(s, was) and s.solve(scope):
                return s is sketch or sketch.solve(whole)
            back()
    return sketch.solve(whole)


# ------------------------------------------------- what cannot be put on one

def repeated(sketch, kind: str, points=(), entities=()) -> bool:
    """Whether a sketch already has this very constraint."""

    def seen(points, entities):
        points, entities = list(points or ()), list(entities or ())
        if kind == "distance_pl":       # a point, and the line it is from
            return points[:1] + sorted(points[1:]), sorted(entities)
        if kind == "symmetric":         # the mirror line is last
            return sorted(points), sorted(entities[:-1]) + entities[-1:]
        return sorted(points), sorted(entities)

    wanted = seen(points, entities)
    return any(c.kind == kind and c.driving
               and seen(c.points, c.entities) == wanted
               for c in sketch.constraints.values())


def sizes(sketch) -> Dict[int, float]:
    """How long each line is and how big each round thing."""
    out = {}
    for e in sketch.entities.values():
        if e.kind == "line":
            a, b = (sketch.points[p] for p in e.points[:2])
            out[e.id] = math.hypot(b.x - a.x, b.y - a.y)
        elif e.kind in ("circle", "arc"):
            out[e.id] = abs(e.radius)
    return out


def crushed(sketch, before: Dict[int, float]) -> bool:
    """Whether something that had a size has been squashed to nothing: a
    line made both horizontal and vertical meets both as a point."""
    now = sizes(sketch)
    return any(size > 1e-4 and now.get(eid, size) < 1e-5 * max(1.0, size)
               for eid, size in before.items())
