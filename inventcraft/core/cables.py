"""Cables: routed like pipes, along a skeleton's lines with a bend radius
(frames.py, kind "cable"), plugged in at boards' connector ports, and
listed by length so the wire can be cut.

* ``path_between(a, b)``: a route out of one connector and into another,
  a straight lead out of each mouth and the run between them square to
  the axes, the points to sketch a skeleton line through.
* ``wire_lengths(frame_doc)``: each cable's length along its route, and
  the length to cut: the route, a share for slack, and the length each
  end needs stripping into its plug.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import List, Sequence, Tuple

Point = Tuple[float, float, float]


def _add(a, b, k=1.0):
    return tuple(float(a[i]) + k * float(b[i]) for i in range(3))


def path_between(a_origin: Sequence[float], a_dir: Sequence[float],
                 b_origin: Sequence[float], b_dir: Sequence[float],
                 lead: float = 20.0) -> List[Point]:
    """Points for a cable from one connector to another, in the same
    coordinates as the two ports: straight out of the first mouth for
    ``lead``, then along X, Y and Z in turn (only the ones it needs), and
    straight into the second."""
    p0 = tuple(float(c) for c in a_origin)
    p1 = _add(p0, a_dir, lead)
    q1 = tuple(float(c) for c in b_origin)
    q0 = _add(q1, b_dir, lead)
    pts = [p0, p1]
    here = list(p1)
    # sideways out of the first mouth before along it, so the run never
    # turns back on its lead
    def square(d, axis):
        return abs(float(d[axis])) < 1e-9
    order = sorted(range(3), key=lambda k: (not square(a_dir, k),
                                             not square(b_dir, k)))
    for axis in order:
        if abs(q0[axis] - here[axis]) > 1e-6:
            here[axis] = q0[axis]
            pts.append(tuple(here))
    pts.append(q1)
    out: List[Point] = []
    for p in pts:                       # no two points the same
        if not out or math.dist(out[-1], p) > 1e-6:
            out.append(p)
    # no point where the run goes straight on
    keep = [out[0]]
    for i in range(1, len(out) - 1):
        a, b, c = keep[-1], out[i], out[i + 1]
        u = [b[k] - a[k] for k in range(3)]
        v = [c[k] - b[k] for k in range(3)]
        cross = (u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2],
                 u[0] * v[1] - u[1] * v[0])
        turns = math.sqrt(sum(x * x for x in cross)) > 1e-9
        back = sum(u[k] * v[k] for k in range(3)) < 0
        if turns or back:
            keep.append(b)
    keep.append(out[-1])
    return keep


@dataclass
class WireRow:
    member: int
    part: str
    size: str
    route: float            # along the centre line, mm
    cut: float              # with the slack and the ends
    bends: int


def wire_lengths(frame_doc, slack: float = 0.10, ends: float = 15.0
                 ) -> List[WireRow]:
    """Every cable in a frame, its routed length and the length to cut:
    ``slack`` a share added for the run not being taut, ``ends`` what each
    end needs into its plug."""
    from . import frames
    fd = frame_doc.frame
    if fd is None:
        return []
    geos = frames.member_geometries(fd, frames.skeleton_sketches(
        frames.skeleton_path(frame_doc)), [])
    out = []
    for m in fd.members:
        geo = geos.get(m.id)
        if geo is None or geo.fam.kind != "cable" or not frames.is_pipe(geo):
            continue
        from . import piping
        route = geo.route.length
        out.append(WireRow(m.id, m.part, piping.size_label(geo.dims),
                           route, route * (1.0 + slack) + 2.0 * ends,
                           len(geo.route.bends)))
    return out


def wire_text(rows: Sequence[WireRow]) -> str:
    lines = ["CABLE  SIZE    ROUTE     CUT    BENDS"]
    for r in rows:
        lines.append("%-6d  %-6s %7.0f %7.0f %5d" % (
            r.member, r.size, r.route, r.cut, r.bends))
    if rows:
        lines.append("Total to cut: %.0f mm" % sum(r.cut for r in rows))
    return "\n".join(lines)
