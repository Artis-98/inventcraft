"""2D sketch geometry, constraints and the numeric constraint solver.

A sketch owns a flat pool of points plus entities that index into it.  All
solving happens on the raw variable vector (every point's x/y, plus a radius
variable per circle/arc), which keeps the solver independent of entity types.

The solver is damped Gauss-Newton (Levenberg-Marquardt).  Sketches are small -
a few hundred variables at most - so a dense numeric Jacobian is both fast
enough and far more robust than hand-derived analytic ones.
"""

from __future__ import annotations

import itertools
import math
from dataclasses import dataclass, field
from typing import (
    Any, Callable, Dict, Iterable, List, Optional, Sequence, Tuple,
)

import numpy as np

from . import lstsq

TOL = 1e-7
POINT_MERGE_TOL = 1e-6
DRAG_WEIGHT = 0.05


# ==========================================================================
# plane
# ==========================================================================


@dataclass
class SketchPlane:
    """A placed 2D coordinate system in 3D space."""

    origin: Tuple[float, float, float] = (0.0, 0.0, 0.0)
    normal: Tuple[float, float, float] = (0.0, 0.0, 1.0)
    xdir: Tuple[float, float, float] = (1.0, 0.0, 0.0)
    name: str = "XY Plane"

    @staticmethod
    def _norm(v: Sequence[float]) -> Tuple[float, float, float]:
        n = math.sqrt(sum(c * c for c in v))
        if n < TOL:
            raise ValueError("zero-length direction vector")
        # one that is a unit already stays exactly itself: divided again at
        # every load it drifted in its last digit, the part no longer read
        # as what it was saved as, and was built instead of remembered
        if abs(n - 1.0) < 1e-15:
            return (float(v[0]), float(v[1]), float(v[2]))
        return (v[0] / n, v[1] / n, v[2] / n)

    def __post_init__(self) -> None:
        self.origin = tuple(float(c) for c in self.origin)  # type: ignore[assignment]
        self.normal = self._norm(self.normal)
        x = self.xdir
        n = self.normal
        # re-orthogonalise xdir against the normal (Gram-Schmidt)
        dot = sum(a * b for a, b in zip(x, n))
        if abs(dot) > 1e-15:
            x = tuple(a - dot * b for a, b in zip(x, n))
        if math.sqrt(sum(c * c for c in x)) < TOL:
            fallback = (0.0, 0.0, 1.0) if abs(n[0]) > 0.9 else (1.0, 0.0, 0.0)
            dot = sum(a * b for a, b in zip(fallback, n))
            x = tuple(a - dot * b for a, b in zip(fallback, n))
        self.xdir = self._norm(x)

    @property
    def ydir(self) -> Tuple[float, float, float]:
        n, x = self.normal, self.xdir
        return (
            n[1] * x[2] - n[2] * x[1],
            n[2] * x[0] - n[0] * x[2],
            n[0] * x[1] - n[1] * x[0],
        )

    def to_3d(self, u: float, v: float) -> Tuple[float, float, float]:
        o, x, y = self.origin, self.xdir, self.ydir
        return (
            o[0] + x[0] * u + y[0] * v,
            o[1] + x[1] * u + y[1] * v,
            o[2] + x[2] * u + y[2] * v,
        )

    def to_2d(self, p: Sequence[float]) -> Tuple[float, float]:
        o, x, y = self.origin, self.xdir, self.ydir
        d = (p[0] - o[0], p[1] - o[1], p[2] - o[2])
        return (sum(a * b for a, b in zip(d, x)), sum(a * b for a, b in zip(d, y)))

    def distance_to(self, p: Sequence[float]) -> float:
        o, n = self.origin, self.normal
        d = (p[0] - o[0], p[1] - o[1], p[2] - o[2])
        return sum(a * b for a, b in zip(d, n))

    def to_dict(self) -> Dict[str, Any]:
        return {
            "origin": list(self.origin),
            "normal": list(self.normal),
            "xdir": list(self.xdir),
            "name": self.name,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "SketchPlane":
        return cls(
            origin=tuple(data.get("origin", (0, 0, 0))),
            normal=tuple(data.get("normal", (0, 0, 1))),
            xdir=tuple(data.get("xdir", (1, 0, 0))),
            name=data.get("name", "Plane"),
        )


PLANE_XY = SketchPlane((0, 0, 0), (0, 0, 1), (1, 0, 0), "XY Plane")
PLANE_XZ = SketchPlane((0, 0, 0), (0, -1, 0), (1, 0, 0), "XZ Plane")
PLANE_YZ = SketchPlane((0, 0, 0), (1, 0, 0), (0, 1, 0), "YZ Plane")

STANDARD_PLANES = {
    "XY": PLANE_XY,
    "XZ": PLANE_XZ,
    "YZ": PLANE_YZ,
}


# ==========================================================================
# primitives
# ==========================================================================


@dataclass
class SketchPoint:
    id: int
    x: float = 0.0
    y: float = 0.0
    fixed: bool = False
    # the sketch's grounded origin: created with every sketch, never pruned
    origin: bool = False

    def as_tuple(self) -> Tuple[float, float]:
        return (self.x, self.y)


@dataclass
class Entity:
    """Base sketch entity.  ``points`` are ids into the sketch point pool."""

    id: int
    kind: str = "line"
    points: List[int] = field(default_factory=list)
    radius: float = 0.0
    construction: bool = False
    # arcs store their sweep direction; True = counter-clockwise from p1 to p2
    ccw: bool = True
    # splines: "through" goes exactly through its points.  A file from
    # before that has none, and keeps the fitted curve it was saved with
    fit: str = ""

    def to_dict(self) -> Dict[str, Any]:
        out = {
            "id": self.id,
            "kind": self.kind,
            "points": list(self.points),
            "radius": self.radius,
            "construction": self.construction,
            "ccw": self.ccw,
        }
        if self.fit:
            out["fit"] = self.fit
        return out

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "Entity":
        return cls(
            id=d["id"],
            kind=d.get("kind", "line"),
            points=list(d.get("points", [])),
            radius=float(d.get("radius", 0.0)),
            construction=bool(d.get("construction", False)),
            ccw=bool(d.get("ccw", True)),
            fit=str(d.get("fit", "")),
        )


@dataclass
class Projection:
    """Sketch geometry that is a shadow of the model rather than drawn.

    It has to be re-cast every time the model under it changes, or a
    sketch halfway down a feature tree goes on describing a shape that is
    no longer there.  The source is held as a naming.ShapeRef in
    dictionary form rather than as the object: kernel imports this module
    for SketchPlane, and naming imports kernel, so importing naming here
    would close the circle.  features.py has all three and does the
    rebinding.

    ``entities`` are kept and moved rather than deleted and remade, so a
    dimension drawn to a projected edge survives the model changing under
    it.
    """

    id: int = 0
    # ShapeRef.to_dict for a piece of the body; {"sketch": id, "entity":
    # id} for a line or curve of another sketch
    source: Dict[str, Any] = field(default_factory=dict)
    entities: List[int] = field(default_factory=list)
    construction: bool = False
    # set when the source can no longer be found, so it can be shown as
    # out of date rather than silently freezing at its last position
    stale: bool = False
    # only there for a dimension to run to an edge of the model: never
    # drawn, picked or snapped to, and gone with its last dimension
    unseen: bool = False

    def to_dict(self) -> Dict[str, Any]:
        out = {"id": self.id, "source": dict(self.source),
               "entities": list(self.entities),
               "construction": self.construction, "stale": self.stale}
        if self.unseen:
            out["unseen"] = True
        return out

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "Projection":
        return cls(id=int(d.get("id", 0)),
                   source=dict(d.get("source") or {}),
                   entities=[int(e) for e in d.get("entities", [])],
                   construction=bool(d.get("construction", False)),
                   stale=bool(d.get("stale", False)),
                   unseen=bool(d.get("unseen", False)))


# Constraint kinds and how many entities/points/values they take.
CONSTRAINT_KINDS = (
    "coincident", "horizontal", "vertical", "parallel", "perpendicular",
    "equal", "distance", "distance_x", "distance_y", "distance_pl",
    "radius", "diameter", "point_on", "tangent", "angle", "symmetric",
    "fix", "ground", "concentric", "midpoint", "collinear", "radial_gap",
    "offset",
)

# Kinds that carry a number the user typed, and so get a name of their own
# that other dimensions can refer to.
DIMENSION_KINDS = ("distance", "distance_x", "distance_y", "distance_pl",
                   "radius", "diameter", "angle", "radial_gap")


@dataclass
class Constraint:
    id: int
    kind: str
    points: List[int] = field(default_factory=list)
    entities: List[int] = field(default_factory=list)
    value: float = 0.0
    expression: str = ""
    # d1, d2, ... for dimensions, so one can be written into another's
    # expression the way Inventor lets you
    name: str = ""
    driving: bool = True
    label_offset: Tuple[float, float] = (0.0, 0.0)
    # how far the value of a linear dimension is slid along its line from
    # the middle, towards the second point; past an end, it stands outside
    label_along: float = 0.0
    # what the Parameters table says about it
    comment: str = ""
    # an angle between two lines measured to the second line turned end
    # for end: of the two angles where lines cross, the other one, so the
    # angle is the one between the arms on the side it was placed
    flip: bool = False
    # a point-to-line distance read as a diameter about that line, the axis
    # of a revolve: it holds and shows twice the distance, with its
    # diameter sign (Inventor's linear diameter; FreeCAD #7334)
    linear_diameter: bool = False

    def to_dict(self) -> Dict[str, Any]:
        out = {
            "id": self.id,
            "kind": self.kind,
            "points": list(self.points),
            "entities": list(self.entities),
            "value": self.value,
            "expression": self.expression,
            "name": self.name,
            "driving": self.driving,
            "label_offset": list(self.label_offset),
        }
        if self.label_along:
            out["label_along"] = self.label_along
        if self.comment:
            out["comment"] = self.comment
        if self.flip:
            out["flip"] = True
        if self.linear_diameter:
            out["linear_diameter"] = True
        return out

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "Constraint":
        return cls(
            id=d["id"],
            kind=d["kind"],
            points=list(d.get("points", [])),
            entities=list(d.get("entities", [])),
            value=float(d.get("value", 0.0)),
            expression=d.get("expression", ""),
            name=str(d.get("name", "")),
            driving=bool(d.get("driving", True)),
            label_offset=tuple(d.get("label_offset", (0.0, 0.0))),
            label_along=float(d.get("label_along", 0.0)),
            comment=str(d.get("comment", "")),
            flip=bool(d.get("flip", False)),
            linear_diameter=bool(d.get("linear_diameter", False)),
        )

    @property
    def is_dimension(self) -> bool:
        return self.kind in DIMENSION_KINDS


# ==========================================================================
# sketch
# ==========================================================================


@dataclass
class SketchText:
    """Text in a sketch: its outlines are closed profiles like any other,
    so it extrudes, cuts and embosses.  It hangs off one sketch point, the
    bottom left of its first line, so it can be dimensioned and
    constrained like anything else; the letters themselves are not solved.
    """

    id: int
    point: int
    text: str = "Text"
    font: str = "Arial"
    size: float = 5.0           # the font's size, in the part's units
    angle: float = 0.0          # degrees, anticlockwise from the sketch X
    bold: bool = False
    italic: bool = False
    caps: bool = False          # size is how tall a capital letter is

    def to_dict(self) -> Dict[str, Any]:
        out = {"id": self.id, "point": self.point, "text": self.text,
               "font": self.font, "size": self.size, "angle": self.angle,
               "bold": self.bold, "italic": self.italic}
        if self.caps:
            out["caps"] = True
        return out

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "SketchText":
        return cls(id=int(d["id"]), point=int(d["point"]),
                   text=str(d.get("text", "")),
                   font=str(d.get("font", "Arial")),
                   size=float(d.get("size", 5.0)),
                   angle=float(d.get("angle", 0.0)),
                   bold=bool(d.get("bold", False)),
                   italic=bool(d.get("italic", False)),
                   caps=bool(d.get("caps", False)))


@dataclass
class SketchImage:
    """A picture placed on a sketch to trace over: a photo, a scan, a
    drawing.  Only where it sits is kept here: its middle, its size, its
    turn and how see-through it is.  The picture itself is kept once in
    the part file, under ``image``, the hash of its bytes, so a rebuild
    never carries it about.  It is not geometry: nothing extrudes it."""

    id: int
    image: str
    name: str = ""
    x: float = 0.0
    y: float = 0.0
    width: float = 100.0
    height: float = 100.0
    angle: float = 0.0          # degrees, anticlockwise from the sketch X
    transparency: float = 0.3   # 0 solid, 1 invisible

    def corners(self) -> List[Tuple[float, float]]:
        """Bottom left, bottom right, top right, top left, in the sketch."""
        c, s = math.cos(math.radians(self.angle)), \
            math.sin(math.radians(self.angle))
        out = []
        for dx, dy in ((-1, -1), (1, -1), (1, 1), (-1, 1)):
            u, v = dx * self.width / 2.0, dy * self.height / 2.0
            out.append((self.x + u * c - v * s, self.y + u * s + v * c))
        return out

    def local(self, u: float, v: float) -> Tuple[float, float]:
        """A sketch point in the picture's own frame, from its middle."""
        c, s = math.cos(math.radians(self.angle)), \
            math.sin(math.radians(self.angle))
        du, dv = u - self.x, v - self.y
        return du * c + dv * s, -du * s + dv * c

    def contains(self, u: float, v: float, margin: float = 0.0) -> bool:
        a, b = self.local(u, v)
        return (abs(a) <= self.width / 2.0 + margin
                and abs(b) <= self.height / 2.0 + margin)

    def to_dict(self) -> Dict[str, Any]:
        return {"id": self.id, "image": self.image, "name": self.name,
                "x": self.x, "y": self.y, "width": self.width,
                "height": self.height, "angle": self.angle,
                "transparency": self.transparency}

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "SketchImage":
        return cls(id=int(d["id"]), image=str(d.get("image", "")),
                   name=str(d.get("name", "")),
                   x=float(d.get("x", 0.0)), y=float(d.get("y", 0.0)),
                   width=float(d.get("width", 100.0)),
                   height=float(d.get("height", 100.0)),
                   angle=float(d.get("angle", 0.0)),
                   transparency=float(d.get("transparency", 0.3)))


class _Skips:
    """What a solve leaves to the patterns, without what they add."""

    def __init__(self, follow) -> None:
        self.skip_points = follow.skip_points
        self.skip_entities = follow.skip_entities
        self.solved: List[Any] = []


class Sketch:
    """A constrained 2D profile living on a :class:`SketchPlane`."""

    def __init__(self, plane: Optional[SketchPlane] = None, name: str = "Sketch") -> None:
        self.name = name
        self.plane = plane or SketchPlane()
        self.points: Dict[int, SketchPoint] = {}
        self.entities: Dict[int, Entity] = {}
        self.constraints: Dict[int, Constraint] = {}
        # geometry cast from the model, re-cast whenever it changes
        self.projections: List[Projection] = []
        self.texts: Dict[int, SketchText] = {}
        # pictures to trace over; see SketchImage
        self.images: Dict[int, SketchImage] = {}
        # copies that follow what they copy; see sketchedit.SketchPattern
        self.patterns: Dict[int, Any] = {}
        self._follow: Any = None
        self._next_id = 1
        self.dof = 0
        self.solve_message = ""
        self.conflicting: List[int] = []
        # variables the solver says can still move, filled in by solve()
        self.free_points: set = set()
        self.free_radii: set = set()
        self.free_motion: Dict[int, List[Tuple[float, float]]] = {}
        self.free_turn: set = set()
        # Names already in use elsewhere in the part, asked for when a new
        # dimension is named: d-numbers run across the whole part, so the
        # second sketch's first dimension is not a second d1.  Set by
        # whatever is editing the sketch; never saved.
        self.name_pool: Optional[Callable[[], Iterable[str]]] = None

    # -- ids ----------------------------------------------------------------

    def _new_id(self) -> int:
        i = self._next_id
        self._next_id += 1
        return i

    # -- creation -----------------------------------------------------------

    def add_point(self, x: float, y: float, fixed: bool = False) -> int:
        pid = self._new_id()
        self.points[pid] = SketchPoint(pid, float(x), float(y), fixed)
        return pid

    def ensure_origin_point(self) -> int:
        """Every sketch gets a grounded point at the plane's origin.

        It gives the solver something to hold on to, so a fresh sketch is
        never free-floating, and it gives the user an anchor to dimension
        from - which is why it is created for face sketches too, not just
        sketches on the datum planes.
        """
        for point in self.points.values():
            if point.origin:
                point.fixed = True
                return point.id
        existing = self.point_at(0.0, 0.0)
        if existing is not None:
            self.points[existing].origin = True
            self.points[existing].fixed = True
            return existing
        pid = self.add_point(0.0, 0.0, fixed=True)
        self.points[pid].origin = True
        return pid

    @property
    def origin_point(self) -> Optional[SketchPoint]:
        for point in self.points.values():
            if point.origin:
                return point
        return None

    def point_at(self, x: float, y: float, tol: float = POINT_MERGE_TOL) -> Optional[int]:
        """Existing point within ``tol``, if any - used to auto-weld chains."""
        best, best_d = None, tol
        unseen = self.unseen()[1]
        for p in self.points.values():
            if p.id in unseen:
                continue
            d = math.hypot(p.x - x, p.y - y)
            if d <= best_d:
                best, best_d = p.id, d
        return best

    def _pt(self, x: float, y: float, weld: bool = True) -> int:
        if weld:
            existing = self.point_at(x, y)
            if existing is not None:
                return existing
        return self.add_point(x, y)

    def add_line(self, p1: Tuple[float, float], p2: Tuple[float, float],
                 construction: bool = False, weld: bool = True) -> int:
        a = self._pt(p1[0], p1[1], weld)
        b = self._pt(p2[0], p2[1], weld)
        if a == b:
            b = self.add_point(p2[0], p2[1])
        eid = self._new_id()
        self.entities[eid] = Entity(eid, "line", [a, b], construction=construction)
        return eid

    # -- copies: the sketch's Pattern panel (GitHub #63) ---------------------

    def copy_entities(self, eids, move, mirrored: bool = False,
                      keep=()) -> Tuple[List[int], Dict[int, int]]:
        """Copies of entities, every point taken through ``move(x, y)``.
        ``mirrored`` turns arcs the other way, as a reflection does.  Points
        in ``keep`` are shared rather than copied: a point on a mirror line
        is its own image.  The new entity ids, and old point -> new point.
        """
        mapping: Dict[int, int] = {}
        made: List[int] = []
        for eid in eids:
            ent = self.entities.get(eid)
            if ent is None:
                continue
            pts = []
            for pid in ent.points:
                if pid not in mapping:
                    if pid in keep:
                        mapping[pid] = pid
                    else:
                        p = self.points[pid]
                        x, y = move(p.x, p.y)
                        mapping[pid] = self.add_point(x, y)
                pts.append(mapping[pid])
            nid = self._new_id()
            copy = Entity(nid, ent.kind, pts, radius=ent.radius,
                          construction=ent.construction, ccw=ent.ccw,
                          fit=ent.fit)
            if mirrored and ent.kind == "arc":
                copy.ccw = not ent.ccw
            self.entities[nid] = copy
            made.append(nid)
        return made, mapping

    def pattern_rect(self, eids, angle: float, count: int, spacing: float,
                     count2: int = 1, spacing2: float = 0.0) -> List[int]:
        """Rows and columns of copies: ``count`` along ``angle`` degrees,
        ``count2`` square to it; the originals are the first of each."""
        a = math.radians(angle)
        d1 = (math.cos(a), math.sin(a))
        d2 = (-d1[1], d1[0])
        made: List[int] = []
        for i in range(max(1, int(count))):
            for j in range(max(1, int(count2))):
                if i == 0 and j == 0:
                    continue
                dx = d1[0] * spacing * i + d2[0] * spacing2 * j
                dy = d1[1] * spacing * i + d2[1] * spacing2 * j
                made += self.copy_entities(
                    eids, lambda x, y, dx=dx, dy=dy: (x + dx, y + dy))[0]
        return made

    def pattern_circ(self, eids, centre: Tuple[float, float], count: int,
                     angle: float = 360.0) -> List[int]:
        """Copies round a centre: ``count`` in all over ``angle`` degrees,
        evenly, the last one short of the first when it goes all round."""
        n = max(1, int(count))
        full = abs(abs(angle) - 360.0) < 1e-9
        step = math.radians(angle) / (n if full else max(1, n - 1))
        cx, cy = centre
        made: List[int] = []
        for k in range(1, n):
            c, s_ = math.cos(step * k), math.sin(step * k)
            made += self.copy_entities(
                eids, lambda x, y, c=c, s_=s_: (
                    cx + (x - cx) * c - (y - cy) * s_,
                    cy + (x - cx) * s_ + (y - cy) * c))[0]
        return made

    def mirror(self, eids, line: int) -> List[int]:
        """Copies reflected in a line, each point held symmetric to its
        original about it, as Inventor's sketch Mirror does."""
        ent = self.entities[line]
        a, b = (self.points[i] for i in ent.points[:2])
        dx, dy = b.x - a.x, b.y - a.y
        n2 = dx * dx + dy * dy
        if n2 < 1e-18:
            raise ValueError("the mirror line has no length")

        def reflect(x, y):
            t = ((x - a.x) * dx + (y - a.y) * dy) / n2
            fx, fy = a.x + t * dx, a.y + t * dy
            return 2 * fx - x, 2 * fy - y

        on_line = set()
        for eid in eids:
            for pid in self.entities[eid].points if eid in self.entities \
                    else []:
                p = self.points[pid]
                rx, ry = reflect(p.x, p.y)
                if math.hypot(rx - p.x, ry - p.y) < 1e-7:
                    on_line.add(pid)
        made, mapping = self.copy_entities(
            [e for e in eids if e != line], reflect, mirrored=True,
            keep=on_line)
        for old, new in mapping.items():
            if old != new:
                self.add_constraint("symmetric", points=[old, new],
                                    entities=[line])
        # the points say nothing of how big a circle is, or how wide an
        # ellipse: that has to be the same on both sides of the line too
        for old, new in zip([e for e in eids if e != line
                             and e in self.entities], made):
            if self.entities[old].kind in ("circle", "ellipse"):
                self.add_constraint("equal", entities=[old, new])
        return made

    def add_line_ids(self, a: int, b: int, construction: bool = False) -> int:
        eid = self._new_id()
        self.entities[eid] = Entity(eid, "line", [a, b], construction=construction)
        return eid

    def add_circle(self, center: Tuple[float, float], radius: float,
                   construction: bool = False) -> int:
        c = self.add_point(center[0], center[1])
        eid = self._new_id()
        self.entities[eid] = Entity(eid, "circle", [c], radius=abs(float(radius)),
                                    construction=construction)
        return eid

    def add_ellipse(self, center: Tuple[float, float],
                    major_end: Tuple[float, float], minor: float,
                    construction: bool = False) -> int:
        """An ellipse: its centre, the end of one axis, and the half length
        of the other, across it. Either axis may be the longer."""
        c = self.add_point(center[0], center[1])
        m = self.add_point(major_end[0], major_end[1])
        eid = self._new_id()
        self.entities[eid] = Entity(eid, "ellipse", [c, m],
                                    radius=abs(float(minor)),
                                    construction=construction)
        return eid

    def ellipse_axes(self, eid: int):
        """An ellipse's centre, the half lengths of its first axis and of
        the one across it, and the angle of the first."""
        ent = self.entities[eid]
        c = self.points[ent.points[0]]
        m = self.points[ent.points[1]]
        a = math.hypot(m.x - c.x, m.y - c.y)
        return (c.x, c.y), a, ent.radius, math.atan2(m.y - c.y, m.x - c.x)

    def add_arc(self, center: Tuple[float, float], radius: float,
                start_angle: float, end_angle: float,
                construction: bool = False) -> int:
        """Arc from ``start_angle`` to ``end_angle`` (radians, CCW)."""
        cx, cy = center
        r = abs(float(radius))
        c = self.add_point(cx, cy)
        p1 = self._pt(cx + r * math.cos(start_angle), cy + r * math.sin(start_angle))
        p2 = self._pt(cx + r * math.cos(end_angle), cy + r * math.sin(end_angle))
        eid = self._new_id()
        self.entities[eid] = Entity(eid, "arc", [c, p1, p2], radius=r,
                                    construction=construction)
        return eid

    def add_rectangle(self, p1: Tuple[float, float], p2: Tuple[float, float],
                      construction: bool = False) -> List[int]:
        x1, y1 = p1
        x2, y2 = p2
        a = self.add_point(x1, y1)
        b = self.add_point(x2, y1)
        c = self.add_point(x2, y2)
        d = self.add_point(x1, y2)
        ids = [
            self.add_line_ids(a, b, construction),
            self.add_line_ids(b, c, construction),
            self.add_line_ids(c, d, construction),
            self.add_line_ids(d, a, construction),
        ]
        self.add_constraint("horizontal", entities=[ids[0]])
        self.add_constraint("horizontal", entities=[ids[2]])
        self.add_constraint("vertical", entities=[ids[1]])
        self.add_constraint("vertical", entities=[ids[3]])
        return ids

    def add_slot(self, p1: Tuple[float, float], p2: Tuple[float, float],
                 width: float) -> List[int]:
        """Straight slot: two parallel lines capped by two half-circle arcs."""
        r = abs(width) / 2.0
        dx, dy = p2[0] - p1[0], p2[1] - p1[1]
        length = math.hypot(dx, dy)
        if length < TOL:
            return []
        nx, ny = -dy / length * r, dx / length * r
        a1 = (p1[0] + nx, p1[1] + ny)
        a2 = (p2[0] + nx, p2[1] + ny)
        b1 = (p1[0] - nx, p1[1] - ny)
        b2 = (p2[0] - nx, p2[1] - ny)
        ang = math.atan2(dy, dx)
        ids = [
            self.add_line(a1, a2),
            self.add_line(b2, b1),
        ]
        # Each cap has to bulge away from the slot.  Arcs sweep anti-clockwise
        # from the first angle to the second, so the far end runs through the
        # forward direction and the near end through the backward one - the
        # other way round closes the profile across the middle and gives a
        # bowtie with two thirds of the area.
        ids.append(self.add_arc(p2, r, ang - math.pi / 2, ang + math.pi / 2))
        ids.append(self.add_arc(p1, r, ang + math.pi / 2,
                                ang + 3.0 * math.pi / 2))

        # What Inventor puts in a slot besides its outline: the sides held
        # tangent to the ends and the ends held the same size, so dragging
        # one part of it moves a slot and not four loose pieces; and a
        # construction centre line with a point held at its middle, which
        # is the thing to constrain when a slot has to sit centred on
        # something.  The centre line runs between the two arc centres, so
        # it is the slot's own axis and needs nothing to keep it there.
        for side in ids[:2]:
            for end in ids[2:]:
                self.add_constraint("tangent", entities=[side, end])
        self.add_constraint("equal", entities=[ids[2], ids[3]])
        centre_line = self.add_line_ids(self.entities[ids[3]].points[0],
                                        self.entities[ids[2]].points[0],
                                        construction=True)
        middle = self.add_point((p1[0] + p2[0]) / 2.0,
                                (p1[1] + p2[1]) / 2.0)
        self.add_constraint("midpoint", points=[middle],
                            entities=[centre_line])
        ids.append(centre_line)
        return ids

    def add_centre_mark(self, sides: Sequence[int]) -> Optional[int]:
        """Inventor's centre for a rectangle: construction diagonals, and
        a point held at their middle.

        Without it a centre rectangle was four sides and nothing at the
        centre, so the point it was drawn from held nothing: centred on the
        origin and given a width and a height, it still had three degrees
        of freedom.  Returns the centre point, for tying to what was
        clicked.
        """
        if len(sides) < 4:
            return None
        corners = [self.entities[e].points[0] for e in sides[:4]]
        first = self.add_line_ids(corners[0], corners[2], construction=True)
        self.add_line_ids(corners[1], corners[3], construction=True)
        a, c = self.points[corners[0]], self.points[corners[2]]
        middle = self.add_point((a.x + c.x) / 2.0, (a.y + c.y) / 2.0)
        self.add_constraint("midpoint", points=[middle], entities=[first])
        return middle

    def slot_middle(self, ids: Sequence[int]) -> Optional[int]:
        """The point held at the middle of a slot's centre line."""
        lines = [e for e in ids if e in self.entities
                 and self.entities[e].construction]
        for c in self.constraints.values():
            if c.kind == "midpoint" and c.entities and c.entities[0] in lines:
                return c.points[0]
        return None

    def add_quad(self, corners: Sequence[Tuple[float, float]],
                 construction: bool = False) -> List[int]:
        """A rectangle at any angle, from its four corners.

        Unlike :meth:`add_rectangle` this cannot lean on horizontal and
        vertical constraints, so it is held square by parallels on the
        opposite sides and one perpendicular at a corner.  That is the same
        number of constraints and it survives being dragged.
        """
        if len(corners) != 4:
            return []
        pts = [self.add_point(x, y) for x, y in corners]
        ids = [self.add_line_ids(pts[i], pts[(i + 1) % 4], construction)
               for i in range(4)]
        self.add_constraint("parallel", entities=[ids[0], ids[2]])
        self.add_constraint("parallel", entities=[ids[1], ids[3]])
        self.add_constraint("perpendicular", entities=[ids[0], ids[1]])
        return ids

    def add_arc_slot(self, centre: Tuple[float, float], radius: float,
                     start_angle: float, end_angle: float,
                     width: float) -> List[int]:
        """A slot bent round an arc: two concentric arcs, two round ends."""
        r = abs(width) / 2.0
        if radius <= r + TOL or r < TOL:
            return []
        inner, outer = radius - r, radius + r
        if end_angle < start_angle:
            start_angle, end_angle = end_angle, start_angle

        ids = [
            self.add_arc(centre, outer, start_angle, end_angle),
            self.add_arc(centre, inner, start_angle, end_angle),
        ]
        # Each cap joins the inner rail to the outer one, which sit on the
        # same radial line through the cap's centre.  It has to bulge *away*
        # from the slot, so the two ends sweep opposite halves: anything
        # else closes the profile across the slot instead of round the end.
        for angle, outward in ((start_angle, False), (end_angle, True)):
            cap = (centre[0] + radius * math.cos(angle),
                   centre[1] + radius * math.sin(angle))
            if outward:
                a0, a1 = angle, angle + math.pi
            else:
                a0, a1 = angle + math.pi, angle + 2.0 * math.pi
            ids.append(self.add_arc(cap, r, a0, a1))
        # the arc down its middle, on the same centre and through the middles
        # of its ends, and the ends rounding off the sides: it stays a slot
        middle = self.add_arc(centre, radius, start_angle, end_angle,
                              construction=True)
        self.add_constraint("concentric", entities=[ids[0], ids[1]])
        self.add_constraint("concentric", entities=[ids[0], middle])
        for cap in ids[2:]:
            for side in ids[:2]:
                self.add_constraint("tangent", entities=[side, cap])
        return ids

    def add_polygon(self, center: Tuple[float, float], radius: float, sides: int,
                    rotation: float = 0.0, construction: bool = False) -> List[int]:
        sides = max(3, int(sides))
        pts = []
        for i in range(sides):
            a = rotation + 2 * math.pi * i / sides
            pts.append(self.add_point(center[0] + radius * math.cos(a),
                                      center[1] + radius * math.sin(a)))
        ids = []
        for i in range(sides):
            ids.append(self.add_line_ids(pts[i], pts[(i + 1) % sides], construction))
        # What Inventor puts in a polygon besides its sides: a construction
        # circle through the corners, every corner held on it and every
        # side held the same length.  Without them it was loose lines, and
        # the first drag pulled it apart; with them it drags as one regular
        # polygon, turning, growing and moving whole.
        ring = self.add_circle(center, radius, construction=True)
        for pid in pts:
            self.add_constraint("point_on", points=[pid], entities=[ring])
        for a, b in zip(ids, ids[1:]):
            self.add_constraint("equal", entities=[a, b])
        return ids

    def add_spline(self, pts: Sequence[Tuple[float, float]],
                   construction: bool = False, closed: bool = False) -> int:
        """A smooth curve through the points.  Closed, it comes back round
        to the first with no corner there, and is a profile on its own."""
        pts = list(pts)
        if closed and len(pts) > 1 and tuple(pts[0]) == tuple(pts[-1]):
            pts.pop()
        ids = [self.add_point(p[0], p[1]) for p in pts]
        if closed and len(ids) > 2:
            ids.append(ids[0])
        eid = self._new_id()
        self.entities[eid] = Entity(eid, "spline", ids, construction=construction,
                                    fit="through")
        return eid

    def insert_spline_vertex(
        self, eid: int, position: Optional[Tuple[float, float]] = None,
        after_index: Optional[int] = None,
    ) -> Optional[int]:
        """Insert a new fit vertex onto a spline between two existing vertices.

        When ``after_index`` is given, places the new vertex halfway along the
        curve span between ``ent.points[after_index]`` and
        ``ent.points[after_index + 1]``.  Otherwise projects ``position`` onto
        the smooth spline curve and inserts it into the matching span so the
        curve shape is preserved.
        """
        ent = self.entities.get(eid)
        if ent is None or ent.kind != "spline" or len(ent.points) < 2:
            return None
        poly = self.entity_polyline(eid, max(96, len(ent.points) * 24))
        if len(poly) < 2:
            return None

        # Cumulative arc length along the sampled polyline
        cum = [0.0]
        for i in range(len(poly) - 1):
            cum.append(cum[-1] + math.hypot(poly[i + 1][0] - poly[i][0],
                                            poly[i + 1][1] - poly[i][1]))
        total = cum[-1]
        if total <= 1e-12:
            return None

        def point_at_arc(s_val: float) -> Tuple[float, float]:
            s_val = max(0.0, min(total, s_val))
            for idx in range(len(cum) - 1):
                if cum[idx + 1] >= s_val:
                    span = cum[idx + 1] - cum[idx]
                    t = 0.0 if span <= 1e-12 else (s_val - cum[idx]) / span
                    return (
                        poly[idx][0] + t * (poly[idx + 1][0] - poly[idx][0]),
                        poly[idx][1] + t * (poly[idx + 1][1] - poly[idx][1]),
                    )
            return poly[-1]

        # Locate each fit vertex monotonically along the sampled curve
        n_verts = len(ent.points)
        v_arc: List[float] = [0.0] * n_verts
        v_arc[-1] = total
        cursor_k = 0
        for vi in range(1, n_verts - 1):
            vp = self.points[ent.points[vi]]
            best_k, best_d = cursor_k, float("inf")
            for k in range(cursor_k, len(poly)):
                d = math.hypot(poly[k][0] - vp.x, poly[k][1] - vp.y)
                if d < best_d:
                    best_d, best_k = d, k
            cursor_k = best_k
            v_arc[vi] = cum[best_k]

        if after_index is not None:
            if not (0 <= after_index < n_verts - 1):
                return None
            target_s = 0.5 * (v_arc[after_index] + v_arc[after_index + 1])
            cx, cy = point_at_arc(target_s)
            insert_at = after_index + 1
        else:
            if position is None:
                return None
            u, v = float(position[0]), float(position[1])
            best_d2 = float("inf")
            best_pt = poly[0]
            best_s = 0.0
            for i in range(len(poly) - 1):
                (ax, ay), (bx, by) = poly[i], poly[i + 1]
                dx, dy = bx - ax, by - ay
                seg2 = dx * dx + dy * dy
                t = (0.0 if seg2 <= 1e-18
                     else max(0.0, min(1.0, ((u - ax) * dx + (v - ay) * dy)
                                       / seg2)))
                qx, qy = ax + t * dx, ay + t * dy
                d2 = (u - qx) ** 2 + (v - qy) ** 2
                if d2 < best_d2:
                    best_d2 = d2
                    best_pt = (qx, qy)
                    best_s = cum[i] + t * (cum[i + 1] - cum[i])
            cx, cy = best_pt
            insert_at = n_verts - 1
            for vi in range(n_verts - 1):
                if v_arc[vi] <= best_s <= v_arc[vi + 1] + 1e-9:
                    insert_at = vi + 1
                    break

        new_pid = self.add_point(cx, cy)
        ent.points.insert(insert_at, new_pid)
        return new_pid

    def can_remove_spline_vertex(self, eid: int, pid: int) -> bool:
        """Whether ``pid`` can be removed from spline ``eid`` cleanly."""
        ent = self.entities.get(eid)
        if ent is None or ent.kind != "spline" or pid not in ent.points:
            return False
        closed = len(ent.points) >= 3 and ent.points[0] == ent.points[-1]
        min_pts = 4 if closed else 2
        return len(ent.points) > min_pts

    def remove_spline_vertex(self, eid: int, pid: int) -> bool:
        """Remove one fit vertex from spline ``eid``."""
        if not self.can_remove_spline_vertex(eid, pid):
            return False
        ent = self.entities[eid]
        closed = len(ent.points) >= 3 and ent.points[0] == ent.points[-1]
        if closed and ent.points[0] == pid:
            ent.points = ent.points[1:-1]
            ent.points.append(ent.points[0])
        else:
            ent.points.remove(pid)
        still_used = any(pid in e.points for e in self.entities.values())
        if not still_used:
            for cid, c in list(self.constraints.items()):
                if pid in c.points:
                    del self.constraints[cid]
            self.points.pop(pid, None)
        return True

    def add_text(self, x: float, y: float, text: str, font: str = "Arial",
                 size: float = 5.0, angle: float = 0.0, bold: bool = False,
                 italic: bool = False, caps: bool = False) -> int:
        """Text whose first line starts, bottom left, at (x, y).  ``size``
        is the font's, or with ``caps`` how tall its capitals are."""
        pid = self.add_point(x, y)
        tid = self._new_id()
        self.texts[tid] = SketchText(tid, pid, text, font, float(size),
                                     float(angle), bold, italic, bool(caps))
        return tid

    def add_image(self, image: str, width: float, height: float,
                  x: float = 0.0, y: float = 0.0, name: str = "",
                  angle: float = 0.0, transparency: float = 0.3) -> int:
        """A picture, by the hash it is kept under, centred at (x, y)."""
        iid = self._new_id()
        self.images[iid] = SketchImage(iid, image, name, float(x), float(y),
                                       float(width), float(height),
                                       float(angle), float(transparency))
        return iid

    def remove_image(self, iid: int) -> None:
        self.images.pop(iid, None)

    def shown_text(self, tid: int) -> str:
        """A text as it reads on the part: each ``{expression}`` in it
        replaced by its value from the parameters (``W {w} mm``, ``{w*2}``),
        whole numbers without a decimal point; ``{{`` for a brace itself.
        One that does not evaluate is left as written."""
        record = self.texts.get(tid)
        if record is None:
            return ""
        text = record.text
        if "{" not in text:
            return text
        from . import params as _params
        import re as _re
        scope = getattr(self, "text_scope", {}) or {}

        def fill(match):
            expr = match.group(1)
            try:
                value = _params.evaluate(expr, scope)
            except Exception:
                return match.group(0)
            if abs(value - round(value)) < 1e-9:
                return "%d" % round(value)
            return ("%.3f" % value).rstrip("0").rstrip(".")
        text = text.replace("{{", "\x00").replace("}}", "\x01")
        text = _re.sub(r"\{([^{}]+)\}", fill, text)
        return text.replace("\x00", "{").replace("\x01", "}")

    def text_of_point(self, pid: int) -> Optional[int]:
        for text in self.texts.values():
            if text.point == pid:
                return text.id
        return None

    # -- deletion -----------------------------------------------------------

    def remove_text(self, tid: int) -> None:
        text = self.texts.pop(tid, None)
        if text is not None:
            self._prune_points({text.point})

    def remove_entity(self, eid: int) -> None:
        ent = self.entities.pop(eid, None)
        if ent is None:
            return
        for cid in [c.id for c in self.constraints.values() if eid in c.entities]:
            self.constraints.pop(cid, None)

        # A dimension on a line holds the line's two *points*, not the line,
        # so dropping the constraints that name the entity is not enough:
        # the dimension would survive, keep those points alive through the
        # prune below, and be left floating in the sketch measuring a line
        # that is no longer there.  Anything that holds a point which nothing
        # else uses any more goes with it.
        held = set()
        for other in self.entities.values():
            held.update(other.points)
        going = {pid for pid in ent.points
                 if pid not in held
                 and not (pid in self.points and self.points[pid].origin)}
        if going:
            for cid in [c.id for c in self.constraints.values()
                        if going.intersection(c.points)]:
                self.constraints.pop(cid, None)

        self._prune_points(set(ent.points))
        if self.patterns:
            from . import sketchedit
            sketchedit.entity_gone(self, eid)
            sketchedit.prune(self)

    def remove_constraint(self, cid: int) -> None:
        self.constraints.pop(cid, None)

    def _prune_points(self, candidates=None) -> None:
        """Drop points nothing holds any more: of ``candidates`` only, the
        points of what was just removed, so a sketch point placed on its
        own, a hole centre, is not swept away with them."""
        used = set()
        for ent in self.entities.values():
            used.update(ent.points)
        for c in self.constraints.values():
            used.update(c.points)
        used.update(t.point for t in self.texts.values())
        used.update(p.axis for p in self.patterns.values())
        # the grounded origin survives even when nothing references it
        used.update(p.id for p in self.points.values() if p.origin)
        for pid in [p for p in self.points if p not in used
                    and (candidates is None or p in candidates)]:
            del self.points[pid]
        for cid in [c.id for c in self.constraints.values()
                    if any(p not in self.points for p in c.points)]:
            self.constraints.pop(cid, None)

    # -- constraints --------------------------------------------------------

    def add_constraint(self, kind: str, points: Optional[List[int]] = None,
                       entities: Optional[List[int]] = None, value: float = 0.0,
                       expression: str = "") -> int:
        if kind not in CONSTRAINT_KINDS:
            raise ValueError("unknown constraint %r" % kind)

        # Grounding is held on the point, not as an equation: the solver
        # drops fixed points out of the system rather than adding a pull
        # towards where they were, so a grounded edge really does not move.
        # Recording the constraint alone would therefore look like it had
        # worked and do nothing at all, so the flag is set here too.
        if kind in ("fix", "ground"):
            targets = list(points or [])
            for eid in (entities or []):
                entity = self.entities.get(eid)
                if entity is not None:
                    targets.extend(entity.points)
            for pid in targets:
                point = self.points.get(pid)
                if point is not None:
                    point.fixed = True

        cid = self._new_id()
        self.constraints[cid] = Constraint(
            cid, kind, list(points or []), list(entities or []),
            float(value), expression,
            name=self.next_dimension_name() if kind in DIMENSION_KINDS else "",
        )
        return cid

    def next_dimension_name(self) -> str:
        """The next free d1, d2, ... in this sketch, and in its part."""
        taken = {c.name for c in self.constraints.values() if c.name}
        if self.name_pool is not None:
            try:
                taken.update(self.name_pool())
            except Exception:
                pass
        i = 1
        while "d%d" % i in taken:
            i += 1
        return "d%d" % i

    def dimension(self, name: str) -> Optional[Constraint]:
        return next((c for c in self.constraints.values()
                     if c.name == name), None)

    def measure(self, c: "Constraint") -> float:
        """What a dimension reads on the sketch as it stands now."""
        def direction(first: int, second: int) -> Tuple[float, float]:
            a, b = self.points[first], self.points[second]
            dx, dy = b.x - a.x, b.y - a.y
            length = math.hypot(dx, dy) or 1.0
            return (dx / length, dy / length)

        try:
            if c.kind in ("radius", "diameter"):
                ent = self.entities[c.entities[0]]
                return ent.radius * (2.0 if c.kind == "diameter" else 1.0)
            if c.kind == "radial_gap":
                return abs(self.entities[c.entities[1]].radius
                           - self.entities[c.entities[0]].radius)
            if c.kind == "distance_pl":
                p = self.points[c.points[0]]
                a, b = self.points[c.points[1]], self.points[c.points[2]]
                dx, dy = b.x - a.x, b.y - a.y
                length = math.hypot(dx, dy)
                if length < 1e-9:
                    return 0.0
                gap = abs(((p.x - a.x) * dy - (p.y - a.y) * dx) / length)
                return gap * (2.0 if c.linear_diameter else 1.0)
            if c.kind == "angle":
                first = self.entities[c.entities[0]].points
                ux, uy = direction(first[0], first[1])
                if len(c.entities) == 1:
                    return math.degrees(math.atan2(uy, ux)) % 360.0
                second = self.entities[c.entities[1]].points
                vx, vy = direction(second[0], second[1])
                if c.flip:
                    vx, vy = -vx, -vy
                return math.degrees(math.atan2(ux * vy - uy * vx,
                                               ux * vx + uy * vy)) % 360.0
            a = self.points[c.points[0]]
            b = self.points[c.points[1]]
            if c.kind == "distance_x":
                return abs(b.x - a.x)
            if c.kind == "distance_y":
                return abs(b.y - a.y)
            return math.hypot(b.x - a.x, b.y - a.y)
        except (KeyError, IndexError):
            return c.value

    def _read_driven(self) -> bool:
        """Bring every driven dimension up to what the sketch measures.

        A driven dimension holds nothing, it reads.  Written into another
        dimension's expression it has to read the sketch as it is now, or
        the dimension written in terms of it held on to the length the
        driven one had when it was made, and dragging never moved it.
        Returns whether one that something refers to has changed.
        """
        moved = False
        for c in self.constraints.values():
            if c.driving or not c.is_dimension:
                continue
            value = self.measure(c)
            if abs(value - c.value) > 1e-9:
                c.value = value
                if c.name and self._referred_to(c.name):
                    moved = True
        return moved

    def _referred_to(self, name: str) -> bool:
        """Whether a driving dimension's expression uses this name."""
        from .params import referenced_names

        for c in self.constraints.values():
            if c.driving and c.expression:
                try:
                    if name in referenced_names(c.expression):
                        return True
                except Exception:
                    if name in c.expression:
                        return True
        return False

    def dimension_scope(self, scope: Optional[Dict[str, float]] = None
                        ) -> Dict[str, float]:
        """Named parameters plus every dimension in this sketch.

        A dimension may be written in terms of another - ``(10 - 2 + d2)/2``
        - so they are resolved in passes: each round adds the ones whose
        expressions can now be worked out, and stops when a round adds
        nothing.  Whatever is left over refers to something that does not
        exist, or to itself round a loop, and keeps its last good value
        rather than taking the whole sketch down.
        """
        from .params import ExpressionError, evaluate

        out = dict(scope or {})
        pending = [c for c in self.constraints.values()
                   if c.name and c.is_dimension]
        while pending:
            progressed = []
            for c in pending:
                if not c.expression:
                    out[c.name] = c.value
                    progressed.append(c)
                    continue
                try:
                    # cache it on the constraint as well, so if the thing it
                    # refers to later disappears the dimension holds its last
                    # good number instead of collapsing to zero
                    out[c.name] = c.value = evaluate(c.expression, out)
                    progressed.append(c)
                except ExpressionError:
                    continue
            if not progressed:
                for c in pending:           # unresolvable; hold what we had
                    out.setdefault(c.name, c.value)
                break
            pending = [c for c in pending if c not in progressed]
        return out

    def auto_constrain_new(self, entity_ids: Sequence[int],
                           angle_tol_deg: float = 2.0) -> None:
        """Infer horizontal/vertical constraints, the way Inventor does on draw."""
        tol = math.radians(angle_tol_deg)
        for eid in entity_ids:
            ent = self.entities.get(eid)
            if ent is None or ent.kind != "line":
                continue
            a, b = self.points[ent.points[0]], self.points[ent.points[1]]
            ang = math.atan2(b.y - a.y, b.x - a.x)
            if min(abs(ang), abs(abs(ang) - math.pi)) < tol:
                self.add_constraint("horizontal", entities=[eid])
            elif abs(abs(ang) - math.pi / 2) < tol:
                self.add_constraint("vertical", entities=[eid])

    # ----------------------------------------------------------------------
    # solver
    # ----------------------------------------------------------------------

    # what is kept as it stands for one solve; see settle.py
    _held = None

    def settle(self, cid: int, scope: Optional[Dict[str, float]] = None
               ) -> bool:
        """Solve after constraint ``cid`` was added or given a new value,
        moving what Inventor would rather than a little of everything."""
        from .settle import settle
        return settle(self, cid, scope)

    def _variable_map(self) -> Tuple[List[Tuple[str, int, int]], np.ndarray]:
        """Build the variable vector: point x/y plus one radius per circle/arc."""
        layout: List[Tuple[str, int, int]] = []
        values: List[float] = []
        follow = self._follow
        skip_p = follow.skip_points if follow else ()
        skip_e = follow.skip_entities if follow else ()
        for pid in sorted(self.points):
            if pid in skip_p:
                continue
            p = self.points[pid]
            layout.append(("px", pid, 0))
            values.append(p.x)
            layout.append(("py", pid, 0))
            values.append(p.y)
        for eid in sorted(self.entities):
            ent = self.entities[eid]
            if ent.kind in ("circle", "arc", "ellipse") \
                    and eid not in skip_e:
                layout.append(("r", eid, 0))
                values.append(ent.radius)
        return layout, np.array(values, dtype=float)

    def _apply(self, layout: Sequence[Tuple[str, int, int]], x: np.ndarray) -> None:
        for i, (tag, oid, _) in enumerate(layout):
            if tag == "px":
                self.points[oid].x = float(x[i])
            elif tag == "py":
                self.points[oid].y = float(x[i])
            else:
                self.entities[oid].radius = float(x[i])

    def _index(self, layout: Sequence[Tuple[str, int, int]]) -> Dict[Tuple[str, int], int]:
        return {(tag, oid): i for i, (tag, oid, _) in enumerate(layout)}

    def _residual_builder(self, idx: Dict[Tuple[str, int], int],
                          scope: Optional[Dict[str, float]]):
        """Return a function mapping the variable vector to a residual vector."""
        from .params import ExpressionError, evaluate

        def value_of(c: Constraint) -> float:
            if c.expression:
                try:
                    return evaluate(c.expression, scope or {})
                except ExpressionError:
                    return c.value
            return c.value

        # Pre-resolve every constraint into a small closure list so the hot
        # loop does no dict lookups by name.
        specs: List[Tuple[str, Constraint, float]] = []
        for c in self.constraints.values():
            if not c.driving:
                continue
            specs.append((c.kind, c, value_of(c)))

        # implicit constraints: arc endpoints must sit on their own radius
        follow = self._follow
        arcs = [e for e in self.entities.values() if e.kind == "arc"
                and not (follow and e.id in follow.skip_entities)]

        fixed_points = [(p.id, p.x, p.y) for p in self.points.values() if p.fixed]
        # A projection pins its points, which holds a projected line, and an
        # arc through its pinned ends, but not a whole circle: its radius
        # was still the solver's to change, so the shadow of a hole could be
        # dragged bigger or pulled by a constraint like drawn geometry. Its
        # radius is held too; the next rebuild casts it afresh from the
        # model as before.
        projected = self.projected_entities()
        fixed_radii = [(eid, self.entities[eid].radius) for eid in projected
                       if eid in self.entities
                       and self.entities[eid].kind == "circle"]

        def P(x: np.ndarray, pid: int) -> Tuple[float, float]:
            return x[idx[("px", pid)]], x[idx[("py", pid)]]

        def R(x: np.ndarray, eid: int) -> float:
            return x[idx[("r", eid)]]

        def line_pts(x: np.ndarray, eid: int):
            ent = self.entities[eid]
            return P(x, ent.points[0]), P(x, ent.points[1])

        def gap(x: np.ndarray, source: int, copy: int) -> float:
            """How far a copy sits from its source, signed as measured."""
            if self.entities[source].kind == "line":
                (ax, ay), (bx, by) = line_pts(x, source)
                (px, py) = P(x, self.entities[copy].points[0])
                dx, dy = bx - ax, by - ay
                n = math.hypot(dx, dy) or 1.0
                return ((px - ax) * dy - (py - ay) * dx) / n
            return R(x, copy) - R(x, source)

        kept = self._held
        # two circles touch from outside, or one inside the other: whichever
        # they are nearer to as they stand
        within = set()
        for kind, c, _val in specs:
            if kind != "tangent" or len(c.entities) < 2:
                continue
            pair = [self.entities.get(e) for e in c.entities[:2]]
            if any(e is None or e.kind not in ("circle", "arc")
                   for e in pair):
                continue
            p, q = (self.points[e.points[0]] for e in pair)
            if math.hypot(p.x - q.x, p.y - q.y) < max(
                    abs(e.radius) for e in pair):
                within.add(c.id)

        def looks_at(points=(), entities=()) -> List[int]:
            """The unknowns a residual on these can look at."""
            keys = [("r", e) for e in entities]
            points = list(points)
            for e in entities:
                ent = self.entities.get(e)
                points += ent.points if ent is not None else []
            for p in points:
                keys += [("px", p), ("py", p)]
            return [idx[k] for k in keys if k in idx]

        def residuals(x: np.ndarray, reach: Optional[List] = None
                      ) -> np.ndarray:
            """``reach``, when given, is filled with the unknowns each of
            them looks at; what cannot say is left short, see _sparsity."""
            out: List[float] = []

            def says(points=(), entities=()) -> None:
                if reach is not None:
                    reach.extend([looks_at(points, entities)]
                                 * (len(out) - len(reach)))

            if kept is not None:
                out.extend(kept.rows(lambda pid: P(x, pid),
                                     lambda eid: R(x, eid)))
                if reach is not None:
                    reach.extend(looks_at(*row) for row in kept.reach())

            for eid_ent in arcs:
                cx, cy = P(x, eid_ent.points[0])
                r = R(x, eid_ent.id)
                for pid in eid_ent.points[1:]:
                    px, py = P(x, pid)
                    out.append(math.hypot(px - cx, py - cy) - r)
                says(entities=[eid_ent.id])

            if follow and follow.solved:
                out.extend(follow.residuals(lambda pid: P(x, pid),
                                            lambda eid: R(x, eid)))

            for pid, fx, fy in fixed_points:
                px, py = P(x, pid)
                out.append(px - fx)
                out.append(py - fy)
                says([pid])

            for eid, radius in fixed_radii:
                out.append(R(x, eid) - radius)
                says(entities=[eid])

            for kind, c, val in specs:
                try:
                    if kind == "coincident":
                        (ax, ay), (bx, by) = P(x, c.points[0]), P(x, c.points[1])
                        out += [ax - bx, ay - by]
                    elif kind == "concentric":
                        e1 = self.entities[c.entities[0]]
                        e2 = self.entities[c.entities[1]]
                        (ax, ay) = P(x, e1.points[0])
                        (bx, by) = P(x, e2.points[0])
                        out += [ax - bx, ay - by]
                    elif kind in ("horizontal", "vertical"):
                        # on a line, or between two points: the two points
                        # level with each other, or one above the other
                        if c.entities:
                            (ax, ay), (bx, by) = line_pts(x, c.entities[0])
                        else:
                            (ax, ay) = P(x, c.points[0])
                            (bx, by) = P(x, c.points[1])
                        out.append(ay - by if kind == "horizontal"
                                   else ax - bx)
                    elif kind == "parallel":
                        (a, b) = line_pts(x, c.entities[0])
                        (p, q) = line_pts(x, c.entities[1])
                        d1 = (b[0] - a[0], b[1] - a[1])
                        d2 = (q[0] - p[0], q[1] - p[1])
                        n1 = math.hypot(*d1) or 1.0
                        n2 = math.hypot(*d2) or 1.0
                        out.append((d1[0] * d2[1] - d1[1] * d2[0]) / (n1 * n2))
                    elif kind == "collinear":
                        # Two lines on one infinite line: parallel, and one
                        # line's start lying on the other.  Parallel alone
                        # would let them sit on separate tracks; the second
                        # residual is what pulls them onto the same one.
                        (a, b) = line_pts(x, c.entities[0])
                        (p, q) = line_pts(x, c.entities[1])
                        d1 = (b[0] - a[0], b[1] - a[1])
                        d2 = (q[0] - p[0], q[1] - p[1])
                        n1 = math.hypot(*d1) or 1.0
                        n2 = math.hypot(*d2) or 1.0
                        out.append((d1[0] * d2[1] - d1[1] * d2[0]) / (n1 * n2))
                        out.append(((p[0] - a[0]) * d1[1]
                                    - (p[1] - a[1]) * d1[0]) / n1)
                    elif kind == "perpendicular":
                        (a, b) = line_pts(x, c.entities[0])
                        (p, q) = line_pts(x, c.entities[1])
                        d1 = (b[0] - a[0], b[1] - a[1])
                        d2 = (q[0] - p[0], q[1] - p[1])
                        n1 = math.hypot(*d1) or 1.0
                        n2 = math.hypot(*d2) or 1.0
                        out.append((d1[0] * d2[0] + d1[1] * d2[1]) / (n1 * n2))
                    elif kind == "equal":
                        e1 = self.entities[c.entities[0]]
                        e2 = self.entities[c.entities[1]]
                        if e1.kind == "line" and e2.kind == "line":
                            (a, b) = line_pts(x, e1.id)
                            (p, q) = line_pts(x, e2.id)
                            out.append(math.hypot(b[0] - a[0], b[1] - a[1])
                                       - math.hypot(q[0] - p[0], q[1] - p[1]))
                        else:
                            out.append(R(x, e1.id) - R(x, e2.id))
                    elif kind == "distance":
                        (ax, ay), (bx, by) = P(x, c.points[0]), P(x, c.points[1])
                        out.append(math.hypot(bx - ax, by - ay) - val)
                    elif kind == "distance_x":
                        (ax, _), (bx, _2) = P(x, c.points[0]), P(x, c.points[1])
                        out.append((bx - ax) - val)
                    elif kind == "distance_y":
                        (_, ay), (_2, by) = P(x, c.points[0]), P(x, c.points[1])
                        out.append((by - ay) - val)
                    elif kind == "distance_pl":
                        # A point held a set distance from a line, measured
                        # perpendicular to it.  The line is given as its two
                        # ends rather than as an entity, so that swapping
                        # them flips which side the point is held on: the
                        # residual can then stay signed - and keep the point
                        # where it was put - while the value stays positive.
                        (px, py) = P(x, c.points[0])
                        (ax, ay) = P(x, c.points[1])
                        (bx, by) = P(x, c.points[2])
                        dx, dy = bx - ax, by - ay
                        n = math.hypot(dx, dy)
                        if n < TOL:
                            continue
                        held = val / 2.0 if c.linear_diameter else val
                        out.append(((px - ax) * dy - (py - ay) * dx) / n
                                   - held)
                    elif kind == "radial_gap":
                        # across the ring between two circles on one centre:
                        # the outer radius less the inner, signed, so the
                        # inner circle stays inside where it was drawn
                        out.append(R(x, c.entities[1]) - R(x, c.entities[0])
                                   - val)
                    elif kind == "offset":
                        # an offset copy keeps one gap all the way round:
                        # the gap from the first curve to its copy matches
                        # the gap from this one to its copy, each measured
                        # the way the run goes, which the value's sign says
                        out.append(gap(x, c.entities[0], c.entities[1])
                                   - val * gap(x, c.entities[2],
                                               c.entities[3]))
                    elif kind == "radius":
                        out.append(R(x, c.entities[0]) - val)
                    elif kind == "diameter":
                        out.append(2.0 * R(x, c.entities[0]) - val)
                    elif kind == "point_on":
                        ent = self.entities[c.entities[0]]
                        px, py = P(x, c.points[0])
                        if ent.kind == "line":
                            (ax, ay), (bx, by) = line_pts(x, ent.id)
                            dx, dy = bx - ax, by - ay
                            n = math.hypot(dx, dy) or 1.0
                            out.append(((px - ax) * dy - (py - ay) * dx) / n)
                        elif ent.kind == "ellipse":
                            # in the ellipse's own frame, scaled to a
                            # unit circle, times its size so the error
                            # reads in millimetres
                            cx, cy = P(x, ent.points[0])
                            mx, my = P(x, ent.points[1])
                            a = math.hypot(mx - cx, my - cy) or 1e-9
                            b = abs(R(x, ent.id)) or 1e-9
                            ux, uy = (mx - cx) / a, (my - cy) / a
                            dx, dy = px - cx, py - cy
                            s = (dx * ux + dy * uy) / a
                            t = (-dx * uy + dy * ux) / b
                            out.append((math.hypot(s, t) - 1.0)
                                       * math.sqrt(a * b))
                        else:
                            cx, cy = P(x, ent.points[0])
                            out.append(math.hypot(px - cx, py - cy) - R(x, ent.id))
                    elif kind == "midpoint":
                        ent = self.entities[c.entities[0]]
                        (ax, ay), (bx, by) = line_pts(x, ent.id)
                        px, py = P(x, c.points[0])
                        out += [px - 0.5 * (ax + bx), py - 0.5 * (ay + by)]
                    elif kind == "tangent":
                        e1 = self.entities[c.entities[0]]
                        e2 = self.entities[c.entities[1]]
                        line, circ = (e1, e2) if e1.kind == "line" else (e2, e1)
                        if line.kind == "line" and circ.kind in ("circle", "arc"):
                            (ax, ay), (bx, by) = line_pts(x, line.id)
                            cx, cy = P(x, circ.points[0])
                            dx, dy = bx - ax, by - ay
                            n = math.hypot(dx, dy) or 1.0
                            dist = abs((cx - ax) * dy - (cy - ay) * dx) / n
                            out.append(dist - R(x, circ.id))
                        else:
                            (ax, ay) = P(x, e1.points[0])
                            (bx, by) = P(x, e2.points[0])
                            d = math.hypot(bx - ax, by - ay)
                            out.append(d - abs(
                                R(x, e1.id) - R(x, e2.id)
                                if c.id in within
                                else R(x, e1.id) + R(x, e2.id)))
                    elif kind == "angle":
                        # one line alone is measured from the sketch's own
                        # horizontal, which is what typing an angle while
                        # drawing a line asks for
                        if len(c.entities) == 1:
                            a1 = 0.0
                            (p, q) = line_pts(x, c.entities[0])
                        else:
                            (a, b) = line_pts(x, c.entities[0])
                            (p, q) = line_pts(x, c.entities[1])
                            a1 = math.atan2(b[1] - a[1], b[0] - a[0])
                        a2 = math.atan2(q[1] - p[1], q[0] - p[0])
                        if c.flip and len(c.entities) > 1:
                            a2 += math.pi
                        diff = math.degrees(a2 - a1) % 360.0
                        target = val % 360.0
                        delta = (diff - target + 180.0) % 360.0 - 180.0
                        out.append(delta / 57.29577951308232)
                    elif kind == "symmetric" and not c.points:
                        # two lines or two circles, each the other's image
                        e1, e2 = (self.entities[e] for e in c.entities[:2])
                        (la, lb) = line_pts(x, c.entities[2])
                        dx, dy = lb[0] - la[0], lb[1] - la[1]
                        n = math.hypot(dx, dy) or 1.0
                        dx, dy = dx / n, dy / n

                        def seen(q):
                            along = (q[0] - la[0]) * dx + (q[1] - la[1]) * dy
                            return (2 * (la[0] + along * dx) - q[0],
                                    2 * (la[1] + along * dy) - q[1])
                        if e1.kind == "line":
                            p, q = (seen(t) for t in line_pts(x, e1.id))
                            (a, b) = line_pts(x, e2.id)
                            wx, wy = q[0] - p[0], q[1] - p[1]
                            m = math.hypot(wx, wy) or 1.0
                            for t in (a, b):
                                out.append(((t[0] - p[0]) * wy
                                            - (t[1] - p[1]) * wx) / m)
                        else:
                            p = seen(P(x, e1.points[0]))
                            (ax, ay) = P(x, e2.points[0])
                            out += [ax - p[0], ay - p[1],
                                    R(x, e1.id) - R(x, e2.id)]
                    elif kind == "symmetric":
                        (ax, ay), (bx, by) = P(x, c.points[0]), P(x, c.points[1])
                        (la, lb) = line_pts(x, c.entities[0])
                        dx, dy = lb[0] - la[0], lb[1] - la[1]
                        n = math.hypot(dx, dy) or 1.0
                        mx, my = 0.5 * (ax + bx), 0.5 * (ay + by)
                        out.append(((mx - la[0]) * dy - (my - la[1]) * dx) / n)
                        out.append(((bx - ax) * dx + (by - ay) * dy) / n)
                    # "fix" is expressed through SketchPoint.fixed, handled above
                except (KeyError, IndexError):
                    continue
                finally:
                    says(c.points, c.entities)

            return np.array(out, dtype=float) if out else np.zeros(0)

        return residuals

    def solve(self, scope: Optional[Dict[str, float]] = None,
              anchors: Optional[Dict[int, Tuple[float, float]]] = None,
              max_iter: int = 60) -> bool:
        """Solve the constraint system in place.

        ``anchors`` pins specific points (used while dragging).  Returns True
        when the system converged.
        """
        self._read_driven()
        # kept for texts written with {expressions} in them
        self.text_scope = dict(scope or {})
        converged = self._solve_once(scope, anchors, max_iter)
        # a driven dimension another one is written in terms of reads the
        # solved sketch, and that one then has to follow it; a few rounds
        # settle it, and a loop that never would is cut off rather than
        # left to run
        for _round in range(4):
            if not self._read_driven():
                break
            converged = self._solve_once(scope, anchors, max_iter)
        return converged

    def _solve_once(self, scope: Optional[Dict[str, float]],
                    anchors: Optional[Dict[int, Tuple[float, float]]],
                    max_iter: int) -> bool:
        if not self.points:
            self.dof = 0
            self.solve_message = "empty sketch"
            self.free_points = set()
            self.free_radii = set()
            return True

        # dimensions can be written in terms of each other, so the scope the
        # residuals are evaluated against has to carry them too
        scope = self.dimension_scope(scope)
        self._follow = None
        if self.patterns:
            from .sketchedit import Follow
            self._follow = Follow(self, scope, anchors or ())
        try:
            return self._solve_system(scope, anchors, max_iter)
        finally:
            follow, self._follow = self._follow, None
            if follow is not None:
                follow.carry()

    def _solve_system(self, scope, anchors, max_iter: int) -> bool:
        layout, x0 = self._variable_map()
        idx = self._index(layout)
        residuals = self._residual_builder(idx, scope)

        anchor_rows: List[Tuple[int, int, float, float]] = []
        if anchors:
            for pid, (ax, ay) in anchors.items():
                if pid in self.points:
                    anchor_rows.append((idx[("px", pid)], idx[("py", pid)], ax, ay))

        def full(x: np.ndarray) -> np.ndarray:
            base = residuals(x)
            if not anchor_rows:
                return base
            # The drag anchor is deliberately weak: real constraints must win,
            # the cursor only picks which solution inside the DOF we land on.
            extra = np.empty(len(anchor_rows) * 2)
            for i, (ix, iy, ax, ay) in enumerate(anchor_rows):
                extra[2 * i] = (x[ix] - ax) * DRAG_WEIGHT
                extra[2 * i + 1] = (x[iy] - ay) * DRAG_WEIGHT
            return np.concatenate([base, extra])

        n = len(x0)
        # a sketch that follows a pattern ties copies to what they copy in
        # ways only it knows, and a small one gains nothing
        sparse = pulled = None
        if self._follow is None and n > 24:
            reach: List[List[int]] = []
            if len(residuals(x0, reach)) == len(reach) and reach:
                sparse = lstsq.Sparsity(reach, n)
                pulled = lstsq.Sparsity(
                    reach + [[i] for ix, iy, _x, _y in anchor_rows
                             for i in (ix, iy)], n) if anchor_rows else sparse
        if full(x0).size == 0:
            self.dof = n
            self.solve_message = "unconstrained"
            self.conflicting = []
            if n > lstsq.MANY:
                self._freedom_by_parts(layout, np.zeros((0, n)), [])
            else:
                self._analyse_freedom(layout, np.zeros((0, n)), 0)
            return True

        # Dragging runs in two passes.  The first uses the soft cursor anchor
        # to choose *which* solution inside the remaining DOF we head towards;
        # the second drops the anchor and re-solves the real constraints from
        # there, so dimensions stay exact no matter how hard the user pulls.
        x = self._minimise(full, x0.copy(), max_iter, pulled)
        if anchor_rows:
            x = self._minimise(residuals, x, max_iter, sparse)

        hard = residuals(x)
        converged = hard.size == 0 or float(np.abs(hard).max()) < 1e-6

        # keep radii positive after the solve
        for i, (tag, oid, _) in enumerate(layout):
            if tag == "r" and x[i] < 0:
                x[i] = abs(x[i])

        self._apply(layout, x)

        J = self._jacobian(residuals, x, hard, sparse) if hard.size \
            else np.zeros((0, n))
        if sparse is not None and n > lstsq.MANY and sparse.rows == len(J):
            self._freedom_by_parts(layout, J, sparse.parts())
        else:
            rank = int(np.linalg.matrix_rank(J, tol=1e-8)) if J.size else 0
            self.dof = max(0, n - rank)
            self._analyse_freedom(layout, J, rank)
        if not converged:
            self.solve_message = "over-constrained or inconsistent"
            self.conflicting = self._find_conflicts(idx, scope, x)
        elif self.dof == 0:
            self.solve_message = "fully constrained"
            self.conflicting = []
        else:
            self.solve_message = "%d DOF" % self.dof
            self.conflicting = []
        return converged

    def _analyse_freedom(self, layout, J: np.ndarray, rank: int) -> None:
        """Work out which points and radii the constraints still leave loose.

        The null space of the constraint Jacobian is exactly the set of ways
        the sketch can still move; a variable that appears in none of those
        directions is pinned down.  That is what lets the editor colour
        constrained geometry differently from the rest.
        """
        n = len(layout)
        self.free_points = set()
        self.free_radii = set()
        # which ways each loose point can still go, as unit vectors (one
        # or two), and which lines can still turn: what the degrees of
        # freedom arrows draw
        self.free_motion = {}
        self.free_turn = set()

        if n == 0:
            return
        if J.size == 0:
            self.free_points = set(self.points)
            self.free_radii = {e.id for e in self.entities.values()
                               if e.kind in ("circle", "arc", "ellipse")}
            null_basis = np.eye(n)
            self._free_directions(layout, null_basis)
            return

        try:
            _u, _s, vt = np.linalg.svd(J)
        except np.linalg.LinAlgError:
            return

        if rank >= n:
            return                      # nothing loose at all
        null_basis = vt[rank:]
        if null_basis.size == 0:
            return
        loose = np.abs(null_basis).max(axis=0) > 1e-7

        for i, (tag, oid, _) in enumerate(layout):
            if i < len(loose) and loose[i]:
                if tag in ("px", "py"):
                    self.free_points.add(oid)
                else:
                    self.free_radii.add(oid)
        self._free_directions(layout, null_basis)

    def _freedom_by_parts(self, layout, J: np.ndarray, parts) -> None:
        """``dof`` and what :meth:`_analyse_freedom` finds, for a big sketch:
        each part that has nothing to do with the others on its own.  All at
        once, a floor plan of a few thousand lines took many minutes."""
        n = len(layout)
        self.free_points, self.free_radii = set(), set()
        self.free_motion, self.free_turn = {}, set()
        rank = 0
        # where each unknown is: (its part's ways to move, its column there);
        # one no constraint looks at moves as it likes
        home: List[Optional[Tuple[int, int]]] = [None] * n
        ways: List[np.ndarray] = []
        for rows, cols in parts:
            try:
                _u, s, vt = np.linalg.svd(J[np.ix_(rows, cols)])
            except np.linalg.LinAlgError:
                s, vt = np.ones(len(cols)), np.eye(len(cols))
            held = int(np.count_nonzero(s > 1e-8))
            rank += held
            for j, c in enumerate(cols):
                home[c] = (len(ways), j)
            ways.append(vt[held:])
        self.dof = max(0, n - rank)
        for i, (tag, oid, _) in enumerate(layout):
            at = home[i]
            if at is None or np.abs(ways[at[0]][:, at[1]]).max(
                    initial=0.0) > 1e-7:
                (self.free_points if tag in ("px", "py")
                 else self.free_radii).add(oid)

        def moves(cols):
            out = []
            for part in {home[c][0] for c in cols
                         if c is not None and home[c] is not None}:
                m = np.zeros((len(ways[part]), len(cols)))
                for j, c in enumerate(cols):
                    if c is not None and home[c] and home[c][0] == part:
                        m[:, j] = ways[part][:, home[c][1]]
                out.append(m)
            for c in {c for c in cols if c is not None and home[c] is None}:
                out.append(np.array([[1.0 if c == d else 0.0
                                      for d in cols]]))
            return np.vstack(out) if out else np.zeros((0, len(cols)))
        self._free_directions(layout, None, moves)

    def _free_directions(self, layout, null_basis, moves=None) -> None:
        """From the ways the whole sketch can still move, each point's own
        ways (Inventor's degrees of freedom arrows) and the lines that can
        still turn.  ``moves``, for a big sketch, gives the ways some of the
        unknowns move instead."""
        index = {}
        for i, (tag, oid, _) in enumerate(layout):
            index[(tag, oid)] = i

        def motion(*pids):
            cols = [index.get((tag, pid)) for pid in pids
                    for tag in ("px", "py")]
            if moves is not None:
                return moves(cols)
            m = np.zeros((null_basis.shape[0], len(cols)))
            for j, c in enumerate(cols):
                if c is not None:
                    m[:, j] = null_basis[:, c]
            return m

        for pid in self.points:
            m = motion(pid)
            if not m.any():
                continue
            _u, s, vt = np.linalg.svd(m, full_matrices=False)
            ways = [tuple(float(c) for c in vt[i])
                    for i in range(len(s)) if s[i] > 1e-7]
            if ways:
                self.free_motion[pid] = ways
        for eid, ent in self.entities.items():
            if ent.kind != "line" or len(ent.points) < 2:
                continue
            a, b = (self.points.get(p) for p in ent.points[:2])
            if a is None or b is None:
                continue
            dx, dy = b.x - a.x, b.y - a.y
            length2 = dx * dx + dy * dy
            if length2 < 1e-18:
                continue
            both = motion(a.id, b.id)
            ma, mb = both[:, :2], both[:, 2:]
            # how fast its angle changes along each way the sketch can move
            turn = ((mb[:, 1] - ma[:, 1]) * dx
                    - (mb[:, 0] - ma[:, 0]) * dy) / length2
            if np.abs(turn).max(initial=0.0) > 1e-7:
                self.free_turn.add(eid)

    def entity_constrained(self, eid: int) -> bool:
        """True when nothing about this entity can move any more."""
        ent = self.entities.get(eid)
        if ent is None:
            return False
        if any(pid in self.free_points for pid in ent.points):
            return False
        if (ent.kind in ("circle", "arc", "ellipse")
                and ent.id in self.free_radii):
            return False
        return True

    def point_constrained(self, pid: int) -> bool:
        return pid not in self.free_points

    # The damped least-squares core is shared with the assembly solver; see
    # lstsq.py.  Both reduce to the same question in different variables.

    @classmethod
    def _minimise(cls, fn, x: np.ndarray, max_iter: int,
                  sparsity=None) -> np.ndarray:
        return lstsq.minimise(fn, x, max_iter, sparsity)

    @staticmethod
    def _jacobian(fn, x: np.ndarray, r0: np.ndarray,
                  sparsity=None) -> np.ndarray:
        return lstsq.jacobian(fn, x, r0, sparsity)

    def errors(self, scope: Optional[Dict[str, float]] = None
               ) -> Dict[int, float]:
        """How far the sketch as it stands is from what each constraint
        asks (mm), by constraint.  Nothing is moved."""
        layout, x = self._variable_map()
        idx = self._index(layout)
        scope = self.dimension_scope(scope)
        kept, out = self.constraints, {}
        try:
            self.constraints = {}
            # what an arc and a fixed point ask comes first in every answer
            always = self._residual_builder(idx, scope)(x).size
            for cid, c in kept.items():
                if not c.driving:
                    continue
                self.constraints = {cid: c}
                off = self._residual_builder(idx, scope)(x)
                off = off[always:]
                out[cid] = float(np.abs(off).max()) if off.size else 0.0
        finally:
            self.constraints = kept
        return out

    def says_nothing_new(self, cid: int) -> bool:
        """Whether the other constraints already hold what ``cid`` asks, so
        that it takes away no freedom.  Nothing is moved or solved."""
        if self.patterns:
            return False            # its copies follow in ways of their own
        layout, x = self._variable_map()
        idx = self._index(layout)
        scope = self.dimension_scope(None)
        kept = self.constraints

        def rank() -> int:
            fn = self._residual_builder(idx, scope)
            r0 = fn(x)
            return int(np.linalg.matrix_rank(
                self._jacobian(fn, x, r0), tol=1e-8)) if r0.size else 0
        whole = rank()
        self.constraints = {c: k for c, k in kept.items() if c != cid}
        try:
            return rank() == whole
        finally:
            self.constraints = kept

    def _find_conflicts(self, idx, scope, x: np.ndarray) -> List[int]:
        """Constraints whose residual is still large after a failed solve."""
        bad: List[int] = []
        for c in self.constraints.values():
            if not c.driving:
                continue
            single = Sketch.__new__(Sketch)
            single.__dict__ = dict(self.__dict__)
            single.constraints = {c.id: c}
            if self._follow is not None:
                # the constraint alone: a copy out of place is no fault of
                # one that is met
                single._follow = _Skips(self._follow)
            fn = single._residual_builder(idx, scope)
            try:
                res = fn(x)
            except Exception:
                continue
            if res.size and float(np.abs(res).max()) > 1e-4:
                bad.append(c.id)
        return bad

    # ----------------------------------------------------------------------
    # tessellation helpers (used for picking, previews and profile detection)
    # ----------------------------------------------------------------------

    def entity_polyline(self, eid: int, segments: int = 48) -> List[Tuple[float, float]]:
        ent = self.entities[eid]
        if ent.kind == "line":
            a, b = self.points[ent.points[0]], self.points[ent.points[1]]
            return [a.as_tuple(), b.as_tuple()]
        if ent.kind == "circle":
            c = self.points[ent.points[0]]
            return [(c.x + ent.radius * math.cos(2 * math.pi * i / segments),
                     c.y + ent.radius * math.sin(2 * math.pi * i / segments))
                    for i in range(segments + 1)]
        if ent.kind == "arc":
            c = self.points[ent.points[0]]
            a0, a1 = self.arc_angles(eid)
            return [(c.x + ent.radius * math.cos(a0 + (a1 - a0) * i / segments),
                     c.y + ent.radius * math.sin(a0 + (a1 - a0) * i / segments))
                    for i in range(segments + 1)]
        if ent.kind == "spline":
            return _bspline_samples([self.points[p].as_tuple() for p in ent.points],
                                    segments, ent.points[0] == ent.points[-1])
        if ent.kind == "ellipse":
            (cx, cy), a, b, turn = self.ellipse_axes(eid)
            ct, st = math.cos(turn), math.sin(turn)
            out = []
            for i in range(segments + 1):
                w = 2 * math.pi * i / segments
                u, v = a * math.cos(w), b * math.sin(w)
                out.append((cx + u * ct - v * st, cy + u * st + v * ct))
            return out
        return []

    def arc_angles(self, eid: int) -> Tuple[float, float]:
        ent = self.entities[eid]
        c = self.points[ent.points[0]]
        p1 = self.points[ent.points[1]]
        p2 = self.points[ent.points[2]]
        a0 = math.atan2(p1.y - c.y, p1.x - c.x)
        a1 = math.atan2(p2.y - c.y, p2.x - c.x)
        if ent.ccw:
            while a1 <= a0:
                a1 += 2 * math.pi
        else:
            while a1 >= a0:
                a1 -= 2 * math.pi
        return a0, a1

    def arc_contains_angle(self, eid: int, angle: float) -> bool:
        """Whether the ray at angle meets the finite arc, in either direction."""
        start, end = self.arc_angles(eid)
        turn = angle - start if end >= start else start - angle
        return turn % math.tau <= abs(end - start) + 1e-12

    def bounds(self) -> Tuple[float, float, float, float]:
        if not self.points:
            return (-10.0, -10.0, 10.0, 10.0)
        xs, ys = [], []
        for eid in self.entities:
            for x, y in self.entity_polyline(eid, 16):
                xs.append(x)
                ys.append(y)
        if not xs:
            xs = [p.x for p in self.points.values()]
            ys = [p.y for p in self.points.values()]
        return (min(xs), min(ys), max(xs), max(ys))

    # -- serialisation ------------------------------------------------------

    def to_dict(self) -> Dict[str, Any]:
        return {
            "name": self.name,
            "plane": self.plane.to_dict(),
            "next_id": self._next_id,
            "points": [{"id": p.id, "x": p.x, "y": p.y, "fixed": p.fixed,
                        "origin": p.origin}
                       for p in self.points.values()],
            "entities": [e.to_dict() for e in self.entities.values()],
            "constraints": [c.to_dict() for c in self.constraints.values()],
            "projections": [p.to_dict() for p in self.projections],
            "texts": [t.to_dict() for t in self.texts.values()],
            **({"images": [i.to_dict() for i in self.images.values()]}
               if self.images else {}),
            **({"patterns": [p.to_dict() for p in self.patterns.values()]}
               if self.patterns else {}),
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "Sketch":
        s = cls(SketchPlane.from_dict(data.get("plane", {})),
                data.get("name", "Sketch"))
        for p in data.get("points", []):
            s.points[p["id"]] = SketchPoint(p["id"], p["x"], p["y"],
                                            bool(p.get("fixed", False)),
                                            bool(p.get("origin", False)))
        for e in data.get("entities", []):
            ent = Entity.from_dict(e)
            s.entities[ent.id] = ent
        for c in data.get("constraints", []):
            con = Constraint.from_dict(c)
            s.constraints[con.id] = con
        for record in data.get("projections", []):
            s.projections.append(Projection.from_dict(record))
        for record in data.get("texts", []):
            text = SketchText.from_dict(record)
            if text.point in s.points:
                s.texts[text.id] = text
        for record in data.get("images", []):
            try:
                picture = SketchImage.from_dict(record)
            except (KeyError, TypeError, ValueError):
                continue
            s.images[picture.id] = picture
        if data.get("patterns"):
            from .sketchedit import SketchPattern
            for record in data["patterns"]:
                pattern = SketchPattern.from_dict(record)
                s.patterns[pattern.id] = pattern
        s._next_id = int(data.get("next_id", max(
            [1] + list(s.points) + list(s.entities) + list(s.constraints)
            + list(s.texts) + list(s.images) + list(s.patterns)) + 1))
        return s

    def add_projection(self, source: Dict[str, Any], entities: List[int],
                       construction: bool = False) -> "Projection":
        """Record that these entities are a shadow of that bit of model, or
        of another sketch."""
        record = Projection(id=self._new_id(), source=dict(source or {}),
                            entities=list(entities),
                            construction=construction)
        self.projections.append(record)
        return record

    def projected_entities(self) -> set:
        """Every entity that came from the model rather than from a hand."""
        out = set()
        for record in self.projections:
            out.update(record.entities)
        return out

    def unseen(self) -> Tuple[set, set]:
        """The entities and the points that are only a dimension's hold on
        an edge of the model: not part of the drawing."""
        entities: set = set()
        for record in self.projections:
            if record.unseen:
                entities.update(record.entities)
        points = {p for e in entities if e in self.entities
                  for p in self.entities[e].points}
        return entities, points

    def sweep_unseen(self, keep: Sequence[int] = ()) -> None:
        """Let go of the edges of the model no dimension runs to any more;
        ``keep`` are ids of what is being dimensioned just now."""
        if not any(r.unseen for r in self.projections):
            return
        held = set(keep)
        for c in self.constraints.values():
            held.update(c.points)
            held.update(c.entities)
        for record in [r for r in self.projections if r.unseen]:
            ids = set(record.entities)
            for e in record.entities:
                if e in self.entities:
                    ids.update(self.entities[e].points)
            if not ids & held:
                self.projections.remove(record)
                for e in record.entities:
                    self.remove_entity(e)

    def drop_projection(self, entity_id: int) -> None:
        """Forget a projection once its geometry has been deleted."""
        for record in list(self.projections):
            if entity_id in record.entities:
                record.entities.remove(entity_id)
                if not record.entities:
                    self.projections.remove(record)

    # -- offsetting ---------------------------------------------------------

    def offset_chain(
        self, eid: int, allowed: Optional[Set[int]] = None,
    ) -> Tuple[List[Tuple[int, bool]], bool]:
        """The run of connected lines and arcs ``eid`` is part of, in order.

        Inventor offsets the whole loop a curve belongs to, so a rectangle
        comes out as a rectangle rather than as one loose side.  Each entry
        is an entity and whether the run goes through it in its own
        direction, start to end; the flag says whether the run closes.
        At a corner, curves that share the exact same point ID are followed
        first so unrelated geometry snapped to that corner via a coincident
        constraint (such as a smaller corner rectangle or branch line) does
        not break the loop.  If a junction still has multiple candidates and
        the greedy walk cannot close, a bounded cycle search finds the
        cleanest closed loop containing ``eid``.
        """
        picked = self.entities.get(eid)
        if picked is None:
            return [], False
        if allowed is not None and eid not in allowed:
            return [], False
        if picked.kind == "circle":
            return [(eid, True)], True
        if picked.kind not in ("line", "arc"):
            return [], False

        def ends(entity) -> Tuple[int, int]:
            if entity.kind == "line":
                return entity.points[0], entity.points[1]
            return entity.points[1], entity.points[2]

        usable = {
            i: ends(e) for i, e in self.entities.items()
            if e.kind in ("line", "arc")
            and e.construction == picked.construction
            and (allowed is None or i in allowed)
        }

        def spatial_meeting(pid: int, skip: int) -> List[Tuple[int, int]]:
            here = self.points[pid]
            out = []
            for other, pair in usable.items():
                if other == skip:
                    continue
                for which in (0, 1):
                    there = self.points[pair[which]]
                    if math.hypot(there.x - here.x,
                                  there.y - here.y) <= POINT_MERGE_TOL:
                        out.append((other, which))
            return out

        def meeting(pid: int, skip: int) -> List[Tuple[int, int]]:
            # Prefer exact shared Point.id connectivity: a rectangle's sides
            # share their corner Point.ids, while a second rectangle or line
            # snapped to that corner gets new Point.ids tied by coincident.
            exact = [
                (other, which)
                for other, pair in usable.items()
                if other != skip
                for which in (0, 1)
                if pair[which] == pid
            ]
            if len(exact) == 1:
                return exact
            return spatial_meeting(pid, skip)

        def tangent_dir(ent_id: int, fwd: bool, at_end: bool
                        ) -> Optional[Tuple[float, float]]:
            poly = self.entity_polyline(ent_id, 16)
            if len(poly) < 2:
                return None
            if not fwd:
                poly = list(reversed(poly))
            a, b = (poly[-2], poly[-1]) if at_end else (poly[0], poly[1])
            dx, dy = b[0] - a[0], b[1] - a[1]
            n = math.hypot(dx, dy)
            return (dx / n, dy / n) if n > 1e-12 else None

        def loop_area(run: List[Tuple[int, bool]]) -> float:
            pts = []
            for ent_id, fwd in run:
                poly = self.entity_polyline(ent_id, 8)
                if not fwd:
                    poly = list(reversed(poly))
                if poly:
                    pts.extend(poly[:-1])
            if len(pts) < 3:
                return 0.0
            area = 0.0
            for i in range(len(pts)):
                x1, y1 = pts[i]
                x2, y2 = pts[(i + 1) % len(pts)]
                area += x1 * y2 - x2 * y1
            return abs(area) * 0.5

        chain: List[Tuple[int, bool]] = [(eid, True)]
        seen = {eid}
        closed = False
        hit_junction = False
        current, forward = eid, True
        while True:
            tail = usable[current][1 if forward else 0]
            found = meeting(tail, current)
            if len(found) != 1:
                if len(found) > 1:
                    hit_junction = True
                break
            other, which = found[0]
            if other == eid:
                closed = True
                break
            if other in seen:
                break
            forward = which == 0          # come in at its start: its own way
            chain.append((other, forward))
            seen.add(other)
            current = other
        if not closed:
            current, forward = eid, True
            while True:
                head = usable[current][0 if forward else 1]
                found = meeting(head, current)
                if len(found) != 1:
                    if len(found) > 1:
                        hit_junction = True
                    break
                other, which = found[0]
                if other in seen:
                    break
                forward = which == 1      # its end meets this one's start
                chain.insert(0, (other, forward))
                seen.add(other)
                current = other

        # Fallback: when a multi-way junction broke the greedy walk, search for
        # a clean closed cycle containing ``eid`` (preferring fewest edges,
        # tie-broken by largest enclosed area).
        if not closed and hit_junction:
            start_head = self.points[usable[eid][0]]
            best_loop: Optional[List[Tuple[int, bool]]] = None
            best_key = None
            visits = [0]

            def dfs(run: List[Tuple[int, bool]], used: Set[int]) -> None:
                nonlocal best_loop, best_key
                if visits[0] >= 512 or len(run) > 64:
                    return
                visits[0] += 1
                cur_id, cur_fwd = run[-1]
                tail_pid = usable[cur_id][1 if cur_fwd else 0]
                tail_pt = self.points[tail_pid]
                if (len(run) >= 2
                        and math.hypot(tail_pt.x - start_head.x,
                                       tail_pt.y - start_head.y) <= POINT_MERGE_TOL):
                    key = (len(run), -loop_area(run))
                    if best_key is None or key < best_key:
                        best_key = key
                        best_loop = list(run)
                    return
                if best_key is not None and len(run) >= best_key[0]:
                    return
                in_dir = tangent_dir(cur_id, cur_fwd, at_end=True)
                for nxt_id, which in spatial_meeting(tail_pid, cur_id):
                    if nxt_id in used:
                        continue
                    nxt_fwd = which == 0
                    # Reject exact 180-degree collinear backtracking
                    if in_dir is not None:
                        out_dir = tangent_dir(nxt_id, nxt_fwd, at_end=False)
                        if (out_dir is not None
                                and in_dir[0] * out_dir[0] + in_dir[1] * out_dir[1] < -0.999):
                            continue
                    used.add(nxt_id)
                    run.append((nxt_id, nxt_fwd))
                    dfs(run, used)
                    run.pop()
                    used.remove(nxt_id)

            dfs([(eid, True)], {eid})
            if best_loop is not None:
                return best_loop, True

        return chain, closed

    def _run_piece(self, eid: int, forward: bool) -> Dict[str, Any]:
        """One curve of an offset run, as the run goes through it."""
        e = self.entities[eid]
        if e.kind == "line":
            a = self.points[e.points[0]].as_tuple()
            b = self.points[e.points[1]].as_tuple()
            t0, t1 = (a, b) if forward else (b, a)
            return {"kind": "line", "t0": t0, "t1": t1}
        piece = {"kind": "arc", "c": self.points[e.points[0]].as_tuple(),
                 "r": e.radius, "ccw": forward}
        if e.kind == "arc":
            a = self.points[e.points[1]].as_tuple()
            b = self.points[e.points[2]].as_tuple()
            piece["t0"], piece["t1"] = (a, b) if forward else (b, a)
        return piece

    def offset_distance(self, chain: Sequence[Tuple[int, bool]],
                        cursor: Tuple[float, float]) -> float:
        """How far, and to which side, the cursor is from the nearest curve.

        Positive to the left of the way the run goes, negative to the
        right, so the copy forms on whichever side it is pulled to.
        """
        best, best_gap = None, 0.0
        for eid, forward in chain:
            piece = self._run_piece(eid, forward)
            gap = _side_gap(piece, cursor)
            reach = _reach(piece, cursor)
            if best is None or reach < best:
                best, best_gap = reach, gap
        return best_gap

    def offset_layout(self, chain: Sequence[Tuple[int, bool]], closed: bool,
                      d: float) -> Optional[Dict[str, Any]]:
        """Where an offset copy's corners and radii go, or None if it folds.

        Each curve moves ``d`` to the left of the run; neighbours are
        trimmed or extended to meet again where their offsets cross, the
        way Inventor's offset keeps sharp corners sharp.  Too far inwards
        and a side turns back on itself or an arc's radius runs out, and
        there is no copy of the same shape to make.
        """
        pieces = [self._run_piece(eid, forward) for eid, forward in chain]
        if not pieces:
            return None
        # a rounded corner taken in past its own radius is gone from the
        # copy, and the two sides it joined meet there instead
        gone = [p["kind"] == "arc" and p["r"]
                - (d if p["ccw"] else -d) <= 1e-6 for p in pieces]
        lost = set()
        if any(gone) and len(pieces) - sum(gone) > 1 and (
                closed or not (gone[0] or gone[-1])):
            kept = [k for k in range(len(pieces)) if not gone[k]]
            lost = {n for n, k in enumerate(kept) if gone[k - 1]}
            chain = [chain[k] for k in kept]
            pieces = [pieces[k] for k in kept]
        radii: List[Optional[float]] = []
        for piece in pieces:
            if piece["kind"] == "arc":
                r = piece["r"] - d if piece["ccw"] else piece["r"] + d
                if r <= 1e-6:
                    return None
                radii.append(r)
            else:
                radii.append(None)
        if len(pieces) == 1 and "t0" not in pieces[0]:
            return {"joints": [], "radii": radii,       # a whole circle
                    "chain": chain}

        joints: List[Tuple[float, float]] = []
        count = len(pieces)
        for k in range(count):
            here = pieces[k]
            if k == 0 and not closed:
                n = _left_normal(here, here["t0"])
                joints.append((here["t0"][0] + d * n[0],
                               here["t0"][1] + d * n[1]))
                continue
            before = pieces[k - 1]
            corner = here["t0"]
            na = _left_normal(before, corner)
            nb = _left_normal(here, corner)
            plain = (corner[0] + d * na[0], corner[1] + d * na[1])
            if k not in lost and na[0] * nb[0] + na[1] * nb[1] > 1.0 - 1e-9:
                joints.append(plain)        # a smooth joint stays smooth
                continue
            hit = _crossing(_moved(before, d), _moved(here, d), plain)
            if hit is None and k in lost:
                return None
            joints.append(hit if hit is not None else plain)
        if not closed:
            last = pieces[-1]
            n = _left_normal(last, last["t1"])
            joints.append((last["t1"][0] + d * n[0], last["t1"][1] + d * n[1]))

        for k, piece in enumerate(pieces):
            a = joints[k]
            b = joints[(k + 1) % len(joints)] if closed else joints[k + 1]
            if piece["kind"] == "line":
                was = (piece["t1"][0] - piece["t0"][0],
                       piece["t1"][1] - piece["t0"][1])
                now = (b[0] - a[0], b[1] - a[1])
                if was[0] * now[0] + was[1] * now[1] <= 1e-9:
                    return None             # turned back on itself
            else:
                before = _sweep(piece, piece["t0"], piece["t1"])
                after = _sweep(piece, a, b)
                if after is None or abs(after - before) > math.pi * 0.999:
                    return None
        return {"joints": joints, "radii": radii, "chain": chain}

    def add_offset(self, chain: Sequence[Tuple[int, bool]], closed: bool,
                   d: float, both: bool = False) -> Optional[Dict[str, Any]]:
        """Draw an offset copy of a run, and with ``both`` another as far
        to its other side, held to the first one's gap: one dimension
        drives the two.  None when either folds."""
        if both and self.offset_layout(chain, closed, -d) is None:
            return None
        made = self._offset_copy(chain, closed, d)
        if made is None or not both:
            return made
        other = self._offset_copy(chain, closed, -d, tie=False)
        first, copy = made["pairs"][0]
        for k, (eid, new) in enumerate(other["pairs"]):
            self.add_constraint(
                "offset", entities=[first, copy, eid, new],
                value=-made["signs"][0] * made["signs"][k])
        return dict(made, other=other["pairs"])

    def _offset_copy(self, chain: Sequence[Tuple[int, bool]], closed: bool,
                     d: float, tie: bool = True) -> Optional[Dict[str, Any]]:
        """Draw an offset copy of a run, tied to it, and say what was made.

        Lines are held parallel to what they were copied from and arcs
        share its centre.  Every curve after the first is held at the same
        gap as the first, so one dimension on the first drives the lot.
        """
        layout = self.offset_layout(chain, closed, d)
        if layout is None:
            return None
        chain = layout["chain"]
        first = self.entities[chain[0][0]]
        construction = first.construction
        signs = [-1.0 if forward else 1.0 for _, forward in chain]
        if not layout["joints"]:
            new = self._new_id()
            self.entities[new] = Entity(new, "circle", [first.points[0]],
                                        radius=layout["radii"][0],
                                        construction=construction)
            return {"pairs": [(chain[0][0], new)], "signs": signs, "d": d}

        pids = [self.add_point(x, y) for x, y in layout["joints"]]
        made: List[int] = []
        for k, (eid, forward) in enumerate(chain):
            a = pids[k]
            b = pids[(k + 1) % len(pids)] if closed else pids[k + 1]
            start, end = (a, b) if forward else (b, a)
            source = self.entities[eid]
            if source.kind == "line":
                new = self.add_line_ids(start, end, construction)
                self.add_constraint("parallel", entities=[eid, new])
            else:
                new = self._new_id()
                self.entities[new] = Entity(
                    new, "arc", [source.points[0], start, end],
                    radius=layout["radii"][k], construction=construction)
            made.append(new)
        for k in range(1, len(chain) if tie else 1):
            self.add_constraint(
                "offset",
                entities=[chain[0][0], made[0], chain[k][0], made[k]],
                value=signs[0] * signs[k])
        return {"pairs": [(eid, new) for (eid, _), new in zip(chain, made)],
                "signs": signs, "d": d}

    def copy(self) -> "Sketch":
        return Sketch.from_dict(self.to_dict())


# ==========================================================================
# helpers
# ==========================================================================


def _left_normal(piece: Dict[str, Any],
                 at: Tuple[float, float]) -> Tuple[float, float]:
    """The unit normal to the left of the way a run goes through a curve."""
    if piece["kind"] == "line":
        dx = piece["t1"][0] - piece["t0"][0]
        dy = piece["t1"][1] - piece["t0"][1]
        n = math.hypot(dx, dy) or 1.0
        return (-dy / n, dx / n)
    vx, vy = at[0] - piece["c"][0], at[1] - piece["c"][1]
    n = math.hypot(vx, vy) or 1.0
    # going anticlockwise round a centre, left is in towards it
    return (-vx / n, -vy / n) if piece["ccw"] else (vx / n, vy / n)


def _side_gap(piece: Dict[str, Any], q: Tuple[float, float]) -> float:
    """How far a point is from a curve, positive on the run's left."""
    if piece["kind"] == "line":
        dx = piece["t1"][0] - piece["t0"][0]
        dy = piece["t1"][1] - piece["t0"][1]
        n = math.hypot(dx, dy) or 1.0
        return (dx * (q[1] - piece["t0"][1])
                - dy * (q[0] - piece["t0"][0])) / n
    out = math.hypot(q[0] - piece["c"][0], q[1] - piece["c"][1]) - piece["r"]
    return -out if piece["ccw"] else out


def _reach(piece: Dict[str, Any], q: Tuple[float, float]) -> float:
    """How far a point is from the curve itself, ends and all."""
    if piece["kind"] == "line":
        return _dist_point_segment(q, piece["t0"], piece["t1"])
    centre_gap = math.hypot(q[0] - piece["c"][0], q[1] - piece["c"][1])
    if "t0" not in piece:
        return abs(centre_gap - piece["r"])
    a0 = math.atan2(piece["t0"][1] - piece["c"][1],
                    piece["t0"][0] - piece["c"][0])
    a1 = math.atan2(piece["t1"][1] - piece["c"][1],
                    piece["t1"][0] - piece["c"][0])
    aq = math.atan2(q[1] - piece["c"][1], q[0] - piece["c"][0])
    if not piece["ccw"]:
        a0, a1 = a1, a0
    span = (a1 - a0) % (2.0 * math.pi)
    if (aq - a0) % (2.0 * math.pi) <= span:
        return abs(centre_gap - piece["r"])
    return min(math.dist(q, piece["t0"]), math.dist(q, piece["t1"]))


def _dist_point_segment(p, a, b) -> float:
    dx, dy = b[0] - a[0], b[1] - a[1]
    length2 = dx * dx + dy * dy
    if length2 < 1e-24:
        return math.dist(p, a)
    t = max(0.0, min(1.0, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / length2))
    return math.hypot(p[0] - (a[0] + t * dx), p[1] - (a[1] + t * dy))


def _moved(piece: Dict[str, Any], d: float):
    """A curve's offset, as an endless line or a whole circle."""
    if piece["kind"] == "line":
        n = _left_normal(piece, piece["t0"])
        start = (piece["t0"][0] + d * n[0], piece["t0"][1] + d * n[1])
        return ("line", start, (piece["t1"][0] - piece["t0"][0],
                                piece["t1"][1] - piece["t0"][1]))
    r = piece["r"] - d if piece["ccw"] else piece["r"] + d
    return ("circle", piece["c"], r)


def _crossing(a, b, near: Tuple[float, float]) -> Optional[Tuple[float, float]]:
    """Where two endless offset curves cross, the crossing nearest ``near``."""
    if a[0] == "circle" and b[0] == "line":
        a, b = b, a
    hits: List[Tuple[float, float]] = []
    if a[0] == "line" and b[0] == "line":
        (px, py), (ux, uy) = a[1], a[2]
        (qx, qy), (vx, vy) = b[1], b[2]
        cross = ux * vy - uy * vx
        if abs(cross) < 1e-12:
            return None
        t = ((qx - px) * vy - (qy - py) * vx) / cross
        hits.append((px + t * ux, py + t * uy))
    elif a[0] == "line":
        (px, py), (ux, uy) = a[1], a[2]
        (cx, cy), r = b[1], b[2]
        n = math.hypot(ux, uy) or 1.0
        ux, uy = ux / n, uy / n
        fx, fy = px - cx, py - cy
        along = fx * ux + fy * uy
        rest = along * along - (fx * fx + fy * fy - r * r)
        if rest < 0.0:
            return None
        root = math.sqrt(rest)
        for t in (-along - root, -along + root):
            hits.append((px + t * ux, py + t * uy))
    else:
        (ax, ay), ra = a[1], a[2]
        (bx, by), rb = b[1], b[2]
        gap = math.hypot(bx - ax, by - ay)
        if gap < 1e-12 or gap > ra + rb or gap < abs(ra - rb):
            return None
        along = (ra * ra - rb * rb + gap * gap) / (2.0 * gap)
        h = math.sqrt(max(0.0, ra * ra - along * along))
        mx = ax + along * (bx - ax) / gap
        my = ay + along * (by - ay) / gap
        hits.append((mx + h * (by - ay) / gap, my - h * (bx - ax) / gap))
        hits.append((mx - h * (by - ay) / gap, my + h * (bx - ax) / gap))
    return min(hits, key=lambda p: math.dist(p, near)) if hits else None


def _sweep(piece: Dict[str, Any], a, b) -> Optional[float]:
    """The angle an arc turns through from ``a`` to ``b``, the run's way."""
    c = piece["c"]
    a0 = math.atan2(a[1] - c[1], a[0] - c[0])
    a1 = math.atan2(b[1] - c[1], b[0] - c[0])
    turn = (a1 - a0) % (2.0 * math.pi)
    return turn if piece["ccw"] else (2.0 * math.pi - turn) % (2.0 * math.pi)


def _bspline_samples(ctrl: Sequence[Tuple[float, float]],
                     segments: int, closed: bool = False
                     ) -> List[Tuple[float, float]]:
    """Catmull-Rom interpolation through the control points."""
    pts = list(ctrl)
    if len(pts) < 2:
        return list(pts)
    if len(pts) == 2:
        return list(pts)
    ext = ([pts[-2]] + pts + [pts[1]] if closed and len(pts) > 3
           else [pts[0]] + pts + [pts[-1]])
    out: List[Tuple[float, float]] = []
    per = max(2, segments // max(1, len(pts) - 1))
    for i in range(len(ext) - 3):
        p0, p1, p2, p3 = ext[i], ext[i + 1], ext[i + 2], ext[i + 3]
        for j in range(per):
            t = j / per
            t2, t3 = t * t, t * t * t
            out.append((
                0.5 * ((2 * p1[0]) + (-p0[0] + p2[0]) * t
                       + (2 * p0[0] - 5 * p1[0] + 4 * p2[0] - p3[0]) * t2
                       + (-p0[0] + 3 * p1[0] - 3 * p2[0] + p3[0]) * t3),
                0.5 * ((2 * p1[1]) + (-p0[1] + p2[1]) * t
                       + (2 * p0[1] - 5 * p1[1] + 4 * p2[1] - p3[1]) * t2
                       + (-p0[1] + 3 * p1[1] - 3 * p2[1] + p3[1]) * t3),
            ))
    out.append(pts[-1])
    return out


def polygon_area(poly: Sequence[Tuple[float, float]]) -> float:
    """Signed area (positive when counter-clockwise)."""
    a = 0.0
    n = len(poly)
    for i in range(n):
        x1, y1 = poly[i]
        x2, y2 = poly[(i + 1) % n]
        a += x1 * y2 - x2 * y1
    return a / 2.0


def point_in_polygon(pt: Tuple[float, float],
                     poly: Sequence[Tuple[float, float]]) -> bool:
    x, y = pt
    inside = False
    n = len(poly)
    for i in range(n):
        x1, y1 = poly[i]
        x2, y2 = poly[(i + 1) % n]
        if (y1 > y) != (y2 > y):
            xi = x1 + (y - y1) * (x2 - x1) / (y2 - y1 or TOL)
            if xi > x:
                inside = not inside
    return inside
