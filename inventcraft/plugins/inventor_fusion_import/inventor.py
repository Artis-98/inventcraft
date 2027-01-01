"""An Inventor part's history, as the Autodesk reader decodes it, turned
into InventCraft build steps.

The reader writes a part as commands for SolidCraft (``sketch.line``,
``solid.extrude`` ...), documented in its ``docs/inventor/MAPPING.md``.
Here each becomes the build step InventCraft's own agents use, with the
sketches written out whole (points, entities, constraints, dimensions)
so shared corners stay shared and nothing is added that the file does
not hold.  Anything without a counterpart raises ``Unsupported``, and
the plugin then brings the part in as the solid the file stores.
"""
from __future__ import annotations

import math
import re
from typing import Any, Dict, List, Optional, Tuple

from inventcraft.core.sketch import Sketch

Vec = Tuple[float, float, float]
TOL = 1e-6
# the steps that can start a solid
SOLID = ("extrude", "revolve", "sweep", "loft")
# how far a sketch may be from what a constraint asks, in mm, and still be
# said to meet it
SAME = 1e-5


class Unsupported(Exception):
    """Something in the history InventCraft cannot rebuild yet."""


# ----------------------------------------------------------- small maths

def _sub(a, b) -> Vec:
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def _add(a, b) -> Vec:
    return (a[0] + b[0], a[1] + b[1], a[2] + b[2])


def _mul(a, k) -> Vec:
    return (a[0] * k, a[1] * k, a[2] * k)


def _dot(a, b) -> float:
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _cross(a, b) -> Vec:
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2],
            a[0] * b[1] - a[1] * b[0])


def _unit(a) -> Vec:
    n = math.sqrt(_dot(a, a)) or 1.0
    return (a[0] / n, a[1] / n, a[2] / n)


def _same(a, b, tol=1e-9) -> bool:
    return all(abs(x - y) <= tol for x, y in zip(a, b))


# ------------------------------------------------------------- planes

STANDARD = {
    # InventCraft's own origin planes: normal and x direction
    "XY": ((0.0, 0.0, 1.0), (1.0, 0.0, 0.0)),
    "XZ": ((0.0, -1.0, 0.0), (1.0, 0.0, 0.0)),
    "YZ": ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0)),
}


# the reader's named planes, with its axes in them (MAPPING.md
# "Sketches"): XY x = X, y = Y; XZ x = X, y = -Z; YZ x = Y, y = Z
NAMED = {
    "XY": {"origin": [0, 0, 0], "x_dir": [1, 0, 0], "y_dir": [0, 1, 0]},
    "XZ": {"origin": [0, 0, 0], "x_dir": [1, 0, 0], "y_dir": [0, 0, -1]},
    "YZ": {"origin": [0, 0, 0], "x_dir": [0, 1, 0], "y_dir": [0, 0, 1]},
}
# a sketch on a face whose outward normal is a world axis: its axes,
# its origin where the world origin drops onto the face
ON_FACE = {
    (0, 0, 1): ((1, 0, 0), (0, 1, 0)),
    (0, 0, -1): ((1, 0, 0), (0, -1, 0)),
    (1, 0, 0): ((0, 1, 0), (0, 0, 1)),
    (-1, 0, 0): ((0, -1, 0), (0, 0, 1)),
    (0, 1, 0): ((-1, 0, 0), (0, 0, 1)),
    (0, -1, 0): ((1, 0, 0), (0, 0, 1)),
}


class Frame:
    """The reader's sketch plane, and the InventCraft plane it lands on.

    A plane through the origin whose normal is one of InventCraft's
    origin planes' goes on that plane, its points turned into that
    plane's axes; any other gets a work plane of its own, its axes the
    reader's."""

    def __init__(self, plane: Dict[str, Any], stored=None,
                 known: Optional[Dict[str, Any]] = None) -> None:
        if isinstance(plane, dict) and "face" in plane:
            # the frame the reader's document gives the sketch, or worked
            # out from the face it is on
            plane = known or _face_plane(plane["face"], stored)
        if isinstance(plane, str):
            plane = NAMED.get(plane.upper())
            if plane is None:
                raise Unsupported("a sketch on a plane named %r" % plane)
        self.o = tuple(float(v) for v in plane["origin"])
        self.x = _unit(tuple(float(v) for v in plane["x_dir"]))
        self.y = _unit(tuple(float(v) for v in plane["y_dir"]))
        self.n = _unit(_cross(self.x, self.y))
        self.name = ""
        # where the reader's (0, 0) is, in our plane's coordinates
        self.ours = (self.o, self.x, self.y)
        if abs(_dot(self.o, self.n)) < 1e-9:
            for key, (normal, xdir) in STANDARD.items():
                if _same(self.n, normal, 1e-9):
                    self.name = key
                    self.ours = ((0.0, 0.0, 0.0), xdir,
                                 _cross(normal, xdir))
                    break

    def to3d(self, u: float, v: float) -> Vec:
        return _add(self.o, _add(_mul(self.x, u), _mul(self.y, v)))

    def local(self, u: float, v: float) -> Tuple[float, float]:
        """A reader point (u, v) in our plane's coordinates."""
        if not self.name:
            return (u, v)
        p = self.to3d(u, v)
        o, x, y = self.ours
        d = _sub(p, o)
        return (_dot(d, x), _dot(d, y))

    def from3d(self, p) -> Tuple[float, float]:
        """A model point, seen along the normal, in our coordinates."""
        o, x, y = self.ours
        d = _sub(p, o)
        return (_dot(d, x), _dot(d, y))

    def plane(self) -> Any:
        if self.name:
            return self.name
        return {"origin": list(self.o), "normal": list(self.n),
                "x": list(self.x)}


def _face_plane(point, stored) -> Dict[str, Any]:
    normal = stored.face_normal(point) if stored is not None else None
    if normal is None:
        raise Unsupported("a sketch on a face that is not on the stored "
                          "solid")
    key = tuple(int(round(c)) for c in normal)
    if key not in ON_FACE or not _same(normal, key, 1e-7):
        raise Unsupported("a sketch on a slanted face")
    x, y = ON_FACE[key]
    level = _dot(point, normal)
    return {"origin": list(_mul(normal, level)), "x_dir": list(x),
            "y_dir": list(y)}


# ----------------------------------------------------------- the solid

