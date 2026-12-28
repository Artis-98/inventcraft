"""What two components can be asked to do to each other: Inventor's own types
on its own two tabs, and on a third the few most used of SolidWorks'.

Most are a constraint or a joint the solver already has, said the way it is
thought of: Concentric is a mate of two round faces, Lock a rigid joint where
the two stand, Width a mate of two middles.  A file keeps the constraint, so
anything that knows the constraint can read it, and beside it the ``style``,
which is only what it was called when it was made.
"""

from __future__ import annotations

import math
from collections import OrderedDict
from dataclasses import replace
from typing import Any, List, NamedTuple, Optional, Sequence, Tuple

import numpy as np

from . import constraints3d as c3, kernel
from .constraints3d import Frame, frame_from_shape

NEAR = 1e-4

# the first two are Inventor's, with its names and in its order
INVENTOR, MOTION, ADVANCED = TABS = ("Assembly", "Motion", "Advanced")


class Style(NamedTuple):
    label: str
    hint: str
    icon: str
    tab: str
    # the constraint it makes; "" for one that ties two others together
    kind: str = ""


STYLES = OrderedDict((
    ("coincident", Style(
        "Mate", "Two faces, edges or points in the same place.",
        "c3d_constrain", INVENTOR, c3.MATE)),
    ("angle", Style(
        "Angle", "Two faces held at an angle, starting from the one they "
        "are at now.",
        "c3d_angle", INVENTOR, c3.ANGLE)),
    ("tangent", Style(
        "Tangent", "A round face touching a flat or round one.",
        "c3d_tangent", INVENTOR, c3.TANGENT)),
    ("insert", Style(
        "Insert", "A bolt in its hole: on one axis and seated, in one go.",
        "c3d_insert", INVENTOR, c3.INSERT)),
    ("symmetric", Style(
        "Symmetry", "Two faces kept the same distance either side of a "
        "plane.", "c3d_symmetric", INVENTOR, c3.SYMMETRIC)),
    ("profile", Style(
        "Profile Center", "Two faces centred on each other, their edges "
        "lined up.", "c3d_profile", ADVANCED, c3.RIGID)),
    ("width", Style(
        "Width", "A tab kept in the middle of a gap: two faces of one, then "
        "two of the other.", "c3d_width", ADVANCED, c3.MATE)),
    ("parallel", Style(
        "Parallel", "Two faces or axes kept parallel, free to slide apart.",
        "c3d_parallel", ADVANCED, c3.PARALLEL)),
    ("slot", Style(
        "Pin in Slot", "A pin kept in a slot, free to run along it.",
        "c3d_slot", ADVANCED, c3.SLOT)),
    ("gear", Style(
        "Rotation", "One part's turn makes the other turn: the opposite "
        "way as two gears do, or the same way as a belt does.",
        "c3d_motion", MOTION)),
    ("rack", Style(
        "Rotation-Translation", "One part's turn makes the other slide, as "
        "a pinion does its rack.",
        "c3d_rack", MOTION)),
    # and those of SPARE
    ("concentric", Style(
        "Concentric", "Two round faces on one axis, free to turn and slide.",
        "c3d_concentric", ADVANCED, c3.MATE)),
    ("distance", Style(
        "Distance", "Two faces held a set distance apart.",
        "c3d_distance", ADVANCED, c3.MATE)),
    ("perpendicular", Style(
        "Perpendicular", "Two faces or axes kept square to each other.",
        "c3d_perpendicular", ADVANCED, c3.PERPENDICULAR)),
    ("lock", Style(
        "Lock", "The two held just as they stand now.",
        "c3d_lock", ADVANCED, c3.RIGID)),
    ("hinge", Style(
        "Hinge", "Turns round one axis and does nothing else, like a door.",
        "c3d_hinge", ADVANCED, c3.HINGE)),
    ("belt", Style(
        "Belt", "One part's turn makes the other turn the same way.",
        "c3d_belt", MOTION)),
    ("limit_distance", Style(
        "Limit Distance", "Two faces free to move apart, between a least and "
        "a most.", "c3d_limit_distance", ADVANCED, c3.MATE)),
    ("limit_angle", Style(
        "Limit Angle", "Two faces free to turn, between a least and a most.",
        "c3d_limit_angle", ADVANCED, c3.ANGLE)),
    ("screw", Style(
        "Screw", "One part's turn makes the other advance by its lead.",
        "c3d_screw", MOTION)),
    ("cam", Style(
        "Cam", "One part's turn makes the other rise and fall.",
        "c3d_cam", MOTION)),
    ("universal", Style(
        "Universal Joint", "Two shafts at an angle that turn together.",
        "c3d_universal", ADVANCED, c3.UNIVERSAL)),
    ("linear", Style(
        "Linear Coupler", "One part's slide makes the other slide.",
        "c3d_coupler", MOTION)),
))

