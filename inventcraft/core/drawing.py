"""The drawing document: sheets, views and annotations.

A drawing never holds geometry of its own.  It references parts and
assemblies by path and generates lines from them, so changing a model
changes every drawing of it.  What it *does* hold is the result of that
generation, cached, so a drawing opens and prints without loading a single
model - and a hash of each referenced file, so it knows when the cache has
gone stale and says so rather than quietly printing yesterday's part.

The shape of the file:

    header      format version, units, standard
    properties  title, author, revision, and whatever else is wanted
    styles      how lines, text and dimensions look
    resources   borders, title blocks and sheet formats, defined once
    sheets[]    each with a border, a title block, views and annotations

Resources are defined once and placed on many sheets: edit the definition
and every sheet using it follows.  That is the whole reason they are not
just fields on the sheet.
"""

from __future__ import annotations

import copy
import hashlib
import json
import math
import os
import re
import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence, Tuple

from . import bom, drawunits, fileformat, hlr, prefs, titleblocks, unsaved
from .drawingstates import PRIMARY as PRIMARY_STATE
from .drawingstates import DrawingStates
from .rules import RuleSet
from .fileformat import ComponentRef
from .naming import ShapeRef
from .params import ParameterTable
from .titleblocks import MODERN

FORMAT_VERSION = 1

# --------------------------------------------------------------- sheet sizes

# width x height in millimetres, the long side first: a sheet is landscape
# unless it is asked to be otherwise.
SHEET_SIZES: Dict[str, Tuple[float, float]] = {
    "A0": (1189.0, 841.0),
    "A1": (841.0, 594.0),
    "A2": (594.0, 420.0),
    "A3": (420.0, 297.0),
    "A4": (297.0, 210.0),
    "Letter": (279.4, 215.9),
    "Legal": (355.6, 215.9),
    "Tabloid": (431.8, 279.4),
    "ANSI C": (558.8, 431.8),
    "ANSI D": (863.6, 558.8),
    "ANSI E": (1117.6, 863.6),
}
SHEET_ORDER = ("A4", "A3", "A2", "A1", "A0", "Letter", "Legal", "Tabloid",
               "ANSI C", "ANSI D", "ANSI E")

LANDSCAPE = "landscape"
PORTRAIT = "portrait"

FIRST_ANGLE = "first"
THIRD_ANGLE = "third"
STANDARDS = {"ISO": FIRST_ANGLE, "ANSI": THIRD_ANGLE}

# Scales offered in the view dialog.  Drawings are read at a glance, and a
# scale nobody recognises makes that harder, so these are the usual ones.
SCALES = (10.0, 5.0, 2.0, 1.0, 0.5, 0.2, 0.1, 0.05, 0.02, 0.01)


def scale_text(value: float) -> str:
    """A scale the way it is written on a drawing: 1:2, not 0.5."""
    if value <= 0:
        return "1:1"
    if abs(value - round(value)) < 1e-9 and value >= 1.0:
        return "%d:1" % round(value)
    inverse = 1.0 / value
    if abs(inverse - round(inverse)) < 1e-6:
        return "1:%d" % round(inverse)
    return "%.3g:1" % value


def fit_scale(available_w: float, available_h: float,
              model_w: float, model_h: float,
              fraction: float = 1.0) -> float:
    """The largest standard scale at which something this size still fits.

    Drawings are read at a glance and an odd scale makes that harder, so
    this picks from the scales people recognise rather than working out the
    exact ratio that would just fit.
    """
    if model_w <= 1e-9 or model_h <= 1e-9:
        return 1.0
    room_w = max(1e-6, available_w * fraction)
    room_h = max(1e-6, available_h * fraction)
    for scale in SCALES:
        if model_w * scale <= room_w and model_h * scale <= room_h:
            return scale
    return SCALES[-1]


# a view's label and scale sit under it, and want their own room
LABEL_ROOM = 11.0
VIEW_GAP = 16.0


def three_view_layout(frame: Sequence[float], span: Sequence[float],
                      reserve: Sequence[float] = (0.0, 0.0),
                      gap: float = VIEW_GAP) -> Dict[str, Any]:
    """Where to put a base view and its two projections, and at what scale.

    The classic arrangement: the base view top left, one projection under
    it and one beside it, with the isometric in the corner the other two
    leave empty.  ``span`` is the model's own size along x, y and z, and
    ``reserve`` is room that must be left clear at the bottom right - the
    title block, usually.

    Returned in sheet millimetres, as the centre of each view.
    """
    x0, y0, x1, y1 = [float(c) for c in frame[:4]]
    sx, sy, sz = [max(float(c), 1e-6) for c in span[:3]]
    room_w = (x1 - x0)
    room_h = (y1 - y0)

    # the block of three views, before scaling
    raw_w = sx + sy
    raw_h = sy + sz
    scale = fit_scale(room_w - gap - 6.0,
                      room_h - gap - LABEL_ROOM * 2 - 6.0,
                      raw_w, raw_h, fraction=0.92)

    width = sx * scale + gap + sy * scale
    height = sy * scale + gap + LABEL_ROOM + sz * scale

    # sit the block in the space the title block does not want
    left = x0 + max(6.0, (room_w - float(reserve[0]) - width) / 2.0)
    bottom = y0 + max(float(reserve[1]) + 6.0,
                      (room_h - height) / 2.0) + LABEL_ROOM

    base_cx = left + sx * scale / 2.0
    base_cy = bottom + sz * scale + gap + LABEL_ROOM + sy * scale / 2.0
    below_cy = bottom + sz * scale / 2.0
    side_cx = left + sx * scale + gap + sy * scale / 2.0

    # The isometric goes in the corner the orthographic views leave, and
    # that corner is only as wide as the side view.  At the main scale it
    # would spill across them, so it takes the next standard scale down -
    # which is what anyone laying this out by hand would do.
    iso_room = min(sy * scale, sz * scale + gap + sy * scale)
    iso_scale = fit_scale(sy * scale + gap, iso_room,
                          (sx + sy) * 0.72, (sy + sz) * 0.72, fraction=1.0)

    return {
        "scale": scale,
        "iso_scale": min(scale, max(iso_scale, SCALES[-1])),
        "base": (base_cx, base_cy),
        "below": (base_cx, below_cy),
        "side": (side_cx, base_cy),
        "iso": (side_cx, below_cy),
    }


def projected_spot(base: Sequence[float], size: Sequence[float],
                   point: Sequence[float]) -> Optional[Tuple[float, float]]:
    """Where a projected view goes for a cursor here, the way Inventor does.

    ``base`` is the parent view's centre and ``size`` how big it is on the
    sheet.  Level with it, off to one side, the cursor asks for a side
    view, put exactly level so it stays one; in line with it, above or
    below, a top or bottom view, put exactly in line; off a corner, an
    isometric, left where the cursor is.  Over the parent itself there is
    nothing to place.
    """
    bx, by = float(base[0]), float(base[1])
    beside = abs(point[0] - bx) > size[0] / 2.0
    above = abs(point[1] - by) > size[1] / 2.0
    if beside and above:
        return (float(point[0]), float(point[1]))
    if beside:
        return (float(point[0]), by)
    if above:
        return (bx, float(point[1]))
    return None


def parse_scale(text: str) -> Optional[float]:
    """A scale typed the way a drawing writes it, 1:2 or 2:1, or as 0.5."""
    text = str(text).strip().replace(" ", "")
    try:
        if ":" in text:
            left, right = text.split(":", 1)
            value = float(left) / float(right)
        else:
            value = float(text)
    except (ValueError, ZeroDivisionError):
        return None
    return value if value > 0 else None


def sheet_extent(size: str, orientation: str,
                 custom: Optional[Sequence[float]] = None
                 ) -> Tuple[float, float]:
    """The paper, in millimetres."""
    if size == "Custom" and custom and len(custom) >= 2:
        width, height = float(custom[0]), float(custom[1])
    else:
        width, height = SHEET_SIZES.get(size, SHEET_SIZES["A3"])
    if orientation == PORTRAIT:
        width, height = height, width
    return (width, height)


# ------------------------------------------------------------------ styles


@dataclass
class Style:
    """How one kind of line or text is drawn.  Widths are in millimetres."""

    name: str = "Default"
    line_width: float = 0.35
    text_height: float = 3.5
    arrow_size: float = 3.0
    colour: str = "#101010"
    # dimensions: a second unit in brackets after every length, "" for
    # none, and how many decimals it is given to
    second: str = ""
    second_places: int = 3
    # what lengths are written in, and whether as .500: the drawing's own,
    # put here by its sync_units and not kept with the style
    unit: str = "mm"
    bare: bool = False
    # how many places a length in inches has
    places: int = 3

    def to_dict(self) -> Dict[str, Any]:
        return {"name": self.name, "line_width": self.line_width,
                "text_height": self.text_height, "arrow_size": self.arrow_size,
                "colour": self.colour,
                **({"second": self.second,
                    "second_places": self.second_places}
                   if self.second else {}),
                **({"inch_places": self.places}
                   if self.places != 3 else {})}

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "Style":
        base = cls()
        return cls(name=str(d.get("name", base.name)),
                   line_width=float(d.get("line_width", base.line_width)),
                   text_height=float(d.get("text_height", base.text_height)),
                   arrow_size=float(d.get("arrow_size", base.arrow_size)),
                   colour=str(d.get("colour", base.colour)),
                   second=str(d.get("second", "") or ""),
                   second_places=int(d.get("second_places", 3)),
                   places=int(d.get("inch_places", 3)))


# what the sizes on a sheet are written in, unless somebody chose inches
SIZE_UNIT = "mm"
# the units a length can be given in again, in brackets
SECOND_UNITS = {"mm": 1.0, "in": 25.4, "ft": 304.8, "cm": 10.0, "m": 1000.0}


def default_styles() -> Dict[str, Style]:
    """The pen widths an ISO drawing is made of: ISO 128's 0.5 group,
    wide lines 0.5 for every edge that is seen, silhouettes of curved
    faces included, and thin lines 0.25 for hidden edges, tangent edges,
    centre lines, dimensions and hatching.  A drawing saved with its own
    styles keeps them."""
    return {
        "visible": Style("Visible", 0.5, 3.5, 3.0, "#101010"),
        "hidden": Style("Hidden", 0.25, 3.5, 3.0, "#404040"),
        "outline": Style("Outline", 0.5, 3.5, 3.0, "#101010"),
        "smooth": Style("Tangent", 0.25, 3.5, 3.0, "#606060"),
        "centre": Style("Centre", 0.25, 3.5, 3.0, "#8a2020"),
        "dimension": Style("Dimension", 0.25, 3.5, 2.5, "#101010"),
        "text": Style("Text", 0.25, 3.5, 3.0, "#101010"),
        "border": Style("Border", 0.7, 3.5, 3.0, "#101010"),
        "section": Style("Section", 0.5, 5.0, 4.0, "#101010"),
        "hatch": Style("Hatch", 0.25, 3.5, 3.0, "#101010"),
        "thread": Style("Thread", 0.25, 3.5, 3.0, "#101010"),
    }


# ------------------------------------------------------------------- hatching


@dataclass
class Hatch:
    """A fill pattern for the faces a section cut through.

    Angles are degrees anticlockwise from the paper's horizontal and spacing
    is paper millimetres, so a pattern looks the same however the view is
    scaled - which is the convention, because hatching says what a face is
    made of, not how big it is.
    """

    name: str = "Steel"
    angles: Tuple[float, ...] = (45.0,)
    spacing: float = 2.5
    solid: bool = False

    def to_dict(self) -> Dict[str, Any]:
        return {"name": self.name, "angles": list(self.angles),
                "spacing": self.spacing, "solid": self.solid}

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "Hatch":
        base = cls()
        return cls(name=str(d.get("name", base.name)),
                   angles=tuple(float(a) for a in
                                d.get("angles", base.angles)) or base.angles,
                   spacing=max(0.3, float(d.get("spacing", base.spacing))),
                   solid=bool(d.get("solid", base.solid)))


def hatch_patterns() -> Dict[str, Hatch]:
    """The material patterns ISO 128 part 50 actually asks for.

    Steel is the plain 45 degree run and is the default, because a drawing
    that does not say otherwise means metal.  The rest exist so a wooden
    tote and its steel bracket do not read as the same thing on one sheet.
    """
    return {
        "steel": Hatch("Steel", (45.0,), 2.5),
        "aluminium": Hatch("Aluminium", (45.0,), 1.4),
        "plastic": Hatch("Plastic", (45.0, 135.0), 3.0),
        "plywood": Hatch("Plywood", (45.0, 135.0), 2.0),
        "concrete": Hatch("Concrete", (45.0, 90.0, 135.0), 4.0),
        "glass": Hatch("Glass", (30.0, 150.0), 3.5),
        "solid": Hatch("Solid (thin part)", (), 1.0, solid=True),
        "none": Hatch("None", (), 1.0),
    }


