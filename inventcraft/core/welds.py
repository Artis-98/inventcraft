"""Weld beads: real bodies laid where two components meet.

A bead is found from the bodies as they stand.  Where one component's
faces run into the other's, the seam between them is followed, and the
corner it makes is filled: a triangle in an inside corner (a fillet weld),
a low cap where the two are flush (a butt weld).  Edges whose corner faces
nothing but air, and seams buried inside the joint, take no bead.

Each weld is a component of the assembly like any other, with a file of its
own in the Welds folder, so it is in the view, on drawings, in the weight
and in an export without any of them knowing about welds.  The occurrence
holds what the weld is (``Occurrence.weld``), and ``sync`` lays it again
whenever the parts it joins change or move against each other.  It is
left out of the parts list, as Inventor leaves its beads out.
"""
from __future__ import annotations

import hashlib
import math
import os
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np

from . import kernel

FILLET = "fillet"
BUTT = "square_butt"             # the drawing symbol's name for a flush seam
FOLDER = "Welds"
MATERIAL = "Steel, Mild"
FLAT = 150.0                # degrees: a corner opener than this is flush


def leg(throat: float) -> float:
    """The z of an equal fillet with this throat a."""
    return throat * math.sqrt(2.0)


# ------------------------------------------------------------- the seam

class Seam:
    """One edge where the two bodies meet, and the corner along it."""

    def __init__(self, edge, length, point, da, db, na, nb, angle):
        self.edge, self.length = edge, length
        self.point = point
        self.da, self.db = da, db       # into each face, away from the other
        self.na, self.nb = na, nb       # each face's outward normal
        self.angle = angle              # between them, degrees

    @property
    def kind(self) -> str:
        return FILLET if self.angle < FLAT else BUTT


def _unit(v):
    n = float(np.linalg.norm(v))
    return np.asarray(v, float) / n if n > 1e-12 else None


class _Body:
    def __init__(self, shape):
        from OCP.BRepClass3d import BRepClass3d_SolidClassifier
        from OCP.TopAbs import TopAbs_SOLID
        self.shape = shape
        self.solids = [BRepClass3d_SolidClassifier(s)
                       for s in kernel.explore(shape, TopAbs_SOLID)]
        self.faces = [(f, _box(f)) for f in kernel.faces(shape)]

    def holds(self, p) -> bool:
        """Inside, or on the skin."""
        from OCP.gp import gp_Pnt
        from OCP.TopAbs import TopAbs_OUT
        for solid in self.solids:
            solid.Perform(gp_Pnt(*map(float, p)), 1e-4)
            if solid.State() != TopAbs_OUT:
                return True
        return False

    def at(self, p) -> List[Tuple[Any, np.ndarray]]:
        """The faces a point is on, each with its outward normal there."""
        out = []
        for face, box in self.faces:
            if any(p[i] < box[i] - 0.02 or p[i] > box[i + 3] + 0.02
                   for i in range(3)):
                continue
            n = _normal(face, p)
            if n is not None:
                out.append((face, n))
        return out


def _box(shape):
    return kernel.bounding_box(shape)


def _normal(face, p, reach: float = 0.01) -> Optional[np.ndarray]:
    """A face's outward normal at a point on it; None when it is not."""
    from OCP.BRep import BRep_Tool
    from OCP.BRepClass import BRepClass_FaceClassifier
    from OCP.GeomAPI import GeomAPI_ProjectPointOnSurf
    from OCP.GeomLProp import GeomLProp_SLProps
    from OCP.gp import gp_Pnt
    from OCP.TopAbs import TopAbs_OUT, TopAbs_REVERSED
    from OCP.TopoDS import TopoDS
    face = TopoDS.Face_s(face)
    surface = BRep_Tool.Surface_s(face)
    at = gp_Pnt(*map(float, p))
    foot = GeomAPI_ProjectPointOnSurf(at, surface)
    if not foot.NbPoints() or foot.LowerDistance() > reach:
        return None
    if BRepClass_FaceClassifier(face, at, reach).State() == TopAbs_OUT:
        return None
    u, v = foot.LowerDistanceParameters()
    props = GeomLProp_SLProps(surface, u, v, 1, 1e-7)
    if not props.IsNormalDefined():
        return None
    d = props.Normal()
    n = np.array([d.X(), d.Y(), d.Z()])
    return -n if face.Orientation() == TopAbs_REVERSED else n


