"""Model features: the ordered operations that build the solid.

Rebuilding walks the list in order, handing each feature a
:class:`BuildContext` that carries the body built so far.  A feature that
creates material also publishes its *tool* solid into the context, which is
what lets pattern and mirror features replay earlier operations at new
positions the way Inventor does.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from OCP.TopAbs import TopAbs_FACE
from OCP.TopoDS import TopoDS, TopoDS_Shape

from . import faceedit, kernel, provenance
from .kernel import KernelError
from .naming import RefSet, ShapeRef
from .params import ExpressionError, evaluate
from .sketch import STANDARD_PLANES, Sketch, SketchPlane

EXTENTS = ("distance", "symmetric", "through_all")


class FeatureError(RuntimeError):
    """A feature could not be built."""


def _too_large(name: str, exc: KernelError) -> FeatureError:
    """A round or chamfer that would not go on, with the size that would."""
    text = "%s: %s" % (name, exc)
    if exc.largest:
        text += (". The largest that fits is %g" if exc.largest_sure else
                 ". At least %g fits") % exc.largest
    return FeatureError(text)


# ==========================================================================


# The four ways a new solid can meet the ones already there, in the order
# Inventor lists them.  Order matters: Join is what you want nearly every
# time, and New Solid is the deliberate one you go looking for.  The key
# stays "new" and the constant NEW_BODY, so files and code are unchanged;
# only the word on the button follows Inventor's.
JOIN = "join"
CUT = "cut"
INTERSECT = "intersect"
NEW_BODY = "new"
# a surface instead of a solid: the sides of the shape, its ends left open
SURFACE = "surface"

OPERATIONS = (JOIN, CUT, INTERSECT, NEW_BODY)
OPERATION_LABELS = {
    SURFACE: "Surface",
    JOIN: "Join",
    CUT: "Cut",
    INTERSECT: "Intersect",
    NEW_BODY: "New Solid",
}
OPERATION_HINTS = {
    JOIN: "Add this material to the body",
    CUT: "Remove this material from the body",
    INTERSECT: "Keep only where this and the body overlap",
    NEW_BODY: "Leave this as a separate solid in the same part",
}


@dataclass
class Body:
    """One solid in the part.  A part with several is a multibody part."""

    name: str = "Solid1"
    shape: Optional[TopoDS_Shape] = None
    # which feature made which of its faces; see provenance. Only ever
    # trusted for the shape it was made for (``tags.is_for(shape)``)
    tags: Optional["provenance.FaceTags"] = None
    # the feature that made it, for who has to find it again once it is
    # called something else; 0 when it is not known
    made: int = 0

    @property
    def valid(self) -> bool:
        return kernel.is_valid(self.shape)


@dataclass
class WorkAxis:
    """A line in space a feature can turn about or run along."""

    origin: Tuple[float, float, float] = (0.0, 0.0, 0.0)
    direction: Tuple[float, float, float] = (0.0, 0.0, 1.0)
    name: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {"origin": list(self.origin),
                "direction": list(self.direction), "name": self.name}

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "WorkAxis":
        return cls(tuple(float(c) for c in data.get("origin", (0, 0, 0))),
                   tuple(float(c) for c in data.get("direction", (0, 0, 1))),
                   str(data.get("name", "")))


# the part's own three axes, there from the start like the origin planes
STANDARD_AXES: Dict[str, WorkAxis] = {
    "X": WorkAxis((0.0, 0.0, 0.0), (1.0, 0.0, 0.0), "X"),
    "Y": WorkAxis((0.0, 0.0, 0.0), (0.0, 1.0, 0.0), "Y"),
    "Z": WorkAxis((0.0, 0.0, 0.0), (0.0, 0.0, 1.0), "Z"),
}

# how a feature names an axis rather than a direction of its own sketch
AXIS_PREFIX = "axis:"


class BuildContext:
    """State threaded through a rebuild."""

    def __init__(self, scope: Dict[str, float]) -> None:
        self.scope = scope
        self.bodies: List[Body] = []
        # the part's surfaces: shells that shut nothing in, kept apart from
        # the solids so a feature that works on solids never meets one
        self.quilts: List[Body] = []
        self.sketches: Dict[int, Sketch] = {}
        self.planes: Dict[int, SketchPlane] = dict(STANDARD_PLANES)
        self.axes: Dict[str, WorkAxis] = dict(STANDARD_AXES)
        # work points by name (GitHub #59), and the origin's centre
        self.points: Dict[str, Tuple[float, float, float]] = {
            "O": (0.0, 0.0, 0.0)}
        # Sources skipped explicitly or by a parameter rule this rebuild.
        self.suppressed_ids = set()
        # feature id -> (tool solid, operation) for pattern/mirror replay
        self.tools: Dict[int, Tuple[TopoDS_Shape, str]] = {}
        # feature id -> ("fillet" or "chamfer", size, edges it worked on),
        # so a pattern or mirror can do the same on its copies
        self.edge_ops: Dict[int, Tuple[str, float, List[TopoDS_Shape]]] = {}
        # feature id -> the body its tool went into, by name, so a pattern
        # or mirror of it works on that body
        self.tool_bodies: Dict[int, str] = {}
        # feature id -> the roles of its tool's faces, for pattern/mirror
        self.tool_tags: Dict[int, "provenance.FaceTags"] = {}
        # each 3D sketch's curves, as numbers (sketch3d.py)
        self.curves: Dict[int, List[Dict[str, Any]]] = {}
        # the last prism extrude_h made: (tool, history, profile), so a
        # feature can tell its tool came straight from one
        self.last_prism: Optional[Tuple[TopoDS_Shape, Any, TopoDS_Shape]] = None
        self.log: List[str] = []
        # the sheet metal K-factor, for a Fold's bend allowance
        self.k_factor = 0.44
        # what a printed hole is opened up by: the material's own fit
        # offset, or the holes module's default
        self.print_allowance: Optional[float] = None
        # the part is of metal, so its holes are drilled and not printed
        self.metal = False
        # Whether a code feature may run its script during this rebuild.
        # Set by the document from its trust, never by the file, so a part
        # somebody sent you cannot run anything by being opened.
        self.code_allowed = False
        # the folder the document is saved in, which a relative path in it
        # is relative to
        self.base_dir = ""
        # geometry kept inside the document's own file, by key, for the
        # bodies a Stored Body feature brings in (bytes of a binary BREP)
        self.stored: Dict[str, bytes] = {}
        # the document's own file, for that geometry when a copy of the
        # document (a worker's) was handed its text without it
        self.path = ""

    def evaluate(self, expression: Any, what: str) -> float:
        try:
            return evaluate(expression, self.scope)
        except ExpressionError as exc:
            raise FeatureError("%s: %s" % (what, exc)) from exc

    # -- the bodies --------------------------------------------------------

    @property
    def live(self) -> List[Body]:
        return [b for b in self.bodies if b.valid]

    @property
    def shape(self) -> Optional[TopoDS_Shape]:
        """Everything in the part as one shape.

        A single body is returned as itself rather than wrapped, so the
        common case never pays for a compound and nothing downstream has to
        learn about multibody parts to keep working.
        """
        live = self.live
        if not live:
            return None
        if len(live) == 1:
            return live[0].shape
        return kernel.compound([b.shape for b in live])

    @shape.setter
    def shape(self, value: Optional[TopoDS_Shape]) -> None:
        """Replace the part's geometry wholesale, keeping one body."""
        if value is None:
            self.bodies = []
        elif self.bodies:
            self.bodies = [Body(self.bodies[0].name, value,
                                made=self.bodies[0].made)]
        else:
            self.bodies = [Body(self.next_name(), value)]

    def next_name(self) -> str:
        taken = {b.name for b in self.bodies}
        i = 1
        while "Solid%d" % i in taken:
            i += 1
        return "Solid%d" % i

    def quilt(self, name: str) -> Optional[Body]:
        return next((q for q in self.quilts if q.name == name), None)

    def add_quilt(self, shape: TopoDS_Shape, name: str = "",
                  tags: Optional["provenance.FaceTags"] = None) -> Body:
        if not name or self.quilt(name) is not None:
            taken = {b.name for b in self.quilts}
            i = 1
            while "Surface%d" % i in taken:
                i += 1
            name = "Surface%d" % i
        self.quilts.append(Body(name, shape,
                                tags if provenance.ENABLED else None))
        return self.quilts[-1]

    @property
    def everything(self) -> Optional[TopoDS_Shape]:
        """The solids and the surfaces as one shape, which is what a
        surface feature's picks are looked up in."""
        held = [b for b in self.bodies + self.quilts if b.valid]
        if not held:
            return None
        return held[0].shape if len(held) == 1 else kernel.compound(
            [b.shape for b in held])

    def body(self, name: str) -> Optional[Body]:
        return next((b for b in self.bodies if b.name == name), None)

    def require_shape(self, what: str) -> TopoDS_Shape:
        if not self.live:
            raise FeatureError("%s needs an existing body" % what)
        return self.shape

    def require_body(self, what: str,
                     near: Optional[TopoDS_Shape] = None) -> Body:
        """The body a modifying feature should work on.

        With one body there is no question.  With several, the one that
        actually contains the geometry being modified is the right answer,
        which is why ``near`` is offered.
        """
        live = self.live
        if not live:
            raise FeatureError("%s needs an existing body" % what)
        if len(live) == 1 or near is None:
            return live[0]
        return self.owner_of(near) or live[0]

    def owner_of(self, sub: TopoDS_Shape) -> Optional[Body]:
        """Which body a picked face or edge belongs to."""
        for body in self.live:
            for kind in (kernel.faces, kernel.edges):
                try:
                    if any(candidate.IsSame(sub) for candidate in kind(body.shape)):
                        return body
                except Exception:
                    continue
        return None

    def by_owner(self, subs: Sequence[TopoDS_Shape], what: str
                 ) -> List[Tuple[Body, List[TopoDS_Shape]]]:
        """Picked edges or faces sorted by the body each is on, bodies in
        the order of the first pick on each: a fillet on edges of two
        solids rounds each solid's own edges, and the solids stay apart."""
        live = self.live
        if not live:
            raise FeatureError("%s needs an existing body" % what)
        if len(live) == 1 or not subs:
            return [(live[0], list(subs))]
        from OCP.TopAbs import TopAbs_EDGE, TopAbs_FACE, TopAbs_VERTEX
        from OCP.TopExp import TopExp
        from OCP.TopTools import TopTools_IndexedMapOfShape
        maps = []
        for body in live:
            found = TopTools_IndexedMapOfShape()
            for kind in (TopAbs_FACE, TopAbs_EDGE, TopAbs_VERTEX):
                TopExp.MapShapes_s(body.shape, kind, found)
            maps.append((body, found))
        out: List[Tuple[Body, List[TopoDS_Shape]]] = []
        for sub in subs:
            body = next((b for b, m in maps if m.Contains(sub)), live[0])
            for held, items in out:
                if held is body:
                    items.append(sub)
                    break
            else:
                out.append((body, [sub]))
        return out


    # -- provenance ---------------------------------------------------------

    def tags_of(self, body: Body) -> Optional["provenance.FaceTags"]:
        """The roles of a body's faces as it stands: its own tags if they
        are for this very shape, else carried over by geometry."""
        t = body.tags
        if t is None or not provenance.ENABLED:
            return None
        if t.is_for(body.shape):
            return t
        if t.count > provenance.MAX_FACES:
            return None
        return t.transfer(body.shape)

    def carry(self, old: Optional["provenance.FaceTags"], history,
              result: TopoDS_Shape) -> Optional["provenance.FaceTags"]:
        """Tags for ``result`` from the tags of what it was made from and
        the history of the operation; a fresh set when there were none, so
        the feature can still name its own new faces."""
        if not provenance.ENABLED:
            return None
        try:
            out = provenance.FaceTags(result)
            if out.count > provenance.MAX_FACES:
                return None
            if old is not None:
                old.fold_into(out, history)
            return out
        except Exception:
            return None

    def reshape(self, result: TopoDS_Shape, history,
                extras: Sequence["provenance.FaceTags"] = ()) -> None:
        """``ctx.shape = result`` for an operation that made it from the
        part and some copies: the part's roles go through ``history``, and
        so do those of the copies (``extras``, tagged on the copies' own
        faces, which are arguments of the same operation)."""
        body = self.live[0] if len(self.live) == 1 else (
            self.bodies[0] if self.bodies else None)
        old = self.tags_of(body) if body is not None else None
        tags = self.carry(old, history, result)
        if tags is not None:
            for extra in extras:
                extra.fold_into(tags, history)
        self.shape = result
        if self.bodies:
            self.bodies[0].tags = tags

    def copy_tags(self, source: Optional["provenance.FaceTags"],
                  copy: TopoDS_Shape, suffix: str
                  ) -> Optional["provenance.FaceTags"]:
        """The roles of a transformed copy of a tagged shape: the faces of a
        copy are in the order of the faces of the original, and each keeps
        the original's roles, marked ``@<suffix>`` as a copy's."""
        if source is None or not source.tags or not provenance.ENABLED:
            return None
        out = provenance.FaceTags(copy)
        if out.count != source.count:
            return None
        for i, roles in source.tags.items():
            out.tags[i] = {"%s@%s" % (r, suffix) for r in roles}
        return out

    def settle(self) -> None:
        """After a feature: a body it changed without saying how keeps the
        roles of the faces it did not change, and every body is made known
        to the registry that references look roles up in."""
        for body in self.bodies:
            t = body.tags
            if t is not None and body.shape is not None \
                    and not t.is_for(body.shape):
                try:
                    body.tags = self.tags_of(body)
                except Exception:
                    body.tags = None
            provenance.register(body.shape, body.tags)
        for q in self.quilts:
            if q.tags is not None and not q.tags.is_for(q.shape):
                try:
                    q.tags = q.tags.followed(q.shape)
                except Exception:
                    q.tags = None
            provenance.register(q.shape, q.tags)

    def _merge(self, shape: TopoDS_Shape,
               tags: Optional["provenance.FaceTags"], tool: TopoDS_Shape,
               tool_tags: Optional["provenance.FaceTags"], op: str):
        """``kernel.combine`` and the roles of what it makes."""
        result, hist = kernel.combine_h(shape, tool, op)
        if not provenance.ENABLED or (not tags and not tool_tags):
            return result, None
        try:
            out = provenance.FaceTags(result)
            if out.count > provenance.MAX_FACES:
                return result, None
            for t in (tags, tool_tags):
                if t:
                    t.fold_into(out, hist)
            return result, out
        except Exception:
            return result, None

    def apply(self, tool: TopoDS_Shape, op: str, feature_id: int,
              target: str = "", name: str = "",
              targets: Sequence[str] = (),
              tool_tags: Optional["provenance.FaceTags"] = None) -> None:
        """Combine a tool solid into the part according to ``op``.

        The very first solid in an empty part becomes a body whatever the
        operation says: there is nothing to join to, cut from or intersect
        with, so asking the question would be theatre.

        ``targets`` are the solids the feature was told to work on, when
        it was: each one is cut, or intersected, and a join fuses the new
        material and every one of them into the first, the way Inventor's
        Solids selection does.  Without them, the solid the new material
        actually meets is the one that changes.
        """
        if op == SURFACE:
            from . import surfaces
            sides = surfaces.sides_of(tool, tool_tags, feature_id)
            tags = None
            if tool_tags is not None and provenance.ENABLED:
                try:
                    tags = provenance.tag_quilt(sides, tool_tags, feature_id)
                except Exception:       # as for a solid: no story, no harm
                    tags = None
            self.add_quilt(sides, name, tags)
            return
        self.tools[feature_id] = (tool, op)
        if tool_tags is not None:
            self.tool_tags[feature_id] = tool_tags
        own = tool_tags if (tool_tags is not None and provenance.ENABLED
                            and tool_tags.is_for(tool)) else None

        if not self.live:
            self.bodies = [Body(name or self.next_name(), tool, own)]
            self.tool_bodies[feature_id] = self.bodies[0].name
            return

        if op == NEW_BODY:
            self.bodies.append(Body(name or self.next_name(), tool, own))
            self.tool_bodies[feature_id] = self.bodies[-1].name
            return

        if targets:
            self._apply_to(tool, op, list(targets), own)
            self.tool_bodies[feature_id] = targets[0]
            return

        body = self.body(target) if target else None
        if body is None:
            body = (self._touching(tool)
                    or (self._against(tool) if op == JOIN else None)
                    or self.live[0])
        body.shape, body.tags = self._merge(body.shape, self.tags_of(body),
                                            tool, own, op)
        self.tool_bodies[feature_id] = body.name

    def _apply_to(self, tool: TopoDS_Shape, op: str,
                  targets: List[str], own=None) -> None:
        chosen = []
        for name in targets:
            body = self.body(name)
            if body is None or not body.valid:
                raise FeatureError("the solid %s it works on no longer "
                                   "exists" % name)
            if body not in chosen:
                chosen.append(body)
        if op == JOIN:
            first = chosen[0]
            merged, tags = self._merge(first.shape, self.tags_of(first),
                                       tool, own, JOIN)
            for other in chosen[1:]:
                merged, tags = self._merge(merged, tags, other.shape,
                                           self.tags_of(other), JOIN)
            first.shape, first.tags = merged, tags
            # the others are part of the first now
            self.bodies = [b for b in self.bodies if b not in chosen[1:]]
            return
        for body in chosen:
            body.shape, body.tags = self._merge(
                body.shape, self.tags_of(body), tool, own, op)

    def _touching(self, tool: TopoDS_Shape) -> Optional[Body]:
        """The body this tool actually meets, when there is more than one.

        Without it a cut aimed at the second solid would silently be taken
        out of the first and come back looking like it did nothing.
        """
        live = self.live
        if len(live) == 1:
            return live[0]
        for body in live:
            try:
                if _overlaps(body.shape, tool):
                    return body
            except Exception:
                continue
        return None

    def _against(self, tool: TopoDS_Shape) -> Optional[Body]:
        """The solid new material lies flush against, sharing a face or an
        edge with it but no volume: a knuckle put on the end of the second
        leaf belongs to that leaf, not to the first solid of the part."""
        from .requirements import min_distance
        live = self.live
        if len(live) < 2:
            return None
        ours = kernel.bounding_box(tool)
        for body in live:
            box = kernel.bounding_box(body.shape)
            if any(box[i] > ours[i + 3] + 1e-4 or ours[i] > box[i + 3] + 1e-4
                   for i in range(3)):
                continue
            try:
                if min_distance(body.shape, tool)["distance"] < 1e-6:
                    return body
            except Exception:                           # noqa: BLE001
                continue
        return None

    def copies_onto(self, source: int, copies: List[TopoDS_Shape],
                    op: str, into: int = 0,
                    suffixes: Sequence[str] = ()) -> None:
        """Copies of a feature's tool, put on the body the tool itself is
        on, the way the feature was: a pattern or mirror of a hole in the
        second solid drills the second solid, and leaves the solids apart.
        ``suffixes``, one per copy, mark the roles each copy's faces carry
        over from the source tool's (see provenance).
        """
        op = op if op != NEW_BODY else JOIN
        extras = []
        for copy, suffix in zip(copies, suffixes):
            tags = self.copy_tags(self.tool_tags.get(source), copy, suffix)
            if tags is not None:
                extras.append(tags)
        live = self.live
        if len(live) <= 1:
            result, hist = kernel.boolean_many_h(self.shape, copies, op)
            self.reshape(result, hist, extras)
            return
        name = self.tool_bodies.get(source)
        body = self.body(name) if name else None
        if body is None or not body.valid:
            body = live[0]
        old = self.tags_of(body)
        result, hist = kernel.boolean_many_h(body.shape, copies, op)
        tags = self.carry(old, hist, result)
        if tags is not None:
            for extra in extras:
                extra.fold_into(tags, hist)
        body.shape, body.tags = result, tags
        if into:
            self.tool_bodies.setdefault(into, body.name)


def _copy_name(ctx: BuildContext, name: str, n: int) -> str:
    """Solid1 (2), Solid1 (3): a copy named for what it is a copy of."""
    taken = {b.name for b in ctx.bodies}
    candidate = "%s (%d)" % (name, n)
    while candidate in taken:
        n += 1
        candidate = "%s (%d)" % (name, n)
    return candidate


def _entry_behind(body: TopoDS_Shape, base, drill, reach: float,
                  radius: float) -> float:
    """How far behind ``base`` a drill going along ``drill`` first meets
    the material next to it: a plate's thickness, from its far face."""
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Common
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeEdge
    from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt
    across = gp_Ax2(gp_Pnt(*base), gp_Dir(*drill)).XDirection()
    side = (across.X(), across.Y(), across.Z())
    # down the middle, or beside a hole that is there already
    for off in (0.0, radius * 1.02):
        end = [b + s * off for b, s in zip(base, side)]
        start = [e - d * reach for e, d in zip(end, drill)]
        line = BRepBuilderAPI_MakeEdge(gp_Pnt(*start), gp_Pnt(*end)).Edge()
        spans = []
        for edge in kernel.edges(BRepAlgoAPI_Common(line, body).Shape()):
            box = kernel.exact_bounding_box(edge)
            far = [sum((c - b) * d for c, b, d in zip(p, base, drill))
                   for p in (box[:3], box[3:])]
            spans.append((-max(far), -min(far)))
        if spans:
            return min(spans)[1]
    return 0.0


def _overlaps(a: TopoDS_Shape, b: TopoDS_Shape) -> bool:
    """Whether two solids share any volume, bounding boxes checked first."""
    ax0, ay0, az0, ax1, ay1, az1 = kernel.bounding_box(a)
    bx0, by0, bz0, bx1, by1, bz1 = kernel.bounding_box(b)
    if (ax1 < bx0 or bx1 < ax0 or ay1 < by0 or by1 < ay0
            or az1 < bz0 or bz1 < az0):
        return False
    return kernel.common_volume(a, b) > 1e-9


def _apply_checked(ctx: "BuildContext", feature: "Feature",
                   tool: TopoDS_Shape, op: str, both_ways=None,
                   **how) -> bool:
    """``ctx.apply``, saying so when a cut met no material, as Inventor
    does: the part looks right and the cut is simply not there.  Returns
    whether it took anything away (or was not a cut at all).
    ``both_ways`` gives, when asked, what it would cut going either way: no
    use in saying to turn it round when there is nothing there either."""
    before = [b.shape for b in ctx.live] if op == CUT else []
    ctx.apply(tool, op, feature.id, **how)
    if not before:
        return True
    after = [b.shape for b in ctx.live]
    if len(after) != len(before):
        return True
    for old, new in zip(before, after):
        if new is old:
            continue
        # a cut nearly always leaves more faces, and counting them is quick.
        # Fewer say nothing: flat ones side by side are made one
        if len(kernel.faces(new)) > len(kernel.faces(old)):
            return True
        size = kernel.volume(old)
        if abs(size - kernel.volume(new)) > max(1e-6, size * 1e-9):
            return True
    if getattr(feature, "extent", "") == "symmetric" \
            and getattr(feature, "type_name", "") == "extrude":
        # there is no other direction to try, only further
        ctx.log.append("%s: it removes nothing, there is no material within "
                       "%g mm to each side of the sketch"
                       % (feature.name, abs(ctx.evaluate(
                           feature.distance, "%s distance" % feature.name))
                          / 2.0))
        return False
    if both_ways is not None and not any(
            _overlaps(old, one) for one in both_ways() for old in before):
        ctx.log.append("%s: it removes nothing, it lies beside the material"
                       % feature.name)
        return False
    ctx.log.append("%s: it removes nothing, there is no material where it "
                   "goes; try the other direction" % feature.name)
    return False


def _refuse(ctx: "BuildContext", feature: "Feature", why: str) -> None:
    """Refuses a size that makes no sense, as Inventor does.  A file from
    before that was looked at built with it all the same, and what stands on
    the feature needs it: there it only says so."""
    if feature.strict:
        raise FeatureError("%s: %s" % (feature.name, why))
    ctx.log.append("%s: %s" % (feature.name, why))


def _end_picked(ctx: "BuildContext", name: str, ref: RefSet,
                plane_name: str, what: str):
    """What a feature ends at, as picked: ("plane", plane, the flat face or
    None for a plane by name), ("face", None, a curved face), ("point",
    (x, y, z), None), or (None, None, None) for nothing."""
    from OCP.BRep import BRep_Tool
    from OCP.TopAbs import TopAbs_VERTEX
    if len(ref):
        found = (ref.resolve_all(ctx.shape)[0]
                 if ctx.shape is not None else [])
        if not found:
            raise FeatureError("%s: the face or point it %s is gone"
                               % (name, what))
        shape = found[0]
        if shape.ShapeType() == TopAbs_VERTEX:
            p = BRep_Tool.Pnt_s(TopoDS.Vertex_s(shape))
            return "point", (p.X(), p.Y(), p.Z()), None
        plane = plane_from_face(shape)
        if plane is not None:
            return "plane", plane, shape
        return "face", None, shape
    if plane_name:
        plane = ctx.planes.get(plane_name)
        if plane is None:
            raise FeatureError("%s: plane %s no longer exists"
                               % (name, plane_name))
        return "plane", plane, None
    return None, None, None


def _leaning(face: TopoDS_Shape, n: Sequence[float], run: float,
             taper: float):
    """(solid, how long, why it stopped) for a face run out ``run`` past
    what will stop it.  With a taper the sides may meet on the way: then it
    is as long as it can be, and the reason why, for when that is short."""
    try:
        return kernel.extrude(face, n, run, taper), abs(run), None
    except KernelError as exc:
        if abs(taper) < 1e-9:
            raise
        why = exc
    made, good, bad = None, 0.0, 1.0
    for _ in range(10):
        part = (good + bad) / 2.0
        try:
            made, good = kernel.extrude(face, n, run * part, taper), part
        except KernelError:
            bad = part
    if made is None:
        raise why
    return made, abs(run) * good, why


# ==========================================================================


@dataclass
class Feature:
    """Base class.  Subclasses implement :meth:`build`."""

    id: int = 0
    name: str = "Feature"
    suppressed: bool = False
    error: str = ""
    type_name: str = "feature"
    icon: str = "feature"
    # field -> the model parameter name it goes by, d7 and so on, and any
    # comment written against it in the Parameters table; see modelparams
    param_names: Dict[str, str] = field(default_factory=dict)
    param_comments: Dict[str, str] = field(default_factory=dict)
    # the solids a joining, cutting or intersecting feature works on, by
    # name; empty means the one its material meets.  See BuildContext.apply
    solids: List[str] = field(default_factory=list)
    # why it is there, in a sentence: "seat for the 6805 bearing, pressed
    # in from outside". Kept with the feature so the next person, or agent,
    # knows what it is for before changing it
    intent: str = ""
    # a condition on the parameters, "w < 100": while it holds the feature
    # is left out, as if suppressed (a big variant gets its ribs, a small
    # one does not)
    suppress_if: str = ""
    check_wall: bool = False

    # -- interface ----------------------------------------------------------

    def build(self, ctx: BuildContext) -> None:  # pragma: no cover - abstract
        raise NotImplementedError

    def output_summary(self) -> str:
        """How this feature's solid meets the part, in the dialog's words."""
        label = OPERATION_LABELS.get(getattr(self, "operation", JOIN),
                                     getattr(self, "operation", JOIN))
        name = getattr(self, "body_name", "")
        if name:
            return "%s, body %s" % (label, name)
        return label

    def summary(self) -> str:
        """One-line description shown in the browser tooltip."""
        return self.type_name

    def depends_on(self) -> List[int]:
        """Feature ids this feature consumes."""
        return []

    # -- serialisation ------------------------------------------------------

    def field_dict(self) -> Dict[str, Any]:
        return {}

    def load_fields(self, data: Dict[str, Any]) -> None:
        pass

    def to_dict(self) -> Dict[str, Any]:
        d = {
            "id": self.id,
            "name": self.name,
            "type": self.type_name,
            "suppressed": self.suppressed,
        }
        if self.param_names:
            d["param_names"] = dict(self.param_names)
        if self.param_comments:
            d["param_comments"] = dict(self.param_comments)
        if self.solids:
            d["solids"] = list(self.solids)
        if self.intent:
            d["intent"] = self.intent
        if self.check_wall:
            d["check_wall"] = True
        if self.suppress_if:
            d["suppress_if"] = self.suppress_if
        d.update(self.field_dict())
        # a plugin's own feature says which plugin, so a computer without
        # it can say what to install
        try:
            from . import plugins as _plugins
            # only when plugins are loaded: saving never loads them
            held = _plugins._REGISTRY
            owner = held.features.get(self.type_name, "") if held else ""
        except Exception:                               # noqa: BLE001
            owner = ""
        if owner:
            d["plugin"] = owner
        # the sketch points picked in the view, for the features placed at
        # a sketch's points (only those, rather than every point)
        if getattr(self, "point_ids", None):
            d["point_ids"] = [int(p) for p in self.point_ids]
        return d

    @staticmethod
    def from_dict(data: Dict[str, Any]) -> "Feature":
        cls = FEATURE_TYPES.get(data.get("type", ""))
        if cls is None:
            try:
                from . import plugins as _plugins
                _plugins.registry()     # a plugin may bring the type
            except Exception:                           # noqa: BLE001
                pass
            cls = FEATURE_TYPES.get(data.get("type", ""))
        if cls is None:
            # a plugin's feature, the plugin not here: kept as it is
            return MissingFeature.holding(data)
        feat = cls()
        feat.id = int(data.get("id", 0))
        feat.name = data.get("name", cls.type_name)
        feat.suppressed = bool(data.get("suppressed", False))
        feat.param_names = {str(k): str(v) for k, v in
                            (data.get("param_names") or {}).items() if v}
        feat.param_comments = {str(k): str(v) for k, v in
                               (data.get("param_comments") or {}).items()}
        feat.solids = [str(n) for n in (data.get("solids") or []) if n]
        feat.intent = str(data.get("intent") or "")
        feat.suppress_if = str(data.get("suppress_if") or "")
        feat.check_wall = bool(data.get("check_wall"))
        feat.load_fields(data)
        if hasattr(feat, "point_ids"):
            feat.point_ids = [int(p) for p in data.get("point_ids") or []]
        return feat


# ==========================================================================
# sketch + work geometry
# ==========================================================================


def _sketch_cast(record, sketches, plane):
    """What a projection of another sketch's line or curve casts on
    ``plane`` now, as the kernel's pieces, or None when it is gone."""
    source = record.source
    src = sketches.get(int(source.get("sketch", 0)))
    eid = int(source.get("entity", 0))
    if src is None or eid not in src.entities:
        return None
    edge = kernel._sketch_edge(src, eid)
    if edge is None:
        return None
    return kernel.project_to_plane(edge, plane)


def adopt_sketch_sources(sketch, sketches) -> int:
    """Projections made from another sketch before they kept where they
    came from: each one tied to the line of an earlier sketch that casts
    exactly onto it, so it follows that from now on.  Returns how many
    were tied."""
    tied = 0
    for record in getattr(sketch, "projections", None) or []:
        if record.source or len(record.entities) != 1:
            continue
        entity = sketch.entities.get(record.entities[0])
        if entity is None or entity.kind != "line":
            continue
        here = [(sketch.points[p].x, sketch.points[p].y)
                for p in entity.points[:2]]
        found = None
        for sid, src in sketches.items():
            if src is sketch:
                continue
            for eid, other in src.entities.items():
                if other.kind != "line":
                    continue
                try:
                    cast = kernel.project_to_plane(
                        kernel._sketch_edge(src, eid), sketch.plane)
                except Exception:
                    continue
                if len(cast) != 1 or cast[0][0] != "line":
                    continue
                a, b = cast[0][1]
                if (math.dist(a, here[0]) < 1e-6
                        and math.dist(b, here[1]) < 1e-6) or (
                        math.dist(a, here[1]) < 1e-6
                        and math.dist(b, here[0]) < 1e-6):
                    found = {"sketch": sid, "entity": eid}
                    break
            if found:
                break
        if found:
            record.source = found
            tied += 1
    return tied


def cast_unseen(sketch, edge, source):
    """An edge of the model for a dimension to run to: its shadow on the
    sketch, kept out of sight and apart from what is drawn.  The entity's
    id, or None for an edge that is not one line, circle or arc there."""
    cast = kernel.project_to_plane(edge, sketch.plane)
    if len(cast) != 1 or cast[0][0] not in ("line", "circle", "arc"):
        return None
    kind, data = cast[0]
    if kind == "line":
        eid = sketch.add_line(data[0], data[1], construction=True, weld=False)
    elif kind == "circle":
        eid = sketch.add_circle(data[0], data[1], construction=True)
    else:
        eid = sketch.add_arc(*data, construction=True)
    for pid in sketch.entities[eid].points:
        sketch.points[pid].fixed = True
    sketch.add_projection(source, [eid], True).unseen = True
    return eid


def cast_onto(sketch, shape, construction: bool = False, source=None):
    """Flatten an edge or face onto a sketch as projected geometry.

    The lines, circles and arcs it casts are added and pinned, since a
    projection is reference geometry, and a record of where they came from
    is kept so a rebuild can cast them again.  Returns the record, or None
    when it casts nothing, as an edge square to the sketch does.
    """
    created = []
    for kind, data in kernel.project_to_plane(shape, sketch.plane):
        if kind == "line":
            a, b = data
            created.append(sketch.add_line(a, b, construction=construction))
        elif kind == "circle":
            centre, radius = data
            created.append(sketch.add_circle(centre, radius,
                                             construction=construction))
        elif kind == "arc":
            centre, radius, a0, a1 = data
            created.append(sketch.add_arc(centre, radius, a0, a1,
                                          construction=construction))
        elif kind == "spline":
            created.append(sketch.add_spline(data,
                                             construction=construction))
        elif kind == "polyline":
            points = data
            for i in range(len(points) - 1):
                if math.dist(points[i], points[i + 1]) > 1e-7:
                    created.append(sketch.add_line(
                        points[i], points[i + 1], construction=construction))
    if not created:
        return None
    for eid in created:
        for pid in sketch.entities[eid].points:
            sketch.points[pid].fixed = True
    return sketch.add_projection(source or {}, created, construction)


def refresh_projections(sketch, shape, sketches=None) -> int:
    """Re-cast every projected entity on a sketch from the body it came from.

    Projected geometry is a shadow, and a shadow has to move when the thing
    casting it does.  Without this, widening a block leaves every sketch
    below it in the tree still drawn around the old outline, and the part
    quietly stops meaning what it looks like it means.

    The entities are moved rather than deleted and remade, so a dimension
    drawn to a projected edge survives.  When the source has changed enough
    that it no longer casts the same number of pieces, the record is marked
    stale and the old geometry is left alone: showing something out of date
    and saying so beats silently throwing away work built on top of it.
    """
    records = getattr(sketch, "projections", None)
    if not records:
        return 0

    refreshed = 0
    for record in records:
        if "adaptive" in (record.source or {}):
            # another part's edge: the assembly moves it, since only it
            # knows where both parts are; on its own the part keeps it
            continue
        if record.source.get("sketch") is not None:
            # a shadow of another sketch: cast again from where that sketch
            # is now, so it follows it as one of the body follows the body
            try:
                cast = _sketch_cast(record, sketches or {}, sketch.plane)
            except Exception:
                cast = None
            if cast is None:
                record.stale = True
            elif _reshape(sketch, record, cast):
                record.stale = False
                refreshed += 1
            else:
                record.stale = True
            continue
        if not record.source or not record.entities:
            continue
        if shape is None or shape.IsNull():
            record.stale = True
            continue
        try:
            reference = ShapeRef.from_dict(record.source)
            found = reference.rebind(shape)
        except Exception:
            found = None
        if found is None:
            record.stale = True
            continue
        # keep the rebound fingerprint, so the next rebuild starts from
        # where the edge actually is now rather than where it first was
        record.source = reference.to_dict()

        try:
            cast = kernel.project_to_plane(found, sketch.plane)
        except Exception:
            record.stale = True
            continue

        if not _reshape(sketch, record, cast):
            record.stale = True
            continue
        record.stale = False
        refreshed += 1
    return refreshed