def hatch_variant(pattern: "Hatch", group: int) -> "Hatch":
    """The pattern one body of a section is hatched with: the first as it
    is, the next turned square to it, then both again closer, so no two
    neighbours look alike (ISO 128-50)."""
    if group <= 0 or pattern.solid:
        return pattern
    turn = 90.0 if group % 2 else 0.0
    closer = 0.6 if (group // 2) % 2 else 1.0
    return Hatch(name=pattern.name,
                 angles=tuple((a + turn) % 180.0 for a in pattern.angles),
                 spacing=pattern.spacing * closer, solid=False)


def hatch_segments(lines, pattern: "Hatch"):
    """Where the hatch lines fall on a projection's cut faces, each body
    with its own variant of ``pattern``."""
    groups: Dict[int, List] = {}
    for line in lines:
        groups.setdefault(getattr(line, "group", 0), []).append(line.points)
    variant = _neighbour_colours(groups)
    out = []
    for group, loops in sorted(groups.items()):
        out += hatch_lines(loops, hatch_variant(pattern, variant[group]))
    return out


def _neighbour_colours(groups: Dict[int, List]) -> Dict[int, int]:
    """A variant for each body, none the same as a body it touches: by
    their boxes on the paper, greedily, biggest first."""
    boxes = {}
    for group, loops in groups.items():
        xs = [p[0] for loop in loops for p in loop]
        ys = [p[1] for loop in loops for p in loop]
        boxes[group] = (min(xs), min(ys), max(xs), max(ys)) if xs \
            else (0.0, 0.0, 0.0, 0.0)
    gap = 0.05

    def touch(a, b):
        return not (a[2] + gap < b[0] or b[2] + gap < a[0]
                    or a[3] + gap < b[1] or b[3] + gap < a[1])

    order = sorted(groups, key=lambda g: -((boxes[g][2] - boxes[g][0])
                                           * (boxes[g][3] - boxes[g][1])))
    out: Dict[int, int] = {}
    for group in order:
        taken = {out[other] for other in out
                 if touch(boxes[group], boxes[other])}
        out[group] = next(k for k in range(len(groups) + 1)
                          if k not in taken)
    return out


def hatch_lines(loops: Sequence[Sequence[Tuple[float, float]]],
                pattern: Hatch
                ) -> List[Tuple[Tuple[float, float], Tuple[float, float]]]:
    """Where a pattern's lines fall inside a set of closed loops.

    Worked out here rather than left to the painter so that the screen, the
    PDF and the DXF are filling the faces with the same lines, not with
    three approximations of the same idea.

    The loops arrive in the view's own millimetres, one per wire, and a face
    with a hole in it arrives as two.  Which is inside which is never asked:
    a hatch line crosses the boundary an even number of times, so the spans
    between alternate crossings are the inside, and a hole falls out of that
    for free.  The pattern is anchored on the view's origin, so editing the
    model does not shuffle the lines about.
    """
    if pattern.solid or not pattern.angles:
        return []
    edges: List[Tuple[Tuple[float, float], Tuple[float, float]]] = []
    for loop in loops:
        points = list(loop)
        if len(points) < 3:
            continue
        if points[0] != points[-1]:
            points.append(points[0])
        edges.extend(zip(points, points[1:]))
    if not edges:
        return []

    spacing = max(0.3, pattern.spacing)
    out: List[Tuple[Tuple[float, float], Tuple[float, float]]] = []
    for angle in pattern.angles:
        radians = math.radians(angle)
        dx, dy = math.cos(radians), math.sin(radians)
        nx, ny = -dy, dx
        across = [p[0] * nx + p[1] * ny for edge in edges for p in edge]
        low = math.floor(min(across) / spacing) + 1
        high = math.ceil(max(across) / spacing)
        if high - low > 4000:          # a pathological spacing; give up gently
            continue
        for step in range(int(low), int(high)):
            offset = step * spacing
            hits: List[float] = []
            for (ax, ay), (bx, by) in edges:
                sa = ax * nx + ay * ny - offset
                sb = bx * nx + by * ny - offset
                # half-open, so a vertex sitting exactly on the line counts
                # once rather than twice or not at all
                if (sa <= 0.0 < sb) or (sb <= 0.0 < sa):
                    t = sa / (sa - sb)
                    hits.append((ax + (bx - ax) * t) * dx
                                + (ay + (by - ay) * t) * dy)
            if len(hits) < 2:
                continue
            hits.sort()
            for i in range(0, len(hits) - 1, 2):
                start, end = hits[i], hits[i + 1]
                if end - start < 1e-6:
                    continue
                out.append(((nx * offset + dx * start,
                             ny * offset + dy * start),
                            (nx * offset + dx * end,
                             ny * offset + dy * end)))
    return out


HATCH_ORDER = ("steel", "aluminium", "plastic", "plywood", "concrete",
               "glass", "solid", "none")

# A model saying what it is made of should not need saying twice, so a
# section looks at the part's Material property before falling back.
MATERIAL_HATCH = {
    "steel": "steel", "stainless": "steel", "iron": "steel",
    "mild steel": "steel", "s235": "steel", "s355": "steel",
    "aluminium": "aluminium", "aluminum": "aluminium", "alu": "aluminium",
    "brass": "aluminium", "copper": "aluminium", "bronze": "aluminium",
    "abs": "plastic", "pla": "plastic", "petg": "plastic", "nylon": "plastic",
    "plastic": "plastic", "pom": "plastic", "acrylic": "glass",
    "plywood": "plywood", "birch plywood": "plywood", "wood": "plywood",
    "mdf": "plywood", "oak": "plywood", "pine": "plywood",
    "concrete": "concrete", "glass": "glass",
}


def hatch_for_material(material: str) -> str:
    """Which pattern a material name asks for, or "" if it says nothing."""
    text = (material or "").strip().lower()
    if not text:
        return ""
    if text in MATERIAL_HATCH:
        return MATERIAL_HATCH[text]
    for key, pattern in MATERIAL_HATCH.items():
        if key in text:
            return pattern
    return ""


# --------------------------------------------------------------- title block


STATIC = "static"
PROPERTY = "property"
PROMPTED = "prompted"

# Where {Model.*} comes from is the first base view on the sheet; everything
# else is the drawing, the sheet or the view asking the question.
PROPERTY_KEYS = (
    "Model.Name", "Model.PartNumber", "Model.Material", "Model.Mass",
    "Model.Volume", "Model.Area", "Model.Units",
    "Drawing.Title", "Drawing.Author", "Drawing.Revision", "Drawing.Date",
    "Drawing.Company", "Drawing.FileName", "Drawing.CheckedBy",
    "Drawing.Tolerances", "Drawing.Units", "Drawing.State",
    "Drawing.Projection",
    "Sheet.Name", "Sheet.Number", "Sheet.Count", "Sheet.Size",
    "Sheet.Scale", "Sheet.Standard",
)

# not a word but a picture: the first or third angle symbol, as tall as the
# text it stands in for, wherever this is all a text of a title block holds
SYMBOL_KEY = "Drawing.ProjectionSymbol"


@dataclass
class TextField:
    """One piece of text in a title block.

    ``kind`` decides where the text comes from: typed in and left alone,
    resolved from a property every time it is drawn, or asked for once when
    the block is placed.
    """

    name: str = ""
    kind: str = STATIC
    text: str = ""              # static text, or the property key
    # what a prompted field was answered with, or what a property that is
    # empty reads instead
    value: str = ""
    x: float = 0.0              # millimetres from the block's own origin
    y: float = 0.0
    height: float = 3.5
    bold: bool = False
    align: str = "left"         # left, centre, right
    colour: str = ""            # "" is the drawing's text colour
    turn: float = 0.0           # degrees anticlockwise, 90 runs up the page

    def to_dict(self) -> Dict[str, Any]:
        return {"name": self.name, "kind": self.kind, "text": self.text,
                "value": self.value, "x": self.x, "y": self.y,
                "height": self.height, "bold": self.bold, "align": self.align,
                **({"colour": self.colour} if self.colour else {}),
                **({"turn": self.turn} if self.turn else {})}

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "TextField":
        return cls(name=str(d.get("name", "")), kind=str(d.get("kind", STATIC)),
                   text=str(d.get("text", "")), value=str(d.get("value", "")),
                   x=float(d.get("x", 0.0)), y=float(d.get("y", 0.0)),
                   height=float(d.get("height", 3.5)),
                   bold=bool(d.get("bold", False)),
                   align=str(d.get("align", "left")),
                   colour=str(d.get("colour", "")),
                   turn=float(d.get("turn", 0.0)))


@dataclass
class TitleBlock:
    """A reusable block of lines and fields, anchored to a sheet corner."""

    name: str = "Standard"
    width: float = 180.0
    height: float = 46.0
    # lines within the block, in its own millimetres from the bottom left:
    # x, y to x, y, and how wide it is drawn when not as the border is
    lines: List[List[float]] = field(default_factory=list)
    fields: List[TextField] = field(default_factory=list)
    # coloured panels behind it all, each x, y, width, height, colour
    fills: List[List[Any]] = field(default_factory=list)
    # what a sketch cannot say of a block edited as one: its texts'
    # colours and which way they are aligned, by what they say, and how
    # wide its lines are, by their number in the sketch
    looks: Dict[str, Dict[str, Any]] = field(default_factory=dict)
    widths: Dict[str, float] = field(default_factory=dict)
    # A title block edited as a sketch, as Inventor's is: the sketch
    # itself, laid with its bottom left on 0, 0, lines, arcs, circles and
    # text and all. When there is one it is what is drawn; the lines and
    # fields above are the older form, kept for blocks never edited so.
    sketch: Optional[Dict[str, Any]] = None

    def to_dict(self) -> Dict[str, Any]:
        out = {"name": self.name, "width": self.width, "height": self.height,
               "lines": [list(v) for v in self.lines],
               "fields": [f.to_dict() for f in self.fields]}
        if self.fills:
            out["fills"] = [list(f) for f in self.fills]
        if self.looks:
            out["looks"] = {k: dict(v) for k, v in self.looks.items()}
        if self.widths:
            out["widths"] = dict(self.widths)
        if self.sketch is not None:
            out["sketch"] = self.sketch
        return out

    def room(self, item: "TextField") -> float:
        """How wide a field's text may run before it meets a line of the
        block: from its anchor to the next upright line its way (both
        ways for centred text), less a millimetre and a half."""
        mid = item.y + item.height / 2.0
        xs = [0.0, self.width]
        for line in self.lines:
            x1, y1, x2, y2 = line[:4]
            if abs(x1 - x2) < 1e-6 and min(y1, y2) - 1e-6 <= mid \
                    <= max(y1, y2) + 1e-6:
                xs.append(x1)
        # the symbol is in the way as a line would be
        for other in self.fields:
            if other is not item and other.text == SYMBOL_KEY \
                    and other.y <= mid <= other.y + other.height:
                xs.append(other.x)
        right = min([x for x in xs if x > item.x + 1e-6] or [self.width])
        left = max([x for x in xs if x < item.x - 1e-6] or [0.0])
        if item.align == "centre":
            return 2.0 * min(right - item.x, item.x - left) - 3.0
        if item.align == "right":
            return item.x - left - 1.5
        return right - item.x - 1.5

    def fitted_height(self, item: "TextField", text: str,
                      measure=None) -> float:
        """The height a field's text is drawn at so it stays in its box:
        its own, or smaller for a long part number or title, as far down
        as ``MIN_FIELD_HEIGHT``.  ``measure(text, height, bold)`` says how
        wide text is in millimetres; without one it is estimated."""
        if not text:
            return item.height
        measure = measure or _estimate_width
        room = self.room(item)
        # a few per cent over: lettering is drawn at whole pixel sizes
        wide = measure(text, item.height, item.bold) * 1.04
        if room <= 0 or wide <= room:
            return item.height
        return max(min(item.height, MIN_FIELD_HEIGHT),
                   item.height * room / wide)

    def fit(self, item: "TextField", text: str, measure=None
            ) -> List[Tuple[str, float, float]]:
        """A field's text laid into its box: (text, height, up) for each
        line, ``up`` from the field's own baseline.  One line, smaller if
        it must be; when that would go under two thirds of its height,
        two lines broken at a dash, space or stop near the middle."""
        if item.turn:
            # its box is not the one beside it
            return [(text, item.height, 0.0)]
        measure = measure or _estimate_width
        one = self.fitted_height(item, text, measure)
        if one >= item.height * 0.66 - 1e-9 or len(text) < 6:
            return [(text, one, 0.0)]
        middle = len(text) / 2.0
        cuts = [i + 1 for i, ch in enumerate(text[:-1]) if ch in " -_/.,"]
        cut = min(cuts, key=lambda i: abs(i - middle)) if cuts \
            else int(round(middle))
        if abs(cut - middle) > len(text) * 0.3:
            cut = int(round(middle))
        top, bottom = text[:cut].rstrip(), text[cut:].lstrip()
        room = self.room(item)
        h = item.height * 0.5
        wide = max(measure(top, h, item.bold),
                   measure(bottom, h, item.bold)) * 1.04
        if room > 0 and wide > room:
            h = max(MIN_FIELD_HEIGHT, h * room / wide)
        if h <= one + 1e-9:
            return [(text, one, 0.0)]
        # a little lower than the one line sat, to keep clear of the
        # label above
        drop = min(item.y * 0.4, h * 0.45)
        return [(top, h, h * 1.4 - drop), (bottom, h, -drop)]

    def as_sketch(self, font: str = "Arial", cap_ratio: float = 0.7):
        """The block as a sketch on the XY plane, to edit in the sketcher:
        its own sketch, or one made from its lines and fields, their text
        in the drawing's ``font``. A field is as tall as its capitals and
        a sketch text as big as its font, of which the capitals are
        ``cap_ratio``."""
        from .sketch import Sketch, SketchPlane
        if self.sketch is not None:
            return Sketch.from_dict(self.sketch)
        out = Sketch(SketchPlane(), "Title Block")
        lines = []
        for line in self.lines:
            lines.append(out.add_line(tuple(line[:2]), tuple(line[2:4])))
            if len(line) > 4 and line[4] > 0:
                self.widths[str(lines[-1])] = line[4]
        # one with a logo drawn in hundreds of lines stays as it is drawn:
        # a dimension for each would bury it
        if len(lines) <= 400:
            constrain_block(out, lines)
        for item in self.fields:
            text = ("<%s>" % item.text if item.kind == PROPERTY
                    else item.value or item.text)
            if text:
                look: Dict[str, Any] = {}
                if item.colour:
                    look["colour"] = item.colour
                if item.kind == PROPERTY and item.value:
                    look["empty"] = item.value
                # a sketch text starts where it is put: one that was
                # centred or ended there is moved to start where it did,
                # and remembers how far
                x, y = item.x, item.y
                if item.align != "left":
                    wide = _estimate_width(
                        "1 / 1" if "Sheet.Count" in text else
                        "A" if text.startswith("<") else text,
                        item.height, item.bold)
                    back = wide / 2.0 if item.align == "centre" else wide
                    if item.turn:
                        x -= back * math.cos(math.radians(item.turn))
                        y -= back * math.sin(math.radians(item.turn))
                    else:
                        x -= back
                        look.update(align=item.align, shift=item.x - x)
                if look:
                    self.looks[text] = look
                tid = out.add_text(x, y, text,
                                   size=item.height / max(cap_ratio, 0.1),
                                   font=font, angle=item.turn,
                                   bold=item.bold)
                record = out.texts.get(tid)
                if record is not None and record.point in out.points:
                    # where each field sits is part of the block's
                    # layout, held as the lines are
                    out.add_constraint("fix", points=[record.point])
        return out

    def take_sketch(self, sketch) -> None:
        """A sketch edited in the sketcher, made the block: moved so its
        bottom left is on 0, 0, which puts its bottom right corner on the
        border's when it is drawn, and measured."""
        xs, ys = [], []
        for eid, entity in sketch.entities.items():
            if entity.construction:
                continue
            for x, y in sketch.entity_polyline(eid, 32):
                xs.append(x)
                ys.append(y)
        for record in sketch.texts.values():
            point = sketch.points.get(record.point)
            if point is not None:
                xs.append(point.x)
                ys.append(point.y)
        for picture in getattr(sketch, "images", {}).values():
            for x, y in picture.corners():
                xs.append(x)
                ys.append(y)
        if not xs:
            self.sketch, self.width, self.height = sketch.to_dict(), 0.0, 0.0
            return
        x0, y0 = min(xs), min(ys)
        for point in sketch.points.values():
            point.x -= x0
            point.y -= y0
        for picture in getattr(sketch, "images", {}).values():
            picture.x -= x0
            picture.y -= y0
        for panel in self.fills:
            panel[0] -= x0
            panel[1] -= y0
        self.width, self.height = max(xs) - x0, max(ys) - y0
        self.sketch = sketch.to_dict()
        self.lines, self.fields = [], []

    def drawn(self):
        """What a sketch block draws, in its own millimetres: the pieces of
        every line and curve, and every text as (x, y, size, text, bold,
        italic, font)."""
        from .sketch import Sketch
        sketch = Sketch.from_dict(self.sketch)
        pieces = []
        for eid, entity in sketch.entities.items():
            if entity.construction:
                continue
            points = sketch.entity_polyline(eid, 48)
            pieces.extend((a[0], a[1], b[0], b[1])
                          for a, b in zip(points, points[1:]))
        texts = []
        for record in sketch.texts.values():
            point = sketch.points.get(record.point)
            if point is not None:
                size = record.size
                if record.caps:
                    from . import kernel
                    size = kernel.font_size(record)
                texts.append((point.x, point.y, size, record.text,
                               record.bold, record.italic, record.font))
        return pieces, texts

    def drawn_turns(self) -> List[float]:
        """How far round each text ``drawn`` gives is written, in the same
        order, in degrees."""
        from .sketch import Sketch
        sketch = Sketch.from_dict(self.sketch)
        return [record.angle % 360.0 for record in sketch.texts.values()
                if sketch.points.get(record.point) is not None]

    def drawn_widths(self) -> List[float]:
        """How wide each piece ``drawn`` gives is, in the same order; 0
        for one as wide as the border's lines."""
        from .sketch import Sketch
        if not self.widths:
            return []
        sketch = Sketch.from_dict(self.sketch)
        out: List[float] = []
        for eid, entity in sketch.entities.items():
            if not entity.construction:
                count = max(0, len(sketch.entity_polyline(eid, 48)) - 1)
                out.extend([self.widths.get(str(eid), 0.0)] * count)
        return out

    def words_for(self, words: str, values: Dict[str, str]) -> str:
        """A sketch block's text with its properties filled in, or what it
        reads while they are empty."""
        return fill_properties(words, values) or str(
            (self.looks.get(words) or {}).get("empty", ""))

    def place_text(self, x: float, y: float, height: float, words: str,
                   shown: str, bold: bool, pieces, measure=None,
                   turn: float = 0.0) -> Tuple[float, float, str, str]:
        """How a sketch block's text is drawn: (x, height, align, colour).
        One that holds a property is made smaller to stay in its cell, a
        long title say; what was typed is drawn as it was typed."""
        look = self.looks.get(words) or {}
        align = str(look.get("align", "left"))
        at = x + float(look.get("shift", 0.0))
        if "<" in words and "\n" not in words and not turn:
            held = TitleBlock(width=self.width, lines=[
                list(p) for p in pieces if abs(p[0] - p[2]) < 1e-6])
            height = held.fitted_height(
                TextField(x=at, y=y, height=height, bold=bold, align=align),
                shown, measure)
        return at, height, align, str(look.get("colour", ""))

    def pictures(self):
        """The pictures on a sketch block, in its own millimetres."""
        return sketch_pictures(self.sketch)

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "TitleBlock":
        return cls(name=str(d.get("name", "Standard")),
                   width=float(d.get("width", 180.0)),
                   height=float(d.get("height", 46.0)),
                   lines=[[float(v) for v in line]
                          for line in d.get("lines", []) if len(line) >= 4],
                   fields=[TextField.from_dict(f)
                           for f in d.get("fields", [])],
                   fills=[[float(v) for v in f[:4]] + [str(f[4])]
                          for f in d.get("fills") or [] if len(f) >= 5],
                   looks={str(k): dict(v) for k, v
                          in (d.get("looks") or {}).items()
                          if isinstance(v, dict)},
                   widths={str(k): float(v) for k, v
                           in (d.get("widths") or {}).items()},
                   sketch=(d.get("sketch")
                           if isinstance(d.get("sketch"), dict) else None))


def sketch_pictures(sketch: Optional[Dict[str, Any]]):
    """The pictures a saved sketch holds, a logo in a title block or a
    photo on a sheet, as SketchImages in the sketch's own millimetres."""
    from .sketch import SketchImage
    out = []
    for raw in (sketch or {}).get("images") or []:
        try:
            out.append(SketchImage.from_dict(raw))
        except (KeyError, TypeError, ValueError):
            continue
    return out


def constrain_block(sketch, lines) -> None:
    """A title block's lines, held as Inventor's title block sketch is
    when it is edited: each one horizontal or vertical, every end that
    lands on another line kept on it, the bottom left corner grounded,
    and a dimension for the whole width and height and for where every
    inner line is, so the sketch is fully constrained and its sizes are
    there to change."""
    tol = 1e-6
    horizontal, vertical = [], []
    for eid in lines:
        a, b = [sketch.points[p] for p in sketch.entities[eid].points]
        if abs(a.y - b.y) < tol:
            sketch.add_constraint("horizontal", entities=[eid])
            horizontal.append(eid)
        elif abs(a.x - b.x) < tol:
            sketch.add_constraint("vertical", entities=[eid])
            vertical.append(eid)
    if not sketch.points:
        return
    origin = min(sketch.points, key=lambda pid: (sketch.points[pid].x
                                                + sketch.points[pid].y))
    sketch.add_constraint("fix", points=[origin])
    o = sketch.points[origin]

    def on_line(pid, eid) -> bool:
        p = sketch.points[pid]
        a, b = [sketch.points[q] for q in sketch.entities[eid].points]
        if pid in sketch.entities[eid].points:
            return False
        if abs(a.y - b.y) < tol:
            return abs(p.y - a.y) < tol and min(a.x, b.x) - tol <= p.x \
                <= max(a.x, b.x) + tol
        return abs(p.x - a.x) < tol and min(a.y, b.y) - tol <= p.y \
            <= max(a.y, b.y) + tol

    held = set()
    for eid in lines:
        for pid in sketch.entities[eid].points:
            if pid in held or pid == origin:
                continue
            for other in lines:
                if other != eid and on_line(pid, other):
                    sketch.add_constraint("point_on", points=[pid],
                                          entities=[other])
                    held.add(pid)
                    break
    # each dimension from the grounded corner, stacked off the block as
    # baseline dimensions are: across below it, up the page left of it
    xs, ys = {}, {}
    for eid in vertical:
        pid = min(sketch.entities[eid].points,
                  key=lambda q: sketch.points[q].y)
        x = round(sketch.points[pid].x - o.x, 6)
        if abs(x) >= tol and x not in xs:
            xs[x] = pid
    for eid in horizontal:
        pid = min(sketch.entities[eid].points,
                  key=lambda q: sketch.points[q].x)
        y = round(sketch.points[pid].y - o.y, 6)
        if abs(y) >= tol and y not in ys:
            ys[y] = pid
    top = max(p.y for p in sketch.points.values())
    for step, x in enumerate(sorted(xs)):
        cid = sketch.add_constraint("distance_x", points=[origin, xs[x]],
                                    value=abs(x))
        # above the block, where the sheet has room: the block sits on the
        # border's bottom edge, and below it is off the paper
        # the label sits off the middle of the two points it measures
        middle = (o.y + sketch.points[xs[x]].y) / 2.0
        sketch.constraints[cid].label_offset = (
            0.0, top + 6.0 + 5.0 * step - middle)
    for step, y in enumerate(sorted(ys)):
        cid = sketch.add_constraint("distance_y", points=[origin, ys[y]],
                                    value=abs(y))
        middle = (o.x + sketch.points[ys[y]].x) / 2.0
        sketch.constraints[cid].label_offset = (
            o.x - 6.0 - 5.0 * step - middle, 0.0)


MIN_FIELD_HEIGHT = 1.8          # a field shrinks to fit, but no smaller


def _estimate_width(text: str, height: float, bold: bool = False) -> float:
    """Text's width with no font to hand: a capital is about as wide as
    three quarters of its height in drawing lettering."""
    return len(text) * height * (0.8 if bold else 0.72)


def standard_title_block() -> TitleBlock:
    """The block the shipped templates use: ISO-ish, and readable."""
    w, h = 180.0, 46.0
    block = TitleBlock(name="Standard", width=w, height=h)
    block.lines = [
        [0.0, 0.0, w, 0.0], [0.0, h, w, h],
        [0.0, 0.0, 0.0, h], [w, 0.0, w, h],
        [0.0, 30.0, w, 30.0],          # above: title, below: the details
        [0.0, 15.0, w, 15.0],
        [110.0, 30.0, 110.0, h],       # the drawn-by box
        [45.0, 0.0, 45.0, 30.0],
        [90.0, 0.0, 90.0, 30.0],
        [135.0, 0.0, 135.0, 30.0],
    ]
    small = 2.5
    block.fields = [
        TextField("title", PROPERTY, "Drawing.Title", x=4.0, y=36.0,
                  height=6.0, bold=True),
        TextField("company", PROPERTY, "Drawing.Company", x=114.0, y=38.0,
                  height=3.5, bold=True),
        TextField("drawn_label", STATIC, "DRAWN", x=114.0, y=32.5,
                  height=small),
        TextField("author", PROPERTY, "Drawing.Author", x=134.0, y=32.5,
                  height=small),

        TextField("material_label", STATIC, "MATERIAL", x=2.0, y=25.0,
                  height=small),
        TextField("material", PROPERTY, "Model.Material", x=2.0, y=18.0),
        TextField("mass_label", STATIC, "MASS", x=47.0, y=25.0, height=small),
        TextField("mass", PROPERTY, "Model.Mass", x=47.0, y=18.0),
        TextField("scale_label", STATIC, "SCALE", x=92.0, y=25.0,
                  height=small),
        TextField("scale", PROPERTY, "Sheet.Scale", x=92.0, y=18.0),
        TextField("sheet_label", STATIC, "SHEET", x=137.0, y=25.0,
                  height=small),
        TextField("sheet", STATIC, "<Sheet.Number> / <Sheet.Count>",
                  x=137.0, y=18.0),

        TextField("part_label", STATIC, "PART NUMBER", x=2.0, y=10.0,
                  height=small),
        TextField("part", PROPERTY, "Model.PartNumber", x=2.0, y=3.0,
                  height=5.0, bold=True),
        TextField("rev_label", STATIC, "REV", x=137.0, y=10.0, height=small),
        TextField("revision", PROPERTY, "Drawing.Revision", x=137.0, y=3.0,
                  height=5.0, bold=True),
        TextField("size_label", STATIC, "SIZE", x=92.0, y=10.0, height=small),
        TextField("size", PROPERTY, "Sheet.Size", x=92.0, y=3.0),
        TextField("date_label", STATIC, "DATE", x=47.0, y=10.0, height=small),
        TextField("date", PROPERTY, "Drawing.Date", x=47.0, y=3.0),
    ]
    return block


@dataclass
class Border:
    """The frame round a sheet, with zone letters and numbers up the edges."""

    name: str = "Standard"
    margin: float = 10.0
    left_margin: float = 20.0       # room for a filing punch
    zones: bool = True
    zone_size: float = 6.0
    # One brought in from another program is drawn with its own lines and
    # texts, in sheet millimetres, for a sheet of ``size``; its margins are
    # left, bottom, right, top. On a sheet of another size it is a plain
    # frame with these margins.
    margins: List[float] = field(default_factory=list)
    size: List[float] = field(default_factory=list)
    lines: List[List[float]] = field(default_factory=list)
    texts: List[TextField] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        out = {"name": self.name, "margin": self.margin,
               "left_margin": self.left_margin, "zones": self.zones,
               "zone_size": self.zone_size}
        if self.margins:
            out["margins"] = list(self.margins)
        if self.lines or self.texts:
            out["size"] = list(self.size)
            out["lines"] = [list(v) for v in self.lines]
            out["texts"] = [t.to_dict() for t in self.texts]
        return out

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "Border":
        base = cls()
        return cls(name=str(d.get("name", base.name)),
                   margin=float(d.get("margin", base.margin)),
                   left_margin=float(d.get("left_margin", base.left_margin)),
                   zones=bool(d.get("zones", base.zones)),
                   zone_size=float(d.get("zone_size", base.zone_size)),
                   margins=[float(v) for v in d.get("margins") or []],
                   size=[float(v) for v in d.get("size") or []],
                   lines=[[float(v) for v in line]
                          for line in d.get("lines") or []
                          if len(line) >= 4],
                   texts=[TextField.from_dict(t)
                          for t in d.get("texts") or []])

    def own(self, width: float, height: float) -> bool:
        """Whether its own lines are what is drawn on a sheet this size."""
        return (bool(self.lines) and len(self.size) == 2
                and abs(self.size[0] - width) < 1.0
                and abs(self.size[1] - height) < 1.0)

    def frame(self, width: float, height: float
              ) -> Tuple[float, float, float, float]:
        """The rectangle the drawing lives inside, on a sheet this size."""
        if len(self.margins) == 4:
            left, bottom, right, top = self.margins
            return (left, bottom, width - right, height - top)
        return (self.left_margin, self.margin,
                width - self.margin, height - self.margin)


# ------------------------------------------------------------------- views

BASE = "base"
PROJECTED = "projected"
SECTION = "section"
DETAIL = "detail"
AUXILIARY = "auxiliary"

VIEW_LABELS = {BASE: "Base View", PROJECTED: "Projected View",
               SECTION: "Section View", DETAIL: "Detail View",
               AUXILIARY: "Auxiliary View"}

# display styles
VISIBLE_ONLY = "visible"
WITH_HIDDEN = "hidden"
# visible lines over flat greys, three tones by how each face meets the
# light: the look of a printed instruction sheet
SHADED = "shaded"
DISPLAY_LABELS = {VISIBLE_ONLY: "Visible lines only",
                  WITH_HIDDEN: "Hidden lines shown",
                  SHADED: "Shaded line art"}


@dataclass
class View:
    """One view on a sheet.

    A base view names a model; every other kind takes its geometry from a
    parent and differs in how it is derived - turned ninety degrees, cut
    open, or enlarged.
    """

    id: int = 0
    kind: str = BASE
    name: str = ""
    parent: int = 0
    ref: ComponentRef = field(default_factory=ComponentRef)

    x: float = 0.0              # centre, in sheet millimetres
    y: float = 0.0
    scale: float = 0.0          # 0 means "whatever the parent uses"
    orientation: str = "front"
    direction: List[float] = field(default_factory=list)   # custom, if given
    up: List[float] = field(default_factory=list)
    display: str = ""           # "" means inherit
    shade_palette: str = ""     # optional colour for shaded line art
    fill_opacity: float = 1.0    # opacity of shaded fills, independent of outlines
    label_visible: bool = True
    scale_visible: bool = False

    # section and detail
    letter: str = ""
    cut: List[float] = field(default_factory=list)      # x1,y1,x2,y2 on parent
    centre: List[float] = field(default_factory=list)   # detail centre
    radius: float = 25.0
    # a detail's fence: 0 a circle, more a rectangle, radius either side of
    # its middle and this much above and below
    tall: float = 0.0
    # a section: how far behind the cut to look, in the part's millimetres,
    # 0 all the way; and nothing but the cut itself, a slice
    depth: float = 0.0
    slice: bool = False
    hatch: bool = True          # fill the faces the cut passed through
    hatch_pattern: str = ""     # "" asks the model's material
    # a sheet metal part's base view as its flat pattern, bend lines and all
    flat: bool = False
    # where a fillet meets a face, a thin line, as Inventor's Tangent Edges
    tangents: bool = True
    # Inventor's Break: bands taken out of a long view, each [axis, from,
    # to], axis 0 across the page and 1 up it, in the view's own
    # unbroken millimetres.  Only the drawing is shortened: everything is
    # kept and measured unbroken, so a dimension across a break reads true.
    breaks: List[List[float]] = field(default_factory=list)
    # Inventor's Break Out: an outline drawn on the view, in its own
    # millimetres, and how deep behind the front of the part the material
    # inside it is taken away to show what is in there
    breakout: List[List[float]] = field(default_factory=list)
    breakout_depth: float = 0.0
    # a section only as wide as the line drawn for it, not the whole part;
    # a detail with its fence drawn round it
    bounded: bool = False
    # an assembly's base view, and those taken from it: its positional
    # representations drawn over it in thin chain lines
    overlays: List[str] = field(default_factory=list)
    # Crop: the corners of a rectangle on the view, in its own unbroken
    # millimetres; only what is inside it is drawn
    crop: List[float] = field(default_factory=list)
    # an assembly's base view as one of its exploded views, by name, "" for
    # assembled; and which step of it, 0 for all of it pulled apart
    exploded: str = ""
    step: int = 0
    # in a step, arrows along the trails showing which way parts go on
    arrows: bool = True

    # What the view was centred on when last drawn (the middle, the way it
    # looks, its up): a part that grows moves the middle, and what is drawn
    # on the view is carried back to the same place on the part
    middle: List[float] = field(default_factory=list)

    # its centre marks and lines are put on by themselves: again when it is
    # turned, since those of another side say nothing about this one
    centres: bool = False

    # filled in by a rebuild; never written to the drawing.json
    projection: Optional[hlr.Projection] = None
    error: str = ""
    stale: bool = False

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id, "kind": self.kind, "name": self.name,
            "parent": self.parent, "ref": self.ref.to_dict(),
            "x": self.x, "y": self.y, "scale": self.scale,
            "orientation": self.orientation,
            "direction": list(self.direction), "up": list(self.up),
            "display": self.display,
            **({"shade_palette": self.shade_palette} if self.shade_palette else {}),
            **({"fill_opacity": self.fill_opacity} if self.fill_opacity != 1.0 else {}),
            "label_visible": self.label_visible,
            "scale_visible": self.scale_visible,
            "letter": self.letter, "cut": list(self.cut),
            "centre": list(self.centre), "radius": self.radius,
            "depth": self.depth, "hatch": self.hatch,
            "hatch_pattern": self.hatch_pattern,
            "flat": self.flat,
            "tangents": self.tangents,
            **({"breaks": [list(b) for b in self.breaks]}
               if self.breaks else {}),
            **({"breakout": [list(p) for p in self.breakout],
                "breakout_depth": self.breakout_depth}
               if self.breakout else {}),
            **({"bounded": True} if self.bounded else {}),
            **({"tall": self.tall} if self.tall else {}),
            **({"slice": True} if self.slice else {}),
            **({"overlays": list(self.overlays)} if self.overlays else {}),
            **({"crop": list(self.crop)} if self.crop else {}),
            **({"exploded": self.exploded, "step": self.step,
                "arrows": self.arrows} if self.exploded else {}),
            **({"middle": list(self.middle)} if self.middle else {}),
            **({"centres": True} if self.centres else {}),
        }

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "View":
        return cls(
            id=int(d.get("id", 0)), kind=str(d.get("kind", BASE)),
            name=str(d.get("name", "")), parent=int(d.get("parent", 0)),
            ref=ComponentRef.from_dict(d.get("ref", {})),
            x=float(d.get("x", 0.0)), y=float(d.get("y", 0.0)),
            scale=float(d.get("scale", 0.0)),
            orientation=str(d.get("orientation", "front")),
            direction=[float(v) for v in d.get("direction", [])],
            up=[float(v) for v in d.get("up", [])],
            display=str(d.get("display", "")),
            shade_palette=str(d.get("shade_palette", "")),
            fill_opacity=float(d.get("fill_opacity", 1.0)),
            label_visible=bool(d.get("label_visible", True)),
            scale_visible=bool(d.get("scale_visible", False)),
            letter=str(d.get("letter", "")),
            hatch=bool(d.get("hatch", True)),
            hatch_pattern=str(d.get("hatch_pattern", "")),
            cut=[float(v) for v in d.get("cut", [])],
            centre=[float(v) for v in d.get("centre", [])],
            radius=float(d.get("radius", 25.0)),
            depth=float(d.get("depth", 0.0)),
            flat=bool(d.get("flat", False)),
            tangents=bool(d.get("tangents", True)),
            breaks=[[float(v) for v in b][:5]
                    for b in d.get("breaks") or []],
            breakout=[[float(v) for v in p][:2]
                      for p in d.get("breakout") or []],
            breakout_depth=float(d.get("breakout_depth", 0.0) or 0.0),
            bounded=bool(d.get("bounded", False)),
            tall=float(d.get("tall", 0.0) or 0.0),
            slice=bool(d.get("slice", False)),
            overlays=[str(n) for n in d.get("overlays") or []],
            crop=[float(v) for v in d.get("crop") or []][:4],
            exploded=str(d.get("exploded", "") or ""),
            step=max(0, int(d.get("step", 0) or 0)),
            middle=[float(v) for v in d.get("middle") or []],
            centres=bool(d.get("centres", False)),
            arrows=bool(d.get("arrows", True)))

    @property
    def label(self) -> str:
        if self.kind == SECTION and self.letter:
            return "SECTION %s-%s" % (self.letter, self.letter)
        if self.kind == DETAIL and self.letter:
            return "DETAIL %s" % self.letter
        return self.name or VIEW_LABELS.get(self.kind, "View")


