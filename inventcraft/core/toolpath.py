"""Cutter compensation: profiles in, toolpath centrelines out.

MyPlasm cannot offset by the radii this workshop's cutters need, so the
geometry we export is already the path the tool centre follows.  Outer
profiles grow by the tool radius, holes and slots shrink by it.

The offset itself is OCCT's, not a polygon offsetter's, so a 300 mm arc
comes out the other side as a 300 mm arc rather than two hundred chords.
The direction is worked out by *measuring* rather than by trusting a sign:
a wire's orientation depends on how the face that owns it was built, so the
same signed offset grows one part and shrinks the next.  Both directions are
computed and the one that actually changed the enclosed area the right way
is kept.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence, Tuple

from OCP.BRepAdaptor import BRepAdaptor_Curve
from OCP.BRepAlgoAPI import BRepAlgoAPI_Common
from OCP.BRepBuilderAPI import (
    BRepBuilderAPI_MakeEdge, BRepBuilderAPI_MakeFace, BRepBuilderAPI_MakeWire,
)
from OCP.BRepOffsetAPI import BRepOffsetAPI_MakeOffset
from OCP.BRepTools import BRepTools_WireExplorer
from OCP.GeomAbs import GeomAbs_CurveType, GeomAbs_JoinType
from OCP.TopAbs import TopAbs_EDGE, TopAbs_REVERSED, TopAbs_WIRE
from OCP.TopoDS import TopoDS, TopoDS_Edge, TopoDS_Shape, TopoDS_Wire
from OCP.gp import gp_Pnt

from . import kernel, sheet
from .sheet import OUTER_KEY, Loop, Profile

OUTSIDE = "outside"
INSIDE = "inside"
SIDES = (OUTSIDE, INSIDE)
SIDE_LABELS = {OUTSIDE: "Outside", INSIDE: "Inside"}

# an offset result this small has collapsed; the tool does not fit
COLLAPSE_AREA = 1e-6
# how much two placed parts may overlap before it is called an overlap
OVERLAP_AREA = 1e-3


@dataclass
class Tool:
    """What is doing the cutting."""

    diameter: float = 6.0
    plunge: bool = True
    name: str = ""

    @property
    def radius(self) -> float:
        return self.diameter * 0.5

    def label(self) -> str:
        return self.name or "%.3g mm cutter" % self.diameter


@dataclass
class Sheet:
    """The stock it is being cut from."""

    width: float = 1500.0
    height: float = 3000.0
    thickness: float = 3.0
    margin: float = 15.0        # kept clear at the edges for clamps

    def inner(self) -> Tuple[float, float, float, float]:
        return (self.margin, self.margin,
                self.width - self.margin, self.height - self.margin)


@dataclass
class Job:
    """One placed part, as the toolpath generator needs to see it."""

    part_id: int = 0
    name: str = ""
    profile: Optional[Profile] = None
    position: Tuple[float, float] = (0.0, 0.0)
    rotation: float = 0.0
    mirror: bool = False
    sides: Dict[str, str] = field(default_factory=dict)

    def side_for(self, loop: Loop) -> str:
        return self.sides.get(loop.key, loop.default_side)


@dataclass
class Pass:
    """One closed cut, in the order it should be made."""

    part_id: int = 0
    part_name: str = ""
    key: str = OUTER_KEY
    label: str = ""
    side: str = OUTSIDE
    outer: bool = False
    wire: Optional[TopoDS_Wire] = None
    lead_in: Optional[TopoDS_Edge] = None
    lead_out: Optional[TopoDS_Edge] = None
    order: int = 0
    error: str = ""
    first_edge: int = 0

    @property
    def ok(self) -> bool:
        return not self.error and self.wire is not None

    def edges(self) -> List[TopoDS_Edge]:
        """Everything this pass draws, leads included, in cutting order."""
        out: List[TopoDS_Edge] = []
        if self.lead_in is not None:
            out.append(self.lead_in)
        if self.wire is not None:
            edges = _ordered_edges(self.wire)
            out.extend(edges[self.first_edge:] + edges[:self.first_edge])
        if self.lead_out is not None:
            out.append(self.lead_out)
        return out

    def summary(self) -> str:
        if self.error:
            return self.error
        return "%s, cut %s" % (self.label or self.key,
                               SIDE_LABELS.get(self.side, self.side).lower())


@dataclass
class ToolpathReport:
    passes: List[Pass] = field(default_factory=list)
    errors: List[str] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)
    lead_error: str = ""

    @property
    def ok(self) -> bool:
        return not self.errors and all(p.ok for p in self.passes)

    @property
    def cuts(self) -> List[Pass]:
        return [] if self.lead_error else [p for p in self.passes if p.ok]

    @property
    def message(self) -> str:
        if self.errors:
            return "%d problem(s) - %s" % (len(self.errors), self.errors[0])
        if self.warnings:
            return self.warnings[0]
        if not self.passes:
            return "Nothing to cut yet - add a part to the sheet"
        return "%d cut(s) ready" % len(self.cuts)


# --------------------------------------------------------------------------
# wire helpers
# --------------------------------------------------------------------------


def _wires_of(shape: TopoDS_Shape) -> List[TopoDS_Wire]:
    if shape is None or shape.IsNull():
        return []
    if shape.ShapeType() == TopAbs_WIRE:
        return [TopoDS.Wire_s(shape)]
    return [TopoDS.Wire_s(w) for w in kernel.explore(shape, TopAbs_WIRE)]


def _area(wire: TopoDS_Wire) -> float:
    try:
        maker = BRepBuilderAPI_MakeFace(wire, True)
        if maker.IsDone():
            return abs(kernel.face_area(maker.Face()))
    except Exception:
        pass
    xmin, ymin, _z0, xmax, ymax, _z1 = kernel.bounding_box(wire)
    return abs(xmax - xmin) * abs(ymax - ymin)


def _face_of(wire: TopoDS_Wire):
    try:
        maker = BRepBuilderAPI_MakeFace(wire, True)
        return maker.Face() if maker.IsDone() else None
    except Exception:
        return None


def _ordered_edges(wire: TopoDS_Wire) -> List[TopoDS_Edge]:
    """The wire's edges in the order it is traversed, not topology order."""
    out: List[TopoDS_Edge] = []
    try:
        explorer = BRepTools_WireExplorer(wire)
        while explorer.More():
            out.append(explorer.Current())
            explorer.Next()
    except Exception:
        return [TopoDS.Edge_s(e) for e in kernel.edges(wire)]
    return out or [TopoDS.Edge_s(e) for e in kernel.edges(wire)]


