"""Work planes, axes and points from picked geometry, Inventor's whole list
(GitHub #59), for parts and assemblies alike.

Everything picked is first a constraint Frame (constraints3d): a PLANE, an
AXIS (a straight edge or line with radius 0, a cylinder or cone with its
radius), a CIRCLE (a round edge), a POINT, or a "torus" frame of this
module's own.  ``make`` turns the frames an option asks for into the
plane, axis or point, or says why it cannot.

OPTIONS is what each command's drop-down offers: the option's key, what
it reads in the menu, what it needs picked in order, and the hint shown
while picking.
"""
from __future__ import annotations

import math
from typing import List, Optional, Sequence, Tuple

from .constraints3d import AXIS, CIRCLE, PLANE, POINT, Frame

TORUS = "torus"

# what a pick has to be, by the names the options use
def _is(frame: Frame, need: str) -> bool:
    if need == "plane":
        return frame.kind == PLANE
    if need == "point":
        return frame.kind == POINT
    if need == "line":
        return frame.kind == AXIS and frame.radius <= 1e-9
    if need == "round":        # a cylinder, cone or round edge: its axis
        return (frame.kind == AXIS and frame.radius > 1e-9) \
            or frame.kind == CIRCLE
    if need == "cylinder":
        return frame.kind == AXIS and frame.radius > 1e-9
    if need == "curve":        # a line or a round edge
        return frame.kind in (AXIS, CIRCLE)
    if need == "torus":
        return frame.kind == TORUS
    if need == "ucs_origin":
        return frame.kind in (POINT, CIRCLE)
    if need in ("ucs_x", "ucs_y"):
        return frame.kind == POINT or (frame.kind == AXIS
                                       and frame.radius <= 1e-9)
    return False


NEEDS_LABEL = {"plane": "a plane or flat face", "point": "a point or corner",
               "line": "a straight edge or line", "round": "a round edge or "
               "face", "cylinder": "a cylindrical face", "curve": "an edge",
               "torus": "a torus face",
               "ucs_origin": "the point its origin goes on",
               "ucs_x": "a point or an edge X runs along",
               "ucs_y": "a point or an edge on the side of Y"}

# (key, menu text, picks in order, hint)
OPTIONS = {
    "plane": [
        ("offset", "Offset from Plane", ["plane"],
         "Pick a plane or flat face, then drag or type the offset"),
        ("plane_point", "Parallel to Plane through Point", ["plane", "point"],
         "Pick a plane or flat face, then a point it goes through"),
        ("midplane", "Midplane between Two Planes", ["plane", "plane"],
         "Pick two parallel planes or flat faces"),
        ("torus_mid", "Midplane of Torus", ["torus"],
         "Pick a torus face"),
        ("line_plane", "Angle to Plane around Edge", ["line", "plane"],
         "Pick an edge, then a plane or flat face it runs along"),
        ("three_points", "Three Points", ["point", "point", "point"],
         "Pick three points or corners"),
        ("two_lines", "Two Coplanar Edges", ["line", "line"],
         "Pick two edges that lie in one plane"),
        ("tangent_edge", "Tangent to Surface through Edge",
         ["cylinder", "line"],
         "Pick a cylindrical face, then a straight edge on it"),
        ("tangent_point", "Tangent to Surface through Point",
         ["cylinder", "point"],
         "Pick a cylindrical face, then a point on it"),
        ("tangent_plane", "Tangent to Surface and Parallel to Plane",
         ["cylinder", "plane"],
         "Pick a cylindrical face, then a plane it runs along"),
        ("line_point", "Normal to Axis through Point", ["line", "point"],
         "Pick an edge or axis, then a point"),
        ("normal_curve", "Normal to Curve at Point", ["curve", "point"],
         "Pick an edge, then a point on it"),
    ],
    "axis": [
        ("on_line", "On Line or Edge", ["line"],
         "Pick a straight edge or line"),
        ("line_point", "Parallel to Line through Point", ["line", "point"],
         "Pick an edge or line, then a point"),
        ("two_points", "Through Two Points", ["point", "point"],
         "Pick two points or corners"),
        ("two_planes", "Intersection of Two Planes", ["plane", "plane"],
         "Pick two planes or flat faces that are not parallel"),
        ("plane_point", "Normal to Plane through Point", ["plane", "point"],
         "Pick a plane or flat face, then a point"),
        ("centre", "Through Center of Circular Edge or Face", ["round"],
         "Pick a round edge or a cylindrical face"),
    ],
    "point": [
        ("on_point", "On Vertex, Sketch Point or Midpoint", ["point"],
         "Pick a corner or a sketch point"),
        # Inventor's Grounded Point: put down on a corner as the other is,
        # then grounded there, staying put whatever moves after
        ("grounded", "Grounded Point", ["point"],
         "Pick a corner or a point: the point stays there, grounded, "
         "whatever moves after"),
        ("three_planes", "Intersection of Three Planes",
         ["plane", "plane", "plane"], "Pick three planes or flat faces"),
        ("two_lines", "Intersection of Two Lines", ["line", "line"],
         "Pick two edges or lines that cross"),
        ("plane_line", "Intersection of Plane and Line", ["plane", "line"],
         "Pick a plane or flat face, then an edge or line"),
        ("centre", "Center Point of Loop of Edges", ["round"],
         "Pick a round edge"),
        ("torus_centre", "Center Point of Torus", ["torus"],
         "Pick a torus face"),
    ],
    # Inventor's UCS: three picks, in this order
    "ucs": [
        ("points", "UCS", ["ucs_origin", "ucs_x", "ucs_y"],
         "Pick the origin, then where X goes, then the side of Y"),
    ],
}


