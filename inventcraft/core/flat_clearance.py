"""Measure cutout clearances on the developed sheet in flat DXF coordinates."""
import math

from . import kernel, sheetrules


def validate(limits):
    if limits is None:
        return
    if not isinstance(limits, dict) or set(limits) - {"web", "edge", "bend", "radius"}:
        raise ValueError("Use web, edge, bend and radius in mm")
    for value in limits.values():
        if type(value) not in (int, float) or not math.isfinite(value) or value < 0:
            raise ValueError("Use finite, non-negative limits in mm")


def measure(flat, material, limits=None, on_violation=None):
    """Minimum across distinct inner contours, outer wires and finite bend lines."""
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeEdge
    from OCP.BRepExtrema import BRepExtrema_DistShapeShape
    from OCP.BRepTools import BRepTools
    from OCP.TopAbs import TopAbs_WIRE
    from OCP.TopoDS import TopoDS

    validate(limits)
    t = flat.thickness
    rules = sheetrules.rules_for(material)
    minimum = dict(web=t, edge=t * rules.hole_to_edge, bend=t * rules.hole_to_bend,
                   radius=t * rules.min_radius)
    minimum.update(limits or {})
    x0, y0, _, _ = flat.box()
    worst = {}
    violations = {key: [] for key in minimum}
    counts = dict.fromkeys(minimum, 0)
    total = 0

    def record(kind, value, **details):
        row = dict(kind=kind, measured_mm=round(value, 6), minimum_mm=minimum[kind], **details)
        if kind not in worst or value < worst[kind]["measured_mm"]:
            worst[kind] = row
        if value < minimum[kind] - 1e-6:
            counts[kind] += 1
            if on_violation is not None:
                on_violation(row)
            if len(violations[kind]) < 100:
                violations[kind].append(row)

    def xy(p):
        return [round(p.X() - x0, 4), round(p.Y() - y0, 4)]

    def compare(kind, left, right, band=0, **details):
        probe = BRepExtrema_DistShapeShape(left, right)
        if not probe.IsDone() or not probe.NbSolution():
            raise ValueError("Could not measure " + kind + " clearance")
        record(kind, probe.Value() - band, at=xy(probe.PointOnShape1(1)),
               nearest=xy(probe.PointOnShape2(1)), **details)

    lines = []
    for i, (a, b, _) in enumerate(flat.bends):
        info = flat.bend_info[i] if i < len(flat.bend_info) else {}
        if "allowance" not in info or "radius" not in info:
            raise ValueError("Missing bend data for bend %d" % (i + 1))
        record("radius", info["radius"], bend=i + 1)
        edge = BRepBuilderAPI_MakeEdge(kernel.pnt((*a[:2], 0)), kernel.pnt((*b[:2], 0))).Edge()
        lines.append((edge, info["allowance"] / 2))

    for face in flat.faces:
        outer = BRepTools.OuterWire_s(TopoDS.Face_s(face))
        holes = []
        for wire in kernel.explore(face, TopAbs_WIRE):
            if wire.IsSame(outer):
                continue
            total += 1
            compare("edge", wire, outer, cut=total)
            for i, (line, half) in enumerate(lines, 1):
                compare("bend", wire, line, half, cut=total, bend=i)
            holes.append((kernel.bounding_box(wire), total, wire))

        # Screen pairs by a conservative lower bound. Keep both the global
        # minimum and every violation, including pairs beyond the first 100.
        holes.sort(key=lambda item: item[0][0])
        for i, (a, number, wire) in enumerate(holes):
            for j in range(i + 1, len(holes)):
                b, other, neighbour = holes[j]
                bound = max(minimum["web"], worst.get("web", {}).get("measured_mm", math.inf))
                if b[0] - a[3] > bound + 1e-6:
                    break
                if max(b[1] - a[4], a[1] - b[4]) > bound + 1e-6:
                    continue
                compare("web", wire, neighbour, cut=number, other_cut=other)
    # Interleave categories so dense perforations cannot hide bend warnings.
    violations = [rows[i] for i in range(100) for rows in violations.values()
                  if i < len(rows)][:100]
    return dict(cutouts=total, limits_mm=minimum, closest=worst,
                violation_counts=counts, violations=violations,
                truncated=sum(counts.values()) > len(violations))
