"""Inventor's Draft: faces leaned so a moulded part comes out.

Each face turns about the line where a plane crosses it, which stays as it
was: a fixed plane, or, picked edge by edge, a plane through each edge.
The plane also says which way the part is pulled out.  A positive angle
takes material away the way it is pulled.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any, Dict, List, Sequence, Tuple

from OCP.gp import gp_Pln
from OCP.TopoDS import TopoDS

from . import kernel
from .features import (BuildContext, Feature, FeatureError,
                       plane_from_face)
from .kernel import KernelError
from .naming import RefSet

NEAR = 1e-6
# a face this near square to the pull has no line to turn about
SQUARE = math.cos(math.radians(0.5))


def _dot(a, b) -> float:
    return sum(p * q for p, q in zip(a, b))


def _out(face, p) -> Tuple[float, float, float]:
    """The way a face looks at the point of it nearest to ``p``."""
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.BRepLProp import BRepLProp_SLProps
    from OCP.GeomAPI import GeomAPI_ProjectPointOnSurf
    from OCP.BRep import BRep_Tool
    from OCP.TopAbs import TopAbs_REVERSED
    face = TopoDS.Face_s(face)
    u, v = GeomAPI_ProjectPointOnSurf(
        kernel.pnt(p), BRep_Tool.Surface_s(face)).LowerDistanceParameters()
    n = BRepLProp_SLProps(BRepAdaptor_Surface(face), u, v, 1, 1e-9).Normal()
    s = -1.0 if face.Orientation() == TopAbs_REVERSED else 1.0
    return (s * n.X(), s * n.Y(), s * n.Z())


def _same(a, b) -> bool:
    return a.IsSame(b)


def _within(face, faces) -> bool:
    return any(_same(face, f) for f in faces)


def _smooth_beside(shape, faces) -> List[Any]:
    """The faces not picked that run smoothly into those that are."""
    out: List[Any] = []
    for face in faces:
        for edge in kernel.edges(face):
            at = kernel.edge_middle(edge)
            for other in kernel.faces_beside(shape, edge):
                if _within(other, faces) or _within(other, out):
                    continue
                try:
                    if _dot(_out(face, at), _out(other, at)) > 1 - 1e-6:
                        out.append(other)
                except Exception:                       # noqa: BLE001
                    continue
    return out


def _lean(shape, jobs):
    """The faces leaned: ``jobs`` is (face, pull, angle, point)."""
    from OCP.BRepOffsetAPI import BRepOffsetAPI_DraftAngle
    mk = BRepOffsetAPI_DraftAngle(shape)
    for face, pull, angle, at in jobs:
        try:
            mk.Add(TopoDS.Face_s(face), kernel.direction(pull),
                   math.radians(angle),
                   gp_Pln(kernel.pnt(at), kernel.direction(pull)))
            fine = mk.AddDone()
        except Exception:                               # noqa: BLE001
            fine = False
        if not fine:
            raise KernelError(
                "one of the faces cannot be drafted: only flat, round and "
                "conical ones can, not square to the pull direction")
    try:
        mk.Build()
        done = mk.IsDone()
    except Exception:                                   # noqa: BLE001
        done = False
    if not done:
        raise KernelError("the angle is probably too large for these faces")
    result, healed = kernel.check_h(mk.Shape(), "Draft")

    def image(face):
        try:
            return [mk.ModifiedShape(face)]
        except Exception:                               # noqa: BLE001
            return [face]
    return result, kernel.History(
        image=image, generated=lambda _sub: []).then(healed)


def _round_of(shape, blend, faces):
    """A round between a picked face and one other: its radius and that
    other face.  None for anything else."""
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.GeomAbs import GeomAbs_Cylinder
    surface = BRepAdaptor_Surface(TopoDS.Face_s(blend))
    if surface.GetType() != GeomAbs_Cylinder:
        return None
    mine, others = [], []
    for other in _smooth_beside(shape, [blend]):
        (mine if _within(other, faces) else others).append(other)
    if len(mine) != 1 or len(others) != 1 \
            or kernel.face_normal(mine[0]) is None \
            or kernel.face_normal(others[0]) is None:
        return None
    return surface.Cylinder().Radius(), mine[0], others[0]


def _without_rounds(shape, jobs, blends):
    """The faces leaned with the rounds beside them taken off first and
    made again after, so that only what was picked leans."""
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Defeaturing
    faces = [j[0] for j in jobs]
    rounds = [_round_of(shape, b, faces) for b in blends]
    if not all(rounds):
        return None
    off = BRepAlgoAPI_Defeaturing()
    off.SetShape(shape)
    for b in blends:
        off.AddFaceToRemove(b)
    off.SetRunParallel(False)
    off.Build()
    if not off.IsDone() or len(kernel.faces(off.Shape())) != \
            len(kernel.faces(shape)) - len(blends):
        return None
    sharp, went = off.Shape(), kernel.algo_history(off)

    def one(history, face):
        got = history.image(face)
        return got[0] if len(got) == 1 else None

    moved = [(one(went, f), p, a, at) for f, p, a, at in jobs]
    if any(m[0] is None for m in moved):
        return None
    result, hist = _lean(sharp, moved)
    whole = went.then(hist)
    for radius, mine, other in rounds:
        a, b = one(whole, mine), one(whole, other)
        if a is None or b is None:
            return None
        between = [e for e in kernel.edges(result)
                   if all(_within(f, kernel.faces_beside(result, e))
                          for f in (a, b))]
        if not between:
            return None
        result, more = kernel.fillet_h(
            result, [TopoDS.Edge_s(e) for e in between], radius,
            search=False)
        whole = whole.then(more)
    return result, whole


def lean(shape, jobs):
    """``jobs`` faces of a solid leaned, and the history of its faces."""
    blends = _smooth_beside(shape, [j[0] for j in jobs])
    if not blends:
        return _lean(shape, jobs)
    try:
        made = _without_rounds(shape, jobs, blends)
    except KernelError:
        made = None
    if made is None:
        raise KernelError(
            "the picked faces run smoothly into others, which would lean "
            "with them: pick those as well")
    return made


def _halves(shape, origin, normal):
    """The two sides of a plane, and what each made of the faces."""
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Common
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeHalfSpace
    flat = BRepBuilderAPI_MakeFace(gp_Pln(
        kernel.pnt(origin), kernel.direction(normal))).Face()
    out = []
    for way in (1.0, -1.0):
        side = BRepPrimAPI_MakeHalfSpace(flat, kernel.pnt(
            [o + way * n for o, n in zip(origin, normal)])).Solid()
        mk = BRepAlgoAPI_Common(shape, side)
        if not mk.IsDone() or not kernel.explore(
                mk.Shape(), kernel.TopAbs_SOLID):
            out.append(None)
            continue
        out.append((mk.Shape(), kernel.algo_history(mk),
                    [way * n for n in normal]))
    return out


def lean_both(shape, faces, origin, normal, up: float, down: float):
    """Leaned away from the plane on each side of it, as from the parting
    line of a mould."""
    made = None
    for half, angle in zip(_halves(shape, origin, normal), (up, down)):
        if half is None:
            continue
        piece, history, pull = half
        there = kernel.faces(piece)
        jobs = [(f, pull, angle, origin) for face in faces
                for f in history.image(face) if _within(f, there)]
        if jobs:
            piece = lean(piece, jobs)[0]
        made = piece if made is None else kernel.boolean(
            made, piece, "join")
    return made


@dataclass
class FaceDraftFeature(Feature):
    type_name: str = "face_draft"
    icon: str = "face_draft"
    name: str = "Draft"
    mode: str = "plane"         # plane: a fixed plane / edge: fixed edges
    plane: str = "XY"           # what stays, and the pull is square to it
    plane_ref: RefSet = field(default_factory=RefSet)
    flip: bool = False          # pulled the other way
    faces: RefSet = field(default_factory=RefSet)
    edges: RefSet = field(default_factory=RefSet)
    angle: str = "2.5"
    both: bool = False          # away from the plane on each side of it
    angle2: str = ""            # the other side's own; "" for the same

    def pull(self, ctx: BuildContext):
        """(point, direction) of the plane and the way out."""
        if len(self.plane_ref):
            found, _lost = self.plane_ref.resolve_all(ctx.shape)
            plane = plane_from_face(found[0]) if found else None
            if plane is None:
                raise FeatureError("%s: the face it is measured from is "
                                   "gone or not flat" % self.name)
        else:
            plane = ctx.planes.get(self.plane)
            if plane is None:
                raise FeatureError("%s: plane %s no longer exists"
                                   % (self.name, self.plane))
        s = -1.0 if self.flip else 1.0
        return tuple(plane.origin), [s * c for c in plane.normal]

    def _angle(self, ctx, said, what: str) -> float:
        value = ctx.evaluate(said, "%s %s" % (self.name, what))
        if abs(value) < 1e-9:
            raise FeatureError("%s: the angle is zero" % self.name)
        if abs(value) >= 89.0:
            raise FeatureError("%s: the angle must be under 89 degrees"
                               % self.name)
        return value

    def _picked(self, ctx, refs, noun: str):
        found, lost = refs.resolve_all(ctx.shape)
        if lost:
            ctx.log.append("%s: %d %s(s) could not be found"
                           % (self.name, len(lost), noun))
        if not found:
            raise FeatureError("%s: no %ss selected" % (self.name, noun))
        return found

    def _by_edge(self, shape, edge, pull, angle):
        """The faces that turn about an edge, which stays."""
        ends = list(kernel.edge_ends(edge)) + [kernel.edge_middle(edge)]
        heights = [_dot(p, pull) for p in ends]
        if max(heights) - min(heights) > 1e-4:
            raise KernelError("a fixed edge must lie square to the pull "
                              "direction")
        at = ends[-1]
        out = [(f, pull, angle, at) for f in kernel.faces_beside(shape, edge)
               if abs(_dot(_out(f, at), pull)) < SQUARE]
        if not out:
            raise KernelError("no face beside the fixed edge can lean")
        return out

    def build(self, ctx: BuildContext) -> None:
        ctx.require_shape(self.name)
        origin, pull = self.pull(ctx)
        angle = self._angle(ctx, self.angle, "angle")
        by_edge = self.mode == "edge"
        picked = self._picked(ctx, self.edges if by_edge else self.faces,
                              "edge" if by_edge else "face")
        both = self.both and not by_edge
        other = self._angle(ctx, self.angle2, "second angle") \
            if both and str(self.angle2).strip() else angle
        try:
            for owner, mine in ctx.by_owner(picked, self.name):
                if both:
                    owner.shape = lean_both(owner.shape, mine, origin, pull,
                                            angle, other)
                    continue
                jobs: List[Any] = []
                for sub in mine:
                    for job in (self._by_edge(owner.shape, sub, pull, angle)
                                if by_edge
                                else [(sub, pull, angle, origin)]):
                        if not _within(job[0], [j[0] for j in jobs]):
                            jobs.append(job)
                old = ctx.tags_of(owner)
                result, hist = lean(owner.shape, jobs)
                owner.tags = ctx.carry(old, hist, result)
                owner.shape = result
        except KernelError as exc:
            raise FeatureError("%s: %s" % (self.name, exc)) from exc

    def summary(self) -> str:
        what = "%d edge(s)" % len(self.edges) if self.mode == "edge" \
            else "%d face(s)" % len(self.faces)
        return "%s: %s deg on %s" % (self.name, self.angle, what)

    def field_dict(self) -> Dict[str, Any]:
        out: Dict[str, Any] = {
            "mode": self.mode, "plane": self.plane,
            "plane_ref": self.plane_ref.to_list(), "flip": self.flip,
            "faces": self.faces.to_list(), "edges": self.edges.to_list(),
            "angle": self.angle}
        if self.both:
            out["both"], out["angle2"] = True, self.angle2
        return out

    def load_fields(self, data: Dict[str, Any]) -> None:
        self.mode = "edge" if data.get("mode") == "edge" else "plane"
        self.plane = str(data.get("plane", "XY"))
        self.plane_ref = RefSet.from_list(data.get("plane_ref", []))
        self.flip = bool(data.get("flip", False))
        self.faces = RefSet.from_list(data.get("faces", []))
        self.edges = RefSet.from_list(data.get("edges", []))
        self.angle = str(data.get("angle", "2.5"))
        self.both = bool(data.get("both", False))
        self.angle2 = str(data.get("angle2", "") or "")


DRAFT_FEATURES: Sequence[type] = (FaceDraftFeature,)


def _register() -> None:
    from . import features
    for cls in DRAFT_FEATURES:
        features.FEATURE_TYPES.setdefault(cls.type_name, cls)


_register()
