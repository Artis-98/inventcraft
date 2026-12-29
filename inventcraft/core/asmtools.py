"""Assembly tools: assembling by ports, patterns and stacks, mirrored
components, replacing a component and keeping its constraints, joints
that drive each other, limits and Drive, positional representations,
holes and cutouts through several parts, and keep-outs.

The records here are kept by the AssemblyDocument (assembly.py) and saved
with it; the functions change an assembly the way a person would through
the window, so the window, the agent and a test all call the same ones.
"""
from __future__ import annotations

import json
import math
import os
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np

from . import constraints3d, kernel, ports as portlib
from .constraints3d import (ANGLE, AXIS, FLUSH, INSERT, MATE, PLANE, Frame,
                            Placement)

# --------------------------------------------------------------------------
# records
# --------------------------------------------------------------------------


def count_text(value: Any) -> Any:
    """A count as it is kept: a whole number, or the expression typed."""
    text = str(value).strip()
    try:
        return int(round(float(text)))
    except ValueError:
        return text


@dataclass
class ComponentPattern:
    """Copies of components in a row, a grid or round an axis, that
    follow their originals: move the original and its copies come too,
    change the count and copies come and go."""

    id: int = 0
    name: str = "Component Pattern"
    kind: str = "rect"                      # rect or circ
    sources: List[int] = field(default_factory=list)
    # how many, a number or an expression of the assembly's parameters
    count: Any = 2
    spacing: str = "20"
    direction: Tuple[float, float, float] = (1.0, 0.0, 0.0)
    count2: Any = 1
    spacing2: str = "20"
    direction2: Tuple[float, float, float] = (0.0, 1.0, 0.0)
    # round an axis: through origin along axis, the angle all of them
    # span (360 shares a full turn out evenly)
    origin: Tuple[float, float, float] = (0.0, 0.0, 0.0)
    axis: Tuple[float, float, float] = (0.0, 0.0, 1.0)
    angle: str = "360"
    # the copies: one list per place after the first, in the order of
    # the sources
    members: List[List[int]] = field(default_factory=list)

    def places(self) -> int:
        """How many there are now, the originals included."""
        return len(self.members) + 1

    def to_dict(self) -> Dict[str, Any]:
        return {"id": self.id, "name": self.name, "kind": self.kind,
                "sources": list(self.sources), "count": self.count,
                "spacing": self.spacing, "direction": list(self.direction),
                "count2": self.count2, "spacing2": self.spacing2,
                "direction2": list(self.direction2),
                "origin": list(self.origin), "axis": list(self.axis),
                "angle": self.angle,
                "members": [list(m) for m in self.members]}

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "ComponentPattern":
        return cls(int(d.get("id", 0)), str(d.get("name", "")),
                   str(d.get("kind", "rect")),
                   [int(i) for i in d.get("sources") or []],
                   count_text(d.get("count", 2)), str(d.get("spacing", "20")),
                   tuple(float(c) for c in d.get("direction", (1, 0, 0))),
                   count_text(d.get("count2", 1)), str(d.get("spacing2", "20")),
                   tuple(float(c) for c in d.get("direction2", (0, 1, 0))),
                   tuple(float(c) for c in d.get("origin", (0, 0, 0))),
                   tuple(float(c) for c in d.get("axis", (0, 0, 1))),
                   str(d.get("angle", "360")),
                   [[int(i) for i in m] for m in d.get("members") or []])


MOTION_KINDS = ("gear", "belt", "screw", "rack", "cam", "linear")
MOTION_LABELS = {"gear": "Gear", "belt": "Belt", "screw": "Screw",
                 "rack": "Rack and Pinion", "cam": "Cam",
                 "linear": "Linear Coupler"}


@dataclass
class MotionLink:
    """One constraint's value driven by another's, the way a joint
    passes motion on: two gears or a belt by a ratio, a lead screw's turn
    into travel, a pinion along a rack, a cam's lift.

    gear, belt   driven angle = ratio x driver angle
    screw        driven distance = driver angle / 360 x lead (ratio)
    rack         driven distance = driver angle in radians x pitch radius
    cam          driven distance = lift x (1 - cos(driver angle)) / 2
    linear       driven distance = ratio x driver distance
    """

    id: int = 0
    kind: str = "gear"
    driver: int = 0                 # a constraint's id
    driven: int = 0
    ratio: str = "1"                # the ratio, lead, radius or lift
    offset: str = "0"               # added to the driven value
    # a constraint inside a sub-assembly here: which one, by name, and
    # the component it is in; driven is 0 then
    inside: str = ""
    within: int = 0

    def value(self, driver_value: float, ratio: float, offset: float
              ) -> float:
        if self.kind in ("gear", "belt", "linear"):
            return ratio * driver_value + offset
        if self.kind == "screw":
            return driver_value / 360.0 * ratio + offset
        if self.kind == "rack":
            return math.radians(driver_value) * ratio + offset
        if self.kind == "cam":
            return ratio * (1.0 - math.cos(math.radians(driver_value))) \
                / 2.0 + offset
        return driver_value

    def to_dict(self) -> Dict[str, Any]:
        return {"id": self.id, "kind": self.kind, "driver": self.driver,
                "driven": self.driven, "ratio": self.ratio,
                "offset": self.offset,
                **({"inside": self.inside, "within": self.within}
                   if self.within else {})}

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "MotionLink":
        return cls(int(d.get("id", 0)), str(d.get("kind", "gear")),
                   int(d.get("driver", 0)), int(d.get("driven", 0)),
                   str(d.get("ratio", "1")), str(d.get("offset", "0")),
                   str(d.get("inside", "") or ""),
                   int(d.get("within", 0) or 0))


@dataclass
class AssemblyCut:
    """A feature of the assembly that cuts its parts where they sit, the
    parts' own files untouched: a hole through several at once, or one
    component's body (and a clearance round it) cut out of others."""

    id: int = 0
    name: str = "Assembly Hole"
    kind: str = "hole"              # hole or body
    origin: Tuple[float, float, float] = (0.0, 0.0, 0.0)
    direction: Tuple[float, float, float] = (0.0, 0.0, -1.0)
    diameter: float = 5.0
    depth: float = 0.0              # 0 goes through everything
    # the component whose body is cut out, for a body cut
    source: int = 0
    clearance: float = 0.0
    # what it cuts; none cuts every component it meets
    targets: List[int] = field(default_factory=list)
    suppressed: bool = False
    # a joint between two parts (kind "joint"): source is A, the one
    # target B; fingers, tabs, dovetails or a twist lock where they meet
    joint: str = "finger"
    count: int = 5
    tab: float = 10.0
    angle: float = 10.0
    turn: float = 30.0
    # made from one of the assembly's own sketches (GitHub #56): kind
    # "extrude", its closed regions run out square to the sketch, or kind
    # "sketch_holes", a hole at each of its points and circle centres.
    # ``profiles`` are points inside the regions taken, in the sketch's
    # coordinates (none: every region); ``flip`` runs it the other way
    sketch: int = 0
    profiles: List[Tuple[float, float]] = field(default_factory=list)
    flip: bool = False
    # an Extrude of the assembly's: the part's own extrusion, every extent
    # and direction it has, always a cut, as ExtrudeFeature.to_dict keeps
    # it; its To and From when they are faces of components, as the
    # attachments that find them where the components are now
    feature: Dict[str, Any] = field(default_factory=dict)
    to_on: Dict[str, Any] = field(default_factory=dict)
    from_on: Dict[str, Any] = field(default_factory=dict)
    # why it did not cut, from the last time the assembly was built
    error: str = field(default="", compare=False)

    def tools(self, doc) -> List[Any]:
        """The cutting bodies in the assembly's space: the hole, or each
        solid of the component, grown by the clearance."""
        if self.kind in ("extrude", "sketch_holes"):
            return self._sketch_tools(doc)
        if self.kind == "body":
            occ = doc.occurrence(self.source)
            if occ is None:
                return []
            body = occ._uncut if occ._uncut is not None else occ.shape
            if body is None:
                return []
            body = body.Moved(occ.placement.location())
            out = []
            for solid in kernel.solids(body) or [body]:
                out.append(_grown(solid, self.clearance))
            return out
        from OCP.BRepPrimAPI import BRepPrimAPI_MakeCylinder
        from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt

        d = portlib._unit(self.direction)
        depth = self.depth if self.depth > 1e-9 else 1e5
        start = np.asarray(self.origin, float) - np.asarray(d) * (
            1e-3 if self.depth > 1e-9 else 1e4)
        return [BRepPrimAPI_MakeCylinder(
            gp_Ax2(gp_Pnt(*[float(c) for c in start]), gp_Dir(*d)),
            self.diameter / 2.0, depth + (1e-3 if self.depth > 1e-9
                                          else 1e4)).Shape()]

    def extrusion(self, doc):
        """The part's ExtrudeFeature this cut is, ready to make its tool
        in ``context_of(doc)``; None for the older kind with no feature."""
        if not self.feature:
            return None
        from .features import ExtrudeFeature
        f = ExtrudeFeature()
        f.load_fields(dict(self.feature))
        f.id, f.name, f.operation = self.id, self.name, "cut"
        f.sketch_id = self.sketch
        return f

    def _extruded(self, doc) -> List[Any]:
        """Its tool, made as a part's Extrude makes it, against the parts
        where they sit now."""
        from .features import FeatureError, resolve_profile
        f = self.extrusion(doc)
        ctx = context_of(doc, self)
        if ctx is None:
            return []
        try:
            profile, plane = resolve_profile(ctx, f.profiles, f.name,
                                             f.sketch_id)
            taper = ctx.evaluate(f.taper, "%s taper" % f.name)
            sign = -1.0 if f.reversed else 1.0
            return [f._tool(ctx, profile, plane, plane.normal, taper, sign)]
        except FeatureError:
            raise
        except kernel.KernelError as exc:
            raise FeatureError("%s: %s" % (f.name, exc)) from exc

    def _sketch_tools(self, doc) -> List[Any]:
        held = doc.sketch(self.sketch) if hasattr(doc, "sketch") else None
        if held is None or held.sketch is None:
            return []
        if self.kind == "extrude" and self.feature:
            return self._extruded(doc)
        sketch = held.sketch
        n = [float(c) for c in sketch.plane.normal]
        if self.flip:
            n = [-c for c in n]
        if self.kind == "sketch_holes":
            from .features import hole_centres
            out = []
            for pid, what in hole_centres(sketch).items():
                if what == "arc":
                    continue
                p = sketch.points[pid]
                out.append(_cylinder(sketch.plane.to_3d(p.x, p.y), n,
                                     self.diameter, self.depth))
            return out
        regions = kernel.sketch_regions(sketch)
        if self.profiles:
            chosen = []
            for u, v in self.profiles:
                best = min(regions, default=None, key=lambda r: (
                    (r["centre"][0] - u) ** 2 + (r["centre"][1] - v) ** 2))
                if best is not None and best not in chosen:
                    chosen.append(best)
            regions = chosen
        out = []
        for region in regions:
            face = region["face"]
            if self.depth > 1e-9:
                out.append(kernel.extrude(face, n, self.depth))
            else:
                # through everything, both ways from the sketch
                out.append(kernel.extrude(face, n, 1e5))
                out.append(kernel.extrude(face, n, -1e5))
        return out

    def to_dict(self) -> Dict[str, Any]:
        return {"id": self.id, "name": self.name, "kind": self.kind,
                "origin": list(self.origin),
                "direction": list(self.direction),
                "diameter": self.diameter, "depth": self.depth,
                "source": self.source, "clearance": self.clearance,
                "targets": list(self.targets), "suppressed": self.suppressed,
                **({"joint": self.joint, "count": int(self.count),
                    "tab": self.tab, "angle": self.angle, "turn": self.turn}
                   if self.kind == "joint" else {}),
                **({"sketch": self.sketch,
                    "profiles": [list(p) for p in self.profiles],
                    "flip": self.flip}
                   if self.kind in ("extrude", "sketch_holes") else {}),
                **({"feature": dict(self.feature)} if self.feature else {}),
                **({"to_on": dict(self.to_on)} if self.to_on else {}),
                **({"from_on": dict(self.from_on)} if self.from_on else {})}

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "AssemblyCut":
        return cls(int(d.get("id", 0)), str(d.get("name", "")),
                   str(d.get("kind", "hole")),
                   tuple(float(c) for c in d.get("origin", (0, 0, 0))),
                   tuple(float(c) for c in d.get("direction", (0, 0, -1))),
                   float(d.get("diameter", 5.0)), float(d.get("depth", 0.0)),
                   int(d.get("source", 0)), float(d.get("clearance", 0.0)),
                   [int(i) for i in d.get("targets") or []],
                   bool(d.get("suppressed", False)),
                   str(d.get("joint", "finger")), int(d.get("count", 5)),
                   float(d.get("tab", 10.0)), float(d.get("angle", 10.0)),
                   float(d.get("turn", 30.0)),
                   int(d.get("sketch", 0)),
                   [(float(p[0]), float(p[1]))
                    for p in d.get("profiles") or []],
                   bool(d.get("flip", False)),
                   dict(d.get("feature") or {}),
                   dict(d.get("to_on") or {}),
                   dict(d.get("from_on") or {}))