def _corner(a: _Body, b: _Body, p, t):
    """The open corner at a point of the seam: (da, db, na, nb, angle)."""
    eps = 0.15
    best = None
    sides = []
    for one, other in ((a, b), (b, a)):
        found = []
        for face, n in one.at(p):
            way = _unit(np.cross(n, t))
            if way is None:
                continue
            for d in (way, -way):
                q = p + eps * d
                # on this face, and the other body not lying over it
                if _normal(face, q, 0.05) is None:
                    continue
                if other.holds(q + 0.02 * n):
                    continue
                found.append((d, n))
        sides.append(found)
    for da, na in sides[0]:
        for db, nb in sides[1]:
            angle = math.degrees(math.acos(
                max(-1.0, min(1.0, float(np.dot(da, db))))))
            if angle < 15.0:
                continue
            middle = _unit(da + db)
            if middle is None or angle > 178.0:
                middle = na
            # the corner's own middle has to be open air, and the faces
            # have to look into it: else it is an outside edge
            if float(np.dot(na, middle)) < 0.05 \
                    or float(np.dot(nb, middle)) < 0.05:
                continue
            q = p + eps * middle
            if a.holds(q) or b.holds(q):
                continue
            if best is None or angle < best[4]:
                best = (da, db, na, nb, angle)
    return best


def _reached(seam: "Seam", t, shape) -> bool:
    """Whether a torch gets to the seam: some way in through the open
    corner, straight on or leaned along the seam, that meets nothing.
    The inside of a closed tube has none."""
    from OCP.gp import gp_Dir, gp_Lin, gp_Pnt
    from OCP.IntCurvesFace import IntCurvesFace_ShapeIntersector
    rays = IntCurvesFace_ShapeIntersector()
    rays.Load(shape, 1e-4)
    middle = _unit(seam.da + seam.db)
    if middle is None or seam.angle > 178.0:
        middle = seam.na
    start = seam.point + 0.3 * middle
    for side in (middle, _unit(middle + 0.5 * seam.da),
                 _unit(middle + 0.5 * seam.db)):
        for lean in (0.0, 0.8, -0.8):
            way = _unit(side + lean * t)
            rays.Perform(gp_Lin(gp_Pnt(*map(float, start)),
                                gp_Dir(*map(float, way))), 0.0, 1e5)
            if not rays.IsDone() or rays.NbPnt() == 0:
                return True
    return False


def seams(shape_a, shape_b, picked_a=(), picked_b=()) -> List[Seam]:
    """Every seam between two bodies a bead can be laid on.  ``picked_*``
    are frames of faces to keep to (planes and cylinders), when only
    some of the faces are welded."""
    from OCP.BRepAdaptor import BRepAdaptor_Curve
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Section
    from OCP.GCPnts import GCPnts_AbscissaPoint
    from OCP.gp import gp_Pnt, gp_Vec
    section = BRepAlgoAPI_Section(shape_a, shape_b, False)
    section.Approximation(True)
    section.Build()
    if not section.IsDone():
        return []
    a, b = _Body(shape_a), _Body(shape_b)
    both = kernel.compound([shape_a, shape_b])
    out, middles = [], []
    for edge in kernel.edges(section.Shape()):
        curve = BRepAdaptor_Curve(edge)
        first, last = curve.FirstParameter(), curve.LastParameter()
        length = GCPnts_AbscissaPoint.Length_s(curve)
        if length < 0.5:
            continue
        p, v = gp_Pnt(), gp_Vec()
        curve.D1((first + last) / 2.0, p, v)
        at = np.array([p.X(), p.Y(), p.Z()])
        t = _unit([v.X(), v.Y(), v.Z()])
        if t is None or any(np.linalg.norm(at - m) < 1e-3 and
                            abs(length - n) < 1e-2 for m, n in middles):
            continue
        middles.append((at, length))
        corner = _corner(a, b, at, t)
        if corner is None:
            continue
        seam = Seam(edge, length, at, *corner)
        if picked_a and not any(_on(f, at, seam.na) for f in picked_a):
            continue
        if picked_b and not any(_on(f, at, seam.nb) for f in picked_b):
            continue
        if not picked_a and not picked_b and not _reached(seam, t, both):
            continue
        out.append(seam)
    return out


