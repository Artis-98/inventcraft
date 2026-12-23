"""Exploded views of an assembly, with steps, for drawings and manuals.

An exploded view is a list of moves kept in the assembly.  Each move takes
some components and slides them along a direction, or turns them about an
axis, and belongs to a step.  Nothing about the assembly itself changes: a
move is only how a component is *shown*, applied on top of where it really
sits, so the constraints, the parts list and every drawing of the assembled
machine stay exactly as they are.

Steps are the order things go together, the way an instruction sheet counts
them: step 1 goes on first.  So an exploded view can be shown three ways,

    assembled        no moves at all
    exploded         every move: the whole machine pulled apart
    step n           what an instruction page shows: everything of the
                     steps before n in place, step n's parts pulled out
                     along their moves, ready to go on, and nothing of the
                     steps after it

A component with no move in any step is the base, there from the start.  A
move of no distance is allowed: it says "this goes on in step n" for a part
that needs no pulling out, a screw seen end on, say.

Each moved component leaves a trail: a line from where it sits to where it
has been pulled, the dashed line exploded drawings are read by.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

import numpy as np

from .constraints3d import PLANE

MOVE = "move"
TURN = "turn"

ASSEMBLED = ""            # a view's exploded name when it is not exploded


def _unit(v: Sequence[float]) -> List[float]:
    v = [float(c) for c in v][:3] + [0.0] * max(0, 3 - len(v))
    n = math.sqrt(sum(c * c for c in v))
    if n < 1e-12:
        return [0.0, 0.0, 1.0]
    return [c / n for c in v]


@dataclass
class Move:
    """Components slid ``distance`` mm along ``direction``, or turned
    ``distance`` degrees about the axis through ``origin`` along it."""

    id: int = 0
    step: int = 1
    occurrences: List[int] = field(default_factory=list)
    kind: str = MOVE
    direction: List[float] = field(default_factory=lambda: [0.0, 0.0, 1.0])
    distance: float = 0.0
    origin: List[float] = field(default_factory=lambda: [0.0, 0.0, 0.0])
    trail: bool = True
    # components taken along without going on in this step: the bolts
    # still in a bracket pulled away in step 1, put in it in step 2
    carry: List[int] = field(default_factory=list)

    def moved(self) -> List[int]:
        return list(self.occurrences) + [c for c in self.carry
                                         if c not in self.occurrences]

    def matrix(self) -> np.ndarray:
        """As a 4 x 4 transform, in the assembly's coordinates."""
        out = np.eye(4)
        d = np.array(_unit(self.direction))
        if self.kind == TURN:
            a = math.radians(self.distance)
            k = np.array([[0, -d[2], d[1]], [d[2], 0, -d[0]],
                          [-d[1], d[0], 0]])
            R = np.eye(3) + math.sin(a) * k + (1 - math.cos(a)) * (k @ k)
            o = np.array(self.origin[:3], float)
            out[:3, :3] = R
            out[:3, 3] = o - R @ o
        else:
            out[:3, 3] = d * self.distance
        return out

    def to_dict(self) -> Dict[str, Any]:
        out = {"id": self.id, "step": self.step,
               "occurrences": list(self.occurrences), "kind": self.kind,
               "direction": list(self.direction), "distance": self.distance}
        if self.kind == TURN:
            out["origin"] = list(self.origin)
        if not self.trail:
            out["trail"] = False
        if self.carry:
            out["carry"] = list(self.carry)
        return out

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "Move":
        return cls(id=int(d.get("id", 0)), step=max(1, int(d.get("step", 1))),
                   occurrences=[int(o) for o in d.get("occurrences", [])],
                   kind=TURN if d.get("kind") == TURN else MOVE,
                   direction=_unit(d.get("direction", [0, 0, 1])),
                   distance=float(d.get("distance", 0.0)),
                   origin=[float(v) for v in
                           (d.get("origin") or [0, 0, 0])][:3],
                   trail=bool(d.get("trail", True)),
                   carry=[int(o) for o in d.get("carry") or []])


