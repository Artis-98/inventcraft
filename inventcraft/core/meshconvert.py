"""Convert Mesh: the round holes and posts of a faceted body made round.

A body read from an STL, OBJ or 3MF has a hole as a ring of narrow flat
facets.  Where such a ring stands square between two flat faces, and its
corners lie evenly on a circle at both ends, the facets are taken out, the
two flat faces get true circles, and one cylinder is put between.

Anything doubtful keeps its facets: a ring of fewer than 12 corners, which
may well be meant, one that is not even, a wall that leans, is cut open or
crosses another, a cone, a rounded edge.  Everything else of the body stays
exactly as it is.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence, Tuple

from . import kernel
from .features import BuildContext, Feature, FeatureError

LEAST = 12              # corners of a ring that is taken for a circle


@dataclass
class Round:
    """One hole or post found: from the middle of one end to the other."""
    start: Tuple[float, float, float]
    end: Tuple[float, float, float]
    radius: float
    corners: int
    hole: bool
    # what the body gains by it, below nothing for a hole
    gains: float = 0.0
    walls: List[int] = field(default_factory=list)
    # the two ends: (face, which of its loops, which way the loop runs)
    ends: List[Tuple[int, int, bool]] = field(default_factory=list)


def _sub(a, b):
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def _dot(a, b):
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _cross(a, b):
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2],
            a[0] * b[1] - a[1] * b[0])


class _Body:
    """A solid's flat faces with their loops as numbers: which corners, and
    which face lies on the other side of each edge."""

    def __init__(self, solid) -> None:
        from OCP.BRepAdaptor import BRepAdaptor_Surface
        from OCP.BRepTools import BRepTools_WireExplorer
        from OCP.GeomAbs import GeomAbs_Plane
        from OCP.TopAbs import (TopAbs_EDGE, TopAbs_FACE, TopAbs_REVERSED,
                                TopAbs_VERTEX, TopAbs_WIRE)
        from OCP.TopExp import TopExp
        from OCP.TopoDS import TopoDS
        from OCP.TopTools import TopTools_IndexedMapOfShape

        points, edges = TopTools_IndexedMapOfShape(), \
            TopTools_IndexedMapOfShape()
        TopExp.MapShapes_s(solid, TopAbs_VERTEX, points)
        TopExp.MapShapes_s(solid, TopAbs_EDGE, edges)
        self.points = [kernel.vertex_point(points.FindKey(i + 1))
                       for i in range(points.Extent())]
        self.faces = [TopoDS.Face_s(f)
                      for f in kernel.explore(solid, TopAbs_FACE)]
        self.normals: List[Optional[Tuple[float, float, float]]] = []
        self.wires: List[List[Any]] = []
        # by face, by loop: [(corner, edge)] in the order they run
        self.loops: List[List[List[Tuple[int, int]]]] = []
        self.beside: Dict[int, List[int]] = {}
        self._outlines: Dict[int, int] = {}
        for n, face in enumerate(self.faces):
            surface = BRepAdaptor_Surface(face)
            flat = surface.GetType() == GeomAbs_Plane
            normal = None
            if flat:
                d = surface.Plane().Axis().Direction()
                normal = (d.X(), d.Y(), d.Z())
                if not surface.Plane().Direct():
                    normal = tuple(-c for c in normal)
                if face.Orientation() == TopAbs_REVERSED:
                    normal = tuple(-c for c in normal)
            self.normals.append(normal)
            wires = kernel.explore(face, TopAbs_WIRE)
            loops = []
            for wire in wires:
                loop = []
                walk = BRepTools_WireExplorer(TopoDS.Wire_s(wire), face)
                while walk.More():
                    e = edges.FindIndex(walk.Current())
                    loop.append((points.FindIndex(walk.CurrentVertex()) - 1,
                                 e))
                    self.beside.setdefault(e, []).append(n)
                    walk.Next()
                loops.append(loop)
            self.wires.append(wires)
            self.loops.append(loops)

    def is_outline(self, face: int, k: int) -> bool:
        """Whether that loop is the outside of the face, not a hole in it.
        Asked once of each face: in one with a hundred holes it takes the
        kernel a while to say."""
        if face not in self._outlines:
            from OCP.BRepTools import BRepTools
            outer = BRepTools.OuterWire_s(self.faces[face])
            self._outlines[face] = next(
                (n for n, wire in enumerate(self.wires[face])
                 if outer.IsSame(wire)), -1)
        return self._outlines[face] == k

    def across(self, edge: int, face: int) -> int:
        """The face on the other side of an edge; -1 without just one."""
        held = self.beside.get(edge, ())
        if len(held) != 2 or held[0] == held[1]:
            return -1
        return held[0] if held[1] == face else held[1]


def _ring(body: _Body, loop, normal, tolerance: float, least: int = LEAST):
    """(middle, radius, whether it runs left round the normal, its area) of
    a loop whose corners lie evenly on a circle, else None."""
    if len(loop) < least:
        return None
    at = [body.points[i] for i, _e in loop]
    n = len(at)
    middle = tuple(sum(p[k] for p in at) / n for k in range(3))
    arms = [_sub(p, middle) for p in at]
    lengths = [math.sqrt(_dot(a, a)) for a in arms]
    radius = sum(lengths) / n
    if max(lengths) - min(lengths) > 2 * tolerance or radius <= tolerance:
        return None
    side = 2 * radius * math.sin(math.pi / n)
    turned = area = 0.0
    for i in range(n):
        a, b = arms[i], arms[(i + 1) % n]
        step = _sub(b, a)
        if abs(math.sqrt(_dot(step, step)) - side) > \
                2 * tolerance + 0.02 * side:
            return None
        out = _dot(_cross(a, b), normal)
        turned += math.atan2(out, _dot(a, b))
        area += out / 2.0
    if abs(abs(turned) - 2 * math.pi) > 1e-3:
        return None                     # round twice, or a star
    return middle, radius, turned > 0, abs(area)


def _far_side(body: _Body, face: int, loop):
    """The walls that stand on a loop, and where they end: (walls, the face
    there, which of its loops).  None unless each is a four sided facet and
    all of them end on one loop of one flat face."""
    walls, there, ends = [], -1, []
    for _corner, edge in loop:
        wall = body.across(edge, face)
        if wall < 0 or body.normals[wall] is None \
                or len(body.loops[wall]) != 1 \
                or len(body.loops[wall][0]) != 4 \
                or abs(_dot(body.normals[wall], body.normals[face])) > 1e-3:
            return None
        sides = [e for _c, e in body.loops[wall][0]]
        other = sides[(sides.index(edge) + 2) % 4]
        far = body.across(other, wall)
        if far < 0 or far == face or there not in (-1, far):
            return None
        there = far
        walls.append(wall)
        ends.append(other)
    if body.normals[there] is None or len(set(walls)) != len(walls):
        return None
    for k, held in enumerate(body.loops[there]):
        if len(held) == len(loop) and {e for _c, e in held} == set(ends):
            return walls, there, k
    return None


def _gap(point, a, b) -> float:
    """How far a point is from a straight edge."""
    along = _sub(b, a)
    t = _dot(_sub(point, a), along) / max(_dot(along, along), 1e-30)
    t = min(1.0, max(0.0, t))
    return math.dist(point, tuple(a[k] + along[k] * t for k in range(3)))


def _find(body: _Body, tolerance: float) -> List[Round]:
    out: List[Round] = []
    taken = set()
    for n, normal in enumerate(body.normals):
        if normal is None:
            continue
        for k, loop in enumerate(body.loops[n]):
            if (n, k) in taken:
                continue
            ring = _ring(body, loop, normal, tolerance)
            if ring is None:
                continue
            far = _far_side(body, n, loop)
            if far is None:
                continue
            walls, there, j = far
            above = body.normals[there]
            again = _ring(body, body.loops[there][j], above, tolerance)
            if again is None or abs(abs(_dot(normal, above)) - 1) > 1e-6 \
                    or abs(ring[1] - again[1]) > tolerance:
                continue
            axis = _sub(again[0], ring[0])
            tall = math.sqrt(_dot(axis, axis))
            if tall <= tolerance or abs(abs(_dot(axis, normal)) - tall) \
                    > 1e-6 * tall:
                continue                # it leans
            first = body.points[loop[0][0]], body.points[loop[1][0]]
            between = tuple((a + b) / 2 for a, b in zip(*first))
            hole = _dot(body.normals[walls[0]],
                        _sub(between, ring[0])) < 0
            radius = (ring[1] + again[1]) / 2.0
            area = (ring[3] + again[3]) / 2.0
            more = tall * (math.pi * radius ** 2 - area)
            taken |= {(n, k), (there, j)}
            out.append(Round(ring[0], again[0], radius, len(loop), hole,
                             -more if hole else more, walls,
                             [(n, k, ring[2]), (there, j, again[2])]))
    return [r for i, r in enumerate(out)
            if _room(body, r, out[:i] + out[i + 1:], tolerance)]


def _room(body: _Body, one: Round, others: Sequence[Round],
          tolerance: float) -> bool:
    """Whether its circle, which reaches out past the facets, stays clear
    of everything else on the two flat faces."""
    for (face, k, _way), middle in zip(one.ends, (one.start, one.end)):
        outline = body.is_outline(face, k)
        if outline:
            continue                    # a disc only grows
        rounds = {(f, j): (r, at) for r in others
                  for (f, j, _w), at in zip(r.ends, (r.start, r.end))}
        for j, loop in enumerate(body.loops[face]):
            if j == k:
                continue
            other = rounds.get((face, j))
            if other is not None and not body.is_outline(face, j):
                if math.dist(middle, other[1]) < one.radius \
                        + other[0].radius + tolerance:
                    return False
                continue
            at = [body.points[i] for i, _e in loop]
            if any(_gap(middle, a, b) < one.radius + tolerance
                   for a, b in zip(at, at[1:] + at[:1])):
                return False
    return True


def _rebuilt(body: _Body, rounds: Sequence[Round]):
    """The solid with those walls made round: every other face is the one
    it was, so nothing has to be sewn together again."""
    from OCP.BRep import BRep_Builder
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeCylinder
    from OCP.TopAbs import (TopAbs_EDGE, TopAbs_FORWARD, TopAbs_REVERSED)
    from OCP.TopoDS import TopoDS, TopoDS_Shell, TopoDS_Solid, TopoDS_Wire
    from OCP.gp import gp_Ax2

    make = BRep_Builder()
    gone = {w for r in rounds for w in r.walls}
    circles: Dict[Tuple[int, int], Any] = {}
    sides = []
    for r in rounds:
        axis = _sub(r.end, r.start)
        tall = math.sqrt(_dot(axis, axis))
        axis = tuple(c / tall for c in axis)
        side = BRepPrimAPI_MakeCylinder(
            gp_Ax2(kernel.pnt(r.start), kernel.direction(axis)),
            r.radius, tall).Cylinder().LateralFace()
        side = TopoDS.Face_s(side)
        # the seam down the side has two ends, a rim meets itself
        rims = [e for e in kernel.explore(side, TopAbs_EDGE)
                if len(kernel.vertices(e)) == 1]
        rims.sort(key=lambda e: _dot(_sub(_middle(e), r.start), axis))
        if len(rims) != 2:
            raise kernel.KernelError("a cylinder without two ends")
        for (face, k, left), rim in zip(r.ends, rims):
            # the way the ring ran: left round the outward normal, which is
            # along the axis or against it
            left = left == (_dot(body.normals[face], axis) > 0)
            circles[(face, k)] = rim.Oriented(
                TopAbs_FORWARD if left else TopAbs_REVERSED)
        side = side.Oriented(TopAbs_FORWARD)
        sides.append(side.Oriented(TopAbs_REVERSED) if r.hole else side)

    shell = TopoDS_Shell()
    make.MakeShell(shell)
    changed = {face for face, _k in circles}
    for n, face in enumerate(body.faces):
        if n in gone:
            continue
        if n in changed:
            plain = TopoDS.Face_s(face.Oriented(TopAbs_FORWARD))
            back = face.Orientation() == TopAbs_REVERSED
            new = TopoDS.Face_s(plain.EmptyCopied())
            for k, wire in enumerate(body.wires[n]):
                rim = circles.get((n, k))
                if rim is not None:
                    wire = TopoDS_Wire()
                    make.MakeWire(wire)
                    make.Add(wire, rim)
                    wire.Closed(True)
                # as they run in the face, whichever way that is turned
                make.Add(new, wire.Reversed() if back else wire)
            face = new.Oriented(face.Orientation())
        make.Add(shell, face)
    for side in sides:
        make.Add(shell, side)
    shell.Closed(True)
    solid = TopoDS_Solid()
    make.MakeSolid(solid)
    make.Add(solid, shell)
    return solid


def _middle(edge) -> Tuple[float, float, float]:
    from OCP.BRepAdaptor import BRepAdaptor_Curve
    from OCP.TopoDS import TopoDS
    p = BRepAdaptor_Curve(TopoDS.Edge_s(edge)).Circle().Location()
    return (p.X(), p.Y(), p.Z())


def _sound(solid, wanted: float) -> bool:
    """Closed, without a fault, and as big as it should be."""
    from OCP.BRep import BRep_Tool
    from OCP.BRepCheck import BRepCheck_Analyzer
    from OCP.TopAbs import TopAbs_SHELL
    if not all(BRep_Tool.IsClosed_s(s)
               for s in kernel.explore(solid, TopAbs_SHELL)) \
            or not BRepCheck_Analyzer(solid).IsValid():
        return False
    return abs(kernel.volume(solid) - wanted) <= 1e-6 * abs(wanted)


def _good(body: _Body, rounds: List[Round], volume: float):
    """(the solid, which are round in it): all of them, or, when that does
    not come out right, those of each half that do; None without any."""
    try:
        made = _rebuilt(body, rounds)
        if _sound(made, volume + sum(r.gains for r in rounds)):
            return made, rounds
    except Exception:                                   # noqa: BLE001
        pass
    if len(rounds) < 2:
        return None
    half = len(rounds) // 2
    kept = [r for part in (rounds[:half], rounds[half:])
            for r in (_good(body, part, volume) or (None, []))[1]]
    return _good(body, kept, volume) \
        if kept and len(kept) < len(rounds) else None


def _looks_round(body: _Body, tolerance: float) -> int:
    """How many loops of flat faces are rings, square walls or not."""
    return sum(1 for loops, normal in zip(body.loops, body.normals)
               if normal is not None for loop in loops
               if _ring(body, loop, normal, tolerance, 8) is not None)


def convert(solid, tolerance: float = 0.01) -> Tuple[Any, List[Round], int]:
    """The solid with its round holes and posts made round, which those
    are, and how many more rings it has that kept their facets."""
    from OCP.TopAbs import TopAbs_SHELL
    body = _Body(solid)
    rings = _looks_round(body, tolerance)
    # one that is hollow inside is left alone
    rounds = _find(body, tolerance) \
        if len(kernel.explore(solid, TopAbs_SHELL)) == 1 else []
    made = _good(body, rounds, kernel.volume(solid)) if rounds else None
    if made is None:
        return solid, [], rings
    return made[0], made[1], rings - 2 * len(made[1])


@dataclass
class ConvertMeshFeature(Feature):
    """Convert Mesh, a step of its own after the import: a version that
    does not know it says so, and shows the body with its facets."""

    type_name: str = "convert_mesh"
    icon: str = "convert_mesh"
    name: str = "Convert Mesh"
    # how far the corners of a ring may lie off their circle
    tolerance: str = "0.01"
    # what it did when it was last built, to say so; not kept
    done: Tuple[int, int, int] = (0, 0, 0)

    def build(self, ctx: BuildContext) -> None:
        from OCP.TopAbs import TopAbs_SOLID
        tolerance = ctx.evaluate(self.tolerance, "%s tolerance" % self.name)
        if tolerance <= 0:
            raise FeatureError("%s: the tolerance must be more than nothing"
                               % self.name)
        self.done = (0, 0, 0)
        held = [b for b in ctx.live
                if not self.solids or b.name in self.solids]
        holes = posts = left = seen = 0
        for one in held:
            solids = kernel.explore(one.shape, TopAbs_SOLID)
            seen += len(solids)
            made, changed = [], False
            for solid in solids:
                new, rounds, rest = convert(solid, tolerance)
                made.append(new)
                changed = changed or bool(rounds)
                holes += sum(r.hole for r in rounds)
                posts += sum(not r.hole for r in rounds)
                left += rest
            if changed:
                one.shape = made[0] if len(made) == 1 \
                    else kernel.compound(made)
                one.tags = None
        if not seen:
            raise FeatureError("%s: there is no solid to convert; import "
                               "the mesh as a solid first" % self.name)
        if not holes + posts:
            raise FeatureError("%s: no round hole or post was found that is "
                               "sure enough to convert" % self.name)
        self.done = (holes, posts, left)
        if left:
            ctx.log.append("%s: %d more round edge(s) kept their facets"
                           % (self.name, left))

    def summary(self) -> str:
        holes, posts, left = self.done
        if not holes + posts:
            return "%s: round holes and posts" % self.name
        return "%s: %d hole(s) and %d post(s) made round%s" % (
            self.name, holes, posts,
            ", %d round edge(s) kept their facets" % left if left else "")

    def field_dict(self) -> Dict[str, Any]:
        return {"tolerance": self.tolerance}

    def load_fields(self, data: Dict[str, Any]) -> None:
        self.tolerance = str(data.get("tolerance", "0.01"))


CONVERT_FEATURES = (ConvertMeshFeature,)


def _register() -> None:
    from . import features
    for cls in CONVERT_FEATURES:
        features.FEATURE_TYPES.setdefault(cls.type_name, cls)


_register()
