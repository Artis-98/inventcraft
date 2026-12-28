"""Assembly constraints: rigid placements solved against one another.

A sketch solves points on a plane; an assembly solves whole bodies in space.
Each component that is not grounded carries six unknowns - three of position
and three of rotation - and every constraint contributes residuals that must
go to zero.  The same damped least-squares core drives both.

Rotation is held as a *rotation vector*: an axis scaled by the angle in
radians.  Euler angles would gimbal-lock exactly where assemblies live (flat
on a face), and a quaternion needs a normalisation constraint the solver
would have to carry.  A rotation vector has neither problem; its only
awkwardness is the wrap at a half turn, which is tidied up after the solve.

What a constraint attaches to is a :class:`Frame` - a point, a direction and
a radius, which between them describe every piece of geometry worth mating:

    plane    a flat face          origin on the face, direction = outward normal
    axis     a cylinder or line   origin on the axis, direction along it
    circle   a circular edge      origin at the centre, direction along its axis
    point    a vertex             origin only

Frames are stored in the component's *own* coordinates, so a part can be
moved around the assembly all day without them going stale.
"""

from __future__ import annotations

import math
from collections import OrderedDict
from dataclasses import dataclass, field, replace
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np

from OCP.BRepAdaptor import BRepAdaptor_Curve, BRepAdaptor_Surface
from OCP.GeomAbs import GeomAbs_CurveType, GeomAbs_SurfaceType
from OCP.TopAbs import TopAbs_EDGE, TopAbs_FACE, TopAbs_REVERSED, TopAbs_VERTEX
from OCP.TopLoc import TopLoc_Location
from OCP.TopoDS import TopoDS, TopoDS_Shape
from OCP.gp import gp_Ax1, gp_Dir, gp_Pnt, gp_Trsf, gp_Vec

from . import kernel, lstsq

# -------------------------------------------------------------- frame kinds

PLANE = "plane"
AXIS = "axis"
CIRCLE = "circle"
POINT = "point"

AXIAL = (AXIS, CIRCLE)

# ---------------------------------------------------------- constraint kinds

MATE = "mate"
FLUSH = "flush"
ANGLE = "angle"
TANGENT = "tangent"
INSERT = "insert"
PARALLEL = "parallel"

# joints: how two parts move against each other, said in one go.  Each puts
# a point of one on a point of the other and leaves only its own motion free
RIGID = "rigid"
HINGE = "hinge"
SLIDER = "slider"
CYLINDER = "cylinder"
PLANAR = "planar"
BALL = "ball"

JOINTS = (RIGID, HINGE, SLIDER, CYLINDER, PLANAR, BALL)
# those with a value of their own, that is free until somebody sets it
VALUED = (HINGE, SLIDER, CYLINDER)
# those that keep the two apart by a gap, along the first one's direction
GAPPED = (RIGID, HINGE, PLANAR)

KINDS = (MATE, FLUSH, ANGLE, TANGENT, INSERT, PARALLEL) + JOINTS

# those that take more than two picks to say, so they are made in the window
# (core/positions.py puts them together) and not by naming two faces
PERPENDICULAR = "perpendicular"
SYMMETRIC = "symmetric"
SLOT = "slot"
UNIVERSAL = "universal"
COMPOSED = (PERPENDICULAR, SYMMETRIC, SLOT, UNIVERSAL)

# Inventor does not offer Flush as a *type*: it is one of two Solutions to a
# Mate, and which one you want is a property of the pair of faces rather than
# a different relationship.  They stay two kinds here because the residual
# differs by a sign, but the dialog presents them the way Inventor does.
TYPES = (MATE, ANGLE, TANGENT, INSERT, PARALLEL)
SOLUTIONS = (MATE, FLUSH)


def type_of(kind: str) -> str:
    """The Type row entry a kind belongs under."""
    return MATE if kind == FLUSH else kind

KIND_LABELS = {
    MATE: "Mate",
    FLUSH: "Flush",
    ANGLE: "Angle",
    TANGENT: "Tangent",
    INSERT: "Insert",
    PARALLEL: "Parallel",
    RIGID: "Rigid",
    HINGE: "Hinge",
    SLIDER: "Slider",
    CYLINDER: "Cylindrical",
    PLANAR: "Planar",
    BALL: "Ball",
    PERPENDICULAR: "Perpendicular",
    SYMMETRIC: "Symmetric",
    SLOT: "Slot",
    UNIVERSAL: "Universal Joint",
}

SOLUTION_HINTS = {
    MATE: "Faces turned towards each other - the arrows point in.",
    FLUSH: "Faces turned the same way - the arrows point the same way.",
}

KIND_HINTS = {
    MATE: "Faces turned towards each other, axes made collinear.",
    FLUSH: "Faces turned the same way, lying in one plane.",
    ANGLE: "A fixed angle between two faces or axes.",
    TANGENT: "A round face touching a flat or round one.",
    INSERT: "Axes collinear and the two circles a set distance apart.",
    PARALLEL: "Two faces or axes kept parallel, free to slide apart.",
    RIGID: "Fixed together: nothing between the two moves.",
    HINGE: "Turns round one axis and does nothing else, like a door.",
    SLIDER: "Slides along one line and does not turn, like a drawer.",
    CYLINDER: "Turns and slides along one axis, like a rod in a tube.",
    PLANAR: "Slides about on a flat face and turns on it, like a plate on "
            "a table.",
    BALL: "Turns every way round one point, like a ball in its socket.",
    PERPENDICULAR: "Two faces or axes kept square to each other.",
    SYMMETRIC: "Two faces kept the same distance either side of a plane.",
    SLOT: "A pin kept in a slot, free to run along it.",
    UNIVERSAL: "Two shafts at an angle that turn together.",
}

_OPENING = "180 - ("


def from_opening(text: str) -> str:
    """An angle's value from how far open two faces are that look at each
    other.  The value is between the ways they look, 180 when they lie flat
    on each other; it is kept so, and any version reads it the same."""
    return "%s%s)" % (_OPENING, (text or "0").strip())


def opening(text: str) -> Optional[str]:
    """How far open, out of a value from_opening made; None of another."""
    text = (text or "").strip()
    if not text.startswith(_OPENING) or not text.endswith(")"):
        return None
    inner, depth = text[len(_OPENING):-1], 0
    for sign in inner:
        depth += (sign == "(") - (sign == ")")
        if depth < 0:                   # "180 - (a) * (b)" is something else
            return None
    return inner if depth == 0 else None


def opening_said(text: str) -> Optional[str]:
    """``opening``, where Preferences has angles read so; None where they
    read as Inventor's, between the ways the faces look."""
    from . import prefs
    return opening(text) if prefs.prefs().angle_as_opening else None


KIND_UNITS = {ANGLE: "deg", HINGE: "deg", RIGID: "deg"}


def unit_of(kind: str) -> str:
    """What the value of a constraint is in."""
    return KIND_UNITS.get(kind, "mm")


