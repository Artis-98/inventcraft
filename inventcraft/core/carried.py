"""Constraints brought in with an assembly from another program.

The file says what each one holds by where that lies on the component: a
plane, a line or a circle in the component's own coordinates, and it says
where every component stands.  So the face is looked for in its place on the
component as it came in, and which way round the constraint goes is read off
where the two stand, not guessed from the other program's signs.  One that
does not hold as placed is left out and said: a wrong constraint would pull
the assembly out of shape the moment anything in it is touched.
"""

from __future__ import annotations

import math
from typing import Any, Dict, List, Optional, Sequence, Tuple

from . import constraints3d as c3
from . import kernel
from .assembly import AssemblyConstraint, AssemblyDocument, Attachment

NEAR = 2e-3             # mm: the same plane, the same line
ALONG = 1e-6            # one less the cosine between two directions
# with more constraints than this everything stays grounded: each later edit
# solves them all again, which took 3 s with 130 and minutes with 650
MOST = 250


def _sub(a, b):
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def _dot(a, b) -> float:
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _unit(v):
    n = math.sqrt(_dot(v, v))
    if n < 1e-12:
        raise ValueError("it holds on to something without a direction")
    return (v[0] / n, v[1] / n, v[2] / n)


def _off_line(p, origin, d) -> float:
    w = _sub(p, origin)
    along = _dot(w, d)
    return math.sqrt(max(0.0, _dot(w, w) - along * along))


class _Pieces:
    """The flat faces, round faces and edges of one component's body, each
    with its plane, axis or circle, worked out once."""

    def __init__(self, shape) -> None:
        from OCP.BRepAdaptor import BRepAdaptor_Curve, BRepAdaptor_Surface
        from OCP.GeomAbs import GeomAbs_CurveType as C
        from OCP.GeomAbs import GeomAbs_SurfaceType as S
        from OCP.TopAbs import TopAbs_REVERSED
        from OCP.TopoDS import TopoDS
        self.planes: List[Tuple[Any, tuple, tuple]] = []
        self.axes: List[Tuple[Any, tuple, tuple]] = []
        self.lines: List[Tuple[Any, tuple, tuple]] = []
        self.circles: List[Tuple[Any, tuple, tuple, float]] = []

        def xyz(v):
            return (v.X(), v.Y(), v.Z())
        for face in kernel.faces(shape):
            surface = BRepAdaptor_Surface(TopoDS.Face_s(face))
            kind = surface.GetType()
            if kind == S.GeomAbs_Plane:
                at = surface.Plane().Position()
                n = xyz(at.Direction())
                if at.Direct() == (face.Orientation() == TopAbs_REVERSED):
                    n = (-n[0], -n[1], -n[2])
                self.planes.append((face, xyz(at.Location()), n))
            elif kind in (S.GeomAbs_Cylinder, S.GeomAbs_Cone):
                axis = (surface.Cylinder() if kind == S.GeomAbs_Cylinder
                        else surface.Cone()).Axis()
                self.axes.append((face, xyz(axis.Location()),
                                  xyz(axis.Direction())))
        for edge in kernel.edges(shape):
            try:
                curve = BRepAdaptor_Curve(TopoDS.Edge_s(edge))
            except Exception:                           # noqa: BLE001
                continue                # no curve of its own: a cone's tip
            kind = curve.GetType()
            if kind == C.GeomAbs_Line:
                line = curve.Line()
                self.lines.append((edge, xyz(line.Location()),
                                   xyz(line.Direction())))
            elif kind == C.GeomAbs_Circle:
                c = curve.Circle()
                self.circles.append((edge, xyz(c.Location()),
                                     xyz(c.Axis().Direction()), c.Radius()))

    def plane(self, origin, normal):
        """The flat face in that plane, the nearest one to ``origin``."""
        found = [(face, abs(_dot(n, normal) - 1)) for face, at, n in
                 self.planes if 1 - abs(_dot(n, normal)) < ALONG
                 and abs(_dot(_sub(origin, at), normal)) < NEAR]
        same = [f for f, off in found if off < ALONG]
        return _nearest(same or [f for f, _off in found], origin), "face"

    def facing(self, d):
        """A flat face looking that way, or the other, or an edge along it:
        an angle is held by its direction alone."""
        for pool, kind in ((self.planes, "face"), (self.lines, "edge"),
                           (self.axes, "face")):
            found = [e for e in pool if 1 - abs(_dot(e[2], d)) < ALONG]
            if found:
                return max(found, key=lambda e: _dot(e[2], d))[0], kind
        return None, "edge"

    def line(self, origin, d):
        for pool, kind in ((self.axes, "face"), (self.lines, "edge"),
                           (self.circles, "edge")):
            found = [entry[0] for entry in pool
                     if 1 - abs(_dot(entry[2], d)) < ALONG
                     and _off_line(entry[1], origin, d) < NEAR]
            if found:
                return _nearest(found, origin), kind
        return None, "edge"

    def circle(self, centre, normal, radius):
        found = [edge for edge, at, n, r in self.circles
                 if abs(r - radius) < NEAR and 1 - abs(_dot(n, normal))
                 < ALONG and math.dist(at, centre) < NEAR]
        return (found[0] if found else None), "edge"


