"""Design accelerators: parts worked out from what they must do, and the
hand checks an engineer would do on paper.

* ``bolted``: a bolted connection through a hole: the screw sized from the
  hole, long enough for what it clamps and what it threads into, with
  washers and a nut when it goes right through.  ``insert_fasteners``
  does every matching hole at once.
* ``bearing_life`` and ``choose_bearing``: a deep groove bearing's rating
  (estimated by ISO 281 from its size when no maker's figure is given),
  its life under load, and the smallest one on a shaft that lasts.
* ``Shaft``: a stepped shaft as a part, and its stress, deflection and
  safety factor on two bearings under loads and torque.
* ``spur_gear``, ``gear_pair``, ``pulley``, ``belt``, ``Spring``: the
  parts, with the numbers that go with them.
* hand checks: ``snap_fit``, ``beam``, ``bolt_shear``.
"""

from __future__ import annotations

import math
import os
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np

from .document import Document

# ----------------------------------------------------- metric screw data
#
# ISO 273 clearance holes (fine, normal, coarse), tap drills, and the
# tensile stress areas of ISO 898-1, by size.

SIZES = ["M2", "M2.5", "M3", "M4", "M5", "M6", "M8", "M10", "M12", "M14",
         "M16", "M20", "M24"]
NOMINAL = {"M2": 2.0, "M2.5": 2.5, "M3": 3.0, "M4": 4.0, "M5": 5.0,
           "M6": 6.0, "M8": 8.0, "M10": 10.0, "M12": 12.0, "M14": 14.0,
           "M16": 16.0, "M20": 20.0, "M24": 24.0}
CLEARANCE = {  # fine, normal, coarse
    "M2": (2.2, 2.4, 2.6), "M2.5": (2.7, 2.9, 3.1), "M3": (3.2, 3.4, 3.6),
    "M4": (4.3, 4.5, 4.8), "M5": (5.3, 5.5, 5.8), "M6": (6.4, 6.6, 7.0),
    "M8": (8.4, 9.0, 10.0), "M10": (10.5, 11.0, 12.0),
    "M12": (13.0, 13.5, 14.5), "M14": (15.0, 15.5, 16.5),
    "M16": (17.0, 17.5, 18.5), "M20": (21.0, 22.0, 24.0),
    "M24": (25.0, 26.0, 28.0)}
TAP_DRILL = {"M2": 1.6, "M2.5": 2.05, "M3": 2.5, "M4": 3.3, "M5": 4.2,
             "M6": 5.0, "M8": 6.8, "M10": 8.5, "M12": 10.2, "M14": 12.0,
             "M16": 14.0, "M20": 17.5, "M24": 21.0}
PITCH = {"M2": 0.4, "M2.5": 0.45, "M3": 0.5, "M4": 0.7, "M5": 0.8,
         "M6": 1.0, "M8": 1.25, "M10": 1.5, "M12": 1.75, "M14": 2.0,
         "M16": 2.0, "M20": 2.5, "M24": 3.0}
STRESS_AREA = {"M2": 2.07, "M2.5": 3.39, "M3": 5.03, "M4": 8.78,
               "M5": 14.2, "M6": 20.1, "M8": 36.6, "M10": 58.0,
               "M12": 84.3, "M14": 115.0, "M16": 157.0, "M20": 245.0,
               "M24": 353.0}
# property classes: (tensile Rm, yield Rp0.2), MPa
GRADES = {"4.6": (400.0, 240.0), "5.6": (500.0, 300.0),
          "8.8": (800.0, 640.0), "10.9": (1000.0, 900.0),
          "12.9": (1200.0, 1080.0), "A2-70": (700.0, 450.0),
          "A4-80": (800.0, 600.0)}


def size_for_hole(diameter: float) -> Tuple[Optional[str], str]:
    """The screw a hole is for: (size, "clearance" or "tapped")."""
    best, how, err = None, "", 1e9
    for size in SIZES:
        for c in CLEARANCE[size]:
            if abs(c - diameter) < err:
                best, how, err = size, "clearance", abs(c - diameter)
        t = TAP_DRILL[size]
        if abs(t - diameter) < err:
            best, how, err = size, "tapped", abs(t - diameter)
    if best is None or err > 0.35 * NOMINAL[best]:
        return None, ""
    return best, how


# ------------------------------------------------- 86, 90: bolted joints

SCREW_FAMILY = {"socket_head": "iso-4762", "hex_bolt": "iso-4017",
                "button": "iso-7380", "countersunk": "iso-10642"}
NUT_FAMILY = "iso-4032"
WASHER_FAMILY = "iso-7089"


@dataclass
class Joint:
    """A bolted connection worked out: what goes where and why."""
    size: str
    screw_family: str
    length: float
    grip: float
    threaded_in: str = ""           # the part it threads into, or ""
    engagement: float = 0.0
    washer_under_head: bool = True
    washer_under_nut: bool = False
    nut: bool = False
    stack: List[str] = field(default_factory=list)
    notes: List[str] = field(default_factory=list)
    placed: List[str] = field(default_factory=list)

    def lines(self) -> List[str]:
        out = ["%s x %g (%s), grip %.1f mm" % (
            self.size, self.length, self.screw_family, self.grip)]
        out.append("Through " + ", ".join(self.stack) if self.stack
                   else "Through nothing")
        if self.threaded_in:
            out.append("Threads %.1f mm into %s" % (self.engagement,
                                                   self.threaded_in))
        if self.nut:
            out.append("Nut%s underneath" % (" and washer"
                                              if self.washer_under_nut
                                              else ""))
        if self.washer_under_head:
            out.append("Washer under the head")
        return out + self.notes


def _family(fid: str):
    from . import standard_parts as sp
    try:
        return sp.family(fid)
    except Exception:                                   # noqa: BLE001
        return None