# ------------------------------------------------------------- breaks

BREAK_GAP = 6.0         # mm on the sheet between the two sides of a break


def break_gap(b) -> float:
    """The gap a break leaves: its own, or the usual one."""
    return float(b[3]) if len(b) > 3 and b[3] else BREAK_GAP


def _breaks(view, axis: int):
    """The bands taken out along an axis: (from, to, the gap left)."""
    return sorted(((b[1], b[2], break_gap(b))
                   for b in getattr(view, "breaks", None) or []
                   if int(b[0]) == axis and b[2] - b[1] > break_gap(b)),
                  key=lambda ab: ab[0])


def _squeeze(v: float, spans) -> float:
    """One coordinate, each band taken out of the drawing.  The view keeps
    its middle: what is before a band moves on by half of what was taken
    out, what is after it back by half."""
    out = v
    for a, b, gap in spans:
        removed = (b - a) - gap
        if v <= a:
            out += removed / 2.0
        elif v >= b:
            out -= removed / 2.0
        else:
            out += (a + removed / 2.0 + (v - a) * gap / (b - a)) - v
    return out


def _unsqueeze(v: float, spans) -> float:
    """The other way: where on the unbroken view a drawn point is."""
    if not spans:
        return v
    knots = sorted({k for a, b, _gap in spans for k in (a, b)})
    knots = [knots[0] - 1e7] + knots + [knots[-1] + 1e7]
    drawn = [_squeeze(k, spans) for k in knots]
    for (k0, d0), (k1, d1) in zip(zip(knots, drawn),
                                  zip(knots[1:], drawn[1:])):
        if d0 <= v <= d1 and d1 > d0:
            return k0 + (v - d0) * (k1 - k0) / (d1 - d0)
    return v


