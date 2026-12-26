"""Motion with forces: an assembly let go, and where it goes.

The joints are the assembly's own constraints: whatever they leave free to
move, moves.  A study adds what makes it move: gravity, motors on axles,
pushers, springs, plain forces, a floor to land on.  The answer is where
every part is at every moment, how fast, and what the joints carry.
"""
from __future__ import annotations

import json
import math
import os
import shutil
import tempfile
from dataclasses import dataclass, field, replace
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

import numpy as np

from ..core import constraints3d as c3
from ..core import kernel, materials
from ..core.constraints3d import Placement, rotation_vector
from . import motion_solver as ms
from .study import (Solving, StudyError, Target, a_point_on, number_of,
                    outward, placed)

MOTOR, PUSHER, SPRING, PUSH = "motor", "pusher", "spring", "push"
KINDS = (MOTOR, PUSHER, SPRING, PUSH)
LABELS = {MOTOR: "Motor", PUSHER: "Pusher", SPRING: "Spring",
          PUSH: "Force"}
UNITS = {MOTOR: "rpm", PUSHER: "mm/s", SPRING: "N/mm", PUSH: "N"}
MOST = {MOTOR: "N m", PUSHER: "N"}
SURFACES = (("oiled", "Oiled", 0.05), ("smooth", "Smooth", 0.15),
            ("normal", "Normal", 0.3), ("grippy", "Rubber", 0.8))
JOINTS = (("none", "None", 0.0), ("little", "Oiled", 0.05),
          ("dry", "Dry", 0.2))
BOUNCES = (("none", "None", 0.0), ("some", "Some", 0.4),
           ("lots", "Lots", 0.8))
G = 9810.0                              # mm/s2
FRAMES = 60                             # pictures a second


def _known(value, choices, usual):
    return value if value in [c[0] for c in choices] else usual


def factor(value: str, choices) -> float:
    return next(c[2] for c in choices if c[0] == value)


@dataclass
class Item:
    """One thing that makes it move."""

    kind: str = MOTOR
    id: int = 0
    name: str = ""
    targets: List[Target] = field(default_factory=list)
    value: str = ""                     # in UNITS
    most: str = ""                      # the most it can push; "" is enough
    damp: str = ""                      # a spring's, N s/mm
    rest: str = ""                      # a spring's length, "" as it stands
    until: str = ""                     # a force's, seconds; "" is for good
    flip: bool = False
    direction: Optional[Tuple[float, float, float]] = None
    suppressed: bool = False

    def __post_init__(self) -> None:
        self.value = self.value or {MOTOR: "60", PUSHER: "50", SPRING: "1",
                                    PUSH: "10"}[self.kind]

    @property
    def wants(self) -> int:
        return 2 if self.kind == SPRING else 1

    def to_dict(self) -> Dict[str, Any]:
        return {"id": self.id, "kind": self.kind, "name": self.name,
                "targets": [t.to_dict() for t in self.targets],
                "value": self.value, "most": self.most, "damp": self.damp,
                "rest": self.rest, "until": self.until, "flip": self.flip,
                "direction": list(self.direction) if self.direction
                else None, "suppressed": self.suppressed}

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "Item":
        way = d.get("direction")
        return cls(kind=d["kind"], id=int(d.get("id", 0)),
                   name=str(d.get("name", "")),
                   targets=[Target.from_dict(t) for t in
                            d.get("targets", [])],
                   **{k: str(d.get(k, "") or "") for k in (
                       "value", "most", "damp", "rest", "until")},
                   flip=bool(d.get("flip")),
                   direction=tuple(float(v) for v in way) if way else None,
                   suppressed=bool(d.get("suppressed")))


@dataclass
class MotionStudy:
    name: str = "Motion 1"
    length: float = 5.0                 # seconds
    gravity: bool = True
    down: Tuple[float, float, float] = (0.0, 0.0, -1.0)
    touching: bool = True               # parts bump into each other
    floor: bool = False
    # how far under the lowest of it the floor is, mm, an expression
    drop: str = "0"
    surface: str = "normal"
    joints: str = "none"
    bounce: str = "some"
    items: List[Item] = field(default_factory=list)
    # constraints that only say where it starts, by id
    let_go: List[int] = field(default_factory=list)

    kind = "motion"

    def item(self, item_id: int) -> Optional[Item]:
        return next((i for i in self.items if i.id == item_id), None)

    def add(self, item: Item) -> Item:
        item.id = max([i.id for i in self.items] + [0]) + 1
        if not item.name:
            names, n = {i.name for i in self.items}, 1
            while "%s %d" % (LABELS[item.kind], n) in names:
                n += 1
            item.name = "%s %d" % (LABELS[item.kind], n)
        self.items.append(item)
        return item

    def to_dict(self) -> Dict[str, Any]:
        return {"what": "motion", "name": self.name, "length": self.length,
                "gravity": self.gravity, "down": list(self.down),
                "touching": self.touching, "floor": self.floor,
                "drop": self.drop, "surface": self.surface,
                "joints": self.joints, "bounce": self.bounce,
                "items": [i.to_dict() for i in self.items],
                "let_go": list(self.let_go)}

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "MotionStudy":
        return cls(name=str(d.get("name", "Motion 1")),
                   length=max(0.05, min(120.0, float(d.get("length", 5)))),
                   gravity=bool(d.get("gravity", True)),
                   down=tuple(float(v) for v in d.get("down", (0, 0, -1))),
                   touching=bool(d.get("touching", True)),
                   floor=bool(d.get("floor")), drop=str(d.get("drop", "0")),
                   surface=_known(d.get("surface"), SURFACES, "normal"),
                   joints=_known(d.get("joints"), JOINTS, "none"),
                   bounce=_known(d.get("bounce"), BOUNCES, "some"),
                   items=[Item.from_dict(i) for i in d.get("items", [])
                          if i.get("kind") in KINDS],
                   let_go=[int(v) for v in d.get("let_go", [])])