class Stored:
    """The solid the file stores: what projected edges are found on, and
    how far a through-all reaches."""

    def __init__(self, shape) -> None:
        self.shape = shape
        self._edges = None
        self.reach = 1000.0
        if shape is not None:
            from inventcraft.core.plugins import measure_shape
            box = measure_shape(shape)["bbox"]
            if box:
                self.reach = 2.0 * math.dist(box[0], box[1]) + 10.0
                self.corner = box

    def face_normal(self, p) -> Optional[Vec]:
        """The outward normal of the flat stored face through ``p``."""
        if self.shape is None:
            return None
        from OCP.BRepExtrema import BRepExtrema_DistShapeShape
        from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeVertex
        from OCP.TopAbs import TopAbs_FACE, TopAbs_REVERSED
        from OCP.TopExp import TopExp_Explorer
        from OCP.TopoDS import TopoDS
        from OCP.gp import gp_Pnt
        from inventcraft.core.features import plane_from_face
        vertex = BRepBuilderAPI_MakeVertex(gp_Pnt(*p)).Vertex()
        ex = TopExp_Explorer(self.shape, TopAbs_FACE)
        while ex.More():
            face = TopoDS.Face_s(ex.Current())
            ex.Next()
            plane = plane_from_face(face)
            if plane is None:
                continue
            dist = BRepExtrema_DistShapeShape(vertex, face)
            if not dist.IsDone() or dist.Value() > 1e-4:
                continue
            n = tuple(plane.normal)
            if face.Orientation() == TopAbs_REVERSED:
                n = _mul(n, -1.0)
            return _unit(n)
        return None

    def on_face(self, p) -> bool:
        """Whether ``p`` lies on the skin of the solid at all."""
        if self.shape is None:
            return False
        from OCP.BRepExtrema import BRepExtrema_DistShapeShape
        from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeVertex
        from OCP.TopAbs import TopAbs_FACE
        from OCP.TopExp import TopExp_Explorer
        from OCP.gp import gp_Pnt
        vertex = BRepBuilderAPI_MakeVertex(gp_Pnt(*p)).Vertex()
        ex = TopExp_Explorer(self.shape, TopAbs_FACE)
        while ex.More():
            dist = BRepExtrema_DistShapeShape(vertex, ex.Current())
            if dist.IsDone() and dist.Value() <= 1e-4:
                return True
            ex.Next()
        return False

    def edge_at(self, p) -> Optional[Dict[str, Any]]:
        """The stored edge through ``p``: a line's ends, or a circle's
        centre, radius and ends."""
        if self.shape is None:
            return None
        from OCP.BRepAdaptor import BRepAdaptor_Curve
        from OCP.BRepExtrema import BRepExtrema_DistShapeShape
        from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeVertex
        from OCP.GeomAbs import GeomAbs_CurveType as C
        from OCP.TopAbs import TopAbs_EDGE
        from OCP.TopExp import TopExp_Explorer
        from OCP.TopoDS import TopoDS
        from OCP.gp import gp_Pnt
        if self._edges is None:
            # not where a round face is closed up: that is no edge anybody
            # sees, and it ends on the ones that are
            from OCP.BRepTools import BRepTools
            from OCP.TopAbs import TopAbs_FACE
            self._edges = []
            faces = TopExp_Explorer(self.shape, TopAbs_FACE)
            while faces.More():
                face = TopoDS.Face_s(faces.Current())
                faces.Next()
                ex = TopExp_Explorer(face, TopAbs_EDGE)
                while ex.More():
                    edge = TopoDS.Edge_s(ex.Current())
                    ex.Next()
                    if not BRepTools.IsReallyClosed_s(edge, face):
                        self._edges.append(edge)
        vertex = BRepBuilderAPI_MakeVertex(gp_Pnt(*p)).Vertex()
        best, found = 1e-3, None
        for edge in self._edges:
            dist = BRepExtrema_DistShapeShape(vertex, edge)
            if dist.IsDone() and dist.Value() < best:
                best, found = dist.Value(), edge
        if found is None:
            return None
        curve = BRepAdaptor_Curve(found)
        a, b = curve.FirstParameter(), curve.LastParameter()
        pa, pb = curve.Value(a), curve.Value(b)
        ends = ((pa.X(), pa.Y(), pa.Z()), (pb.X(), pb.Y(), pb.Z()))
        kind = curve.GetType()
        if kind == C.GeomAbs_Line:
            return {"kind": "line", "ends": ends}
        if kind == C.GeomAbs_Circle:
            circ = curve.Circle()
            c = circ.Location()
            axis = circ.Axis().Direction()
            return {"kind": "circle", "centre": (c.X(), c.Y(), c.Z()),
                    "radius": circ.Radius(), "ends": ends,
                    "axis": (axis.X(), axis.Y(), axis.Z()),
                    "closed": abs(b - a - 2 * math.pi) < 1e-7}
        return {"kind": "other"}


# ------------------------------------------------------------ sketches