def _stack(doc, occ_id: int, port_name: str):
    """From the hole a screw goes in at, the parts it runs through:
    [(occurrence, entry distance, exit distance, hole diameter)] along
    the axis, the axis' origin and direction."""
    from . import asmtools
    occ = doc.occurrence(occ_id)
    if occ is None:
        raise ValueError("no component %s" % occ_id)
    mouth = next((p for p in asmtools.ports_of(doc, occ)
                  if p.name == port_name), None)
    if mouth is None:
        raise ValueError("%s has no port %s" % (occ.label, port_name))
    if mouth.kind != "bore":
        raise ValueError("%s is not the mouth of a hole" % port_name)
    w = asmtools.world(occ, mouth)
    origin = np.asarray(w.origin, float)
    axis = -np.asarray(w.direction, float)      # into the part
    found = []
    for o in doc.active():
        if o.shape is None:
            continue
        along = []
        for p in asmtools.ports_of(doc, o):
            if p.kind != "bore":
                continue
            q = asmtools.world(o, p)
            rel = np.asarray(q.origin) - origin
            off = rel - np.dot(rel, axis) * axis
            if np.linalg.norm(off) > 0.05 or abs(abs(float(np.dot(
                    q.direction, axis))) - 1.0) > 1e-4:
                continue
            along.append((float(np.dot(rel, axis)), q.diameter))
        if len(along) >= 2:
            along.sort()
            found.append((o, along[0][0], along[-1][0],
                          min(d for _t, d in along)))
        elif len(along) == 1 and along[0][0] > -1e-6:
            # a blind hole: its mouth only; its depth from the part
            from . import kernel
            depth = kernel.ray_hits(o.placed(), tuple(origin + axis * (
                along[0][0] + 1e-3)), tuple(axis))
            far = along[0][0] + (depth[0] if depth else 0.0)
            found.append((o, along[0][0], far, along[0][1]))
    found = [f for f in found if f[2] > -1e-6]
    found.sort(key=lambda f: f[1])
    return found, origin, axis


def _ended(stack, origin, axis, end_at):
    """The stack a connection clamps when it is to end at a face: the
    parts before that face, the last cut off at it."""
    if end_at is None:
        return stack
    t = float(np.dot(np.asarray(end_at, float) - origin, axis))
    return [(o, a, min(b, t), dia) for o, a, b, dia in stack
            if a < t - 1e-3]


def plan_bolted(doc, occ_id: int, port_name: str, kind: str = "socket_head",
                size: str = "", washers: bool = True,
                engagement: float = 0.0, end_at=None) -> Joint:
    """Work out a bolted connection at a hole, without placing anything.
    ``end_at`` a point on the face it is to end at, where the nut goes:
    the parts past it are not clamped."""
    from .asmcheck import _engagement_for, part_info, _path
    stack, origin, axis = _stack(doc, occ_id, port_name)
    stack = _ended(stack, origin, axis, end_at)
    if not stack:
        raise ValueError("no hole there")
    entry = stack[0]
    if not size:
        size, how = size_for_hole(entry[3])
        if size is None:
            raise ValueError("a %.2f mm hole is for no metric screw"
                             % entry[3])
        if how == "tapped":
            raise ValueError("the hole at the mouth is tapped: a screw "
                             "goes in from the other side")
    fid = SCREW_FAMILY.get(kind, kind)
    fam = _family(fid)
    if fam is None:
        raise ValueError("no screw family %s" % kind)
    d = NOMINAL[size]
    joint = Joint(size, fid, 0.0, 0.0)
    clamped_end = entry[1]
    threaded = None
    for o, a, b, dia in stack:
        if dia < d - 1e-3:
            threaded = (o, a, b, dia)
            break
        joint.stack.append(o.label)
        clamped_end = b
    joint.grip = clamped_end - entry[1]
    washer = _family(WASHER_FAMILY)
    wh = washer.row(size)["h"] if washer and size in washer.sizes() else 0.0
    joint.washer_under_head = washers and kind != "countersunk" and wh > 0
    under = wh if joint.washer_under_head else 0.0
    if threaded is not None:
        o, a, b, _dia = threaded
        info = part_info(_path(doc, o))
        need = engagement or _engagement_for(info.get("material", "")) * d
        depth = b - a
        if depth + 1e-6 < need:
            joint.notes.append("The tapped hole in %s is %.1f deep, under "
                               "the %.1f its material wants" % (
                                   o.label, depth, need))
        joint.threaded_in = o.label
        want = under + (a - entry[1]) + min(need, depth)
        # the longest standard one that does not bottom out
        limit = under + (b - entry[1]) - 0.5
        lengths = [L for L in fam.lengths_for(size) if L <= limit + 1e-6]
        fits = [L for L in lengths if L >= want - 1e-6]
        if fits:
            joint.length = min(fits)
        elif lengths:
            joint.length = max(lengths)
            joint.notes.append("No standard length reaches %.1f mm of "
                               "thread without bottoming" % need)
        else:
            joint.length = min(fam.lengths_for(size) or [want])
            joint.notes.append("Even the shortest bottoms in the hole")
        joint.engagement = joint.length - under - (a - entry[1])
    else:
        nut = _family(NUT_FAMILY)
        nh = nut.row(size)["m"] if nut and size in nut.sizes() else 0.8 * d
        joint.nut = True
        joint.washer_under_nut = washers and wh > 0
        want = under + joint.grip + (wh if joint.washer_under_nut else 0.0) \
            + nh + 2.0 * PITCH[size]
        fits = [L for L in fam.lengths_for(size) if L >= want - 1e-6]
        if not fits:
            raise ValueError("no standard %s is %.1f mm long" % (size, want))
        joint.length = min(fits)
    return joint


class NotSaved(ValueError):
    """The assembly has no folder yet for the parts made for it."""


def _library_folder(doc) -> str:
    """Where parts made for an assembly go: a Library folder beside it.
    An assembly never saved has no beside, and the working folder (the
    program's own, as like as not) is no place for them: it says so."""
    base = doc.base_dir or (os.path.dirname(doc.path) if getattr(
        doc, "path", "") else "")
    if not base:
        raise NotSaved("save the assembly first: the parts made for it "
                       "go in a Library folder beside it")
    return os.path.join(base, "Library")