@dataclass
class ExplodedView:
    """A named set of moves; see the module's notes."""

    name: str = "Exploded"
    moves: List[Move] = field(default_factory=list)
    # what each step is called, when somebody has said: step -> text
    titles: Dict[int, str] = field(default_factory=dict)
    trails: bool = True

    # ------------------------------------------------------------ steps

    def steps(self) -> List[int]:
        return sorted({m.step for m in self.moves})

    def last_step(self) -> int:
        return max((m.step for m in self.moves), default=0)

    def step_of(self, occurrence_id: int) -> int:
        """The step a component goes on in: its first move's, or 0 for
        the base, there from the start."""
        found = [m.step for m in self.moves if occurrence_id in m.occurrences]
        return min(found) if found else 0

    def in_step(self, step: int) -> List[int]:
        """The components that go on in a step, in the order first met."""
        out: List[int] = []
        for move in self.moves:
            for oid in move.occurrences:
                if oid not in out and self.step_of(oid) == step:
                    out.append(oid)
        return out

    # ----------------------------------------------------------- showing

    def _applied(self, step: Optional[int]) -> List[Move]:
        """The moves that are applied: all of them for the whole view; for
        a step, that step's and every later one's, in step order.  What
        happens after a step has not happened yet at it: a spool built in
        steps 3 to 5 and dropped into its stand in step 6 is shown beside
        the stand until then, not already in it."""
        if step is None or step <= 0:
            return list(self.moves)
        later = [m for m in self.moves if m.step >= step]
        return sorted(later, key=lambda m: m.step)

    def shown(self, occurrence_ids: Iterable[int],
              step: Optional[int] = None) -> List[int]:
        """Which components are on show: at a step, nothing of the steps
        after it."""
        ids = list(occurrence_ids)
        if step is None or step <= 0:
            return ids
        return [o for o in ids if self.step_of(o) <= step]

    def transforms(self, step: Optional[int] = None
                   ) -> Dict[int, np.ndarray]:
        """Each moved component's extra transform, 4 x 4, applied on top
        of where it sits: the whole view's, or a step's."""
        out: Dict[int, np.ndarray] = {}
        for move in self._applied(step):
            m = move.matrix()
            for oid in move.moved():
                out[oid] = m @ out.get(oid, np.eye(4))
        return out

    def trails_of(self, centres: Dict[int, Sequence[float]],
                  step: Optional[int] = None
                  ) -> List[Tuple[int, int, List[Tuple[float, float, float]]]]:
        """(component, step, path) for each trail to draw: the path its
        middle takes from where it sits, move by move.  A turn is drawn as
        an arc."""
        if not self.trails:
            return []
        paths: Dict[int, List[np.ndarray]] = {}
        steps: Dict[int, int] = {}
        for move in self._applied(step):
            m = move.matrix()
            # a later step's move only carries this step's picture along:
            # its own trail belongs on its own page
            pending = step is not None and step > 0 and move.step > step
            for oid in move.moved() if pending else move.carry:
                # taken along: its trail, if any yet, goes with it, and it
                # starts from where it has been carried to
                if oid in centres and (pending
                                       or oid not in move.occurrences):
                    path = paths.setdefault(
                        oid, [np.array(centres[oid], float)])
                    paths[oid] = [m[:3, :3] @ p + m[:3, 3] for p in path]
            for oid in ([] if pending else move.occurrences):
                if oid not in centres:
                    continue
                path = paths.setdefault(
                    oid, [np.array(centres[oid], float)])
                here = path[-1]
                if move.kind == TURN:
                    for k in range(1, 13):
                        part = Move(kind=TURN, direction=move.direction,
                                    distance=move.distance * k / 12,
                                    origin=move.origin).matrix()
                        path.append(part[:3, :3] @ here + part[:3, 3])
                else:
                    path.append(m[:3, :3] @ here + m[:3, 3])
                if move.trail:
                    steps[oid] = move.step
        out = []
        for oid, path in paths.items():
            if oid not in steps or len(path) < 2:
                continue
            if np.linalg.norm(path[-1] - path[0]) < 1e-6:
                continue
            out.append((oid, steps[oid], [tuple(map(float, p))
                                          for p in path]))
        return out

    def turns_of(self, centres: Dict[int, Sequence[float]],
                 sizes: Dict[int, float], step: Optional[int] = None,
                 sweep: float = 270.0
                 ) -> List[Tuple[int, int, List[Tuple[float, float, float]]]]:
        """(component, step, arc) for each turn to show: a proper arc
        round the turn's axis, beside the part, the way it turns, for an
        arrow along it.  A screw turning on its own axis gets one too:
        its trail, the path of its middle, is a point."""
        out = []
        for move in self._applied(step):
            if move.kind != TURN or not move.trail:
                continue
            if step is not None and step > 0 and move.step != step:
                continue
            axis = np.array(_unit(move.direction), float)
            origin = np.array(move.origin, float)
            way = 1.0 if move.distance >= 0 else -1.0
            for oid in move.occurrences:
                if oid not in centres:
                    continue
                c = np.array(centres[oid], float)
                foot = origin + axis * float(np.dot(c - origin, axis))
                r = max(0.6 * float(sizes.get(oid, 10.0)), 3.0)
                ref = np.array([1.0, 0.0, 0.0]) if abs(axis[0]) < 0.9 \
                    else np.array([0.0, 1.0, 0.0])
                u = ref - axis * float(np.dot(ref, axis))
                u /= np.linalg.norm(u)
                v = np.cross(axis, u)
                pts = []
                for k in range(0, 37):
                    a = math.radians(way * sweep * k / 36)
                    p = foot + r * (math.cos(a) * u + math.sin(a) * v)
                    pts.append(tuple(map(float, p)))
                out.append((oid, move.step, pts))
        return out

    # ----------------------------------------------------------- editing

    def add(self, move: Move) -> Move:
        move.id = max((m.id for m in self.moves), default=0) + 1
        self.moves.append(move)
        return move

    def remove(self, move_id: int) -> None:
        self.moves = [m for m in self.moves if m.id != move_id]

    def forget(self, occurrence_id: int) -> None:
        """A component deleted from the assembly: out of every move."""
        for move in self.moves:
            if occurrence_id in move.occurrences:
                move.occurrences.remove(occurrence_id)
            if occurrence_id in move.carry:
                move.carry.remove(occurrence_id)
        self.moves = [m for m in self.moves if m.occurrences]

    def renumber(self) -> None:
        """Steps counted 1, 2, 3 again after one has gone."""
        order = {s: n + 1 for n, s in enumerate(self.steps())}
        for move in self.moves:
            move.step = order[move.step]
        self.titles = {order[s]: t for s, t in self.titles.items()
                       if s in order}

    def to_dict(self) -> Dict[str, Any]:
        out = {"name": self.name, "moves": [m.to_dict() for m in self.moves]}
        if self.titles:
            out["titles"] = {str(k): v for k, v in self.titles.items()}
        if not self.trails:
            out["trails"] = False
        return out

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "ExplodedView":
        return cls(name=str(d.get("name", "Exploded")),
                   moves=[Move.from_dict(m) for m in d.get("moves", [])],
                   titles={int(k): str(v) for k, v in
                           (d.get("titles") or {}).items()},
                   trails=bool(d.get("trails", True)))


