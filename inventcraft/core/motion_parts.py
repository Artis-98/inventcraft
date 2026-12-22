"""More of the parts library's drawn content: what goes with aluminium
extrusions, linear motion, and stand-ins for what a machine carries.

The sizes are the nominal ones the makers share, typed in: check a rail's
or a bracket's holes against its maker's drawing before ordering.
"""
from __future__ import annotations

import math
from typing import Any, Dict, List

from . import kernel
from .content import _Part, _chamfered, _turned
from .document import Document
from .features import CUT, JOIN, ExtrudeFeature
from .ports import BORE, FACE, SHAFT, Port
from .sketch import Sketch, SketchPlane

ALU = "Motion/Aluminium Extrusion"
LINEAR = "Motion/Linear Guides"
LOADS = "Stand-Ins"


def _on(b: _Part, name: str, origin, normal, x, draw, depth: float,
        operation: str = JOIN, down: bool = False) -> None:
    """An extrude off any plane."""
    sketch = Sketch(SketchPlane(origin, normal, x, name=name), name
                    + " Sketch")
    draw(sketch)
    held = b._sketch(name, sketch)
    solid = ExtrudeFeature(name=name)
    solid.sketch_id = held.id
    solid.distance = "%g" % depth
    solid.operation, solid.reversed = operation, down
    b.doc.add_feature(solid)


def _ring(points):
    def draw(s: Sketch) -> None:
        for i, p in enumerate(points):
            s.add_line(p, points[(i + 1) % len(points)])
    return draw


def _rect(x0, y0, x1, y1):
    return _ring([(x0, y0), (x1, y0), (x1, y1), (x0, y1)])


# ------------------------------------------------- with the extrusions


def corner_bracket(doc: Document, d: Dict[str, float], length: float) -> None:
    """A cast corner bracket: one leg lies on the XY plane along +X, the
    other on the YZ plane up +Z, a web down each side."""
    b = _Part(doc)
    a, w, t, web = d["leg"], d["wide"] / 2.0, d["thick"], d["web"]
    _on(b, "Legs", (0.0, -w, 0.0), (0.0, 1.0, 0.0), (1.0, 0.0, 0.0),
        # this plane's y looks down
        _ring([(0, 0), (a, 0), (a, -t), (t, -t), (t, -a), (0, -a)]), 2 * w)
    for name, y in (("Web", -w), ("Other Web", w - web)):
        _on(b, name, (0.0, y, 0.0), (0.0, 1.0, 0.0), (1.0, 0.0, 0.0),
            _ring([(t / 2, -t / 2), (a, -t / 2), (a, -t), (t, -a),
                   (t / 2, -a)]), web)
    at = d["at"]
    b.holes("Hole", t, [(at, 0.0)], d["hole"], t)
    _on(b, "Upright Hole", (t, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0),
        lambda s: s.add_circle((0.0, at), d["hole"] / 2.0), t, CUT, True)
    doc.material = "Aluminium 6061"


def end_cap(doc: Document, d: Dict[str, float], length: float) -> None:
    """A plastic cap for a rail's end, the end's face on the XY plane and
    the pegs down the cores."""
    b = _Part(doc)
    w, h, c = d["b"], d["h"], d["cell"]
    b.extrude("Cap", 0.0, _rect(-w / 2, -h / 2, w / 2, h / 2), d["thick"])
    pegs = [((i + 0.5) * c - w / 2, (j + 0.5) * c - h / 2)
            for i in range(int(round(w / c)))
            for j in range(int(round(h / c)))]

    def draw(s: Sketch) -> None:
        for p in pegs:
            s.add_circle(p, d["peg"] / 2.0)
    b.extrude("Pegs", 0.0, draw, d["reach"], JOIN, down=True)
    doc.material = "PA12 (Nylon)"
    doc.ports = [Port("seat", FACE, (0.0, 0.0, 0.0), (0.0, 0.0, -1.0), 0.0)]