def context_of(doc, cut: Optional["AssemblyCut"] = None):
    """A part's build context standing in for the assembly, for an
    assembly Extrude: the parts where they sit as the body it cuts and
    stops at, the assembly's sketches, its origin and work planes, and the
    faces of components its To and From were picked on."""
    from .features import Body, BuildContext, plane_from_face
    scope = dict(getattr(doc, "component_values", None) or {})
    try:
        scope.update(doc.params.scope())
    except Exception:                                       # noqa: BLE001
        pass
    ctx = BuildContext(scope)
    for held in getattr(doc, "sketches", None) or []:
        if held.sketch is not None:
            ctx.sketches[held.id] = held.sketch
    placed = []
    for occ in doc.active():
        if occ.shape is None or not occ.visible:
            continue
        shape = occ.placed()
        if shape is not None and not shape.IsNull():
            placed.append(shape)
    if placed:
        ctx.bodies = [Body("Assembly", kernel.compound(placed))]
    for item in getattr(doc, "work", None) or []:
        if item.kind != "plane":
            continue
        try:
            from . import asm_work
            frame = asm_work.world_frame(doc, item)
        except Exception:                                   # noqa: BLE001
            frame = None
        if frame is not None:
            ctx.planes["work:%d" % item.id] = _frame_plane(frame, item.name)
    if cut is not None:
        from .assembly import Attachment
        for key, on in (("__from", cut.from_on), ("__to", cut.to_on)):
            if not on:
                continue
            try:
                face = doc.world_shape(Attachment.from_dict(on))
            except Exception:                               # noqa: BLE001
                face = None
            plane = plane_from_face(face) if face is not None else None
            if plane is not None:
                ctx.planes[key] = plane
            ctx.faces = getattr(ctx, "faces", {})
            ctx.faces[key] = face
    return ctx


def _frame_plane(frame, name: str):
    from .sketch import SketchPlane
    n = frame.direction
    seed = (1.0, 0.0, 0.0) if abs(n[0]) < 0.9 else (0.0, 1.0, 0.0)
    dot = sum(a * b for a, b in zip(seed, n))
    x = tuple(seed[i] - dot * n[i] for i in range(3))
    return SketchPlane(tuple(frame.origin), tuple(n), x, name)


def _cylinder(origin, direction, diameter: float, depth: float):
    """A hole's body: ``depth`` along ``direction`` from ``origin``, or
    with no depth right through everything, both ways."""
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeCylinder
    from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt

    d = portlib._unit(direction)
    start = np.asarray(origin, float) - np.asarray(d) * (
        1e-3 if depth > 1e-9 else 1e4)
    length = depth + 1e-3 if depth > 1e-9 else 2e4
    return BRepPrimAPI_MakeCylinder(
        gp_Ax2(gp_Pnt(*[float(c) for c in start]), gp_Dir(*d)),
        diameter / 2.0, length).Shape()


def add_sketch_cut(doc, sketch_id: int, kind: str = "extrude",
                   profiles: Sequence[Tuple[float, float]] = (),
                   depth: float = 0.0, flip: bool = False,
                   diameter: float = 5.0, targets: Sequence[int] = (),
                   name: str = "") -> AssemblyCut:
    """A cut made from one of the assembly's sketches: its regions run
    out square to it ("extrude"), or a hole at each of its points
    ("sketch_holes"), through the parts where they sit (GitHub #56)."""
    label = "Extrude Cut" if kind == "extrude" else "Hole"
    count = sum(1 for c in doc.cuts if c.kind == kind) + 1
    cut = AssemblyCut(doc.new_id(), name or "Assembly %s %d" % (label, count),
                      kind, diameter=float(diameter), depth=float(depth),
                      targets=[int(t) for t in targets],
                      sketch=int(sketch_id),
                      profiles=[(float(u), float(v)) for u, v in profiles],
                      flip=bool(flip))
    doc.cuts.append(cut)
    doc.modified = True
    return cut


def _grown(solid, distance: float):
    """A solid grown all round by a clearance: offset, or where the
    offset will not go, its box grown instead."""
    if distance <= 1e-9:
        return solid
    from OCP.BRepCheck import BRepCheck_Analyzer
    from OCP.BRepOffset import BRepOffset_Mode
    from OCP.BRepOffsetAPI import BRepOffsetAPI_MakeOffsetShape
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox
    from OCP.GeomAbs import GeomAbs_JoinType
    from OCP.gp import gp_Pnt

    try:
        maker = BRepOffsetAPI_MakeOffsetShape()
        maker.PerformByJoin(solid, distance, 1e-4,
                            BRepOffset_Mode.BRepOffset_Skin, False, False,
                            GeomAbs_JoinType.GeomAbs_Intersection)
        if maker.IsDone():
            grown = maker.Shape()
            if BRepCheck_Analyzer(grown).IsValid() and \
                    kernel.volume(grown) > kernel.volume(solid):
                return grown
    except Exception:
        pass
    b = kernel.bounding_box(solid)
    return BRepPrimAPI_MakeBox(
        gp_Pnt(b[0] - distance, b[1] - distance, b[2] - distance),
        gp_Pnt(b[3] + distance, b[4] + distance, b[5] + distance)).Shape()


# --------------------------------------------------------------------------
# ports in an assembly
# --------------------------------------------------------------------------

_FOUND: Dict[int, List[portlib.Port]] = {}


def ports_of(doc, occurrence) -> List[portlib.Port]:
    """A component's ports, in its own coordinates: the ones its part
    names, then those found on its body."""
    if occurrence is None or occurrence.shape is None:
        return []
    path = doc.component_path(occurrence)
    named = []
    if path and not path.lower().endswith(".icasm"):
        try:
            named = doc.library.ports(path)
        except Exception:
            named = []
    key = hash(occurrence.shape)
    if key not in _FOUND:
        if len(_FOUND) > 256:
            _FOUND.clear()
        _FOUND[key] = portlib.found(occurrence.shape)
    out = list(named)
    for port in _FOUND[key]:
        if not any(portlib._same(port, n) for n in named):
            out.append(port)
    if path and not path.lower().endswith(".icasm"):
        out = _threaded(out, doc.library.threads(path))
    return out


def _threaded(ports, marks):
    """The ports with the thread of each tapped hole on it."""
    from dataclasses import replace
    from . import threads
    marks = [m for m in marks if m.internal]
    if not marks:
        return ports
    out = []
    for port in ports:
        if port.kind == portlib.BORE:
            for m in marks:
                off = np.subtract(port.origin, m.origin)
                t = float(np.dot(off, m.axis))
                if (abs(2 * m.radius - port.diameter) < 1e-3
                        and abs(np.dot(port.direction, m.axis)) > 0.9999
                        and np.linalg.norm(off - t * np.asarray(m.axis))
                        < 1e-2 and -port.diameter <= t
                        <= m.length + port.diameter):
                    port = replace(port, thread=threads.named(m))
                    break
        out.append(port)
    return out


def bolted_size(a, b) -> str:
    """The screw that joins two holes, M8: a clearance hole over one tapped
    for it.  "" when they are no such pair, and for two alike."""
    from .generators import CLEARANCE, NOMINAL, TAP_DRILL
    if a.kind != portlib.BORE or b.kind != portlib.BORE:
        return ""
    small, big = (a, b) if a.diameter <= b.diameter else (b, a)
    if big.thread:
        return ""
    size = small.thread.split("x")[0].split(" ")[0]
    if not size:
        # no thread is known of it: drilled at just the size for one
        size = next((n for n, d in TAP_DRILL.items()
                     if abs(d - small.diameter) < 0.02
                     and any(abs(c - big.diameter) < 0.02
                             for c in CLEARANCE[n])), "")
    if size not in CLEARANCE:
        return ""
    return size if (NOMINAL[size] < big.diameter
                    <= CLEARANCE[size][2] + 0.05) else ""