# -------------------------------------------------------- on an assembly

def views_of(document) -> List[ExplodedView]:
    held = getattr(document, "exploded", None)
    return held if isinstance(held, list) else []


def find(document, name: str) -> Optional[ExplodedView]:
    for view in views_of(document):
        if view.name == name:
            return view
    return None


def unique_name(document, base: str = "Exploded") -> str:
    names = {v.name for v in views_of(document)}
    if base not in names:
        return base
    n = 2
    while "%s %d" % (base, n) in names:
        n += 1
    return "%s %d" % (base, n)


def trsf_of(matrix: np.ndarray):
    """A 4 x 4 as an OCCT transform."""
    from OCP.gp import gp_Trsf
    t = gp_Trsf()
    m = matrix
    t.SetValues(float(m[0, 0]), float(m[0, 1]), float(m[0, 2]),
                float(m[0, 3]), float(m[1, 0]), float(m[1, 1]),
                float(m[1, 2]), float(m[1, 3]), float(m[2, 0]),
                float(m[2, 1]), float(m[2, 2]), float(m[2, 3]))
    return t


def placed_shapes(document, view: Optional[ExplodedView],
                  step: Optional[int] = None) -> Dict[int, Any]:
    """Each shown component's body where the view puts it."""
    from OCP.TopLoc import TopLoc_Location
    moved = view.transforms(step) if view is not None else {}
    ids = [o.id for o in document.occurrences
           if not o.suppressed and o.visible]
    if view is not None:
        ids = view.shown(ids, step)
    out = {}
    for oid in ids:
        occurrence = document.occurrence(oid)
        placed = occurrence.placed() if occurrence is not None else None
        if placed is None:
            continue
        if oid in moved:
            placed = placed.Moved(TopLoc_Location(trsf_of(moved[oid])))
        out[oid] = placed
    return out