def bolted(doc, occ_id: int, port_name: str, kind: str = "socket_head",
           size: str = "", washers: bool = True,
           engagement: float = 0.0, end_at=None) -> Joint:
    """A bolted connection at a hole, placed and constrained: a washer on
    the mouth, the screw on the washer, and a washer and nut on the far
    side when it goes right through."""
    from . import asmtools
    from . import standard_parts as sp
    joint = plan_bolted(doc, occ_id, port_name, kind, size, washers,
                        engagement, end_at)
    folder = _library_folder(doc)
    stack, origin, axis = _stack(doc, occ_id, port_name)
    stack = _ended(stack, origin, axis, end_at)
    target, target_port = occ_id, port_name

    def place(fid: str, length: float = 0.0):
        path = sp.write_part(sp.spec(fid, joint.size, length), folder)
        o = doc.place(path)
        doc.rebuild_occurrence(o) if hasattr(doc, "rebuild_occurrence") \
            else None
        if o.shape is None:
            doc.rebuild()
        joint.placed.append(o.label)
        return o

    def ports(o):
        return asmtools.ports_of(doc, o)

    def facing(o, kind_: str, sign: float, root: Optional[bool] = None):
        """o's port of a kind facing +Z (sign 1) or -Z (sign -1) in its
        own part, the largest bore first is not wanted: the screw's."""
        d = NOMINAL[joint.size]
        best = None
        for p in ports(o):
            if p.kind != kind_ or p.direction[2] * sign < 0.5:
                continue
            if root is not None and p.root != root:
                continue
            score = abs(p.diameter - d)
            if best is None or score < best[0]:
                best = (score, p.name)
        return best[1] if best else None

    if joint.washer_under_head:
        w = place(WASHER_FAMILY)
        asmtools.connect(doc, w.id, facing(w, "bore", -1.0), target,
                         target_port)
        target, target_port = w.id, facing(w, "bore", 1.0)
    s = place(joint.screw_family, joint.length)
    asmtools.connect(doc, s.id, facing(s, "shaft", -1.0, root=True)
                     or facing(s, "shaft", -1.0), target, target_port)
    if joint.nut:
        last = next(o for o, _a, _b, _d in stack if o.label == joint.stack[-1])
        exit_port = None
        for p in asmtools.ports_of(doc, last):
            q = asmtools.world(last, p)
            if p.kind == "bore" and float(np.dot(q.direction, axis)) > 0.99:
                rel = np.asarray(q.origin) - origin
                if np.linalg.norm(rel - np.dot(rel, axis) * axis) < 0.05:
                    exit_port = p.name
        if exit_port is None:
            joint.notes.append("No hole mouth on the far side of %s for "
                               "the nut" % last.label)
        else:
            target, target_port = last.id, exit_port
            if joint.washer_under_nut:
                w2 = place(WASHER_FAMILY)
                asmtools.connect(doc, w2.id, facing(w2, "bore", -1.0),
                                 target, target_port)
                target, target_port = w2.id, facing(w2, "bore", 1.0)
            n = place(NUT_FAMILY)
            asmtools.connect(doc, n.id, facing(n, "bore", -1.0), target,
                             target_port)
    doc.rebuild()
    return joint


def insert_fasteners(doc, occ_id: int, port_name: str,
                     kind: str = "socket_head", size: str = "",
                     washers: bool = True, end_at=None) -> List[Joint]:
    """Insert Fasteners: a bolted connection in the hole picked and in
    every other hole like it on that part, facing the same way.
    ``end_at`` as in ``plan_bolted``, for all of them."""
    from . import asmtools
    occ = doc.occurrence(occ_id)
    first = next((p for p in asmtools.ports_of(doc, occ)
                  if p.name == port_name), None)
    if first is None:
        raise ValueError("%s has no port %s" % (occ.label, port_name))
    used = set(asmtools.used_ports(doc).get(occ_id, set()))
    same = [p for p in asmtools.ports_of(doc, occ)
            if p.kind == first.kind and abs(p.diameter - first.diameter)
            < 1e-3 and np.dot(p.direction, first.direction) > 0.999
            and (p.name == port_name or p.name not in used)]
    out = []
    for p in same:
        out.append(bolted(doc, occ_id, p.name, kind, size, washers,
                          end_at=end_at))
    return out


# ------------------------------------------------------ 87: bearings

# ISO 281 table 2, single row radial ball bearings: fc by Dw cos(a) / Dpw
_FC = [(0.05, 46.7), (0.06, 49.1), (0.07, 51.1), (0.08, 52.8),
       (0.09, 54.3), (0.10, 55.5), (0.12, 57.5), (0.14, 58.8),
       (0.16, 59.6), (0.18, 59.9), (0.20, 59.9), (0.22, 59.6),
       (0.24, 59.0), (0.26, 58.2), (0.28, 57.1), (0.30, 56.0)]


def rating_estimate(bore: float, outside: float,
                    width: float = 0.0) -> Tuple[float, Dict]:
    """A deep groove ball bearing's basic dynamic load rating C (N),
    estimated by ISO 281 from its size, with the ball size and count a
    bearing of that section usually has. Within about 10% of makers'
    catalogues; a maker's own figure is always better."""
    dw = 0.29 * (outside - bore)
    if width > 0:
        # a thin series (16xxx, 68xx) has smaller balls: they must fit
        # its width, and more of them go round
        dw = min(dw, 0.62 * width)
    dpw = (outside + bore) / 2.0
    z = max(5, int(round(0.6 * math.pi * dpw / dw)))
    gamma = dw / dpw
    fc = float(np.interp(gamma, [g for g, _f in _FC], [f for _g, f in _FC]))
    bm = 1.3
    if dw <= 25.4:
        c = bm * fc * z ** (2.0 / 3.0) * dw ** 1.8
    else:
        c = bm * fc * z ** (2.0 / 3.0) * 3.647 * dw ** 1.4
    return c, {"ball": dw, "balls": z, "pitch_diameter": dpw, "fc": fc}


def equivalent_load(radial: float, axial: float = 0.0) -> float:
    """A deep groove bearing's equivalent load: the radial load, or with
    a larger axial share 0.56 Fr + 1.6 Fa (the middle of ISO 281's
    range; a light axial load counts for nothing)."""
    if radial <= 0 and axial <= 0:
        return 0.0
    if axial <= 0.3 * max(radial, 1e-9):
        return radial
    return 0.56 * radial + 1.6 * axial