def screw_in_clearance(a, b) -> bool:
    """A screw's shank and a hole no bigger than the loosest clearance
    hole for that size (ISO 273, and what a printed one has more)."""
    from .generators import CLEARANCE, NOMINAL
    from .holes import PRINT_ALLOWANCE
    if {a.kind, b.kind} != {portlib.SHAFT, portlib.BORE}:
        return False
    shaft, bore = (a, b) if a.kind == portlib.SHAFT else (b, a)
    size = next((n for n, d in NOMINAL.items()
                 if abs(d - shaft.diameter) < 0.02), "")
    return bool(size) and shaft.diameter < bore.diameter <= \
        CLEARANCE[size][2] + PRINT_ALLOWANCE + 0.05


def world(occurrence, port: portlib.Port) -> portlib.Port:
    """A port where the component sits."""
    p = occurrence.placement
    return portlib.Port(port.name, port.kind, p.apply_point(port.origin),
                        p.apply_direction(port.direction), port.diameter,
                        thread=port.thread)


def used_ports(doc) -> Dict[int, set]:
    """The ports already holding something: occurrence -> names."""
    out: Dict[int, set] = {}
    for c in doc.constraints:
        for a in (c.a, c.b):
            if a.kind == "port" and a.text:
                out.setdefault(a.occurrence, set()).add(a.text)
    return out


def port_named(doc, occurrence, name: str) -> Optional[portlib.Port]:
    """A component's port by name; ``slot +X@120`` is the place 120 mm
    along a rail's slot."""
    from . import slots
    return slots.port(doc, occurrence, name) or portlib.find(
        ports_of(doc, occurrence), name)


def port_frame(doc, attachment, occurrence) -> Optional[Frame]:
    """A port attachment's frame on the body as it is now, found again by
    its name; the last one known when the name has gone."""
    port = port_named(doc, occurrence, attachment.text)
    if port is None:
        return attachment.frame
    attachment.frame = port.frame()
    return attachment.frame


def _rotation_between(a, b) -> np.ndarray:
    """The rotation taking unit vector a onto unit vector b."""
    a = np.asarray(portlib._unit(a))
    b = np.asarray(portlib._unit(b))
    v = np.cross(a, b)
    c = float(np.dot(a, b))
    if np.linalg.norm(v) < 1e-12:
        if c > 0:
            return np.eye(3)
        # a half turn about any axis square to a
        other = np.array([1.0, 0, 0]) if abs(a[0]) < 0.9 else \
            np.array([0, 1.0, 0])
        axis = np.cross(a, other)
        axis /= np.linalg.norm(axis)
        return 2.0 * np.outer(axis, axis) - np.eye(3)
    k = np.array([[0, -v[2], v[1]], [v[2], 0, -v[0]], [-v[1], v[0], 0]])
    return np.eye(3) + k + k @ k * (1.0 / (1.0 + c))


def snap(occurrence, port: portlib.Port, target: portlib.Port,
         offset: float = 0.0) -> None:
    """Move a component so its port sits on a target port, facing it."""
    here = world(occurrence, port)
    R = _rotation_between(here.direction,
                          tuple(-c for c in target.direction))
    P = occurrence.placement
    rot = R @ P.matrix()
    origin_after = rot @ np.asarray(port.origin, float)
    goal = np.asarray(target.origin, float) + np.asarray(
        portlib._unit(target.direction)) * offset
    occurrence.placement = Placement(
        [float(c) for c in goal - origin_after],
        list(constraints3d.rotation_vector(rot)))


def connect(doc, a_id: int, a_port: str, b_id: int, b_port: str,
            offset: str = "0", flip: bool = False, name: str = "",
            move: bool = True):
    """Port to port: Insert for two circles, Mate for two faces.  The
    first component is moved onto the second before solving, so the
    solver starts where the answer is."""
    from .assembly import AssemblyConstraint, Attachment

    a_occ, b_occ = doc.occurrence(a_id), doc.occurrence(b_id)
    if a_occ is None or b_occ is None:
        raise ValueError("no such component")
    pa = port_named(doc, a_occ, a_port)
    pb = port_named(doc, b_occ, b_port)
    if pa is None:
        raise ValueError("%s has no port %s" % (a_occ.label, a_port))
    if pb is None:
        raise ValueError("%s has no port %s" % (b_occ.label, b_port))
    kind = MATE if pa.kind == portlib.FACE or pb.kind == portlib.FACE \
        else INSERT
    constraint = AssemblyConstraint(
        id=doc.new_id(), kind=kind,
        name=name or "%s %s:%s" % ("Insert" if kind == INSERT else "Mate",
                                   a_occ.label, pa.name),
        a=Attachment(occurrence=a_id, kind="port", frame=pa.frame(),
                     text=pa.name),
        b=Attachment(occurrence=b_id, kind="port", frame=pb.frame(),
                     text=pb.name),
        offset=str(offset), flip=flip)
    if move and not a_occ.grounded:
        try:
            value = float(offset)
        except ValueError:
            value = 0.0
        snap(a_occ, pa, world(b_occ, pb), value)
    doc.constraints.append(constraint)
    doc.modified = True
    return constraint


def _pair_cost(pa, wa, pb, wb) -> float:
    """Closest size first, a shaft's root into a hole's mouth before its
    tip (a bolt goes in to its head), then the nearest."""
    size = 0.0 if bolted_size(pa, pb) else abs(pa.diameter - pb.diameter)
    tip = 0.0 if (pa.root or pb.root or pa.kind == portlib.BORE) else 1.0
    return size * 10.0 + tip + math.dist(wa.origin, wb.origin) * 0.001


def fit_candidates(doc, moving_id: int, target_id: int = 0, slack: float = 1.0,
                   align_bores: bool = False):
    """Yield candidate costs without solving. Keep enumeration lazy for large sets.

    Bore pairs are optional locating suggestions, never automatic shaft fits.
    """
    moving = doc.occurrence(moving_id)
    if moving is None or moving.suppressed:
        return
    used = used_ports(doc)
    mine = [(p, world(moving, p)) for p in ports_of(doc, moving)
            if p.name not in used.get(moving_id, set()) and p.kind != portlib.FACE]
    if not mine:
        return

    def bore_centre(pairs):
        points = [w.origin for p, w in pairs if p.kind == portlib.BORE]
        return np.mean(points, axis=0) if points else None

    centre = bore_centre(mine) if align_bores else None
    for other in doc.active():
        if other.id == moving_id or other.shape is None:
            continue
        if target_id and other.id != target_id:
            continue
        theirs = [(p, world(other, p)) for p in ports_of(doc, other)
                  if p.name not in used.get(other.id, set())]
        destination = bore_centre(theirs) if align_bores else None
        for pa, wa in mine:
            for pb, wb in theirs:
                locating = align_bores and pa.kind == pb.kind == portlib.BORE
                if not locating and not portlib.fits(pa, pb):
                    continue
                # a screw's standard hole may be wider than the usual slack,
                # never than a tighter one that was asked for
                if (abs(pa.diameter - pb.diameter) > slack
                        and (slack < 1.0 or not screw_in_clearance(pa, pb))
                        and not (locating and bolted_size(pa, pb))):
                    continue
                distance = math.dist(wa.origin, wb.origin)
                facing = sum(a * b for a, b in zip(wa.direction, wb.direction))
                cost = _pair_cost(pa, wa, pb, wb)
                if locating:
                    # Prefer opposing mouths at corresponding positions in
                    # the pattern, even when the parts start far apart.
                    delta = (wa.origin - centre) - (wb.origin - destination)
                    normal = np.asarray(wa.direction)
                    radial = delta - np.dot(delta, normal) * normal
                    cost += (1 + facing) * 10 + float(np.linalg.norm(radial))
                yield cost, pa, other, pb, distance, facing


def locating_pairs(doc, moving, a, target, b, slack=1.0):
    """Second datum holes on the same pair of faces, at equal pitch.

    Rank the widest baseline first. For symmetric patterns, prefer the
    smallest rotation after the initial snap. No changes to either part.
    """
    if not a or not b or a.kind != portlib.BORE or b.kind != portlib.BORE:
        return
    used = used_ports(doc)

    def neighbours(occ, port):
        for other in ports_of(doc, occ):
            if other.kind != portlib.BORE or other.name in used.get(occ.id, ()):
                continue
            if np.dot(port.direction, other.direction) < 0.999999:
                continue
            delta = np.subtract(other.origin, port.origin)
            length = float(np.linalg.norm(delta))
            if length > 1e-4 and abs(np.dot(port.direction, delta)) < 1e-5:
                yield other, length, occ.placement.matrix() @ (delta / length)

    rotation = _rotation_between(world(moving, a).direction,
                                 tuple(-x for x in world(target, b).direction))
    by_pitch = {}
    for q, pitch, vector in neighbours(target, b):
        by_pitch.setdefault(round(pitch, 5), []).append((q, pitch, vector))
    for p, pitch, vector in neighbours(moving, a):
        for q, length, other in by_pitch.get(round(pitch, 5), ()):
            if ((abs(p.diameter - q.diameter) <= slack or bolted_size(p, q))
                    and abs(pitch - length) < 1e-6):
                yield p, q, pitch, float(np.dot(rotation @ vector, other))


def locate(doc, moving, a, target, b, p, q):
    """Seat the first bore, then align a second axis to remove spin."""
    first = connect(doc, moving.id, a.name, target.id, b.name)
    pivot = world(target, b)
    normal = np.asarray(pivot.direction)
    source = np.subtract(world(moving, p).origin, pivot.origin)
    dest = np.subtract(world(target, q).origin, pivot.origin)
    angle = math.atan2(np.dot(normal, np.cross(source, dest)), np.dot(source, dest))
    matrix = constraints3d.rotation_matrix(normal * angle) @ moving.placement.matrix()
    moving.placement = Placement(
        list(map(float, np.asarray(pivot.origin) - matrix @ np.asarray(a.origin))),
        list(constraints3d.rotation_vector(matrix)))
    second = connect(doc, moving.id, p.name, target.id, q.name,
                     name="Locate %s:%s" % (moving.label, p.name), move=False)
    second.kind = MATE
    return first, second


