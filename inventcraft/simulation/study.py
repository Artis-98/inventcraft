"""A static study: what holds the model, what pushes on it, the answer.

A study is kept with the part or the assembly.  Its supports and loads
hold on to faces, edges and corners the way features do, so they stay
where they were put when the model changes; in an assembly each names its
component as well.  ``run`` joins what touches, writes the job for
solver.py, starts it in a process of its own and reads the answer back.

Bodies and components that touch are taken as one piece there, as if
glued or fully welded.  Nothing slides, lifts off or yields: past the
yield strength the stresses are not to be believed, only that it yields.
"""
from __future__ import annotations

import json
import math
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

import numpy as np

from ..core import kernel, materials
from ..core.naming import ShapeRef, fingerprint
from ..core.params import evaluate

FIXED, PIN, FRICTIONLESS = "fixed", "pin", "frictionless"
FORCE, PRESSURE, MOMENT, BEARING = "force", "pressure", "moment", "bearing"
CONSTRAINTS = (FIXED, PIN, FRICTIONLESS)
# wind on the whole of it, water that pushes more the deeper it is
WIND, WATER = "wind", "water"
LOADS = (FORCE, PRESSURE, MOMENT, BEARING, WIND, WATER)
# how much a shape takes of the wind's push, all told (EN 1991-1-4)
SHAPES = (("Box or cabinet", "1.3"), ("Flat sign or panel", "1.8"),
          ("Round pole or tank", "1.2"))
# kg/m3
LIQUIDS = (("Water", "1000"), ("Sea water", "1025"), ("Oil", "900"))
WINDY = 1.25                                        # kg/m3, air
# where it is so warm, what warms it, what cools it
TEMPERATURE, HEATING, COOLING = "temperature", "heat", "cooling"
HEATS = (TEMPERATURE, HEATING, COOLING)
LABELS = {TEMPERATURE: "Temperature", HEATING: "Heat Source",
          COOLING: "Cooling", FIXED: "Fixed", PIN: "Pin", FRICTIONLESS: "Frictionless",
          FORCE: "Force", PRESSURE: "Pressure", MOMENT: "Moment",
          BEARING: "Bearing Load", WIND: "Wind", WATER: "Water"}
UNITS = {TEMPERATURE: "\u00b0C", HEATING: "W", COOLING: "W/m\u00b2K",
         FORCE: "N", BEARING: "N", PRESSURE: "MPa", MOMENT: "N m",
         WIND: "m/s", WATER: "mm"}
GRAVITY = 9810.0                                    # mm/s2
# parts this close are touching
TOUCH = 0.01


class StudyError(Exception):
    """Why a study could not be run, in words for a person."""


@dataclass
class Target:
    """A face, edge or corner, and in an assembly whose."""

    ref: ShapeRef
    occurrence: int = 0
    # how many faces (or edges, corners) there were: with as many again,
    # one that has moved is known by its number
    count: int = 0

    def to_dict(self) -> Dict[str, Any]:
        out: Dict[str, Any] = {"ref": self.ref.to_dict()}
        if self.occurrence:
            out["occurrence"] = self.occurrence
        if self.count:
            out["count"] = self.count
        return out

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "Target":
        return cls(ShapeRef.from_dict(d["ref"]), int(d.get("occurrence", 0)),
                   int(d.get("count", 0)))

    def same_as(self, other: "Target") -> bool:
        return (self.occurrence == other.occurrence
                and self.ref.same_as(other.ref))


@dataclass
class Item:
    """One support or one load."""

    kind: str = FIXED
    id: int = 0
    name: str = ""
    targets: List[Target] = field(default_factory=list)
    value: str = "100"                  # an expression, in UNITS[kind]
    # which way a force goes or what a moment turns about: "" is square to
    # the face, into it (or round its axis); otherwise a vector
    direction: Optional[Tuple[float, float, float]] = None
    flip: bool = False
    # what a pin holds
    radial: bool = True
    axial: bool = True
    tangential: bool = False
    suppressed: bool = False
    # heat that comes from all through the part, not only the face picked
    whole: bool = False
    # how warm the air is that cools a face: "" is the study's
    air: str = ""
    factor: str = "1.3"                 # of the wind's push, by its shape
    density: str = "1000"               # of the water, kg/m3

    @property
    def is_heat(self) -> bool:
        return self.kind in HEATS

    @property
    def sized(self) -> bool:
        return self.kind not in CONSTRAINTS

    @property
    def is_load(self) -> bool:
        return self.kind in LOADS

    def to_dict(self) -> Dict[str, Any]:
        out: Dict[str, Any] = {
            "kind": self.kind, "id": self.id, "name": self.name,
            "targets": [t.to_dict() for t in self.targets]}
        if self.is_load:
            out["value"] = self.value
            if self.direction:
                out["direction"] = list(self.direction)
            if self.flip:
                out["flip"] = True
            if self.kind == WIND:
                out["factor"] = self.factor
            if self.kind == WATER:
                out["density"] = self.density
        if self.is_heat:
            out["value"] = self.value
            if self.whole:
                out["whole"] = True
            if self.air:
                out["air"] = self.air
        if self.kind == PIN:
            out.update(radial=self.radial, axial=self.axial,
                       tangential=self.tangential)
        if self.suppressed:
            out["suppressed"] = True
        return out

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "Item":
        way = d.get("direction")
        return cls(kind=str(d.get("kind", FIXED)), id=int(d.get("id", 0)),
                   name=str(d.get("name", "")),
                   targets=[Target.from_dict(t)
                            for t in d.get("targets", [])],
                   value=str(d.get("value", "100")),
                   direction=tuple(float(v) for v in way) if way else None,
                   flip=bool(d.get("flip")),
                   radial=bool(d.get("radial", True)),
                   axial=bool(d.get("axial", True)),
                   tangential=bool(d.get("tangential", False)),
                   whole=bool(d.get("whole")), air=str(d.get("air", "")),
                   factor=str(d.get("factor", "1.3")),
                   density=str(d.get("density", "1000")),
                   suppressed=bool(d.get("suppressed")))


# what a study asks: how it bends and is stressed, how it rings, or when
# it gives way sideways
STRESS, VIBRATION, BUCKLING = "stress", "vibration", "buckling"
# or how warm it gets, or where the material does any good
HEAT, SHAPE = "heat", "shape"
KINDS = {STRESS: "Stress", VIBRATION: "Vibration", BUCKLING: "Buckling",
         HEAT: "Heat", SHAPE: "Lighter Shape"}


