"""More features for printed parts (0.6.0, ideas 32 and 33): the joints
and plastic part features the first set left out.

* ``TabSlotFeature``: tabs on one part's edge, slots for them in the
  other, the slots grown by a fit clearance.
* ``TBoltPocketFeature``: a bolt's hole with a pocket for its head (or a
  nut) below the face, open to one side so it slides in.
* ``DovetailFeature``: a dovetail along a sketch line, the tongue on one
  part, the groove (with clearance) in the other.
* ``FingerJointFeature``: box joint fingers along a sketch line, the two
  parts' fingers falling between each other.
* ``RibFeature``: a stiffening rib along sketch lines, down to the next
  face and out to the walls.
* ``RestFeature``: a flat landing raised from (or sunk into) the part over
  a sketch's region, its sides at a draft.
* ``TwistLockFeature``: a bayonet: lugs on a spigot, and the L slots in a
  socket they turn into.

Each takes the printed-part rules of printfeatures.py: 0.8 mm the
thinnest wall, a clearance wherever two printed things meet.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any, Dict, List

import numpy as np

from . import kernel
from .features import (BuildContext, Feature, FeatureError, JOIN, RefSet,
                       ProfileSelection, resolve_profile)
from .printfeatures import (MIN_WALL, _along, _plane_axes, _polygon_face,
                            _sketch_points)


def _sketch_lines(ctx: BuildContext, sketch_id: int, what: str):
    """The sketch's (not construction) lines in 3D, and its plane."""
    sketch = ctx.sketches.get(sketch_id)
    if sketch is None:
        raise FeatureError("%s: its sketch is missing or suppressed" % what)
    plane = sketch.plane
    out = []
    for ent in sketch.entities.values():
        if ent.kind != "line" or ent.construction or len(ent.points) < 2:
            continue
        a, b = (sketch.points[p] for p in ent.points[:2])
        out.append((np.array(plane.to_3d(a.x, a.y)),
                    np.array(plane.to_3d(b.x, b.y))))
    if not out:
        raise FeatureError("%s: draw lines in the sketch" % what)
    return plane, out


def _bar(p0, p1, side, up, width: float, height: float, start: float = 0.0):
    """A box along p0 to p1, ``width`` across (centred, along ``side``),
    from ``start`` to ``start + height`` along ``up``."""
    s = side * width / 2.0
    base = [p0 - s + up * start, p1 - s + up * start, p1 + s + up * start,
            p0 + s + up * start]
    return _along(_polygon_face(base), up, height)


def _combine(tools):
    """One tool from many: fused, so tools that overlap (a socket's bore
    and its slots) cut as one shape and not as a compound that fights
    itself."""
    if len(tools) == 1:
        return tools[0]
    fused = kernel.fuse_all(list(tools))
    return fused if fused is not None else kernel.compound(tools)


def _evaluate(ctx, feature, *names):
    return [ctx.evaluate(getattr(feature, n), "%s %s" % (feature.name, n))
            for n in names]


# -------------------------------------------------------- tab and slot

@dataclass
class TabSlotFeature(Feature):
    """Tabs or slots along sketch lines: ``count`` tabs ``width`` wide
    stand ``height`` up from the sketch plane (on the edge of one part);
    the slots are the same through the other part, ``clearance`` bigger
    all round, so they meet."""

    type_name: str = "tab_slot"
    icon: str = "extrude"
    name: str = "Tab and Slot"
    sketch_id: int = 0
    kind: str = "tab"                # tab / slot
    count: int = 2
    width: str = "8"
    height: str = "3"
    thickness: str = "3"             # across the line: the plate's
    clearance: str = "0.2"
    flip: bool = False

    def depends_on(self) -> List[int]:
        return [self.sketch_id]

    def build(self, ctx: BuildContext) -> None:
        plane, lines = _sketch_lines(ctx, self.sketch_id, self.name)
        x, _y, n = _plane_axes(plane, self.flip)
        w, h, t, c = _evaluate(ctx, self, "width", "height", "thickness",
                               "clearance")
        if min(w, h, t) < MIN_WALL:
            raise FeatureError("%s: under %.1f mm does not print"
                               % (self.name, MIN_WALL))
        tools = []
        slot = self.kind == "slot"
        grow = c if slot else 0.0
        for p0, p1 in lines:
            along = p1 - p0
            length = float(np.linalg.norm(along))
            d = along / length
            side = np.cross(n, d)
            k = max(int(self.count), 1)
            if w * k > length:
                raise FeatureError("%s: %d tabs of %g do not fit a %.1f line"
                                   % (self.name, k, w, length))
            for i in range(k):
                mid = p0 + d * length * (i + 0.5) / k
                a = mid - d * (w / 2.0 + grow)
                b = mid + d * (w / 2.0 + grow)
                if slot:
                    tools.append(_bar(a, b, side, -n, t + 2 * grow,
                                      h + grow + 0.01, -0.01))
                else:
                    tools.append(_bar(a, b, side, n, t, h))
        ctx.apply(_combine(tools), "cut" if slot else JOIN, self.id,
                  targets=self.solids)

    def summary(self) -> str:
        return "%s: %d %ss %s wide" % (self.name, self.count, self.kind,
                                       self.width)

    def field_dict(self) -> Dict[str, Any]:
        return {"sketch_id": self.sketch_id, "kind": self.kind,
                "count": self.count, "width": self.width,
                "height": self.height, "thickness": self.thickness,
                "clearance": self.clearance, "flip": self.flip}

    def load_fields(self, data: Dict[str, Any]) -> None:
        self.sketch_id = int(data.get("sketch_id", 0))
        self.kind = "slot" if data.get("kind") == "slot" else "tab"
        self.count = int(data.get("count", 2) or 1)
        for key, default in (("width", "8"), ("height", "3"),
                             ("thickness", "3"), ("clearance", "0.2")):
            setattr(self, key, str(data.get(key, default)))
        self.flip = bool(data.get("flip", False))


# -------------------------------------------------------- T-bolt pocket

@dataclass
class TBoltPocketFeature(Feature):
    """At a sketch's points on a face: the bolt's hole ``depth`` deep, and
    under it a pocket for its head or a nut (``head`` across, ``head_height``
    tall) open toward the sketch's X (turned by ``angle``) by ``open``, so
    the head slides in from the side and the bolt comes up through."""

    type_name: str = "tbolt_pocket"
    icon: str = "hole"
    name: str = "T-Bolt Pocket"
    sketch_id: int = 0
    point_ids: List[int] = field(default_factory=list)
    bolt: str = "5"
    head: str = "8.5"
    head_height: str = "3.5"
    depth: str = "3"                 # face to the pocket's roof
    open: str = "15"                 # how far the pocket runs out sideways
    angle: str = "0"
    clearance: str = "0.25"
    flip: bool = False

    def depends_on(self) -> List[int]:
        return [self.sketch_id]

    def build(self, ctx: BuildContext) -> None:
        ctx.require_shape(self.name)
        _s, plane, points = _sketch_points(ctx, self.sketch_id, self.name,
                                         self.point_ids)
        x0, y0, n = _plane_axes(plane, self.flip)
        bolt, head, hh, depth, run, c = _evaluate(
            ctx, self, "bolt", "head", "head_height", "depth", "open",
            "clearance")
        a = math.radians(ctx.evaluate(self.angle, "%s angle" % self.name))
        if depth < MIN_WALL:
            raise FeatureError("%s: the roof over the head is under %.1f mm"
                               % (self.name, MIN_WALL))
        x = x0 * math.cos(a) + y0 * math.sin(a)
        y = np.cross(n, x)
        tools = []
        for p in points:
            top = p + n * 0.01
            tools.append(kernel.cylinder(bolt / 2.0 + c, depth + 0.02,
                                         tuple(top), tuple(-n)))
            roof = p - n * depth
            wide = head + 2 * c
            corner = roof - y * wide / 2.0 - x * wide / 2.0
            face = _polygon_face([corner, corner + x * (wide + run),
                                  corner + x * (wide + run) + y * wide,
                                  corner + y * wide])
            tools.append(_along(face, -n, hh + 2 * c))
        ctx.apply(_combine(tools), "cut", self.id, targets=self.solids)

    def summary(self) -> str:
        return "%s: %s bolt, head %s" % (self.name, self.bolt, self.head)

    def field_dict(self) -> Dict[str, Any]:
        return {"sketch_id": self.sketch_id, "bolt": self.bolt,
                "head": self.head, "head_height": self.head_height,
                "depth": self.depth, "open": self.open, "angle": self.angle,
                "clearance": self.clearance, "flip": self.flip}

    def load_fields(self, data: Dict[str, Any]) -> None:
        self.sketch_id = int(data.get("sketch_id", 0))
        for key, default in (("bolt", "5"), ("head", "8.5"),
                             ("head_height", "3.5"), ("depth", "3"),
                             ("open", "15"), ("angle", "0"),
                             ("clearance", "0.25")):
            setattr(self, key, str(data.get(key, default)))
        self.flip = bool(data.get("flip", False))


# ------------------------------------------------------------ dovetail