def studies_of(document) -> List[MotionStudy]:
    return [MotionStudy.from_dict(d) for d in
            getattr(document, "studies", None) or []
            if d.get("what") == "motion"]


def fresh_name(document) -> str:
    names, n = {d.get("name") for d in document.studies}, 1
    while "Motion %d" % n in names:
        n += 1
    return "Motion %d" % n


class CannotMove(StudyError):
    """Nothing can move; ``holding`` says which constraints see to that."""

    def __init__(self, text: str, holding: Sequence[int] = ()) -> None:
        super().__init__(text)
        self.holding = list(holding)


# ------------------------------------------------------ what moves together


def _together(document) -> Dict[int, int]:
    """Each component, and the one that stands for all it is fixed to."""
    from ..core.rigid import holds
    live = [o for o in document.active() if o.shape is not None
            and not o.reference]
    head = {o.id: o.id for o in live}

    def root(i):
        while head[i] != i:
            head[i] = head[head[i]]
            i = head[i]
        return i

    def join(a, b):
        if a in head and b in head:
            head[root(a)] = root(b)
    for member, (lead, _pose) in holds(document).items():
        join(member, lead)
    for o in live:
        if o.follows:
            join(o.id, o.follows)
        for end in ("a", "b") if o.weld else ():
            # a bead goes with both, and holds the two together
            join(o.id, int(o.weld.get(end) or 0))
    for p in document.patterns:
        for some in p.members:
            for copy_, source in zip(some, p.sources):
                join(copy_, source)
    return {i: root(i) for i in head}


def _resolved(document):
    from ..core.assembly import AssemblyReport
    errors = {c.id: c.error for c in document.constraints}
    try:
        return document._resolve_constraints(AssemblyReport())
    finally:
        for c in document.constraints:
            c.error = errors.get(c.id, c.error)


def _world(frame: c3.Frame, at: Placement) -> Tuple[np.ndarray, np.ndarray]:
    d = np.array(at.apply_direction(frame.direction), float)
    return np.array(at.apply_point(frame.origin), float), \
        d / max(float(np.linalg.norm(d)), 1e-12)