class SketchWriter:
    """One reader sketch, written as an InventCraft sketch."""

    def __init__(self, name: str, frame: Frame, part: "PartWriter") -> None:
        self.name = name
        self.frame = frame
        self.part = part
        self.sk = Sketch(name=name)
        # its dimensions get names no parameter of the file has: the
        # file's d1 is not this sketch's first dimension
        self.sk.name_pool = lambda: part.taken
        self.origin = self.sk.ensure_origin_point()
        self.names: Dict[str, Tuple[str, int]] = {}
        self.count = {"l": 0, "a": 0, "c": 0, "s": 0, "e": 0, "p": 0}
        self.kinds: Dict[int, str] = {}
        self.curves: Dict[str, Dict[str, Any]] = {}   # for other sketches
        self.notes: List[str] = []
        self.constraints: List[Tuple[str, Dict[str, Any]]] = []
        self.dimensions: List[Dict[str, Any]] = []
        ox, oy = frame.local(0.0, 0.0)
        if math.hypot(ox, oy) < 1e-9:
            self.names["origin"] = ("p", self.origin)
        else:
            self.names["origin"] = ("p", self._point(ox, oy, fixed=True))

    # geometry ------------------------------------------------------
    def _point(self, x, y, fixed=False) -> int:
        pid = self.sk.add_point(x, y, fixed)
        return pid

    def point(self, ref: Any) -> int:
        """A point given by coordinates (a new one) or by name."""
        if isinstance(ref, (list, tuple)):
            x, y = self.frame.local(float(ref[0]), float(ref[1]))
            return self._point(x, y)
        kind, oid = self.lookup(ref)
        if kind != "p":
            raise Unsupported("%s: %r is not a point" % (self.name, ref))
        return oid

    def lookup(self, ref: Any) -> Tuple[str, int]:
        key = str(ref)
        if key in self.names:
            return self.names[key]
        raise Unsupported("%s: nothing named %r" % (self.name, ref))

    def _entity(self, kind, points, radius=0.0, construction=False,
                fit="") -> int:
        from inventcraft.core.sketch import Entity
        eid = self.sk._new_id()
        self.sk.entities[eid] = Entity(eid, kind, list(points),
                                       radius=float(radius),
                                       construction=bool(construction),
                                       fit=fit)
        return eid

    def _name_entity(self, prefix: str, eid: int, parts: Dict[str, int]
                     ) -> str:
        self.count[prefix] += 1
        key = "%s%d" % (prefix, self.count[prefix])
        self.names[key] = ("e", eid)
        for part, pid in parts.items():
            self.names["%s.%s" % (key, part)] = ("p", pid)
        return key

    def _projected_points(self, pids: List[int]) -> None:
        for pid in pids:
            self.count["p"] += 1
            self.names.setdefault("p%d" % self.count["p"], ("p", pid))

    def line(self, params) -> None:
        a, b = params["points"]
        pa, pb = self.point(a), self.point(b)
        eid = self._entity("line", [pa, pb],
                           construction=params.get("construction"))
        key = self._name_entity("l", eid, {"start": pa, "end": pb})
        self._remember(key, "line", [pa, pb])

    def circle(self, params) -> None:
        c = self.point(params["center"])
        eid = self._entity("circle", [c], params["radius"],
                           params.get("construction"))
        key = self._name_entity("c", eid, {"center": c})
        self._remember(key, "circle", [c], params["radius"])

    def arc(self, params) -> None:
        if params.get("center") is None:
            raise Unsupported("%s: an arc without a centre" % self.name)
        c = self.point(params["center"])
        s, e = self.point(params["start"]), self.point(params["end"])
        if params.get("clockwise"):
            s, e = e, s
        pc, ps = self.sk.points[c], self.sk.points[s]
        r = math.hypot(ps.x - pc.x, ps.y - pc.y)
        eid = self._entity("arc", [c, s, e], r, params.get("construction"))
        key = self._name_entity("a", eid, {"center": c, "start": s,
                                           "end": e})
        self._remember(key, "arc", [c, s, e], r)

    def ellipse(self, params) -> None:
        cx, cy = self.frame.local(*params["center"])
        mx, my = self.frame.local(*params["major"])
        c, m = self._point(cx, cy), self._point(mx, my)
        eid = self._entity("ellipse", [c, m], params["minor_radius"],
                           params.get("construction"))
        self._name_entity("e", eid, {"center": c})
        self._projected_points([c, m])

    def spline(self, params) -> None:
        """A NURBS by its control points, drawn as InventCraft's spline
        through points sampled on it: the ends are the file's points."""
        raw = params["points"]
        degree = int(params.get("degree", 3))
        knots = [float(k) for k in params.get("knots") or []]
        weights = params.get("weights")
        ctrl, ids = [], []
        for ref in raw:
            if isinstance(ref, (list, tuple)):
                xy = self.frame.local(float(ref[0]), float(ref[1]))
                ids.append(None)
                ctrl.append(xy)
            else:
                pid = self.point(ref)
                p = self.sk.points[pid]
                ids.append(pid)
                ctrl.append((p.x, p.y))
        samples = _nurbs_samples(ctrl, degree, knots, weights)
        first = ids[0] if ids[0] is not None else self._point(*samples[0])
        last = ids[-1] if ids[-1] is not None else self._point(*samples[-1])
        inner = [self._point(x, y) for x, y in samples[1:-1]]
        eid = self._entity("spline", [first] + inner + [last],
                           construction=params.get("construction"),
                           fit="through")
        self._name_entity("s", eid, {})
        # every control point given by numbers took a p-number
        for ref, pid in zip(raw, ids):
            if pid is None:
                x, y = self.frame.local(float(ref[0]), float(ref[1]))
                self._projected_points([self._point(x, y, fixed=True)])

    def free_point(self, params) -> None:
        x, y = self.frame.local(*params["point"])
        pid = self._point(x, y)
        if params.get("id"):
            self.names[str(params["id"])] = ("p", pid)

    def project(self, params) -> None:
        construction = bool(params.get("construction"))
        for ref in params.get("refs") or []:
            if "axis" in ref:
                self._project_axis(str(ref["axis"]).upper())
            elif "edge" in ref:
                # on the model as it stands at this point of the history:
                # a later cut may have shortened the edge on the finished
                # solid, and then the profile no longer closes
                found = None
                now = self.part.model_now()
                if now is not None:
                    found = now.edge_at(ref["edge"])
                if found is None or found["kind"] == "other":
                    found = self.part.stored.edge_at(ref["edge"])
                if found is None or found["kind"] == "other":
                    raise Unsupported("%s: a projected edge is not on the "
                                      "stored solid" % self.name)
                self._project_curve(found, construction)
            elif "sketch" in ref:
                other = self.part.sketches.get(str(ref["sketch"]))
                curve = other.curves.get("%s" % ref.get("curve")) \
                    if other else None
                if curve is None:
                    raise Unsupported("%s: a curve projected from %s is "
                                      "not known" % (self.name,
                                                     ref["sketch"]))
                self._project_curve(curve, construction)
            else:
                raise Unsupported("%s: a projection of %s" % (
                    self.name, sorted(ref)))

    def _project_axis(self, axis: str) -> None:
        d = {"X": (1.0, 0, 0), "Y": (0, 1.0, 0), "Z": (0, 0, 1.0)}[axis]
        a = self.frame.from3d((0.0, 0.0, 0.0))
        b = self.frame.from3d(d)
        dx, dy = b[0] - a[0], b[1] - a[1]
        n = math.hypot(dx, dy)
        if n < 1e-9:
            raise Unsupported("%s: the %s axis is seen end on"
                              % (self.name, axis))
        dx, dy = dx / n, dy / n
        pa = self._point(a[0] - 100 * dx, a[1] - 100 * dy, fixed=True)
        pb = self._point(a[0] + 100 * dx, a[1] + 100 * dy, fixed=True)
        eid = self._entity("line", [pa, pb], construction=True)
        self._name_entity("l", eid, {"start": pa, "end": pb})
        self._projected_points([pa, pb])

    def _project_curve(self, curve: Dict[str, Any], construction) -> None:
        if curve["kind"] == "line":
            a, b = (self.frame.from3d(p) for p in curve["ends"])
            pa = self._point(*a, fixed=True)
            pb = self._point(*b, fixed=True)
            eid = self._entity("line", [pa, pb], construction=construction)
            self._name_entity("l", eid, {"start": pa, "end": pb})
            self._projected_points([pa, pb])
            return
        if abs(abs(_dot(_unit(curve["axis"]), self.frame.n)) - 1) > 1e-6:
            raise Unsupported("%s: a round edge projected at a slant"
                              % self.name)
        c = self._point(*self.frame.from3d(curve["centre"]), fixed=True)
        if curve.get("closed"):
            eid = self._entity("circle", [c], curve["radius"], construction)
            self._name_entity("c", eid, {"center": c})
            self._projected_points([c])
            return
        s = self._point(*self.frame.from3d(curve["ends"][0]), fixed=True)
        e = self._point(*self.frame.from3d(curve["ends"][1]), fixed=True)
        # anticlockwise in this sketch: the circle's axis along its normal
        if _dot(_unit(curve["axis"]), self.frame.n) < 0:
            s, e = e, s
        eid = self._entity("arc", [c, s, e], curve["radius"], construction)
        self._name_entity("a", eid, {"center": c, "start": s, "end": e})
        self._projected_points([c, s, e])

    def _remember(self, key, kind, pids, radius=0.0) -> None:
        """A drawn curve, in model space, for a later sketch that
        projects it (``{sketch, curve}``)."""
        pts = []
        for pid in pids:
            p = self.sk.points[pid]
            o, x, y = self.frame.ours
            pts.append(_add(o, _add(_mul(x, p.x), _mul(y, p.y))))
        if kind == "line":
            self.curves[key] = {"kind": "line", "ends": tuple(pts)}
        elif kind == "circle":
            self.curves[key] = {"kind": "circle", "centre": pts[0],
                                "radius": radius, "axis": self.frame.n,
                                "closed": True}
        else:
            self.curves[key] = {"kind": "circle", "centre": pts[0],
                                "radius": radius, "axis": self.frame.n,
                                "closed": False, "ends": (pts[1], pts[2])}

    # constraints ----------------------------------------------------
    def constraint(self, kind: str, params: Dict[str, Any]) -> None:
        self.constraints.append((kind, params))

    def dimension(self, params: Dict[str, Any]) -> None:
        self.dimensions.append(params)

    def _p(self, ref) -> int:
        kind, oid = self.lookup(ref)
        if kind != "p":
            raise Unsupported("not a point")
        return oid

    def _e(self, ref) -> int:
        kind, oid = self.lookup(ref)
        if kind != "e":
            raise Unsupported("not an entity")
        return oid

    def _is_point(self, ref) -> bool:
        return self.lookup(ref)[0] == "p"

    def _apply_constraint(self, kind: str, prm: Dict[str, Any]) -> None:
        add = self.sk.add_constraint
        if kind == "coincident":
            a, b = prm["a"], prm["b"]
            if self._is_point(a) and self._is_point(b):
                if self._p(a) != self._p(b):
                    add("coincident", points=[self._p(a), self._p(b)])
            elif self._is_point(a) or self._is_point(b):
                p, e = (a, b) if self._is_point(a) else (b, a)
                ent = self.sk.entities[self._e(e)]
                if self._p(p) in ent.points:
                    return
                add("point_on", points=[self._p(p)], entities=[self._e(e)])
            else:
                raise Unsupported("coincident between two curves")
        elif kind == "horizontal_vertical":
            mode = prm.get("mode", "horizontal")
            if mode not in ("horizontal", "vertical"):
                raise Unsupported("horizontal_vertical %s" % mode)
            if self.frame.name:
                mode = self._turned(mode)
            if "line" in prm:
                add(mode, entities=[self._e(prm["line"])])
            else:
                a, b = prm["points"]
                add(mode, points=[self._p(a), self._p(b)])
        elif kind in ("parallel", "perpendicular", "equal", "tangent",
                      "concentric", "collinear"):
            add(kind, entities=[self._e(prm["a"]), self._e(prm["b"])])
        elif kind == "midpoint":
            add("midpoint", points=[self._p(prm["point"])],
                entities=[self._e(prm["line"])])
        elif kind == "fix":
            for ref in prm.get("entities") or []:
                k, oid = self.lookup(ref)
                pids = [oid] if k == "p" else self.sk.entities[oid].points
                for pid in pids:
                    self.sk.points[pid].fixed = True
        elif kind == "symmetry":
            a, b, line = prm["a"], prm["b"], self._e(prm["line"])
            if self._is_point(a) and self._is_point(b):
                add("symmetric", points=[self._p(a), self._p(b)],
                    entities=[line])
                return
            ea, eb = self.sk.entities[self._e(a)], \
                self.sk.entities[self._e(b)]
            if ea.kind in ("circle", "arc") and eb.kind in ("circle", "arc"):
                add("symmetric", points=[ea.points[0], eb.points[0]],
                    entities=[line])
                add("equal", entities=[ea.id, eb.id])
                return
            if ea.kind == "line" and eb.kind == "line":
                for pa, pb in self._mirror_pairs(ea.points, eb.points, line):
                    add("symmetric", points=[pa, pb], entities=[line])
                return
            raise Unsupported("symmetry of %s and %s" % (ea.kind, eb.kind))
        else:
            raise Unsupported("constraint %s" % kind)

    def _turned(self, mode: str) -> str:
        """Horizontal in the reader's axes, in ours: the same, or swapped
        when our plane's x runs along the reader's y."""
        ax = self.frame.ours[1]
        if abs(abs(_dot(ax, self.frame.x)) - 1) < 1e-9:
            return mode
        if abs(abs(_dot(ax, self.frame.y)) - 1) < 1e-9:
            return "vertical" if mode == "horizontal" else "horizontal"
        raise Unsupported("horizontal on a turned plane")

    def _mirror_pairs(self, pa, pb, line):
        m = self.sk.entities[line].points
        l0, l1 = self.sk.points[m[0]], self.sk.points[m[1]]
        dx, dy = l1.x - l0.x, l1.y - l0.y
        n = math.hypot(dx, dy) or 1.0
        dx, dy = dx / n, dy / n

        def mirror(pid):
            p = self.sk.points[pid]
            t = (p.x - l0.x) * dx + (p.y - l0.y) * dy
            fx, fy = l0.x + t * dx, l0.y + t * dy
            return (2 * fx - p.x, 2 * fy - p.y)

        out = []
        for a in pa:
            mx, my = mirror(a)
            b = min(pb, key=lambda q: math.hypot(
                self.sk.points[q].x - mx, self.sk.points[q].y - my))
            out.append((a, b))
        return out

    def _apply_dimension(self, prm: Dict[str, Any], scope) -> None:
        ents = list(prm.get("entities") or [])
        value = str(prm["value"])
        want = scope.get(value)
        kind = prm.get("type", "")
        add = self.sk.add_constraint
        if kind == "radius":
            cid = add("radius", entities=[self._e(ents[0])])
        elif kind == "diameter":
            cid = add("diameter", entities=[self._e(ents[0])])
        elif kind == "angle":
            cid = add("angle", entities=[self._e(e) for e in ents])
        elif len(ents) == 1:
            e = self.sk.entities[self._e(ents[0])]
            if e.kind != "line":
                raise Unsupported("a length of a %s" % e.kind)
            cid = add("distance", points=list(e.points))
        elif kind in ("horizontal", "vertical"):
            if self.frame.name:
                kind = self._turned(kind)
            pa, pb = self._p(ents[0]), self._p(ents[1])
            cid = add("distance_x" if kind == "horizontal" else
                      "distance_y", points=[pa, pb])
        else:
            a, b = ents
            if self._is_point(a) and self._is_point(b):
                cid = add("distance", points=[self._p(a), self._p(b)])
            else:
                p, e = (a, b) if self._is_point(a) else (b, a)
                if self._is_point(e):
                    raise Unsupported("distance")
                if not self._is_point(p):
                    # two lines: the first one's start to the other
                    p = "%s.start" % p
                line = self.sk.entities[self._e(e)]
                if line.kind != "line":
                    raise Unsupported("a distance to a %s" % line.kind)
                cid = add("distance_pl",
                          points=[self._p(p)] + list(line.points))
        c = self.sk.constraints[cid]
        measured = self.sk.measure(c)
        if want is not None and kind == "angle" and \
                abs(measured - want) > 1e-4:
            # the other of the angles two lines make
            for flip in (True,):
                c.flip = flip
                if abs(self.sk.measure(c) - want) < 1e-4:
                    measured = want
                    break
            else:
                c.flip = False
            if abs(measured - want) > 1e-4 and len(c.entities) == 2:
                c.entities.reverse()
                c.flip = False
                measured = self.sk.measure(c)
        if want is None or abs(measured - want) > 1e-4 * max(1.0, abs(want)):
            # it does not measure what its parameter says: left out, as
            # the reader leaves out what would fight the others
            del self.sk.constraints[cid]
            self.dropped += 1
            return
        c.expression = value
        c.value = want

    def finish(self, scope: Dict[str, float]) -> Dict[str, Any]:
        """The sketch, constrained as far as it keeps its shape."""
        self.dropped = 0
        for kind, prm in self.constraints:
            try:
                self._apply_constraint(kind, prm)
            except (Unsupported, KeyError, IndexError):
                self.dropped += 1
        for prm in self.dimensions:
            try:
                self._apply_dimension(prm, scope)
            except (Unsupported, KeyError, IndexError, ValueError):
                self.dropped += 1
        # the file keeps the sketch solved: nothing is to be moved, only
        # asked whether what was read says the same.  Solving instead took
        # minutes in a sketch of a few hundred curves
        against = [cid for cid, off in self.sk.errors(scope).items()
                   if off > SAME]
        for cid in against:
            del self.sk.constraints[cid]
        self.dropped += len(against)
        if self.dropped:
            self.notes.append("%s: %d constraint(s) left out" % (
                self.name, self.dropped))
        self.sk.name_pool = None
        self.part.taken.update(c.name for c in self.sk.constraints.values()
                               if c.name)
        return self.sk.to_dict()