@dataclass
class DovetailFeature(Feature):
    """A dovetail along sketch lines: the tongue stands ``height`` up from
    the sketch plane, ``width`` across at its root and wider at its top by
    ``angle``; the groove is the same cut down into the part with
    ``clearance`` all round."""

    type_name: str = "dovetail"
    icon: str = "extrude"
    name: str = "Dovetail"
    sketch_id: int = 0
    kind: str = "tongue"             # tongue / groove
    width: str = "8"
    height: str = "4"
    angle: str = "15"
    clearance: str = "0.15"
    flip: bool = False

    def depends_on(self) -> List[int]:
        return [self.sketch_id]

    def build(self, ctx: BuildContext) -> None:
        plane, lines = _sketch_lines(ctx, self.sketch_id, self.name)
        _x, _y, n = _plane_axes(plane, self.flip)
        w, h, c = _evaluate(ctx, self, "width", "height", "clearance")
        ang = math.radians(ctx.evaluate(self.angle, "%s angle" % self.name))
        if w < 2 * MIN_WALL or h < MIN_WALL:
            raise FeatureError("%s: too small to print" % self.name)
        groove = self.kind == "groove"
        g = c if groove else 0.0
        spread = h * math.tan(ang)
        tools = []
        for p0, p1 in lines:
            d = (p1 - p0) / np.linalg.norm(p1 - p0)
            side = np.cross(n, d)
            up = -n if groove else n
            root, tip = w / 2.0 + g, w / 2.0 + spread + g
            hh = h + g
            ext = d * (0.01 if not groove else 0.5)
            prof = [p0 - ext - side * root - up * 0.01,
                    p0 - ext + side * root - up * 0.01,
                    p0 - ext + side * tip + up * hh,
                    p0 - ext - side * tip + up * hh]
            run = float(np.linalg.norm(p1 - p0)) + 2 * float(
                np.linalg.norm(ext))
            tools.append(_along(_polygon_face(prof), d, run))
        ctx.apply(_combine(tools), "cut" if groove else JOIN, self.id,
                  targets=self.solids)

    def summary(self) -> str:
        return "%s: %s %s wide, %s deg" % (self.name, self.kind, self.width,
                                           self.angle)

    def field_dict(self) -> Dict[str, Any]:
        return {"sketch_id": self.sketch_id, "kind": self.kind,
                "width": self.width, "height": self.height,
                "angle": self.angle, "clearance": self.clearance,
                "flip": self.flip}

    def load_fields(self, data: Dict[str, Any]) -> None:
        self.sketch_id = int(data.get("sketch_id", 0))
        self.kind = "groove" if data.get("kind") == "groove" else "tongue"
        for key, default in (("width", "8"), ("height", "4"),
                             ("angle", "15"), ("clearance", "0.15")):
            setattr(self, key, str(data.get(key, default)))
        self.flip = bool(data.get("flip", False))


# -------------------------------------------------------- finger joint

@dataclass
class FingerJointFeature(Feature):
    """Box joint fingers along sketch lines (a plate's edge): ``count``
    fingers across the line, every other one standing ``height`` out
    (the mating plate's thickness); side "a" has the first, "b" the
    second, so the two plates' fingers fall between each other, each
    ``clearance`` narrower."""

    type_name: str = "finger_joint"
    icon: str = "extrude"
    name: str = "Finger Joint"
    sketch_id: int = 0
    side: str = "a"                  # a / b
    count: int = 5
    height: str = "3"
    thickness: str = "3"
    clearance: str = "0.15"
    flip: bool = False

    def depends_on(self) -> List[int]:
        return [self.sketch_id]

    def build(self, ctx: BuildContext) -> None:
        plane, lines = _sketch_lines(ctx, self.sketch_id, self.name)
        _x, _y, n = _plane_axes(plane, self.flip)
        h, t, c = _evaluate(ctx, self, "height", "thickness", "clearance")
        k = max(int(self.count), 2)
        tools = []
        first = 0 if self.side == "a" else 1
        for p0, p1 in lines:
            length = float(np.linalg.norm(p1 - p0))
            d = (p1 - p0) / length
            side = np.cross(n, d)
            pitch = length / k
            if pitch - 2 * c < MIN_WALL:
                raise FeatureError("%s: fingers under %.1f mm do not print"
                                   % (self.name, MIN_WALL))
            for i in range(first, k, 2):
                a = p0 + d * (i * pitch + c)
                b = p0 + d * ((i + 1) * pitch - c)
                tools.append(_bar(a, b, side, n, t, h))
        if not tools:
            raise FeatureError("%s: no fingers" % self.name)
        ctx.apply(_combine(tools), JOIN, self.id, targets=self.solids)

    def summary(self) -> str:
        return "%s: %d fingers, side %s" % (self.name, self.count, self.side)

    def field_dict(self) -> Dict[str, Any]:
        return {"sketch_id": self.sketch_id, "side": self.side,
                "count": self.count, "height": self.height,
                "thickness": self.thickness, "clearance": self.clearance,
                "flip": self.flip}

    def load_fields(self, data: Dict[str, Any]) -> None:
        self.sketch_id = int(data.get("sketch_id", 0))
        self.side = "b" if data.get("side") == "b" else "a"
        self.count = int(data.get("count", 5) or 2)
        for key, default in (("height", "3"), ("thickness", "3"),
                             ("clearance", "0.15")):
            setattr(self, key, str(data.get(key, default)))
        self.flip = bool(data.get("flip", False))


# ------------------------------------------------- joint between bodies

def _box_axes(shape):
    """A box-like region's middle, its three edge directions and lengths,
    longest first: the overlap of two plates is a long thin box."""
    b = kernel.bounding_box(shape)
    lo, hi = np.array(b[:3]), np.array(b[3:])
    size = hi - lo
    order = list(np.argsort(-size))
    axes = [np.eye(3)[k] for k in order]
    return (lo + hi) / 2.0, axes, [float(size[k]) for k in order]


def _volume(shape) -> float:
    try:
        return float(kernel.volume(shape))
    except Exception:                                   # noqa: BLE001
        return 0.0


def _contact_region(a, b):
    """Where two bodies meet, as a solid: their overlap when they overlap
    (two plates both run to the corner), else the patch where one butts
    against the other pushed through the one it butts against, which is
    what the joint is then cut from.  (region, b_grows) or (None, False);
    b_grows says the region is added to b first."""
    try:
        common = kernel.boolean(a, b, "intersect")
    except kernel.KernelError:
        common = None                   # they share nothing
    if common is not None and _volume(common) > 1e-3:
        return common, False
    # butting: faces of b lying on a face of a, back to back
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Common
    for fb in kernel.faces(b):
        nb = kernel.face_normal(fb)
        if nb is None:
            continue
        cb = np.array(kernel.shape_centre(fb))
        for fa in kernel.faces(a):
            na = kernel.face_normal(fa)
            if na is None or float(np.dot(na, nb)) > -0.999:
                continue
            ca = np.array(kernel.shape_centre(fa))
            if abs(float(np.dot(ca - cb, na))) > 1e-4:
                continue
            patch = BRepAlgoAPI_Common(fa, fb).Shape()
            area = sum(kernel.face_area(f) for f in kernel.faces(patch))
            if area < 1e-3:
                continue
            # through a, the way b looks into it
            box = kernel.bounding_box(a)
            corners = np.array([(box[i], box[j + 1], box[k + 2])
                                for i in (0, 3) for j in (0, 3)
                                for k in (0, 3)])
            deep = float(((corners - ca) @ np.array(nb)).max())
            if deep <= 1e-6:
                continue
            return kernel.extrude(patch, tuple(nb), deep), True
    return None, False


JOINT_KINDS = (("finger", "Finger joint"), ("tabs", "Tab and slot"),
               ("dovetail", "Dovetail"), ("twist", "Twist lock"))


def meets(a, b) -> bool:
    """Whether two solids overlap or butt, cheaply ruled out by boxes."""
    ba, bb = kernel.bounding_box(a), kernel.bounding_box(b)
    if any(ba[k] > bb[k + 3] + 1e-6 or bb[k] > ba[k + 3] + 1e-6
           for k in range(3)):
        return False
    return _contact_region(a, b)[0] is not None


def _butting(a, b):
    """Where ``b`` butts against ``a``: the patch's middle, b's face
    normal looking into a, the patch and how deep a is that way."""
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Common
    for fb in kernel.faces(b):
        nb = kernel.face_normal(fb)
        if nb is None:
            continue
        cb = np.array(kernel.shape_centre(fb))
        for fa in kernel.faces(a):
            na = kernel.face_normal(fa)
            if na is None or float(np.dot(na, nb)) > -0.999:
                continue
            ca = np.array(kernel.shape_centre(fa))
            if abs(float(np.dot(ca - cb, na))) > 1e-4:
                continue
            patch = BRepAlgoAPI_Common(fa, fb).Shape()
            area = sum(kernel.face_area(f) for f in kernel.faces(patch))
            if area < 1e-3:
                continue
            return (np.array(kernel.shape_centre(patch)),
                    np.array(nb, float), patch)
    return None


def _depth_along(shape, p, n) -> float:
    """How far a ray from ``p`` along ``n`` runs inside ``shape``."""
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Common
    line = kernel.cylinder(0.01, 1e4, tuple(p - n * 1e-3), tuple(n))
    try:
        inside = BRepAlgoAPI_Common(shape, line).Shape()
        b = kernel.bounding_box(inside)
    except Exception:                                   # noqa: BLE001
        return 0.0
    corners = np.array([(b[i], b[j + 1], b[k + 2]) for i in (0, 3)
                        for j in (0, 3) for k in (0, 3)])
    return max(float(((corners - p) @ n).max()), 0.0)


