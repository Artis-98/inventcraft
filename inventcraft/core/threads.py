"""Threads, cosmetic as Inventor draws them: the part's solid is left as it
is, and the thread is a picture over the face it is on.

A thread is put on a round face, a shaft (external) or a hole (internal).
Its size is matched to the face: a 16 mm face is M16.  The size can be
changed, or set to Custom with any diameter, for tube that is not exactly
a standard size and has to be tapped anyway; the pitch and the hand (right
or left) are the user's to choose.

What a thread needs to be drawn is kept as marks: where its axis is, its
radius, from where to where along it, its pitch and hand, and whether it
is inside or out.  A part's Thread features write them when they build,
so an assembly can draw its parts' threads from their files without
building them.

The sizes are ISO 261's metric threads, coarse and fine, and ISO 228's
G (BSP) pipe threads, typed in from the standards.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field, replace
from typing import Any, Dict, List, Optional, Sequence, Tuple

METRIC = "ISO Metric"
PIPE = "G (BSP) Pipe"
CUSTOM = "Custom"

# ISO 261: nominal diameter, coarse pitch, the usual fine pitches
ISO_261 = [
    (1.6, 0.35, ()), (2, 0.4, (0.25,)), (2.5, 0.45, (0.35,)),
    (3, 0.5, (0.35,)), (4, 0.7, (0.5,)), (5, 0.8, (0.5,)),
    (6, 1.0, (0.75,)), (8, 1.25, (1.0, 0.75)), (10, 1.5, (1.25, 1.0)),
    (12, 1.75, (1.5, 1.25)), (14, 2.0, (1.5,)), (16, 2.0, (1.5,)),
    (18, 2.5, (2.0, 1.5)), (20, 2.5, (2.0, 1.5)), (22, 2.5, (2.0, 1.5)),
    (24, 3.0, (2.0, 1.5)), (27, 3.0, (2.0,)), (30, 3.5, (2.0,)),
    (33, 3.5, (2.0,)), (36, 4.0, (3.0,)), (39, 4.0, (3.0,)),
    (42, 4.5, (3.0,)), (45, 4.5, (3.0,)), (48, 5.0, (3.0,)),
    (52, 5.0, (4.0,)), (56, 5.5, (4.0,)), (60, 5.5, (4.0,)),
    (64, 6.0, (4.0,)),
]
# ISO 228-1: size, major diameter (mm), threads per inch
ISO_228 = [
    ("1/8", 9.728, 28), ("1/4", 13.157, 19), ("3/8", 16.662, 19),
    ("1/2", 20.955, 14), ("5/8", 22.911, 14), ("3/4", 26.441, 14),
    ("7/8", 30.201, 14), ("1", 33.249, 11), ("1-1/4", 41.910, 11),
    ("1-1/2", 47.803, 11), ("2", 59.614, 11), ("2-1/2", 75.184, 11),
    ("3", 87.884, 11), ("4", 113.030, 11),
]


@dataclass
class Size:
    standard: str
    designation: str          # M16, M16x1.5, G1/2, or Custom
    diameter: float           # nominal (major) diameter, mm
    pitch: float              # mm
    pitches: Tuple[float, ...] = ()


def sizes(standard: str) -> List[Size]:
    if standard == METRIC:
        return [Size(METRIC, "M%g" % d, float(d), p, (p,) + tuple(f))
                for d, p, f in ISO_261]
    if standard == PIPE:
        return [Size(PIPE, "G%s" % n, dia, round(25.4 / tpi, 4),
                     (round(25.4 / tpi, 4),)) for n, dia, tpi in ISO_228]
    return []


def designation(size: Size, pitch: float) -> str:
    """M16 with its coarse pitch, M16x1.5 with a fine one."""
    if size.standard == METRIC and size.pitches and \
            abs(pitch - size.pitches[0]) > 1e-6:
        return "%sx%g" % (size.designation, pitch)
    return size.designation


def match(diameter: float, standard: str = METRIC,
          tolerance: float = 0.03) -> Size:
    """The standard size a face of ``diameter`` takes: the nearest, or
    Custom at that diameter when none is within ``tolerance`` of it."""
    best = min(sizes(standard), key=lambda s: abs(s.diameter - diameter),
               default=None)
    if best is not None and abs(best.diameter - diameter) \
            <= tolerance * max(best.diameter, 1.0):
        return best
    return Size(CUSTOM, CUSTOM, float(diameter), default_pitch(diameter),
                (default_pitch(diameter),))


def default_pitch(diameter: float) -> float:
    """A custom diameter's pitch to start from: the coarse pitch of the
    metric size nearest it."""
    nearest = min(ISO_261, key=lambda row: abs(row[0] - diameter))
    return nearest[1]


# ---------------------------------------------------------------- marks

@dataclass
class Mark:
    """One thread as it is drawn, in the part's coordinates."""
    origin: Tuple[float, float, float]     # on the axis, where it starts
    axis: Tuple[float, float, float]       # unit, the way it runs
    radius: float                          # the face's radius
    length: float
    pitch: float
    internal: bool = False
    left_hand: bool = False

    def to_list(self) -> List[float]:
        return list(self.origin) + list(self.axis) + [
            self.radius, self.length, self.pitch,
            1.0 if self.internal else 0.0, 1.0 if self.left_hand else 0.0]

    @classmethod
    def from_list(cls, v: Sequence[float]) -> "Mark":
        return cls(tuple(v[0:3]), tuple(v[3:6]), v[6], v[7], v[8],
                   v[9] > 0.5, v[10] > 0.5)