# those that are not offered.  Most are said another way: a Mate puts round
# faces on one axis and holds flat ones apart, an Angle holds them square, both
# take limits, a Rotation turned the other way is a belt, Rigid and Hinge are
# joints, and Motion has the screw and the cam.  The rest are seldom wanted.
# One already in a file keeps its name, and is shown while it is edited.
SPARE = ("concentric", "distance", "perpendicular", "lock", "hinge", "belt",
         "limit_distance", "limit_angle", "screw", "cam", "universal",
         "linear")

# those that tie two constraints already there (asmtools.MotionLink), and
# what each needs of its two parts: a turn or a slide
LINKS = {"linear": ("slide", "slide"), "gear": ("turn", "turn"),
         "belt": ("turn", "turn"), "rack": ("turn", "slide"),
         "screw": ("turn", "slide"), "cam": ("turn", "slide")}

LIMITED = ("limit_distance", "limit_angle")
# those that can be given limits
LIMITABLE = LIMITED + ("coincident", "distance", "angle", "hinge")
# those whose two faces can look at each other or the same way
ALIGNED = ("coincident", "distance", "limit_distance", "width", "parallel",
           "insert", "profile", "hinge")


def style_of(c) -> str:
    """The style of a constraint, worked out for one made without."""
    if c.style in STYLES:
        return c.style
    if c.kind in (c3.MATE, c3.FLUSH):
        return "coincident"
    if c.kind == c3.RIGID:
        return ""                       # a joint, with the joints' window
    return c.kind if c.kind in STYLES and c.kind not in c3.JOINTS else ""


def spaced(c) -> bool:
    """Whether a constraint is there to keep two faces apart."""
    if c.kind not in (c3.MATE, c3.FLUSH):
        return False
    if style_of(c) != "coincident":
        return style_of(c) in ("distance", "limit_distance")
    try:
        return bool(float(c.offset or 0) or c.low or c.high)
    except ValueError:
        return True                     # an expression


def summary(c) -> str:
    """One line for the tree; "" for one with no style."""
    if c.style not in STYLES:
        return ""
    label = STYLES[c.style].label
    if c.style in LIMITED or c.loose and (c.low or c.high) \
            and c.style in ("coincident", "distance", "angle"):
        low, high = c.low, c.high
        if c.kind == c3.ANGLE and c3.opening_said(c.offset) is not None:
            # how far open: the most between the ways they look is the least
            low, high = [t and (c3.opening(t) or c3.from_opening(t))
                         for t in (high, low)]
        return "%s  between %s and %s" % (label, low or "any", high or "any")
    if c.style == "distance" or c.style == "coincident" and spaced(c):
        return "%s  %s mm" % (label, c.offset or "0")
    if c.style == "angle":
        return "%s  %s deg" % (label, c3.opening_said(c.offset)
                               or c.offset or "0")
    return label


# ------------------------------------------------------------- what fits