class _Joint:
    """A constraint, as it stands."""

    def __init__(self, c, places, head) -> None:
        self.c, self.id, self.kind = c, c.id, c.kind
        self.occs = (c.occ_a, c.occ_b)
        self.a, self.b = head.get(c.occ_a, 0), head.get(c.occ_b, 0)
        self.oa, self.da = _world(c.frame_a, places[c.occ_a])
        self.ob, self.db = _world(c.frame_b, places[c.occ_b])
        self.about = None if c.about is None else np.array(
            places[c.occ_a].apply_direction(c.about), float)
        self.across = None if c.across is None else tuple(
            np.array(places[o].apply_direction(v), float)
            for o, v in zip(self.occs, c.across))

    @property
    def turns(self) -> bool:
        """Whether its value is a turn."""
        return self.kind in (c3.ANGLE, c3.HINGE)

    def rows(self) -> List[Dict[str, Any]]:
        """What it holds, said for the solver (constraints3d._rows)."""
        c = self.c
        axis_a = c.frame_a.kind in c3.AXIAL
        axis_b = c.frame_b.kind in c3.AXIAL
        flat_a, flat_b = c.frame_a.kind == c3.PLANE, \
            c.frame_b.kind == c3.PLANE
        ra, rb = c.frame_a.radius, c.frame_b.radius

        def row(kind, turn=False, **more):
            a = dict(a=self.a, o=self.oa, d=self.da)
            b = dict(a=self.b, o=self.ob, d=self.db)
            if turn:
                a, b = b, a
            return dict(type=kind, a=a["a"], b=b["a"], oa=a["o"].tolist(),
                        da=a["d"].tolist(), ob=b["o"].tolist(),
                        db=b["d"].tolist(), con=self.id, **more)
        off = c.offset
        if c.kind in c3.JOINTS:
            return self._joint(row)
        if c.kind in c3.COMPOSED:
            return self._composed(row, flat_a, flat_b)
        if c.kind == c3.ANGLE:
            return [row(ms.ANGLE, offset=math.radians(off),
                        about=None if self.about is None
                        else self.about.tolist(), begin=math.radians(off))] \
                if self.about is not None or abs(math.sin(
                    math.radians(off))) > 1e-4 else [row(ms.CROSS)]
        if c.kind == c3.PARALLEL:
            return [row(ms.ALIGN, s=1.0 if c.flip else -1.0)] \
                if flat_a and flat_b else [row(ms.CROSS)]
        if c.kind == c3.TANGENT:
            sign = -1.0 if c.flip else 1.0
            if axis_a and flat_b:
                return [row(ms.DOT), row(ms.ALONG, True,
                                         offset=sign * (ra + off))]
            if flat_a and axis_b:
                return [row(ms.DOT), row(ms.ALONG,
                                         offset=sign * (rb + off))]
            if axis_a and axis_b:
                return [row(ms.CROSS), row(ms.APART, offset=sign * (
                    ra + rb + off))]
        if c.kind == c3.INSERT and axis_a and axis_b:
            return [row(ms.ALIGN, s=-1.0 if c.flip else 1.0), row(ms.PERP),
                    row(ms.ALONG, offset=off)]
        if flat_a and flat_b:
            return [row(ms.ALIGN, s=-1.0 if c.kind == c3.FLUSH else 1.0),
                    row(ms.ALONG, offset=off)]
        if axis_a and axis_b:
            return [row(ms.CROSS), row(ms.PERP)]
        if flat_a and axis_b:
            return [row(ms.DOT), row(ms.ALONG, offset=off)]
        if axis_a and flat_b:
            return [row(ms.DOT), row(ms.ALONG, True, offset=off)]
        if flat_a:
            return [row(ms.ALONG, offset=off)]
        if flat_b:
            return [row(ms.ALONG, True, offset=off)]
        if axis_b:
            return [row(ms.PERP, True)]
        if axis_a:
            return [row(ms.PERP)]
        return [row(ms.POINT)]

    def _composed(self, row, flat_a, flat_b) -> List[Dict[str, Any]]:
        """Those of constraints3d.COMPOSED, in the same rows."""
        c = self.c
        if c.kind == c3.PERPENDICULAR:
            return [row(ms.DOT if flat_a == flat_b else ms.CROSS)]
        if c.kind == c3.UNIVERSAL and self.across is not None:
            return [dict(row(ms.DOT), da=self.across[0].tolist(),
                         db=self.across[1].tolist())]
        if c.kind == c3.SLOT and self.across is not None:
            # run along the slot; its ends do not stop the pin here
            along = self.across[0]
            size = float(np.linalg.norm(along))
            side = np.cross(self.da, along / max(size, 1e-9))
            return [row(ms.CROSS), dict(row(ms.ALONG, offset=0.0),
                                        da=side.tolist())]
        raise StudyError("Motion cannot follow a Symmetric yet: suppress it "
                         "for the study")

    def _joint(self, row) -> List[Dict[str, Any]]:
        """A joint, in the same rows (constraints3d._joint_rows)."""
        c, kind = self.c, self.kind
        if kind == c3.BALL:
            return [row(ms.POINT)]
        out = [row(ms.ALIGN, s=-1.0 if c.flip else 1.0)]
        if kind == c3.PLANAR:
            return out + [row(ms.ALONG, offset=c.gap)]
        out.append(row(ms.PERP))
        if kind in (c3.RIGID, c3.HINGE):
            out.append(row(ms.ALONG, offset=c.gap))
        if kind != c3.CYLINDER and not (kind == c3.HINGE and c.loose):
            out.append(self.turned(0.0 if kind == c3.SLIDER else c.offset))
        if kind in (c3.SLIDER, c3.CYLINDER) and not c.loose:
            out.append(row(ms.ALONG, offset=c.offset))
        return out

    def turned(self, held: Optional[float] = None) -> Dict[str, Any]:
        """The row of a joint's turn, held at so many degrees or not."""
        xa, xb = self.across
        now = c3.turned_by(self.da, xa, xb)
        # square to the axis, as the rows of an angle are
        xb = xb - float(xb @ self.db) * self.db
        out = dict(type=ms.ANGLE, a=self.a, b=self.b, oa=self.oa.tolist(),
                   ob=self.ob.tolist(), da=xa.tolist(), db=xb.tolist(),
                   about=self.da.tolist(), con=self.id, begin=now)
        if held is not None:
            want = math.radians(held)
            out["offset"] = want
            out["begin"] = now + 2 * math.pi * round(
                (want - now) / (2 * math.pi))
        return out

    def value(self) -> Optional[Dict[str, Any]]:
        """The row of what a joint is free to do, by itself."""
        if self.kind == c3.HINGE:
            return self.turned()
        if self.kind in (c3.SLIDER, c3.CYLINDER):
            return dict(type=ms.ALONG, a=self.a, b=self.b,
                        oa=self.oa.tolist(), da=self.da.tolist(),
                        ob=self.ob.tolist(), db=self.db.tolist(),
                        con=self.id)
        return None

    def axis(self) -> Optional[Tuple[np.ndarray, np.ndarray]]:
        """The line the two may turn about, when it is that sort."""
        if self.kind in (c3.HINGE, c3.CYLINDER):
            return self.oa, self.da
        kinds = (self.c.frame_a.kind, self.c.frame_b.kind)
        if self.kind in (c3.MATE, c3.FLUSH, c3.INSERT) and all(
                k in c3.AXIAL for k in kinds):
            return self.oa, self.da
        return None

    def measured(self) -> Optional[str]:
        """The row that is its value: an angle's, or a distance's."""
        return next((r for r in self.rows()
                     if r["type"] in (ms.ANGLE, ms.ALONG)), None)


def _start_angle(j: _Joint, joints: Sequence[_Joint]) -> Optional[Dict]:
    """An angle's row, told which way round it is measured: about what it
    says itself, or the axle the two parts share."""
    c = j.c
    about = j.about
    if about is None:
        about = np.cross(j.da, j.db)
        for other in joints:
            line = other.axis()
            if line and {other.a, other.b} == {j.a, j.b}:
                about = line[1] if float(line[1] @ about) >= 0 else -line[1]
                break
        size = float(np.linalg.norm(about))
        if size < 1e-6:
            return None
        about = about / size
    u = j.da - (j.da @ about) * about
    v = j.db - (j.db @ about) * about
    now = math.atan2(float(np.cross(u, v) @ about), float(u @ v))
    want = math.radians(c.offset)
    now += 2 * math.pi * round((want - now) / (2 * math.pi))
    return dict(type=ms.ANGLE, a=j.a, b=j.b, oa=j.oa.tolist(),
                ob=j.ob.tolist(), da=j.da.tolist(), db=j.db.tolist(),
                about=about.tolist(), con=j.id, begin=now)


# ----------------------------------------------------------- the whole job


@dataclass
class MotionJob:
    folder: str
    data: Dict[str, Any]
    names: List[str]                    # of each body
    members: List[List[int]]            # the components in each
    places: Dict[int, Placement]        # where the components start
    notes: List[str]
    items: List[Item]
    joints: Dict[int, str]


