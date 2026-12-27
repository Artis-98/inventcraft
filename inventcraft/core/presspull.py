"""Press Pull: what a pull on a face changes.

Pull the end of an extrusion and what should change is the extrusion's own
distance; the wall of a hole, its diameter; a fillet, its radius; a side,
the dimension in the sketch that holds that line.  Every body remembers
which feature made each face (:mod:`provenance`), so the feature is found
rather than guessed.  :func:`plan_for` answers with a :class:`Plan`, whose
``set(d)`` moves the face by ``d`` out of the solid, or None when no one
value moves that face alone: a STEP body, two features sharing the face, a
line nothing dimensions.  Those get a Direct Edit instead.

A plan always starts over from the value it was made with, so a drag back
to nothing leaves the part as it was.
"""

from __future__ import annotations

import math
from typing import Dict, List, Optional, Sequence, Tuple

from . import kernel, provenance, units
from .features import (ChamferFeature, DirectEditFeature, ExtrudeFeature,
                       FilletFeature, HoleFeature, RevolveFeature,
                       SketchFeature)

Vec = Tuple[float, float, float]
# how far a round's middle goes when its radius grows by 1, on a square
# corner, and a chamfer's
ROUND = math.sqrt(2.0) - 1.0
BEVEL = 1.0 / math.sqrt(2.0)


def _dot(a, b) -> float:
    return sum(float(x) * float(y) for x, y in zip(a, b))


def normal_at(face, point: Optional[Sequence[float]] = None
              ) -> Optional[Tuple[Vec, Vec]]:
    """The point of a face nearest ``point`` (its middle, for none given)
    and the way out of the solid there."""
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.BRep import BRep_Tool
    from OCP.GeomAPI import GeomAPI_ProjectPointOnSurf
    from OCP.GeomLProp import GeomLProp_SLProps
    from OCP.TopAbs import TopAbs_REVERSED
    from OCP.TopoDS import TopoDS
    from OCP.gp import gp_Pnt

    f = TopoDS.Face_s(face)
    at = point if point is not None else kernel.point_on_face(f)
    if at is None:
        return None
    try:
        BRepAdaptor_Surface(f)
        surface = BRep_Tool.Surface_s(f)
        found = GeomAPI_ProjectPointOnSurf(gp_Pnt(*at), surface)
        u, v = found.LowerDistanceParameters()
        props = GeomLProp_SLProps(surface, u, v, 1, 1e-9)
        if not props.IsNormalDefined():
            return None
        n, p = props.Normal(), props.Value()
    except Exception:                                       # noqa: BLE001
        return None
    s = -1.0 if f.Orientation() == TopAbs_REVERSED else 1.0
    return (p.X(), p.Y(), p.Z()), (s * n.X(), s * n.Y(), s * n.Z())


class Plan:
    """One value of one feature that moves the face."""

    feature_id = 0
    what = ""           # "Distance of Extrusion 1"
    start = 0.0         # the value it has now, mm
    rate = 1.0          # how far the face goes out for 1 more of it

    def value(self, d: float) -> float:
        return self.start + d / self.rate

    def pull(self, value: float) -> float:
        """The pull that gives the value."""
        return (value - self.start) * self.rate

    def set(self, doc, d: float) -> None:
        raise NotImplementedError


def _text(original: str, start: float, value: float) -> str:
    """The field's text for a value: the number, or, where it was written
    as an equation, the equation and what was pulled on top of it."""
    if abs(value - start) < 1e-9:
        return original
    if units.plain_value(original, "mm") is not None:
        return "%.10g" % round(value, 6)
    extra = value - start
    return "(%s) %s %.10g" % (original, "+" if extra > 0 else "-",
                              round(abs(extra), 6))


class FieldPlan(Plan):
    def __init__(self, feature, key: str, label: str, start: float,
                 rate: float, smallest: float = 1e-3) -> None:
        self.feature_id = feature.id
        self.key = key
        self.text = str(getattr(feature, key))
        self.what = "%s of %s" % (label, feature.name)
        self.start, self.rate, self.smallest = start, rate, smallest

    def set(self, doc, d: float) -> None:
        feature = doc.feature(self.feature_id)
        value = max(self.smallest, self.value(d))
        setattr(feature, self.key, _text(self.text, self.start, value))