def mark_for_face(face, start_offset: float = 0.0,
                  length: Optional[float] = None, pitch: float = 1.0,
                  left_hand: bool = False) -> Optional[Mark]:
    """The thread's mark on a cylindrical face: its axis, its radius,
    where it runs along the axis, inside or out; None for a face that is
    not a cylinder."""
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.GeomAbs import GeomAbs_SurfaceType
    from OCP.TopAbs import TopAbs_REVERSED
    from OCP.TopoDS import TopoDS
    f = TopoDS.Face_s(face)
    surf = BRepAdaptor_Surface(f)
    if surf.GetType() != GeomAbs_SurfaceType.GeomAbs_Cylinder:
        return None
    cyl = surf.Cylinder()
    ax = cyl.Axis()
    o, d = ax.Location(), ax.Direction()
    o = (o.X(), o.Y(), o.Z())
    d = (d.X(), d.Y(), d.Z())
    r = cyl.Radius()
    # how far along the axis the face reaches: its points' projections
    from OCP.BRepTools import BRepTools
    u0, u1, v0, v1 = BRepTools.UVBounds_s(f)
    ts = []
    for u in (u0, (u0 + u1) / 2.0, u1):
        for v in (v0, v1):
            p = surf.Value(u, v)
            ts.append(sum((c - oc) * dc for c, oc, dc in
                          zip((p.X(), p.Y(), p.Z()), o, d)))
    t0, t1 = min(ts), max(ts)
    # inside or out: the face's outward side points to the axis for a hole
    um, vm = (u0 + u1) / 2.0, (v0 + v1) / 2.0
    from OCP.gp import gp_Pnt, gp_Vec
    p, du, dv = gp_Pnt(), gp_Vec(), gp_Vec()
    surf.D1(um, vm, p, du, dv)
    n = du.Crossed(dv)
    if f.Orientation() == TopAbs_REVERSED:
        n.Reverse()
    t = sum((c - oc) * dc for c, oc, dc in zip((p.X(), p.Y(), p.Z()), o, d))
    on_axis = [oc + dc * t for oc, dc in zip(o, d)]
    radial = (p.X() - on_axis[0], p.Y() - on_axis[1], p.Z() - on_axis[2])
    internal = (n.X() * radial[0] + n.Y() * radial[1] + n.Z() * radial[2]) < 0
    span = t1 - t0
    start = t0 + max(0.0, min(start_offset, span))
    run = span - (start - t0) if length is None else \
        max(0.0, min(length, t1 - start))
    return Mark(tuple(oc + dc * start for oc, dc in zip(o, d)), d, r, run,
                pitch, internal, left_hand)


def helix(mark: Mark, per_turn: int = 18):
    """The mark drawn: a helix on the face, a hair off it so it is not
    lost in the surface, at the thread's pitch and hand; and a ring at
    each end."""
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakePolygon
    from OCP.gp import gp_Pnt
    d = mark.axis
    # two directions square to the axis
    a = (1.0, 0.0, 0.0) if abs(d[0]) < 0.9 else (0.0, 1.0, 0.0)
    u = _unit(_sub(a, _mul(d, _dot(a, d))))
    v = _cross(d, u)
    lift = max(0.02, mark.radius * 0.006)
    r = mark.radius - lift if mark.internal else mark.radius + lift
    turns = mark.length / mark.pitch if mark.pitch > 0 else 0.0
    steps = max(2, int(turns * per_turn))
    hand = -1.0 if mark.left_hand else 1.0
    poly = BRepBuilderAPI_MakePolygon()
    for k in range(steps + 1):
        t = k / steps
        ang = hand * 2 * math.pi * turns * t
        along = mark.length * t
        c, s = math.cos(ang), math.sin(ang)
        p = [mark.origin[i] + d[i] * along + r * (c * u[i] + s * v[i])
             for i in range(3)]
        poly.Add(gp_Pnt(*p))
    out = [poly.Wire()]
    for along in (0.0, mark.length):
        ring = BRepBuilderAPI_MakePolygon()
        for k in range(49):
            ang = 2 * math.pi * k / 48
            c, s = math.cos(ang), math.sin(ang)
            ring.Add(gp_Pnt(*[mark.origin[i] + d[i] * along
                              + r * (c * u[i] + s * v[i])
                              for i in range(3)]))
        out.append(ring.Wire())
    return out