def intent(doc, moving_id: int, target_id: int = 0,
           slack: float = 1.0):
    """Use the best free matching pair, as in the ranked suggestions."""
    best = min(fit_candidates(doc, moving_id, target_id, slack),
               key=lambda row: row[0], default=None)
    if best is None:
        return None
    _, pa, other, pb, _, _ = best
    return connect(doc, moving_id, pa.name, other.id, pb.name)


def _base_label(occurrence) -> str:
    """A component's name without its :n, so a copy is Bracket:2."""
    name = occurrence.name or occurrence.label
    head, sep, tail = name.rpartition(":")
    return head if sep and tail.isdigit() else name


def copy_occurrence(doc, occurrence, placement: Optional[Placement] = None):
    """Another of the same component, named like it (Bracket:2)."""
    from .assembly import Occurrence
    from .fileformat import ComponentRef

    ref = ComponentRef.from_dict(occurrence.ref.to_dict())
    new = Occurrence(id=doc.new_id(), ref=ref,
                     name=doc.unique_name(_base_label(occurrence)),
                     placement=(placement or occurrence.placement).copy(),
                     model_state=occurrence.model_state)
    new.flexible, new.flex = occurrence.flexible, dict(occurrence.flex)
    new.shape = occurrence.shape
    new._built = occurrence._built
    doc.occurrences.append(new)
    doc.modified = True
    return new


def place_patterned(doc, fastener_id: int) -> List[int]:
    """Place Patterned: a component put in one hole by its port, put in
    every other hole like it, a copy for each with the same constraint.
    The holes are the target's ports of the same size, facing the same
    way, not holding anything yet."""
    fastener = doc.occurrence(fastener_id)
    held = next((c for c in doc.constraints
                 if c.a.kind == "port" and c.b.kind == "port"
                 and fastener_id in (c.a.occurrence, c.b.occurrence)), None)
    if fastener is None or held is None:
        raise ValueError("put it in one hole by its port first")
    mine, theirs = (held.a, held.b) if held.a.occurrence == fastener_id \
        else (held.b, held.a)
    target = doc.occurrence(theirs.occurrence)
    target_ports = ports_of(doc, target)
    first = portlib.find(target_ports, theirs.text)
    if first is None:
        raise ValueError("the hole it is in is gone")
    used = used_ports(doc).get(target.id, set())
    added = []
    for port in target_ports:
        if port.name in used or port.name == first.name:
            continue
        if port.kind != first.kind or abs(port.diameter - first.diameter) \
                > 1e-3 or portlib._dot(port.direction, first.direction) \
                < 1 - 1e-6:
            continue
        copy = copy_occurrence(doc, fastener)
        connect(doc, copy.id, mine.text, target.id, port.name,
                held.offset, held.flip)
        added.append(copy.id)
    return added


# --------------------------------------------------------------- stacks

_AXES = {"X": (1.0, 0.0, 0.0), "Y": (0.0, 1.0, 0.0), "Z": (0.0, 0.0, 1.0)}


def stack(doc, source_id: int, count: int, axis: str = "Z",
          gap: str = "0") -> List[int]:
    """n of a part back to back along one of its own axes, each mated to
    the one before and on its axis: washers on a bolt, plates in a pile,
    gears on a shaft."""
    from .assembly import AssemblyConstraint, Attachment

    source = doc.occurrence(source_id)
    if source is None or source.shape is None:
        raise ValueError("no such component")
    a = np.asarray(_AXES[axis.upper()])
    box = kernel.bounding_box(source.shape)
    lo = np.array(box[:3], float)
    hi = np.array(box[3:], float)
    centre = (lo + hi) / 2.0
    k = int(np.argmax(np.abs(a)))
    thick = float(hi[k] - lo[k])
    try:
        g = float(gap)
    except ValueError:
        g = 0.0
    top = centre.copy()
    top[k] = hi[k]
    bottom = centre.copy()
    bottom[k] = lo[k]
    step = np.asarray(source.placement.apply_direction(a)) * (thick + g)
    out, before = [], source
    for i in range(1, int(count)):
        copy = copy_occurrence(doc, source,
                               source.placement.translated(step * i))
        doc.constraints.append(AssemblyConstraint(
            id=doc.new_id(), kind=MATE,
            name="Stack Mate %d" % i,
            a=Attachment(occurrence=copy.id, kind="face",
                         frame=Frame(PLANE, tuple(bottom), tuple(-a), 0.0,
                                     "stack bottom")),
            b=Attachment(occurrence=before.id, kind="face",
                         frame=Frame(PLANE, tuple(top), tuple(a), 0.0,
                                     "stack top")),
            offset=gap))
        doc.constraints.append(AssemblyConstraint(
            id=doc.new_id(), kind=MATE, name="Stack Axis %d" % i,
            a=Attachment(occurrence=copy.id, kind="edge",
                         frame=Frame(AXIS, tuple(centre), tuple(a), 0.0,
                                     "stack axis")),
            b=Attachment(occurrence=before.id, kind="edge",
                         frame=Frame(AXIS, tuple(centre), tuple(a), 0.0,
                                     "stack axis"))))
        out.append(copy.id)
        before = copy
    doc.modified = True
    return out


# ------------------------------------------------------------- patterns

def _count(value: Any, scope) -> int:
    return max(int(round(_eval(value, scope, 1.0))), 1)


def _transforms(doc, pattern: ComponentPattern
                ) -> List[Tuple[np.ndarray, np.ndarray]]:
    """Each place after the first as (rotation, translation) in the
    assembly's space."""
    scope = doc.params.scope()
    out = []
    if pattern.kind == "circ":
        total = _eval(pattern.angle, scope, 360.0)
        n = _count(pattern.count, scope)
        share = total / n if abs(abs(total) - 360.0) < 1e-6 else \
            total / max(n - 1, 1)
        axis = np.asarray(portlib._unit(pattern.axis))
        o = np.asarray(pattern.origin, float)
        for i in range(1, n):
            R = constraints3d.rotation_matrix(
                tuple(axis * math.radians(share * i)))
            out.append((R, o - R @ o))
        return out
    s1 = _eval(pattern.spacing, scope, 20.0)
    s2 = _eval(pattern.spacing2, scope, 20.0)
    d1 = np.asarray(portlib._unit(pattern.direction))
    d2 = np.asarray(portlib._unit(pattern.direction2))
    along = _count(pattern.count, scope)
    for j in range(_count(pattern.count2, scope)):
        for i in range(along):
            if i == 0 and j == 0:
                continue
            out.append((np.eye(3), d1 * s1 * i + d2 * s2 * j))
    return out


def must_work_out(doc, text, what: str) -> str:
    """A number or an expression as typed, refused when it cannot be worked
    out: a misspelt name used to count as some default number."""
    from .params import ExpressionError, evaluate
    text = str(text).strip()
    scope = dict(getattr(doc, "component_values", None) or {})
    scope.update(doc.params.scope())
    try:
        evaluate(text, scope)
    except ExpressionError as exc:
        raise ValueError("%s %r: %s" % (what, text, exc)) from exc
    return text


def _eval(text: str, scope, fallback: float) -> float:
    from .params import evaluate

    try:
        return float(evaluate(str(text), scope))
    except Exception:
        return fallback


def pattern_components(doc, sources: Sequence[int], kind: str = "rect",
                       **values) -> ComponentPattern:
    """A pattern of components that follows its originals."""
    pattern = ComponentPattern(id=doc.new_id(), kind=kind,
                               sources=[int(s) for s in sources])
    for key, value in values.items():
        if not hasattr(pattern, key):
            raise ValueError("a component pattern has no %s" % key)
        if key in ("spacing", "spacing2", "angle", "count", "count2"):
            must_work_out(doc, value, key)
        setattr(pattern, key, value)
    pattern.name = "Component Pattern %d" % (len(doc.patterns) + 1)
    doc.patterns.append(pattern)
    update_pattern(doc, pattern)
    return pattern


def update_pattern(doc, pattern: ComponentPattern) -> None:
    """Copies made or dropped to the pattern's count, and every copy put
    where it belongs from where its original is."""
    want = len(_transforms(doc, pattern))
    while len(pattern.members) > want:
        for oid in pattern.members.pop():
            doc.remove_occurrence(oid)
    while len(pattern.members) < want:
        row = []
        for sid in pattern.sources:
            source = doc.occurrence(sid)
            if source is None:
                continue
            copy = copy_occurrence(doc, source)
            copy.pattern = pattern.id
            row.append(copy.id)
        pattern.members.append(row)
    place_patterns(doc)
    doc.modified = True


def count_patterns(doc) -> None:
    """Copies made or dropped where a count is an expression and what it
    comes to has changed."""
    from .params import ExpressionError, evaluate
    scope = doc.params.scope()
    for pattern in list(doc.patterns):
        typed = [v for v in (pattern.count, pattern.count2)
                 if isinstance(v, str)]
        try:
            for text in typed:
                evaluate(text, scope)
        except ExpressionError:
            continue            # a name that has gone: left as it is
        if typed and len(_transforms(doc, pattern)) != len(pattern.members):
            was = doc.modified
            update_pattern(doc, pattern)
            doc.modified = was


def moved(placement: Placement, R, t) -> Placement:
    """A placement turned by R and then shifted by t, in the assembly."""
    pos = R @ np.asarray(placement.position, float) + t
    return Placement([float(c) for c in pos], list(
        constraints3d.rotation_vector(R @ placement.matrix())))


def across(doc, constraint) -> None:
    """Which way across its axis a joint measures its turn on each part,
    set from how the two stand: brought round to face each other the
    shortest way, that is where the turn is 0."""
    a, b = doc.world_frame(constraint.a), doc.world_frame(constraint.b)
    if a is None or b is None:
        return
    da = np.asarray(portlib._unit(a.direction), float)
    db = np.asarray(portlib._unit(b.direction), float)
    want = da if constraint.flip else -da

    def of(attachment) -> np.ndarray:
        held = doc.occurrence(attachment.occurrence)
        return held.placement.matrix() if held is not None else np.eye(3)
    Ra, Rb = of(constraint.a), of(constraint.b)
    # across the axis along whichever of the first part's own axes is
    # squarest to it
    own = Ra.T @ da
    x = np.eye(3)[int(np.argmin(np.abs(own)))]
    x = x - float(x @ own) * own
    x = Ra @ (x / np.linalg.norm(x))
    c = float(db @ want)
    if c < -1 + 1e-9:
        back = 2.0 * np.outer(x, x) - np.eye(3)     # half a turn about x
    else:
        v = np.cross(db, want)
        cross = np.array([[0, -v[2], v[1]], [v[2], 0, -v[0]],
                          [-v[1], v[0], 0]])
        back = np.eye(3) + cross + cross @ cross / (1.0 + c)
    constraint.across = [[float(v) for v in Ra.T @ x],
                         [float(v) for v in Rb.T @ (back.T @ x)]]