def shown(view, point) -> Tuple[float, float]:
    """Where a point of a view's own is drawn, its breaks taken out."""
    if not getattr(view, "breaks", None):
        return (point[0], point[1])
    return (_squeeze(point[0], _breaks(view, 0)),
            _squeeze(point[1], _breaks(view, 1)))


def unshown(view, point) -> Tuple[float, float]:
    """The point of a view's own that is drawn here."""
    if not getattr(view, "breaks", None):
        return (point[0], point[1])
    return (_unsqueeze(point[0], _breaks(view, 0)),
            _unsqueeze(point[1], _breaks(view, 1)))


def broken_segments(view, a, b):
    """A segment of a view, as drawn: the parts in a band taken out are
    gone, the rest moved together.  A list of (a, b) to draw."""
    if not getattr(view, "breaks", None):
        return [((a[0], a[1]), (b[0], b[1]))]
    cuts = [0.0, 1.0]
    for axis in (0, 1):
        d = b[axis] - a[axis]
        if abs(d) < 1e-12:
            continue
        for lo, hi, _gap in _breaks(view, axis):
            for edge in (lo, hi):
                t = (edge - a[axis]) / d
                if 0.0 < t < 1.0:
                    cuts.append(t)
    cuts.sort()
    out = []
    for t0, t1 in zip(cuts, cuts[1:]):
        if t1 - t0 < 1e-12:
            continue
        mid = [a[i] + (b[i] - a[i]) * (t0 + t1) / 2.0 for i in (0, 1)]
        if any(lo < mid[axis] < hi for axis in (0, 1)
               for lo, hi, _gap in _breaks(view, axis)):
            continue
        p = [a[i] + (b[i] - a[i]) * t0 for i in (0, 1)]
        q = [a[i] + (b[i] - a[i]) * t1 for i in (0, 1)]
        out.append((shown(view, p), shown(view, q)))
    return out


def break_lines(view):
    """The zigzag either side of each band, as Inventor's rectangular
    break draws it: [(points), ...] in the view's drawn millimetres."""
    projection = getattr(view, "projection", None)
    if projection is None or not getattr(view, "breaks", None):
        return []
    box = projection.box
    out = []
    for axis in (0, 1):
        other = 1 - axis
        if axis == 1:
            lo_o, hi_o = box[0] - 2.0, box[2] + 2.0
        else:
            lo_o, hi_o = box[1] - 2.0, box[3] + 2.0
        signs = {(b[1], b[2]): int(b[4]) for b in view.breaks
                 if len(b) > 4 and int(b[0]) == axis}
        for a, b, gap in _breaks(view, axis):
            count = max(1, min(3, signs.get((a, b), 1)))
            for edge in (a, b):
                at = _squeeze(edge, _breaks(view, axis))
                steps = 8 * count
                reach = min(1.5, gap / 4.0)
                points = []
                for i in range(steps + 1):
                    o = lo_o + (hi_o - lo_o) * i / steps
                    wiggle = 0.0
                    if i % 8 in (3, 5):
                        wiggle = reach if i % 8 == 3 else -reach
                    p = [0.0, 0.0]
                    p[axis] = at + wiggle
                    p[other] = o
                    points.append(tuple(p))
                out.append(points)
    return out


def broken_note(note: "Annotation", view, scale: float,
                style=None) -> "Annotation":
    """An annotation as it is drawn on a broken view: its points moved
    with the drawing, its value still the true one."""
    if not getattr(view, "breaks", None):
        return note
    out = copy.copy(note)
    out.points = [list(shown(view, p)) + list(p[2:]) for p in note.points]
    if note.kind in DIMENSIONS and not note.text:
        out.text = note.caption(scale, style)
        out.read = ""
        out.prefix = out.suffix = ""
    return out


# ------------------------------------------------------------- annotations

LINEAR = "linear"
ALIGNED = "aligned"
ANGULAR = "angular"
RADIUS = "radius"
DIAMETER = "diameter"
ORDINATE = "ordinate"
BALLOON = "balloon"
NOTE = "note"
LEADER = "leader"
CENTRE_MARK = "centre_mark"
CENTRELINE = "centreline"
# the text of a centre mark or line that Automated Centerlines put there
AUTO_CENTRES = "auto"
# symbols, as Inventor's Annotate tab has them
SURFACE = "surface"         # surface texture: the tick, and Ra above it
FCF = "fcf"                 # feature control frame, GD&T
DATUM_ID = "datum"          # datum identifier: a letter in a box
# a symbol of one's own (core.symbols): its text is the symbol's name, and
# its shape LED when a leader runs from its point to it
OWN = "own_symbol"
LED = "leader"
TOOL = "tool"               # a manual's pictogram, by core/toolicons.py
WELD = "weld"               # ISO 2553 weld symbol on a reference line

# the welds a symbol can call for, ISO 2553's commonest
WELDS = (("fillet", "Fillet"), ("v_butt", "Single V butt"),
         ("bevel", "Bevel butt"), ("square_butt", "Square butt"),
         ("y_butt", "V butt, broad root face"), ("u_butt", "U butt"),
         ("j_butt", "J butt"), ("flare_v", "Flare V"),
         ("flare_bevel", "Flare bevel"), ("backing", "Backing run"),
         ("plug", "Plug or slot"), ("spot", "Spot"), ("seam", "Seam"),
         ("edge", "Edge"), ("surfacing", "Surfacing"))
# how the face of a weld is left
CONTOURS = (("", "As welded"), ("flat", "Flat"), ("convex", "Convex"),
            ("concave", "Concave"), ("smooth", "Toes blended smooth"))


def _bow(x0: float, x1: float, y: float, rise: float, n: int = 10):
    """An arc from one x to the other, bulging by ``rise`` from ``y``."""
    return [(x0 + (x1 - x0) * i / n,
             y + rise * math.sin(math.pi * i / n)) for i in range(n + 1)]


def weld_strokes(kind: str) -> List[List[Tuple[float, float]]]:
    """A weld's mark as lines, a unit wide, standing on its reference line:
    x from -0.5 to 0.5 along it and y out from it."""
    quarter = [(math.sin(math.radians(a)), 1 - math.cos(math.radians(a)))
               for a in range(0, 91, 15)]          # (0, 0) round to (1, 1)
    ring = [(0.42 * math.cos(math.radians(a)),
             0.42 * math.sin(math.radians(a))) for a in range(0, 361, 15)]
    marks = {
        "fillet": [[(-0.5, 0), (-0.5, 1), (0.5, 0)]],
        "v_butt": [[(-0.5, 1), (0, 0), (0.5, 1)]],
        "bevel": [[(-0.5, 0), (-0.5, 1)], [(-0.5, 0), (0.5, 1)]],
        "square_butt": [[(-0.25, 0), (-0.25, 1)], [(0.25, 0), (0.25, 1)]],
        "y_butt": [[(0, 0), (0, 0.4)], [(-0.5, 1), (0, 0.4), (0.5, 1)]],
        "u_butt": [[(0, 0), (0, 0.4)],
                   [(-0.45 * x, 0.4 + 0.6 * y) for x, y in quarter[::-1]]
                   + [(0.45 * x, 0.4 + 0.6 * y) for x, y in quarter]],
        "j_butt": [[(-0.2, 0), (-0.2, 1)],
                   [(-0.2, 0.4)] + [(-0.2 + 0.6 * x, 0.4 + 0.6 * y)
                                    for x, y in quarter]],
        "flare_v": [[(-0.55 + 0.45 * math.cos(math.radians(a)),
                      math.sin(math.radians(a))) for a in range(0, 91, 15)],
                    [(0.55 - 0.45 * math.cos(math.radians(a)),
                      math.sin(math.radians(a))) for a in range(0, 91, 15)]],
        "flare_bevel": [[(-0.2, 0), (-0.2, 1)],
                        [(0.5 - 0.5 * math.cos(math.radians(a)),
                          math.sin(math.radians(a)))
                         for a in range(0, 91, 15)]],
        "backing": [_bow(-0.5, 0.5, 0, 0.55)],
        "plug": [[(-0.5, 0), (-0.5, 0.6), (0.5, 0.6), (0.5, 0)]],
        "spot": [ring],
        "seam": [ring, [(-0.62, 0.17), (0.62, 0.17)],
                 [(-0.62, -0.17), (0.62, -0.17)]],
        "edge": [[(-0.3, 0), (-0.3, 0.8), (0.3, 0.8), (0.3, 0)],
                 [(0, 0), (0, 0.8)]],
        "surfacing": [_bow(-0.6, 0, 0, 0.45), _bow(0, 0.6, 0, 0.45)],
    }
    return marks.get(kind, marks["fillet"])


def contour_strokes(kind: str) -> List[List[Tuple[float, float]]]:
    """How a weld's face is left, drawn over its mark, on y = 0."""
    return {"flat": [[(-0.5, 0.1), (0.5, 0.1)]],
            "convex": [_bow(-0.5, 0.5, 0, 0.3)],
            "concave": [_bow(-0.5, 0.5, 0.3, -0.3)],
            "smooth": [[(-0.5, 0.3), (-0.5, 0.0)]
                       + _bow(-0.5, 0.5, 0.0, 0.0)[1:] + [(0.5, 0.3)]]
            }.get(kind, [])


def weld_parts(text: str):
    """A weld symbol as stored: kind|size|length|flags, flags a comma
    list of all_around, field and other (the weld on the other side), or
    both (a weld on each side, the other side's in weld_other)."""
    parts = (text or "").split("|") + ["", "", "", ""]
    flags = {f for f in parts[3].split(",") if f}
    return parts[0] or "fillet", parts[1], parts[2], flags


def weld_other(text: str):
    """The other side's weld of a symbol with a weld on both sides:
    kind, size and length, stored after the flags.  Without its own, the
    other side is the same as the arrow side."""
    parts = (text or "").split("|") + [""] * 7
    kind, size, length = parts[0] or "fillet", parts[1], parts[2]
    return parts[4] or kind, parts[5] or size, parts[6] or length


def weld_text(kind: str, size: str, length: str, flags,
              other=None, more=None) -> str:
    """A weld symbol's stored text, from its parts (see weld_parts) and
    whatever ``more`` it says (see weld_more)."""
    cells = [kind, size, length, ",".join(f for f in flags if f)]
    said = ["%s=%s" % (k, str(v).replace("|", "/"))
            for k, v in (more or {}).items() if k in WELD_MORE and v]
    if other is not None or said:
        cells += list(other or ("", "", ""))
    return "|".join(cells + said)


# what else a weld symbol can say, after the seven cells it always had, as
# name=value: the arrow side's contour, groove angle and root gap, the same
# for the other side, and what stands in the tail
WELD_MORE = ("contour", "angle", "gap", "contour2", "angle2", "gap2", "tail")


def weld_more(text: str) -> Dict[str, str]:
    """The rest of a weld symbol, by name; only what is said."""
    out = {}
    for cell in (text or "").split("|")[7:]:
        key, sep, value = cell.partition("=")
        if sep and key in WELD_MORE and value:
            out[key] = value
    return out

# surface texture, by what the symbol's shape says
SURFACE_ANY = ""            # the plain tick: any process
SURFACE_REMOVAL = "removal"     # a bar across: material must be removed
SURFACE_NO_REMOVAL = "no_removal"   # a circle in it: must not be


def surface_parts(text: str) -> Tuple[str, str, str, str, str]:
    """A surface symbol as stored, roughness|method|lay|allowance|sampling
    length: all but the first left out when there are none."""
    parts = [p.strip() for p in (text or "").split("|")] + [""] * 5
    return parts[0], parts[1], parts[2], parts[3], parts[4]


def surface_more(text: str) -> Tuple[str, bool]:
    """The rest of a surface symbol: a second roughness, over the first,
    and whether it is meant for every surface round the outline."""
    parts = [p.strip() for p in (text or "").split("|")] + [""] * 7
    return parts[5], parts[6] == "around"


def surface_text(value: str, method: str = "", lay: str = "",
                 allowance: str = "", sampling: str = "", second: str = "",
                 around: bool = False) -> str:
    """A surface symbol's stored text, from its parts."""
    parts = [p.strip() for p in (value, method, lay, allowance, sampling,
                                 second)] + ["around" if around else ""]
    while len(parts) > 1 and not parts[-1]:
        parts.pop()
    return "|".join(parts)


# the geometric characteristics a feature control frame can hold, in
# Inventor's order, each with the symbol drawn in its first box
GDT = (
    ("straightness", "Straightness", "⏤"),
    ("flatness", "Flatness", "⏥"),
    ("circularity", "Circularity", "○"),
    ("cylindricity", "Cylindricity", "⌭"),
    ("profile_line", "Profile of a line", "⌒"),
    ("profile_surface", "Profile of a surface", "⌓"),
    ("parallelism", "Parallelism", "∥"),
    ("perpendicularity", "Perpendicularity", "⊥"),
    ("angularity", "Angularity", "∠"),
    ("position", "Position", "⌖"),
    ("concentricity", "Concentricity", "◎"),
    ("symmetry", "Symmetry", "⌯"),
    ("runout", "Circular runout", "↗"),
    ("total_runout", "Total runout", "⌰"),
)


def gdt_symbol(key: str) -> str:
    return next((glyph for k, _name, glyph in GDT if k == key), "?")


def fcf_sheet(text: str) -> Dict[str, Any]:
    """A feature control frame as it is stored, taken apart.  A line for
    each row: the characteristic, the tolerance, then any datums, split by
    |.  Lines that start with ``above:`` or ``below:`` are words over and
    under it, and the line ``around`` puts it on every surface round the
    outline."""
    out: Dict[str, Any] = {"rows": [], "above": "", "below": "",
                           "around": False}
    for line in (text or "").splitlines():
        line = line.strip()
        word, sep, rest = line.partition(":")
        if sep and word in ("above", "below"):
            out[word] = rest.strip()
        elif line == "around":
            out["around"] = True
        else:
            parts = [p.strip() for p in line.split("|")]
            if parts[0]:
                out["rows"].append(parts)
    return out


def fcf_text(rows: Sequence[Sequence[str]], above: str = "",
             below: str = "", around: bool = False) -> str:
    """A feature control frame's stored text, from what it says."""
    lines = ["|".join(str(c).strip() for c in row) for row in rows]
    if above.strip():
        lines.append("above: " + " ".join(above.split()))
    if below.strip():
        lines.append("below: " + " ".join(below.split()))
    if around:
        lines.append("around")
    return "\n".join(lines)


def fcf_rows(text: str) -> List[List[str]]:
    """A feature control frame's boxes, row by row."""
    return [[gdt_symbol(row[0])] + [p for p in row[1:] if p]
            for row in fcf_sheet(text)["rows"]]


def fcf_cells(text: str) -> List[str]:
    """A feature control frame's boxes in one line, a row after another."""
    return [cell for row in fcf_rows(text) for cell in row]


ANNOTATION_LABELS = {
    LINEAR: "Linear", ALIGNED: "Aligned", ANGULAR: "Angular",
    RADIUS: "Radius", DIAMETER: "Diameter", ORDINATE: "Ordinate",
    BALLOON: "Balloon", NOTE: "Text", LEADER: "Leader",
    CENTRE_MARK: "Centre Mark", CENTRELINE: "Centreline",
    SURFACE: "Surface Texture", FCF: "Feature Control Frame",
    DATUM_ID: "Datum Identifier", WELD: "Weld Symbol", OWN: "Symbol",
    TOOL: "Tool Picture",
}

# a centre mark that is the ring holes stand on, its value the radius
RING = "ring"

DIMENSIONS = (LINEAR, ALIGNED, ANGULAR, RADIUS, DIAMETER, ORDINATE)


SYMBOLS = (SURFACE, FCF, DATUM_ID, WELD, OWN)

# a hole table's columns, Inventor's names for them
HOLE_COLUMNS = ["prop:HOLE", "prop:XDIM", "prop:YDIM", "prop:DESCRIPTION"]