def _on(frame, p, n) -> bool:
    """Whether a point with this normal is on the face a frame is of."""
    o, d = np.array(frame.origin, float), np.array(frame.direction, float)
    if frame.radius > 1e-9:
        r = np.subtract(p, o)
        r = r - np.dot(r, d) * d
        return abs(np.linalg.norm(r) - frame.radius) < 0.05
    return (abs(float(np.dot(np.subtract(p, o), d))) < 0.05
            and abs(float(np.dot(n, d))) > 0.99)


# ------------------------------------------------------------- the bead

def _polygon(points):
    from OCP.BRepBuilderAPI import (BRepBuilderAPI_MakeFace,
                                    BRepBuilderAPI_MakePolygon)
    from OCP.gp import gp_Pnt
    made = BRepBuilderAPI_MakePolygon()
    for p in points:
        made.Add(gp_Pnt(*map(float, p)))
    made.Close()
    return made.Wire(), BRepBuilderAPI_MakeFace(made.Wire(), True).Face()


def _profile(p, da, db, na, nb, angle, size: float):
    """The bead's section at a point: the corner filled, or a low cap."""
    if angle < FLAT:
        z = leg(size)
        return [p, p + z * da, p + z * db]
    top = _unit(na + nb)
    return [p + size * da, p + size * db, p + max(1.0, size * 0.35) * top]


def _lay(seam: Seam, a: _Body, b: _Body, size: float):
    """The bead along one seam, not trimmed yet."""
    from OCP.BRepAdaptor import BRepAdaptor_Curve
    from OCP.BRepOffsetAPI import BRepOffsetAPI_ThruSections
    from OCP.BRepPrimAPI import (BRepPrimAPI_MakePrism,
                                 BRepPrimAPI_MakeRevol)
    from OCP.GeomAbs import GeomAbs_Circle, GeomAbs_Line
    from OCP.gp import gp_Pnt, gp_Vec
    curve = BRepAdaptor_Curve(seam.edge)
    first, last = curve.FirstParameter(), curve.LastParameter()

    def at(u):
        p, v = gp_Pnt(), gp_Vec()
        curve.D1(u, p, v)
        return (np.array([p.X(), p.Y(), p.Z()]),
                _unit([v.X(), v.Y(), v.Z()]))

    p0, _t = at(first)
    if curve.GetType() == GeomAbs_Line:
        p1, _t = at(last)
        _w, face = _polygon(_profile(p0, seam.da, seam.db, seam.na, seam.nb,
                                     seam.angle, size))
        return BRepPrimAPI_MakePrism(
            face, gp_Vec(*map(float, p1 - p0))).Shape()
    if curve.GetType() == GeomAbs_Circle:
        middle, _t = at((first + last) / 2.0)
        _w, face = _polygon(_profile(middle, seam.da, seam.db, seam.na,
                                     seam.nb, seam.angle, size))
        axis = curve.Circle().Axis()
        sweep = last - first
        if sweep > 2.0 * math.pi - 1e-6:
            return BRepPrimAPI_MakeRevol(face, axis).Shape()
        # from the middle, where the corner was read, back to the start
        turn = _turned(face, axis, -sweep / 2.0)
        return BRepPrimAPI_MakeRevol(turn, axis, sweep).Shape()
    # any other seam (a tube coped onto a tube): the section read again
    # along it, and a skin through them
    count = max(8, min(48, int(seam.length / max(size, 2.0))))
    closed = np.linalg.norm(at(first)[0] - at(last)[0]) < 1e-3
    loft = BRepOffsetAPI_ThruSections(True, False, 1e-4)
    n = 0
    before = None
    for k in range(count + 1):
        u = first + (last - first) * (
            (k % count) if closed else min(max(k, 0.02), count - 0.02)
        ) / count
        p, t = at(u)
        corner = _corner(a, b, p, t) or before
        if corner is None:
            continue
        before = corner
        wire, _f = _polygon(_profile(p, *corner, size))
        loft.AddWire(wire)
        n += 1
    if n < 2:
        return None
    loft.Build()
    return loft.Shape() if loft.IsDone() else None