def _weigh(document, occurrence, whole, notes) -> List[Tuple]:
    from .study import _materials
    from OCP.BRepGProp import BRepGProp
    from OCP.GProp import GProp_GProps
    made_of = _materials(document, occurrence)
    out = []
    for solid in kernel.solids(whole):
        name = made_of(solid)
        known = materials.library().materials.get(name)
        dense = (known.density if known is not None else 7.85) * 1e-9
        props = GProp_GProps()
        BRepGProp.VolumeProperties_s(solid, props)
        mass = abs(props.Mass()) * dense
        if not mass > 0:
            continue
        p, I = props.CentreOfMass(), props.MatrixOfInertia()
        out.append((mass, np.array([p.X(), p.Y(), p.Z()]), dense * np.array(
            [[I.Value(r, c) for c in (1, 2, 3)] for r in (1, 2, 3)])))
    if not out:
        notes.append("%s has no solid in it and weighs next to nothing"
                     % occurrence.label)
    return out


def _sum(parts: List[Tuple]) -> Tuple[float, np.ndarray, np.ndarray]:
    mass = sum(p[0] for p in parts)
    centre = sum(p[0] * p[1] for p in parts) / mass
    total = np.zeros((3, 3))
    for m, c, I in parts:
        d = c - centre
        total += I + m * (float(d @ d) * np.eye(3) - np.outer(d, d))
    return mass, centre, total


def can_move(document, study: MotionStudy) -> Tuple[set, List[int]]:
    """The components that may move, and the constraints that, let go of,
    would let something."""
    plan = _plan(document, study)
    return plan["moving"], plan["holding"]


def _plan(document, study: MotionStudy) -> Dict[str, Any]:
    from ..core.asm_work import fixed_placements
    if not hasattr(document, "occurrences"):
        raise StudyError("motion needs an assembly: parts that can move "
                         "against each other")
    head = _together(document)
    if not head:
        raise StudyError("there is nothing in the assembly yet")
    places = {o.id: o.placement.copy() for o in document.active()
              if o.shape is not None}
    resolved = _resolved(document)
    fixed_placements(places, resolved)
    places.setdefault(0, Placement())
    still = {0} | {head[o.id] for o in document.active()
                   if o.id in head and o.grounded}
    let_go = set(study.let_go)
    links = [m for m in document.motions if not m.within
             and m.driver and m.driven]
    # a value a link passes on, or that has limits, is free to change
    free = {m.driver for m in links} | {m.driven for m in links} | {
        c.id for c in document.constraints if c.low or c.high}
    joints = [_Joint(c, places, head) for c in resolved
              if c.occ_a in places and c.occ_b in places
              and (c.occ_a == 0 or c.occ_a in head)
              and (c.occ_b == 0 or c.occ_b in head)]
    joints = [j for j in joints if not (j.a == j.b)
              and not (j.a in still and j.b in still)]

    def freedom(without: set) -> set:
        """The heads that can move without these constraints."""
        some = {i: Placement() for i in set(head.values()) | {0}}
        said = []
        for j in joints:
            held = j.c
            if j.id in without:
                if j.kind not in c3.VALUED:
                    continue
                # a joint let go of is still a joint: it may move its way
                held = replace(held, loose=True)
            said.append(replace(
                held, occ_a=j.a, occ_b=j.b,
                frame_a=replace(j.c.frame_a, origin=tuple(j.oa),
                                direction=tuple(j.da)),
                frame_b=replace(j.c.frame_b, origin=tuple(j.ob),
                                direction=tuple(j.db)),
                about=None if j.about is None else tuple(j.about),
                across=None if j.across is None else tuple(
                    tuple(v) for v in j.across)))
        loose = [i for i in some if i not in still]
        found = c3.freedom(some, said, loose)
        return {i for i in loose if found.dof.get(i, 6) > 0}
    plan = {"head": head, "places": places, "still": still,
            "joints": joints, "links": links, "let_go": let_go,
            "free": free, "notes": []}
    _freed(document, study, plan)
    moving = freedom(let_go | free)
    holding: List[int] = []
    if not moving:
        for j in joints:
            if j.id not in let_go and len(holding) < 12 and freedom(
                    let_go | free | {j.id}):
                holding.append(j.id)
        # an angle or a distance is what one lets go of
        first = [i for i in holding if next(
            j for j in joints if j.id == i).kind in (
                c3.ANGLE,) + c3.VALUED]
        holding = first + [i for i in holding if i not in first]
    return dict(plan, moving=moving, holding=holding)


def _name(document, cid: int) -> str:
    c = document.constraint(cid)
    return (c.name if c is not None else "") or "constraint %d" % cid