@dataclass
class Study:
    name: str = "Study 1"
    kind: str = STRESS
    modes: int = 6                  # how many shapes, ringing or buckling
    # what shakes it, a motor's speed: turns a minute, an expression
    speed: str = ""
    # the air around it, and what it takes from every face nothing was said
    # about: W/m2K, 10 for still air and what the face radiates
    air: str = "22"
    still: float = 10.0
    # of the material, %, and the thinnest it may get, mm, an expression
    keep: float = 40.0
    thin: str = ""
    items: List[Item] = field(default_factory=list)
    gravity: bool = False
    down: Tuple[float, float, float] = (0.0, 0.0, -1.0)
    # the mesh: 1 is what suits the model, 2 twice as fine
    fineness: float = 1.0
    # meshed finer and solved again this many times at most, until the
    # highest stress settles
    refine: int = 0
    # components left out, by id
    left_out: List[int] = field(default_factory=list)

    def item(self, item_id: int) -> Optional[Item]:
        return next((i for i in self.items if i.id == item_id), None)

    def add(self, item: Item) -> Item:
        item.id = max([i.id for i in self.items] + [0]) + 1
        if not item.name:
            n = 1
            names = {i.name for i in self.items}
            while "%s %d" % (LABELS[item.kind], n) in names:
                n += 1
            item.name = "%s %d" % (LABELS[item.kind], n)
        self.items.append(item)
        return item

    def to_dict(self) -> Dict[str, Any]:
        return {"name": self.name, "items": [i.to_dict() for i in self.items],
                **({"kind": self.kind, "modes": self.modes,
                    "speed": self.speed} if self.kind != STRESS else {}),
                **({"air": self.air, "still": self.still}
                   if self.kind == HEAT else {}),
                **({"keep": self.keep, "thin": self.thin}
                   if self.kind == SHAPE else {}),
                "gravity": self.gravity, "down": list(self.down),
                "fineness": self.fineness, "refine": self.refine,
                "left_out": list(self.left_out)}

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "Study":
        return cls(name=str(d.get("name", "Study 1")),
                   kind=d["kind"] if d.get("kind") in KINDS else STRESS,
                   modes=max(1, min(20, int(d.get("modes", 6)))),
                   speed=str(d.get("speed", "")),
                   air=str(d.get("air", "22")),
                   still=max(0.0, float(d.get("still", 10.0))),
                   keep=max(5.0, min(95.0, float(d.get("keep", 40.0)))),
                   thin=str(d.get("thin", "")),
                   items=[Item.from_dict(i) for i in d.get("items", [])
                          if i.get("kind") in CONSTRAINTS + LOADS + HEATS],
                   gravity=bool(d.get("gravity")),
                   down=tuple(float(v) for v in d.get("down", (0, 0, -1))),
                   fineness=float(d.get("fineness", 1.0)),
                   refine=int(d.get("refine", 0)),
                   left_out=[int(v) for v in d.get("left_out", [])])


def studies_of(document) -> List[Study]:
    # those of another kind, airflow, are kept in the same list
    return [Study.from_dict(d) for d in
            getattr(document, "studies", None) or [] if not d.get("what")]


def keep(document, study: Study, was: str = "") -> None:
    """The study saved with the document, in place of the one it was."""
    rows = [dict(d) for d in document.studies]
    at = next((i for i, d in enumerate(rows)
               if d.get("name") == (was or study.name)), None)
    if at is None:
        rows.append(study.to_dict())
    else:
        rows[at] = study.to_dict()
    document.studies = rows


def drop(document, name: str) -> None:
    document.studies = [d for d in document.studies if d.get("name") != name]


def fresh_name(document) -> str:
    names = {d.get("name") for d in document.studies}
    n = 1
    while "Study %d" % n in names:
        n += 1
    return "Study %d" % n


# -------------------------------------------------------- what is picked


def _whole(document, occurrence: int):
    if not occurrence:
        return getattr(document, "shape", None)
    found = document.occurrence(occurrence)
    return None if found is None or found.suppressed else found.shape


def capture(document, shape, occurrence: int = 0) -> Optional[Target]:
    """A target from a face, edge or corner; of a component, in the
    component's own coordinates."""
    from ..core import annotations
    whole = _whole(document, occurrence)
    if whole is None:
        return None
    refs, _kinds = annotations.capture(whole, [shape])
    if not refs:
        return None
    ref = ShapeRef.from_dict(refs[0])
    if ref.kind != "vertex":
        # what made it, so it is still found when the part is longer
        ref.attach_roles(whole, shape)
    return Target(ref, occurrence, len(ref._pool(whole)))


def placed(document, target: Target, moved=None):
    """The target's face, edge or corner where it is now, or None.
    ``moved`` is its component's shape already in its place: two moves by
    the same amount are two places to OpenCASCADE, so only a face taken
    out of that very shape is one of that shape's."""
    whole = _whole(document, target.occurrence)
    if whole is None:
        return None
    try:
        found = target.ref.resolve(whole)
    except Exception:                                   # noqa: BLE001
        return None
    if found is None:
        return None
    if not target.ref.resolved:
        # not where it was, and what made it does not say: its number, if
        # the part has as many as it had and that one is of the same kind
        pool = target.ref._pool(whole)
        at = target.ref.index
        if target.count != len(pool) or not 0 <= at < len(pool):
            return None
        found = pool[at]
        if fingerprint(found, target.ref.kind, at)["geom"] \
                != target.ref.geom:
            return None
    if target.occurrence:
        if moved is None:
            moved = whole.Moved(document.occurrence(
                target.occurrence).placement.location())
        kind = found.ShapeType()
        for a, b in zip(kernel.explore(whole, kind),
                        kernel.explore(moved, kind)):
            if a.IsSame(found):
                return b
        return None
    return found


def _frame(shape):
    from ..core import constraints3d
    return constraints3d.frame_from_shape(shape)


def outward(face) -> Optional[np.ndarray]:
    """The mean way a face looks, or None for one that looks all round."""
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.BRepTools import BRepTools
    from OCP.gp import gp_Pnt, gp_Vec
    from OCP.TopAbs import TopAbs_REVERSED
    from OCP.TopoDS import TopoDS
    face = TopoDS.Face_s(face)
    u0, u1, v0, v1 = BRepTools.UVBounds_s(face)
    surface = BRepAdaptor_Surface(face)
    total, size = np.zeros(3), 0.0
    for i in range(12):
        for j in range(4):
            p, du, dv = gp_Pnt(), gp_Vec(), gp_Vec()
            surface.D1(u0 + (u1 - u0) * (i + 0.5) / 12,
                       v0 + (v1 - v0) * (j + 0.5) / 4, p, du, dv)
            n = du.Crossed(dv)
            v = np.array((n.X(), n.Y(), n.Z()))
            total += v
            size += float(np.linalg.norm(v))
    if size <= 0 or np.linalg.norm(total) < 0.05 * size:
        return None
    total /= np.linalg.norm(total)
    return -total if face.Orientation() == TopAbs_REVERSED else total