# The offset expression means different things per kind, and the dialog says
# so rather than leaving the user to guess.
OFFSET_LABELS = {
    MATE: "Offset",
    FLUSH: "Offset",
    ANGLE: "Angle",
    TANGENT: "Clearance",
    INSERT: "Offset",
    PARALLEL: "Offset",
    RIGID: "Turned",
    HINGE: "Angle",
    SLIDER: "Distance",
    CYLINDER: "Distance",
    PLANAR: "Offset",
    BALL: "Offset",
}

FLIP_LABELS = {
    TANGENT: ("Outside", "Inside"),
    INSERT: ("Opposed", "Aligned"),
    PARALLEL: ("Aligned", "Opposed"),
    **{kind: ("Opposed", "Aligned") for kind in JOINTS if kind != BALL},
}

# How hard a component resists being moved when the constraints do not care
# where it goes.  Small enough that a real constraint always wins, large
# enough that a free part does not wander off across the assembly.
#
# This is priced per *span of the assembly*, not per millimetre, and that
# distinction is the whole point.  A flat weight makes travel cost grow with
# the size of the parts while rotation stays fixed, so past about a hundred
# millimetres the cheapest way for the solver to close a gap stops being
# "slide the part down" and becomes "tilt it until the gap measures zero" -
# which satisfies the distance and wrecks the direction, and it gets stuck
# there.  Dividing by how far the geometry actually starts apart keeps the
# price of crossing the assembly the same whether it is a bracket or a bench.
ANCHOR_TRAVEL = 0.3
# rotation is in radians, where a whole turn is only ~6 units, so the same
# nominal weight would let parts spin freely; they should slide, not roll
ANCHOR_ROTATION = 0.45
# no assembly counts as smaller than this, so parts that start on top of one
# another do not get an enormous anchor from a near-zero span
ANCHOR_MIN_SPAN = 15.0

SATISFIED = 1e-4

# how far off a symmetry a retry starts, in radians.  Big enough that the
# finite-difference Jacobian sees which way is downhill, small enough that
# the answer it finds is still the one nearest to where the part was.
NUDGE = 0.25


# --------------------------------------------------------------------------
# rotation vectors
# --------------------------------------------------------------------------


def rotation_matrix(w: Sequence[float]) -> np.ndarray:
    """Rodrigues' formula: a rotation vector to a 3x3 matrix."""
    x, y, z = float(w[0]), float(w[1]), float(w[2])
    square = x * x + y * y + z * z
    theta = math.sqrt(square)
    if theta < 1e-9:
        # the series expansion, which stays well behaved at the identity where
        # the closed form divides by zero
        s, c = 1.0, 0.5
    else:
        s, c = math.sin(theta) / theta, (1.0 - math.cos(theta)) / square
    # written out: this is the solver's innermost loop
    return np.array([
        [1.0 - c * (y * y + z * z), c * x * y - s * z, c * x * z + s * y],
        [c * x * y + s * z, 1.0 - c * (x * x + z * z), c * y * z - s * x],
        [c * x * z - s * y, c * y * z + s * x, 1.0 - c * (x * x + y * y)]])