def _twist(a, b, k, c, turn, dia):
    """A bayonet where ``b`` meets ``a``: b gets the post and lugs, a the
    bore and the slots they go down and turn in."""
    try:
        common = kernel.boolean(a, b, "intersect")
        if _volume(common) > 1e-3:
            b = kernel.boolean(b, a, "cut")     # b stops at a's face
    except kernel.KernelError:
        pass
    hit = _butting(a, b)
    if hit is None:
        raise ValueError("they do not meet face to face")
    p, n, patch = hit
    _centre, _axes, size = _box_axes(patch)
    room = sorted(size)[1]               # the patch's narrow way
    deep = _depth_along(a, p, n)
    r = (dia / 2.0) if dia > 1e-6 else room * 0.3
    out = max(0.6, round(r * 0.2, 1))
    if 2 * (r + out + c) > room + 1e-6:
        raise ValueError("a %.1f twist lock does not fit where they meet "
                         "(%.1f across)" % (2 * r, room))
    th = max(MIN_WALL * 2, round(deep * 0.35, 1))
    at = max(0.6, round(deep * 0.2, 1))
    if at + th + c > deep - MIN_WALL + 1e-6:
        raise ValueError("%.1f is too thin for a twist lock: it needs "
                         "%.1f" % (deep, at + th + c + MIN_WALL))
    w = max(MIN_WALL * 2, round(r * 0.5, 1))
    k = max(int(k), 1)
    lug = math.degrees((w + 2 * c) / r)
    if k * (lug + abs(turn)) > 360 - 5 * k:
        raise ValueError("%d lugs that turn %g do not go round %.1f; fewer "
                         "lugs or less turn" % (k, turn, 2 * r))
    x = np.cross(n, (0, 0, 1) if abs(n[2]) < 0.9 else (1, 0, 0))
    x /= np.linalg.norm(x)
    y = np.cross(n, x)
    spigot = twist_tools(p, x, y, n, r, k, w, out, th, at, turn, c, False,
                         at + th)
    socket = twist_tools(p, x, y, -n, r, k, w, out, th, at, turn, c, True)
    return (kernel.boolean(a, _combine(socket), "cut"),
            kernel.boolean(b, _combine(spigot), "join"))


def joint_shapes(a, b, kind, count, tab, angle, clearance, turn=30.0,
                 diameter=0.0, names=("A", "B")):
    """Two solids made into a joint where they meet: the overlap (or the
    patch where one butts on the other, pushed through) shared out as
    fingers, tabs in slots or dovetails, or a twist lock; each
    ``clearance`` short of the other.  Returns the new (a, b), or raises
    ValueError with what is wrong.  The same for two bodies of a part and
    two parts of an assembly, in whatever space they are both in."""
    c = float(clearance)
    if kind == "twist":
        return _twist(a, b, count, c, float(turn), float(diameter))
    region, b_grows = _contact_region(a, b)
    if region is None:
        raise ValueError("%s and %s do not meet" % tuple(names))
    centre, axes, size = _box_axes(region)
    along, length = axes[0], size[0]
    k = max(int(count), 1)
    if kind == "finger":
        k = max(k, 2)
        pitch = length / k
        if pitch - 2 * c < MIN_WALL:
            raise ValueError("fingers under %.1f mm do not print" % MIN_WALL)
        spans = [(i * pitch, (i + 1) * pitch) for i in range(1, k, 2)]
    else:
        w = float(tab)
        if w <= 2 * c or w * k > length:
            raise ValueError("%d tabs of %g do not fit in %.1f"
                             % (k, w, length))
        gap = (length - w * k) / (k + 1)
        spans = [(gap + i * (w + gap), gap + i * (w + gap) + w)
                 for i in range(k)]
    start = centre - along * (length / 2.0)
    u, v = axes[1], axes[2]
    su, sv = size[1], size[2]
    flare = math.tan(math.radians(float(angle))) if kind == "dovetail" \
        else 0.0

    def piece(t0, t1, grow):
        """One stretch of the overlap, ``grow`` longer at each end; a
        dovetail's flares across the u way."""
        lo = np.array(start + along * (t0 - grow))
        hi = np.array(start + along * (t1 + grow))
        if flare:
            ex = flare * su
            corners = [lo - u * su / 2, hi - u * su / 2,
                       hi + along * ex + u * su / 2,
                       lo - along * ex + u * su / 2]
        else:
            corners = [lo - u * su / 2, hi - u * su / 2,
                       hi + u * su / 2, lo + u * su / 2]
        face = _polygon_face([tuple(p - v * (sv / 2 + 0.01))
                              for p in corners])
        return kernel.extrude(face, tuple(v), sv + 0.02)

    edges = [0.0] + [t for span in spans for t in span] + [length]
    if b_grows:
        b = kernel.boolean(b, region, "join")
    cut_from_b = [piece(edges[i], edges[i + 1], c)
                  for i in range(0, len(edges) - 1, 2)
                  if edges[i + 1] - edges[i] > 1e-6]
    cut_from_a = [piece(t0, t1, c) for t0, t1 in spans]
    return (kernel.boolean(a, _combine(cut_from_a), "cut"),
            kernel.boolean(b, _combine(cut_from_b), "cut"))


@dataclass
class BodyJointFeature(Feature):
    """A joint made between two bodies of a part where they meet, found
    by itself: model the two plates running into each other at the corner
    (or one butting against the other) and the overlap is shared out
    between them.  ``kind`` finger: box joint fingers, every other one
    each's; tabs: ``count`` tabs of ``tab`` wide on body b, slots in body
    a; dovetail: the same with tails ``angle`` degrees wider at the end.
    Each side is ``clearance`` short of the other so they go together."""

    type_name: str = "body_joint"
    icon: str = "finger_joint"
    name: str = "Joint Between Bodies"
    kind: str = "finger"             # finger / tabs / dovetail
    body_a: str = ""                 # "" : the first two that meet
    body_b: str = ""
    count: int = 5
    tab: str = "10"
    angle: str = "10"
    clearance: str = "0.15"
    turn: str = "30"                 # a twist lock's turn to lock
    diameter: str = "0"              # a twist lock's post, 0 sizes it

    KINDS = JOINT_KINDS

    def _pair(self, ctx):
        live = list(ctx.live)
        named = {b.name: b for b in live}
        if self.body_a and self.body_b:
            a, b = named.get(self.body_a), named.get(self.body_b)
            if a is None or b is None:
                raise FeatureError("%s: no body %s" % (self.name, (
                    self.body_a if a is None else self.body_b)))
            return a, b
        for i, a in enumerate(live):
            for b in live[i + 1:]:
                ba, bb = kernel.bounding_box(a.shape), \
                    kernel.bounding_box(b.shape)
                if any(ba[k] > bb[k + 3] + 1e-6 or bb[k] > ba[k + 3] + 1e-6
                       for k in range(3)):
                    continue
                if meets(a.shape, b.shape):
                    return a, b
        raise FeatureError("%s: no two bodies meet; model the plates "
                           "running into each other at the corner"
                           % self.name)

    def build(self, ctx: BuildContext) -> None:
        if len(ctx.live) < 2:
            raise FeatureError("%s: it needs a part of two bodies or more"
                               % self.name)
        a, b = self._pair(ctx)
        c, w, ang, turn, dia = (ctx.evaluate(getattr(self, key), "%s %s" % (
            self.name, key)) for key in ("clearance", "tab", "angle", "turn",
                                         "diameter"))
        try:
            a.shape, b.shape = joint_shapes(
                a.shape, b.shape, self.kind, self.count, w, ang, c, turn,
                dia, (a.name, b.name))
        except ValueError as exc:
            raise FeatureError("%s: %s" % (self.name, exc))

    def summary(self) -> str:
        label = dict(self.KINDS).get(self.kind, self.kind)
        who = ("%s and %s" % (self.body_a, self.body_b)
               if self.body_a and self.body_b else "where bodies meet")
        return "%s: %s, %s" % (self.name, label.lower(), who)

    def field_dict(self) -> Dict[str, Any]:
        return {"kind": self.kind, "body_a": self.body_a,
                "body_b": self.body_b, "count": self.count, "tab": self.tab,
                "angle": self.angle, "clearance": self.clearance,
                "turn": self.turn, "diameter": self.diameter}

    def load_fields(self, data: Dict[str, Any]) -> None:
        self.kind = str(data.get("kind", "finger"))
        if self.kind not in dict(JOINT_KINDS):
            self.kind = "finger"
        self.body_a = str(data.get("body_a", ""))
        self.body_b = str(data.get("body_b", ""))
        self.count = int(data.get("count", 5) or 1)
        for key, default in (("tab", "10"), ("angle", "10"),
                             ("clearance", "0.15"), ("turn", "30"),
                             ("diameter", "0")):
            setattr(self, key, str(data.get(key, default)))


# ---------------------------------------------------------------- rib

