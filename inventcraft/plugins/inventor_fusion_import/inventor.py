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
            self._edges = []
            ex = TopExp_Explorer(self.shape, TopAbs_EDGE)
            while ex.More():
                self._edges.append(TopoDS.Edge_s(ex.Current()))
                ex.Next()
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
        before = {pid: (p.x, p.y) for pid, p in self.sk.points.items()}
        radii = {eid: e.radius for eid, e in self.sk.entities.items()}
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
        moved = False
        try:
            self.sk.solve(scope)
            moved = any(math.hypot(p.x - before[pid][0],
                                   p.y - before[pid][1]) > 1e-5
                        for pid, p in self.sk.points.items()
                        if pid in before) or any(
                abs(e.radius - radii[eid]) > 1e-5
                for eid, e in self.sk.entities.items() if eid in radii)
        except Exception:                               # noqa: BLE001
            moved = True
        if moved:
            # what the constraints say is not the shape the file has: the
            # shape wins, the constraints go
            for pid, (x, y) in before.items():
                if pid in self.sk.points:
                    self.sk.points[pid].x, self.sk.points[pid].y = x, y
            for eid, r in radii.items():
                if eid in self.sk.entities:
                    self.sk.entities[eid].radius = r
            self.sk.constraints.clear()
            self.notes.append("%s: its constraints and dimensions were left "
                              "out, they would have moved it" % self.name)
        elif self.dropped:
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
        self.solid = False
        self.current: Optional[SketchWriter] = None
        self.properties: Dict[str, str] = {}
        self.planes = 0

    def model_now(self) -> Optional["Stored"]:
        """The solid the steps written so far build, once per length."""
        key = len(self.steps)
        if getattr(self, "_now", (None,))[0] == key:
            return self._now[1]
        found = None
        if any(s["op"] in ("extrude", "revolve") for s in self.steps):
            try:
                from inventcraft.bridge import ops
                from inventcraft.bridge.workspace import Workspace
                ws = Workspace()
                doc = ops.call(ws, "new_document", {})["doc"]
                done = ops.call(ws, "build", {"doc": doc,
                                              "ops": list(self.steps)})
                shape = ws.get(doc).document.shape
                if done.get("ok") is not False and shape is not None:
                    found = Stored(shape)
            except Exception:                           # noqa: BLE001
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
        elif prm.get("to") is not None:
            step.update(extent="to_plane", reversed=way == "negative",
                        extend_face=True,
                        to_ref={"faces": {"near": list(prm["to"]),
                                          "count": 1}})
        elif "distance" in prm:
            step["distance"] = str(prm["distance"])
            if way == "symmetric":
                step["extent"] = "symmetric"
            else:
                step.update(extent="distance", reversed=way == "negative")
        else:
            raise Unsupported("an extrusion of %s" % sorted(prm))
        if prm.get("taper"):
            raise Unsupported("a tapered extrusion")
        if prm.get("from") is not None and step.get("extent") not in (
                "distance", "asymmetric"):
            raise Unsupported("an extrusion from a face")
        self.steps.append(step)
        self.solid = self.solid or step["operation"] in ("new", "join")

    def _solid_revolve(self, prm) -> None:
        ref, sk, profiles = self._profiles(prm)
        if prm.get("direction") == "symmetric":
            raise Unsupported("a symmetric revolve")
        kind, axis = sk.lookup(prm["axis"])
        if kind != "e" or sk.sk.entities[axis].kind != "line":
            raise Unsupported("a revolve about %r" % prm["axis"])
        step = {"op": "revolve", "name": str(prm["name"]), "sketch": ref,
                "profiles": profiles, "axis": "entity",
                "axis_entity": axis,
                "angle": str(prm.get("angle", "360"))}
        if prm.get("direction") == "negative":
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
            if "cs_diameter" not in prm:
                raise Unsupported("a countersink")
            raise Unsupported("a countersink")
        else:
            raise Unsupported("a %s hole" % kind)
        if prm.get("depth"):
            step.update(through=False, depth=str(prm["depth"]))
        else:
            step["through"] = True
        if prm.get("tip_angle"):
            self.notes.append("%s: its drill point is left flat" %
                              prm["name"])
        d = prm.get("direction")
        if d is not None:
            # InventCraft drills against the sketch's normal
            step["flip"] = _dot(_unit(d), sk.frame.n) > 0
        if prm.get("targets"):
            step["solids"] = [str(t) for t in prm["targets"]]
        self.steps.append(step)

    def _plane(self, plane) -> str:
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
                           "name": "Mirror plane %d" % self.planes,
                           "origin": [float(v) for v in plane["origin"]],
                           "normal": list(normal), "xdir": list(_unit(xdir))})
        return "$" + wid

    def _solid_mirror(self, prm) -> None:
        self.steps.append({"op": "mirror", "name": str(prm["name"]),
                           "parents": [str(f) for f in prm["features"]],
                           "plane": self._plane(prm["plane"])})

    def _solid_pattern_rectangular(self, prm) -> None:
        step = {"op": "pattern", "name": str(prm["name"]),
                "mode": "rectangular",
                "parents": [str(f) for f in prm["features"]],
                "count1": str(prm["count1"]),
                "spacing1": str(prm["spacing1"])}
        step["dir1"], step["flip1"] = _axis_of(prm["dir1"])
        if prm.get("count2"):
            step["count2"] = str(prm["count2"])
            step["spacing2"] = str(prm["spacing2"])
            step["dir2"], step["flip2"] = _axis_of(prm["dir2"])
        self.steps.append(step)

    def _solid_shell(self, prm) -> None:
        faces = prm.get("faces") or []
        step = {"op": "shell", "name": str(prm["name"]),
                "thickness": str(prm["thickness"])}
        if faces:
            step["refs"] = {"faces": [{"near": [float(v) for v in p],
                                       "count": 1} for p in faces]}
        self.steps.append(step)


def _axis_of(d) -> Tuple[str, bool]:
    d = _unit(tuple(float(v) for v in d))
    for name, axis in (("X", (1, 0, 0)), ("Y", (0, 1, 0)), ("Z", (0, 0, 1))):
        dot = _dot(d, axis)
        if abs(abs(dot) - 1) < 1e-9:
            return name, dot < 0
    raise Unsupported("a pattern along a slanted direction")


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
    if not any(s["op"] in ("extrude", "revolve") for s in steps):
        raise Unsupported("no feature that makes a solid")
    return steps, writer.notes, writer.properties
