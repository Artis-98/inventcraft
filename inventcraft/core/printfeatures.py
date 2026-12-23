"""Features for printed parts: split for the bed with pins, lightening
windows, the plastic part features (boss, snap fit, grill, lip and
groove) and a print-in-place hinge.

Each is an ordinary feature in the tree, built from a sketch or a picked
face like the rest, and each one's sizes are the ones that matter on a
printer: two lines (0.8 mm) as the thinnest wall worth printing, and a
clearance wherever two printed things meet.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np

from . import kernel
from .features import (Body, BuildContext, Feature, FeatureError, JOIN,
                       ProfileSelection, RefSet, hole_centres,
                       resolve_profile)

# two 0.4 mm lines: thinner than this does not print as a wall
MIN_WALL = 0.8


# -- helpers ------------------------------------------------------------------


def _face_frame(face):
    """(origin, x, y, outward normal) of a flat face, as numpy vectors."""
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.GeomAbs import GeomAbs_SurfaceType as S
    surface = BRepAdaptor_Surface(face)
    if surface.GetType() != S.GeomAbs_Plane:
        return None
    n = np.array(kernel.face_normal(face))
    x = surface.Plane().Position().XDirection()
    x = np.array([x.X(), x.Y(), x.Z()])
    x = x - n * float(x @ n)
    x /= np.linalg.norm(x)
    y = np.cross(n, x)
    return np.array(kernel.shape_centre(face)), x, y, n


def _polygon_face(points):
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace
    poly = kernel.MakePolygon()
    for p in points:
        poly.Add(kernel.pnt(tuple(float(c) for c in p)))
    poly.Close()
    return BRepBuilderAPI_MakeFace(poly.Wire(), True).Face()


def _offset(face, distance: float, round_corners: bool = False):
    """A flat face grown or shrunk, holes and all; None if it vanishes.
    Round corners join the offset with arcs, which is how a window gets
    its corner radius."""
    from OCP.BRep import BRep_Tool
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace
    from OCP.BRepOffsetAPI import BRepOffsetAPI_MakeOffset
    from OCP.GeomAbs import GeomAbs_Arc, GeomAbs_Intersection
    from OCP.TopAbs import TopAbs_WIRE
    from OCP.TopoDS import TopoDS
    if abs(distance) < 1e-9:
        return face
    maker = BRepOffsetAPI_MakeOffset(
        TopoDS.Face_s(face),
        GeomAbs_Arc if round_corners else GeomAbs_Intersection)
    try:
        maker.Perform(float(distance))
    except Exception:  # noqa: BLE001
        return None
    if not maker.IsDone():
        return None
    wires = list(kernel.explore(maker.Shape(), TopAbs_WIRE))
    if not wires:
        return None
    surface = BRep_Tool.Surface_s(TopoDS.Face_s(face))

    def area(w):
        made = BRepBuilderAPI_MakeFace(surface, TopoDS.Wire_s(w), True)
        return abs(kernel.face_area(made.Face())) if made.IsDone() else 0.0
    wires.sort(key=area, reverse=True)
    if area(wires[0]) < 1e-9:
        return None
    made = BRepBuilderAPI_MakeFace(surface, TopoDS.Wire_s(wires[0]), True)
    for hole in wires[1:]:
        made.Add(TopoDS.Wire_s(hole))
    if not made.IsDone():
        return None
    return kernel._fixed_face(made.Face())


def _faces_op(a, b, op: str) -> list:
    """Flat faces combined: "common" or "cut"; the faces that result."""
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Common, BRepAlgoAPI_Cut
    maker = (BRepAlgoAPI_Common if op == "common" else BRepAlgoAPI_Cut)(a, b)
    maker.Build()
    if not maker.IsDone():
        return []
    return [f for f in kernel.faces(maker.Shape())
            if abs(kernel.face_area(f)) > 1e-6]


def _rounded(face, radius: float):
    """A face with its convex corners rounded: shrunk then grown back
    with arcs."""
    if radius <= 1e-6:
        return face
    small = _offset(face, -radius)
    if small is None:
        return None
    return _offset(small, radius, round_corners=True)


def _picked_face(ctx: BuildContext, refs: RefSet, what: str):
    body = ctx.require_shape(what)
    found, _lost = refs.resolve_all(body)
    if not found:
        raise FeatureError("%s: pick a flat face" % what)
    frame = _face_frame(found[0])
    if frame is None:
        raise FeatureError("%s: the face must be flat" % what)
    return found[0], frame


def _outline_points(face) -> np.ndarray:
    """The corners of a flat face, and points along its curved edges close
    enough together to say how far it reaches."""
    from OCP.BRepAdaptor import BRepAdaptor_Curve
    from OCP.GeomAbs import GeomAbs_Line
    from OCP.TopoDS import TopoDS
    pts = [kernel.vertex_point(v) for v in kernel.vertices(face)]
    for e in kernel.edges(face):
        c = BRepAdaptor_Curve(TopoDS.Edge_s(e))
        if c.GetType() == GeomAbs_Line:
            continue
        for t in np.linspace(c.FirstParameter(), c.LastParameter(), 181):
            p = c.Value(float(t))
            pts.append((p.X(), p.Y(), p.Z()))
    return np.array(pts or [kernel.shape_centre(face)], float)


def _along(face, direction, distance: float):
    return kernel.extrude(face, tuple(float(c) for c in direction),
                          float(distance))


# -- split for the bed ------------------------------------------------------


@dataclass
class BedSplitFeature(Feature):
    """A part too big for the printer cut into pieces that fit, with holes
    for alignment pins at every cut, and the pins themselves as bodies of
    their own to print alongside.  Pieces are cut evenly along whichever
    way the part overflows the bed."""

    type_name: str = "bed_split"
    icon: str = "split"
    name: str = "Split for Bed"
    printer: str = "Bambu A1"
    up: str = "+Z"
    connector: str = "pins"          # pins / none
    pin_diameter: str = "4"
    pin_depth: str = "6"
    clearance: str = "0.15"

    def build(self, ctx: BuildContext) -> None:
        from . import printing
        ctx.require_shape(self.name)
        try:
            p = printing.printer(self.printer)
            upv = printing.up_vector(self.up)
        except (KeyError, ValueError) as exc:
            raise FeatureError("%s: %s" % (self.name, exc))
        wanted = set(self.solids)
        targets = [b for b in ctx.live if not wanted or b.name in wanted]
        d = ctx.evaluate(self.pin_diameter, "%s pin diameter" % self.name)
        depth = ctx.evaluate(self.pin_depth, "%s pin depth" % self.name)
        c = ctx.evaluate(self.clearance, "%s clearance" % self.name)
        if self.connector == "pins" and (d <= 0 or depth <= 0):
            raise FeatureError("%s: pins need a diameter and a depth"
                               % self.name)
        k_up = int(np.argmax(np.abs(upv)))
        limit = [min(p.bed[0], p.bed[1]) - 2 * printing.BED_MARGIN] * 3
        limit[k_up] = p.bed[2]
        made = 0
        pin_number = 0
        for body in list(targets):
            box = kernel.bounding_box(body.shape)
            lo, hi = np.array(box[:3]), np.array(box[3:])
            planes = []
            for k in range(3):
                n = int(math.ceil((hi[k] - lo[k]) / (limit[k] * 0.98)))
                normal = [0.0, 0.0, 0.0]
                normal[k] = 1.0
                for i in range(1, n):
                    origin = list((lo + hi) / 2.0)
                    origin[k] = lo[k] + (hi[k] - lo[k]) * i / n
                    planes.append((tuple(origin), tuple(normal)))
            if not planes:
                continue
            shape = body.shape
            pins = []
            if self.connector == "pins":
                holes = []
                bare = 0
                for origin, normal in planes:
                    spots = self._pin_spots(shape, origin, normal,
                                            d / 2.0 + 2.0)
                    bare += not spots
                    for centre in spots:
                        start = tuple(centre[i] - normal[i] * depth
                                      for i in range(3))
                        holes.append(kernel.cylinder((d + c) / 2.0,
                                                     2 * depth, start,
                                                     normal))
                        pin_len = 2 * depth - 2 * max(c, 0.2)
                        pin_start = tuple(centre[i] - normal[i] * pin_len / 2
                                          for i in range(3))
                        pins.append(kernel.cylinder(d / 2.0, pin_len,
                                                    pin_start, normal))
                if bare:
                    ctx.log.append(
                        "%s: no pins at %s of %s: a %g mm pin needs the part "
                        "more than %g mm thick there" % (
                            self.name, "%d of the %d cuts" % (
                                bare, len(planes)) if len(planes) > 1
                            else "the cut", body.name, d, d + 4.0))
                for hole in holes:
                    shape = kernel.boolean(shape, hole, "cut")
            pieces = [shape]
            for origin, normal in planes:
                nxt = []
                for piece in pieces:
                    nxt += kernel.split_solid(piece, origin, normal) or \
                        [piece]
                pieces = nxt
            body.shape = pieces[0]
            for piece in pieces[1:]:
                ctx.bodies.append(Body(ctx.next_name(), piece))
            taken = {b.name for b in ctx.bodies}
            for pin in pins:
                pin_number += 1
                while "Pin%d" % pin_number in taken:
                    pin_number += 1
                ctx.bodies.append(Body("Pin%d" % pin_number, pin))
            made += 1
        if not made:
            raise FeatureError("%s: it already fits the %s" % (self.name,
                                                               p.name))

    @staticmethod
    def _pin_spots(shape, origin, normal, inset: float):
        """Where pins go across one cut: in each region of the cut, the
        two points of it furthest apart once it is shrunk by ``inset``."""
        from OCP.BRepAlgoAPI import BRepAlgoAPI_Common
        slab = kernel.box(1, 1, 1)  # replaced below
        big = 1e4
        k = int(np.argmax(np.abs(normal)))
        lo = [-big, -big, -big]
        size = [2 * big, 2 * big, 2 * big]
        lo[k] = origin[k] - 0.005
        size[k] = 0.01
        slab = kernel.box(size[0], size[1], size[2], tuple(lo))
        common = BRepAlgoAPI_Common(shape, slab)
        common.Build()
        spots = []
        for face in kernel.faces(common.Shape()):
            fn = kernel.face_normal(face)
            if fn is None or abs(fn[k]) < 0.99 or fn[k] > 0:
                continue
            small = _offset(face, -inset)
            if small is None:
                continue
            pts = [np.array(kernel.vertex_point(v))
                   for v in kernel.vertices(small)]
            if len(pts) < 2:
                spots.append(np.array(kernel.shape_centre(small)))
                continue
            best, pair = -1.0, None
            for i in range(len(pts)):
                for j in range(i + 1, len(pts)):
                    dist = float(np.linalg.norm(pts[i] - pts[j]))
                    if dist > best:
                        best, pair = dist, (pts[i], pts[j])
            spots += list(pair) if best > 2 * inset else \
                [np.array(kernel.shape_centre(small))]
        out = []
        for s in spots:
            s = s.copy()
            s[k] = origin[k]
            out.append(tuple(float(v) for v in s))
        return out

    def summary(self) -> str:
        return "%s: to fit the %s%s" % (
            self.name, self.printer, ", with pins"
            if self.connector == "pins" else "")

    def field_dict(self) -> Dict[str, Any]:
        return {"printer": self.printer, "up": self.up,
                "connector": self.connector,
                "pin_diameter": self.pin_diameter,
                "pin_depth": self.pin_depth, "clearance": self.clearance,
                "solids": list(self.solids)}

    def load_fields(self, data: Dict[str, Any]) -> None:
        self.printer = str(data.get("printer", "Bambu A1"))
        self.up = str(data.get("up", "+Z"))
        self.connector = "none" if data.get("connector") == "none" \
            else "pins"
        self.pin_diameter = str(data.get("pin_diameter", "4"))
        self.pin_depth = str(data.get("pin_depth", "6"))
        self.clearance = str(data.get("clearance", "0.15"))
        self.solids = [str(n) for n in (data.get("solids") or []) if n]


# -- lightening windows -------------------------------------------------------


@dataclass
class LighteningFeature(Feature):
    """Windows cut through a plate to take the weight out: a grid of
    square or triangular windows inside a margin round the edge and every
    hole, leaving webs of at least ``web`` between them.  A web under two
    printed lines is refused, as it would not print as a wall."""

    type_name: str = "lightening"
    icon: str = "hole"
    name: str = "Lightening"
    refs: RefSet = field(default_factory=lambda: RefSet())
    pattern: str = "square"          # square / triangle / hex
    cell: str = "20"
    web: str = "3"
    margin: str = "4"
    corner: str = "2"
    depth: str = "0"                 # 0: through

    def build(self, ctx: BuildContext) -> None:
        face, (o, x, y, n) = _picked_face(ctx, self.refs, self.name)
        cell = ctx.evaluate(self.cell, "%s cell" % self.name)
        web = ctx.evaluate(self.web, "%s web" % self.name)
        margin = ctx.evaluate(self.margin, "%s margin" % self.name)
        corner = max(0.0, ctx.evaluate(self.corner, "%s corner" % self.name))
        depth = ctx.evaluate(self.depth, "%s depth" % self.name)
        if web < MIN_WALL or margin < MIN_WALL:
            raise FeatureError("%s: webs and margins under %.1f mm (two "
                               "lines) do not print" % (self.name, MIN_WALL))
        if cell <= 2 * corner or cell <= 0:
            raise FeatureError("%s: the cell is too small" % self.name)
        region = _offset(face, -margin)
        if region is None:
            raise FeatureError("%s: the margin leaves nothing" % self.name)
        # the face's extent in its own frame
        pts = np.array([kernel.vertex_point(v) for v in
                        kernel.vertices(face)])
        u = (pts - o) @ x
        v = (pts - o) @ y
        windows = []
        pitch = cell + web
        if self.pattern == "hex":
            # a honeycomb: hexagons ``cell`` across the flats, ``web``
            # between neighbours, rows offset by half a pitch; with a depth
            # a lattice region, through a lighter plate
            r = cell / math.sqrt(3)             # centre to corner
            dx = cell + web
            dy = dx * math.sqrt(3) / 2.0
            cols = int((u.max() - u.min()) / dx) + 3
            rows = int((v.max() - v.min()) / dy) + 3
            u0 = (u.max() + u.min()) / 2 - (cols - 1) * dx / 2
            v0 = (v.max() + v.min()) / 2 - (rows - 1) * dy / 2
            for j in range(rows):
                for i in range(cols):
                    cu = u0 + i * dx + (dx / 2.0 if j % 2 else 0.0)
                    cv = v0 + j * dy
                    windows.append([
                        (cu + r * math.cos(math.radians(30 + 60 * k)),
                         cv + r * math.sin(math.radians(30 + 60 * k)))
                        for k in range(6)])
        elif self.pattern == "triangle":
            h = cell * math.sqrt(3) / 2.0
            rows = int((v.max() - v.min()) / (h + web)) + 2
            cols = int((u.max() - u.min()) / (cell / 2.0 + web)) + 3
            for j in range(rows):
                for i in range(cols):
                    up = (i + j) % 2 == 0
                    cu = u.min() + i * (cell / 2.0 + web * 0.58)
                    cv = v.min() + j * (h + web)
                    tri = [(cu - cell / 2, cv), (cu + cell / 2, cv),
                           (cu, cv + h)] if up else \
                        [(cu - cell / 2, cv + h), (cu + cell / 2, cv + h),
                         (cu, cv)]
                    windows.append(tri)
        else:
            cols = int((u.max() - u.min()) / pitch) + 2
            rows = int((v.max() - v.min()) / pitch) + 2
            # centred on the face so the margins come out even
            u0 = (u.max() + u.min()) / 2 - (cols * pitch - web) / 2
            v0 = (v.max() + v.min()) / 2 - (rows * pitch - web) / 2
            for j in range(rows):
                for i in range(cols):
                    a, b = u0 + i * pitch, v0 + j * pitch
                    windows.append([(a, b), (a + cell, b), (a + cell, b + cell),
                                    (a, b + cell)])
        tools = []
        least = 0.15 * cell * cell
        # through: as deep as the part goes below the face and a hair, not
        # the whole body's diagonal, which the preview drew as tall pillars
        b = kernel.bounding_box(ctx.shape)
        corners = np.array([(b[i], b[j + 1], b[k + 2]) for i in (0, 3)
                            for j in (0, 3) for k in (0, 3)])
        below = float(((o - corners) @ n).max())
        through = max(0.5, below) + 1.0
        for poly in windows:
            square = _polygon_face([o + x * a + y * b for a, b in poly])
            for piece in _faces_op(square, region, "common"):
                if abs(kernel.face_area(piece)) < least:
                    continue
                piece = _rounded(piece, corner)
                if piece is None:
                    continue        # a sliver the corners swallow
                if depth > 0:
                    tools.append(_along(piece, -n, depth))
                else:
                    tools.append(_along(kernel.translate(
                        piece, tuple(n * 0.5)), -n, through))
        if not tools:
            raise FeatureError("%s: no window fits inside the margins; "
                               "make the cell smaller" % self.name)
        tool = tools[0] if len(tools) == 1 else kernel.compound(tools)
        ctx.apply(tool, "cut", self.id, targets=self.solids)

    def summary(self) -> str:
        return "%s: %s windows of %s, webs %s" % (
            self.name, self.pattern, self.cell, self.web)

    def field_dict(self) -> Dict[str, Any]:
        return {"refs": self.refs.to_list(), "pattern": self.pattern,
                "cell": self.cell, "web": self.web, "margin": self.margin,
                "corner": self.corner, "depth": self.depth}

    def load_fields(self, data: Dict[str, Any]) -> None:
        self.refs = RefSet.from_list(data.get("refs", []))
        self.pattern = str(data.get("pattern", "square"))
        if self.pattern not in ("square", "triangle", "hex"):
            self.pattern = "square"
        for key, default in (("cell", "20"), ("web", "3"), ("margin", "4"),
                             ("corner", "2"), ("depth", "0")):
            setattr(self, key, str(data.get(key, default)))


# -- plastic part features ------------------------------------------------------


def _sketch_points(ctx: BuildContext, sketch_id: int, what: str,
                   only=None):
    """A sketch's points as 3D points; ``only`` (point ids picked in the
    view) narrows it to those."""
    sketch = ctx.sketches.get(sketch_id)
    if sketch is None:
        raise FeatureError("%s: its sketch is missing or suppressed" % what)
    if only:
        pids = [int(p) for p in only if int(p) in sketch.points]
        if not pids:
            raise FeatureError("%s: the points picked are gone from the "
                               "sketch" % what)
    else:
        pids = [pid for pid, kind in hole_centres(sketch).items()
                if kind != "arc"]
    if not pids:
        raise FeatureError("%s: place points or circles in the sketch"
                           % what)
    plane = sketch.plane
    return sketch, plane, [np.array(plane.to_3d(sketch.points[p].x,
                                                 sketch.points[p].y))
                           for p in pids]


def _plane_axes(plane, flip: bool):
    n = np.array(plane.normal) * (-1.0 if flip else 1.0)
    x = np.array(plane.xdir)
    y = np.cross(n, x)
    return x, y, n


@dataclass
class BossFeature(Feature):
    """Screw bosses at a sketch's points: a post of ``outer`` diameter and
    ``height`` up from the sketch, a hole down it, and gussets round it
    that take the screw's load into the wall below."""

    type_name: str = "boss"
    icon: str = "extrude"
    name: str = "Boss"
    sketch_id: int = 0
    point_ids: List[int] = field(default_factory=list)
    outer: str = "8"
    hole: str = "2.6"
    height: str = "10"
    hole_depth: str = "0"           # 0: the whole height
    ribs: int = 4
    rib_thickness: str = "1.6"
    rib_length: str = "4"
    flip: bool = False

    def depends_on(self) -> List[int]:
        return [self.sketch_id]

    def build(self, ctx: BuildContext) -> None:
        _s, plane, points = _sketch_points(ctx, self.sketch_id, self.name,
                                         self.point_ids)
        x, y, n = _plane_axes(plane, self.flip)
        outer = ctx.evaluate(self.outer, "%s outer" % self.name)
        hole = ctx.evaluate(self.hole, "%s hole" % self.name)
        height = ctx.evaluate(self.height, "%s height" % self.name)
        deep = ctx.evaluate(self.hole_depth, "%s hole depth" % self.name)
        t = ctx.evaluate(self.rib_thickness, "%s rib" % self.name)
        reach = ctx.evaluate(self.rib_length, "%s rib length" % self.name)
        if outer <= hole + 2 * MIN_WALL:
            raise FeatureError("%s: the wall round the hole is under %.1f "
                               "mm" % (self.name, MIN_WALL))
        if height <= 0:
            raise FeatureError("%s: the height must be more than 0"
                               % self.name)
        posts, bores = [], []
        r = outer / 2.0
        for p in points:
            post = kernel.cylinder(r, height, tuple(p), tuple(n))
            for k in range(max(0, int(self.ribs))):
                a = 2 * math.pi * k / self.ribs
                radial = x * math.cos(a) + y * math.sin(a)
                side = np.cross(n, radial)
                base = p - side * t / 2
                tri = [base + radial * (r - 0.2), base + radial * (r + reach),
                       base + radial * (r - 0.2) + n * height * 0.75]
                post = kernel.boolean(post, _along(_polygon_face(tri), side,
                                                   t), "join")
            posts.append(post)
            if hole > 0:
                d = height if deep <= 0 else min(deep, height)
                top = p + n * height
                bores.append(kernel.cylinder(hole / 2.0, d + 0.01,
                                             tuple(top + n * 0.01),
                                             tuple(-n)))
        tool = posts[0] if len(posts) == 1 else kernel.compound(posts)
        ctx.apply(tool, JOIN, self.id, targets=self.solids)
        if bores:
            cut = bores[0] if len(bores) == 1 else kernel.compound(bores)
            ctx.apply(cut, "cut", self.id, targets=self.solids)

    def summary(self) -> str:
        return "%s: %s dia x %s, hole %s" % (self.name, self.outer,
                                             self.height, self.hole)

    def field_dict(self) -> Dict[str, Any]:
        return {"sketch_id": self.sketch_id, "outer": self.outer,
                "hole": self.hole, "height": self.height,
                "hole_depth": self.hole_depth, "ribs": self.ribs,
                "rib_thickness": self.rib_thickness,
                "rib_length": self.rib_length, "flip": self.flip}

    def load_fields(self, data: Dict[str, Any]) -> None:
        self.sketch_id = int(data.get("sketch_id", 0))
        for key, default in (("outer", "8"), ("hole", "2.6"),
                             ("height", "10"), ("hole_depth", "0"),
                             ("rib_thickness", "1.6"), ("rib_length", "4")):
            setattr(self, key, str(data.get(key, default)))
        self.ribs = int(data.get("ribs", 4) or 0)
        self.flip = bool(data.get("flip", False))


