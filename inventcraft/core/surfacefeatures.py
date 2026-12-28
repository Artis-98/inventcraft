"""The surface tools as steps of the tree: patch, stitch, ruled, trim,
extend, thicken and offset, sculpt, replace face, delete face and repair.

The geometry is ``surfaces``; here is what each was told and what of the part
it works on.  A surface lives beside the solids, in ``BuildContext.quilts``,
until something makes a solid of it.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Sequence, Tuple

from . import faceedit, kernel, provenance, surfaces
from .features import (CUT, JOIN, NEW_BODY, SURFACE, Body, BuildContext,
                       Feature, FeatureError, KernelError)
from .naming import RefSet

CONDITIONS = (("contact", "Contact"), ("tangent", "Tangent"),
              ("smooth", "Smooth"))
RULED_KINDS = (("normal", "Normal"), ("tangent", "Tangent"),
               ("vector", "Vector"))
SIDES = (("out", "Outside"), ("in", "Inside"), ("both", "Both sides"))


def any_surface(features: Sequence[Feature]) -> bool:
    """Whether a tree makes or works on surfaces, in a step that builds."""
    return any(not f.suppressed and (
        isinstance(f, SurfaceStep)
        or getattr(f, "operation", None) == SURFACE) for f in features)


class SurfaceStep(Feature):
    """What the surface tools share: fields listed once, and picks looked
    up in the solids and the surfaces together."""

    # name -> default of each expression, choice, flag and reference
    TEXTS: Tuple[Tuple[str, str], ...] = ()
    CHOICES: Tuple[Tuple[str, Tuple[Tuple[str, str], ...]], ...] = ()
    FLAGS: Tuple[Tuple[str, bool], ...] = ()
    PICKS: Tuple[str, ...] = ()
    NAMES: Tuple[str, ...] = ()          # lists of surface names
    WORDS: Tuple[str, ...] = ()          # plain text

    def work(self, ctx: BuildContext) -> None:   # pragma: no cover
        raise NotImplementedError

    def build(self, ctx: BuildContext) -> None:
        before = [q.shape for q in ctx.quilts]
        try:
            self.work(ctx)
        except KernelError as exc:
            raise FeatureError("%s: %s" % (self.name, exc)) from exc
        for held in ctx.quilts:
            # a face of its own is known by the step that made it
            if held.tags is None and not any(held.shape is s for s in before):
                tags = provenance.FaceTags(held.shape)
                if tags.count == 1:
                    tags.add(tags.face(0), "%d:face" % self.id)
                    held.tags = tags

    def fail(self, said: str) -> FeatureError:
        return FeatureError("%s: %s" % (self.name, said))

    def size(self, ctx: BuildContext, key: str, what: str,
             above: bool = True) -> float:
        value = ctx.evaluate(getattr(self, key), "%s %s" % (self.name, what))
        if above and value <= 1e-9:
            raise self.fail("the %s must be more than nothing" % what)
        return value

    def found(self, ctx: BuildContext, key: str, what: str) -> List[Any]:
        """The edges or faces picked.  One that is gone stops the step: a
        surface made of some of its edges is another surface."""
        refs = getattr(self, key)
        whole = ctx.everything
        if not len(refs) or whole is None:
            raise self.fail("pick the %s" % what)
        got, lost = refs.resolve_all(whole)
        if lost:
            raise self.fail("%d of its %s could not be found"
                            % (len(lost), what))
        return got

    def owners(self, ctx: BuildContext, subs: Sequence[Any]):
        """[(body, its picks)], a solid or a surface, in picking order."""
        out: List[Tuple[Body, List[Any]]] = []
        for sub in subs:
            for held in ctx.live + [q for q in ctx.quilts if q.valid]:
                pool = (kernel.edges if sub.ShapeType() == surfaces.TopAbs_EDGE
                        else kernel.faces)(held.shape)
                if any(c.IsSame(sub) for c in pool):
                    mine = next((m for b, m in out if b is held), None)
                    if mine is None:
                        out.append((held, [sub]))
                    else:
                        mine.append(sub)
                    break
            else:
                raise self.fail("what it was picked on is gone")
        return out

    def quilts(self, ctx: BuildContext, names: Sequence[str],
               what: str = "surfaces") -> List[Body]:
        if not names:
            raise self.fail("pick the %s" % what)
        out = []
        for name in names:
            held = ctx.quilt(name)
            if held is None or not held.valid:
                raise self.fail("the surface %s is gone" % name)
            if held not in out:
                out.append(held)
        return out

    def tool(self, ctx: BuildContext, near) -> Any:
        """What it is cut by or runs up to: a surface by name, else a
        plane by name made big enough."""
        name = getattr(self, "tool_name")
        held = ctx.quilt(name)
        if held is not None:
            return held.shape
        plane = ctx.planes.get(name)
        if plane is None:
            raise self.fail("pick a surface or a plane to work to"
                            if not name else "%s is gone" % name)
        return surfaces.big_plane(plane.origin, plane.normal, near)

    def field_dict(self) -> Dict[str, Any]:
        out: Dict[str, Any] = {}
        for key in ([k for k, _d in self.TEXTS + self.CHOICES + self.FLAGS]
                    + list(self.WORDS)):
            out[key] = getattr(self, key)
        for key in self.PICKS:
            out[key] = getattr(self, key).to_list()
        for key in self.NAMES:
            out[key] = list(getattr(self, key))
        if getattr(self, "whole", False):
            out["whole"] = True
        return out

    def load_fields(self, data: Dict[str, Any]) -> None:
        for key, default in self.TEXTS:
            setattr(self, key, str(data.get(key, default)))
        for key, options in self.CHOICES:
            value = data.get(key)
            setattr(self, key, value if value in dict(options)
                    else options[0][0])
        for key, flag in self.FLAGS:
            setattr(self, key, bool(data.get(key, flag)))
        for key in self.WORDS:
            setattr(self, key, str(data.get(key) or ""))
        for key in self.PICKS:
            setattr(self, key, RefSet.from_list(data.get(key) or []))
        for key in self.NAMES:
            setattr(self, key, [str(n) for n in data.get(key) or [] if n])
        if hasattr(self, "whole"):
            # one from 0.6.8 or before builds as it did then, to the hair
            self.whole = bool(data.get("whole", False))


def _refs():
    return field(default_factory=RefSet)


def _names():
    return field(default_factory=list)


@dataclass
class PatchFeature(SurfaceStep):
    """A surface over a closed loop of edges, flat or following what is
    round the opening."""

    type_name: str = "surface_patch"
    icon: str = "surface_patch"
    name: str = "Patch"
    edges: RefSet = _refs()
    condition: str = "contact"
    body_name: str = ""

    CHOICES = (("condition", CONDITIONS),)
    PICKS = ("edges",)
    WORDS = ("body_name",)

    def work(self, ctx: BuildContext) -> None:
        picked = self.found(ctx, "edges", "edges round the opening")
        beside = []
        for held, mine in [(b, e) for b, es in self.owners(ctx, picked)
                           for e in es]:
            faces = surfaces.faces_of_edge(held.shape, mine)
            beside.append((mine, faces))
        lids = [e for e, _f in beside]
        inside = []
        for _edge, faces in beside:
            # an edge of a solid has two: the one that is not the opening's
            # own flat lid is the one to follow
            free = [f for f in faces
                    if not all(any(x.IsSame(e) for x in lids)
                               for e in kernel.edges(f))]
            inside.append((free or faces or [None])[0])
        ctx.add_quilt(surfaces.patch(lids, inside, self.condition),
                      self.body_name)

    def summary(self) -> str:
        return "%s: over %d edge(s), %s" % (
            self.name, len(self.edges), dict(CONDITIONS)[self.condition])


@dataclass
class StitchFeature(SurfaceStep):
    """Surfaces made one, and a solid when nothing is left open."""

    type_name: str = "surface_stitch"
    icon: str = "surface_stitch"
    name: str = "Stitch"
    surfaces: List[str] = _names()
    tolerance: str = "0.01"
    keep_surface: bool = False
    body_name: str = ""

    TEXTS = (("tolerance", "0.01"),)
    FLAGS = (("keep_surface", False),)
    NAMES = ("surfaces",)
    WORDS = ("body_name",)

    def work(self, ctx: BuildContext) -> None:
        used = self.quilts(ctx, self.surfaces)
        got = surfaces.stitch([q.shape for q in used],
                              self.size(ctx, "tolerance", "tolerance"),
                              not self.keep_surface)
        ctx.quilts = [q for q in ctx.quilts if q not in used]
        if surfaces.is_surface(got):
            tags = provenance.FaceTags(got)
            for q in used:
                if q.tags is not None:
                    more = q.tags.followed(got)
                    tags.merged(more)
                    tags.rims += more.rims
            ctx.add_quilt(got, self.body_name or used[0].name, tags)
            left = len(surfaces.free_edges(got))
            if left and not self.keep_surface:
                ctx.log.append("%s: still a surface, %d edge(s) are open"
                               % (self.name, left))
        else:
            ctx.apply(got, NEW_BODY, self.id, name=self.body_name)

    def summary(self) -> str:
        return "%s: %s" % (self.name, ", ".join(self.surfaces) or "nothing")


@dataclass
class RuledFeature(SurfaceStep):
    """A strip straight out from edges."""

    type_name: str = "surface_ruled"
    icon: str = "surface_ruled"
    name: str = "Ruled Surface"
    edges: RefSet = _refs()
    distance: str = "10"
    kind: str = "normal"
    angle: str = "0"
    axis: str = "Z"
    flip: bool = False
    body_name: str = ""
    whole: bool = True

    TEXTS = (("distance", "10"), ("angle", "0"))
    CHOICES = (("kind", RULED_KINDS),)
    FLAGS = (("flip", False),)
    PICKS = ("edges",)
    WORDS = ("axis", "body_name")

    def work(self, ctx: BuildContext) -> None:
        picked = self.found(ctx, "edges", "edges")
        way = (0.0, 0.0, 1.0)
        if self.kind == "vector":
            axis = ctx.axes.get(self.axis or "Z")
            if axis is None:
                raise self.fail("the axis %s is gone" % self.axis)
            way = axis.direction
        size = self.size(ctx, "distance", "distance")
        lean = self.size(ctx, "angle", "angle", above=False)
        made = [surfaces.ruled(held.shape, mine, size, self.kind, lean, way,
                               self.flip, whole=self.whole)
                for held, mine in self.owners(ctx, picked)]
        ctx.add_quilt(surfaces.quilt(made), self.body_name)

    def summary(self) -> str:
        return "%s: %s from %d edge(s)" % (self.name, self.distance,
                                           len(self.edges))


@dataclass
class TrimFeature(SurfaceStep):
    """A surface cut by another or by a plane, one side of it kept."""

    type_name: str = "surface_trim"
    icon: str = "surface_trim"
    name: str = "Trim Surface"
    surface: str = ""
    tool_name: str = ""
    flip: bool = False

    FLAGS = (("flip", False),)
    WORDS = ("surface", "tool_name")

    def work(self, ctx: BuildContext) -> None:
        held = self.quilts(ctx, [self.surface] if self.surface else [],
                           "surface to trim")[0]
        if self.tool_name == self.surface:
            raise self.fail("a surface cannot be trimmed by itself")
        held.shape = surfaces.trim(held.shape, self.tool(ctx, held.shape),
                                   self.flip)

    def summary(self) -> str:
        return "%s: %s by %s" % (self.name, self.surface or "nothing",
                                 self.tool_name or "nothing")


@dataclass
class ExtendFeature(SurfaceStep):
    """A surface run on past its open edges, by a distance or up to a
    plane or another surface."""

    type_name: str = "surface_extend"
    icon: str = "surface_extend"
    name: str = "Extend Surface"
    edges: RefSet = _refs()
    extent: str = "distance"
    distance: str = "10"
    tool_name: str = ""
    whole: bool = True

    TEXTS = (("distance", "10"),)
    CHOICES = (("extent", (("distance", "Distance"), ("to", "To"))),)
    PICKS = ("edges",)
    WORDS = ("tool_name",)

    def work(self, ctx: BuildContext) -> None:
        picked = self.found(ctx, "edges", "open edges")
        for held, mine in self.owners(ctx, picked):
            if held not in ctx.quilts:
                raise self.fail("only a surface's open edges are extended")
            if self.extent == "to":
                held.shape = surfaces.extend_to(
                    held.shape, mine, self.tool(ctx, held.shape),
                    self.whole)
            else:
                held.shape = surfaces.extend(
                    held.shape, mine, self.size(ctx, "distance", "distance"),
                    self.whole)
                left = 0 if self.whole else surfaces.still_open(held.shape,
                                                                mine)
                if left:
                    ctx.log.append(
                        "%s: %d edge(s) did not grow, as when it was saved. "
                        "Make the step again to extend them"
                        % (self.name, left))

    def summary(self) -> str:
        return "%s: %d edge(s) %s" % (
            self.name, len(self.edges),
            "to %s" % self.tool_name if self.extent == "to"
            else "by %s" % self.distance)


@dataclass
class ThickenFeature(SurfaceStep):
    """Surfaces, or faces of a solid, given a thickness, or copied at a
    distance as a surface."""

    type_name: str = "surface_thicken"
    icon: str = "surface_thicken"
    name: str = "Thicken"
    surfaces: List[str] = _names()
    faces: RefSet = _refs()
    distance: str = "2"
    side: str = "out"
    output: str = "solid"               # or "surface": an offset copy
    operation: str = JOIN
    body_name: str = ""

    TEXTS = (("distance", "2"),)
    CHOICES = (("side", SIDES),
               ("output", (("solid", "Solid"), ("surface", "Surface"))))
    NAMES = ("surfaces",)
    PICKS = ("faces",)
    WORDS = ("operation", "body_name")

    def load_fields(self, data: Dict[str, Any]) -> None:
        super().load_fields(data)
        self.operation = self.operation or JOIN

    def work(self, ctx: BuildContext) -> None:
        shapes = [q.shape for q in self.quilts(ctx, self.surfaces)] \
            if self.surfaces else []
        if len(self.faces):
            shapes.append(surfaces.quilt(self.found(ctx, "faces", "faces")))
        if not shapes:
            raise self.fail("pick the surfaces or faces")
        d = self.size(ctx, "distance", "distance",
                      above=self.output == "solid")
        if self.output == "surface":
            ways = {"in": (-d,), "both": (d, -d)}.get(self.side, (d,))
            for shape in shapes:
                for way in ways:
                    ctx.add_quilt(surfaces.offset(shape, way),
                                  self.body_name)
            return
        for i, shape in enumerate(shapes):
            ctx.apply(surfaces.thicken(shape, d, self.side),
                      self.operation, self.id, name=self.body_name,
                      targets=self.solids)

    def summary(self) -> str:
        what = list(self.surfaces) + (
            ["%d face(s)" % len(self.faces)] if len(self.faces) else [])
        return "%s: %s by %s" % (self.name, ", ".join(what) or "nothing",
                                 self.distance)


@dataclass
class SculptFeature(SurfaceStep):
    """The space surfaces shut in made solid, added to a solid, or taken
    away from it."""

    type_name: str = "surface_sculpt"
    icon: str = "surface_sculpt"
    name: str = "Sculpt"
    surfaces: List[str] = _names()
    operation: str = JOIN
    flip: bool = False
    body_name: str = ""

    CHOICES = (("operation", ((JOIN, "Join"), (CUT, "Cut"),
                              (NEW_BODY, "New Solid"))),)
    FLAGS = (("flip", False),)
    NAMES = ("surfaces",)
    WORDS = ("body_name",)

    def work(self, ctx: BuildContext) -> None:
        used = self.quilts(ctx, self.surfaces)
        shapes = [q.shape for q in used]
        if self.operation == NEW_BODY or not ctx.live:
            if self.operation == CUT:
                raise self.fail("there is no solid to cut")
            ctx.apply(surfaces.sculpt(shapes), NEW_BODY, self.id,
                      name=self.body_name)
        else:
            held = ctx.body(self.solids[0]) if self.solids else ctx.live[0]
            if held is None or not held.valid:
                raise self.fail("the solid %s is gone" % self.solids[0])
            held.shape = surfaces.sculpt(shapes, held.shape, self.operation,
                                         self.flip)
        ctx.quilts = [q for q in ctx.quilts if q not in used]

    def summary(self) -> str:
        return "%s: %s with %s" % (
            self.name, dict(self.CHOICES[0][1])[self.operation],
            ", ".join(self.surfaces) or "nothing")


@dataclass
class ReplaceFaceFeature(SurfaceStep):
    """Faces of a solid given up for a surface or a plane."""

    type_name: str = "replace_face"
    icon: str = "replace_face"
    name: str = "Replace Face"
    faces: RefSet = _refs()
    tool_name: str = ""
    # a fillet beside them is in the way, as in Inventor; False in a file
    # from before it was, which keeps the shape it was saved with
    fillets_stop: bool = True

    FLAGS = (("fillets_stop", False),)
    PICKS = ("faces",)
    WORDS = ("tool_name",)

    def work(self, ctx: BuildContext) -> None:
        picked = self.found(ctx, "faces", "faces to replace")
        for held, mine in self.owners(ctx, picked):
            if held in ctx.quilts:
                raise self.fail("only the faces of a solid are replaced")
            tool = self.tool(ctx, held.shape)
            if self.fillets_stop and faceedit.rounded(held.shape, mine):
                raise self.fail("a fillet runs into those faces: take it "
                                "off first")
            try:
                held.shape = surfaces.replace_faces(held.shape, mine, tool)
            except KernelError as exc:
                # a face with a hole in it, or one on a boss, that a cut
                # right across the solid does not do
                flat = kernel.faces(tool)
                if len(flat) != 1:
                    raise
                try:
                    held.shape = faceedit.replace(held.shape, mine, flat[0])
                except KernelError:
                    raise exc from None

    def summary(self) -> str:
        return "%s: %d face(s) by %s" % (self.name, len(self.faces),
                                         self.tool_name or "nothing")


@dataclass
class OpenFaceFeature(SurfaceStep):
    """Faces taken off without closing the gap: what is left of a solid is
    a surface."""

    type_name: str = "surface_open"
    icon: str = "surface_open"
    name: str = "Remove Face"
    faces: RefSet = _refs()

    PICKS = ("faces",)

    def work(self, ctx: BuildContext) -> None:
        picked = self.found(ctx, "faces", "faces to take off")
        for held, mine in self.owners(ctx, picked):
            left = surfaces.without_faces(held.shape, mine)
            if held in ctx.quilts:
                held.shape = left
            else:
                ctx.bodies = [b for b in ctx.bodies if b is not held]
                ctx.add_quilt(left)

    def summary(self) -> str:
        return "%s: %d face(s)" % (self.name, len(self.faces))


@dataclass
class RepairFeature(SurfaceStep):
    """Solids and surfaces looked over, and what is broken mended."""

    type_name: str = "repair_body"
    icon: str = "repair_body"
    name: str = "Repair"
    tolerance: str = "0.01"

    TEXTS = (("tolerance", "0.01"),)

    def work(self, ctx: BuildContext) -> None:
        gap = self.size(ctx, "tolerance", "tolerance")
        held = [b for b in ctx.live + ctx.quilts if b.valid
                and (not self.solids or b.name in self.solids)]
        if not held:
            raise self.fail("there is nothing to repair")
        for body in held:
            wrong = surfaces.faults(body.shape)
            if not wrong:
                continue
            body.shape = surfaces.repair(body.shape, gap)
            left = surfaces.faults(body.shape)
            ctx.log.append("%s: %s, %s" % (
                self.name, body.name, "mended" if not left
                else "still wrong: %s" % "; ".join(left)))

    def summary(self) -> str:
        return "%s: gaps up to %s" % (self.name, self.tolerance)


SURFACE_FEATURES = (PatchFeature, StitchFeature, RuledFeature, TrimFeature,
                    ExtendFeature, ThickenFeature, SculptFeature,
                    ReplaceFaceFeature, OpenFaceFeature, RepairFeature)


def _register() -> None:
    from . import features
    for cls in SURFACE_FEATURES:
        features.FEATURE_TYPES.setdefault(cls.type_name, cls)


_register()