def fits(style: str, a: Optional[Frame], b: Optional[Frame]) -> bool:
    """Whether a style can be made of these two picks."""
    if a is None or b is None:
        return False
    flat = a.kind == c3.PLANE, b.kind == c3.PLANE
    round_ = a.axial and a.radius > 0, b.axial and b.radius > 0
    if style in LINKS or style in ("lock", "coincident"):
        return True
    if style == "concentric":
        return a.axial and b.axial and any(round_)
    if style in ("distance", "limit_distance"):
        return any(flat)
    if style == "parallel":
        return all(flat) or a.axial and b.axial
    if style in ("angle", "limit_angle"):
        return a.kind != c3.POINT and b.kind != c3.POINT
    if style == "tangent":
        return c3.compatible(a, b, c3.TANGENT) and any(round_)
    if style == "profile":
        return all(f.kind in (c3.PLANE, c3.CIRCLE) for f in (a, b))
    if style == "width":
        return flat[0] and b.kind != c3.POINT
    if style == "slot":
        return a.kind != c3.POINT and b.axial \
            or b.kind != c3.POINT and a.axial
    return c3.compatible(a, b, STYLES[style].kind)


def likely(a: Frame, b: Frame) -> str:
    """What two picks most likely mean, before anybody says: one of the
    first tab's, where a Mate puts two round faces on one axis."""
    if fits("tangent", a, b) and not fits("concentric", a, b):
        return "tangent"
    return "coincident"


# ------------------------------------------------------- made of the picks

def between(a: Frame, b: Frame) -> Optional[Frame]:
    """The middle of two faces: the plane half way between two flat ones, or
    the axis half way between two round ones."""
    oa, ob = np.asarray(a.origin, float), np.asarray(b.origin, float)
    da, db = np.asarray(a.direction, float), np.asarray(b.direction, float)
    middle = tuple(float(v) for v in (oa + ob) / 2.0)
    if a.kind == b.kind == c3.PLANE:
        way = da - db if float(da @ db) < 0.0 else da + db
        size = float(np.linalg.norm(way))
        if size < 1e-6:
            return None
        return Frame(c3.PLANE, middle, tuple(float(v) for v in way / size),
                     0.0, "middle of two faces")
    if a.axial and b.axial:
        return Frame(c3.AXIS, middle, tuple(a.direction), a.radius,
                     "middle of a slot")
    return None


def middle_attachment(first, second):
    """Held between two picks on the same component."""
    from .assembly import Attachment
    frame = between(first.frame, second.frame)
    if frame is None:
        return None
    return Attachment(occurrence=first.occurrence, kind=first.kind, ref=None,
                      frame=frame, faces=[first, second])


def _placement(doc, attachment):
    held = doc.occurrence(attachment.occurrence)
    return held.placement if held is not None else c3.Placement()


def _inside(doc, attachment, vector) -> List[float]:
    """A direction in the assembly, in the space of what holds the pick."""
    return [float(v) for v in
            _placement(doc, attachment).matrix().T @ np.asarray(vector)]


def locked(doc, a, b) -> Tuple[Any, Any]:
    """Two ends that a rigid joint holds just as the parts stand: one point
    and one direction, said in the space of each."""
    from .assembly import Attachment
    if a.occurrence == 0 or b.occurrence == 0:
        # the assembly's own planes are held to by name
        here, there = (a, b) if a.occurrence == 0 else (b, a)
    else:
        here, there = a, b
    at = doc.world_frame(here)
    ends = []
    for end, way in ((here, 1.0), (there, -1.0)):
        if end.occurrence == 0:
            ends.append(end)
            continue
        where = _placement(doc, end)
        local = where.matrix().T @ (np.asarray(at.origin, float)
                                    - np.asarray(where.position, float))
        ends.append(Attachment(
            occurrence=end.occurrence, kind=end.kind, ref=None,
            frame=Frame(c3.PLANE, tuple(float(v) for v in local),
                        tuple(_inside(doc, end, way * np.asarray(
                            at.direction, float))), 0.0, end.frame.label)))
    return ends[0], ends[1]