def prepare(document, study: MotionStudy, folder: str) -> MotionJob:
    """All the solver needs, written into ``folder``."""
    from ..core.asmtools import motion_value
    plan = _plan(document, study)
    head, places, joints = plan["head"], plan["places"], plan["joints"]
    notes: List[str] = list(plan["notes"])
    if not plan["moving"]:
        names = [_name(document, i) for i in plan["holding"][:3]]
        grounded = all(i in plan["still"] for i in set(head.values()))
        raise CannotMove(
            "nothing can move: every part is grounded" if grounded else
            "nothing can move: the constraints hold every part still"
            + (". Let go of %s, or of another one" % " or ".join(names)
               if names else ""), plan["holding"])
    # what stands still is one body, the ground
    ids = [0] + sorted(plan["moving"])
    index = {h: ids.index(h) if h in plan["moving"] else 0
             for h in set(head.values()) | {0}}
    members: List[List[int]] = [[] for _ in ids]
    names = ["the ground"] + [""] * (len(ids) - 1)
    weights: List[List[Tuple]] = [[] for _ in ids]
    whole_box, solids = kernel.bounding_box, {}
    live = [o for o in document.active() if o.id in head]
    low, high = np.full(3, np.inf), np.full(3, -np.inf)
    for o in live:
        i = index[head[o.id]]
        members[i].append(o.id)
        shape = o.shape.Moved(o.placement.location())
        solids[o.id] = shape
        b = np.array(whole_box(shape))
        low, high = np.minimum(low, b[:3]), np.maximum(high, b[3:])
        if i:
            if not names[i] or o.id == head[o.id]:
                names[i] = o.label
            weights[i] += _weigh(document, o, shape, notes)
    size = float(np.linalg.norm(high - low))
    bodies = [{"mass": 1.0, "centre": [0, 0, 0], "fixed": True,
               "inertia": np.eye(3).tolist()}]
    for i in range(1, len(ids)):
        if weights[i]:
            mass, centre, inertia = _sum(weights[i])
        else:
            b = np.array(whole_box(solids[members[i][0]]))
            mass, centre = 1e-9, (b[:3] + b[3:]) / 2
            inertia = 1e-9 * np.eye(3)
        bodies.append({"mass": mass, "centre": centre.tolist(),
                       "inertia": inertia.tolist()})
    items = [i for i in study.items if not i.suppressed]
    let_go = plan["let_go"]
    motors, springs, forces = [], [], []
    for item in items:
        _item(document, study, item, plan, index, names, notes, motors,
              springs, forces)
    rows: List[Dict[str, Any]] = []
    rubs: List[Dict[str, Any]] = []
    linked = {m.driver for m in plan["links"]} | {
        m.driven for m in plan["links"]}
    joined = set()
    for j in joints:
        a, b = index[j.a], index[j.b]
        if a == b:
            continue
        joined.add((min(a, b), max(a, b)))
        c = document.constraint(j.id)
        if j.kind in c3.VALUED:
            # held at its value only when it is neither let go of, linked
            # nor given a way to go
            j.c = replace(j.c, loose=j.c.loose or j.id in let_go
                          or j.id in linked or bool(c.low or c.high))
        elif j.id in let_go:
            continue
        found = j.rows()
        if j.kind in c3.JOINTS:
            if j.kind in c3.VALUED and (c.low or c.high):
                rows += _limited(document, c, j, joints, index, notes)
            rows += [dict(r, a=index[r["a"]], b=index[r["b"]])
                     for r in found]
        elif j.id in linked or c.low or c.high:
            found = [r for r in found if r["type"] not in (
                ms.ANGLE, ms.ALONG) and not (j.kind == c3.ANGLE)]
            if c.low or c.high:
                rows += _limited(document, c, j, joints, index, notes)
        if j.kind not in c3.JOINTS:
            rows += [dict(r, a=index[r["a"]], b=index[r["b"]])
                     for r in found]
        line = j.axis()
        if line is not None:
            rubs.append(dict(way="axle", a=a, b=b, con=j.id,
                             oa=line[0].tolist(), da=line[1].tolist(),
                             radius=max(j.c.frame_a.radius,
                                        j.c.frame_b.radius)))
        elif any(r["type"] == ms.ALIGN for r in found):
            rubs.append(dict(way="slide", a=a, b=b, con=j.id,
                             oa=((j.oa + j.ob) / 2).tolist(),
                             da=j.da.tolist()))
    for link in plan["links"]:
        rows += _link(document, link, joints, index, notes, motion_value)
    gravity = [0.0, 0.0, 0.0]
    down = np.array(study.down, float)
    down /= np.linalg.norm(down)
    if study.gravity:
        gravity = (G * down).tolist()
    data: Dict[str, Any] = {
        "what": ms.MOTION, "length": study.length,
        "frames": int(min(1800, max(30, round(study.length * FRAMES)))),
        "size": max(size / 2, 1.0), "gravity": gravity, "bodies": bodies,
        "rows": rows, "rubs": rubs, "motors": motors, "springs": springs,
        "forces": forces, "friction": factor(study.joints, JOINTS),
        "slip": factor(study.surface, SURFACES),
        "bounce": factor(study.bounce, BOUNCES)}
    if study.floor:
        far = number_of(document, study.drop or "0", "How far down the "
                                                    "floor is")
        corners = np.array([[(low, high)[i][0], (low, high)[j][1],
                             (low, high)[k][2]] for i in (0, 1)
                            for j in (0, 1) for k in (0, 1)])
        deep = max(float((_lowest(solids[o.id], down, size)))
                   for o in live) if live else float(
                       (corners @ down).max())
        data["floor"] = {"at": ((deep + max(far, 0.0)) * down).tolist(),
                         "way": (-down).tolist()}
    pairs = [(a, b) for a in range(len(ids))
             for b in range(a + 1, len(ids))] if study.touching else []
    if pairs or study.floor:
        from .airflow import triangles
        skins = {}
        for i, some in enumerate(members):
            tris = [triangles(solids[o], max(size * 0.0015, 0.05))
                    for o in some]
            tris = [t for t in tris if len(t)]
            if not tris:
                continue
            p, back = np.unique(np.round(np.concatenate(tris).reshape(
                -1, 3), 6), axis=0, return_inverse=True)
            skins["p%d" % i], skins["t%d" % i] = p, back.reshape(-1, 3)
        np.savez(os.path.join(folder, "skins.npz"), **skins)
        data["pairs"] = pairs
        data["joined"] = sorted(joined)
    if not study.gravity and not items:
        notes.append("nothing pushes on it: turn gravity on, or add a "
                     "motor or a force")
    if not any(o.grounded for o in live) and not study.floor \
            and study.gravity:
        notes.append("no part is grounded and there is no floor: it all "
                     "falls")
    with open(os.path.join(folder, "job.json"), "w", encoding="utf-8") as fh:
        json.dump(data, fh)
    return MotionJob(folder, data, names, members, places, notes, items,
                     {j.id: _name(document, j.id) for j in joints})


