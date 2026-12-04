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
from .features import (BuildContext, Feature, FeatureError, JOIN,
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
        _s, plane, points = _sketch_points(ctx, self.sketch_id, self.name)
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


# ---------------------------------------------------------------- rib

@dataclass
class RibFeature(Feature):
    """A stiffening rib along sketch lines, ``thickness`` thick: from the
    sketch plane down to the next face (or ``height`` when not 0), and
    its ends run on to the walls, so it ties into what is round it."""

    type_name: str = "rib"
    icon: str = "extrude"
    name: str = "Rib"
    sketch_id: int = 0
    thickness: str = "1.6"
    height: str = "0"                # 0: down to the next face
    extend: bool = True
    flip: bool = False

    def depends_on(self) -> List[int]:
        return [self.sketch_id]

    def build(self, ctx: BuildContext) -> None:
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
                        if end == 0:
                            a = p0 + way * (hits[0] + t)
                        else:
                            b = p1 + way * (hits[0] + t)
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
                        reach.append(hits[0])
                if not reach:
                    raise FeatureError("%s: nothing under the sketch to "
                                       "stand on; give it a height"
                                       % self.name)
                depth = max(reach) + t / 2.0
            tools.append(_bar(a, b, side, down, t, depth))
        ctx.apply(_combine(tools), JOIN, self.id, targets=self.solids)

    def summary(self) -> str:
        return "%s: %s thick" % (self.name, self.thickness)

    def field_dict(self) -> Dict[str, Any]:
        return {"sketch_id": self.sketch_id, "thickness": self.thickness,
                "height": self.height, "extend": self.extend,
                "flip": self.flip}

    def load_fields(self, data: Dict[str, Any]) -> None:
        self.sketch_id = int(data.get("sketch_id", 0))
        self.thickness = str(data.get("thickness", "1.6"))
        self.height = str(data.get("height", "0"))
        self.extend = bool(data.get("extend", True))
        self.flip = bool(data.get("flip", False))


# ---------------------------------------------------------------- rest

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
        _s, plane, points = _sketch_points(ctx, self.sketch_id, self.name)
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
        tools = []
        socket = self.kind == "socket"
        for p in points:
            if not socket and self.post:
                # the post the lugs stand on
                tools.append(kernel.cylinder(r, at + th + max(th, 2.0),
                                             tuple(p), tuple(n)))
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
            # the bore the post goes in
            for p in points:
                tools.append(kernel.cylinder(r + c, at + th + c + 0.02,
                                             tuple(p + n * 0.01),
                                             tuple(-n)))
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


JOINT_FEATURES = (TabSlotFeature, TBoltPocketFeature, DovetailFeature,
                  FingerJointFeature, RibFeature, RestFeature,
                  TwistLockFeature)
