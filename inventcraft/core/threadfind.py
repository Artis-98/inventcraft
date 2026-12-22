"""Threads found in a solid that came without any: a STEP file's modelled
helix, and plain holes the size of a tap's drill (idea 265).

A helical face is one a screw motion slides along itself: for every point p
of it with normal n, the motion's velocity w x p + v lies in the face, so
n . (w x p + v) = 0. That is linear in the screw (w, v), so a face's own
points say, by least squares, whether there is such a motion and which: its
axis, its lead, and by the lead's sign its hand. Nothing is assumed about
how the file wrote the surface, which every CAD system does its own way.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np

from . import kernel, threads

PLAIN = {"plane", "cylinder", "cone", "sphere", "torus"}


@dataclass
class Found:
    """One thread: where it is, its size, and the faces it is made of."""
    origin: Tuple[float, float, float]      # on the axis, where it starts
    axis: Tuple[float, float, float]
    length: float
    lead: float
    inner: float                            # radii
    outer: float
    internal: bool
    left_hand: bool
    faces: List[Any] = field(default_factory=list, repr=False)
    # the outline over the thread, (along, radius): a tip's chamfer
    profile: List[Tuple[float, float]] = field(default_factory=list,
                                               repr=False)
    size: Optional[threads.Size] = None
    pitch: float = 0.0
    starts: int = 1

    @property
    def designation(self) -> str:
        if self.size is None or self.size.standard == threads.CUSTOM:
            return "%.4g x %.4g" % (2 * self.outer, self.pitch)
        return threads.designation(self.size, self.pitch)

    def to_dict(self) -> Dict[str, Any]:
        out = {"size": self.designation,
               "standard": self.size.standard if self.size else "",
               "internal": self.internal, "pitch": round(self.pitch, 4),
               "major_mm": round(2 * self.outer, 4),
               "minor_mm": round(2 * self.inner, 4),
               "length": round(self.length, 3),
               "at": [round(c, 4) for c in self.origin],
               "axis": [round(c, 5) for c in self.axis],
               "left_hand": self.left_hand, "faces": len(self.faces)}
        if self.starts > 1:
            out["starts"] = self.starts
        return out


def _samples(face, n: int = 7) -> Tuple[np.ndarray, np.ndarray]:
    """Points of a face and its outward normals there."""
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.BRepTools import BRepTools
    from OCP.BRepTopAdaptor import BRepTopAdaptor_FClass2d
    from OCP.gp import gp_Pnt, gp_Pnt2d, gp_Vec
    from OCP.TopAbs import TopAbs_OUT, TopAbs_REVERSED
    from OCP.TopoDS import TopoDS
    f = TopoDS.Face_s(face)
    surf = BRepAdaptor_Surface(f)
    u0, u1, v0, v1 = BRepTools.UVBounds_s(f)
    inside = BRepTopAdaptor_FClass2d(f, 1e-7)
    flip = -1.0 if f.Orientation() == TopAbs_REVERSED else 1.0
    pts, normals = [], []
    p, du, dv = gp_Pnt(), gp_Vec(), gp_Vec()
    # a thread's face is long one way: more samples that way
    longer = n * 6
    for a in np.linspace(0.02, 0.98, longer):
        for b in np.linspace(0.04, 0.96, n):
            for u, v in ((u0 + (u1 - u0) * a, v0 + (v1 - v0) * b),
                         (u0 + (u1 - u0) * b, v0 + (v1 - v0) * a)):
                if inside.Perform(gp_Pnt2d(u, v)) == TopAbs_OUT:
                    continue
                surf.D1(u, v, p, du, dv)
                normal = du.Crossed(dv)
                size = normal.Magnitude()
                if size < 1e-12:
                    continue
                pts.append((p.X(), p.Y(), p.Z()))
                normals.append((normal.X() / size * flip,
                                normal.Y() / size * flip,
                                normal.Z() / size * flip))
    return np.asarray(pts, float), np.asarray(normals, float)


def screw_of(pts: np.ndarray, normals: np.ndarray
             ) -> Optional[Tuple[np.ndarray, np.ndarray, float]]:
    """The screw motion a face slides along itself by: (a point of its
    axis, the axis, the lead; positive for a right hand thread); None when
    there is none, or it is a turn or a shift only, or not the only one
    (a cylinder slides every way)."""
    if len(pts) < 12:
        return None
    middle = pts.mean(axis=0)
    scale = float(np.linalg.norm(pts - middle, axis=1).max())
    if scale < 1e-6:
        return None
    local = (pts - middle) / scale
    rows = np.hstack([np.cross(local, normals), normals])
    _u, s, vt = np.linalg.svd(rows, full_matrices=False)
    size = math.sqrt(len(rows))
    if s[-1] / size > 2e-3 or s[-2] / size < 4 * max(s[-1] / size, 5e-4):
        return None
    w, v = vt[-1][:3], vt[-1][3:]
    turn = float(np.linalg.norm(w))
    if turn < 1e-3:
        return None                             # a shift: an extrusion
    axis = w / turn
    lead = float(w.dot(v)) / turn ** 2 * 2.0 * math.pi * scale
    if abs(lead) < 1e-3 * scale:
        return None                             # a turn: a revolved face
    foot = np.cross(w, v) / turn ** 2 * scale + middle
    if axis[int(np.argmax(np.abs(axis)))] < 0:
        axis = -axis
    return foot, axis, lead


def _radii(pts, foot, axis) -> Tuple[np.ndarray, np.ndarray]:
    off = pts - foot
    along = off.dot(axis)
    return np.linalg.norm(off - along[:, None] * axis, axis=1), along


def find(shape) -> List[Found]:
    """Every modelled thread of a shape, with the size it matches."""
    from .kernel import TopAbs_FACE, explore
    groups: List[Dict[str, Any]] = []
    for face in explore(shape, TopAbs_FACE):
        if _kind(face) in PLAIN:
            continue
        pts, normals = _samples(face)
        got = screw_of(pts, normals)
        if got is None:
            continue
        foot, axis, lead = got
        if abs(lead) > 60:
            continue                            # a drill's or a gear's twist
        for g in groups:
            r, _t = _radii(foot[None], g["foot"], g["axis"])
            near = 0.02 * g["reach"] + 1e-3
            if abs(abs(axis.dot(g["axis"])) - 1) < 1e-4 and r[0] < near \
                    and abs(lead - g["lead"]) < 0.02 * abs(lead):
                # the same helix further along: one thread. The same axis
                # further than a few turns away is another
                along = (pts - g["foot"]).dot(g["axis"])
                gap = max(along.min() - g["to"], g["from"] - along.max())
                if gap > 2.5 * abs(lead):
                    continue
                g["pts"].append(pts)
                g["normals"].append(normals)
                g["faces"].append(face)
                g["from"] = min(g["from"], along.min())
                g["to"] = max(g["to"], along.max())
                break
        else:
            along = (pts - foot).dot(axis)
            r, _t = _radii(pts, foot, axis)
            groups.append({"foot": foot, "axis": axis, "lead": lead,
                           "reach": float(r.max()), "pts": [pts],
                           "normals": [normals], "faces": [face],
                           "from": along.min(), "to": along.max()})
    out = []
    for g in groups:
        thread = _read(shape, g)
        if thread is not None:
            out.append(thread)
    out.sort(key=lambda t: (-t.outer, t.origin))
    return out


def _kind(face) -> str:
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.GeomAbs import GeomAbs_SurfaceType as T
    from OCP.TopoDS import TopoDS
    return {T.GeomAbs_Plane: "plane", T.GeomAbs_Cylinder: "cylinder",
            T.GeomAbs_Cone: "cone", T.GeomAbs_Sphere: "sphere",
            T.GeomAbs_Torus: "torus"}.get(
        BRepAdaptor_Surface(TopoDS.Face_s(face)).GetType(), "other")


def _read(shape, g) -> Optional[Found]:
    # the whole group's points say the axis better than one face's
    pts, normals = np.vstack(g["pts"]), np.vstack(g["normals"])
    better = screw_of(pts, normals)
    foot, axis, lead = better if better is not None else (
        g["foot"], g["axis"], g["lead"])
    foot, axis = _true_axis(shape, foot, axis, g["reach"])
    r, along = _radii(pts, foot, axis)
    edge_pts = np.array([kernel.vertex_point(v) for f in g["faces"]
                         for v in kernel.vertices(f)], float)
    if len(edge_pts):
        er, ea = _radii(edge_pts, foot, axis)
        r, along = np.concatenate([r, er]), np.concatenate([along, ea])
    inner, outer = float(r.min()), float(r.max())
    lead_size = abs(lead)
    if outer - inner < 0.15 * lead_size / 4 or outer < 0.3 \
            or outer - inner > 0.6 * outer:
        return None                         # a groove, a coil or a fin
    start, end = float(along.min()), float(along.max())
    if end - start < 0.8 * lead_size:
        return None
    # the part's own ends and crests, exact, in place of the samples' ones:
    # a face a hair off another is what a boolean cannot take
    start, end, inner, outer = _snapped(shape, foot, axis, start, end,
                                        inner, outer, lead_size)
    # inside or out: which side of the flanks the metal is
    internal = _metal_outside(shape, foot, axis, inner, outer,
                              (start + end) / 2.0)
    origin = foot + axis * start
    pitch, starts, size = _size(outer, inner, lead_size, internal)
    # the outline the crests keep to, for a tip's chamfer
    env = _outline(r, along - start, end - start, lead_size, internal,
                   inner, outer)
    return Found(tuple(float(c) + 0.0 for c in np.round(origin, 9)),
                 tuple(float(c) for c in axis), end - start,
                 lead_size, inner, outer, internal, lead < 0, g["faces"],
                 env, size, pitch, starts)


def _true_axis(shape, foot, axis, reach):
    """The axis of a round face of the part that lies on this one, which
    is exact; else this one, tidied where it is nearly along X, Y or Z."""
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.TopoDS import TopoDS
    best = None
    for face in kernel.explore(shape, kernel.TopAbs_FACE):
        kind = _kind(face)
        if kind not in ("cylinder", "cone"):
            continue
        surf = BRepAdaptor_Surface(TopoDS.Face_s(face))
        ax = (surf.Cylinder() if kind == "cylinder" else surf.Cone()).Axis()
        way, at = ax.Direction(), ax.Location()
        d = np.array((way.X(), way.Y(), way.Z()))
        p = np.array((at.X(), at.Y(), at.Z()))
        lean = 1.0 - abs(float(d.dot(axis)))
        if lean > 1e-6:
            continue
        off = float(_radii(foot[None], p, d)[0][0])
        if off < 2e-3 * reach + 1e-4 and (best is None or off < best[0]):
            best = (off, p, d if d.dot(axis) > 0 else -d)
    if best is not None:
        _off, p, d = best
        return p + d * float((foot - p).dot(d)), d
    axis = np.where(np.abs(axis) < 1e-4, 0.0, axis)
    axis = axis / np.linalg.norm(axis)
    foot = foot - axis * float(foot.dot(axis))
    near = np.round(foot, 3)
    return np.where(np.abs(foot - near) < 1e-4 * reach + 1e-5, near,
                    foot), axis


def _snapped(shape, foot, axis, start, end, inner, outer, lead):
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.TopoDS import TopoDS
    slack = 0.01 * lead + 1e-3
    found = {"start": start, "end": end, "inner": inner, "outer": outer}

    def take(value, *names):
        for name in names:
            old = {"start": start, "end": end, "inner": inner,
                   "outer": outer}[name]
            if abs(value - old) < min(slack, abs(found[name] - old)
                                      or slack):
                found[name] = value
    for face in kernel.explore(shape, kernel.TopAbs_FACE):
        kind = _kind(face)
        if kind not in ("plane", "cylinder"):
            continue
        surf = BRepAdaptor_Surface(TopoDS.Face_s(face))
        what = surf.Plane() if kind == "plane" else surf.Cylinder()
        way, at = what.Axis().Direction(), what.Axis().Location()
        d = np.array((way.X(), way.Y(), way.Z()))
        p = np.array((at.X(), at.Y(), at.Z()))
        if 1.0 - abs(float(d.dot(axis))) > 1e-9:
            continue
        if kind == "plane":
            take(float((p - foot).dot(axis)), "start", "end")
        elif _radii(p[None], foot, axis)[0][0] < 1e-5:
            take(what.Radius(), "inner", "outer")
    return found["start"], found["end"], found["inner"], found["outer"]


def _metal_outside(shape, foot, axis, inner, outer, at) -> bool:
    from OCP.BRepClass3d import BRepClass3d_SolidClassifier
    from OCP.gp import gp_Pnt
    from OCP.TopAbs import TopAbs_IN
    side = np.cross(axis, (0.0, 0.0, 1.0) if abs(axis[2]) < 0.9
                    else (1.0, 0.0, 0.0))
    side /= np.linalg.norm(side)
    other = np.cross(axis, side)
    gap = 0.15 * (outer - inner) + 1e-3
    votes = 0
    asked = BRepClass3d_SolidClassifier(shape)
    for k in range(6):
        way = side * math.cos(k * 1.05) + other * math.sin(k * 1.05)
        for radius, vote in ((outer + gap, 1), (max(inner - gap, 1e-3), -1)):
            p = foot + axis * at + way * radius
            asked.Perform(gp_Pnt(*[float(c) for c in p]), 1e-6)
            if asked.State() == TopAbs_IN:
                votes += vote
    return votes > 0


def _size(outer, inner, lead, internal
          ) -> Tuple[float, int, threads.Size]:
    """The standard thread these measures are nearest to. A printed or a
    toleranced thread is a little off its size, so the pitch, which is
    exact, chooses among the sizes near it."""
    best = None
    for standard in (threads.METRIC, threads.PIPE):
        for size in threads.sizes(standard):
            for pitch in size.pitches:
                for starts in (1, 2, 3, 4):
                    if abs(lead - pitch * starts) > 0.012 * lead:
                        continue
                    # how far off is the thread, against its own depth
                    off = abs(2 * outer - size.diameter) / (1.0825 * pitch)
                    if starts > 1:
                        depth = (outer - inner) / (0.6134 * pitch)
                        if not 0.6 < depth < 1.45:
                            continue
                        off += 0.3
                    if off < 0.75 and (best is None or off < best[0]):
                        best = (off, pitch, starts, size)
    if best is not None:
        return best[1], best[2], best[3]
    return lead, 1, threads.Size(threads.CUSTOM, threads.CUSTOM, 2 * outer,
                                 lead, (lead,))


def _outline(r, along, length, lead, internal, inner, outer):
    """(along, radius) of what the crests touch: straight, but for a
    chamfer at either end."""
    crest = inner if internal else outer
    deep = outer - inner
    pick = np.min if internal else np.max

    def end(from_far: bool):
        t = length - along if from_far else along
        first = r[t < 0.12 * lead]
        if not len(first):
            return None
        there = float(pick(first))
        if abs(there - crest) < 0.12 * deep:
            return None
        reached = t[np.abs(r - crest) < 0.03 * deep + 1e-6]
        if not len(reached):
            return None
        # where a full turn's crest begins, less the turn it needs
        return there, float(min(max(reached.min(), 0.02 * lead),
                                length / 3.0))
    out = []
    near, far = end(False), end(True)
    if near:
        out += [(0.0, near[0]), (near[1], crest)]
    else:
        out.append((0.0, crest))
    if far:
        out += [(length - far[1], crest), (length, far[0])]
    else:
        out.append((length, crest))
    return out


def filled(shape, found: Sequence[Found]):
    """The shape with those threads made plain round again: a shaft at its
    crests, a hole at its own, with what chamfers its ends had.

    The band the thread is in is cut away whole and put back plain. To
    fill the grooves instead leaves the kernel to match a helix to a
    cylinder it touches all the way round, and it gets that wrong."""
    result = shape
    for t in found:
        before = kernel.volume(result)
        ring = _ring(t)
        deep = t.outer - t.inner
        if t.internal:
            band = kernel.cylinder(t.outer + 0.2 * deep, t.length, t.origin,
                                   t.axis)
        else:
            band = kernel.boolean(
                kernel.cylinder(t.outer + 0.2 * deep, t.length, t.origin,
                                t.axis),
                kernel.cylinder(_back(t), t.length, t.origin, t.axis), "cut")
        plain = kernel.unify(kernel.boolean(
            kernel.boolean(result, band, "cut"), ring, "join"))
        gained = kernel.volume(plain) - before
        most = math.pi * (t.outer ** 2 - t.inner ** 2) * t.length
        if not kernel.is_valid(plain) or len(kernel.solids(plain)) != len(
                kernel.solids(result)) or not 0.05 * most < gained < most:
            raise kernel.KernelError(
                "the thread %s could not be made plain" % t.designation)
        result = plain
    return result


def _back(t: Found) -> float:
    """How deep the band goes: past the root, so no sliver is left."""
    deep = t.outer - t.inner
    return t.outer + 0.2 * deep if t.internal \
        else max(t.inner - 0.2 * deep, 0.2 * t.inner)


def crossed(shape, t: Found) -> bool:
    """Whether something else is cut through the thread, a cross hole or a
    flat: making it plain would fill that too."""
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.TopoDS import TopoDS
    o, d = np.asarray(t.origin, float), np.asarray(t.axis, float)
    small = 0.02 * (t.outer - t.inner) + 1e-3
    for face in kernel.explore(shape, kernel.TopAbs_FACE):
        kind = _kind(face)
        if kind not in ("plane", "cylinder", "cone"):
            continue
        surf = BRepAdaptor_Surface(TopoDS.Face_s(face))
        axis = {"plane": surf.Plane, "cylinder": surf.Cylinder,
                "cone": surf.Cone}[kind]().Axis()
        way, at = axis.Direction(), axis.Location()
        if abs(abs(np.dot((way.X(), way.Y(), way.Z()), d)) - 1) < 1e-4:
            if kind == "plane":
                continue
            r, _t = _radii(np.array([[at.X(), at.Y(), at.Z()]]), o, d)
            if r[0] < small:
                continue
        pts, _n = _samples(face, 3)
        if len(pts):
            r, along = _radii(pts, o, d)
            if np.any((r > t.inner + small) & (r < t.outer - small)
                      & (along > small) & (along < t.length - small)):
                return True
    return False


def _ring(t: Found):
    """What fills the grooves: a ring from under the root to the crests."""
    from OCP.BRepBuilderAPI import (BRepBuilderAPI_MakeFace,
                                    BRepBuilderAPI_MakePolygon)
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeRevol
    from OCP.gp import gp_Ax1, gp_Dir, gp_Pnt
    o, d = np.asarray(t.origin, float), np.asarray(t.axis, float)
    side = np.cross(d, (0.0, 0.0, 1.0) if abs(d[2]) < 0.9
                    else (1.0, 0.0, 0.0))
    side /= np.linalg.norm(side)
    back = _back(t)
    outline = list(t.profile)
    poly = BRepBuilderAPI_MakePolygon()
    for along, radius in [(0.0, back)] + outline + [(t.length, back)]:
        if along == 0.0 and radius == back and outline[0][1] == back:
            continue
        p = o + d * along + side * radius
        poly.Add(gp_Pnt(*[float(c) for c in p]))
    poly.Close()
    face = BRepBuilderAPI_MakeFace(poly.Wire(), True).Face()
    return BRepPrimAPI_MakeRevol(
        face, gp_Ax1(gp_Pnt(*[float(c) for c in o]),
                     gp_Dir(*[float(c) for c in d]))).Shape()


def drilled(shape) -> List[Dict[str, Any]]:
    """Plain round holes whose diameter is a metric tap's drill, or the
    minor diameter other CAD draws a tapped hole at: what may have been a
    thread before the STEP file dropped it. A guess: 4.2 is M5's drill
    and may be just a hole, so these are offered, never taken."""
    out = []
    for face in kernel.explore(shape, kernel.TopAbs_FACE):
        if _kind(face) != "cylinder":
            continue
        mark = threads.mark_for_face(face)
        if mark is None or not mark.internal:
            continue
        d = 2.0 * mark.radius
        for size in threads.sizes(threads.METRIC):
            p = size.pitches[0]
            drill, minor = size.diameter - p, size.diameter - 1.0825 * p
            if abs(d - drill) < 0.021 + 0.002 * d \
                    or abs(d - minor) < 0.021 + 0.002 * d:
                out.append({"face": face, "size": size, "pitch": p,
                            "diameter": d, "length": mark.length,
                            "origin": mark.origin, "axis": mark.axis})
                break
    return out


# -------------------------------------------------------- in a document

def in_document(document, body: Optional[str] = None
                ) -> List[Tuple[str, Found]]:
    """(solid, thread) for every modelled thread of the part."""
    out = []
    for b in document.bodies:
        if b.valid and (body is None or b.name == body):
            out += [(b.name, t) for t in find(b.shape)]
    return out


def turn_into_features(document, found: Sequence[Tuple[str, Found]],
                       holes: Sequence[Dict[str, Any]] = ()
                       ) -> Dict[str, Any]:
    """The threads as Thread features: the modelled helix taken off, the
    round face it leaves carrying the thread. Same threads share one
    feature. ``holes`` are ``drilled`` ones to be threads as well, left as
    they are. The document is rebuilt; one undo step is the caller's."""
    from .features import PlainThreadsFeature, ThreadFeature
    made = []
    kept = []
    plain = None
    if found:
        plain = PlainThreadsFeature()
        plain.threads = []
        for solid, t in found:
            owner = next((b for b in document.bodies if b.name == solid),
                         None)
            if owner is None or crossed(owner.shape, t):
                kept.append(t)
                continue
            plain.threads.append(dict(_stored(t), solid=solid))
        if plain.threads:
            document.add_feature(plain)
            document.rebuild()
            if plain.id in document.last_report.errors:
                why = document.last_report.errors[plain.id]
                document.remove_feature(plain.id)
                document.rebuild()
                raise kernel.KernelError(why)
            made.append(plain)
    rows = [(t, None) for _s, t in found if t not in kept] + [
        (None, h) for h in holes]
    alike: Dict[Tuple, ThreadFeature] = {}
    shape = document.shape
    faces = [(f, threads.mark_for_face(f)) for f in kernel.explore(
        shape, kernel.TopAbs_FACE) if _kind(f) == "cylinder"]
    for t, hole in rows:
        if t is not None:
            o, d = np.asarray(t.origin), np.asarray(t.axis)
            crest = t.inner if t.internal else t.outer
            along0, run = 0.0, t.length
            size, pitch, left = t.size, t.pitch, t.left_hand
            name, inside = t.designation, t.internal
        else:
            o, d = np.asarray(hole["origin"]), np.asarray(hole["axis"])
            crest, along0, run = hole["diameter"] / 2, 0.0, hole["length"]
            size, pitch, left = hole["size"], hole["pitch"], False
            name, inside = threads.designation(size, pitch), True
        pick = None
        for f, m in faces:
            if m is None or m.internal != inside or abs(
                    m.radius - crest) > 1e-4:
                continue
            fo, fd = np.asarray(m.origin), np.asarray(m.axis)
            if 1 - abs(fd.dot(d)) > 1e-6 or _radii(
                    fo[None], o, d)[0][0] > 1e-4:
                continue
            # where the thread runs, along the face's own axis
            a = float((o + d * along0 - fo).dot(fd))
            b = float((o + d * (along0 + run) - fo).dot(fd))
            lo, hi = max(min(a, b), 0.0), min(max(a, b), m.length)
            if hi - lo > 0.3 * run:
                pick = (f, lo, hi - lo, m.length)
                break
        if pick is None:
            continue
        face, offset, length, whole = pick
        full = offset < 1e-3 and whole - length < 1e-3
        key = (name, left, inside, full or (round(offset, 3),
                                            round(length, 3)))
        feature = alike.get(key)
        if feature is None:
            feature = alike[key] = ThreadFeature()
            feature.name = "%s %s" % (name, "tapped" if inside else "thread")
            feature.standard, feature.designation = size.standard, name
            feature.diameter, feature.pitch = float(size.diameter), float(
                pitch)
            feature.left_hand = left
            feature.full_length = full
            feature.offset = "%.6g" % offset
            feature.length = "%.6g" % length
        feature.refs.capture_from(shape, "face", [face])
    for feature in alike.values():
        document.add_feature(feature)
        made.append(feature)
    document.rebuild()
    return {"made": made, "left": kept,
            "threads": sum(len(f.refs) for f in alike.values())}


def _stored(t: Found) -> Dict[str, Any]:
    return {"origin": list(t.origin), "axis": list(t.axis),
            "length": t.length, "lead": t.lead, "inner": t.inner,
            "outer": t.outer, "internal": t.internal,
            "left_hand": t.left_hand,
            "profile": [list(p) for p in t.profile],
            "size": t.designation}


def from_stored(d: Dict[str, Any]) -> Found:
    size = threads.Size(threads.CUSTOM, str(d.get("size", "")),
                        2 * float(d["outer"]), float(d["lead"]))
    return Found(tuple(d["origin"]), tuple(d["axis"]), float(d["length"]),
                 float(d["lead"]), float(d["inner"]), float(d["outer"]),
                 bool(d["internal"]), bool(d.get("left_hand")), [],
                 [tuple(p) for p in d["profile"]], size, float(d["lead"]))