def _reshape(sketch, record, cast) -> bool:
    """Move a projection's entities onto their new positions.

    True when every entity was accounted for.  False means the source now
    casts a different set of pieces, which the caller reports rather than
    papering over.
    """
    wanted = []
    for kind, data in cast:
        if kind == "line":
            wanted.append(("line", data))
        elif kind == "circle":
            wanted.append(("circle", data))
        elif kind == "arc":
            wanted.append(("arc", data))
        elif kind == "polyline":
            points = data
            for i in range(len(points) - 1):
                if math.dist(points[i], points[i + 1]) > 1e-7:
                    wanted.append(("line", (points[i], points[i + 1])))

    living = [eid for eid in record.entities if eid in sketch.entities]
    if len(living) != len(wanted) or not wanted:
        return False

    for eid, (kind, data) in zip(living, wanted):
        entity = sketch.entities[eid]
        if kind == "line" and entity.kind == "line":
            (ax, ay), (bx, by) = data
            _place(sketch, entity.points[0], ax, ay)
            _place(sketch, entity.points[1], bx, by)
        elif kind == "circle" and entity.kind == "circle":
            (cx, cy), radius = data
            _place(sketch, entity.points[0], cx, cy)
            entity.radius = radius
        elif kind == "arc" and entity.kind == "arc":
            (cx, cy), radius, a0, a1 = data
            _place(sketch, entity.points[0], cx, cy)
            entity.radius = radius
            entity.start_angle, entity.end_angle = a0, a1
            for index, angle in ((1, a0), (2, a1)):
                if index < len(entity.points):
                    _place(sketch, entity.points[index],
                           cx + radius * math.cos(angle),
                           cy + radius * math.sin(angle))
        else:
            return False
    return True


def _place(sketch, point_id: int, x: float, y: float) -> None:
    point = sketch.points.get(point_id)
    if point is None:
        return
    point.x, point.y = float(x), float(y)
    # projected geometry is reference geometry: the solver is told where it
    # is rather than asked to work it out
    point.fixed = True


def keep_free_points(sketch, was) -> None:
    """Leave the points put on a face where they were put.

    A face's own zero is one of its corners, and it goes along when the part
    grows on that side: a hole in a side wall slid sideways with it.  Only
    for a sketch of nothing but points, beside edges projected onto it, and
    only the points nothing holds; ``was`` is the plane they were on."""
    now = sketch.plane
    if sum(a * b for a, b in zip(was.normal, now.normal)) < 1.0 - 1e-9:
        return
    cast = {e for r in sketch.projections for e in r.entities}
    if set(sketch.entities) - cast:
        return
    held = {p for e in sketch.entities.values() for p in e.points}
    held.update(p for c in sketch.constraints.values() for p in c.points)
    for pid, point in sketch.points.items():
        if pid in held or point.origin or point.fixed:
            continue
        x, y = now.to_2d(was.to_3d(point.x, point.y))
        if math.dist((x, y), (point.x, point.y)) > 1e-9:
            point.x, point.y = x, y


@dataclass
class SketchFeature(Feature):
    type_name: str = "sketch"
    icon: str = "sketch"
    name: str = "Sketch"
    sketch: Sketch = field(default_factory=Sketch)
    # when the sketch was placed on a model face, this lets the plane follow it
    face_ref: Optional[ShapeRef] = None
    # facing the other way from the face's own axis: the side the face was
    # looked at from when the sketch was made, which a face's axis does not
    # say (half the faces of a solid have theirs pointing inwards)
    reverse_face: bool = False
    # a consumed sketch is nested under the feature that used it; sharing it
    # also keeps it visible at the top of the tree for reuse
    shared: bool = False
    # the origin or work plane it was started on, by name: the sketch sits
    # where that plane is now, and moves when it does.  Empty for one on a
    # model face, which face_ref keeps, or one from before.
    plane_ref: str = ""
    # facing the other way from that plane
    reverse_plane: bool = False
    # what an agent called its points and curves, name -> [kind, id], so
    # "Cut.side(c)" still means something once the file has been closed
    names: Dict[str, List[Any]] = field(default_factory=dict, repr=False,
                                        compare=False)

    def _follow_plane(self, ctx: BuildContext) -> None:
        """Sit on the plane it was started on, as that plane is now."""
        here = self.sketch.plane
        if not self.plane_ref and self.face_ref is None:
            # a sketch from before sketches kept their plane: the work
            # plane of the name it was given, if it is that plane moved
            # along its normal (one turned or slid sideways since is left
            # alone rather than guessed at)
            import numpy as np
            for key, plane in ctx.planes.items():
                if plane.name != here.name or key in STANDARD_PLANES:
                    continue
                n, m = np.array(here.normal), np.array(plane.normal)
                d = np.array(plane.origin) - np.array(here.origin)
                if (abs(abs(float(n @ m)) - 1.0) < 1e-9
                        and float(np.dot(here.xdir, plane.xdir)) > 1 - 1e-9
                        and np.linalg.norm(d - (d @ n) * n) < 1e-6):
                    self.plane_ref = key
                    self.reverse_plane = float(n @ m) < 0
                break
        if not self.plane_ref:
            return
        plane = ctx.planes.get(self.plane_ref)
        if plane is None:
            ctx.log.append("%s: its plane %s is gone; it stays where it was"
                           % (self.name, self.plane_ref))
            return
        if self.reverse_plane:
            plane = reversed_plane(plane)
        self.sketch.plane = SketchPlane(plane.origin, plane.normal,
                                        plane.xdir, plane.name)

    def build(self, ctx: BuildContext) -> None:
        self._follow_plane(ctx)
        if self.face_ref is not None and ctx.shape is not None:
            face = self.face_ref.rebind(ctx.shape)
            if face is not None:
                derived = plane_from_face(TopoDS.Face_s(face))
                if derived is not None:
                    if self.reverse_face:
                        derived = reversed_plane(derived)
                    was = self.sketch.plane
                    derived.name = was.name
                    self.sketch.plane = derived
                    keep_free_points(self.sketch, was)
        # Anything projected onto this sketch is a shadow of the body as it
        # stands at this point in the tree, so it is re-cast here.  Without
        # this, widening a block leaves every sketch below it still drawn
        # around the old outline.
        adopt_sketch_sources(self.sketch, ctx.sketches)
        refresh_projections(self.sketch, ctx.shape, ctx.sketches)
        self.sketch.solve(ctx.scope)
        ctx.sketches[self.id] = self.sketch

    def summary(self) -> str:
        return "%s on %s - %d entities, %s" % (
            self.name, self.sketch.plane.name, len(self.sketch.entities),
            self.sketch.solve_message or "unsolved")

    def field_dict(self) -> Dict[str, Any]:
        d: Dict[str, Any] = {"sketch": self.sketch.to_dict(),
                             "shared": self.shared}
        if self.face_ref is not None:
            d["face_ref"] = self.face_ref.to_dict()
        if self.reverse_face:
            # written only when set, so every sketch made before it existed
            # reads, and fingerprints, exactly as it did
            d["reverse_face"] = True
        if self.plane_ref:
            d["plane_ref"] = self.plane_ref
            if self.reverse_plane:
                d["reverse_plane"] = True
        if self.names:
            d["names"] = {k: list(v) for k, v in self.names.items()}
        return d

    def load_fields(self, data: Dict[str, Any]) -> None:
        self.sketch = Sketch.from_dict(data.get("sketch", {}))
        self.shared = bool(data.get("shared", False))
        if data.get("face_ref"):
            self.face_ref = ShapeRef.from_dict(data["face_ref"])
        self.reverse_face = bool(data.get("reverse_face", False))
        self.plane_ref = str(data.get("plane_ref", ""))
        self.reverse_plane = bool(data.get("reverse_plane", False))
        self.names = {str(k): [str(v[0]), int(v[1])] for k, v in
                      (data.get("names") or {}).items()
                      if isinstance(v, (list, tuple)) and len(v) == 2}


@dataclass
class WorkPlaneFeature(Feature):
    """A construction plane offset from a datum plane or a flat model face."""

    type_name: str = "workplane"
    icon: str = "plane"
    name: str = "Work Plane"
    base: str = "XY"                     # datum / work plane name
    face_ref: Optional[ShapeRef] = None  # set instead, when built off a face
    offset: str = "10"
    angle: str = "0"
    flip: bool = False
    # How it is made: "offset" from a plane or face (the above), or worked
    # out from picked geometry, Inventor's way, one Plane command for all:
    #   "two_lines"     through two lines, parallel or crossing
    #   "three_points"  through three points
    #   "line_point"    square to a line, through a point
    #   "line_plane"    through a line, at ``angle`` to a plane or face it
    #                   runs parallel to
    #   "placed"        by numbers or expressions: through ``origin``,
    #                   square to ``normal``, X along ``xdir``
    # ``refs`` are what was picked, in order; each one of
    #   {"sketch": id, "entity": id}   a line of a sketch
    #   {"sketch": id, "point": id}    a point of a sketch
    #   {"edge": ShapeRef}, {"vertex": ShapeRef}, {"face": ShapeRef}
    #   {"plane": name}                an origin or work plane
    # so the plane follows them.  ``offset`` moves it along its normal.
    mode: str = "offset"
    refs: List[Dict[str, Any]] = field(default_factory=list)
    origin: Tuple[str, str, str] = ("0", "0", "0")
    normal: Tuple[str, str, str] = ("0", "0", "1")
    xdir: Tuple[str, str, str] = ("1", "0", "0")

    @property
    def base_label(self) -> str:
        return "model face" if self.face_ref is not None else self.base

    def base_plane(self, ctx: BuildContext) -> SketchPlane:
        if self.face_ref is not None:
            if ctx.shape is None:
                raise FeatureError("%s: needs a body to sit on" % self.name)
            face = self.face_ref.rebind(ctx.shape)
            if face is None:
                raise FeatureError("%s: its face no longer exists" % self.name)
            if not self.face_ref.resolved:
                # A fallback match keeps the tree building rather than taking
                # every downstream sketch down with it - but a plane in the
                # wrong place is easy to miss, so say so loudly.
                ctx.log.append("%s: could not find its original face, so it "
                               "fell back to another one - check the plane"
                               % self.name)
            plane = plane_from_face(TopoDS.Face_s(face))
            if plane is None:
                raise FeatureError("%s: that face is not flat" % self.name)
            return plane
        plane = ctx.planes.get(self.base)
        if plane is None:
            # built all the same, for what stands on it in a saved part
            ctx.log.append("%s: the plane %s it was made from no longer "
                           "exists, so it goes by XY - check the plane"
                           % (self.name, self.base))
            return STANDARD_PLANES["XY"]
        return plane

    def build(self, ctx: BuildContext) -> None:
        if self.mode == "placed":
            ctx.planes[self.name] = self._placed(ctx)
            return
        if self.mode != "offset":
            plane = self._from_picks(ctx)
            d = ctx.evaluate(self.offset or "0", "%s offset" % self.name)
            if self.flip:
                d = -d
            n = [float(c) for c in plane.normal]
            plane = SketchPlane(tuple(float(o) + n[i] * d
                                      for i, o in enumerate(plane.origin)),
                                tuple(n), tuple(float(c) for c in plane.xdir),
                                self.name)
            ctx.planes[self.name] = plane
            return
        base = self.base_plane(ctx)
        d = ctx.evaluate(self.offset, "%s offset" % self.name)
        ang = ctx.evaluate(self.angle, "%s angle" % self.name)
        if self.flip:
            d = -d

        n = base.normal
        origin = tuple(o + n[i] * d for i, o in enumerate(base.origin))
        plane = SketchPlane(origin, base.normal, base.xdir, self.name)
        if abs(ang) > 1e-9:
            plane = _rotate_plane(plane, base.xdir, ang)
        ctx.planes[self.name] = plane

    # -- worked out from picks --------------------------------------------

    def _resolve(self, ctx: BuildContext, ref: Dict[str, Any]):
        """One pick as it stands now: ("line", a, b), ("point", p) or
        ("plane", SketchPlane)."""
        if "sketch" in ref:
            sketch = ctx.sketches.get(int(ref["sketch"]))
            if sketch is None:
                raise FeatureError("%s: a sketch it was made from is gone"
                                   % self.name)
            if "point" in ref:
                point = sketch.points.get(int(ref["point"]))
                if point is None:
                    raise FeatureError("%s: a point it was made from is gone"
                                       % self.name)
                return ("point", sketch.plane.to_3d(point.x, point.y))
            entity = sketch.entities.get(int(ref.get("entity", 0)))
            if entity is None or entity.kind != "line":
                raise FeatureError("%s: a line it was made from is gone"
                                   % self.name)
            a, b = (sketch.points[p] for p in entity.points[:2])
            return ("line", sketch.plane.to_3d(a.x, a.y),
                    sketch.plane.to_3d(b.x, b.y))
        if "plane" in ref:
            plane = ctx.planes.get(ref["plane"])
            if plane is None:
                raise FeatureError("%s: plane %s is gone"
                                   % (self.name, ref["plane"]))
            return ("plane", plane)
        kind = next((k for k in ("edge", "vertex", "face") if k in ref),
                    None)
        if kind is None or ctx.shape is None:
            raise FeatureError("%s: what it was made from is gone"
                               % self.name)
        found = ShapeRef.from_dict(ref[kind]).rebind(ctx.shape)
        if found is None:
            raise FeatureError("%s: the %s it was made from is gone"
                               % (self.name, kind))
        if kind == "face":
            plane = plane_from_face(TopoDS.Face_s(found))
            if plane is None:
                raise FeatureError("%s: that face is not flat" % self.name)
            return ("plane", plane)
        if kind == "vertex":
            from OCP.BRep import BRep_Tool
            p = BRep_Tool.Pnt_s(TopoDS.Vertex_s(found))
            return ("point", (p.X(), p.Y(), p.Z()))
        from OCP.BRepAdaptor import BRepAdaptor_Curve
        from OCP.GeomAbs import GeomAbs_Line
        curve = BRepAdaptor_Curve(TopoDS.Edge_s(found))
        if curve.GetType() != GeomAbs_Line:
            raise FeatureError("%s: that edge is not straight" % self.name)
        a = curve.Value(curve.FirstParameter())
        b = curve.Value(curve.LastParameter())
        return ("line", (a.X(), a.Y(), a.Z()), (b.X(), b.Y(), b.Z()))

    def _placed(self, ctx: BuildContext) -> SketchPlane:
        def three(texts, what):
            if len(texts) != 3:
                raise FeatureError("%s: its %s needs X, Y and Z"
                                   % (self.name, what))
            return tuple(ctx.evaluate(v or "0", "%s %s" % (self.name, what))
                         for v in texts)
        origin = three(self.origin, "origin")
        normal = three(self.normal, "normal")
        xdir = three(self.xdir, "X direction")
        if math.hypot(*normal) < 1e-9:
            raise FeatureError("%s: its normal has no length" % self.name)
        if self.flip:
            normal = tuple(-c for c in normal)
        # SketchPlane squares X up to the normal, and picks one if it cannot
        return SketchPlane(origin, normal, xdir, self.name)

    # Inventor's options this file did not have before (GitHub #59): worked
    # out from frames by workgeom, as an assembly's are
    FRAME_MODES = ("plane_point", "midplane", "torus_mid", "tangent_edge",
                   "tangent_point", "tangent_plane", "normal_curve")

    def _from_picks(self, ctx: BuildContext) -> SketchPlane:
        import numpy as np
        if self.mode in self.FRAME_MODES or any(
                "axis" in r or "wpoint" in r or "sketch3d" in r
                for r in self.refs):
            # the newer options, and the older ones made off a work axis
            # or point, which only a frame can stand for
            from . import workgeom
            frames = [pick_frame(ctx, r, self.name) for r in self.refs]
            try:
                made = workgeom.make(
                    "plane", self.mode, frames,
                    ctx.evaluate(self.angle or "0", "%s angle" % self.name))
            except ValueError as exc:
                raise FeatureError("%s: %s" % (self.name, exc)) from exc
            n = np.asarray(made.direction, float)
            seed = (np.array([1.0, 0.0, 0.0]) if abs(n[0]) < 0.9
                    else np.array([0.0, 1.0, 0.0]))
            x = seed - (seed @ n) * n
            return SketchPlane(tuple(made.origin), tuple(n), tuple(x),
                               self.name)
        got = [self._resolve(ctx, r) for r in self.refs]
        kinds = [g[0] for g in got]

        def unit(v, what):
            v = np.asarray(v, float)
            n = np.linalg.norm(v)
            if n < 1e-9:
                raise FeatureError("%s: %s" % (self.name, what))
            return v / n

        def square_to(n):
            """Some direction square to n, for the plane's X."""
            seed = (np.array([1.0, 0.0, 0.0]) if abs(n[0]) < 0.9
                    else np.array([0.0, 1.0, 0.0]))
            return unit(seed - (seed @ n) * n, "no direction")

        if self.mode == "two_lines" and kinds == ["line", "line"]:
            a0, a1 = np.array(got[0][1]), np.array(got[0][2])
            b0, b1 = np.array(got[1][1]), np.array(got[1][2])
            d1 = unit(a1 - a0, "a line has no length")
            d2 = unit(b1 - b0, "a line has no length")
            across = np.cross(d1, d2)
            if np.linalg.norm(across) < 1e-9:
                # parallel: the plane they both lie in
                n = unit(np.cross(d1, b0 - a0),
                         "the two lines are one line: pick another")
            else:
                n = unit(across, "")
                if abs((b0 - a0) @ n) > 1e-6:
                    raise FeatureError("%s: the two lines do not lie in one "
                                       "plane" % self.name)
            return SketchPlane(tuple(a0), tuple(n), tuple(d1), self.name)
        if self.mode == "three_points" and kinds == ["point"] * 3:
            p = [np.array(g[1]) for g in got]
            x = unit(p[1] - p[0], "two of the points are the same point")
            n = unit(np.cross(p[1] - p[0], p[2] - p[0]),
                     "the three points are in a line")
            return SketchPlane(tuple(p[0]), tuple(n), tuple(x), self.name)
        if self.mode == "line_point" and sorted(kinds) == ["line", "point"]:
            line = got[kinds.index("line")]
            point = got[kinds.index("point")][1]
            n = unit(np.array(line[2]) - np.array(line[1]),
                     "the line has no length")
            return SketchPlane(tuple(point), tuple(n),
                               tuple(square_to(n)), self.name)
        if self.mode == "line_plane" and sorted(kinds) == ["line", "plane"]:
            line = got[kinds.index("line")]
            base = got[kinds.index("plane")][1]
            a0 = np.array(line[1])
            d = unit(np.array(line[2]) - a0, "the line has no length")
            m = unit(base.normal, "")
            if abs(d @ m) > 1e-6:
                raise FeatureError("%s: the line does not run parallel to "
                                   "the plane, so there is no angle to it"
                                   % self.name)
            t = math.radians(ctx.evaluate(self.angle or "0",
                                          "%s angle" % self.name))
            n = unit(m * math.cos(t) + np.cross(d, m) * math.sin(t), "")
            return SketchPlane(tuple(a0), tuple(n), tuple(d), self.name)
        raise FeatureError("%s: those picks do not make a plane" % self.name)

    @property
    def made_from(self) -> str:
        if self.mode in self.FRAME_MODES:
            from . import workgeom
            found = workgeom.option("plane", self.mode)
            return found[1].lower()
        return {"two_lines": "two lines", "three_points": "three points",
                "line_point": "square to a line through a point",
                "line_plane": "a line at an angle to a plane",
                "placed": "a point and a normal"
                }.get(self.mode, self.base_label)

    def summary(self) -> str:
        if self.mode != "offset":
            return "%s: %s" % (self.name, self.made_from)
        return "%s: %s offset %s" % (self.name, self.base_label, self.offset)

    def field_dict(self) -> Dict[str, Any]:
        d: Dict[str, Any] = {"base": self.base, "offset": self.offset,
                             "angle": self.angle, "flip": self.flip}
        if self.face_ref is not None:
            d["face_ref"] = self.face_ref.to_dict()
        if self.mode != "offset":
            d["mode"] = self.mode
            d["refs"] = [dict(r) for r in self.refs]
        if self.mode == "placed":
            d.update(origin=list(self.origin), normal=list(self.normal),
                     xdir=list(self.xdir))
        return d

    def load_fields(self, data: Dict[str, Any]) -> None:
        self.base = data.get("base", "XY")
        self.offset = str(data.get("offset", "10"))
        self.angle = str(data.get("angle", "0"))
        self.flip = bool(data.get("flip", False))
        if data.get("face_ref"):
            self.face_ref = ShapeRef.from_dict(data["face_ref"])
        self.mode = str(data.get("mode", "offset"))
        self.refs = [dict(r) for r in data.get("refs", [])]
        for key, default in (("origin", (0, 0, 0)), ("normal", (0, 0, 1)),
                             ("xdir", (1, 0, 0))):
            setattr(self, key,
                    tuple(str(v) for v in data.get(key, default)))


@dataclass
class WorkAxisFeature(Feature):
    """A construction axis: an origin axis, where two planes meet, or the
    line of a straight model edge or the centre of a round face.

    Revolve can turn about one and a circular pattern can go round one, so
    neither has to be drawn into a sketch first.
    """

    type_name: str = "workaxis"
    icon: str = "axis"
    name: str = "Work Axis"
    mode: str = "planes"                 # origin / planes / edge
    origin_axis: str = "Z"
    plane_a: str = "XZ"
    plane_b: str = "YZ"
    ref: Optional[ShapeRef] = None       # the edge or face, in edge mode
    # which way along the line it points, for a pattern that runs along it
    # or a revolve that turns about it
    flip: bool = False

    # mode "picks": one of Inventor's options (GitHub #59), ``pick_mode``,
    # made from ``refs`` as a work plane's picks are
    pick_mode: str = ""
    refs: List[Dict[str, Any]] = field(default_factory=list)

    def build(self, ctx: BuildContext) -> None:
        if self.mode == "picks":
            from . import workgeom
            frames = [pick_frame(ctx, r, self.name) for r in self.refs]
            try:
                made = workgeom.make("axis", self.pick_mode, frames)
            except ValueError as exc:
                raise FeatureError("%s: %s" % (self.name, exc)) from exc
            d = made.direction
            if self.flip:
                d = tuple(-c for c in d)
            ctx.axes[self.name] = WorkAxis(tuple(made.origin), tuple(d),
                                           self.name)
            return
        if self.mode == "origin":
            base = ctx.axes.get(self.origin_axis) or STANDARD_AXES["Z"]
            axis = WorkAxis(base.origin, base.direction, self.name)
        elif self.mode == "edge":
            axis = self._from_model(ctx)
        else:
            axis = self._from_planes(ctx)
        if self.flip:
            axis = WorkAxis(axis.origin, tuple(-c for c in axis.direction),
                            axis.name)
        ctx.axes[self.name] = axis

    def _from_planes(self, ctx: BuildContext) -> WorkAxis:
        a = ctx.planes.get(self.plane_a)
        b = ctx.planes.get(self.plane_b)
        if a is None or b is None:
            raise FeatureError("%s: plane %s no longer exists" % (
                self.name, self.plane_a if a is None else self.plane_b))
        na, nb = _unit(a.normal), _unit(b.normal)
        d = _cross(na, nb)
        dd = sum(c * c for c in d)
        if dd < 1e-12:
            raise FeatureError("%s: %s and %s are parallel, so they never "
                               "meet" % (self.name, self.plane_a,
                                         self.plane_b))
        # the point on both planes nearest the origin
        ha = sum(na[i] * a.origin[i] for i in range(3))
        hb = sum(nb[i] * b.origin[i] for i in range(3))
        p1, p2 = _cross(nb, d), _cross(d, na)
        point = tuple((ha * p1[i] + hb * p2[i]) / dd for i in range(3))
        return WorkAxis(point, _unit(d), self.name)

    def _from_model(self, ctx: BuildContext) -> WorkAxis:
        from OCP.BRepAdaptor import BRepAdaptor_Curve, BRepAdaptor_Surface
        from OCP.GeomAbs import GeomAbs_CurveType, GeomAbs_SurfaceType

        if self.ref is None:
            raise FeatureError("%s: pick a straight edge or a round face"
                               % self.name)
        if ctx.shape is None:
            raise FeatureError("%s: needs a body to sit on" % self.name)
        found = self.ref.rebind(ctx.shape)
        if found is None:
            raise FeatureError("%s: its edge or face no longer exists"
                               % self.name)
        if self.ref.kind == "edge":
            curve = BRepAdaptor_Curve(TopoDS.Edge_s(found))
            kind = curve.GetType()
            if kind == GeomAbs_CurveType.GeomAbs_Line:
                line = curve.Line()
            elif kind == GeomAbs_CurveType.GeomAbs_Circle:
                line = curve.Circle().Axis()
            else:
                raise FeatureError("%s: that edge is neither straight nor "
                                   "round" % self.name)
        else:
            surface = BRepAdaptor_Surface(TopoDS.Face_s(found))
            kind = surface.GetType()
            if kind == GeomAbs_SurfaceType.GeomAbs_Cylinder:
                line = surface.Cylinder().Axis()
            elif kind == GeomAbs_SurfaceType.GeomAbs_Cone:
                line = surface.Cone().Axis()
            else:
                raise FeatureError("%s: that face is not round" % self.name)
        loc, direction = line.Location(), line.Direction()
        return WorkAxis((loc.X(), loc.Y(), loc.Z()),
                        (direction.X(), direction.Y(), direction.Z()),
                        self.name)

    def summary(self) -> str:
        if self.mode == "picks":
            from . import workgeom
            found = workgeom.option("axis", self.pick_mode)
            return "%s: %s" % (self.name, found[1] if found
                               else self.pick_mode)
        if self.mode == "origin":
            what = "along %s" % self.origin_axis
        elif self.mode == "edge":
            what = "on a model %s" % (self.ref.kind if self.ref else "edge")
        else:
            what = "where %s meets %s" % (self.plane_a, self.plane_b)
        return "%s: %s" % (self.name, what)

    def field_dict(self) -> Dict[str, Any]:
        d: Dict[str, Any] = {"mode": self.mode,
                             "origin_axis": self.origin_axis,
                             "plane_a": self.plane_a,
                             "plane_b": self.plane_b,
                             "flip": self.flip}
        if self.ref is not None:
            d["ref"] = self.ref.to_dict()
        if self.mode == "picks":
            d["pick_mode"] = self.pick_mode
            d["refs"] = [dict(r) for r in self.refs]
        return d

    def load_fields(self, data: Dict[str, Any]) -> None:
        self.pick_mode = str(data.get("pick_mode", ""))
        self.refs = [dict(r) for r in data.get("refs", [])]
        self.mode = str(data.get("mode", "planes"))
        self.origin_axis = str(data.get("origin_axis", "Z"))
        self.plane_a = str(data.get("plane_a", "XZ"))
        self.plane_b = str(data.get("plane_b", "YZ"))
        self.flip = bool(data.get("flip", False))
        self.ref = (ShapeRef.from_dict(data["ref"]) if data.get("ref")
                    else None)


@dataclass
class WorkPointFeature(Feature):
    """A construction point (GitHub #59): one of Inventor's options, made
    from picks as a work plane is, or grounded at numbers.  Planes, axes
    and other points can be made through it."""

    type_name: str = "workpoint"
    icon: str = "point"
    name: str = "Work Point"
    mode: str = "picks"                  # picks / grounded
    pick_mode: str = "on_point"
    refs: List[Dict[str, Any]] = field(default_factory=list)
    at: Tuple[str, str, str] = ("0", "0", "0")

    def build(self, ctx: BuildContext) -> None:
        if self.mode == "grounded":
            ctx.points[self.name] = tuple(
                ctx.evaluate(v or "0", "%s %s" % (self.name, "XYZ"[i]))
                for i, v in enumerate(self.at))
            return
        from . import workgeom
        frames = [pick_frame(ctx, r, self.name) for r in self.refs]
        try:
            made = workgeom.make("point", self.pick_mode, frames)
        except ValueError as exc:
            raise FeatureError("%s: %s" % (self.name, exc)) from exc
        ctx.points[self.name] = tuple(made.origin)

    def summary(self) -> str:
        if self.mode == "grounded":
            return "%s: grounded at %s" % (self.name, ", ".join(self.at))
        from . import workgeom
        found = workgeom.option("point", self.pick_mode)
        return "%s: %s" % (self.name, found[1] if found else self.pick_mode)

    def field_dict(self) -> Dict[str, Any]:
        return {"mode": self.mode, "pick_mode": self.pick_mode,
                "refs": [dict(r) for r in self.refs], "at": list(self.at)}

    def load_fields(self, data: Dict[str, Any]) -> None:
        self.mode = str(data.get("mode", "picks"))
        self.pick_mode = str(data.get("pick_mode", "on_point"))
        self.refs = [dict(r) for r in data.get("refs", [])]
        self.at = tuple(str(v) for v in data.get("at", ("0", "0", "0")))


UCS_PLANES = (("YZ", "YZ Plane"), ("XZ", "XZ Plane"), ("XY", "XY Plane"))
UCS_AXES = (("X", "X Axis"), ("Y", "Y Axis"), ("Z", "Z Axis"))
UCS_POINT = "Center Point"


@dataclass
class UCSFeature(Feature):
    """A user coordinate system, Inventor's UCS: an origin of its own,
    with its three planes, three axes and centre point, to sketch on,
    revolve about, measure from and export in.

    ``refs`` are the picks in Inventor's order: where the origin is, which
    way X goes, and the side Y is on; each a point, or for X and Y a
    straight edge or axis to run along.  With none it starts as the part's
    own origin.  ``origin`` and the turns then move it from there, in its
    own directions.
    """

    type_name: str = "ucs"
    icon: str = "ucs"
    name: str = "UCS"
    refs: List[Dict[str, Any]] = field(default_factory=list)
    origin: Tuple[str, str, str] = ("0", "0", "0")
    rx: str = "0"
    ry: str = "0"
    rz: str = "0"
    # which of its planes are on show; the UCS itself is hidden and shown
    # as any plane is, by its name
    shown: List[str] = field(default_factory=list)

    # what each of its own is called, as Inventor has them: "UCS1: XY Plane"
    def member(self, key: str) -> str:
        """"XY", "X" or "O" as the full name the rest of the part uses."""
        words = dict(UCS_PLANES + UCS_AXES + (("O", UCS_POINT),))
        return "%s: %s" % (self.name, words[key])

    def _frame(self, ctx: BuildContext):
        import numpy as np
        from . import workgeom
        start, axes = np.zeros(3), np.eye(3)
        if self.refs:
            frames = [pick_frame(ctx, r, self.name) for r in self.refs[:3]]
            try:
                start, axes = workgeom.system(frames)
            except ValueError as exc:
                raise FeatureError("%s: %s" % (self.name, exc)) from exc
        turn = np.eye(3)
        for i, text in enumerate((self.rx, self.ry, self.rz)):
            a = math.radians(ctx.evaluate(
                text or "0", "%s turn about %s" % (self.name, "XYZ"[i])))
            j, k = (i + 1) % 3, (i + 2) % 3
            one = np.eye(3)
            one[j, j] = one[k, k] = math.cos(a)
            one[k, j], one[j, k] = math.sin(a), -math.sin(a)
            turn = one @ turn
        move = np.array([ctx.evaluate(v or "0", "%s %s" % (
            self.name, "XYZ"[i])) for i, v in enumerate(self.origin)])
        # axes: its X, Y and Z as columns
        return start + axes @ move, axes @ turn

    def build(self, ctx: BuildContext) -> None:
        at, axes = self._frame(ctx)

        def out(v):
            return tuple(float(c) for c in axes @ list(v))

        for key, _label in UCS_PLANES:
            base = STANDARD_PLANES[key]
            name = self.member(key)
            ctx.planes[name] = SketchPlane(tuple(float(c) for c in at),
                                           out(base.normal), out(base.xdir),
                                           name)
        for key, _label in UCS_AXES:
            name = self.member(key)
            ctx.axes[name] = WorkAxis(tuple(float(c) for c in at),
                                      out(STANDARD_AXES[key].direction),
                                      name)
        ctx.points[self.member("O")] = tuple(float(c) for c in at)

    def summary(self) -> str:
        moved = any(v.strip() not in ("", "0") for v in self.origin)
        turned = any(v.strip() not in ("", "0")
                     for v in (self.rx, self.ry, self.rz))
        bits = [["the part's origin", "1 pick", "2 picks", "3 picks"][
            min(3, len(self.refs))]]
        if moved:
            bits.append("moved %s" % ", ".join(self.origin))
        if turned:
            bits.append("turned %s, %s, %s" % (self.rx, self.ry, self.rz))
        return "%s: %s" % (self.name, "; ".join(bits))

    def field_dict(self) -> Dict[str, Any]:
        return {"refs": [dict(r) for r in self.refs],
                "origin": list(self.origin), "rx": self.rx, "ry": self.ry,
                "rz": self.rz, "shown": list(self.shown)}

    def load_fields(self, data: Dict[str, Any]) -> None:
        self.refs = [dict(r) for r in data.get("refs", [])]
        self.origin = tuple(str(v) for v in
                            data.get("origin", ("0", "0", "0")))
        self.rx, self.ry, self.rz = (str(data.get(k, "0"))
                                     for k in ("rx", "ry", "rz"))
        self.shown = [str(k) for k in data.get("shown", [])]


def rename_datum(features, old: str, new: str) -> None:
    """Everything that names a work plane, axis, point or UCS by ``old``
    names it ``new``: the sketches on it, what extrudes to it, what is
    made from it, and the same for a UCS's own planes and axes."""
    def fixed(value):
        if isinstance(value, str):
            head = AXIS_PREFIX if value.startswith(AXIS_PREFIX) else ""
            rest = value[len(head):]
            if rest == old:
                return head + new
            for _key, label in UCS_PLANES + UCS_AXES + (("O", UCS_POINT),):
                if rest == "%s: %s" % (old, label):
                    return "%s%s: %s" % (head, new, label)
            return value
        if isinstance(value, dict):
            return {k: fixed(v) for k, v in value.items()}
        if type(value) in (list, tuple):
            return type(value)(fixed(v) for v in value)
        return value

    kept = {"name", "intent", "error", "param_names", "param_comments",
            "suppress_if", "solids", "body_name"}
    for feature in features:
        for key, value in list(vars(feature).items()):
            if key in kept or key.startswith("_") \
                    or type(value) not in (str, list, tuple, dict):
                continue
            changed = fixed(value)
            if changed != value:
                setattr(feature, key, changed)


def pick_frame(ctx: BuildContext, ref: Dict[str, Any], name: str):
    """One pick as a constraint frame (workgeom), as it stands now: a
    sketch's point, line or circle, an origin or work plane, axis or
    point, or a face, edge or corner of the part, round ones included."""
    from . import constraints3d as c3d
    from . import workgeom
    if "sketch3d" in ref:
        from . import sketch3d
        return sketch3d.frame(ctx, ref, name)
    if "sketch" in ref:
        sketch = ctx.sketches.get(int(ref["sketch"]))
        if sketch is None:
            raise FeatureError("%s: a sketch it was made from is gone"
                               % name)
        if "point" in ref:
            p = sketch.points.get(int(ref["point"]))
            if p is None:
                raise FeatureError("%s: a point it was made from is gone"
                                   % name)
            return c3d.Frame(c3d.POINT, sketch.plane.to_3d(p.x, p.y),
                             (0.0, 0.0, 1.0), 0.0, "")
        ent = sketch.entities.get(int(ref.get("entity", 0)))
        if ent is None:
            raise FeatureError("%s: a line it was made from is gone" % name)
        if ent.kind in ("circle", "arc"):
            c = sketch.points[ent.points[0]]
            return c3d.Frame(c3d.CIRCLE, sketch.plane.to_3d(c.x, c.y),
                             tuple(sketch.plane.normal), ent.radius, "")
        a, b = (sketch.points[p] for p in ent.points[:2])
        pa, pb = sketch.plane.to_3d(a.x, a.y), sketch.plane.to_3d(b.x, b.y)
        return c3d.Frame(c3d.AXIS, pa, _unit([pb[i] - pa[i]
                                              for i in range(3)]), 0.0, "")
    if "plane" in ref:
        plane = ctx.planes.get(ref["plane"])
        if plane is None:
            raise FeatureError("%s: plane %s is gone" % (name, ref["plane"]))
        return c3d.Frame(c3d.PLANE, tuple(plane.origin),
                         tuple(plane.normal), 0.0, "")
    if "axis" in ref:
        axis = ctx.axes.get(ref["axis"])
        if axis is None:
            raise FeatureError("%s: axis %s is gone" % (name, ref["axis"]))
        return c3d.Frame(c3d.AXIS, tuple(axis.origin),
                         tuple(axis.direction), 0.0, "")
    if "wpoint" in ref:
        point = ctx.points.get(ref["wpoint"])
        if point is None:
            raise FeatureError("%s: point %s is gone"
                               % (name, ref["wpoint"]))
        return c3d.Frame(c3d.POINT, tuple(point), (0.0, 0.0, 1.0), 0.0, "")
    kind = next((k for k in ("edge", "vertex", "face") if k in ref), None)
    if kind is None or ctx.shape is None:
        raise FeatureError("%s: what it was made from is gone" % name)
    found = ShapeRef.from_dict(ref[kind]).rebind(ctx.shape)
    if found is None:
        raise FeatureError("%s: the %s it was made from is gone"
                           % (name, kind))
    frame = workgeom.frame_of(found)
    if frame is None:
        raise FeatureError("%s: nothing can be taken from that %s"
                           % (name, kind))
    return frame


