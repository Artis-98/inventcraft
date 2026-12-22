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
from .printfeatures import _along, _plane_axes, _sketch_points

SHAPES = ("round", "square", "rect", "obround", "d", "double_d", "keyhole",
          "outline")


@dataclass
class Punch:
    name: str
    shape: str
    a: float                # diameter, side, length
    b: float = 0.0          # width, across the flat(s), the small end
    c: float = 0.0          # a keyhole's centre to centre
    # shape "outline": any shape of your own, drawn in a sketch, as the
    # points round it about its middle
    points: List[List[float]] = field(default_factory=list)

    def outline(self, n: int = 48) -> List[tuple]:
        """The punch's outline in its own frame, (x, y) points."""
        s, a, b, c = self.shape, self.a, self.b, self.c
        if s == "outline":
            if len(self.points) < 3:
                raise ValueError("an outline punch needs its points")
            return [(float(x), float(y)) for x, y in self.points]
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

    def pieces(self) -> List[tuple]:
        """The outline as it is cut: ("line", a, b) and ("arc", a, on the
        way, b) in order, or ("circle", radius) alone.  A round hole is a
        round hole, not a ring of short lines."""
        s, a, b, c = self.shape, self.a, self.b, self.c

        def at(x, r, deg):
            t = math.radians(deg)
            return (x + r * math.cos(t), r * math.sin(t))

        def ring(parts):
            """Arcs in order, joined by lines where they do not touch."""
            out = []
            for k, part in enumerate(parts):
                out.append(part)
                nxt = parts[(k + 1) % len(parts)]
                if math.dist(part[-1], nxt[1]) > 1e-9:
                    out.append(("line", part[-1], nxt[1]))
            return out
        if s == "round":
            return [("circle", a / 2.0)]
        if s == "obround":
            r = b / 2.0
            half = max(a / 2.0 - r, 0.0)
            if half < 1e-9:
                return [("circle", r)]
            return ring([("arc", at(half, r, -90), at(half, r, 0),
                          at(half, r, 90)),
                         ("arc", at(-half, r, 90), at(-half, r, 180),
                          at(-half, r, 270))])
        if s in ("d", "double_d"):
            r = a / 2.0
            flat = b / 2.0 if s == "double_d" else b - r
            if flat >= r - 1e-9:
                return [("circle", r)]
            if -r < flat and (s == "d" or flat > 0):
                g = math.degrees(math.acos(flat / r))
                if s == "d":
                    return ring([("arc", at(0, r, g), at(0, r, 180),
                                  at(0, r, 360 - g))])
                return ring([("arc", at(0, r, g), at(0, r, 90),
                              at(0, r, 180 - g)),
                             ("arc", at(0, r, 180 + g), at(0, r, 270),
                              at(0, r, 360 - g))])
        if s == "keyhole" and a > b > 0 and c > math.sqrt(
                a * a - b * b) / 2.0:
            big, small = a / 2.0, b / 2.0
            g = math.degrees(math.asin(small / big))
            return ring([("arc", at(0, big, g), at(0, big, 180),
                          at(0, big, 360 - g)),
                         ("arc", at(c, small, -90), at(c, small, 0),
                          at(c, small, 90))])
        pts = self.outline()
        return [("line", p, q) for p, q in zip(pts, pts[1:] + pts[:1])]

    def face(self, start, x, y):
        """The outline as a flat face at ``start``, along x and y."""
        from OCP.BRepBuilderAPI import (BRepBuilderAPI_MakeEdge,
                                        BRepBuilderAPI_MakeFace,
                                        BRepBuilderAPI_MakeWire)
        from OCP.GC import GC_MakeArcOfCircle
        from OCP.gp import gp_Ax2, gp_Circ, gp_Dir

        def put(p):
            return kernel.pnt(tuple(float(v) for v in
                                    start + x * p[0] + y * p[1]))
        wire = BRepBuilderAPI_MakeWire()
        for piece in self.pieces():
            if piece[0] == "circle":
                n = np.cross(x, y)
                edge = BRepBuilderAPI_MakeEdge(gp_Circ(
                    gp_Ax2(put((0.0, 0.0)), gp_Dir(*(float(v) for v in n)),
                           gp_Dir(*(float(v) for v in x))), piece[1]))
            elif piece[0] == "arc":
                edge = BRepBuilderAPI_MakeEdge(GC_MakeArcOfCircle(
                    put(piece[1]), put(piece[2]), put(piece[3])).Value())
            else:
                edge = BRepBuilderAPI_MakeEdge(put(piece[1]), put(piece[2]))
            wire.Add(edge.Edge())
        return BRepBuilderAPI_MakeFace(wire.Wire(), True).Face()

    def describe(self) -> str:
        if self.shape == "outline":
            return "own outline, %g x %g" % (self.a, self.b)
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
    """Where your own punches were kept before they moved to the library
    folder; still read, and emptied as each is saved again."""
    from .prefs import config_dir
    return os.path.join(config_dir(), "punches.json")