def picture(marks: Sequence[Mark]):
    """Every thread as one thing to draw, None for none.  Threads alike
    are worked out once and put in their places: a plate can have
    hundreds."""
    from OCP.gp import gp_Ax3, gp_Dir, gp_Pnt, gp_Trsf
    from OCP.TopLoc import TopLoc_Location
    from . import kernel
    alike: Dict[Tuple, Any] = {}
    out = []
    for m in marks:
        key = (round(m.radius, 6), round(m.length, 6), m.pitch, m.internal,
               m.left_hand)
        if key not in alike:
            alike[key] = kernel.compound(helix(replace(
                m, origin=(0.0, 0.0, 0.0), axis=(0.0, 0.0, 1.0))))
        place = gp_Trsf()
        place.SetTransformation(gp_Ax3(gp_Pnt(*m.origin), gp_Dir(*m.axis)),
                                gp_Ax3())
        out.append(alike[key].Moved(TopLoc_Location(place)))
    return kernel.compound(out) if out else None


def _sub(a, b):
    return tuple(a[i] - b[i] for i in range(3))


def _mul(a, k):
    return tuple(c * k for c in a)


def _dot(a, b):
    return sum(a[i] * b[i] for i in range(3))


def _unit(a):
    n = math.sqrt(_dot(a, a)) or 1.0
    return tuple(c / n for c in a)


def _cross(a, b):
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2],
            a[0] * b[1] - a[1] * b[0])


# the features that carry threads: Thread, and a Hole that is tapped
_THREADED = ("thread", "hole")


def mark_for_bore(shape, base, drill, radius: float, pitch: float,
                  length: Optional[float] = None) -> Optional[Mark]:
    """The thread's mark in a drilled bore: the round face of ``radius``
    on the line through ``base`` along ``drill``, from where it starts;
    ``length`` None for all of it.  None when there is no such face."""
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.GeomAbs import GeomAbs_SurfaceType
    from OCP.TopoDS import TopoDS
    from . import kernel
    reach = []
    for face in kernel.faces(shape):
        surf = BRepAdaptor_Surface(TopoDS.Face_s(face))
        if surf.GetType() != GeomAbs_SurfaceType.GeomAbs_Cylinder:
            continue
        cyl = surf.Cylinder()
        if abs(cyl.Radius() - radius) > 1e-4:
            continue
        ax = cyl.Axis()
        d = ax.Direction().Coord()
        along = sum(a * b for a, b in zip(d, drill))
        if abs(along) < 0.99999:
            continue
        o = ax.Location().Coord()
        off = [a - b for a, b in zip(o, base)]
        t = sum(a * b for a, b in zip(off, drill))
        if sum((a - t * b) ** 2 for a, b in zip(off, drill)) > 1e-6:
            continue
        reach += [t + along * surf.FirstVParameter(),
                  t + along * surf.LastVParameter()]
    if not reach:
        return None
    start, span = min(reach), max(reach) - min(reach)
    return Mark(tuple(b + d * start for b, d in zip(base, drill)),
                tuple(drill), radius,
                span if length is None else min(length, span), pitch, True)


@dataclass
class Callout:
    """What a drawing says of one threaded bore: M8x1.25, and where it
    is.  ``mark`` None: only the bore's size is known."""
    text: str
    radius: float
    mark: Optional[Mark] = None

    def fits(self, on_axis, axis, radius: float) -> bool:
        """Whether a bore, by a point on its axis, is this one."""
        if abs(radius - self.radius) > 1e-3:
            return False
        if self.mark is None:
            return True
        d, o = self.mark.axis, self.mark.origin
        if abs(sum(a * b for a, b in zip(d, axis))) < 0.9999:
            return False
        off = [a - b for a, b in zip(on_axis, o)]
        t = sum(a * b for a, b in zip(off, d))
        return sum((a - t * b) ** 2 for a, b in zip(off, d)) < 1e-4