def _nurbs_samples(ctrl, degree, knots, weights) -> List[Tuple[float, float]]:
    """Points along a 2D NURBS, enough of them that a spline through them
    is the same curve to well under a micron for a conic."""
    from OCP.Geom2d import Geom2d_BSplineCurve
    from OCP.TColgp import TColgp_Array1OfPnt2d
    from OCP.TColStd import TColStd_Array1OfInteger, TColStd_Array1OfReal
    from OCP.gp import gp_Pnt2d
    uniq, mult = [], []
    for k in knots:
        if uniq and abs(k - uniq[-1]) < 1e-12:
            mult[-1] += 1
        else:
            uniq.append(k)
            mult.append(1)
    poles = TColgp_Array1OfPnt2d(1, len(ctrl))
    for i, (x, y) in enumerate(ctrl, start=1):
        poles.SetValue(i, gp_Pnt2d(x, y))
    kn = TColStd_Array1OfReal(1, len(uniq))
    mu = TColStd_Array1OfInteger(1, len(mult))
    for i, (k, m) in enumerate(zip(uniq, mult), start=1):
        kn.SetValue(i, k)
        mu.SetValue(i, m)
    if weights:
        w = TColStd_Array1OfReal(1, len(weights))
        for i, v in enumerate(weights, start=1):
            w.SetValue(i, float(v))
        curve = Geom2d_BSplineCurve(poles, w, kn, mu, degree)
    else:
        curve = Geom2d_BSplineCurve(poles, kn, mu, degree)
    spans = max(1, len(uniq) - 1)
    n = max(8, 8 * spans)
    t0, t1 = curve.FirstParameter(), curve.LastParameter()
    out = []
    for i in range(n + 1):
        p = curve.Value(t0 + (t1 - t0) * i / n)
        out.append((p.X(), p.Y()))
    return out