@dataclass
class Annotation:
    """Something written on a view.

    Points are stored in the view's own millimetres - the same space the
    projection is in - so the annotation stays put when the view is moved or
    rescaled, and lands in a sensible place when the model changes.  If what
    it was attached to disappears, it is marked ``sick`` and drawn in a
    colour that says so, rather than being thrown away with the geometry.
    """

    id: int = 0
    kind: str = LINEAR
    view: int = 0
    points: List[List[float]] = field(default_factory=list)
    # One reference per point, to the model vertex it was snapped to.  With
    # these the dimension follows the model when it changes; without them
    # the points are wherever they were dropped and stay there.
    anchors: List[Optional[ShapeRef]] = field(default_factory=list)
    # Where a point goes besides its anchor, one word per point: "x0,y0" is
    # the lower left corner of the view's outline, "x1,y1" the upper right,
    # and ",y0" takes its x from the anchor and its y from the outline.
    # "rim:45" keeps a hole note's arrow on the hole's edge, at 45 degrees.
    follow: List[str] = field(default_factory=list)
    # text or prefix as it was last worked out from the model: while it
    # still reads that, it is worked out again; typed over, it is left alone
    read: str = ""
    offset: List[float] = field(default_factory=lambda: [0.0, 8.0])
    text: str = ""              # override; empty means the measured value
    prefix: str = ""
    suffix: str = ""
    value: float = 0.0          # what it measured when last generated
    sick: bool = False
    # balloons only: which file this one points at, and the item number the
    # parts list gave it.  The number is worked out from the component every
    # time, so renumbering the list renumbers the balloons with it.
    component: str = ""
    item: int = 0
    # the files whose balloons share this one's leader (Attach Balloon)
    attached: List[str] = field(default_factory=list)
    shape: str = ""             # "" is round; "hex" and "square" also exist
    # a linear dimension: "x" reads across the page, "y" up it, and "" lets
    # the points decide, as every dimension did before it could be chosen
    axis: str = ""
    # text and leader text, as Format Text set them: "" and 0 are the
    # drawing's text style
    font: str = ""
    size: float = 0.0
    bold: bool = False
    italic: bool = False
    align: str = "left"
    # brought in by Retrieve Model Annotations: the id of the part's own
    # annotation it came from, so retrieving again does not repeat it
    retrieved: int = 0
    # a symbol turned (degrees anticlockwise), mirrored, and how big it is
    # against the drawing's text style (#368)
    turn: float = 0.0
    flip: bool = False
    scale: float = 1.0
    # a dimension's precision and tolerance, as Inventor's Edit Dimension
    # has them: decimals (-1 is the drawing's own), and a tolerance
    # method of "", symmetric, deviation, limits, fit, basic or reference
    # text placed in a box, Inventor's way: its width and height on the
    # sheet from the corner at points[0] (top left), and where in it the
    # text sits up and down: top, middle or bottom
    box: List[float] = field(default_factory=list)
    valign: str = "top"
    # the box drawn round it, with rounded corners: an instruction page's
    # "what goes on in this step" box
    frame: bool = False
    precision: int = -1
    tolerance: str = ""
    upper: float = 0.0
    lower: float = 0.0
    fit: str = ""
    # its own second unit: "" as the dimension style has it, "none" for
    # none here, or one of SECOND_UNITS
    second: str = ""
    # to be checked when the part is made: drawn in a rounded frame with a
    # label before it and how often after it, "A|100%"; "|" for a bare one
    inspect: str = ""

    def to_dict(self) -> Dict[str, Any]:
        extra = {"retrieved": self.retrieved} if self.retrieved else {}
        if self.turn:
            extra["turn"] = self.turn
        if self.flip:
            extra["flip"] = True
        if abs(self.scale - 1.0) > 1e-9:
            extra["scale"] = self.scale
        if self.precision >= 0:
            extra["precision"] = self.precision
        if self.second:
            extra["second"] = self.second
        if self.inspect:
            extra["inspect"] = self.inspect
        if self.box:
            extra["box"] = [float(v) for v in self.box[:2]]
        if self.valign != "top":
            extra["valign"] = self.valign
        if self.frame:
            extra["frame"] = True
        if self.attached:
            extra["attached"] = list(self.attached)
        if self.tolerance:
            extra.update({"tolerance": self.tolerance, "upper": self.upper,
                          "lower": self.lower, "fit": self.fit})
        return {**extra, "id": self.id, "kind": self.kind, "view": self.view,
                "font": self.font, "size": self.size, "bold": self.bold,
                "italic": self.italic, "align": self.align,
                "points": [[float(c) for c in p] for p in self.points],
                "anchors": [a.to_dict() if a else None
                            for a in self.anchors],
                "offset": list(self.offset), "text": self.text,
                "prefix": self.prefix, "suffix": self.suffix,
                "value": self.value, "sick": self.sick,
                "component": self.component, "item": self.item,
                "shape": self.shape, "axis": self.axis,
                **({"follow": list(self.follow)} if self.follow else {}),
                **({"read": self.read} if self.read else {})}

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "Annotation":
        return cls(id=int(d.get("id", 0)), kind=str(d.get("kind", LINEAR)),
                   view=int(d.get("view", 0)),
                   points=[[float(c) for c in p] for p in d.get("points", [])],
                   anchors=[ShapeRef.from_dict(a) if a else None
                            for a in d.get("anchors", [])],
                   follow=[str(f or "") for f in d.get("follow") or []],
                   read=str(d.get("read", "") or ""),
                   offset=[float(v) for v in d.get("offset", [0.0, 8.0])],
                   text=str(d.get("text", "")),
                   prefix=str(d.get("prefix", "")),
                   suffix=str(d.get("suffix", "")),
                   value=float(d.get("value", 0.0)),
                   sick=bool(d.get("sick", False)),
                   component=str(d.get("component", "")),
                   item=int(d.get("item", 0)),
                   attached=[str(p) for p in d.get("attached") or []],
                   shape=str(d.get("shape", "")),
                   axis=str(d.get("axis", "")),
                   font=str(d.get("font", "")),
                   size=float(d.get("size", 0.0) or 0.0),
                   bold=bool(d.get("bold", False)),
                   italic=bool(d.get("italic", False)),
                   align=str(d.get("align", "left") or "left"),
                   retrieved=int(d.get("retrieved", 0) or 0),
                   turn=float(d.get("turn", 0.0) or 0.0),
                   flip=bool(d.get("flip", False)),
                   scale=float(d.get("scale", 1.0) or 1.0),
                   precision=int(d.get("precision", -1)),
                   box=[float(v) for v in (d.get("box") or [])[:2]],
                   valign=str(d.get("valign", "top") or "top"),
                   frame=bool(d.get("frame", False)),
                   tolerance=str(d.get("tolerance", "") or ""),
                   upper=float(d.get("upper", 0.0) or 0.0),
                   lower=float(d.get("lower", 0.0) or 0.0),
                   fit=str(d.get("fit", "") or ""),
                   second=str(d.get("second", "") or ""),
                   inspect=str(d.get("inspect", "") or ""))

    @property
    def anchored(self) -> bool:
        """Whether this is tied to the model or just sitting on the paper."""
        return any(a is not None for a in self.anchors)

    def loose_ends(self) -> List[int]:
        """The points of a dimension that will not follow the model."""
        # a circle's size and place both come from its first point
        count = (1 if self.kind in (RADIUS, DIAMETER, LEADER)
                 else len(self.points))
        out = []
        for i in range(min(count, len(self.points))):
            tied = i < len(self.anchors) and self.anchors[i] is not None
            word = self.follow[i] if i < len(self.follow) else ""
            if not tied and not ("x" in word and "y" in word):
                out.append(i)
        return out

    @property
    def tied(self) -> bool:
        """Whether every end of it follows the model."""
        return bool(self.points) and not self.loose_ends()

    def measure(self) -> float:
        """What this dimension reads, from the points it holds."""
        p = self.points
        if self.kind in (LINEAR, ALIGNED) and len(p) >= 2:
            dx, dy = p[1][0] - p[0][0], p[1][1] - p[0][1]
            if self.kind == ALIGNED:
                return math.hypot(dx, dy)
            if self.axis == "x":
                return abs(dx)
            if self.axis == "y":
                return abs(dy)
            # linear measures along whichever axis the pair is spread on,
            # which is what the person placing it meant by dragging that way
            return abs(dx) if abs(dx) >= abs(dy) else abs(dy)
        if self.kind == ORDINATE and len(p) >= 2:
            # measured from the datum point: along the axis an ordinate set
            # chose, or else whichever the pair is spread on, the same rule
            # a linear dimension follows
            dx, dy = p[1][0] - p[0][0], p[1][1] - p[0][1]
            if self.axis == "x":
                return abs(dx)
            if self.axis == "y":
                return abs(dy)
            return abs(dx) if abs(dx) >= abs(dy) else abs(dy)
        if self.kind in (RADIUS, DIAMETER) and len(p) >= 2:
            r = math.hypot(p[1][0] - p[0][0], p[1][1] - p[0][1])
            return r * (2.0 if self.kind == DIAMETER else 1.0)
        if self.kind == ANGULAR and len(p) >= 4:
            found = between_lines(p, self.offset)
            return found[3] if found else 0.0
        if self.kind == ANGULAR and len(p) >= 3:
            ax, ay = p[0][0] - p[1][0], p[0][1] - p[1][1]
            bx, by = p[2][0] - p[1][0], p[2][1] - p[1][1]
            return abs(math.degrees(math.atan2(ax * by - ay * bx,
                                               ax * bx + ay * by)))
        return 0.0

    def caption(self, scale: float = 1.0, style: Optional[Style] = None,
                boxed: bool = False) -> str:
        """The text drawn, measured back to model size, with the second
        unit ``style`` asks for after it.  ``boxed`` leaves out the
        brackets of a basic size, for whoever draws its box instead."""
        if self.text:
            return self.text
        words = self._said(scale, boxed)
        lengths = self.kind in (LINEAR, ALIGNED, ORDINATE, RADIUS, DIAMETER)
        mine = getattr(style, "unit", "mm")
        if lengths and drawunits.inches(style):
            words = self._in_inches(scale, boxed, style)
        unit = self.second or (style.second if style is not None else "")
        if unit not in SECOND_UNITS or unit == mine or not lengths:
            return words
        per = SECOND_UNITS[unit]
        other = copy.copy(self)
        other.prefix = other.suffix = other.fit = ""
        other.precision = style.second_places if style is not None else 3
        other.upper, other.lower = self.upper / per, self.lower / per
        if other.tolerance in ("basic", "reference", "fit"):
            other.tolerance = ""
        return "%s [%s %s]" % (words, other._said(
            (scale or 1.0) * per).lstrip("R\u2300"), unit)

    def _in_inches(self, scale: float, boxed: bool, style: Style) -> str:
        """What it says in inches.  With a tolerance there is a place more,
        and as many as it takes for the tolerance not to read nothing."""
        per = drawunits.PER_INCH
        other = copy.copy(self)
        other.prefix = other.suffix = ""
        other.nudge = drawunits.NUDGE
        other.upper, other.lower = self.upper / per, self.lower / per
        fit = self.tolerance == "fit" and self.fit
        if fit:
            other.tolerance = ""
        if self.precision < 0:
            other.precision = style.places
            given = {"symmetric": (other.upper,),
                     "deviation": (other.upper, other.lower),
                     "limits": (other.upper, other.lower)}.get(
                         self.tolerance, ())
            if given:
                other.precision = max(drawunits.places_for(
                    abs(v), style.places + 1) for v in given)
        words = other._said((scale or 1.0) * per, boxed)
        if fit:
            words += self._fit_in_inches(self.measure() / (scale or 1.0),
                                         style)
        return self.prefix + (drawunits.bared(words) if style.bare
                              else words) + self.suffix

    def _fit_in_inches(self, size: float, style: Style) -> str:
        """A fit's letters and what ISO 286 gives them at this size."""
        said = self._tolerance_text(size)
        return re.sub(r"(?<=[(/+\u00b1-])\d+\.\d+", lambda m: drawunits.length(
            float(m.group(0)), style, 1), said)

    def _said(self, scale: float, boxed: bool = False) -> str:
        if self.kind == BALLOON:
            return str(self.item) if self.item else "?"
        raw = self.measure() / (scale or 1.0)
        if self.kind == ANGULAR:
            raw, unit = self.measure(), "°"
            number = ("%.*f" % (self.precision, raw) if self.precision >= 0
                      else "%.1f" % raw)
            return "%s%s%s%s%s" % (self.prefix, number, unit,
                                   self._tolerance_text(), self.suffix)
        symbol = {RADIUS: "R", DIAMETER: "⌀"}.get(self.kind, "")
        number = self._number(raw)
        if self.tolerance == "limits":
            # the two limits in place of the value, the larger first
            number = "%s/%s" % (self._number(raw + self.upper),
                                self._number(raw - abs(self.lower)))
        elif self.tolerance == "basic" and not boxed:
            number = "[%s]" % number
        elif self.tolerance == "reference":
            number = "(%s)" % number
        return "%s%s%s%s%s" % (self.prefix, symbol, number,
                               self._tolerance_text(raw), self.suffix)

    def _number(self, value: float) -> str:
        if self.precision >= 0:
            return "%.*f" % (self.precision, value + self.nudge)
        return _trim(value)

    # added before a value is cut to its places: in inches a half goes up
    nudge = 0.0

    def _tolerance_text(self, size: float = 0.0) -> str:
        """What follows the value: ±0.1, +0.1/-0.05, or a fit's letters
        with the deviations ISO 286 gives them at this size:
        H7 (+0.021/0)."""
        places = self.precision if self.precision >= 0 else 2

        def signed(v):
            return ("+" if v >= 0 else "-") + "%.*f" % (places, abs(v))
        if self.tolerance == "symmetric":
            return " ±%.*f" % (places, abs(self.upper))
        if self.tolerance == "deviation":
            return " %s/%s" % (signed(self.upper), signed(-abs(self.lower)))
        if self.tolerance == "fit" and self.fit:
            if size > 0:
                try:
                    from . import tolerance as tollib
                    tol = tollib.parse(self.fit, size)
                    if tol is not None and "/" not in self.fit:
                        return " %s (%s)" % (self.fit, tol.deviation_text())
                except Exception:                       # noqa: BLE001
                    pass
            return " %s" % self.fit
        return ""

    def size_limits(self, scale: float = 1.0):
        """The smallest and largest size this dimension allows, or None
        when it has no tolerance."""
        raw = self.measure() / (scale or 1.0)
        if self.tolerance in ("symmetric",):
            return raw - abs(self.upper), raw + abs(self.upper)
        if self.tolerance in ("deviation", "limits"):
            return raw - abs(self.lower), raw + self.upper
        if self.tolerance == "fit" and self.fit:
            try:
                from . import tolerance as tollib
                return tollib.limits(raw, self.fit)
            except Exception:                           # noqa: BLE001
                return None
        return None


def between_lines(points: Sequence[Sequence[float]],
                  offset: Sequence[float]):
    """The angle between two lines, on the side the label is on.

    ``points`` are the two lines, two points each; ``offset`` is where the
    label sits from where they meet.  Two lines make two angles that add
    up to 180 degrees, and the one meant is the one the label was put in,
    as in Inventor.  Returns (vertex, first ray, second ray, degrees), the
    rays as unit vectors, or None for lines that never meet.
    """
    (ax, ay), (bx, by), (cx, cy), (dx, dy) = [p[:2] for p in points[:4]]
    ux, uy = bx - ax, by - ay
    vx, vy = dx - cx, dy - cy
    cross = ux * vy - uy * vx
    if abs(cross) < 1e-12:
        return None
    t = ((cx - ax) * vy - (cy - ay) * vx) / cross
    vertex = (ax + ux * t, ay + uy * t)
    off = (list(offset) + [0.0, 0.0])[:2]
    rays = []
    for x, y in ((ux, uy), (vx, vy)):
        length = math.hypot(x, y) or 1.0
        x, y = x / length, y / length
        if x * off[0] + y * off[1] < 0:
            x, y = -x, -y
        rays.append((x, y))
    (r1x, r1y), (r2x, r2y) = rays
    degrees = abs(math.degrees(math.atan2(r1x * r2y - r1y * r2x,
                                          r1x * r2x + r1y * r2y)))
    return vertex, rays[0], rays[1], degrees


def dimension_line(note: "Annotation"):
    """Where a linear or aligned dimension's line runs, and its label sits.

    (a, b, label): the two ends of the dimension line and the middle of
    its value, all in the view's own millimetres.  The painter draws from
    this and the sheet picks the label up by it, so they cannot disagree.
    """
    p1, p2 = note.points[0], note.points[1]
    ox, oy = (list(note.offset) + [0.0, 0.0])[:2]
    along = 0.0
    if note.kind == LINEAR:
        across = (note.axis == "x" if note.axis else
                  abs(p2[0] - p1[0]) >= abs(p2[1] - p1[1]))
        if across:
            a, b = (p1[0], p1[1] + oy), (p2[0], p1[1] + oy)
            along = ox if note.axis else 0.0
        else:
            a, b = (p1[0] + ox, p1[1]), (p1[0] + ox, p2[1])
            along = oy if note.axis else 0.0
    else:
        dx, dy = p2[0] - p1[0], p2[1] - p1[1]
        length = math.hypot(dx, dy) or 1.0
        nx, ny = -dy / length, dx / length
        a = (p1[0] + nx * oy, p1[1] + ny * oy)
        b = (p2[0] + nx * oy, p2[1] + ny * oy)
        along = ox if note.axis == "aligned" else 0.0
    span = math.hypot(b[0] - a[0], b[1] - a[1]) or 1.0
    if note.kind == LINEAR:
        # along the page's own axis, whichever end was picked first: the
        # tool measures it that way, and a dimension picked right to left
        # used to slide its value the opposite way to the mouse
        flat = abs(b[1] - a[1]) < 1e-12
        ux, uy = (1.0, 0.0) if flat else (0.0, 1.0)
    else:
        ux, uy = (b[0] - a[0]) / span, (b[1] - a[1]) / span
    label = ((a[0] + b[0]) / 2.0 + ux * along,
             (a[1] + b[1]) / 2.0 + uy * along)
    return a, b, label


# ISO 129: the first dimension line 10 mm clear of the outline, each
# further one 7 mm beyond the last (on paper)
FIRST_ROW = 10.0
ROW_STEP = 7.0