@dataclass
class RibFeature(Feature):
    """A stiffening rib along sketch lines, ``thickness`` thick: from the
    sketch plane down to the next face (or ``height`` when not 0), and
    its ends run on to the walls, so it ties into what is round it.

    ``way`` parallel is Inventor's other rib: the sketch is drawn from the
    side, its line is the rib's edge, and the rib fills what is between
    that and the part, thickness half each side of the sketch."""

    type_name: str = "rib"
    icon: str = "extrude"
    name: str = "Rib"
    sketch_id: int = 0
    thickness: str = "1.6"
    height: str = "0"                # 0: down to the next face
    extend: bool = True
    flip: bool = False
    way: str = "normal"              # normal / parallel, to the sketch

    def depends_on(self) -> List[int]:
        return [self.sketch_id]

    def _beside(self, ctx: BuildContext) -> None:
        """The rib in the sketch's own plane, between its line and the
        part."""
        sketch = ctx.sketches.get(self.sketch_id)
        if sketch is None:
            raise FeatureError("%s: its sketch is missing or suppressed"
                               % self.name)
        if not ctx.live:
            raise FeatureError("%s: there is no part for it to fill up to"
                               % self.name)
        t, h = _evaluate(ctx, self, "thickness", "height")
        if t <= 0:
            raise FeatureError("%s: the thickness must be more than 0"
                               % self.name)
        try:
            wire = kernel.sketch_path_wire(sketch)
            made = _rib_beside(ctx.shape, wire, sketch.plane, t, max(h, 0.0),
                               self.extend, self.flip)
        except kernel.KernelError as exc:
            raise FeatureError("%s: %s" % (self.name, exc)) from exc
        ctx.apply(made, JOIN, self.id, targets=self.solids)

    def build(self, ctx: BuildContext) -> None:
        if self.way == "parallel":
            return self._beside(ctx)
        body = ctx.shape if ctx.live else None
        plane, lines = _sketch_lines(ctx, self.sketch_id, self.name)
        _x, _y, n = _plane_axes(plane, self.flip)
        t, h = _evaluate(ctx, self, "thickness", "height")
        if t < MIN_WALL:
            raise FeatureError("%s: under %.1f mm does not print"
                               % (self.name, MIN_WALL))
        down = -n
        tools = []
        for p0, p1 in lines:
            length = float(np.linalg.norm(p1 - p0))
            d = (p1 - p0) / length
            side = np.cross(n, d)
            a, b = p0, p1
            if self.extend and body is not None:
                for end, way in ((0, -d), (1, d)):
                    from_ = p0 if end == 0 else p1
                    hits = kernel.ray_hits(body, tuple(from_ + down * 0.5),
                                           tuple(way))
                    if hits:
                        # into the wall, never out of the other side of it
                        into = hits[0] + _bite(hits, t)
                        if end == 0:
                            a = p0 + way * into
                        else:
                            b = p1 + way * into
            depth = h
            if depth <= 0:
                if body is None:
                    raise FeatureError("%s: there is no face under it; give "
                                       "it a height" % self.name)
                reach = []
                for f in np.linspace(0.05, 0.95, 9):
                    q = a + (b - a) * f
                    hits = kernel.ray_hits(body, tuple(q), tuple(down))
                    if hits:
                        reach.append(hits[0] + _bite(hits, t / 2.0))
                if not reach:
                    raise FeatureError("%s: nothing under the sketch to "
                                       "stand on; give it a height"
                                       % self.name)
                depth = max(reach)
            tools.append(_bar(a, b, side, down, t, depth))
        ctx.apply(_combine(tools), JOIN, self.id, targets=self.solids)

    def summary(self) -> str:
        return "%s: %s thick" % (self.name, self.thickness)

    def field_dict(self) -> Dict[str, Any]:
        return {"sketch_id": self.sketch_id, "thickness": self.thickness,
                "height": self.height, "extend": self.extend,
                "flip": self.flip,
                **({"way": self.way} if self.way == "parallel" else {})}

    def load_fields(self, data: Dict[str, Any]) -> None:
        self.sketch_id = int(data.get("sketch_id", 0))
        self.thickness = str(data.get("thickness", "1.6"))
        self.height = str(data.get("height", "0"))
        self.extend = bool(data.get("extend", True))
        self.flip = bool(data.get("flip", False))
        self.way = "parallel" if data.get("way") == "parallel" else "normal"


def _rib_beside(body, wire, plane, thickness: float, height: float,
                extend: bool, flip: bool):
    """What fills the space between an open line and the part, in the
    line's own plane: the line run on to the walls it points at, the side
    of it the part is on, and that much of a slab as the part leaves."""
    from OCP.BRepAdaptor import BRepAdaptor_CompCurve
    from OCP.BRepBuilderAPI import (BRepBuilderAPI_MakeEdge,
                                    BRepBuilderAPI_MakeFace,
                                    BRepBuilderAPI_MakeWire)
    from OCP.gp import gp_Pnt, gp_Vec
    curve = BRepAdaptor_CompCurve(wire)
    first, last = curve.FirstParameter(), curve.LastParameter()

    def at(u):
        p, v = gp_Pnt(), gp_Vec()
        curve.D1(u, p, v)
        d = np.array([v.X(), v.Y(), v.Z()])
        return (np.array([p.X(), p.Y(), p.Z()]),
                d / max(float(np.linalg.norm(d)), 1e-12))

    (p0, d0), (p1, d1) = at(first), at(last)
    chord = p1 - p0
    if float(np.linalg.norm(chord)) < 1e-6:
        raise kernel.KernelError(
            "draw an open line for the rib, not a closed one")
    chord = chord / float(np.linalg.norm(chord))
    n = _plane_axes(plane, False)[2]
    down = np.cross(n, chord)
    spots = [at(first + (last - first) * f)[0]
             for f in np.linspace(0.04, 0.96, 13)]

    def gap(way):
        """How far the part is that way, on the average, and how much of
        the line has any of it there."""
        met = [hits[0] for hits in (kernel.ray_hits(
            body, tuple(q + way * 1e-3), tuple(way)) for q in spots) if hits]
        return -len(met), sum(met) / len(met) if met else 0.0
    if gap(-down) < gap(down):
        down = -down
    if flip:
        down = -down
    box = kernel.bounding_box(kernel.compound([body, wire]))
    far = 4.0 * float(np.linalg.norm(np.array(box[3:]) - np.array(box[:3])))
    depth = height if height > 0 else far

    def reach(end, way):
        """How far the line runs on: through the wall it points at."""
        hits = kernel.ray_hits(body, tuple(end - way * 1e-3), tuple(way)) \
            if extend else []
        return (far, hits[0] + _bite(hits, thickness)) if hits \
            else (0.0, 0.0)

    ends = list(zip(reach(p0, -d0), reach(p1, d1)))
    for run0, run1 in ends:
        a, b = p0 - d0 * run0, p1 + d1 * run1
        made = BRepBuilderAPI_MakeWire(wire)
        corners = [p1, b, b + down * depth, a + down * depth, a, p0]
        for q, r in zip(corners, corners[1:]):
            if float(np.linalg.norm(r - q)) > 1e-7:
                made.Add(BRepBuilderAPI_MakeEdge(gp_Pnt(*q),
                                                 gp_Pnt(*r)).Edge())
        if not made.IsDone():
            continue
        face = BRepBuilderAPI_MakeFace(made.Wire(), True)
        if not face.IsDone() or not kernel.is_valid(face.Face()):
            continue
        slab = _along(kernel.translate(face.Face(),
                                       tuple(n * -thickness / 2.0)),
                      n, thickness)
        left = kernel.boolean(slab, body, "cut")
        kept, loose = [], False
        for piece in kernel.explore(left, kernel.TopAbs_SOLID):
            inside = kernel.inside_test(piece)
            if not any(inside(tuple(q + down * 1e-3)) for q in spots):
                continue
            kept.append(piece)
            if height <= 0 and kernel.depth_range(
                    piece, tuple(p0), tuple(down))[1] > far * 0.9:
                loose = True
        if kept and not loose:
            return _combine(kept)
    raise kernel.KernelError(
        "the part does not close in what the rib would fill; "
        "try the other side, or give it a height")


# ---------------------------------------------------------------- rest

def _bite(hits, most: float) -> float:
    """How far to run into a wall a ray meets first at ``hits[0]``: half
    way through it at the most."""
    past = [h for h in hits if h > hits[0] + 1e-6]
    return min(most, (past[0] - hits[0]) / 2.0) if past else most


@dataclass
class RestFeature(Feature):
    """A flat landing over a sketch's region: raised ``height`` from the
    sketch plane (or sunk into the part with ``kind`` recess), its sides
    leaning in by ``draft`` degrees so it moulds and prints cleanly."""

    type_name: str = "rest"
    icon: str = "extrude"
    name: str = "Rest"
    sketch_id: int = 0
    profiles: ProfileSelection = field(
        default_factory=lambda: ProfileSelection())
    kind: str = "raise"              # raise / recess
    height: str = "2"
    draft: str = "0"

    def depends_on(self) -> List[int]:
        ids = self.profiles.sketch_ids()
        return ids or ([self.sketch_id] if self.sketch_id else [])

    def build(self, ctx: BuildContext) -> None:
        profile, plane = resolve_profile(ctx, self.profiles, self.name,
                                         self.sketch_id)
        h = ctx.evaluate(self.height, "%s height" % self.name)
        taper = ctx.evaluate(self.draft, "%s draft" % self.name)
        if h <= 0:
            raise FeatureError("%s: the height must be more than 0"
                               % self.name)
        _x, _y, n = _plane_axes(plane, False)
        recess = self.kind == "recess"
        way = -n if recess else n
        tools = []
        for face in kernel.faces(profile):
            start = kernel.translate(face, tuple(n * 0.01)) if recess \
                else face
            if abs(taper) > 1e-6:
                tools.append(kernel.extrude(start, tuple(way), h,
                                            -abs(taper)))
                continue
            tools.append(_along(start, way, h + (0.01 if recess else 0)))
        if not tools:
            raise FeatureError("%s: the sketch has no closed region"
                               % self.name)
        ctx.apply(_combine(tools), "cut" if recess else JOIN, self.id,
                  targets=self.solids)

    def summary(self) -> str:
        return "%s: %s %s" % (self.name, self.kind, self.height)

    def field_dict(self) -> Dict[str, Any]:
        return {"sketch_id": self.sketch_id,
                "profiles": self.profiles.to_list(), "kind": self.kind,
                "height": self.height, "draft": self.draft}

    def load_fields(self, data: Dict[str, Any]) -> None:
        self.sketch_id = int(data.get("sketch_id", 0))
        self.profiles = ProfileSelection.from_list(data.get("profiles"))
        self.kind = "recess" if data.get("kind") == "recess" else "raise"
        self.height = str(data.get("height", "2"))
        self.draft = str(data.get("draft", "0"))


