"""Planes, axes and points with no size of their own, to measure to.

An origin plane goes on for ever, and what measures distances wants a shape:
so one is made, big enough to reach past everything there is, lying where
the plane or the axis does.
"""

from __future__ import annotations

import math
from typing import Any, NamedTuple, Optional, Sequence, Tuple

Vec = Tuple[float, float, float]
PLANE, AXIS, POINT = "plane", "axis", "point"


class Datum(NamedTuple):
    kind: str
    origin: Vec
    direction: Vec
    name: str = ""


def _three(v) -> Vec:
    return tuple(float(c) for c in v)


def origin(what: str) -> Optional[Datum]:
    """The origin's own: XY, XZ, YZ, X, Y, Z or point."""
    from .sketch import STANDARD_PLANES
    key = what.upper()
    zero = (0.0, 0.0, 0.0)
    if key in ("XY", "XZ", "YZ"):
        return Datum(PLANE, zero, _three(STANDARD_PLANES[key].normal),
                     "%s Plane" % key)
    if key in ("X", "Y", "Z"):
        return Datum(AXIS, zero, tuple(float(c == key) for c in "XYZ"),
                     "%s Axis" % key)
    if key in ("POINT", "CENTER"):
        return Datum(POINT, zero, (0.0, 0.0, 1.0), "Origin")
    return None


def of_part(document: Any, name: str) -> Optional[Datum]:
    """A part's origin plane, or a work plane, axis or point, by name."""
    text = str(name).strip()
    if text.lower().startswith("origin."):
        return origin(text[7:])
    planes = getattr(document, "planes", None) or {}
    axes = getattr(document, "axes", None) or {}
    points = getattr(document, "work_points", None) or {}
    if text in planes and text not in ("XY", "XZ", "YZ"):
        p = planes[text]
        return Datum(PLANE, _three(p.origin), _three(p.normal), text)
    if text in axes and text not in ("X", "Y", "Z"):
        a = axes[text]
        return Datum(AXIS, _three(a.origin), _three(a.direction), text)
    if text in points:
        return Datum(POINT, _three(points[text]), (0.0, 0.0, 1.0), text)
    return origin(text)


def of_frame(frame: Any, name: str = "") -> Datum:
    """From a constraint's frame, already where it is in the assembly."""
    kind = {"plane": PLANE, "axis": AXIS}.get(str(frame.kind), POINT)
    return Datum(kind, _three(frame.origin), _three(frame.direction), name)


def shape(datum: Datum, box: Optional[Sequence[float]] = None):
    """A face, an edge or a corner in its place, reaching past ``box``
    (x0, y0, z0, x1, y1, z1)."""
    from OCP.BRepBuilderAPI import (BRepBuilderAPI_MakeEdge,
                                    BRepBuilderAPI_MakeFace,
                                    BRepBuilderAPI_MakeVertex)
    from OCP.gp import gp_Dir, gp_Lin, gp_Pln, gp_Pnt
    box = list(box) if box is not None else [0.0] * 6
    middle = [(box[i] + box[i + 3]) / 2.0 for i in range(3)]
    size = math.dist(box[:3], box[3:])
    n = math.sqrt(sum(c * c for c in datum.direction)) or 1.0
    d = [c / n for c in datum.direction]
    off = sum((middle[i] - datum.origin[i]) * d[i] for i in range(3))
    reach = 2.0 * size + 100.0
    if datum.kind == PLANE:
        at = [middle[i] - d[i] * off for i in range(3)]
        return BRepBuilderAPI_MakeFace(
            gp_Pln(gp_Pnt(*at), gp_Dir(*d)), -reach, reach, -reach,
            reach).Face()
    if datum.kind == AXIS:
        at = [datum.origin[i] + d[i] * off for i in range(3)]
        return BRepBuilderAPI_MakeEdge(
            gp_Lin(gp_Pnt(*at), gp_Dir(*d)), -reach, reach).Edge()
    return BRepBuilderAPI_MakeVertex(gp_Pnt(*datum.origin)).Vertex()