def _turned(shape, axis, angle: float):
    from OCP.BRepBuilderAPI import BRepBuilderAPI_Transform
    from OCP.gp import gp_Trsf
    t = gp_Trsf()
    t.SetRotation(axis, angle)
    return BRepBuilderAPI_Transform(shape, t, True).Shape()


def _ends(seam: Seam):
    from OCP.BRepAdaptor import BRepAdaptor_Curve
    curve = BRepAdaptor_Curve(seam.edge)
    return [np.array([p.X(), p.Y(), p.Z()]) for p in (
        curve.Value(curve.FirstParameter()),
        curve.Value(curve.LastParameter()))]


def _corners_turned(found: Sequence[Seam], size: float) -> list:
    """Round a sharp corner the bead carries on: a sector between two
    straight seams that meet on the same face."""
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeRevol
    from OCP.gp import gp_Ax1, gp_Dir, gp_Pnt
    out = []
    ends = [(s, e) for s in found if s.kind == FILLET for e in _ends(s)]
    for i, (s, p) in enumerate(ends):
        for q, e in ends[i + 1:]:
            if q is s or np.linalg.norm(p - e) > 1e-3:
                continue
            # the face they share is the one both lie flat on
            for n, m, d1, d2, up in ((s.na, q.na, s.da, q.da, s.db),
                                     (s.nb, q.nb, s.db, q.db, s.da)):
                if float(np.dot(n, m)) < 0.999:
                    continue
                turn = math.atan2(float(np.dot(np.cross(d1, d2), n)),
                                  float(np.dot(d1, d2)))
                if not 0.02 < abs(turn) < 3.1:
                    continue
                # only round the outside of a corner: on the inside the
                # two beads run into each other as they are
                away = _unit(d1 + d2)
                mid = (q.point - p) + (s.point - p)
                if away is None or float(np.dot(mid, away)) > 0:
                    continue
                z = leg(size)
                _w, face = _polygon([p, p + z * d1, p + z * up])
                way = n if turn > 0 else -n
                out.append(BRepPrimAPI_MakeRevol(face, gp_Ax1(
                    gp_Pnt(*map(float, p)), gp_Dir(*map(float, way))),
                    abs(turn)).Shape())
    return out


def _flare(end: _Body, other, seams_, side: str, size: float):
    """(the fill, its length) where a part's end leaves the face it stands
    on: a tube on another as wide as itself touches the flat only, and the
    rounded corners fall away from its other two sides.  The gap under the
    end's own outline is filled down to the other part, as a flare weld
    is, when it is small enough all round for a bead to fill."""
    from OCP.BRepAdaptor import BRepAdaptor_Curve
    from OCP.BRepPrimAPI import BRepPrimAPI_MakePrism
    from OCP.BRepTools import BRepTools
    from OCP.GCPnts import GCPnts_AbscissaPoint
    from OCP.gp import gp_Dir, gp_Lin, gp_Pnt, gp_Vec
    from OCP.IntCurvesFace import IntCurvesFace_ShapeIntersector
    from OCP.TopoDS import TopoDS
    for seam in seams_:
        if seam.kind != FILLET:
            continue
        n = seam.na if side == "b" else seam.nb     # the other part's face
        foot = next((f for f, m in end.at(seam.point)
                     if float(np.dot(m, n)) < -0.999), None)
        if foot is None:
            continue
        rays = IntCurvesFace_ShapeIntersector()
        rays.Load(other, 1e-4)
        way = gp_Dir(*map(float, -n))
        most, around = 0.0, 0.0
        for edge in kernel.edges(BRepTools.OuterWire_s(TopoDS.Face_s(foot))):
            curve = BRepAdaptor_Curve(edge)
            around += GCPnts_AbscissaPoint.Length_s(curve)
            first, last = curve.FirstParameter(), curve.LastParameter()
            for k in range(7):
                p = curve.Value(first + (last - first) * (0.01 + 0.98 * k
                                                          / 6.0))
                start = gp_Pnt(*(np.array([p.X(), p.Y(), p.Z()]) + 0.01 * n
                                 + 1e-3 * _inward(foot, p, n)))
                rays.PerformNearest(gp_Lin(start, way), 0.0, 1e4)
                if not rays.NbPnt():
                    return None, 0.0
                most = max(most, rays.WParameter(1) - 0.01)
        covered = sum(s.length for s in seams_)
        if not 0.2 < most <= max(4.0 * size, 10.0) or around <= covered:
            return None, 0.0
        fill = kernel.boolean(BRepPrimAPI_MakePrism(
            foot, gp_Vec(*map(float, -n * (most + 0.01)))).Shape(), other,
            "cut")
        if fill is None or fill.IsNull() or kernel.volume(fill) < 1e-2:
            return None, 0.0
        return fill, around - covered
    return None, 0.0


