"""Components made again with what holds them together: copies that keep the
constraints between them, and mirror images that are held as their originals
are, the other way about."""

from __future__ import annotations

import copy
import math
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np

from . import asmtools, constraints3d as c3, kernel
from .constraints3d import Frame, frame_from_shape
from .params import evaluate

NEAR = 1e-3                                 # mm: the same place
SAME = 1e-5                                 # the same way


# ----------------------------------------------------------------- copies


def between(doc, ids: Sequence[int]) -> List[Any]:
    """The constraints that hold some components to one another."""
    some = set(ids)
    return [c for c in doc.constraints
            if c.a.occurrence in some and c.b.occurrence in some]


def ties(doc, ids: Sequence[int]) -> Dict[str, Any]:
    """What holds some components together, to be carried elsewhere: their
    constraints with the values these come to, their links and their groups."""
    held = between(doc, ids)
    known, some = {c.id for c in held}, set(ids)
    scope = dict(doc.component_values or {})
    scope.update(doc.params.scope())

    def value(text: str) -> Any:
        try:
            return float(evaluate(text, scope))
        except Exception:                               # noqa: BLE001
            return None
    return {
        "constraints": [dict(c.to_dict(), values={
            k: value(getattr(c, k)) for k in ("offset", "gap", "low", "high")
            if getattr(c, k)}) for c in held],
        "motions": [m.to_dict() for m in doc.motions if not m.within
                    and m.driver in known and m.driven in known],
        "rigid": [sorted(set(g.poses) & some) for g in doc.rigid
                  if len(set(g.poses) & some) > 1]}


def tie(doc, held: Dict[str, Any], new: Dict[int, int]) -> int:
    """Put what ``ties`` took on other components; ``new`` says which stands
    for which.  A value that names a parameter not known here is written as
    the number it came to.  Returns how many constraints were made."""
    from . import rigid
    from .assembly import AssemblyConstraint

    scope = dict(doc.component_values or {})
    scope.update(doc.params.scope())
    made: Dict[int, int] = {}
    for data in held.get("constraints", ()):
        ends = [new.get(int(data[k]["occurrence"])) for k in ("a", "b")]
        if None in ends:
            continue
        c = AssemblyConstraint.from_dict(data)
        was, c.id = c.id, 0
        c.a.occurrence, c.b.occurrence = ends
        for key, number in (data.get("values") or {}).items():
            try:
                evaluate(getattr(c, key), scope)
            except Exception:                           # noqa: BLE001
                setattr(c, key, "%.9g" % number if number is not None
                        else "0")
        c.name = _name(doc, c)
        made[was] = doc.add_constraint(c).id
    for data in held.get("motions", ()):
        if data["driver"] in made and data["driven"] in made:
            doc.motions.append(asmtools.MotionLink.from_dict(dict(
                data, id=doc.new_id(), driver=made[data["driver"]],
                driven=made[data["driven"]])))
    for group in held.get("rigid", ()):
        some = [new[i] for i in group if i in new]
        if len(some) > 1:
            rigid.fix_together(doc, some)
    doc.modified = True
    return len(made)


def _name(doc, c) -> str:
    """A name of its own: "Door:1" again is "Door:2"."""
    head, sep, tail = c.name.rpartition(":")
    head = head if sep and tail.isdigit() else c.name
    head = head or c3.KIND_LABELS.get(c.kind, c.kind)
    taken, n = {x.name for x in doc.constraints}, 1
    while "%s:%d" % (head, n) in taken:
        n += 1
    return "%s:%d" % (head, n)


def copy_components(doc, ids: Sequence[int], count: int = 1,
                    step: Sequence[float] = (0.0, 0.0, 0.0),
                    keep: bool = True, grounded: Optional[bool] = False
                    ) -> List[int]:
    """Copy Components: each set a step on from the last, with the
    constraints between its members when ``keep``.  ``grounded`` None leaves
    each as its original is."""
    ids = [i for i in ids if doc.occurrence(i) is not None]
    held = ties(doc, ids) if keep else {}
    out: List[int] = []
    for n in range(1, int(count) + 1):
        new: Dict[int, int] = {}
        for oid in ids:
            occ = doc.occurrence(oid)
            made = asmtools.copy_occurrence(doc, occ, occ.placement.translated(
                [float(v) * n for v in step]))
            made.grounded = occ.grounded if grounded is None else grounded
            new[oid] = made.id
        if keep:
            tie(doc, held, new)
        out += new.values()
    doc.modified = True
    return out