@dataclass
class BearingLife:
    name: str
    bore: float
    outside: float
    width: float
    rating: float                   # C, N
    rating_estimated: bool
    load: float                     # P, N
    rpm: float
    revolutions: float              # L10, millions
    hours: float
    reliability: float = 90.0
    seat: Dict[str, float] = field(default_factory=dict)

    def lines(self) -> List[str]:
        out = ["%s  %g x %g x %g" % (self.name, self.bore, self.outside,
                                     self.width),
               "C %.0f N%s" % (self.rating, " (estimated from its size, "
                               "ISO 281)" if self.rating_estimated else ""),
               "Equivalent load %.0f N at %g rpm" % (self.load, self.rpm)]
        if self.load > 0:
            out.append("L10 life %.4g million turns, %s" % (
                self.revolutions, _hours(self.hours)))
        if self.seat:
            out.append("Shaft shoulder to %.1f mm, housing shoulder to "
                       "%.1f mm" % (self.seat["inner_land"],
                                    self.seat["outer_land"]))
        return out

    def to_dict(self) -> Dict[str, Any]:
        return dict(self.__dict__)


def _hours(h: float) -> str:
    if h >= 1e6:
        return "over a million hours"
    if h >= 8760:
        return "%.0f hours (%.1f years running)" % (h, h / 8760.0)
    return "%.0f hours" % h


def bearing_life(name: str, radial: float, axial: float = 0.0,
                 rpm: float = 100.0, rating: float = 0.0,
                 reliability: float = 90.0) -> BearingLife:
    """A bearing's L10 life (or at a higher ``reliability``, ISO 281's
    a1) under a load."""
    from . import bearings
    b = bearings.find(name)
    if b is None:
        raise ValueError("no bearing %s" % name)
    estimated = not rating
    if not rating:
        rating, _info = rating_estimate(b.bore, b.outside, b.width)
    p = equivalent_load(radial, axial)
    a1 = {90.0: 1.0, 95.0: 0.64, 96.0: 0.55, 97.0: 0.47, 98.0: 0.37,
          99.0: 0.25}.get(float(reliability), 1.0)
    revs = a1 * (rating / p) ** 3 if p > 0 else float("inf")
    hours = revs * 1e6 / (60.0 * rpm) if rpm > 0 and p > 0 \
        else float("inf")
    return BearingLife(b.name, b.bore, b.outside, b.width, rating,
                       estimated, p, rpm, revs, hours, reliability,
                       {"inner_land": b.inner_land,
                        "outer_land": b.outside - 2.0 * max(
                            0.8, 0.36 * b.section)})


def choose_bearing(shaft: float, radial: float, axial: float = 0.0,
                   rpm: float = 100.0, hours: float = 20000.0,
                   outside_max: float = 0.0) -> List[BearingLife]:
    """Deep groove bearings for a shaft, smallest first, each with its
    life; the ones that last ``hours`` first."""
    from . import bearings
    out = []
    for name, (bore, outside, _w) in bearings.all_sizes().items():
        if name.startswith("LM") or abs(bore - shaft) > 1e-6:
            continue
        if outside_max and outside > outside_max + 1e-6:
            continue
        out.append(bearing_life(name, radial, axial, rpm))
    out.sort(key=lambda b: (b.hours < hours, b.outside, b.width))
    return out


def bearing_part(name: str) -> Document:
    """A bearing as a part, its bore and outside as ports."""
    from . import bearings, fastener_parts
    from .ports import BORE, SHAFT, Port
    b = bearings.find(name)
    if b is None:
        raise ValueError("no bearing %s" % name)
    doc = Document()
    dims = {"d": b.bore, "D": b.outside, "B": b.width}
    for k, v in dims.items():
        doc.params.add(k, "%g" % v)
    fastener_parts.build(doc, "bearing", "", dims, 0.0)
    doc.material = "Steel, Mild"
    doc.properties["Description"] = "Deep groove ball bearing %s" % b.name
    doc.properties["Part Number"] = b.name
    c, _i = rating_estimate(b.bore, b.outside, b.width)
    doc.properties["Dynamic Load Rating"] = "%.0f N (estimated)" % c
    doc.ports = [
        Port("bore", BORE, (0.0, 0.0, 0.0), (0.0, 0.0, -1.0), b.bore),
        Port("bore top", BORE, (0.0, 0.0, b.width), (0.0, 0.0, 1.0),
             b.bore),
        Port("outside", SHAFT, (0.0, 0.0, 0.0), (0.0, 0.0, -1.0),
             b.outside, root=True),
    ]
    doc.rebuild()
    return doc


# --------------------------------------------------------- 88: shafts