def nearer_flip(doc, constraint) -> bool:
    """Whether a joint's two directions run the same way as they stand:
    a round face or an edge has no front to go by."""
    a, b = doc.world_frame(constraint.a), doc.world_frame(constraint.b)
    if a is None or b is None or a.kind == PLANE and b.kind == PLANE:
        return False
    return float(np.dot(a.direction, b.direction)) > 0.0


class Pinned:
    """A joint that is free to move, set to a value of its own for as long
    as this lasts: what driving it does."""

    def __init__(self, constraint) -> None:
        self.c, self.was = constraint, getattr(constraint, "loose", False)

    def __enter__(self):
        if self.was:
            self.c.loose = False
        return self.c

    def __exit__(self, *_exc) -> None:
        if self.was:
            self.c.loose = True


def present_value(doc, constraint) -> Optional[float]:
    """The value a mate, a flush, an angle or a joint would have with
    everything left where it is: Inventor's Predict Offset."""
    a, b = doc.world_frame(constraint.a), doc.world_frame(constraint.b)
    if a is None or b is None:
        return None
    na, nb = np.asarray(a.direction, float), np.asarray(b.direction, float)
    if constraint.kind in constraints3d.JOINTS:
        if constraint.kind in (constraints3d.SLIDER, constraints3d.CYLINDER):
            return float((np.asarray(b.origin, float)
                          - np.asarray(a.origin, float)) @ na)
        if constraint.kind != constraints3d.HINGE or not constraint.across:
            return None
        held = [doc.occurrence(t.occurrence) for t in (constraint.a,
                                                       constraint.b)]
        ways = [np.asarray(o.placement.apply_direction(tuple(v))
                           if o is not None else v, float)
                for o, v in zip(held, constraint.across)]
        return math.degrees(constraints3d.turned_by(na, *ways))
    if constraint.kind == constraints3d.ANGLE:
        cos = float(na @ nb) / max(np.linalg.norm(na) * np.linalg.norm(nb),
                                   1e-12)
        return math.degrees(math.acos(max(-1.0, min(1.0, cos))))
    if constraint.kind not in (constraints3d.MATE, constraints3d.FLUSH) \
            or a.kind != constraints3d.PLANE:
        return None
    gap = np.asarray(b.origin, float) - np.asarray(a.origin, float)
    return float(gap @ na) + 0.0


def place_patterns(doc) -> None:
    """Every pattern's copies put where their originals now are."""
    for pattern in doc.patterns:
        for (R, t), row in zip(_transforms(doc, pattern), pattern.members):
            for sid, oid in zip(pattern.sources, row):
                source, copy = doc.occurrence(sid), doc.occurrence(oid)
                if source is None or copy is None:
                    continue
                if (copy.flexible, copy.flex) != (source.flexible,
                                                  source.flex):
                    # a sub-assembly moved inside moves in its copies too
                    copy.flexible, copy.flex = source.flexible, dict(
                        source.flex)
                    copy.shape, copy._built = source.shape, source._built
                copy.placement = moved(source.placement, R, t)


def dissolve_pattern(doc, pattern_id: int) -> None:
    """Keep the copies as ordinary components and drop the pattern."""
    pattern = next((p for p in doc.patterns if p.id == pattern_id), None)
    if pattern is None:
        return
    for row in pattern.members:
        for oid in row:
            occ = doc.occurrence(oid)
            if occ is not None:
                occ.pattern = 0
                occ.grounded = True
    doc.patterns.remove(pattern)
    doc.modified = True


# --------------------------------------------------------------- mirror

def _reflection(normal) -> np.ndarray:
    n = np.asarray(portlib._unit(normal))
    return np.eye(3) - 2.0 * np.outer(n, n)


def _symmetric(shape, M: np.ndarray) -> bool:
    """Whether a body is the same reflected by M about its origin."""
    from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt, gp_Trsf
    from OCP.BRepBuilderAPI import BRepBuilderAPI_Transform

    w, v = np.linalg.eigh(M)
    n = v[:, int(np.argmin(w))]
    t = gp_Trsf()
    t.SetMirror(gp_Ax2(gp_Pnt(0, 0, 0), gp_Dir(*[float(c) for c in n])))
    mirrored = BRepBuilderAPI_Transform(shape, t, True).Shape()
    whole = kernel.volume(shape)
    if whole <= 1e-9:
        return False
    try:
        common = kernel.volume(kernel.common(shape, mirrored)) \
            if hasattr(kernel, "common") else _common_volume(shape, mirrored)
    except Exception:
        return False
    return abs(common - whole) < 1e-4 * whole + 1e-6


def _common(a, b):
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Common
    return BRepAlgoAPI_Common(a, b).Shape()


def _common_volume(a, b) -> float:
    return kernel.volume(_common(a, b))


def mirror_components(doc, ids: Sequence[int], origin, normal,
                      folder: str = "", reuse: Sequence[int] = (),
                      grounded: Optional[bool] = None,
                      keep: bool = False, lost: Optional[List[str]] = None
                      ) -> List[int]:
    """Mirror components about a plane.  A part that is its own mirror
    image about one of its origin planes is placed again turned over; one
    that is not gets a right-hand version beside it, a part of its own
    named "<name> Mirrored", placed where the mirror puts it.  Those in
    ``reuse`` are the same part placed again whatever their shape, and
    ``grounded`` says whether the new ones are; None leaves them as their
    originals are.  ``keep`` holds the new ones as their originals are held,
    the other way about; ``lost`` gets the names of the constraints that
    have nothing to go to on the other side."""
    S = _reflection(normal)
    o = np.asarray(origin, float)
    out = []
    made: Dict[int, Tuple[int, np.ndarray]] = {}
    for oid in ids:
        occ = doc.occurrence(oid)
        if occ is None or occ.shape is None:
            continue
        own, path = (_reflection((1, 0, 0)), doc.component_path(occ)) \
            if oid in reuse else _mirror_way(doc, occ, S, o, folder)
        P = occ.placement
        rot = S @ P.matrix() @ own
        pos = S @ (np.asarray(P.position, float) - o) + o
        placement = Placement([float(c) for c in pos],
                              list(constraints3d.rotation_vector(rot)))
        if path == doc.component_path(occ):
            new = copy_occurrence(doc, occ, placement)
        else:
            new = doc.place(path, _base_label(occ) + " Mirrored")
            new.placement = placement
            new.shape = doc.library.shape(path)
        new.grounded = occ.grounded if grounded is None else grounded
        out.append(new.id)
        made[oid] = (new.id, own)
    if keep and made:
        from .asmcopy import mirror_ties
        missed = mirror_ties(doc, made, S, o)[1]
        if lost is not None:
            lost.extend(missed)
    doc.modified = True
    return out


def _mirrored_assembly(doc, occ, path: str, folder: str) -> str:
    """The mirror image of a sub-assembly, about its YZ plane: an assembly
    of its own holding each part mirrored, so every one keeps its material
    and its line in a parts list. It stands as it is, all of it fixed."""
    from . import fileformat
    from .assembly import AssemblyDocument
    from .constraints3d import Placement as _P

    sub = doc.library.sub_assembly(path, occ.state_key)
    if sub is None or not any(o.shape is not None for o in sub.active()):
        return ""
    folder = folder or doc.base_dir or os.path.dirname(path) or "."
    os.makedirs(folder, exist_ok=True)
    stem = os.path.splitext(os.path.basename(path))[0] + " Mirrored"
    end = fileformat.extension_for(fileformat.ASSEMBLY)
    target = os.path.join(folder, stem + end)
    number = 2
    while occ.state_key and os.path.exists(target):
        # the same one standing another way inside is another mirror image
        target = os.path.join(folder, "%s %d%s" % (stem, number, end))
        number += 1
    new = AssemblyDocument()
    new.library, new.path = doc.library, target
    new.properties.update(sub.properties)
    new.material, new.density = sub.material, sub.density
    S, o = _reflection((1, 0, 0)), np.zeros(3)
    for child in sub.active():
        if child.shape is None:
            continue
        own, where = _mirror_way(sub, child, S, o, folder)
        name = _base_label(child)
        made = new.place(where, name if where == sub.component_path(child)
                         else name + " Mirrored")
        P = child.placement
        made.placement = _P(
            [float(c) for c in S @ np.asarray(P.position, float)],
            list(constraints3d.rotation_vector(S @ P.matrix() @ own)))
        made.grounded = True
        made.visible, made.reference = child.visible, child.reference
        if where == sub.component_path(child):
            made.model_state = child.model_state
            made.flexible, made.flex = child.flexible, dict(child.flex)
    new.rebuild()
    return new.save(target)


def _mirror_way(doc, occ, S, o, folder: str):
    """How a component is mirrored: (the reflection of its own that is
    used up, the file that then stands there)."""
    for plane in ((1, 0, 0), (0, 1, 0), (0, 0, 1)):
        M = _reflection(plane)
        if _symmetric(occ.shape, M):
            return M, doc.component_path(occ)
    return _reflection((1, 0, 0)), _mirrored_part(
        doc, occ, doc.component_path(occ), folder)


def _mirrored_part(doc, occ, path: str, folder: str) -> str:
    """A part that is the mirror image of another about its YZ plane,
    kept beside the assembly: its body brought in reflected."""
    from OCP.BRepBuilderAPI import BRepBuilderAPI_Transform
    from OCP.BRepTools import BRepTools
    from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt, gp_Trsf

    from . import fileformat
    from .document import Document
    from .features import ImportFeature

    if path and fileformat.is_assembly(path):
        made = _mirrored_assembly(doc, occ, path, folder)
        if made:
            return made
    folder = folder or doc.base_dir or os.path.dirname(path or "") or "."
    os.makedirs(folder, exist_ok=True)
    stem = os.path.splitext(os.path.basename(path or occ.label))[0]
    target = os.path.join(folder, stem + " Mirrored"
                          + fileformat.extension_for(fileformat.PART))
    body = os.path.join(folder, stem + " Mirrored.brep")
    t = gp_Trsf()
    t.SetMirror(gp_Ax2(gp_Pnt(0, 0, 0), gp_Dir(1, 0, 0)))
    mirrored = BRepBuilderAPI_Transform(occ.shape, t, True).Shape()
    BRepTools.Write_s(mirrored, body)
    part = Document()
    feature = ImportFeature()
    feature.path = os.path.abspath(body)
    feature.name = stem + " Mirrored"
    if path and not occ.state_key and getattr(occ, "_uncut", None) is None \
            and os.path.normcase(path) != os.path.normcase(target):
        # it follows its original, unless what was mirrored is not what
        # that file builds: a state of it, or cut in the assembly
        feature.mirror_of = fileformat.relative_path(
            os.path.abspath(path), os.path.abspath(folder))
    part.add_feature(feature)
    try:
        source = Document.load(path) if path else None
    except Exception:
        source = None
    if source is not None:
        part.material = source.material
        part.properties.update(source.properties)
    part.properties["Description"] = (part.properties.get("Description")
                                      or stem) + ", mirrored"
    part.path = target
    part.rebuild()
    part.save(target)
    return target