# --------------------------------------------------------- twist lock

@dataclass
class TwistLockFeature(Feature):
    """A bayonet at a sketch's point. The spigot: ``lugs`` lugs round a
    ``diameter`` post, ``at`` up from the sketch plane. The socket: a
    bore the post fits with ``clearance``, and for each lug a slot down
    from the face to the lug's level, then round by ``turn`` degrees, so
    the lug goes in and turns to lock."""

    type_name: str = "twist_lock"
    icon: str = "revolve"
    name: str = "Twist Lock"
    sketch_id: int = 0
    point_ids: List[int] = field(default_factory=list)
    kind: str = "spigot"             # spigot / socket
    diameter: str = "20"
    lugs: int = 3
    lug_width: str = "4"
    lug_height: str = "1.5"          # how far it stands out
    lug_thickness: str = "2.5"       # along the axis
    at: str = "4"                    # the lug's lower face, up the axis
    turn: str = "30"
    clearance: str = "0.25"
    flip: bool = False
    post: bool = True                # the spigot builds its own post

    def depends_on(self) -> List[int]:
        return [self.sketch_id]

    def build(self, ctx: BuildContext) -> None:
        _s, plane, points = _sketch_points(ctx, self.sketch_id, self.name,
                                         self.point_ids)
        x, y, n = _plane_axes(plane, self.flip)
        dia, w, out, th, at, c = _evaluate(
            ctx, self, "diameter", "lug_width", "lug_height",
            "lug_thickness", "at", "clearance")
        turn = ctx.evaluate(self.turn, "%s turn" % self.name)
        k = max(int(self.lugs), 1)
        r = dia / 2.0
        if min(w, th) < MIN_WALL or out < 0.4:
            raise FeatureError("%s: the lugs are too small to print"
                               % self.name)
        socket = self.kind == "socket"
        tools = []
        for p in points:
            tools += twist_tools(p, x, y, n, r, k, w, out, th, at, turn, c,
                                 socket, at + th + max(th, 2.0)
                                 if self.post else 0.0)
        ctx.apply(_combine(tools), "cut" if socket else JOIN, self.id,
                  targets=self.solids)

    def summary(self) -> str:
        return "%s: %s, %d lugs on %s" % (self.name, self.kind, self.lugs,
                                          self.diameter)

    def field_dict(self) -> Dict[str, Any]:
        return {"sketch_id": self.sketch_id, "kind": self.kind,
                "diameter": self.diameter, "lugs": self.lugs,
                "lug_width": self.lug_width, "lug_height": self.lug_height,
                "lug_thickness": self.lug_thickness, "at": self.at,
                "turn": self.turn, "clearance": self.clearance,
                "flip": self.flip, "post": self.post}

    def load_fields(self, data: Dict[str, Any]) -> None:
        self.sketch_id = int(data.get("sketch_id", 0))
        self.kind = "socket" if data.get("kind") == "socket" else "spigot"
        self.lugs = int(data.get("lugs", 3) or 1)
        for key, default in (("diameter", "20"), ("lug_width", "4"),
                             ("lug_height", "1.5"), ("lug_thickness", "2.5"),
                             ("at", "4"), ("turn", "30"),
                             ("clearance", "0.25")):
            setattr(self, key, str(data.get(key, default)))
        self.flip = bool(data.get("flip", False))
        self.post = bool(data.get("post", True))





def twist_tools(p, x, y, n, r, k, w, out, th, at, turn, c, socket,
                post=0.0):
    """A bayonet's solids at ``p``, the axis ``n``: the spigot's post
    (``post`` long, 0 for none) and its ``k`` lugs ``at`` up the axis, or
    the socket's bore, the slots down to the lugs' level and the turns
    round by ``turn`` degrees that lock them."""
    p, x, y, n = (np.asarray(v, float) for v in (p, x, y, n))
    tools = []
    if not socket and post > 0:
        tools.append(kernel.cylinder(r, post, tuple(p), tuple(n)))
    for i in range(k):
        a = 2 * math.pi * i / k
        radial = x * math.cos(a) + y * math.sin(a)
        tangent = np.cross(n, radial)
        if not socket:
            base = p + n * at + radial * (r - 0.2)
            face = _polygon_face([
                base - tangent * w / 2,
                base + tangent * w / 2,
                base + tangent * w / 2 + radial * (out + 0.2),
                base - tangent * w / 2 + radial * (out + 0.2)])
            tools.append(_along(face, n, th))
            continue
        # the way in: straight down from the face to the lug
        ww, oo = w + 2 * c, out + c
        base = p + radial * (r - 0.5)
        face = _polygon_face([
            base - tangent * ww / 2 + n * 0.01,
            base + tangent * ww / 2 + n * 0.01,
            base + tangent * ww / 2 + radial * (oo + 0.5) + n * 0.01,
            base - tangent * ww / 2 + radial * (oo + 0.5) + n * 0.01])
        tools.append(_along(face, -n, at + th + c + 0.01))
        # and round, at the lug's level, by ``turn``
        steps = max(int(abs(turn) / 3.0), 2)
        ring = []
        ro = r + oo
        for j in range(steps + 1):
            t = a + math.radians(turn) * j / steps
            ring.append(p + (x * math.cos(t) + y * math.sin(t)) * ro)
        for j in range(steps, -1, -1):
            t = a + math.radians(turn) * j / steps
            ring.append(p + (x * math.cos(t) + y * math.sin(t))
                        * (r - 0.5))
        level = -n * (at + th + c)
        arc = _polygon_face([q + level for q in ring])
        tools.append(_along(arc, n, th + 2 * c))
    if socket:
        tools.append(kernel.cylinder(r + c, at + th + c + 0.02,
                                     tuple(p + n * 0.01), tuple(-n)))
    return tools


# -- knurl (idea 41) -------------------------------------------------------

@dataclass
class KnurlFeature(Feature):
    """A knurl on a round face, a knob's grip or a pressed-in pin's:
    ``straight`` V grooves along the axis, or ``diamond``, two sets of
    them wound opposite ways at ``angle`` to the axis.  ``pitch`` is the
    distance between grooves round the face, ``depth`` how deep each V
    goes (a right angled V, twice as wide as it is deep)."""

    type_name: str = "knurl"
    icon: str = "knurl"
    name: str = "Knurl"
    refs: RefSet = field(default_factory=lambda: RefSet())
    pattern: str = "diamond"          # diamond / straight
    pitch: str = "1.5"
    depth: str = "0.5"
    angle: str = "30"
    # real grooves cut into the solid, for printing and export; off, they
    # are only drawn on the face (at once, where a diamond knurl's cut
    # takes a while), to see how it looks before it is cut
    modelled: bool = True
    # worked out by a build, for the view: the grooves' lines
    lines: Any = field(default=None, repr=False, compare=False)

    MOST = 160                        # grooves, both ways together

    def build(self, ctx: BuildContext) -> None:
        from . import threads
        body = ctx.require_shape(self.name)
        found, _lost = self.refs.resolve_all(body)
        if not found:
            raise FeatureError("%s: pick a round face" % self.name)
        mark = threads.mark_for_face(found[0])
        if mark is None or mark.internal:
            raise FeatureError("%s: a knurl goes on the outside of a round "
                               "face" % self.name)
        pitch = ctx.evaluate(self.pitch, "%s pitch" % self.name)
        depth = ctx.evaluate(self.depth, "%s depth" % self.name)
        angle = ctx.evaluate(self.angle, "%s angle" % self.name)
        if pitch <= 0 or depth <= 0:
            raise FeatureError("%s: give it a pitch and a depth" % self.name)
        if 2 * depth > 0.95 * pitch:
            raise FeatureError("%s: grooves %.2f deep are as wide as the "
                               "%.2f pitch; make it shallower" % (
                                   self.name, depth, pitch))
        if depth >= mark.radius * 0.5:
            raise FeatureError("%s: too deep for a %.1f mm face"
                               % (self.name, 2 * mark.radius))
        if self.pattern == "diamond" and not (5.0 <= angle <= 60.0):
            raise FeatureError("%s: the angle is from 5 to 60 degrees"
                               % self.name)
        count = max(6, int(round(2 * math.pi * mark.radius / pitch)))
        hands = (1.0, -1.0) if self.pattern == "diamond" else (0.0,)
        if count * len(hands) > self.MOST:
            raise FeatureError("%s: %d grooves is more than %d; make the "
                               "pitch coarser" % (self.name,
                                                  count * len(hands),
                                                  self.MOST))
        self.lines = None
        if not self.modelled:
            self.lines = knurl_lines(mark, count, angle, hands)
            return
        # a diamond knurl the quick way where it can be: one slice worked
        # out and copied round (see knurl_sleeve); the grooves' crossings
        # are what makes the plain cut slow
        if len(hands) == 2 and len(ctx.live) <= 1:
            try:
                fast = knurl_swap(body, mark, count, depth, angle)
            except (ValueError, kernel.KernelError):
                fast = None
            if fast is not None:
                ctx.shape = fast
                return
        # one cut a way round: grooves that cross each other in one tool
        # leave the boolean nothing it can trust
        for hand in hands:
            try:
                tool = knurl_cutter(mark, count, depth, angle, (hand,))
            except (ValueError, kernel.KernelError) as exc:
                raise FeatureError("%s: %s" % (self.name, exc))
            ctx.apply(tool, "cut", self.id, targets=self.solids)
        if not all(kernel.sound(b.shape) for b in ctx.live):
            raise FeatureError("%s: these grooves do not come out as a sound "
                               "solid; try another depth, pitch or angle"
                               % self.name)

    def summary(self) -> str:
        return "%s: %s, pitch %s%s" % (self.name, self.pattern, self.pitch,
                                        ", modelled" if self.modelled else "")

    def field_dict(self) -> Dict[str, Any]:
        return {"refs": self.refs.to_list(), "pattern": self.pattern,
                "pitch": self.pitch, "depth": self.depth,
                "angle": self.angle,
                **({} if self.modelled else {"modelled": False})}

    def load_fields(self, data: Dict[str, Any]) -> None:
        self.refs = RefSet.from_list(data.get("refs", []))
        self.pattern = "straight" if data.get("pattern") == "straight" \
            else "diamond"
        for key, default in (("pitch", "1.5"), ("depth", "0.5"),
                             ("angle", "30")):
            setattr(self, key, str(data.get(key, default)))
        self.modelled = bool(data.get("modelled", True))