def _unit(v: Sequence[float]) -> Tuple[float, float, float]:
    n = math.sqrt(sum(c * c for c in v)) or 1.0
    return (v[0] / n, v[1] / n, v[2] / n)


def _cross(a: Sequence[float], b: Sequence[float]
           ) -> Tuple[float, float, float]:
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2],
            a[0] * b[1] - a[1] * b[0])


def _rotate_plane(plane: SketchPlane, axis: Sequence[float],
                  angle_deg: float) -> SketchPlane:
    a = math.radians(angle_deg)
    ax = SketchPlane._norm(axis)
    ca, sa = math.cos(a), math.sin(a)

    def rot(v: Sequence[float]) -> Tuple[float, float, float]:
        dot = sum(x * y for x, y in zip(v, ax))
        cross = (ax[1] * v[2] - ax[2] * v[1],
                 ax[2] * v[0] - ax[0] * v[2],
                 ax[0] * v[1] - ax[1] * v[0])
        return tuple(v[i] * ca + cross[i] * sa + ax[i] * dot * (1 - ca)
                     for i in range(3))

    return SketchPlane(plane.origin, rot(plane.normal), rot(plane.xdir),
                       plane.name)


def reversed_plane(plane: SketchPlane) -> SketchPlane:
    """The same plane seen from the other side: normal turned round, x kept."""
    return SketchPlane(plane.origin, tuple(-c for c in plane.normal),
                       plane.xdir, plane.name)


def plane_from_face(face) -> Optional[SketchPlane]:
    """Derive a sketch plane from a planar model face."""
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.GeomAbs import GeomAbs_SurfaceType

    try:
        surf = BRepAdaptor_Surface(face)
        if surf.GetType() != GeomAbs_SurfaceType.GeomAbs_Plane:
            return None
        pln = surf.Plane()
        ax = pln.Position()
        loc = ax.Location()
        n = ax.Direction()
        x = ax.XDirection()
        return SketchPlane((loc.X(), loc.Y(), loc.Z()),
                           (n.X(), n.Y(), n.Z()),
                           (x.X(), x.Y(), x.Z()),
                           "Face")
    except Exception:
        return None


# ==========================================================================
# material-creating features
# ==========================================================================


@dataclass
class ExtrudeFeature(Feature):
    type_name: str = "extrude"
    icon: str = "extrude"
    name: str = "Extrude"
    sketch_id: int = 0
    profiles: "ProfileSelection" = field(
        default_factory=lambda: ProfileSelection())
    distance: str = "10"
    extent: str = "distance"
    operation: str = JOIN
    body_name: str = ""
    reversed: bool = False
    taper: str = "0"
    # extent "to_plane": what it runs up to, a face or a corner of the part
    # picked in the view, which wins, or else a datum or work plane by name
    to_plane: str = ""
    to_ref: RefSet = field(default_factory=RefSet)
    # extent "to_plane" on a face of another part, picked while this one
    # was edited in place (GitHub #49): a copy of that face, in this part's
    # frame, so the part builds the same opened on its own.  The assembly
    # holds the link that keeps the copy up to date (see adaptive.py).
    to_outside: str = ""
    to_outside_label: str = ""
    # To Next, edited in place, stopping at the parts round this one too
    # (GitHub #49): copies of the ones in its way, in this part's frame,
    # kept up to date by the assembly the same way
    next_others: bool = False
    next_outside: str = ""
    # Extend Face: a picked face that stops short of the profile counts
    # as the whole of its surface
    extend_face: bool = False
    # From: where it starts, a flat face or a plane rather than the
    # sketch; for "from_to", the first of the two it runs between
    from_plane: str = ""
    from_ref: RefSet = field(default_factory=RefSet)
    # extent "asymmetric": the other direction's own distance and taper
    distance2: str = "5"
    taper2: str = "0"
    # Match Shape: the sketch's open profile, run out to the part
    match_shape: bool = False
    match_flip: bool = False
    # Thin: a wall of ``thickness`` along the profile instead of the
    # profile filled in; an open profile works too.  ``thin_side`` is
    # "one" (inside a closed profile), "other" or "middle"
    thin: bool = False
    thickness: str = "2"
    thin_side: str = "one"
    thin_version: int = 2
    wall_changed: bool = True  # guarded until the profiles have been compared
    # a fitting clearance: a pocket's profile grown by it, a pad's shrunk,
    # so a tab drawn to the same sketch as its slot goes in (0.1 to 0.3
    # for a print, 0 for drawn size)
    fit: str = "0"
    # Through All going only the way it points, as Inventor's does; off,
    # it runs both ways, as it always did in files from before this
    one_way: bool = False
    # whether the taper counts for every extent, and leans each way from
    # the sketch in a symmetric one.  Off in a file from before that, where
    # one typed and then greyed out was kept and must stay without effect
    tapers: bool = True

    def depends_on(self) -> List[int]:
        ids = self.profiles.sketch_ids()
        return ids or ([self.sketch_id] if self.sketch_id else [])

    def build(self, ctx: BuildContext) -> None:
        self.wall_changed = False
        square = None
        if self.operation == SURFACE and not self.thin \
                and not self.match_shape and not self.profiles:
            from . import surfaces
            line = surfaces.open_line(ctx, self)
            if line is not None:
                self._pushed(ctx, *line)
                return
        if self.thin:
            profile, plane = self._thin_profile(ctx)
        elif self.match_shape:
            profile, plane, square = self._open_profile(ctx)
        else:
            profile, plane = resolve_profile(ctx, self.profiles, self.name,
                                            self.sketch_id)
            profile = self._fitted(ctx, profile)
        normal = plane.normal
        taper = ctx.evaluate(self.taper, "%s taper" % self.name)
        sign = -1.0 if self.reversed else 1.0
        ctx.last_prism = None
        try:
            tool = self._tool(ctx, profile, plane, normal, taper, sign)
            if square is not None:
                tool = self._matched(ctx, tool, square, normal)
        except KernelError as exc:
            raise FeatureError("%s: %s" % (self.name, exc)) from exc

        _apply_checked(ctx, self, tool, self.operation, name=self.body_name,
                       targets=self.solids,
                       tool_tags=self._roles(ctx, tool, plane, sign))

    def _pushed(self, ctx: BuildContext, wire, plane) -> None:
        """An open line pushed along the sketch's normal: a surface."""
        from . import surfaces
        way = -1.0 if self.reversed else 1.0
        n = [way * c for c in plane.normal]
        if self.extent not in ("distance", "symmetric", "asymmetric"):
            raise FeatureError("%s: an open line is pushed a distance; pick "
                               "a closed profile to run up to something"
                               % self.name)
        if abs(ctx.evaluate(self.taper, "%s taper" % self.name)) > 1e-9:
            raise FeatureError("%s: an open line has no taper" % self.name)
        size = ctx.evaluate(self.distance, "%s distance" % self.name)
        back = {"symmetric": size / 2.0}.get(self.extent, 0.0)
        if self.extent == "asymmetric":
            back = ctx.evaluate(self.distance2, "%s distance" % self.name)
            size += back
        if abs(size) < 1e-9:
            raise FeatureError("%s: the distance is nothing" % self.name)
        made = surfaces.swept_line(wire, [c * size for c in n],
                                   [-c * back for c in n])
        try:
            tags = provenance.tag_pushed(
                made, self.id, ctx.sketches.get(self.sketch_id), plane, way)
        except Exception:
            tags = None
        ctx.add_quilt(made, self.body_name, tags)

    def _versioned_profile(self, ctx, build):
        if self.thin_version == 2:
            current = build(False)
            try:
                if not kernel.same_profile(current, build(True)):
                    self.wall_changed = True
            except Exception:
                # The older kernel cannot make a verified equivalent.
                self.wall_changed = True
            return current
        if self.thin_version != 1:
            raise FeatureError("Unknown wall or fit version")
        try:
            old = build(True)
        except Exception:
            return build(False)
        if old is None:
            return build(False)
        try:
            if kernel.same_profile(old, build(False)):
                return old
        except Exception:
            pass  # a failed comparison must never replace a saved body
        kind = "wall" if self.thin else "fit"
        message = ("%s: This %s was built differently by an older version. "
                   "Edit the step and press OK to rebuild it." % (self.name, kind))
        if message not in ctx.log:
            ctx.log.append(message)
        return old

    def _wall(self, ctx, face, t, side):
        return self._versioned_profile(ctx, lambda legacy:
            kernel.thin_region(face, t, side, legacy=legacy))

    def _fitted(self, ctx: BuildContext, profile):
        """The profile grown by the fit for a pocket, shrunk for a pad."""
        fit = ctx.evaluate(self.fit, "%s fit" % self.name)
        if abs(fit) < 1e-9:
            return profile
        grow = fit if self.operation == CUT else -fit
        out = []
        for face in kernel.faces(profile):
            moved = self._versioned_profile(ctx, lambda legacy:
                kernel._offset_face(face, grow, legacy=True) if legacy
                else kernel._profile_offset(face, grow))
            if moved is None:
                raise FeatureError("%s: a fit of %g leaves nothing of the "
                                   "profile" % (self.name, fit))
            out.append(moved)
        return out[0] if len(out) == 1 else kernel.compound(out)

    def _roles(self, ctx: BuildContext, tool: TopoDS_Shape,
               plane: SketchPlane, sign: float):
        """What each face of the tool is to this feature: its caps, and the
        side swept from each sketch entity. From the prism's own history
        when the tool is one, else read off the tool against the sketch."""
        if not provenance.ENABLED:
            return None
        try:
            ids = self.profiles.sketch_ids() or (
                [self.sketch_id] if self.sketch_id else [])
            sketch = ctx.sketches.get(ids[0]) if ids else None
            made = ctx.last_prism
            if made is not None and made[0] is tool:
                return provenance.tag_prism(tool, made[1], made[2], self.id,
                                            sketch, plane)
            return provenance.classify_extrusion(tool, self.id, sketch,
                                                 plane, sign)
        except Exception:
            return None

    def _prism(self, ctx: BuildContext, profile: TopoDS_Shape,
               normal: Sequence[float], distance: float,
               taper: float) -> TopoDS_Shape:
        """kernel.extrude, remembering its history for ``_roles``."""
        tool, hist = kernel.extrude_h(profile, normal, distance, taper)
        ctx.last_prism = (tool, hist, profile)
        return tool

    def _tool(self, ctx: BuildContext, profile: TopoDS_Shape,
              plane: SketchPlane, normal: Sequence[float], taper: float,
              sign: float) -> TopoDS_Shape:
        """The solid the extent makes of the profile."""
        if self.extent == "to_plane":
            return self._to(ctx, profile, normal, taper)
        if self.extent == "to_next":
            return self._to_next(ctx, profile, plane, normal, sign,
                                 taper if self.tapers else 0.0)
        if self.extent == "from_to":
            return self._from_to(ctx, profile, plane, normal)
        leans = self.tapers and abs(taper) > 1e-9
        if self.extent == "through_all" and self.one_way:
            return self._prism(ctx, profile, normal,
                               sign * self._clear_of(ctx, plane, sign),
                               taper if leans else 0.0)
        if self.extent == "through_all" and leans:
            return kernel.boolean(*[
                kernel.extrude(profile, normal,
                               way * self._clear_of(ctx, plane, way), taper)
                for way in (1.0, -1.0)], "join")
        if self.extent == "through_all":
            # sweep from well behind the body to well in front of it, so the
            # cut clears the solid no matter which side the sketch sits on
            reach = _through_all_reach(ctx.shape, plane)
            profile = kernel.translate(
                profile, [-normal[i] * reach for i in range(3)])
            return self._prism(ctx, profile, normal, 2 * reach, 0.0)
        d = ctx.evaluate(self.distance, "%s distance" % self.name)
        if d <= 0:
            raise FeatureError("%s: distance must be positive" % self.name)
        if self.extent == "symmetric" and leans:
            # Inventor's: widest, or narrowest, at both ends alike
            return kernel.boolean(
                kernel.extrude(profile, normal, d / 2.0, taper),
                kernel.extrude(profile, normal, -d / 2.0, taper), "join")
        if self.extent == "symmetric":
            profile = kernel.translate(
                profile, [-normal[i] * d / 2.0 for i in range(3)])
            return self._prism(ctx, profile, normal, d, taper)
        if self.extent == "asymmetric":
            # Inventor's Asymmetric: each way its own distance and taper
            d2 = ctx.evaluate(self.distance2, "%s distance B" % self.name)
            if d2 <= 0:
                raise FeatureError("%s: the second distance must be positive"
                                   % self.name)
            taper2 = ctx.evaluate(self.taper2, "%s taper B" % self.name)
            ahead = kernel.extrude(profile, normal, d * sign, taper)
            behind = kernel.extrude(profile, normal, -d2 * sign, taper2)
            return kernel.boolean(ahead, behind, "join")
        if self.from_ref or self.from_plane:
            return self._from_distance(ctx, profile, normal, d * sign, taper)
        return self._prism(ctx, profile, normal, d * sign, taper)

    def _clear_of(self, ctx: BuildContext, plane: SketchPlane,
                  way: float) -> float:
        """How far from the sketch the part ends, that way: no further than
        it has to be, for a taper closes the profile as it goes."""
        if ctx.shape is None:
            return 100.0
        box = kernel.exact_bounding_box(ctx.shape)
        far = max(way * plane.distance_to((x, y, z)) for x in box[::3]
                  for y in box[1::3] for z in box[2::3])
        if far < 1e-6:
            return _through_all_reach(ctx.shape, plane)
        # new material ends flush with the part, a cut comes out of it
        return far if self.operation in (JOIN, NEW_BODY) else far + 0.01

    # -- what an end of it is ----------------------------------------------

    def _target(self, ctx: BuildContext, ref: RefSet, plane_name: str,
                what: str):
        """(kind, plane or point, face): ("plane", plane, the flat face or
        None for a plane by name), ("face", None, a curved face) or
        ("point", (x, y, z), None); (None, None, None) for nothing set."""
        held = getattr(ctx, "faces", None) or {}
        key = "__to" if what == "runs to" else "__from"
        if not len(ref) and plane_name == key and held.get(key) is not None:
            # an assembly Extrude's end on a face of a component
            face = held[key]
            plane = plane_from_face(face)
            return ("plane", plane, face) if plane is not None \
                else ("face", None, face)
        if what == "runs to" and not len(ref) and self.to_outside:
            face = self.outside_face()
            if face is None:
                raise FeatureError("%s: the face of %s it runs to cannot be "
                                   "read" % (self.name, self.to_outside_label
                                             or "another part"))
            plane = plane_from_face(face)
            if plane is not None:
                return "plane", plane, face
            return "face", None, face
        return _end_picked(ctx, self.name, ref, plane_name, what)

    def next_obstacles(self) -> Optional[TopoDS_Shape]:
        """The other parts To Next may stop at, as kept, or None."""
        if not (self.next_others and self.next_outside):
            return None
        import base64
        try:
            return read_brep_bytes(base64.b64decode(self.next_outside))
        except Exception:                                   # noqa: BLE001
            return None

    def set_next_obstacles(self, shape: Optional[TopoDS_Shape]) -> None:
        import base64
        self.next_outside = (base64.b64encode(brep_bytes(shape))
                             .decode("ascii") if shape is not None else "")

    def outside_face(self) -> Optional[TopoDS_Shape]:
        """The other part's face it runs to, as kept, or None."""
        if not self.to_outside:
            return None
        import base64
        try:
            shape = read_brep_bytes(base64.b64decode(self.to_outside))
        except Exception:                                   # noqa: BLE001
            return None
        faces = kernel.faces(shape)
        return faces[0] if faces else None

    def set_outside_face(self, face: Optional[TopoDS_Shape],
                         label: str = "") -> bool:
        """Keep a copy of another part's face to run to; None lets it go.
        Says whether that changed anything."""
        import base64
        text = (base64.b64encode(brep_bytes(face)).decode("ascii")
                if face is not None else "")
        changed = text != self.to_outside
        self.to_outside = text
        if face is None:
            self.to_outside_label = ""
        elif label:
            self.to_outside_label = label
        return changed

    def _to(self, ctx: BuildContext, profile: TopoDS_Shape,
            normal: Sequence[float], taper: float) -> TopoDS_Shape:
        """Up to a face, a plane or a point: Inventor's To."""
        kind, target, face = self._target(ctx, self.to_ref, self.to_plane,
                                          "runs to")
        if kind is None:
            raise FeatureError("%s: pick the face, plane or point to "
                               "extrude to" % self.name)
        n = _unit(normal)
        if kind == "point":
            # a point is a distance, square to the sketch
            centre = kernel.shape_centre(profile)
            depth = sum((target[i] - centre[i]) * n[i] for i in range(3))
            if abs(depth) < 1e-6:
                raise FeatureError("%s: that point lies on the sketch's "
                                   "plane" % self.name)
            return kernel.extrude(profile, n, depth, taper)
        if kind == "plane" and (face is None or self.extend_face):
            return self._to_plane(ctx, profile, n, target,
                                  self.to_plane if face is None
                                  else "the face",
                                  taper if self.tapers else 0.0)
        return self._to_face(profile, n, face, taper)

    def _to_face(self, profile: TopoDS_Shape, n: Sequence[float],
                 face: TopoDS_Shape, taper: float) -> TopoDS_Shape:
        """Up to a face, curved or held to its own edges: the profile runs
        out past it and the piece on the near side is kept.  A face that
        does not cover the whole profile does not stop it, and it says so,
        unless Extend Face runs the face out."""
        centre = kernel.shape_centre(profile)
        there = kernel.shape_centre(face)
        ahead = sum((there[i] - centre[i]) * n[i] for i in range(3))
        sign = -1.0 if ahead < 0 or (abs(ahead) < 1e-9 and self.reversed) \
            else 1.0
        box = kernel.bounding_box(kernel.compound([profile, face]))
        run = 2.0 * math.dist(box[:3], box[3:]) + 10.0
        cutter = kernel.extended_face(face, run) if self.extend_face else face
        far, run, short = _leaning(profile, n, sign * run, taper)
        pieces = kernel.split_pieces(far, [cutter])
        way = [sign * c for c in n]
        near = [p for p in pieces
                if kernel.distance_between(p, profile) < 1e-6
                and kernel.depth_range(p, centre, way)[1] < run - 1e-6]
        if not near and short is not None:
            raise short
        if not near:
            raise FeatureError(
                "%s: the face does not cover the whole profile%s"
                % (self.name, "" if self.extend_face else
                   "; tick Extend Face to run it out"))
        return near[0] if len(near) == 1 else kernel.fuse_all(near)

    def _to_next(self, ctx: BuildContext, profile: TopoDS_Shape,
                 plane: SketchPlane, normal: Sequence[float],
                 sign: float, taper: float = 0.0) -> TopoDS_Shape:
        """Up to the next face it meets: Inventor's To Next.  A join runs
        until it meets the part; a cut goes through the material it starts
        in, or the first it comes to, and stops where that ends."""
        removing = self.operation in (CUT, INTERSECT)
        others = None if removing else self.next_obstacles()
        if ctx.shape is None and others is None:
            raise FeatureError("%s: To Next needs a solid ahead for it to "
                               "stop at" % self.name)
        n = _unit(normal)
        way = [sign * c for c in n]
        if others is not None:
            # a join stops at the part itself or at a part round it,
            # whichever it meets first
            blockers = others if ctx.shape is None else kernel.compound(
                [ctx.shape, others])
            reach = _through_all_reach(blockers, plane)
            centre = kernel.shape_centre(profile)
            kept: List[TopoDS_Shape] = []
            for face in kernel.faces(profile) or [profile]:
                rest, end, short = _leaning(face, n, sign * reach, taper)
                for solid in ([ctx.shape] if ctx.shape is not None else []) \
                        + kernel.explore(others, kernel.TopAbs_SOLID):
                    rest = kernel.boolean(rest, solid, "cut")
                for piece in kernel.explore(rest, kernel.TopAbs_SOLID):
                    lo, hi = kernel.depth_range(piece, centre, way)
                    if lo < 1e-6 and hi < end - 1e-6:
                        kept.append(piece)
            if not kept and short is not None:
                raise short
            if not kept:
                raise FeatureError("%s: there is nothing that way for it to "
                                   "stop at; try the other direction"
                                   % self.name)
            return kept[0] if len(kept) == 1 else kernel.fuse_all(kept)
        reach = _through_all_reach(ctx.shape, plane)
        centre = kernel.shape_centre(profile)
        kept: List[TopoDS_Shape] = []
        for face in kernel.faces(profile) or [profile]:
            far, end, short = _leaning(face, n, sign * reach, taper)
            if removing:
                pieces = kernel.explore(
                    kernel.boolean(far, ctx.shape, "intersect"),
                    kernel.TopAbs_SOLID)
                starts = [kernel.depth_range(p, centre, way)[0]
                          for p in pieces]
                if starts:
                    first = min(starts)
                    kept += [p for p, s in zip(pieces, starts)
                             if s < first + 1e-6]
                    if short is not None and any(
                            kernel.depth_range(p, centre, way)[1]
                            > end - 1e-6 for p in kept):
                        # its sides met before the material ended
                        raise short
            else:
                pieces = kernel.explore(kernel.boolean(far, ctx.shape, "cut"),
                                        kernel.TopAbs_SOLID)
                for piece in pieces:
                    lo, hi = kernel.depth_range(piece, centre, way)
                    if lo < 1e-6 and hi < end - 1e-6:
                        kept.append(piece)
        if not kept and short is not None:
            raise short
        if not kept:
            raise FeatureError("%s: there is nothing that way for it to stop "
                               "at; try the other direction" % self.name)
        return kept[0] if len(kept) == 1 else kernel.fuse_all(kept)

    def _from_to(self, ctx: BuildContext, profile: TopoDS_Shape,
                 plane: SketchPlane,
                 normal: Sequence[float]) -> TopoDS_Shape:
        """Between two faces or planes, Inventor's From To: the profile is
        run right through both and the piece between them kept.  With no
        From it starts on the sketch's own plane."""
        ends = []
        for ref, name, what in ((self.from_ref, self.from_plane,
                                 "starts from"),
                                (self.to_ref, self.to_plane, "runs to")):
            kind, target, face = self._target(ctx, ref, name, what)
            if kind is None and what == "starts from":
                kind, target = "plane", plane
            if kind is None:
                raise FeatureError("%s: pick the face or plane it %s"
                                   % (self.name, what))
            if kind == "point":
                raise FeatureError("%s: it runs between faces or planes, "
                                   "not points" % self.name)
            ends.append((target, face))
        n = _unit(normal)
        centre = kernel.shape_centre(profile)
        box = kernel.bounding_box(kernel.compound(
            [profile] + [f for _t, f in ends if f is not None]))
        reach = 2.0 * math.dist(box[:3], box[3:]) + 10.0
        for target, face in ends:
            if face is None:
                reach += 2.0 * abs(sum((target.origin[i] - centre[i]) * n[i]
                                       for i in range(3)))
        run = kernel.extrude(
            kernel.translate(profile, [-n[i] * reach for i in range(3)]),
            n, 2.0 * reach, 0.0)
        cutters = []
        for target, face in ends:
            if face is None:
                cutters.append(kernel.plane_face(run, target.origin,
                                                 target.normal))
            elif self.extend_face:
                cutters.append(kernel.extended_face(face, 2.0 * reach))
            else:
                cutters.append(face)
        pieces = kernel.split_pieces(run, cutters)
        between = []
        for piece in pieces:
            lo, hi = kernel.depth_range(piece, centre, n)
            if lo <= -reach + 1e-6 or hi >= reach - 1e-6:
                continue
            if all(kernel.distance_between(piece, c) < 1e-6
                   for c in cutters):
                between.append(piece)
        if not between:
            raise FeatureError(
                "%s: the profile does not run between those two%s"
                % (self.name, "" if self.extend_face else
                   "; tick Extend Face if one stops short"))
        return between[0] if len(between) == 1 else kernel.fuse_all(between)

    def _from_distance(self, ctx: BuildContext, profile: TopoDS_Shape,
                       normal: Sequence[float], depth: float,
                       taper: float) -> TopoDS_Shape:
        """A distance from a flat face or a plane rather than the sketch,
        Inventor's From.  Square to the extrusion the profile simply moves
        there; on a tilt both ends of it take the slope."""
        kind, target, _face = self._target(ctx, self.from_ref,
                                           self.from_plane, "starts from")
        if kind != "plane":
            raise FeatureError("%s: it starts from a flat face or a plane"
                               % self.name)
        n = _unit(normal)
        m = _unit(target.normal)
        facing = sum(n[i] * m[i] for i in range(3))
        if abs(facing) < 1e-6:
            raise FeatureError("%s: the face it starts from runs alongside "
                               "it" % self.name)
        centre = kernel.shape_centre(profile)
        # along the normal from the profile to where it starts
        t = sum((target.origin[i] - centre[i]) * m[i]
                for i in range(3)) / facing
        if abs(abs(facing) - 1.0) < 1e-9:
            moved = kernel.translate(profile, [n[i] * t for i in range(3)])
            return kernel.extrude(moved, n, depth, taper)
        if abs(taper) > 1e-9:
            raise FeatureError("%s: a taper needs the face it starts from "
                               "square to it" % self.name)
        box = kernel.bounding_box(profile)
        size = (math.dist(box[:3], box[3:]) + abs(t) + abs(depth)) * 2.0 \
            + 10.0
        run = kernel.extrude(
            kernel.translate(profile, [n[i] * (t - size) for i in range(3)]),
            n, 2.0 * size, 0.0)
        start = [centre[i] + n[i] * t for i in range(3)]
        end = [start[i] + n[i] * depth for i in range(3)]
        middle = [start[i] + n[i] * depth / 2.0 for i in range(3)]
        tool = kernel.boolean(run, kernel.half_box(start, m, middle, size * 4),
                              "intersect")
        return kernel.boolean(tool, kernel.half_box(end, m, middle, size * 4),
                              "intersect")

    # -- Match Shape --------------------------------------------------------

    def _open_profile(self, ctx: BuildContext):
        """(region, plane, square) for Match Shape: the sketch plane on the
        chosen side of the open profile."""
        sketch = ctx.sketches.get(self.sketch_id) if self.sketch_id else None
        if sketch is None:
            raise FeatureError("%s: Match Shape needs the sketch with the "
                               "open profile" % self.name)
        wire = kernel.open_chain_wire(sketch)
        if wire is None:
            raise FeatureError("%s: the sketch has no open profile to match"
                               % self.name)
        if ctx.shape is None:
            raise FeatureError("%s: Match Shape needs a solid for the profile "
                               "to meet" % self.name)
        try:
            region, square = kernel.match_region(
                wire, sketch.plane.origin, sketch.plane.normal, ctx.shape,
                self.match_flip)
        except KernelError as exc:
            raise FeatureError("%s: %s" % (self.name, exc)) from exc
        return region, sketch.plane, square

    def _thin_profile(self, ctx: BuildContext):
        """(the wall, its plane): the chosen regions given a wall along
        their edges, or, with no region chosen, the sketch's open profile
        given one."""
        t = ctx.evaluate(self.thickness, "%s thickness" % self.name)
        if t <= 0:
            raise FeatureError("%s: the wall thickness must be more than 0"
                               % self.name)
        side = self.thin_side if self.thin_side in (
            "one", "other", "middle") else "one"
        try:
            if len(self.profiles):
                region, plane = resolve_profile(ctx, self.profiles,
                                                self.name, self.sketch_id)
                walls = [self._wall(ctx, face, t, side) for face in
                         kernel.explore(region, kernel.TopAbs_FACE)]
                return (walls[0] if len(walls) == 1
                        else kernel.compound(walls)), plane
            sid = self.sketch_id or next(iter(self.profiles.sketch_ids()),
                                         0)
            sketch = ctx.sketches.get(sid) if sid else None
            if sketch is None:
                raise FeatureError("%s: pick a profile, or a sketch with an "
                                   "open one" % self.name)
            wire = kernel.open_chain_wire(sketch)
            if wire is not None:
                return kernel.thin_open(wire, t, side), sketch.plane
            region, plane = resolve_profile(ctx, self.profiles, self.name,
                                            sid)
            walls = [self._wall(ctx, face, t, side) for face in
                     kernel.explore(region, kernel.TopAbs_FACE)]
            return (walls[0] if len(walls) == 1
                    else kernel.compound(walls)), plane
        except KernelError as exc:
            raise FeatureError("%s: %s" % (self.name, exc)) from exc

    def _matched(self, ctx: BuildContext, tool: TopoDS_Shape,
                 square: TopoDS_Shape,
                 normal: Sequence[float]) -> TopoDS_Shape:
        """What a cut takes is everything on the profile's side; what a
        join adds is only what the profile and the part close in between
        them, nothing open to the outside."""
        if self.operation in (CUT, INTERSECT):
            return tool
        box = kernel.bounding_box(kernel.compound([ctx.shape, tool]))
        sides = kernel.walls(square, _unit(normal),
                             2.0 * math.dist(box[:3], box[3:]) + 10.0)
        pieces = kernel.explore(kernel.boolean(tool, ctx.shape, "cut"),
                                kernel.TopAbs_SOLID)
        kept = [p for p in pieces if kernel.distance_between(p, sides) > 1e-6]
        if not kept:
            raise FeatureError("%s: the profile and the part close nothing in "
                               "on that side; try the other side" % self.name)
        return kept[0] if len(kept) == 1 else kernel.fuse_all(kept)

    def _to_plane(self, ctx: BuildContext, profile: TopoDS_Shape,
                  normal: Sequence[float], target: SketchPlane,
                  label: str, taper: float = 0.0) -> TopoDS_Shape:
        """Run the profile along its normal until it meets a plane.

        A plane square to the extrude is simply a distance.  A tilted one
        cuts the end off at its own angle, the way Inventor's To does: the
        prism is run out past it and trimmed back to it.
        """
        n = _unit(normal)
        nt = _unit(target.normal)
        facing = sum(n[i] * nt[i] for i in range(3))
        if abs(facing) < 1e-6:
            raise FeatureError("%s: %s runs alongside the extrude, so it "
                               "never meets it" % (self.name, label))

        def reach(point) -> float:
            """How far along the normal from a point to the target plane."""
            return sum(nt[i] * (target.origin[i] - point[i])
                       for i in range(3)) / facing

        xmin, ymin, zmin, xmax, ymax, zmax = kernel.bounding_box(profile)
        corners = [(x, y, z) for x in (xmin, xmax) for y in (ymin, ymax)
                   for z in (zmin, zmax)]
        reaches = [reach(c) for c in corners]
        if min(reaches) < -1e-6 and max(reaches) > 1e-6:
            raise FeatureError("%s: %s passes through the profile itself"
                               % (self.name, label))
        sign = 1.0 if sum(reaches) > 0 else -1.0
        far = max(abs(r) for r in reaches)
        if far < 1e-6:
            raise FeatureError("%s: the profile already lies on %s"
                               % (self.name, label))
        if abs(abs(facing) - 1.0) < 1e-9:
            return kernel.extrude(profile, n, sign * far, taper)

        # tilted: run past the plane, then keep only the near side of it.
        # One that widens meets the slope further out
        if taper > 0:
            lean = math.tan(math.radians(taper)) \
                * math.sqrt(max(0.0, 1.0 - facing * facing)) / abs(facing)
            if lean >= 0.99:
                raise FeatureError("%s: with that taper its side runs "
                                   "alongside %s, so it never meets it"
                                   % (self.name, label))
            far /= 1.0 - lean
        tool, end, short = _leaning(profile, n, sign * (far * 1.5 + 1.0),
                                    taper)
        if short is not None and end < far:
            raise short
        centre = kernel.shape_centre(profile)
        size = 4.0 * (far + max(xmax - xmin, ymax - ymin, zmax - zmin)) + 10.0
        keep = kernel.half_box(target.origin, nt, centre, size)
        try:
            return kernel.boolean(tool, keep, "intersect")
        except KernelError as exc:
            raise FeatureError("%s: %s" % (self.name, exc)) from exc

    def summary(self) -> str:
        def end(ref, name):
            if ref is self.to_ref and not len(ref) and self.to_outside:
                return "a face of %s" % (self.to_outside_label
                                         or "another part")
            return ("a picked %s" % ref.refs[0].kind if len(ref)
                    else name or "?")

        if self.extent == "to_plane":
            what = "to %s" % end(self.to_ref, self.to_plane)
        elif self.extent == "to_next":
            what = "to next"
        elif self.extent == "from_to":
            what = "from %s to %s" % (end(self.from_ref, self.from_plane),
                                      end(self.to_ref, self.to_plane))
        elif self.extent == "through_all":
            what = "through all" if self.one_way else "through all both ways"
        elif self.extent == "symmetric":
            what = "%s symmetric" % self.distance
        elif self.extent == "asymmetric":
            what = "%s and %s" % (self.distance, self.distance2)
        else:
            what = self.distance
        profiles = ("%d profile(s)" % len(self.profiles) if self.profiles
                    else "whole sketch" if self.sketch_id
                    else "no profile selected")
        return "%s: %s, %s, %s" % (self.name, what, profiles, self.output_summary())

    def field_dict(self) -> Dict[str, Any]:
        return {
            "sketch_id": self.sketch_id,
            "profiles": self.profiles.to_list(),
            "distance": self.distance,
            "extent": self.extent,
            "operation": self.operation, "body_name": self.body_name,
            "reversed": self.reversed,
            "taper": self.taper,
            "to_plane": self.to_plane,
            "to_ref": self.to_ref.to_list(),
            **({"to_outside": self.to_outside,
                "to_outside_label": self.to_outside_label}
               if self.to_outside else {}),
            **({"next_others": True, "next_outside": self.next_outside}
               if self.next_others else {}),
            "extend_face": self.extend_face,
            "from_plane": self.from_plane,
            "from_ref": self.from_ref.to_list(),
            "distance2": self.distance2,
            "taper2": self.taper2,
            "match_shape": self.match_shape,
            "match_flip": self.match_flip,
            **({"thin": True, "thickness": self.thickness,
                "thin_side": self.thin_side} if self.thin else {}),
            **({"thin_version": self.thin_version,
                "wall_changed": self.wall_changed} if self.thin_version != 1
               and (self.thin or self.fit not in ("0", "")) else {}),
            **({"fit": self.fit} if self.fit not in ("0", "") else {}),
            **({"one_way": True} if self.one_way else {}),
            # not written for an older one: it saves as it was
            **({"tapers": True} if self.tapers else {}),
        }

    def load_fields(self, data: Dict[str, Any]) -> None:
        self.sketch_id = int(data.get("sketch_id", 0))
        self.profiles = ProfileSelection.from_list(data.get("profiles"))
        self.distance = str(data.get("distance", "10"))
        self.to_plane = str(data.get("to_plane", ""))
        self.extent = data.get("extent", "distance")
        self.operation = data.get("operation", JOIN)
        self.body_name = str(data.get("body_name", ""))
        self.reversed = bool(data.get("reversed", False))
        self.taper = str(data.get("taper", "0"))
        self.to_ref = RefSet.from_list(data.get("to_ref", []))
        self.to_outside = str(data.get("to_outside", ""))
        self.to_outside_label = str(data.get("to_outside_label", ""))
        self.next_others = bool(data.get("next_others", False))
        self.next_outside = str(data.get("next_outside", ""))
        self.extend_face = bool(data.get("extend_face", False))
        self.from_plane = str(data.get("from_plane", ""))
        self.from_ref = RefSet.from_list(data.get("from_ref", []))
        self.distance2 = str(data.get("distance2", "5"))
        self.taper2 = str(data.get("taper2", "0"))
        self.match_shape = bool(data.get("match_shape", False))
        self.match_flip = bool(data.get("match_flip", False))
        self.thin = bool(data.get("thin", False))
        self.thin_version = int(data.get("thin_version", 1))
        self.wall_changed = bool(data.get("wall_changed", True))
        self.thickness = str(data.get("thickness", "2"))
        self.thin_side = str(data.get("thin_side", "one"))
        self.fit = str(data.get("fit", "0"))
        self.one_way = bool(data.get("one_way", False))
        self.tapers = bool(data.get("tapers", False))