def _start_of(wire: TopoDS_Wire
              ) -> Optional[Tuple[Tuple[float, float], Tuple[float, float]]]:
    """Where a pass begins, and which way it sets off."""
    edges = _ordered_edges(wire)
    if not edges:
        return None
    edge = edges[0]
    try:
        curve = BRepAdaptor_Curve(edge)
    except Exception:
        return None
    reversed_edge = edge.Orientation() == TopAbs_REVERSED
    parameter = (curve.LastParameter() if reversed_edge
                 else curve.FirstParameter())
    point = gp_Pnt()
    tangent = kernel.vec((0.0, 0.0, 0.0))
    try:
        curve.D1(parameter, point, tangent)
    except Exception:
        return None
    direction = (tangent.X(), tangent.Y())
    if reversed_edge:
        direction = (-direction[0], -direction[1])
    length = math.hypot(direction[0], direction[1])
    if length < 1e-12:
        return None
    return ((point.X(), point.Y()),
            (direction[0] / length, direction[1] / length))


def segment(a: Sequence[float], b: Sequence[float]) -> Optional[TopoDS_Edge]:
    if math.dist(a, b) < 1e-9:
        return None
    try:
        maker = BRepBuilderAPI_MakeEdge(gp_Pnt(a[0], a[1], 0.0),
                                        gp_Pnt(b[0], b[1], 0.0))
        return maker.Edge() if maker.IsDone() else None
    except Exception:
        return None