def joining_plate(doc: Document, d: Dict[str, float], length: float) -> None:
    """A flat plate lying on the XY plane over the slots of the rails it
    joins: a row of cells along +X and, but for the straight one, more up
    +Y from the first (L) or the middle (T)."""
    b = _Part(doc)
    c, n, up, at = d["cell"], int(d["along"]), int(d["up"]), int(d["from"])
    x0, x1, y0 = -c / 2, (n - 0.5) * c, -c / 2
    if up:
        left, right = (at - 0.5) * c, (at + 0.5) * c
        points = [(x0, y0), (x1, y0), (x1, c / 2), (right, c / 2),
                  (right, (up + 0.5) * c), (left, (up + 0.5) * c),
                  (left, c / 2), (x0, c / 2)]
    else:
        points = [(x0, y0), (x1, y0), (x1, c / 2), (x0, c / 2)]
    points = [p for i, p in enumerate(points)
              if math.dist(p, points[i - 1]) > 1e-6]
    points = [p for i, p in enumerate(points) if abs(
        (p[0] - points[i - 1][0]) * (points[(i + 1) % len(points)][1] - p[1])
        - (p[1] - points[i - 1][1]) * (points[(i + 1) % len(points)][0]
                                       - p[0])) > 1e-6]
    b.polygon("Plate", 0.0, points, d["thick"])
    b.holes("Holes", d["thick"], [(i * c, 0.0) for i in range(n)] + [
        (at * c, (j + 1) * c) for j in range(up)], d["hole"], d["thick"])
    doc.material = "Aluminium 5754"


def gusset(doc: Document, d: Dict[str, float], length: float) -> None:
    """A triangular plate over a corner, lying on the XY plane: its long
    edges along +X and +Y."""
    b = _Part(doc)
    c, n = d["cell"], int(d["along"])
    s0, s1 = -c / 2, (n - 0.5) * c
    b.polygon("Plate", 0.0, [(s0, s0), (s1, s0), (s1, c / 2), (c / 2, s1),
                             (s0, s1)], d["thick"])
    b.holes("Holes", d["thick"], [(i * c, 0.0) for i in range(n)] + [
        (0.0, i * c) for i in range(1, n)], d["hole"], d["thick"])
    doc.material = "Aluminium 5754"


def hinge_leaf(doc: Document, d: Dict[str, float], length: float) -> None:
    """One leaf of a hinge, two alike making the pair: its plate on the XY
    plane along +X, its pin along Y. The other goes on turned half round
    about Z, their pin bores in line."""
    b = _Part(doc)
    w, t, r = d["wide"], d["thick"], d["knuckle"] / 2.0
    reach, gap = d["reach"], 0.2
    q = w / 4.0
    # two knuckles of the four: turned half round, they are the others
    pair = [(-w / 2, -q - gap), (0.0, q - gap)]
    b.extrude("Leaf", 0.0, _rect(r + 0.5, -w / 2, reach, w / 2), t)
    for k, (y0, y1) in enumerate(pair):
        b.extrude("Arm %d" % (k + 1), 0.0, _rect(0.0, y0, r + 1.0, y1), t)
        _on(b, "Knuckle %d" % (k + 1), (0.0, y0, 0.0), (0.0, 1.0, 0.0),
            (1.0, 0.0, 0.0), lambda s: s.add_circle((0.0, -r), r), y1 - y0)
    _on(b, "Pin Bore", (0.0, -w / 2, 0.0), (0.0, 1.0, 0.0), (1.0, 0.0, 0.0),
        lambda s: s.add_circle((0.0, -r), d["pin"] / 2.0), w, CUT)
    b.holes("Holes", t, [(d["at"], -w / 4), (d["at"], w / 4)], d["hole"], t)
    doc.material = "Aluminium 6061"
    doc.ports = [Port("pin", BORE, (0.0, -w / 2, r), (0.0, -1.0, 0.0),
                      d["pin"])]