def vector_of(document, item: Item, shapes: Sequence[Any]) -> np.ndarray:
    """Which way a load goes or turns, as a unit vector."""
    from OCP.TopAbs import TopAbs_EDGE, TopAbs_FACE
    way = None
    if item.direction and any(item.direction):
        way = np.array(item.direction, float)
    elif shapes:
        first = shapes[0]
        frame = _frame(first)
        if item.kind in (MOMENT,):
            if frame is not None:
                way = np.array(frame.direction, float)
        elif item.kind == BEARING:
            # across the hole; down if it lies level, along X otherwise
            axis = np.array(frame.direction, float) if frame is not None \
                else np.array((0, 0, 1.0))
            for guess in ((0, 0, -1.0), (1.0, 0, 0)):
                guess = np.array(guess) - axis * float(np.dot(guess, axis))
                if np.linalg.norm(guess) > 0.5:
                    way = guess
                    break
        elif first.ShapeType() == TopAbs_FACE:
            out = outward(first)
            way = -out if out is not None else None
        elif first.ShapeType() == TopAbs_EDGE and frame is not None:
            way = np.array((0, 0, -1.0))
        else:
            way = np.array((0, 0, -1.0))
    if way is None or not np.linalg.norm(way) > 0:
        raise StudyError("%s needs a direction: its face looks no one way"
                         % item.name)
    way = way / np.linalg.norm(way)
    return -way if item.flip else way


def a_point_on(shape) -> Tuple[float, float, float]:
    """A point of a face, edge or corner to draw its arrow at: its middle,
    or for a face with a hole there, the nearest of it."""
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeVertex
    from OCP.BRepExtrema import BRepExtrema_DistShapeShape
    from OCP.gp import gp_Pnt
    from OCP.TopAbs import TopAbs_VERTEX
    if shape.ShapeType() == TopAbs_VERTEX:
        return kernel.vertex_point(shape)
    middle = kernel.shape_centre(shape)
    near = BRepExtrema_DistShapeShape(
        BRepBuilderAPI_MakeVertex(gp_Pnt(*middle)).Vertex(), shape)
    if near.IsDone() and near.NbSolution():
        p = near.PointOnShape2(1)
        return (p.X(), p.Y(), p.Z())
    return middle


def check(item: Item, shapes: Sequence[Any]) -> None:
    """Whether an item can go on these, or a StudyError in words."""
    from OCP.TopAbs import TopAbs_FACE
    only_faces = all(s.ShapeType() == TopAbs_FACE for s in shapes)
    frame = _frame(shapes[0]) if shapes else None
    name = item.name or LABELS[item.kind]
    if item.kind in (PIN, BEARING) and (
            not only_faces or frame is None or not frame.radius):
        raise StudyError("%s goes on a round face: a hole or a shaft" % name)
    if item.kind in (FRICTIONLESS, PRESSURE, MOMENT, WATER) + HEATS \
            and not only_faces:
        raise StudyError("%s goes on faces only" % name)
    if item.is_load and not only_faces and any(
            s.ShapeType() == TopAbs_FACE for s in shapes):
        raise StudyError("%s is on faces and on edges: give each a load of "
                         "its own" % name)
    if item.kind == PIN and not (item.radial or item.axial
                                 or item.tangential):
        raise StudyError("%s holds nothing: tick what it holds" % name)


def value_of(document, item: Item) -> float:
    try:
        return float(evaluate(item.value, _values(document)))
    except Exception as exc:                            # noqa: BLE001
        raise StudyError("%s: %r is not a size: %s" % (
            item.name, item.value, exc))


def number_of(document, words: str, name: str) -> float:
    try:
        got = float(evaluate(words, _values(document)))
        if not math.isfinite(got):
            raise ValueError("not a number")
        return got
    except Exception as exc:                            # noqa: BLE001
        raise StudyError("%s: %r is not a size: %s" % (name, words, exc)) \
            from None


def weather_of(document, study: Study, item: Item) -> Dict[str, Any]:
    """Wind or water in numbers: N, mm, MPa; or a StudyError."""
    size, name = value_of(document, item), item.name or LABELS[item.kind]
    if not size > 0:
        raise StudyError("%s: its %s has to be more than nothing" % (
            name, "speed" if item.kind == WIND else "depth"))
    if item.kind == WIND:
        factor = number_of(document, item.factor, name + ", its shape")
        if not factor > 0:
            raise StudyError("%s: its shape factor has to be more than "
                             "nothing" % name)
        way = np.array(item.direction or (1, 0, 0), float)
        return {"way": (way / np.linalg.norm(way)).tolist(),
                "push": 0.5 * WINDY * size * size * 1e-6, "factor": factor}
    down = np.array(study.down, float)
    if not np.linalg.norm(down) > 0:
        raise StudyError("%s needs to know which way is down: set it in "
                         "Gravity" % name)
    density = number_of(document, item.density, name + ", its density")
    if not density > 0:
        raise StudyError("%s has to weigh something" % name)
    return {"depth": size, "per": density * GRAVITY * 1e-12,
            "down": (down / np.linalg.norm(down)).tolist()}


def heat_of(document, study: Study, item: Item) -> Dict[str, Any]:
    """What a heat item says in numbers, or a StudyError."""
    size = value_of(document, item)
    name = item.name or LABELS[item.kind]
    if item.kind == COOLING:
        if not size > 0:
            raise StudyError("%s takes no heat: about 10 in still air, 25 "
                             "to 100 in front of a fan" % name)
        return {"value": size, "air": number_of(
            document, item.air or study.air, name + ", the air")}
    if item.kind == TEMPERATURE and size < -273.15:
        raise StudyError("%s is colder than anything can be" % name)
    return {"value": size}


def speed_of(document, study: Study) -> float:
    """What shakes it, in turns a minute."""
    try:
        got = float(evaluate(study.speed, _values(document)))
    except Exception as exc:
        raise StudyError("the speed: %s" % exc) from None
    if not (got > 0 and math.isfinite(got)):
        raise StudyError("the speed has to be more than nothing")
    return got


def _values(document) -> Dict[str, float]:
    params = getattr(document, "params", None)
    try:
        return dict(params.scope()) if params is not None else {}
    except Exception:                                   # noqa: BLE001
        return {}


# ------------------------------------------------------------ the model


@dataclass
class Body:
    name: str
    material: str
    shape: Any
    occurrence: int = 0
    whole: Any = None                   # the component it is in, in place


def bodies_of(document, study: Study) -> List[Body]:
    out: List[Body] = []
    if hasattr(document, "occurrences"):
        for occurrence in document.occurrences:
            if (occurrence.suppressed or occurrence.shape is None
                    or occurrence.id in study.left_out
                    or not getattr(occurrence, "visible", True)):
                continue
            made_of = _materials(document, occurrence)
            whole = occurrence.shape.Moved(occurrence.placement.location())
            some = kernel.solids(whole)
            for i, solid in enumerate(some):
                out.append(Body(occurrence.label if len(some) == 1 else
                                "%s, body %d" % (occurrence.label, i + 1),
                                made_of(solid), solid, occurrence.id, whole))
        return out
    shape = getattr(document, "shape", None)
    some = kernel.solids(shape) if shape is not None else []
    named = list(getattr(document, "bodies", None) or [])
    for i, solid in enumerate(some):
        name, made_of = "Body %d" % (i + 1), document.material
        for body in named:
            if body.shape is not None and any(
                    solid.IsSame(s) for s in kernel.solids(body.shape)):
                name = body.name or name
                made_of = getattr(body, "material", "") or made_of
        out.append(Body(name, made_of, solid))
    return out