# --------------------------------------------------------------------------
# offsetting
# --------------------------------------------------------------------------


def offset_wire(wire: TopoDS_Wire, distance: float, outward: bool
                ) -> Tuple[Optional[TopoDS_Wire], str]:
    """Offset a closed planar wire by ``distance``, outward or inward.

    Returns the offset wire and an empty message, or ``None`` and the reason
    it could not be done.
    """
    if distance <= 1e-9:
        return wire, ""

    circle = _full_circle(wire)
    if circle is not None:
        # by its radius: the kernel's offset of one of a millimetre radius
        # or less does not fail, it takes the whole program down
        grown = _circle_offset(circle, distance if outward else -distance)
        if grown is None:
            return None, _no_room(distance, outward)
        if _area(grown) < COLLAPSE_AREA:
            return None, _closes_up(distance)
        return grown, ""

    original = _area(wire)
    best: Optional[Tuple[float, TopoDS_Wire, float]] = None

    for value in (distance, -distance):
        try:
            maker = BRepOffsetAPI_MakeOffset()
            maker.Init(GeomAbs_JoinType.GeomAbs_Arc)
            maker.AddWire(wire)
            maker.Perform(value)
            if not maker.IsDone():
                continue
            result = maker.Shape()
        except Exception:
            continue

        candidates = _wires_of(result)
        if not candidates:
            continue
        # a concave inward offset can split into several loops; the biggest
        # is the one that still describes the opening
        candidate = max(candidates, key=_area)
        area = _area(candidate)
        grew = area > original
        if grew != outward:
            continue
        if best is None or (area > best[2]) == outward:
            best = (value, candidate, area)

    if best is None:
        return None, _no_room(distance, outward)
    if best[2] < COLLAPSE_AREA:
        return None, _closes_up(distance)
    # a round loop comes back at the height it had in the part, where it
    # never meets the ones lying on the sheet
    lift = kernel.bounding_box(wire)[2] - kernel.bounding_box(best[1])[2]
    if abs(lift) > 1e-6:
        return (TopoDS.Wire_s(kernel.translate(best[1], (0.0, 0.0, lift))),
                "")
    return (best[1], "")


def _no_room(distance: float, outward: bool) -> str:
    return ("the tool does not fit - offsetting %s by %.3g mm leaves "
            "nothing to cut" % ("outward" if outward else "inward", distance))


def _closes_up(distance: float) -> str:
    return "this opening closes up completely at %.3g mm offset" % distance


def _full_circle(wire: TopoDS_Wire) -> Optional[TopoDS_Edge]:
    """The edge of a wire that is one whole circle, or None."""
    edges = kernel.explore(wire, TopAbs_EDGE)
    if len(edges) != 1:
        return None
    edge = TopoDS.Edge_s(edges[0])
    try:
        curve = BRepAdaptor_Curve(edge)
        turn = abs(curve.LastParameter() - curve.FirstParameter())
        if curve.GetType() == GeomAbs_CurveType.GeomAbs_Circle \
                and abs(turn - 2.0 * math.pi) < 1e-6:
            return edge
    except Exception:
        pass
    return None


def _circle_offset(edge: TopoDS_Edge, by: float, angle: float = 0.) -> Optional[TopoDS_Wire]:
    """The circle with ``by`` more radius, with optional seam rotation, run
    the same way round; None when no radius is left."""
    curve = BRepAdaptor_Curve(edge)
    circle = curve.Circle()
    radius = circle.Radius() + by
    if radius < 1e-7:
        return None
    circle.SetRadius(radius)
    made = BRepBuilderAPI_MakeEdge(circle, curve.FirstParameter() + angle,
                                   curve.LastParameter() + angle).Edge()
    return BRepBuilderAPI_MakeWire(TopoDS.Edge_s(
        made.Oriented(edge.Orientation()))).Wire()