def profile_frame(attachment, shape, frame):
    """A face's frame, set on the middle of its outline."""
    if frame is None or attachment.kind != "face" or attachment.ref is None:
        return frame
    try:
        face = attachment.ref.resolve(shape)
    except Exception:                                       # noqa: BLE001
        return frame
    return frame if face is None else replace(
        frame, origin=kernel.outline_centre(face))


def outward(doc, attachment) -> float:
    """1.0 when a round edge's frame looks out of the flat face it bounds,
    -1.0 when it looks into it, 0.0 when it bounds none: a circle's own
    axis runs whichever way it was drawn."""
    held = doc.occurrence(attachment.occurrence)
    if held is None or held.shape is None or attachment.ref is None \
            or attachment.kind != "edge":
        return 0.0
    try:
        edge = attachment.ref.resolve(held.shape)
    except Exception:                                       # noqa: BLE001
        return 0.0
    if edge is None:
        return 0.0
    for face in kernel.faces(held.shape):
        frame = frame_from_shape(face)
        if frame is None or frame.kind != c3.PLANE or not any(
                e.IsSame(edge) for e in kernel.edges(face)):
            continue
        along = float(np.dot(frame.direction, attachment.frame.direction))
        if abs(along) > 0.5:
            return 1.0 if along > 0 else -1.0
    return 0.0


def _edge_way(doc, attachment) -> Optional[np.ndarray]:
    """Which way the longest straight edge of a face runs, in its part."""
    held = doc.occurrence(attachment.occurrence)
    if held is None or held.shape is None or attachment.ref is None \
            or attachment.kind != "face":
        return None
    try:
        face = attachment.ref.resolve(held.shape)
    except Exception:                                       # noqa: BLE001
        return None
    best = None
    for edge in kernel.edges(face) if face is not None else ():
        frame = frame_from_shape(edge)
        if frame is None or frame.kind != c3.AXIS:
            continue
        size = kernel.edge_length(edge)
        if best is None or size > best[0] + 1e-6:
            best = (size, np.asarray(frame.direction, float))
    return None if best is None else best[1]


def line_up(doc, c) -> bool:
    """A profile's turn: the long edge of one face along an edge of the
    other, whichever quarter turn is nearest to how they stand.  False when
    they have no straight edges, and how they stand is kept."""
    ways = _edge_way(doc, c.a), _edge_way(doc, c.b)
    if ways[0] is None or ways[1] is None:
        return False
    a, b = doc.world_frame(c.a), doc.world_frame(c.b)
    na, nb = np.asarray(a.direction, float), np.asarray(b.direction, float)
    xa = _placement(doc, c.a).matrix() @ ways[0]
    xb = _placement(doc, c.b).matrix() @ ways[1]
    choices = [v for q in (xb, np.cross(nb, xb)) for v in (q, -q)]
    # as it will be seen once b has come round to face a
    want = na if c.flip else -na
    turn = _shortest(nb, want)
    best = max(choices, key=lambda v: float((turn @ v) @ xa))
    c.across = [_inside(doc, c.a, xa), _inside(doc, c.b, best)]
    return True


def _shortest(v: np.ndarray, want: np.ndarray) -> np.ndarray:
    """The shortest turn that brings one direction onto another."""
    cos = float(np.clip(v @ want, -1.0, 1.0))
    if cos < -1 + 1e-9:
        x = np.eye(3)[int(np.argmin(np.abs(v)))]
        x = x - float(x @ v) * v
        x /= np.linalg.norm(x)
        return 2.0 * np.outer(x, x) - np.eye(3)
    n = np.cross(v, want)
    k = np.array([[0, -n[2], n[1]], [n[2], 0, -n[0]], [-n[1], n[0], 0]])
    return np.eye(3) + k + k @ k / (1.0 + cos)