# ---------------------------------------------- replace, keeping its ties

def replace_component(doc, occurrence_id: int, path: str
                      ) -> Tuple[int, int]:
    """Point a component at another file and keep its constraints: each
    one finds its face, edge or port on the new part by name, by port, or
    as the same sort of thing nearest where the old one was.  Returns
    (kept, lost)."""
    from . import fileformat

    occ = doc.occurrence(occurrence_id)
    if occ is None:
        raise ValueError("no such component")
    base = doc.base_dir
    occ.ref.path = (fileformat.relative_path(path, base) if base
                    else os.path.abspath(path).replace(os.sep, "/"))
    occ.ref.name = os.path.basename(path)
    occ.ref.label = os.path.splitext(os.path.basename(path))[0]
    occ.name = doc.unique_name(occ.ref.label) \
        if _base_label(occ) != occ.ref.label else occ.name
    occ.shape = doc.library.shape(doc.component_path(occ) or path)
    kept = lost = 0
    for c in doc.constraints:
        for a in (c.a, c.b):
            if a.occurrence != occurrence_id:
                continue
            if _rebind(doc, a, occ):
                kept += 1
            else:
                lost += 1
    doc.modified = True
    return kept, lost


def _rebind(doc, attachment, occ) -> bool:
    if occ.shape is None:
        return False
    if attachment.faces:
        return all([_rebind(doc, f, occ) for f in attachment.faces])
    if attachment.kind == "port":
        found = ports_of(doc, occ)
        port = portlib.find(found, attachment.text)
        old = attachment.frame
        if port is None:
            same = [p for p in found if p.kind != portlib.FACE and abs(
                p.diameter / 2.0 - old.radius) < 1e-3]
            if not same:
                return False
            port = min(same, key=lambda p: math.dist(p.origin, old.origin))
            attachment.text = port.name
        attachment.frame = port.frame()
        return True
    if attachment.named:
        return True
    if attachment.text.startswith("origin."):
        # the part's own origin: every part has one, in the same place
        return True
    old = attachment.frame
    pool = kernel.edges(occ.shape) if attachment.kind == "edge" \
        else kernel.faces(occ.shape)
    best = None
    for candidate in pool:
        frame = constraints3d.frame_from_shape(candidate)
        if frame is None or frame.kind != old.kind:
            continue
        if abs(frame.radius - old.radius) > 1e-3:
            continue
        along = abs(portlib._dot(frame.direction, old.direction))
        if along < 1 - 1e-6:
            continue
        if old.kind == PLANE and portlib._dot(frame.direction,
                                              old.direction) < 0:
            continue
        cost = math.dist(frame.origin, old.origin)
        if best is None or cost < best[0]:
            best = (cost, candidate)
    if best is None:
        return False
    fresh = doc.attach(occ, attachment.kind, best[1])
    if fresh is None:
        return False
    attachment.ref, attachment.frame = fresh.ref, fresh.frame
    attachment.named = fresh.named
    return True


# ------------------------------------------------------- limits and drive

def clamp(doc, constraint, value: float) -> float:
    """A constraint's value kept inside its limits."""
    scope = doc.params.scope()
    low = getattr(constraint, "low", "")
    high = getattr(constraint, "high", "")
    if low not in ("", None):
        value = max(value, _eval(low, scope, value))
    if high not in ("", None):
        value = min(value, _eval(high, scope, value))
    return value


@dataclass
class DriveStep:
    value: float
    placements: Dict[int, Placement]
    # the constraints that cannot be met there: the mechanism does not reach
    # this value, and where things stand is only as near as they got
    unmet: List[str] = field(default_factory=list)
    # the body of a sub-assembly with something moving in it
    shapes: Dict[int, Any] = field(default_factory=dict)
    clashes: List[Tuple[str, str, float]] = field(default_factory=list)


def turn_axis(doc, c, wanted=None) -> Optional[List[float]]:
    """The axis an angle can be measured one way round about, in its first
    component's space: ``wanted``, a direction in the assembly, or the one
    the two faces turn about as they stand; None when they are parallel
    and nothing else says.  Measured about it the angle is what it is now."""
    a, b = doc.occurrence(c.a.occurrence), doc.occurrence(c.b.occurrence)

    def way(o, v):
        return np.asarray(o.placement.apply_direction(tuple(v))
                          if o is not None else v, float)
    da, db = way(a, c.a.frame.direction), way(b, c.b.frame.direction)
    if wanted is None:
        n = np.cross(da, db)
        if np.linalg.norm(n) < 1e-6:
            # flat on each other: what holds the two together has an axis
            pair = {c.a.occurrence, c.b.occurrence}
            for held in doc.constraints:
                if held is c or held.suppressed or {
                        held.a.occurrence, held.b.occurrence} != pair:
                    continue
                n = way(doc.occurrence(held.a.occurrence),
                        held.a.frame.direction)
                if abs(float(np.dot(n, da))) < 1e-3:
                    break
            else:
                return None
    else:
        n = np.asarray(wanted, float)
    size = float(np.linalg.norm(n))
    if size < 1e-9 or abs(float(np.dot(n / size, da / np.linalg.norm(da)))
                          ) > 1e-3:
        return None
    n = n / size
    if float(np.dot(np.cross(da, db), n)) < 0.0:
        n = -n                          # so that nothing jumps
    if a is not None:
        n = a.placement.matrix().T @ n
    return [float(v) for v in n]


def drive(doc, constraint_id: int, start: float, end: float,
          steps: int = 10, collisions: bool = False,
          stop_at_clash: bool = False) -> List[DriveStep]:
    """Drive Constraint: a constraint's value stepped from start to end,
    the assembly solved at each, and where everything went.  Its limits
    hold it in; with ``collisions`` each step says which parts run into
    each other, and ``stop_at_clash`` stops at the first.  The value is
    put back afterwards."""
    c = constraint_id if isinstance(constraint_id, Inside) \
        else doc.constraint(constraint_id)
    if c is None:
        raise ValueError("no constraint %s" % constraint_id)
    link = driving(doc, c)
    if link is not None:
        by = doc.constraint(link.driver)
        raise ValueError("%s is driven by the %s joint from %s: drive %s"
                         % (c.name, link.kind, by.name, by.name))
    saved = c.offset
    free = getattr(c, "loose", False)
    stood = [(o, o.placement.copy(), o.shape, o._uncut, o._built)
             for o in doc.occurrences]
    good = {o.id: o.placement.copy() for o in doc.active()}
    out: List[DriveStep] = []
    known: Dict[Tuple[int, int], Tuple[Any, float]] = {}
    try:
        n = max(int(steps), 1)
        for i in range(n + 1):
            value = clamp(doc, c, start + (end - start) * i / n)
            c.offset = "%.6g" % value
            if free:
                c.loose = False
            doc.resolve()
            step = DriveStep(value, {o.id: o.placement.copy()
                                     for o in doc.active()},
                             shapes={o.id: o.shape for o in doc.active()
                                     if o.flexible},
                             unmet=unmet(doc))
            if step.unmet:
                # on from where it last held together, not from a tangle
                for o in doc.active():
                    if o.id in good:
                        o.placement = good[o.id].copy()
            else:
                good = step.placements
            if collisions and not step.unmet:
                step.clashes = clashes(doc, known=known)
            out.append(step)
            if stop_at_clash and step.clashes:
                break
    finally:
        c.offset = saved
        if free:
            c.loose = True
        if isinstance(c, Inside):
            c.put_back()

        def back():
            for o, placement, shape, uncut, built in stood:
                o.placement = placement.copy()
                o.shape, o._uncut, o._built = shape, uncut, built
        # solved from where everything stood, and left exactly there: from
        # the last step it could close the other way round
        back()
        doc.resolve()
        back()
    return out


def unmet(doc) -> List[str]:
    """The constraints that do not hold as things stand after a solve."""
    return [c.name or str(c.id) for c in doc.constraints
            if not c.suppressed and c.error == "cannot be satisfied with "
            "the others"]


def driving(doc, c) -> Optional[MotionLink]:
    """The joint that sets a constraint's value, if one does."""
    if isinstance(c, Inside):
        found = next((m for m in doc.motions if m.within == c.occurrence.id
                      and m.inside == c.name), None)
    else:
        found = next((m for m in doc.motions if not m.within
                      and m.driven == c.id), None)
    by = doc.constraint(found.driver) if found is not None else None
    return found if by is not None and not by.suppressed else None


def pose(placement: Placement) -> np.ndarray:
    """A placement as one 4 x 4 matrix."""
    out = np.eye(4)
    out[:3, :3] = placement.matrix()
    out[:3, 3] = placement.position
    return out