@dataclass
class SnapFitFeature(Feature):
    """Cantilever snap hooks at a sketch's points: a beam ``length`` up
    from the sketch, ``thickness`` thick and ``width`` wide, with a hook
    of ``hook`` at its tip: a flat catch underneath and a lead-in slope
    on top.  ``angle`` turns the hook round in the sketch (0: it catches
    toward the sketch's X)."""

    type_name: str = "snap_fit"
    icon: str = "extrude"
    name: str = "Snap Fit"
    sketch_id: int = 0
    point_ids: List[int] = field(default_factory=list)
    length: str = "12"
    thickness: str = "1.6"
    width: str = "5"
    hook: str = "1"
    angle: str = "0"
    flip: bool = False
    # hook: a catch with a lead-in; nub: a tongue with a round nub that
    # clicks into a dimple, and lets go when pulled
    style: str = "hook"

    def depends_on(self) -> List[int]:
        return [self.sketch_id]

    def build(self, ctx: BuildContext) -> None:
        _s, plane, points = _sketch_points(ctx, self.sketch_id, self.name,
                                         self.point_ids)
        x0, y0, n = _plane_axes(plane, self.flip)
        length = ctx.evaluate(self.length, "%s length" % self.name)
        t = ctx.evaluate(self.thickness, "%s thickness" % self.name)
        w = ctx.evaluate(self.width, "%s width" % self.name)
        hook = ctx.evaluate(self.hook, "%s hook" % self.name)
        a = math.radians(ctx.evaluate(self.angle, "%s angle" % self.name))
        if t < MIN_WALL or w < MIN_WALL:
            raise FeatureError("%s: thinner than %.1f mm does not print"
                               % (self.name, MIN_WALL))
        catch = 2.0 * hook          # how tall the hook's head is
        if length <= catch + t or hook <= 0:
            raise FeatureError("%s: the beam is too short for its hook"
                               % self.name)
        x = x0 * math.cos(a) + y0 * math.sin(a)
        y = np.cross(n, x)
        tools = []
        for p in points:
            base = p - x * t / 2.0 - y * w / 2.0
            if self.style == "nub":
                face = _polygon_face([base + x * u + n * v for u, v in
                                      ((0.0, 0.0), (t, 0.0), (t, length),
                                       (0.0, length))])
                tools.append(_along(face, y, w))
                # the nub: a ball standing ``hook`` proud of the tongue
                radius = max(hook * 1.6, MIN_WALL)
                centre = p + x * (t / 2.0 + hook - radius) \
                    + n * (length - radius - 0.5)
                tools.append(kernel.sphere(radius, tuple(centre)))
                continue
            prof = [(0.0, 0.0), (t, 0.0), (t, length - catch),
                    (t + hook, length - catch), (t, length), (0.0, length)]
            face = _polygon_face([base + x * u + n * v for u, v in prof])
            tools.append(_along(face, y, w))
        tool = tools[0] if len(tools) == 1 else kernel.compound(tools)
        ctx.apply(tool, JOIN, self.id, targets=self.solids)

    def summary(self) -> str:
        return "%s: %s long, %s hook" % (self.name, self.length, self.hook)

    def field_dict(self) -> Dict[str, Any]:
        return {"sketch_id": self.sketch_id, "length": self.length,
                "thickness": self.thickness, "width": self.width,
                "hook": self.hook, "angle": self.angle, "flip": self.flip,
                "style": self.style}

    def load_fields(self, data: Dict[str, Any]) -> None:
        self.sketch_id = int(data.get("sketch_id", 0))
        for key, default in (("length", "12"), ("thickness", "1.6"),
                             ("width", "5"), ("hook", "1"), ("angle", "0")):
            setattr(self, key, str(data.get(key, default)))
        self.flip = bool(data.get("flip", False))
        self.style = "nub" if data.get("style") == "nub" else "hook"