class SketchPlan(Plan):
    """A dimension of the sketch the face was swept from, or, for a line or
    circle nothing holds, the line or circle itself."""

    def __init__(self, feature, eid: int, probe, way, scope) -> None:
        self.feature_id = feature.id
        self.sketch = feature.sketch.copy()
        self.eid, self.probe, self.way = eid, probe, way
        self.scope = scope
        self.cid: Optional[int] = None
        self.anchored = True
        self.rate = 1.0

    # -- one try

    def _anchors(self, sketch) -> Dict[int, Tuple[float, float]]:
        mine = set(sketch.entities[self.eid].points)
        if sketch.entities[self.eid].kind != "line":
            mine -= {sketch.entities[self.eid].points[0]}
        return {pid: (p.x, p.y) for pid, p in sketch.points.items()
                if pid not in mine}

    def shifted(self, sketch) -> Optional[float]:
        """How far the entity is, along the way out, from where it was."""
        was, now = self.sketch.entities[self.eid], sketch.entities[self.eid]
        if now.kind == "line":
            a, b = (sketch.points[p] for p in now.points[:2])
            c, d = (self.sketch.points[p] for p in was.points[:2])
            dx, dy = b.x - a.x, b.y - a.y
            ex, ey = d.x - c.x, d.y - c.y
            size = math.hypot(dx, dy) * math.hypot(ex, ey)
            if size < 1e-12 or abs(dx * ey - dy * ex) > 1e-5 * size:
                return None                     # it turned
            across = self.way[0] * dy - self.way[1] * dx
            if abs(across) < 1e-9 * math.hypot(dx, dy):
                return None
            return ((a.x - self.probe[0]) * dy
                    - (a.y - self.probe[1]) * dx) / across
        a = sketch.points[now.points[0]]
        c = self.sketch.points[was.points[0]]
        if math.hypot(a.x - c.x, a.y - c.y) > 1e-4:
            return None                         # its middle went as well
        out = ((self.probe[0] - c.x) * self.way[0]
               + (self.probe[1] - c.y) * self.way[1])
        return (now.radius - was.radius) * (1.0 if out > 0 else -1.0)

    def _tried(self, cid: Optional[int], change: float, anchored: bool):
        """The sketch with one dimension changed, or the entity itself
        moved, and solved; None when it will not solve."""
        sketch = self.sketch.copy()
        entity = sketch.entities[self.eid]
        if cid is not None:
            held = sketch.constraints[cid]
            if str(held.expression).strip():
                held.expression = _text(held.expression, held.value,
                                        held.value + change)
            held.value += change
        elif entity.kind == "line":
            for pid in entity.points[:2]:
                sketch.points[pid].x += self.way[0] * change
                sketch.points[pid].y += self.way[1] * change
        else:
            c = sketch.points[entity.points[0]]
            out = ((self.probe[0] - c.x) * self.way[0]
                   + (self.probe[1] - c.y) * self.way[1])
            entity.radius += change * (1.0 if out > 0 else -1.0)
            if entity.radius <= 0:
                return None
        try:
            ok = sketch.solve(dict(self.scope), self._anchors(sketch)
                              if anchored else None)
        except Exception:                                   # noqa: BLE001
            return None
        return sketch if ok else None

    def find(self) -> bool:
        """Settle on the dimension that moves the entity."""
        sketch = self.sketch
        entity = sketch.entities[self.eid]
        step = 0.01 * max(1.0, self._size())
        kinds = ("radius", "diameter")
        from .sketch import DIMENSION_KINDS
        held = [c for c in sketch.constraints.values()
                if c.driving and c.kind in DIMENSION_KINDS
                and c.kind != "angle"
                and (entity.kind == "line" or c.kind in kinds)]
        mine = set(entity.points[:2])

        def near(c) -> int:
            return 0 if (self.eid in c.entities
                         or mine & set(c.points)) else 1
        best = None
        for c in sorted(held, key=near)[:40]:
            for anchored in (True, False):
                got = self._tried(c.id, step, anchored)
                moved = self.shifted(got) if got is not None else None
                if moved is None or abs(moved) < 1e-3 * step:
                    continue
                rate = moved / step
                off = (abs(abs(rate) - (1.0 if entity.kind == "line" or
                                        c.kind == "radius" else 0.5)),
                       not anchored)
                if best is None or off < best[0]:
                    best = (off, c, rate, anchored)
                break
            if best is not None and best[0][0] < 1e-3 and near(best[1]) == 0:
                break
        if best is not None:
            _off, c, self.rate, self.anchored = best
            self.cid, self.start = c.id, float(c.value)
            self.what = "%s in %s" % (c.name or "the dimension",
                                      self._name())
            return True
        # nothing dimensions it: the line itself, where it is free to go
        for anchored in (True, False):
            got = self._tried(None, step, anchored)
            moved = self.shifted(got) if got is not None else None
            if moved is not None and abs(moved - step) < 1e-3 * step \
                    and self._rest_stays(got):
                self.anchored = anchored
                self.what = "the %s in %s" % (entity.kind, self._name())
                self.start = (float(entity.radius)
                              if entity.kind == "circle" else 0.0)
                if entity.kind == "circle":
                    c = sketch.points[entity.points[0]]
                    out = ((self.probe[0] - c.x) * self.way[0]
                           + (self.probe[1] - c.y) * self.way[1])
                    self.rate = 1.0 if out > 0 else -1.0
                return True
        return False

    def _rest_stays(self, sketch) -> bool:
        """Whether only the entity moved: a sketch held by nothing would
        otherwise slide away as a whole."""
        near = 1e-6 * max(1.0, self._size())
        return all(math.hypot(sketch.points[p].x - x,
                              sketch.points[p].y - y) < near
                   for p, (x, y) in self._anchors(self.sketch).items())

    def _size(self) -> float:
        xs = [p.x for p in self.sketch.points.values()]
        ys = [p.y for p in self.sketch.points.values()]
        return max(max(xs) - min(xs), max(ys) - min(ys)) if xs else 1.0

    def _name(self) -> str:
        return getattr(self, "name", "the sketch")

    def set(self, doc, d: float) -> None:
        feature = doc.feature(self.feature_id)
        if abs(d) < 1e-9:
            feature.sketch = self.sketch.copy()
            return
        if self.cid is None:
            got = self._tried(None, d, self.anchored)
        else:
            # a dimension measured on the slant, or held through others,
            # does not move the line in step with itself: closed in on
            change, got = d / self.rate, None
            for _round in range(6):
                got = self._tried(self.cid, change, self.anchored)
                moved = self.shifted(got) if got is not None else None
                if moved is None or abs(moved) < 1e-9 \
                        or abs(moved - d) < 1e-6:
                    break
                change *= d / moved
        if got is None:
            raise ValueError("%s cannot be pulled that far" % self.what)
        feature.sketch = got

    def now(self, doc) -> float:
        """What the dimension reads after the pull."""
        sketch = doc.feature(self.feature_id).sketch
        if self.cid is None:
            entity = sketch.entities[self.eid]
            return float(entity.radius) if entity.kind == "circle" else 0.0
        return float(sketch.constraints[self.cid].value)