@dataclass
class Shaft:
    """A stepped shaft along Z from 0: sections (length, diameter)."""
    sections: List[Tuple[float, float]]
    chamfer: float = 0.5
    material: str = "Steel, Mild"
    name: str = "Shaft"

    @property
    def length(self) -> float:
        return sum(L for L, _d in self.sections)

    def diameter_at(self, x: float) -> float:
        at = 0.0
        for L, d in self.sections:
            if x <= at + L + 1e-9:
                return d
            at += L
        return self.sections[-1][1]

    def part(self) -> Document:
        """The shaft as a part: one revolved profile, chamfered ends."""
        from .fastener_parts import _Builder
        from .ports import SHAFT, Port
        doc = Document()
        pts: List[Tuple[float, float]] = [(0.0, 0.0)]
        c = self.chamfer
        z = 0.0
        first = self.sections[0][1] / 2.0
        if c > 0:
            pts += [(0.0, first - c), (c, first)]
        else:
            pts.append((0.0, first))
        for i, (L, d) in enumerate(self.sections):
            r = d / 2.0
            if i:
                pts.append((z, r))
            z += L
            if i + 1 < len(self.sections):
                pts.append((z, r))
        last = self.sections[-1][1] / 2.0
        if c > 0:
            pts += [(z - c, last), (z, last - c)]
        else:
            pts.append((z, last))
        pts.append((z, 0.0))
        clean = [pts[0]]
        for p in pts[1:]:
            if math.dist(p, clean[-1]) > 1e-9:
                clean.append(p)
        _Builder(doc).revolve("Shaft", clean)
        doc.material = self.material
        doc.properties["Description"] = "Shaft %s" % " / ".join(
            "%g x %g" % (d, L) for L, d in self.sections)
        doc.ports = [Port("start", SHAFT, (0.0, 0.0, 0.0),
                          (0.0, 0.0, -1.0), self.sections[0][1]),
                     Port("end", SHAFT, (0.0, 0.0, self.length),
                          (0.0, 0.0, 1.0), self.sections[-1][1])]
        z = 0.0
        for i, (L, d) in enumerate(self.sections[:-1]):
            z += L
            nd = self.sections[i + 1][1]
            if abs(nd - d) < 1e-9:
                continue
            # a shoulder: the step's face, looking down the smaller one
            small = min(d, nd)
            way = 1.0 if nd < d else -1.0
            doc.ports.append(Port("shoulder %d" % (i + 1), SHAFT,
                                  (0.0, 0.0, z), (0.0, 0.0, way), small,
                                  root=True))
        doc.rebuild()
        return doc

    def check(self, supports: Tuple[float, float],
              loads: Sequence[Tuple[float, float, float]] = (),
              torque: float = 0.0,
              torque_span: Optional[Tuple[float, float]] = None,
              stations: int = 400) -> Dict[str, Any]:
        """Stress, deflection and safety on two supports (positions along
        the shaft, mm) under point loads (x, Fy, Fz in N) and a torque
        (N m) carried between ``torque_span``: bending, torsion and von
        Mises at every point, the deflection, and the slope at each
        support (a ball bearing wants it under about 0.15 deg)."""
        from . import materials as matlib
        mat = _material(self.material)
        E = (mat.youngs_modulus if mat and mat.youngs_modulus else 210.0) \
            * 1000.0                                   # N/mm2
        yield_ = mat.yield_strength if mat and mat.yield_strength else 250.0
        a, b = sorted(supports)
        span = b - a
        if span <= 0:
            raise ValueError("the two supports must be apart")
        x = np.linspace(0.0, self.length, stations)
        reactions = {}
        moments = []
        for k in (1, 2):                               # y, then z
            fs = [(lx, ld[k]) for ld in loads for lx in (ld[0],)]
            # moments about support a: Rb * span = sum F (x - a)
            rb = sum(f * (lx - a) for lx, f in fs) / span
            ra = sum(f for _x, f in fs) - rb
            reactions["y" if k == 1 else "z"] = (-ra, -rb)
            m = np.zeros_like(x)
            for lx, f in fs + [(a, -ra), (b, -rb)]:
                m += np.where(x > lx, f * (x - lx), 0.0)
            # moment from the left: M(x) = sum F (x - xi) for loads left
            # of x (the far end's sum is zero by equilibrium)
            moments.append(m)
        my, mz = moments
        moment = np.hypot(my, mz)
        d = np.array([self.diameter_at(float(t)) for t in x])
        sigma = 32.0 * moment / (math.pi * d ** 3)
        t0, t1 = torque_span or (a, b)
        tq = np.where((x >= min(t0, t1) - 1e-9) & (x <= max(t0, t1) + 1e-9),
                      abs(torque) * 1000.0, 0.0)
        tau = 16.0 * tq / (math.pi * d ** 3)
        vm = np.sqrt(sigma ** 2 + 3.0 * tau ** 2)
        i_area = math.pi * d ** 4 / 64.0
        deflect = []
        slopes = []
        for m in (my, mz):
            curv = m / (E * i_area)
            slope = np.concatenate([[0.0], np.cumsum(
                (curv[1:] + curv[:-1]) / 2.0 * np.diff(x))])
            y = np.concatenate([[0.0], np.cumsum(
                (slope[1:] + slope[:-1]) / 2.0 * np.diff(x))])
            # make it zero at both supports
            ya, yb = np.interp(a, x, y), np.interp(b, x, y)
            k = (yb - ya) / span
            y = y - ya - k * (x - a)
            slope = slope - k
            deflect.append(y)
            slopes.append(slope)
        total = np.hypot(*deflect)
        worst = int(np.argmax(vm))
        out = {
            "max_stress": float(vm[worst]), "at": float(x[worst]),
            "bending": float(np.max(sigma)), "torsion": float(np.max(tau)),
            "safety": float(yield_ / vm[worst]) if vm[worst] > 0
            else float("inf"),
            "yield": yield_, "max_deflection": float(np.max(total)),
            "deflection_at": float(x[int(np.argmax(total))]),
            "slope_deg": [float(math.degrees(math.hypot(
                np.interp(s, x, slopes[0]), np.interp(s, x, slopes[1]))))
                for s in (a, b)],
            "reactions": {"a": float(math.hypot(reactions["y"][0],
                                                reactions["z"][0])),
                          "b": float(math.hypot(reactions["y"][1],
                                                reactions["z"][1]))},
        }
        lines = ["Highest stress %.1f MPa (von Mises) at %.1f mm" % (
            out["max_stress"], out["at"]),
            "Safety factor %.2f on yield (%.0f MPa)" % (
                out["safety"], yield_),
            "Deflection up to %.4f mm, at %.1f mm" % (
                out["max_deflection"], out["deflection_at"]),
            "Slope at the supports %.3f and %.3f deg" % tuple(
                out["slope_deg"]),
            "Bearing loads %.0f N and %.0f N" % (out["reactions"]["a"],
                                                 out["reactions"]["b"])]
        if out["safety"] < 2.0:
            lines.append("! Safety under 2: a larger diameter, or a "
                         "stronger steel")
        if max(out["slope_deg"]) > 0.15:
            lines.append("! The slope at a bearing is over 0.15 deg: a "
                         "stiffer shaft or closer supports")
        lines.append("Steps and grooves raise stress by 1.5 to 3; these "
                     "figures leave them out")
        out["lines"] = lines
        out["x"] = x.tolist()
        out["stress"] = vm.tolist()
        out["moment"] = moment.tolist()
        return out


# ------------------------------------------- 89: gears, pulleys, springs