def foot(doc: Document, d: Dict[str, float], length: float) -> None:
    """A levelling foot: its stud up +Z into a rail's tapped end from the
    XY plane, where its nut sits; the pad below."""
    b = _Part(doc)
    deep = d["pad_h"] + d["nut_h"] + d["neck"]
    b.disc("Pad", -deep, d["pad"], d["pad_h"])
    b.disc("Neck", -deep + d["pad_h"], d["d"], d["neck"])
    across = d["across"] / math.sqrt(3.0)
    b.polygon("Nut", -d["nut_h"], [
        (across * math.cos(math.radians(60 * k)),
         across * math.sin(math.radians(60 * k))) for k in range(6)],
        d["nut_h"])
    b.disc("Stud", 0.0, d["d"], d["stud"])
    doc.material = "Steel, Mild"
    doc.properties["Height"] = "%g" % deep
    doc.ports = [
        Port("stud", SHAFT, (0.0, 0.0, 0.0), (0.0, 0.0, -1.0), d["d"],
             root=True),
        Port("floor", FACE, (0.0, 0.0, -deep), (0.0, 0.0, -1.0), 0.0)]


def eccentric_spacer(doc: Document, d: Dict[str, float], length: float
                     ) -> None:
    """The spacer a V-wheel's preload is set by: a boss that turns in the
    plate's hole, below the XY plane, and a hexagon above it with the bore
    off centre. Turn it about the boss and the wheel moves."""
    b = _Part(doc)
    across = d["across"] / math.sqrt(3.0)
    b.polygon("Hexagon", 0.0, [
        (across * math.cos(math.radians(60 * k)),
         across * math.sin(math.radians(60 * k))) for k in range(6)],
        d["high"])

    def boss(s: Sketch) -> None:
        s.add_circle((0.0, 0.0), d["boss"] / 2.0)
    b.extrude("Boss", 0.0, boss, d["boss_h"], JOIN, down=True)
    b.holes("Bore", d["high"], [(d["off"], 0.0)], d["bore"],
            d["high"] + d["boss_h"])
    doc.material = "Steel, Stainless 304"
    doc.properties["Adjustment"] = "%g" % (2 * d["off"])
    doc.ports = [
        Port("boss", SHAFT, (0.0, 0.0, 0.0), (0.0, 0.0, -1.0), d["boss"],
             root=True),
        Port("bore", BORE, (d["off"], 0.0, d["high"]), (0.0, 0.0, 1.0),
             d["bore"]),
        Port("under", BORE, (d["off"], 0.0, -d["boss_h"]), (0.0, 0.0, -1.0),
             d["bore"])]


def smooth_idler(doc: Document, d: Dict[str, float], length: float) -> None:
    """A smooth flanged idler for a belt, standing on the XY plane."""
    b = _Part(doc)
    f, w = 1.0, d["width"] + 0.5
    b.disc("Flange", 0.0, d["od"] + 5.0, f, d["bore"])
    b.disc("Rim", f, d["od"], w, d["bore"])
    b.disc("Top Flange", f + w, d["od"] + 5.0, f, d["bore"])
    doc.material = "Aluminium 6061"
    top = 2 * f + w
    doc.ports = [
        Port("bore", BORE, (0.0, 0.0, 0.0), (0.0, 0.0, -1.0), d["bore"]),
        Port("top", BORE, (0.0, 0.0, top), (0.0, 0.0, 1.0), d["bore"])]
    doc.properties["Belt Diameter"] = "%g" % d["od"]
    doc.properties["Belt Width"] = "%g" % d["width"]
    doc.properties["Belt Height"] = "%g" % (top / 2.0)


# --------------------------------------------------------- linear guides


def linear_rail(doc: Document, d: Dict[str, float], length: float) -> None:
    """A profile rail along +X, its foot on the XY plane, its holes
    counterbored from the top."""
    b = _Part(doc)
    w, h, p = d["w"] / 2.0, d["h"], d["pitch"]
    _on(b, "Rail", (0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0),
        _ring([(-w, 0), (w, 0), (w, h * 0.45), (w * 0.8, h * 0.56),
               (w * 0.8, h * 0.68), (w, h * 0.79), (w, h), (-w, h),
               (-w, h * 0.79), (-w * 0.8, h * 0.68), (-w * 0.8, h * 0.56),
               (-w, h * 0.45)]), length)
    n = max(int(math.floor((length - 2 * d["edge"]) / p + 1e-6)), 0) + 1
    first = (length - (n - 1) * p) / 2.0
    spots = [(first + k * p, 0.0) for k in range(n)]
    b.holes("Holes", h, spots, d["hole"], h)
    b.holes("Counterbores", h, spots, d["head"], d["head_h"])
    doc.material = "Steel, Stainless 304"
    doc.properties["Hole Pitch"] = "%g" % p