def library_folder() -> str:
    """Your own punches: one JSON file each, in a Punches folder beside
    your own steel profiles, so the whole library is in one place."""
    from .frames import library_folder as profiles
    return os.path.join(profiles(), "punches")


def _safe(name: str) -> str:
    keep = "".join(ch if ch.isalnum() or ch in " -_.," else "_"
                   for ch in name).strip()
    return (keep or "punch") + ".json"


def _from_dict(d) -> Punch:
    d = dict(d)
    d.setdefault("points", [])
    return Punch(**{k: d[k] for k in ("name", "shape", "a", "b", "c",
                                       "points") if k in d})


def _legacy() -> List[Punch]:
    try:
        with open(_file(), encoding="utf-8") as fp:
            return [_from_dict(p) for p in json.load(fp)]
    except (OSError, ValueError, TypeError):
        return []


def own() -> List[Punch]:
    out: List[Punch] = []
    folder = library_folder()
    if os.path.isdir(folder):
        for name in sorted(os.listdir(folder)):
            if not name.lower().endswith(".json"):
                continue
            try:
                with open(os.path.join(folder, name), encoding="utf-8") as fp:
                    out.append(_from_dict(json.load(fp)))
            except (OSError, ValueError, TypeError, KeyError):
                continue
    names = {p.name for p in out}
    return out + [p for p in _legacy() if p.name not in names]


def outline_from_sketch(sketch) -> List[List[float]]:
    """A closed shape drawn in a sketch, as an outline punch's points about
    its own middle: the biggest closed region, its outer edge."""
    from OCP.BRepTools import BRepTools
    faces = kernel.sketch_faces(sketch)
    if not faces:
        raise ValueError("the sketch has no closed shape")
    face = max(faces, key=kernel.face_area)
    wire = BRepTools.OuterWire_s(face)
    pts = []
    for e in kernel.explore(wire, kernel.TopAbs_EDGE):
        from OCP.BRepAdaptor import BRepAdaptor_Curve
        from OCP.GeomAbs import GeomAbs_Line
        from OCP.TopoDS import TopoDS
        c = BRepAdaptor_Curve(TopoDS.Edge_s(e))
        f, l = c.FirstParameter(), c.LastParameter()
        steps = 1 if c.GetType() == GeomAbs_Line else 16
        for k in range(steps):
            q = c.Value(f + (l - f) * k / steps)
            u, v = sketch.plane.to_2d((q.X(), q.Y(), q.Z())) \
                if hasattr(sketch.plane, "to_2d") else (q.X(), q.Y())
            pts.append([float(u), float(v)])
    if len(pts) < 3:
        raise ValueError("the shape is too simple for an outline")
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    cx, cy = (min(xs) + max(xs)) / 2.0, (min(ys) + max(ys)) / 2.0
    return [[round(x - cx, 4), round(y - cy, 4)] for x, y in pts]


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
    if punch.shape == "outline":
        if len(punch.points) < 3:
            raise ValueError("draw the punch's shape in a sketch first")
        xs = [p[0] for p in punch.points]
        ys = [p[1] for p in punch.points]
        punch.a = round(max(xs) - min(xs), 3)
        punch.b = round(max(ys) - min(ys), 3)
    if punch.a <= 0:
        raise ValueError("a punch needs a size")
    folder = library_folder()
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, _safe(punch.name))
    with open(path, "w", encoding="utf-8") as fp:
        json.dump(asdict(punch), fp, indent=1)
    _drop_legacy(punch.name)
    return path


def _drop_legacy(name: str) -> None:
    old = _legacy()
    if not any(p.name == name for p in old):
        return
    with open(_file(), "w", encoding="utf-8") as fp:
        json.dump([asdict(p) for p in old if p.name != name], fp, indent=1)


def remove(name: str) -> None:
    folder = library_folder()
    if os.path.isdir(folder):
        for fn in os.listdir(folder):
            full = os.path.join(folder, fn)
            try:
                # read and closed before it goes: Windows will not delete
                # a file that is still open
                with open(full, encoding="utf-8") as fp:
                    held = json.load(fp).get("name")
                if held == name:
                    os.remove(full)
            except (OSError, ValueError, AttributeError):
                continue
    _drop_legacy(name)


@dataclass
class PunchFeature(Feature):
    """A punch from the library cut through the sheet at a sketch's
    points, turned by ``angle``."""

    type_name: str = "punch"
    icon: str = "punch"
    name: str = "Punch"
    sketch_id: int = 0
    point_ids: List[int] = field(default_factory=list)
    tool: str = "Round 5"
    angle: str = "0"
    depth: str = "0"                # 0: through
    flip: bool = False

    def depends_on(self) -> List[int]:
        return [self.sketch_id]

    def build(self, ctx: BuildContext) -> None:
        ctx.require_shape(self.name)
        _s, plane, points = _sketch_points(ctx, self.sketch_id, self.name,
                                         self.point_ids)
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
            face = punch.face(start, x, y)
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
