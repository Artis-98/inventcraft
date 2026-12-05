"""Frame work for the shop floor: the joints worked out from how members
meet, the saw cut list nested into stock bars, base plates and gussets,
and where the welds go.

* ``corners_by_intent``: of the picked members, each two that meet: end
  to end at an angle and the same size, a miter; end to end different
  sizes, the smaller cut to the larger's face; an end on the other's
  side (a T), cut to its face.
* ``cut_pieces`` and ``nest``: every straight member's cut length and
  its two saw angles, read off its part, then laid into stock bars of
  ``stock`` mm (6 m by default) with the saw's ``kerf`` between, first
  fit, longest first: the bars to buy and the offcut each leaves.
* ``base_plate`` and ``gusset``: plates made as parts of their own and
  placed in the frame: a base plate square across a member's end, with a
  hole in each corner, and a triangular gusset in the corner two members
  make.
* ``weld_points``: where two members meet, the weld that joins them
  (a fillet, its throat 0.7 of the thinner wall, all round a tube).
"""
from __future__ import annotations

import math
import os
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np

from . import frames, kernel


def _geos(frame_doc):
    fd = frame_doc.frame
    if fd is None:
        raise ValueError("that is not a frame")
    return frames.straight(frames.member_geometries(
        fd, frames.skeleton_sketches(frames.skeleton_path(frame_doc)), []))


def _near(p, q, tol=1e-3) -> bool:
    return math.dist(p, q) < tol


def _on_segment(p, a, b, tol=1e-3) -> bool:
    ab = np.subtract(b, a)
    t = float(np.dot(np.subtract(p, a), ab) / max(np.dot(ab, ab), 1e-12))
    if not -1e-6 < t < 1 + 1e-6:
        return False
    return math.dist(p, tuple(np.add(a, ab * t))) < tol


# ------------------------------------------------- 111: corners by intent

@dataclass
class Joint:
    kind: str                      # miter / corner
    members: List[int]
    others: List[int] = field(default_factory=list)
    why: str = ""
    params: Dict[str, Any] = field(default_factory=dict)


def corners_by_intent(frame_doc, member_ids: Sequence[int]) -> List[Joint]:
    """The joint each meeting wants, from how the members meet.  Where
    two meet end to end the same size, a miter; different sizes, the
    smaller cut to the larger's face; an end on another's side, cut to its
    face.  Where three or more meet at one point (a table's corner: two
    rails and a leg), the two that lie in one plane square to the rest are
    mitred, and the others are cut to their faces."""
    geos = _geos(frame_doc)
    picked = [m for m in dict.fromkeys(member_ids) if m in geos]
    # the ends that meet, by where
    points: List[Tuple[Tuple[float, float, float], List[int]]] = []
    for m in picked:
        g = geos[m]
        for p in (g.start, g.end):
            for at, ms in points:
                if _near(at, p):
                    if m not in ms:
                        ms.append(m)
                    break
            else:
                points.append((tuple(map(float, p)), [m]))
    out: List[Joint] = []
    done = set()
    for at, ms in points:
        if len(ms) < 2:
            continue
        if len(ms) == 2:
            a, b = ms
            ga, gb = geos[a], geos[b]
            if abs(float(np.dot(ga.dir, gb.dir))) > 1 - 1e-9:
                continue
            same = ga.member.family == gb.member.family and \
                ga.member.size == gb.member.size
            if same:
                out.append(Joint("miter", [a, b], why="%d and %d meet end "
                                 "to end, the same size: a miter" % (a, b)))
            else:
                big, small = (a, b) if _area(ga) >= _area(gb) else (b, a)
                out.append(Joint("corner", [small], [big],
                                 why="%d and %d meet end to end, %d the "
                                 "smaller: cut to %d's face"
                                 % (a, b, small, big)))
            done.add(frozenset((a, b)))
            continue
        # three or more: the pair most square to the rest is mitred
        best, pair = None, None
        for i, a in enumerate(ms):
            for b in ms[i + 1:]:
                da, db = geos[a].dir, geos[b].dir
                if abs(float(np.dot(da, db))) > 1 - 1e-9:
                    continue
                n = np.cross(da, db)
                n = n / np.linalg.norm(n)
                rest = [abs(float(np.dot(geos[c].dir, n))) for c in ms
                        if c not in (a, b)]
                score = min(rest) if rest else 0.0
                if best is None or score > best:
                    best, pair = score, (a, b)
        if pair is None:
            continue
        out.append(Joint("miter", list(pair), why="%d and %d mitred at the "
                         "corner" % pair))
        others = [c for c in ms if c not in pair]
        for c in others:
            # cut to their faces and nothing more: the pair keeps its
            # miter
            out.append(Joint("corner", [c], list(pair), why="%d cut to the "
                             "faces of %d and %d" % ((c,) + pair),
                             params={"extend": False}))
        for a in ms:
            for b in ms:
                if a != b:
                    done.add(frozenset((a, b)))
    # an end on another's side: a T
    for i, a in enumerate(picked):
        for b in picked[i + 1:]:
            if frozenset((a, b)) in done:
                continue
            ga, gb = geos[a], geos[b]
            for end_of, side_of, ge, gs in ((a, b, ga, gb), (b, a, gb, ga)):
                if any(_on_segment(p, gs.start, gs.end) and not any(
                        _near(p, q) for q in (gs.start, gs.end))
                       for p in (ge.start, ge.end)):
                    out.append(Joint("corner", [end_of], [side_of],
                                     why="%d ends on %d's side: cut to "
                                     "its face" % (end_of, side_of)))
                    break
    return out