def knurl_lines(mark, count: int, angle: float, hands):
    """A cosmetic knurl: each groove's line on the face, a hair off it,
    as polylines."""
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakePolygon
    from OCP.gp import gp_Pnt
    d = np.array(mark.axis, float)
    d = d / np.linalg.norm(d)
    ref = np.array([0.0, 0.0, 1.0]) if abs(d[2]) < 0.9 else \
        np.array([1.0, 0.0, 0.0])
    side = np.cross(d, ref)
    side = side / np.linalg.norm(side)
    other = np.cross(d, side)
    o = np.array(mark.origin, float)
    r = mark.radius + max(0.02, mark.radius * 0.006)
    out = []
    for hand in hands:
        turn_per_mm = 0.0 if hand == 0.0 else \
            hand * math.tan(math.radians(angle)) / r
        steps = 2 if hand == 0.0 else max(8, int(abs(
            turn_per_mm * mark.length) / 0.12) + 2)
        for k in range(count):
            a0 = 2 * math.pi * k / count
            poly = BRepBuilderAPI_MakePolygon()
            for i in range(steps):
                z = mark.length * i / (steps - 1)
                a = a0 + turn_per_mm * z
                p = o + d * z + r * (side * math.cos(a) + other * math.sin(a))
                poly.Add(gp_Pnt(*map(float, p)))
            out.append(poly.Wire())
    return out


def _tri_face(a, b, c):
    from OCP.BRepBuilderAPI import (BRepBuilderAPI_MakeFace,
                                    BRepBuilderAPI_MakePolygon)
    from OCP.gp import gp_Pnt
    poly = BRepBuilderAPI_MakePolygon()
    for q in (a, b, c):
        poly.Add(gp_Pnt(*map(float, q)))
    poly.Close()
    return BRepBuilderAPI_MakeFace(poly.Wire(), True).Face()


def _frame_of(mark):
    d = np.array(mark.axis, float)
    d = d / np.linalg.norm(d)
    ref = np.array([0.0, 0.0, 1.0]) if abs(d[2]) < 0.9 else \
        np.array([1.0, 0.0, 0.0])
    side = np.cross(d, ref)
    side = side / np.linalg.norm(side)
    return d, side, np.cross(d, side), np.array(mark.origin, float)


def faceted_groove(mark, depth: float, angle: float, hand: float,
                   a0: float, step_deg: float = 6.0, z0: float = 0.0,
                   z1: float = None):
    """One knurl groove as a solid of flat facets: the V section every
    ``step_deg`` round the helix, joined by triangles, from ``z0`` to
    ``z1`` along the face.  Flat faces are what makes the knurl's
    booleans quick; at 6 degrees the facets are finer than a printer
    lays down."""
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeSolid, \
        BRepBuilderAPI_Sewing
    from OCP.BRepLib import BRepLib
    from OCP.TopoDS import TopoDS
    d, side, other, o = _frame_of(mark)
    r = mark.radius
    z1 = mark.length if z1 is None else z1
    turn_per_mm = hand * math.tan(math.radians(angle)) / (r - depth / 2.0)
    n = max(2, int(math.ceil(math.degrees(abs(turn_per_mm * (z1 - z0)))
                             / step_deg)))
    secs = []
    for i in range(n + 1):
        z = z0 + (z1 - z0) * i / n
        a = a0 + turn_per_mm * z
        radial = side * math.cos(a) + other * math.sin(a)
        across = np.cross(d, radial)
        base = o + d * z
        secs.append([base + radial * (r - depth),
                     base + radial * (r + 0.2) + across * (depth + 0.2),
                     base + radial * (r + 0.2) - across * (depth + 0.2)])
    sew = BRepBuilderAPI_Sewing(1e-6)
    sew.Add(_tri_face(*secs[0]))
    sew.Add(_tri_face(*secs[-1][::-1]))
    for i in range(n):
        A, B = secs[i], secs[i + 1]
        for k in range(3):
            k2 = (k + 1) % 3
            sew.Add(_tri_face(A[k], A[k2], B[k2]))
            sew.Add(_tri_face(A[k], B[k2], B[k]))
    sew.Perform()
    solid = BRepBuilderAPI_MakeSolid(TopoDS.Shell_s(sew.SewedShape())).Solid()
    BRepLib.OrientClosedSolid_s(solid)
    return solid


def _algo(cls, base, tools, glue: bool = False):
    from OCP.BOPAlgo import BOPAlgo_GlueEnum
    from OCP.TopTools import TopTools_ListOfShape
    op = cls()
    args = TopTools_ListOfShape()
    args.Append(base)
    listed = TopTools_ListOfShape()
    for t in tools:
        listed.Append(t)
    op.SetArguments(args)
    op.SetTools(listed)
    op.SetRunParallel(True)
    if glue:
        op.SetGlue(BOPAlgo_GlueEnum.BOPAlgo_GlueShift)
    op.Build()
    if not op.IsDone():
        raise ValueError("a knurl boolean failed")
    return op.Shape()


def _ring(mark, r_in: float, r_out: float):
    d = tuple(map(float, mark.axis))
    return kernel.boolean(kernel.cylinder(r_out, mark.length, mark.origin, d),
                          kernel.cylinder(r_in, mark.length, mark.origin, d),
                          "cut")


def knurl_sleeve(mark, count: int, depth: float, angle: float):
    """A diamond knurl's skin, from ``depth`` and a little under the face
    out to it: worked out on one slice of 1/count of the way round, where
    only a few grooves cross, and that slice copied round and glued.  The
    pattern repeats every 1/count of a turn, so the copies meet face to
    face exactly."""
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut, BRepAlgoAPI_Fuse
    from .printfeatures import _polygon_face
    d, side, other, o = _frame_of(mark)
    r_in = mark.radius - depth - 0.1
    step = 2 * math.pi / count
    reach = mark.radius * 3.0
    pts = [o] + [o + reach * (side * math.cos(step * i / 4)
                              + other * math.sin(step * i / 4))
                 for i in range(5)]
    wedge = kernel.extrude(_polygon_face(pts), tuple(d), mark.length)
    piece = kernel.boolean(_ring(mark, r_in, mark.radius), wedge,
                           "intersect")
    # only the stretch of each groove that passes through the slice: a
    # groove at a0 is at a0 + t z, inside 0..step (with a groove's width
    # either side) for a short run of z
    near = []
    t = math.tan(math.radians(angle)) / (mark.radius - depth / 2.0)
    half = (depth + 0.3) / (mark.radius - depth) + math.radians(6.0)
    for hand in (1.0, -1.0):
        for k in range(-count, 2 * count):
            a0 = step * k
            # the z where it is at the slice's two sides, widened
            lo_a, hi_a = -half, step + half
            za = (lo_a - a0) / (hand * t)
            zb = (hi_a - a0) / (hand * t)
            z0, z1 = max(0.0, min(za, zb)), min(mark.length, max(za, zb))
            if z1 - z0 > 1e-6:
                near.append(faceted_groove(mark, depth, angle, hand, a0,
                                           z0=z0, z1=z1))
    slice_ = _algo(BRepAlgoAPI_Cut, piece, near)
    # the copies stitched along their shared sides, which are left out:
    # twice as quick as fusing them, and the same solid
    sides = [f for f in kernel.faces(slice_) if _along_axis(f, d)]
    keep = [f for f in kernel.faces(slice_) if not _along_axis(f, d)]
    faces = []
    for k in range(count):
        if k == 0:
            faces += keep
            continue
        moved = kernel.rotate(kernel.compound(keep), mark.origin, tuple(d),
                              math.degrees(step * k))
        faces += kernel.faces(moved)
    sleeve = _stitched(faces) if sides else None
    if sleeve is None:
        copies = [kernel.rotate(slice_, mark.origin, tuple(d),
                                math.degrees(step * k))
                  for k in range(1, count)]
        sleeve = _algo(BRepAlgoAPI_Fuse, slice_, copies, glue=True)
    return sleeve, r_in