@dataclass
class Sink:
    """A countersink a Hole of the part makes, for its hole notes: told
    from a chamfer round a hole, which a drawing does not call out.  By
    its sizes, so a pattern's or a mirror's copies are known by it too."""
    bore: float             # the radius of the hole
    wide: float             # the radius at the face
    angle: float            # degrees, all of it

    def fits(self, *_bore) -> bool:
        """It is no thread."""
        return False


def sinks_of(document) -> List[Sink]:
    """The countersinks of a part's holes, one of each size."""
    out: List[Sink] = []
    scope = None
    for f in getattr(document, "features", None) or []:
        if f.suppressed or getattr(f, "type_name", "") != "hole" \
                or f.hole_type != "countersink":
            continue
        try:
            from .params import evaluate
            scope = document.parameter_scope() if scope is None else scope
            one = Sink(evaluate(f.diameter, scope) / 2.0,
                       evaluate(f.cb_diameter, scope) / 2.0,
                       evaluate(f.cs_angle, scope))
        except Exception:                               # noqa: BLE001
            continue
        if one not in out:
            out.append(one)
    return out


def called(designation: str, pitch: float, left_hand: bool = False) -> str:
    """A thread as a drawing calls it: M8x1.25, its pitch always given,
    as Inventor has it; G1/2 as it is; LH for a left hand one."""
    text = designation or "Thread"
    if text[:1] == "M" and "x" not in text and pitch > 0:
        text += "x%g" % pitch
    return text + (" LH" if left_hand else "")


def _copies(document, feature) -> List:
    """How a pattern or a mirror moves what it copies, each as something to
    do to a shape: worked out on the part as it stands, for a file does not
    keep it."""
    from . import kernel
    from .features import BuildContext
    ctx = BuildContext(document.parameter_scope())
    ctx.bodies = list(document.bodies)
    ctx.planes, ctx.axes = dict(document.planes), dict(document.axes)
    try:
        if feature.type_name == "mirror":
            plane = feature.mirror_plane(ctx)
            return [lambda shape: kernel.mirror(shape, plane)]
        return (feature._rect_placements(ctx)
                if feature.mode == "rectangular"
                else feature._circ_placements(ctx))[1:]
    except Exception:                                   # noqa: BLE001
        return []


def _sources(feature, of, so_far) -> List:
    """What a pattern or a mirror copies, of what each feature before it
    made (``of``) or of all there is when it copies bodies."""
    single = feature.scope == "features" if feature.type_name == "mirror" \
        else feature.of == "features"
    return [x for fid in feature.parents for x in of.get(fid, ())] \
        if single else list(so_far)


def _moved(m: Mark, move) -> Mark:
    """The mark of the copy: as long, the same thread, for a hole on the
    mirrored side is tapped with the same tap."""
    from . import kernel
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeEdge
    from OCP.gp import gp_Pnt
    line = move(BRepBuilderAPI_MakeEdge(gp_Pnt(*m.origin), gp_Pnt(
        *(o + a for o, a in zip(m.origin, m.axis)))).Edge())
    a, b = (kernel.vertex_point(v) for v in kernel.vertices(line))
    if line.Orientation().name == "TopAbs_REVERSED":
        a, b = b, a
    return replace(m, origin=tuple(a), axis=_unit(_sub(b, a)))