# -------------------------------------------------------------- a part

SKIPPED = ("document.metadata.set", "component.create",
           "component.metadata.set", "browser.visibility",
           "construct.plane.three_points", "construct.axis.two_points",
           "construct.point", "timeline.rename")


class PartWriter:
    """A whole part: parameters, sketches and features as build steps."""

    def __init__(self, data: Dict[str, Any], stored_shape,
                 faces: Optional[Dict[str, Any]] = None) -> None:
        self.data = data
        self.faces = dict(faces or {})
        self.stored = Stored(stored_shape)
        self.steps: List[Dict[str, Any]] = []
        self.sketches: Dict[str, SketchWriter] = {}
        self.sketch_ids: Dict[str, str] = {}
        self.notes: List[str] = []
        self.params: Dict[str, str] = {}
        # every parameter and dimension name used so far
        self.taken: set = set()
        self.bodies = 0
        self.axes = 0
        # the piece each split cuts off, by its name, and that split
        self.cut_off: Dict[str, Dict[str, Any]] = {}
        self.solid = False
        self.current: Optional[SketchWriter] = None
        self.properties: Dict[str, str] = {}
        self.planes = 0

    def model_now(self) -> Optional["Stored"]:
        """The solid the steps written so far build, once per length.
        The part is kept and only what was added since is built on it:
        from nothing every time, a long part took minutes."""
        key = len(self.steps)
        if getattr(self, "_now", (None,))[0] == key:
            return self._now[1]
        found = None
        if any(s["op"] in SOLID for s in self.steps):
            try:
                from inventcraft.bridge import ops
                if getattr(self, "_trial", None) is None:
                    from inventcraft.bridge.workspace import Workspace
                    ws = Workspace()
                    self._trial = [ws, ops.call(ws, "new_document",
                                                {})["doc"], 0, {}]
                ws, doc, built, ids = self._trial
                if built >= 0:
                    done = ops.call(ws, "build", {"doc": doc, "ops": [
                        _with_ids(s, ids) for s in self.steps[built:]]})
                    if done.get("ok") is False:
                        self._trial[2] = -1     # nor will any later one
                    else:
                        self._trial[2] = key
                        ids.update((c["op_id"], c["id"]) for c in
                                   done["created"] if c.get("op_id"))
                        shape = ws.get(doc).document.shape
                        if shape is not None:
                            found = Stored(shape)
            except Exception:                           # noqa: BLE001
                self._trial = [None, "", -1, {}]
                found = None
        self._now = (key, found)
        return found

    def scope(self) -> Dict[str, float]:
        from inventcraft.core.params import ParameterTable
        table = ParameterTable()
        for name, expr in self.params.items():
            table.add(name, expr)
        return table.scope()

    def write(self) -> List[Dict[str, Any]]:
        for n, cmd in enumerate(self.data.get("commands") or []):
            name, prm = cmd["command"], cmd.get("params") or {}
            try:
                self.command(name, prm)
            except Unsupported:
                raise
            except Exception as exc:                    # noqa: BLE001
                raise Unsupported("%s: %s" % (name, exc)) from exc
        if self.current is not None:
            self.finish_sketch()
        return self.steps

    def command(self, name: str, prm: Dict[str, Any]) -> None:
        if name in SKIPPED:
            if name == "component.metadata.set":
                self.properties = _properties(prm)
            return
        if name == "parameters.add":
            expr = _expression(prm["expression"])
            self.params[str(prm["name"])] = expr
            self.taken.add(str(prm["name"]))
            self.steps.append({"op": "parameter", "name": str(prm["name"]),
                               "value": expr})
            return
        if name.startswith("sketch."):
            self.sketch_command(name[7:], prm)
            return
        if self.current is not None:
            self.finish_sketch()
        handler = getattr(self, "_" + name.replace(".", "_"), None)
        if handler is None:
            raise Unsupported(_what(name))
        handler(prm)

    # sketches -------------------------------------------------------
    def sketch_command(self, what: str, prm: Dict[str, Any]) -> None:
        if what == "create":
            if self.current is not None:
                self.finish_sketch()
            self.current = SketchWriter(
                str(prm["name"]),
                Frame(prm["plane"], self.stored,
                      self.faces.get(str(prm["name"]))), self)
            return
        if what in ("create3d", "arc3d", "line3d", "spline3d"):
            raise Unsupported("3D sketches")
        sk = self.current
        if sk is None:
            raise Unsupported("sketch.%s outside a sketch" % what)
        if what == "finish":
            self.finish_sketch()
        elif what == "line":
            sk.line(prm)
        elif what == "arc.center_point":
            sk.arc(prm)
        elif what == "circle.center":
            sk.circle(prm)
        elif what == "point":
            sk.free_point(prm)
        elif what == "ellipse":
            sk.ellipse(prm)
        elif what == "spline.control_knots":
            sk.spline(prm)
        elif what == "project":
            sk.project(prm)
        elif what == "dimension":
            sk.dimension(prm)
        elif what.startswith("constraint."):
            sk.constraint(what[11:], prm)
        else:
            raise Unsupported("sketch %s" % what)

    def finish_sketch(self) -> None:
        sk = self.current
        self.current = None
        raw = sk.finish(self.scope())
        sid = "sk%d" % (len(self.sketches) + 1)
        self.sketches[sk.name] = sk
        self.sketch_ids[sk.name] = sid
        self.notes += sk.notes
        self.steps.append({"op": "sketch", "id": sid, "name": sk.name,
                           "plane": sk.frame.plane(), "sketch": raw})

    def _sketch(self, name: str) -> Tuple[str, SketchWriter]:
        if name not in self.sketches:
            raise Unsupported("no sketch %s" % name)
        return "$" + self.sketch_ids[name], self.sketches[name]

    def _profiles(self, prm) -> Tuple[str, SketchWriter, List[list]]:
        ref, sk = self._sketch(str(prm["sketch"]))
        out = []
        for p in prm.get("profiles") or []:
            if "point" not in p:
                raise Unsupported("a profile picked by %s" % sorted(p))
            u, v = sk.frame.local(*p["point"])
            out.append({"sketch": ref, "at": [round(u, 9), round(v, 9)]})
        if not out:
            raise Unsupported("an extrusion of no profile")
        return ref, sk, out

    def _body(self, step, prm) -> None:
        op = prm.get("operation", "new")
        if op not in ("new", "join", "cut", "intersect"):
            raise Unsupported("operation %s" % op)
        step["operation"] = op
        if prm.get("body_name"):
            step["body_name"] = str(prm["body_name"])
        elif op == "new":
            self.bodies += 1
            step["body_name"] = "Solid%d" % self.bodies
        if prm.get("targets"):
            step["solids"] = [str(t) for t in prm["targets"]]

    # features -------------------------------------------------------
    def _solid_extrude(self, prm) -> None:
        ref, sk, profiles = self._profiles(prm)
        step = {"op": "extrude", "name": str(prm["name"]), "sketch": ref,
                "profiles": profiles}
        self._body(step, prm)
        way = prm.get("direction", "positive")
        if way not in ("positive", "negative", "symmetric"):
            raise Unsupported("an extrusion %s" % way)
        if prm.get("through_all"):
            reach = round(self.stored.reach, 3)
            if way == "symmetric":
                step.update(extent="symmetric", distance=2 * reach)
            else:
                step.update(extent="distance", distance=reach,
                            reversed=way == "negative")
        elif prm.get("to") is not None and (prm.get("from") is not None
                                             or not self.solid):
            # from a plane to a plane (a Content Center bar between its
            # start and end planes): how far each is along the normal
            n, o = sk.frame.n, sk.frame.o
            far = _dot(_sub(prm["to"], o), n)
            near = _dot(_sub(prm["from"], o), n) \
                if prm.get("from") is not None else 0.0
            lo, hi = min(near, far), max(near, far)
            if abs(lo) < 1e-9 or abs(hi) < 1e-9:
                d = hi - lo
                step.update(extent="distance", distance=round(d, 9),
                            reversed=hi < 1e-9)
            elif lo < 0 < hi:
                step.update(extent="asymmetric", distance=round(hi, 9),
                            distance2=round(-lo, 9))
            else:
                raise Unsupported("an extrusion that starts off its sketch")
        elif prm.get("to") is not None and not prm.get("taper") and \
                self._level(prm["to"], sk.frame.n):
            far = _dot(_sub(prm["to"], sk.frame.o), sk.frame.n)
            step.update(extent="distance", distance=round(abs(far), 9),
                        reversed=far < 0)
        elif prm.get("to") is not None:
            step.update(extent="to_plane", reversed=way == "negative",
                        extend_face=True,
                        to_ref={"faces": {"near": list(prm["to"]),
                                          "count": 1}})
        elif "distance" in prm:
            step["distance"] = str(prm["distance"])
            if way == "symmetric":
                step["extent"] = "symmetric"
            elif prm.get("distance2"):
                step.update(extent="asymmetric", reversed=way == "negative",
                            distance2=str(prm["distance2"]))
            else:
                step.update(extent="distance", reversed=way == "negative")
        else:
            raise Unsupported("an extrusion of %s" % sorted(prm))
        if prm.get("taper"):
            step["taper"] = str(prm["taper"])
        if prm.get("from") is not None and step.get("extent") not in (
                "distance", "asymmetric"):
            raise Unsupported("an extrusion from a face")
        self.steps.append(step)
        self.solid = self.solid or step["operation"] in ("new", "join")

    def _level(self, point, normal) -> bool:
        """Whether an extrusion up to ``point`` ends in the plane through
        it: the point is on a flat face square to it, or beside the part
        on no face at all, as the reader gives a plane."""
        for model in (self.stored, None):
            model = model or self.model_now()
            if model is None:
                continue
            flat = model.face_normal(point)
            if flat is not None:
                return abs(abs(_dot(flat, normal)) - 1) < 1e-9
            if model.on_face(point):
                return False
        return True

    def _solid_revolve(self, prm) -> None:
        ref, sk, profiles = self._profiles(prm)
        step = {"op": "revolve", "name": str(prm["name"]), "sketch": ref,
                "profiles": profiles, "angle": str(prm.get("angle", "360"))}
        about = prm["axis"]
        if isinstance(about, dict) or str(about).upper() in ("X", "Y", "Z"):
            step["axis"] = "axis:" + self._axis_line(about)
        else:
            kind, axis = sk.lookup(about)
            if kind != "e" or sk.sk.entities[axis].kind != "line":
                raise Unsupported("a revolve about %r" % about)
            step.update(axis="entity", axis_entity=axis)
        if prm.get("direction") == "symmetric":
            step["extent"] = "symmetric"
        elif prm.get("direction") == "negative":
            step["reversed"] = True
        self._body(step, prm)
        self.steps.append(step)
        self.solid = self.solid or step["operation"] in ("new", "join")

    def _edges(self, prm) -> List[Dict[str, Any]]:
        pts = prm.get("edges") or []
        if not pts:
            raise Unsupported("a feature on no edges")
        return [{"near": [float(v) for v in p], "count": 1} for p in pts]

    def _solid_fillet(self, prm) -> None:
        self.steps.append({"op": "fillet", "name": str(prm["name"]),
                           "radius": str(prm["radius"]),
                           "edges": self._edges(prm)})

    def _solid_chamfer(self, prm) -> None:
        if "distance2" in prm or "angle" in prm:
            raise Unsupported("a chamfer of two sizes")
        self.steps.append({"op": "chamfer", "name": str(prm["name"]),
                           "distance": str(prm["distance"]),
                           "edges": self._edges(prm)})

    def _solid_hole(self, prm) -> None:
        ref, sk = self._sketch(str(prm["sketch"]))
        points = []
        for q in prm.get("points") or []:
            points.append(sk.lookup(q)[1])
        kind = prm.get("type", "simple")
        step = {"op": "hole", "name": str(prm["name"]), "sketch": ref,
                "points": points, "diameter": str(prm["diameter"])}
        if kind in ("simple", "drilled"):
            step["hole_type"] = "simple"
        elif kind == "counterbore":
            step.update(hole_type="counterbore",
                        cb_diameter=str(prm["cb_diameter"]),
                        cb_depth=str(prm["cb_depth"]))
        elif kind == "countersink":
            step.update(hole_type="countersink",
                        cb_diameter=str(prm["cs_diameter"]),
                        cs_angle=str(prm["cs_angle"]))
        else:
            raise Unsupported("a %s hole" % kind)
        if prm.get("depth"):
            step.update(through=False, depth=str(prm["depth"]))
        else:
            step["through"] = True
        if prm.get("tip_angle") and prm.get("depth"):
            step["tip"] = str(prm["tip_angle"])
        d = prm.get("direction")
        if d is not None:
            # InventCraft drills against the sketch's normal
            step["flip"] = _dot(_unit(d), sk.frame.n) > 0
        if prm.get("targets"):
            step["solids"] = [str(t) for t in prm["targets"]]
        self.steps.append(step)

    def _axis_line(self, axis) -> str:
        """The name of an axis along that line: one of the part's own when
        it is, else a work axis where two planes meet."""
        if isinstance(axis, str):
            return axis.upper()
        at = tuple(float(v) for v in axis["origin"])
        d = _unit(tuple(float(v) for v in (axis.get("dir")
                                           or axis["direction"])))
        off = _sub(at, _mul(d, _dot(at, d)))
        if math.sqrt(_dot(off, off)) < 1e-9:
            for name, along in (("X", (1.0, 0, 0)), ("Y", (0, 1.0, 0)),
                                ("Z", (0, 0, 1.0))):
                if _dot(d, along) > 1 - 1e-12:
                    return name
        self.axes += 1
        name = "Axis %d" % self.axes
        side = _unit(_cross(d, (0, 0, 1.0) if abs(d[2]) < 0.9
                            else (1.0, 0, 0)))
        other = _cross(d, side)
        for which, normal, xdir in (("A", side, d), ("B", other, d)):
            self.steps.append({
                "op": "workplane", "mode": "placed",
                "id": "ax%d%s" % (self.axes, which.lower()),
                "name": "%s plane %s" % (name, which), "origin": list(at),
                "normal": list(normal), "xdir": list(xdir)})
        self.steps.append({"op": "workaxis", "name": name, "mode": "planes",
                           "plane_a": "%s plane A" % name,
                           "plane_b": "%s plane B" % name})
        return name

    def _along(self, d) -> Tuple[str, bool]:
        """The axis to pattern along, and whether the other way."""
        d = _unit(tuple(float(v) for v in d))
        for name, axis in (("X", (1, 0, 0)), ("Y", (0, 1, 0)),
                           ("Z", (0, 0, 1))):
            dot = _dot(d, axis)
            if abs(abs(dot) - 1) < 1e-9:
                return name, dot < 0
        return self._axis_line({"origin": (0, 0, 0), "dir": d}), False

    def _solid_sweep(self, prm) -> None:
        ref, _sk, profiles = self._profiles(prm)
        path, sk = self._sketch(str(prm["path_sketch"]))
        known = ("sketch", "profiles", "exact_regions", "path_sketch",
                 "path", "name", "operation", "body_name", "targets")
        more = sorted(k for k in prm if k not in known and prm[k])
        if more:
            raise Unsupported("a sweep with %s" % ", ".join(more))
        step = {"op": "sweep", "name": str(prm["name"]), "sketch": ref,
                "profiles": profiles, "path_id": path,
                "path": ["%s.#e%d" % (path, sk.lookup(c)[1])
                         for c in prm["path"]]}
        self._body(step, prm)
        self.steps.append(step)
        self.solid = True

    def _solid_loft(self, prm) -> None:
        known = ("sections", "name", "operation", "body_name", "targets",
                 "exact_regions")
        more = sorted(k for k in prm if k not in known and prm[k])
        if more:
            raise Unsupported("a loft with %s" % ", ".join(more))
        sections, profiles = [], []
        for one in prm["sections"]:
            ref, _sk, got = self._profiles(one)
            if len(got) != 1:
                raise Unsupported("a loft through a section of several "
                                  "regions")
            sections.append(ref)
            profiles += got
        step = {"op": "loft", "name": str(prm["name"]), "sections": sections,
                "profiles": profiles}
        self._body(step, prm)
        self.steps.append(step)
        self.solid = True

    def _solid_split_body(self, prm) -> None:
        if not isinstance(prm.get("plane"), dict):
            raise Unsupported("a split along a curve")
        self.steps.append({
            "op": "split", "name": str(prm["name"]), "mode": "solid",
            "solids": [str(prm["body"])], "keep": "both",
            "plane": self._plane(prm["plane"], "Split plane")})
        self.cut_off[str(prm.get("body_name") or "")] = self.steps[-1]

    def _solid_remove(self, prm) -> None:
        for body in prm["bodies"]:
            split = self.cut_off.pop(str(body), None)
            if split is None or split is not self.steps[-1]:
                raise Unsupported("a removed body")
            # Inventor's Trim Solid, which is what the file had
            split["keep"] = "front"

    def _solid_pattern_circular(self, prm) -> None:
        about = self._axis_line(prm["axis"])
        step = {"op": "pattern", "name": str(prm["name"]),
                "mode": "circular", "axis": about,
                "count1": str(prm["count"]),
                "flip1": bool(prm.get("reversed"))}
        if prm.get("angle") in (None, ""):
            step["full_circle"] = True
        else:
            # the reader gives a whole turn as an angle too, and shares it
            # out evenly then
            angle = self.value(prm["angle"])
            step.update(full_circle=abs(abs(angle) - 360) < 1e-9,
                        angle=_expression(prm["angle"]))
            if step["full_circle"] and angle < 0:
                step["flip1"] = not step["flip1"]
        self._copied(step, prm)
        self.steps.append(step)

    def _copied(self, step, prm) -> None:
        if prm.get("bodies"):
            step.update(of="bodies", bodies=[str(b) for b in prm["bodies"]],
                        copies="join" if prm.get("join") else "new")
        else:
            step["parents"] = [str(f) for f in prm["features"]]

    def value(self, expression) -> float:
        """What an expression of the file comes to."""
        from inventcraft.core.params import evaluate
        scope = self.scope()
        got = scope.get(str(expression))
        return float(got if got is not None
                     else evaluate(_expression(expression), scope))

    def _plane(self, plane, called: str = "Mirror plane") -> str:
        if isinstance(plane, str):
            key = plane.upper()
            if key in ("XY", "XZ", "YZ"):
                return key
            raise Unsupported("a mirror in %s" % plane)
        self.planes += 1
        wid = "mp%d" % self.planes
        normal = _unit(tuple(float(v) for v in plane["normal"]))
        xdir = _cross(normal, (0, 0, 1.0))
        if math.sqrt(_dot(xdir, xdir)) < 1e-6:
            xdir = (1.0, 0.0, 0.0)
        self.steps.append({"op": "workplane", "id": wid, "mode": "placed",
                           "name": "%s %d" % (called, self.planes),
                           "origin": [float(v) for v in plane["origin"]],
                           "normal": list(normal), "xdir": list(_unit(xdir))})
        return "$" + wid

    def _solid_mirror(self, prm) -> None:
        step = {"op": "mirror", "name": str(prm["name"]),
                "plane": self._plane(prm["plane"])}
        if prm.get("bodies"):
            if not prm.get("combine"):
                raise Unsupported("a mirrored solid kept apart")
            step.update(scope="body", solids=[str(b) for b in prm["bodies"]])
        else:
            step["parents"] = [str(f) for f in prm["features"]]
        self.steps.append(step)

    def _solid_pattern_rectangular(self, prm) -> None:
        step = {"op": "pattern", "name": str(prm["name"]),
                "mode": "rectangular",
                "count1": str(prm["count1"]),
                "spacing1": str(prm["spacing1"])}
        self._copied(step, prm)
        step["dir1"], step["flip1"] = self._along(prm["dir1"])
        if prm.get("count2"):
            step["count2"] = str(prm["count2"])
            step["spacing2"] = str(prm["spacing2"])
            step["dir2"], step["flip2"] = self._along(prm["dir2"])
        self.steps.append(step)

    # solids and faces moved about ------------------------------------
    def _solid_combine(self, prm) -> None:
        self.steps.append({"op": "combine", "name": str(prm["name"]),
                           "base": str(prm["target"]),
                           "tools": [str(t) for t in prm["tools"]],
                           "operation": str(prm.get("operation", "join")),
                           "keep_tools": bool(prm.get("keep_tools"))})

    def _solid_move(self, prm) -> None:
        step = {"op": "move", "name": str(prm["name"]),
                "solids": [str(b) for b in prm["bodies"]]}
        go = [_expression(v) for v in prm.get("translate") or ("0",) * 3]
        if prm.get("angle") not in (None, "", 0):
            angle = self.value(prm["angle"])
            turn, back = _turn(prm["axis"], prm.get("origin") or (0, 0, 0),
                               angle)
            for key, value in zip(("rx", "ry", "rz"), turn):
                step[key] = _number(value)
            go = [v if abs(by) < 1e-12 else "%s + (%s)" % (v, _number(by))
                  for v, by in zip(go, back)]
        step.update(zip(("dx", "dy", "dz"), go))
        self.steps.append(step)

    def _faces(self, points) -> Dict[str, Any]:
        return {"faces": [{"near": [float(v) for v in p], "count": 1}
                          for p in points]}

    def _solid_transform_face(self, prm) -> None:
        if prm.get("angle") not in (None, "", 0):
            raise Unsupported("a turned face")
        step = {"op": "direct", "mode": "move", "name": str(prm["name"]),
                "refs": self._faces([prm["face"]])}
        step.update(zip(("dx", "dy", "dz"), (
            _expression(v) if isinstance(v, str) else _number(v)
            for v in prm["translate"])))
        self.steps.append(step)

    def _solid_offset_face(self, prm) -> None:
        self.steps.append({"op": "direct", "mode": "size",
                           "name": str(prm["name"]),
                           "refs": self._faces(prm["faces"]),
                           "distance": _expression(prm["distance"])})

    def _face_delete(self, prm) -> None:
        self.steps.append({"op": "direct", "mode": "delete",
                           "name": str(prm["name"]),
                           "refs": self._faces(prm["faces"])})

    def _solid_shell(self, prm) -> None:
        faces = prm.get("faces") or []
        step = {"op": "shell", "name": str(prm["name"]),
                "thickness": str(prm["thickness"])}
        if faces:
            step["refs"] = {"faces": [{"near": [float(v) for v in p],
                                       "count": 1} for p in faces]}
        self.steps.append(step)


