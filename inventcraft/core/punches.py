"""The punch tool library, and the Punch feature that uses it.

A punch is a shape cut through the sheet at a sketch's points: round,
square, rectangle, obround (a slot), D and double D (a shaft with flats,
for a pot or a switch to stop turning), and a keyhole.  The library ships
the common ones and keeps your own in the settings folder, each a name,
a shape and its sizes; a PEM part's mounting hole is just a round one
the size the part asks for.
"""
from __future__ import annotations

import json
import math
import os
from dataclasses import asdict, dataclass, field
from typing import Any, Dict, List

import numpy as np

from . import kernel
from .features import BuildContext, Feature, FeatureError
from .printfeatures import _along, _plane_axes, _polygon_face, _sketch_points

SHAPES = ("round", "square", "rect", "obround", "d", "double_d", "keyhole")


@dataclass
class Punch:
    name: str
    shape: str
    a: float                # diameter, side, length
    b: float = 0.0          # width, across the flat(s), the small end
    c: float = 0.0          # a keyhole's centre to centre

    def outline(self, n: int = 48) -> List[tuple]:
        """The punch's outline in its own frame, (x, y) points."""
        s, a, b, c = self.shape, self.a, self.b, self.c
        if s == "round":
            return [(a / 2 * math.cos(2 * math.pi * k / n),
                     a / 2 * math.sin(2 * math.pi * k / n))
                    for k in range(n)]
        if s == "square":
            h = a / 2
            return [(-h, -h), (h, -h), (h, h), (-h, h)]
        if s == "rect":
            return [(-a / 2, -b / 2), (a / 2, -b / 2), (a / 2, b / 2),
                    (-a / 2, b / 2)]
        if s == "obround":
            r = b / 2
            half = max(a / 2 - r, 0.0)
            pts = []
            for k in range(n // 2 + 1):
                t = -math.pi / 2 + math.pi * k / (n // 2)
                pts.append((half + r * math.cos(t), r * math.sin(t)))
            for k in range(n // 2 + 1):
                t = math.pi / 2 + math.pi * k / (n // 2)
                pts.append((-half + r * math.cos(t), r * math.sin(t)))
            return pts
        if s in ("d", "double_d"):
            r = a / 2
            flat = b / 2 if s == "double_d" else b - r
            pts = []
            for k in range(n):
                t = 2 * math.pi * k / n
                x, y = r * math.cos(t), r * math.sin(t)
                if x > flat:
                    x = flat
                if s == "double_d" and x < -flat:
                    x = -flat
                pts.append((x, y))
            return pts
        if s == "keyhole":
            return _keyhole(a / 2, b / 2, c, n)
        raise ValueError("no punch shape %r" % s)

    def describe(self) -> str:
        if self.shape == "round":
            return "⌀%g" % self.a
        if self.shape == "square":
            return "%g square" % self.a
        if self.shape == "rect":
            return "%g x %g" % (self.a, self.b)
        if self.shape == "obround":
            return "%g x %g slot" % (self.a, self.b)
        if self.shape == "d":
            return "D ⌀%g, flat at %g" % (self.a, self.b)
        if self.shape == "double_d":
            return "Double D ⌀%g, %g across the flats" % (self.a, self.b)
        return "keyhole ⌀%g and ⌀%g, %g apart" % (self.a, self.b, self.c)


def _keyhole(big: float, small: float, c: float, n: int) -> List[tuple]:
    gap = math.asin(min(1.0, small / big))
    pts = []
    # round the big circle from the slot's top side, the long way round
    for k in range(n + 1):
        t = gap + (2 * math.pi - 2 * gap) * k / n
        pts.append((big * math.cos(t), big * math.sin(t)))
    # along the slot's lower side to the small end, round it, and back
    x_in = big * math.cos(gap)
    pts.append((x_in, -small))
    for k in range(n // 2 + 1):
        t = -math.pi / 2 + math.pi * k / (n // 2)
        pts.append((c + small * math.cos(t), small * math.sin(t)))
    pts.append((x_in, small))
    return pts


BUILT_IN = [
    Punch("Round 3.2", "round", 3.2), Punch("Round 5", "round", 5.0),
    Punch("Round 6.5", "round", 6.5), Punch("Round 10", "round", 10.0),
    Punch("Square 10", "square", 10.0), Punch("Square 20", "square", 20.0),
    Punch("Rectangle 20 x 10", "rect", 20.0, 10.0),
    Punch("Obround 12 x 6", "obround", 12.0, 6.0),
    Punch("Obround 20 x 8", "obround", 20.0, 8.0),
    Punch("D 6.35 flat 5.6", "d", 6.35, 5.6),
    Punch("D 7 flat 6", "d", 7.0, 6.0),
    Punch("Double D 10 x 8", "double_d", 10.0, 8.0),
    Punch("Double D 12.2 x 10.8", "double_d", 12.2, 10.8),
    Punch("Keyhole 8 / 4", "keyhole", 8.0, 4.0, 7.0),
]


def _file() -> str:
    from .prefs import config_dir
    return os.path.join(config_dir(), "punches.json")


def own() -> List[Punch]:
    try:
        with open(_file(), encoding="utf-8") as fp:
            return [Punch(**p) for p in json.load(fp)]
    except (OSError, ValueError, TypeError):
        return []


def library() -> List[Punch]:
    mine = own()
    names = {p.name for p in mine}
    return [p for p in BUILT_IN if p.name not in names] + mine


def find(name: str) -> Punch:
    for p in library():
        if p.name.lower() == str(name).lower():
            return p
    raise KeyError(name)


def save(punch: Punch) -> str:
    if punch.shape not in SHAPES:
        raise ValueError("a punch is %s" % ", ".join(SHAPES))
    if punch.a <= 0:
        raise ValueError("a punch needs a size")
    mine = [p for p in own() if p.name != punch.name] + [punch]
    path = _file()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fp:
        json.dump([asdict(p) for p in mine], fp, indent=1)
    return path


def remove(name: str) -> None:
    mine = [p for p in own() if p.name != name]
    with open(_file(), "w", encoding="utf-8") as fp:
        json.dump([asdict(p) for p in mine], fp, indent=1)


@dataclass
class PunchFeature(Feature):
    """A punch from the library cut through the sheet at a sketch's
    points, turned by ``angle``."""

    type_name: str = "punch"
    icon: str = "punch"
    name: str = "Punch"
    sketch_id: int = 0
    tool: str = "Round 5"
    angle: str = "0"
    depth: str = "0"                # 0: through
    flip: bool = False

    def depends_on(self) -> List[int]:
        return [self.sketch_id]

    def build(self, ctx: BuildContext) -> None:
        ctx.require_shape(self.name)
        _s, plane, points = _sketch_points(ctx, self.sketch_id, self.name)
        x0, y0, n = _plane_axes(plane, self.flip)
        try:
            punch = find(self.tool)
        except KeyError:
            raise FeatureError("%s: no punch called %r in the library"
                               % (self.name, self.tool))
        a = math.radians(ctx.evaluate(self.angle, "%s angle" % self.name))
        depth = ctx.evaluate(self.depth, "%s depth" % self.name)
        x = x0 * math.cos(a) + y0 * math.sin(a)
        y = np.cross(n, x)
        box = kernel.bounding_box(ctx.shape)
        reach = depth if depth > 0 else 2.0 * math.dist(box[:3], box[3:])
        tools = []
        for p in points:
            start = p + n * (reach / 2 if depth <= 0 else 0.01)
            face = _polygon_face([start + x * u + y * v
                                  for u, v in punch.outline()])
            tools.append(_along(face, -n, reach + 0.02))
        tool = tools[0] if len(tools) == 1 else kernel.compound(tools)
        ctx.apply(tool, "cut", self.id, targets=self.solids)

    def summary(self) -> str:
        return "%s: %s" % (self.name, self.tool)

    def field_dict(self) -> Dict[str, Any]:
        return {"sketch_id": self.sketch_id, "tool": self.tool,
                "angle": self.angle, "depth": self.depth, "flip": self.flip}

    def load_fields(self, data: Dict[str, Any]) -> None:
        self.sketch_id = int(data.get("sketch_id", 0))
        self.tool = str(data.get("tool", "Round 5"))
        self.angle = str(data.get("angle", "0"))
        self.depth = str(data.get("depth", "0"))
        self.flip = bool(data.get("flip", False))


def _register() -> None:
    """Known as a feature type, however the modules were first imported:
    printfeatures adds the Punch when it is imported first, and when this
    module is imported first it is added here."""
    from . import features, printfeatures
    if PunchFeature not in printfeatures.PRINT_FEATURES:
        printfeatures.PRINT_FEATURES = printfeatures.PRINT_FEATURES + (
            PunchFeature,)
    features.FEATURE_TYPES.setdefault(PunchFeature.type_name, PunchFeature)


_register()