def _lowest(shape, down: np.ndarray, size: float) -> float:
    from .airflow import triangles
    tris = triangles(shape, max(size * 0.0004, 0.05))
    return float((tris.reshape(-1, 3) @ down).max()) if len(tris) \
        else -math.inf


def _limited(document, c, j, joints, index, notes) -> List[Dict[str, Any]]:
    scope = dict(document.component_values or {})
    scope.update(document.params.scope())
    from ..core.params import evaluate

    def said(text):
        return float(evaluate(text, scope)) if text else None
    try:
        low, high = said(c.low), said(c.high)
    except Exception:                                   # noqa: BLE001
        notes.append("the limits of %s make no sense, so it has none"
                     % _name(document, c.id))
        low = high = None
    if j.turns:
        r = j.value() if j.kind == c3.HINGE else _start_angle(j, joints)
        if r is None:
            return []
        low, high = (None if v is None else math.radians(v)
                     for v in (low, high))
        ends = [v for v in (low, high) if v is not None]
        if j.kind == c3.HINGE and ends:
            # a turn more or less is the same place
            r["begin"] += 2 * math.pi * round(
                (sum(ends) / len(ends) - r["begin"]) / (2 * math.pi))
    elif j.kind in c3.JOINTS:
        r = j.value()
        if r is None:
            return []
    else:
        r = next((r for r in j.rows() if r["type"] == ms.ALONG), None)
        if r is None:
            return []
    if low is not None and high is not None and low > high:
        low, high = high, low
    return [dict(r, a=index[r["a"]], b=index[r["b"]], soft=True, low=low,
                 high=high)]


def _link(document, link, joints, index, notes, motion_value) -> List[Dict[str, Any]]:
    """Gears, belts, screws, racks and cams, as rows of two values."""
    by = {j.id: j for j in joints}
    one, two = by.get(link.driver), by.get(link.driven)
    if one is None or two is None:
        return []

    def row(j):
        if j.kind == c3.ANGLE:
            return _start_angle(j, joints)
        if j.kind in c3.VALUED:
            return j.value()
        return next((r for r in j.rows() if r["type"] == ms.ALONG), None)
    a, b = row(one), row(two)
    if a is None or b is None:
        notes.append("the link from %s to %s could not be followed" % (
            _name(document, link.driver), _name(document, link.driven)))
        return []
    # its ratio, from what it says itself: the value one on, less this one
    turns, drives = one.turns, two.turns
    unit_in = 180 / math.pi if turns else 1.0
    unit_out = math.pi / 180 if drives else 1.0
    zero = motion_value(document, link, 0.0) * unit_out
    a = dict(a, a=index[a["a"]], b=index[a["b"]])
    b = dict(b, a=index[b["a"]], b=index[b["b"]])
    if link.kind == "cam":
        ratio = (motion_value(document, link, 180.0) * unit_out - zero)
        return [dict(b, link="cam", ratio=ratio, shift=zero, other=a)]
    ratio = (motion_value(document, link, unit_in) * unit_out - zero)
    if a["type"] == ms.ANGLE:
        start = a["begin"]
    else:
        start = float((np.array(a["ob"]) - np.array(a["oa"]))
                      @ np.array(a["da"]))
    now = b["begin"] if b["type"] == ms.ANGLE else float(
        (np.array(b["ob"]) - np.array(b["oa"])) @ np.array(b["da"]))
    # from where they stand: a turn more or less is the same place
    return [dict(b, link="gear", ratio=ratio, shift=now - ratio * start,
                 other=a)]


def _drive(document, item, shape, plan) -> Tuple[np.ndarray, np.ndarray,
                                                 Optional[int]]:
    """Which way a motor turns or a pusher goes, where, and against which
    part: the one that shares its axle or its slide."""
    name = item.name or LABELS[item.kind]
    frame = c3.frame_from_shape(shape)
    if item.kind == MOTOR and (frame is None or frame.kind not in c3.AXIAL):
        raise StudyError("%s: it has to go on a round face or a round edge, "
                         "the axle it turns" % name)
    if frame is None or not np.linalg.norm(frame.direction) > 0.5:
        raise StudyError("%s: it has to go on a flat face, or a round one "
                         "to push along its axis" % name)
    way = np.array(frame.direction, float)
    way /= np.linalg.norm(way)
    at = np.array(frame.origin, float)
    owner = plan["head"].get(item.targets[0].occurrence, 0)
    joints = [j for j in plan["joints"] if owner in (j.a, j.b)
              and j.id not in plan["let_go"]]
    for j in joints:
        line = j.axis()
        if line is None or abs(float(line[1] @ way)) < 0.999:
            continue
        near = np.linalg.norm(np.cross(at - line[0], way)) < 0.01 * (
            1 + frame.radius)
        if near or item.kind == PUSHER:
            return way, at, j.b if j.a == owner else j.a
    if item.kind == PUSHER:
        for j in joints:
            # flat faces that slide on each other, across the way it goes
            if abs(float(j.da @ way)) < 0.02:
                return way, at, j.b if j.a == owner else j.a
    return way, at, None