def row_snap(note: "Annotation", box, paper_scale: float = 1.0,
             reach: float = 1.5, rows: int = 6):
    """For a linear dimension being dragged: the shift, across its line,
    that puts the line on one of ISO 129's rows round the view's outline
    ``box`` (x0, y0, x1, y1 in the view's millimetres), when it is within
    ``reach`` of one; and the row line as (a, b) for a guide.  None when
    no row is that near.  ``paper_scale`` turns paper millimetres into
    the view's own (they are the same when the view is drawn 1:1 on the
    sheet's own millimetres)."""
    if note.kind != LINEAR or len(note.points) < 2 or box is None:
        return None
    a, b, _label = dimension_line(note)
    horizontal = abs(b[1] - a[1]) < 1e-9
    k = 1 if horizontal else 0
    at = a[k]
    lo, hi = (box[1], box[3]) if horizontal else (box[0], box[2])
    best = None
    for i in range(rows):
        gap = (FIRST_ROW + ROW_STEP * i) * paper_scale
        for line in (lo - gap, hi + gap):
            d = line - at
            if abs(d) <= reach * paper_scale and (best is None or
                                                   abs(d) < abs(best[0])):
                best = (d, line)
    if best is None:
        return None
    d, line = best
    if horizontal:
        guide = ((box[0] - 5, line), (box[2] + 5, line))
        return (0.0, d), guide
    guide = ((line, box[1] - 5), (line, box[3] + 5))
    return (d, 0.0), guide


def dragged_offset(note: "Annotation", origin: Sequence[float], dx: float,
                   dy: float) -> List[float]:
    """An annotation's offset once it is dragged (dx, dy) on the page
    from where it was.  An aligned dimension keeps its offset along and
    across its own line, so the page move is turned into those."""
    ox, oy = (list(origin) + [0.0, 0.0])[:2]
    p = note.points
    if note.kind == ALIGNED and len(p) >= 2:
        ex, ey = p[1][0] - p[0][0], p[1][1] - p[0][1]
        length = math.hypot(ex, ey) or 1.0
        ux, uy = ex / length, ey / length
        return [ox + dx * ux + dy * uy, oy - dx * uy + dy * ux]
    return [ox + dx, oy + dy]


def along_leader(note: "Annotation", wide: float, style: Style
                 ) -> Tuple[Tuple[float, float], Tuple[float, float], float]:
    """Where the value of a diameter or a radius lies along its leader, for
    one so wide: its middle on the leader, the way the leader goes, and how
    far it runs.  Never so near that it is written over the circle."""
    rim = note.points[1]
    ox, oy = (list(note.offset) + [0.0, 0.0])[:2]
    out = math.hypot(ox, oy)
    ux, uy = (ox / out, oy / out) if out > 1e-9 else (1.0, 0.0)
    middle = max(out, wide / 2.0 + style.arrow_size * 1.5)
    return ((rim[0] + ux * middle, rim[1] + uy * middle), (ux, uy),
            middle + wide / 2.0)


def label_at(note: "Annotation", style: Optional[Style] = None
             ) -> Tuple[float, float]:
    """Where an annotation's text is, in its view's own millimetres.
    ``style`` is the drawing's for dimensions; a letter is taken as 0.62 of
    its height."""
    p = note.points
    off = (list(note.offset) + [0.0, 0.0])[:2]
    if note.kind in (LINEAR, ALIGNED) and len(p) >= 2:
        return dimension_line(note)[2]
    if note.kind == ANGULAR and len(p) >= 4:
        found = between_lines(p, note.offset)
        if found is not None:
            vertex, first, second, _degrees = found
            radius = max(4.0, math.hypot(off[0], off[1]))
            start = math.atan2(first[1], first[0])
            sweep = math.atan2(first[0] * second[1] - first[1] * second[0],
                               first[0] * second[0] + first[1] * second[1])
            middle = start + sweep / 2.0
            return (vertex[0] + math.cos(middle) * (radius + 3.5),
                    vertex[1] + math.sin(middle) * (radius + 3.5))
    if note.kind in (RADIUS, DIAMETER) and len(p) >= 2:
        style = style or default_styles()["dimension"]
        wide = len(note.caption(1.0, style)) * 0.62 * (
            note.size or style.text_height)
        return along_leader(note, wide, style)[0]
    if note.kind == ORDINATE and note.axis and len(p) >= 2:
        # the end of its leader, where its value is written
        if note.axis == "x":
            return (p[1][0], p[1][1] + off[1])
        return (p[1][0] + off[0], p[1][1])
    if not p:
        return (off[0], off[1])
    return (p[0][0] + off[0], p[0][1] + off[1])


def _trim(value: float) -> str:
    text = "%.2f" % value
    return text.rstrip("0").rstrip(".") if "." in text else text


# ------------------------------------------------------------------ sheets


# the kind of table that says what was typed into it
TABLE = "table"


def row_said(row, column: str) -> bool:
    return bool(row.value(column).strip())


@dataclass
class PartsList:
    """A table of what the sheet's assembly is made of.

    It holds where the table goes and which columns it shows, not the rows
    themselves: the rows are read from the assembly every time the drawing
    is rebuilt, so a component added upstairs turns up here without anybody
    having to remember to come and add it.
    """

    id: int = 0
    view: int = 0               # which view's model it lists; 0 is the base
    x: float = 0.0              # the corner it grows from, in sheet mm
    y: float = 0.0
    corner: str = "bottom-right"        # which corner (x, y) is
    columns: List[str] = field(default_factory=lambda: list(bom.DEFAULT_COLUMNS))
    widths: Dict[str, float] = field(default_factory=dict)
    row_height: float = 8.0
    text_height: float = 3.0
    heading: bool = True
    recurse: bool = False       # count the parts inside sub-assemblies
    # a column no width was given for is as wide as what is in it
    auto_width: bool = True
    # Inventor's Table Wrapping: past this many rows the list carries on
    # in another section beside the first, headings and all; 0 never
    wrap_rows: int = 0
    # "parts", or "holes" for Inventor's Hole Table: every hole seen end
    # on in the view, tagged, with where it is from ``datum``, a point in
    # the view's own millimetres
    kind: str = "parts"
    datum: List[float] = field(default_factory=lambda: [0.0, 0.0])
    # the datum is the outline's lower left corner, wherever that goes
    datum_corner: bool = False
    # filled in by a rebuild
    rows: List[Any] = field(default_factory=list)
    error: str = ""
    # a line over the whole table, and what its columns are called where
    # that is not their usual name
    title: str = ""
    titles: Dict[str, str] = field(default_factory=dict)
    heading_below: bool = False
    # the column its rows are put in order of, "" for the order the
    # assembly has them in, and whether the items are then counted afresh
    sort: str = ""
    descending: bool = False
    renumber: bool = False

    infer_fasteners: bool = True  # legacy hole tables suggest a screw by diameter

    # written to the file only where they say something
    SAID = ("title", "titles", "heading_below", "sort", "descending",
            "renumber")

    def sections(self) -> List[List[Any]]:
        """The rows, in the sections the table is drawn in, the first
        section first."""
        rows = list(self.rows)
        if self.wrap_rows <= 0 or len(rows) <= self.wrap_rows:
            return [rows]
        n = self.wrap_rows
        return [rows[i:i + n] for i in range(0, len(rows), n)]

    def heading_of(self, column: str) -> str:
        """What a column is called on this table."""
        return self.titles.get(column) or bom.heading(column)

    def arrange(self) -> None:
        """The rows put in the order asked for, 9 before 10, those with
        nothing to go by last."""
        if not self.sort or self.kind != "parts":
            return

        def key(row):
            return [(0, float(p), "") if p.replace(".", "", 1).isdigit()
                    else (1, 0.0, p) for p in re.findall(
                        r"\d+(?:\.\d+)?|\D+",
                        row.value(self.sort).strip().lower())]
        named = [r for r in self.rows if row_said(r, self.sort)]
        rest = [r for r in self.rows if not row_said(r, self.sort)]
        self.rows = sorted(named, key=key, reverse=self.descending) + rest
        if self.renumber:
            for n, row in enumerate(self.rows, 1):
                row.item = n

    def cells(self) -> List[List[str]]:
        """What it shows, headings first, for a spreadsheet."""
        return ([[self.heading_of(c) for c in self.columns]]
                if self.heading else []) + [
            [self.said(row, c) for c in self.columns] for row in self.rows]

    # the style lengths are written in, put here by the drawing
    writes = None

    def said(self, row, column: str) -> str:
        """What a row says in a column, its lengths as the sheet has
        them."""
        text = row.value(column)
        if not drawunits.inches(self.writes) or not text:
            return text
        if column in ("length", "total_length"):
            each = float(row.extra.get("Length", 0) or 0) * (
                row.quantity if column == "total_length" else 1)
            return drawunits.length(each, self.writes) + " in"
        if self.kind == "holes":
            if column in ("prop:XDIM", "prop:YDIM"):
                try:
                    return drawunits.read_off(float(text), self.writes)
                except ValueError:
                    return text
            if column == "prop:DESCRIPTION":
                return drawunits.words(text, self.writes)
        return text

    @classmethod
    def of_cells(cls, headings: Sequence[str], rows: Sequence[Sequence[str]],
                 **kw) -> "PartsList":
        """A general table: whatever is typed into it."""
        wide = max([len(headings)] + [len(r) for r in rows] + [1])
        columns = [bom.PROP + "c%d" % (n + 1) for n in range(wide)]
        named = [str(h).strip() for h in headings]
        table = cls(kind=TABLE, columns=columns, corner="top-left",
                    heading=any(named), **kw)
        table.titles = {c: h for c, h in zip(columns, named) if h}
        table.rows = [bom.Row(item=n + 1, extra={
            c[len(bom.PROP):]: str(v).strip() for c, v in zip(columns, r)
            if str(v).strip()}) for n, r in enumerate(rows)]
        return table

    def section_width(self) -> float:
        return sum(self.column_width(c) for c in self.columns)

    def width(self) -> float:
        return self.section_width() * len(self.sections())

    def column_width(self, column: str) -> float:
        if column in self.widths:
            return float(self.widths[column])
        default = bom.DEFAULT_WIDTHS.get(column, 30.0)
        if not self.auto_width:
            return float(default)
        # as wide as the widest thing in it, heading included, but never
        # narrower than a number needs nor wider than a third of an A3
        words = [self.heading_of(column)] if self.heading else []
        words += [self.said(row, column) for row in self.rows]
        longest = max((len(str(w)) for w in words), default=0)
        # the drawing lettering runs about 0.8 of its height a letter
        fit = longest * self.text_height * 0.8 + 4.0
        return float(min(140.0, max(10.0, fit)))

    def height(self) -> float:
        longest = max((len(rows) for rows in self.sections()), default=0)
        lines = longest + (1 if self.heading else 0)
        return (max(1, lines) + bool(self.title)) * self.row_height

    def origin(self) -> Tuple[float, float]:
        """The bottom-left of the table, whichever corner was placed."""
        w, h = self.width(), self.height()
        x = self.x - w if "right" in self.corner else self.x
        y = self.y if "bottom" in self.corner else self.y - h
        return (x, y)

    def box(self) -> Tuple[float, float, float, float]:
        x, y = self.origin()
        return (x, y, x + self.width(), y + self.height())

    def to_dict(self) -> Dict[str, Any]:
        return {"id": self.id, "view": self.view, "x": self.x, "y": self.y,
                "corner": self.corner, "columns": list(self.columns),
                "widths": dict(self.widths), "row_height": self.row_height,
                "text_height": self.text_height, "heading": self.heading,
                "recurse": self.recurse, "auto_width": self.auto_width,
                "wrap_rows": self.wrap_rows, "kind": self.kind,
                **{k: getattr(self, k) for k in self.SAID
                   if getattr(self, k)},
                "infer_fasteners": self.infer_fasteners,
                "datum": [float(c) for c in self.datum[:2]],
                **({"datum_corner": True} if self.datum_corner else {}),
                # written out so a drawing opened away from its models can
                # still show the list it had when it was last built
                "rows": [r.to_dict() for r in self.rows]}

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "PartsList":
        base = cls()
        return cls(id=int(d.get("id", 0)), view=int(d.get("view", 0)),
                   x=float(d.get("x", 0.0)), y=float(d.get("y", 0.0)),
                   corner=str(d.get("corner", base.corner)),
                   columns=[str(c) for c in d.get("columns", base.columns)]
                   or list(base.columns),
                   widths={str(k): float(v)
                           for k, v in (d.get("widths") or {}).items()},
                   row_height=float(d.get("row_height", base.row_height)),
                   text_height=float(d.get("text_height", base.text_height)),
                   heading=bool(d.get("heading", True)),
                   recurse=bool(d.get("recurse", False)),
                   # a list saved before columns fitted their words keeps
                   # the widths it was drawn with
                   auto_width=bool(d.get("auto_width", False)),
                   wrap_rows=int(d.get("wrap_rows", 0) or 0),
                   kind=str(d.get("kind", "parts") or "parts"),
                   title=str(d.get("title", "") or ""),
                   titles={str(k): str(v) for k, v
                           in (d.get("titles") or {}).items()},
                   heading_below=bool(d.get("heading_below", False)),
                   sort=str(d.get("sort", "") or ""),
                   descending=bool(d.get("descending", False)),
                   renumber=bool(d.get("renumber", False)),
                   infer_fasteners=bool(d.get("infer_fasteners", True)),
                   datum=[float(c) for c in (d.get("datum")
                                             or [0.0, 0.0])[:2]],
                   datum_corner=bool(d.get("datum_corner", False)),
                   rows=[bom.Row.from_dict(r) for r in d.get("rows", [])])


@dataclass
class RevisionRow:
    """One line of a revision table: what changed, when, and who said so."""

    rev: str = "A"
    description: str = ""
    date: str = ""
    approved: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {"rev": self.rev, "description": self.description,
                "date": self.date, "approved": self.approved}

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "RevisionRow":
        return cls(rev=str(d.get("rev", "A")),
                   description=str(d.get("description", "")),
                   date=str(d.get("date", "")),
                   approved=str(d.get("approved", "")))


REVISION_COLUMNS = (("rev", "REV", 12.0), ("description", "DESCRIPTION", 70.0),
                    ("date", "DATE", 24.0), ("approved", "APPROVED", 24.0))


def next_revision(rev: str) -> str:
    """The revision after this one: A, B ... Z, AA; 1, 2, 3 for numbers."""
    rev = (rev or "").strip()
    if not rev:
        return "A"
    if rev.isdigit():
        return str(int(rev) + 1)
    letters = list(rev.upper())
    i = len(letters) - 1
    while i >= 0:
        if letters[i] != "Z":
            letters[i] = chr(ord(letters[i]) + 1)
            return "".join(letters)
        letters[i] = "A"
        i -= 1
    return "A" + "".join(letters)


@dataclass
class RevisionTable:
    """Inventor's Revision Table: where the table sits on a sheet.

    The rows belong to the drawing, not the sheet, as Inventor's do with
    the table scoped to the entire drawing: every sheet that shows a
    table shows the same history.  It hangs from its top right corner,
    in the top right of the sheet, and grows down as revisions are added.
    """

    id: int = 0
    x: float = 0.0
    y: float = 0.0
    row_height: float = 7.0
    text_height: float = 2.5
    title: str = ""
    columns: List[str] = field(default_factory=lambda: [
        k for k, _h, _w in REVISION_COLUMNS])
    # how wide the description is, the one column that needs room
    description: float = 70.0
    newest_first: bool = False

    def shown(self) -> List[Tuple[str, str, float]]:
        """The columns it has: key, heading and width."""
        return [(k, h, self.description if k == "description" else w)
                for k, h, w in REVISION_COLUMNS if k in self.columns] \
            or list(REVISION_COLUMNS)

    def width(self) -> float:
        return sum(w for _k, _h, w in self.shown())

    def box(self, rows: int) -> Tuple[float, float, float, float]:
        height = (rows + 1 + bool(self.title)) * self.row_height
        return (self.x - self.width(), self.y - height, self.x, self.y)

    def to_dict(self) -> Dict[str, Any]:
        return {"id": self.id, "x": self.x, "y": self.y,
                "row_height": self.row_height,
                "text_height": self.text_height,
                "columns": list(self.columns),
                "description": self.description,
                **({"title": self.title} if self.title else {}),
                **({"newest_first": True} if self.newest_first else {})}

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "RevisionTable":
        return cls(id=int(d.get("id", 0)), x=float(d.get("x", 0.0)),
                   y=float(d.get("y", 0.0)),
                   row_height=float(d.get("row_height", 7.0)),
                   text_height=float(d.get("text_height", 2.5)),
                   title=str(d.get("title", "") or ""),
                   columns=[str(c) for c in d.get("columns") or
                            [k for k, _h, _w in REVISION_COLUMNS]],
                   description=float(d.get("description", 70.0)),
                   newest_first=bool(d.get("newest_first", False)))


@dataclass
class DrawingSketch:
    """A sketch drawn on a drawing, as Inventor's: lines, arcs, text and the
    rest, on the sheet, or on a view, with which it then moves. A view's
    sketch is measured from the view's middle, a sheet's from the sheet's
    bottom left."""

    id: int = 0
    name: str = "Sketch1"
    view: int = 0                   # 0: on the sheet itself
    sketch: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {"id": self.id, "name": self.name, "view": self.view,
                "sketch": self.sketch}

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "DrawingSketch":
        return cls(id=int(d.get("id", 0)), name=str(d.get("name", "Sketch")),
                   view=int(d.get("view", 0)),
                   sketch=dict(d.get("sketch") or {}))

    def drawn(self):
        """Its pieces and texts in its own millimetres, as a title block
        sketch gives them."""
        holder = TitleBlock(sketch=self.sketch)
        return holder.drawn()

    def pictures(self):
        """Its pictures, in its own millimetres."""
        return sketch_pictures(self.sketch)


@dataclass
class PaperPanel:
    """A rounded background behind drawing views, in sheet millimeters."""

    x: float
    y: float
    width: float
    height: float
    colour: str

    def to_dict(self) -> Dict[str, Any]:
        return {"x": self.x, "y": self.y, "width": self.width,
                "height": self.height, "colour": self.colour}

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "PaperPanel":
        return cls(float(data["x"]), float(data["y"]), float(data["width"]),
                   float(data["height"]), str(data["colour"]))