def option(kind: str, key: str):
    return next((o for o in OPTIONS[kind] if o[0] == key), None)


def fits(kind: str, key: str, frames: Sequence[Frame]) -> bool:
    """The picks so far could still be what this option needs."""
    found = option(kind, key)
    if found is None or len(frames) > len(found[2]):
        return False
    return all(_is(f, n) for f, n in zip(frames, found[2]))


def complete(kind: str, key: str, frames: Sequence[Frame]) -> bool:
    found = option(kind, key)
    return found is not None and len(frames) == len(found[2]) \
        and fits(kind, key, frames)


# -- small vector helpers ----------------------------------------------------

def _sub(a, b):
    return tuple(a[i] - b[i] for i in range(3))


def _add(a, b):
    return tuple(a[i] + b[i] for i in range(3))


def _mul(a, k):
    return tuple(a[i] * k for i in range(3))


def _dot(a, b):
    return sum(a[i] * b[i] for i in range(3))


def _cross(a, b):
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2],
            a[0] * b[1] - a[1] * b[0])


def _unit(v, why: str = "a direction has no length"):
    n = math.sqrt(_dot(v, v))
    if n < 1e-12:
        raise ValueError(why)
    return _mul(v, 1.0 / n)


def _off_axis(p, origin, d):
    """The part of p - origin square to the axis d."""
    r = _sub(p, origin)
    return _sub(r, _mul(d, _dot(r, d)))


def _line_meet(a: Frame, b: Frame):
    """Where two lines cross, or the middle of their nearest approach when
    they nearly do; ValueError when they are parallel."""
    d1, d2 = _unit(a.direction), _unit(b.direction)
    w = _sub(a.origin, b.origin)
    k = _dot(d1, d2)
    det = 1 - k * k
    if det < 1e-12:
        raise ValueError("the two lines are parallel, so they never meet")
    t = (k * _dot(d2, w) - _dot(d1, w)) / det
    s = (_dot(d2, w) - k * _dot(d1, w)) / det
    p1 = _add(a.origin, _mul(d1, t))
    p2 = _add(b.origin, _mul(d2, s))
    if math.sqrt(_dot(_sub(p1, p2), _sub(p1, p2))) > 1e-3:
        raise ValueError("the two lines pass each other without meeting")
    return _mul(_add(p1, p2), 0.5)


def _plane_line(p: Frame, l: Frame):
    n, d = _unit(p.direction), _unit(l.direction)
    k = _dot(n, d)
    if abs(k) < 1e-12:
        raise ValueError("the line runs alongside the plane, so they never "
                         "meet")
    t = _dot(n, _sub(p.origin, l.origin)) / k
    return _add(l.origin, _mul(d, t))


# -- the geometry --------------------------------------------------------------

def make(kind: str, mode: str, frames: List[Frame],
         angle_deg: float = 0.0) -> Frame:
    """The plane, axis or point an option makes of its picks."""
    if kind == "plane":
        return _plane(mode, frames, angle_deg)
    if kind == "axis":
        return _axis(mode, frames)
    return _point(mode, frames)