def _with_ids(value, ids: Dict[str, int]):
    """A step with what it says of earlier ones by their names in the same
    build said by the features they became."""
    if isinstance(value, dict):
        return {k: v if k in ("id", "name") else _with_ids(v, ids)
                for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_with_ids(v, ids) for v in value]
    if isinstance(value, str) and value.startswith("$"):
        name, _dot_, rest = value[1:].partition(".")
        if name in ids and rest.startswith("#e"):
            return [ids[name], int(rest[2:])]
        return ids.get(value[1:], value)
    return value


def _number(v: float) -> str:
    return ("%.9f" % float(v)).rstrip("0").rstrip(".") or "0"


def _turn(axis, origin, angle: float) -> Tuple[Vec, Vec]:
    """A turn about any line, as turns about X, then Y, then Z through the
    part's origin, and the move that brings it back to that line."""
    import numpy as np
    k = np.array(_unit(tuple(float(v) for v in axis)))
    a = math.radians(float(angle))
    cross = np.array([[0, -k[2], k[1]], [k[2], 0, -k[0]], [-k[1], k[0], 0]])
    r = np.eye(3) + math.sin(a) * cross + (1 - math.cos(a)) * cross @ cross
    ry = math.asin(max(-1.0, min(1.0, -r[2, 0])))
    if abs(math.cos(ry)) > 1e-9:
        rx = math.atan2(r[2, 1], r[2, 2])
        rz = math.atan2(r[1, 0], r[0, 0])
    else:
        rx, rz = math.atan2(-r[1, 2], r[1, 1]), 0.0
    o = np.array([float(v) for v in origin])
    return (tuple(math.degrees(v) for v in (rx, ry, rz)),
            tuple(float(v) for v in o - r @ o))