def _freed(document, study, plan) -> None:
    """The angles and distances that would hold what a motor or a pusher
    is there to move, let go of."""
    still = plan["still"]
    for item in study.items:
        if item.suppressed or item.kind not in (MOTOR, PUSHER) \
                or not item.targets:
            continue
        shape = placed(document, item.targets[0])
        if shape is None:
            continue
        way, _at, other = _drive(document, item, shape, plan)
        owner = plan["head"].get(item.targets[0].occurrence, 0)
        ends = [{owner} | (still if owner in still else set()),
                {other or 0} | (still if (other or 0) in still else set())]
        for j in plan["joints"]:
            if j.id in plan["let_go"] or j.id in plan["free"] or not (
                    j.a in ends[0] and j.b in ends[1]
                    or j.b in ends[0] and j.a in ends[1]):
                continue
            if j.kind in c3.VALUED and j.c.loose:
                continue
            if (item.kind == MOTOR and j.turns) or (
                    item.kind == PUSHER and j.kind in (
                        c3.MATE, c3.FLUSH, c3.SLIDER, c3.CYLINDER)
                    and (j.axis() is None or j.kind in c3.VALUED)
                    and abs(float(j.da @ way)) > 0.999):
                plan["let_go"].add(j.id)
                plan["notes"].append("%s is let go of, for %s to move it" % (
                    _name(document, j.id), item.name or LABELS[item.kind]))


def _item(document, study, item, plan, index, names, notes, motors, springs,
          forces) -> None:
    name = item.name or LABELS[item.kind]
    head = plan["head"]
    shapes = [placed(document, t) for t in item.targets]
    if len(shapes) < item.wants:
        raise StudyError("%s: %s" % (name, {
            MOTOR: "click the round face or the rim of the axle it turns",
            PUSHER: "click a face of the part it pushes along",
            SPRING: "click where each of its two ends is",
            PUSH: "click where it pushes"}[item.kind]))
    if any(s is None for s in shapes):
        raise StudyError("%s: what it was on is gone, click it again" % name)
    value = number_of(document, item.value, name)
    owners = [head.get(t.occurrence, 0) for t in item.targets]
    if item.kind == SPRING:
        a, b = (index[o] for o in owners[:2])
        if a == b:
            raise StudyError("%s: its two ends are on parts that do not "
                             "move against each other" % name)
        if value <= 0:
            raise StudyError("%s: its stiffness has to be more than "
                             "nothing" % name)
        ends = [np.array(a_point_on(s)) for s in shapes[:2]]
        far = float(np.linalg.norm(ends[1] - ends[0]))
        rest = number_of(document, item.rest, name + ", its length") \
            if item.rest.strip() else far
        damp = number_of(document, item.damp, name + ", its damping") \
            if item.damp.strip() else 0.0
        springs.append(dict(a=a, b=b, oa=ends[0].tolist(),
                            ob=ends[1].tolist(), stiff=value,
                            damp=max(0.0, damp), rest=max(0.0, rest),
                            item=item.id))
        return
    body = index[owners[0]]
    if item.kind == PUSH:
        if not body:
            raise StudyError("%s: %s cannot move, so there is no use in "
                             "pushing it" % (name, _label(
                                 document, item.targets[0].occurrence)))
        way = np.array(item.direction, float) if item.direction else None
        if way is None:
            out = outward(shapes[0]) if shapes[0].ShapeType() == \
                kernel.TopAbs_FACE else None
            if out is None:
                raise StudyError("%s: say which way it pushes" % name)
            way = -out
        way = way / np.linalg.norm(way) * (-1 if item.flip else 1)
        until = number_of(document, item.until, name + ", how long") \
            if item.until.strip() else None
        forces.append(dict(body=body, at=list(a_point_on(shapes[0])),
                           force=(way * value).tolist(), until=until,
                           turns=item.direction is None, item=item.id))
        return
    way, at, other = _drive(document, item, shapes[0], plan)
    if other is None:
        if not body:
            raise StudyError("%s: %s cannot move. Put it on the part that "
                             "is to go" % (name, _label(
                                 document, item.targets[0].occurrence)))
        other = 0
        notes.append("%s works against the ground: no constraint says "
                     "which part %s is on" % (name, names[body]))
    a, b = index[other], body
    if not b:
        # put on the part that stands still: it turns the other one
        a, b = b, a
        way = -way
    most = number_of(document, item.most, name + ", the most it gives") \
        if item.most.strip() else 0.0
    if most < 0:
        raise StudyError("%s: the most it gives is less than nothing" % name)
    turns = item.kind == MOTOR
    if not value and not most:
        value = 0.0
    motors.append(dict(
        a=a, b=b, oa=at.tolist(), ob=at.tolist(),
        da=(way * (-1 if item.flip else 1)).tolist(), turns=turns,
        speed=value * 2 * math.pi / 60 if turns else value,
        # it takes a moment to get going, or its first push would be a blow
        ramp=min(0.2, study.length / 10),
        most=most * 1000.0 if turns else most, item=item.id))


def _label(document, occurrence: int) -> str:
    found = document.occurrence(occurrence) if occurrence else None
    return found.label if found is not None else "that part"


# -------------------------------------------------------------- the answer