def _inward(face, p, n) -> np.ndarray:
    """From a point on a face's outline towards its middle, in its plane."""
    box = _box(face)
    d = np.array([(box[i] + box[i + 3]) / 2.0 for i in range(3)]) \
        - np.array([p.X(), p.Y(), p.Z()])
    d = d - float(np.dot(d, n)) * n
    got = _unit(d)
    return got if got is not None else np.zeros(3)


def bead(shape_a, shape_b, size: float, picked_a=(), picked_b=()):
    """(the bead, its seams) between two bodies; ``size`` is the throat."""
    body, found, _flared = lay(shape_a, shape_b, size, picked_a, picked_b)
    return body, found


def lay(shape_a, shape_b, size: float, picked_a=(), picked_b=()):
    """The bead, its seams, and the length of flare weld beside them."""
    found = seams(shape_a, shape_b, picked_a, picked_b)
    if not found:
        apart, way = _apart(shape_a, shape_b)
        if 1e-7 < apart <= bridged(size):
            return _over_gap(shape_a, shape_b, size, picked_a, picked_b,
                             apart, way)
        return None, [], 0.0
    a, b = _Body(shape_a), _Body(shape_b)
    plain, skins = [], []
    for seam in found:
        piece = _lay(seam, a, b, size)
        if piece is not None and kernel.volume(piece) > 1e-3:
            (plain if _simple(seam) else skins).append(piece)
    plain += _corners_turned(found, size)
    if plain:
        whole = kernel.fuse_all(plain) if len(plain) > 1 else plain[0]
        # nothing of it inside either part
        for body in (shape_a, shape_b):
            cut = kernel.boolean(whole, body, "cut")
            if cut is not None and not cut.IsNull() \
                    and kernel.volume(cut) > 0:
                whole = cut
        plain = [whole]
    # A bead skinned along a cope stays a body of its own: it follows both
    # faces as it is, and two of them meeting end to end fuse into one of
    # the two more often than into both.
    pieces = plain + skins
    if not pieces:
        return None, [], 0.0
    flared = 0.0
    if not picked_a and not picked_b:
        for end, other, side in ((b, shape_a, "b"), (a, shape_b, "a")):
            fill, flared = _flare(end, other, found, side, size)
            if fill is not None:
                pieces.append(fill)
                break
    return (pieces[0] if len(pieces) == 1
            else kernel.compound(pieces)), found, flared


def bridged(size: float) -> float:
    """The widest gap between two parts a bead of this throat is laid over:
    what is left in a tack welded joint, not a missing part."""
    return min(2.0, size / 2.0)


def _apart(shape_a, shape_b) -> Tuple[float, np.ndarray]:
    """How far apart two bodies are, and the way from b to a."""
    from OCP.BRepExtrema import BRepExtrema_DistShapeShape
    probe = BRepExtrema_DistShapeShape(shape_a, shape_b)
    if not probe.IsDone() or not probe.NbSolution():
        return 0.0, np.zeros(3)
    p, q = probe.PointOnShape1(1), probe.PointOnShape2(1)
    return probe.Value(), np.array([p.X() - q.X(), p.Y() - q.Y(),
                                    p.Z() - q.Z()])