def against(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    """Where b sits as a sees it."""
    return np.linalg.inv(a) @ b


def same_pose(a: Optional[np.ndarray], b: np.ndarray) -> bool:
    return a is not None and float(np.abs(a - b).max()) < 1e-6


def clashes(doc, ids: Optional[Sequence[int]] = None,
            tolerance: float = 1e-3,
            known: Optional[Dict[Tuple[int, int],
                                 Tuple[Any, float]]] = None
            ) -> List[Tuple[str, str, float]]:
    """Which components run into which, and by how much (mm³).  A library
    screw's thread in the hole tapped for it is not a clash.

    ``known`` carries what was found from one step of a motion to the
    next: two parts that have not moved against each other still overlap
    by as much as they did, which is most of the pairs in a machine."""
    from .asmcheck import fasteners_in, in_thread
    screws = {f.occurrence.id: f for f in fasteners_in(doc)}
    bodies = []
    made = {o.id: o.shape for o in doc.active()}
    for occ in doc.active():
        if occ.shape is None or not occ.visible or occ.reference \
                or occ.weld:
            continue
        if ids is not None and occ.id not in ids:
            continue
        placed = occ.placed()
        if placed is None:
            continue
        bodies.append((occ.label, placed, kernel.bounding_box(placed),
                       occ.id, pose(occ.placement)))
    out = []
    for i in range(len(bodies)):
        for j in range(i + 1, len(bodies)):
            (na, a, ba, ia, pa), (nb, b, bb, ib, pb) = bodies[i], bodies[j]
            if any(ba[k] > bb[k + 3] - tolerance or bb[k] > ba[k + 3]
                   - tolerance for k in range(3)):
                continue
            seen = known.get((ia, ib)) if known else None
            held = against(pa, pb) if known is not None else None
            if seen is not None and same_pose(seen[0][0], held) \
                    and seen[0][1] is made[ia] and seen[0][2] is made[ib]:
                v = seen[1]
            else:
                try:
                    common = _common(a, b)
                    v = kernel.volume(common)
                    if v > tolerance and any(
                            k in screws and in_thread(common, screws[k])
                            for k in (ia, ib)):
                        v = 0.0
                except Exception:
                    continue
                if known is not None:
                    known[(ia, ib)] = ((held, made[ia], made[ib]), v)
            if v > tolerance:
                out.append((na, nb, v))
    return out


def motion_value(doc, link: MotionLink, driver_value: float) -> float:
    scope = doc.params.scope()
    ratio = _eval(link.ratio, scope, 1.0)
    offset = _eval(link.offset, scope, 0.0)
    if link.kind in ("rack", "screw"):
        # the same pair the other way about: the travel turns the pinion
        driver = doc.constraint(link.driver)
        driven = inner_constraint(doc, link.within, link.inside) \
            if link.within else doc.constraint(link.driven)
        if driver is not None and driven is not None and ratio \
                and constraints3d.unit_of(driver.kind) == "mm" \
                and constraints3d.unit_of(driven.kind) == "deg":
            turns = driver_value / ratio
            return offset + (math.degrees(turns) if link.kind == "rack"
                             else 360.0 * turns)
    return link.value(driver_value, ratio, offset)


def inner_constraint(doc, within: int, name: str):
    """A constraint of a placed sub-assembly, by name, as its file has
    it; None where there is none."""
    occ = doc.occurrence(within)
    path = doc.component_path(occ) if occ is not None else None
    if not path or not path.lower().endswith(".icasm"):
        return None
    sub = doc.library.sub_assembly(path, occ.model_state)
    return next((c for c in getattr(sub, "constraints", [])
                 if c.name == name), None)


class Inside:
    """A constraint inside a placed sub-assembly, read and driven from
    the assembly above: its value is this placing's own, the file's stays
    as it is."""

    def __init__(self, doc, occurrence, name: str) -> None:
        held = inner_constraint(doc, occurrence.id, name)
        if held is None:
            raise ValueError("%s has no constraint %s" % (occurrence.label,
                                                          name))
        self.id, self.kind = 0, held.kind
        self.low, self.high = held.low, held.high
        self.occurrence, self.name, self._own = occurrence, name, held.offset
        self._was = occurrence.flexible, dict(occurrence.flex)

    def put_back(self) -> None:
        self.occurrence.flexible = self._was[0]
        self.occurrence.flex = dict(self._was[1])

    @property
    def offset(self) -> str:
        return self.occurrence.flex.get(self.name, self._own) \
            if self.occurrence.flexible else self._own

    @offset.setter
    def offset(self, value: str) -> None:
        self.occurrence.flexible = True
        self.occurrence.flex[self.name] = str(value)


def add_motion(doc, kind: str, driver: int, driven: int,
               ratio: str = "1", offset: str = "0") -> MotionLink:
    """A joint passing motion from one constraint to another."""
    if kind not in MOTION_KINDS:
        raise ValueError("a motion is one of %s" % ", ".join(MOTION_KINDS))
    must_work_out(doc, ratio, "ratio")
    must_work_out(doc, offset, "offset")
    if isinstance(driven, Inside):
        if doc.constraint(driver) is None:
            raise ValueError("no constraint %s" % driver)
        link = MotionLink(doc.new_id(), kind, int(driver), 0, str(ratio),
                          str(offset), driven.name, driven.occurrence.id)
        doc.motions = [m for m in doc.motions if not (
            m.within == link.within and m.inside == link.inside)]
        doc.motions.append(link)
        doc.modified = True
        return link
    for cid in (driver, driven):
        if doc.constraint(cid) is None:
            raise ValueError("no constraint %s" % cid)
    if driver == driven:
        raise ValueError("a constraint cannot drive itself")
    at, seen = int(driver), set()
    while at and at not in seen:
        seen.add(at)
        up = next((m for m in doc.motions if not m.within
                   and m.driven == at), None)
        at = up.driver if up is not None else 0
        if at == int(driven):
            raise ValueError("%s already drives %s, so it cannot be driven "
                             "by it too" % (doc.constraint(driven).name,
                                            doc.constraint(driver).name))
    # one value has one joint setting it: the new one takes its place
    doc.motions = [m for m in doc.motions
                   if m.within or m.driven != int(driven)]
    link = MotionLink(doc.new_id(), kind, int(driver), int(driven),
                      str(ratio), str(offset))
    doc.motions.append(link)
    doc.modified = True
    return link


def gear_ratio(teeth_driver: float, teeth_driven: float) -> float:
    """How far a gear turns for a turn of the one driving it."""
    return float(teeth_driver) / float(teeth_driven)


# ------------------------------------------- positional representations

MASTER = "Master"


def _state(doc) -> Dict[str, Any]:
    return {
        "offsets": {str(c.id): c.offset for c in doc.constraints},
        "suppressed_constraints": [c.id for c in doc.constraints
                                   if c.suppressed],
        "suppressed": [o.id for o in doc.occurrences if o.suppressed],
        "hidden": [o.id for o in doc.occurrences if not o.visible],
        "placements": {str(o.id): o.placement.to_dict()
                       for o in doc.occurrences},
        # how each sub-assembly stands inside
        "inside": {str(o.id): [bool(o.flexible), dict(o.flex), o.model_state]
                   for o in doc.occurrences
                   if o.flexible or o.flex or o.model_state},
        # the assembly's features: which are off, and where the End of
        # Features stands, kept with the rest of the representation
        "suppressed_cuts": [c.id for c in getattr(doc, "cuts", [])
                            if c.suppressed],
        "cuts_end": getattr(doc, "cuts_end", None),
    }


def capture(doc, name: str) -> None:
    """Keep the assembly's positions as a positional representation: the
    constraints' values and which are on, which components are in and
    showing, and where the free ones are."""
    if not name:
        raise ValueError("a representation needs a name")
    if MASTER not in doc.representations and name != MASTER:
        doc.representations[MASTER] = _state(doc)
    doc.representations[name] = _state(doc)
    doc.representation = name
    doc.modified = True


def activate(doc, name: str) -> None:
    """Put the assembly into one of its representations.  Whatever it was
    in keeps what was changed while it was active."""
    if name not in doc.representations:
        raise ValueError("no representation %s" % name)
    if doc.representation:
        doc.representations[doc.representation] = _state(doc)
    elif MASTER not in doc.representations:
        doc.representations[MASTER] = _state(doc)
    apply_state(doc, doc.representations[name])
    doc.representation = name if name != MASTER else ""
    doc.modified = True


def apply_state(doc, state: Dict[str, Any]) -> None:
    offsets = state.get("offsets") or {}
    off_c = set(int(i) for i in state.get("suppressed_constraints") or [])
    off_o = set(int(i) for i in state.get("suppressed") or [])
    hidden = set(int(i) for i in state.get("hidden") or [])
    placed = state.get("placements") or {}
    for c in doc.constraints:
        if str(c.id) in offsets:
            c.offset = str(offsets[str(c.id)])
        c.suppressed = c.id in off_c
    for o in doc.occurrences:
        o.suppressed = o.id in off_o
        o.visible = o.id not in hidden
        if str(o.id) in placed:
            o.placement = Placement.from_dict(placed[str(o.id)])
        if "inside" in state:           # not in one kept before 0.6.6
            flexible, flex, model = (state["inside"] or {}).get(
                str(o.id), (False, {}, ""))
            o.flexible, o.flex = bool(flexible), dict(flex)
            o.model_state = str(model or "")
    if "suppressed_cuts" in state:
        off_f = set(int(i) for i in state.get("suppressed_cuts") or [])
        for cut in getattr(doc, "cuts", []):
            cut.suppressed = cut.id in off_f
        end = state.get("cuts_end")
        doc.cuts_end = int(end) if end is not None else None


def rename_representation(doc, name: str, new: str) -> None:
    new = (new or "").strip()
    if name == MASTER or not new:
        raise ValueError("the Master keeps its name")
    if name not in doc.representations:
        raise ValueError("no representation %s" % name)
    if new in doc.representations:
        raise ValueError("there is already a %s" % new)
    doc.representations = {(new if k == name else k): v
                           for k, v in doc.representations.items()}
    if doc.representation == name:
        doc.representation = new
    doc.modified = True


def delete_representation(doc, name: str) -> None:
    if name == MASTER:
        raise ValueError("the Master stays")
    doc.representations.pop(name, None)
    if doc.representation == name:
        doc.representation = ""


def flexible_state(rep: str, offsets: Dict[str, str]) -> str:
    """What a flexible sub-assembly is built as: one of its
    representations and constraint values by name, in the one string
    the part library keys bodies by."""
    if not offsets:
        return rep
    return rep + "\x1f" + json.dumps(offsets, sort_keys=True)


def read_flexible(state: str) -> Tuple[str, Dict[str, str]]:
    rep, sep, rest = state.partition("\x1f")
    if not sep:
        return rep, {}
    try:
        offsets = json.loads(rest)
    except ValueError:
        offsets = {}
    return rep, {str(k): str(v) for k, v in offsets.items()}


# ------------------------------------------- holes, cutouts and keep-outs

def apply_cuts(doc) -> List[str]:
    """Each assembly hole and cutout cut out of the components it meets,
    where they sit, down to the End of Features.  Returns problems, by
    cut."""
    problems = []
    for occ in doc.occurrences:
        if getattr(occ, "_uncut", None) is not None:
            occ.shape = occ._uncut
            occ._uncut = None
    end = getattr(doc, "cuts_end", None)
    for index, cut in enumerate(getattr(doc, "cuts", [])):
        cut.error = ""
        if end is not None and index >= end:
            break
        if cut.suppressed:
            continue
        if cut.kind == "joint":
            problems += _joint(doc, cut)
            continue
        try:
            tools = cut.tools(doc)
        except Exception as exc:
            text = str(exc)
            cut.error = text if text.startswith(cut.name) else "%s: %s" % (
                cut.name, text)
            problems.append(cut.error)
            continue
        if not tools:
            problems.append("%s: what it cuts with is not here" % cut.name)
            continue
        for tool in tools:
            problems += _cut_with(doc, cut, tool)
    return problems


def _cut_with(doc, cut: AssemblyCut, tool) -> List[str]:
    """One cutting body cut out of what it meets, where it sits."""
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut

    problems = []
    tbox = kernel.bounding_box(tool)
    for occ in doc.active():
        if occ.shape is None or occ.id == cut.source:
            continue
        if cut.targets and occ.id not in cut.targets:
            continue
        box = kernel.bounding_box(occ.placed())
        if any(box[k] > tbox[k + 3] or tbox[k] > box[k + 3]
               for k in range(3)):
            continue
        local = tool.Moved(occ.placement.location().Inverted())
        try:
            made = BRepAlgoAPI_Cut(occ.shape, local)
            if not made.IsDone():
                raise RuntimeError("the cut failed")
            result = made.Shape()
        except Exception as exc:
            problems.append("%s on %s: %s" % (cut.name, occ.label, exc))
            continue
        if abs(kernel.volume(result) - kernel.volume(occ.shape)) < 1e-9:
            continue
        if occ._uncut is None:
            occ._uncut = occ.shape
        occ.shape = result
    return problems


def _joint(doc, cut: AssemblyCut) -> List[str]:
    """A joint made where two parts sit: both brought into the
    assembly's space, made into the joint there, and put back."""
    from .printjoints import joint_shapes

    a = doc.occurrence(cut.source)
    b = doc.occurrence(cut.targets[0]) if cut.targets else None
    if a is None or b is None or a.shape is None or b.shape is None:
        return ["%s: a part it joins is not here" % cut.name]
    la, lb = a.placement.location(), b.placement.location()
    try:
        na, nb = joint_shapes(
            a.shape.Moved(la), b.shape.Moved(lb), cut.joint, cut.count,
            cut.tab, cut.angle, cut.clearance, cut.turn, cut.diameter,
            (a.label, b.label))
    except Exception as exc:                            # noqa: BLE001
        return ["%s: %s" % (cut.name, exc)]
    for occ, made, loc in ((a, na, la), (b, nb, lb)):
        if occ._uncut is None:
            occ._uncut = occ.shape
        occ.shape = made.Moved(loc.Inverted())
    return []


def meeting_parts(doc) -> List[Tuple[int, int]]:
    """Pairs of components that touch or run into each other, where a
    joint could go."""
    from .printjoints import meets

    live = [o for o in doc.active() if o.shape is not None]
    out = []
    for i, a in enumerate(live):
        for b in live[i + 1:]:
            try:
                if meets(a.placed(), b.placed()):
                    out.append((a.id, b.id))
            except Exception:                           # noqa: BLE001
                continue
    return out


JOINT_LABELS = {"finger": "Finger Joint", "tabs": "Tab and Slot",
                "dovetail": "Dovetail", "twist": "Twist Lock"}


def add_joint(doc, a_id: int = 0, b_id: int = 0, kind: str = "finger",
              count: int = 5, tab: float = 10.0, angle: float = 10.0,
              clearance: float = 0.15, turn: float = 30.0,
              diameter: float = 0.0, name: str = "") -> AssemblyCut:
    """A joint between two parts where they sit, the parts' own files
    untouched: fingers, tabs in slots or dovetails where two plates meet
    at a corner, or a twist lock where a round part stands on another.
    With no parts named, the first two that meet."""
    if kind not in JOINT_LABELS:
        raise ValueError("a joint is one of %s" % ", ".join(JOINT_LABELS))
    if not (a_id and b_id):
        pairs = meeting_parts(doc)
        if not pairs:
            raise ValueError("no two parts meet; put them where they "
                             "touch or run into each other")
        a_id, b_id = pairs[0]
    a, b = doc.occurrence(a_id), doc.occurrence(b_id)
    if a is None or b is None or a_id == b_id:
        raise ValueError("pick two different components")
    cut = AssemblyCut(doc.new_id(), name or "%s %s to %s" % (
        JOINT_LABELS[kind], a.label, b.label), "joint",
        diameter=float(diameter), source=int(a_id),
        clearance=float(clearance), targets=[int(b_id)], joint=kind,
        count=int(count), tab=float(tab), angle=float(angle),
        turn=float(turn))
    doc.cuts.append(cut)
    doc.modified = True
    return cut


def add_hole(doc, origin, direction, diameter: float, depth: float = 0.0,
             targets: Sequence[int] = (), name: str = "") -> AssemblyCut:
    """A hole through several parts at once, where they sit."""
    cut = AssemblyCut(doc.new_id(), name or "Assembly Hole %d" % (
        len(doc.cuts) + 1), "hole", tuple(float(c) for c in origin),
        portlib._unit(direction), float(diameter), float(depth),
        targets=[int(t) for t in targets])
    doc.cuts.append(cut)
    doc.modified = True
    return cut


def cutout_for(doc, component_id: int, targets: Sequence[int],
               clearance: float = 0.0, name: str = "") -> AssemblyCut:
    """A component's body, and a clearance round it, cut out of others:
    a connector's opening in a case, a motor's pocket in a plate."""
    occ = doc.occurrence(component_id)
    if occ is None:
        raise ValueError("no such component")
    cut = AssemblyCut(doc.new_id(), name or "Cutout for %s" % occ.label,
                      "body", source=int(component_id),
                      clearance=float(clearance),
                      targets=[int(t) for t in targets])
    doc.cuts.append(cut)
    doc.modified = True
    return cut


def holes_from(doc, source_id: int, target_id: int, diameter: float = 0.0,
               clearance: float = 0.2, depth: float = 0.0,
               kinds: Sequence[str] = (portlib.BORE,)) -> List[AssemblyCut]:
    """Holes in one component where another's holes are: a board's
    mounting holes carried into the case under it, a motor's into its
    plate.  Each is the source hole's size plus ``clearance`` unless a
    ``diameter`` is given, along the hole's axis into the target."""
    source = doc.occurrence(source_id)
    if source is None or source.shape is None:
        raise ValueError("no such component")
    seen, out = [], []
    for port in ports_of(doc, source):
        if port.kind not in kinds:
            continue
        w = world(source, port)
        axis = portlib._unit(w.direction)
        # one hole for both ends of a through hole
        if any(math.dist(np.cross(np.subtract(w.origin, s[0]), s[1]),
                         (0, 0, 0)) < 1e-3 and abs(portlib._dot(axis, s[1]))
               > 1 - 1e-6 and abs(port.diameter - s[2]) < 1e-6
               for s in seen):
            continue
        seen.append((w.origin, axis, port.diameter))
        d = diameter or port.diameter + clearance
        out.append(add_hole(doc, w.origin, axis, d, depth, [target_id],
                            "Hole from %s, %s" % (source.label, port.said())))
    return out


def keepouts(doc) -> List[Tuple[str, str, Any]]:
    """Every keep-out where it is: (name, whose, body), the assembly's
    own and the ones its parts carry, moved with them."""
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox
    from OCP.gp import gp_Pnt

    def box(lo, hi, turn=0.0):
        lo = [float(c) for c in lo]
        hi = [float(c) for c in hi]
        shape = BRepPrimAPI_MakeBox(gp_Pnt(*[min(a, b) for a, b in
                                             zip(lo, hi)]),
                                    gp_Pnt(*[max(a, b) for a, b in
                                             zip(lo, hi)])).Shape()
        if abs(float(turn)) > 1e-9:
            shape = kernel.rotate(shape, keepout_centre({"min": lo,
                                                         "max": hi}),
                                  (0, 0, 1), float(turn))
        return shape

    out = []
    for k in getattr(doc, "keepouts", []):
        out.append((str(k.get("name", "keep-out")), "assembly",
                    box(k["min"], k["max"], k.get("turn", 0.0))))
    for occ in doc.active():
        path = doc.component_path(occ)
        if not path or occ.shape is None:
            continue
        try:
            held = doc.library.keepouts(path)
        except Exception:
            held = []
        for k in held:
            out.append(("%s: %s" % (occ.label, k.get("name", "keep-out")),
                        occ.label, box(k["min"], k["max"],
                                       k.get("turn", 0.0)).Moved(
                            occ.placement.location())))
    return out


def keepout_clashes(doc, tolerance: float = 1e-3
                    ) -> List[Tuple[str, str, float]]:
    """What sits in a keep-out: (keep-out, component, volume mm³).  A
    part is never in the way of its own."""
    out = []
    for name, owner, zone in keepouts(doc):
        zbox = kernel.bounding_box(zone)
        for occ in doc.active():
            if occ.shape is None or occ.label == owner or not occ.visible:
                continue
            placed = occ.placed()
            b = kernel.bounding_box(placed)
            if any(b[k] > zbox[k + 3] - tolerance or zbox[k] > b[k + 3]
                   - tolerance for k in range(3)):
                continue
            try:
                v = _common_volume(placed, zone)
            except Exception:
                continue
            if v > tolerance:
                out.append((name, occ.label, v))
    return out


def keepout_centre(zone) -> Tuple[float, float, float]:
    return tuple((float(zone["min"][i]) + float(zone["max"][i])) / 2.0
                 for i in range(3))


def keepout_axes(zone):
    """A keep-out's own three directions: X and Y turned by its ``turn``
    degrees about Z."""
    t = math.radians(float(zone.get("turn", 0.0)))
    return ((math.cos(t), math.sin(t), 0.0), (-math.sin(t), math.cos(t),
                                              0.0), (0.0, 0.0, 1.0))


def add_keepout(doc, name: str, low, high, turn: float = 0.0
                ) -> Dict[str, Any]:
    """A box to keep clear: ``low`` and ``high`` corners as it stands
    square, turned ``turn`` degrees about Z round its middle."""
    zone = {"name": name, "min": [float(c) for c in low],
            "max": [float(c) for c in high]}
    if abs(float(turn)) > 1e-9:
        zone["turn"] = float(turn)
    doc.keepouts.append(zone)
    doc.modified = True
    return zone