@dataclass
class GrillFeature(Feature):
    """Vent slots through a region of a sketch: slots ``slot`` wide with
    ``web`` between, inside a ``margin``, at ``angle``, ends rounded.
    Pattern "staggered" offsets every other row: through a thin plate that
    is a living hinge, a flat part that bends."""

    type_name: str = "grill"
    icon: str = "pattern"
    name: str = "Grill"
    sketch_id: int = 0
    profiles: ProfileSelection = field(
        default_factory=lambda: ProfileSelection())
    slot: str = "3"
    web: str = "2"
    margin: str = "3"
    angle: str = "0"
    pattern: str = "slots"           # slots / staggered
    length: str = "20"               # a staggered slot's length

    def depends_on(self) -> List[int]:
        ids = self.profiles.sketch_ids()
        return ids or ([self.sketch_id] if self.sketch_id else [])

    def build(self, ctx: BuildContext) -> None:
        ctx.require_shape(self.name)
        profile, plane = resolve_profile(ctx, self.profiles, self.name,
                                         self.sketch_id)
        slot = ctx.evaluate(self.slot, "%s slot" % self.name)
        web = ctx.evaluate(self.web, "%s web" % self.name)
        margin = ctx.evaluate(self.margin, "%s margin" % self.name)
        a = math.radians(ctx.evaluate(self.angle, "%s angle" % self.name))
        run = ctx.evaluate(self.length, "%s length" % self.name)
        if web < MIN_WALL:
            raise FeatureError("%s: webs under %.1f mm do not print"
                               % (self.name, MIN_WALL))
        if slot <= 0:
            raise FeatureError("%s: the slot must be wider than 0"
                               % self.name)
        o = np.array(plane.origin)
        x0, y0, n = _plane_axes(plane, False)
        x = x0 * math.cos(a) + y0 * math.sin(a)
        y = np.cross(n, x)
        reach = 1e3
        tools = []
        for face in kernel.faces(profile):
            region = _offset(face, -margin)
            if region is None:
                continue
            # as far as its outline goes, arcs and all: a circle has one
            # corner, and no height between them
            pts = _outline_points(face)
            u = (pts - o) @ x
            v = (pts - o) @ y
            pitch = slot + web
            rows = int((v.max() - v.min()) / pitch) + 2
            for j in range(rows):
                b = v.min() + j * pitch
                if self.pattern == "staggered":
                    step = run + web
                    shift = (step / 2.0) if j % 2 else 0.0
                    cols = int((u.max() - u.min()) / step) + 3
                    spans = [(u.min() - step + shift + i * step,
                              u.min() - step + shift + i * step + run)
                             for i in range(cols)]
                else:
                    spans = [(u.min() - 1, u.max() + 1)]
                for a0, a1 in spans:
                    rect = _polygon_face([o + x * a0 + y * b,
                                          o + x * a1 + y * b,
                                          o + x * a1 + y * (b + slot),
                                          o + x * a0 + y * (b + slot)])
                    for piece in _faces_op(rect, region, "common"):
                        if abs(kernel.face_area(piece)) < slot * slot * 0.5:
                            continue
                        piece = _rounded(piece, slot / 2.0 - 1e-3)
                        if piece is None:
                            continue    # narrower than a slot: no slot
                        start = kernel.translate(piece, tuple(n * reach / 2))
                        tools.append(_along(start, -n, reach))
        if not tools:
            raise FeatureError("%s: no slot fits inside the margin"
                               % self.name)
        tool = tools[0] if len(tools) == 1 else kernel.compound(tools)
        ctx.apply(tool, "cut", self.id, targets=self.solids)

    def summary(self) -> str:
        what = "living hinge" if self.pattern == "staggered" else "slots"
        return "%s: %s %s wide, webs %s" % (self.name, what, self.slot,
                                           self.web)

    def field_dict(self) -> Dict[str, Any]:
        return {"sketch_id": self.sketch_id,
                "profiles": self.profiles.to_list(), "slot": self.slot,
                "web": self.web, "margin": self.margin, "angle": self.angle,
                "pattern": self.pattern, "length": self.length}

    def load_fields(self, data: Dict[str, Any]) -> None:
        self.sketch_id = int(data.get("sketch_id", 0))
        self.profiles = ProfileSelection.from_list(data.get("profiles"))
        for key, default in (("slot", "3"), ("web", "2"), ("margin", "3"),
                             ("angle", "0"), ("length", "20")):
            setattr(self, key, str(data.get(key, default)))
        self.pattern = "staggered" if data.get("pattern") == "staggered" \
            else "slots"