def callouts_of(document, by_size: bool = False) -> List[Callout]:
    """Every threaded bore of a part, for its hole notes.  ``by_size``
    for a flat pattern, whose holes are not where the folded part has
    them: a size then stands for its thread, when no other bore of the
    part has that size."""
    from . import holes
    out: List[Callout] = []
    plain = set()
    of: Dict[int, List[Callout]] = {}       # by the feature that made them
    for f in getattr(document, "features", None) or []:
        if f.suppressed:
            continue
        kind = getattr(f, "type_name", "")
        first = len(out)
        if kind in ("pattern", "mirror"):
            source = [c for c in _sources(f, of, out)
                      if c.mark is not None]
            if source and not getattr(f, "error", ""):
                out += [replace(c, mark=_moved(c.mark, move))
                        for move in _copies(document, f) for c in source]
        if kind == "thread":
            size = f.designation if f.designation != CUSTOM else \
                "M%g" % f.diameter
            for v in f.marks:
                m = Mark.from_list(v)
                if m.internal:
                    out.append(Callout(called(size, m.pitch, m.left_hand),
                                       m.radius, m))
        elif kind == "hole" and f.hole_type == "forming" and not f.error:
            # Locate the pilot and its copies like a tapped bore, but keep
            # this axis out of the part's drawn and saved thread marks.
            sketch = document.sketch(f.sketch_id)
            screw = holes.find(f.size)
            if sketch is None or screw is None:
                continue
            process = f.process
            if process == "auto":
                from .materials import library
                material = library().material(document.material)
                process = "machine" if getattr(material, "category", "") == "Metal" else "print"
            radius = holes.sized("forming", f.size, process=process)["diameter"] / 2
            for pid in f.centres(sketch):
                point = sketch.points[pid]
                axis = Mark(sketch.plane.to_3d(point.x, point.y),
                            sketch.plane.normal, radius, 0, 0, internal=True)
                out.append(Callout(screw.size + " thread forming", radius, axis))
        elif kind == "hole" and f.hole_type == "tapped":
            screw = holes.find(f.size)
            if screw is None:
                continue
            text = called(screw.size, match(screw.nominal).pitch)
            if f.marks:
                out += [Callout(text, m.radius, m)
                        for m in map(Mark.from_list, f.marks)]
            else:               # saved before holes kept their threads
                out.append(Callout(text, screw.tap / 2.0))
        elif kind == "hole":
            try:
                plain.add(round(float(f.diameter) / 2.0, 3))
            except ValueError:
                pass
        of[f.id] = out[first:]
    sinks = sinks_of(document)
    if not by_size:
        return out + sinks
    held: Dict[float, set] = {}
    for c in out:
        held.setdefault(round(c.radius, 3), set()).add(c.text)
    return [Callout(texts.pop(), radius) for radius, texts in held.items()
            if len(texts) == 1 and radius not in plain] + sinks


def named(mark: Mark) -> str:
    """The metric thread a mark in a bore is, M8x1.25: by its pitch and
    the size it was drilled, or cut, at.  "" when it is no metric one."""
    from .generators import NOMINAL, PITCH, TAP_DRILL
    size = 2.0 * mark.radius
    best = min(NOMINAL, key=lambda n: min(abs(TAP_DRILL[n] - size),
                                          abs(NOMINAL[n] - size))
               + abs(PITCH[n] - mark.pitch))
    if min(abs(NOMINAL[best] - size), abs(TAP_DRILL[best] - size),
           abs(NOMINAL[best] - mark.pitch - size)) > 0.25:
        return ""
    return called(best, mark.pitch, mark.left_hand)


def _round_faces(shape):
    """The cylinders of a shape, a row for each: the radius, a point on
    the axis, the axis, from where to where along it."""
    import numpy as np
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.GeomAbs import GeomAbs_SurfaceType
    from OCP.TopoDS import TopoDS
    from . import kernel
    out = []
    for face in kernel.faces(shape):
        surf = BRepAdaptor_Surface(TopoDS.Face_s(face))
        if surf.GetType() == GeomAbs_SurfaceType.GeomAbs_Cylinder:
            cyl = surf.Cylinder()
            out.append((cyl.Radius(),) + cyl.Axis().Location().Coord()
                       + cyl.Axis().Direction().Coord()
                       + (surf.FirstVParameter(), surf.LastVParameter()))
    return np.array(out, float).reshape(-1, 9)


def _reach(mark: Mark, rounds) -> Optional[Tuple[float, float]]:
    """From where to where, along the mark's axis from its origin, the
    round face under it goes; None when there is no face under it."""
    import numpy as np
    axis = np.array(mark.axis)
    along = rounds[:, 4:7] @ axis
    off = rounds[:, 1:4] - np.array(mark.origin)
    t = off @ axis
    side = off - t[:, None] * axis
    ends = np.sort(t[:, None] + along[:, None] * rounds[:, 7:9], axis=1)
    here = (abs(rounds[:, 0] - mark.radius) < 1e-4) \
        & (abs(along) > 0.99999) & ((side * side).sum(axis=1) < 1e-6) \
        & (np.minimum(ends[:, 1], mark.length)
           - np.maximum(ends[:, 0], 0.0) > 1e-4)
    if not here.any():
        return None
    return float(ends[here, 0].min()), float(ends[here, 1].max())


