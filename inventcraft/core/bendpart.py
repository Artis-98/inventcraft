"""Bend Part and Twist: a finished solid, bent along a sketched line or
turned about an axis.  The geometry is ``warp``; here is which solid, along
what, and how far.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any, Dict, List

import numpy as np

from . import kernel, warp
from .features import (BuildContext, Feature, FeatureError, KernelError,
                       PatternFeature)
from .naming import RefSet

KINDS = (("radius_angle", "Radius and angle"),
         ("radius_arc", "Radius and arc length"),
         ("arc_angle", "Arc length and angle"))
SIDES = (("right", "Right"), ("left", "Left"), ("both", "Both sides"))


def _carry(ctx: BuildContext, feature: Feature, body, move) -> None:
    old = ctx.tags_of(body)
    shape, history = warp.carry(body.shape, move)
    if history.known:
        tags = ctx.carry(old, history, shape)
        if tags is not None:
            body.shape, body.tags = shape, tags
            return
    body.shape = shape


def _targets(ctx: BuildContext, feature: Feature, near) -> List[Any]:
    """The solids picked, or the one nearest."""
    ctx.require_shape(feature.name)
    live = [b for b in ctx.live if b.shape is not None]
    if feature.solids:
        found = [b for b in live if b.name in feature.solids]
        if not found:
            raise FeatureError("%s: its solid is gone" % feature.name)
        return found
    if len(live) < 2 or near is None:
        return live
    return [min(live, key=lambda b: kernel.distance_to_point(b.shape, near))]


@dataclass
class BendPartFeature(Feature):
    """Inventor's Bend Part: the solid beyond a line sketched across it goes
    round a bend.  What is at the sketch's plane keeps its length."""

    type_name: str = "bend_part"
    icon: str = "bend_part"
    name: str = "Bend Part"
    sketch_id: int = 0
    line: int = 0                       # the sketch line it bends along
    kind: str = "radius_angle"
    radius: str = "20"
    angle: str = "90"
    arc: str = "30"
    side: str = "right"                 # right / left / both, of the line
    reverse: bool = False               # down, away from the sketch's front

    TEXTS = (("radius", "20"), ("angle", "90"), ("arc", "30"))

    def depends_on(self) -> List[int]:
        return [self.sketch_id] if self.sketch_id else []

    def sizes(self, ctx: BuildContext):
        """The radius and the angle in radians, from the two given."""
        def size(key, what):
            value = ctx.evaluate(getattr(self, key),
                                 "%s %s" % (self.name, what))
            if value <= 1e-9:
                raise FeatureError("%s: the %s must be more than nothing"
                                   % (self.name, what))
            return value
        if self.kind == "radius_arc":
            r = size("radius", "radius")
            a = size("arc", "arc length") / r
        elif self.kind == "arc_angle":
            a = math.radians(size("angle", "angle"))
            r = size("arc", "arc length") / a
        else:
            r = size("radius", "radius")
            a = math.radians(size("angle", "angle"))
        if a > 2 * math.pi + 1e-9:
            raise FeatureError("%s: %.4g degrees is more than once round"
                               % (self.name, math.degrees(a)))
        return r, a

    def build(self, ctx: BuildContext) -> None:
        sketch = ctx.sketches.get(self.sketch_id)
        if sketch is None:
            raise FeatureError("%s: draw the bend line in a sketch first"
                               % self.name)
        entity = sketch.entities.get(self.line)
        if entity is None or entity.kind != "line":
            lines = [e for e in sketch.entities.values()
                     if e.kind == "line" and not e.construction]
            if len(lines) != 1:
                raise FeatureError("%s: pick the line to bend along"
                                   % self.name)
            entity = lines[0]
        plane = sketch.plane
        a, b = (np.array(plane.to_3d(sketch.points[p].x, sketch.points[p].y))
                for p in entity.points[:2])
        normal = np.array(plane.normal, float)
        radius, angle = self.sizes(ctx)
        along = b - a
        if np.linalg.norm(along) < 1e-9:
            raise FeatureError("%s: the bend line has no length" % self.name)
        # drawn the other way round it bends the same: up the sketch, or
        # along it to the right, whichever end was drawn first
        x = float(along @ np.array(plane.xdir))
        y = float(along @ np.array(plane.ydir))
        if (y, x) < (0.0, 0.0) if abs(y) > 1e-9 else x < 0:
            along = -along
        right = np.cross(along, normal)
        up = -normal if self.reverse else normal
        ways = {"right": (1,), "left": (-1,)}.get(self.side, (1, -1))
        try:
            for body, way in [(body, way) for body in _targets(
                    ctx, self, tuple((a + b) / 2)) for way in ways]:
                move = warp.Bend(a, along, way * right, up, radius, angle)
                if max(float(move.level(kernel.vertex_point(v)))
                       for v in kernel.vertices(body.shape)) < 1e-6:
                    raise FeatureError(
                        "%s: there is nothing of the solid on that side of "
                        "the line" % self.name)
                _carry(ctx, self, body, move)
        except KernelError as exc:
            raise FeatureError("%s: %s" % (self.name, exc)) from exc

    def summary(self) -> str:
        first, second = {
            "radius_arc": ("R%s" % self.radius, "%s of arc" % self.arc),
            "arc_angle": ("%s of arc" % self.arc, "%s deg" % self.angle),
        }.get(self.kind, ("R%s" % self.radius, "%s deg" % self.angle))
        return "%s: %s, %s along a sketch line" % (self.name, first, second)

    def field_dict(self) -> Dict[str, Any]:
        return {"sketch_id": self.sketch_id, "line": self.line,
                "kind": self.kind, "side": self.side,
                "reverse": self.reverse,
                **{k: getattr(self, k) for k, _d in self.TEXTS}}

    def load_fields(self, data: Dict[str, Any]) -> None:
        self.sketch_id = int(data.get("sketch_id", 0))
        self.line = int(data.get("line", 0))
        self.kind = str(data.get("kind", "radius_angle"))
        if self.kind not in dict(KINDS):
            self.kind = "radius_angle"
        self.side = str(data.get("side", "right"))
        if self.side not in dict(SIDES):
            self.side = "right"
        self.reverse = bool(data.get("reverse", False))
        for key, default in self.TEXTS:
            setattr(self, key, str(data.get(key, default)))