@dataclass
class Sheet:
    """One page, with everything on it."""

    id: int = 0
    name: str = "Sheet1"
    size: str = "A3"
    orientation: str = LANDSCAPE
    custom: List[float] = field(default_factory=lambda: [420.0, 297.0])
    border: str = "Standard"        # names a Border resource, "" for none
    title_block: str = "Standard"   # names a TitleBlock resource
    field_values: Dict[str, str] = field(default_factory=dict)
    views: List[View] = field(default_factory=list)
    annotations: List[Annotation] = field(default_factory=list)
    parts_lists: List[PartsList] = field(default_factory=list)
    sketches: List[DrawingSketch] = field(default_factory=list)
    revision_tables: List[RevisionTable] = field(default_factory=list)
    panels: List[PaperPanel] = field(default_factory=list)
    # still in the drawing, but not drawn, exported or counted; which
    # sheets are is what a drawing state keeps (core.drawingstates)
    suppressed: bool = False

    def sketch_origin(self, item: DrawingSketch) -> Tuple[float, float]:
        """Where a sketch's 0, 0 is on the sheet: its view's middle, or
        the sheet's corner."""
        view = self.view(item.view) if item.view else None
        return (view.x, view.y) if view is not None else (0.0, 0.0)

    def extent(self) -> Tuple[float, float]:
        return sheet_extent(self.size, self.orientation, self.custom)

    def view(self, view_id: int) -> Optional[View]:
        return next((v for v in self.views if v.id == view_id), None)

    def children_of(self, view_id: int) -> List[View]:
        return [v for v in self.views if v.parent == view_id]

    def base_view(self) -> Optional[View]:
        """The view the {Model.*} fields speak for: the first base on it."""
        return next((v for v in self.views if v.kind == BASE), None)

    def annotations_for(self, view_id: int) -> List[Annotation]:
        return [a for a in self.annotations if a.view == view_id]

    def parts_list(self, list_id: int) -> Optional["PartsList"]:
        return next((p for p in self.parts_lists if p.id == list_id), None)

    def to_dict(self) -> Dict[str, Any]:
        return {"id": self.id, "name": self.name, "size": self.size,
                "orientation": self.orientation, "custom": list(self.custom),
                "border": self.border, "title_block": self.title_block,
                "field_values": dict(self.field_values),
                **({"suppressed": True} if self.suppressed else {}),
                **({"panels": [p.to_dict() for p in self.panels]} if self.panels else {}),
                "views": [v.to_dict() for v in self.views],
                "annotations": [a.to_dict() for a in self.annotations],
                "parts_lists": [p.to_dict() for p in self.parts_lists],
                "sketches": [s.to_dict() for s in self.sketches],
                **({"revision_tables": [t.to_dict()
                                        for t in self.revision_tables]}
                   if self.revision_tables else {})}

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "Sheet":
        return cls(id=int(d.get("id", 0)), name=str(d.get("name", "Sheet1")),
                   size=str(d.get("size", "A3")),
                   orientation=str(d.get("orientation", LANDSCAPE)),
                   custom=[float(v) for v in d.get("custom", [420.0, 297.0])],
                   border=str(d.get("border", "Standard")),
                   title_block=str(d.get("title_block", "Standard")),
                   field_values={str(k): str(v) for k, v
                                 in (d.get("field_values") or {}).items()},
                   suppressed=bool(d.get("suppressed", False)),
                   panels=[PaperPanel.from_dict(p) for p in d.get("panels", [])],
                   views=[View.from_dict(v) for v in d.get("views", [])],
                   annotations=[Annotation.from_dict(a)
                                for a in d.get("annotations", [])],
                   parts_lists=[PartsList.from_dict(p)
                                for p in d.get("parts_lists", [])],
                   sketches=[DrawingSketch.from_dict(s)
                             for s in d.get("sketches", [])],
                   revision_tables=[RevisionTable.from_dict(t)
                                    for t in d.get("revision_tables") or []])


# ------------------------------------------------------------- the document


class DrawingDocument:
    """A drawing: sheets of views generated from models it does not own."""

    doc_type = fileformat.DRAWING

    def __init__(self) -> None:
        self.format_version = FORMAT_VERSION
        self.units = "mm"
        # what the sizes on it are written in, mm or in (see drawunits).
        # Not ``units``: old files say in there, over millimetres
        self.size_unit = SIZE_UNIT
        self.standard = "ISO"
        self.properties: Dict[str, str] = {
            "Title": "", "Author": "", "Company": "", "Revision": "A",
            "Date": "", "CheckedBy": "", "Tolerances": "",
        }
        # a new drawing already knows who is drawing it
        prefs.prefs().stamp(self.properties, "Author")
        self.rules = RuleSet()
        self.params = ParameterTable()
        self.styles: Dict[str, Style] = default_styles()
        self.borders: Dict[str, Border] = {"Standard": Border()}
        self.title_blocks: Dict[str, TitleBlock] = titleblocks.shipped()
        self.sheets: List[Sheet] = []
        self.states = DrawingStates()
        # the revision history, shown by any sheet's revision table
        self.revisions: List[RevisionRow] = []
        self.active_sheet: int = 0

        self.path = ""
        # one made from a model and not saved yet: the file it is meant to
        # be, beside the model and named as it is
        self.place = ""
        self.created = fileformat.now()
        self.modified = False
        self.thumbnail: Optional[bytes] = None
        self.material = "Generic"
        self.density = 1.0
        # pictures on the drawing's sketches and title blocks, PNG bytes by
        # hash, kept in the file once however many sheets show them
        self.images: Dict[str, bytes] = {}
        # its own copies of the symbols that are on it, by name
        self.symbols: Dict[str, Dict[str, Any]] = {}

        # what each referenced file looked like when its views were generated
        self.hashes: Dict[str, str] = {}
        self.shape = None            # a drawing has no 3D body of its own
        self.last_report = DrawingReport()

        self._next_id = 1
        self._undo: List[str] = []
        self._redo: List[str] = []

    # ------------------------------------------------------------ identity

    @property
    def title(self) -> str:
        if self.path or self.place:
            return os.path.splitext(os.path.basename(
                self.path or self.place))[0]
        return "Drawing%d" % getattr(self, "untitled", 1)

    @property
    def base_dir(self) -> str:
        where = self.path or self.place
        return os.path.dirname(os.path.abspath(where)) if where else ""

    @property
    def angle(self) -> str:
        return STANDARDS.get(self.standard, FIRST_ANGLE)

    def new_id(self) -> int:
        i = self._next_id
        self._next_id += 1
        return i

    # -------------------------------------------------------------- sheets

    def sheet(self, sheet_id: int) -> Optional[Sheet]:
        return next((s for s in self.sheets if s.id == sheet_id), None)

    def active(self) -> Optional[Sheet]:
        """The sheet in front: never a suppressed one."""
        chosen = self.sheet(self.active_sheet)
        if chosen is not None and not chosen.suppressed:
            return chosen
        live = self.live_sheets()
        return live[0] if live else chosen

    def live_sheets(self) -> List[Sheet]:
        """The sheets that are there in this state: every one that is not
        suppressed, in order.  What is drawn, exported and counted."""
        return [s for s in self.sheets if not s.suppressed]

    def settle_active_sheet(self) -> None:
        """If the sheet in front has been suppressed, the nearest one that
        has not is in front instead: the next, else the one before."""
        at = next((i for i, s in enumerate(self.sheets)
                   if s.id == self.active_sheet), None)
        if at is not None and not self.sheets[at].suppressed:
            return
        order = (self.sheets[at:] + self.sheets[:at][::-1]
                 if at is not None else self.sheets)
        nearest = next((s for s in order if not s.suppressed), None)
        if nearest is not None:
            self.active_sheet = nearest.id

    def suppress_sheets(self, ids, suppressed: bool = True) -> int:
        """Suppress these sheets, or bring them back, in the active state;
        how many changed.  Refused when it would leave no sheet at all."""
        wanted = set(ids)
        if suppressed and not any(s.id not in wanted
                                  for s in self.live_sheets()):
            raise ValueError("one sheet has to stay: a drawing with every "
                             "sheet suppressed has nothing to show")
        changed = 0
        for sheet in self.sheets:
            if sheet.id in wanted and sheet.suppressed != suppressed:
                sheet.suppressed = suppressed
                changed += 1
        if changed:
            self.settle_active_sheet()
            self.modified = True
        return changed

    def unique_sheet_name(self, base: str = "Sheet") -> str:
        taken = {s.name for s in self.sheets}
        i = 1
        while "%s%d" % (base, i) in taken:
            i += 1
        return "%s%d" % (base, i)

    def add_sheet(self, size: str = "A3", orientation: str = LANDSCAPE,
                  name: str = "") -> Sheet:
        sheet = Sheet(id=self.new_id(), name=name or self.unique_sheet_name(),
                      size=size, orientation=orientation)
        sheet.custom = list(SHEET_SIZES.get(size, (420.0, 297.0)))
        # a further sheet carries the border and title block of the one in
        # front, as Inventor's does; the first has the newest there is
        current = self.active()
        if current is not None:
            sheet.border = current.border
            sheet.title_block = current.title_block
        elif MODERN in self.title_blocks:
            sheet.title_block = MODERN
        self.sheets.append(sheet)
        if not self.active_sheet:
            self.active_sheet = sheet.id
        self.modified = True
        return sheet

    def remove_sheet(self, sheet_id: int) -> bool:
        """Drop a sheet, refusing to leave the drawing with none."""
        if len(self.sheets) <= 1:
            return False
        if not any(s.id != sheet_id for s in self.live_sheets()):
            return False
        self.sheets = [s for s in self.sheets if s.id != sheet_id]
        if self.active_sheet == sheet_id and self.sheets:
            self.active_sheet = self.live_sheets()[0].id
        self.modified = True
        return True

    def move_sheet(self, sheet_id: int, to: int) -> None:
        order = [s.id for s in self.sheets]
        if sheet_id not in order:
            return
        at = order.index(sheet_id)
        sheet = self.sheets.pop(at)
        self.sheets.insert(max(0, min(len(self.sheets), to)), sheet)
        self.modified = True

    def duplicate_sheet(self, sheet_id: int) -> Optional[Sheet]:
        original = self.sheet(sheet_id)
        if original is None:
            return None
        copied = Sheet.from_dict(original.to_dict())
        copied.id = self.new_id()
        copied.name = self.unique_sheet_name()
        copied.suppressed = False
        # every view and annotation needs an id of its own, and the views'
        # parent links have to be rewritten to the copies
        remap: Dict[int, int] = {}
        for view in copied.views:
            remap[view.id] = self.new_id()
        for view in copied.views:
            view.id = remap[view.id]
            view.parent = remap.get(view.parent, 0)
        for note in copied.annotations:
            note.id = self.new_id()
            note.view = remap.get(note.view, 0)
        self.sheets.append(copied)
        self.modified = True
        return copied

    # --------------------------------------------------------------- views

    def add_view(self, sheet: Sheet, view: View) -> View:
        view.id = self.new_id()
        if not view.name:
            view.name = self.unique_view_name(sheet, view.kind)
        sheet.views.append(view)
        self.modified = True
        return view

    def unique_view_name(self, sheet: Sheet, kind: str) -> str:
        stem = {BASE: "View", PROJECTED: "View", SECTION: "Section",
                DETAIL: "Detail", AUXILIARY: "Auxiliary"}.get(kind, "View")
        taken = {v.name for v in sheet.views}
        i = 1
        while "%s%d" % (stem, i) in taken:
            i += 1
        return "%s%d" % (stem, i)

    def next_letter(self) -> str:
        """The next free label letter for a section or detail, across sheets."""
        used = {v.letter for s in self.sheets for v in s.views if v.letter}
        for code in range(ord("A"), ord("Z") + 1):
            if chr(code) not in used:
                return chr(code)
        return "A"

    def remove_view(self, sheet: Sheet, view_id: int,
                    children: bool = True) -> List[int]:
        """Delete a view, and by default everything derived from it."""
        gone: List[int] = []
        queue = [view_id]
        while queue:
            current = queue.pop()
            gone.append(current)
            if children:
                queue.extend(v.id for v in sheet.children_of(current))
        sheet.views = [v for v in sheet.views if v.id not in gone]
        sheet.annotations = [a for a in sheet.annotations
                             if a.view not in gone]
        # anything orphaned by a partial delete becomes a view in its own
        # right rather than a child pointing at nothing
        for view in sheet.views:
            if view.parent in gone:
                view.parent = 0
        self.modified = True
        return gone

    def view_scale(self, sheet: Sheet, view: View) -> float:
        """A view's scale, following the chain up to whoever sets one."""
        seen = set()
        current: Optional[View] = view
        while current is not None and current.id not in seen:
            if current.scale > 0:
                return current.scale
            seen.add(current.id)
            current = sheet.view(current.parent)
        return 1.0

    def view_display(self, sheet: Sheet, view: View) -> str:
        seen = set()
        current: Optional[View] = view
        while current is not None and current.id not in seen:
            if current.display:
                return current.display
            seen.add(current.id)
            current = sheet.view(current.parent)
        return VISIBLE_ONLY

    def view_model(self, sheet: Sheet, view: View) -> Optional[View]:
        """The base view a derived one ultimately takes its model from."""
        seen = set()
        current: Optional[View] = view
        while current is not None and current.id not in seen:
            if current.kind == BASE:
                return current
            seen.add(current.id)
            current = sheet.view(current.parent)
        return None

    # ---------------------------------------------------------- annotations

    def add_annotation(self, sheet: Sheet, note: Annotation) -> Annotation:
        note.id = self.new_id()
        sheet.annotations.append(note)
        self.modified = True
        return note

    def remove_annotation(self, sheet: Sheet, note_id: int) -> None:
        sheet.annotations = [a for a in sheet.annotations if a.id != note_id]
        self.modified = True

    # ----------------------------------------------------------- parts lists

    def add_revision_table(self, sheet: Sheet) -> RevisionTable:
        """Inventor's Revision table, hung in the top right of the sheet,
        inside the border.  A drawing with no history yet starts it with
        the revision it already says it is, as its first row."""
        table = RevisionTable(id=self.new_id())
        width, height = sheet.extent()
        border = self.borders.get(sheet.border)
        if border is not None:
            frame = border.frame(width, height)
            table.x, table.y = frame[2], frame[3]
        else:
            table.x, table.y = width - 10.0, height - 10.0
        sheet.revision_tables.append(table)
        if not self.revisions:
            self.revisions.append(RevisionRow(
                rev=self.properties.get("Revision", "") or "A",
                description="Initial release",
                date=time.strftime("%Y-%m-%d")))
        self.modified = True
        return table

    def add_revision(self, description: str = "",
                     approved: str = "") -> RevisionRow:
        """The next revision, today, and the drawing's own revision with
        it, so the title block's REV reads the newest row."""
        last = self.revisions[-1].rev if self.revisions else ""
        row = RevisionRow(rev=next_revision(last), description=description,
                          date=time.strftime("%Y-%m-%d"), approved=approved)
        self.revisions.append(row)
        self.properties["Revision"] = row.rev
        self.modified = True
        return row

    def add_parts_list(self, sheet: Sheet, table: PartsList) -> PartsList:
        table.id = self.new_id()
        if not table.view:
            base = sheet.base_view()
            table.view = base.id if base else 0
        sheet.parts_lists.append(table)
        self.sync_units()
        self.modified = True
        return table

    def remove_parts_list(self, sheet: Sheet, list_id: int) -> None:
        sheet.parts_lists = [p for p in sheet.parts_lists if p.id != list_id]
        self.modified = True

    def sync_units(self) -> None:
        """What writes a size told what to write it in: the dimension
        style, also one just taken from a standard, and the tables."""
        style = self.styles.get("dimension")
        if style is None:
            style = self.styles["dimension"] = \
                default_styles()["dimension"]
        style.unit = self.size_unit
        style.bare = self.standard.upper().startswith(("ANSI", "ASME"))
        for sheet in self.sheets:
            for table in sheet.parts_lists:
                table.writes = style

    def rows_for(self, sheet: Sheet, table: PartsList) -> List[Any]:
        """The table's rows as they stand, whether or not it has been built.

        A drawing opened without its models still has to draw its parts
        list, so the rows generated last time are kept on the table and
        used until a rebuild replaces them.
        """
        return list(table.rows)

    def used_symbols(self) -> Dict[str, Dict[str, Any]]:
        """The symbols that stand on some sheet, to be saved with it."""
        used = {n.text for s in self.sheets for n in s.annotations
                if n.kind == OWN}
        return {k: v for k, v in self.symbols.items() if k in used}

    def balloon_number(self, sheet: Sheet, note: Annotation) -> int:
        """Which item number a balloon should be showing.

        Read from whichever parts list on the sheet counts its component,
        so renumbering the list renumbers the balloons and nobody has to
        keep the two in step by hand.
        """
        if note.kind != BALLOON or not note.component:
            return note.item
        return self.item_of(sheet, note.component) or note.item

    def item_of(self, sheet: Sheet, component: str) -> int:
        """A file's item number in the sheet's parts list, or 0."""
        for table in sheet.parts_lists:
            if table.kind != "parts":
                continue
            row = bom.row_for_key(table.rows, component)
            if row is not None:
                return row.item
        return 0

    def balloon_numbers(self, sheet: Sheet, note: Annotation) -> List[int]:
        """A balloon's own number and those attached to it."""
        return [self.balloon_number(sheet, note)] + [
            self.item_of(sheet, c) for c in note.attached]

    # ------------------------------------------------------------ references

    @property
    def components(self) -> List[ComponentRef]:
        out, seen = [], set()
        for sheet in self.sheets:
            for view in sheet.views:
                if view.kind != BASE or not view.ref.path:
                    continue
                key = os.path.normcase(view.ref.path)
                if key not in seen:
                    seen.add(key)
                    out.append(view.ref)
        return out

    def broken_links(self, base_dir: Optional[str] = None):
        base = base_dir if base_dir is not None else self.base_dir
        if not base:
            return []
        return fileformat.check_links(
            self.components, base,
            allowed=(fileformat.PART, fileformat.ASSEMBLY))

    # ------------------------------------------------------- serialisation

    def to_dict(self) -> Dict[str, Any]:
        states = self.states.to_dict(self)
        return {
            "format_version": self.format_version,
            "units": self.units,
            "rules": self.rules.to_list(),
            **({"size_unit": self.size_unit}
               if self.size_unit != SIZE_UNIT else {}),
            "standard": self.standard,
            "properties": dict(self.properties),
            "parameters": self.params.to_list(),
            "styles": {k: v.to_dict() for k, v in self.styles.items()},
            "resources": {
                "borders": {k: v.to_dict() for k, v in self.borders.items()},
                "title_blocks": {k: v.to_dict()
                                 for k, v in self.title_blocks.items()},
                **({"symbols": self.used_symbols()}
                   if self.used_symbols() else {}),
            },
            "sheets": [s.to_dict() for s in self.sheets],
            "active_sheet": self.active_sheet,
            **({"states": states} if states else {}),
            "next_id": self._next_id,
            "material": self.material,
            "hashes": dict(self.hashes),
            "components": [r.to_dict() for r in self.components],
            **({"revisions": [r.to_dict() for r in self.revisions]}
               if self.revisions else {}),
        }

    def load_dict(self, data: Dict[str, Any]) -> None:
        self.format_version = int(data.get("format_version", FORMAT_VERSION))
        self.place = str(data.get("place") or self.place)
        self.units = str(data.get("units", "mm"))
        said = str(data.get("size_unit", SIZE_UNIT))
        self.size_unit = said if said in drawunits.UNITS else SIZE_UNIT
        self.standard = str(data.get("standard", "ISO"))
        self.properties = {str(k): str(v) for k, v
                           in (data.get("properties") or {}).items()}
        trusted = self.rules.trusted
        self.rules.load(data.get("rules"))
        self.rules.trusted = trusted
        self.params = ParameterTable()
        self.params.load(data.get("parameters", []))

        self.styles = default_styles()
        for key, raw in (data.get("styles") or {}).items():
            self.styles[str(key)] = Style.from_dict(raw)

        resources = data.get("resources") or {}
        borders = resources.get("borders") or {}
        self.borders = ({str(k): Border.from_dict(v)
                         for k, v in borders.items()}
                        or {"Standard": Border()})
        blocks = resources.get("title_blocks") or {}
        self.title_blocks = ({str(k): TitleBlock.from_dict(v)
                              for k, v in blocks.items()}
                             or {"Standard": standard_title_block()})

        from . import symbols
        self.symbols = {str(k): symbols.clean(v) for k, v
                        in (resources.get("symbols") or {}).items()}

        self.sheets = [Sheet.from_dict(s) for s in data.get("sheets", [])]
        if not self.sheets:
            self.add_sheet()
        self.active_sheet = int(data.get("active_sheet", 0)) or self.sheets[0].id
        self.states.load_dict(data.get("states"))
        if not self.live_sheets():
            self.sheets[0].suppressed = False
        self.settle_active_sheet()
        self.material = str(data.get("material", "Generic"))
        self.hashes = {str(k): str(v) for k, v
                       in (data.get("hashes") or {}).items()}
        self.revisions = [RevisionRow.from_dict(r)
                          for r in data.get("revisions") or []]

        known = [0]
        for sheet in self.sheets:
            known.append(sheet.id)
            known.extend(v.id for v in sheet.views)
            known.extend(a.id for a in sheet.annotations)
            known.extend(t.id for t in sheet.revision_tables)
        self._next_id = max(int(data.get("next_id", 1)), max(known) + 1)
        self.sync_units()

    def mass_properties(self) -> Dict[str, Any]:
        """A drawing has no solid of its own, so it has no mass."""
        return {}

    def property_rows(self) -> List[Tuple[str, str]]:
        """What the properties panel shows instead of mass and volume."""
        report = self.last_report
        sheet = self.active()
        live = len(self.live_sheets())
        views_total = sum(len(s.views) for s in self.sheets)
        notes = sum(len(s.annotations) for s in self.sheets)
        rows = [
            ("Standard", "%s (%s angle)" % (self.standard, self.angle)),
            ("Sheets", str(len(self.sheets)) if live == len(self.sheets)
             else "%d of %d" % (live, len(self.sheets))),
            ("Views", str(views_total)),
            ("Annotations", str(notes)),
            ("Models", str(len(self.components))),
        ]
        if sheet is not None:
            width, height = sheet.extent()
            rows.insert(1, ("Sheet", "%s  %.0f x %.0f mm"
                            % (sheet.name, width, height)))
        if report.stale:
            rows.append(("Out of date", "%d view(s)" % len(report.stale)))
        if report.missing:
            rows.append(("Missing models", str(len(report.missing))))
        return rows

    def snapshot(self) -> str:
        data = self.to_dict()
        if self.place and not self.path:
            # what its views refer to is written from there: brought back
            # after a crash, it still has to find them
            data["place"] = self.place
        return json.dumps(data)

    # ------------------------------------------------------------ edit stack

    def push_undo(self, state: Optional[str] = None) -> None:
        """A step to come back to: the drawing as it is, or as it was in a
        snapshot taken before a change that could have been refused."""
        state = state or self.snapshot()
        # the same state twice is one step, not two presses for nothing
        if not self._undo or self._undo[-1] != state:
            self._undo.append(state)
        del self._undo[:-200]
        self._redo.clear()
        unsaved.step_kept(self, state)

    @property
    def can_undo(self) -> bool:
        return bool(self._undo)

    @property
    def can_redo(self) -> bool:
        return bool(self._redo)

    def undo(self) -> bool:
        if not self._undo:
            return False
        self._redo.append(self.snapshot())
        self._restore(self._undo.pop())
        return True

    def redo(self) -> bool:
        if not self._redo:
            return False
        self._undo.append(self.snapshot())
        self._restore(self._redo.pop())
        return True

    def _restore(self, snapshot: str) -> None:
        """Go back to a snapshot, keeping every view's drawn lines that it
        did not change: undoing a dimension should not mean projecting the
        whole sheet again."""
        kept = {}
        for sheet in self.sheets:
            for view in sheet.views:
                if view.projection is not None:
                    kept[view.id] = (json.dumps(view.to_dict(),
                                                sort_keys=True),
                                     view.projection)
        self.load_dict(json.loads(snapshot))
        for sheet in self.sheets:
            for view in sheet.views:
                held = kept.get(view.id)
                if held is not None and held[0] == json.dumps(
                        view.to_dict(), sort_keys=True):
                    view.projection = held[1]
        self.modified = True

    # -------------------------------------------------------------- files

    CACHE_NAME = "cache.json"

    def cache_dict(self) -> Dict[str, Any]:
        """Every generated projection, so the file opens without the models."""
        out: Dict[str, Any] = {}
        for sheet in self.sheets:
            for view in sheet.views:
                # a draft is never kept: the file would open rough
                if view.projection is not None and view.projection.ok \
                        and not getattr(view, "draft", False):
                    out[str(view.id)] = view.projection.to_dict()
        return {"views": out}

    def load_cache(self, data: Dict[str, Any]) -> None:
        views = (data or {}).get("views") or {}
        for sheet in self.sheets:
            for view in sheet.views:
                raw = views.get(str(view.id))
                if raw:
                    view.projection = hlr.Projection.from_dict(raw)

    def save(self, path: Optional[str] = None,
             thumbnail: Optional[bytes] = None) -> str:
        from .. import APP_NAME, __version__

        path = path or self.path
        if not path:
            raise ValueError("no path given")

        base = os.path.dirname(os.path.abspath(
            fileformat.ensure_extension(path, self.doc_type)))
        from .views import note_age
        note_age(self)
        self._rebase(base)

        written = fileformat.write(
            path, self.doc_type, self.to_dict(), units=self.units,
            thumbnail=thumbnail if thumbnail is not None else self.thumbnail,
            created=self.created,
            application="%s %s" % (APP_NAME, __version__),
            references=[r.to_dict() for r in self.components],
            extra={self.CACHE_NAME: self.cache_dict()},
            blobs=self.image_blobs(),
        )
        self.path = written
        self.modified = False
        unsaved.note_saved(self)
        return written

    @classmethod
    def load(cls, path: str) -> "DrawingDocument":
        data = fileformat.read(path, expected_type=fileformat.DRAWING)
        doc = cls()
        doc.path = os.path.abspath(path)
        doc.created = data.manifest.created
        doc.units = data.manifest.units
        doc.load_dict(data.geometry)
        doc.thumbnail = data.thumbnail
        doc.images = {name[:-4]: blob for name, blob
                      in (data.blobs or {}).items() if name.endswith(".png")}
        doc.load_cache(data.extra.get(cls.CACHE_NAME) or {})
        doc.modified = False
        return doc

    # ------------------------------------------------------------ pictures

    def add_image(self, data: bytes) -> str:
        """A picture's PNG bytes kept with the drawing; the hash a sketch
        refers to it by."""
        import hashlib
        key = hashlib.sha1(data).hexdigest()
        self.images[key] = data
        return key

    def used_images(self) -> set:
        """The hashes of every picture some sketch or title block shows."""
        wanted = set()
        for block in self.title_blocks.values():
            wanted.update(p.image for p in block.pictures())
        for sheet in self.sheets:
            for item in sheet.sketches:
                wanted.update(p.image for p in item.pictures())
        return wanted

    def image_blobs(self) -> Dict[str, bytes]:
        """The pictures still shown, for the file; one taken off every
        sketch is not saved."""
        return {key + ".png": self.images[key] for key in self.used_images()
                if key in self.images}

    def _rebase(self, base: str) -> None:
        """Rewrite every reference relative to where the drawing now lives."""
        if not base:
            return
        old = self.base_dir
        for sheet in self.sheets:
            for view in sheet.views:
                if view.kind != BASE or not view.ref.path:
                    continue
                absolute = (view.ref.resolve(old) if old
                            else (view.ref.path
                                  if os.path.isabs(view.ref.path) else None))
                if absolute:
                    view.ref.path = fileformat.relative_path(absolute, base)


