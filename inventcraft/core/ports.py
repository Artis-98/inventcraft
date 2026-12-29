"""Ports: the places a part connects, and assembling by them.

A port is a circle with a way out: where a shaft ends, where a hole opens,
where a bolt's shank leaves its head, where a motor's shaft comes out of
its face.  Two ports go together the way Inventor's Insert puts a bolt in
a hole: axes on one line, the two circles' planes together, facing each
other.

Ports come from two places:

* found on any body: every circular edge that bounds a flat face is a
  port, a *bore* where the cylinder beside it is a hole and a *shaft*
  where it is solid, sized by its diameter and pointing out of the
  material, the way the flat face beside it looks;
* named by the part: a library part says which of them matter, "shaft",
  "mount", "bore", so an assembly can ask for them by name.

Everything is in the part's own coordinates, like a constraint's frame,
so it is good wherever the part is placed.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence, Tuple

from . import constraints3d, kernel
from .constraints3d import CIRCLE, PLANE, Frame

BORE = "bore"
SHAFT = "shaft"
FACE = "face"
# where a cable plugs in: the connector's mouth, looking the way the plug
# goes in from; a cable is routed from one to another
CONNECTOR = "connector"
KINDS = (BORE, SHAFT, FACE, CONNECTOR)

# what goes into what
MATES = {BORE: (SHAFT,), SHAFT: (BORE,), FACE: (FACE,),
         CONNECTOR: (CONNECTOR,)}


@dataclass
class Port:
    name: str = ""
    kind: str = BORE
    origin: Tuple[float, float, float] = (0.0, 0.0, 0.0)
    # out of the material, the way the face the circle bounds looks
    direction: Tuple[float, float, float] = (0.0, 0.0, 1.0)
    diameter: float = 0.0
    # a shaft's root: where it leaves a shoulder or a head, the face
    # beside it looking down the shaft; what goes into a hole's mouth
    root: bool = False
    # what a tapped hole is tapped for, M8x1.25; "" when it is not
    thread: str = ""

    def frame(self) -> Frame:
        if self.kind in (FACE, CONNECTOR):
            return Frame(PLANE, tuple(self.origin), tuple(self.direction),
                         0.0, "port " + self.name)
        return Frame(CIRCLE, tuple(self.origin), tuple(self.direction),
                     self.diameter / 2.0, "port " + self.name)

    def to_dict(self) -> Dict[str, Any]:
        return {"name": self.name, "kind": self.kind,
                "origin": [round(float(c), 6) for c in self.origin],
                "direction": [round(float(c), 9) for c in self.direction],
                "diameter": round(float(self.diameter), 6)}

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "Port":
        return cls(str(data.get("name", "")), str(data.get("kind", BORE)),
                   tuple(float(c) for c in data.get("origin", (0, 0, 0))),
                   tuple(float(c) for c in data.get("direction",
                                                    (0, 0, 1))),
                   float(data.get("diameter", 0.0)))

    def said(self) -> str:
        """The name as one reads it: "Bore 9.2.7", which connections are
        kept by, is the seventh bore of 9.2 mm."""
        size, _dot_, number = self.name[len(self.kind) + 1:].rpartition(".")
        if self.kind in (BORE, SHAFT) and number.isdigit() and \
                self.name == "%s %s.%s" % (self.kind.capitalize(),
                                           _size(self.diameter), number):
            return "%s %s mm, no. %s" % (self.kind.capitalize(), size, number)
        return self.name

    def describe(self) -> str:
        said = self.said()
        if said != self.name:
            return said + (", " + self.thread if self.thread else "")
        if self.kind == FACE:
            return "%s (face)" % self.name
        if self.kind == CONNECTOR:
            return "%s (connector)" % self.name
        return "%s (%s %s%s)" % (self.name, self.kind, _mm(self.diameter),
                                 ", " + self.thread if self.thread else "")


def _size(value: float) -> str:
    return ("%.2f" % value).rstrip("0").rstrip(".")


def _mm(value: float) -> str:
    return "%s mm" % _size(value)


def _unit(v) -> Tuple[float, float, float]:
    n = math.sqrt(sum(float(c) * float(c) for c in v)) or 1.0
    return (float(v[0]) / n, float(v[1]) / n, float(v[2]) / n)


def _dot(a, b) -> float:
    return sum(float(x) * float(y) for x, y in zip(a, b))


# ------------------------------------------------------------- found ones

def found(shape, limit: int = 400) -> List[Port]:
    """Every port on a body: a circular edge bounding a flat face, a bore
    or a shaft by the cylinder beside it, pointing the way the flat face
    looks.  Ports at the same place are kept once."""
    from OCP.BRepAdaptor import BRepAdaptor_Curve
    from OCP.GeomAbs import GeomAbs_CurveType
    from OCP.TopAbs import TopAbs_EDGE, TopAbs_FACE
    from OCP.TopExp import TopExp
    from OCP.TopTools import (TopTools_IndexedDataMapOfShapeListOfShape)
    from OCP.TopoDS import TopoDS

    if shape is None:
        return []
    owners = TopTools_IndexedDataMapOfShapeListOfShape()
    TopExp.MapShapesAndAncestors_s(shape, TopAbs_EDGE, TopAbs_FACE, owners)
    out: List[Port] = []
    seen = set()
    for i in range(1, owners.Extent() + 1):
        edge = TopoDS.Edge_s(owners.FindKey(i))
        try:
            curve = BRepAdaptor_Curve(edge)
            if curve.GetType() != GeomAbs_CurveType.GeomAbs_Circle:
                continue
            circle = curve.Circle()
        except Exception:
            continue
        # a full circle, or the port would sit off the axis of a fillet
        if abs(abs(curve.LastParameter() - curve.FirstParameter())
               - 2 * math.pi) > 1e-3:
            continue
        loc, ax = circle.Location(), circle.Axis().Direction()
        centre = (loc.X(), loc.Y(), loc.Z())
        axis = (ax.X(), ax.Y(), ax.Z())
        flat = cylinder = None
        for face in owners.FindFromIndex(i):
            face = TopoDS.Face_s(face)
            kind = _surface_kind(face)
            if kind == "plane" and flat is None:
                flat = face
            elif kind == "cylinder" and cylinder is None:
                cylinder = face
        if flat is None or cylinder is None:
            continue
        normal = kernel.face_normal(flat)
        if normal is None or abs(abs(_dot(normal, axis)) - 1.0) > 1e-6:
            continue
        direction = _unit(normal)
        # a hole's wall faces its axis; a shaft's faces away
        kind = BORE if _faces_axis(cylinder, centre, axis) else SHAFT
        along = _towards(cylinder, centre, direction)
        if kind == BORE and along:
            continue            # the floor of a blind hole, not a way in
        key = (kind, round(circle.Radius(), 3), round(centre[0], 3), round(centre[1], 3),
               round(centre[2], 3), round(direction[0], 3),
               round(direction[1], 3), round(direction[2], 3))
        if key in seen:
            continue
        seen.add(key)
        out.append(Port("", kind, centre, direction, 2.0 * circle.Radius(),
                        root=kind == SHAFT and along))
        if len(out) >= limit:
            break
    out.sort(key=lambda p: (p.kind, -p.diameter, -p.origin[2], p.origin[0],
                            p.origin[1]))
    count: Dict[str, int] = {}
    for port in out:
        stem = "%s %s" % (port.kind.capitalize(), _size(port.diameter))
        count[stem] = count.get(stem, 0) + 1
        port.name = "%s.%d" % (stem, count[stem])
    return out


def _surface_kind(face) -> str:
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.GeomAbs import GeomAbs_SurfaceType

    t = BRepAdaptor_Surface(face).GetType()
    if t == GeomAbs_SurfaceType.GeomAbs_Plane:
        return "plane"
    if t == GeomAbs_SurfaceType.GeomAbs_Cylinder:
        return "cylinder"
    return ""


def _towards(face, centre, direction) -> bool:
    """Whether a direction from a circle points along its cylinder, into
    it rather than out of its end."""
    from OCP.BRepAdaptor import BRepAdaptor_Surface

    surface = BRepAdaptor_Surface(face)
    u = 0.5 * (surface.FirstUParameter() + surface.LastUParameter())
    v = 0.5 * (surface.FirstVParameter() + surface.LastVParameter())
    p = surface.Value(u, v)
    rel = (p.X() - centre[0], p.Y() - centre[1], p.Z() - centre[2])
    return _dot(rel, direction) > 1e-9


def _faces_axis(face, centre, axis) -> bool:
    """Whether a cylindrical face looks in at its axis: a hole's wall."""
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.BRepGProp import BRepGProp_Face
    from OCP.gp import gp_Pnt, gp_Vec

    surface = BRepAdaptor_Surface(face)
    u = 0.5 * (surface.FirstUParameter() + surface.LastUParameter())
    v = 0.5 * (surface.FirstVParameter() + surface.LastVParameter())
    p, n = gp_Pnt(), gp_Vec()
    BRepGProp_Face(face).Normal(u, v, p, n)
    # BRepGProp_Face gives the normal as the face is oriented, out of the
    # material
    rel = (p.X() - centre[0], p.Y() - centre[1], p.Z() - centre[2])
    along = _dot(rel, axis)
    radial = tuple(r - along * a for r, a in zip(rel, axis))
    return _dot((n.X(), n.Y(), n.Z()), radial) < 0