def _over_gap(shape_a, shape_b, size, picked_a, picked_b, apart, way):
    """A bead over a small fit up gap: laid as if the two were pushed
    together, then run on to where the second really is."""
    shut = kernel.translate(shape_b, tuple(map(float, way)))
    moved = [_shifted(f, way) for f in picked_b]
    body, found, flared = lay(shape_a, shut, size, picked_a, moved)
    if body is None:
        return None, [], 0.0
    if apart > 0.01:
        back = kernel.translate(body, tuple(map(float, -way)))
        body = kernel.fuse_all(kernel.pieces(body) + kernel.pieces(back))
    for part in (shape_a, shape_b):
        cut = kernel.boolean(body, part, "cut")
        if cut is not None and kernel.volume(cut) > 0:
            body = cut
    return body, found, flared


def _shifted(frame, way):
    from OCP.gp import gp_Trsf, gp_Vec
    trsf = gp_Trsf()
    trsf.SetTranslation(gp_Vec(*map(float, way)))
    return _moved(frame, trsf)


def why_not(doc, weld) -> str:
    """Why no bead goes between the two parts of a weld."""
    a, b = _pair(doc, weld)
    apart, _way = _apart(a.placed(), b.placed())
    size = float(weld.get("size", 3.0))
    if apart > bridged(size):
        return ("%s and %s are %.3g mm apart: a bead of throat %.3g goes "
                "over a gap of %.3g mm at most" % (
                    a.label, b.label, apart, size, bridged(size)))
    return ("%s and %s do not meet in a corner a bead fits in"
            % (a.label, b.label))


def _simple(seam: Seam) -> bool:
    from OCP.BRepAdaptor import BRepAdaptor_Curve
    from OCP.GeomAbs import GeomAbs_Circle, GeomAbs_Line
    return BRepAdaptor_Curve(seam.edge).GetType() in (GeomAbs_Line,
                                                      GeomAbs_Circle)


# ----------------------------------------------------- in an assembly

def is_weld(occurrence) -> bool:
    return bool(getattr(occurrence, "weld", None))


def welds_of(doc) -> list:
    return [o for o in doc.occurrences if is_weld(o)]


def _pair(doc, weld):
    return doc.occurrence(int(weld.get("a", 0))), doc.occurrence(
        int(weld.get("b", 0)))


def _state(doc, weld) -> str:
    """What the bead depends on, as text that changes when it has to be
    laid again."""
    a, b = _pair(doc, weld)
    said = [round(float(weld.get("size", 3.0)), 4)]
    for o in (a, b):
        said.append([round(v, 3) for v in kernel.bounding_box(o.shape)])
        said.append(round(kernel.volume(o.shape), 2))
    rel = a.placement.trsf().Inverted().Multiplied(b.placement.trsf())
    said.append([round(rel.Value(r, c), 5) + 0.0
                 for r in (1, 2, 3) for c in (1, 2, 3, 4)])
    said.append([weld.get("faces_a"), weld.get("faces_b")])
    return hashlib.sha1(repr(said).encode()).hexdigest()[:16]


def _make(doc, weld):
    """The bead in a's own coordinates, its seams there and its flare."""
    from .assembly import Attachment
    a, b = _pair(doc, weld)
    rel = a.placement.trsf().Inverted().Multiplied(b.placement.trsf())
    from OCP.TopLoc import TopLoc_Location
    other = b.shape.Moved(TopLoc_Location(rel))
    frames = []
    for occ, held, moved in ((a, weld.get("faces_a"), None),
                             (b, weld.get("faces_b"), rel)):
        mine = []
        for raw in held or ():
            f = doc._frame_for(Attachment.from_dict(raw), occ.shape)
            if f is None:
                raise ValueError("a face it was laid on is gone")
            mine.append(_moved(f, moved) if moved is not None else f)
        frames.append(mine)
    return lay(a.shape, other, float(weld.get("size", 3.0)), *frames)


def _moved(frame, trsf):
    import copy

    from OCP.gp import gp_Pnt, gp_Vec
    out = copy.copy(frame)
    p = gp_Pnt(*frame.origin).Transformed(trsf)
    d = gp_Vec(*frame.direction).Transformed(trsf)
    out.origin = (p.X(), p.Y(), p.Z())
    out.direction = (d.X(), d.Y(), d.Z())
    return out