def _through_all_reach(shape: Optional[TopoDS_Shape], plane: SketchPlane) -> float:
    """A distance guaranteed to clear the whole body in either direction."""
    if shape is None:
        return 100.0
    xmin, ymin, zmin, xmax, ymax, zmax = kernel.bounding_box(shape)
    corners = [(x, y, z) for x in (xmin, xmax) for y in (ymin, ymax)
               for z in (zmin, zmax)]
    reach = max(abs(plane.distance_to(c)) for c in corners)
    return max(reach * 1.5 + 10.0, 10.0)


@dataclass
class ProfileSelection:
    """The closed regions a feature consumes, wherever they came from.

    A profile is identified by its sketch and by where its centre sits in
    that sketch's coordinates, so editing the sketch keeps the selection
    pointing at the same loop even as entity ids and face ordering change.
    Nothing is selected by default: a feature has to be told which regions
    it uses, rather than quietly swallowing a whole sketch.
    """

    items: List[Tuple[int, float, float]] = field(default_factory=list)
    tolerance: float = 2.0
    # what bounds each, the ids of the sketch's curves, learnt as it is
    # built: a region a size moves far away is found again by these
    bounds: Dict[Tuple[int, float, float], Tuple[int, ...]] = field(
        default_factory=dict)

    def __bool__(self) -> bool:
        return bool(self.items)

    def __len__(self) -> int:
        return len(self.items)

    def __iter__(self):
        return iter(self.items)

    def add(self, sketch_id: int, centre: Tuple[float, float]) -> None:
        if not self.contains(sketch_id, centre):
            self.items.append((int(sketch_id), float(centre[0]),
                               float(centre[1])))

    def remove(self, sketch_id: int, centre: Tuple[float, float]) -> bool:
        for entry in list(self.items):
            if entry[0] == sketch_id and math.dist(centre,
                                                   entry[1:]) < self.tolerance:
                self.items.remove(entry)
                return True
        return False

    def toggle(self, sketch_id: int, centre: Tuple[float, float]) -> None:
        if not self.remove(sketch_id, centre):
            self.add(sketch_id, centre)

    def contains(self, sketch_id: int, centre: Tuple[float, float]) -> bool:
        return any(entry[0] == sketch_id
                   and math.dist(centre, entry[1:]) < self.tolerance
                   for entry in self.items)

    def sketch_ids(self) -> List[int]:
        seen: List[int] = []
        for sketch_id, _u, _v in self.items:
            if sketch_id not in seen:
                seen.append(sketch_id)
        return seen

    def follow(self, entry, centre, bounds) -> None:
        """The region an entry stands for is here now, bounded by these."""
        now = (entry[0], float(centre[0]), float(centre[1]))
        if math.dist(now[1:], entry[1:]) < 1e-6:
            now = tuple(entry)
        elif now in self.items:
            return
        self.items[self.items.index(entry)] = now
        self.bounds.pop(tuple(entry), None)
        if bounds:
            self.bounds[now] = tuple(bounds)

    def to_list(self) -> List[List[Any]]:
        return [[e[0], e[1], e[2]] + ([list(self.bounds[tuple(e)])]
                                      if self.bounds.get(tuple(e)) else [])
                for e in self.items]

    @classmethod
    def from_list(cls, data) -> "ProfileSelection":
        out = cls()
        for entry in (data or []):
            if len(entry) >= 3:
                item = (int(entry[0]), float(entry[1]), float(entry[2]))
                out.items.append(item)
                if len(entry) > 3 and entry[3]:
                    out.bounds[item] = tuple(int(i) for i in entry[3])
        return out


def collect_regions(ctx: BuildContext, only=None) -> List[Dict[str, Any]]:
    """Every closed region in every sketch built so far, or in those of the
    ids in ``only``: working out a sketch's regions is slow, and a feature
    asks about one or two of a part's many."""
    found: List[Dict[str, Any]] = []
    for sketch_id, sketch in ctx.sketches.items():
        if only is not None and sketch_id not in only:
            continue
        try:
            regions = kernel.sketch_regions(sketch)
        except Exception:
            continue
        for region in regions:
            entry = dict(region)
            entry["sketch_id"] = sketch_id
            entry["sketch"] = sketch
            found.append(entry)
    return found


def resolve_profile(ctx: BuildContext, profiles: ProfileSelection,
                    name: str, sketch_id: int = 0
                    ) -> Tuple[TopoDS_Shape, SketchPlane]:
    """The shape a feature works on, plus the plane it was drawn on.

    ``sketch_id`` is the older whole-sketch form: files written before
    profiles existed, and scripts that build a feature without picking
    regions, fall back to using every region of that sketch.  The editor
    never sets it - a feature created in the UI starts with nothing
    selected and says so.
    """
    if not profiles:
        # The whole-sketch form keeps its original meaning - outer loops
        # minus the loops inside them - rather than the region partition,
        # so a plate drawn with a hole still extrudes with the hole.
        sketch = ctx.sketches.get(sketch_id) if sketch_id else None
        if sketch is not None:
            try:
                return kernel.sketch_profile(sketch), sketch.plane
            except kernel.KernelError as exc:
                raise FeatureError("%s: %s" % (name, exc)) from exc
        raise FeatureError("%s: no profile selected - pick one or more "
                           "closed regions" % name)

    available = collect_regions(ctx, {entry[0] for entry in profiles})

    def bounds_of(region) -> Tuple[int, ...]:
        if "bounds" not in region:
            region["bounds"] = kernel.region_bounds(region["face"],
                                                    region["sketch"])
        return region["bounds"]

    chosen: List[Dict[str, Any]] = []
    for entry in list(profiles):
        wanted_sketch, u, v = entry
        here = sorted((r for r in available
                       if r["sketch_id"] == wanted_sketch),
                      key=lambda r: math.dist((u, v), r["centre"]))
        known = profiles.bounds.get(tuple(entry))
        # the one with the same curves round it, nearest first
        same = next((r for r in here if bounds_of(r) == known), None) \
            if known else None
        if same is not None:
            if same not in chosen:
                chosen.append(same)
                profiles.follow(entry, same["centre"], known)
            continue
        best, best_distance = None, math.inf
        for region in here:
            distance = math.dist((u, v), region["centre"])
            # a large region's identity point can travel a long way when a
            # parameter changes; a small one must not be mistaken for its
            # neighbour, so the allowance follows the region's own size
            allowed = max(profiles.tolerance,
                          math.sqrt(max(region["area"], 1.0)) * 0.5)
            if distance < min(best_distance, allowed):
                best, best_distance = region, distance
        if best is not None and best not in chosen:
            chosen.append(best)
            profiles.follow(entry, (u, v), bounds_of(best))

    if not chosen:
        raise FeatureError(
            "%s: the profiles it used no longer exist - reselect them" % name)

    plane = chosen[0]["sketch"].plane
    faces = [region["face"] for region in chosen]
    if len(faces) == 1:
        return faces[0], plane
    # Regions that share an edge become a single face, so extruding them
    # gives one solid with one top rather than two prisms glued together
    # with a seam down the middle.  Islands that do not touch stay separate
    # inside the result, which is what lets one extrude cover several.
    merged = kernel.fuse_all(faces)
    if merged is None:
        raise FeatureError("%s: the chosen profiles produced nothing" % name)
    return kernel.unify(merged), plane


def _beside(plane: SketchPlane, points, radius: float, away: float):
    """Spots next to each hole point, ``away`` along the plane's normal:
    on its middle, and round it, where a hole that is there already has
    left the material."""
    n = plane.normal
    for c in points:
        yield [tuple(p + away * q for p, q in zip(plane.to_3d(
            c.x + radius * dx, c.y + radius * dy), n))
            for dx, dy in ((0, 0), (1, 0), (-1, 0), (0, 1), (0, -1))]


def _material_side(shape: TopoDS_Shape, plane: SketchPlane, points,
                   radius: float) -> int:
    """Which side of the plane the material at the hole points is on: 1 along
    its normal, -1 against it, 0 when it is on both, on neither, or the
    points do not agree."""
    inside = kernel.inside_test(shape)
    votes = 0
    for ahead, behind in zip(_beside(plane, points, radius * 1.02, 0.01),
                             _beside(plane, points, radius * 1.02, -0.01)):
        for a, b in zip(ahead, behind):
            here = inside(a), inside(b)
            if here[0] != here[1]:
                votes += 1 if here[0] else -1
                break
    return (votes > 0) - (votes < 0)


def _drill_direction(shape: Optional[TopoDS_Shape], plane: SketchPlane,
                     flip: bool, points=(), radius: float = 0.0
                     ) -> Tuple[float, float, float]:
    """Which way a hole should be drilled: into the material by default.

    Sketch planes can sit on either side of a body - the bottom face of a box
    has its normal pointing away from the solid - so picking the direction
    from the geometry beats picking it from the plane's normal.  ``flip``
    reverses whatever that comes out to be.

    With ``points``, the hole's centres, it is the material there that
    decides. How the body's box lies decides only when that says nothing:
    an arm standing out of the face makes most of the box lie outside it.
    """
    n = plane.normal
    direction = tuple(-c for c in n)

    if shape is not None:
        xmin, ymin, zmin, xmax, ymax, zmax = kernel.bounding_box(shape)
        corners = [(x, y, z) for x in (xmin, xmax) for y in (ymin, ymax)
                   for z in (zmin, zmax)]
        offsets = [plane.distance_to(c) for c in corners]
        above = sum(o for o in offsets if o > 0)
        below = -sum(o for o in offsets if o < 0)
        side = _material_side(shape, plane, points, radius) if points else 0
        if side > 0 or (not side and above > below):
            direction = n

    return tuple(-c for c in direction) if flip else direction


@dataclass
class RevolveFeature(Feature):
    type_name: str = "revolve"
    icon: str = "revolve"
    name: str = "Revolve"
    sketch_id: int = 0
    profiles: "ProfileSelection" = field(
        default_factory=lambda: ProfileSelection())
    angle: str = "360"
    operation: str = JOIN
    body_name: str = ""
    # X / Y of the sketch plane, "entity" for a sketch line, or
    # "axis:<name>" for an origin or work axis
    axis: str = "X"
    axis_entity: int = 0     # sketch entity id when axis == "entity"
    reversed: bool = False
    # off in a file from before sizes that make no sense were refused
    strict: bool = True
    # angle: one way from the sketch; symmetric: half of it each way;
    # asymmetric: that much one way and ``angle2`` the other; to: round to
    # a face or a plane; to_next: round to whatever it meets first
    extent: str = "angle"
    angle2: str = "30"
    to_plane: str = ""
    to_ref: RefSet = field(default_factory=RefSet)
    extend_face: bool = False

    def depends_on(self) -> List[int]:
        ids = self.profiles.sketch_ids()
        return ids or ([self.sketch_id] if self.sketch_id else [])

    def build(self, ctx: BuildContext) -> None:
        line = None
        if self.operation == SURFACE and not self.profiles:
            from . import surfaces
            line = surfaces.open_line(ctx, self)
        if line is not None:
            profile, plane = line
        else:
            profile, plane = resolve_profile(ctx, self.profiles, self.name,
                                             self.sketch_id)
        angle = ctx.evaluate(self.angle, "%s angle" % self.name)
        # how far behind the sketch it begins
        behind = 0.0
        if self.extent == "symmetric":
            behind = angle / 2.0
        elif self.extent == "asymmetric":
            behind = ctx.evaluate(self.angle2, "%s angle B" % self.name)
            if angle <= 0 or behind <= 0:
                raise FeatureError("%s: both angles must be more than zero"
                                   % self.name)
            angle += behind
        if abs(angle) > 360.0 + 1e-9:
            # the kernel would quietly leave out the whole turns
            _refuse(ctx, self, "the angle cannot be more than 360 degrees")
        if self.reversed:
            angle, behind = -angle, -behind

        # the axis is expressed in the sketch the profile came from
        ids = self.profiles.sketch_ids() or ([self.sketch_id]
                                             if self.sketch_id else [])
        sketch = ctx.sketches.get(ids[0]) if ids else None
        if self.axis.startswith(AXIS_PREFIX):
            named = ctx.axes.get(self.axis[len(AXIS_PREFIX):])
            if named is None:
                raise FeatureError("%s: axis %s no longer exists"
                                   % (self.name,
                                      self.axis[len(AXIS_PREFIX):]))
            origin, axis_dir = named.origin, named.direction
        else:
            origin, axis_dir = (self._axis(sketch) if sketch is not None
                                else (plane.origin, plane.xdir))
        if self.extent in ("to", "to_next"):
            if line is not None:
                raise FeatureError("%s: an open line is turned by an angle; "
                                   "pick a closed profile to run up to "
                                   "something" % self.name)
            try:
                tool = self._until(ctx, profile, origin, axis_dir)
            except KernelError as exc:
                raise FeatureError("%s: %s" % (self.name, exc)) from exc
            _apply_checked(ctx, self, tool, self.operation,
                           name=self.body_name, targets=self.solids)
            return
        if line is not None:
            try:
                made = surfaces.turned_line(profile, origin, axis_dir, angle)
            except KernelError as exc:
                raise FeatureError("%s: %s" % (self.name, exc)) from exc
            if behind:
                made = kernel.rotate(made, origin, axis_dir, -behind)
            ctx.add_quilt(made, self.body_name)
            return
        try:
            tool, hist = kernel.revolve_h(profile, origin, axis_dir, angle)
        except KernelError as exc:
            raise FeatureError("%s: %s (does the profile cross the axis?)"
                               % (self.name, exc)) from exc
        tags = None
        if provenance.ENABLED:
            try:
                tags = provenance.tag_prism(tool, hist, profile, self.id,
                                            sketch, plane)
            except Exception:
                tags = None
        if behind:
            # turned back whole, so every face is still the one it was
            tool = kernel.rotate(tool, origin, axis_dir, -behind)
            if tags is not None:
                turned = provenance.FaceTags(tool)
                if turned.count == tags.count:
                    turned.tags = {i: set(r) for i, r in tags.tags.items()}
                    tags = turned
                else:
                    tags = None
        _apply_checked(ctx, self, tool, self.operation, name=self.body_name,
                       targets=self.solids, tool_tags=tags)

    def _until(self, ctx: BuildContext, profile: TopoDS_Shape,
               origin: Sequence[float], axis_dir: Sequence[float]
               ) -> TopoDS_Shape:
        """Turned until it meets what it ends at: run nearly all the way
        round, cut there, and the piece that starts at the sketch kept."""
        removing = self.operation in (CUT, INTERSECT)
        if self.extent == "to":
            kind, plane, face = _end_picked(ctx, self.name, self.to_ref,
                                            self.to_plane, "runs to")
            if kind not in ("plane", "face"):
                raise FeatureError("%s: pick the face or plane to revolve to"
                                   % self.name)
        elif ctx.shape is None:
            raise FeatureError("%s: To Next needs a solid ahead for it to "
                               "stop at" % self.name)
        way = [-c for c in axis_dir] if self.reversed else list(axis_dir)
        nearly = 359.9
        kept: List[TopoDS_Shape] = []
        for region in kernel.faces(profile) or [profile]:
            whole = kernel.revolve(region, origin, way, nearly)
            centre = kernel.shape_centre(region)
            start = [centre[i] - origin[i] for i in range(3)]
            if self.extent == "to_next":
                pieces = kernel.explore(kernel.boolean(
                    whole, ctx.shape, "intersect" if removing else "cut"),
                    kernel.TopAbs_SOLID)
            else:
                # made for each region: one is no wider than what it cuts
                box = kernel.bounding_box(kernel.compound(
                    [whole] + ([face] if face is not None else [])))
                size = 2.0 * math.dist(box[:3], box[3:]) + 10.0
                cutter = kernel.plane_face(
                    whole, plane.origin, plane.normal) \
                    if face is None else kernel.extended_face(
                        face, size) if self.extend_face else face
                pieces = kernel.split_pieces(whole, [cutter])
            spans = [kernel.turn_range(p, origin, way, start)
                     for p in pieces]
            # a cut To Next goes through the first material it comes to
            first = min((s[0] for s in spans), default=0.0) \
                if removing and self.extent == "to_next" else 0.0
            near = [p for p, (lo, hi) in zip(pieces, spans)
                    if lo < first + 1e-3 and hi < nearly - 1e-3]
            if not near and self.extent == "to_next":
                raise FeatureError("%s: there is nothing that way for it to "
                                   "stop at; try the other direction"
                                   % self.name)
            if not near:
                raise FeatureError(
                    "%s: turned that way it never meets what it runs to"
                    % self.name if self.extend_face or face is None else
                    "%s: the face does not cover the whole profile%s"
                    % (self.name, "; tick Extend Face to run it out"))
            kept += near
        return kept[0] if len(kept) == 1 else kernel.fuse_all(kept)

    def _axis(self, sketch: Sketch) -> Tuple[Sequence[float], Sequence[float]]:
        plane = sketch.plane
        if self.axis == "entity" and self.axis_entity in sketch.entities:
            ent = sketch.entities[self.axis_entity]
            if ent.kind == "line" and len(ent.points) >= 2:
                a = sketch.points[ent.points[0]]
                b = sketch.points[ent.points[1]]
                p1 = plane.to_3d(a.x, a.y)
                p2 = plane.to_3d(b.x, b.y)
                d = tuple(p2[i] - p1[i] for i in range(3))
                if math.sqrt(sum(c * c for c in d)) > 1e-9:
                    return p1, d
        if self.axis == "Y":
            return plane.origin, plane.ydir
        return plane.origin, plane.xdir

    def summary(self) -> str:
        about = (self.axis[len(AXIS_PREFIX):]
                 if self.axis.startswith(AXIS_PREFIX) else self.axis)
        size = {"symmetric": "%s deg symmetric" % self.angle,
                "asymmetric": "%s and %s deg" % (self.angle, self.angle2),
                "to": "to a face", "to_next": "to the next face"
                }.get(self.extent, "%s deg" % self.angle)
        return "%s: %s about %s, %s" % (self.name, size, about,
                                        self.output_summary())

    def field_dict(self) -> Dict[str, Any]:
        return {
            "sketch_id": self.sketch_id,
            "profiles": self.profiles.to_list(),
            "angle": self.angle,
            "operation": self.operation, "body_name": self.body_name,
            "axis": self.axis,
            "axis_entity": self.axis_entity,
            "reversed": self.reversed,
            **({"strict": True} if self.strict else {}),
            # not in the file when it is the one there always was
            **({"extent": self.extent} if self.extent != "angle" else {}),
            **({"angle2": self.angle2} if self.extent == "asymmetric"
               else {}),
            **({"to_plane": self.to_plane, "to_ref": self.to_ref.to_list(),
                "extend_face": self.extend_face}
               if self.extent == "to" else {}),
        }

    def load_fields(self, data: Dict[str, Any]) -> None:
        self.sketch_id = int(data.get("sketch_id", 0))
        self.profiles = ProfileSelection.from_list(data.get("profiles"))
        self.angle = str(data.get("angle", "360"))
        self.operation = data.get("operation", JOIN)
        self.body_name = str(data.get("body_name", ""))
        self.axis = data.get("axis", "X")
        self.axis_entity = int(data.get("axis_entity", 0))
        self.reversed = bool(data.get("reversed", False))
        self.strict = bool(data.get("strict", False))
        self.extent = data.get("extent") if data.get("extent") in (
            "symmetric", "asymmetric", "to", "to_next") else "angle"
        self.angle2 = str(data.get("angle2", "30"))
        self.to_plane = str(data.get("to_plane") or "")
        self.to_ref = RefSet.from_list(data.get("to_ref") or [])
        self.extend_face = bool(data.get("extend_face", False))


# how a coil's size is given, as Inventor's Coil Size tab: two of pitch,
# turns and height, or a flat spiral of a pitch and turns
COIL_METHODS = (("pitch_turns", "Pitch and Revolution"),
                ("turns_height", "Revolution and Height"),
                ("pitch_height", "Pitch and Height"),
                ("spiral", "Spiral"))


@dataclass
class CoilFeature(RevolveFeature):
    """A profile wound round an axis: a spring, a thread, a helical
    groove, or a flat spiral.  The profile and its axis are picked as for
    a Revolve; the size is two of pitch, turns and height."""

    type_name: str = "coil"
    icon: str = "coil"
    name: str = "Coil"
    method: str = "pitch_turns"
    pitch: str = "10"
    turns: str = "5"
    height: str = "50"
    taper: str = "0"
    left_hand: bool = False

    def size(self, ctx: BuildContext) -> Tuple[float, float]:
        """(pitch, turns) as the method gives them."""
        method = self.method if self.method in dict(COIL_METHODS) \
            else "pitch_turns"
        pitch = turns = height = 0.0
        if method != "turns_height":
            pitch = ctx.evaluate(self.pitch, "%s pitch" % self.name)
        if method != "pitch_height":
            turns = ctx.evaluate(self.turns, "%s revolutions" % self.name)
        if method in ("turns_height", "pitch_height"):
            height = ctx.evaluate(self.height, "%s height" % self.name)
        if method == "turns_height" and turns > 0:
            pitch = height / turns
        elif method == "pitch_height" and pitch > 0:
            turns = height / pitch
        if pitch <= 0 or turns <= 0:
            raise FeatureError("%s: the pitch, revolutions and height must "
                               "be more than 0" % self.name)
        return pitch, turns

    def build(self, ctx: BuildContext) -> None:
        profile, plane = resolve_profile(ctx, self.profiles, self.name,
                                        self.sketch_id)
        pitch, turns = self.size(ctx)
        taper = ctx.evaluate(self.taper or "0", "%s taper" % self.name)
        ids = self.profiles.sketch_ids() or ([self.sketch_id]
                                             if self.sketch_id else [])
        sketch = ctx.sketches.get(ids[0]) if ids else None
        if self.axis.startswith(AXIS_PREFIX):
            named = ctx.axes.get(self.axis[len(AXIS_PREFIX):])
            if named is None:
                raise FeatureError("%s: axis %s no longer exists"
                                   % (self.name,
                                      self.axis[len(AXIS_PREFIX):]))
            origin, axis_dir = named.origin, named.direction
        else:
            origin, axis_dir = (self._axis(sketch) if sketch is not None
                                else (plane.origin, plane.xdir))
        if self.reversed:
            axis_dir = tuple(-c for c in axis_dir)
        try:
            tool = kernel.coil(profile, origin, axis_dir, pitch, turns,
                               taper, self.left_hand,
                               spiral=self.method == "spiral")
        except KernelError as exc:
            raise FeatureError("%s: %s" % (self.name, exc)) from exc
        tags = None
        if self.operation == SURFACE:
            # its ends are the profile again, at each end of the wire
            size = sum(kernel.face_area(f) for f in kernel.faces(profile))
            ends = [f for f in kernel.faces(tool)
                    if plane_from_face(f) is not None
                    and abs(kernel.face_area(f) - size) < 1e-3 * size]
            tags = provenance.FaceTags(tool)
            for f, end in zip(ends, ("start", "end")):
                tags.add(f, "%d:%s" % (self.id, end))
        ctx.apply(tool, self.operation, self.id, name=self.body_name,
                  targets=self.solids, tool_tags=tags)

    def summary(self) -> str:
        about = (self.axis[len(AXIS_PREFIX):]
                 if self.axis.startswith(AXIS_PREFIX) else self.axis)
        if self.method == "spiral":
            size = "spiral, %s a turn, %s turns" % (self.pitch, self.turns)
        elif self.method == "turns_height":
            size = "%s turns in %s" % (self.turns, self.height)
        elif self.method == "pitch_height":
            size = "pitch %s, %s high" % (self.pitch, self.height)
        else:
            size = "pitch %s, %s turns" % (self.pitch, self.turns)
        return "%s: %s about %s%s, %s" % (
            self.name, size, about, ", left hand" if self.left_hand else "",
            self.output_summary())

    def field_dict(self) -> Dict[str, Any]:
        out = super().field_dict()
        out.pop("angle", None)
        out.update(method=self.method, pitch=self.pitch, turns=self.turns,
                   height=self.height, taper=self.taper,
                   left_hand=self.left_hand)
        return out

    def load_fields(self, data: Dict[str, Any]) -> None:
        super().load_fields(data)
        self.method = str(data.get("method", "pitch_turns"))
        self.pitch = str(data.get("pitch", "10"))
        self.turns = str(data.get("turns", "5"))
        self.height = str(data.get("height", "50"))
        self.taper = str(data.get("taper", "0"))
        self.left_hand = bool(data.get("left_hand", False))


@dataclass
class SweepFeature(Feature):
    """Drag a profile along a path drawn in another sketch."""

    type_name: str = "sweep"
    icon: str = "sweep"
    name: str = "Sweep"
    sketch_id: int = 0
    profiles: "ProfileSelection" = field(
        default_factory=lambda: ProfileSelection())
    path_id: int = 0
    # The path as Inventor picks it: curves clicked in the view, each as
    # [sketch id, entity id], from as many sketches as it runs through;
    # joined end to end.  Empty: the whole of the sketch path_id names,
    # as a sweep made before it could be picked.
    path: List[List[int]] = field(default_factory=list)
    operation: str = JOIN
    body_name: str = ""
    # follow: the profile turns with the path; parallel: it keeps facing the
    # way it was drawn, Inventor's Fixed
    orientation: str = "follow"
    # how much the sides open along the path (closing, below 0), and how far
    # the profile turns about it from one end to the other
    taper: str = "0"
    twist: str = "0"

    def depends_on(self) -> List[int]:
        ids = self.profiles.sketch_ids()
        ids = ids or ([self.sketch_id] if self.sketch_id else [])
        if self.path:
            return ids + sorted({sid for sid, _e in self.path})
        return ids + [self.path_id]

    def path_wire(self, ctx: BuildContext):
        if self.path:
            edges = []
            for sid, eid in self.path:
                if sid in ctx.curves:
                    from .sketch3d import curve_edge
                    edges.append(curve_edge(ctx, sid, eid, self.name))
                    continue
                sketch = ctx.sketches.get(sid)
                edge = kernel._sketch_edge(sketch, eid) \
                    if sketch is not None and eid in sketch.entities \
                    else None
                if edge is None:
                    raise FeatureError("%s: a curve of its path is gone"
                                       % self.name)
                edges.append(edge)
            return kernel.chain_wire(edges)
        if self.path_id in ctx.curves:
            from .sketch3d import path_wire
            return path_wire(ctx, self.path_id, self.name)
        path_sketch = ctx.sketches.get(self.path_id)
        if path_sketch is None:
            raise FeatureError("%s: pick the curves of its path" % self.name)
        if self.path_id in self.profiles.sketch_ids():
            raise FeatureError("%s: the path must be a different sketch from "
                               "the profile" % self.name)
        return kernel.sketch_path_wire(path_sketch)

    def build(self, ctx: BuildContext) -> None:
        profile, _plane = resolve_profile(ctx, self.profiles, self.name,
                                          self.sketch_id)
        try:
            path = self.path_wire(ctx)
            fixed = self.orientation == "parallel"
            taper = twist = 0.0
            if not fixed:
                taper = ctx.evaluate(self.taper, "%s taper" % self.name)
                twist = ctx.evaluate(self.twist, "%s twist" % self.name)
            if fixed or abs(taper) > 1e-9 or abs(twist) > 1e-9:
                # the faces are matched by where they are, as round corners
                tool = kernel.sweep_shaped(profile, path, taper, twist, fixed)
                hist = kernel.History()
            else:
                tool, hist = kernel.sweep_h(profile, path)
        except KernelError as exc:
            raise FeatureError("%s: %s" % (self.name, exc)) from exc
        if kernel.path_crosses(path):
            ctx.log.append("%s: the sweep runs into itself, because its path "
                           "crosses itself: where it does, the volume and "
                           "mass count the overlap twice" % self.name)
        tags = None
        if provenance.ENABLED:
            try:
                ids = self.profiles.sketch_ids() or (
                    [self.sketch_id] if self.sketch_id else [])
                tags = provenance.tag_prism(
                    tool, hist, profile, self.id,
                    ctx.sketches.get(ids[0]) if ids else None, _plane)
            except Exception:
                tags = None
        ctx.apply(tool, self.operation, self.id, name=self.body_name,
                  targets=self.solids, tool_tags=tags)

    def summary(self) -> str:
        return "%s: along a path, %s" % (self.name, self.output_summary())

    def field_dict(self) -> Dict[str, Any]:
        return {"sketch_id": self.sketch_id, "path_id": self.path_id,
                "path": [list(p) for p in self.path],
                "profiles": self.profiles.to_list(),
                "operation": self.operation, "body_name": self.body_name,
                # not in the file of one that has none of them
                **({"orientation": self.orientation}
                   if self.orientation != "follow" else {}),
                **({"taper": self.taper}
                   if self.taper.strip() not in ("", "0") else {}),
                **({"twist": self.twist}
                   if self.twist.strip() not in ("", "0") else {})}

    def load_fields(self, data: Dict[str, Any]) -> None:
        self.sketch_id = int(data.get("sketch_id", 0))
        self.profiles = ProfileSelection.from_list(data.get("profiles"))
        self.path_id = int(data.get("path_id", 0))
        self.path = [[int(p[0]), int(p[1])] for p in data.get("path") or []
                     if isinstance(p, (list, tuple)) and len(p) >= 2]
        self.operation = data.get("operation", JOIN)
        self.body_name = str(data.get("body_name", ""))
        self.orientation = "parallel" \
            if data.get("orientation") == "parallel" else "follow"
        self.taper = str(data.get("taper") or "0")
        self.twist = str(data.get("twist") or "0")


@dataclass
class LoftFeature(Feature):
    """Blend between two or more sketch profiles."""

    type_name: str = "loft"
    icon: str = "loft"
    name: str = "Loft"
    sections: List[int] = field(default_factory=list)
    # Inventor's Loft: each section a profile clicked in the view, in the
    # order clicked.  Empty: the whole sketches ``sections`` names, as a
    # loft made before profiles could be picked.
    profiles: "ProfileSelection" = field(
        default_factory=lambda: ProfileSelection())
    operation: str = JOIN
    body_name: str = ""
    ruled: bool = False
    closed: bool = True

    def depends_on(self) -> List[int]:
        if self.profiles:
            out: List[int] = []
            for sid, _u, _v in self.profiles:
                if sid not in out:
                    out.append(sid)
            return out
        return list(self.sections)

    def build(self, ctx: BuildContext) -> None:
        profiles = []
        for i, entry in enumerate(list(self.profiles)):
            one = ProfileSelection(items=[entry],
                                   tolerance=self.profiles.tolerance,
                                   bounds=self.profiles.bounds)
            face, _plane = resolve_profile(ctx, one, self.name)
            self.profiles.items[i] = one.items[0]
            profiles.append(face)
        for sid in ([] if self.profiles else self.sections):
            sketch = ctx.sketches.get(sid)
            if sketch is None:
                raise FeatureError("%s: one of its sections is missing"
                                   % self.name)
            profiles.append(kernel.sketch_profile(sketch))
        if len(profiles) < 2:
            raise FeatureError("%s: pick at least two sections" % self.name)

        if self.operation == SURFACE:
            pass                        # its ends are left open anyway
        elif not self.closed and self.operation != NEW_BODY:
            raise FeatureError(
                "%s: closed=false makes an open surface, which cannot %s a "
                "solid; set closed=true (the default) to cap the ends"
                % (self.name, self.operation))

        try:
            tool, hist = kernel.loft_h(profiles, self.closed, self.ruled)
        except KernelError as exc:
            raise FeatureError("%s: %s" % (self.name, exc)) from exc
        tags = None
        if provenance.ENABLED:
            try:
                first = ctx.sketches.get(self.sections[0])
                tags = provenance.tag_prism(tool, hist, profiles[0], self.id,
                                            first, first.plane)
            except Exception:
                tags = None
        ctx.apply(tool, self.operation, self.id, name=self.body_name,
                  targets=self.solids, tool_tags=tags)

    def summary(self) -> str:
        return "%s: %d sections, %s" % (self.name, len(self.sections),
                                        self.output_summary())

    def field_dict(self) -> Dict[str, Any]:
        return {"sections": list(self.sections),
                "profiles": self.profiles.to_list(),
                "operation": self.operation, "body_name": self.body_name,
                "ruled": self.ruled, "closed": self.closed}

    def load_fields(self, data: Dict[str, Any]) -> None:
        self.sections = [int(i) for i in data.get("sections", [])]
        self.profiles = ProfileSelection.from_list(data.get("profiles"))
        self.operation = data.get("operation", JOIN)
        self.body_name = str(data.get("body_name", ""))
        self.ruled = bool(data.get("ruled", False))
        self.closed = bool(data.get("closed", True))