@dataclass
class LipFeature(Feature):
    """Lip and groove where the two halves of a shelled case meet: pick
    the rim (the flat face round the open edge).  A lip raises the inner
    half of the wall by ``height``; a groove takes the inner half out of
    the other half's rim, ``clearance`` wider and deeper, so they locate
    and seal."""

    type_name: str = "lip"
    icon: str = "shell"
    name: str = "Lip"
    refs: RefSet = field(default_factory=lambda: RefSet())
    kind: str = "lip"                # lip / groove
    height: str = "1.5"
    clearance: str = "0.15"

    def build(self, ctx: BuildContext) -> None:
        from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace
        from OCP.BRepExtrema import BRepExtrema_DistShapeShape
        from OCP.BRepTools import BRepTools
        face, (o, x, y, n) = _picked_face(ctx, self.refs, self.name)
        h = ctx.evaluate(self.height, "%s height" % self.name)
        c = ctx.evaluate(self.clearance, "%s clearance" % self.name)
        outer_wire = BRepTools.OuterWire_s(face)
        wires = [w for w in kernel.explore(face, kernel.TopAbs_WIRE)
                 if not w.IsSame(outer_wire)]
        if not wires:
            raise FeatureError("%s: pick the rim of a shelled part (a flat "
                               "ring round its open edge)" % self.name)
        gap = BRepExtrema_DistShapeShape(outer_wire, wires[0])
        wall = gap.Value() if gap.IsDone() else 0.0
        if wall < 2 * MIN_WALL:
            raise FeatureError("%s: a wall of %.2f mm is too thin to share "
                               "with a lip" % (self.name, wall))
        from OCP.BRep import BRep_Tool
        from OCP.TopoDS import TopoDS
        surface = BRep_Tool.Surface_s(TopoDS.Face_s(face))
        filled = BRepBuilderAPI_MakeFace(surface, TopoDS.Wire_s(outer_wire),
                                         True).Face()
        if self.kind == "groove":
            inward = wall / 2.0 - c / 2.0
        else:
            inward = wall / 2.0 + c / 2.0
        shrunk = _offset(filled, -inward)
        if shrunk is None:
            raise FeatureError("%s: the rim is too narrow" % self.name)
        ring = _faces_op(shrunk, face, "common")
        if not ring:
            raise FeatureError("%s: no ring is left on the rim" % self.name)
        ring = ring[0] if len(ring) == 1 else kernel.compound(ring)
        if self.kind == "groove":
            start = kernel.translate(ring, tuple(n * 0.01))
            tool = _along(start, -n, h + c + 0.01)
            ctx.apply(tool, "cut", self.id, targets=self.solids)
        else:
            tool = _along(ring, n, h)
            ctx.apply(tool, JOIN, self.id, targets=self.solids)

    def summary(self) -> str:
        return "%s: %s %s high" % (self.name, self.kind, self.height)

    def field_dict(self) -> Dict[str, Any]:
        return {"refs": self.refs.to_list(), "kind": self.kind,
                "height": self.height, "clearance": self.clearance}

    def load_fields(self, data: Dict[str, Any]) -> None:
        self.refs = RefSet.from_list(data.get("refs", []))
        self.kind = "groove" if data.get("kind") == "groove" else "lip"
        self.height = str(data.get("height", "1.5"))
        self.clearance = str(data.get("clearance", "0.15"))