def _materials(document, occurrence) -> Callable[[Any], str]:
    """What a component's solids are made of.  A sub-assembly is opened
    up, and each solid known by where it is and how big."""
    from ..core import leaves

    def read(path: str) -> str:
        try:
            part = document._read_part(path)
            return getattr(part, "material", "") or "Generic"
        except Exception:                               # noqa: BLE001
            return "Generic"
    path = document.component_path(occurrence)
    if not path:
        return lambda solid: "Generic"
    if not path.lower().endswith(".icasm"):
        name = read(path)
        return lambda solid: name
    known = []
    flat = leaves.flat(document)
    for leaf in flat.active():
        if leaf.shape is None:
            continue
        name = read(flat.component_path(leaf) or "")
        for solid in kernel.solids(leaf.shape.Moved(
                leaf.placement.location())):
            known.append((kernel.volume(solid), kernel.shape_centre(solid),
                          name))

    def find(solid) -> str:
        size, centre = kernel.volume(solid), kernel.shape_centre(solid)
        best = min(known, default=None, key=lambda k: math.dist(
            k[1], centre) + abs(k[0] - size) / max(size, 1e-9) * 10.0)
        return best[2] if best is not None else "Generic"
    return find


def _job_body(body: Body, notes: List[str], heat: bool = False
              ) -> Dict[str, Any]:
    known = materials.library().materials.get(body.material)
    if heat:
        carries = known.conductivity if known is not None else 0.0
        if carries <= 0:
            carries = 50.0
            said = ("how %s carries heat is not on record: steel's is used"
                    % (body.material or "Generic"))
            if said not in notes:
                notes.append(said)
        return {"name": body.name, "material": body.material,
                "conductivity": carries,
                "softens": known.softens if known is not None else 0.0}
    e = known.youngs_modulus * 1000.0 if known is not None else 0.0
    nu = known.poisson_ratio if known is not None else 0.0
    if e <= 0:
        e, nu = 210000.0, 0.3
        said = ("%s has no stiffness on record: steel's is used"
                % (body.material or "Generic"))
        if said not in notes:
            notes.append(said)
    if known is not None and known.printed:
        said = ("%s is printed: between its layers it is weaker than these "
                "numbers say" % body.material)
        if said not in notes:
            notes.append(said)
    return {"name": body.name, "material": body.material, "e": e,
            "nu": min(0.49, nu or 0.3),
            "yield": known.yield_strength if known is not None else 0.0,
            "density": (known.density if known is not None else 7.85) * 1e-9}


@dataclass
class Job:
    """What the solver is given, and what to make of its answer."""
    folder: str
    data: Dict[str, Any]
    bodies: List[Body]
    notes: List[str]
    # which bodies touch, by name, when there are several
    connected: Optional[List[List[str]]] = None


def _joined(bodies: List[Body], notes: List[str]):
    """One shape of them all, those that touch sharing the faces between;
    and for a face or edge of one, what it is in there."""
    from OCP.BOPAlgo import BOPAlgo_Builder

    if len(bodies) == 1:
        whole = bodies[0].shape
        return whole, [0], lambda s: [s]
    builder = BOPAlgo_Builder()
    for body in bodies:
        builder.AddArgument(body.shape)
    builder.SetRunParallel(True)
    builder.SetFuzzyValue(TOUCH)
    builder.Perform()
    if builder.HasErrors():
        raise StudyError("the parts could not be joined where they touch")
    whole = builder.Shape()

    def images(shape) -> List[Any]:
        got = list(builder.Modified(shape))
        return got or ([] if builder.IsDeleted(shape) else [shape])

    solids = kernel.solids(whole)
    owner = [-1] * len(solids)
    over = set()
    for b, body in enumerate(bodies):
        for image in images(body.shape):
            for i, solid in enumerate(solids):
                if solid.IsSame(image):
                    if owner[i] >= 0:
                        over.add((bodies[owner[i]].name, body.name))
                    else:
                        owner[i] = b
    for a, b in sorted(over)[:3]:
        notes.append("%s and %s go into each other: where they do, it is "
                     "taken as %s" % (a, b, a))
    if -1 in owner:
        raise StudyError("a piece of the joined parts belongs to none")
    return whole, owner, images


def _touching(whole, owner: List[int]) -> Dict[Tuple[int, int], int]:
    """Which bodies share faces, and how many: the joints found."""
    from OCP.TopAbs import TopAbs_FACE, TopAbs_SOLID
    from OCP.TopExp import TopExp
    from OCP.TopTools import TopTools_IndexedDataMapOfShapeListOfShape
    held = TopTools_IndexedDataMapOfShapeListOfShape()
    TopExp.MapShapesAndAncestors_s(whole, TopAbs_FACE, TopAbs_SOLID, held)
    solids = kernel.solids(whole)
    out: Dict[Tuple[int, int], int] = {}
    for i in range(1, held.Extent() + 1):
        both = list(held.FindFromIndex(i))
        if len(both) < 2:
            continue
        ends = sorted({owner[n] for n, s in enumerate(solids)
                       if any(s.IsSame(b) for b in both)})
        if len(ends) == 2:
            out[tuple(ends)] = out.get(tuple(ends), 0) + 1
    return out


def _points_along(edge) -> List[List[float]]:
    from OCP.BRepAdaptor import BRepAdaptor_Curve
    from OCP.GeomAbs import GeomAbs_CurveType
    from OCP.TopoDS import TopoDS
    curve = BRepAdaptor_Curve(TopoDS.Edge_s(edge))
    a, b = curve.FirstParameter(), curve.LastParameter()
    n = 1 if curve.GetType() == GeomAbs_CurveType.GeomAbs_Line else 240
    out = []
    for i in range(n + 1):
        p = curve.Value(a + (b - a) * i / n)
        out.append([p.X(), p.Y(), p.Z()])
    return out


def mesh_size(shape, fineness: float = 1.0) -> float:
    """An element size that suits the model: a twelfth of its length, and
    not much more than its walls are thick."""
    box = kernel.bounding_box(shape)
    longest = max(box[3] - box[0], box[4] - box[1], box[5] - box[2])
    volume, area = kernel.volume(shape), kernel.surface_area(shape)
    wall = 2.0 * volume / area if area > 0 else longest
    size = min(longest / 12.0, max(1.2 * wall, longest / 80.0))
    return size / max(0.05, float(fineness))