def lead_edges(wire: TopoDS_Wire, length: float
               ) -> Tuple[Optional[TopoDS_Edge], Optional[TopoDS_Edge]]:
    """Tangential lead in and lead out at the start of a closed pass."""
    if length <= 1e-9:
        return (None, None)
    start = _start_of(wire)
    if start is None:
        return (None, None)
    (px, py), (tx, ty) = start
    before = (px - tx * length, py - ty * length)
    after = (px + tx * length, py + ty * length)
    return (segment(before, (px, py)), segment((px, py), after))


# --------------------------------------------------------------------------
# generation
# --------------------------------------------------------------------------


def _lead_stock(jobs):
    """Nominal boundaries, before cutter compensation, including every island."""
    material = []
    for job in jobs:
        if job.profile is None:
            raise ValueError("missing profile")
        loops = []
        for loop in job.profile.loops:
            wire = sheet.place(loop.wire, job.position, job.rotation, job.mirror)
            face = _face_of(wire)
            if face is None:
                raise ValueError("unclosed profile")
            loops.append((loop.outer, face, wire, kernel.bounding_box(wire)))
        if sum(outer for outer, *_ in loops) != 1:
            raise ValueError("uncertain outline")
        material.append(loops)
    return material


def _lead_clear(a, b, radius, bounds, material, tolerance=2e-7, inside_allowed=None):
    """An entire straight sweep stays in scrap if its centre starts there
    and never comes closer than one tool radius to any material boundary."""
    from OCP.BRepClass import BRepClass_FaceClassifier
    from OCP.TopAbs import TopAbs_IN, TopAbs_OUT

    x0, y0, x1, y1 = bounds
    if not all(x0 + radius <= x <= x1 - radius and
               y0 + radius <= y <= y1 - radius for x, y in (a, b)):
        return False
    point = gp_Pnt(*a, 0.)
    if a == b:
        from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeVertex
        line = BRepBuilderAPI_MakeVertex(point).Vertex()
    else:
        line = segment(a, b)
        if line is None:
            return False
    for loops in material:
        inside = hole = False
        for outer, face, wire, box in loops:
            if (max(a[0], b[0]) + radius < box[0] or
                    min(a[0], b[0]) - radius > box[3] or
                    max(a[1], b[1]) + radius < box[1] or
                    min(a[1], b[1]) - radius > box[4]):
                continue
            distance = kernel.distance_between(line, wire)
            # OCC expands placement boxes by its confusion tolerance (1e-7
            # mm). Allow that noise at tangency, well below a G-code digit.
            if not math.isfinite(distance) or distance < radius - tolerance:
                return False
            state = BRepClass_FaceClassifier(face, point, 1e-8).State()
            if state not in (TopAbs_IN, TopAbs_OUT):
                return False
            if state == TopAbs_IN:
                if outer:
                    inside = True
                else:
                    hole = True
        if inside and not hole and loops is not inside_allowed:
            return False
    return True


def _pierce_on_contour(cut, radius, stock, material, jobs):
    """No extra motion. Only the chosen cut itself may touch its own part."""
    if stock.margin < 0 or radius < 0:
        return False
    # A knife follows the boundary itself. Outside compensation on a hole
    # deliberately places the contour in its own part, never in a neighbour.
    own = next(loops for job, loops in zip(jobs, material)
               if job.part_id == cut.part_id)
    if not radius:
        material = [loops for loops in material if loops is not own]
    allowed = own if not cut.outer and cut.side == OUTSIDE else None
    start = _start_of(cut.wire)
    if start is None:
        return False
    point = start[0]
    rounded = tuple(float("%.3f" % v) for v in point)
    return (_lead_clear(point, point, radius, stock.inner(), material,
                        inside_allowed=allowed) and
            _lead_clear(rounded, rounded, radius, stock.inner(), material,
                        tolerance=.001, inside_allowed=allowed))