UNITS = re.compile(r"(?<![A-Za-z_])ul\b")


def _expression(text: str) -> str:
    """An Inventor expression as InventCraft reads it."""
    text = str(text).strip()
    text = UNITS.sub("", text).strip()
    return text or "0"


def _properties(prm: Dict[str, Any]) -> Dict[str, str]:
    out = {}
    if prm.get("part_number"):
        out["PartNumber"] = str(prm["part_number"])
    if prm.get("description"):
        out["Description"] = str(prm["description"])
    for key in ("Author", "Designer", "Title", "Comments", "Project",
                "Vendor", "Stock Number"):
        value = (prm.get("properties") or {}).get(key)
        if value:
            out[key.replace(" ", "")] = str(value)
    return out


NAMES = {
    "solid.sweep": "a sweep", "solid.loft": "a loft",
    "solid.split_body": "a split", "solid.remove": "a removed body",
    "file.insert_step": "a body brought in from another file",
    "component.move_features": "a body brought in from another file",
    "component.delete": "a body brought in from another file",
    "solid.pattern.circular": "a circular pattern",
    "solid.coil": "a coil", "solid.thread": "a thread",
    "solid.emboss": "an emboss",
}


def _what(name: str) -> str:
    return NAMES.get(name, name.replace("solid.", "").replace(".", " "))


