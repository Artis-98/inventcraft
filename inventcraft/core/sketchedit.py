"""What Inventor's sketch does to geometry already drawn: patterns that stay
linked to what they copy, and Move, Copy, Rotate, Scale, Stretch, Extend,
Split, Fillet and Chamfer.  Numbers in, a changed sketch out; the windows
are in ``ui/sketch_pattern`` and ``ui/sketch_tools``.
"""
from __future__ import annotations

import math
from dataclasses import asdict, dataclass, field
from typing import (Any, Callable, Dict, Iterable, List, Optional, Sequence,
                    Set, Tuple)

Point = Tuple[float, float]
Move = Callable[[float, float], Point]
MOST = 2000                     # occurrences one pattern may have


# --------------------------------------------------------------- patterns


@dataclass
class SketchPattern:
    """Copies of sketch geometry in rows, or round a point, that follow it.

    Every number is an expression, so it can name a parameter or a
    dimension.  ``copies`` says which entity of each occurrence is a copy
    of which: ``[[i, j], {source: copy}]``.
    """

    id: int = 0
    kind: str = "rect"                  # rect or circ
    sources: List[int] = field(default_factory=list)
    # rect: a line gives each direction
    line1: int = 0
    flip1: bool = False
    mid1: bool = False
    count1: str = "2"
    spacing1: str = "10"
    line2: int = 0
    flip2: bool = False
    mid2: bool = False
    count2: str = "2"
    spacing2: str = "10"
    # circ: a point is the axis; count1 and mid1, flip1 are its own
    axis: int = 0
    angle: str = "360"
    # the distance or angle is that of the whole run, shared out
    fitted: bool = False
    # Extents: as many as go inside a closed loop, instead of a count; one
    # is inside with all of it, its middle or its base point
    boundary: List[int] = field(default_factory=list)
    include: str = "whole"              # whole, centre or base
    base: int = 0
    suppressed: List[List[int]] = field(default_factory=list)
    copies: List[Any] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        out = asdict(self)
        out["copies"] = [[list(at), [[int(a), int(b)] for a, b in
                                     made.items()]]
                         for at, made in self.copies]
        return out

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "SketchPattern":
        known = {k: v for k, v in d.items()
                 if k in cls.__dataclass_fields__ and k != "copies"}
        out = cls(**known)
        out.copies = [[(int(at[0]), int(at[1])),
                       {int(a): int(b) for a, b in made}]
                      for at, made in d.get("copies") or []]
        return out

    def expressions(self) -> List[str]:
        if self.kind == "circ":
            return [self.count1, self.angle]
        return [self.count1, self.spacing1] + (
            [self.count2, self.spacing2] if self.line2 else [])


def _value(text, scope) -> float:
    from .params import ExpressionError, evaluate
    try:
        return float(evaluate(str(text), scope or {}))
    except (ExpressionError, TypeError, ValueError):
        raise ValueError("%s is not a value" % (text or "nothing"))


def _count(text, scope) -> int:
    n = int(round(_value(text, scope)))
    if n < 1:
        raise ValueError("a pattern has at least one occurrence")
    return n