@dataclass
class HoleFeature(Feature):
    """Holes placed at the circle centres of a sketch."""

    type_name: str = "hole"
    icon: str = "hole"
    name: str = "Hole"
    sketch_id: int = 0
    diameter: str = "5"
    depth: str = "10"
    through: bool = True
    # simple / counterbore / countersink / spotface / bearing, or sized
    # from a screw:
    # clearance / tapped / forming / insert / nut (see holes.SCREW_TYPES)
    hole_type: str = "simple"
    # a screw hole: its size, the clearance fit (close, normal, loose), and
    # whether it is printed (holes a little larger) or machined; "auto"
    # goes by the material, and a metal is machined
    size: str = "M3"
    screw_fit: str = "normal"
    process: str = "print"
    # a tapped hole's thread, how deep it goes; "" for the whole hole
    thread_depth: str = ""
    # where its threads are, as last built (threads.Mark), for the view
    # and for drawings
    marks: List[List[float]] = field(default_factory=list)
    # one layer left across the bore under a counterbore, insert or nut,
    # so the floor above prints as a bridge; drilled through afterwards
    bridge_layer: str = "0"
    # a bearing seat: the bearing by name ("6805", "608ZZ"), how many sit
    # side by side, and the fit added to its outside diameter (a printed
    # part wants 0.1 to 0.2, a press fit in metal a little under 0)
    bearing: str = "608"
    bearing_count: int = 1
    fit: str = "0"
    # a chamfer at the seat's mouth, so the bearing finds its way in
    lead_in: str = "0.5"
    cb_diameter: str = "10"
    cb_depth: str = "4"
    cs_angle: str = "90"
    # the angle of the drill's point, below a blind hole's depth; "" for a
    # flat floor, as every hole had before
    tip: str = ""
    flip: bool = False
    # what decides which way it is drilled: the "material" at its points, or
    # the "box" of the body, as holes saved before 0.6.6 have it (turned
    # round by hand where that was wrong, so they keep it)
    aims: str = "material"
    # a through hole drilled only the way it points, from the sketch, as
    # Inventor's is; off, it goes both ways, as it always did before
    one_way: bool = False
    # off in a file from before sizes that make no sense were refused
    strict: bool = True
    # down to a face or a plane rather than a depth, when not through: its
    # floor lies on it, whatever its slope or curve
    up_to: bool = False
    to_plane: str = ""
    to_ref: RefSet = field(default_factory=RefSet)
    extend_face: bool = False
    # the sketch points drilled, by id; none picked: every one it offers
    # unasked, its circles' centres and the points placed on their own
    points: List[int] = field(default_factory=list)

    def depends_on(self) -> List[int]:
        return [self.sketch_id]

    def centres(self, sketch) -> List[int]:
        """The point ids drilled in that sketch."""
        offered = hole_centres(sketch)
        if self.points:
            return [pid for pid in self.points if pid in offered]
        return [pid for pid, kind in offered.items() if kind != "arc"]

    def build(self, ctx: BuildContext) -> None:
        body = ctx.require_shape(self.name)
        sketch = ctx.sketches.get(self.sketch_id)
        if sketch is None:
            raise FeatureError((
                "%s: its sketch is missing or suppressed" if self.sketch_id
                else "%s: pick the flat face it goes in, or its sketch")
                % self.name)

        pids = self.centres(sketch)
        centres = [sketch.points[pid] for pid in pids]
        parts: list = []
        if not centres:
            raise FeatureError("%s: place points or circles in the sketch to "
                               "mark hole centres" % self.name)

        seat = self._seat(ctx) if self.hole_type == "bearing" else None
        screw = self._screw(ctx) if self.hole_type in _SCREW_TYPES \
            else None
        if screw is not None:
            dia = screw["diameter"]
        elif seat is not None:
            # through: the shoulder bore stops on the outer ring; blind: the
            # pocket is the seat itself
            dia = seat[2] if self.through else seat[0]
        else:
            dia = ctx.evaluate(self.diameter, "%s diameter" % self.name)
        if dia <= 0:
            raise FeatureError("%s: diameter must be positive" % self.name)

        plane = sketch.plane
        drill = _drill_direction(
            body, plane, self.flip,
            centres if self.aims == "material" else (), dia / 2.0)
        reach = _through_all_reach(body, plane)

        if self.through:
            back = reach
            if self.one_way and not (self.flip and not any(
                    _overlaps(body, kernel.cylinder(
                        dia / 2.0, reach, plane.to_3d(c.x, c.y), drill))
                    for c in centres)):
                # turned round on a face there is only air that way, and
                # it means drilled from the part's other side: right
                # through, with its head over there
                back = 0.0
            depth = reach + back
        elif self.reaches():
            depth, back = 0.0, 0.0      # each its own, below
        else:
            depth = seat[1] if seat is not None else                 ctx.evaluate(self.depth, "%s depth" % self.name)
            if depth <= 0:
                raise FeatureError("%s: depth must be positive" % self.name)
            if self.hole_type == "spotface":
                # the face is cut first, and the hole measured from it
                depth += max(self._head_depth(ctx, None), 0.0)
            back = 0.0
        point = self._point(ctx, dia)

        tools = []
        in_air = 0
        shallowest = None
        for c in centres:
            base = plane.to_3d(c.x, c.y)
            bore = None
            if self.reaches():
                bore, depth, square = self._bore_to(ctx, base, drill,
                                                    dia / 2.0)
                shallowest = depth if shallowest is None \
                    else min(shallowest, depth)
                # as Inventor's: a drill's point only below a square floor
                point = self._point(ctx, dia) if square else 0.0
            # a through hole starts well clear of the body on the near side
            start = tuple(base[i] - drill[i] * back for i in range(3))
            tool = bore if bore is not None else kernel.cylinder(
                dia / 2.0, depth, start, drill)
            if point > 0:
                tool = kernel.boolean(tool, kernel.cone(
                    dia / 2.0, 0.0, point,
                    tuple(base[i] + drill[i] * depth for i in range(3)),
                    drill), "join")

            # The head recess overlaps the shaft, so it has to be fused into
            # one solid - a compound of overlapping tools cuts unreliably.
            head = None
            if seat is not None and self.through:
                head = kernel.cylinder(seat[0] / 2.0, seat[1], base, drill)
            if seat is not None:
                lead = ctx.evaluate(self.lead_in, "%s lead-in" % self.name)
                if lead > 0:
                    r = seat[0] / 2.0
                    mouth = kernel.cone(r + lead, r, lead, base, drill)
                    head = mouth if head is None else kernel.boolean(
                        head, mouth, "join")
            elif screw is not None and "head_diameter" in screw:
                hd = screw["head_diameter"]
                if screw.get("hex"):
                    head = _hex_prism(plane, c, hd, screw["head_depth"],
                                      drill)
                else:
                    head = kernel.cylinder(hd / 2.0, screw["head_depth"],
                                           base, drill)
            elif self.hole_type in ("counterbore", "spotface"):
                cbd = ctx.evaluate(self.cb_diameter, "%s c'bore diameter" % self.name)
                if cbd <= dia:
                    _refuse(ctx, self,
                            "the spotface has to be wider than the hole"
                            if self.hole_type == "spotface" else
                            "the counterbore has to be wider than the hole")
                cbz = ctx.evaluate(self.cb_depth, "%s c'bore depth" % self.name)
                if cbd > dia and cbz > 0:
                    head = kernel.cylinder(cbd / 2.0, cbz, base, drill)
            elif self.hole_type == "countersink":
                cbd = ctx.evaluate(self.cb_diameter, "%s c'sink diameter" % self.name)
                if cbd <= dia:
                    _refuse(ctx, self, "the countersink has to be wider "
                                       "than the hole")
                ang = ctx.evaluate(self.cs_angle, "%s c'sink angle" % self.name)
                if cbd > dia and 0 < ang < 180:
                    h = (cbd - dia) / 2.0 / math.tan(math.radians(ang / 2.0))
                    head = kernel.cone(cbd / 2.0, dia / 2.0, max(h, 1e-3),
                                       base, drill)
            if head is not None and self.flip and self.through and \
                    kernel.common_volume(body, head) < 1e-6:
                # drilled the other way from the face the sketch is on, the
                # head is where the drill goes in: the far side.  It was
                # left in the air behind, and the hole came out plain
                near = _entry_behind(body, base, drill, back, dia / 2.0)
                if near > 0:
                    away = tuple(-c * near for c in drill)
                    head = kernel.translate(head, away)
                    base = tuple(b + a for b, a in zip(base, away))
            if head is not None and self._in_air(body, head, base, drill,
                                                 dia / 2.0, ctx):
                in_air += 1
            if head is not None:
                tool = kernel.boolean(tool, head, "join")
                layer = ctx.evaluate(self.bridge_layer,
                                     "%s bridge layer" % self.name)
                floor = self._head_depth(ctx, screw)
                if layer > 0 and floor > 0:
                    # the bore is left closed for one layer under the head
                    at = tuple(base[i] + drill[i] * floor for i in range(3))
                    tool = kernel.boolean(tool, kernel.cylinder(
                        dia / 2.0 + 0.01, layer, at, drill), "cut")
            tools.append(tool)
            if provenance.ENABLED:
                try:
                    pid = pids[len(tools) - 1]
                    parts.append(_hole_roles(
                        tool, self.id, pid, dia / 2.0,
                        self._head_radius(ctx),
                        plane, drill, base, depth if point > 0 else None))
                except Exception:
                    pass

        # holes that run into each other are fine too: the cut takes each
        # as a tool of its own
        combined = kernel.compound(tools) if len(tools) > 1 else tools[0]
        tags = None
        if parts:
            tags = provenance.FaceTags(combined)
            for part in parts:
                tags.absorb(part)
        targets = list(self.solids)
        if not targets and len(ctx.live) > 1:
            # none picked: every solid a hole goes into, not just the one,
            # a sketch of holes over two plates drills both
            targets = [b.name for b in ctx.live
                       if any(_overlaps(b.shape, t) for t in tools)]
        thread = None
        if self.hole_type == "tapped" and self.thread_depth.strip():
            thread = ctx.evaluate(self.thread_depth,
                                  "%s thread depth" % self.name)
            if thread <= 0:
                raise FeatureError("%s: thread depth must be positive"
                                   % self.name)
            if not self.through and thread > (
                    depth if shallowest is None else shallowest) + 1e-6:
                raise FeatureError("%s: the thread is deeper than its hole"
                                   % self.name)
        cuts = _apply_checked(
            ctx, self, combined, CUT, targets=targets, tool_tags=tags,
            both_ways=lambda: [kernel.cylinder(
                dia / 2.0, 2 * reach, tuple(
                    p - d * reach for p, d in zip(plane.to_3d(c.x, c.y),
                                                  drill)), drill)
                for c in centres])
        if in_air and cuts:
            what = self.hole_type if self.hole_type in (
                "counterbore", "countersink", "spotface") else "recess"
            ctx.log.append(
                "%s: the %s%s cut%s nothing, there is no material where it "
                "goes; flip drills from the other side" % (
                    self.name, what, "" if in_air == 1 else
                    "s of %d holes" % in_air, "s" if in_air == 1 else ""))
        self.marks = []
        if self.hole_type == "tapped":
            from . import threads
            pitch = threads.match(self._nominal()).pitch
            for c in centres:
                for solid in ctx.live:
                    m = threads.mark_for_bore(
                        solid.shape, plane.to_3d(c.x, c.y), drill,
                        dia / 2.0, pitch, thread)
                    if m is not None:
                        self.marks.append(m.to_list())

    def reaches(self) -> bool:
        """Whether it goes down to a face rather than a depth; a bearing's
        pocket is as deep as the bearing."""
        return self.up_to and not self.through and \
            self.hole_type != "bearing"

    def _bore_to(self, ctx: BuildContext, base, drill, radius: float):
        """(the bore, how deep it is at its shallowest, whether its floor is
        square to it) for a hole down to a face or a plane."""
        kind, plane, _face = _end_picked(ctx, self.name, self.to_ref,
                                         self.to_plane, "runs to")
        if kind not in ("plane", "face"):
            raise FeatureError("%s: pick the face or plane to drill to"
                               % self.name)
        runner = ExtrudeFeature()
        runner.name, runner.to_plane = self.name, self.to_plane
        runner.to_ref, runner.extend_face = self.to_ref, self.extend_face
        bore = runner._to(ctx, kernel.disc(base, drill, radius), drill, 0.0)
        near, far = kernel.reach_along(bore, base, drill)
        if near < -1e-6:
            raise FeatureError("%s: the face it runs to is behind it; flip "
                               "drills from the other side" % self.name)
        square = kind == "plane" and abs(abs(sum(
            a * b for a, b in zip(_unit(plane.normal), _unit(drill))))
            - 1.0) < 1e-9
        return bore, far, square

    def _in_air(self, body, head, base, drill, radius: float,
                ctx: BuildContext) -> bool:
        """Whether a head recess would remove nothing at all."""
        from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt
        axes = gp_Ax2(gp_Pnt(*base), gp_Dir(*drill))
        u, v = axes.XDirection(), axes.YDirection()
        out = radius + 0.3 * max(self._head_radius(ctx) - radius, 0.0)
        inside = kernel.inside_test(body)
        # nearly always one of these is in the material, and that is quick
        for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            if inside((base[0] + out * (dx * u.X() + dy * v.X())
                       + 0.01 * drill[0],
                       base[1] + out * (dx * u.Y() + dy * v.Y())
                       + 0.01 * drill[1],
                       base[2] + out * (dx * u.Z() + dy * v.Z())
                       + 0.01 * drill[2])):
                return False
        try:
            return kernel.common_volume(body, head) < 1e-6
        except KernelError:
            return False

    def _point(self, ctx: BuildContext, dia: float) -> float:
        """How far the drill's point reaches below the hole's depth."""
        if self.through or not self.tip.strip() or \
                self.hole_type in FLAT_HOLES:
            return 0.0
        angle = ctx.evaluate(self.tip, "%s drill point" % self.name)
        if not 0 < angle <= 180:
            raise FeatureError("%s: the drill point's angle must be more than "
                               "0 and no more than 180" % self.name)
        if angle > 179.9:
            return 0.0
        return dia / 2.0 / math.tan(math.radians(angle / 2.0))

    def _nominal(self) -> float:
        from . import holes
        return holes.find(self.size).nominal

    def _seat(self, ctx: BuildContext):
        """A bearing seat's (diameter, depth, shoulder diameter)."""
        from . import bearings
        found = bearings.find(self.bearing)
        if found is None:
            raise FeatureError(
                "%s: no bearing called %r; try 608, 6805 or LM8UU"
                % (self.name, self.bearing))
        fit = ctx.evaluate(self.fit, "%s fit" % self.name)
        count = max(1, int(self.bearing_count))
        return (found.outside + fit, found.width * count, found.outer_land)

    def _screw(self, ctx: Optional[BuildContext] = None
               ) -> Dict[str, float]:
        from . import holes
        try:
            process = self.process
            if process == "auto":
                process = "machine" if getattr(ctx, "metal", False) \
                    else "print"
            return holes.sized(self.hole_type, self.size, self.screw_fit,
                               process,
                               getattr(ctx, "print_allowance", None))
        except KeyError:
            kind = "" if holes.find(self.size) is None else \
                holes.SCREW_TYPES[self.hole_type].lower() + " "
            raise FeatureError("%s: no %ssize for %r; there is %s"
                               % (self.name, kind or "screw ", self.size,
                                  ", ".join(holes.sizes(self.hole_type))))

    def _head_depth(self, ctx: BuildContext, screw) -> float:
        """How deep the head recess goes, 0 for none."""
        if screw is not None:
            return screw.get("head_depth", 0.0)
        if self.hole_type in ("counterbore", "spotface"):
            return ctx.evaluate(self.cb_depth, "%s c'bore depth" % self.name)
        return 0.0

    def _head_radius(self, ctx: BuildContext) -> float:
        """The radius of the counterbore, spotface or countersink, 0 for
        none of them."""
        if self.hole_type in _SCREW_TYPES:
            try:
                screw = self._screw(ctx)
            except FeatureError:
                return 0.0
            if screw.get("hex"):
                return 0.0          # flats, not a round face
            return screw.get("head_diameter", 0.0) / 2.0
        if self.hole_type == "bearing" and self.through:
            try:
                return self._seat(ctx)[0] / 2.0
            except FeatureError:
                return 0.0
        if self.hole_type not in ("counterbore", "countersink", "spotface"):
            return 0.0
        try:
            return ctx.evaluate(self.cb_diameter, "%s head" % self.name) / 2.0
        except FeatureError:
            return 0.0

    def summary(self) -> str:
        depth = "through" if self.through else "to a face" \
            if self.reaches() else self.depth
        if self.hole_type in _SCREW_TYPES:
            from . import holes
            return "%s: %s %s, %s%s" % (
                self.name, holes.SCREW_TYPES[self.hole_type].lower(),
                self.size, depth, ", printed" if self.process == "print"
                else "")
        if self.hole_type == "bearing":
            return "%s: seat for %s%s" % (
                self.name, "%d x " % self.bearing_count
                if self.bearing_count > 1 else "", self.bearing)
        return "%s: %s dia %s, %s" % (self.name, self.diameter, depth,
                                      self.hole_type)

    def field_dict(self) -> Dict[str, Any]:
        return {
            "sketch_id": self.sketch_id, "diameter": self.diameter,
            "depth": self.depth, "through": self.through,
            "hole_type": self.hole_type, "cb_diameter": self.cb_diameter,
            "cb_depth": self.cb_depth, "cs_angle": self.cs_angle,
            "flip": self.flip, "points": list(self.points),
            "bearing": self.bearing, "bearing_count": self.bearing_count,
            "fit": self.fit, "lead_in": self.lead_in,
            "size": self.size, "screw_fit": self.screw_fit,
            "process": self.process, "bridge_layer": self.bridge_layer,
            **({"tip": self.tip} if self.tip.strip() else {}),
            **({"thread_depth": self.thread_depth}
               if self.thread_depth.strip() else {}),
            # not written for an older hole: it saves as it was
            **({"aims": self.aims} if self.aims != "box" else {}),
            **({"one_way": True} if self.one_way else {}),
            **({"strict": True} if self.strict else {}),
            **({"up_to": True, "to_plane": self.to_plane,
                "to_ref": self.to_ref.to_list(),
                "extend_face": self.extend_face} if self.up_to else {}),
            **({"marks": [list(m) for m in self.marks]}
               if self.marks else {}),
        }

    def load_fields(self, data: Dict[str, Any]) -> None:
        self.sketch_id = int(data.get("sketch_id", 0))
        self.diameter = str(data.get("diameter", "5"))
        self.depth = str(data.get("depth", "10"))
        self.through = bool(data.get("through", True))
        self.hole_type = data.get("hole_type", "simple")
        self.cb_diameter = str(data.get("cb_diameter", "10"))
        self.cb_depth = str(data.get("cb_depth", "4"))
        self.cs_angle = str(data.get("cs_angle", "90"))
        self.tip = str(data.get("tip") or "")
        self.flip = bool(data.get("flip", False))
        self.points = [int(p) for p in data.get("points") or []]
        self.bearing = str(data.get("bearing", "608"))
        self.bearing_count = int(data.get("bearing_count", 1) or 1)
        self.fit = str(data.get("fit", "0"))
        self.lead_in = str(data.get("lead_in", "0.5"))
        self.size = str(data.get("size", "M3"))
        self.screw_fit = str(data.get("screw_fit", "normal"))
        self.process = str(data.get("process", "print"))
        self.bridge_layer = str(data.get("bridge_layer", "0"))
        self.thread_depth = str(data.get("thread_depth") or "")
        self.aims = str(data.get("aims") or "box")
        self.one_way = bool(data.get("one_way", False))
        self.strict = bool(data.get("strict", False))
        self.up_to = bool(data.get("up_to", False))
        self.to_plane = str(data.get("to_plane") or "")
        self.to_ref = RefSet.from_list(data.get("to_ref") or [])
        self.extend_face = bool(data.get("extend_face", False))
        self.marks = [[float(c) for c in m] for m in data.get("marks") or []]


_SCREW_TYPES = ("clearance", "tapped", "forming", "insert", "nut")
# pockets for something with a flat end: a drill's point is not left in them
FLAT_HOLES = ("bearing", "insert", "nut")


def _prism(points, direction, length: float) -> TopoDS_Shape:
    """A closed polygon of 3D points pushed ``length`` along a direction."""
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace
    poly = kernel.MakePolygon()
    for p in points:
        poly.Add(kernel.pnt(p))
    poly.Close()
    face = BRepBuilderAPI_MakeFace(poly.Wire(), True).Face()
    return kernel.extrude(face, direction, length)


def _hex_prism(plane, centre, across_flats: float, depth: float,
               drill) -> TopoDS_Shape:
    """A hex nut's pocket at a sketch point, flats along the sketch's X."""
    r = across_flats / math.sqrt(3.0)
    pts = [plane.to_3d(centre.x + r * math.cos(math.radians(60 * k)),
                       centre.y + r * math.sin(math.radians(60 * k)))
           for k in range(6)]
    return _prism(pts, drill, depth)


def _hole_roles(tool: TopoDS_Shape, fid: int, pid: int, radius: float,
                head_radius: float, plane: SketchPlane, drill,
                base, point: Optional[float] = None
                ) -> "provenance.FaceTags":
    """The faces of one hole's tool: its bore, its counterbore, the shoulder
    between them, the cone of a countersink, and the floor of a blind one,
    each named for the sketch point the hole is at.  ``point`` is how deep
    the drill's point begins, for a hole that ends in one and has no floor."""
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.GeomAbs import GeomAbs_SurfaceType as S
    from . import provenance as prov

    tags = prov.FaceTags(tool)
    along = []
    for f in kernel.faces(tool):
        surface = BRepAdaptor_Surface(f)
        kind = surface.GetType()
        if kind == S.GeomAbs_Cylinder:
            r = surface.Cylinder().Radius()
            if abs(r - radius) < 1e-6 * max(1.0, radius):
                tags.add(f, prov.role_name(fid, "wall:p%d" % pid))
            elif head_radius and abs(r - head_radius) < 1e-6 * max(
                    1.0, head_radius):
                tags.add(f, prov.role_name(fid, "cbore:p%d" % pid))
        elif kind == S.GeomAbs_Cone:
            c = kernel.shape_centre(f)
            tip = point is not None and sum(
                (c[i] - base[i]) * drill[i] for i in range(3)) > point - 1e-6
            tags.add(f, prov.role_name(
                fid, ("tip:p%d" if tip else "csink:p%d") % pid))
        elif kind == S.GeomAbs_Plane:
            centre = kernel.shape_centre(f)
            depth = sum((centre[i] - base[i]) * drill[i] for i in range(3))
            along.append((depth, f))
    if along:
        # the plane the furthest in is the floor of a blind hole; one in
        # between is the shoulder of a counterbore
        along.sort(key=lambda a: a[0])
        if point is None:
            tags.add(along.pop()[1], prov.role_name(fid, "floor:p%d" % pid))
        for depth, f in along:
            if depth > 1e-6:
                tags.add(f, prov.role_name(fid, "shoulder:p%d" % pid))
    return tags


def hole_centres(sketch) -> Dict[int, str]:
    """Where a Hole can go in a sketch, point id to what it is: "circle"
    for a circle's centre, "point" for a sketch point on its own, "arc" for
    an arc's centre, which is offered but not taken unasked: a slot's ends
    are arcs too."""
    out: Dict[int, str] = {}
    held = set()
    for e in sketch.entities.values():
        held.update(e.points)
    for e in sketch.entities.values():
        if e.construction or not e.points:
            continue
        if e.kind == "circle":
            out[e.points[0]] = "circle"
    for e in sketch.entities.values():
        if e.kind == "arc" and e.points and e.points[0] not in out:
            out[e.points[0]] = "arc"
    for pid, p in sketch.points.items():
        if pid not in held and not p.origin and pid not in out:
            out[pid] = "point"
    return out


# what a primitive's sizes are: a round one's is a radius, not a diameter
PRIMITIVE_SIZES = {
    "box": {"a": "full size in X", "b": "full size in Y",
            "c": "full size in Z"},
    "cylinder": {"a": "RADIUS", "b": "height"},
    "sphere": {"a": "RADIUS"},
    "cone": {"a": "RADIUS at the bottom", "b": "RADIUS at the top",
             "c": "height"},
    "torus": {"a": "RADIUS of the ring", "b": "RADIUS of the tube"},
}


@dataclass
class PrimitiveFeature(Feature):
    type_name: str = "primitive"
    icon: str = "box"
    name: str = "Box"
    kind: str = "box"           # box / cylinder / sphere / cone / torus
    a: str = "40"
    b: str = "30"
    c: str = "20"
    operation: str = JOIN
    body_name: str = ""
    centred: bool = False
    origin: Tuple[str, str, str] = ("0", "0", "0")

    def build(self, ctx: BuildContext) -> None:
        a = ctx.evaluate(self.a, "%s size" % self.name)
        b = ctx.evaluate(self.b, "%s size" % self.name)
        c = ctx.evaluate(self.c, "%s size" % self.name)
        o = tuple(ctx.evaluate(v, "%s origin" % self.name) for v in self.origin)

        if self.kind == "box":
            tool = kernel.box(a, b, c, o, self.centred)
        elif self.kind == "cylinder":
            org = (o[0], o[1], o[2] - (b / 2.0 if self.centred else 0.0))
            tool = kernel.cylinder(a, b, org)
        elif self.kind == "sphere":
            tool = kernel.sphere(a, o)
        elif self.kind == "cone":
            tool = kernel.cone(a, b, c, o)
        elif self.kind == "torus":
            tool = kernel.torus(a, b, o)
        else:
            raise FeatureError("%s: unknown primitive %r" % (self.name, self.kind))

        tags = provenance.FaceTags(tool)
        for i in range(tags.count):
            tags.tags[i] = {provenance.role_name(self.id, "%s.%d" % (self.kind, i))}
        ctx.apply(tool, self.operation, self.id, name=self.body_name,
                  targets=self.solids, tool_tags=tags)

    def summary(self) -> str:
        return "%s: %s (%s, %s, %s)" % (self.name, self.kind, self.a, self.b,
                                        self.c)

    def field_dict(self) -> Dict[str, Any]:
        return {"kind": self.kind, "a": self.a, "b": self.b, "c": self.c,
                "operation": self.operation, "body_name": self.body_name, "centred": self.centred,
                "origin": list(self.origin)}

    def load_fields(self, data: Dict[str, Any]) -> None:
        self.kind = data.get("kind", "box")
        self.a = str(data.get("a", "40"))
        self.b = str(data.get("b", "30"))
        self.c = str(data.get("c", "20"))
        self.operation = data.get("operation", JOIN)
        self.body_name = str(data.get("body_name", ""))
        self.centred = bool(data.get("centred", False))
        self.origin = tuple(str(v) for v in data.get("origin", ("0", "0", "0")))


def _line_of(shape):
    """(point, direction) of the line a pick stands for: a hole or round
    face's axis, a straight edge, or a circle's axis.  None for others."""
    try:
        from OCP.BRepAdaptor import BRepAdaptor_Curve, BRepAdaptor_Surface
        from OCP.GeomAbs import (GeomAbs_Circle, GeomAbs_Cone,
                                 GeomAbs_Cylinder, GeomAbs_Line)
        from OCP.TopAbs import TopAbs_EDGE, TopAbs_FACE
        from OCP.TopoDS import TopoDS
        if shape.ShapeType() == TopAbs_FACE:
            surf = BRepAdaptor_Surface(TopoDS.Face_s(shape))
            kind = surf.GetType()
            ax = (surf.Cylinder().Axis() if kind == GeomAbs_Cylinder
                  else surf.Cone().Axis() if kind == GeomAbs_Cone else None)
            if ax is None:
                return None
            # the point on the axis at the round face's middle
            c = kernel.shape_centre(shape)
            p, d = ax.Location(), ax.Direction()
            t = sum((c[k] - (p.X(), p.Y(), p.Z())[k]) *
                    (d.X(), d.Y(), d.Z())[k] for k in range(3))
            return ((p.X() + d.X() * t, p.Y() + d.Y() * t,
                     p.Z() + d.Z() * t), (d.X(), d.Y(), d.Z()))
        if shape.ShapeType() == TopAbs_EDGE:
            curve = BRepAdaptor_Curve(TopoDS.Edge_s(shape))
            kind = curve.GetType()
            if kind == GeomAbs_Line:
                ln = curve.Line()
                a = curve.Value(curve.FirstParameter())
                d = ln.Direction()
                return ((a.X(), a.Y(), a.Z()), (d.X(), d.Y(), d.Z()))
            if kind == GeomAbs_Circle:
                ax = curve.Circle().Axis()
                p, d = ax.Location(), ax.Direction()
                return ((p.X(), p.Y(), p.Z()), (d.X(), d.Y(), d.Z()))
    except Exception:                                   # noqa: BLE001
        return None
    return None


@dataclass
class ShaftFeature(Feature):
    """A turned shaft from its steps: each section a diameter and a length,
    or a bearing by name (its bore, its width), along an origin axis, with
    the two ends chamfered and an optional bore through the middle. One
    revolved profile, so the steps are one solid and stay editable as a
    list."""

    type_name: str = "shaft"
    icon: str = "revolve"
    name: str = "Shaft"
    axis: str = "Z"
    origin: Tuple[str, str, str] = ("0", "0", "0")
    # [{"d": "20", "length": "30"}, {"bearing": "6004"}, ...]
    sections: List[Dict[str, Any]] = field(default_factory=lambda: [
        {"d": "10", "length": "20"}, {"bearing": "6000"},
        {"d": "14", "length": "6"}])
    chamfer: str = "0.5"
    bore: str = "0"
    operation: str = JOIN
    body_name: str = ""
    # placed by picking: a flat face it starts on, and a hole, round face
    # or edge it is centred on (either, or both).  With neither, it runs
    # along ``axis`` from ``origin``, which is how an agent places it.
    start_face: RefSet = field(default_factory=RefSet)
    centre_on: RefSet = field(default_factory=RefSet)
    flip: bool = False

    def _cuts(self, ctx: BuildContext, steps, o, axis, side):
        """The flats, keyways and circlip grooves the sections ask for, as
        solids to cut from the turned shaft."""
        third = (axis[1] * side[2] - axis[2] * side[1],
                 axis[2] * side[0] - axis[0] * side[2],
                 axis[0] * side[1] - axis[1] * side[0])

        def at(a, b, c):
            return tuple(o[k] + axis[k] * a + side[k] * b + third[k] * c
                         for k in range(3))

        def block(a0, a1, b0, b1, c0, c1):
            poly = kernel.MakePolygon()
            for a, b in ((a0, b0), (a1, b0), (a1, b1), (a0, b1)):
                poly.Add(kernel.pnt(at(a, b, c0)))
            poly.Close()
            from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace
            face = BRepBuilderAPI_MakeFace(poly.Wire(), True).Face()
            return kernel.extrude(face, third, c1 - c0)

        cuts = []
        z = 0.0
        for i, (sec, (d, length)) in enumerate(zip(self.sections, steps)):
            what = "%s section %d" % (self.name, i + 1)
            r = d / 2.0
            ev = lambda v, w: ctx.evaluate(str(v), "%s %s" % (what, w))  # noqa
            if sec.get("flat") not in (None, "", 0, "0"):
                depth = ev(sec["flat"], "flat")
                if 0 < depth < d:
                    cuts.append(block(z, z + length, r - depth, r + 1.0,
                                      -r - 1.0, r + 1.0))
            key = sec.get("keyway")
            if key:
                width, depth = ev(key[0], "keyway width"), \
                    ev(key[1], "keyway depth")
                margin = min(2.0, length / 4.0)
                if width > 0 and 0 < depth < r:
                    cuts.append(block(z + margin, z + length - margin,
                                      r - depth, r + 1.0,
                                      -width / 2.0, width / 2.0))
            groove = sec.get("groove")
            if groove:
                width, depth = ev(groove[0], "groove width"), \
                    ev(groove[1], "groove depth")
                where = ev(groove[2], "groove position") \
                    if len(groove) > 2 else length - width
                if width > 0 and 0 < depth < r and 0 <= where <= length:
                    start = at(z + where, 0.0, 0.0)
                    ring = kernel.boolean(
                        kernel.cylinder(r + 1.0, width, start, axis),
                        kernel.cylinder(r - depth, width, start, axis), "cut")
                    cuts.append(ring)
            z += length
        return cuts

    def steps(self, ctx: BuildContext) -> List[Tuple[float, float]]:
        """(diameter, length) of each section, in order."""
        from . import bearings
        out = []
        for i, sec in enumerate(self.sections):
            what = "%s section %d" % (self.name, i + 1)
            if sec.get("bearing"):
                found = bearings.find(sec["bearing"])
                if found is None:
                    raise FeatureError("%s: no bearing called %r"
                                       % (what, sec["bearing"]))
                fit = ctx.evaluate(str(sec.get("fit", "0")), what + " fit")
                count = max(1, int(sec.get("count", 1) or 1))
                d = found.bore + fit
                length = ctx.evaluate(str(sec["length"]), what + " length")                     if sec.get("length") not in (None, "")                     else found.width * count
            else:
                d = ctx.evaluate(str(sec.get("d", "10")), what + " diameter")
                length = ctx.evaluate(str(sec.get("length", "10")),
                                      what + " length")
            if d <= 0 or length <= 0:
                raise FeatureError("%s: diameter and length must be "
                                   "positive" % what)
            out.append((d, length))
        if not out:
            raise FeatureError("%s: give it at least one section" % self.name)
        return out

    def build(self, ctx: BuildContext) -> None:
        steps = self.steps(ctx)
        o = tuple(ctx.evaluate(v, "%s origin" % self.name)
                  for v in self.origin)
        axis = {"X": (1, 0, 0), "Y": (0, 1, 0), "Z": (0, 0, 1)}.get(
            str(self.axis).upper())
        if axis is None:
            raise FeatureError("%s: the axis is X, Y or Z" % self.name)
        if len(self.start_face) or len(self.centre_on):
            o, axis = self._picked_place(ctx)
        side = (0, 0, 1) if abs(axis[2]) < 0.9 else (1, 0, 0)
        # straight across the axis, whatever way the axis points
        dot = sum(side[k] * axis[k] for k in range(3))
        side = tuple(side[k] - axis[k] * dot for k in range(3))
        n = math.sqrt(sum(c * c for c in side)) or 1.0
        side = tuple(c / n for c in side)
        rb = ctx.evaluate(self.bore, "%s bore" % self.name) / 2.0
        if rb < 0 or rb >= min(d for d, _ in steps) / 2.0:
            raise FeatureError("%s: the bore must be smaller than the "
                               "thinnest section" % self.name)
        c = max(0.0, ctx.evaluate(self.chamfer, "%s chamfer" % self.name))
        total = sum(length for _, length in steps)
        first, last = steps[0][0] / 2.0, steps[-1][0] / 2.0
        c = min(c, 0.45 * (first - rb), 0.45 * (last - rb),
                0.45 * steps[0][1], 0.45 * steps[-1][1])
        pts = [(0.0, rb)]
        pts += [(0.0, first - c), (c, first)] if c > 1e-6 else [(0.0, first)]
        z = 0.0
        for i, (d, length) in enumerate(steps):
            r = d / 2.0
            if i:
                pts.append((z, r))
            z += length
            if i < len(steps) - 1:
                pts.append((z, r))
        pts += [(total - c, last), (total, last - c)] if c > 1e-6             else [(total, last)]
        pts.append((total, rb))
        clean = []
        for p in pts:
            if not clean or abs(p[0] - clean[-1][0]) + abs(
                    p[1] - clean[-1][1]) > 1e-9:
                clean.append(p)

        def at(zr):
            return tuple(o[k] + axis[k] * zr[0] + side[k] * zr[1]
                         for k in range(3))
        poly = kernel.MakePolygon()
        for p in clean:
            poly.Add(kernel.pnt(at(p)))
        poly.Close()
        from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace
        face = BRepBuilderAPI_MakeFace(poly.Wire(), True).Face()
        tool = kernel.revolve(face, o, axis, 360.0)
        for cut in self._cuts(ctx, steps, o, axis, side):
            tool = kernel.boolean(tool, cut, "cut")
        ctx.apply(tool, self.operation, self.id, name=self.body_name,
                  targets=self.solids)

    def _picked_place(self, ctx: BuildContext):
        """Where a shaft placed by picking starts and which way it runs."""
        body = ctx.require_shape(self.name)
        face = line = None
        if len(self.start_face):
            found, _l = self.start_face.resolve_all(body)
            face = found[0] if found else None
            if face is None:
                raise FeatureError("%s: its start face is gone" % self.name)
        if len(self.centre_on):
            found, _l = self.centre_on.resolve_all(body)
            line = _line_of(found[0]) if found else None
            if line is None:
                raise FeatureError("%s: centre it on a hole, a round face or "
                                   "an edge" % self.name)
        if face is not None:
            n = kernel.face_normal(face) or (0.0, 0.0, 1.0)
            p = kernel.shape_centre(face)
            if line is not None:
                # where the hole's axis meets the face's plane
                q, d = line
                den = sum(d[k] * n[k] for k in range(3))
                if abs(den) > 1e-9:
                    t = sum((p[k] - q[k]) * n[k] for k in range(3)) / den
                    p = tuple(q[k] + d[k] * t for k in range(3))
                else:
                    p = q
            axis = tuple(n)
        else:
            q, d = line
            # from the end of the hole or edge that is lowest along it
            p, axis = q, d
        if self.flip:
            axis = tuple(-c for c in axis)
        return tuple(p), tuple(axis)

    def summary(self) -> str:
        parts = []
        for sec in self.sections:
            if sec.get("bearing"):
                text = str(sec["bearing"])
            else:
                text = "%s x %s" % (sec.get("d"), sec.get("length"))
            extras = [k for k in ("flat", "keyway", "groove") if sec.get(k)]
            parts.append(text + (" (%s)" % ", ".join(extras)
                                 if extras else ""))
        return "%s: %s" % (self.name, ", ".join(parts))

    def field_dict(self) -> Dict[str, Any]:
        return {"axis": self.axis, "origin": list(self.origin),
                **({"start_face": self.start_face.to_list()}
                   if len(self.start_face) else {}),
                **({"centre_on": self.centre_on.to_list()}
                   if len(self.centre_on) else {}),
                **({"flip": True} if self.flip else {}),
                "sections": [dict(s) for s in self.sections],
                "chamfer": self.chamfer, "bore": self.bore,
                "operation": self.operation, "body_name": self.body_name}

    def load_fields(self, data: Dict[str, Any]) -> None:
        self.axis = str(data.get("axis", "Z"))
        self.start_face = RefSet.from_list(data.get("start_face", []))
        self.centre_on = RefSet.from_list(data.get("centre_on", []))
        self.flip = bool(data.get("flip", False))
        self.origin = tuple(str(v) for v in data.get("origin",
                                                     ("0", "0", "0")))
        self.sections = [
            {k: (str(v) if k in ("d", "length", "fit", "flat")
                 else [str(x) for x in v] if k in ("keyway", "groove")
                 else v) for k, v in dict(s).items()}
            for s in data.get("sections") or []]
        self.chamfer = str(data.get("chamfer", "0.5"))
        self.bore = str(data.get("bore", "0"))
        self.operation = data.get("operation", JOIN)
        self.body_name = str(data.get("body_name", ""))