def _nearest(shapes: Sequence[Any], point):
    if len(shapes) < 2:
        return shapes[0] if shapes else None
    return min(shapes, key=lambda s: math.dist(kernel.shape_centre(s),
                                               point))


def _own(frame: c3.Frame, text: str, occurrence: int) -> Attachment:
    return Attachment(occurrence=occurrence, ref=None, frame=frame,
                      kind="face" if frame.kind == c3.PLANE else "edge",
                      text="origin." + text)


def _origin(side: Dict[str, Any], occurrence: int) -> Optional[Attachment]:
    """The end on an origin plane or axis, of a component or, as 0, of the
    assembly itself."""
    from .asm_work import ORIGIN_FRAMES
    if "plane" in side:
        at, d = side["plane"]["origin"], _unit(side["plane"]["normal"])
        names = ("XY", "XZ", "YZ")
    elif "line" in side:
        at, d = side["line"]["origin"], _unit(side["line"]["direction"])
        names = ("X", "Y", "Z")
    else:
        return None
    for name in names:
        frame = ORIGIN_FRAMES[name]
        if 1 - abs(_dot(frame.direction, d)) < ALONG and (
                abs(_dot(at, d)) if "plane" in side
                else _off_line((0.0, 0.0, 0.0), at, d)) < NEAR:
            return _own(frame, name, occurrence)
    return None


def _hold(doc: AssemblyDocument, side: Dict[str, Any], occurrence: int,
          pieces: Dict[int, Tuple[Any, _Pieces]]) -> Attachment:
    if occurrence == 0:
        made = _origin(side, 0)
        if made is None:
            raise ValueError("it holds on to work geometry of the assembly")
        return made
    occ = doc.occurrence(occurrence)
    if occ is not None and occ.shape is None:
        made = _origin(side, occurrence)
        if made is not None:
            return made
    if occ is None or occ.shape is None:
        raise ValueError("a component it holds has no body")
    key = hash(occ.shape)
    if key not in pieces:
        pieces[key] = (occ.shape, _Pieces(occ.shape))
    have = pieces[key][1]
    if "plane" in side:
        p = side["plane"]
        shape, kind = have.plane(tuple(p["origin"]), _unit(p["normal"]))
    elif "line" in side:
        p = side["line"]
        shape, kind = have.line(tuple(p["origin"]), _unit(p["direction"]))
    elif "circle" in side:
        p = side["circle"]
        shape, kind = have.circle(tuple(p["centre"]), _unit(p["normal"]),
                                  float(p["radius"]))
    elif "direction" in side:
        shape, kind = have.facing(_unit(side["direction"]))
    else:
        raise ValueError("it holds on to something InventCraft's "
                         "constraints do not")
    made = doc.attach(occ, kind, shape) if shape is not None \
        else _origin(side, occurrence)
    if made is None:
        raise ValueError("what it holds is not on the component")
    return made


def _number(v: float) -> str:
    return ("%.6f" % v).rstrip("0").rstrip(".") if abs(v) > 5e-7 else "0"


def _standing(doc: AssemblyDocument, a: Attachment, b: Attachment):
    out = []
    for end in (a, b):
        where = c3.Placement() if end.occurrence == 0 else \
            doc.occurrence(end.occurrence).placement
        out.append((where.apply_point(end.frame.origin),
                    _unit(where.apply_direction(end.frame.direction))))
    return out