def _bulges(shape, face, point, normal) -> bool:
    """Whether a round or a chamfer is on an outside corner: the faces
    beside it fall away from it."""
    from OCP.TopAbs import TopAbs_FACE
    total = 0.0
    for edge in kernel.edges(face):
        for other in provenance.adjacent_faces(shape, edge) or ():
            if other.IsSame(face) or other.ShapeType() != TopAbs_FACE:
                continue
            c = kernel.shape_centre(other)
            total += _dot([c[i] - point[i] for i in range(3)], normal)
    return total <= 0.0


def plan_for(doc, shape, face, point: Optional[Sequence[float]] = None,
             before: Optional[int] = None) -> Optional[Plan]:
    """What to change to pull this face of ``shape``, or None: a new Direct
    Edit.  ``before`` leaves out a feature still being made."""
    at = normal_at(face, point)
    if at is None:
        return None
    point, normal = at
    makers: Dict[int, List[str]] = {}
    for role in provenance.roles_of(shape, face):
        try:
            fid, name = provenance.split_role(role)
        except (ValueError, TypeError):
            continue
        if fid != before and doc.feature(fid) is not None:
            makers.setdefault(fid, []).append(name)
    # a face pushed by a Direct Edit is that edit's to push again,
    # whichever feature made it to begin with
    pushed = [f for f in makers
              if isinstance(doc.feature(f), DirectEditFeature)]
    if pushed:
        fid = max(pushed, key=doc.index_of)
        feature = doc.feature(fid)
        if feature.mode != "size" or doc.index_of(fid) != max(
                doc.index_of(f) for f in makers):
            return None
        scope = doc.parameter_scope()
        return _field(feature, "distance", "Distance", 1.0, scope, -1e9)
    if len(makers) != 1:
        return None
    fid, names = next(iter(makers.items()))
    feature = doc.feature(fid)
    scope = doc.parameter_scope()
    if isinstance(feature, (ExtrudeFeature, RevolveFeature)):
        return _swept(doc, feature, names, point, normal, scope)
    if isinstance(feature, HoleFeature):
        return _hole(feature, names, scope)
    if isinstance(feature, FilletFeature):
        if str(feature.radius2).strip():
            return None
        way = -1.0 if _bulges(shape, face, point, normal) else 1.0
        return _field(feature, "radius", "Radius", way * ROUND, scope)
    if isinstance(feature, ChamferFeature):
        if str(feature.distance2).strip() or str(feature.angle).strip():
            return None
        way = -1.0 if _bulges(shape, face, point, normal) else 1.0
        return _field(feature, "distance", "Distance", way * BEVEL, scope)
    return None