# ------------------------------------------------------------ the part's

def of_part(named: Sequence[Port], shape) -> List[Port]:
    """A part's ports: the ones it names first, then every one found that
    is not at the same place as a named one."""
    out = list(named)
    for port in found(shape):
        if any(_same(port, n) for n in named):
            continue
        out.append(port)
    return out


def _same(a: Port, b: Port, tol: float = 1e-3) -> bool:
    return (math.dist(a.origin, b.origin) < tol
            and _dot(a.direction, b.direction) > 1 - 1e-6)


def find(ports: Sequence[Port], name: str) -> Optional[Port]:
    for port in ports:
        if port.name == name:
            return port
    low = name.lower()
    for port in ports:
        if port.name.lower() == low:
            return port
    return None


def fits(a: Port, b: Port, tol: float = 0.0) -> bool:
    """Whether two ports go together: a shaft into a bore it is not
    bigger than (by ``tol``), two faces, or two of the same size."""
    if b.kind not in MATES.get(a.kind, ()):
        return False
    if a.kind == FACE:
        return True
    shaft, bore = (a, b) if a.kind == SHAFT else (b, a)
    return shaft.diameter <= bore.diameter + max(tol, 1e-6)


def matching(ports: Sequence[Port], port: Port, slack: float = 1.0
             ) -> List[Port]:
    """The ports that ``port`` goes into, closest size first: a shaft's
    bores no more than ``slack`` bigger."""
    out = []
    for other in ports:
        if not fits(port, other):
            continue
        if port.kind != FACE and abs(other.diameter - port.diameter) > slack:
            continue
        out.append(other)
    out.sort(key=lambda p: abs(p.diameter - port.diameter))
    return out