def _plane(mode, f, angle_deg) -> Frame:
    if mode in ("offset", "fixed") and len(f) == 1 and f[0].kind == PLANE:
        return f[0]
    if mode == "plane_point":
        return Frame(PLANE, f[1].origin, _unit(f[0].direction), 0.0, "")
    if mode == "midplane":
        n1, n2 = _unit(f[0].direction), _unit(f[1].direction)
        if abs(abs(_dot(n1, n2)) - 1.0) > 1e-6:
            raise ValueError("the two planes are not parallel")
        mid = _mul(_add(f[0].origin, f[1].origin), 0.5)
        # on the plane half way between, wherever the picks sat on them
        h = (_dot(n1, f[0].origin) + _dot(n1, f[1].origin)) / 2.0
        mid = _add(mid, _mul(n1, h - _dot(n1, mid)))
        return Frame(PLANE, mid, n1, 0.0, "")
    if mode == "torus_mid":
        return Frame(PLANE, f[0].origin, _unit(f[0].direction), 0.0, "")
    if mode == "two_lines":
        a, b = f
        d1, d2 = _unit(a.direction), _unit(b.direction)
        across = _cross(d1, d2)
        if math.sqrt(_dot(across, across)) < 1e-9:
            n = _unit(_cross(d1, _sub(b.origin, a.origin)),
                      "the two lines are one line: pick another")
        else:
            n = _unit(across)
            if abs(_dot(_sub(b.origin, a.origin), n)) > 1e-6:
                raise ValueError("the two lines do not lie in one plane")
        return Frame(PLANE, a.origin, n, 0.0, "")
    if mode == "three_points":
        p = [x.origin for x in f]
        n = _unit(_cross(_sub(p[1], p[0]), _sub(p[2], p[0])),
                  "the three points are in a line")
        return Frame(PLANE, p[0], n, 0.0, "")
    if mode == "line_point":
        return Frame(PLANE, f[1].origin, _unit(f[0].direction), 0.0, "")
    if mode == "line_plane":
        d, m = _unit(f[0].direction), _unit(f[1].direction)
        if abs(_dot(d, m)) > 1e-6:
            raise ValueError("the line does not run alongside the plane, so "
                             "there is no angle to it")
        t = math.radians(angle_deg)
        c = _cross(d, m)
        n = _unit(tuple(m[i] * math.cos(t) + c[i] * math.sin(t)
                        for i in range(3)))
        return Frame(PLANE, f[0].origin, n, 0.0, "")
    if mode in ("tangent_edge", "tangent_point"):
        cyl, through = f
        d = _unit(cyl.direction)
        radial = _unit(_off_axis(through.origin, cyl.origin, d),
                       "that is on the cylinder's axis")
        touch = _add(_add(cyl.origin, _mul(d, _dot(
            _sub(through.origin, cyl.origin), d))), _mul(radial, cyl.radius))
        if mode == "tangent_edge" and abs(_dot(_unit(through.direction),
                                               d)) < 1 - 1e-6:
            raise ValueError("the edge does not run along the cylinder")
        return Frame(PLANE, touch, radial, 0.0, "")
    if mode == "tangent_plane":
        cyl, base = f
        d, n = _unit(cyl.direction), _unit(base.direction)
        if abs(_dot(d, n)) > 1e-6:
            raise ValueError("the cylinder does not run alongside the plane")
        # the side of the cylinder that faces away from the plane's normal
        # side is the far one; take the side the plane's normal points to
        return Frame(PLANE, _add(cyl.origin, _mul(n, cyl.radius)), n, 0.0,
                     "")
    if mode == "normal_curve":
        curve, point = f
        if curve.kind == CIRCLE or curve.radius > 1e-9:
            d = _unit(curve.direction)
            radial = _unit(_off_axis(point.origin, curve.origin, d),
                           "that point is at the centre")
            tangent = _unit(_cross(d, radial))
        else:
            tangent = _unit(curve.direction)
        return Frame(PLANE, point.origin, tangent, 0.0, "")
    raise ValueError("those picks do not make a plane")