def _steps(n: int, middle: bool) -> List[int]:
    """The places along one direction, the original's own being 0."""
    first = -((n - 1) // 2) if middle else 0
    return list(range(first, first + n))


def _unit(sketch, eid: int, at=None) -> Point:
    ent = sketch.entities.get(eid)
    if ent is None or ent.kind != "line":
        raise ValueError("pick a line for the direction")
    a, b = (at(p) if at else sketch.points[p].as_tuple()
            for p in ent.points[:2])
    dx, dy = b[0] - a[0], b[1] - a[1]
    n = math.hypot(dx, dy)
    if n < 1e-12:
        raise ValueError("the direction line has no length")
    return dx / n, dy / n


class Layout:
    """A pattern's numbers worked out: where it has occurrences, and how a
    point gets from the original to each."""

    def __init__(self, sketch, pattern: SketchPattern, scope) -> None:
        self.sketch, self.pattern = sketch, pattern
        p = pattern
        n1 = _count(p.count1, scope)
        sign1 = -1.0 if p.flip1 else 1.0
        if p.kind == "circ":
            if p.axis not in sketch.points:
                raise ValueError("pick a point for the axis")
            whole = _value(p.angle, scope)
            if p.fitted:
                full = abs(abs(whole) - 360.0) < 1e-9
                step = whole / (n1 if full else max(1, n1 - 1))
            else:
                step = whole
            self.step1, self.step2 = math.radians(step) * sign1, 0.0
            second = [0]
        else:
            _unit(sketch, p.line1)
            step = _value(p.spacing1, scope)
            self.step1 = sign1 * (step / max(1, n1 - 1) if p.fitted
                                  else step)
            self.step2, second = 0.0, [0]
            if p.line2:
                _unit(sketch, p.line2)
                n2 = _count(p.count2, scope)
                step = _value(p.spacing2, scope)
                self.step2 = (-1.0 if p.flip2 else 1.0) * (
                    step / max(1, n2 - 1) if p.fitted else step)
                second = _steps(n2, p.mid2)
        first = _steps(n1, p.mid1)
        if p.boundary:
            self.all = self._inside()
            gone = {tuple(s) for s in p.suppressed}
            self.places = [at for at in self.all if at not in gone]
            return
        if len(first) * len(second) > MOST:
            raise ValueError("that is %d occurrences: %d is the most"
                             % (len(first) * len(second), MOST))
        gone = {tuple(s) for s in p.suppressed}
        self.all = [(i, j) for i in first for j in second if (i, j) != (0, 0)]
        self.places = [at for at in self.all if at not in gone]

    def _inside(self) -> List[Tuple[int, int]]:
        """The places the boundary has room for."""
        from .sketch import point_in_polygon
        s, p = self.sketch, self.pattern
        loop = boundary_loop(s, p.boundary)
        shape = [q for e in p.sources for q in s.entity_polyline(e, 24)]
        if not shape:
            return []
        lo = [min(q[k] for q in shape) for k in (0, 1)]
        hi = [max(q[k] for q in shape) for k in (0, 1)]
        middle = ((lo[0] + hi[0]) / 2, (lo[1] + hi[1]) / 2)
        if p.include == "base" and p.base in s.points:
            middle = s.points[p.base].as_tuple()
        tests = shape if p.include == "whole" else [middle]
        if p.kind == "circ":
            if abs(self.step1) < 1e-9:
                raise ValueError("the angle must be more than nothing")
            n = int(math.floor(2 * math.pi / abs(self.step1) + 1e-6))
            spots = [(i, 0) for i in range(1, min(n, MOST))]
        else:
            ux, uy = _unit(s, p.line1)
            a = (ux * self.step1, uy * self.step1)
            b = (-a[1], a[0])
            if p.line2:
                ux, uy = _unit(s, p.line2)
                b = (ux * self.step2, uy * self.step2)
            cross = a[0] * b[1] - a[1] * b[0]
            if abs(cross) < 1e-12:
                raise ValueError("the spacing must be more than nothing, and "
                                 "the two directions not the same")
            i_s, j_s = [], []
            for x, y in loop:
                dx, dy = x - middle[0], y - middle[1]
                i_s.append((dx * b[1] - dy * b[0]) / cross)
                j_s.append((a[0] * dy - a[1] * dx) / cross)
            rows = range(int(math.floor(min(j_s))), int(
                math.ceil(max(j_s))) + 1) if p.line2 else [0]
            columns = range(int(math.floor(min(i_s))),
                            int(math.ceil(max(i_s))) + 1)
            if len(columns) * len(rows) > 20 * MOST:
                raise ValueError("the spacing is too small for that boundary")
            spots = [(i, j) for i in columns for j in rows if (i, j) != (0, 0)]
        out = []
        for at in spots:
            go = self.move(at)
            if all(point_in_polygon(go(*q), loop) for q in tests):
                out.append(at)
                if len(out) > MOST:
                    raise ValueError("more than %d go in there" % MOST)
        return out

    def move(self, place: Tuple[int, int], at=None) -> Move:
        """How a point of the original gets to an occurrence; ``at`` reads
        a point's position, the sketch's own when it is not given."""
        read = at or (lambda pid: self.sketch.points[pid].as_tuple())
        i, j = place
        p = self.pattern
        if p.kind == "circ":
            cx, cy = read(p.axis)
            c, s = math.cos(self.step1 * i), math.sin(self.step1 * i)
            return lambda x, y: (cx + (x - cx) * c - (y - cy) * s,
                                 cy + (x - cx) * s + (y - cy) * c)
        ux, uy = _unit(self.sketch, p.line1, at)
        dx, dy = ux * self.step1 * i, uy * self.step1 * i
        if p.line2:
            ux, uy = _unit(self.sketch, p.line2, at)
            dx, dy = dx + ux * self.step2 * j, dy + uy * self.step2 * j
        return lambda x, y: (x + dx, y + dy)


def boundary_loop(sketch, eids: Sequence[int]) -> List[Point]:
    """The closed outline some entities make, as points round it."""
    eids = [e for e in eids if e in sketch.entities]
    if len(eids) == 1 and sketch.entities[eids[0]].kind in ("circle",
                                                            "ellipse"):
        return sketch.entity_polyline(eids[0], 96)
    left = [sketch.entity_polyline(e, 48) for e in eids]
    if not left:
        raise ValueError("pick a closed loop for the boundary")
    out = list(left.pop(0))
    while left:
        for k, run in enumerate(left):
            if math.dist(run[0], out[-1]) < 1e-4:
                out += run[1:]
            elif math.dist(run[-1], out[-1]) < 1e-4:
                out += run[-2::-1]
            else:
                continue
            left.pop(k)
            break
        else:
            raise ValueError("the boundary is not a closed loop")
    if math.dist(out[0], out[-1]) > 1e-4:
        raise ValueError("the boundary is not a closed loop")
    return out


def add_pattern(sketch, pattern: SketchPattern, scope=None,
                associative: bool = True) -> List[int]:
    """Make a pattern's copies.  Linked, they follow the original from then
    on; otherwise they are plain geometry.  The copies' ids."""
    pattern.sources = [e for e in dict.fromkeys(pattern.sources)
                       if e in sketch.entities]
    if not pattern.sources:
        raise ValueError("pick the geometry to copy")
    layout = Layout(sketch, pattern, scope)
    pattern.copies = []
    for place in layout.places:
        _copy_out(sketch, pattern, layout, place)
    if associative:
        pattern.id = pattern.id or sketch._new_id()
        sketch.patterns[pattern.id] = pattern
    return [c for _at, made in pattern.copies for c in made.values()]


def _copy_out(sketch, pattern, layout, place) -> None:
    made, _points = sketch.copy_entities(pattern.sources, layout.move(place))
    pattern.copies.append([place, dict(zip(pattern.sources, made))])


def _point_pairs(sketch, made: Dict[int, int]) -> Optional[Dict[int, int]]:
    """copy's point -> original's; None when the two no longer match up."""
    out: Dict[int, int] = {}
    back: Dict[int, int] = {}
    for src, copy in made.items():
        a, b = sketch.entities.get(src), sketch.entities.get(copy)
        if a is None or b is None or a.kind != b.kind \
                or len(a.points) != len(b.points):
            return None
        for p, q in zip(a.points, b.points):
            if out.setdefault(q, p) != p or back.setdefault(p, q) != q:
                return None
    return out


def pattern_of(sketch, eid: int) -> Optional[SketchPattern]:
    """The pattern an entity is a copy in, or an original of."""
    for p in sketch.patterns.values():
        if any(eid in made.values() for _at, made in p.copies):
            return p
    return next((p for p in sketch.patterns.values() if eid in p.sources),
                None)


def copies(sketch) -> Set[int]:
    """Every entity that is some pattern's copy."""
    return {c for p in sketch.patterns.values()
            for _at, made in p.copies for c in made.values()}


def release(sketch, eid: int) -> None:
    """Let the occurrence a copy is in go its own way: it is about to be
    trimmed or taken apart, and the pattern would put it straight back."""
    for p in sketch.patterns.values():
        for one in list(p.copies):
            if eid in one[1].values():
                p.copies.remove(one)
                p.suppressed.append(list(one[0]))


def dissolve(sketch, pid: int) -> None:
    """Forget a pattern; what it made stays, as plain geometry."""
    sketch.patterns.pop(pid, None)


def remove_pattern(sketch, pid: int) -> None:
    """Delete a pattern and its copies, the original kept."""
    pattern = sketch.patterns.pop(pid, None)
    for _at, made in (pattern.copies if pattern else []):
        for eid in made.values():
            sketch.remove_entity(eid)


def held_by_patterns(sketch, going: Iterable[int]) -> Set[int]:
    """Which of some entities about to be deleted a pattern cannot do
    without: what it copies, its direction lines, its boundary or the last
    thing with its axis on it.  Inventor keeps those while the pattern is
    there; when all of its copies are going too, so may they."""
    going = set(going)
    left = {pid for e in sketch.entities.values() if e.id not in going
            for pid in e.points}
    held: Set[int] = set()
    for p in sketch.patterns.values():
        members = set(p.sources) | {c for _at, made in p.copies
                                    for c in made.values()}
        if members <= going:
            continue
        held |= going & ({p.line1, p.line2, *p.sources, *p.boundary})
        if p.kind == "circ" and p.axis not in left:
            held |= {e for e in going if e in sketch.entities
                     and p.axis in sketch.entities[e].points}
    return held


def entity_gone(sketch, eid: int) -> None:
    """An entity was removed: patterns copying it stop copying it, and one
    whose direction it gave is let go."""
    for p in list(sketch.patterns.values()):
        if eid in p.sources:
            p.sources.remove(eid)
            for one in p.copies:
                copy = one[1].pop(eid, None)
                if copy is not None:
                    sketch.remove_entity(copy)
        for one in list(p.copies):
            if eid in one[1].values():
                p.copies.remove(one)
                p.suppressed.append(list(one[0]))
        if not p.sources or (p.kind == "rect" and p.line1 == eid) \
                or (p.line2 and p.line2 == eid) or eid in p.boundary:
            sketch.patterns.pop(p.id, None)


def prune(sketch) -> None:
    """Patterns whose axis point has gone are let go."""
    for p in list(sketch.patterns.values()):
        if p.kind == "circ" and p.axis not in sketch.points:
            sketch.patterns.pop(p.id, None)


class Follow:
    """What patterns ask of one solve.

    An occurrence nothing else holds is not worth solving for: it is put
    where the original's copy belongs afterwards.  One that is dimensioned,
    constrained, joined to other geometry or being dragged has its points
    in the solve, each held to the original's, so pulling it pulls the
    original along.
    """

    def __init__(self, sketch, scope, anchors: Iterable[int] = ()) -> None:
        self.sketch = sketch
        self.skip_points: Set[int] = set()
        self.skip_entities: Set[int] = set()
        self.carried: List[Any] = []        # (layout, place, pairs, made)
        self.solved: List[Any] = []
        if not sketch.patterns:
            return
        held_points: Set[int] = set(anchors)
        held_entities: Set[int] = set()
        for c in sketch.constraints.values():
            held_points.update(c.points)
            held_entities.update(c.entities)
        held_points.update(t.point for t in sketch.texts.values())
        held_points.update(p.id for p in sketch.points.values()
                           if p.fixed)
        users: Dict[int, Set[int]] = {}
        for ent in sketch.entities.values():
            for pid in ent.points:
                users.setdefault(pid, set()).add(ent.id)
        # an original, a direction or an axis has to be there to copy
        for p in sketch.patterns.values():
            held_entities.update(p.sources)
            held_entities.update((p.line1, p.line2, *p.boundary))
            held_points.add(p.axis)
        for p in list(sketch.patterns.values()):
            try:
                layout = Layout(sketch, p, scope)
            except ValueError:
                continue                    # as it was, until it is put right
            self._bring_up_to_date(p, layout)
            for place, made in p.copies:
                pairs = _point_pairs(sketch, made)
                if pairs is None:
                    continue
                own = set(made.values())
                loose = not own & held_entities \
                    and not set(pairs) & held_points \
                    and all(users.get(q, own) <= own for q in pairs)
                one = (layout, place, pairs, made)
                if loose:
                    self.carried.append(one)
                    self.skip_points.update(pairs)
                    self.skip_entities.update(own)
                else:
                    self.solved.append(one)

    def _bring_up_to_date(self, p: SketchPattern, layout: Layout) -> None:
        s = self.sketch
        want = set(layout.places)
        for one in list(p.copies):
            place, made = one
            if place in want and set(made) == set(p.sources) \
                    and _point_pairs(s, made) is not None:
                for src, copy in made.items():
                    a, b = s.entities[src], s.entities[copy]
                    b.construction, b.ccw, b.fit = (a.construction, a.ccw,
                                                    a.fit)
                want.discard(place)
                continue
            p.copies.remove(one)
            for eid in made.values():
                s.remove_entity(eid)
        for place in sorted(want):
            _copy_out(s, p, layout, place)

    def residuals(self, at, radius) -> List[float]:
        """How far each solved occurrence is from its original's copy."""
        out: List[float] = []
        for layout, place, pairs, made in self.solved:
            move = layout.move(place, at)
            for copy, src in pairs.items():
                x, y = move(*at(src))
                px, py = at(copy)
                out += [px - x, py - y]
            for src, copy in made.items():
                if self.sketch.entities[src].kind in ("circle", "ellipse"):
                    out.append(radius(copy) - radius(src))
        return out

    def carry(self) -> None:
        """Put the occurrences left out of the solve in their places, as
        loose as what they copy."""
        s = self.sketch
        for layout, place, pairs, made in self.carried:
            move = layout.move(place)
            p = layout.pattern
            loose = (p.axis in s.free_points if p.kind == "circ"
                     else bool({p.line1, p.line2} & s.free_turn))
            for copy, src in pairs.items():
                a, b = s.points[src], s.points[copy]
                b.x, b.y = move(a.x, a.y)
                if src in s.free_points or loose:
                    s.free_points.add(copy)
            for src, copy in made.items():
                s.entities[copy].radius = s.entities[src].radius
                if src in s.free_radii:
                    s.free_radii.add(copy)


# ------------------------------------------- move, copy, rotate and scale


def shift(dx: float, dy: float) -> Move:
    return lambda x, y: (x + dx, y + dy)


def turn(centre: Point, degrees: float) -> Move:
    c, s = math.cos(math.radians(degrees)), math.sin(math.radians(degrees))
    cx, cy = centre
    return lambda x, y: (cx + (x - cx) * c - (y - cy) * s,
                         cy + (x - cx) * s + (y - cy) * c)


def grow(centre: Point, factor: float) -> Move:
    cx, cy = centre
    return lambda x, y: (cx + (x - cx) * factor, cy + (y - cy) * factor)


# the constraints that say something about the sketch's own axes, which a
# turned copy no longer does
UPRIGHT = ("horizontal", "vertical", "distance_x", "distance_y")


def copy_with_relations(sketch, eids: Sequence[int], move: Move,
                        turned: bool = False, factor: float = 1.0
                        ) -> List[int]:
    """Copies of entities, and of what held them to each other: their own
    constraints and dimensions, not those tying them to anything else."""
    eids = [e for e in dict.fromkeys(eids) if e in sketch.entities]
    made, points = sketch.copy_entities(eids, move)
    names = dict(zip(eids, made))
    for e in made:
        if sketch.entities[e].radius:
            sketch.entities[e].radius *= abs(factor)
    for c in list(sketch.constraints.values()):
        if not (c.points or c.entities) or c.kind in ("fix", "ground") \
                or any(p not in points for p in c.points) \
                or any(e not in names for e in c.entities):
            continue
        if turned and (c.kind in UPRIGHT or (c.kind == "angle"
                                             and len(c.entities) == 1)):
            continue
        if factor != 1.0 and c.is_dimension and c.kind != "angle":
            continue
        cid = sketch.add_constraint(
            c.kind, points=[points[p] for p in c.points],
            entities=[names[e] for e in c.entities], value=c.value,
            expression=c.expression)
        new = sketch.constraints[cid]
        new.driving, new.flip = c.driving, c.flip
        new.linear_diameter = c.linear_diameter
        new.label_offset = c.label_offset
        new.label_along = c.label_along
    return made


def points_of(sketch, eids: Sequence[int], pids: Sequence[int] = ()
              ) -> List[int]:
    out = dict.fromkeys(p for p in pids if p in sketch.points)
    for e in eids:
        if e in sketch.entities:
            out.update(dict.fromkeys(sketch.entities[e].points))
    return list(out)


RELAX = ("never", "no_equation", "always")
BREAK = ("never", "always")


def in_the_way(sketch, scope=None) -> Tuple[List[int], List[int]]:
    """(dimensions, constraints) the sketch as it stands does not meet."""
    layout, x = sketch._variable_map()
    bad = sketch._find_conflicts(sketch._index(layout),
                                 sketch.dimension_scope(scope), x)
    dims = [c for c in bad if sketch.constraints[c].is_dimension]
    return dims, [c for c in bad if c not in dims]


def transform(sketch, eids: Sequence[int], move: Move, scope=None,
              pids: Sequence[int] = (), factor: float = 1.0,
              relax: str = "never", break_: str = "never",
              apart: bool = False) -> Tuple[int, int]:
    """Move, Rotate, Scale or Stretch what is picked, in place.

    ``relax`` says what becomes of dimensions in the way: kept, so the
    sketch gives as far as they let it; given the size they now read
    ("always"), or only those that are plain numbers ("no_equation").
    ``break_`` "always" removes constraints in the way, and with ``apart``
    comes away from geometry that shares its end points.  Returns how many
    of each were changed.
    """
    for e in eids:
        release(sketch, e)
    eids = [e for e in dict.fromkeys(eids) if e in sketch.entities]
    if apart and break_ == "always":
        _come_apart(sketch, eids)
    moving = points_of(sketch, eids, pids)
    if not moving:
        raise ValueError("pick what to move")
    shadows = sketch.projected_entities()
    if any(e in shadows for e in eids):
        raise ValueError("projected geometry follows the model: it cannot "
                         "be moved here")
    targets = {}
    for pid in moving:
        p = sketch.points[pid]
        if p.origin:
            continue
        if p.fixed:
            if break_ != "always":
                continue
            p.fixed = False
            for c in [c for c in sketch.constraints.values()
                      if c.kind in ("fix", "ground") and pid in c.points]:
                sketch.constraints.pop(c.id)
        targets[pid] = move(p.x, p.y)
    for pid, (x, y) in targets.items():
        sketch.points[pid].x, sketch.points[pid].y = x, y
    if factor != 1.0:
        for e in eids:
            sketch.entities[e].radius *= abs(factor)
    dims, relations = in_the_way(sketch, scope)
    changed = broken = 0
    if break_ == "always":
        for cid in relations:
            sketch.constraints.pop(cid, None)
            broken += 1
    for cid in dims:
        c = sketch.constraints[cid]
        if relax == "always" or (relax == "no_equation"
                                 and not c.expression):
            c.value, c.expression = sketch.measure(c), ""
            if c.kind in ("distance_x", "distance_y"):
                a, b = (sketch.points[p] for p in c.points)
                c.value = (b.x - a.x) if c.kind == "distance_x" \
                    else (b.y - a.y)
            changed += 1
    # what is kept still holds: the geometry goes as near as it lets it
    sketch.solve(scope, anchors=targets)
    return changed, broken


def _come_apart(sketch, eids: Sequence[int]) -> None:
    """Give picked entities end points of their own where they share them
    with something that is staying."""
    mine = set(eids)
    fresh: Dict[int, int] = {}
    for pid in points_of(sketch, eids):
        if any(pid in e.points for e in sketch.entities.values()
               if e.id not in mine) or sketch.points[pid].origin:
            p = sketch.points[pid]
            fresh[pid] = sketch.add_point(p.x, p.y)
    for e in eids:
        ent = sketch.entities[e]
        ent.points = [fresh.get(p, p) for p in ent.points]


# --------------------------------------------------------- extend and split


def extension(sketch, eid: int, click: Point) -> Optional[Dict[str, Any]]:
    """Where Extend would take the end of a line or an arc nearest a click:
    to the first thing in its way, or with nothing there, to where the
    first line or arc would be if it ran on.  None when it meets nothing."""
    return (_extension(sketch, eid, click, False)
            or _extension(sketch, eid, click, True))


def _extension(sketch, eid: int, click: Point, run_on: bool
               ) -> Optional[Dict[str, Any]]:
    from . import trim

    def across(o):
        line = trim._line(sketch, o)
        return trim.run_on(sketch, line) if run_on else line

    def reaches(o, p):
        return run_on or trim._on_arc(sketch, o, p)
    ent = sketch.entities.get(eid)
    if ent is None or ent.kind not in ("line", "arc"):
        return None
    end = 1 if trim._param(sketch, eid, click) > 0.5 else 0
    best = None
    others = [o for o in sketch.entities.values() if o.id != eid]
    if ent.kind == "line":
        a, b = trim._line(sketch, eid)
        tip, tail = (b, a) if end else (a, b)
        length = math.dist(a, b)
        if length < 1e-12:
            return None
        ux, uy = (tip[0] - tail[0]) / length, (tip[1] - tail[1]) / length
        reach = 0.0
        for p in sketch.points.values():
            reach = max(reach, math.dist(tip, (p.x, p.y)))
        for o in others:
            reach = max(reach, 4 * o.radius)
        ray = (tip, (tip[0] + ux * (2 * reach + 1),
                     tip[1] + uy * (2 * reach + 1)))
        for o in others:
            if o.kind == "line":
                hits = trim._line_line(ray, across(o.id))
            elif o.kind in ("circle", "arc"):
                centre, r = trim._circle(sketch, o.id)
                hits = [p for p in trim._line_circle(ray, centre, r)
                        if reaches(o.id, p)]
            else:
                poly = sketch.entity_polyline(o.id, 64)
                hits = [p for s in zip(poly, poly[1:])
                        for p in trim._line_line(ray, s)]
            for p in hits:
                d = math.dist(tip, p)
                if d > 1e-6 and (best is None or d < best[0]):
                    best = (d, p, o.id)
        if best is None:
            return None
        return {"end": end, "to": best[1], "at": best[2],
                "path": [tip, best[1]]}
    centre, r = trim._circle(sketch, eid)
    a0, a1 = sketch.arc_angles(eid)
    way = 1.0 if (a1 >= a0) == bool(end) else -1.0
    start = a1 if end else a0
    room = 2 * math.pi - abs(a1 - a0)
    for o in others:
        if o.kind == "line":
            hits = trim._line_circle(across(o.id), centre, r)
        elif o.kind in ("circle", "arc"):
            c2, r2 = trim._circle(sketch, o.id)
            hits = [p for p in trim._circle_circle(centre, r, c2, r2)
                    if reaches(o.id, p)]
        else:
            poly = sketch.entity_polyline(o.id, 64)
            hits = [p for s in zip(poly, poly[1:])
                    for p in trim._line_circle(s, centre, r)]
        for p in hits:
            turned = (way * (math.atan2(p[1] - centre[1], p[0] - centre[0])
                             - start)) % (2 * math.pi)
            if 1e-6 < turned < room - 1e-6 and (best is None
                                                or turned < best[0]):
                best = (turned, p, o.id)
    if best is None:
        return None
    path = [(centre[0] + r * math.cos(start + way * best[0] * k / 24),
             centre[1] + r * math.sin(start + way * best[0] * k / 24))
            for k in range(25)]
    return {"end": end, "to": best[1], "at": best[2], "path": path}


def extend(sketch, eid: int, click: Point) -> bool:
    """Inventor's Extend: the end nearest the click run on to the first
    thing in its way, and held on it.  Refused, as there, with a dimension
    on that end: it would have to go."""
    from . import trim
    found = extension(sketch, eid, click)
    if found is None:
        return False
    ent = sketch.entities[eid]
    slot = found["end"] + (0 if ent.kind == "line" else 1)
    old = ent.points[slot]
    if any(c.is_dimension and c.driving and old in c.points
           for c in sketch.constraints.values()):
        raise ValueError("That curve has a dimension on it. Remove the "
                         "dimension to extend it.")
    release(sketch, eid)
    ent = sketch.entities[eid]
    old = ent.points[slot]
    pid = sketch.add_point(*found["to"])
    ent.points[slot] = pid
    trim._let_go(sketch, old)
    trim._hold(sketch, pid, eid, found["at"])
    return True


def split(sketch, eid: int, click: Point) -> List[int]:
    """Inventor's Split: a line or an arc made two at the crossing nearest
    the click, a circle two arcs.  With nothing crossing it, where a line
    would if it ran on.  The pieces; none when there is no such place."""
    from . import trim
    ent = sketch.entities.get(eid)
    if ent is None or ent.kind not in ("line", "arc", "circle"):
        return []
    found = trim.limits(sketch, eid)
    if ent.kind == "circle":
        if len(found) < 2:
            return []
        release(sketch, eid)
        here = trim._param(sketch, eid, click)

        def away(t):
            d = abs(t - here) % (2 * math.pi)
            return min(d, 2 * math.pi - d)
        (t1, by1), (t2, by2) = sorted(sorted(
            found, key=lambda f: away(f[0]))[:2])
        p1 = sketch.add_point(*trim._at(sketch, eid, t1))
        p2 = sketch.add_point(*trim._at(sketch, eid, t2))
        from .sketch import Entity
        ent.kind, ent.ccw = "arc", True
        ent.points = [ent.points[0], p1, p2]
        new = sketch._new_id()
        sketch.entities[new] = Entity(new, "arc", [ent.points[0], p2, p1],
                                      radius=ent.radius,
                                      construction=ent.construction)
        trim._hold(sketch, p1, eid, by1)
        trim._hold(sketch, p2, eid, by2)
        return [eid, new]
    if not found:
        return []
    release(sketch, eid)
    here = trim._param(sketch, eid, click)
    t, by = min(found, key=lambda f: abs(f[0] - here))
    new = trim._split_off(sketch, eid, trim._at(sketch, eid, t),
                          ent.points[-1])
    # both pieces end on the one point
    joint = sketch.entities[new].points[-2]
    ent.points[-1] = joint
    trim._hold(sketch, joint, eid, by)
    return [eid, new]


# -------------------------------------------------------- fillet, chamfer


def _corner(sketch, e1: int, e2: int, near: Optional[Tuple[Point, Point]]
            ) -> Dict[str, Any]:
    """Two lines and where they meet, or would: which end of each goes to
    the corner, and which way each runs from it."""
    from . import trim
    a, b = sketch.entities.get(e1), sketch.entities.get(e2)
    if a is None or b is None or a.kind != "line" or b.kind != "line" \
            or e1 == e2:
        raise ValueError("pick two lines")
    (p, q), (r, s) = trim._line(sketch, e1), trim._line(sketch, e2)
    d1, d2 = (q[0] - p[0], q[1] - p[1]), (s[0] - r[0], s[1] - r[1])
    cross = d1[0] * d2[1] - d1[1] * d2[0]
    if abs(cross) < 1e-9 * max(math.hypot(*d1) * math.hypot(*d2), 1e-12):
        raise ValueError("those lines are parallel")
    t = ((r[0] - p[0]) * d2[1] - (r[1] - p[1]) * d2[0]) / cross
    corner = (p[0] + d1[0] * t, p[1] + d1[1] * t)
    out = {"corner": corner, "ends": [], "ways": [], "room": []}
    for k, (one, two) in enumerate(((p, q), (r, s))):
        # the side that stays is the one clicked, else the longer
        far = 1 if math.dist(two, corner) >= math.dist(one, corner) else 0
        inside = min(math.dist(one, corner), math.dist(two, corner)) > 1e-6 \
            and abs(math.dist(one, corner) + math.dist(two, corner)
                    - math.dist(one, two)) < 1e-6
        if near and inside:
            u = (two[0] - one[0], two[1] - one[1])
            far = 1 if ((near[k][0] - corner[0]) * u[0]
                        + (near[k][1] - corner[1]) * u[1]) > 0 else 0
        keep = two if far else one
        length = math.dist(keep, corner)
        if length < 1e-9:
            raise ValueError("there is no corner there")
        out["ends"].append(1 - far)
        out["ways"].append(((keep[0] - corner[0]) / length,
                            (keep[1] - corner[1]) / length))
        out["room"].append(length)
    return out


def _cut_corner(sketch, eids, found, setbacks) -> List[int]:
    """Both lines brought back from the corner, to points of their own."""
    from . import trim
    for back, room in zip(setbacks, found["room"]):
        if back >= room - 1e-9:
            raise ValueError("that is too big for the lines")
    out = []
    for e in eids:
        release(sketch, e)
    for e, end, way, back in zip(eids, found["ends"], found["ways"],
                                 setbacks):
        ent = sketch.entities[e]
        old = ent.points[end]
        pid = sketch.add_point(found["corner"][0] + way[0] * back,
                               found["corner"][1] + way[1] * back)
        ent.points[end] = pid
        out.append((pid, old))
    for pid, old in out:
        # a length measured to the corner is measured to the cut now
        for e in eids:
            other = [p for p in sketch.entities[e].points if p != pid]
            for c in sketch.constraints.values():
                if old in c.points and pid in sketch.entities[e].points \
                        and set(c.points) - {old} <= set(other) \
                        and c.kind in ("distance", "distance_x",
                                       "distance_y"):
                    c.points = [pid if p == old else p for p in c.points]
                    if not c.expression:
                        a, b = (sketch.points[p] for p in c.points)
                        c.value = {"distance": math.hypot(b.x - a.x,
                                                          b.y - a.y),
                                   "distance_x": b.x - a.x,
                                   "distance_y": b.y - a.y}[c.kind]
        trim._let_go(sketch, old)
    return [pid for pid, _old in out]


def fillet(sketch, e1: int, e2: int, radius: float,
           near: Optional[Tuple[Point, Point]] = None) -> int:
    """An arc in the corner of two lines, tangent to both; they need not
    reach each other.  The arc."""
    if radius <= 1e-9:
        raise ValueError("the radius must be more than nothing")
    found = _corner(sketch, e1, e2, near)
    ua, ub = found["ways"]
    angle = math.acos(max(-1.0, min(1.0, ua[0] * ub[0] + ua[1] * ub[1])))
    back = radius / math.tan(angle / 2.0)
    pa, pb = _cut_corner(sketch, (e1, e2), found, (back, back))
    mx, my = ua[0] + ub[0], ua[1] + ub[1]
    n = math.hypot(mx, my)
    reach = radius / math.sin(angle / 2.0)
    cx = found["corner"][0] + mx / n * reach
    cy = found["corner"][1] + my / n * reach
    from .sketch import Entity
    centre = sketch.add_point(cx, cy)
    a, b = sketch.points[pa], sketch.points[pb]
    sweep = (math.atan2(b.y - cy, b.x - cx)
             - math.atan2(a.y - cy, a.x - cx)) % (2 * math.pi)
    eid = sketch._new_id()
    sketch.entities[eid] = Entity(
        eid, "arc", [centre, pa, pb] if sweep < math.pi
        else [centre, pb, pa], radius=radius, ccw=True)
    for e in (e1, e2):
        sketch.add_constraint("tangent", entities=[e, eid])
    return eid


def chamfer(sketch, e1: int, e2: int, first: float,
            second: Optional[float] = None, angle: Optional[float] = None,
            near: Optional[Tuple[Point, Point]] = None) -> Tuple[int, Point]:
    """A line across the corner of two lines: the same distance along both,
    two distances, or a distance along the first and the angle the cut
    makes with it.  The line, and where the corner was."""
    if first <= 1e-9 or (second is not None and second <= 1e-9):
        raise ValueError("the distance must be more than nothing")
    found = _corner(sketch, e1, e2, near)
    if angle is not None:
        ua, ub = found["ways"]
        between = math.acos(max(-1.0, min(1.0, ua[0] * ub[0]
                                          + ua[1] * ub[1])))
        a = math.radians(angle)
        if not 1e-6 < a < math.pi - between - 1e-6:
            raise ValueError("the cut at that angle misses the other line")
        second = first * math.sin(a) / math.sin(math.pi - between - a)
    pa, pb = _cut_corner(sketch, (e1, e2), found,
                         (first, first if second is None else second))
    from .sketch import Entity
    eid = sketch._new_id()
    sketch.entities[eid] = Entity(eid, "line", [pa, pb])
    return eid, found["corner"]