def rail_carriage(doc: Document, d: Dict[str, float], length: float) -> None:
    """The carriage for one, drawn where it sits on a rail whose foot is
    on the XY plane: its middle at the origin, its top the table face."""
    b = _Part(doc)
    w, h, lift, rw, rh = (d["w"] / 2.0, d["h"], d["lift"], d["rail"] / 2.0,
                          d["rail_h"])
    c = 0.15                                    # clear of the rail all round
    _on(b, "Carriage", (-d["long"] / 2.0, 0.0, 0.0), (1.0, 0.0, 0.0),
        (0.0, 1.0, 0.0),
        _ring([(-w, lift), (-rw - c, lift), (-rw - c, rh + c),
               (rw + c, rh + c), (rw + c, lift), (w, lift), (w, h),
               (-w, h)]), d["long"])
    x, y = d["c"] / 2.0, d["b"] / 2.0
    b.holes("Tapped Holes", h, [(-x, -y), (x, -y), (x, y), (-x, y)],
            d["tap"], min(d["deep"], h - rh - c - 0.5))
    doc.material = "Steel, Stainless 304"
    # hollow for its balls, with plastic ends: the weight the makers give
    doc.rebuild()
    doc.density = d["grams"] / (kernel.volume(doc.shape) / 1000.0)
    doc.ports = [
        Port("table", FACE, (0.0, 0.0, h), (0.0, 0.0, 1.0), 0.0),
        Port("rail", FACE, (0.0, 0.0, 0.0), (0.0, 0.0, -1.0), 0.0)]


def smooth_rod(doc: Document, d: Dict[str, float], length: float) -> None:
    """A ground rod up +Z from the XY plane."""
    b = _Part(doc)
    b.disc("Rod", 0.0, d["d"], length)
    doc.material = "Steel, Mild"
    doc.ports = [
        Port("bottom", SHAFT, (0.0, 0.0, 0.0), (0.0, 0.0, -1.0), d["d"]),
        Port("top", SHAFT, (0.0, 0.0, length), (0.0, 0.0, 1.0), d["d"])]


def ball_bushing(doc: Document, d: Dict[str, float], length: float) -> None:
    """A linear ball bearing up +Z from the XY plane, its two ring grooves
    cut."""
    r, i, L, g = d["D"] / 2.0, d["d"] / 2.0, d["L"], d["groove"]
    at = (L - d["apart"]) / 2.0
    low = d["groove_d"] / 2.0
    _turned(doc, "Bushing", [
        (0, i), (L, i), (L, r), (L - at, r), (L - at, low),
        (L - at - g, low), (L - at - g, r), (at + g, r), (at + g, low),
        (at, low), (at, r), (0, r)])
    doc.material = "Steel, Stainless 304"
    # balls and a plastic cage inside, not solid steel
    doc.rebuild()
    doc.density = d["grams"] / (kernel.volume(doc.shape) / 1000.0)
    doc.ports = [
        Port("bore", BORE, (0.0, 0.0, 0.0), (0.0, 0.0, -1.0), d["d"]),
        Port("top", BORE, (0.0, 0.0, L), (0.0, 0.0, 1.0), d["d"])]


# ------------------------------------------------------------- stand-ins

QUARTER_TAP = 5.1                       # 1/4-20 UNC