def _area(geo) -> float:
    try:
        return float(kernel.surface_area(geo.face))
    except Exception:                                   # noqa: BLE001
        return 0.0


def apply_corners(frame_doc, member_ids: Sequence[int]) -> List[Joint]:
    """The joints by intent, made: each an end treatment in the frame."""
    made = []
    for joint in corners_by_intent(frame_doc, member_ids):
        frames.add_treatment(frame_doc, joint.kind, joint.members,
                             joint.others, **joint.params)
        made.append(joint)
    return made


# ---------------------------------------------- 112: the saw cut list

@dataclass
class Piece:
    member: int
    profile: str               # family name and size: what bar it is cut
    length: float
    angle_a: float             # saw angles off square, degrees
    angle_b: float
    part: str = ""


def _end_angles(shape) -> Tuple[float, float]:
    """A member part's two saw angles, off square: its end faces against
    its own Z, the way it is extruded."""
    box = kernel.bounding_box(shape)
    z0, z1 = box[2], box[5]
    ends = {0: [], 1: []}
    for face in kernel.faces(shape):
        n = kernel.face_normal(face)
        if n is None or abs(n[2]) < 0.05:
            continue
        c = kernel.shape_centre(face)
        which = 0 if abs(c[2] - z0) < abs(c[2] - z1) else 1
        ends[which].append(math.degrees(math.acos(min(1.0, abs(n[2])))))
    return tuple(round(min(ends[k]), 1) if ends[k] else 0.0
                 for k in (0, 1))


def cut_pieces(frame_doc) -> List[Piece]:
    """Every straight member as the saw cuts it."""
    fd = frame_doc.frame
    if fd is None:
        return []
    base = frame_doc.base_dir or os.path.dirname(getattr(frame_doc, "path",
                                                         "") or "")
    out = []
    for m in fd.members:
        try:
            fam = frames.family(m.family)
        except Exception:                               # noqa: BLE001
            continue
        if fam.kind in ("pipe", "cable"):
            continue                    # pipes are bent, not sawn
        path = os.path.join(base, m.part) if base and m.part and \
            not os.path.isabs(m.part) else m.part
        length, angles = 0.0, (0.0, 0.0)
        try:
            from .document import Document
            doc = Document.load(path)
            doc.rebuild()
            length = float(doc.properties.get("Length", 0) or 0)
            if doc.shape is not None:
                angles = _end_angles(doc.shape)
        except Exception:                               # noqa: BLE001
            pass
        out.append(Piece(m.id, "%s %s" % (fam.name, m.size), length,
                         angles[0], angles[1], m.part))
    return out


@dataclass
class Bar:
    profile: str
    stock: float
    pieces: List[Piece] = field(default_factory=list)
    kerf: float = 3.0

    @property
    def used(self) -> float:
        return sum(p.length for p in self.pieces) + self.kerf * max(
            0, len(self.pieces))

    @property
    def offcut(self) -> float:
        return max(0.0, self.stock - self.used)