def copied_marks(document) -> List[Mark]:
    """The threads on the copies that patterns and mirrors made.  Only
    where the part has the round face: a copy that landed in the air, or
    was cut away since, has no thread.  A thread as long as its face is as
    long as the copy's, which can go through more or through less."""
    shape = getattr(document, "shape", None)
    features = list(getattr(document, "features", None) or [])
    if shape is None or not any(
            f.type_name in ("pattern", "mirror") for f in features) \
            or not any(getattr(f, "marks", None) for f in features):
        return []
    limit = getattr(document, "rollback_index", None)
    rounds = None
    every: List[Mark] = []
    copied: List[Mark] = []
    of: Dict[int, List[Mark]] = {}
    seen = set()

    def ends(m):
        a = [round(c, 3) + 0.0 for c in m.origin]
        b = [round(o + d * m.length, 3) + 0.0
             for o, d in zip(m.origin, m.axis)]
        return tuple(sorted((tuple(a), tuple(b)))) + (round(m.radius, 3),)

    for f in features[:limit]:
        if f.suppressed:
            continue
        mine: List[Mark] = []
        if f.type_name in _THREADED:
            mine = [Mark.from_list(m) for m in getattr(f, "marks", [])]
            seen.update(map(ends, mine))
        elif f.type_name in ("pattern", "mirror") and not f.error:
            source = _sources(f, of, every)
            moves = _copies(document, f) if source else []
            if moves and rounds is None:
                rounds = _round_faces(shape)
            for m in source if moves else ():
                there = _reach(m, rounds)
                whole = there is not None and there[0] > -1e-3 \
                    and there[1] < m.length + 1e-3
                for move in moves:
                    copy = _moved(m, move)
                    face = _reach(copy, rounds)
                    if face is None:
                        continue
                    low, high = face if whole else (
                        max(face[0], 0.0), min(face[1], copy.length))
                    copy = replace(copy, length=high - low, origin=tuple(
                        o + d * low for o, d in zip(copy.origin, copy.axis)))
                    if ends(copy) in seen:
                        continue        # turned or mirrored onto another
                    seen.add(ends(copy))
                    mine.append(copy)
            copied += mine
        of[f.id] = mine
        every += mine
    return copied


def marks_of(document) -> List[Mark]:
    """Every thread on a part, from its Thread and tapped Hole features
    as last built, and those on their copies."""
    out = []
    features = getattr(document, "features", None) or []
    for f in features[:getattr(document, "rollback_index", None)]:
        if getattr(f, "type_name", "") in _THREADED and not f.suppressed:
            out += [Mark.from_list(m) for m in getattr(f, "marks", [])]
    return out + copied_marks(document)


def written(document) -> Dict[str, List]:
    """The threads on copies, for the part's file: an assembly draws the
    threads of its parts from their files without building them."""
    try:
        copied = copied_marks(document)
    except Exception:                                   # noqa: BLE001
        copied = []                 # a picture never stops a save
    return {"copied_threads": [m.to_list() for m in copied]} \
        if copied else {}


def marks_in_file(path: str) -> List[Mark]:
    """A part file's threads, read from it without building it."""
    from . import fileformat
    try:
        geometry = fileformat.read(path).geometry or {}
        features = geometry.get("features", [])
    except Exception:  # noqa: BLE001
        return []
    out = []
    for f in features:
        if isinstance(f, dict) and f.get("type") in _THREADED \
                and not f.get("suppressed"):
            out += [Mark.from_list(m) for m in f.get("marks", [])]
    # a file from before 0.7.0 has none of these until it is saved again
    return out + [Mark.from_list(m)
                  for m in geometry.get("copied_threads") or []]


# ---------------------------------------------------------- modelled threads
#
# A thread you can print: the groove cut for real, a helical sweep of the
# space between the teeth.  "iso" is the 60 degree metric form; "printable"
# a 90 degree one, its flanks at 45 degrees so neither overhangs past what
# a printer bridges, and less deep, which is stronger in plastic.  The
# clearance widens the groove on both flanks and deepens it, so a printed
# bolt goes into a printed nut.

PROFILES = ("iso", "printable")


def groove(mark: Mark, major: float, profile: str = "iso",
           clearance: float = 0.0):
    """The groove's section, as (radius, along) points round it, measured
    from the mark's origin: inner radius first.  ``major`` is the thread's
    nominal diameter."""
    p = mark.pitch
    if profile == "printable":
        depth = 0.38 * p
        narrow = 0.10 * p
        wide = narrow + 2.0 * depth            # 45 degree flanks
    else:
        # the basic ISO form: 5/8 of the sharp V deep, a quarter pitch
        # flat at the root, an eighth at the crest
        depth = 0.625 * 0.8660254 * p
        narrow = 0.25 * p
        wide = narrow + 2.0 * depth * math.tan(math.radians(30.0))
    c = max(0.0, clearance)
    # a crest of at least a tenth of the pitch is always left between
    # turns: grooves that touch are a solid that cuts itself
    most = 0.9 * p
    if mark.internal:
        # the space between a nut's teeth: wide at the hole's wall, out
        # to the major diameter and a little past it for clearance
        r_out = major / 2.0 + c / 2.0
        r_in = min(mark.radius, r_out - depth) - 0.05
        inner_w, outer_w = min(wide + c, most), min(narrow + c, most)
    else:
        r_in = major / 2.0 - depth - c / 2.0
        r_out = max(mark.radius, major / 2.0) + 0.05
        inner_w, outer_w = min(narrow + c, most), min(wide + c, most)
    return [(r_in, -inner_w / 2.0), (r_out, -outer_w / 2.0),
            (r_out, outer_w / 2.0), (r_in, inner_w / 2.0)]