@dataclass
class MotionResult:
    study: str
    job: MotionJob
    summary: Dict[str, Any]
    t: np.ndarray
    x: np.ndarray                       # (moment, body, 3)
    R: np.ndarray
    v: np.ndarray
    w: np.ndarray
    energy: np.ndarray
    push: np.ndarray                    # (moment, joint): N
    cons: np.ndarray
    drive: np.ndarray                   # (moment, motor): N mm or N
    pull: np.ndarray                    # (moment, spring): N

    @property
    def length(self) -> float:
        return float(self.t[-1])

    def at(self, when: float) -> Dict[int, Placement]:
        """Where every moving component is, at a time."""
        k = min(max(when, 0.0), self.length) / self.length \
            * (len(self.t) - 1)
        i = min(int(k), len(self.t) - 2)
        f = k - i
        out: Dict[int, Placement] = {}
        for b, some in enumerate(self.job.members):
            if not b:
                continue
            start = np.array(self.job.data["bodies"][b]["centre"])
            x = (1 - f) * self.x[i, b] + f * self.x[i + 1, b]
            R0 = self.R[i, b].astype(float)
            step = np.array(rotation_vector(self.R[i + 1, b] @ R0.T))
            R = ms.turned(f * step[None])[0] @ R0
            for oid in some:
                was = self.job.places[oid]
                out[oid] = Placement(
                    list(x + R @ (np.array(was.position) - start)),
                    list(rotation_vector(R @ was.matrix())))
        return out

    def body_of(self, occurrence: int) -> int:
        return next((i for i, some in enumerate(self.job.members)
                     if occurrence in some), 0)

    def path(self, body: int) -> np.ndarray:
        return self.x[:, body]

    def curve(self, body: int, what: str) -> np.ndarray:
        """Speed (mm/s), turning (rpm), or height moved (mm) of a part."""
        if what == "speed":
            return np.linalg.norm(self.v[:, body], axis=1)
        if what == "turning":
            return np.linalg.norm(self.w[:, body], axis=1) * 60 / (
                2 * math.pi)
        g = np.array(self.job.data["gravity"])
        up = -g / np.linalg.norm(g) if g.any() else np.array([0, 0, 1.0])
        return (self.x[:, body] - self.x[0, body]) @ up

    def swing(self, body: int) -> Optional[float]:
        """Seconds to go to and fro once, for something that does."""
        w = self.w[:, body]
        way = np.linalg.svd(w - 0, full_matrices=False)[2][0]
        s = w @ way
        if np.abs(s).max() < 1e-3:
            return None
        k = np.flatnonzero((s[:-1] < 0) & (s[1:] >= 0))
        if len(k) < 2:
            return None
        when = self.t[k] - s[k] * (self.t[k + 1] - self.t[k]) / (
            s[k + 1] - s[k])
        each = np.diff(when)
        if each.std() > 0.05 * each.mean():
            return None
        return float(each.mean())

    def lines(self) -> List[str]:
        out: List[str] = []
        names = self.job.names
        for b in range(1, len(names)):
            fast = self.curve(b, "speed")
            spin = self.curve(b, "turning")
            k = int(fast.argmax())
            words = "%s: up to %s at %.2f s" % (
                names[b], _speed(fast[k]), self.t[k])
            each = self.swing(b)
            if each is not None:
                words += ", back and forth every %.3g s" % each
            elif spin.max() > 1:
                words += ", turning at up to %.3g rpm" % spin.max()
            if fast.max() < 0.01 and spin.max() < 0.01:
                words = "%s: stays where it is" % names[b]
            out.append(words)
        by = {i.id: i for i in self.job.items}
        for j, m in enumerate(self.job.data["motors"]):
            most = float(np.abs(self.drive[:, j]).max())
            power = float(np.abs(self.drive[:, j] * self._going(m)).max()
                          ) / 1000.0
            out.append("%s gives up to %s, %.3g W" % (
                by[m["item"]].name, "%.3g N m" % (most / 1000)
                if m["turns"] else "%.3g N" % most, power))
        for j, s in enumerate(self.job.data["springs"]):
            most = float(self.pull[np.abs(self.pull[:, j]).argmax(), j])
            out.append("%s %s with up to %.3g N" % (
                by[s["item"]].name, "pulls" if most >= 0 else "pushes",
                abs(most)))
        if len(self.cons):
            most = self.push.max(0)
            for j in np.argsort(-most)[:6]:
                if most[j] > 1e-3:
                    out.append("%s carries up to %.3g N" % (
                        self.job.joints.get(int(self.cons[j]), "A joint"),
                        most[j]))
        for a, b, hit, when in sorted(self.summary["hits"],
                                      key=lambda h: h[3])[:6]:
            other = "the floor" if a < 0 else names[a]
            out.append("%s meets %s, hardest at %.2f s" % (
                names[b], other, when))
        return out + ["Note: " + n for n in self.summary["notes"]]

    def _going(self, m) -> np.ndarray:
        d = np.einsum("tij,j->ti", self.R[:, m["a"]], np.array(m["da"]))
        some = self.w if m["turns"] else self.v
        return np.einsum("ti,ti->t", some[:, m["b"]] - some[:, m["a"]], d)


def _speed(v: float) -> str:
    return "%.3g m/s" % (v / 1000) if v >= 1000 else "%.3g mm/s" % v


def work(job: MotionJob, study: MotionStudy,
         say: Callable[[str], None] = lambda t: None,
         started: Callable[[Any], None] = lambda s: None) -> MotionResult:
    """The job run, in a process of its own; touches no model."""
    solving = Solving(job.folder)
    started(solving)
    solving.wait(say)
    if solving.stopped:
        raise StudyError("stopped")
    path = os.path.join(job.folder, "result.json")
    if not os.path.isfile(path):
        raise StudyError("the solver stopped without an answer")
    with open(path, encoding="utf-8") as fh:
        said = json.load(fh)
    if not said.pop("ok"):
        raise StudyError(said.get("why", "no answer"))
    said["notes"] = job.notes + said["notes"]
    with np.load(os.path.join(job.folder, "result.npz")) as data:
        got = {k: data[k] for k in data.files}
    return MotionResult(study=study.name, job=job, summary=said, **got)


def run(document, study: MotionStudy, say=lambda t: None,
        started=lambda s: None) -> MotionResult:
    folder = tempfile.mkdtemp(prefix="ic_motion_")
    try:
        return work(prepare(document, study, folder), study, say, started)
    finally:
        shutil.rmtree(folder, ignore_errors=True)