def _involute_points(rb: float, r0: float, r1: float, n: int = 8):
    """Points along an involute of base radius rb from radius r0 to r1:
    (radius, polar angle)."""
    out = []
    for k in range(n + 1):
        r = r0 + (r1 - r0) * k / n
        r = max(r, rb)
        t = math.sqrt(max((r / rb) ** 2 - 1.0, 0.0))
        out.append((r, t - math.atan(t)))
    return out


def gear_outline(module: float, teeth: int, pressure: float = 20.0,
                 profile_shift: float = 0.0,
                 points: int = 8, backlash: float = 0.0) -> List[Tuple[float, float]]:
    """A spur gear's outline, one closed polygon: involute flanks, tip
    and root, tooth 0 centred on +X. ``backlash`` is the play, in mm
    along the pitch circle, of two gears both made with it: each has its
    teeth thinner by half of it."""
    z = int(teeth)
    alpha = math.radians(pressure)
    rp = module * z / 2.0
    rb = rp * math.cos(alpha)
    ra = rp + module * (1.0 + profile_shift)
    rf = rp - module * (1.25 - profile_shift)
    inv = math.tan(alpha) - alpha
    # half the tooth's angle at the base circle
    half = math.pi / (2.0 * z) + 2.0 * profile_shift * math.tan(alpha) / z \
        + inv - backlash / (4.0 * rp)
    flank = _involute_points(rb, max(rf, rb), ra, points)
    out: List[Tuple[float, float]] = []
    for k in range(z):
        c = 2.0 * math.pi * k / z
        tooth = []
        if rf < rb:
            tooth.append((rf, c - half))
        for r, a in flank:
            tooth.append((r, c - half + a))
        for r, a in reversed(flank):
            tooth.append((r, c + half - a))
        if rf < rb:
            tooth.append((rf, c + half))
        out += [(r * math.cos(a), r * math.sin(a)) for r, a in tooth]
    clean = [out[0]]
    for p in out[1:]:
        if math.dist(p, clean[-1]) > 1e-6:
            clean.append(p)
    if math.dist(clean[0], clean[-1]) < 1e-6:
        clean.pop()
    return clean


def spur_gear(module: float, teeth: int, width: float, bore: float = 0.0,
              pressure: float = 20.0, material: str = "POM (Acetal)",
              hub: Tuple[float, float] = (0.0, 0.0),
              backlash: float = 0.0) -> Document:
    """A spur gear as a part, lying on the XY plane, its bore and faces
    as ports. ``hub`` (diameter, height) adds a hub on top."""
    from .content import _Part
    from .ports import BORE, Port
    from .sketch import Sketch
    doc = Document()
    b = _Part(doc)
    if not 0.0 <= backlash < module:
        raise ValueError("backlash is from 0 to under the module; 0.1 to "
                         "0.2 suits printed gears")
    outline = gear_outline(module, teeth, pressure, backlash=backlash)

    def draw(s: Sketch) -> None:
        n = len(outline)
        for i in range(n):
            s.add_line(outline[i], outline[(i + 1) % n])
        if bore > 0:
            s.add_circle((0.0, 0.0), bore / 2.0)
    b.extrude("Gear", 0.0, draw, width)
    top = width
    if hub[0] > 0 and hub[1] > 0:
        b.disc("Hub", width, hub[0], hub[1], bore)
        top += hub[1]
    for key, value in (("m", module), ("z", teeth), ("width", width),
                       ("pressure_angle", pressure)):
        doc.params.add(key, "%g" % value)
    doc.material = material
    if backlash:
        doc.params.add("backlash", "%g" % backlash)
        doc.properties["Backlash"] = "%g" % backlash
    pitch = module * teeth
    doc.properties["Description"] = "Spur gear m%g z%d" % (module, teeth)
    doc.properties["Pitch Diameter"] = "%g" % pitch
    doc.properties["Outside Diameter"] = "%g" % (pitch + 2 * module)
    if bore > 0:
        doc.ports = [Port("bore", BORE, (0.0, 0.0, 0.0), (0.0, 0.0, -1.0),
                          bore),
                     Port("bore top", BORE, (0.0, 0.0, top),
                          (0.0, 0.0, 1.0), bore)]
    doc.rebuild()
    return doc


def gear_pair(module: float, z1: int, z2: int, width: float,
              pressure: float = 20.0, backlash: float = 0.0
              ) -> Dict[str, Any]:
    """The numbers of two meshing spur gears: centre distance, ratio,
    contact ratio, and the turn the second needs to mesh with the first
    (tooth 0 of each on +X)."""
    alpha = math.radians(pressure)
    r1, r2 = module * z1 / 2.0, module * z2 / 2.0
    a = r1 + r2
    ra1, ra2 = r1 + module, r2 + module
    rb1, rb2 = r1 * math.cos(alpha), r2 * math.cos(alpha)
    contact = (math.sqrt(ra1 ** 2 - rb1 ** 2) + math.sqrt(ra2 ** 2 - rb2 ** 2)
               - a * math.sin(alpha)) / (math.pi * module * math.cos(alpha))
    turn = 180.0 / z2 if z2 % 2 == 0 else 0.0
    lines = ["Centre distance %g mm" % a, "Ratio %g : 1" % (z2 / z1),
             "Contact ratio %.2f" % contact]
    if backlash:
        lines.append("Play %g mm at the teeth, %.2f deg of the second gear"
                     % (backlash, math.degrees(backlash / r2)))
    for z in (z1, z2):
        if z < 17:
            lines.append("! %d teeth undercut at 20 deg; 17 or more, or a "
                         "profile shift" % z)
    return {"centre_distance": a, "ratio": z2 / z1, "contact_ratio": contact,
            "second_turn_deg": turn, "lines": lines}


def pulley(teeth: int, bore: float, width: float = 6.0, hub: float = 0.0,
           hub_height: float = 0.0) -> Document:
    """A GT2 pulley of any tooth count."""
    from . import content
    doc = Document()
    dims = {"teeth": float(teeth), "bore": bore, "width": width,
            "hub": hub, "hub_h": hub_height}
    for k, v in dims.items():
        doc.params.add(k, "%g" % v)
    content.gt2_pulley(doc, dims, 0.0)
    doc.material = "Aluminium 6061"
    doc.properties["Description"] = "GT2 pulley %dT %g mm bore" % (teeth,
                                                                  bore)
    doc.rebuild()
    return doc