def exploded_shape(document, view: Optional[ExplodedView],
                   step: Optional[int] = None):
    """The assembly as one body, pulled apart as the view says."""
    from OCP.BRep import BRep_Builder
    from OCP.TopoDS import TopoDS_Compound
    builder = BRep_Builder()
    compound = TopoDS_Compound()
    builder.MakeCompound(compound)
    for shape in placed_shapes(document, view, step).values():
        builder.Add(compound, shape)
    return compound


def centres(document) -> Dict[int, Tuple[float, float, float]]:
    """The middle of each component's box, where it sits."""
    from . import kernel
    out = {}
    for occurrence in document.occurrences:
        placed = occurrence.placed()
        if placed is None:
            continue
        try:
            b = kernel.bounding_box(placed)
        except Exception:
            continue
        out[occurrence.id] = ((b[0] + b[3]) / 2, (b[1] + b[4]) / 2,
                              (b[2] + b[5]) / 2)
    return out


def sizes(document) -> Dict[int, float]:
    from . import kernel
    out = {}
    for occurrence in document.occurrences:
        placed = occurrence.placed()
        if placed is None:
            continue
        try:
            b = kernel.bounding_box(placed)
        except Exception:
            continue
        out[occurrence.id] = math.dist(b[:3], b[3:])
    return out


# ------------------------------------------------------------ auto explode

AXES = [(1, 0, 0), (-1, 0, 0), (0, 1, 0), (0, -1, 0), (0, 0, 1), (0, 0, -1)]


def _snap(direction: Sequence[float], within: float = 25.0) -> List[float]:
    """A direction squared up to the nearest axis when it is close to
    one, which is how exploded drawings read best."""
    d = _unit(direction)
    best = max(AXES, key=lambda a: sum(x * y for x, y in zip(a, d)))
    cos = sum(x * y for x, y in zip(best, d))
    if cos >= math.cos(math.radians(within)):
        return [float(c) for c in best]
    return d