# -- print-in-place hinge -------------------------------------------------------


@dataclass
class HingeFeature(Feature):
    """A hinge that prints assembled: two leaves along the X axis from
    ``origin``, interleaved knuckles round a pin, the pin part of the
    odd knuckles and running free in the even ones with ``clearance``
    all round.  Printed flat, as it comes out, it turns."""

    type_name: str = "hinge"
    icon: str = "revolve"
    name: str = "Hinge"
    origin: Tuple[str, str, str] = ("0", "0", "0")
    length: str = "40"
    knuckles: int = 5
    diameter: str = "8"
    pin: str = "3.5"
    leaf: str = "15"
    thickness: str = "2.4"
    clearance: str = "0.4"

    def build(self, ctx: BuildContext) -> None:
        o = np.array([ctx.evaluate(v, "%s origin" % self.name)
                      for v in self.origin])
        L = ctx.evaluate(self.length, "%s length" % self.name)
        D = ctx.evaluate(self.diameter, "%s diameter" % self.name)
        pin = ctx.evaluate(self.pin, "%s pin" % self.name)
        leaf = ctx.evaluate(self.leaf, "%s leaf" % self.name)
        t = ctx.evaluate(self.thickness, "%s thickness" % self.name)
        c = ctx.evaluate(self.clearance, "%s clearance" % self.name)
        n = max(3, int(self.knuckles) | 1)          # odd, ends on A
        if pin + 2 * c + 2 * MIN_WALL > D:
            raise FeatureError("%s: the knuckle is too thin round the pin"
                               % self.name)
        if t < MIN_WALL or t > D:
            raise FeatureError("%s: the leaf thickness must be between "
                               "%.1f mm and the knuckle" % (self.name,
                                                            MIN_WALL))
        k = L / n
        r = D / 2.0
        ax = (1.0, 0.0, 0.0)
        a_parts, b_parts = [], []
        for i in range(n):
            x0 = i * k + (c / 2 if i else 0.0)
            x1 = (i + 1) * k - (c / 2 if i < n - 1 else 0.0)
            knuckle = kernel.cylinder(r, x1 - x0, tuple(o + [x0, 0, 0]), ax)
            if i % 2 == 0:
                a_parts.append(knuckle)
            else:
                bore = kernel.cylinder(pin / 2.0 + c, x1 - x0 + 0.02,
                                       tuple(o + [x0 - 0.01, 0, 0]), ax)
                b_parts.append(kernel.boolean(knuckle, bore, "cut"))
        # the pin, part of leaf A, through every knuckle
        a_parts.append(kernel.cylinder(pin / 2.0, L, tuple(o), ax))
        # the leaves, flat on the bed (z = origin - r), either side
        leaf_a = kernel.box(L, leaf, t, tuple(o + [0, -leaf - c, -r]))
        leaf_b = kernel.box(L, leaf, t, tuple(o + [0, c, -r]))
        # each leaf only meets its own knuckles: clear of the others
        for i in range(n):
            x0 = i * k - c / 2
            gap = kernel.cylinder(r + c, k + c, tuple(o + [x0, 0, 0]), ax)
            if i % 2 == 0:
                leaf_b = kernel.boolean(leaf_b, gap, "cut")
            else:
                leaf_a = kernel.boolean(leaf_a, gap, "cut")
        # and leaf B stays clear of the pin running past it
        leaf_b = kernel.boolean(leaf_b, kernel.cylinder(
            pin / 2.0 + c, L + 0.02, tuple(o + [-0.01, 0, 0]), ax), "cut")
        a = leaf_a
        for part in a_parts:
            a = kernel.boolean(a, part, "join")
        b = leaf_b
        for part in b_parts:
            b = kernel.boolean(b, part, "join")
        ctx.apply(a, "new", self.id, name=(self.name + " A"))
        ctx.apply(b, "new", self.id, name=(self.name + " B"))

    def summary(self) -> str:
        return "%s: %s long, %d knuckles, %s clearance" % (
            self.name, self.length, self.knuckles, self.clearance)

    def field_dict(self) -> Dict[str, Any]:
        return {"origin": list(self.origin), "length": self.length,
                "knuckles": self.knuckles, "diameter": self.diameter,
                "pin": self.pin, "leaf": self.leaf,
                "thickness": self.thickness, "clearance": self.clearance}

    def load_fields(self, data: Dict[str, Any]) -> None:
        self.origin = tuple(str(v) for v in data.get("origin",
                                                     ("0", "0", "0")))
        for key, default in (("length", "40"), ("diameter", "8"),
                             ("pin", "3.5"), ("leaf", "15"),
                             ("thickness", "2.4"), ("clearance", "0.4")):
            setattr(self, key, str(data.get(key, default)))
        self.knuckles = int(data.get("knuckles", 5) or 5)