def rebind(document, study: Study) -> None:
    """What the study holds on to, noted as it is now, so the next change
    of the model is followed from here."""
    for item in study.items:
        for target in item.targets:
            whole = _whole(document, target.occurrence)
            if whole is not None:
                try:
                    target.ref.rebind(whole)
                    target.count = len(target.ref._pool(whole))
                except Exception:                       # noqa: BLE001
                    pass


def prepare(document, study: Study, folder: str) -> Job:
    from OCP.BRepTools import BRepTools
    from OCP.TopAbs import TopAbs_EDGE, TopAbs_FACE

    notes: List[str] = []
    bodies = bodies_of(document, study)
    if not bodies:
        raise StudyError("there is no solid here to simulate")
    active = [i for i in study.items if not i.suppressed
              and i.is_heat == (study.kind == HEAT)]
    if study.kind == HEAT:
        if not active:
            raise StudyError("nothing warms or cools it: add a heat source "
                             "or a temperature")
        if len({i.kind for i in active}) == 1 and active[0].kind == COOLING:
            raise StudyError("nothing warms it: add a heat source or a "
                             "temperature")
    elif study.kind != VIBRATION and all(i.is_load for i in active):
        raise StudyError("nothing holds it: add a support first")
    if study.kind == HEAT:
        pass
    elif study.kind == VIBRATION:
        if any(i.is_load for i in active) or study.gravity:
            notes.append("loads play no part in how it rings")
        active = [i for i in active if not i.is_load]
        if study.speed.strip():
            speed_of(document, study)
    elif not any(i.is_load for i in active) and not study.gravity:
        raise StudyError("nothing pushes on it: add a load, or gravity")
    whole, owner, images = _joined(bodies, notes)
    in_place = {b.occurrence: b.whole for b in bodies}
    index: Dict[int, List[Tuple[Any, int]]] = {}
    for i, face in enumerate(kernel.faces(whole)):
        index.setdefault(face.HashCode(2147483647) if hasattr(
            face, "HashCode") else hash(face), []).append((face, i))

    def number(face) -> Optional[int]:
        key = face.HashCode(2147483647) if hasattr(face, "HashCode") \
            else hash(face)
        for other, i in index.get(key, ()):
            if other.IsSame(face):
                return i
        for rows in index.values():
            for other, i in rows:
                if other.IsSame(face):
                    return i
        return None

    supports, loads, heats = [], [], []
    for item in active:
        shapes, faces, edges, points = [], [], [], []
        for target in item.targets:
            if target.occurrence in study.left_out and target.occurrence:
                continue
            shape = placed(document, target,
                           in_place.get(target.occurrence))
            if shape is None:
                raise StudyError("%s: what it was on is not there any more"
                                 % item.name)
            shapes.append(shape)
            if shape.ShapeType() == TopAbs_FACE:
                got = [number(f) for f in images(shape)]
                if None in got or not got:
                    raise StudyError("%s: its face was lost when the parts "
                                     "were joined" % item.name)
                faces += got
            elif shape.ShapeType() == TopAbs_EDGE:
                edges.append(_points_along(shape))
            else:
                points.append(list(kernel.vertex_point(shape)))
        if not shapes and item.kind != WIND:
            raise StudyError("%s is on nothing: pick a face" % item.name)
        row: Dict[str, Any] = {"name": item.name, "kind": item.kind,
                               "faces": sorted(set(faces))}
        if edges:
            row["edges"] = edges
        if points:
            row["points"] = points
        check(item, shapes)
        frame = _frame(shapes[0]) if shapes else None
        if item.kind in (WIND, WATER):
            row.update(weather_of(document, study, item))
            loads.append(row)
        elif item.is_heat:
            row.update(heat_of(document, study, item))
            if item.kind == HEATING and item.whole:
                row["bodies"] = sorted({
                    i for i, b in enumerate(owner)
                    for t, shape in zip(item.targets, shapes)
                    if bodies[b].occurrence == t.occurrence and any(
                        f.IsSame(shape) for f in kernel.faces(
                            bodies[b].shape))})
                if not row["bodies"]:
                    raise StudyError("%s: the part it is in was not found"
                                     % item.name)
            heats.append(row)
        elif item.is_load:
            size = value_of(document, item)
            if item.kind == PRESSURE:
                row["value"] = -size if item.flip else size
            else:
                way = vector_of(document, item, shapes)
                if item.kind == MOMENT:
                    size *= 1000.0                      # N m to N mm
                    centre = frame.origin if frame is not None \
                        else kernel.shape_centre(shapes[0])
                    row["centre"] = [float(v) for v in centre]
                row["vector"] = [float(v) for v in way * size]
            if size:
                loads.append(row)
        else:
            if item.kind == PIN:
                row.update(axis=[float(v) for v in frame.direction],
                           centre=[float(v) for v in frame.origin],
                           radial=item.radial, axial=item.axial,
                           tangential=item.tangential)
            supports.append(row)
    down = np.array(study.down, float)
    if study.gravity and not np.linalg.norm(down) > 0:
        raise StudyError("gravity needs a direction")
    data = {"size": mesh_size(whole, study.fineness),
            "bodies": [_job_body(bodies[b], notes, study.kind == HEAT)
                       for b in owner],
            "constraints": supports, "loads": loads,
            "gravity": (down / np.linalg.norm(down) * GRAVITY).tolist()
            if study.gravity and study.kind != VIBRATION else None}
    if study.kind == HEAT:
        data.update(what=HEAT, heat=heats, still=study.still, gravity=None,
                    air=number_of(document, study.air, "The air around it"))
    elif study.kind == SHAPE:
        from .lighten import ELEMENTS
        thin = number_of(document, study.thin, "The thinnest it may get") \
            if study.thin.strip() else 0.0
        if thin < 0:
            raise StudyError("the thinnest it may get is less than nothing")
        # even all over: a fine corner is no better a place
        size = (8.5 * kernel.volume(whole) / (
            ELEMENTS * study.fineness)) ** (1 / 3)
        data.update(what=SHAPE, keep=study.keep / 100.0, thin=thin,
                    size=size, curvature=1.0)
        if study.gravity:
            notes.append("its weight is taken as that of the whole block")
    elif study.kind != STRESS:
        data.update(what=study.kind, count=study.modes)
        if study.kind == VIBRATION and study.speed.strip():
            data["speed"] = speed_of(document, study)
    connected = None
    if len(bodies) > 1:
        pairs = _touching(whole, owner)
        joints = sum(pairs.values())
        connected = [[bodies[a].name, bodies[b].name]
                     for a, b in sorted(pairs)]
        notes.append("%d bodies, taken as one piece where they touch "
                     "(%d %s shared)" % (len(bodies), joints,
                                          "face" if joints == 1
                                          else "faces"))
    BRepTools.Write_s(whole, os.path.join(folder, "shape.brep"))
    with open(os.path.join(folder, "job.json"), "w",
              encoding="utf-8") as fh:
        json.dump(data, fh)
    return Job(folder, data, bodies, notes, connected)