def _along_axis(face, d) -> bool:
    """A flat face with the axis in it: a slice's side."""
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.GeomAbs import GeomAbs_SurfaceType as S
    if BRepAdaptor_Surface(face).GetType() != S.GeomAbs_Plane:
        return False
    return abs(float(np.dot(kernel.face_normal(face), d))) < 1e-6


def _on_cylinder(face, radius: float) -> bool:
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.GeomAbs import GeomAbs_SurfaceType as S
    surf = BRepAdaptor_Surface(face)
    return surf.GetType() == S.GeomAbs_Cylinder and \
        abs(surf.Cylinder().Radius() - radius) < 1e-6


def _stitched(faces):
    """Faces sewn into one closed solid; None when they do not close."""
    from OCP.BRepBuilderAPI import (BRepBuilderAPI_MakeSolid,
                                    BRepBuilderAPI_Sewing)
    from OCP.BRepLib import BRepLib
    from OCP.TopAbs import TopAbs_SHELL
    from OCP.TopoDS import TopoDS
    sew = BRepBuilderAPI_Sewing(1e-5)
    for f in faces:
        sew.Add(f)
    sew.Perform()
    shells = kernel.explore(sew.SewedShape(), TopAbs_SHELL)
    if len(shells) != 1:
        return None
    try:
        solid = BRepBuilderAPI_MakeSolid(TopoDS.Shell_s(shells[0])).Solid()
    except Exception:                                   # noqa: BLE001
        return None
    # one closed shell, oriented, and valid is the check: measuring the
    # volume of thousands of faces again would cost more than the stitch
    if not BRepLib.OrientClosedSolid_s(solid) or not kernel.is_valid(solid):
        return None
    return solid


def knurl_swap(body, mark, count: int, depth: float, angle: float):
    """The body with its round face's skin swapped for a knurled one:
    the skin cut away, the knurled sleeve glued in.  None where that
    would not be the same as cutting the grooves: the skin is not solid
    all through (a hole crosses it), so the slow way is taken."""
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut, BRepAlgoAPI_Fuse
    sleeve, r_in = knurl_sleeve(mark, count, depth, angle)
    skin = _ring(mark, r_in, mark.radius)
    there = kernel.boolean(body, skin, "intersect")
    if abs(kernel.volume(there) - kernel.volume(skin)) > \
            1e-4 * kernel.volume(skin):
        return None
    zone = _ring(mark, r_in, mark.radius + 1.0)
    core = _algo(BRepAlgoAPI_Cut, body, [zone])
    # the sleeve stitched on where the core's skin was cut: both sides of
    # that cylinder left out, the rest sewn; fused, if that does not close
    out = _stitched([f for f in kernel.faces(core)
                     if not _on_cylinder(f, r_in)]
                    + [f for f in kernel.faces(sleeve)
                       if not _on_cylinder(f, r_in)])
    if out is None:
        out = _algo(BRepAlgoAPI_Fuse, core, [sleeve], glue=True)
    if not kernel.is_valid(out) or not kernel.sound(out):
        return None
    return out


def _groove_section(o, d, side, r: float, depth: float, turn: float):
    """A V groove's section square to the axis at ``o``: its point
    ``depth`` under the surface, its mouth a little outside it, turned
    ``turn`` radians round the axis from ``side``."""
    other = np.cross(d, side)
    radial = side * math.cos(turn) + other * math.sin(turn)
    across = np.cross(d, radial)
    out = r + 0.2
    half = depth + 0.2               # a right angled V, carried past
    return [o + radial * (r - depth), o + radial * out + across * half,
            o + radial * out - across * half]


def knurl_cutter(mark, count: int, depth: float, angle: float, hands):
    """The grooves to cut for a knurl on ``mark``'s face, trimmed to its
    length; one hand at a time, as grooves crossing in one compound do not
    cut."""
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Common
    from OCP.BRepBuilderAPI import (BRepBuilderAPI_MakeEdge,
                                    BRepBuilderAPI_MakePolygon,
                                    BRepBuilderAPI_MakeWire)
    from OCP.BRepLib import BRepLib
    from OCP.BRepOffsetAPI import BRepOffsetAPI_MakePipeShell
    from OCP.Geom import Geom_CylindricalSurface
    from OCP.Geom2d import Geom2d_Line
    from OCP.TopAbs import TopAbs_SOLID
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopoDS import TopoDS
    from OCP.gp import gp_Ax3, gp_Dir, gp_Dir2d, gp_Pnt, gp_Pnt2d
    from OCP.BRep import BRep_Tool
    from OCP.BRepAdaptor import BRepAdaptor_Curve

    d = np.array(mark.axis, float)
    d = d / np.linalg.norm(d)
    ref = np.array([0.0, 0.0, 1.0]) if abs(d[2]) < 0.9 else \
        np.array([1.0, 0.0, 0.0])
    side = np.cross(d, ref)
    side = side / np.linalg.norm(side)
    extra = 2.0 * depth + 1.0
    start = np.array(mark.origin, float) - d * extra
    run = mark.length + 2 * extra
    r = mark.radius
    tools = []
    for hand in hands:
        for k in range(count):
            turn = 2 * math.pi * k / count
            poly = BRepBuilderAPI_MakePolygon()
            for p in _groove_section(start, d, side, r, depth, turn):
                poly.Add(gp_Pnt(*map(float, p)))
            poly.Close()
            if hand == 0.0:
                face = kernel.face_from_wire(poly.Wire()) \
                    if hasattr(kernel, "face_from_wire") else None
                if face is None:
                    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace
                    face = BRepBuilderAPI_MakeFace(poly.Wire(), True).Face()
                tools.append(kernel.extrude(face, tuple(map(float, d)),
                                            float(run)))
                continue
            # a helix at the groove's middle radius, wound ``angle`` off
            # the axis, the section kept square to the axis along it
            r_spine = r - depth / 2.0
            lead = 2 * math.pi * r_spine / math.tan(math.radians(angle))
            ax3 = gp_Ax3(gp_Pnt(*map(float, start)), gp_Dir(*map(float, d)),
                         gp_Dir(*map(float, side)))
            surface = Geom_CylindricalSurface(ax3, r_spine)
            line = Geom2d_Line(gp_Pnt2d(turn, 0.0),
                               gp_Dir2d(hand * 2 * math.pi, lead))
            length = (run / lead) * math.hypot(2 * math.pi, lead)
            edge = BRepBuilderAPI_MakeEdge(line, surface, 0.0, length).Edge()
            BRepLib.BuildCurves3d_s(edge, 1e-6)
            span = BRepAdaptor_Curve(edge)
            curve = BRep_Tool.Curve_s(edge, span.FirstParameter(),
                                      span.LastParameter())
            spine = BRepBuilderAPI_MakeWire(BRepBuilderAPI_MakeEdge(
                curve, span.FirstParameter(),
                span.LastParameter()).Edge()).Wire()
            sweep = BRepOffsetAPI_MakePipeShell(spine)
            sweep.SetMode(gp_Dir(*map(float, d)))
            sweep.Add(poly.Wire(), False, False)
            sweep.Build()
            if not sweep.IsDone():
                raise ValueError("a groove's sweep did not build")
            sweep.MakeSolid()
            found = TopExp_Explorer(sweep.Shape(), TopAbs_SOLID)
            if not found.More():
                raise ValueError("a groove's sweep did not close")
            solid = TopoDS.Solid_s(found.Current())
            BRepLib.OrientClosedSolid_s(solid)
            tools.append(solid)
    grooves = kernel.compound(tools)
    zone = kernel.cylinder(r + 1.0, mark.length,
                           tuple(map(float, mark.origin)),
                           tuple(map(float, d)))
    trim = BRepAlgoAPI_Common(grooves, zone)
    trim.Build()
    if not trim.IsDone():
        raise ValueError("the knurl could not be trimmed to the face")
    return trim.Shape()


# -- decal (idea 41) -------------------------------------------------------