PRINT_FEATURES = (BedSplitFeature, LighteningFeature, BossFeature,
                  SnapFitFeature, GrillFeature, LipFeature, HingeFeature)


# -- calibration coupons ------------------------------------------------------


@dataclass
class CouponFeature(Feature):
    """A calibration coupon for any fit: a strip of holes, or of pegs,
    from ``start`` to past the nominal size in ``step``s, each labelled
    with how far it is off nominal.  Print it, see which one fits, and
    that is the fit to give a hole or a pad.  A body of its own, set
    beside the part."""

    type_name: str = "coupon"
    icon: str = "hole"
    name: str = "Coupon"
    kind: str = "hole"               # hole / peg
    nominal: str = "5"
    start: str = "-0.2"
    step: str = "0.1"
    count: int = 7
    thickness: str = "3"
    origin: Tuple[str, str, str] = ("0", "-40", "0")

    def build(self, ctx: BuildContext) -> None:
        o = np.array([ctx.evaluate(v, "%s origin" % self.name)
                      for v in self.origin])
        d = ctx.evaluate(self.nominal, "%s nominal" % self.name)
        start = ctx.evaluate(self.start, "%s start" % self.name)
        step = ctx.evaluate(self.step, "%s step" % self.name)
        t = ctx.evaluate(self.thickness, "%s thickness" % self.name)
        n = max(2, min(20, int(self.count)))
        if d + start <= 0:
            raise FeatureError("%s: the smallest size is 0 or less"
                               % self.name)
        if t < MIN_WALL:
            raise FeatureError("%s: too thin to print" % self.name)
        biggest = d + start + step * (n - 1)
        pitch = biggest + 4.0
        text_h = 3.0
        width = pitch * n + 2.0
        depth = biggest + 4.0 + text_h + 2.0
        plate = kernel.box(width, depth, t, tuple(o))
        cut, add = [], []
        for i in range(n):
            size = d + start + step * i
            cx = o[0] + 1.0 + pitch * (i + 0.5)
            cy = o[1] + text_h + 3.0 + biggest / 2.0
            if self.kind == "peg":
                add.append(kernel.cylinder(size / 2.0, max(5.0, size),
                                           (cx, cy, o[2] + t)))
            else:
                cut.append(kernel.cylinder(size / 2.0, t + 2.0,
                                           (cx, cy, o[2] - 1.0)))
            label = self._label(start + step * i, cx, o[1] + 1.5,
                                o[2] + t, text_h, pitch - 1.0)
            if label is not None:
                cut.append(label)
        body = plate
        for tool in add:
            body = kernel.boolean(body, tool, "join")
        for tool in cut:
            body = kernel.boolean(body, tool, "cut")
        ctx.apply(body, "new", self.id, name=self.name)

    @staticmethod
    def _label(offset: float, cx: float, y: float, top: float,
               height: float, room: float):
        """The offset engraved 0.4 deep: "-0.1", "0", "+0.2"."""
        text = "0" if abs(offset) < 1e-9 else ("%+.2f" % offset).rstrip(
            "0").rstrip(".")
        try:
            outline = kernel._text_outline(text, "Arial", height / 0.7,
                                           True, False)
        except Exception:  # noqa: BLE001
            return None
        if outline is None:
            return None
        b = kernel.bounding_box(outline)
        w = b[3] - b[0]
        scale = min(1.0, room / max(w, 1e-6))
        if scale < 1.0:
            outline = kernel.scale(outline, scale)
            b = kernel.bounding_box(outline)
            w = b[3] - b[0]
        placed = kernel.translate(outline, (cx - b[0] - w / 2.0, y - b[1],
                                            top - 0.4))
        return kernel.extrude(placed, (0, 0, 1), 1.0)

    def summary(self) -> str:
        return "%s: %ss of %s, %s in steps of %s" % (
            self.name, self.kind, self.nominal, self.start, self.step)

    def field_dict(self) -> Dict[str, Any]:
        return {"kind": self.kind, "nominal": self.nominal,
                "start": self.start, "step": self.step, "count": self.count,
                "thickness": self.thickness, "origin": list(self.origin)}

    def load_fields(self, data: Dict[str, Any]) -> None:
        self.kind = "peg" if data.get("kind") == "peg" else "hole"
        for key, default in (("nominal", "5"), ("start", "-0.2"),
                             ("step", "0.1"), ("thickness", "3")):
            setattr(self, key, str(data.get(key, default)))
        self.count = int(data.get("count", 7) or 7)
        self.origin = tuple(str(v) for v in data.get(
            "origin", ("0", "-40", "0")))