def nest(pieces: Sequence[Piece], stock: float = 6000.0, kerf: float = 3.0,
         stocks: Optional[Dict[str, float]] = None) -> List[Bar]:
    """Pieces into stock bars, profile by profile, longest first, each
    into the first bar it still fits (a mitred end takes its full length
    of bar: the saw cuts the next piece's angle from the same end)."""
    bars: List[Bar] = []
    by_profile: Dict[str, List[Piece]] = {}
    for p in pieces:
        by_profile.setdefault(p.profile, []).append(p)
    for profile, group in sorted(by_profile.items()):
        length = (stocks or {}).get(profile, stock)
        mine: List[Bar] = []
        for p in sorted(group, key=lambda q: -q.length):
            if p.length > length:
                raise ValueError("%s piece %.0f mm is longer than the %.0f "
                                 "mm bar" % (profile, p.length, length))
            for bar in mine:
                if bar.used + p.length + kerf <= length + 1e-6:
                    bar.pieces.append(p)
                    break
            else:
                mine.append(Bar(profile, length, [p], kerf))
        bars += mine
    return bars


def nest_lines(bars: Sequence[Bar]) -> List[str]:
    out = []
    for n, bar in enumerate(bars, 1):
        out.append("Bar %d: %s, %.0f mm, offcut %.0f mm" % (
            n, bar.profile, bar.stock, bar.offcut))
        for p in bar.pieces:
            out.append("    member %d  %.1f mm  ends %g° / %g°" % (
                p.member, p.length, p.angle_a, p.angle_b))
    return out


def nest_csv(bars: Sequence[Bar]) -> str:
    rows = ["bar,profile,stock,member,length,angle_a,angle_b,offcut"]
    for n, bar in enumerate(bars, 1):
        for i, p in enumerate(bar.pieces):
            rows.append("%d,%s,%.0f,%d,%.1f,%g,%g,%s" % (
                n, p.profile, bar.stock, p.member, p.length, p.angle_a,
                p.angle_b, ("%.0f" % bar.offcut) if i == 0 else ""))
    return "\n".join(rows) + "\n"


# ----------------------------------------- 113: base plates and gussets

def _rotvec(m: np.ndarray):
    from .constraints3d import rotation_vector
    return list(rotation_vector(m))


def _frame_from(x, y) -> np.ndarray:
    x = np.asarray(x, float)
    x = x / np.linalg.norm(x)
    y = np.asarray(y, float)
    y = y - x * float(np.dot(x, y))
    y = y / np.linalg.norm(y)
    return np.column_stack([x, y, np.cross(x, y)])


def _write_plate(folder: str, name: str, points, thickness: float,
                 holes=(), material: str = "Steel, Mild") -> str:
    from . import content
    from .document import Document
    doc = Document()
    content._Part(doc).polygon("Plate", 0.0, points, thickness,
                               holes=holes)
    doc.material = material
    doc.properties["Description"] = name
    doc.rebuild()
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, name + ".icpart")
    doc.save(path)
    return path


def base_plate(frame_doc, member_id: int, end: str = "start",
               margin: float = 30.0, thickness: float = 10.0,
               hole: float = 14.0):
    """A base plate square across a member's end, ``margin`` past its
    profile all round, a hole in each corner; placed against the end."""
    from .constraints3d import Placement
    geos = _geos(frame_doc)
    geo = geos.get(member_id)
    if geo is None:
        raise ValueError("no straight member %d" % member_id)
    axes = frames.member_axes(frame_doc)
    a, b, reach = axes[member_id]
    at, away = (a, np.subtract(a, b)) if end == "start" else \
        (b, np.subtract(b, a))
    away = away / np.linalg.norm(away)
    half = reach + margin
    inset = margin / 2.0
    pts = [(-half, -half), (half, -half), (half, half), (-half, half)]
    holes = [((x * (half - inset), y * (half - inset)), hole)
             for x in (-1, 1) for y in (-1, 1)]
    folder = os.path.join(frame_doc.base_dir or "", "Plates")
    name = "Base plate %gx%gx%g" % (2 * half, 2 * half, thickness)
    path = _write_plate(folder, name, pts, thickness, holes)
    o = frame_doc.place(path)
    ref = np.array([1.0, 0, 0]) if abs(away[0]) < 0.9 else \
        np.array([0, 1.0, 0])
    m = _frame_from(np.cross(ref, away), np.cross(away, np.cross(ref,
                                                                 away)))
    # the plate's Z out along ``away``, its top face against the end
    if float(np.dot(m[:, 2], away)) < 0:
        m[:, 1] = -m[:, 1]
        m[:, 2] = -m[:, 2]
    o.placement = Placement(list(map(float, np.asarray(at))),
                            _rotvec(m))
    return o