# --------------------------------------------------------------- running


def available() -> str:
    """"" when the solver can run here, or what is missing."""
    from importlib.util import find_spec
    missing = [n for n in ("netgen", "scipy", "pyamg")
               if find_spec(n) is None]
    if missing and getattr(sys, "frozen", False):
        return "simulation is not part of InventCraft on this computer yet"
    return "" if not missing else (
        "simulation needs %s: pip install netgen-mesher scipy pyamg"
        % ", ".join(missing))


def _command(folder: str) -> List[str]:
    if getattr(sys, "frozen", False):
        return [sys.executable, "--simulate", folder]
    return [sys.executable, "-m", "inventcraft.simulation.solver", folder]


class Solving:
    """The solver at work: ``step`` says what it is doing, ``stop`` ends it."""

    def __init__(self, folder: str, live: bool = False) -> None:
        """``live``: somebody watches it move, so it is not put behind
        everything else the computer does."""
        env = dict(os.environ)
        if live:
            # small sums: more threads only get in each other's way
            for name in ("OPENBLAS", "OMP", "MKL"):
                env[name + "_NUM_THREADS"] = "1"
        if not getattr(sys, "frozen", False):
            root = os.path.dirname(os.path.dirname(os.path.dirname(
                os.path.abspath(__file__))))
            env["PYTHONPATH"] = root + os.pathsep + env.get("PYTHONPATH", "")
        flags = 0
        if sys.platform == "win32":
            flags = subprocess.CREATE_NO_WINDOW | (
                0 if live else subprocess.BELOW_NORMAL_PRIORITY_CLASS)
        self.folder = folder
        self.process = subprocess.Popen(
            _command(folder), stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True,
            encoding="utf-8", errors="replace", env=env, creationflags=flags)
        self.stopped = False

    def wait(self, say: Callable[[str], None] = lambda text: None) -> None:
        for line in self.process.stdout:
            if line.startswith("STEP "):
                say(line[5:].strip())
        self.process.wait()

    def stop(self) -> None:
        self.stopped = True
        try:
            self.process.kill()
        except OSError:
            pass


@dataclass
class Result:
    study: str
    summary: Dict[str, Any]
    x: np.ndarray
    u: np.ndarray
    stress: np.ndarray                  # xx yy zz xy yz zx, MPa
    mises: np.ndarray
    tris: np.ndarray                    # six nodes each
    outer: np.ndarray                   # which of those are outside
    face: np.ndarray
    body: np.ndarray
    limits: np.ndarray                  # yield strength of each node's body
    # the highest stress at each mesh tried, coarse to fine
    tried: List[Dict[str, float]] = field(default_factory=list)

    FIELDS = (("mises", "Von Mises Stress", "MPa"),
              ("first", "1st Principal Stress", "MPa"),
              ("third", "3rd Principal Stress", "MPa"),
              ("displacement", "Displacement", "mm"),
              ("x", "X Displacement", "mm"), ("y", "Y Displacement", "mm"),
              ("z", "Z Displacement", "mm"),
              ("safety", "Safety Factor", ""))

    def values(self, what: str) -> np.ndarray:
        if what == "mises":
            return self.mises
        if what == "displacement":
            return np.linalg.norm(self.u, axis=1)
        if what in ("x", "y", "z"):
            return self.u[:, "xyz".index(what)]
        if what in ("first", "third"):
            s = self.stress
            full = np.empty((len(s), 3, 3))
            full[:, 0, 0], full[:, 1, 1], full[:, 2, 2] = s[:, 0], s[:, 1], \
                s[:, 2]
            full[:, 0, 1] = full[:, 1, 0] = s[:, 3]
            full[:, 1, 2] = full[:, 2, 1] = s[:, 4]
            full[:, 0, 2] = full[:, 2, 0] = s[:, 5]
            return np.linalg.eigvalsh(full)[:, 2 if what == "first" else 0]
        if what == "safety":
            with np.errstate(divide="ignore", invalid="ignore"):
                got = np.where(self.limits > 0,
                               self.limits / np.maximum(self.mises, 1e-9),
                               15.0)
            return np.minimum(got, 15.0)
        raise KeyError(what)

    @property
    def safety(self) -> Optional[float]:
        some = [b["safety"] for b in self.summary["bodies"]
                if b.get("safety") is not None]
        return min(some) if some else None

    def lines(self) -> List[str]:
        s = self.summary
        out = ["Highest stress %.4g MPa at (%.1f, %.1f, %.1f)" % (
            (s["max_stress"],) + tuple(s["max_stress_at"]))]
        if s["peak_at_support"] and s.get("max_stress_away"):
            out.append("  that is at the edge of a support or a point load, "
                       "where it grows with a finer mesh; away from them "
                       "%.4g MPa" % s["max_stress_away"])
        out.append("Moves %.4g mm at most" % s["max_displacement"])
        if self.safety is not None:
            out.append("Safety factor against yield %.3g%s" % (
                self.safety, "" if self.safety >= 1 else ": it yields"))
        for b in s["bodies"] if len(s["bodies"]) > 1 else []:
            out.append("  %s (%s): %.4g MPa%s" % (
                b["name"], b["material"], b["max_stress"],
                "" if b["safety"] is None else ", factor %.3g" % b["safety"]))
        if s["weight"]:
            out.append("Its own weight %.4g N" % s["weight"])
        for r in s["reactions"]:
            out.append("%s takes (%.4g, %.4g, %.4g) N" % (
                (r["name"],) + tuple(0.0 if abs(v) < 1e-3 else v
                                     for v in r["force"])))
        if len(self.tried) > 1:
            out.append("Finer meshes: " + ", then ".join(
                "%.4g MPa (%d elements)" % (t["max_stress"], t["elements"])
                for t in self.tried))
        out.append("%d elements, %d nodes; the stresses are good to about "
                   "%.0f%% on average" % (s["elements"], s["nodes"],
                                          max(1.0, 100 * s["error"])))
        return out + ["Note: " + n for n in s["notes"]]