PRINT_FEATURES = PRINT_FEATURES + (CouponFeature,)

import sys as _sys  # noqa: E402
_joints = _sys.modules.get(__package__ + ".printjoints")
if _joints is None or hasattr(_joints, "JOINT_FEATURES"):
    from .printjoints import JOINT_FEATURES  # noqa: E402
    PRINT_FEATURES = PRINT_FEATURES + tuple(
        f for f in JOINT_FEATURES if f not in PRINT_FEATURES)
# else printjoints was imported first and registers itself at its end

import sys as _sys  # noqa: E402
_loading = _sys.modules.get(__package__ + ".punches")
if _loading is None or hasattr(_loading, "PunchFeature"):
    from .punches import PunchFeature  # noqa: E402
    if PunchFeature not in PRINT_FEATURES:
        PRINT_FEATURES = PRINT_FEATURES + (PunchFeature,)
# else punches was imported first, and is loading us: it registers
# itself when it is done (see the end of punches.py)


_cells = _sys.modules.get(__package__ + ".facepattern")
if _cells is None or hasattr(_cells, "FacePatternFeature"):
    from .facepattern import FacePatternFeature  # noqa: E402
    if FacePatternFeature not in PRINT_FEATURES:
        PRINT_FEATURES = PRINT_FEATURES + (FacePatternFeature,)
# else facepattern was imported first, and registers itself at its end


def _register() -> None:
    """Every print feature known as a feature type, this module imported
    first or not (features.py skips it while this one is still loading)."""
    from . import features
    for cls in PRINT_FEATURES:
        features.FEATURE_TYPES.setdefault(cls.type_name, cls)


_register()