def modelled(mark: Mark, major: float, profile: str = "iso",
             clearance: float = 0.0, phase: float = 0.0):
    """The groove as a solid, swept round the mark's length: cut it from
    the part to make the thread.  ``phase`` (degrees) turns where the
    sweep starts without moving the groove: the same helix, its seam
    elsewhere, for when a cut is unsure of the first one."""
    from OCP.BRepBuilderAPI import (BRepBuilderAPI_MakeEdge,
                                    BRepBuilderAPI_MakePolygon,
                                    BRepBuilderAPI_MakeWire)
    from OCP.BRepLib import BRepLib
    from OCP.BRepOffsetAPI import BRepOffsetAPI_MakePipeShell
    from OCP.Geom import Geom_CylindricalSurface
    from OCP.Geom2d import Geom2d_Line
    from OCP.gp import gp_Ax3, gp_Dir, gp_Dir2d, gp_Pnt, gp_Pnt2d

    if mark.pitch <= 0 or mark.length <= 0:
        raise ValueError("a thread needs a pitch and a length")
    section = groove(mark, major, profile, clearance)
    o, d = mark.origin, _unit(mark.axis)
    side = _unit(_cross(d, (0.0, 0.0, 1.0)) if abs(d[2]) < 0.9
                 else _cross(d, (1.0, 0.0, 0.0)))
    hand = -1.0 if mark.left_hand else 1.0
    if phase:
        a = math.radians(phase)
        other = _cross(d, side)
        side = _unit(tuple(side[i] * math.cos(a) + other[i] * math.sin(a)
                           for i in range(3)))
    r_spine = section[0][0]
    # the groove runs from half a pitch before the start to half after
    # the end, so the thread is whole over the face; a turned start
    # rises with the helix, so the groove itself stays where it was
    z0 = -mark.pitch / 2.0 + hand * mark.pitch * (phase % 360.0) / 360.0
    z0 -= mark.pitch if phase else 0.0
    turns = (mark.length + mark.pitch) / mark.pitch + (1.0 if phase else 0.0)
    ax3 = gp_Ax3(gp_Pnt(*o), gp_Dir(*d), gp_Dir(*side))
    surface = Geom_CylindricalSurface(ax3, r_spine)
    line = Geom2d_Line(gp_Pnt2d(0.0, z0),
                       gp_Dir2d(hand * 2.0 * math.pi, mark.pitch))
    length = turns * math.hypot(2.0 * math.pi, mark.pitch)
    edge = BRepBuilderAPI_MakeEdge(line, surface, 0.0, length).Edge()
    BRepLib.BuildCurves3d_s(edge, 1e-6)
    # the spine as a curve in space only: an edge that still lies on its
    # cylinder hands the sweep's faces a surface the cut then cannot
    # intersect, and the cut takes everything or nothing
    from OCP.BRep import BRep_Tool
    from OCP.BRepAdaptor import BRepAdaptor_Curve
    span = BRepAdaptor_Curve(edge)
    curve = BRep_Tool.Curve_s(edge, span.FirstParameter(),
                              span.LastParameter())
    spine = BRepBuilderAPI_MakeWire(BRepBuilderAPI_MakeEdge(
        curve, span.FirstParameter(), span.LastParameter()).Edge()).Wire()

    poly = BRepBuilderAPI_MakePolygon()
    for r, z in section:
        z = z + z0
        poly.Add(gp_Pnt(*(o[i] + side[i] * r + d[i] * z for i in range(3))))
    poly.Close()
    sweep = BRepOffsetAPI_MakePipeShell(spine)
    sweep.SetMode(gp_Dir(*d))                # binormal along the axis
    sweep.Add(poly.Wire(), False, False)
    sweep.Build()
    if not sweep.IsDone():
        raise ValueError("the thread's sweep did not build")
    sweep.MakeSolid()
    from OCP.BRepLib import BRepLib as _Lib
    from OCP.TopoDS import TopoDS
    from OCP.TopAbs import TopAbs_SOLID
    from OCP.TopExp import TopExp_Explorer
    found = TopExp_Explorer(sweep.Shape(), TopAbs_SOLID)
    if not found.More():
        raise ValueError("the thread's sweep did not close")
    solid = TopoDS.Solid_s(found.Current())
    # a sweep closes its solid either way out; a cut wants it outward
    _Lib.OrientClosedSolid_s(solid)
    return solid