# ------------------------------------------------- held to what stays

def outside(doc, ids: Sequence[int]) -> List[Any]:
    """The constraints that hold some components to the rest."""
    some = set(ids)
    return [c for c in doc.constraints
            if sum(e.occurrence in some for e in _ends(c))
            not in (0, len(_ends(c)))]


def _ends(c) -> List[Any]:
    return [e for e in (c.a, c.b, c.middle) if e is not None]


def far_end(c, ids: Sequence[int]):
    """Which of its ends, "a", "b" or "middle", is on what stays: the one
    a copy takes to another place."""
    some = set(ids)
    return next(k for k in ("a", "b", "middle")
                if getattr(c, k) is not None
                and getattr(c, k).occurrence not in some)


def fits(doc, c, ids: Sequence[int], place) -> bool:
    """Whether ``place`` can take the place of what it is held to."""
    key = far_end(c, ids)
    was, new = doc.world_frame(getattr(c, key)), doc.world_frame(place)
    if was is None or new is None or place.occurrence in ids:
        return False
    if key == "middle":
        return new.kind == was.kind
    other = doc.world_frame(c.b if key == "a" else c.a)
    # a mate takes nearly anything, but in a face's place it is a face
    # that was meant, and a hole in a hole's
    return other is not None and new.axial == was.axial \
        and (c.kind != c3.INSERT or new.kind == was.kind) \
        and c3.compatible(other, new, c.kind)


def carried(doc, ids: Sequence[int], places: Dict[int, Any],
            flips: Sequence[int] = ()):
    """What takes the components from where they are held to the new
    ``places``, turned no more than it has to be: (the turn, as a matrix,
    about where, and the move)."""
    pairs = []
    for c in outside(doc, ids):
        if c.id not in places:
            continue
        old = getattr(c, far_end(c, ids))
        new = doc.world_frame(places[c.id] or old)
        old = doc.world_frame(old)
        if old is not None and new is not None:
            pairs.append((old, new, c.id in flips))
    turn, move = np.eye(3), np.zeros(3)
    if not pairs:
        return turn, move, move
    # a face says which way is out, a hole only along what
    pairs.sort(key=lambda p: p[0].kind != c3.PLANE)
    about = np.asarray(pairs[0][0].origin, dtype=float)
    first = None
    for old, new, flipped in pairs:
        if c3.POINT in (old.kind, new.kind):
            continue
        a = turn @ np.asarray(old.direction, dtype=float)
        b = np.asarray(new.direction, dtype=float)
        if old.kind != c3.PLANE and a @ b < 0:
            b = -b
        if flipped:
            # begun turned over: from right opposite, the solver sees no
            # way to turn that is better than another
            b = -b
        if first is None:
            turn, first = _least(a, b) @ turn, b
            continue
        # and then about the first, which stays as it is
        a, b = a - (a @ first) * first, b - (b @ first) * first
        if min(np.linalg.norm(a), np.linalg.norm(b)) > 1e-6:
            a, b = a / np.linalg.norm(a), b / np.linalg.norm(b)
            angle = math.atan2(float(np.cross(a, b) @ first), float(a @ b))
            turn = _about(first, angle) @ turn
            break
    for old, new, _flipped in sorted(
            pairs, key=lambda p: p[0].kind == c3.PLANE):
        here = about + turn @ (np.asarray(old.origin) - about) + move
        gap, way = np.asarray(new.origin) - here, np.asarray(new.direction)
        if new.kind == c3.PLANE:
            gap = (gap @ way) * way
        elif new.kind != c3.POINT:
            gap = gap - (gap @ way) * way
        move = move + gap
    return turn, about, move


def _about(way: np.ndarray, angle: float) -> np.ndarray:
    return c3.rotation_matrix(np.asarray(way, dtype=float) * angle)