def _field(feature, key: str, label: str, rate: float, scope,
           smallest: float = 1e-3) -> Optional[Plan]:
    from .params import evaluate
    try:
        start = float(evaluate(str(getattr(feature, key)), scope))
    except Exception:                                       # noqa: BLE001
        return None
    return FieldPlan(feature, key, label, start, rate, smallest)


def _hole(feature, names, scope) -> Optional[Plan]:
    kinds = {n.split(":")[0] for n in names}
    if len(kinds) != 1:
        return None
    kind = kinds.pop()
    plain = feature.hole_type in ("simple", "counterbore", "countersink",
                                  "spotface")
    if kind == "wall" and plain:
        return _field(feature, "diameter", "Diameter", -0.5, scope)
    spot = feature.hole_type == "spotface"
    if kind == "cbore" and (spot or feature.hole_type == "counterbore"):
        return _field(feature, "cb_diameter", "Spotface diameter" if spot
                      else "Counterbore diameter", -0.5, scope)
    if kind == "shoulder" and (spot or feature.hole_type == "counterbore"):
        return _field(feature, "cb_depth", "Spotface depth" if spot
                      else "Counterbore depth", -1.0, scope)
    if kind == "floor" and not feature.through and not feature.reaches():
        return _field(feature, "depth", "Depth", -1.0, scope)
    return None


def _sketch_of(doc, feature) -> Optional[SketchFeature]:
    ids = feature.profiles.sketch_ids() or (
        [feature.sketch_id] if feature.sketch_id else [])
    found = doc.feature(ids[0]) if len(ids) == 1 else None
    return found if isinstance(found, SketchFeature) else None


def _swept(doc, feature, names, point, normal, scope) -> Optional[Plan]:
    drawn = _sketch_of(doc, feature)
    if drawn is None:
        return None
    plane = drawn.sketch.plane
    sides = {n for n in names if n.startswith("side:e")}
    if len(sides) == 1 and len(names) == 1:
        return _side(doc, drawn, int(next(iter(sides))[6:]), point, normal,
                     scope, isinstance(feature, RevolveFeature), feature)
    if sides or len(names) != 1 or not isinstance(feature, ExtrudeFeature):
        return None
    along = _dot(plane.normal, normal) * (-1.0 if feature.reversed else 1.0)
    if abs(abs(along) - 1.0) > 1e-6:
        return None                     # a pattern's turned copy
    end = names[0] == "end"
    if names[0] not in ("start", "end"):
        return None
    if feature.extent == "symmetric":
        return _field(feature, "distance", "Distance",
                      0.5 * along * (1.0 if end else -1.0), scope)
    if feature.extent == "asymmetric":
        # which end is which goes by where it stands
        ahead = (_dot([point[i] - plane.origin[i] for i in range(3)],
                      plane.normal) * (-1.0 if feature.reversed else 1.0)) > 0
        return (_field(feature, "distance", "Distance A", along, scope)
                if ahead else _field(feature, "distance2", "Distance B",
                                     -along, scope))
    if feature.extent in ("blind", "distance") and end:
        return _field(feature, "distance", "Distance", along, scope)
    return None