def cutter(mark: Mark, major: float, profile: str = "iso",
           clearance: float = 0.0, phase: float = 0.0):
    """What to cut from the part for a modelled thread on ``mark``.

    The groove is swept a pitch past both ends and then trimmed to the
    thread's own length by a plain cylinder: a cut straight across the
    part's own end edges leaves the boolean unsure which side is which,
    while ends flush with the part's faces it handles every time.  A
    thread that stops at a shoulder stops there cleanly too.
    """
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Common
    from . import kernel
    d = _unit(mark.axis)
    longer = Mark(tuple(mark.origin[i] - d[i] * mark.pitch for i in range(3)),
                  d, mark.radius, mark.length + 2.0 * mark.pitch,
                  mark.pitch, mark.internal, mark.left_hand)
    groove_solid = modelled(longer, major, profile, clearance, phase)
    reach = max(p[0] for p in groove(mark, major, profile, clearance)) + 1.0
    zone = kernel.cylinder(reach, mark.length, mark.origin, d)
    trim = BRepAlgoAPI_Common(groove_solid, zone)
    trim.Build()
    if not trim.IsDone():
        raise ValueError("the thread could not be trimmed to its length")
    return trim.Shape()


def groove_volume(mark: Mark, major: float, profile: str = "iso",
                  clearance: float = 0.0) -> float:
    """How much metal the thread takes off a plain face, from its section
    alone: what a cut is weighed against."""
    (r_in, a), (r_out, b) = groove(mark, major, profile, clearance)[:2]
    low, high = (max(r_in, mark.radius), r_out) if mark.internal \
        else (r_in, min(r_out, mark.radius))
    if high <= low or mark.pitch <= 0:
        return 0.0
    # the width runs straight from one radius to the other, so the
    # integral of width * 2 pi r is exact by Simpson's rule
    def ring(r):
        return -2.0 * (a + (b - a) * (r - r_in) / (r_out - r_in)) \
            * 2.0 * math.pi * r
    area = (high - low) / 6.0 * (ring(low) + 4.0 * ring((low + high) / 2.0)
                                 + ring(high))
    return area * mark.length / mark.pitch


def sleeve(mark: Mark, major: float, profile: str = "iso",
           clearance: float = 0.0):
    """(band, sleeve): the plain ring of the part the thread lies in, and
    the same ring threaded, to put in its place.

    The groove is cut in a ring longer than the thread, where its ends hang
    free, and the ring is then cut to length: the one order in which the
    kernel never has a helix ending on a face it has to cut."""
    from . import kernel
    section = groove(mark, major, profile, clearance)
    r_in, r_out = section[0][0], section[1][0]
    d, p = _unit(mark.axis), mark.pitch

    def rod(radius, more):
        at = tuple(mark.origin[i] - d[i] * more for i in range(3))
        return kernel.cylinder(radius, mark.length + 2.0 * more, at, d)
    if mark.internal:
        low, high = mark.radius, r_out + 0.3 * p
    else:
        low, high = max(r_in - 0.3 * p, 0.3 * r_in), mark.radius
    long = kernel.boolean(rod(high, 2.0 * p), rod(low, 2.0 * p), "cut")
    longer = Mark(tuple(mark.origin[i] - d[i] * p for i in range(3)), d,
                  mark.radius, mark.length + 2.0 * p, p, mark.internal,
                  mark.left_hand)
    cut = kernel.boolean(long, cutter(longer, major, profile, clearance),
                         "cut")
    return (kernel.boolean(rod(high, 0.0), rod(low, 0.0), "cut"),
            kernel.boolean(cut, rod(high + 5.0, 0.0), "intersect"))


def major_for(mark: Mark, diameter: float = 0.0) -> float:
    """The thread's nominal diameter: as given, else from the face: a
    shaft's own diameter, a tapped hole's drill grown to the thread over
    it."""
    if diameter > 0:
        return diameter
    if mark.internal:
        return 2.0 * mark.radius + 1.0825 * mark.pitch
    return 2.0 * mark.radius