def system(f: Sequence[Frame]):
    """A UCS from its picks, Inventor's order: the origin, a point X goes
    through (or a line it runs along), and a point on Y's side (or a line).
    ``(origin, axes)``, the X, Y and Z of it the columns of ``axes``."""
    import numpy as np
    at = np.asarray(f[0].origin, float)

    def towards(frame):
        if frame.kind in (AXIS, CIRCLE, PLANE):
            v = np.asarray(frame.direction, float)
        else:
            v = np.asarray(frame.origin, float) - at
        size = np.linalg.norm(v)
        if size < 1e-9:
            raise ValueError("that point is the origin itself: pick "
                             "another one")
        return v / size

    x = towards(f[1]) if len(f) > 1 else np.array([1.0, 0.0, 0.0])
    if len(f) > 2:
        z = np.cross(x, towards(f[2]))
        if np.linalg.norm(z) < 1e-9:
            raise ValueError("the three picks are in a line: Y needs a "
                             "point to one side of X")
    else:
        # upright, unless X itself runs up and down
        up = np.array([0.0, 0.0, 1.0] if abs(x[2]) < 0.999
                      else [0.0, -1.0, 0.0])
        z = up - (up @ x) * x
    z = z / np.linalg.norm(z)
    return at, np.column_stack([x, np.cross(z, x), z])


def _axis(mode, f) -> Frame:
    if mode in ("on_line", "fixed", "centre") and len(f) == 1:
        return Frame(AXIS, f[0].origin, _unit(f[0].direction), 0.0, "")
    if mode == "line_point":
        return Frame(AXIS, f[1].origin, _unit(f[0].direction), 0.0, "")
    if mode == "two_points":
        d = _unit(_sub(f[1].origin, f[0].origin),
                  "the two points are the same point")
        return Frame(AXIS, f[0].origin, d, 0.0, "")
    if mode == "two_planes":
        n1, n2 = _unit(f[0].direction), _unit(f[1].direction)
        d = _cross(n1, n2)
        if math.sqrt(_dot(d, d)) < 1e-9:
            raise ValueError("the two planes are parallel, so they never "
                             "meet")
        d = _unit(d)
        h1, h2 = _dot(n1, f[0].origin), _dot(n2, f[1].origin)
        k = _dot(n1, n2)
        det = 1 - k * k
        c1, c2 = (h1 - h2 * k) / det, (h2 - h1 * k) / det
        return Frame(AXIS, tuple(c1 * n1[i] + c2 * n2[i] for i in range(3)),
                     d, 0.0, "")
    if mode == "plane_point":
        return Frame(AXIS, f[1].origin, _unit(f[0].direction), 0.0, "")
    raise ValueError("those picks do not make an axis")


def _point(mode, f) -> Frame:
    if mode in ("on_point", "grounded", "fixed", "centre", "torus_centre") \
            and len(f) == 1:
        return Frame(POINT, f[0].origin, (0.0, 0.0, 1.0), 0.0, "")
    if mode == "three_planes":
        n = [_unit(x.direction) for x in f]
        h = [_dot(n[i], f[i].origin) for i in range(3)]
        det = _dot(n[0], _cross(n[1], n[2]))
        if abs(det) < 1e-12:
            raise ValueError("the three planes do not meet in one point")
        p = _add(_add(_mul(_cross(n[1], n[2]), h[0]),
                      _mul(_cross(n[2], n[0]), h[1])),
                 _mul(_cross(n[0], n[1]), h[2]))
        return Frame(POINT, _mul(p, 1.0 / det), (0.0, 0.0, 1.0), 0.0, "")
    if mode == "two_lines":
        return Frame(POINT, _line_meet(f[0], f[1]), (0.0, 0.0, 1.0), 0.0, "")
    if mode == "plane_line":
        return Frame(POINT, _plane_line(f[0], f[1]), (0.0, 0.0, 1.0), 0.0,
                     "")
    raise ValueError("those picks do not make a point")


def frame_of(shape) -> Optional[Frame]:
    """A picked face, edge or vertex as a frame, a torus included."""
    from . import constraints3d
    frame = constraints3d.frame_from_shape(shape)
    if frame is not None:
        return frame
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.GeomAbs import GeomAbs_SurfaceType
    from OCP.TopAbs import TopAbs_FACE
    from OCP.TopoDS import TopoDS
    if shape is None or shape.IsNull() or shape.ShapeType() != TopAbs_FACE:
        return None
    try:
        surface = BRepAdaptor_Surface(TopoDS.Face_s(shape))
    except Exception:                                       # noqa: BLE001
        return None
    if surface.GetType() == GeomAbs_SurfaceType.GeomAbs_Torus:
        torus = surface.Torus()
        axis = torus.Axis()
        loc, d = axis.Location(), axis.Direction()
        return Frame(TORUS, (loc.X(), loc.Y(), loc.Z()),
                     (d.X(), d.Y(), d.Z()), torus.MajorRadius(), "torus")
    return None