def camera(doc: Document, d: Dict[str, float], length: float) -> None:
    """A camera and lens to size and weight, its foot on the XY plane over
    the tripod thread, looking along -Y."""
    b = _Part(doc)
    w, t, h = d["w"] / 2.0, d["t"] / 2.0, d["h"]
    b.polygon("Body", 0.0, [(x, y) for x, y in ((-w, -t), (w, -t), (w, t),
                                                (-w, t))], h)
    if d["lens"] > 0:
        _on(b, "Lens", (0.0, -t, 0.0), (0.0, -1.0, 0.0), (1.0, 0.0, 0.0),
            lambda s: s.add_circle((0.0, max(h / 2.0, d["lens"] / 2.0 + 1.0)
                                    ), d["lens"] / 2.0), d["reach"])
    if d["thread"] > 0:
        b.extrude("Tripod Thread", 0.0, lambda s: s.add_circle(
            (0.0, 0.0), QUARTER_TAP / 2.0), 6.0, CUT)
    _weigh(doc, d["grams"], 4 * w * t * h + math.pi / 4 * d["lens"] ** 2
           * d["reach"] - (math.pi / 4 * QUARTER_TAP ** 2 * 6.0
                           if d["thread"] > 0 else 0.0))
    doc.ports = [Port("tripod", BORE if d["thread"] > 0 else FACE,
                      (0.0, 0.0, 0.0), (0.0, 0.0, -1.0),
                      QUARTER_TAP if d["thread"] > 0 else 0.0)]


def load_block(doc: Document, d: Dict[str, float], length: float) -> None:
    """A weight to stand on something: a box on the XY plane."""
    b = _Part(doc)
    b.polygon("Load", 0.0, _chamfered(d["a"], d["a"] * 0.06), d["h"])
    c = d["a"] * 0.06
    _weigh(doc, d["grams"], (d["a"] ** 2 - 2 * c * c) * d["h"])
    doc.ports = [Port("seat", FACE, (0.0, 0.0, 0.0), (0.0, 0.0, -1.0), 0.0)]


def _weigh(doc: Document, grams: float, volume: float) -> None:
    """The density that makes it weigh what it is to stand for."""
    doc.density = grams / (volume / 1000.0)
    doc.properties["Stands For"] = "%g g" % grams


# ----------------------------------------------------------------- tables


def _bracket_rows() -> List[List[Any]]:
    return [["2020 M5", 20.0, 18.0, 3.0, 2.0, 11.5, 5.5],
            ["3030 M6", 30.0, 28.0, 4.0, 2.5, 17.0, 6.6],
            ["3030 M8", 30.0, 28.0, 4.0, 2.5, 17.0, 9.0],
            ["4040 M8", 40.0, 38.0, 5.0, 3.0, 22.5, 9.0],
            ["4545 M8", 45.0, 43.0, 5.0, 3.0, 25.0, 9.0]]


_CELLS = (("2020", 20.0, 3.0, 5.5), ("3030", 30.0, 4.0, 9.0),
          ("4040", 40.0, 5.0, 9.0), ("4545", 45.0, 5.0, 9.0))