def _safe_lead(cut, length, radius, stock, material):
    """Try existing contour joins, never moving the compensated contour.
    Enter from scrap and retrace the same segment to leave it."""
    if radius <= 0 or stock.margin < 0 or not math.isfinite(length):
        return False
    if not cut.outer and cut.side == OUTSIDE:
        return False
    if _try_joins(cut, length, radius, stock, material):
        return True
    # A rotated circle may round into the part at its sole vertex.
    # Rotate only the seam, preserving the radius, axis and direction.
    original = cut.wire
    circle = _full_circle(original)
    if circle is not None:
        for i in range(1, 8):
            cut.wire = _circle_offset(circle, 0., i * math.pi / 4)
            if _try_joins(cut, length, radius, stock, material):
                return True
        cut.wire = original
    return False


def _try_joins(cut, length, radius, stock, material):
    edges = _ordered_edges(cut.wire)
    if len(edges) != len(kernel.edges(cut.wire)):
        return False
    box = kernel.bounding_box(cut.wire)
    centre = ((box[0] + box[3]) / 2, (box[1] + box[4]) / 2)
    bounds = stock.inner()
    for i, edge in enumerate(edges):
        first = BRepAdaptor_Curve(edge)
        last = BRepAdaptor_Curve(edges[i - 1])
        p = first.Value(first.LastParameter() if edge.Orientation() == TopAbs_REVERSED
                        else first.FirstParameter())
        q = last.Value(last.FirstParameter() if edges[i - 1].Orientation() == TopAbs_REVERSED
                       else last.LastParameter())
        start = (p.X(), p.Y())
        if math.dist(start, (q.X(), q.Y())) > 1e-8:
            continue
        rounded = tuple(float("%.3f" % v) for v in start)
        if any(not (bounds[k] + radius <= rounded[k] <= bounds[k + 2] - radius)
               for k in (0, 1)):
            continue
        reach = math.dist(start, centre)
        if reach < 1e-8:
            continue
        sign = -1 if cut.outer else 1
        direction = tuple(sign * (c - x) / reach for c, x in zip(centre, start))
        # A bounding-box centre is only a candidate, never proof of clearance.
        for dx, dy in (direction, (1, 0), (-1, 0), (0, 1), (0, -1)):
            distance = min(length, reach) if not cut.outer else length
            for _ in range(8):
                end = (start[0] + dx * distance, start[1] + dy * distance)
                emitted = tuple(float("%.3f" % v) for v in end)
                if emitted == rounded:
                    break
                if (_lead_clear(start, end, radius, bounds, material) and
                        # Allow one output digit only on the rounded path.
                        _lead_clear(rounded, emitted, radius, bounds, material,
                                    tolerance=.001)):
                    cut.lead_in = segment(end, start)
                    cut.lead_out = segment(start, end)
                    cut.first_edge = i
                    return cut.lead_in is not None and cut.lead_out is not None
                distance *= .5
    return False