def belt_part(teeth1: int, teeth2: int, centre: float, width: float = 6.0
              ) -> Document:
    """The closed GT2 belt round two pulleys, as a part."""
    from . import content
    doc = Document()
    content.gt2_belt(doc, float(teeth1), float(teeth2), centre, width)
    n = belt(teeth1, teeth2, centre)["teeth"]
    doc.properties["Description"] = "GT2 belt, closed, %dT %g mm wide" % (
        n, width)
    doc.properties["Stock Number"] = "GT2-%d-%g" % (n * 2, width)
    doc.rebuild()
    return doc


def belt_round(doc, first, second) -> Dict[str, Any]:
    """The belt two placed pulleys want: their teeth, how far apart they
    stand, and where it goes, as a place in the assembly."""
    import numpy as np
    seen = []
    for occ in (first, second):
        path = doc.component_path(occ)
        props = (Document.load(path, build=False).properties
                 if path and path.lower().endswith(".icpart") else {})
        if "Belt Teeth" not in props:
            raise ValueError("%s is not a GT2 pulley from the library"
                             % occ.name)
        up = float(props["Belt Height"])
        seen.append((int(float(props["Belt Teeth"])),
                     float(props["Belt Width"]),
                     np.array(occ.placement.apply_point((0.0, 0.0, up))),
                     np.array(occ.placement.apply_direction(
                         (0.0, 0.0, 1.0)))))
    (z1, w1, a, ax), (z2, w2, b, bx) = seen
    if abs(abs(float(np.dot(ax, bx))) - 1.0) > 1e-6:
        raise ValueError("the pulleys' axes are not parallel")
    across = b - a
    off = float(np.dot(across, ax))
    if abs(off) > 0.5:
        raise ValueError("the pulleys are %.2f mm out of line along their "
                         "axes: the belt would run off" % abs(off))
    across = across - off * ax
    from .constraints3d import Placement, rotation_vector
    x = across / float(np.linalg.norm(across))
    turn = np.column_stack([x, np.cross(ax, x), ax])
    return {"teeth1": z1, "teeth2": z2, "width": min(w1, w2),
            "centre": float(np.linalg.norm(across)),
            "placement": Placement([float(v) for v in a + ax * off / 2.0],
                                   list(rotation_vector(turn)))}


def belt(teeth1: int, teeth2: int, centre: float,
         pitch: float = 2.0) -> Dict[str, Any]:
    """A closed belt round two pulleys: its length at this centre
    distance, the nearest whole number of teeth, and the centre distance
    that belt wants."""
    d1, d2 = teeth1 * pitch / math.pi, teeth2 * pitch / math.pi

    def length(c):
        return 2 * c + math.pi * (d1 + d2) / 2 + (d2 - d1) ** 2 / (4 * c)
    L = length(centre)
    n = max(int(round(L / pitch)), 1)
    lo, hi = abs(d2 - d1) / 2 + 1e-6, max(centre * 4, L)
    for _ in range(80):
        mid = (lo + hi) / 2
        if length(mid) < n * pitch:
            lo = mid
        else:
            hi = mid
    wrap = math.degrees(math.pi - 2 * math.asin(
        min(1.0, abs(d2 - d1) / (2 * centre))))
    return {"length": L, "teeth": n, "belt_length": n * pitch,
            "centre_for_belt": (lo + hi) / 2, "wrap_small_deg": wrap,
            "lines": ["Belt %.1f mm at %g centres" % (L, centre),
                      "Nearest belt %d teeth (%g mm): centres %.2f" % (
                          n, n * pitch, (lo + hi) / 2),
                      "Wrap on the small pulley %.0f deg" % wrap]}


@dataclass
class Spring:
    """A compression spring, closed and ground ends."""
    wire: float
    outside: float
    free_length: float
    active: float
    tensile: float = 2000.0             # music wire, MPa
    modulus: float = 79300.0            # G, N/mm2

    @property
    def mean(self) -> float:
        return self.outside - self.wire

    @property
    def index(self) -> float:
        return self.mean / self.wire

    @property
    def rate(self) -> float:
        """N/mm."""
        return self.modulus * self.wire ** 4 / (
            8.0 * self.mean ** 3 * self.active)

    @property
    def solid_length(self) -> float:
        return (self.active + 2.0) * self.wire

    def stress(self, force: float) -> float:
        c = self.index
        wahl = (4 * c - 1) / (4 * c - 4) + 0.615 / c
        return wahl * 8.0 * force * self.mean / (math.pi * self.wire ** 3)

    def report(self, working_length: float = 0.0) -> Dict[str, Any]:
        travel = self.free_length - self.solid_length
        solid_force = self.rate * travel
        out = {"rate": self.rate, "index": self.index,
               "solid_length": self.solid_length, "travel": travel,
               "solid_force": solid_force,
               "solid_stress": self.stress(solid_force),
               "allowed_stress": 0.45 * self.tensile}
        lines = ["Rate %.3f N/mm" % self.rate,
                 "Solid at %.2f mm, %.1f N" % (self.solid_length,
                                               solid_force),
                 "Stress at solid %.0f MPa (allowed about %.0f)" % (
                     out["solid_stress"], out["allowed_stress"]),
                 "Spring index %.1f" % self.index]
        if working_length:
            f = self.rate * (self.free_length - working_length)
            out["working_force"] = f
            lines.append("At %g mm: %.1f N" % (working_length, f))
        if not 4.0 <= self.index <= 12.0:
            lines.append("! A spring index outside 4 to 12 is hard to wind")
        if out["solid_stress"] > out["allowed_stress"]:
            lines.append("! Overstressed when closed solid: it will set")
        if self.free_length / self.mean > 4.0:
            lines.append("! Over 4 diameters long: it may buckle without "
                         "a guide")
        out["lines"] = lines
        return out

    def part(self) -> Document:
        from . import content
        doc = Document()
        pitch = (self.free_length - 2 * self.wire) / max(self.active, 1.0)
        dims = {"wire": self.wire, "od": self.outside,
                "free": self.free_length, "pitch": pitch}
        for k, v in dims.items():
            doc.params.add(k, "%g" % v)
        content.spring(doc, dims, self.free_length, parametric=True)
        doc.properties["Description"] = "Compression spring %g x %g x %g" % (
            self.wire, self.outside, self.free_length)
        doc.properties["Spring Rate"] = "%.3f N/mm" % self.rate
        doc.rebuild()
        return doc