@dataclass
class ImportFeature(Feature):
    """A STEP/IGES/BREP body brought in as the base of the model."""

    type_name: str = "import"
    icon: str = "import"
    name: str = "Imported Body"
    path: str = ""
    operation: str = JOIN
    body_name: str = ""
    # how much bigger than the file says it is, about the origin: what
    # keeping a part's numbers through a change of unit does to a body
    # that has no numbers of its own (see rescale.py)
    scale: float = 1.0
    # a vendor model's outside only: inner parts and cavities dropped, for
    # designing round it (kernel.simplify_outside)
    simplify: bool = False
    # "Y" when the file stands Y up and this part Z up: turned a quarter
    # about X on the way in, its Y becoming Z
    up_from: str = ""
    # a mesh (STL, OBJ, 3MF): simplified to about this many triangles
    # first, 0 keeping them all; and as a solid that can be cut, or as
    # the triangles only, to look at and measure (meshimport.py)
    mesh_target: int = 0
    mesh_only: bool = False
    # every solid in the file a body of its own, as Inventor shows a
    # multi-body part, rather than one body holding them all
    split_bodies: bool = False
    # a part this one is the mirror image of, about its YZ plane: its body
    # is taken from there and follows it, and the file above is the one it
    # had when it was mirrored, for when the part is not there
    mirror_of: str = ""
    # that part as it was when its body was last taken (parts.stamp_of)
    _followed_at: Any = None
    _cache: Optional[TopoDS_Shape] = None
    _scaled: Optional[Tuple[float, TopoDS_Shape]] = None

    def build(self, ctx: BuildContext) -> None:
        from . import fileio

        if self.mirror_of:
            at = self.original_stamp(ctx.base_dir)
            if at is None:
                ctx.log.append("%s: %s is not there, so an older "
                               "body of it is used" % (
                                   self.name, self.mirror_of.replace(
                                       "\\", "/").rsplit("/", 1)[-1]))
            elif at != self._followed_at:
                # a body in hand was made from an earlier one
                self._cache = self._scaled = None
                self._followed_at = None
        if self._cache is None:
            if not self.path:
                raise FeatureError("%s: no file path" % self.name)
            source = self.resolved(ctx.base_dir)
            try:
                from . import meshimport
                followed = self._followed(ctx.base_dir)
                if followed is not None:
                    self._cache = followed
                elif meshimport.is_mesh(source):
                    self._cache = meshimport.load(
                        source, int(self.mesh_target or 0),
                        solid=not self.mesh_only)
                else:
                    self._cache = fileio.read_shape(source)
            except Exception as exc:
                raise FeatureError("%s: %s" % (self.name, exc)) from exc
            if self.simplify:
                self._cache = kernel.simplify_outside(self._cache)[0]
            if self.up_from == "Y":
                from OCP.BRepBuilderAPI import BRepBuilderAPI_Transform
                from OCP.gp import gp_Ax1, gp_Dir, gp_Pnt, gp_Trsf
                turn = gp_Trsf()
                turn.SetRotation(gp_Ax1(gp_Pnt(0, 0, 0), gp_Dir(1, 0, 0)),
                                 math.pi / 2)
                self._cache = BRepBuilderAPI_Transform(
                    self._cache, turn, True).Shape()
        # The body read from the file, as it is, not a copy of it. Copying
        # 15 000 faces on every rebuild cost most of a second, and worse,
        # every copy is new geometry nothing has meshed, so the whole
        # import was meshed again after every command. Nothing downstream
        # changes a shape in place, so there is nothing to protect it from.
        # A scaled one is made once and kept, for the same reason.
        shape = self._cache
        if abs(self.scale - 1.0) > 1e-12:
            if self._scaled is None or self._scaled[0] != self.scale:
                self._scaled = (self.scale, kernel.scale(shape, self.scale))
            shape = self._scaled[1]
        if self.split_bodies and self.operation == NEW_BODY:
            from OCP.TopAbs import TopAbs_SOLID
            solids = kernel.explore(shape, TopAbs_SOLID)
            if len(solids) > 1:
                for n, solid in enumerate(solids, start=1):
                    ctx.apply(solid, NEW_BODY, self.id,
                              name="%s %d" % (self.body_name, n)
                              if self.body_name else "")
                return
        ctx.apply(shape, self.operation, self.id,
                  name=self.body_name, targets=self.solids)

    def _followed(self, base_dir: str) -> Optional[TopoDS_Shape]:
        """The mirror image of the part it follows, as that is now."""
        import os

        from .fileformat import find_moved
        if not self.mirror_of:
            return None
        part = find_moved(self.mirror_of, base_dir)
        if not os.path.isfile(part):
            return None
        from .parts import PartLibrary
        at = self.original_stamp(base_dir)
        body = PartLibrary().shape(part)
        if body is None:
            raise FeatureError("%s has no body to mirror"
                               % os.path.basename(part))
        from OCP.BRepBuilderAPI import BRepBuilderAPI_Transform
        from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt, gp_Trsf
        turn = gp_Trsf()
        turn.SetMirror(gp_Ax2(gp_Pnt(0, 0, 0), gp_Dir(1, 0, 0)))
        image = BRepBuilderAPI_Transform(body, turn, True).Shape()
        self._followed_at = at
        return image

    def original_stamp(self, base_dir: str = "") -> Any:
        """What the part it mirrors goes by as it is now; None when it is
        not there."""
        from .fileformat import find_moved
        from .parts import stamp_of
        try:
            return stamp_of(find_moved(self.mirror_of, base_dir))
        except OSError:
            return None

    def resolved(self, base_dir: str = "") -> str:
        """The file, found beside the part when its path is relative.

        A STEP file opened as an assembly writes each part's geometry next
        to the part, and names it from there, so the whole folder can be
        moved or sent without every part losing its body.
        """
        # and found again when its folder moved, or the drive it is on is
        # mounted somewhere else (GitHub #36)
        from .fileformat import find_moved
        return find_moved(self.path, base_dir)

    def summary(self) -> str:
        import os
        text = "%s: %s" % (self.name, os.path.basename(self.path) or "(none)")
        if abs(self.scale - 1.0) > 1e-12:
            text += ", scaled %.6g times" % self.scale
        return text

    def field_dict(self) -> Dict[str, Any]:
        d = {"path": self.path, "operation": self.operation, "body_name": self.body_name}
        if abs(self.scale - 1.0) > 1e-12:
            # written only when it is not 1, so an ordinary import reads,
            # and fingerprints, exactly as it always did
            d["scale"] = self.scale
        # these four likewise; "outside only" and "Y up" used not to be
        # saved at all, so a part opened again lost them
        if self.simplify:
            d["simplify"] = True
        if self.up_from:
            d["up_from"] = self.up_from
        if self.mesh_target:
            d["mesh_target"] = int(self.mesh_target)
        if self.mesh_only:
            d["mesh_only"] = True
        if self.split_bodies:
            d["split_bodies"] = True
        if self.mirror_of:
            d["mirror_of"] = self.mirror_of
        return d

    def load_fields(self, data: Dict[str, Any]) -> None:
        self.path = data.get("path", "")
        self.operation = data.get("operation", JOIN)
        self.body_name = str(data.get("body_name", ""))
        self.scale = float(data.get("scale", 1.0) or 1.0)
        self.simplify = bool(data.get("simplify", False))
        self.up_from = str(data.get("up_from", "") or "")
        self.split_bodies = bool(data.get("split_bodies", False))
        self.mesh_target = int(data.get("mesh_target", 0) or 0)
        self.mesh_only = bool(data.get("mesh_only", False))
        self.mirror_of = str(data.get("mirror_of", "") or "")


# ==========================================================================
# modifier features
# ==========================================================================


def _rounded(ctx: BuildContext, old, hist, result: TopoDS_Shape,
             edge_list, fid: int):
    """Tags after a fillet or chamfer: what was there is carried over, and
    the face made from each edge is ``face:<k>`` for the k-th edge."""
    tags = ctx.carry(old, hist, result)
    if tags is None:
        return None
    try:
        for k, edge in enumerate(edge_list):
            between = provenance.edge_key(old, edge)
            for face in hist.generated(edge):
                if face.ShapeType() == TopAbs_FACE:
                    tags.add(face, provenance.role_name(fid, "face:%d" % k))
                    if between:
                        # named for the edge it rounds, by the faces it lay
                        # between: unlike "the k-th edge", that does not
                        # move when a feature before it adds an edge
                        tags.add(face, provenance.role_name(
                            fid, "edge:" + between))
    except Exception:
        pass
    return tags


def _queried_edges(body: TopoDS_Shape, query: Any, name: str,
                   ctx: BuildContext) -> list:
    """The edges an edge query finds on the body as it is now."""
    from . import edgequery

    try:
        return edgequery.edges(body, query,
                               lambda t: evaluate(t, ctx.scope))
    except edgequery.QueryError as exc:
        raise FeatureError("%s: %s" % (name, exc)) from exc


def _query_text(query: Any) -> str:
    """A query in a few words, for the browser's tooltip."""
    parts = query if isinstance(query, list) else [query]
    words = []
    for q in parts:
        if isinstance(q, dict):
            words.append(" ".join("%s %s" % (k, v) for k, v in q.items()))
        else:
            words.append(str(q))
    return "edges where " + "; or ".join(words)


@dataclass
class FilletFeature(Feature):
    type_name: str = "fillet"
    icon: str = "fillet"
    name: str = "Fillet"
    radius: str = "2"
    # Inventor's variable fillet, at its simplest: the round grows from
    # radius at each edge's start to radius2 at its end ("" for constant)
    radius2: str = ""
    refs: RefSet = field(default_factory=RefSet)
    all_edges: bool = False
    # edges picked by a rule rather than a click; see edgequery
    query: Any = None

    largest = None          # after a failed build: the radius that would do

    def build(self, ctx: BuildContext) -> None:
        self.largest = None
        body = ctx.require_shape(self.name)
        r = ctx.evaluate(self.radius, "%s radius" % self.name)
        r2 = (ctx.evaluate(self.radius2, "%s end radius" % self.name)
              if str(self.radius2).strip() else None)

        if self.all_edges:
            targets = kernel.edges(body)
        elif self.query is not None:
            targets = _queried_edges(body, self.query, self.name, ctx)
        else:
            targets, lost = self.refs.resolve_all(body)
            if lost and not targets:
                raise FeatureError("%s: its edges no longer exist" % self.name)
            if lost:
                ctx.log.append("%s: %d edge(s) could not be found"
                               % (self.name, len(lost)))
        if not targets:
            raise FeatureError("%s: no edges selected" % self.name)

        try:
            # a modifying feature belongs to whichever body owns the edges
            # it was pointed at, not to "the" body
            for owner, mine in ctx.by_owner(targets, self.name):
                old = ctx.tags_of(owner)
                edge_list = [TopoDS.Edge_s(e) for e in mine]
                result, hist = kernel.fillet_h(owner.shape, edge_list, r,
                                               r2)
                owner.tags = _rounded(ctx, old, hist, result, edge_list,
                                      self.id)
                owner.shape = result
        except KernelError as exc:
            self.largest = exc.largest
            self.largest_sure = exc.largest_sure
            raise _too_large(self.name, exc) from exc
        if not self.all_edges:
            ctx.edge_ops[self.id] = ("fillet", (r, r2), list(targets))

    def summary(self) -> str:
        n = ("all edges" if self.all_edges else _query_text(self.query)
             if self.query is not None else "%d edge(s)" % len(self.refs))
        size = ("R%s to R%s" % (self.radius, self.radius2)
                if str(self.radius2).strip() else "R%s" % self.radius)
        return "%s: %s on %s" % (self.name, size, n)

    def field_dict(self) -> Dict[str, Any]:
        out = {"radius": self.radius, "refs": self.refs.to_list(),
               "all_edges": self.all_edges}
        if str(self.radius2).strip():
            out["radius2"] = self.radius2
        if self.query is not None:
            out["query"] = self.query
        return out

    def load_fields(self, data: Dict[str, Any]) -> None:
        self.radius = str(data.get("radius", "2"))
        self.radius2 = str(data.get("radius2", "") or "")
        self.refs = RefSet.from_list(data.get("refs", []))
        self.all_edges = bool(data.get("all_edges", False))
        self.query = data.get("query")


@dataclass
class ChamferFeature(Feature):
    type_name: str = "chamfer"
    icon: str = "chamfer"
    name: str = "Chamfer"
    distance: str = "1"
    # Inventor's other two chamfers: two distances, or a distance and an
    # angle, both measured from a face beside each edge (flip: the other)
    distance2: str = ""
    angle: str = ""
    flip: bool = False
    refs: RefSet = field(default_factory=RefSet)
    all_edges: bool = False
    # edges picked by a rule rather than a click; see edgequery
    query: Any = None

    largest = None          # after a failed build: the distance that would

    def build(self, ctx: BuildContext) -> None:
        self.largest = None
        body = ctx.require_shape(self.name)
        d = ctx.evaluate(self.distance, "%s distance" % self.name)
        d2 = (ctx.evaluate(self.distance2, "%s second distance" % self.name)
              if str(self.distance2).strip() else None)
        a = (ctx.evaluate(self.angle, "%s angle" % self.name)
             if str(self.angle).strip() else None)

        if self.all_edges:
            targets = kernel.edges(body)
        elif self.query is not None:
            targets = _queried_edges(body, self.query, self.name, ctx)
        else:
            targets, lost = self.refs.resolve_all(body)
            if lost:
                ctx.log.append("%s: %d edge(s) could not be found"
                               % (self.name, len(lost)))
        if not targets:
            raise FeatureError("%s: no edges selected" % self.name)

        try:
            sided = d2 is not None or a is not None
            measured = [None] * len(targets)
            if sided:
                measured = [kernel.measured_face(body, TopoDS.Edge_s(e),
                                                 self.flip) for e in targets]
            for owner, mine in ctx.by_owner(targets, self.name):
                old = ctx.tags_of(owner)
                edge_list = [TopoDS.Edge_s(e) for e in mine]
                result, hist = kernel.chamfer_h(owner.shape, edge_list, d,
                                                d2, a, self.flip)
                owner.tags = _rounded(ctx, old, hist, result, edge_list,
                                      self.id)
                owner.shape = result
        except KernelError as exc:
            self.largest = exc.largest
            self.largest_sure = exc.largest_sure
            raise _too_large(self.name, exc) from exc
        if not self.all_edges:
            ctx.edge_ops[self.id] = ("chamfer", (d, d2, a, measured),
                                     list(targets))

    def summary(self) -> str:
        n = ("all edges" if self.all_edges else _query_text(self.query)
             if self.query is not None else "%d edge(s)" % len(self.refs))
        size = self.distance
        if str(self.angle).strip():
            size = "%s x %s deg" % (self.distance, self.angle)
        elif str(self.distance2).strip():
            size = "%s x %s" % (self.distance, self.distance2)
        return "%s: %s on %s" % (self.name, size, n)

    def field_dict(self) -> Dict[str, Any]:
        out = {"distance": self.distance, "refs": self.refs.to_list(),
               "all_edges": self.all_edges}
        if str(self.distance2).strip():
            out["distance2"] = self.distance2
        if str(self.angle).strip():
            out["angle"] = self.angle
        if self.flip:
            out["flip"] = True
        if self.query is not None:
            out["query"] = self.query
        return out

    def load_fields(self, data: Dict[str, Any]) -> None:
        self.distance = str(data.get("distance", "1"))
        self.distance2 = str(data.get("distance2", "") or "")
        self.angle = str(data.get("angle", "") or "")
        self.flip = bool(data.get("flip", False))
        self.refs = RefSet.from_list(data.get("refs", []))
        self.all_edges = bool(data.get("all_edges", False))
        self.query = data.get("query")


@dataclass
class ShellFeature(Feature):
    type_name: str = "shell"
    icon: str = "shell"
    name: str = "Shell"
    thickness: str = "2"
    refs: RefSet = field(default_factory=RefSet)
    # faces with a wall of their own (a thicker floor), and that wall
    unique_refs: RefSet = field(default_factory=RefSet)
    unique_thickness: str = "4"
    # which side of the faces the wall goes: inside, outside, or both, half
    # of it each way
    direction: str = "inside"

    def build(self, ctx: BuildContext) -> None:
        body = ctx.require_shape(self.name)
        t = ctx.evaluate(self.thickness, "%s thickness" % self.name)
        targets, lost = self.refs.resolve_all(body)
        if lost:
            ctx.log.append("%s: %d face(s) could not be found"
                           % (self.name, len(lost)))
        unique, lost = self.unique_refs.resolve_all(body)             if len(self.unique_refs) else ([], [])
        if lost:
            ctx.log.append("%s: %d face(s) of unique thickness could not "
                           "be found" % (self.name, len(lost)))
        try:
            owner = ctx.require_body(self.name,
                                     targets[0] if targets else None)
            t2 = ctx.evaluate(self.unique_thickness, "%s unique thickness"
                              % self.name) if unique else 0.0
            shape = owner.shape
            opened = [TopoDS.Face_s(f) for f in targets]
            own = [TopoDS.Face_s(f) for f in unique]
            share = 0.5 if self.direction == "both" else 1.0
            walls = []
            if self.direction != "inside":
                walls.append(kernel.shell_out(shape, opened, t * share, own,
                                              t2 * share))
            if self.direction != "outside":
                walls.append(kernel.shell_unique(
                    shape, opened, t * share, own, t2 * share))
            owner.shape = walls[0] if len(walls) == 1 \
                else kernel.unify(kernel.boolean(*walls, "join"))
        except KernelError as exc:
            raise FeatureError("%s: %s" % (self.name, exc)) from exc

    def summary(self) -> str:
        extra = ""
        if len(self.unique_refs):
            extra = ", %d face(s) at %s" % (len(self.unique_refs),
                                           self.unique_thickness)
        return "%s: %s wall, %d open face(s)%s" % (
            self.name, self.thickness, len(self.refs), extra)

    def field_dict(self) -> Dict[str, Any]:
        return {"thickness": self.thickness, "refs": self.refs.to_list(),
                "unique_refs": self.unique_refs.to_list(),
                "unique_thickness": self.unique_thickness,
                **({} if self.direction == "inside"
                   else {"direction": self.direction})}

    def load_fields(self, data: Dict[str, Any]) -> None:
        self.thickness = str(data.get("thickness", "2"))
        self.refs = RefSet.from_list(data.get("refs", []))
        self.unique_refs = RefSet.from_list(data.get("unique_refs", []))
        self.unique_thickness = str(data.get("unique_thickness", "4"))
        self.direction = data.get("direction") if data.get("direction") in (
            "outside", "both") else "inside"


def _copied_sizes(kind, sizes, edges, moved, mine, shape, move):
    """The edges of a copy in groups, each with the sizes it takes: all of
    them together, unless the sizes depend on which way an edge runs or on
    the face beside it, when each is worked out from the one it copies."""
    if kind == "fillet" and sizes[1] is None:
        return [(mine, (sizes[0], None))]
    if kind == "chamfer" and sizes[1] is None and sizes[2] is None:
        return [(mine, (sizes[0], None, None, None))]
    out = []
    for edge in mine:
        ends = kernel.edge_ends(edge)
        middle = kernel.edge_middle(edge)
        k = min(range(len(moved)), key=lambda i: math.dist(
            kernel.edge_middle(moved[i]), middle))
        if kind == "fillet":
            r, r2 = sizes
            was = kernel.edge_ends(moved[k])
            if math.dist(was[0], ends[0]) > math.dist(was[0], ends[1]):
                r, r2 = r2, r
            out.append(([edge], (r, r2)))
        else:
            face = sizes[3][k]
            at = None if face is None else kernel.point_on_face(move(face))
            out.append(([edge], (sizes[0], sizes[1], sizes[2], at)))
    return out


def _nearest_face(shape, edge, at):
    """Of the two faces beside an edge, the one this point is on."""
    beside = kernel.faces_beside(shape, TopoDS.Edge_s(edge))
    return min(beside, key=lambda f: kernel.distance_to_point(f, at)) \
        if beside else None


def replay_edge_op(ctx: BuildContext, entry, move: Callable,
                   name: str) -> bool:
    """Round or chamfer, on a copy, the edges a fillet or chamfer did.

    The edges are moved the way the copy was, and the copy's own edges
    under them are the ones worked on.  False when none are there, a copy
    that landed where it cut nothing, say.
    """
    kind, sizes, edges = entry
    moved = [move(e) for e in edges]
    found = kernel.edges_along(ctx.shape, moved)
    if not found:
        return False
    try:
        # on the body the copied edges are on, which stays a body of its own
        for owner, mine in (ctx.by_owner(found, name) if len(ctx.live) > 1
                            else [(None, found)]):
            shape = ctx.shape if owner is None else owner.shape
            for edge_list, size in _copied_sizes(kind, sizes, edges, moved,
                                                 mine, shape, move):
                edge_list = kernel.edges_along(shape, edge_list) or edge_list
                if kind == "fillet":
                    shape = kernel.fillet_h(shape, edge_list, *size)[0]
                else:
                    d, d2, angle, beside = size
                    shape = kernel.chamfer_h(
                        shape, edge_list, d, d2, angle,
                        beside=None if beside is None else [
                            _nearest_face(shape, e, beside)
                            for e in edge_list])[0]
            if owner is None:
                ctx.shape = shape
            else:
                owner.shape = shape
    except KernelError as exc:
        raise FeatureError("%s: the %s on a copy failed: %s"
                           % (name, kind, exc)) from exc
    return True


def remember_tools(ctx: BuildContext, feature_id: int, made) -> None:
    """Keep the copies a pattern or mirror applied, as its tool.

    What a feature dialog's preview shows, every copy see-through, and
    what lets a pattern or a mirror be patterned or mirrored in turn.
    Copies that cut and copies that add are kept as one tool, under the
    operation most of them had.
    """
    if not made:
        return
    ops = [op for _shape, op in made]
    op = max(set(ops), key=ops.count)
    shapes = [shape for shape, _op in made]
    ctx.tools[feature_id] = (shapes[0] if len(shapes) == 1
                             else kernel.compound(shapes), op)


@dataclass
class MirrorFeature(Feature):
    type_name: str = "mirror"
    icon: str = "mirror"
    name: str = "Mirror"
    plane: str = "XY"
    scope: str = "body"          # body (solids) / features
    parents: List[int] = field(default_factory=list)
    # a flat face of the part as the mirror plane, which wins when set
    plane_ref: RefSet = field(default_factory=RefSet)
    # the solids mirrored, by name; none means the whole part, as before
    solids: List[str] = field(default_factory=list)

    def depends_on(self) -> List[int]:
        return list(self.parents) if self.scope == "features" else []

    def mirror_plane(self, ctx: BuildContext):
        if len(self.plane_ref):
            found, _lost = self.plane_ref.resolve_all(ctx.shape)
            plane = plane_from_face(found[0]) if found else None
            if plane is None:
                raise FeatureError("%s: the face it mirrors about is gone "
                                   "or not flat" % self.name)
            return plane
        plane = ctx.planes.get(self.plane)
        if plane is None:
            raise FeatureError("%s: plane %s no longer exists"
                               % (self.name, self.plane))
        return plane

    def build(self, ctx: BuildContext) -> None:
        body = ctx.require_shape(self.name)
        plane = self.mirror_plane(ctx)

        if self.scope == "body" and self.solids:
            made = []
            for name in self.solids:
                solid = ctx.body(name)
                if solid is None or not solid.valid:
                    raise FeatureError("%s: the solid %s no longer exists"
                                       % (self.name, name))
                copy = kernel.mirror(solid.shape, plane)
                old = ctx.tags_of(solid)
                extra = ctx.copy_tags(old, copy, str(self.id))
                solid.shape, solid.tags = ctx._merge(solid.shape, old, copy, extra, JOIN)
                made.append((copy, JOIN))
            remember_tools(ctx, self.id, made)
            return
        if self.scope == "body":
            copy = kernel.mirror(body, plane)
            result, hist = kernel.boolean_h(body, copy, "join")
            whole = provenance.for_shape(body)
            extra = ctx.copy_tags(whole, copy, "%d" % self.id)
            ctx.reshape(result, hist, [extra] if extra is not None else [])
            remember_tools(ctx, self.id, [(copy, JOIN)])
            return

        made = []
        replayed = False
        for fid in self.parents:
            edge_op = ctx.edge_ops.get(fid)
            if edge_op is not None:
                # a fillet or chamfer has no solid to copy: it is done
                # again on the mirrored edges
                replayed |= replay_edge_op(
                    ctx, edge_op, lambda s: kernel.mirror(s, plane),
                    self.name)
                continue
            entry = ctx.tools.get(fid)
            if entry is None:
                continue
            tool, op = entry
            copy = kernel.mirror(tool, plane)
            ctx.copies_onto(fid, [copy], op, into=self.id,
                            suffixes=["%d" % self.id])
            made.append((copy, op))
        if not made and not replayed:
            raise FeatureError("%s: no source features to mirror" % self.name)
        remember_tools(ctx, self.id, made)

    def summary(self) -> str:
        about = "a face" if len(self.plane_ref) else self.plane
        what = ("features" if self.scope == "features" else
                ", ".join(self.solids) if self.solids else "the part")
        return "%s: %s about %s" % (self.name, what, about)

    def field_dict(self) -> Dict[str, Any]:
        return {"plane": self.plane, "scope": self.scope,
                "parents": list(self.parents),
                "plane_ref": self.plane_ref.to_list(),
                "solids": list(self.solids)}

    def load_fields(self, data: Dict[str, Any]) -> None:
        self.plane = data.get("plane", "XY")
        self.scope = data.get("scope", "body")
        self.parents = [int(i) for i in data.get("parents", [])]
        self.plane_ref = RefSet.from_list(data.get("plane_ref", []))
        self.solids = [str(n) for n in (data.get("solids") or []) if n]


def axis_from_shape(shape) -> Optional[WorkAxis]:
    """A line from something picked: a straight edge runs along itself, a
    round edge or face turns about its centre line, a flat face points out
    of itself.  None for anything else."""
    from .constraints3d import AXIS, PLANE, frame_from_shape
    from OCP.BRepAdaptor import BRepAdaptor_Curve
    from OCP.GeomAbs import GeomAbs_CurveType
    from OCP.TopAbs import TopAbs_EDGE

    if shape is None:
        return None
    if shape.ShapeType() == TopAbs_EDGE:
        try:
            curve = BRepAdaptor_Curve(TopoDS.Edge_s(shape))
            if curve.GetType() == GeomAbs_CurveType.GeomAbs_Line:
                start = curve.Value(curve.FirstParameter())
                end = curve.Value(curve.LastParameter())
                d = (end.X() - start.X(), end.Y() - start.Y(),
                     end.Z() - start.Z())
                return WorkAxis((start.X(), start.Y(), start.Z()),
                                _unit(d), "edge")
        except Exception:
            return None
    frame = frame_from_shape(shape)
    if frame is not None and frame.kind in (AXIS, PLANE):
        return WorkAxis(tuple(frame.origin), _unit(frame.direction),
                        frame.label)
    return None


@dataclass
class CombineFeature(Feature):
    """Inventor's Combine: solids already made, joined, cut or intersected.

    The base solid keeps its name and takes the result; the tool solids
    are used up, unless Keep Toolbody says they stay as they were.
    """

    type_name: str = "combine"
    icon: str = "combine"
    name: str = "Combine"
    base: str = ""
    tools: List[str] = field(default_factory=list)
    operation: str = JOIN            # join / cut / intersect
    keep_tools: bool = False

    def build(self, ctx: BuildContext) -> None:
        if not self.base:
            raise FeatureError("%s: pick the base solid" % self.name)
        if not self.tools:
            raise FeatureError("%s: pick the solids to combine with it"
                               % self.name)
        base = ctx.body(self.base)
        if base is None or not base.valid:
            raise FeatureError("%s: the solid %s is gone"
                               % (self.name, self.base))
        if self.operation not in (JOIN, CUT, INTERSECT):
            raise FeatureError("%s: no such operation %s"
                               % (self.name, self.operation))
        used = []
        for name in self.tools:
            if name == self.base:
                continue
            tool = ctx.body(name)
            if tool is None or not tool.valid:
                raise FeatureError("%s: the solid %s is gone"
                                   % (self.name, name))
            try:
                base.shape = kernel.combine(base.shape, tool.shape,
                                            self.operation)
            except KernelError as exc:
                raise FeatureError("%s: %s" % (self.name, exc)) from exc
            used.append(tool)
        if not kernel.is_valid(base.shape):
            raise FeatureError("%s: nothing is left of %s"
                               % (self.name, self.base))
        if not self.keep_tools:
            ctx.bodies = [b for b in ctx.bodies if b not in used]

    def summary(self) -> str:
        return "%s: %s %s %s" % (self.name, self.base,
                                 OPERATION_LABELS.get(self.operation,
                                                      self.operation).lower(),
                                 ", ".join(self.tools) or "nothing")

    def field_dict(self) -> Dict[str, Any]:
        return {"base": self.base, "tools": list(self.tools),
                "operation": self.operation, "keep_tools": self.keep_tools}

    def load_fields(self, data: Dict[str, Any]) -> None:
        self.base = str(data.get("base", ""))
        self.tools = [str(t) for t in data.get("tools") or [] if t]
        self.operation = data.get("operation", JOIN)
        self.keep_tools = bool(data.get("keep_tools", False))


@dataclass
class SplitFeature(Feature):
    """Inventor's Split: faces, or whole solids, cut along a plane or a
    surface.

    The tool is an origin or work plane by name, or a flat face of the part
    picked in the view, which wins when there is one, or a surface of the
    part by name, which wins over both: a mould's parting surface.  Split Faces leaves
    the solid whole with the picked faces, or all of them, divided where
    the plane crosses them, ready to be coloured or drafted apart.  Split
    Solid cuts each chosen solid in two; the half on the side the plane
    faces keeps the name, the other becomes a body of its own.
    """

    type_name: str = "split"
    icon: str = "split"
    name: str = "Split"
    mode: str = "solid"              # solid / faces
    plane: str = "XY"
    tool: RefSet = field(default_factory=RefSet)      # a flat face
    surface: str = ""                                 # a surface's name
    faces: RefSet = field(default_factory=RefSet)     # for Split Faces
    all_faces: bool = False
    solids: List[str] = field(default_factory=list)   # empty: every one
    # Split Solid: both halves kept, each a solid ("both"), or only the
    # half on the side the tool faces ("front") or the other ("back"),
    # the rest thrown away, as Inventor's Trim Solid does
    keep: str = "both"

    def tool_plane(self, ctx: BuildContext):
        """(origin, normal) of what cuts."""
        if len(self.tool):
            found, _lost = self.tool.resolve_all(ctx.shape)
            plane = plane_from_face(found[0]) if found else None
            if plane is None:
                raise FeatureError("%s: the face it cuts with is gone or "
                                   "not flat" % self.name)
            return plane.origin, plane.normal
        plane = ctx.planes.get(self.plane)
        if plane is None:
            raise FeatureError("%s: plane %s no longer exists"
                               % (self.name, self.plane))
        return plane.origin, plane.normal

    def build(self, ctx: BuildContext) -> None:
        ctx.require_shape(self.name)
        surface, origin, normal = None, (0.0, 0.0, 0.0), (0.0, 0.0, 1.0)
        if self.surface:
            held = ctx.quilt(self.surface)
            if held is None or not held.valid:
                raise FeatureError("%s: the surface %s is gone"
                                   % (self.name, self.surface))
            surface = held.shape
        else:
            origin, normal = self.tool_plane(ctx)
        try:
            if self.mode == "faces":
                self._split_faces(ctx, origin, normal, surface)
            else:
                self._split_solids(ctx, origin, normal, surface)
        except KernelError as exc:
            raise FeatureError("%s: %s" % (self.name, exc)) from exc

    def _split_faces(self, ctx, origin, normal, surface) -> None:
        if self.all_faces:
            owners = list(ctx.live)
            chosen = {id(b): kernel.faces(b.shape) for b in owners}
        else:
            found, lost = self.faces.resolve_all(ctx.shape)
            if lost:
                ctx.log.append("%s: %d face(s) could not be found"
                               % (self.name, len(lost)))
            if not found:
                raise FeatureError("%s: pick the faces to split, or All "
                                   "Faces" % self.name)
            owners, chosen = [], {}
            for face in found:
                body = ctx.owner_of(face) or ctx.require_body(self.name)
                if id(body) not in chosen:
                    owners.append(body)
                    chosen[id(body)] = []
                chosen[id(body)].append(face)
        cut = 0
        for body in owners:
            body.shape, lines = kernel.split_faces(
                body.shape, chosen[id(body)], origin, normal, surface)
            cut += lines
        if not cut:
            raise FeatureError((
                "%s: the surface does not cross those faces" if surface
                is not None else "%s: the plane does not cross those faces")
                % self.name)

    def _split_solids(self, ctx, origin, normal, surface) -> None:
        wanted = set(self.solids)
        targets = [b for b in ctx.live if not wanted or b.name in wanted]
        if wanted and not targets:
            raise FeatureError("%s: the solids it splits are gone"
                               % self.name)
        split = 0
        for body in targets:
            if surface is not None:
                from .surfaces import halves
                front, back = halves(body.shape, surface)
                pieces = front + back
            else:
                pieces = kernel.split_solid(body.shape, origin, normal)
            if len(pieces) < 2:
                continue
            split += 1
            if self.keep in ("front", "back"):
                def side(piece):
                    c = kernel.shape_centre(piece)
                    return sum((c[i] - origin[i]) * normal[i]
                               for i in range(3))
                kept = [p for p in pieces if (
                    any(p is f for f in front) if surface is not None
                    else side(p) > 0) == (self.keep == "front")]
                if not kept:
                    continue
                # what is left of it stays this body, all in one
                body.shape = kept[0] if len(kept) == 1 \
                    else kernel.compound(kept)
                continue
            body.shape = pieces[0]
            for piece in pieces[1:]:
                ctx.bodies.append(Body(ctx.next_name(), piece))
        if not split:
            raise FeatureError((
                "%s: the surface does not reach right across the solid; "
                "extend it past the sides" if surface is not None else
                "%s: the plane does not cross the solid") % self.name)

    def summary(self) -> str:
        what = ("all faces" if self.all_faces else
                "%d face(s)" % len(self.faces)) if self.mode == "faces" \
            else ("solids %s" % ", ".join(self.solids) if self.solids
                  else "the solid")
        tool = self.surface or ("a face" if len(self.tool) else self.plane)
        kept = {"front": ", keeping the side it faces",
                "back": ", keeping the other side"}.get(
            self.keep, "") if self.mode != "faces" else ""
        return "%s: %s along %s%s" % (self.name, what, tool, kept)

    def field_dict(self) -> Dict[str, Any]:
        return {"mode": self.mode, "plane": self.plane,
                "tool": self.tool.to_list(), "faces": self.faces.to_list(),
                "all_faces": self.all_faces, "solids": list(self.solids),
                "keep": self.keep,
                **({"surface": self.surface} if self.surface else {})}

    def load_fields(self, data: Dict[str, Any]) -> None:
        self.mode = "faces" if data.get("mode") == "faces" else "solid"
        self.keep = data.get("keep") if data.get("keep") in (
            "front", "back") else "both"
        self.plane = str(data.get("plane", "XY"))
        self.surface = str(data.get("surface") or "")
        self.tool = RefSet.from_list(data.get("tool", []))
        self.faces = RefSet.from_list(data.get("faces", []))
        self.all_faces = bool(data.get("all_faces", False))
        self.solids = [str(n) for n in (data.get("solids") or []) if n]