def generate(jobs: Sequence[Job], tool: Tool, stock: Sheet,
             lead_length: float = 0.0) -> ToolpathReport:
    """Turn placed profiles into an ordered, checked list of cuts."""
    report = ToolpathReport()
    order = 0
    jobs = list(jobs)

    for job in jobs:
        if job.profile is None:
            continue
        _check_thickness(job, stock, report)

        # holes before the outline, or the part drops out of the sheet with
        # its holes still uncut
        loops = sorted(job.profile.loops, key=lambda l: (l.outer, -l.area))
        for loop in loops:
            if loop.wire is None:
                continue
            order += 1
            side = job.side_for(loop)
            cut = Pass(part_id=job.part_id, part_name=job.name, key=loop.key,
                       label=loop.label, side=side, outer=loop.outer,
                       order=order)

            placed = sheet.place(loop.wire, job.position, job.rotation,
                                 job.mirror)
            # the epsilon is for the bounding box's own gap, not slop: a
            # 6 mm hole measures 6.0000002 and a 6 mm cutter still will not
            # go in, and saying which tool is too big beats a generic
            # "offset failed" from the kernel
            if side == INSIDE and loop.width <= tool.diameter + 1e-3:
                cut.error = ("%.2f mm across is narrower than the %.3g mm "
                             "tool" % (loop.width, tool.diameter))
                report.passes.append(cut)
                continue

            offset, problem = offset_wire(placed, tool.radius,
                                          outward=(side == OUTSIDE))
            if offset is None:
                cut.error = problem
                report.passes.append(cut)
                continue

            cut.wire = offset
            report.passes.append(cut)

    _check_sheet(report, stock)
    _inside_first(report, _check_overlaps(report))

    if not math.isfinite(lead_length) or lead_length < 0:
        report.lead_error = "Enter a valid, non-negative lead length."
        report.errors.append(report.lead_error)
    elif lead_length > 0:
        try:
            material = _lead_stock(jobs)
            for cut in report.passes:
                if not cut.ok:
                    continue  # existing incomplete-cut rules govern force
                name = "%s: %s (cut %d)" % (cut.part_name, cut.label or cut.key, cut.order)
                if tool.radius == 0:
                    report.warnings.append(
                        "%s: lead omitted for zero kerf. Starting on the contour." % name)
                    continue
                if _safe_lead(cut, lead_length, tool.radius, stock, material):
                    actual = kernel.edge_length(cut.lead_in)
                    if actual < lead_length - 1e-7:
                        report.warnings.append(
                            "%s: lead shortened to %.3g mm for clearance." % (name, actual))
                elif _pierce_on_contour(cut, tool.radius, stock, material, jobs):
                    report.warnings.append(
                        "%s: lead omitted; starting on the contour." % name)
                else:
                    report.lead_error = (
                        "%s: no safe lead or start on the contour. Check the tool, "
                        "spacing and clamp margin." % name)
                    break
        except Exception:
            report.lead_error = "Cannot verify lead clearance for this sheet."
        if report.lead_error:
            report.errors.append(report.lead_error)

    for cut in report.passes:
        if cut.error:
            report.errors.append("%s: %s" % (cut.part_name or cut.label,
                                             cut.error))
    return report


def _check_thickness(job: Job, stock: Sheet, report: ToolpathReport) -> None:
    thickness = job.profile.thickness if job.profile else 0.0
    if thickness <= 0 or stock.thickness <= 0:
        return
    if abs(thickness - stock.thickness) > max(0.05, stock.thickness * 0.02):
        report.warnings.append(
            "%s is %.2f mm thick but the sheet is %.2f mm - check the stock"
            % (job.name, thickness, stock.thickness))


def _check_sheet(report: ToolpathReport, stock: Sheet) -> None:
    """Nothing may run outside the clamped area, or off the stock entirely."""
    x0, y0, x1, y1 = stock.inner()
    for cut in report.passes:
        if not cut.outer or cut.wire is None or cut.error:
            continue
        bx0, by0, _z0, bx1, by1, _z1 = kernel.bounding_box(cut.wire)
        if (bx1 - bx0) > (x1 - x0) or (by1 - by0) > (y1 - y0):
            cut.error = ("%.0f x %.0f mm does not fit the %.0f x %.0f mm "
                         "sheet" % (bx1 - bx0, by1 - by0, stock.width,
                                    stock.height))
            continue
        if bx0 < x0 - 1e-6 or by0 < y0 - 1e-6 or bx1 > x1 + 1e-6 \
                or by1 > y1 + 1e-6:
            cut.error = ("this part hangs over the sheet edge, or into the "
                         "%.0f mm clamp margin" % stock.margin)