def _cross(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    """The cross product of two 3-vectors, thirty times quicker than
    numpy's, which takes any shape."""
    ax, ay, az = float(a[0]), float(a[1]), float(a[2])
    bx, by, bz = float(b[0]), float(b[1]), float(b[2])
    return np.array((ay * bz - az * by, az * bx - ax * bz,
                     ax * by - ay * bx))


def rotation_vector(m: np.ndarray) -> Tuple[float, float, float]:
    """The inverse of :func:`rotation_matrix`, for a well-formed rotation."""
    trace = float(np.clip((m[0, 0] + m[1, 1] + m[2, 2] - 1.0) * 0.5, -1.0, 1.0))
    theta = math.acos(trace)
    if theta < 1e-9:
        return (0.0, 0.0, 0.0)
    if abs(math.pi - theta) < 1e-6:
        # a half turn: the antisymmetric part vanishes, so take the axis from
        # the largest diagonal of (R + I) instead
        d = np.diag(m) + 1.0
        i = int(np.argmax(d))
        axis = (m[:, i] + np.eye(3)[:, i]) / math.sqrt(max(d[i], 1e-12) * 2.0)
        axis = axis / (np.linalg.norm(axis) or 1.0)
        return tuple(float(c) * theta for c in axis)
    scale = theta / (2.0 * math.sin(theta))
    return (float((m[2, 1] - m[1, 2]) * scale),
            float((m[0, 2] - m[2, 0]) * scale),
            float((m[1, 0] - m[0, 1]) * scale))


def shorten(w: Sequence[float]) -> Tuple[float, float, float]:
    """Bring a rotation vector back to the shortest equivalent turn."""
    theta = math.sqrt(sum(float(c) * float(c) for c in w))
    if theta <= math.pi or theta < 1e-9:
        return (float(w[0]), float(w[1]), float(w[2]))
    turns = math.floor((theta + math.pi) / (2.0 * math.pi))
    scale = (theta - turns * 2.0 * math.pi) / theta
    return (float(w[0]) * scale, float(w[1]) * scale, float(w[2]) * scale)


def compose(outer: Sequence[float], inner: Sequence[float]
            ) -> Tuple[float, float, float]:
    """Rotation vector of ``R(outer) @ R(inner)``."""
    return shorten(rotation_vector(rotation_matrix(outer)
                                   @ rotation_matrix(inner)))


@dataclass
class Placement:
    """Where a component sits: a translation and a rotation about its origin."""

    position: List[float] = field(default_factory=lambda: [0.0, 0.0, 0.0])
    rotation: List[float] = field(default_factory=lambda: [0.0, 0.0, 0.0])

    def copy(self) -> "Placement":
        return Placement(list(self.position), list(self.rotation))

    def matrix(self) -> np.ndarray:
        return rotation_matrix(self.rotation)

    def apply_point(self, p: Sequence[float]) -> Tuple[float, float, float]:
        out = self.matrix() @ np.asarray(p, dtype=float) + np.asarray(
            self.position, dtype=float)
        return (float(out[0]), float(out[1]), float(out[2]))

    def apply_direction(self, d: Sequence[float]) -> Tuple[float, float, float]:
        out = self.matrix() @ np.asarray(d, dtype=float)
        return (float(out[0]), float(out[1]), float(out[2]))

    def trsf(self) -> gp_Trsf:
        """The same placement as an OCCT transform, rotation applied first."""
        rotate = gp_Trsf()
        w = self.rotation
        theta = math.sqrt(sum(float(c) * float(c) for c in w))
        if theta > 1e-12:
            rotate.SetRotation(
                gp_Ax1(gp_Pnt(0.0, 0.0, 0.0),
                       gp_Dir(w[0] / theta, w[1] / theta, w[2] / theta)),
                theta)
        move = gp_Trsf()
        move.SetTranslation(gp_Vec(float(self.position[0]),
                                   float(self.position[1]),
                                   float(self.position[2])))
        return move.Multiplied(rotate)

    def location(self) -> TopLoc_Location:
        return TopLoc_Location(self.trsf())

    def translated(self, delta: Sequence[float]) -> "Placement":
        return Placement([self.position[i] + float(delta[i]) for i in range(3)],
                         list(self.rotation))

    def rotated(self, w: Sequence[float],
                centre: Optional[Sequence[float]] = None) -> "Placement":
        """Turn by ``w`` about a world point, keeping the body rigid."""
        R = rotation_matrix(w)
        pivot = np.asarray(centre if centre is not None else self.position,
                           dtype=float)
        position = R @ (np.asarray(self.position, dtype=float) - pivot) + pivot
        return Placement([float(c) for c in position],
                         list(compose(w, self.rotation)))

    def to_dict(self) -> Dict[str, Any]:
        return {"position": [float(c) for c in self.position],
                "rotation": [float(c) for c in self.rotation]}

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "Placement":
        return cls([float(c) for c in data.get("position", (0, 0, 0))],
                   [float(c) for c in data.get("rotation", (0, 0, 0))])


# --------------------------------------------------------------------------
# frames
# --------------------------------------------------------------------------


@dataclass
class Frame:
    """The geometry a constraint attaches to, in component coordinates."""

    kind: str = POINT
    origin: Tuple[float, float, float] = (0.0, 0.0, 0.0)
    direction: Tuple[float, float, float] = (0.0, 0.0, 1.0)
    radius: float = 0.0
    label: str = ""

    @property
    def axial(self) -> bool:
        return self.kind in AXIAL

    def to_dict(self) -> Dict[str, Any]:
        return {"kind": self.kind, "origin": list(self.origin),
                "direction": list(self.direction), "radius": self.radius,
                "label": self.label}

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "Frame":
        return cls(kind=str(data.get("kind", POINT)),
                   origin=tuple(float(c) for c in
                                data.get("origin", (0, 0, 0))),
                   direction=tuple(float(c) for c in
                                   data.get("direction", (0, 0, 1))),
                   radius=float(data.get("radius", 0.0)),
                   label=str(data.get("label", "")))


def _unit(v: Sequence[float]) -> Tuple[float, float, float]:
    n = math.sqrt(sum(float(c) * float(c) for c in v)) or 1.0
    return (float(v[0]) / n, float(v[1]) / n, float(v[2]) / n)


def _project_onto_axis(point: Sequence[float], origin: Sequence[float],
                       direction: Sequence[float]
                       ) -> Tuple[float, float, float]:
    """Slide an axis anchor along to the nearest point to ``point``.

    A cylinder's stored axis can be anchored anywhere, often far outside the
    face you actually clicked.  Anchoring it beside the face keeps offsets
    readable and previews drawn where the user is looking.
    """
    d = np.asarray(direction, dtype=float)
    o = np.asarray(origin, dtype=float)
    t = float(np.dot(np.asarray(point, dtype=float) - o, d))
    out = o + t * d
    return (float(out[0]), float(out[1]), float(out[2]))


def frame_from_shape(shape: TopoDS_Shape) -> Optional[Frame]:
    """Describe a picked face, edge or vertex as a constraint frame.

    Returns ``None`` for geometry nothing can be mated to - a spline face, a
    free-form edge - rather than inventing a frame that would solve wrongly.
    """
    if shape is None or shape.IsNull():
        return None

    kind = shape.ShapeType()

    if kind == TopAbs_FACE:
        face = TopoDS.Face_s(shape)
        try:
            surface = BRepAdaptor_Surface(face)
            surface_type = surface.GetType()
        except Exception:
            return None

        if surface_type == GeomAbs_SurfaceType.GeomAbs_Plane:
            position = surface.Plane().Position()
            d = position.Direction()
            normal = (d.X(), d.Y(), d.Z())
            # a mirrored part's plane has a left-handed frame, its normal
            # the other way from its axis
            if not position.Direct():
                normal = (-normal[0], -normal[1], -normal[2])
            # the adaptor reports the surface's own normal; a reversed face
            # points the other way, and "which way does this face look" is
            # the whole basis of a mate
            if face.Orientation() == TopAbs_REVERSED:
                normal = (-normal[0], -normal[1], -normal[2])
            return Frame(PLANE, kernel.shape_centre(face), _unit(normal),
                         0.0, "planar face")

        if surface_type == GeomAbs_SurfaceType.GeomAbs_Cylinder:
            cylinder = surface.Cylinder()
            axis = cylinder.Axis()
            location, d = axis.Location(), axis.Direction()
            direction = _unit((d.X(), d.Y(), d.Z()))
            origin = _project_onto_axis(kernel.shape_centre(face),
                                        (location.X(), location.Y(),
                                         location.Z()), direction)
            return Frame(AXIS, origin, direction, cylinder.Radius(),
                         "cylindrical face")

        if surface_type == GeomAbs_SurfaceType.GeomAbs_Cone:
            cone = surface.Cone()
            axis = cone.Axis()
            location, d = axis.Location(), axis.Direction()
            direction = _unit((d.X(), d.Y(), d.Z()))
            origin = _project_onto_axis(kernel.shape_centre(face),
                                        (location.X(), location.Y(),
                                         location.Z()), direction)
            return Frame(AXIS, origin, direction, cone.RefRadius(),
                         "conical face")

        if surface_type == GeomAbs_SurfaceType.GeomAbs_Sphere:
            ball = surface.Sphere()
            centre = ball.Location()
            return Frame(POINT, (centre.X(), centre.Y(), centre.Z()),
                         (0.0, 0.0, 1.0), ball.Radius(), "round ball")
        return None

    if kind == TopAbs_EDGE:
        edge = TopoDS.Edge_s(shape)
        try:
            curve = BRepAdaptor_Curve(edge)
            curve_type = curve.GetType()
        except Exception:
            return None

        if curve_type == GeomAbs_CurveType.GeomAbs_Circle:
            circle = curve.Circle()
            location = circle.Location()
            d = circle.Axis().Direction()
            return Frame(CIRCLE, (location.X(), location.Y(), location.Z()),
                         _unit((d.X(), d.Y(), d.Z())), circle.Radius(),
                         "circular edge")

        if curve_type == GeomAbs_CurveType.GeomAbs_Line:
            line = curve.Line()
            location, d = line.Location(), line.Direction()
            direction = _unit((d.X(), d.Y(), d.Z()))
            origin = _project_onto_axis(kernel.shape_centre(edge),
                                        (location.X(), location.Y(),
                                         location.Z()), direction)
            return Frame(AXIS, origin, direction, 0.0, "straight edge")
        return None

    if kind == TopAbs_VERTEX:
        return Frame(POINT, kernel.shape_centre(shape), (0.0, 0.0, 1.0), 0.0,
                     "vertex")

    return None


def compatible(a: Frame, b: Frame, kind: str) -> bool:
    """Whether this pairing is one the solver knows how to drive."""
    if a is None or b is None:
        return False
    if kind in JOINTS:
        return kind == BALL or a.kind != POINT and b.kind != POINT
    if kind == INSERT:
        return a.axial and b.axial
    if kind in (ANGLE, PARALLEL):
        return a.kind != POINT and b.kind != POINT
    if kind == TANGENT:
        return ((a.axial and b.kind == PLANE) or (a.kind == PLANE and b.axial)
                or (a.axial and b.axial))
    # mate and flush cope with every combination except vertex-to-vertex
    # under flush, which has nothing to align
    if kind == FLUSH and (a.kind == POINT or b.kind == POINT):
        return False
    if kind == PERPENDICULAR:
        return a.kind != POINT and b.kind != POINT
    if kind == SYMMETRIC:
        return a.kind == b.kind or a.axial and b.axial
    if kind in (SLOT, UNIVERSAL):
        return a.axial and b.axial
    return True


def describe(kind: str, a: Frame, b: Frame) -> str:
    """One line saying what this constraint will actually do."""
    if not compatible(a, b, kind):
        return "%s does not apply to a %s and a %s." % (
            KIND_LABELS.get(kind, kind), a.label if a else "?",
            b.label if b else "?")
    if kind in JOINTS or kind in COMPOSED:
        return KIND_HINTS[kind]
    if kind == INSERT:
        return "Axes collinear, circles held apart by the offset."
    if kind == ANGLE:
        return "A fixed angle between the two directions."
    if kind == PARALLEL:
        return "The two directions held parallel; nothing else is fixed."
    if kind == TANGENT:
        return "The round face rolls against the other, touching."
    if a.axial and b.axial:
        return "Axes made collinear; the part can still slide along them."
    if a.kind == PLANE and b.kind == PLANE:
        return ("Faces turned towards each other." if kind == MATE
                else "Faces turned the same way.")
    return "%s between a %s and a %s." % (KIND_LABELS.get(kind, kind),
                                          a.label, b.label)


# --------------------------------------------------------------------------
# residuals
# --------------------------------------------------------------------------


@dataclass
class ResolvedConstraint:
    """A constraint with both its frames found, ready to be solved."""

    id: int = 0
    kind: str = MATE
    occ_a: int = 0
    occ_b: int = 0
    frame_a: Frame = field(default_factory=Frame)
    frame_b: Frame = field(default_factory=Frame)
    offset: float = 0.0
    flip: bool = False
    # an Angle measured one way round: the axis it turns about, in the
    # first component's own space
    about: Optional[Tuple[float, float, float]] = None
    # a joint's: how far apart its two points are held; whether its own
    # motion is free, between limits when it has them; and a direction
    # across the axis on each part, which a turn is measured between
    gap: float = 0.0
    loose: bool = False
    low: Optional[float] = None
    high: Optional[float] = None
    across: Optional[Tuple[Tuple[float, float, float],
                           Tuple[float, float, float]]] = None
    # the plane two things are symmetric about, in the assembly: it is on
    # something that does not move
    middle: Optional[Frame] = None


def _turn(c: ResolvedConstraint, rotation: np.ndarray,
          other: np.ndarray):
    """The axis a directed angle turns about, in world space; for a joint
    the two directions its turn is measured between."""
    if c.across is not None:
        return (rotation @ np.asarray(c.across[0], dtype=float),
                other @ np.asarray(c.across[1], dtype=float))
    if c.about is None:
        return None
    return rotation @ np.asarray(c.about, dtype=float)


def unlimited(c: ResolvedConstraint) -> ResolvedConstraint:
    """A joint without its limits: a stop it stands against takes no
    freedom away, it can still go back."""
    if c.low is None and c.high is None:
        return c
    return replace(c, low=None, high=None)


def turned_by(axis: np.ndarray, xa: np.ndarray, xb: np.ndarray) -> float:
    """How far xb is turned from xa round an axis, in radians."""
    u = xa - float(np.dot(xa, axis)) * axis
    v = xb - float(np.dot(xb, axis)) * axis
    return math.atan2(float(np.dot(_cross(u, v), axis)),
                      float(np.dot(u, v)))


def _past(value: float, c: ResolvedConstraint, turns: bool) -> float:
    """How far a free joint is past its limits: 0 between them."""
    low = -math.inf if c.low is None else c.low
    high = math.inf if c.high is None else c.high
    if turns:
        low, high = math.radians(low), math.radians(high)
        # a turn more or less is the same place: the one nearest them
        ends = [v for v in (low, high) if math.isfinite(v)]
        middle = sum(ends) / len(ends) if ends else 0.0
        value += 2 * math.pi * round((middle - value) / (2 * math.pi))
    return min(value - low, 0.0) + max(value - high, 0.0)


def _joint_rows(c: ResolvedConstraint, delta: np.ndarray, da: np.ndarray,
                db: np.ndarray, across) -> List[float]:
    """Residuals of a joint; see JOINTS."""
    if c.kind == BALL:
        return [float(v) for v in delta]
    out = [float(v) for v in (da - db if c.flip else da + db)]
    along = float(np.dot(delta, da))
    if c.kind == PLANAR:
        return out + [along - c.gap]
    out.extend(float(v) for v in (delta - along * da))
    limited = c.loose and (c.low is not None or c.high is not None)
    if c.kind in (RIGID, HINGE):
        out.append(along - c.gap)
    if c.kind != CYLINDER and across is not None:
        now = turned_by(da, *across)
        if c.kind == HINGE and c.loose:
            if limited:
                out.append(_past(now, c, True))
        else:
            off = now - (0.0 if c.kind == SLIDER
                         else math.radians(c.offset))
            out.append(math.atan2(math.sin(off), math.cos(off)))
    if c.kind in (SLIDER, CYLINDER):
        if not c.loose:
            out.append(along - c.offset)
        elif limited:
            out.append(_past(along, c, False))
    return out


def _held(value: float, c: ResolvedConstraint, turns: bool = False
          ) -> List[float]:
    """A distance held at the offset; or, for one that is free between its
    limits, how far past them it is."""
    if not c.loose:
        return [value - c.offset]
    if c.low is None and c.high is None:
        return []
    return [_past(value, c, turns)]


def _composed_rows(c: ResolvedConstraint, delta: np.ndarray, da: np.ndarray,
                   db: np.ndarray, across, oa: np.ndarray, ob: np.ndarray
                   ) -> List[float]:
    """Residuals of those in COMPOSED."""
    ka, kb = c.frame_a.kind, c.frame_b.kind
    if c.kind == PERPENDICULAR:
        # a face is known by its normal: an axis square to the face runs
        # along that
        if (ka == PLANE) != (kb == PLANE):
            return [float(v) for v in _cross(da, db)]
        return [float(np.dot(da, db))]
    if c.kind == UNIVERSAL:
        # the cross in the middle: one arm on each shaft, always square
        return [float(np.dot(*across))] if across is not None else []
    if c.kind == SLOT:
        out = [float(v) for v in _cross(da, db)]
        side = delta - float(np.dot(delta, da)) * da
        half = float(np.linalg.norm(across[0])) if across is not None else 0.0
        if half > 1e-9:
            along = across[0] / half
            t = float(np.dot(side, along))
            # its flip holds the pin at the middle of the slot
            side = side - along * (0.0 if c.flip
                                   else max(-half, min(half, t)))
        return out + [float(v) for v in side]
    if c.middle is None:
        return []
    n = np.asarray(c.middle.direction, dtype=float)
    m = np.asarray(c.middle.origin, dtype=float)
    seen = oa - 2.0 * float(np.dot(oa - m, n)) * n      # the first one's image
    way = da - 2.0 * float(np.dot(da, n)) * n
    if ka == POINT:
        return [float(v) for v in ob - seen]
    if ka == PLANE:
        out = [float(v) for v in (db + way if c.flip else db - way)]
        return out + [float(np.dot(ob - seen, way))]
    off = ob - seen
    return [float(v) for v in _cross(way, db)] + [
        float(v) for v in off - float(np.dot(off, way)) * way]


def _rows(c: ResolvedConstraint, oa: np.ndarray, da: np.ndarray,
          ob: np.ndarray, db: np.ndarray,
          about=None) -> List[float]:
    """Residuals for one constraint, given both frames in world space."""
    if c.kind in JOINTS:
        return _joint_rows(c, ob - oa, da, db, about)
    if c.kind in COMPOSED:
        return _composed_rows(c, ob - oa, da, db, about, oa, ob)
    ka, kb = c.frame_a.kind, c.frame_b.kind
    axis_a, axis_b = ka in AXIAL, kb in AXIAL
    ra, rb = c.frame_a.radius, c.frame_b.radius
    delta = ob - oa
    out: List[float] = []

    if c.kind == ANGLE:
        # one residual, one degree of freedom removed.  The angle itself
        # and not its cosine, which has no slope at 0 and 180 degrees: a
        # part starting there could not be turned off it
        cross, along = _cross(da, db), float(np.dot(da, db))
        if c.loose:
            turn = math.atan2(float(np.linalg.norm(cross)) if about is None
                              else float(np.dot(cross, about)), along)
            return _held(turn, c, True)
        want = math.radians(c.offset)
        if about is not None:
            # one way round, so 350 is not 10 and a full turn is a turn
            off = math.atan2(float(np.dot(cross, about)), along) - want
            out.append(math.atan2(math.sin(off), math.cos(off)))
            return out
        out.append(math.atan2(float(np.linalg.norm(cross)), along)
                   - math.acos(max(-1.0, min(1.0, math.cos(want)))))
        return out

    if c.kind == PARALLEL:
        # An Angle of zero says the same thing, but its residual has no
        # slope at zero, which is exactly where it is wanted, so the solver
        # crawls in.  Matching the directions themselves keeps a slope all
        # the way.  Two removed: a direction has two, the spin about it is
        # left free, and so is every slide.
        if ka == PLANE and kb == PLANE:
            out.extend(float(v) for v in (da + db if c.flip else da - db))
        else:
            # an axis has no front and back, so either way along it will do
            out.extend(float(v) for v in _cross(da, db))
        return out

    if c.kind == TANGENT:
        sign = -1.0 if c.flip else 1.0
        if axis_a and kb == PLANE:
            out.append(float(np.dot(da, db)))          # axis parallel to face
            out.append(float(np.dot(-delta, db)) - sign * (ra + c.offset))
            return out
        if ka == PLANE and axis_b:
            out.append(float(np.dot(db, da)))
            out.append(float(np.dot(delta, da)) - sign * (rb + c.offset))
            return out
        if axis_a and axis_b:
            out.extend(float(v) for v in _cross(da, db))
            perpendicular = delta - float(np.dot(delta, da)) * da
            out.append(float(np.linalg.norm(perpendicular))
                       - sign * (ra + rb + c.offset))
            return out
        # two flat faces cannot be tangent; treat it as a mate rather than
        # silently contributing nothing
        c = ResolvedConstraint(c.id, MATE, c.occ_a, c.occ_b, c.frame_a,
                               c.frame_b, c.offset, c.flip)

    if c.kind == INSERT and axis_a and axis_b:
        # Insert pins the direction as well as the line, because which way a
        # bolt goes into a hole is exactly what it is for
        out.extend(float(v) for v in (da - db if c.flip else da + db))
        out.extend(float(v) for v in
                   (delta - float(np.dot(delta, da)) * da))
        out.append(float(np.dot(delta, da)) - c.offset)
        return out

    aligned = (c.kind == FLUSH)

    if ka == PLANE and kb == PLANE:
        out.extend(float(v) for v in (da - db if aligned else da + db))
        out.extend(_held(float(np.dot(delta, da)), c))
        return out

    if axis_a and axis_b:
        # collinear axes.  The slide along them is deliberately left free:
        # that is what a concentric mate means, and pinning it would jam the
        # part to the middle of whatever cylinder was clicked.
        out.extend(float(v) for v in _cross(da, db))
        out.extend(float(v) for v in
                   (delta - float(np.dot(delta, da)) * da))
        return out

    if ka == PLANE and axis_b:
        out.append(float(np.dot(db, da)))              # axis parallel to face
        out.extend(_held(float(np.dot(delta, da)), c))
        return out

    if axis_a and kb == PLANE:
        out.append(float(np.dot(da, db)))
        out.extend(_held(float(np.dot(-delta, db)), c))
        return out

    if ka == POINT and kb == POINT:
        out.extend(float(v) for v in delta)
        return out

    if ka == POINT and kb == PLANE:
        out.extend(_held(float(np.dot(-delta, db)), c))
        return out

    if ka == PLANE and kb == POINT:
        out.extend(_held(float(np.dot(delta, da)), c))
        return out

    if ka == POINT and axis_b:
        out.extend(float(v) for v in
                   (-delta - float(np.dot(-delta, db)) * db))
        return out

    if axis_a and kb == POINT:
        out.extend(float(v) for v in
                   (delta - float(np.dot(delta, da)) * da))
        return out

    return out


# --------------------------------------------------------------------------
# the solve
# --------------------------------------------------------------------------


@dataclass
class SolveReport:
    ok: bool = True
    dof: int = 0
    free: int = 0
    unsatisfied: List[int] = field(default_factory=list)
    message: str = ""


def _span(prepared, current) -> float:
    """How far the constrained geometry starts apart, roughly.

    This is the distance scale of the problem: the furthest a free component
    might reasonably have to travel to satisfy what has been asked of it,
    together with any radius or offset that features in the answer.
    """
    reach = 0.0
    for c, ao, ad, bo, bd in prepared:
        pa, Ra = current[c.occ_a]
        pb, Rb = current[c.occ_b]
        reach = max(reach,
                    float(np.linalg.norm((Rb @ bo + pb) - (Ra @ ao + pa))),
                    abs(c.offset) if c.kind not in JOINTS or
                    unit_of(c.kind) == "mm" else 0.0, abs(c.gap),
                    c.frame_a.radius, c.frame_b.radius)
    return max(ANCHOR_MIN_SPAN, reach)


def solve(placements: Dict[int, Placement],
          constraints: Sequence[ResolvedConstraint],
          free: Sequence[int], max_iter: int = 60) -> SolveReport:
    """Move the free components until the constraints are satisfied.

    ``placements`` is updated in place.  Components not listed in ``free``
    are held exactly where they are - that is what grounding means.

    The free components fall into groups that no constraint joins, and
    each group is solved on its own.  A board with a hundred loose parts
    and one of them mated is a problem in six unknowns, not six hundred:
    solved as one, every offset tried took half a minute, and almost all
    of that was the solver working out that the other ninety nine did not
    need to move.  A component no constraint touches is not solved at all.
    """
    order = [oid for oid in free if oid in placements]
    live = [c for c in constraints
            if c.occ_a in placements and c.occ_b in placements]

    # which free components each constraint ties together; a grounded one
    # holds its partner still but joins nothing to anything
    parent = {oid: oid for oid in order}

    def root(oid: int) -> int:
        while parent[oid] != oid:
            parent[oid] = parent[parent[oid]]
            oid = parent[oid]
        return oid

    for c in live:
        if c.occ_a in parent and c.occ_b in parent:
            parent[root(c.occ_a)] = root(c.occ_b)

    groups: Dict[int, List[int]] = {}
    for oid in order:
        groups.setdefault(root(oid), []).append(oid)
    asked: Dict[int, List[ResolvedConstraint]] = {}
    for c in live:
        moving = c.occ_a if c.occ_a in parent else (
            c.occ_b if c.occ_b in parent else None)
        if moving is not None:
            asked.setdefault(root(moving), []).append(c)

    report = SolveReport(free=len(order))
    for key, members in groups.items():
        mine = asked.get(key, [])
        if not mine:
            report.dof += 6 * len(members)      # loose: nothing to solve
            continue
        part = _solve_group(placements, mine, members, max_iter)
        report.dof += part.dof
        report.ok = report.ok and part.ok
        report.unsatisfied.extend(part.unsatisfied)

    # constraints between two grounded components move nothing, but can
    # still be broken (with nothing free at all there is nothing to say,
    # as there never was)
    for c in live if order else ():
        if c.occ_a in parent or c.occ_b in parent:
            continue
        held = _unsatisfied(
            [(c, np.asarray(c.frame_a.origin, dtype=float),
              np.asarray(c.frame_a.direction, dtype=float),
              np.asarray(c.frame_b.origin, dtype=float),
              np.asarray(c.frame_b.direction, dtype=float))],
            {oid: (np.asarray(placements[oid].position, dtype=float),
                   placements[oid].matrix())
             for oid in (c.occ_a, c.occ_b)})
        if held:
            report.ok = False
            report.unsatisfied.extend(held)
    report.message = _describe_state(report, len(live))
    return report


# What each group came to, by everything that goes into it.  A change to a big
# assembly touches one group of it; the others stand exactly as they stood, and
# working each out again every time made the time grow with the square of the
# number of parts.
_KEPT: "OrderedDict[Any, Any]" = OrderedDict()
_KEPT_MOST = 8192


def _keep(key, value) -> None:
    _KEPT[key] = value
    _KEPT.move_to_end(key)
    while len(_KEPT) > _KEPT_MOST:
        _KEPT.popitem(last=False)


def _group_key(what: str, placements: Dict[int, Placement],
               constraints: Sequence[ResolvedConstraint],
               members: Sequence[int], *more) -> Tuple:
    def frame(f: Frame) -> Tuple:
        return (f.kind, tuple(f.origin), tuple(f.direction), f.radius)
    used = {i for c in constraints for i in (c.occ_a, c.occ_b)
            if i in placements}
    used.difference_update(members)
    return (what, more, tuple(members), tuple(
        (i, tuple(placements[i].position), tuple(placements[i].rotation))
        for i in list(members) + sorted(used)), tuple(
        (c.id, c.kind, c.occ_a, c.occ_b, frame(c.frame_a), frame(c.frame_b),
         c.offset, c.flip, None if c.about is None else tuple(c.about),
         c.gap, c.loose, c.low, c.high, c.across,
         None if c.middle is None else frame(c.middle))
        for c in constraints))


def _solve_group(placements: Dict[int, Placement],
                 constraints: Sequence[ResolvedConstraint],
                 free: Sequence[int], max_iter: int = 60) -> SolveReport:
    """Solve one group, or take the answer it had the last time it stood
    exactly like this."""
    members = [oid for oid in free if oid in placements]
    key = _group_key("solve", placements, constraints, members, max_iter)
    held = _KEPT.get(key)
    if held is None:
        report = _solve_group_now(placements, constraints, members, max_iter)
        held = (report.ok, report.dof, report.free,
                tuple(report.unsatisfied), report.message,
                tuple((tuple(placements[i].position),
                       tuple(placements[i].rotation)) for i in members))
        _keep(key, held)
        if report.ok:
            # and it stays where that put it
            _keep(_group_key("solve", placements, constraints, members,
                             max_iter), held)
        return report
    _KEPT.move_to_end(key)
    ok, dof, count, bad, message, stands = held
    for oid, (position, rotation) in zip(members, stands):
        placements[oid].position = list(position)
        placements[oid].rotation = list(rotation)
    return SolveReport(ok=ok, dof=dof, free=count, unsatisfied=list(bad),
                       message=message)


def _solve_group_now(placements: Dict[int, Placement],
                     constraints: Sequence[ResolvedConstraint],
                     free: Sequence[int], max_iter: int = 60
                     ) -> SolveReport:
    """Solve one group of free components that constraints tie together."""
    report = SolveReport()
    order = [oid for oid in free if oid in placements]
    report.free = len(order)

    live = [c for c in constraints
            if c.occ_a in placements and c.occ_b in placements]
    if not live or not order:
        report.dof = 6 * len(order)
        report.message = _describe_state(report, len(live))
        return report

    index = {oid: i for i, oid in enumerate(order)}
    fixed = {oid: (np.asarray(p.position, dtype=float), p.matrix())
             for oid, p in placements.items() if oid not in index}

    x0 = np.zeros(6 * len(order))
    for oid, i in index.items():
        p = placements[oid]
        x0[6 * i:6 * i + 3] = p.position
        x0[6 * i + 3:6 * i + 6] = p.rotation

    # frames are fixed in component space, so unpack them once
    prepared = [(c,
                 np.asarray(c.frame_a.origin, dtype=float),
                 np.asarray(c.frame_a.direction, dtype=float),
                 np.asarray(c.frame_b.origin, dtype=float),
                 np.asarray(c.frame_b.direction, dtype=float))
                for c in live]

    def state(x: np.ndarray) -> Dict[int, Tuple[np.ndarray, np.ndarray]]:
        out = dict(fixed)
        for oid, i in index.items():
            out[oid] = (x[6 * i:6 * i + 3],
                        rotation_matrix(x[6 * i + 3:6 * i + 6]))
        return out

    # Where it was last worked out whole: a slope asks about the same place
    # again and again with one part a hair aside, and only what holds that
    # part has anything new to say.  On a crane of sixteen parts that is
    # two joints out of nineteen.
    touching: Dict[int, List[int]] = {i: [] for i in range(len(order))}
    for k, row in enumerate(prepared):
        for oid in {row[0].occ_a, row[0].occ_b}:
            if oid in index:
                touching[index[oid]].append(k)
    last: Dict[str, Any] = {}

    def one(k: int, current) -> List[float]:
        c, ao, ad, bo, bd = prepared[k]
        pa, Ra = current[c.occ_a]
        pb, Rb = current[c.occ_b]
        return _rows(c, Ra @ ao + pa, Ra @ ad, Rb @ bo + pb, Rb @ bd,
                     _turn(c, Ra, Rb))

    def residuals(x: np.ndarray) -> np.ndarray:
        if last:
            moved = np.flatnonzero(
                (x != last["x"]).reshape(-1, 6).any(axis=1))
            if len(moved) == 0:
                return last["all"].copy()
            if len(moved) == 1:
                i = int(moved[0])
                current = dict(last["state"])
                current[order[i]] = (
                    x[6 * i:6 * i + 3],
                    rotation_matrix(x[6 * i + 3:6 * i + 6]))
                out, starts = last["all"].copy(), last["starts"]
                for k in touching[i]:
                    got = one(k, current)
                    if len(got) != starts[k + 1] - starts[k]:
                        break
                    out[starts[k]:starts[k + 1]] = got
                else:
                    return out
        x = x.copy()
        current = state(x)
        rows: List[float] = []
        starts = [0]
        for k in range(len(prepared)):
            rows.extend(one(k, current))
            starts.append(len(rows))
        whole = np.asarray(rows, dtype=float) if rows else np.zeros(0)
        last.update(x=x, state=current, all=whole, starts=starts)
        return whole.copy()

    span = _span(prepared, state(x0))
    weights = np.tile(
        np.array([ANCHOR_TRAVEL / span] * 3 + [ANCHOR_ROTATION] * 3),
        len(order))

    def anchored(x: np.ndarray) -> np.ndarray:
        base = residuals(x)
        return np.concatenate([base, (x - x0) * weights])

    if residuals(x0).size == 0:
        report.dof = 6 * len(order)
        report.message = _describe_state(report, len(live))
        return report

    # Position is in millimetres and rotation in radians, which are not
    # comparable amounts: on a 250 mm assembly a milliradian of tilt swings
    # a face a quarter of a millimetre, so the residuals are hundreds of
    # times more sensitive to the rotation unknowns than the position ones.
    # Damped least squares damps every unknown equally, so mixed units make
    # it hold back the sensitive directions hardest and stop with the part
    # hanging at an angle that happens to measure the right distance.
    # Solving in units where one unit of any unknown moves the geometry
    # about equally far puts them on the same terms.  The scale comes off
    # again before anything is written back.
    unit = np.tile(np.array([1.0, 1.0, 1.0, span, span, span]), len(order))

    def scaled(u: np.ndarray) -> np.ndarray:
        return residuals(u / unit)

    def scaled_anchored(u: np.ndarray) -> np.ndarray:
        return anchored(u / unit)

    def attempt(start: np.ndarray) -> np.ndarray:
        # Two passes, exactly as the sketch solver drags: the anchored pass
        # picks *which* solution to head for out of the many a loose
        # assembly allows, then the unanchored pass makes the real
        # constraints exact.
        u = lstsq.minimise(scaled_anchored, start * unit, max_iter)
        u = lstsq.minimise(scaled, u, max_iter)
        return u / unit

    def by_degrees() -> Optional[np.ndarray]:
        """There in small steps, each from where the last one ended: a
        cylinder told to be 50 mm longer carries a whole crane round, and
        taken in one leap the parts end up where no joint can bring them
        together again. What is off at the start is let go of a share at
        a time; a step that fails is halved."""
        off = residuals(x0)
        at, done, share = x0 * unit, 0.0, 0.25
        while done < 1.0:
            to = min(1.0, done + share)

            def partly(u: np.ndarray, left: float = 1.0 - to) -> np.ndarray:
                return scaled(u) - left * off
            found = lstsq.minimise(partly, at, max_iter // 2)
            if float(np.abs(partly(found)).max()) < SATISFIED:
                at, done, share = found, to, share * 1.5
                continue
            share /= 2.0
            if share < 0.03:
                return None
        return at / unit

    x = attempt(x0)
    worst = float(np.abs(residuals(x)).max())
    if worst >= SATISFIED and len(live) > 1 and len(
            _unsatisfied(prepared, state(x0))) == 1:
        # it was all in order but for one thing: a value just changed
        stepped = by_degrees()
        if stepped is not None:
            value = float(np.abs(residuals(stepped)).max())
            if value < worst:
                x, worst = stepped, value

    # Two faces pointing exactly away from each other are a stationary point
    # of the flush residual: turning the part either way improves it by the
    # same amount, so the gradient cancels and the solver sits on the spike
    # rather than falling off it.  Switching a mate to a flush lands there
    # every time, because a mate is precisely that arrangement.  Nudging the
    # free components off the symmetry and starting again gets past it, and
    # the nudge is applied to the original pose rather than the stuck one so
    # a failed attempt cannot drag the next one along with it.
    for nudge in ((NUDGE, 0.0, 0.0), (0.0, NUDGE, 0.0), (0.0, 0.0, NUDGE)):
        if worst < SATISFIED:
            break
        start = x0.copy()
        for i in range(len(order)):
            start[6 * i + 3:6 * i + 6] = compose(
                nudge, x0[6 * i + 3:6 * i + 6])
        candidate = attempt(start)
        value = float(np.abs(residuals(candidate)).max())
        if value < worst:
            x, worst = candidate, value

    final = residuals(x)
    report.ok = final.size == 0 or float(np.abs(final).max()) < SATISFIED

    for oid, i in index.items():
        placements[oid].position = [float(v) for v in x[6 * i:6 * i + 3]]
        placements[oid].rotation = list(shorten(x[6 * i + 3:6 * i + 6]))

    kept = prepared
    if any(c is not unlimited(c) for c in live):
        # what a joint's stop holds is not held: it goes back the other way
        prepared = [(unlimited(row[0]),) + row[1:] for row in kept]
        last.clear()
        final = residuals(x)
    J = lstsq.jacobian(residuals, x, final) if final.size else np.zeros((0, 0))
    prepared = kept
    last.clear()
    report.dof = lstsq.degrees_of_freedom(J, 6 * len(order))

    if not report.ok:
        report.unsatisfied = _unsatisfied(prepared, state(x))
    report.message = _describe_state(report, len(live))
    return report


def _unsatisfied(prepared, current) -> List[int]:
    """Which constraints are still fighting after a failed solve."""
    bad: List[int] = []
    for c, ao, ad, bo, bd in prepared:
        pa, Ra = current[c.occ_a]
        pb, Rb = current[c.occ_b]
        rows = _rows(c, Ra @ ao + pa, Ra @ ad, Rb @ bo + pb, Rb @ bd,
                     _turn(c, Ra, Rb))
        if rows and max(abs(v) for v in rows) > SATISFIED:
            bad.append(c.id)
    return bad


def _describe_state(report: SolveReport, count: int) -> str:
    if not report.ok:
        return "%d constraint(s) cannot be satisfied" % len(report.unsatisfied)
    if report.free == 0:
        return "All components grounded"
    if report.dof == 0:
        return "Fully constrained"
    return "%d constraint(s), %d DOF" % (count, report.dof)


# --------------------------------------------------------------------------
# what is left free, per component
# --------------------------------------------------------------------------


@dataclass
class Freedom:
    """How constrained each free component is, and which constraints add
    nothing.

    ``dof`` has one entry per free component: how many of its six motions
    (counting the motions it makes by being carried along by another free
    component) the constraints still allow. ``redundant`` lists constraints
    that could be taken away without freeing anything: they repeat what the
    others say (consistent, or the solve would have failed).
    """

    dof: Dict[int, int] = field(default_factory=dict)
    redundant: List[int] = field(default_factory=list)


def freedom(placements: Dict[int, Placement],
            constraints: Sequence[ResolvedConstraint],
            free: Sequence[int]) -> Freedom:
    """Work out the freedom of every free component from the Jacobian of
    the constraints at the placements as they stand (call it after a
    solve). The nullspace is the set of motions the constraints allow; a
    component's own freedom is the dimension of that space seen through
    its six unknowns.
    """
    out = Freedom()
    order = [oid for oid in free if oid in placements]
    live = [c for c in constraints
            if c.occ_a in placements and c.occ_b in placements]

    parent = {oid: oid for oid in order}

    def root(oid: int) -> int:
        while parent[oid] != oid:
            parent[oid] = parent[parent[oid]]
            oid = parent[oid]
        return oid

    for c in live:
        if c.occ_a in parent and c.occ_b in parent:
            parent[root(c.occ_a)] = root(c.occ_b)
    groups: Dict[int, List[int]] = {}
    for oid in order:
        groups.setdefault(root(oid), []).append(oid)
    asked: Dict[int, List[ResolvedConstraint]] = {}
    for c in live:
        moving = c.occ_a if c.occ_a in parent else (
            c.occ_b if c.occ_b in parent else None)
        if moving is not None:
            asked.setdefault(root(moving), []).append(c)

    for key, members in groups.items():
        mine = asked.get(key, [])
        if not mine:
            for oid in members:
                out.dof[oid] = 6
            continue
        look = _group_key("freedom", placements, mine, members)
        held = _KEPT.get(look)
        if held is None:
            own = Freedom()
            _group_freedom(placements, mine, members, own)
            held = (tuple(own.dof.items()), tuple(own.redundant))
            _keep(look, held)
        else:
            _KEPT.move_to_end(look)
        out.dof.update(held[0])
        out.redundant.extend(held[1])
    return out


def _group_freedom(placements: Dict[int, Placement],
                   constraints: Sequence[ResolvedConstraint],
                   members: Sequence[int], out: Freedom) -> None:
    index = {oid: i for i, oid in enumerate(members)}
    fixed = {oid: (np.asarray(p.position, dtype=float), p.matrix())
             for oid, p in placements.items() if oid not in index}
    constraints = [unlimited(c) for c in constraints]
    x = np.zeros(6 * len(members))
    for oid, i in index.items():
        x[6 * i:6 * i + 3] = placements[oid].position
        x[6 * i + 3:6 * i + 6] = placements[oid].rotation
    prepared = [(c,
                 np.asarray(c.frame_a.origin, dtype=float),
                 np.asarray(c.frame_a.direction, dtype=float),
                 np.asarray(c.frame_b.origin, dtype=float),
                 np.asarray(c.frame_b.direction, dtype=float))
                for c in constraints]
    spans: List[int] = []

    def residuals(v: np.ndarray) -> np.ndarray:
        current = dict(fixed)
        for oid, i in index.items():
            current[oid] = (v[6 * i:6 * i + 3],
                            rotation_matrix(v[6 * i + 3:6 * i + 6]))
        rows: List[float] = []
        spans.clear()
        for c, ao, ad, bo, bd in prepared:
            pa, Ra = current[c.occ_a]
            pb, Rb = current[c.occ_b]
            got = _rows(c, Ra @ ao + pa, Ra @ ad, Rb @ bo + pb, Rb @ bd,
                        _turn(c, Ra, Rb))
            spans.append(len(got))
            rows.extend(got)
        return np.asarray(rows, dtype=float) if rows else np.zeros(0)

    r0 = residuals(x)
    if r0.size == 0:
        for oid in members:
            out.dof[oid] = 6
        return
    counts = list(spans)
    J = lstsq.jacobian(residuals, x, r0)
    try:
        _u, s, vt = np.linalg.svd(J, full_matrices=True)
    except np.linalg.LinAlgError:
        for oid in members:
            out.dof[oid] = 6
        return
    rank = int(np.count_nonzero(s > float(s[0]) * 1e-6)) if s.size else 0
    null = vt[rank:].T                       # one column per free motion
    for oid, i in index.items():
        if null.shape[1] == 0:
            out.dof[oid] = 0
            continue
        block = null[6 * i:6 * i + 6, :]
        sv = np.linalg.svd(block, compute_uv=False)
        out.dof[oid] = int(np.count_nonzero(sv > 1e-4))

    # a constraint whose rows can go without the rank dropping adds nothing
    start = 0
    for c, n in zip(constraints, counts):
        keep = np.ones(J.shape[0], dtype=bool)
        keep[start:start + n] = False
        start += n
        rest = J[keep]
        if rest.size == 0:
            continue
        sr = np.linalg.svd(rest, compute_uv=False)
        r_without = int(np.count_nonzero(sr > float(s[0]) * 1e-6)) \
            if sr.size else 0
        if r_without == rank:
            out.redundant.append(c.id)