@dataclass
class TwistFeature(Feature):
    """The solid turned about an axis, more and more along it: a twisted
    bar, a drill, a propeller blade.  All of it, or a length of it from
    ``start``, the rest carried round as it is."""

    type_name: str = "twist"
    icon: str = "twist"
    name: str = "Twist"
    axis: str = "Z"
    axis_ref: RefSet = field(default_factory=RefSet)
    flip: bool = False
    angle: str = "90"
    whole: bool = True
    # from the solid's own near end along the axis
    start: str = "0"
    length: str = "20"

    TEXTS = (("angle", "90"), ("start", "0"), ("length", "20"))

    def build(self, ctx: BuildContext) -> None:
        ctx.require_shape(self.name)
        axis = PatternFeature._axis(self, ctx, self.axis, self.axis_ref,
                                    self.flip)
        angle = ctx.evaluate(self.angle, "%s angle" % self.name)
        if abs(angle) < 1e-9:
            raise FeatureError("%s: the angle is nothing" % self.name)
        d = warp.unit(axis.direction)
        o = np.array(axis.origin, float)
        for body in _targets(ctx, self, None):
            box = kernel.exact_bounding_box(kernel.into_frame(
                body.shape, _frame(o, d)))
            lo, hi = box[2], box[5]
            if not self.whole:
                lo += ctx.evaluate(self.start, "%s start" % self.name)
                size = ctx.evaluate(self.length, "%s length" % self.name)
                if size <= 1e-6:
                    raise FeatureError("%s: the length must be more than "
                                       "nothing" % self.name)
                if lo >= hi - 1e-6 or lo + size <= box[2] + 1e-6:
                    raise FeatureError("%s: it starts past the end of the "
                                       "solid" % self.name)
                hi = lo + size
            try:
                _carry(ctx, self, body, warp.Twist(
                    o, d, lo, hi, math.radians(angle)))
            except KernelError as exc:
                raise FeatureError("%s: %s" % (self.name, exc)) from exc

    def summary(self) -> str:
        over = "" if self.whole else " over %s" % self.length
        about = "a picked axis" if len(self.axis_ref) else self.axis
        return "%s: %s deg about %s%s" % (self.name, self.angle, about, over)

    def field_dict(self) -> Dict[str, Any]:
        return {"axis": self.axis, "axis_ref": self.axis_ref.to_list(),
                "flip": self.flip, "whole": self.whole,
                **{k: getattr(self, k) for k, _d in self.TEXTS}}

    def load_fields(self, data: Dict[str, Any]) -> None:
        self.axis = str(data.get("axis", "Z"))
        self.axis_ref = RefSet.from_list(data.get("axis_ref", []))
        self.flip = bool(data.get("flip", False))
        self.whole = bool(data.get("whole", True))
        for key, default in self.TEXTS:
            setattr(self, key, str(data.get(key, default)))


def _frame(origin, direction):
    from .sketch import SketchPlane
    side = np.array([1.0, 0, 0] if abs(direction[0]) < 0.9 else [0, 1.0, 0])
    x = warp.unit(np.cross(side, direction))
    return SketchPlane(origin=tuple(origin), normal=tuple(direction),
                       xdir=tuple(x))


BEND_FEATURES = (BendPartFeature, TwistFeature)


def _register() -> None:
    from . import features
    for cls in BEND_FEATURES:
        features.FEATURE_TYPES.setdefault(cls.type_name, cls)


_register()
