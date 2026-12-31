"""Convert Mesh: the round holes and posts of a faceted body made round.

A body read from an STL, OBJ or 3MF has a hole as a ring of narrow flat
facets.  Where such a ring stands square between two flat faces, and its
corners lie evenly on a circle at both ends, the facets are taken out, the
two flat faces get true circles, and one cylinder is put between. A bore
may also have a single conical entrance with a distinct circular shoulder.

Anything doubtful keeps its facets: a ring of fewer than 12 corners, which
may well be meant, one that is not even, a wall that leans, is cut open or
crosses another, a cone without a straight bore, a rounded edge.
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
    # A straight bore may open into one conical entrance.
    shoulder: float = 0.0
    opening: float = 0.0

    def radius_at(self, face):
        return self.opening if self.opening and face == self.ends[1][0] else self.radius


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

    def __init__(self, solid, precision=0.) -> None:
        self.precision = precision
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


def _band(body: _Body, face: int, loop):
    """The straight strip around a ring, and its opposite edges."""
    walls, ends = [], []
    for _corner, edge in loop:
        wall = body.across(edge, face)
        if wall < 0 or body.normals[wall] is None \
                or len(body.loops[wall]) != 1 \
                or len(body.loops[wall][0]) != 4 \
                or abs(_dot(body.normals[wall], body.normals[face])) > 1e-3:
            return None
        sides = [e for _c, e in body.loops[wall][0]]
        other = sides[(sides.index(edge) + 2) % 4]
        walls.append(wall)
        ends.append(other)
    if len(set(walls)) != len(walls) or len(set(ends)) != len(ends):
        return None
    return walls, ends


def _far_side(body, walls, ends):
    across = {body.across(e, w) for w, e in zip(walls, ends)}
    if len(across) != 1:
        return None
    there = across.pop()
    if there < 0 or body.normals[there] is None:
        return None
    for k, held in enumerate(body.loops[there]):
        if len(held) == len(ends) and {e for _c, e in held} == set(ends):
            return walls, there, k
    return None


def _entrance(body, face, k, ring, walls, edges, tolerance):
    """Accept only a complete coaxial strip between bore and larger mouth."""
    start, radius, left, _ = ring
    axis = tuple(-c for c in body.normals[face])
    eps = min(tolerance, 1e-4)

    def coordinates(i):
        delta = _sub(body.points[i], start)
        height = _dot(delta, axis)
        return height, math.sqrt(max(0, _dot(delta, delta) - height ** 2))

    # The far end of each bore facet must be on the same shoulder.
    tips = set()
    for wall, edge in zip(walls, edges):
        loop = body.loops[wall][0]
        j = next(j for j, (_, e) in enumerate(loop) if e == edge)
        tips.update((loop[j][0], loop[(j + 1) % 4][0]))
    if len(tips) != len(edges):
        return None
    shoulder = sum(coordinates(i)[0] for i in tips) / len(tips)
    if shoulder <= tolerance or any(abs(z - shoulder) > eps or abs(r - radius) > eps
                                    for z, r in map(coordinates, tips)):
        return None

    # Walk from the shoulder up the sloping facets. They may be triangles
    # with additional vertices between the two rims, even in our own STL.
    todo = [(w, e) for w, e in zip(walls, edges)]
    seen = set(walls)
    mouth, rim = None, set()
    while todo:
        prev, edge = todo.pop()
        n = body.across(edge, prev)
        if n < 0 or body.normals[n] is None:
            return None
        if n in seen:
            continue
        if _dot(body.normals[n], axis) > 1 - 1e-7:
            if mouth is not None and mouth != n:
                return None
            mouth = n
            rim.add(edge)
            continue
        if len(body.loops[n]) != 1 or not 0 < _dot(body.normals[n], axis) < 1:
            return None
        seen.add(n)
        todo.extend((n, e) for _, e in body.loops[n][0])
    if mouth is None:
        return None
    j = next((j for j, loop in enumerate(body.loops[mouth])
              if {e for _, e in loop} == rim), None)
    if j is None or body.is_outline(mouth, j):
        return None
    end = _ring(body, body.loops[mouth][j], body.normals[mouth], eps)
    if not end:
        return None
    centre, opening, way, area = end
    offset = _sub(centre, start)
    height = _dot(offset, axis)
    depth = height - shoulder
    if depth <= tolerance or opening <= radius + tolerance or \
            math.dist(offset, tuple(c * height for c in axis)) > eps:
        return None

    # Every vertex must follow the same cone. Integrate the actual faceted
    # void by signed tetrahedra, including the cap at the mouth.
    void = area * height / 3
    straight = set(walls)
    for n in sorted(seen):
        points = []
        for i, _ in body.loops[n][0]:
            z, r = coordinates(i)
            if n not in straight:
                expected = radius + (opening - radius) * (z - shoulder) / depth
                if not shoulder - eps <= z <= height + eps or abs(r - expected) > eps:
                    return None
            points.append(_sub(body.points[i], start))
        for a, b in zip(points[1:], points[2:]):
            void -= _dot(points[0], _cross(a, b)) / 6
    wanted = math.pi * (radius ** 2 * shoulder + depth / 3 *
                        (radius ** 2 + radius * opening + opening ** 2))
    return Round(start, centre, radius, len(edges), True, void - wanted,
                 sorted(seen), [(face, k, left), (mouth, j, way)], shoulder, opening)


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
            band = _band(body, n, loop)
            if not band:
                continue
            far = _far_side(body, *band)
            if not far and not body.is_outline(n, k):
                sink = _entrance(body, n, k, ring, *band, tolerance)
                if sink:
                    out.append(sink)
                    taken.update((f, j) for f, j, _ in sink.ends)
                continue
            if far is None:
                continue
            walls, there, j = far
            if there == n:
                continue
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
        radius = one.radius_at(face)
        rounds = {(f, j): (r, at) for r in others
                  for (f, j, _w), at in zip(r.ends, (r.start, r.end))}
        for j, loop in enumerate(body.loops[face]):
            if j == k:
                continue
            other = rounds.get((face, j))
            if other is not None and not body.is_outline(face, j):
                if math.dist(middle, other[1]) < radius \
                        + other[0].radius_at(face) + tolerance:
                    return False
                continue
            at = [body.points[i] for i, _e in loop]
            if any(_gap(middle, a, b) < radius + tolerance
                   for a, b in zip(at, at[1:] + at[:1])):
                return False
    return True


def _sink_faces(r, axis):
    """Revolve one connected profile so both faces share the shoulder."""
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakePolygon
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeRevol
    from OCP.gp import gp_Ax1, gp_Ax2

    direction = kernel.direction(axis)
    origin = kernel.pnt(r.start)
    radial = gp_Ax2(origin, direction).XDirection().Coord()
    profile = BRepBuilderAPI_MakePolygon()
    for centre, radius in ((r.start, r.radius),
                           (tuple(a + b * r.shoulder for a, b in zip(r.start, axis)),
                            r.radius), (r.end, r.opening)):
        profile.Add(kernel.pnt(tuple(a + b * radius for a, b in zip(centre, radial))))
    shell = BRepPrimAPI_MakeRevol(profile.Wire(), gp_Ax1(origin, direction),
                                 2 * math.pi).Shape()
    return kernel.faces(shell)


def _round_faces(r):
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeCylinder
    from OCP.TopoDS import TopoDS
    from OCP.gp import gp_Ax2

    delta = _sub(r.end, r.start)
    tall = math.sqrt(_dot(delta, delta))
    axis = tuple(c / tall for c in delta)
    if r.opening:
        return _sink_faces(r, axis)
    side = BRepPrimAPI_MakeCylinder(
        gp_Ax2(kernel.pnt(r.start), kernel.direction(axis)),
        r.radius, tall).Cylinder().LateralFace()
    return [TopoDS.Face_s(side)]


def _bounds(faces, precision):
    from OCP.Bnd import Bnd_Box
    from OCP.BRepBndLib import BRepBndLib

    box = Bnd_Box()
    for face in faces:
        BRepBndLib.Add_s(face, box, False)
    box.Enlarge(precision)
    return box.Get()  # Includes the OCC gap and mesh precision.


def _nearby(box, columns):
    """Indices of all boxes that touch or overlap, including tangencies."""
    import numpy as np

    x, y, z, u, v, w = columns
    return np.flatnonzero((x <= box[3]) & (u >= box[0]) &
                          (y <= box[4]) & (v >= box[1]) &
                          (z <= box[5]) & (w >= box[2]))


def _independent(body, rounds, sides):
    # Reject both participants before splitting a failed batch. Otherwise
    # either half can succeed alone while the union cuts through the web.
    import numpy as np

    boxes = np.array([_bounds(group, body.precision) for group in sides])
    bad = set()
    for i, box in enumerate(boxes):
        for j in _nearby(box, boxes[:i].T):
            if not _no_interference(kernel.compound(sides[i] + sides[j])):
                bad.update((i, j))
    # The original walls of a rejected round remain. If that blocks a
    # neighbour, reconsider its walls in turn. Only new surfaces can
    # introduce an intersection; never send the untouched mesh to OCC.
    nearby = []
    for i, r in enumerate(rounds):
        if i not in bad:
            nearby.append((i, {face for face, _, _ in r.ends}))
    if not nearby:
        return []
    walls = {face: i for i, r in enumerate(rounds) for face in r.walls}
    pending = []
    # Six contiguous columns, one mask per round. Avoid allocating the
    # full faces-by-rounds matrix for large perforated parts.
    columns = np.array([_bounds([face], body.precision)
                        for face in body.faces]).T.copy()
    for i, ends in nearby:
        for n in _nearby(boxes[i], columns):
            if n not in ends and walls.get(n) != i:
                pending.append((i, walls.get(n), body.faces[n]))
    while pending:
        deferred = []
        before = len(bad)
        for i, owner, face in pending:
            if i in bad:
                continue
            if owner is not None and owner not in bad:
                deferred.append((i, owner, face))
            elif not _no_interference(kernel.compound(sides[i] + [face])):
                bad.add(i)
        if len(bad) == before:
            break
        pending = deferred
    return [i for i in range(len(rounds)) if i not in bad]


def _rebuilt(body: _Body, rounds: Sequence[Round], groups):
    """The solid with those walls made round: every other face is the one
    it was, so nothing has to be sewn together again."""
    from OCP.BRep import BRep_Builder
    from OCP.TopAbs import (TopAbs_EDGE, TopAbs_FORWARD, TopAbs_REVERSED)
    from OCP.TopoDS import TopoDS, TopoDS_Shell, TopoDS_Solid, TopoDS_Wire

    make = BRep_Builder()
    gone = {w for r in rounds for w in r.walls}
    circles: Dict[Tuple[int, int], Any] = {}
    sides = []
    for r, faces in zip(rounds, groups):
        axis = _sub(r.end, r.start)
        # Exclude the shared shoulder between the bore and its entrance.
        rims = [e for side in faces for e in kernel.explore(side, TopAbs_EDGE)
                if len(kernel.vertices(e)) == 1]
        rims.sort(key=lambda e: _dot(_sub(_middle(e), r.start), axis))
        if r.opening and len(rims) == 4 and rims[1].IsSame(rims[2]):
            rims = [rims[0], rims[-1]]
        if len(rims) != 2:
            raise kernel.KernelError("a cylinder without two ends")
        for (face, k, left), rim in zip(r.ends, rims):
            # the way the ring ran: left round the outward normal, which is
            # along the axis or against it
            left = left == (_dot(body.normals[face], axis) > 0)
            circles[(face, k)] = rim.Oriented(
                TopAbs_FORWARD if left else TopAbs_REVERSED)
        sides.extend(side.Oriented(TopAbs_REVERSED if r.hole else TopAbs_FORWARD)
                     for side in faces)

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


def _no_interference(solid) -> bool:
    # Closed shells and signed volume alone cannot exclude intersections
    # between opposite blind holes or a new cylinder and an old wall.
    from OCP.BOPAlgo import BOPAlgo_CheckerSI
    from OCP.TopTools import TopTools_ListOfShape
    args = TopTools_ListOfShape()
    args.Append(solid)
    checker = BOPAlgo_CheckerSI()
    checker.SetArguments(args)
    checker.Perform()
    return (not checker.HasErrors() and not checker.HasWarnings()
            and checker.DS().Interferences().Extent() == 0)


def _good(body: _Body, rounds: List[Round], volume: float):
    """(the solid, which are round in it): all of them, or, when that does
    not come out right, those of each half that do; None without any."""
    try:
        groups = [_round_faces(r) for r in rounds]
        keep = _independent(body, rounds, groups)
        if not keep:
            return None
        rounds = [rounds[i] for i in keep]
        made = _rebuilt(body, rounds, [groups[i] for i in keep])
        if body.precision:
            from OCP.ShapeFix import ShapeFix_ShapeTolerance
            ShapeFix_ShapeTolerance().LimitTolerance(made, body.precision, 0.)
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


def _large_faces_first(solid):
    """Reorder a private copy without changing any face or orientation."""
    from OCP.BRep import BRep_Builder, BRep_Tool
    from OCP.TopoDS import TopoDS_Shell, TopoDS_Solid

    builder = BRep_Builder()
    shell = TopoDS_Shell()
    builder.MakeShell(shell)
    for face in sorted(kernel.faces(solid), key=kernel.surface_area, reverse=True):
        builder.Add(shell, face)
    if not BRep_Tool.IsClosed_s(shell):
        raise kernel.KernelError("the reordered shell is open")
    shell.Closed(True)
    result = TopoDS_Solid()
    builder.MakeSolid(result)
    builder.Add(result, shell)
    return result


def convert(solid, tolerance: float = 0.01) -> Tuple[Any, List[Round], int]:
    """The solid with its round holes and posts made round, which those
    are, and how many more rings it has that kept their facets."""
    from OCP.TopAbs import TopAbs_SHELL
    body = _Body(solid)
    rings = _looks_round(body, tolerance)
    if len(kernel.explore(solid, TopAbs_SHELL)) != 1:
        return solid, [], rings
    volume = kernel.volume(solid)
    rounds = _find(body, tolerance)
    made = _good(body, rounds, volume) if rounds else None
    if made:
        return made[0], made[1], rings - 2 * len(made[1])

    # Binary STL rounds each coordinate independently. On a turned part
    # triangles in the same plane can consequently have different normals.
    # Work on a private copy only, with a tighter cap than the ring fit.
    if all(n is not None for n in body.normals) and any(
            len(loop) == 3 for loops in body.loops for loop in loops):
        from OCP.BRepBuilderAPI import BRepBuilderAPI_Copy
        from OCP.ShapeFix import ShapeFix_ShapeTolerance
        from OCP.ShapeUpgrade import ShapeUpgrade_UnifySameDomain
        precision = min(tolerance, 2e-4)
        # Unification takes its plane from a seed face. On a skinny STL
        # triangle coordinate rounding can tilt that plane considerably.
        # If the merge fails validation, retry with broad faces first.
        for reorder in (False, True):
            try:
                copy = BRepBuilderAPI_Copy(solid).Shape()
                if reorder:
                    copy = _large_faces_first(copy)
                ShapeFix_ShapeTolerance().LimitTolerance(copy, precision, 0.)
                merge = ShapeUpgrade_UnifySameDomain(copy, True, True, False)
                merge.SetAngularTolerance(1e-4)
                merge.SetLinearTolerance(precision)
                merge.Build()
                unified = merge.Shape()
                if _sound(unified, volume):
                    break
            except Exception:  # an unsuccessful merge leaves the import alone
                continue
        else:
            return solid, [], rings
        try:
            clean = _Body(unified, precision)
            rings = max(rings, _looks_round(clean, tolerance))
            rounds = _find(clean, tolerance)
            made = _good(clean, rounds, volume) if rounds else None
            if made:
                return made[0], made[1], rings - 2 * len(made[1])
        except Exception:
            pass
    return solid, [], rings


@dataclass
class ConvertMeshFeature(Feature):
    """Convert Mesh, a step of its own after the import: a version that
    does not know it says so, and shows the body with its facets."""

    type_name: str = "convert_mesh"
    icon: str = "convert_mesh"
    name: str = "Convert Mesh"
    # how far the corners of a ring may lie off their circle
    tolerance: str = "0.01"
    recognition: int = 1
    # what it did when it was last built, to say so; not kept
    done: Tuple[int, int, int] = (0, 0, 0)

    def build(self, ctx: BuildContext) -> None:
        from OCP.TopAbs import TopAbs_SOLID
        self.done = (0, 0, 0)
        if self.recognition != 1:
            raise FeatureError("%s: unknown recognition version %s. "
                               "The mesh keeps its facets." % (self.name, self.recognition))
        tolerance = ctx.evaluate(self.tolerance, "%s tolerance" % self.name)
        if tolerance <= 0:
            raise FeatureError("%s: the tolerance must be more than nothing"
                               % self.name)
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
        self.done = (holes, posts, left)
        if not holes + posts:
            detail = ("; %d round edge(s) kept their facets" % left if left else "")
            raise FeatureError("%s: no round hole or post was found that is "
                               "sure enough to convert%s" % (self.name, detail))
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
        return {"tolerance": self.tolerance, "recognition": self.recognition}

    def load_fields(self, data: Dict[str, Any]) -> None:
        self.tolerance = str(data.get("tolerance", "0.01"))
        self.recognition = data.get("recognition", 1)


CONVERT_FEATURES = (ConvertMeshFeature,)


def _register() -> None:
    from . import features
    for cls in CONVERT_FEATURES:
        features.FEATURE_TYPES.setdefault(cls.type_name, cls)


_register()