@dataclass
class DecalFeature(Feature):
    """Inventor's Decal: a picture put on a face, a label or a logo, flat
    or wrapped round a cylinder.  It is only seen: the solid is left as it
    is, the picture is drawn over the face in the view.  ``width`` is how
    wide it is, its height from the picture's own shape; ``x`` and ``y``
    move it from the face's middle (round a cylinder, ``x`` is round it);
    ``angle`` turns it on a flat face."""

    type_name: str = "decal"
    icon: str = "decal"
    name: str = "Decal"
    # drawn only: built again after the bodies come from the disk cache
    view_only = True
    refs: RefSet = field(default_factory=lambda: RefSet())
    image: str = ""
    width: str = "30"
    x: str = "0"
    y: str = "0"
    angle: str = "0"
    # worked out by a build, for the view: the face the picture is drawn
    # on, and the picture's file found
    patch: Any = field(default=None, repr=False, compare=False)
    image_path: str = field(default="", repr=False, compare=False)

    def build(self, ctx: BuildContext) -> None:
        from .printfeatures import _face_frame
        from . import threads
        self.patch, self.image_path = None, ""
        body = ctx.require_shape(self.name)
        found, _lost = self.refs.resolve_all(body)
        if not found:
            raise FeatureError("%s: pick the face it goes on" % self.name)
        path = decal_image_path(self.image, getattr(ctx, "base_dir", "")
                                or getattr(getattr(ctx, "document", None),
                                           "base_dir", ""))
        if not path:
            raise FeatureError("%s: pick a picture (PNG or JPG)" % self.name)
        aspect = _image_aspect(path)
        w = ctx.evaluate(self.width, "%s width" % self.name)
        if w <= 0:
            raise FeatureError("%s: give it a width" % self.name)
        h = w / aspect
        dx = ctx.evaluate(self.x, "%s x" % self.name)
        dy = ctx.evaluate(self.y, "%s y" % self.name)
        face = found[0]
        frame = _face_frame(face)
        if frame is not None:
            o, x, y, n = frame
            a = math.radians(ctx.evaluate(self.angle, "%s angle"
                                          % self.name))
            u = x * math.cos(a) + y * math.sin(a)
            v = np.cross(n, u)
            c = o + x * dx + y * dy + n * 0.02
            self.patch = decal_flat(c, u, v, w, h)
            try:
                over = _hangs_over(face, self.patch)
            except Exception:                           # noqa: BLE001
                over = 0.0
            if over >= 0.02:
                ctx.log.append(
                    "%s: %d%% of the picture hangs over the edge of its "
                    "face: make it smaller, or move it with x and y"
                    % (self.name, round(100 * over)))
        else:
            mark = threads.mark_for_face(face)
            if mark is None:
                raise FeatureError("%s: a decal goes on a flat or a round "
                                   "face" % self.name)
            self.patch = decal_round(mark, w, h, dx, dy)
        self.image_path = path

    def summary(self) -> str:
        import os
        return "%s: %s" % (self.name, os.path.basename(self.image) or
                           "no picture")

    def field_dict(self) -> Dict[str, Any]:
        return {"refs": self.refs.to_list(), "image": self.image,
                "width": self.width, "x": self.x, "y": self.y,
                "angle": self.angle}

    def load_fields(self, data: Dict[str, Any]) -> None:
        self.refs = RefSet.from_list(data.get("refs", []))
        self.image = str(data.get("image", ""))
        for key, default in (("width", "30"), ("x", "0"), ("y", "0"),
                             ("angle", "0")):
            setattr(self, key, str(data.get(key, default)))


def decal_image_path(image: str, base_dir: str) -> str:
    """The picture's file: as given when it is whole, else beside the
    part; "" when it is not there."""
    import os
    if not image:
        return ""
    if os.path.isabs(image):
        if os.path.exists(image):
            return image
        # moved with the part's folder, or its drive mounted elsewhere
        from .fileformat import rebase_path
        return (rebase_path(image, base_dir) or "") if base_dir else ""
    for root in (base_dir, os.getcwd()):
        if root:
            p = os.path.normpath(os.path.join(root, image))
            if os.path.exists(p):
                return p
    return ""


def _image_aspect(path: str) -> float:
    """Width over height of a PNG or JPG, read from its header."""
    import struct
    with open(path, "rb") as fp:
        head = fp.read(32)
        if head[:8] == b"\x89PNG\r\n\x1a\n":
            w, h = struct.unpack(">II", head[16:24])
            return w / float(h) if h else 1.0
        fp.seek(2)
        while True:
            marker = fp.read(2)
            if len(marker) < 2 or marker[0] != 0xFF:
                return 1.0
            size = struct.unpack(">H", fp.read(2))[0]
            if marker[1] in (0xC0, 0xC1, 0xC2):
                fp.read(1)
                h, w = struct.unpack(">HH", fp.read(4))
                return w / float(h) if h else 1.0
            fp.seek(size - 2, 1)


def decal_pixels(path: str) -> np.ndarray:
    """A decal's picture, top row first: red, green, blue, alpha 0..1."""
    from PySide6.QtGui import QImage
    image = QImage(path)
    if image.isNull():
        raise FeatureError("the picture %s cannot be read" % path)
    image = image.convertToFormat(QImage.Format.Format_RGBA8888)
    raw = np.frombuffer(image.constBits(), np.uint8).reshape(
        image.height(), image.bytesPerLine())[:, :image.width() * 4]
    return raw.reshape(image.height(), image.width(), 4) / 255.0


def decal_texture(path: str) -> str:
    """The picture as the 3D view should be given it. What is clear in a
    PNG is black underneath, and a soft edge blended with its neighbours
    took that black in: the gaps between small letters filled up. So the
    colours are carried on under the clear part. Kept in the temporary
    folder; a picture with nothing clear in it is used as it is."""
    import hashlib
    import os
    import tempfile
    try:
        stat = os.stat(path)
        key = hashlib.sha1(("%s|%d|%d" % (
            os.path.abspath(path), stat.st_mtime_ns, stat.st_size)
            ).encode("utf-8")).hexdigest()[:20]
        kept = os.path.join(tempfile.gettempdir(), "InventCraft decals",
                            key + ".png")
        if os.path.exists(kept):
            return kept
        rgba = decal_pixels(path)
        alpha = rgba[..., 3]
        if alpha.min() > 0.999:
            return path
        colour = rgba[..., :3] * alpha[..., None]
        weight = alpha.copy()
        out = np.where(alpha[..., None] > 0.004, rgba[..., :3], 0.0)
        known = alpha > 0.004
        # rounds of taking the mean of the neighbours that have a colour
        for _ in range(24):
            if known.all():
                break
            total, count = np.zeros_like(out), np.zeros(alpha.shape)
            held = np.where(known[..., None], out, 0.0)
            for dy, dx in ((0, 1), (0, -1), (1, 0), (-1, 0)):
                total += np.roll(held, (dy, dx), (0, 1))
                count += np.roll(known, (dy, dx), (0, 1))
            grown = ~known & (count > 0)
            out[grown] = total[grown] / count[grown][:, None]
            known = known | grown
        if not known.all() and weight.sum() > 0:
            out[~known] = colour.sum(axis=(0, 1)) / weight.sum()
        from PySide6.QtGui import QImage
        flat = np.ascontiguousarray(np.round(np.dstack(
            [out, alpha]) * 255).astype(np.uint8))
        h, w = alpha.shape
        os.makedirs(os.path.dirname(kept), exist_ok=True)
        scratch = "%s.%d.png" % (kept[:-4], os.getpid())
        if not QImage(flat.data, w, h, w * 4,
                      QImage.Format.Format_RGBA8888).save(scratch):
            return path
        os.replace(scratch, kept)
        return kept
    except Exception:                                   # noqa: BLE001
        return path


def _hangs_over(face, patch) -> float:
    """The share of a flat decal that is off the face it is on."""
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.BRepClass import BRepClass_FaceClassifier
    from OCP.TopAbs import TopAbs_IN, TopAbs_ON
    from OCP.TopoDS import TopoDS
    picture = BRepAdaptor_Surface(patch)
    u0, u1 = picture.FirstUParameter(), picture.LastUParameter()
    v0, v1 = picture.FirstVParameter(), picture.LastVParameter()
    off, n = 0, 12
    test = BRepClass_FaceClassifier()
    for i in range(n):
        for j in range(n):
            test.Perform(TopoDS.Face_s(face), picture.Value(
                u0 + (u1 - u0) * (i + 0.5) / n,
                v0 + (v1 - v0) * (j + 0.5) / n), 0.05)
            off += test.State() not in (TopAbs_IN, TopAbs_ON)
    return off / float(n * n)


def decal_flat(c, u, v, w: float, h: float):
    """The decal's face on a flat face: a rectangle ``w`` by ``h`` round
    ``c``, its parameters running with the picture (u across, v up)."""
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace
    from OCP.Geom import Geom_Plane
    from OCP.gp import gp_Ax3, gp_Dir, gp_Pnt
    n = np.cross(u, v)
    ax = gp_Ax3(gp_Pnt(*map(float, c)), gp_Dir(*map(float, n)),
                gp_Dir(*map(float, u)))
    plane = Geom_Plane(ax)
    return BRepBuilderAPI_MakeFace(plane, -w / 2.0, w / 2.0, -h / 2.0,
                                   h / 2.0, 1e-7).Face()


def decal_round(mark, w: float, h: float, dx: float, dy: float):
    """The decal's face wrapped round a cylinder: ``w`` round it, ``h``
    along it, a hair outside the face."""
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace
    from OCP.Geom import Geom_CylindricalSurface
    from OCP.gp import gp_Ax3, gp_Dir, gp_Pnt
    d = np.array(mark.axis, float)
    ref = np.array([0.0, 0.0, 1.0]) if abs(d[2]) < 0.9 else \
        np.array([1.0, 0.0, 0.0])
    side = np.cross(d, ref)
    side /= np.linalg.norm(side)
    r = mark.radius + 0.02
    mid = mark.length / 2.0 + dy
    o = np.array(mark.origin, float) + d * mid
    surf = Geom_CylindricalSurface(gp_Ax3(gp_Pnt(*map(float, o)),
                                          gp_Dir(*map(float, d)),
                                          gp_Dir(*map(float, side))), r)
    span = min(w / r, 2 * math.pi - 1e-3)
    a0 = dx / r - span / 2.0
    return BRepBuilderAPI_MakeFace(surf, a0, a0 + span, -h / 2.0, h / 2.0,
                                   1e-7).Face()


JOINT_FEATURES = (TabSlotFeature, TBoltPocketFeature, DovetailFeature,
                  FingerJointFeature, RibFeature, RestFeature,
                  TwistLockFeature, KnurlFeature, DecalFeature,
                  BodyJointFeature)


def _register() -> None:
    """Known as feature types whichever module was imported first (see
    the same in punches.py)."""
    from . import features, printfeatures
    for cls in JOINT_FEATURES:
        if cls not in printfeatures.PRINT_FEATURES:
            printfeatures.PRINT_FEATURES = printfeatures.PRINT_FEATURES + (
                cls,)
        features.FEATURE_TYPES.setdefault(cls.type_name, cls)


_register()