def _least(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    """The smallest turn that takes one direction to the other."""
    n, along = np.cross(a, b), float(a @ b)
    if np.linalg.norm(n) > 1e-9:
        return _about(n / np.linalg.norm(n), math.acos(
            max(-1.0, min(1.0, along))))
    if along > 0:
        return np.eye(3)
    n = np.cross(a, (0.0, 0.0, 1.0) if abs(a[2]) < 0.9 else (1.0, 0.0, 0.0))
    return _about(n / np.linalg.norm(n), math.pi)


def copy_held(doc, ids: Sequence[int], places: Dict[int, Any],
              step: Sequence[float] = (0.0, 0.0, 0.0),
              flips: Sequence[int] = (), keep: bool = True) -> List[int]:
    """SolidWorks' Copy with Mates: one more of each component, held to the
    rest as the originals are.  ``places`` says for a constraint what the
    copy is held to instead, or None for the same as the original; one that
    is not in it is left out.  ``flips`` are those to be met the other way
    round.  Returns the copies; the assembly is still to be solved."""
    from .assembly import AssemblyConstraint
    from .constraints3d import Placement
    ids = [i for i in ids if doc.occurrence(i) is not None]
    held = [c for c in outside(doc, ids) if c.id in places]
    turn, about, move = carried(doc, ids, places, flips)
    if not any(places.get(c.id) is not None for c in held):
        move = move + np.asarray(step, dtype=float)
    ways = {}
    for c in held:
        if places[c.id] is not None:
            old = doc.world_frame(getattr(c, far_end(c, ids)))
            new = doc.world_frame(places[c.id])
            if old is not None and new is not None:
                ways[c.id] = float((turn @ np.asarray(old.direction))
                                   @ np.asarray(new.direction)) * (
                    -1.0 if c.id in flips else 1.0)
    between_them = ties(doc, ids) if keep else {}
    new_of: Dict[int, int] = {}
    for oid in ids:
        occ = doc.occurrence(oid)
        at = about + turn @ (np.asarray(occ.placement.position) - about) \
            + move
        made = asmtools.copy_occurrence(doc, occ, Placement(
            [float(v) for v in at], [float(v) for v in c3.rotation_vector(
                turn @ occ.placement.matrix())]))
        made.grounded = False
        new_of[oid] = made.id
    if keep:
        tie(doc, between_them, new_of)
    for c in held:
        new = AssemblyConstraint.from_dict(c.to_dict())
        new.id, key = 0, far_end(c, ids)
        for end in _ends(new):
            end.occurrence = new_of.get(end.occurrence, end.occurrence)
        if places[c.id] is not None:
            setattr(new, key, copy.deepcopy(places[c.id]))
            if key == "a" and new.about:
                new.about = None        # it was in the old one's own space
            if (new.kind == c3.INSERT or new.kind in c3.JOINTS) \
                    and ways.get(c.id, 1.0) < 0:
                # a hole's axis runs whichever way it was drawn
                new.flip = not new.flip
        if c.id in flips:
            if new.kind in (c3.MATE, c3.FLUSH) and all(
                    e.frame.kind == c3.PLANE for e in (c.a, c.b)):
                new.kind = c3.FLUSH if new.kind == c3.MATE else c3.MATE
            else:
                new.flip = not new.flip
        new.name = _name(doc, c)
        doc.add_constraint(new)
        if new.kind == c3.ANGLE and c.about and not new.about:
            new.about = asmtools.turn_axis(doc, new)
    doc.modified = True
    return list(new_of.values())


def tried(doc, *args, **more) -> Tuple[Any, List[int]]:
    """``copy_held`` on another assembly just like this one, solved: what
    it would come to, with nothing here touched."""
    from .assembly import AssemblyDocument
    other = AssemblyDocument()
    other.path, other.library = doc.path, doc.library
    other.load_dict(copy.deepcopy(doc.to_dict()))
    other.component_values = dict(doc.component_values or {})
    for occ in other.occurrences:
        was = doc.occurrence(occ.id)
        occ.shape, occ._built, occ.error = was.shape, was._built, was.error
    made = copy_held(other, *args, **more)
    other.resolve()
    return other, made


def beside(doc, ids: Sequence[int], gap: float = 20.0) -> Tuple[float, float,
                                                                float]:
    """The step that puts a copy clear of its originals, along X."""
    low, high = math.inf, -math.inf
    for oid in ids:
        occ = doc.occurrence(oid)
        if occ is None or occ.shape is None:
            continue
        box = kernel.bounding_box(occ.shape.Moved(occ.placement.location()))
        low, high = min(low, box[0]), max(high, box[3])
    return (math.ceil(high - low - 0.01) + gap, 0.0, 0.0) if high > low \
        else (gap, 0.0, 0.0)


# ---------------------------------------------------------------- mirrored


def mirror_ties(doc, made: Dict[int, Tuple[int, np.ndarray]],
                S: np.ndarray, o: np.ndarray) -> Tuple[int, List[str]]:
    """Hold mirrored components as their originals are held.

    ``made`` says which component each became and the reflection of its own
    space that was used up.  A constraint to a part that was not mirrored
    goes to the mirror image of that place on the same part, where it has
    one: the other end of an axle.  Returns how many were made and the names
    of those that could not be."""
    count, lost = 0, []
    factor: Dict[int, float] = {}
    new_of: Dict[int, int] = {}
    for c in list(doc.constraints):
        inside = [a.occurrence in made for a in (c.a, c.b)]
        if not any(inside):
            continue
        ends = [_mirrored_end(doc, a, made, S, o) for a in (c.a, c.b)]
        if None in ends:
            if not c.suppressed:
                lost.append(c.name)
            continue
        one = _mirrored(c, ends, made, S, doc)
        if one is None:
            lost.append(c.name)
            continue
        new, factor[c.id] = one
        new.name = _name(doc, c)
        new_of[c.id] = doc.add_constraint(new).id
        count += 1
    for m in list(doc.motions):
        if m.within or m.driver not in new_of or m.driven not in new_of:
            continue
        way = factor[m.driven] * (1.0 if m.kind == "cam"
                                  else factor[m.driver])
        doc.motions.append(asmtools.MotionLink(
            doc.new_id(), m.kind, new_of[m.driver], new_of[m.driven],
            m.ratio if way > 0 else _less(m.ratio),
            m.offset if factor[m.driven] > 0 else _less(m.offset)))
    return count, lost


def _less(text: str) -> str:
    """The same expression the other way about."""
    text = (text or "0").strip()
    if text in ("0", "0.0"):
        return "0"
    try:
        return "%.12g" % -float(text)
    except ValueError:
        return "-(%s)" % text


def _of(own: np.ndarray, frame: Frame) -> Frame:
    return Frame(frame.kind,
                 tuple(float(v) for v in own @ np.asarray(frame.origin)),
                 tuple(float(v) for v in own @ np.asarray(frame.direction)),
                 frame.radius, frame.label)


def _mirrored_end(doc, a, made, S, o):
    """Where a constraint's end goes on the other side: (the attachment, 1
    or -1 when what was found there runs the other way)."""
    from .assembly import Attachment

    if a.occurrence in made:
        oid, own = made[a.occurrence]
        occ = doc.occurrence(oid)
        old = doc.occurrence(a.occurrence)
        if occ is None or occ.shape is None or old is None:
            return None
        frame = _local(doc, a, old)
        return _find(doc, occ, _of(own, frame), a) if frame else None
    world = doc.world_frame(a)
    if world is None:
        return None
    there = Frame(world.kind,
                  tuple(float(v) for v in S @ (np.asarray(world.origin) - o)
                        + o),
                  tuple(float(v) for v in S @ np.asarray(world.direction)),
                  world.radius, world.label)
    if a.occurrence == 0:
        # the assembly's own planes do not move: one that is its own mirror
        # image will do
        way = _same_place(world, there)
        return (Attachment.from_dict(a.to_dict()), way) if way else None
    occ = doc.occurrence(a.occurrence)
    if occ is None or occ.shape is None:
        return None
    if a.ref is None and a.kind != "port":
        # a plane of the part's own origin
        way = _same_place(world, there)
        return (Attachment.from_dict(a.to_dict()), way) if way else None
    R, p = occ.placement.matrix(), np.asarray(occ.placement.position)
    local = Frame(there.kind,
                  tuple(float(v) for v in R.T @ (np.asarray(there.origin)
                                                 - p)),
                  tuple(float(v) for v in R.T @ np.asarray(there.direction)),
                  there.radius, there.label)
    return _find(doc, occ, local, a)


def _local(doc, a, occ) -> Optional[Frame]:
    if a.kind == "port":
        return asmtools.port_frame(doc, a, occ)
    return doc._frame_for(a, occ.shape)


def _same_place(a: Frame, b: Frame) -> int:
    """1 when the two are the same place looking the same way, -1 the other
    way about, 0 when they are not."""
    if a.kind != b.kind:
        return 0
    da, db = np.asarray(a.direction), np.asarray(b.direction)
    gap = np.asarray(b.origin) - np.asarray(a.origin)
    along = float(da @ db)
    if a.kind == c3.POINT:
        return 1 if np.linalg.norm(gap) < NEAR else 0
    if abs(along) < 1 - SAME:
        return 0
    far = abs(float(gap @ da)) if a.kind == c3.PLANE else \
        float(np.linalg.norm(gap - float(gap @ da) * da))
    if a.kind == c3.CIRCLE:
        far = float(np.linalg.norm(gap))
    return (1 if along > 0 else -1) if far < NEAR else 0


def _find(doc, occ, want: Frame, a):
    """The face, edge or port of a component where a frame says one is."""
    from .assembly import Attachment

    if a.kind == "port":
        for port in asmtools.ports_of(doc, occ):
            frame = port.frame()
            if _same_place(frame, want) and math.dist(
                    frame.origin, want.origin) < NEAR and np.dot(
                        frame.direction, want.direction) > 0:
                return Attachment(occ.id, "port", None, frame, "",
                                  port.name), 1
    if a.kind != "port" and a.ref is None:
        return Attachment(occ.id, a.kind, None, want, "", a.text), 1
    kinds = ("edge", "face") if a.kind == "port" else (a.kind,)
    best = None
    for kind in kinds:
        for s in kernel.edges(occ.shape) if kind == "edge" \
                else kernel.faces(occ.shape):
            frame = frame_from_shape(s)
            if frame is None or abs(frame.radius - want.radius) > NEAR:
                continue
            way = _same_place(want, frame)
            far = math.dist(frame.origin, want.origin)
            if not way or want.kind == c3.PLANE and way < 0 or \
                    best is not None and far >= best[0]:
                continue
            best = (far, way, kind, s)
        if best is not None:
            break
    if best is None or best[0] > max(NEAR, 1e-4 * _size(occ)):
        return None
    made = doc.attach(occ, best[2], best[3])
    return (made, best[1]) if made is not None else None


def _size(occ) -> float:
    b = kernel.bounding_box(occ.shape)
    return max(b[3] - b[0], b[4] - b[1], b[5] - b[2])


def _mirrored(c, ends, made, S, doc):
    """A constraint said of the mirrored ends, and what its value is
    multiplied by there; None when it cannot be said."""
    (a, sa), (b, sb) = ends
    if c.kind in c3.COMPOSED[1:] or c.style == "lock" or any(
            end.faces for end in (c.a, c.b)):
        return None                     # more than its two ends say it
    new = copy.deepcopy(c)
    new.id, new.a, new.b, new.error = 0, a, b, ""
    new.across, new.about, new._fresh = None, None, False
    way = 1.0
    axis = a.frame.kind in c3.AXIAL

    def flipped(*keys) -> None:
        for key in keys:
            text = getattr(c, key)
            setattr(new, key, _less(text) if text else text)
        if "offset" in keys:
            new.low = _less(c.high) if c.high else ""
            new.high = _less(c.low) if c.low else ""
    if c.kind in c3.JOINTS:
        if sa * sb < 0:
            new.flip = not c.flip
        if sa < 0:
            flipped("gap")
        turns = c3.unit_of(c.kind) == "deg"
        if turns and sa > 0 or not turns and sa < 0:
            flipped("offset")
            way = -1.0
        if c.across:
            ways = []
            for end, v in zip((c.a, c.b), c.across):
                own = made[end.occurrence][1] if end.occurrence in made \
                    else _seen(doc, end.occurrence, S)
                ways.append([float(x) for x in own @ np.asarray(v)])
            new.across = ways
        return new, way
    if c.kind == c3.ANGLE:
        if c.about:
            own = made[c.a.occurrence][1] if c.a.occurrence in made \
                else _seen(doc, c.a.occurrence, S)
            new.about = [float(v) for v in -(own @ np.asarray(c.about))]
        if sa * sb < 0:
            if c.low or c.high:
                return None
            new.offset = "180 %s (%s)" % ("+" if c.about else "-",
                                          c.offset or "0")
            way = 1.0 if c.about else -1.0
        return new, way
    if c.kind == c3.INSERT or c.kind == c3.PARALLEL:
        if sa * sb < 0 and (c.kind == c3.INSERT or not axis):
            new.flip = not c.flip
    if c.kind == c3.INSERT and sa < 0:
        flipped("offset")
        way = -1.0
    return new, way


def _seen(doc, oid: int, S: np.ndarray) -> np.ndarray:
    """The mirror in a component's own space, for one that stays put."""
    occ = doc.occurrence(oid)
    if occ is None:
        return S
    R = occ.placement.matrix()
    return R.T @ S @ R