def _write(doc, occurrence, body) -> None:
    from . import fileio
    from .document import Document
    from .features import NEW_BODY, ImportFeature
    path = doc.component_path(occurrence) or os.path.join(
        doc.base_dir, occurrence.ref.path)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    brep = os.path.splitext(path)[0] + ".brep"
    fileio.write_brep(body, brep)
    part = Document()
    feature = ImportFeature(path=os.path.basename(brep), operation=NEW_BODY)
    feature.name = "Weld Bead"
    part.add_feature(feature)
    part.material = MATERIAL
    part.properties["Description"] = occurrence.name
    part.path = path
    part.rebuild()
    part.save(path)
    doc.library.forget(path)


def _describe(weld, found, flared: float) -> None:
    """What the drawing and the bead report read, kept with the weld."""
    fillets = [s for s in found if s.kind == FILLET]
    main = max(fillets or found, key=lambda s: s.length)
    weld["kind"] = main.kind
    weld["length"] = round(sum(s.length for s in found) + flared, 2)
    weld["at"] = [round(float(v), 4) for v in main.point]
    weld["all_round"] = flared > 0 or _closed(found)


def _closed(found) -> bool:
    """Whether the seams make loops and nothing else."""
    ends = [e for s in found for e in _ends(s)]
    return all(sum(np.linalg.norm(e - o) < 0.01 for o in ends) >= 2
               for e in ends)


def add(doc, a_id: int, b_id: int, size: float = 0.0, faces_a=(),
        faces_b=()) -> Any:
    """A weld between two components: on the faces said, else on every
    seam they make.  ``size`` is the throat a; 0 takes 0.7 of the thinner
    wall, 3 mm at least.  The occurrence that holds it."""
    if not doc.path:
        raise ValueError("save the assembly first: a weld has a file "
                         "beside it")
    a, b = doc.occurrence(a_id), doc.occurrence(b_id)
    if a is None or b is None or a is b:
        raise ValueError("a weld joins two different components")
    if is_weld(a) or is_weld(b):
        raise ValueError("pick the parts, not the bead")
    if a.shape is None or b.shape is None:
        raise ValueError("%s has no body" % (a if a.shape is None
                                             else b).label)
    weld: Dict[str, Any] = {"a": a_id, "b": b_id,
                            "size": float(size) or throat_for(a.shape,
                                                              b.shape)}
    if faces_a:
        weld["faces_a"] = [f.to_dict() for f in faces_a]
    if faces_b:
        weld["faces_b"] = [f.to_dict() for f in faces_b]
    body, found, flared = _make(doc, weld)
    if body is None:
        raise ValueError(why_not(doc, weld))
    _describe(weld, found, flared)
    weld["made"] = _state(doc, weld)
    numbers = [int(o.name.rsplit(" ", 1)[-1]) for o in welds_of(doc)
               if o.name.rsplit(" ", 1)[-1].isdigit()]
    name = "Weld %d" % (max(numbers, default=0) + 1)
    folder = os.path.join(os.path.dirname(os.path.abspath(doc.path)), FOLDER)
    stem = "%s %s" % (os.path.splitext(os.path.basename(doc.path))[0], name)
    path = os.path.join(folder, stem + ".icpart")
    o = doc.place(path)
    o.name = name
    o.grounded = False
    o.follows = a_id
    o.weld = weld
    _write(doc, o, body)
    o.placement = a.placement.copy()
    o.shape = doc.library.shape(path)
    o._built = o.state_key
    doc.modified = True
    return o


def sync(doc) -> List[str]:
    """Lay again every bead whose joint changed; what went wrong."""
    problems = []
    for o in welds_of(doc):
        if o.suppressed:
            continue
        weld = o.weld
        a, b = _pair(doc, weld)
        if a is None or b is None:
            o.error = "a part it joined is no longer here"
            problems.append("%s: %s" % (o.label, o.error))
            continue
        if a.shape is None or b.shape is None or a.suppressed \
                or b.suppressed:
            o.shape = None
            continue
        o.placement = a.placement.copy()
        state = _state(doc, weld)
        if weld.get("made") == state and o.shape is not None:
            continue
        try:
            body, found, flared = _make(doc, weld)
            if body is None:
                raise ValueError("%s and %s no longer meet" % (a.label,
                                                               b.label))
        except Exception as exc:                        # noqa: BLE001
            o.error = str(exc)
            o.shape = None
            problems.append("%s: %s" % (o.label, exc))
            continue
        _describe(weld, found, flared)
        weld["made"] = state
        _write(doc, o, body)
        o.error = ""
        o.shape = doc.library.shape(doc.component_path(o))
        o._built = o.state_key
    return problems