def cross_arms(doc, c) -> None:
    """A universal joint's two arms, square to each other as the shafts
    stand now, so that nothing turns when it is made."""
    a, b = doc.world_frame(c.a), doc.world_frame(c.b)
    da, db = np.asarray(a.direction, float), np.asarray(b.direction, float)
    x = np.cross(da, db)
    if np.linalg.norm(x) < 1e-6:                # in line: any will do
        x = np.eye(3)[int(np.argmin(np.abs(da)))]
        x = x - float(x @ da) * da
    x = x / np.linalg.norm(x)
    y = np.cross(db, x)
    c.across = [_inside(doc, c.a, x),
                _inside(doc, c.b, y / np.linalg.norm(y))]


def slot_of(doc, attachment):
    """The slot a picked face or edge belongs to, held by its two round
    ends; None when it is not part of one."""
    held = doc.occurrence(attachment.occurrence)
    if held is None or held.shape is None:
        return None
    pick = attachment.frame
    ends, sides = [], []
    for face in kernel.faces(held.shape):
        frame = frame_from_shape(face)
        if frame is None:
            continue
        if frame.kind == c3.AXIS and frame.radius > 0:
            ends.append((face, frame))
        elif frame.kind == c3.PLANE:
            sides.append(frame)
    best = None
    for i, (one, fa) in enumerate(ends):
        oa, axis = np.asarray(fa.origin), np.asarray(fa.direction)
        for two, fb in ends[i + 1:]:
            if abs(fa.radius - fb.radius) > NEAR or np.linalg.norm(
                    np.cross(axis, fb.direction)) > NEAR:
                continue
            run = np.asarray(fb.origin) - oa
            run = run - float(run @ axis) * axis
            size = float(np.linalg.norm(run))
            if size < NEAR:
                continue
            run = run / size
            # a flat side each way out, a radius from the line of centres
            mine = []
            for side in sides:
                n = np.asarray(side.direction)
                off = np.asarray(side.origin) - oa
                if abs(float(n @ run)) < NEAR and abs(float(n @ axis)) \
                        < NEAR and abs(abs(float(off @ n)) - fa.radius) \
                        < 1e-3 and 0.0 < float(off @ run) < size:
                    mine.append(side)
            if len({round(float((np.asarray(s.origin) - oa)
                                @ np.cross(axis, run)) > 0)
                    for s in mine}) < 2:
                continue
            if pick.kind == c3.PLANE:
                ours = any(math.dist(s.origin, pick.origin) < 1e-3
                           for s in mine)
            elif pick.kind == c3.AXIS and not pick.radius:
                # a straight edge of one of its sides
                at = np.asarray(pick.origin) - oa
                ours = np.linalg.norm(np.cross(pick.direction, run)) < NEAR \
                    and 0.0 < float(at @ run) < size and any(
                        abs(float((np.asarray(pick.origin) - s.origin)
                                  @ np.asarray(s.direction))) < 1e-3
                        for s in mine)
            else:
                ours = pick.axial and any(
                    np.linalg.norm(np.cross(np.asarray(pick.origin)
                                            - np.asarray(f.origin),
                                            axis)) < 1e-3
                    for f in (fa, fb))
            if ours and (best is None or size < best[0]):
                best = (size, one, two)
    if best is None:
        return None
    made = [doc.attach(held, "face", f) for f in best[1:]]
    return middle_attachment(*made) if all(made) else None


def measure_slot(doc, c) -> None:
    """How far a slot runs each way from its middle, as the part is now."""
    held = doc.occurrence(c.a.occurrence)
    if not c.a.faces or held is None or held.shape is None:
        return
    ends = [doc._frame_for(f, held.shape) for f in c.a.faces]
    axis = np.asarray(ends[0].direction, float)
    run = (np.asarray(ends[1].origin, float)
           - np.asarray(ends[0].origin, float)) / 2.0
    run = run - float(run @ axis) * axis
    c.across = [[float(v) for v in run]] * 2


def middle_of(doc, c) -> Tuple[Optional[Frame], str]:
    """The plane of a Symmetric, in the assembly, and what is wrong with it
    if something is."""
    held = doc.occurrence(c.middle.occurrence)
    if c.middle.occurrence and (held is None or held.suppressed):
        return None, "a component it uses is not here"
    if held is not None and not held.grounded:
        return None, ("the plane of symmetry has to be on a grounded "
                      "component or on the assembly's own origin")
    frame = doc.world_frame(c.middle)
    if frame is None or frame.kind != c3.PLANE:
        return None, "the plane of symmetry is gone"
    return frame, ""


