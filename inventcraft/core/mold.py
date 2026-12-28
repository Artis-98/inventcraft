"""Core and cavity: the two halves of a mould about a part.

The part's faces are told apart by the way they open.  What looks up, the
way the cavity lifts off, is the cavity's; what looks down is the core's.
An upright wall goes with what it leads up to.  Where the two meet is the
parting line: the biggest loop of it lies round the outside, and any other
is a hole right through the part, which is closed there.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any, Dict, List, Sequence, Tuple

from OCP.BRepAdaptor import BRepAdaptor_Surface
from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace
from OCP.GeomAbs import GeomAbs_SurfaceType as Kind
from OCP.gp import gp_Ax3, gp_Dir, gp_Pln, gp_Pnt, gp_Trsf
from OCP.TopLoc import TopLoc_Location
from OCP.TopoDS import TopoDS

from . import kernel
from .features import (Body, BuildContext, Feature, FeatureError,
                       plane_from_face)
from .kernel import KernelError
from .naming import RefSet

# the sine of an angle too small to tell from upright
UPRIGHT = 1e-4
LEVEL = 1e-4        # how far off flat a parting line may be, in mm

SLIDE = ("a hole through the side of the part cannot be closed: it needs a "
         "slide, which this does not make")

UP, DOWN, WALL = "up", "down", "wall"


def _looks(face, n: int = 7) -> List[float]:
    """How much a face looks up, from -1 to 1, at points all over it."""
    from OCP.BRep import BRep_Tool
    from OCP.BRepLProp import BRepLProp_SLProps
    from OCP.BRepTools import BRepTools
    from OCP.BRepTopAdaptor import BRepTopAdaptor_FClass2d
    from OCP.gp import gp_Pnt2d
    from OCP.TopAbs import TopAbs_IN, TopAbs_REVERSED
    face = TopoDS.Face_s(face)
    surface = BRepAdaptor_Surface(face)
    sign = -1.0 if face.Orientation() == TopAbs_REVERSED else 1.0
    u0, u1, v0, v1 = BRepTools.UVBounds_s(face)
    inside = BRepTopAdaptor_FClass2d(face, BRep_Tool.Tolerance_s(face))
    out: List[float] = []
    # a thin or crooked face may need a finer look to be met at all
    for count in (n, 3 * n, 9 * n):
        for i in range(count):
            for j in range(count):
                # off the middle, so a seam or a pole is not what is read
                u = u0 + (u1 - u0) * (i + 0.47) / count
                v = v0 + (v1 - v0) * (j + 0.47) / count
                if inside.Perform(gp_Pnt2d(u, v)) != TopAbs_IN:
                    continue
                at = BRepLProp_SLProps(surface, u, v, 1, 1e-9)
                if at.IsNormalDefined():
                    out.append(sign * at.Normal().Z())
        if out:
            break
    return out


def _side(looks: Sequence[float]) -> str:
    """UP, DOWN, WALL, or "" for a face that looks both ways."""
    up = any(z > UPRIGHT for z in looks)
    down = any(z < -UPRIGHT for z in looks)
    return "" if up and down else UP if up else DOWN if down else WALL


def _turns_over(face):
    """(point, normal) of the plane that cuts a round face where it stops
    looking up and starts looking down, or None when that is no plane."""
    surface = BRepAdaptor_Surface(TopoDS.Face_s(face))
    kind = surface.GetType()
    if kind == Kind.GeomAbs_Sphere:
        c = surface.Sphere().Location()
        return (c.X(), c.Y(), c.Z()), (0.0, 0.0, 1.0)
    if kind == Kind.GeomAbs_Torus:
        axis = surface.Torus().Axis()
        if abs(axis.Direction().Z()) > 1.0 - 1e-9:
            c = axis.Location()
            return (c.X(), c.Y(), c.Z()), (0.0, 0.0, 1.0)
    if kind == Kind.GeomAbs_Cylinder:
        axis = surface.Cylinder().Axis()
        c, a = axis.Location(), axis.Direction()
        # what of straight up is square to the axis
        n = (-a.Z() * a.X(), -a.Z() * a.Y(), 1.0 - a.Z() * a.Z())
        size = math.sqrt(sum(x * x for x in n))
        if size > 1e-9:
            return (c.X(), c.Y(), c.Z()), tuple(x / size for x in n)
    return None


def _heights(shape) -> Tuple[float, float]:
    # as it is, not as loose as the triangles it was last drawn with
    box = kernel.exact_bounding_box(shape)
    return box[2], box[5]


class _Meets:
    """Which faces of a part meet at each of its edges."""

    def __init__(self, part) -> None:
        from OCP.TopAbs import TopAbs_EDGE, TopAbs_FACE
        from OCP.TopExp import TopExp
        from OCP.TopTools import (TopTools_IndexedDataMapOfShapeListOfShape,
                                  TopTools_IndexedMapOfShape)
        self.faces = kernel.faces(part)
        order = TopTools_IndexedMapOfShape()
        for face in self.faces:
            order.Add(face)
        by_edge = TopTools_IndexedDataMapOfShapeListOfShape()
        TopExp.MapShapesAndAncestors_s(part, TopAbs_EDGE, TopAbs_FACE,
                                       by_edge)
        # (edge, the numbers of its faces)
        self.edges = [(by_edge.FindKey(i), sorted(
            {order.FindIndex(f) - 1 for f in by_edge.FindFromIndex(i)}))
            for i in range(1, by_edge.Extent() + 1)]


def _turned_over(part):
    """The part with the faces that look both ways cut where they turn."""
    for _ in range(len(kernel.faces(part)) + 1):
        for face in kernel.faces(part):
            if _side(_looks(face)):
                continue
            turn = _turns_over(face)
            cut, lines = (part, 0) if turn is None else kernel.split_faces(
                part, [face], *turn)
            if not lines:
                raise KernelError(
                    "a curved face looks both ways, and where it turns over "
                    "could not be found; split it there, or pick a parting "
                    "surface")
            part = cut
            break
        else:
            break
    return part


def told_apart(part, height=None):
    """(the part, which of its faces meet, UP or DOWN for each).

    With a ``height`` the upright walls are cut there too, and what of one
    is below goes with what it stands on: how a wall between two edges of
    an outline that steps is shared out."""
    if height is not None:
        across = [f for f in kernel.faces(part)
                  if _heights(f)[0] < height - 1e-3
                  and _heights(f)[1] > height + 1e-3
                  and _side(_looks(f)) == WALL]
        if across:
            part = kernel.split_faces(part, across, (0.0, 0.0, height),
                                      (0.0, 0.0, 1.0))[0]
    meets = _Meets(part)
    sides = [_side(_looks(f)) for f in meets.faces]
    # an upright wall is the core's when it leads up to something that looks
    # down, as the inside of a cup does, and the cavity's otherwise
    above: Dict[int, List[int]] = {}
    tops = {i: _heights(f)[1] for i, f in enumerate(meets.faces)
            if sides[i] == WALL}
    for edge, near in meets.edges:
        low = None
        for i in near:
            if i not in tops:
                continue
            low = _heights(edge)[0] if low is None else low
            if low > tops[i] - 1e-4 or (
                    height is not None and tops[i] < height + 1e-3):
                above.setdefault(i, []).extend(j for j in near if j != i)
    changed = True
    while changed:
        changed = False
        for i, near in above.items():
            if sides[i] == WALL and any(sides[j] == DOWN for j in near):
                sides[i] = DOWN
                changed = True
    return part, meets, [DOWN if s == DOWN else UP for s in sides]


def parting_loops(meets, sides) -> List[Any]:
    """The closed lines between the cavity's faces and the core's, the one
    round the outside first."""
    from OCP.ShapeAnalysis import ShapeAnalysis_FreeBounds
    from OCP.TopTools import TopTools_HSequenceOfShape
    between = TopTools_HSequenceOfShape()
    for edge, near in meets.edges:
        if len({sides[i] for i in near}) == 2:
            between.Append(edge)
    if not between.Length():
        raise KernelError("the part has no parting line that way")
    wires = TopTools_HSequenceOfShape()
    ShapeAnalysis_FreeBounds.ConnectEdgesToWires_s(between, 1e-4, False,
                                                   wires)
    loops = [TopoDS.Wire_s(wires.Value(i + 1))
             for i in range(wires.Length())]
    if not all(w.Closed() for w in loops):
        raise KernelError("the parting line does not close on itself")

    def reach(wire):
        b = kernel.exact_bounding_box(wire)
        return math.hypot(b[3] - b[0], b[4] - b[1])
    return sorted(loops, key=reach, reverse=True)


def _lies(wire) -> float:
    """How level a loop lies: 1 for one flat on the ground, 0 for one
    standing up, by the area it goes round."""
    from OCP.BRepAdaptor import BRepAdaptor_CompCurve
    curve = BRepAdaptor_CompCurve(wire)
    a, b = curve.FirstParameter(), curve.LastParameter()
    points = [curve.Value(a + (b - a) * i / 96.0) for i in range(96)]
    area = [0.0, 0.0, 0.0]
    for p, q in zip(points, points[1:] + points[:1]):
        area[0] += p.Y() * q.Z() - p.Z() * q.Y()
        area[1] += p.Z() * q.X() - p.X() * q.Z()
        area[2] += p.X() * q.Y() - p.Y() * q.X()
    size = math.sqrt(sum(x * x for x in area))
    return abs(area[2]) / size if size > 1e-12 else 1.0


def _see_through(part, face) -> bool:
    """Whether some of a face across a hole has nothing of the part straight
    above or below it: what is under a ceiling is no hole to close."""
    from OCP.gp import gp_Lin
    from OCP.IntCurvesFace import IntCurvesFace_ShapeIntersector
    from OCP.TopAbs import TopAbs_IN
    from OCP.BRepTopAdaptor import BRepTopAdaptor_FClass2d
    from OCP.BRepTools import BRepTools
    from OCP.gp import gp_Pnt2d
    meets = IntCurvesFace_ShapeIntersector()
    meets.Load(part, 1e-6)
    n = 7
    for one in kernel.faces(face):
        one = TopoDS.Face_s(one)
        surface = BRepAdaptor_Surface(one)
        u0, u1, v0, v1 = BRepTools.UVBounds_s(one)
        inside = BRepTopAdaptor_FClass2d(one, 1e-7)
        for i in range(n):
            for j in range(n):
                u = u0 + (u1 - u0) * (i + 0.47) / n
                v = v0 + (v1 - v0) * (j + 0.47) / n
                if inside.Perform(gp_Pnt2d(u, v)) != TopAbs_IN:
                    continue
                meets.Perform(gp_Lin(surface.Value(u, v), gp_Dir(0, 0, 1)),
                              -math.inf, math.inf)
                if meets.IsDone() and not meets.NbPnt():
                    return True
    return False


def _handles(shape) -> int:
    """How many times a solid is gone right through, or goes round
    something: 0 for a ball, 1 for a ring."""
    from OCP.BRep import BRep_Tool
    from OCP.TopAbs import (TopAbs_EDGE, TopAbs_SHELL, TopAbs_VERTEX,
                            TopAbs_WIRE)
    from OCP.TopExp import TopExp
    from OCP.TopTools import TopTools_IndexedMapOfShape

    def of(what, kind):
        found = TopTools_IndexedMapOfShape()
        TopExp.MapShapes_s(what, kind, found)
        return [found.FindKey(i + 1) for i in range(found.Extent())]
    count = 0
    for shell in of(shape, TopAbs_SHELL):
        edges = [e for e in of(shell, TopAbs_EDGE)
                 if not BRep_Tool.Degenerated_s(TopoDS.Edge_s(e))]
        # Euler: a face with a hole in it counts one less for each
        turns = len(of(shell, TopAbs_VERTEX)) - len(edges) + sum(
            2 - len(of(f, TopAbs_WIRE)) for f in kernel.faces(shell))
        count += (2 - turns) // 2
    return count


def _closed_off(wire, part):
    """A face across a hole, bounded by its loop, or None for a loop that
    goes round no hole along the way out: a hole or a hollow in the side."""
    if _lies(wire) < 0.5:       # through the side, a leaning one too
        return None
    try:
        face = _across(wire)
    except KernelError:
        raise
    except Exception:           # the corners of a square one, back to back
        return None
    return face if _see_through(part, face) else None


def _across(wire):
    low, high = _heights(wire)
    if high - low <= LEVEL:
        plane = gp_Pln(gp_Pnt(0, 0, (low + high) / 2.0), gp_Dir(0, 0, 1))
        made = BRepBuilderAPI_MakeFace(plane, wire, True)
        if made.IsDone():
            return made.Face()
    made = BRepBuilderAPI_MakeFace(wire, True)      # flat, but leaning
    if made.IsDone():
        return made.Face()
    from OCP.BRepOffsetAPI import BRepOffsetAPI_MakeFilling
    from OCP.GeomAbs import GeomAbs_C0
    filling = BRepOffsetAPI_MakeFilling()
    for edge in kernel.edges(wire):
        filling.Add(TopoDS.Edge_s(edge), GeomAbs_C0)
    filling.Build()
    if not filling.IsDone():
        raise KernelError("a hole through the part could not be closed")
    return filling.Shape()


def _round_outside(wire, box):
    """The flat face from the outer parting line out past the block."""
    from OCP.ShapeFix import ShapeFix_Face
    low, high = _heights(wire)
    if high - low > LEVEL:
        raise KernelError("the parting line is not flat: it goes from %.2f "
                          "to %.2f mm. Pick a parting surface that follows "
                          "it" % (low, high))
    plane = gp_Pln(gp_Pnt(0, 0, (low + high) / 2.0), gp_Dir(0, 0, 1))
    out = 1.0 + max(box[3] - box[0], box[4] - box[1])
    made = BRepBuilderAPI_MakeFace(plane, box[0] - out, box[3] + out,
                                   box[1] - out, box[4] + out)
    made.Add(wire)
    fix = ShapeFix_Face(made.Face())
    fix.FixOrientation()
    return fix.Face()


def _parted(part):
    """(the part, its parting loops) as flat round the outside as they can
    be."""
    part = _turned_over(part)
    cut, meets, sides = told_apart(part)
    loops = parting_loops(meets, sides)
    low, high = _heights(loops[0])
    if high - low <= LEVEL:
        return cut, loops
    # it steps: at each height it runs level, longest first
    level: Dict[float, float] = {}
    for edge in kernel.edges(loops[0]):
        a, b = _heights(edge)
        if b - a <= LEVEL:
            size = kernel.exact_bounding_box(edge)
            level[round(a, 4)] = level.get(round(a, 4), 0.0) + math.hypot(
                size[3] - size[0], size[4] - size[1])
    for height in sorted(level, key=lambda h: -level[h]):
        other, meets, sides = told_apart(part, height)
        try:
            found = parting_loops(meets, sides)
        except KernelError:
            continue
        a, b = _heights(found[0])
        if b - a <= LEVEL:
            return other, found
    return cut, loops


@dataclass
class Halves:
    core: Any = None
    cavity: Any = None
    loops: List[Any] = field(default_factory=list)  # the parting line first
    holes: int = 0          # closed off
    locked: int = 0         # faces that stop it opening
    upright: int = 0        # faces of the part with no draft
    height: float = 0.0     # of a parting line that was found


def halves(part, side: float, above: float, below: float,
           surface=None) -> Halves:
    """The core and the cavity about a part that opens along Z."""
    made = Halves()
    box = kernel.exact_bounding_box(part)
    x0, y0, z0 = box[0] - side, box[1] - side, box[2] - below
    x1, y1, z1 = box[3] + side, box[4] + side, box[5] + above
    try:
        part, made.loops = _parted(part)
    except KernelError:
        if surface is None:
            raise
    made.upright = sum(
        1 for f in kernel.faces(part) if _side(_looks(f)) == WALL)
    tools, closed = [], made.loops[:1]
    for loop in made.loops[1:]:
        face = _closed_off(loop, part)
        if face is not None:
            tools.append(face)
            closed.append(loop)
    sideways = len(closed) < len(made.loops)
    made.loops = closed
    made.holes = len(tools)
    found = surface is None
    if found:
        made.height = _heights(made.loops[0])[0]
        surface = _round_outside(made.loops[0], (x0, y0, z0, x1, y1, z1))
    block = kernel.translate(kernel.box(x1 - x0, y1 - y0, z1 - z0),
                             (x0, y0, z0))
    hollow = kernel.boolean(block, part, "cut")
    core: List[Any] = []
    cavity: List[Any] = []
    for piece in kernel.split_pieces(hollow, [surface, *tools]):
        low, high = _heights(piece)
        base, top = low < z0 + 1e-4, high > z1 - 1e-4
        if base and top:
            if found or sideways:
                raise KernelError(SLIDE)
            raise KernelError("the core and the cavity did not come apart: "
                              "the parting surface has to reach past the "
                              "block, and every hole through the part has to "
                              "close")
        ups = downs = 0
        for face in kernel.faces(piece):
            f0, f1 = _heights(face)
            if f1 < z0 + 1e-4 or f0 > z1 - 1e-4:
                continue                    # the back of the block
            looks = _looks(face)
            ups += any(z > UPRIGHT for z in looks)
            downs += any(z < -UPRIGHT for z in looks)
        # one that reaches neither back goes with the half it opens with
        to_core = base or (not top and ups >= downs)
        (core if to_core else cavity).append(piece)
        made.locked += downs if to_core else ups
    if not core or not cavity:
        raise KernelError("the parting surface does not cross the block")
    # a half that opens has nothing under it, so it goes round nothing: one
    # that does runs through a hole in the side
    if any(_handles(p) for p in core + cavity):
        raise KernelError(SLIDE)
    whole = kernel.volume(hollow)
    if abs(sum(map(kernel.volume, core + cavity)) - whole) > 1e-6 * whole:
        raise KernelError(SLIDE)
    made.core, made.cavity = (
        p[0] if len(p) == 1 else kernel.unify(kernel.fuse_all(p))
        for p in (core, cavity))
    return made


@dataclass
class CoreCavityFeature(Feature):
    """A mould's core and cavity, made about a solid of the part."""

    type_name: str = "core_cavity"
    icon: str = "core_cavity"
    name: str = "Core/Cavity"
    # the cavity lifts off the way this plane faces
    plane: str = "XY"
    plane_ref: RefSet = field(default_factory=RefSet)
    flip: bool = False
    # what they part along: "" for the part's own parting line, a plane or
    # a surface by name
    parting: str = ""
    shrinkage: str = "0"        # percent the plastic shrinks as it cools
    side: str = "20"            # the block, past the part
    above: str = "20"
    below: str = "20"
    opening: str = "0"          # how far each half is drawn moved away
    keep: bool = True           # the moulded part, left between them
    _made: Any = None           # what the window tells and lights

    def _pull(self, ctx: BuildContext):
        """(the way out, a direction square to it)."""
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
        return [s * c for c in plane.normal], plane.xdir

    def _part(self, ctx: BuildContext) -> Body:
        if self.solids:
            found = [b for b in ctx.live if b.name in self.solids]
            if len(found) != 1:
                raise FeatureError("%s: pick one solid, the part to mould"
                                   % self.name)
            return found[0]
        return ctx.require_body(self.name)

    def _surface(self, ctx: BuildContext, around):
        if not self.parting:
            return None
        held = ctx.quilt(self.parting)
        if held is not None and held.valid:
            return held.shape
        plane = ctx.planes.get(self.parting)
        if plane is None:
            raise FeatureError("%s: the parting surface %s is gone"
                               % (self.name, self.parting))
        return kernel.plane_face(around, plane.origin, plane.normal)

    def _length(self, ctx, said: str, what: str, least: float) -> float:
        value = ctx.evaluate(said, "%s %s" % (self.name, what))
        if value < least:
            raise FeatureError("%s: the block has to be bigger than the part"
                               % self.name)
        return value

    def build(self, ctx: BuildContext) -> None:
        self._made = None
        ctx.require_shape(self.name)
        pull, across = self._pull(ctx)
        body = self._part(ctx)
        grown = ctx.evaluate(self.shrinkage or "0",
                             "%s shrinkage" % self.name)
        if not -50.0 < grown < 100.0:
            raise FeatureError("%s: the shrinkage is in percent, between "
                               "-50 and 100" % self.name)
        side, above, below = (
            self._length(ctx, said, what, 0.01) for said, what in (
                (self.side, "sides"), (self.above, "above"),
                (self.below, "below")))
        opening = ctx.evaluate(self.opening or "0", "%s opening" % self.name)
        if opening < 0:
            raise FeatureError("%s: the opening cannot be negative" % self.name)
        part = body.shape
        if abs(grown) > 1e-12:
            part = kernel.scale(part, 1.0 + grown / 100.0, (0.0, 0.0, 0.0))
        # worked out standing up: the way out is Z
        turn = gp_Trsf()
        turn.SetTransformation(gp_Ax3(gp_Pnt(0, 0, 0), gp_Dir(*pull),
                                      gp_Dir(*across)))
        there, back = TopLoc_Location(turn), TopLoc_Location(turn.Inverted())
        try:
            size = 2.0 * max(side, above, below)
            box = kernel.exact_bounding_box(part)
            around = kernel.translate(kernel.box(*(
                box[i + 3] - box[i] + 2.0 * size for i in range(3))),
                [box[i] - size for i in range(3)])
            surface = self._surface(ctx, around)
            made = halves(part.Moved(there), side, above, below,
                          None if surface is None else surface.Moved(there))
        except KernelError as exc:
            raise FeatureError("%s: %s" % (self.name, exc)) from exc
        core, cavity = made.core.Moved(back), made.cavity.Moved(back)
        if opening:
            core = kernel.translate(core, [-opening * c for c in pull])
            cavity = kernel.translate(cavity, [opening * c for c in pull])
        made.core, made.cavity = core, cavity
        made.loops = [w.Moved(back) for w in made.loops]
        self._made = made
        if made.locked:
            ctx.log.append("%s: %d face(s) stop the mould opening"
                           % (self.name, made.locked))
        if self.keep:
            body.shape = part
        else:
            ctx.bodies.remove(body)
        taken = {b.name for b in ctx.bodies}
        for word, shape in (("Core", core), ("Cavity", cavity)):
            name, n = word, 1
            while name in taken:
                n += 1
                name = "%s%d" % (word, n)
            taken.add(name)
            ctx.bodies.append(Body(name, shape))

    def summary(self) -> str:
        made = self._made
        if made is None:
            return "%s: %s" % (self.name, self.parting or "parting line")
        said = ["%d hole(s) closed" % made.holes] if made.holes else []
        if made.locked:
            said.append("%d face(s) stop it opening" % made.locked)
        if made.upright:
            said.append("%d face(s) with no draft" % made.upright)
        return "%s: %s" % (self.name, ", ".join(said) or "it opens")

    def field_dict(self) -> Dict[str, Any]:
        return {"plane": self.plane, "plane_ref": self.plane_ref.to_list(),
                "flip": self.flip, "parting": self.parting,
                "shrinkage": self.shrinkage,
                "side": self.side, "above": self.above, "below": self.below,
                "opening": self.opening, "keep": self.keep}

    def load_fields(self, data: Dict[str, Any]) -> None:
        self.plane = str(data.get("plane", "XY"))
        self.plane_ref = RefSet.from_list(data.get("plane_ref", []))
        self.flip = bool(data.get("flip", False))
        self.parting = str(data.get("parting") or "")
        self.shrinkage = str(data.get("shrinkage", "0"))
        self.side = str(data.get("side", "20"))
        self.above = str(data.get("above", "20"))
        self.below = str(data.get("below", "20"))
        self.opening = str(data.get("opening", "0"))
        self.keep = bool(data.get("keep", True))


MOLD_FEATURES: Sequence[type] = (CoreCavityFeature,)


def _register() -> None:
    # features skips its import when mold is already being initialised.
    from . import features
    for cls in MOLD_FEATURES:
        features.FEATURE_TYPES.setdefault(cls.type_name, cls)


_register()