def face_frames(document: Dict[str, Any]) -> Dict[str, Any]:
    """Each sketch on a face, by name: the frame the reader's design
    document gives it (``--emit document``)."""
    out = {}
    for f in (document or {}).get("features") or []:
        plane = f.get("plane") if isinstance(f, dict) else None
        if f.get("type") == "sketch" and isinstance(plane, dict) and \
                plane.get("type") == "face" and plane.get("plane"):
            out[str(f.get("name"))] = plane["plane"]
    return out


def translate(data: Dict[str, Any], stored_shape,
              faces: Optional[Dict[str, Any]] = None) -> Tuple[
        List[Dict[str, Any]], List[str], Dict[str, str]]:
    """The build steps, the notes, and the iProperties of a part."""
    for item in data.get("not_carried_over") or []:
        # what the reader itself could not carry over, and knows changed
        # the solid: the history would not be the part
        if item.get("solid") == "changed":
            raise Unsupported("%s, which the reader cannot carry over (%s)"
                              % (item.get("name"),
                                 str(item.get("reason", "")).split(" (")[0]))
    writer = PartWriter(data, stored_shape, faces)
    steps = writer.write()
    if not any(s["op"] in SOLID for s in steps) and (
            stored_shape is not None
            or not any(s["op"] == "sketch" for s in steps)):
        # with neither solid nor features it is a part of sketches only, a
        # floor plan say, and comes in as those
        raise Unsupported("no feature that makes a solid")
    return steps, writer.notes, writer.properties