@dataclass
class PatternFeature(Feature):
    """Rectangular or circular pattern of earlier features."""

    type_name: str = "pattern"
    icon: str = "pattern"
    name: str = "Pattern"
    mode: str = "rectangular"       # rectangular / circular
    parents: List[int] = field(default_factory=list)
    count1: str = "3"
    spacing1: str = "20"
    dir1: str = "X"
    count2: str = "1"
    spacing2: str = "20"
    dir2: str = "Y"
    axis: str = "Z"
    angle: str = "360"
    full_circle: bool = True
    # what is patterned: earlier features (Inventor's default), or whole
    # solid bodies, by name; and whether the copies of a body join it or
    # each become a body of their own
    of: str = "features"            # features / bodies
    bodies: List[str] = field(default_factory=list)
    copies: str = JOIN              # join / new
    # a straight edge, a round edge or face, or a flat face picked in the
    # view for a direction or the axis; each wins over its name when set
    dir1_ref: RefSet = field(default_factory=RefSet)
    dir2_ref: RefSet = field(default_factory=RefSet)
    axis_ref: RefSet = field(default_factory=RefSet)
    # Inventor's flip buttons: the first direction (or the turn) and the
    # second the other way
    flip1: bool = False
    flip2: bool = False
    # Inventor's Midplane: the copies on both sides of the original, which
    # stays in the middle, along the first direction (or the turn) and the
    # second
    mid1: bool = False
    mid2: bool = False

    @staticmethod
    def _steps(count: int, middle: bool) -> List[int]:
        """How many steps from the original each one stands, the original
        first.  With an even count the one over goes the pattern's way.
        Outward from the middle, one side and then the other: a copy is
        known by its number, and keeps it when there come to be more."""
        if not middle:
            return list(range(count))
        return [(i + 1) // 2 * (1 if i % 2 else -1) for i in range(count)]

    def depends_on(self) -> List[int]:
        return list(self.parents) if self.of == "features" else []

    def build(self, ctx: BuildContext) -> None:
        if (self.of == "features" and self.parents
                and ctx.suppressed_ids.issuperset(self.parents)):
            raise FeatureError("%s: the pattern source is suppressed. "
                               "Unsuppress it to build the pattern." % self.name)
        ctx.require_shape(self.name)
        if self.of == "bodies":
            self._pattern_bodies(ctx)
            return
        # in the order of the tree, so a hole is cut on each copy before
        # the fillet round it is done again
        sources = [(fid, ctx.tools.get(fid), ctx.edge_ops.get(fid))
                   for fid in self.parents
                   if fid in ctx.tools or fid in ctx.edge_ops]
        if not sources:
            raise FeatureError("%s: select one or more features to pattern"
                               % self.name)

        placements = (self._rect_placements(ctx) if self.mode == "rectangular"
                      else self._circ_placements(ctx))
        if len(placements) <= 1:
            return

        # Feature by feature, every copy of each at once: the copies of a
        # hole go in as one cut, and a fillet round it is then done again
        # on each.  One boolean per copy, on a body that grew each time,
        # is what made a hundred teeth take minutes; see boolean_many.
        made = []
        missed = 0
        for _fid, entry, edge_op in sources:
            if edge_op is not None:
                for transform in placements[1:]:
                    if not replay_edge_op(ctx, edge_op, transform, self.name):
                        missed += 1
                continue
            tool, op = entry
            moved = [transform(tool) for transform in placements[1:]]
            ctx.copies_onto(_fid, moved, op, into=self.id,
                            suffixes=["%d.%d" % (self.id, k)
                                      for k in range(1, len(moved) + 1)])
            made.extend((copy, op) for copy in moved)
        if missed:
            ctx.log.append("%s: %d copied fillet(s) or chamfer(s) found no "
                           "edges to work on" % (self.name, missed))
        remember_tools(ctx, self.id, made)

    def _pattern_bodies(self, ctx: BuildContext) -> None:
        """Copies of whole solids, joined to each or made bodies of their own.

        A body is everything that has been done to it so far, fillets and
        all, which is the point: patterning the features that made it
        would replay each one, and some of them, a fillet on an edge that
        only the original has, cannot be replayed.
        """
        if not self.bodies:
            raise FeatureError("%s: select one or more solid bodies to "
                               "pattern" % self.name)
        sources = []
        for name in self.bodies:
            body = ctx.body(name)
            if body is None or not body.valid:
                raise FeatureError("%s: the solid %s no longer exists"
                                   % (self.name, name))
            sources.append(body)
        placements = (self._rect_placements(ctx) if self.mode == "rectangular"
                      else self._circ_placements(ctx))
        for body in sources:
            original = body.shape
            copies = [transform(original) for transform in placements[1:]]
            old = ctx.tags_of(body)
            extras = [ctx.copy_tags(old, copy, "%d.%d" % (self.id, i))
                      for i, copy in enumerate(copies, 1)]
            if self.copies == NEW_BODY:
                for n, (copy, tags) in enumerate(zip(copies, extras), start=2):
                    ctx.bodies.append(Body(_copy_name(ctx, body.name, n),
                                           copy, tags))
                continue
            joined, history = kernel.boolean_many_h(original, copies, JOIN)
            tags = ctx.carry(old, history, joined)
            if tags is not None:
                for extra in extras:
                    if extra is not None:
                        extra.fold_into(tags, history)
            body.shape, history = kernel.unify_h(joined)
            body.tags = ctx.carry(tags, history, body.shape)

    def _axis(self, ctx: BuildContext, name: str,
              ref: Optional[RefSet] = None, flip: bool = False) -> WorkAxis:
        """An origin axis or a work axis, by name, or what was picked.

        Directions and the rotation axis used to be X, Y or Z only, which
        are the origin axes' own names, so files written then still read.
        """
        if ref is not None and len(ref):
            found, _lost = ref.resolve_all(ctx.shape)
            axis = axis_from_shape(found[0]) if found else None
            if axis is None:
                raise FeatureError("%s: the edge or face it runs along is "
                                   "gone" % self.name)
        else:
            axis = ctx.axes.get(name)
            if axis is None:
                raise FeatureError("%s: axis %s no longer exists"
                                   % (self.name, name))
        if flip:
            axis = WorkAxis(axis.origin, tuple(-c for c in axis.direction),
                            axis.name)
        return axis

    def _rect_placements(self, ctx: BuildContext) -> List[Callable]:
        n1 = max(1, int(round(ctx.evaluate(self.count1, "%s count" % self.name))))
        n2 = max(1, int(round(ctx.evaluate(self.count2, "%s count" % self.name))))
        s1 = ctx.evaluate(self.spacing1, "%s spacing" % self.name)
        s2 = ctx.evaluate(self.spacing2, "%s spacing" % self.name)
        d1 = _unit(self._axis(ctx, self.dir1, self.dir1_ref,
                              self.flip1).direction)
        d2 = (_unit(self._axis(ctx, self.dir2, self.dir2_ref,
                               self.flip2).direction) if n2 > 1 else d1)

        out = []
        for i in self._steps(n1, self.mid1):
            for j in self._steps(n2, self.mid2):
                dx = tuple(d1[k] * s1 * i + d2[k] * s2 * j for k in range(3))
                out.append(lambda shape, dx=dx: kernel.translate(shape, dx))
        return out

    def _circ_placements(self, ctx: BuildContext) -> List[Callable]:
        n = max(1, int(round(ctx.evaluate(self.count1, "%s count" % self.name))))
        total = 360.0 if self.full_circle else ctx.evaluate(
            self.angle, "%s angle" % self.name)
        # round the axis itself, wherever it is, not round the origin
        about = self._axis(ctx, self.axis, self.axis_ref, self.flip1)
        origin, axis = about.origin, _unit(about.direction)
        step = total / n if self.full_circle else (total / max(1, n - 1))

        out = []
        # right round there is no middle to speak of: it comes out the same
        for i in self._steps(n, self.mid1 and not self.full_circle):
            ang = step * i
            out.append(lambda shape, a=ang: kernel.rotate(shape, origin,
                                                          axis, a))
        return out

    def summary(self) -> str:
        what = (" of %s" % ", ".join(self.bodies)
                if self.of == "bodies" and self.bodies else "")
        if self.mode == "rectangular":
            return "%s: %s x %s rectangular%s" % (self.name, self.count1,
                                                 self.count2, what)
        return "%s: %s circular about %s%s" % (self.name, self.count1,
                                               self.axis, what)

    def field_dict(self) -> Dict[str, Any]:
        out = self._pattern_dict()
        # written only when on, so an ordinary pattern reads as it did
        for name in ("mid1", "mid2"):
            if getattr(self, name):
                out[name] = True
        return out

    def _pattern_dict(self) -> Dict[str, Any]:
        return {
            "mode": self.mode, "parents": list(self.parents),
            "count1": self.count1, "spacing1": self.spacing1, "dir1": self.dir1,
            "count2": self.count2, "spacing2": self.spacing2, "dir2": self.dir2,
            "axis": self.axis, "angle": self.angle,
            "full_circle": self.full_circle,
            "of": self.of, "bodies": list(self.bodies),
            "copies": self.copies,
            "dir1_ref": self.dir1_ref.to_list(),
            "dir2_ref": self.dir2_ref.to_list(),
            "axis_ref": self.axis_ref.to_list(),
            "flip1": self.flip1, "flip2": self.flip2,
        }

    def load_fields(self, data: Dict[str, Any]) -> None:
        self.mode = data.get("mode", "rectangular")
        self.parents = [int(i) for i in data.get("parents", [])]
        self.count1 = str(data.get("count1", "3"))
        self.spacing1 = str(data.get("spacing1", "20"))
        self.dir1 = data.get("dir1", "X")
        self.count2 = str(data.get("count2", "1"))
        self.spacing2 = str(data.get("spacing2", "20"))
        self.dir2 = data.get("dir2", "Y")
        self.axis = data.get("axis", "Z")
        self.angle = str(data.get("angle", "360"))
        self.full_circle = bool(data.get("full_circle", True))
        self.of = "bodies" if data.get("of") == "bodies" else "features"
        self.bodies = [str(n) for n in (data.get("bodies") or []) if n]
        self.copies = NEW_BODY if data.get("copies") == NEW_BODY else JOIN
        self.mid1 = bool(data.get("mid1", False))
        self.mid2 = bool(data.get("mid2", False))
        self.dir1_ref = RefSet.from_list(data.get("dir1_ref", []))
        self.dir2_ref = RefSet.from_list(data.get("dir2_ref", []))
        self.axis_ref = RefSet.from_list(data.get("axis_ref", []))
        self.flip1 = bool(data.get("flip1", False))
        self.flip2 = bool(data.get("flip2", False))


@dataclass
class MoveFeature(Feature):
    """Translate or rotate the picked bodies, or all bodies if none picked."""

    type_name: str = "move"
    icon: str = "move"
    name: str = "Move Body"
    dx: str = "0"
    dy: str = "0"
    dz: str = "0"
    rx: str = "0"
    ry: str = "0"
    rz: str = "0"
    # Reset Origin: the body moved first so this point of it is on the
    # origin, "" for none: "bottom" (the middle of its underside, where an
    # imported part should stand), "centre", or "corner" (its lowest
    # corner); the moves and turns above then count from there.  "point":
    # a point picked on the part (a corner, a face's middle, an edge's
    # midpoint), kept in origin_at as "x, y, z"
    origin: str = ""
    origin_at: str = ""

    ORIGINS = (("", "Where it is"), ("bottom", "Bottom centre"),
               ("centre", "Centre"), ("corner", "Lowest corner"),
               ("point", "A point I pick"),
               ("ucs", "A UCS, and turned square to it"))

    def build(self, ctx: BuildContext) -> None:
        live = ctx.live
        if self.solids:
            wanted = set(self.solids)
            live = [b for b in live if b.name in wanted]
            missing = wanted.difference(b.name for b in live)
            if missing:
                raise FeatureError("%s: the solid %s no longer exists"
                                   % (self.name, min(missing)))
        if not live:
            raise FeatureError("%s needs an existing body" % self.name)
        d = [ctx.evaluate(v, self.name) for v in (self.dx, self.dy, self.dz)]
        r = [ctx.evaluate(v, self.name) for v in (self.rx, self.ry, self.rz)]
        shift = frame = None
        if self.origin == "ucs":
            # the body lifted off its UCS and set down on the part's origin
            frame = ctx.planes.get("%s: XY Plane" % self.origin_at)
            if frame is None:
                raise FeatureError("%s: pick the UCS to bring to the origin"
                                   % self.name)
        elif self.origin:
            x0, y0, z0, x1, y1, z1 = kernel.bounding_box(
                kernel.compound([s.shape for s in live])
                if len(live) > 1 else live[0].shape)
            at = {"bottom": ((x0 + x1) / 2, (y0 + y1) / 2, z0),
                  "centre": ((x0 + x1) / 2, (y0 + y1) / 2, (z0 + z1) / 2),
                  "corner": (x0, y0, z0)}.get(self.origin)
            if self.origin == "point":
                try:
                    at = tuple(float(v) for v in
                               self.origin_at.replace(";", ",").split(","))
                    if len(at) != 3:
                        raise ValueError
                except ValueError:
                    raise FeatureError("%s: pick the point to be the origin"
                                       % self.name)
            if at is None:
                raise FeatureError("%s: no origin %r" % (self.name,
                                                         self.origin))
            shift = [-c for c in at]

        def moved(shape):
            if frame is not None:
                shape = kernel.into_frame(shape, frame)
            if shift is not None and any(abs(v) > 1e-12 for v in shift):
                shape = kernel.translate(shape, shift)
            for i, axis in enumerate(((1, 0, 0), (0, 1, 0), (0, 0, 1))):
                if abs(r[i]) > 1e-9:
                    shape = kernel.rotate(shape, (0, 0, 0), axis, r[i])
            if any(abs(v) > 1e-9 for v in d):
                shape = kernel.translate(shape, d)
            return shape

        for solid in live:
            solid.shape = moved(solid.shape)

    def summary(self) -> str:
        if self.origin:
            label = dict(self.ORIGINS).get(self.origin, self.origin)
            return "%s: %s to the origin" % (self.name, label.lower())
        return "%s: (%s, %s, %s)" % (self.name, self.dx, self.dy, self.dz)

    def field_dict(self) -> Dict[str, Any]:
        return {"dx": self.dx, "dy": self.dy, "dz": self.dz,
                "rx": self.rx, "ry": self.ry, "rz": self.rz,
                **({"origin": self.origin} if self.origin else {}),
                **({"origin_at": self.origin_at} if self.origin_at else {})}

    def load_fields(self, data: Dict[str, Any]) -> None:
        for k in ("dx", "dy", "dz", "rx", "ry", "rz"):
            setattr(self, k, str(data.get(k, "0")))
        self.origin = str(data.get("origin", ""))
        self.origin_at = str(data.get("origin_at", ""))


@dataclass
class DirectEditFeature(Feature):
    """Inventor's Direct Edit, on any solid, a STEP body with no history
    included: faces picked in the view, then

    move:   a hole, pocket or boss moved by (dx, dy, dz): its faces taken
            away and the gap closed, then put back where it is moved to.
            A single flat face that bounds the part moves along its own
            normal instead, by as much of the move as lies that way;
    rotate: the same, turned about an axis through the middle of the
            picked faces, parallel to X, Y or Z;
    size:   the faces pushed out of the solid by a distance, a wall made
            thicker, or in when it is negative, a hole made bigger;
    delete: the faces taken away and the gap closed by the faces round it.

    Each is a feature in the tree, so it can be changed afterwards.
    """

    type_name: str = "direct"
    icon: str = "free_move"
    name: str = "Direct Edit"
    mode: str = "move"              # move / rotate / size / delete
    refs: RefSet = field(default_factory=RefSet)
    dx: str = "0"
    dy: str = "0"
    dz: str = "0"
    axis: str = "Z"
    angle: str = "0"
    distance: str = "1"
    # the faces round them follow; False in a file from before they did,
    # which keeps the shape it was saved with
    follow: bool = True

    def build(self, ctx: BuildContext) -> None:
        body = ctx.require_shape(self.name)
        faces, lost = self.refs.resolve_all(body)
        if lost:
            ctx.log.append("%s: %d face(s) could not be found"
                           % (self.name, len(lost)))
        if not faces:
            raise FeatureError("%s: pick the faces to edit" % self.name)
        owner = ctx.require_body(self.name, faces[0])
        faces = [TopoDS.Face_s(f) for f in faces]
        try:
            if self.mode == "size":
                self._size(ctx, owner, faces)
            else:
                owner.shape = self._edit(ctx, owner.shape, faces)
        except KernelError as exc:
            raise FeatureError("%s: %s" % (self.name, exc)) from exc

    def _size(self, ctx, owner, faces):
        d = ctx.evaluate(self.distance, "%s distance" % self.name)
        if abs(d) < 1e-9:
            return                      # not pulled anywhere yet
        old = ctx.tags_of(owner)
        result, hist = kernel.offset_faces_h(owner.shape, faces, d)
        tags = ctx.carry(old, hist, result)
        if tags is not None:
            # its own from here on: pulled again, it is this that changes
            for face in faces:
                for new in hist.image(face) or ():
                    tags.add(new, provenance.role_name(self.id, "moved"))
        owner.shape = result
        owner.tags = tags

    def _edit(self, ctx, shape, faces):
        if self.mode == "delete":
            if self.follow:
                return faceedit.delete(shape, faces)
            return kernel.remove_faces(shape, faces)
        if self.mode == "rotate":
            angle = ctx.evaluate(self.angle, "%s angle" % self.name)
            if abs(angle) < 1e-12:
                return shape
            centre = kernel.shape_centre(kernel.compound(faces))
            axis = {"X": (1, 0, 0), "Y": (0, 1, 0)}.get(self.axis,
                                                         (0, 0, 1))
            if self.follow:
                return faceedit.turn(shape, faces, centre, axis, angle)
            return kernel.move_faces(
                shape, faces,
                lambda piece: kernel.rotate(piece, centre, axis, angle))
        move = [ctx.evaluate(v, "%s move" % self.name)
                for v in (self.dx, self.dy, self.dz)]
        if all(abs(v) < 1e-12 for v in move):
            return shape
        if self.follow:
            return faceedit.move(shape, faces, move)
        try:
            return kernel.move_faces(
                shape, faces, lambda piece: kernel.translate(piece, move))
        except KernelError:
            # a face that bounds the part has nothing round it to close
            # the gap: it moves along its own normal instead
            normals = [kernel.face_normal(f) for f in faces]
            if any(n is None for n in normals):
                raise
            along = sum(move[i] * normals[0][i] for i in range(3))
            return kernel.offset_faces(shape, faces, along)

    def summary(self) -> str:
        what = {"move": "moved (%s, %s, %s)" % (self.dx, self.dy, self.dz),
                "rotate": "turned %s deg about %s" % (self.angle, self.axis),
                "size": "pushed out %s" % self.distance,
                "delete": "taken away"}.get(self.mode, self.mode)
        return "%s: %d face(s) %s" % (self.name, len(self.refs), what)

    def field_dict(self) -> Dict[str, Any]:
        return {"mode": self.mode, "refs": self.refs.to_list(),
                "dx": self.dx, "dy": self.dy, "dz": self.dz,
                "axis": self.axis, "angle": self.angle,
                "distance": self.distance, "follow": self.follow}

    def load_fields(self, data: Dict[str, Any]) -> None:
        self.follow = bool(data.get("follow", False))
        self.mode = data.get("mode") if data.get("mode") in (
            "move", "rotate", "size", "delete") else "move"
        self.refs = RefSet.from_list(data.get("refs", []))
        for key in ("dx", "dy", "dz", "angle"):
            setattr(self, key, str(data.get(key, "0")))
        self.axis = str(data.get("axis", "Z") or "Z")
        self.distance = str(data.get("distance", "1"))


@dataclass
class DeleteBodyFeature(Feature):
    """Inventor's Delete Solid Body: solids of a multibody part taken out,
    as a step in the tree, so they can be had back by deleting the step."""

    type_name: str = "delete_body"
    icon: str = "delete"
    name: str = "Delete Body"

    def build(self, ctx: BuildContext) -> None:
        wanted = set(self.solids)
        if not wanted:
            raise FeatureError("%s: pick the solids to delete" % self.name)
        before = len(ctx.bodies) + len(ctx.quilts)
        ctx.bodies = [b for b in ctx.bodies if b.name not in wanted]
        ctx.quilts = [q for q in ctx.quilts if q.name not in wanted]
        if len(ctx.bodies) + len(ctx.quilts) == before:
            raise FeatureError("%s: the solids it deletes are gone"
                               % self.name)

    def summary(self) -> str:
        return "%s: %s" % (self.name, ", ".join(self.solids) or "nothing")

    def field_dict(self) -> Dict[str, Any]:
        return {}

    def load_fields(self, data: Dict[str, Any]) -> None:
        pass


@dataclass
class CodeFeature(Feature):
    """A feature whose solid is whatever a short script builds.

    A parameter can make a box wider. It cannot decide that a staircase
    has fourteen steps rather than twelve and put a baluster on each one,
    because that is a structure rather than a size, and a structure is a
    loop. This is the loop: a script with the geometry toolkit to hand,
    whose answer is joined to, cut from or added beside the part like any
    other feature's, and rebuilt with it whenever a parameter moves.

    The script hands back its solid by calling ``result(solid)``, or by
    leaving it in a variable called ``body``.

    It does not run on a document nobody has trusted. A feature is part of
    the file, so a part someone sent you would otherwise run their code
    the moment it was opened.
    """

    type_name: str = "code"
    icon: str = "code"
    name: str = "Code"
    source: str = ""
    operation: str = NEW_BODY
    body_name: str = ""

    def build(self, ctx: BuildContext) -> None:
        from .rules import WAITING_FOR_TRUST, code_trusted, run_code
        # trusted with its document, or on its own by the hash of this
        # exact source (an agent's feature, say), never by the file
        if not ctx.code_allowed and not code_trusted(self.source):
            raise FeatureError(
                "%s %s: it is code, and code does not run until this "
                "document, or this feature's source, is trusted.  Allow it "
                "from the icLogic panel." % (self.name, WAITING_FOR_TRUST))

        self.output = ""
        solid, self.output = run_code(self.source, ctx.scope, self.name)
        if solid is None:
            raise FeatureError("%s built nothing: call result(solid), or "
                               "leave the solid in a variable called body"
                               % self.name)
        ctx.apply(solid, self.operation, self.id, name=self.body_name,
                  targets=self.solids)

    def summary(self) -> str:
        lines = [ln for ln in self.source.splitlines() if ln.strip()]
        first = lines[0].strip() if lines else "(empty)"
        return "%s: %d line(s), %s - %s" % (self.name, len(lines),
                                            self.output_summary(), first[:60])

    def field_dict(self) -> Dict[str, Any]:
        return {"source": self.source, "operation": self.operation,
                "body_name": self.body_name}

    def load_fields(self, data: Dict[str, Any]) -> None:
        self.source = str(data.get("source", ""))
        self.operation = data.get("operation", NEW_BODY)
        self.body_name = str(data.get("body_name", ""))


@dataclass
class EmbossFeature(Feature):
    """Inventor's Emboss: a profile, text most often, raised out of a face
    of the part or engraved into it, flat or curved (GitHub #12).

    The profile is cast onto the face along the sketch's normal, so it
    keeps its shape seen from the sketch; with Wrap to Face it goes round
    a cylindrical face instead, its widths becoming lengths round it.  The
    face is the first one the profile meets unless one is picked.
    """

    type_name: str = "emboss"
    icon: str = "emboss"
    name: str = "Emboss"
    sketch_id: int = 0
    profiles: "ProfileSelection" = field(
        default_factory=lambda: ProfileSelection())
    mode: str = "emboss"             # emboss / engrave
    depth: str = "1"
    reversed: bool = False           # towards the part the other way
    face: RefSet = field(default_factory=RefSet)      # empty: the first met
    wrap: bool = False

    MODES = ("emboss", "engrave")

    def depends_on(self) -> List[int]:
        ids = self.profiles.sketch_ids()
        return ids or ([self.sketch_id] if self.sketch_id else [])

    def build(self, ctx: BuildContext) -> None:
        profile, plane = resolve_profile(ctx, self.profiles, self.name,
                                        self.sketch_id)
        depth = ctx.evaluate(self.depth, "%s depth" % self.name)
        if depth <= 0:
            raise FeatureError("%s: the depth must be more than 0"
                               % self.name)
        if ctx.shape is None or not kernel.is_valid(ctx.shape):
            raise FeatureError("%s: there is no part yet to %s"
                               % (self.name, self.mode))
        centre = kernel.shape_centre(profile)
        normal = [float(c) for c in plane.normal]
        towards = [-c for c in normal] if not self.reversed else normal

        face = None
        if len(self.face):
            found = self.face.resolve_all(ctx.shape)[0]
            if not found:
                raise FeatureError("%s: the face it was on is gone"
                                   % self.name)
            face = found[0]
            if not kernel.ray_hits(face, centre, towards):
                if kernel.ray_hits(face, centre, [-c for c in towards]):
                    towards = [-c for c in towards]
        else:
            hit = kernel.first_hit(ctx.shape, centre, towards)
            if hit is None:
                # the sketch may lie inside the part, or past it
                other = [-c for c in towards]
                hit = kernel.first_hit(ctx.shape, centre, other)
                if hit is not None:
                    towards = other
            if hit is None:
                raise FeatureError("%s: the profile does not meet the part "
                                   "- pick the face" % self.name)
            face = hit[0]
        try:
            tool = kernel.emboss_tool(profile, plane, face, depth,
                                      self.mode == "engrave", towards,
                                      wrap=self.wrap)
        except KernelError as exc:
            raise FeatureError("%s: %s" % (self.name, exc)) from exc
        ctx.apply(tool, CUT if self.mode == "engrave" else JOIN, self.id,
                  targets=self.solids)

    def summary(self) -> str:
        what = "engraved" if self.mode == "engrave" else "embossed"
        return "%s: %s %s%s, %s" % (self.name, what, self.depth,
                                    ", wrapped" if self.wrap else "",
                                    self.output_summary())

    def field_dict(self) -> Dict[str, Any]:
        return {"sketch_id": self.sketch_id,
                "profiles": self.profiles.to_list(),
                "mode": self.mode, "depth": self.depth,
                "reversed": self.reversed, "face": self.face.to_list(),
                "wrap": self.wrap}

    def load_fields(self, data: Dict[str, Any]) -> None:
        self.sketch_id = int(data.get("sketch_id", 0))
        self.profiles = ProfileSelection.from_list(data.get("profiles"))
        self.mode = data.get("mode", "emboss")
        if self.mode not in self.MODES:
            self.mode = "emboss"
        self.depth = str(data.get("depth", "1"))
        self.reversed = bool(data.get("reversed", False))
        self.face = RefSet.from_list(data.get("face", []))
        self.wrap = bool(data.get("wrap", False))


@dataclass
class SheetFaceFeature(Feature):
    """Sheet metal's Face: a closed profile given the sheet's thickness.

    Inventor's first sheet metal feature, an Extrude whose distance is
    always the thickness, out of the sketch or, flipped, into it.
    """

    type_name: str = "sheet_face"
    icon: str = "sm_face"
    name: str = "Face"
    sketch_id: int = 0
    profiles: "ProfileSelection" = field(
        default_factory=lambda: ProfileSelection())
    thickness: str = "Thickness"
    reversed: bool = False

    def depends_on(self) -> List[int]:
        ids = self.profiles.sketch_ids()
        return ids or ([self.sketch_id] if self.sketch_id else [])

    def build(self, ctx: BuildContext) -> None:
        profile, plane = resolve_profile(ctx, self.profiles, self.name,
                                        self.sketch_id)
        t = ctx.evaluate(self.thickness, "%s thickness" % self.name)
        if t <= 0:
            raise FeatureError("%s: the thickness must be more than 0"
                               % self.name)
        normal = [float(c) for c in plane.normal]
        if self.reversed:
            normal = [-c for c in normal]
        try:
            tool = kernel.extrude(profile, normal, t)
        except KernelError as exc:
            raise FeatureError("%s: %s" % (self.name, exc)) from exc
        ctx.apply(tool, JOIN, self.id, targets=self.solids)

    def summary(self) -> str:
        thick = "as thick as the sheet" if self.thickness == "Thickness" \
            else "%s thick" % self.thickness
        return "%s: %s, %s" % (self.name, thick, self.output_summary())

    def field_dict(self) -> Dict[str, Any]:
        return {"sketch_id": self.sketch_id,
                "profiles": self.profiles.to_list(),
                "thickness": self.thickness, "reversed": self.reversed}

    def load_fields(self, data: Dict[str, Any]) -> None:
        self.sketch_id = int(data.get("sketch_id", 0))
        self.profiles = ProfileSelection.from_list(data.get("profiles"))
        self.thickness = str(data.get("thickness", "Thickness"))
        self.reversed = bool(data.get("reversed", False))


@dataclass
class FlangeFeature(Feature):
    """Sheet metal's Flange, as Inventor makes one: a bend up from each
    picked edge and a wall to a height.

    The height is measured along the wall from where the outer faces of
    the sheet and the wall would meet, Inventor's default; the bend sits
    inside the base face's extents (the wall's outside lines up with the
    edge) or, with ``position`` "adjacent", starts at the edge.  Several
    edges in one Flange stop short of each other at a shared corner.
    """

    type_name: str = "flange"
    icon: str = "sm_flange"
    name: str = "Flange"
    edges: RefSet = field(default_factory=RefSet)
    height: str = "10"
    angle: str = "90"
    bend_radius: str = "BendRadius"
    thickness: str = "Thickness"
    flipped: bool = False
    position: str = "inside"
    # Inventor's Corner Defaults: edges picked together meet at their
    # shared corners (auto-mitering) with this gap ("" is the thickness),
    # and the 2-bend relief cut where their bends meet, of this size
    # ("" is the bend's flat length)
    automiter: bool = True
    miter_gap: str = ""
    relief: str = "trim"
    relief_size: str = ""

    def build(self, ctx: BuildContext) -> None:
        from . import sheetmetal
        body = ctx.require_shape(self.name)
        edges, lost = self.edges.resolve_all(body)
        if lost and not edges:
            raise FeatureError("%s: its edges no longer exist" % self.name)
        if not edges:
            raise FeatureError("%s: no edges selected" % self.name)
        t = ctx.evaluate(self.thickness, "%s thickness" % self.name)
        r = ctx.evaluate(self.bend_radius, "%s bend radius" % self.name)
        h = ctx.evaluate(self.height, "%s height" % self.name)
        a = ctx.evaluate(self.angle, "%s angle" % self.name)
        # its own gap, or the one of the part's sheet metal rules
        gap = ctx.evaluate(self.miter_gap, "%s miter gap" % self.name) \
            if self.miter_gap.strip() else getattr(ctx, "sheet_gap", None)
        size = ctx.evaluate(self.relief_size, "%s relief size"
                            % self.name) if self.relief_size.strip() \
            else None
        try:
            owner = ctx.require_body(self.name, edges[0])
            owner.shape = sheetmetal.flanges(
                owner.shape, [TopoDS.Edge_s(e) for e in edges], t, r, a, h,
                self.flipped, self.position, gap,
                "meet" if self.automiter else "square", self.relief, size,
                getattr(ctx, "k_factor", 0.44))
        except KernelError as exc:
            raise FeatureError("%s: %s" % (self.name, exc)) from exc
        least = sheetmetal.setback(t, r, a)
        if h < least - 1e-6:
            ctx.log.append("%s: a height of %.4g is less than its bend, which "
                           "is %.4g by itself: there is no wall, only the "
                           "bend" % (self.name, h, least))

    def summary(self) -> str:
        return "%s: %s high at %s deg on %d edge(s)" % (
            self.name, self.height, self.angle, len(self.edges))

    def field_dict(self) -> Dict[str, Any]:
        return {"edges": self.edges.to_list(), "height": self.height,
                "angle": self.angle, "bend_radius": self.bend_radius,
                "thickness": self.thickness, "flipped": self.flipped,
                "position": self.position,
                **({"automiter": False} if not self.automiter else {}),
                **({"miter_gap": self.miter_gap} if self.miter_gap else {}),
                **({"relief": self.relief} if self.relief != "trim" else {}),
                **({"relief_size": self.relief_size}
                   if self.relief_size else {})}

    def load_fields(self, data: Dict[str, Any]) -> None:
        self.edges = RefSet.from_list(data.get("edges", []))
        self.height = str(data.get("height", "10"))
        self.angle = str(data.get("angle", "90"))
        self.bend_radius = str(data.get("bend_radius", "BendRadius"))
        self.thickness = str(data.get("thickness", "Thickness"))
        self.flipped = bool(data.get("flipped", False))
        self.position = data.get("position", "inside")
        if self.position not in ("inside", "adjacent"):
            self.position = "inside"
        self.automiter = bool(data.get("automiter", True))
        self.miter_gap = str(data.get("miter_gap", "") or "")
        self.relief = data.get("relief", "trim")
        if self.relief not in ("trim", "round", "square", "tear"):
            self.relief = "trim"
        self.relief_size = str(data.get("relief_size", "") or "")


def _edge_set(ctx: BuildContext, refs: RefSet, name: str):
    body = ctx.require_shape(name)
    edges, lost = refs.resolve_all(body)
    if lost and not edges:
        raise FeatureError("%s: its edges no longer exist" % name)
    if not edges:
        raise FeatureError("%s: no edges selected" % name)
    return [TopoDS.Edge_s(e) for e in edges]


@dataclass
class HemFeature(Feature):
    """Inventor's Hem: the edge of the sheet folded back over its face.

    Single and Double take a gap and a length, Teardrop and Rolled a
    radius and an angle (``first`` and ``second``), as Inventor's own
    dialog does; built to its measured shapes, see sheetmetal.hem_steps.
    """

    type_name: str = "hem"
    icon: str = "sm_hem"
    name: str = "Hem"
    edges: RefSet = field(default_factory=RefSet)
    kind: str = "single"
    first: str = "Thickness * 0.5"
    second: str = "Thickness * 4"
    thickness: str = "Thickness"
    flipped: bool = False

    def build(self, ctx: BuildContext) -> None:
        from . import sheetmetal
        edges = _edge_set(ctx, self.edges, self.name)
        t = ctx.evaluate(self.thickness, "%s thickness" % self.name)
        a = ctx.evaluate(self.first, "%s %s" % (self.name, self.labels()[0]))
        b = ctx.evaluate(self.second, "%s %s" % (self.name, self.labels()[1]))
        try:
            owner = ctx.require_body(self.name, edges[0])
            made = [sheetmetal.hem_tools(owner.shape, e, self.kind, t, a, b,
                                         self.flipped) for e in edges]
            body = kernel.boolean(owner.shape, kernel.fuse_all(
                [c for c, _t in made]) if len(made) > 1 else made[0][0],
                "cut")
            owner.shape = kernel.boolean(body, kernel.fuse_all(
                [t2 for _c, t2 in made]) if len(made) > 1 else made[0][1],
                "join")
        except KernelError as exc:
            raise FeatureError("%s: %s" % (self.name, exc)) from exc
        if self.kind == sheetmetal.SINGLE and b < a / 2.0 + t - 1e-6:
            ctx.log.append("%s: a length of %.4g is less than its bend, which "
                           "is %.4g by itself: there is only the bend"
                           % (self.name, b, a / 2.0 + t))
        turned = sheetmetal.hem_turn(self.kind, t, a, b)
        if turned < b - 1e-6:
            ctx.log.append("%s: turned %.4g degrees, not %.4g, where it would "
                           "run into the sheet" % (self.name, turned, b))

    def labels(self) -> Tuple[str, str]:
        return (("gap", "length") if self.kind in ("single", "double")
                else ("radius", "angle"))

    def summary(self) -> str:
        first, second = self.labels()
        return "%s: %s, %s %s, %s %s, %d edge(s)" % (
            self.name, self.kind.title(), first, self.first, second,
            self.second, len(self.edges))

    def field_dict(self) -> Dict[str, Any]:
        return {"edges": self.edges.to_list(), "kind": self.kind,
                "first": self.first, "second": self.second,
                "thickness": self.thickness, "flipped": self.flipped}

    def load_fields(self, data: Dict[str, Any]) -> None:
        self.edges = RefSet.from_list(data.get("edges", []))
        self.kind = data.get("kind", "single")
        if self.kind not in ("single", "double", "teardrop", "rolled"):
            self.kind = "single"
        self.first = str(data.get("first", "Thickness * 0.5"))
        self.second = str(data.get("second", "Thickness * 4"))
        self.thickness = str(data.get("thickness", "Thickness"))
        self.flipped = bool(data.get("flipped", False))


@dataclass
class FoldFeature(Feature):
    """Inventor's Fold: the sheet bent along a line sketched on its face,
    the line the bend's centre, so the flat pattern is the sheet as it
    was."""

    type_name: str = "fold"
    icon: str = "sm_fold"
    name: str = "Fold"
    sketch_id: int = 0
    line: int = 0                       # the sketch line it folds along
    angle: str = "90"
    bend_radius: str = "BendRadius"
    thickness: str = "Thickness"
    flip_side: bool = False
    flip_direction: bool = False

    def depends_on(self) -> List[int]:
        return [self.sketch_id] if self.sketch_id else []

    def build(self, ctx: BuildContext) -> None:
        from . import sheetmetal
        sketch = ctx.sketches.get(self.sketch_id)
        if sketch is None:
            raise FeatureError("%s: its sketch is gone" % self.name)
        entity = sketch.entities.get(self.line)
        if entity is None or entity.kind != "line":
            lines = [e for e in sketch.entities.values()
                     if e.kind == "line" and not e.construction]
            if len(lines) != 1:
                raise FeatureError("%s: pick the line to fold along"
                                   % self.name)
            entity = lines[0]
        plane = sketch.plane
        a = sketch.points[entity.points[0]]
        b = sketch.points[entity.points[1]]
        p0, p1 = plane.to_3d(a.x, a.y), plane.to_3d(b.x, b.y)
        t = ctx.evaluate(self.thickness, "%s thickness" % self.name)
        r = ctx.evaluate(self.bend_radius, "%s bend radius" % self.name)
        angle = ctx.evaluate(self.angle, "%s angle" % self.name)
        body = ctx.require_shape(self.name)
        middle = tuple((p0[i] + p1[i]) / 2 for i in range(3))
        try:
            owner = None
            for candidate in ctx.live:
                box = kernel.bounding_box(candidate.shape)
                if all(box[i] - t <= middle[i] <= box[i + 3] + t
                       for i in range(3)):
                    owner = candidate
                    break
            owner = owner or ctx.require_body(self.name, None)
            owner.shape = sheetmetal.fold(
                owner.shape, plane.origin, plane.normal, p0, p1, t, r, angle,
                getattr(ctx, "k_factor", 0.44), self.flip_side,
                self.flip_direction)
        except KernelError as exc:
            raise FeatureError("%s: %s" % (self.name, exc)) from exc

    def summary(self) -> str:
        return "%s: %s deg along a sketch line" % (self.name, self.angle)

    def field_dict(self) -> Dict[str, Any]:
        return {"sketch_id": self.sketch_id, "line": self.line,
                "angle": self.angle, "bend_radius": self.bend_radius,
                "thickness": self.thickness, "flip_side": self.flip_side,
                "flip_direction": self.flip_direction}

    def load_fields(self, data: Dict[str, Any]) -> None:
        self.sketch_id = int(data.get("sketch_id", 0))
        self.line = int(data.get("line", 0))
        self.angle = str(data.get("angle", "90"))
        self.bend_radius = str(data.get("bend_radius", "BendRadius"))
        self.thickness = str(data.get("thickness", "Thickness"))
        self.flip_side = bool(data.get("flip_side", False))
        self.flip_direction = bool(data.get("flip_direction", False))


def _path_points(sketch: Sketch) -> List[Tuple[float, float, float]]:
    """The corners of a sketch's longest open chain of lines, in order."""
    _closed, chains = kernel._chains(sketch)
    if not chains:
        raise KernelError("the sketch has no open path")
    chain = max(chains, key=len)
    if any(sketch.entities[e].kind != "line" for e in chain):
        raise KernelError("a contour flange's path is lines only, for now")
    ends = [tuple(sketch.entities[e].points[:2]) for e in chain]
    if len(ends) == 1:
        order = list(ends[0])
    else:
        a, b = ends[0]
        c, d = ends[1]
        order = [b, a] if a in (c, d) else [a, b]
        for p, q in ends[1:]:
            order.append(q if p == order[-1] else p)
    plane = sketch.plane
    return [plane.to_3d(sketch.points[p].x, sketch.points[p].y)
            for p in order]


@dataclass
class ContourFlangeFeature(Feature):
    """Inventor's Contour Flange: an open path of lines, the inside of
    the sheet, given the thickness, bent at its corners at the bend radius
    and run a width along its sketch's normal."""

    type_name: str = "contour_flange"
    icon: str = "sm_contour"
    name: str = "Contour Flange"
    sketch_id: int = 0
    width: str = "50"
    direction: str = "positive"         # positive, negative, symmetric
    bend_radius: str = "BendRadius"
    thickness: str = "Thickness"
    flipped: bool = False

    def depends_on(self) -> List[int]:
        return [self.sketch_id] if self.sketch_id else []

    def build(self, ctx: BuildContext) -> None:
        from . import sheetmetal
        sketch = ctx.sketches.get(self.sketch_id)
        if sketch is None:
            raise FeatureError("%s: its sketch is gone" % self.name)
        t = ctx.evaluate(self.thickness, "%s thickness" % self.name)
        r = ctx.evaluate(self.bend_radius, "%s bend radius" % self.name)
        w = ctx.evaluate(self.width, "%s width" % self.name)
        try:
            points = _path_points(sketch)
            if len(points) == 2:
                raise KernelError("a contour flange needs a path with a "
                                  "corner")
            # contour_flange runs the width along the normal its path's
            # first corner turns about; the width belongs to the sketch's
            # own normal, so a path turning the other way round is given
            # the other direction
            from .sheetmetal import _cross, _dot, _sub, _unit
            d0 = _unit(_sub(points[1], points[0]))
            d1 = _unit(_sub(points[2], points[1]))
            direction = self.direction
            if _dot(_cross(d0, d1), sketch.plane.normal) < 0:
                direction = {"positive": "negative",
                             "negative": "positive"}.get(direction,
                                                         direction)
            tool = sheetmetal.contour_flange(points, w, t, r, self.flipped,
                                             direction)
        except KernelError as exc:
            raise FeatureError("%s: %s" % (self.name, exc)) from exc
        ctx.apply(tool, JOIN, self.id, targets=self.solids)

    def summary(self) -> str:
        return "%s: %s wide, %s" % (self.name, self.width,
                                    self.output_summary())

    def field_dict(self) -> Dict[str, Any]:
        return {"sketch_id": self.sketch_id, "width": self.width,
                "direction": self.direction,
                "bend_radius": self.bend_radius,
                "thickness": self.thickness, "flipped": self.flipped}

    def load_fields(self, data: Dict[str, Any]) -> None:
        self.sketch_id = int(data.get("sketch_id", 0))
        self.width = str(data.get("width", "50"))
        self.direction = data.get("direction", "positive")
        if self.direction not in ("positive", "negative", "symmetric"):
            self.direction = "positive"
        self.bend_radius = str(data.get("bend_radius", "BendRadius"))
        self.thickness = str(data.get("thickness", "Thickness"))
        self.flipped = bool(data.get("flipped", False))


@dataclass
class CornerSeamFeature(Feature):
    """Inventor's Corner Seam: two flanges made apart, closed at the
    corner they share as one Flange on both edges would have it."""

    type_name: str = "corner_seam"
    icon: str = "sm_corner"
    name: str = "Corner Seam"
    edges: RefSet = field(default_factory=RefSet)
    gap: str = "Thickness"
    bend_radius: str = "BendRadius"
    thickness: str = "Thickness"
    # the 2-bend relief, as Flange's Corner Defaults: trim, round, square,
    # tear; the size "" is the bend's flat length
    relief: str = "trim"
    relief_size: str = ""

    def build(self, ctx: BuildContext) -> None:
        from . import sheetmetal
        edges = _edge_set(ctx, self.edges, self.name)
        if len(edges) != 2:
            raise FeatureError("%s: pick the two edges, one on each wall, "
                               "that face each other across the corner"
                               % self.name)
        t = ctx.evaluate(self.thickness, "%s thickness" % self.name)
        r = ctx.evaluate(self.bend_radius, "%s bend radius" % self.name)
        g = ctx.evaluate(self.gap, "%s gap" % self.name)
        size = ctx.evaluate(self.relief_size, "%s relief size"
                            % self.name) if self.relief_size.strip() \
            else None
        try:
            owner = ctx.require_body(self.name, edges[0])
            owner.shape = sheetmetal.corner_seam(owner.shape, edges[0],
                                                 edges[1], t, r, g,
                                                 self.relief, size,
                                                 getattr(ctx, "k_factor",
                                                         0.44))
        except KernelError as exc:
            raise FeatureError("%s: %s" % (self.name, exc)) from exc

    def summary(self) -> str:
        return "%s: gap %s" % (self.name, self.gap)

    def field_dict(self) -> Dict[str, Any]:
        return {"edges": self.edges.to_list(), "gap": self.gap,
                "bend_radius": self.bend_radius, "thickness": self.thickness,
                **({"relief": self.relief} if self.relief != "trim" else {}),
                **({"relief_size": self.relief_size}
                   if self.relief_size else {})}

    def load_fields(self, data: Dict[str, Any]) -> None:
        self.edges = RefSet.from_list(data.get("edges", []))
        self.gap = str(data.get("gap", "Thickness"))
        self.bend_radius = str(data.get("bend_radius", "BendRadius"))
        self.thickness = str(data.get("thickness", "Thickness"))
        self.relief = data.get("relief", "trim")
        if self.relief not in ("trim", "round", "square", "tear"):
            self.relief = "trim"
        self.relief_size = str(data.get("relief_size", "") or "")


@dataclass
class FrameMemberFeature(Feature):
    """A frame member's part: its profile run its length along Z.

    Written by the Frame Generator, which keeps it at the length of the
    skeleton line it lies on; the profile's sizes are kept here as well as
    which family and size they came from, so the part builds on its own.
    """

    type_name: str = "frame_member"
    icon: str = "frame_member"
    name: str = "Frame Member"
    family: str = ""
    size: str = ""
    kind: str = "angle"
    dims: Dict[str, float] = field(default_factory=dict)
    length: str = "100"
    mirror: bool = False
    source: str = ""
    # what the end treatments leave: how far each end runs past the line
    # (start, end), the planes it is cut off at ([point, normal], the side
    # the normal points to taken away), and the members notched out of it
    extend_a: float = 0.0
    extend_b: float = 0.0
    cuts: List[List[float]] = field(default_factory=list)
    notches: List[Dict[str, Any]] = field(default_factory=list)

    def build(self, ctx: BuildContext) -> None:
        from . import frames
        length = ctx.evaluate(self.length, "%s length" % self.name)
        if length <= 0:
            raise FeatureError("%s: the length must be more than 0"
                               % self.name)
        try:
            tool = frames.member_solid(
                self.kind, self.dims, self.source, self.mirror, length,
                self.extend_a, self.extend_b, self.cuts, self.notches)
        except KernelError as exc:
            raise FeatureError("%s: %s" % (self.name, exc)) from exc
        ctx.apply(tool, JOIN, self.id, targets=self.solids)

    def summary(self) -> str:
        return "%s: %s, %s long" % (self.name, self.size, self.length)

    def field_dict(self) -> Dict[str, Any]:
        return {"family": self.family, "size": self.size, "kind": self.kind,
                "dims": dict(self.dims), "length": self.length,
                "mirror": self.mirror, "source": self.source,
                "extend_a": self.extend_a, "extend_b": self.extend_b,
                "cuts": [list(c) for c in self.cuts],
                "notches": [dict(n) for n in self.notches]}

    def load_fields(self, data: Dict[str, Any]) -> None:
        self.family = str(data.get("family", ""))
        self.size = str(data.get("size", ""))
        self.kind = str(data.get("kind", "angle"))
        self.dims = {str(k): float(v)
                     for k, v in (data.get("dims") or {}).items()}
        self.length = str(data.get("length", "100"))
        self.mirror = bool(data.get("mirror", False))
        self.source = str(data.get("source", ""))
        self.extend_a = float(data.get("extend_a", 0.0))
        self.extend_b = float(data.get("extend_b", 0.0))
        self.cuts = [[float(c) for c in cut] for cut in data.get("cuts", [])]
        self.notches = [dict(n) for n in data.get("notches", [])]


@dataclass
class FrameEndsFeature(Feature):
    """A frame member's ends, as the end treatments leave them: the
    planes it is cut off at and the members notched out of it.

    The member itself is the sketch and extrusion before this, as
    Inventor makes one; this is where the Frame Generator keeps what the
    member is (family, size, how long, how far each end runs on), which is
    how it knows the part for one of its own and what to bring up to date.
    """

    type_name: str = "frame_ends"
    icon: str = "frame_miter"
    name: str = "End Treatments"
    family: str = ""
    size: str = ""
    kind: str = "angle"
    dims: Dict[str, float] = field(default_factory=dict)
    length: str = "100"
    mirror: bool = False
    source: str = ""
    extend_a: float = 0.0
    extend_b: float = 0.0
    cuts: List[List[float]] = field(default_factory=list)
    notches: List[Dict[str, Any]] = field(default_factory=list)
    # the member's profile sketch and its extrusion
    sketch_id: int = 0
    extrude_id: int = 0

    def depends_on(self) -> List[int]:
        return [i for i in (self.extrude_id,) if i]

    def build(self, ctx: BuildContext) -> None:
        from . import frames
        if not self.cuts and not self.notches:
            return
        if ctx.shape is None or ctx.shape.IsNull():
            raise FeatureError("%s: there is no member to cut" % self.name)
        try:
            tools = [frames.half_space(c) for c in self.cuts] \
                + [frames.notch_tool(n) for n in self.notches]
        except KernelError as exc:
            raise FeatureError("%s: %s" % (self.name, exc)) from exc
        for tool in tools:
            ctx.apply(tool, CUT, self.id, targets=self.solids)

    def summary(self) -> str:
        n = len(self.cuts) + len(self.notches)
        return "%s: %s, %d cut%s" % (self.name, self.size, n,
                                      "" if n == 1 else "s")

    def field_dict(self) -> Dict[str, Any]:
        return {"family": self.family, "size": self.size, "kind": self.kind,
                "dims": dict(self.dims), "length": self.length,
                "mirror": self.mirror, "source": self.source,
                "extend_a": self.extend_a, "extend_b": self.extend_b,
                "cuts": [list(c) for c in self.cuts],
                "notches": [dict(n) for n in self.notches],
                "sketch_id": self.sketch_id, "extrude_id": self.extrude_id}

    def load_fields(self, data: Dict[str, Any]) -> None:
        FrameMemberFeature.load_fields(self, data)
        self.sketch_id = int(data.get("sketch_id", 0))
        self.extrude_id = int(data.get("extrude_id", 0))


@dataclass
class PipeRunFeature(Feature):
    """A pipe run's tube, or its insulation: a ring section swept along
    the run's corner points, bent at each corner to the radius.

    Written by the Frame Generator from the skeleton lines the run lies
    on; the route and section are kept here, so the part builds on its
    own.
    """

    type_name: str = "pipe_run"
    icon: str = "sweep"
    name: str = "Pipe Run"
    family: str = ""
    size: str = ""
    role: str = "pipe"          # or "insulation"
    d: float = 22.0             # outside diameter
    t: float = 1.0              # wall, or the insulation's thickness
    radius: float = 66.0        # bend radius, to the tube's centre line
    points: List[List[float]] = field(default_factory=list)

    def build(self, ctx: BuildContext) -> None:
        from . import piping
        if len(self.points) < 2:
            raise FeatureError("%s: the run has no length" % self.name)
        try:
            tool = piping.tube_solid(self.points, self.d, self.t,
                                     self.radius)
        except KernelError as exc:
            raise FeatureError("%s: %s" % (self.name, exc)) from exc
        ctx.apply(tool, JOIN, self.id, targets=self.solids)

    def summary(self) -> str:
        bends = max(0, len(self.points) - 2)
        return "%s: %s, %d bend%s" % (self.name, self.size, bends,
                                       "" if bends == 1 else "s")

    def field_dict(self) -> Dict[str, Any]:
        return {"family": self.family, "size": self.size, "role": self.role,
                "d": self.d, "t": self.t, "radius": self.radius,
                "points": [list(p) for p in self.points]}

    def load_fields(self, data: Dict[str, Any]) -> None:
        self.family = str(data.get("family", ""))
        self.size = str(data.get("size", ""))
        self.role = str(data.get("role", "pipe"))
        self.d = float(data.get("d", 22.0))
        self.t = float(data.get("t", 1.0))
        self.radius = float(data.get("radius", 66.0))
        self.points = [[float(c) for c in p]
                       for p in data.get("points", [])]


@dataclass
class PipeFittingFeature(Feature):
    """A pipe fitting: an elbow, tee, coupling or reducer, made to its
    sockets' sizes.  Put in by Insert Pipe where pipes meet."""

    type_name: str = "pipe_fitting"
    icon: str = "sweep"
    name: str = "Pipe Fitting"
    kind: str = "elbow90"
    sockets: List[Dict[str, float]] = field(default_factory=list)

    def build(self, ctx: BuildContext) -> None:
        from . import piping_fittings
        if not self.sockets:
            raise FeatureError("%s: it has no sizes" % self.name)
        try:
            tool = piping_fittings.solid(self.kind, self.sockets)
        except KernelError as exc:
            raise FeatureError("%s: %s" % (self.name, exc)) from exc
        ctx.apply(tool, JOIN, self.id, targets=self.solids)

    def summary(self) -> str:
        return "%s: %s" % (self.name, " x ".join(
            "%g" % s.get("d", 0) for s in self.sockets))

    def field_dict(self) -> Dict[str, Any]:
        return {"kind": self.kind, "sockets": [dict(s) for s in self.sockets]}

    def load_fields(self, data: Dict[str, Any]) -> None:
        self.kind = str(data.get("kind", "elbow90"))
        self.sockets = [{str(k): float(v) for k, v in s.items()}
                        for s in data.get("sockets", [])]


@dataclass
class ThreadFeature(Feature):
    """Inventor's Thread: a cosmetic thread on round faces, shafts or
    holes.  The solid is left as it is; the thread is drawn over the face,
    and the size, pitch and hand are kept for drawings and the BOM.

    The size is matched to the face when it is picked (a 16 mm face is
    M16) and can be changed, or made Custom at any diameter, for tube that
    is not quite a standard size and is tapped anyway.  A thread with no
    faces picked keeps the marks it was given: that is how the standard
    parts library puts threads on its bolts and nuts.
    """

    type_name: str = "thread"
    icon: str = "thread"
    name: str = "Thread"
    refs: "RefSet" = field(default_factory=lambda: RefSet())
    standard: str = "ISO Metric"
    designation: str = ""
    diameter: float = 0.0
    pitch: float = 0.0
    left_hand: bool = False
    full_length: bool = True
    length: str = "10"
    offset: str = "0"
    marks: List[List[float]] = field(default_factory=list)
    # Modelled: the thread cut for real, to print; "iso" the 60 degree
    # form, "printable" a 90 degree one whose flanks never overhang past
    # 45 degrees; the clearance opens it up so a printed bolt and nut go
    # together (0.2 to 0.4 for a print)
    modelled: bool = False
    profile: str = "iso"
    clearance: str = "0"

    def build(self, ctx: BuildContext) -> None:
        from . import threads
        if not len(self.refs):
            return                  # given its marks, by the library
        body = ctx.require_shape(self.name)
        targets, lost = self.refs.resolve_all(body)
        if lost and not targets:
            raise FeatureError("%s: its faces no longer exist" % self.name)
        offset = ctx.evaluate(self.offset, "%s offset" % self.name)
        length = None if self.full_length else ctx.evaluate(
            self.length, "%s length" % self.name)
        marks = []
        # the solids it is cut in: the picked faces' own, not a nut that
        # stands on the same shaft
        self._own = list(self.solids) or sorted(
            {b.name for b in map(ctx.owner_of, targets) if b is not None}) \
            if len(ctx.live) > 1 else list(self.solids)
        for face in targets:
            m = threads.mark_for_face(face, offset, length,
                                      self.pitch or 1.0, self.left_hand)
            if m is None:
                raise FeatureError("%s: a thread goes on a round face"
                                   % self.name)
            marks.append(m.to_list())
        self.marks = marks
        if self.modelled:
            self._cut_threads(ctx, [threads.Mark.from_list(m)
                                    for m in marks])

    def _cut_threads(self, ctx: BuildContext, marks) -> None:
        from . import threads
        if self.profile not in threads.PROFILES:
            raise FeatureError("%s: the profile is %s" % (
                self.name, " or ".join(threads.PROFILES)))
        clearance = ctx.evaluate(self.clearance, "%s clearance" % self.name)
        for mark in marks:
            if mark.pitch <= 0:
                raise FeatureError("%s: a modelled thread needs a pitch"
                                   % self.name)
        # Every cut is weighed against the groove it should take, worked
        # out from the thread's own section. The kernel gets a helix that
        # ends flush with a face wrong either way: it keeps a sliver and
        # throws the part away, or takes nothing and says it is done,
        # which an M10 tapped through a block used to do. Then the sweep's
        # seam is turned elsewhere, the same thread with other faces, and
        # last the thread is made on a longer sleeve and put in.
        self._cut_marks(ctx, marks, clearance)

    def _cut_marks(self, ctx, marks, clearance) -> None:
        from . import threads
        if len(marks) > 1:
            kept = self._keep(ctx)
            if self._try_cut(ctx, marks, clearance, (0.0,)) == "right":
                return
            self._put_back(kept)
            for mark in marks:
                self._cut_marks(ctx, [mark], clearance)
            return
        kept = self._keep(ctx)
        how = self._try_cut(ctx, marks, clearance, (
            0.0, 90.0, 180.0, 30.0, 270.0, 210.0))
        if how:
            return
        self._put_back(kept)
        mark = marks[0]
        major = threads.major_for(mark, self.diameter)
        want = threads.groove_volume(mark, major, self.profile, clearance)
        before = sum(kernel.volume(b.shape) for b in ctx.live)
        try:
            band, sleeve = threads.sleeve(mark, major, self.profile,
                                          clearance)
            plain = 0.0
            for b in self._owned(ctx):
                try:
                    plain += kernel.volume(kernel.boolean(
                        b.shape, band, "intersect"))
                except KernelError:
                    pass                # this solid is nowhere near it
            # only where the ring is all metal: a chamfer or a cross hole
            # in it would be filled
            if abs(plain - kernel.volume(band)) < 0.002 * plain + 1e-3:
                ctx.apply(band, "cut", self.id, targets=self._own)
                ctx.apply(sleeve, "join", self.id, targets=self._own)
                taken = before - sum(kernel.volume(b.shape)
                                     for b in ctx.live)
                if abs(taken - want) < 0.02 * want:
                    return
        except (ValueError, KernelError):
            pass
        self._put_back(kept)
        raise FeatureError("%s: the thread could not be cut cleanly"
                           % self.name)

    def _owned(self, ctx):
        return [b for b in ctx.live if not self._own or b.name in self._own]

    @staticmethod
    def _keep(ctx):
        return [(b, b.shape, b.tags) for b in ctx.bodies]

    @staticmethod
    def _put_back(kept) -> None:
        for body, shape, tags in kept:
            body.shape, body.tags = shape, tags

    def _try_cut(self, ctx, marks, clearance, phases) -> str:
        """The grooves cut in one go: "right" when what went is what the
        section says, "part" when two different sweeps agree on less (the
        thread runs through a chamfer or a cross hole), else nothing."""
        from . import threads
        kept = self._keep(ctx)
        before = sum(kernel.volume(b.shape) for b in ctx.live)
        want, seen = 0.0, []
        for mark in marks:
            want += threads.groove_volume(
                mark, threads.major_for(mark, self.diameter), self.profile,
                clearance)
        for phase in phases:
            tools = []
            try:
                for mark in marks:
                    major = threads.major_for(mark, self.diameter)
                    tools.append(threads.cutter(mark, major, self.profile,
                                                clearance, phase))
            except (ValueError, KernelError) as exc:
                raise FeatureError("%s: %s" % (self.name, exc))
            tool = tools[0] if len(tools) == 1 else kernel.compound(tools)
            try:
                ctx.apply(tool, "cut", self.id, targets=self._own)
            except (KernelError, FeatureError):
                self._put_back(kept)
                continue
            taken = before - sum(kernel.volume(b.shape) for b in ctx.live)
            if abs(taken - want) < 0.02 * want:
                return "right"
            if 0.3 * want < taken < want:
                if any(abs(taken - other) < 0.005 * want for other in seen):
                    return "part"
                seen.append(taken)
            self._put_back(kept)
        return ""

    def summary(self) -> str:
        hand = " LH" if self.left_hand else ""
        return "%s: %s%s" % (self.name, self.designation or "thread", hand)

    def field_dict(self) -> Dict[str, Any]:
        return {"refs": self.refs.to_list(), "standard": self.standard,
                "designation": self.designation, "diameter": self.diameter,
                "pitch": self.pitch, "left_hand": self.left_hand,
                "full_length": self.full_length, "length": self.length,
                "offset": self.offset,
                "marks": [list(m) for m in self.marks],
                **({"modelled": True, "profile": self.profile,
                    "clearance": self.clearance} if self.modelled else {})}

    def load_fields(self, data: Dict[str, Any]) -> None:
        self.refs = RefSet.from_list(data.get("refs", []))
        self.standard = str(data.get("standard", "ISO Metric"))
        self.designation = str(data.get("designation", ""))
        self.diameter = float(data.get("diameter", 0.0))
        self.pitch = float(data.get("pitch", 0.0))
        self.left_hand = bool(data.get("left_hand", False))
        self.full_length = bool(data.get("full_length", True))
        self.length = str(data.get("length", "10"))
        self.offset = str(data.get("offset", "0"))
        self.marks = [[float(c) for c in m] for m in data.get("marks", [])]
        self.modelled = bool(data.get("modelled", False))
        self.profile = str(data.get("profile", "iso"))
        self.clearance = str(data.get("clearance", "0"))


@dataclass
class PlainThreadsFeature(Feature):
    """Modelled threads, a STEP file's helixes, taken off again: the shaft
    or hole left plain round, for a Thread feature to carry the thread.
    Lighter, and a drawing and the BOM then know it is a thread. What the
    threads are was read once by threadfind and is kept here."""

    type_name: str = "plain_threads"
    icon: str = "thread"
    name: str = "Plain Threads"
    threads: List[Dict[str, Any]] = field(default_factory=list)

    def build(self, ctx: BuildContext) -> None:
        from . import threadfind
        if not self.threads:
            raise FeatureError("%s: no threads to make plain" % self.name)
        for solid in {t.get("solid", "") for t in self.threads}:
            mine = [threadfind.from_stored(t) for t in self.threads
                    if t.get("solid", "") == solid]
            body = next((b for b in ctx.live if b.name == solid),
                        ctx.live[0] if len(ctx.live) == 1 else None)
            if body is None:
                raise FeatureError("%s: the solid %s is no longer there"
                                   % (self.name, solid))
            try:
                body.shape = threadfind.filled(body.shape, mine)
            except KernelError as exc:
                raise FeatureError("%s: %s" % (self.name, exc)) from exc

    def summary(self) -> str:
        sizes = sorted({str(t.get("size", "")) for t in self.threads})
        return "%s: %s" % (self.name, ", ".join(sizes))

    def field_dict(self) -> Dict[str, Any]:
        return {"threads": [dict(t) for t in self.threads]}

    def load_fields(self, data: Dict[str, Any]) -> None:
        self.threads = [dict(t) for t in data.get("threads", [])]


@dataclass
class TeardropFeature(Feature):
    """Round holes lying on their side made printable: a 45 degree point
    over each, so the top of the hole prints as two slopes instead of a
    sagging ceiling.  With no faces picked it finds every hole whose axis
    lies flat for the print's up direction; ``truncate`` stops the point
    level with the top of the hole, a short flat bridge in place of the
    tip, for a hole that a screw must still centre in.
    """

    type_name: str = "teardrop"
    icon: str = "hole"
    name: str = "Teardrop"
    refs: "RefSet" = field(default_factory=lambda: RefSet())
    up: str = "+Z"
    truncate: bool = False
    smallest: str = "2"

    def build(self, ctx: BuildContext) -> None:
        from OCP.BRepAdaptor import BRepAdaptor_Surface
        from . import printing
        body = ctx.require_shape(self.name)
        try:
            upv = printing.up_vector(self.up)
        except ValueError as exc:
            raise FeatureError("%s: %s" % (self.name, exc))
        smallest = ctx.evaluate(self.smallest, "%s smallest" % self.name)
        found = printing.sideways_holes(body, self.up, smallest)
        if len(self.refs):
            picked, _lost = self.refs.resolve_all(body)
            found = [h for h in found if any(h[0].IsSame(f) for f in picked)]
        if not found:
            raise FeatureError("%s: no round hole lies on its side for "
                               "%s up" % (self.name, self.up))
        tools, seen = [], set()
        k = math.sqrt(0.5)
        for face, _centre, d, r in found:
            surface = BRepAdaptor_Surface(face)
            cyl = surface.Cylinder()
            loc = cyl.Location()
            o = [loc.X(), loc.Y(), loc.Z()]
            v0, v1 = surface.FirstVParameter(), surface.LastVParameter()
            start = [o[i] + d[i] * v0 for i in range(3)]
            key = tuple(round(c, 3) for c in start) + (
                round(r, 3), round(v1 - v0, 3))
            if key in seen:
                continue            # the other half of a split cylinder
            seen.add(key)
            w = [d[1] * upv[2] - d[2] * upv[1], d[2] * upv[0] - d[0] * upv[2],
                 d[0] * upv[1] - d[1] * upv[0]]

            def at(a, b):
                return tuple(start[i] + r * (a * upv[i] + b * w[i])
                             for i in range(3))
            if self.truncate:
                t = math.sqrt(2.0) - 1.0
                ring = [at(0, 0), at(k, k), at(1, t), at(1, -t), at(k, -k)]
            else:
                ring = [at(0, 0), at(k, k), at(math.sqrt(2.0), 0),
                        at(k, -k)]
            tools.append(_prism(ring, d, v1 - v0))
        tool = kernel.compound(tools) if len(tools) > 1 else tools[0]
        ctx.apply(tool, "cut", self.id, targets=self.solids)

    def summary(self) -> str:
        return "%s: holes on their side, %s up%s" % (
            self.name, self.up, ", flat topped" if self.truncate else "")

    def field_dict(self) -> Dict[str, Any]:
        return {"refs": self.refs.to_list(), "up": self.up,
                "truncate": self.truncate, "smallest": self.smallest}

    def load_fields(self, data: Dict[str, Any]) -> None:
        self.refs = RefSet.from_list(data.get("refs", []))
        self.up = str(data.get("up", "+Z"))
        self.truncate = bool(data.get("truncate", False))
        self.smallest = str(data.get("smallest", "2"))


@dataclass
class MissingFeature(Feature):
    """A feature whose type this InventCraft does not have, a plugin's
    that is not installed: its data kept exactly, written back as it
    came, and the tree saying which plugin brings it.  It adds nothing
    until the plugin is there."""

    type_name: str = "missing"
    icon: str = "warning"
    name: str = "Missing feature"
    data: Dict[str, Any] = field(default_factory=dict)

    @classmethod
    def holding(cls, data: Dict[str, Any]) -> "MissingFeature":
        feat = cls()
        feat.data = dict(data)
        feat.id = int(data.get("id", 0))
        feat.name = str(data.get("name", "Missing feature"))
        feat.suppressed = bool(data.get("suppressed", False))
        return feat

    def build(self, ctx: BuildContext) -> None:
        plugin = self.data.get("plugin") or "the plugin it comes from"
        raise FeatureError("%s is a %s feature: install %s to build it"
                           % (self.name, self.data.get("type", "?"), plugin))

    def summary(self) -> str:
        return "%s: needs %s" % (self.name, self.data.get(
            "plugin") or "a plugin (%s)" % self.data.get("type", "?"))

    def to_dict(self) -> Dict[str, Any]:
        out = dict(self.data)
        out.update({"id": self.id, "name": self.name,
                    "suppressed": self.suppressed})
        return out


@dataclass
class StoredBodyFeature(Feature):
    """A body whose shape is kept inside the part's own file.

    What Save Copy As Part makes of each component of an assembly: the
    shape exactly as it was, no link back to where it came from, so the
    one file opens anywhere.  It has no parameters; it is a body to build
    on, as an imported one is.
    """

    type_name: str = "stored_body"
    icon: str = "import"
    name: str = "Stored Body"
    key: str = ""
    # where it sits: the 3 by 4 matrix of a placement, row by row; empty
    # where it is stored where it sits.  A part placed many times in the
    # assembly it came from is stored once and placed many times.
    transform: List[float] = field(default_factory=list)
    _cache: Optional[TopoDS_Shape] = None

    def build(self, ctx: BuildContext) -> None:
        if self._cache is None:
            data = ctx.stored.get(self.key)
            if not data and ctx.path:
                try:
                    from . import fileformat
                    blobs = fileformat.read(ctx.path).blobs
                    data = blobs.get(self.key + ".bbrep")
                    if data:
                        ctx.stored[self.key] = data
                except Exception:                       # noqa: BLE001
                    data = None
            if not data:
                raise FeatureError("%s: its geometry is not in the file"
                                   % self.name)
            shape = read_brep_bytes(data)
            if len(self.transform) == 12:
                from OCP.TopLoc import TopLoc_Location
                from OCP.gp import gp_Trsf
                m = self.transform
                trsf = gp_Trsf()
                trsf.SetValues(m[0], m[1], m[2], m[3], m[4], m[5], m[6],
                               m[7], m[8], m[9], m[10], m[11])
                shape = shape.Moved(TopLoc_Location(trsf))
            self._cache = shape
        ctx.apply(self._cache, NEW_BODY, self.id, name=self.name)

    def summary(self) -> str:
        return "%s: a body kept in this file" % self.name

    def field_dict(self) -> Dict[str, Any]:
        out: Dict[str, Any] = {"key": self.key}
        if self.transform:
            out["transform"] = [round(float(v), 12) for v in self.transform]
        return out

    def load_fields(self, data: Dict[str, Any]) -> None:
        self.key = str(data.get("key", ""))
        self.transform = [float(v) for v in data.get("transform") or []]


_ZIPPED = b"ICZ1"


def brep_bytes(shape: TopoDS_Shape) -> bytes:
    """A shape as the bytes of a binary BREP file."""
    import os
    import tempfile
    from OCP.BinTools import BinTools
    handle, path = tempfile.mkstemp(suffix=".bbrep")
    os.close(handle)
    try:
        BinTools.Write_s(shape, path)
        with open(path, "rb") as f:
            # compressed: a shape's binary BREP shrinks to about a quarter
            import zlib
            return _ZIPPED + zlib.compress(f.read(), 6)
    finally:
        try:
            os.remove(path)
        except OSError:
            pass


def read_brep_bytes(data: bytes) -> TopoDS_Shape:
    """The shape a binary BREP's bytes hold."""
    import os
    import tempfile
    from OCP.BinTools import BinTools
    from OCP.TopoDS import TopoDS_Shape as _Shape
    handle, path = tempfile.mkstemp(suffix=".bbrep")
    os.close(handle)
    try:
        if data[:len(_ZIPPED)] == _ZIPPED:
            import zlib
            data = zlib.decompress(data[len(_ZIPPED):])
        with open(path, "wb") as f:
            f.write(data)
        shape = _Shape()
        BinTools.Read_s(shape, path)
        if shape.IsNull():
            raise FeatureError("the stored geometry could not be read")
        return shape
    finally:
        try:
            os.remove(path)
        except OSError:
            pass


FEATURE_TYPES: Dict[str, type] = {
    cls.type_name: cls for cls in (
        SketchFeature, WorkPlaneFeature, WorkAxisFeature, WorkPointFeature,
        UCSFeature, ExtrudeFeature, RevolveFeature,
        SweepFeature, LoftFeature, HoleFeature, PrimitiveFeature,
        ShaftFeature, CoilFeature, ImportFeature, StoredBodyFeature,
        FilletFeature, ChamferFeature, ShellFeature,
        MirrorFeature, PatternFeature, MoveFeature, CodeFeature,
        SplitFeature, EmbossFeature, SheetFaceFeature, FlangeFeature,
        HemFeature, FoldFeature, ContourFlangeFeature, CornerSeamFeature,
        FrameMemberFeature, FrameEndsFeature, CombineFeature,
        PipeRunFeature, PipeFittingFeature, ThreadFeature,
        DirectEditFeature, DeleteBodyFeature, TeardropFeature,
        PlainThreadsFeature,
    )
}

# the 3D print features live in their own module, which builds on this one;
# when that module was imported first it is still loading here, and it
# registers its features itself at its end
import sys as _sys  # noqa: E402
_printing = _sys.modules.get(__package__ + ".printfeatures")
if _printing is None or hasattr(_printing, "PRINT_FEATURES"):
    from .printfeatures import PRINT_FEATURES  # noqa: E402
    FEATURE_TYPES.update({cls.type_name: cls for cls in PRINT_FEATURES})

_bends = _sys.modules.get(__package__ + ".bendpart")
if _bends is None or hasattr(_bends, "BEND_FEATURES"):
    from .bendpart import BEND_FEATURES  # noqa: E402
    FEATURE_TYPES.update({cls.type_name: cls for cls in BEND_FEATURES})

_quilts = _sys.modules.get(__package__ + ".surfacefeatures")
if _quilts is None or hasattr(_quilts, "SURFACE_FEATURES"):
    from .surfacefeatures import SURFACE_FEATURES  # noqa: E402
    FEATURE_TYPES.update({cls.type_name: cls for cls in SURFACE_FEATURES})

_space = _sys.modules.get(__package__ + ".sketch3d")
if _space is None or hasattr(_space, "CURVE_FEATURES"):
    from .sketch3d import CURVE_FEATURES  # noqa: E402
    FEATURE_TYPES.update({cls.type_name: cls for cls in CURVE_FEATURES})

_mold = _sys.modules.get(__package__ + ".mold")
if _mold is None or hasattr(_mold, "MOLD_FEATURES"):
    from .mold import MOLD_FEATURES  # noqa: E402
    FEATURE_TYPES.update({cls.type_name: cls for cls in MOLD_FEATURES})

_derive = _sys.modules.get(__package__ + ".derive")
if _derive is None or hasattr(_derive, "DERIVE_FEATURES"):
    from .derive import DERIVE_FEATURES  # noqa: E402
    FEATURE_TYPES.update({cls.type_name: cls for cls in DERIVE_FEATURES})
_facedraft = _sys.modules.get(__package__ + ".facedraft")
if _facedraft is None or hasattr(_facedraft, "DRAFT_FEATURES"):
    from .facedraft import DRAFT_FEATURES  # noqa: E402
    FEATURE_TYPES.update({cls.type_name: cls for cls in DRAFT_FEATURES})
_convert = _sys.modules.get(__package__ + ".meshconvert")
if _convert is None or hasattr(_convert, "CONVERT_FEATURES"):
    from .meshconvert import CONVERT_FEATURES  # noqa: E402
    FEATURE_TYPES.update({cls.type_name: cls for cls in CONVERT_FEATURES})