def tables() -> List[Dict[str, Any]]:
    return [
        dict(id="corner-bracket", name="Corner Bracket", standard="",
             category=ALU, build=corner_bracket,
             columns=["leg", "wide", "thick", "web", "at", "hole"],
             rows=_bracket_rows()),
        dict(id="end-cap", name="Extrusion End Cap", standard="",
             category=ALU, build=end_cap,
             columns=["b", "h", "cell", "thick", "peg", "reach"],
             rows=[[name, b, h, c, t, peg, 8.0] for name, b, h, c, t, peg in (
                 ("2020", 20.0, 20.0, 20.0, 2.0, 4.0),
                 ("2040", 20.0, 40.0, 20.0, 2.0, 4.0),
                 ("2060", 20.0, 60.0, 20.0, 2.0, 4.0),
                 ("2080", 20.0, 80.0, 20.0, 2.0, 4.0),
                 ("3030", 30.0, 30.0, 30.0, 3.0, 6.6),
                 ("3060", 30.0, 60.0, 30.0, 3.0, 6.6),
                 ("4040", 40.0, 40.0, 40.0, 3.0, 6.6),
                 ("4080", 40.0, 80.0, 40.0, 3.0, 6.6),
                 ("4545", 45.0, 45.0, 45.0, 3.0, 8.3),
                 ("4590", 45.0, 90.0, 45.0, 3.0, 8.3))]),
        dict(id="joining-plate", name="Joining Plate", standard="",
             category=ALU, build=joining_plate,
             columns=["cell", "thick", "hole", "along", "up", "from"],
             rows=[["%s %s" % (cell, shape), c, t, hole, n, up, at]
                   for cell, c, t, hole in _CELLS for shape, n, up, at in (
                       ("straight", 4, 0, 0), ("L", 3, 2, 0),
                       ("T", 3, 2, 1))]),
        dict(id="extrusion-gusset", name="Extrusion Gusset", standard="",
             category=ALU, build=gusset,
             columns=["cell", "thick", "hole", "along"],
             rows=[["%s corner" % cell, c, t, hole, 3]
                   for cell, c, t, hole in _CELLS]),
        dict(id="hinge-leaf", name="Hinge Leaf", standard="", category=ALU,
             build=hinge_leaf,
             columns=["wide", "reach", "thick", "knuckle", "pin", "at",
                      "hole"],
             rows=[["2020 M5", 40.0, 24.0, 3.0, 8.0, 4.0, 14.0, 5.5],
                   ["3030 M6", 60.0, 34.0, 4.0, 10.0, 5.0, 19.0, 6.6],
                   ["4040 M8", 80.0, 44.0, 5.0, 12.0, 6.0, 24.0, 9.0],
                   ["4545 M8", 90.0, 49.0, 5.0, 12.0, 6.0, 26.5, 9.0]]),
        dict(id="levelling-foot", name="Levelling Foot", standard="",
             category=ALU, build=foot,
             columns=["d", "stud", "pad", "pad_h", "neck", "nut_h",
                      "across"],
             rows=[["M5", 5.0, 15.0, 20.0, 6.0, 3.0, 4.0, 8.0],
                   ["M6", 6.0, 20.0, 30.0, 8.0, 4.0, 5.0, 10.0],
                   ["M8", 8.0, 25.0, 40.0, 10.0, 5.0, 6.5, 13.0],
                   ["M10", 10.0, 30.0, 50.0, 12.0, 6.0, 8.0, 16.0]]),
        dict(id="eccentric-spacer", name="Eccentric Spacer", standard="",
             category=ALU, build=eccentric_spacer,
             columns=["across", "high", "bore", "off", "boss", "boss_h"],
             rows=[["M5 6 mm", 10.0, 6.0, 5.1, 0.79, 7.1, 2.5],
                   ["M5 1/4 in", 10.0, 6.35, 5.1, 0.79, 7.1, 2.5]]),
        dict(id="belt-idler", name="Smooth Belt Idler", standard="",
             category="Motion/Pulleys and Belts", build=smooth_idler,
             columns=["od", "bore", "width"],
             rows=[["12 mm on 5", 12.0, 5.0, 6.0],
                   ["12 mm on 3", 12.0, 3.0, 6.0],
                   ["18 mm on 5", 18.0, 5.0, 6.0],
                   ["18 mm on 5 10 wide", 18.0, 5.0, 10.0]]),
        dict(id="linear-rail", name="Linear Rail", standard="",
             category=LINEAR, build=linear_rail,
             columns=["w", "h", "pitch", "edge", "hole", "head", "head_h"],
             rows=[["MGN7", 7.0, 5.0, 15.0, 5.0, 2.4, 4.2, 2.3],
                   ["MGN9", 9.0, 6.5, 20.0, 5.0, 3.5, 6.0, 3.5],
                   ["MGN12", 12.0, 8.0, 25.0, 5.0, 3.5, 6.0, 4.5],
                   ["MGN15", 15.0, 10.0, 40.0, 6.0, 3.5, 6.0, 4.5]],
             lengths=[100, 150, 200, 250, 300, 350, 400, 450, 500, 600],
             default_length=300),
        dict(id="rail-carriage", name="Linear Rail Carriage", standard="",
             category=LINEAR, build=rail_carriage,
             columns=["w", "long", "h", "lift", "b", "c", "tap", "deep",
                      "rail", "rail_h", "grams"],
             rows=[["MGN7C", 17.0, 22.5, 8.0, 1.5, 12.0, 8.0, 1.6, 2.5, 7.0,
                    5.0, 10.0],
                   ["MGN7H", 17.0, 30.8, 8.0, 1.5, 12.0, 13.0, 1.6, 2.5, 7.0,
                    5.0, 15.0],
                   ["MGN9C", 20.0, 28.9, 10.0, 2.0, 15.0, 10.0, 2.5, 3.0,
                    9.0, 6.5, 16.0],
                   ["MGN9H", 20.0, 39.9, 10.0, 2.0, 15.0, 16.0, 2.5, 3.0,
                    9.0, 6.5, 26.0],
                   ["MGN12C", 27.0, 34.7, 13.0, 3.0, 20.0, 15.0, 2.5, 3.5,
                    12.0, 8.0, 34.0],
                   ["MGN12H", 27.0, 45.4, 13.0, 3.0, 20.0, 20.0, 2.5, 3.5,
                    12.0, 8.0, 54.0],
                   ["MGN15C", 32.0, 42.1, 16.0, 4.0, 25.0, 20.0, 2.5, 4.0,
                    15.0, 10.0, 59.0],
                   ["MGN15H", 32.0, 58.8, 16.0, 4.0, 25.0, 25.0, 2.5, 4.0,
                    15.0, 10.0, 92.0]]),
        dict(id="smooth-rod", name="Smooth Rod", standard="",
             category=LINEAR, build=smooth_rod, columns=["d"],
             rows=[["6 mm", 6.0], ["8 mm", 8.0], ["10 mm", 10.0],
                   ["12 mm", 12.0]],
             lengths=[100, 150, 200, 250, 300, 350, 400, 500, 600],
             default_length=300),
        dict(id="ball-bushing", name="Linear Ball Bearing", standard="",
             category=LINEAR, build=ball_bushing,
             columns=["d", "D", "L", "apart", "groove", "groove_d", "grams"],
             rows=[["LM6UU", 6.0, 12.0, 19.0, 13.5, 1.1, 11.5, 8.0],
                   ["LM8UU", 8.0, 15.0, 24.0, 17.5, 1.1, 14.3, 16.0],
                   ["LM10UU", 10.0, 19.0, 29.0, 22.0, 1.3, 18.0, 30.0],
                   ["LM12UU", 12.0, 21.0, 30.0, 23.0, 1.3, 20.0, 31.5]]),
        dict(id="camera", name="Camera Stand-In", standard="",
             category=LOADS, build=camera,
             columns=["w", "t", "h", "lens", "reach", "thread", "grams"],
             rows=[["Phone", 75.0, 8.0, 155.0, 0.0, 0.0, 0.0, 210.0],
                   ["Action camera", 70.0, 34.0, 50.0, 22.0, 5.0, 1.0,
                    155.0],
                   ["Compact", 105.0, 35.0, 62.0, 45.0, 28.0, 1.0, 300.0],
                   ["Mirrorless", 130.0, 60.0, 95.0, 72.0, 85.0, 1.0,
                    1100.0],
                   ["DSLR", 145.0, 75.0, 110.0, 84.0, 115.0, 1.0, 1800.0],
                   ["Cinema", 150.0, 140.0, 130.0, 95.0, 130.0, 1.0,
                    3500.0]],
             vendor="Weights with a middling lens: weigh yours and set its "
                    "density for a real answer"),
        dict(id="load", name="Load Stand-In", standard="", category=LOADS,
             build=load_block, columns=["a", "h", "grams"],
             rows=[["0.5 kg", 50.0, 50.0, 500.0], ["1 kg", 60.0, 60.0,
                                                   1000.0],
                   ["2 kg", 80.0, 80.0, 2000.0], ["5 kg", 120.0, 100.0,
                                                  5000.0],
                   ["10 kg", 150.0, 130.0, 10000.0],
                   ["25 kg", 200.0, 180.0, 25000.0]]),
    ]
