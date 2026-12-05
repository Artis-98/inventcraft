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
from dataclasses import dataclass, field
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


def marks_of(document) -> List[Mark]:
    """Every thread on a part, from its Thread features as last built."""
    out = []
    for f in getattr(document, "features", []):
        if getattr(f, "type_name", "") == "thread" and not f.suppressed:
            out += [Mark.from_list(m) for m in getattr(f, "marks", [])]
    return out


def marks_in_file(path: str) -> List[Mark]:
    """A part file's threads, read from it without building it."""
    from . import fileformat
    try:
        features = (fileformat.read(path).geometry or {}).get("features", [])
    except Exception:  # noqa: BLE001
        return []
    out = []
    for f in features:
        if isinstance(f, dict) and f.get("type") == "thread" \
                and not f.get("suppressed"):
            out += [Mark.from_list(m) for m in f.get("marks", [])]
    return out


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


def major_for(mark: Mark, diameter: float = 0.0) -> float:
    """The thread's nominal diameter: as given, else from the face: a
    shaft's own diameter, a tapped hole's drill grown to the thread over
    it."""
    if diameter > 0:
        return diameter
    if mark.internal:
        return 2.0 * mark.radius + 1.0825 * mark.pitch
    return 2.0 * mark.radius
