"""Inspect profile geometry without changing the sketch or guessing design intent."""
from collections import defaultdict
import math

from .sketch import POINT_MERGE_TOL, Sketch


def inspect_profile(sketch, tolerance=0.1):
    """Inspect non-construction line and arc ends, and repeated lines/circles.

    Only isolated, mutually unique pairs are offered for coincidence.
    Endpoints of the same edge must never be welded together.
    """
    if not math.isfinite(tolerance) or not POINT_MERGE_TOL < tolerance <= 1:
        raise ValueError("Choose a gap tolerance above 0.000001 and at most 1 mm")
    ends = []
    issues = []
    candidates = []
    seen = {}
    lines = []
    for e in sketch.entities.values():
        if e.construction:
            continue
        coords = [sketch.points[p].as_tuple() for p in e.points]
        if e.kind == "circle":
            key = ("circle", coords[0], e.radius)
        elif e.kind in ("line", "arc"):
            a, b = coords[-2:]
            length = math.dist(a, b)
            if length <= POINT_MERGE_TOL:
                issues.append(dict(kind="collapsed", entities=[e.id]))
                continue
            ends.extend((pid, e.id, xy) for pid, xy in zip(e.points[-2:], (a, b)))
            if e.kind == "arc":
                continue
            key = ("line", *sorted((a, b)))
            lines.append((min(a[0], b[0]), max(a[0], b[0]), e.id, a, b))
        else:
            continue
        if key in seen:
            issues.append(dict(kind="duplicate", entities=[seen[key], e.id]))
        seen[key] = e.id

    # Sweep line segments in X. An interior crossing may be intentional.
    active = []
    for left, right, eid, a, b in sorted(lines):
        active = [item for item in active if item[0] >= left]
        dx, dy = b[0] - a[0], b[1] - a[1]
        for _, other, c, d in active:
            ex, ey = d[0] - c[0], d[1] - c[1]
            det = dx * ey - dy * ex
            if abs(det) < 1e-12:
                continue
            x, y = c[0] - a[0], c[1] - a[1]
            t, u = (x * ey - y * ex) / det, (x * dy - y * dx) / det
            if 1e-8 < t < 1 - 1e-8 and 1e-8 < u < 1 - 1e-8:
                issues.append(dict(kind="crossing", entities=[other, eid],
                                   at=[a[0] + dx * t, a[1] + dy * t]))
        active.append((right, eid, a, b))

    def near(points, radius):
        cells = defaultdict(list)
        neighbours = [[] for _ in points]
        for i, (_, _, (x, y)) in enumerate(points):
            ix, iy = math.floor(x / radius), math.floor(y / radius)
            for bx in range(ix - 1, ix + 2):
                for by in range(iy - 1, iy + 2):
                    for j in cells.get((bx, by), ()):
                        if math.dist(points[i][2], points[j][2]) <= radius:
                            neighbours[i].append(j)
                            neighbours[j].append(i)
            cells[ix, iy].append(i)
        return neighbours

    joined = near(ends, POINT_MERGE_TOL)
    loose = []
    for i, adjacent in enumerate(joined):
        if not adjacent:
            loose.append(ends[i])
        elif len(adjacent) > 1 and i < min(adjacent):
            issues.append(dict(kind="branch", at=list(ends[i][2]),
                               entities=[ends[j][1] for j in [i] + adjacent]))
    neighbours = near(loose, tolerance)
    for i, (pid, eid, xy) in enumerate(loose):
        h = neighbours[i]
        if len(h) == 1 and len(neighbours[h[0]]) == 1 and loose[h[0]][1] != eid:
            if i > h[0]:
                continue
            qid, other, pos = loose[h[0]]
            item = dict(kind="gap", points=[pid, qid], entities=[eid, other],
                        at=list(xy), to=list(pos), gap_mm=math.dist(xy, pos))
            if sketch.points[pid].fixed and sketch.points[qid].fixed:
                item["blocked"] = "Both points are fixed"
            else:
                item["fix"] = "join-%d-%d" % (pid, qid)
                candidates.append(item["fix"])
            issues.append(item)
        else:
            issues.append(dict(kind="ambiguous" if h else "open", points=[pid],
                               at=list(xy), entities=[eid]))
    return dict(issues=issues, fixes=candidates, open_ends=len(loose))


def preview_joins(sketch, scope, tolerance, fixes):
    """Constrain on a copy and reject conflicts or unexpectedly large motion."""
    if not fixes or len(set(fixes)) != len(fixes):
        raise ValueError("Select distinct join IDs from the latest profile check")
    before = inspect_profile(sketch, tolerance)
    by_id = {i["fix"]: i for i in before["issues"] if "fix" in i}
    result = Sketch.from_dict(sketch.to_dict())
    for key in fixes:
        if key not in by_id:
            raise ValueError("Gap %s is no longer available. Check the profile again." % key)
        result.add_constraint("coincident", points=by_id[key]["points"])
    if not result.solve(scope) or result.conflicting:
        raise ValueError("The joins conflict with existing constraints")
    for key in fixes:
        p, q = (result.points[i].as_tuple() for i in by_id[key]["points"])
        if math.dist(p, q) > POINT_MERGE_TOL:
            raise ValueError("Solver did not close " + key)
    movement = max(math.dist(p.as_tuple(), result.points[i].as_tuple())
                   for i, p in sketch.points.items())
    if not math.isfinite(movement) or movement > tolerance + POINT_MERGE_TOL:
        raise ValueError("A join would move geometry beyond the chosen tolerance")
    after = inspect_profile(result, tolerance)
    if after["open_ends"] != before["open_ends"] - 2 * len(fixes):
        raise ValueError("The joins would change additional profile endpoints")
    if any(i["kind"] in ("collapsed", "duplicate", "branch") and i not in before["issues"]
           for i in after["issues"]):
        raise ValueError("The joins would introduce a collapsed, duplicated or branching edge")
    return result, movement, after