# -------------------------------------------------- 124: hand checks

# the strain a snap fit can bend to and spring back, by material
SNAP_STRAIN = {"PLA": 0.02, "PETG": 0.04, "ABS": 0.05, "ASA": 0.05,
               "Nylon": 0.08, "POM": 0.06, "PC": 0.04, "TPU": 0.25,
               "Acrylic": 0.015}


def _material(name: str):
    from . import materials as matlib
    try:
        found = matlib.library().material(name)
        if found is not None and found.name == name:
            return found
    except Exception:                                   # noqa: BLE001
        pass
    for m in matlib.builtin_materials():
        if m.name == name:
            return m
    for m in matlib.builtin_materials():
        if name and name.lower() in m.name.lower():
            return m
    return None


def snap_fit(length: float, thickness: float, deflection: float,
             width: float = 5.0, material: str = "PLA") -> Dict[str, Any]:
    """A straight cantilever snap: the strain at its root when the hook
    is pushed ``deflection`` over, and the force it takes."""
    strain = 1.5 * thickness * deflection / length ** 2
    limit = next((v for k, v in SNAP_STRAIN.items()
                  if k.lower() in material.lower()), 0.03)
    m = _material(material)
    E = (m.youngs_modulus if m and m.youngs_modulus else 2.5) * 1000.0
    force = width * thickness ** 2 * E * strain / (6.0 * length)
    ok = strain <= limit
    longest = math.sqrt(1.5 * thickness * deflection / limit)
    lines = ["Strain at the root %.2f%% (%s allows about %.1f%%)" % (
        100 * strain, material, 100 * limit),
        "Force to push it over %.1f N" % force]
    if not ok:
        lines.append("! It will break or set: make the arm at least %.1f "
                     "mm long, or thinner" % longest)
    return {"strain": strain, "allowed": limit, "force": force, "ok": ok,
            "min_length": longest, "lines": lines}


def section_of(shape: str, a: float, b: float = 0.0,
               t: float = 0.0) -> Tuple[float, float, float]:
    """Area, I and the distance to the outer fibre of a section:
    rect (a wide, b high), round (a across), tube (a across, t wall)."""
    if shape == "rect":
        return a * b, a * b ** 3 / 12.0, b / 2.0
    if shape == "round":
        return math.pi * a ** 2 / 4.0, math.pi * a ** 4 / 64.0, a / 2.0
    if shape == "tube":
        inner = a - 2 * t
        return (math.pi * (a ** 2 - inner ** 2) / 4.0,
                math.pi * (a ** 4 - inner ** 4) / 64.0, a / 2.0)
    raise ValueError("a section is rect, round or tube")


def beam(length: float, load: float, support: str = "cantilever",
         kind: str = "point", section: str = "rect", a: float = 10.0,
         b: float = 10.0, t: float = 1.0,
         material: str = "Steel, Mild") -> Dict[str, Any]:
    """A beam by hand: cantilever or simply supported, a point load at
    the end or middle, or ``load`` spread along it; its highest stress,
    deflection and safety."""
    area, inertia, c = section_of(section, a, b, t)
    m = _material(material)
    E = (m.youngs_modulus if m and m.youngs_modulus else 210.0) * 1000.0
    fy = m.yield_strength if m and m.yield_strength else 250.0
    L, F = length, load
    if support == "cantilever":
        moment = F * L if kind == "point" else F * L / 2.0
        defl = F * L ** 3 / (3 * E * inertia) if kind == "point" \
            else F * L ** 3 / (8 * E * inertia)
    else:
        moment = F * L / 4.0 if kind == "point" else F * L / 8.0
        defl = F * L ** 3 / (48 * E * inertia) if kind == "point" \
            else 5 * F * L ** 3 / (384 * E * inertia)
    stress = moment * c / inertia
    safety = fy / stress if stress > 0 else float("inf")
    return {"moment": moment, "stress": stress, "deflection": defl,
            "safety": safety, "lines": [
                "Bending moment %.4g N mm" % moment,
                "Stress %.1f MPa, safety %.2f on yield %.0f" % (
                    stress, safety, fy),
                "Deflection %.4g mm (L/%.0f)" % (
                    defl, L / defl if defl > 0 else float("inf"))]}


def bolt_shear(force: float, size: str, count: int = 1,
               grade: str = "8.8", planes: int = 1,
               threads_in_plane: bool = True) -> Dict[str, Any]:
    """Bolts in shear: the stress on each and the safety on the grade's
    shear strength (0.6 x its tensile, EN 1993-1-8), on the thread's
    stress area when the threads are in the shear plane."""
    if size not in NOMINAL:
        raise ValueError("no size %s" % size)
    rm, _rp = GRADES.get(grade, GRADES["8.8"])
    area = STRESS_AREA[size] if threads_in_plane else \
        math.pi * NOMINAL[size] ** 2 / 4.0
    tau = force / (count * planes * area)
    allowed = 0.6 * rm
    safety = allowed / tau if tau > 0 else float("inf")
    lines = ["Shear %.1f MPa in each of %d bolt(s)" % (tau, count),
             "Safety %.2f on %.0f MPa (grade %s)" % (safety, allowed, grade)]
    if safety < 2.0:
        lines.append("! Under 2: more bolts, a larger size or a higher "
                     "grade")
    return {"stress": tau, "allowed": allowed, "safety": safety,
            "lines": lines}


def save(doc: Document, folder: str, name: str) -> str:
    """Write a generated part into a folder, named for what it is."""
    from . import fileformat
    os.makedirs(folder, exist_ok=True)
    safe = "".join(ch if ch.isalnum() or ch in " ._-" else "-"
                   for ch in name).strip()
    path = os.path.join(folder, safe + fileformat.extension_for(
        fileformat.PART))
    doc.save(path)
    return path