@dataclass
class ModesResult:
    """The shapes it rings in, or gives way in, one of them picked."""
    study: str
    summary: Dict[str, Any]
    x: np.ndarray
    shapes: np.ndarray                  # as big as one at their most
    tris: np.ndarray
    outer: np.ndarray
    face: np.ndarray
    body: np.ndarray
    pick: int = 0

    FIELDS = (("displacement", "Movement, of its most", ""),)

    @property
    def u(self) -> np.ndarray:
        return self.shapes[self.pick]

    def values(self, what: str = "displacement") -> np.ndarray:
        if what in ("x", "y", "z"):
            return self.u[:, "xyz".index(what)]
        return np.linalg.norm(self.u, axis=1)

    @property
    def scale(self) -> float:
        """How far to move it, so it is seen: a tenth of its length."""
        return 0.1 * float((self.x.max(0) - self.x.min(0)).max())

    @property
    def rings(self) -> bool:
        return self.summary["what"] == VIBRATION

    def title(self, i: int) -> str:
        got = self.summary["values"][i]
        return "%d: %.4g Hz" % (i + 1, got) if self.rings \
            else "%d: %.4g times the load" % (i + 1, got)

    def lines(self) -> List[str]:
        s, out = self.summary, []
        if self.rings:
            for i, hz in enumerate(s["values"]):
                share = np.array(s["share"][i])
                k = int(share.argmax())
                out.append("%s%s" % (self.title(i), (
                    ", shaken along %s (%.0f%% of its weight)" % (
                        "XYZ"[k], 100 * share[k]))
                    if share[k] > 0.05 else ""))
            if s["loose"]:
                out.append("It is free to move in %d way%s: not held, or "
                           "not in every direction" % (
                               s["loose"], "" if s["loose"] == 1 else "s"))
            out += self.near()
        else:
            least = s["values"][0]
            out.append("It buckles at %.4g times these loads%s" % (
                least, ": it gives way" if least < 1 else
                ", too little to spare: 3 is usual" if least < 3 else ""))
            out += [self.title(i) for i in range(1, len(s["values"]))]
            out.append("A real one gives way sooner than a perfect one, and "
                       "stress may end it first: check that too")
        out.append("%d elements, %d nodes" % (s["elements"], s["nodes"]))
        return out + ["Note: " + n for n in s["notes"]]

    def near(self) -> List[str]:
        """What the motor's speed comes too close to: its turning, and
        twice that, as anything out of line shakes twice a turn."""
        speed = self.summary.get("speed")
        if not speed:
            return []
        out = []
        for times, words in ((1, "%.7g rpm is %.4g Hz"),
                             (2, "%.7g rpm shakes twice a turn at %.4g Hz")):
            hz = speed / 60.0 * times
            for i, v in enumerate(self.summary["values"]):
                if abs(v / hz - 1) < 0.2:
                    out.append((words + ", too near shape %d at %.4g Hz: "
                                "it will shake") % (speed, hz, i + 1, v))
        return out or ["%.7g rpm (%.4g Hz) is clear of all of these by 20%% "
                       "or more" % (speed, speed / 60.0)]


@dataclass
class HeatResult:
    """How warm it is everywhere, once nothing changes any more."""
    study: str
    summary: Dict[str, Any]
    x: np.ndarray
    t: np.ndarray                       # deg C
    flow: np.ndarray                    # W/m2 / 1000, which way it goes
    tris: np.ndarray
    outer: np.ndarray
    face: np.ndarray
    body: np.ndarray

    FIELDS = (("temperature", "Temperature", "\u00b0C"),
              ("flow", "Heat flow", "kW/m\u00b2"))

    @property
    def u(self) -> np.ndarray:
        return np.zeros_like(self.x)

    def values(self, what: str = "temperature") -> np.ndarray:
        return np.linalg.norm(self.flow, axis=1) if what == "flow" \
            else self.t

    def lines(self) -> List[str]:
        s = self.summary
        out = ["Hottest %.1f \u00b0C at (%.1f, %.1f, %.1f), coolest %.1f "
               "\u00b0C" % ((s["high"],) + tuple(s["high_at"])
                            + (s["low"],))]
        for b in s["bodies"]:
            words = "  %s (%s): %.1f to %.1f \u00b0C" % (
                b["name"], b["material"] or "Generic", b["low"], b["high"])
            if 0 < b["softens"] <= b["high"]:
                words += ": TOO HOT, it softens at %.0f" % b["softens"]
            elif 0 < b["softens"] <= b["high"] + 10:
                words += ": close to %.0f, where it softens" % b["softens"]
            if len(s["bodies"]) > 1 or b["softens"]:
                out.append(words)
        if s["watts"]:
            out.append("%.4g W goes in" % s["watts"])
        for one in s["out"]:
            out.append("%s %s %.4g W" % (
                one["name"], "takes" if one["watts"] >= 0 else "gives",
                abs(one["watts"])))
        out.append("%d elements, %d nodes" % (s["elements"], s["nodes"]))
        return out + ["Note: " + n for n in s["notes"]]


@dataclass
class ShapeResult:
    """What is left when what does little is taken away."""
    study: str
    summary: Dict[str, Any]
    x: np.ndarray
    tris: np.ndarray

    FIELDS = (("shape", "What is left", ""),)

    def lines(self) -> List[str]:
        s = self.summary
        out = ["%.0f%% of it is left: %.4g kg of %.4g kg" % (
                   100 * s["kept"], 1000 * s["weight"] * s["kept"],
                   1000 * s["weight"]),
               "It is %.0f%% as stiff as the whole block" % (
                   100 * s["stiff"])]
        if s["pieces"] > 1:
            out.append("It is in %d pieces: keep more, or allow it thinner"
                       % s["pieces"])
        out.append("Nothing is meant to be thinner than %.3g mm" % s["thin"])
        out.append("Draw a part after it, or save it as an STL, and do a "
                   "stress study of that: this does not look at strength")
        out.append("%d elements, %d rounds" % (s["elements"], s["rounds"]))
        return out + ["Note: " + n for n in s["notes"]]

    def save(self, path: str) -> None:
        """As a binary STL."""
        from ..core import meshimport
        meshimport.write_stl(meshimport.Mesh(
            self.x.astype(float), self.tris.astype(np.int64)), path)


def read(folder: str, study: str, job: Job):
    path = os.path.join(folder, "result.json")
    if not os.path.isfile(path):
        raise StudyError("the solver stopped without an answer; there may "
                         "be too little memory for a mesh this fine")
    with open(path, encoding="utf-8") as fh:
        said = json.load(fh)
    if not said.pop("ok"):
        raise StudyError(said.get("why", "no answer"))
    said["notes"] = job.notes + said["notes"]
    said["connected"] = job.connected
    with np.load(os.path.join(folder, "result.npz")) as data:
        got = {k: data[k] for k in data.files}
    if said.get("what") == SHAPE:
        return ShapeResult(study=study, summary=said, **got)
    if "t" in got:
        return HeatResult(study=study, summary=said, **got)
    if "shapes" in got:
        said["max_displacement"] = 1.0
        if "speed" in job.data:
            said["speed"] = job.data["speed"]
        return ModesResult(study=study, summary=said, **got)
    limits = np.array([b["yield"] for b in job.data["bodies"]])[got["body"]]
    return Result(study=study, summary=said, limits=limits, **got)


def run(document, study: Study, say: Callable[[str], None] = lambda t: None,
        started: Callable[[Solving], None] = lambda s: None,
        longest: float = 0.0) -> Result:
    """The whole of it: joined, meshed, solved, read back; given up after
    ``longest`` seconds when that is not 0."""
    folder = tempfile.mkdtemp(prefix="ic_study_")
    try:
        say("Joining the bodies")
        job = prepare(document, study, folder)
        return solve(job, study, say, started, longest)
    finally:
        shutil.rmtree(folder, ignore_errors=True)