def throat_for(shape_a, shape_b) -> float:
    """0.7 of the thinner of the two walls, 3 mm at least, to the half."""
    walls = []
    for shape in (shape_a, shape_b):
        area = kernel.geometry_properties(shape).get("area_mm2", 0.0)
        if area:
            walls.append(2.0 * kernel.volume(shape) / area)
    return max(3.0, math.floor(0.7 * min(walls, default=3.0) * 2.0) / 2.0)


def set_size(doc, occurrence, size: float) -> None:
    if size <= 0:
        raise ValueError("a bead's throat has to be more than nothing")
    occurrence.weld["size"] = float(size)
    problems = sync(doc)
    if occurrence.error:
        raise ValueError("; ".join(problems))


def weld_frame(frame_doc) -> list:
    """A bead at every joint of a frame that has none yet, sized as the
    weld symbols size them."""
    from . import framework
    of = {m.id: m.occurrence for m in frame_doc.frame.members}
    done = {frozenset((o.weld["a"], o.weld["b"]))
            for o in welds_of(frame_doc)}
    made = []
    for w in framework.weld_points(frame_doc):
        pair = [of.get(m) for m in w.members]
        if None in pair or frozenset(pair) in done:
            continue
        try:
            made.append(add(frame_doc, pair[0], pair[1], w.size))
        except ValueError:
            continue
        done.add(frozenset(pair))
    return made


# ----------------------------------------------------------- the report

def report(doc) -> List[Dict[str, Any]]:
    """Inventor's weld bead report: each bead's size, length and weight."""
    from . import materials
    held = materials.library().material(MATERIAL)
    density = held.density if held else 7.85
    out = []
    for o in welds_of(doc):
        if o.suppressed or o.shape is None:
            continue
        a, b = _pair(doc, o.weld)
        volume = kernel.volume(o.shape)
        out.append({
            "name": o.name, "id": o.id, "kind": o.weld.get("kind", FILLET),
            "throat": o.weld["size"], "length": o.weld.get("length", 0.0),
            "all_round": bool(o.weld.get("all_round")),
            "between": [a.label if a else "?", b.label if b else "?"],
            "volume": round(volume, 1),
            "mass_g": round(volume / 1000.0 * density, 1),
            "at": [round(v, 3) for v in o.placement.apply_point(
                o.weld.get("at", (0, 0, 0)))]})
    return out


def text_of(row: Dict[str, Any]) -> str:
    """A bead as the drawing's weld symbol writes it."""
    from . import drawing as dwg
    return dwg.weld_text(row["kind"], "a%g" % row["throat"]
                         if row["kind"] == FILLET else "", "",
                         ["all_around"] if row["all_round"] else [])


def symbols(doc) -> List[Tuple[Tuple[float, float, float], str]]:
    """Where each weld symbol points and what it says: the beads there
    are, and in a frame the joints that have none yet."""
    rows = report(doc)
    out = [(tuple(r["at"]), text_of(r)) for r in rows]
    if getattr(doc, "frame", None) is not None:
        from . import framework
        of = {m.id: m.occurrence for m in doc.frame.members}
        done = {frozenset((o.weld["a"], o.weld["b"]))
                for o in welds_of(doc)}
        out += [(w.at, w.text()) for w in framework.weld_points(doc)
                if frozenset(of.get(m) for m in w.members) not in done]
    return out


def csv(rows: Sequence[Dict[str, Any]]) -> str:
    lines = ["Weld,Type,Throat a (mm),Length (mm),All round,Between,"
             "Volume (mm3),Mass (g)"]
    for r in rows:
        lines.append('%s,%s,%g,%.1f,%s,"%s",%.1f,%.1f' % (
            r["name"], r["kind"], r["throat"], r["length"],
            "yes" if r["all_round"] else "",
            " + ".join(r["between"]).replace('"', "'"), r["volume"],
            r["mass_g"]))
    return "\n".join(lines) + "\n"