def _check_overlaps(report: ToolpathReport) -> List[Tuple[int, int]]:
    """Two parts whose toolpaths touch would cut into each other.  A part
    lying in the hole of another does not: those pairs come back, by part,
    the one inside first."""
    within: List[Tuple[int, int]] = []
    outers = [cut for cut in report.passes
              if cut.outer and cut.wire is not None and not cut.error]
    boxes = [kernel.bounding_box(cut.wire) for cut in outers]

    for i in range(len(outers)):
        for j in range(i + 1, len(outers)):
            a, b = boxes[i], boxes[j]
            if (a[3] < b[0] or b[3] < a[0] or a[4] < b[1] or b[4] < a[1]):
                continue                      # bounding boxes miss entirely
            if not _really_overlaps(outers[i].wire, outers[j].wire):
                continue
            nested = next(((one.part_id, two.part_id) for one, two in
                           ((outers[i], outers[j]), (outers[j], outers[i]))
                           if _in_a_hole(report, one, two)), None)
            if nested is not None:
                within.append(nested)
                continue
            names = (outers[i].part_name or "a part",
                     outers[j].part_name or "another part")
            message = "%s and %s overlap once the tool offset is applied" % names
            for cut in (outers[i], outers[j]):
                if not cut.error:
                    cut.error = message
    return within


def _in_a_hole(report: ToolpathReport, one: Pass, other: Pass) -> bool:
    """Whether the whole of a part's cut lies in a hole of the other, which
    is cut inside its line and so falls out whole."""
    box = kernel.bounding_box(one.wire)
    area = _area(one.wire)
    for hole in report.passes:
        if (hole.part_id != other.part_id or hole.outer or not hole.ok
                or hole.side != INSIDE):
            continue
        around = kernel.bounding_box(hole.wire)
        if (around[0] > box[0] + 1e-6 or around[1] > box[1] + 1e-6
                or around[3] < box[3] - 1e-6 or around[4] < box[4] - 1e-6):
            continue
        shared = _shared_area(one.wire, hole.wire)
        if shared is not None and area - shared <= OVERLAP_AREA:
            return True
    return False


def _inside_first(report: ToolpathReport,
                  within: Sequence[Tuple[int, int]]) -> None:
    """A part in the hole of another is cut before that hole is: after it,
    the piece it is made in has come loose."""
    if not within:
        return
    order = list(dict.fromkeys(cut.part_id for cut in report.passes))
    inside: Dict[int, List[int]] = {}
    for small, large in within:
        inside.setdefault(large, []).append(small)
    done: List[int] = []

    def take(part: int) -> None:
        if part in done:
            return
        for small in sorted(inside.get(part, ()), key=order.index):
            take(small)
        done.append(part)

    for part in order:
        take(part)
    report.passes.sort(key=lambda cut: (done.index(cut.part_id), cut.order))
    for number, cut in enumerate(report.passes, 1):
        cut.order = number


def _shared_area(a: TopoDS_Wire, b: TopoDS_Wire) -> Optional[float]:
    """How much the insides of two loops share; None if it cannot be told."""
    face_a, face_b = _face_of(a), _face_of(b)
    if face_a is None or face_b is None:
        return None
    try:
        common = BRepAlgoAPI_Common(face_a, face_b)
        common.Build()
        if not common.IsDone():
            return 0.0
        shared = common.Shape()
    except Exception:
        return 0.0
    if shared is None or shared.IsNull():
        return 0.0
    return sum(kernel.face_area(f) for f in kernel.faces(shared))


def _really_overlaps(a: TopoDS_Wire, b: TopoDS_Wire) -> bool:
    """Bounding boxes can touch when rotated parts do not; this is the truth."""
    shared = _shared_area(a, b)
    # cannot prove they are clear, so say they are not
    return shared is None or shared > OVERLAP_AREA