def solve(job: Job, study: Study, say=lambda t: None,
          started=lambda s: None, longest: float = 0.0) -> Result:
    """The job run, and again on finer meshes if the study asks for it.
    Touches no model, so it can be on a thread of its own."""
    missing = available()
    if missing:
        raise StudyError(missing)
    best: Optional[Result] = None
    tried: List[Dict[str, float]] = []
    began = time.monotonic()
    for turn in range(max(0, min(4, study.refine)) + 1):
        for name in ("result.json", "result.npz"):
            path = os.path.join(job.folder, name)
            if os.path.exists(path):
                os.remove(path)
        with open(os.path.join(job.folder, "job.json"), "w",
                  encoding="utf-8") as fh:
            json.dump(job.data, fh)
        solving = Solving(job.folder)
        started(solving)
        late = None
        if longest:
            late = threading.Timer(max(1.0, longest - (
                time.monotonic() - began)), solving.stop)
            late.daemon = True
            late.start()
        solving.wait(say if not turn else
                     lambda t, n=turn: say("Finer mesh %d: %s" % (n, t)))
        if late is not None:
            late.cancel()
        if solving.stopped:
            if not longest:
                raise StudyError("stopped")
            if best is None:
                raise StudyError("not done in %.0f s: use a lower fineness, "
                                 "or leave out small parts" % longest)
            best.summary["notes"].append(
                "there was no time for a finer mesh; this is the last that "
                "was done")
            break
        try:
            got = read(job.folder, study.name, job)
        except StudyError:
            if best is None:
                raise
            best.summary["notes"].append(
                "a finer mesh was too much for it; this is the last that "
                "worked")
            break
        if study.kind != STRESS:
            return got
        s = got.summary
        peak = s.get("max_stress_away") if s["peak_at_support"] \
            else s["max_stress"]
        tried.append({"elements": s["elements"], "max_stress": peak or 0.0,
                      "size": job.data["size"]})
        best = got
        best.tried = tried
        if len(tried) > 1 and tried[-1]["max_stress"] > 0 and abs(
                tried[-1]["max_stress"] - tried[-2]["max_stress"]) \
                < 0.05 * tried[-1]["max_stress"]:
            break
        job.data["size"] /= 1.6
    return best


# --------------------------------------------------------------- drawing


@dataclass
class Bands:
    """The skin cut along lines of equal value, a colour to each band."""
    points: np.ndarray
    triangles: np.ndarray
    colours: np.ndarray
    legend: List[Tuple[float, float, Tuple[float, float, float]]]
    low: float
    high: float


def ramp(t: float) -> Tuple[float, float, float]:
    """Blue through green and yellow to red."""
    stops = ((0.0, (0.10, 0.22, 0.72)), (0.25, (0.10, 0.62, 0.80)),
             (0.5, (0.22, 0.68, 0.30)), (0.75, (0.96, 0.82, 0.16)),
             (1.0, (0.82, 0.10, 0.10)))
    for (a, ca), (b, cb) in zip(stops, stops[1:]):
        if t <= b:
            f = (t - a) / (b - a)
            return tuple(ca[i] + (cb[i] - ca[i]) * f for i in range(3))
    return stops[-1][1]


def _cut(p, v, level):
    """Triangles cut in two where the value crosses a level."""
    over = v > level
    count = over.sum(1)
    whole = (count == 0) | (count == 3)
    out_p, out_v = [p[whole]], [v[whole]]
    for alone in (1, 2):
        some = count == alone
        if not some.any():
            continue
        # turn each so the corner on its own is first
        odd = over[some] if alone == 1 else ~over[some]
        k = odd.argmax(1)
        order = (k[:, None] + np.arange(3)) % 3
        q = np.take_along_axis(p[some], order[:, :, None], 1)
        w = np.take_along_axis(v[some], order, 1)
        f = (level - w[:, :1]) / (w[:, 1:] - w[:, :1])
        m = q[:, :1] + f[:, :, None] * (q[:, 1:] - q[:, :1])
        # the new corners sit on the level: told apart by the side each
        # piece is on, so no rounding puts one in the wrong band
        at = np.full(len(w), float(level))
        out_p += [np.stack([q[:, 0], m[:, 0], m[:, 1]], 1),
                  np.stack([m[:, 0], q[:, 1], q[:, 2]], 1),
                  np.stack([m[:, 0], q[:, 2], m[:, 1]], 1)]
        out_v += [np.stack([w[:, 0], at, at], 1),
                  np.stack([at, w[:, 1], w[:, 2]], 1),
                  np.stack([at, w[:, 2], at], 1)]
    return np.concatenate(out_p), np.concatenate(out_v)


def bands(result: Result, what: str = "mises", scale: float = 0.0,
          count: int = 12, low: Optional[float] = None,
          high: Optional[float] = None) -> Bands:
    """The outside of the model, coloured, moved ``scale`` times what it
    really moves."""
    t = result.tris
    # the outside only: a face two bodies share is inside
    t = t[result.outer]
    small = np.concatenate([t[:, [0, 5, 4]], t[:, [5, 1, 3]],
                            t[:, [4, 3, 2]], t[:, [5, 3, 4]]])
    field_ = result.values(what).astype(float)
    where = (result.x + scale * result.u).astype(float)
    a = float(field_.min()) if low is None else float(low)
    b = float(field_.max()) if high is None else float(high)
    if b - a <= 1e-12 * max(1.0, abs(a), abs(b)):
        b = a + max(abs(a), 1e-9) * 1e-3
    levels = np.linspace(a, b, count + 1)
    p, v = where[small], field_[small]
    for level in levels[1:-1]:
        p, v = _cut(p, v, level)
    which = np.clip(((v.mean(1) - a) / (b - a) * count).astype(int), 0,
                    count - 1)
    colours = []
    for i in range(count):
        at = i / max(1, count - 1)
        colours.append(ramp(1.0 - at if what == "safety" else at))
    paint = np.array(colours)[which]
    return Bands(p.reshape(-1, 3), np.arange(len(p) * 3).reshape(-1, 3),
                 np.repeat(paint, 3, 0),
                 [(float(levels[i]), float(levels[i + 1]), colours[i])
                  for i in range(count)], a, b)


def natural_scale(result: Result) -> float:
    """The scale that shows how it bends: a twentieth of its length."""
    most = float(result.summary["max_displacement"])
    size = float((result.x.max(0) - result.x.min(0)).max())
    if most <= 0:
        return 0.0
    want = 0.05 * size / most
    if want <= 1:
        return 1.0
    step = 10 ** math.floor(math.log10(want))
    return float(max(s * step for s in (1, 2, 5) if s * step <= want))