def auto_explode(document, name: str = "", spacing: float = 1.0
                 ) -> ExplodedView:
    """An exploded view worked out from how the assembly is put together.

    The grounded components (or the biggest, when none is) are the base.
    Whatever is constrained to the base goes on in step 1, what is
    constrained to those in step 2, and so on.  Each component is pulled
    away from what it is constrained to, out along the face it sits on,
    by about its own size; and it takes what is fastened to it along with
    it, so a bracket comes away with its bolts still in it and the bolts
    then come out of the bracket.  A component constrained to nothing is
    pulled straight out from the middle.
    """
    occs = [o for o in document.occurrences if not o.suppressed and o.visible
            and o.placed() is not None]
    ids = [o.id for o in occs]
    middle = centres(document)
    size = sizes(document)
    if not ids:
        return ExplodedView(name or unique_name(document))
    biggest = max(ids, key=lambda i: size.get(i, 0.0))
    base = [o.id for o in occs if o.grounded]
    if not base or len(base) == len(ids):
        # nothing grounded, or everything (an assembly put together by
        # placing, with no constraints): the biggest stays put
        base = [biggest]

    # who is held to whom, and by which face of each
    links: Dict[int, List[Tuple[int, Any, Any]]] = {i: [] for i in ids}
    for c in document.constraints:
        if c.suppressed:
            continue
        a, b = c.a.occurrence, c.b.occurrence
        if a in links and b in links and a != b:
            links[a].append((b, c.a, c.b))
            links[b].append((a, c.b, c.a))

    # steps outward from the base, breadth first
    parent: Dict[int, int] = {}
    held_by: Dict[int, Tuple[Any, Any]] = {}
    level = {i: 0 for i in base}
    queue = list(base)
    while queue:
        here = queue.pop(0)
        for other, mine, theirs in links[here]:
            if other in level:
                continue
            level[other] = level[here] + 1
            parent[other] = here
            held_by[other] = (theirs, mine)     # other's face, here's face
            queue.append(other)
    loose = [i for i in ids if i not in level]
    top = max(level.values(), default=0)
    for i in loose:
        level[i] = top + 1

    children: Dict[int, List[int]] = {}
    for child, p in parent.items():
        children.setdefault(p, []).append(child)

    def descendants(i: int) -> List[int]:
        out, stack = [], list(children.get(i, []))
        while stack:
            n = stack.pop()
            out.append(n)
            stack.extend(children.get(n, []))
        return out

    whole = np.array([middle[i] for i in ids if i in middle])
    centre = whole.mean(axis=0) if len(whole) else np.zeros(3)
    try:
        from . import kernel
        b = kernel.bounding_box(exploded_shape(document, None))
        span = math.dist(b[:3], b[3:])
    except Exception:
        span = max(size.values(), default=100.0)

    view = ExplodedView(name or unique_name(document))
    order = sorted((i for i in ids if level[i] > 0),
                   key=lambda i: (level[i], ids.index(i)))
    for i in order:
        direction = None
        if i in held_by:
            own, _theirs = held_by[i]
            try:
                frame = document.world_frame(own)
            except Exception:
                frame = None
            if frame is not None:
                # away from what it sits on: against its own face's normal
                n = np.array(frame.direction, float)
                if np.linalg.norm(n) > 1e-9:
                    direction = -n
            # a face or a port says which way is off it; an axis or an edge
            # does not, and the parts' middles are asked
            sure = False
            if direction is not None and (
                    own.kind == "port" or frame.kind == PLANE):
                try:
                    other = document.world_frame(_theirs)
                except Exception:
                    other = None
                sure = other is not None and float(np.dot(
                    other.direction, frame.direction)) < -0.5
            if not sure and direction is not None and parent.get(i) in \
                    middle and i in middle:
                away = np.array(middle[i]) - np.array(middle[parent[i]])
                if np.dot(away, direction) < -1e-6 and np.linalg.norm(
                        away) > 1e-6:
                    direction = -direction
        if direction is None:
            away = np.array(middle.get(i, centre)) - centre
            direction = away if np.linalg.norm(away) > 1e-6 else \
                np.array([0.0, 0.0, 1.0])
        direction = _snap(direction)
        # about its own size, but never lost off the page for a big
        # part nor buried in the rest for a small one
        own = size.get(i, 10.0) * 0.8
        distance = max(5.0, min(max(own, span * 0.12), span * 0.35))             * spacing
        view.add(Move(step=level[i], occurrences=[i],
                      carry=descendants(i), direction=direction,
                      distance=round(distance, 1)))
    return view


def suggest_steps(document, view: "ExplodedView", rounds: int = 6
                  ) -> List[str]:
    """The steps put in an order the parts can really go in: the
    assembly order check (asmcheck.order) is run over the steps as they
    are, and a part that is in the way of a later one is moved to the
    step after it, until nothing blocks or ``rounds`` are spent.  Returns
    what was moved, in words."""
    from . import asmcheck
    said: List[str] = []
    names = {o.id: o.label for o in document.active()}
    by_name = {v: k for k, v in names.items()}
    for _round in range(rounds):
        order = sorted((o.id for o in document.active()
                        if o.shape is not None),
                       key=lambda i: (view.step_of(i), i))
        report = asmcheck.order(document, order)
        blocked = [f for f in report.findings if f.level == "fault"]
        if not blocked:
            break
        changed = False
        for f in blocked:
            if len(f.components) < 2:
                continue
            stuck = by_name.get(f.components[0])
            if stuck is None:
                continue
            later = view.step_of(stuck) + 1
            for name in f.components[1:]:
                blocker = by_name.get(name)
                if blocker is None or view.step_of(blocker) == 0:
                    continue        # the base stays where it is
                if view.step_of(blocker) >= later:
                    continue
                for move in view.moves:
                    if blocker in move.occurrences:
                        move.step = max(move.step, later)
                        changed = True
                said.append("%s goes on after %s" % (name, names[stuck]))
        if not changed:
            break
    return said