def faces_alike(doc, c) -> bool:
    """Whether the second face of a Symmetric looks the way the first one's
    image does, rather than away from it."""
    frame, _why = middle_of(doc, c)
    a, b = doc.world_frame(c.a), doc.world_frame(c.b)
    if frame is None or a is None or b is None:
        return True
    n, da = np.asarray(frame.direction), np.asarray(a.direction)
    return float((da - 2.0 * float(da @ n) * n)
                 @ np.asarray(b.direction)) >= 0.0


def present_distance(doc, c) -> Optional[float]:
    """How far apart the two are now, measured as the solver does."""
    a, b = doc.world_frame(c.a), doc.world_frame(c.b)
    if a is None or b is None:
        return None
    gap = np.asarray(b.origin, float) - np.asarray(a.origin, float)
    if a.kind == c3.PLANE:
        return float(gap @ np.asarray(a.direction, float))
    if b.kind == c3.PLANE:
        return float(-gap @ np.asarray(b.direction, float))
    return None


# ----------------------------------------------------- one drives another

def moving(doc, occurrence_id: int, what: str):
    """The constraint that says how far a component has turned or slid:
    what a gear or a rack takes hold of.  None when it has none."""
    for c in reversed(doc.constraints):
        if c.suppressed or occurrence_id not in (c.a.occurrence,
                                                 c.b.occurrence):
            continue
        if what == "turn":
            if c.kind == c3.HINGE or c.kind == c3.ANGLE and c.about:
                return c
        elif c.kind in (c3.SLIDER, c3.CYLINDER) or (
                c.kind in (c3.MATE, c3.FLUSH) and c3.PLANE in (
                    c.a.frame.kind, c.b.frame.kind)
                and style_of(c) in ("distance", "limit_distance")):
            return c
    return None


def spin(doc, c, occurrence_id: int) -> np.ndarray:
    """The axis a component turns the right way round about when the value
    of its constraint grows."""
    if c.kind == c3.ANGLE:
        way = _placement(doc, c.a).matrix() @ np.asarray(c.about, float)
    else:
        way = np.asarray(doc.world_frame(c.a).direction, float)
    return way if c.b.occurrence == occurrence_id else -way


def ratio_of(doc, style: str, picks: Sequence[Any], ends: Sequence[Any]
             ) -> float:
    """What a link's ratio most likely is, from what was picked."""
    one, two = picks[0].frame, picks[1].frame
    if style in ("gear", "belt"):
        size = one.radius / two.radius if one.radius and two.radius else 1.0
        same = float(spin(doc, ends[0], picks[0].occurrence)
                     @ spin(doc, ends[1], picks[1].occurrence)) >= 0.0
        return size * (1.0 if same == (style == "belt") else -1.0)
    if style == "rack" and one.radius:
        return one.radius
    return 1.0 if style == "linear" else 10.0


def link(doc, style: str, driver, driven, ratio: str):
    """Tie two constraints together where they stand, so nothing jumps."""
    from . import asmtools, linked
    now = []
    for c in (driver, driven):
        # one already tied stands where its link has it, whole turns and all
        if c.loose and not linked.tied(doc, c):
            value = linked.measured(doc, c)
            if value is not None:
                c.offset = "%.9g" % value
        now.append(linked.told(doc, c))
    made = asmtools.add_motion(doc, style, driver.id, driven.id, ratio, "0")
    ahead = now[1] - made.value(now[0], doc_value(doc, ratio), 0.0)
    if abs(ahead) > 1e-9:
        made.offset = "%.6g" % ahead
    return made


def doc_value(doc, text: str) -> float:
    from .params import evaluate
    scope = dict(doc.component_values or {})
    scope.update(doc.params.scope())
    return float(evaluate(text or "0", scope))