def gusset(frame_doc, member_a: int, member_b: int, leg: float = 0.0,
           thickness: float = 0.0, chamfer: float = 15.0):
    """A triangular gusset in the corner members a and b make: its legs
    ``leg`` along each, its corner cut back by ``chamfer`` to clear the
    weld, square to the plane they lie in and centred on it.  ``leg`` 0
    sizes it to the members: three of the profiles' depth and a sixth of
    the shorter member, not past two fifths of it; ``thickness`` 0 from
    the profile too."""
    from .constraints3d import Placement
    axes = frames.member_axes(frame_doc)
    if member_a not in axes or member_b not in axes:
        raise ValueError("pick two members of the frame")
    a0, a1, ra = axes[member_a]
    b0, b1, rb = axes[member_b]
    corner = None
    for p in (a0, a1):
        for q in (b0, b1):
            if math.dist(p, q) < 1e-3:
                corner = p
    if corner is None:
        for p in (a0, a1):
            if _on_segment(p, b0, b1):
                corner = p
        for q in (b0, b1):
            if corner is None and _on_segment(q, a0, a1):
                corner = q
    if corner is None:
        raise ValueError("members %d and %d do not meet" % (member_a,
                                                             member_b))

    def along(s, e):
        far = e if math.dist(corner, s) < math.dist(corner, e) else s
        d = np.subtract(far, corner)
        return d / np.linalg.norm(d)
    da, db = along(a0, a1), along(b0, b1)
    shorter = min(math.dist(a0, a1), math.dist(b0, b1))
    if leg <= 0:
        leg = max(80.0, 6.0 * max(ra, rb), shorter / 6.0)
        leg = round(min(leg, shorter * 0.4) / 5.0) * 5.0
    if thickness <= 0:
        thickness = 6.0 if max(ra, rb) < 30 else 8.0 if max(ra, rb) < 60             else 10.0
    chamfer = min(chamfer, leg / 4.0)
    if abs(float(np.dot(da, db))) > 0.999:
        raise ValueError("members %d and %d are in line" % (member_a,
                                                             member_b))
    # the plate starts clear of the members' profiles
    start_a, start_b = rb, ra
    pts = [(start_a + chamfer, start_b), (start_a + leg, start_b),
           (start_a, start_b + leg), (start_a, start_b + chamfer)]
    folder = os.path.join(frame_doc.base_dir or "", "Plates")
    name = "Gusset %gx%g" % (leg, thickness)
    path = _write_plate(folder, name, pts, thickness)
    o = frame_doc.place(path)
    m = _frame_from(da, db)
    origin = np.asarray(corner, float) - m[:, 2] * thickness / 2.0
    o.placement = Placement(list(map(float, origin)), _rotvec(m))
    return o


# ---------------------------------------------------- 114: weld symbols

@dataclass
class Weld:
    at: Tuple[float, float, float]
    members: Tuple[int, int]
    size: float                 # fillet throat a
    all_round: bool

    def text(self) -> str:
        from . import drawing as dwg
        return dwg.weld_text("fillet", "a%g" % self.size, "",
                             ["all_around"] if self.all_round else [])


def _wall(fam, size: str) -> float:
    try:
        dims = fam.row(size)
    except Exception:                                   # noqa: BLE001
        return 3.0
    for key in ("t", "tw", "tf"):
        if dims.get(key):
            return float(dims[key])
    return 3.0


def weld_points(frame_doc) -> List[Weld]:
    """Where members meet, and the fillet weld that joins them."""
    geos = _geos(frame_doc)
    ids = list(geos)
    out = []
    for i, a in enumerate(ids):
        for b in ids[i + 1:]:
            ga, gb = geos[a], geos[b]
            at = None
            for p in (ga.start, ga.end):
                for q in (gb.start, gb.end):
                    if _near(p, q):
                        at = p
            if at is None:
                for p in (ga.start, ga.end):
                    if _on_segment(p, gb.start, gb.end):
                        at = p
                for q in (gb.start, gb.end):
                    if at is None and _on_segment(q, ga.start, ga.end):
                        at = q
            if at is None:
                continue
            wall = min(_wall(ga.fam, ga.member.size),
                       _wall(gb.fam, gb.member.size))
            size = max(3.0, round(0.7 * wall * 2) / 2)
            tube = any(geo.fam.kind in ("square_tube", "rect_tube",
                                        "round_tube")
                       for geo in (ga, gb))
            out.append(Weld(tuple(map(float, at)), (a, b), size, tube))
    return out