def beside(model: str) -> str:
    """Where the drawing of a model goes: next to it, by the same name."""
    return os.path.splitext(os.path.abspath(model))[0] \
        + fileformat.extension_for(fileformat.DRAWING)


def paired(model: str) -> str:
    """The drawing of that name next to a model, or "" for none."""
    where = beside(model) if model else ""
    return where if where and os.path.isfile(where) else ""


def properties_for(doc: "DrawingDocument", sheet: Sheet,
                   model: Optional[Dict[str, str]] = None
                   ) -> Dict[str, str]:
    """Everything a title block field can ask for, on this sheet.

    The {Model.*} half is whatever the caller resolved from the sheet's
    first base view, because that is the model the sheet is about.  The rest
    the drawing knows on its own.
    """
    # counted as they are there: a suppressed sheet has no number, and the
    # others are numbered as if it were not in the drawing
    live = doc.live_sheets()
    index = next((i for i, s in enumerate(live) if s.id == sheet.id), None)
    angle = ("Third angle" if doc.angle == THIRD_ANGLE else "First angle")
    base = sheet.base_view()
    scale = doc.view_scale(sheet, base) if base is not None else 1.0

    out: Dict[str, str] = {
        "Drawing.Title": doc.properties.get("Title", "") or doc.title,
        "Drawing.Author": doc.properties.get("Author", ""),
        "Drawing.Company": doc.properties.get("Company", ""),
        "Drawing.Revision": doc.properties.get("Revision", ""),
        "Drawing.Date": doc.properties.get("Date", "")
                        or time.strftime("%Y-%m-%d"),
        "Drawing.FileName": os.path.basename(doc.path) if doc.path else "",
        "Drawing.CheckedBy": doc.properties.get("CheckedBy", ""),
        "Drawing.Tolerances": doc.properties.get("Tolerances", ""),
        SYMBOL_KEY: doc.angle,
        "Sheet.Name": sheet.name,
        "Drawing.State": ("" if doc.states.active == PRIMARY_STATE
                          else doc.states.active),
        # one from an old inch template says in until it is updated
        "Drawing.Units": (doc.size_unit if doc.size_unit != SIZE_UNIT
                          else doc.units),
        "Drawing.Projection": angle,
        "Sheet.Number": str(index + 1) if index is not None else "-",
        "Sheet.Count": str(len(live)),
        "Sheet.Size": sheet.size,
        "Sheet.Scale": scale_text(scale),
        "Sheet.Standard": doc.standard,
    }
    for key in PROPERTY_KEYS:
        out.setdefault(key, "")
    # and anything else the drawing's own properties hold, by its name
    for key, value in doc.properties.items():
        out.setdefault("Drawing." + key, value)
    out.update({k: v for k, v in (model or {}).items() if v})
    # whatever the user typed into this sheet's own fields wins over all of
    # it: a prompted field is an answer, not a suggestion
    out.update({k: v for k, v in sheet.field_values.items() if v})
    return out


def fill_properties(text: str, values: Dict[str, str]) -> str:
    """Text with the properties standing in it filled in, as Inventor's
    Format Text does: ``Part <Model.PartNumber>, <Model.Mass>`` reads
    ``Part 26-011, 412.0 g``. A name that is no property stays as typed."""
    if "<" not in text:
        return text
    out, rest = [], text
    while "<" in rest:
        head, _sep, tail = rest.partition("<")
        key, close, after = tail.partition(">")
        out.append(head)
        name, _colon, places = key.partition(":")
        if close and name.split(".", 1)[0] in ("Model", "Drawing", "Sheet"):
            out.append(_with_places(values.get(name, ""), places))
        else:
            out.append("<" + key + close)
        rest = after if close else ""
    out.append(rest)
    return "".join(out)


def _with_places(value: str, places: str) -> str:
    """A property's value with its number written to so many decimals:
    <Model.Mass:1> reads 412.3 g for 412.31 g.  Anything not a number,
    or no places asked for, as it is."""
    if not places.strip().isdigit():
        return value
    head = value.strip()
    number, rest = "", head
    for i, ch in enumerate(head):
        if ch.isdigit() or ch in ".-+":
            number += ch
        else:
            rest = head[i:]
            break
    else:
        rest = ""
    try:
        return "%.*f%s" % (int(places), float(number), rest)
    except ValueError:
        return value


def resolve_field(item: TextField, values: Dict[str, str],
                  sheet: Optional[Sheet] = None) -> str:
    """The text a field actually shows."""
    if item.kind == STATIC:
        return fill_properties(item.text, values)
    if item.kind == PROMPTED:
        if sheet is not None and item.name in sheet.field_values:
            return sheet.field_values[item.name]
        return item.value or item.text
    return values.get(item.text, "") or item.value


@dataclass
class DrawingReport:
    """What happened the last time the views were generated."""

    ok: bool = True
    generated: int = 0
    cached: int = 0
    stale: List[str] = field(default_factory=list)
    # the files that changed since the lines were drawn, and those of them
    # that are not there any more
    behind: List[str] = field(default_factory=list)
    lost: List[str] = field(default_factory=list)
    # for a drawing from before 0.6.9, which cannot tell: the files written
    # after it
    maybe: List[str] = field(default_factory=list)
    missing: List[str] = field(default_factory=list)
    errors: List[str] = field(default_factory=list)
    duration: float = 0.0

    @property
    def message(self) -> str:
        if self.missing:
            return "%d view(s) cannot find their model" % len(self.missing)
        if self.errors:
            return "%d view(s) could not be drawn" % len(self.errors)
        if self.stale:
            return ("%d view(s) are out of date - press Update"
                    % len(self.stale))
        bits = []
        if self.generated:
            bits.append("%d view(s) generated" % self.generated)
        if self.cached:
            bits.append("%d from cache" % self.cached)
        return ", ".join(bits) or "Empty drawing - place a base view"


_HASHED: Dict[str, Tuple[int, int, str]] = {}


def file_hash(path: str) -> str:
    """A cheap fingerprint of a model file, to notice it has changed.

    Asked for every view on every rebuild, so it is only worked out again
    when the file's date or size says it might have changed: reading a
    big model in full for each of a sheet's views was most of a rebuild.
    """
    try:
        info = os.stat(path)
    except OSError:
        return ""
    key = os.path.normcase(os.path.abspath(path))
    held = _HASHED.get(key)
    if held is not None and held[0] == info.st_mtime_ns \
        and held[1] == info.st_size:
        return held[2]
    try:
        with open(path, "rb") as handle:
            digest = hashlib.blake2b(handle.read(),
                                     digest_size=16).hexdigest()
    except OSError:
        return ""
    _HASHED[key] = (info.st_mtime_ns, info.st_size, digest)
    return digest