def _fitted(doc: AssemblyDocument, kind: str, value: float, a: Attachment,
            b: Attachment) -> Dict[str, Any]:
    """The constraint's fields, so that it holds as the two stand."""
    (oa, da), (ob, db) = _standing(doc, a, b)
    delta = _sub(ob, oa)
    facing = _dot(da, db)
    ka, kb = a.frame.kind, b.frame.kind
    not_held = ValueError("it does not hold where the file places the two")

    def near(measured: float) -> float:
        # the file's own number, with the sign that is true here
        if abs(abs(measured) - abs(value)) > 2 * NEAR:
            raise not_held
        return math.copysign(abs(value), measured)

    if kind == c3.ANGLE:
        angle = math.degrees(math.acos(max(-1.0, min(1.0, facing))))
        wrapped = abs(value) % 360
        wrapped = min(wrapped, 360 - wrapped)
        if min(abs(angle - wrapped), abs(180 - angle - wrapped)) > 1e-3:
            raise not_held
        return {"kind": kind, "offset": _number(
            wrapped if abs(angle - wrapped) <= 1e-3 else 180 - wrapped)}
    if kind == c3.INSERT:
        if not (ka in c3.AXIAL and kb in c3.AXIAL) or \
                1 - abs(facing) > ALONG or _off_line(ob, oa, da) > NEAR:
            raise not_held
        return {"kind": kind, "flip": facing > 0,
                "offset": _number(near(_dot(delta, da)))}
    if kind == c3.TANGENT:
        if (ka == c3.PLANE) == (kb == c3.PLANE):
            raise ValueError("two round faces that touch are not carried "
                             "over")
        gap, r = ((_dot(delta, da), b.frame.radius) if ka == c3.PLANE else
                  (-_dot(delta, db), a.frame.radius))
        if abs(facing) > math.sqrt(2 * ALONG) or \
                abs(abs(gap) - abs(r + value)) > 2 * NEAR:
            raise not_held
        return {"kind": kind, "flip": gap < 0, "offset": _number(value)}
    # a mate or a flush
    if ka == c3.PLANE and kb == c3.PLANE:
        if 1 - abs(facing) > ALONG:
            raise not_held
        return {"kind": c3.FLUSH if facing > 0 else c3.MATE,
                "offset": _number(near(_dot(delta, da)))}
    if ka in c3.AXIAL and kb in c3.AXIAL:
        if abs(value) > NEAR:
            raise ValueError("two axes held apart are not carried over")
        if 1 - abs(facing) > ALONG or _off_line(ob, oa, da) > NEAR:
            raise not_held
        return {"kind": c3.MATE, "offset": "0"}
    if c3.POINT in (ka, kb):
        raise ValueError("it holds a point")
    if abs(facing) > math.sqrt(2 * ALONG):
        raise not_held
    return {"kind": c3.MATE, "offset": _number(near(
        _dot(delta, da) if ka == c3.PLANE else -_dot(delta, db)))}


def carry(doc: AssemblyDocument, placed: Dict[int, int],
          wanted: Sequence[Dict[str, Any]]
          ) -> Tuple[int, List[Tuple[str, str]], List[int]]:
    """Add what ``wanted`` asks between the components ``placed`` (their
    number in the list they came in by, and the occurrence each became).
    How many were, the others with why not, and every occurrence one of
    those holds, which has lost something that held it."""
    pieces: Dict[int, Tuple[Any, _Pieces]] = {}
    done, left, loose = 0, [], []
    for n, want in enumerate(wanted, 1):
        name = str(want.get("name") or "") or "%s %d" % (
            want.get("kind", "constraint"), n)
        ends = [want.get("a") or {}, want.get("b") or {}]
        ids = [0 if e.get("component") == -1
               else placed.get(e.get("component")) for e in ends]
        try:
            if want.get("why"):
                raise ValueError(str(want["why"]))
            kind = str(want.get("kind"))
            if kind not in (c3.MATE, c3.FLUSH, c3.ANGLE, c3.INSERT,
                            c3.TANGENT):
                raise ValueError("InventCraft has no %s like it" % kind)
            if None in ids:
                raise ValueError("a component it holds did not come in")
            if ids[0] == ids[1]:
                raise ValueError("both its ends are on one component")
            a, b = (_hold(doc, e, i, pieces) for e, i in zip(ends, ids))
            fields = _fitted(doc, kind, float(want.get("value") or 0.0),
                             a, b)
        except ValueError as exc:
            if not want.get("suppressed"):
                loose += [i for i in ids if i]
            left.append((name, str(exc)))
            continue
        doc.add_constraint(AssemblyConstraint(
            name=name, a=a, b=b, suppressed=bool(want.get("suppressed")),
            **fields))
        done += 1
    return done, left, loose


def let_go(doc: AssemblyDocument, free: Sequence[int]) -> bool:
    """Unground ``free``, now that constraints hold them, when everything
    then still stands where it was put; otherwise all stay grounded."""
    before = {o.id: o.placement.copy() for o in doc.occurrences}
    held = {o.id: o.grounded for o in doc.occurrences}
    for o in doc.occurrences:
        if o.id in free:
            o.grounded = False
    report = doc.rebuild()
    moved = any(
        math.dist(o.placement.position, before[o.id].position) > 0.01
        or abs(o.placement.matrix() - before[o.id].matrix()).max() > 1e-5
        for o in doc.occurrences)
    if moved or not report.ok:
        for o in doc.occurrences:
            o.placement, o.grounded = before[o.id], held[o.id]
        doc.rebuild()
        return False
    return True