def _side(doc, drawn, eid: int, point, normal, scope,
          turned: bool, feature) -> Optional[Plan]:
    sketch = drawn.sketch
    entity = sketch.entities.get(eid)
    if entity is None or entity.kind not in ("line", "circle", "arc"):
        return None
    if entity.kind == "line" and len(entity.points) != 2:
        return None
    plane = sketch.plane
    if turned:
        # any point of a turned face stands for one of the profile
        found = _profile_way(sketch, entity, feature)
        if found is None:
            return None
        probe, way = found
    else:
        probe = plane.to_2d(point)
        way = (_dot(normal, plane.xdir), _dot(normal, plane.ydir))
    size = math.hypot(*way)
    if size < 0.05:
        return None
    # on the line it is said to come from: a pattern's copy is not
    if entity.kind == "line":
        a, b = (sketch.points[p] for p in entity.points)
        run = math.hypot(b.x - a.x, b.y - a.y)
        off = abs((b.x - a.x) * (probe[1] - a.y)
                  - (b.y - a.y) * (probe[0] - a.x)) / max(run, 1e-9)
    else:
        c = sketch.points[entity.points[0]]
        off = abs(math.hypot(probe[0] - c.x, probe[1] - c.y)
                  - entity.radius)
    if off > 1e-3 and not _tapered(feature):
        return None
    plan = SketchPlan(drawn, eid, probe, (way[0] / size, way[1] / size),
                      scope)
    plan.name = drawn.name
    return plan if plan.find() else None


def _profile_way(sketch, entity, feature):
    """A point of a revolved profile's line or curve, and the way out of
    the solid there, in the sketch."""
    from OCP.BRepClass import BRepClass_FaceClassifier
    from OCP.TopAbs import TopAbs_FACE, TopAbs_IN
    from OCP.TopoDS import TopoDS

    if getattr(feature, "thin", False) or feature.operation == "intersect":
        return None
    a, b = (sketch.points[p] for p in entity.points[-2:]) \
        if entity.kind != "circle" else (None, None)
    if entity.kind == "line":
        probe = ((a.x + b.x) / 2.0, (a.y + b.y) / 2.0)
        run = math.hypot(b.x - a.x, b.y - a.y)
        if run < 1e-9:
            return None
        way = ((b.y - a.y) / run, -(b.x - a.x) / run)
    else:
        c, turn = sketch.points[entity.points[0]], 0.0
        if entity.kind == "arc":
            first, last = sketch.arc_angles(entity.id)
            turn = (first + last) / 2.0
        way = (math.cos(turn), math.sin(turn))
        probe = (c.x + entity.radius * way[0], c.y + entity.radius * way[1])
    step = 1e-3 * max(1.0, abs(probe[0]), abs(probe[1])) ** 0.5
    inside = kernel.pnt(sketch.plane.to_3d(probe[0] + way[0] * step,
                                           probe[1] + way[1] * step))
    into = any(r["face"].ShapeType() == TopAbs_FACE
               and BRepClass_FaceClassifier(TopoDS.Face_s(r["face"]), inside,
                                            1e-7).State() == TopAbs_IN
               for r in kernel.sketch_regions(sketch))
    if into != (feature.operation == "cut"):
        way = (-way[0], -way[1])
    return probe, way


def _tapered(feature) -> bool:
    return str(getattr(feature, "taper", "0")).strip() not in ("", "0", "0.0")
