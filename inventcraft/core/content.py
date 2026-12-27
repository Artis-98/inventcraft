"""Machine elements for the library: motors, pulleys, lead screws, the
2020 extrusion, O-rings, springs and boards, with their ports.

Each family is a table of sizes and a builder that draws one as an
ordinary part out of sketches and features, the way the fasteners are
(fastener_parts.py), and names the ports that matter: a motor's shaft
and its mounting face, a pulley's bore, a board's mounting holes.  The
other ports are found on the body, so a motor's four mounting holes take
screws by Place Patterned without anyone naming them.

The sizes are the published ones every supplier works to: NEMA ICS 16
for the motor faces, the GT2 belt's 2 mm pitch, Tr8 lead screws, the
2020 slot profile, ISO 3601 O-rings, the boards' own drawings.  Where a
part varies by maker (a motor's body length, a board's components) the
common size is used and the length can be picked.
"""
from __future__ import annotations

import math
from typing import Any, Callable, Dict, List, Tuple

from .document import Document
from .features import CUT, JOIN, CoilFeature, ExtrudeFeature, SketchFeature
from .ports import BORE, CONNECTOR, FACE, SHAFT, Port
from .sketch import Sketch, SketchPlane

CONTENT = "content"


def _xy(z: float) -> SketchPlane:
    return SketchPlane((0.0, 0.0, z), (0.0, 0.0, 1.0), (1.0, 0.0, 0.0),
                       name="XY Plane")


def _xz() -> SketchPlane:
    return SketchPlane((0.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0),
                       name="XZ Plane")


class _Part:
    """Sketches and extrudes into a document, the fastener builder's way."""

    def __init__(self, doc: Document) -> None:
        self.doc = doc

    def _sketch(self, name: str, sketch: Sketch) -> SketchFeature:
        feature = SketchFeature(name=name + " Sketch")
        feature.sketch = sketch
        self.doc.add_feature(feature)
        return feature

    def extrude(self, name: str, z: float, draw: Callable[[Sketch], None],
                distance: float, operation: str = JOIN,
                down: bool = False) -> None:
        sketch = Sketch(_xy(z), name + " Sketch")
        draw(sketch)
        feature = self._sketch(name, sketch)
        solid = ExtrudeFeature(name=name)
        solid.sketch_id = feature.id
        solid.distance = "%g" % distance
        solid.operation = operation
        solid.reversed = down
        self.doc.add_feature(solid)

    def disc(self, name: str, z: float, diameter: float, height: float,
             hole: float = 0.0, operation: str = JOIN) -> None:
        def draw(s: Sketch) -> None:
            s.add_circle((0.0, 0.0), diameter / 2.0)
            if hole > 0:
                s.add_circle((0.0, 0.0), hole / 2.0)
        self.extrude(name, z, draw, height, operation)

    def holes(self, name: str, z: float, points, diameter: float,
              depth: float) -> None:
        def draw(s: Sketch) -> None:
            for x, y in points:
                s.add_circle((x, y), diameter / 2.0)
        self.extrude(name, z, draw, depth, CUT, down=True)

    def polygon(self, name: str, z: float, points, distance: float,
                operation: str = JOIN, holes=()) -> None:
        def draw(s: Sketch) -> None:
            n = len(points)
            for i in range(n):
                s.add_line(points[i], points[(i + 1) % n])
            for (x, y), d in holes:
                s.add_circle((x, y), d / 2.0)
        self.extrude(name, z, draw, distance, operation)


# ------------------------------------------------------------- families

def _square(a: float) -> List[Tuple[float, float]]:
    h = a / 2.0
    return [(-h, -h), (h, -h), (h, h), (-h, h)]


def _chamfered(a: float, c: float) -> List[Tuple[float, float]]:
    h = a / 2.0
    return [(-h + c, -h), (h - c, -h), (h, -h + c), (h, h - c), (h - c, h),
            (-h + c, h), (-h, h - c), (-h, -h + c)]


def nema_motor(doc: Document, d: Dict[str, float], length: float) -> None:
    """A stepper's body below the XY plane, its face on it: the pilot and
    the shaft stand up +Z."""
    b = _Part(doc)
    a, s = d["a"], d["spacing"] / 2.0
    b.polygon("Body", -length, _chamfered(a, a * 0.08), length)
    b.disc("Pilot", 0.0, d["pilot"], d["pilot_h"])
    b.disc("Shaft", d["pilot_h"], d["shaft"], d["shaft_len"])
    b.holes("Mounting Holes", 0.0, [(-s, -s), (s, -s), (s, s), (-s, s)],
            d["hole"], d["hole_depth"])
    doc.ports = [
        Port("shaft", SHAFT, (0.0, 0.0, d["pilot_h"]), (0.0, 0.0, 1.0),
             d["shaft"]),
        Port("pilot", SHAFT, (0.0, 0.0, 0.0), (0.0, 0.0, 1.0), d["pilot"]),
        Port("mount", FACE, (0.0, 0.0, 0.0), (0.0, 0.0, 1.0), 0.0),
    ]


# one GT2 groove across the rim, (along the rim, below the outside):
# 0.75 mm deep with a round bottom, about 1.2 mm wide at the rim; it
# starts above the rim so the cut is clean
_GT2_GROOVE = [(-0.62, -0.3), (-0.6, 0.0), (-0.52, 0.32), (-0.36, 0.6),
               (0.0, 0.75), (0.36, 0.6), (0.52, 0.32), (0.6, 0.0),
               (0.62, -0.3)]


def _gt2_grooves(s: Sketch, teeth: int, radius: float) -> None:
    for k in range(teeth):
        a = 2.0 * math.pi * k / teeth
        ca, sa = math.cos(a), math.sin(a)
        pts = []
        for t, depth in _GT2_GROOVE:
            r = radius - depth
            pts.append((r * ca - t * sa, r * sa + t * ca))
        n = len(pts)
        for i in range(n):
            s.add_line(pts[i], pts[(i + 1) % n])


def gt2_pulley(doc: Document, d: Dict[str, float], length: float) -> None:
    """A GT2 pulley, hub down on the XY plane: hub, flange, the toothed
    band at its outside diameter with a groove for every tooth, flange."""
    b = _Part(doc)
    teeth, bore = d["teeth"], d["bore"]
    pitch_d = teeth * 2.0 / math.pi
    outside = pitch_d - 0.508
    flange = outside + 4.0
    hub_h, band = d["hub_h"], d["width"] + 0.5
    hub = d["hub"] if d["hub"] > 0 else min(outside, flange) - 1.0
    z = 0.0
    if hub_h > 0:
        b.disc("Hub", z, hub, hub_h, bore)
        z += hub_h
    b.disc("Flange", z, flange, 1.0, bore)
    z += 1.0
    b.disc("Teeth", z, outside, band, bore)
    b.extrude("Tooth Grooves", z + band,
              lambda s: _gt2_grooves(s, int(teeth), outside / 2.0),
              band, CUT, down=True)
    z += band
    b.disc("Top Flange", z, flange, 1.0, bore)
    z += 1.0
    doc.ports = [
        Port("bore", BORE, (0.0, 0.0, 0.0), (0.0, 0.0, -1.0), bore),
        Port("top", BORE, (0.0, 0.0, z), (0.0, 0.0, 1.0), bore),
    ]
    doc.properties["Pitch Diameter"] = "%.3f" % pitch_d
    doc.properties["Belt Teeth"] = "%d" % teeth
    doc.properties["Belt Width"] = "%g" % d["width"]
    # where the belt's middle runs, from the XY plane
    doc.properties["Belt Height"] = "%g" % (z - 1.0 - band / 2.0)


def _turned(doc: Document, name: str, outline) -> None:
    """A solid turned about Z from its section, points (z, radius)."""
    from .features import RevolveFeature

    sketch = Sketch(_xz(), name + " Sketch")
    for i, p in enumerate(outline):
        sketch.add_line(p, outline[(i + 1) % len(outline)])
    held = SketchFeature(name=name + " Sketch")
    held.sketch = sketch
    doc.add_feature(held)
    solid = RevolveFeature(name=name)
    solid.sketch_id = held.id
    solid.axis = "X"
    solid.operation = JOIN
    doc.add_feature(solid)


def v_wheel(doc: Document, d: Dict[str, float], length: float) -> None:
    """A V-slot wheel on its two bearings, about the XY plane: the
    chamfered rim runs in the V of a slot."""
    r, w, c = d["od"] / 2.0, d["width"] / 2.0, d["chamfer"]
    b, hub, reach = d["bore"] / 2.0, d["bearing"] / 2.0, d["over"] / 2.0
    _turned(doc, "Wheel", [
        (-reach, b), (reach, b), (reach, hub), (w, hub), (w, r - c),
        (w - c, r), (c - w, r), (-w, r - c), (-w, hub), (-reach, hub)])
    doc.material = "PC"
    doc.ports = [
        Port("bore", BORE, (0.0, 0.0, -reach), (0.0, 0.0, -1.0), d["bore"]),
        Port("top", BORE, (0.0, 0.0, reach), (0.0, 0.0, 1.0), d["bore"]),
    ]
    # how far its axis runs from the rail's face, the V's sides touching
    doc.properties["Axis From Rail"] = "%g" % d["stand"]


def t_nut(doc: Document, d: Dict[str, float], length: float) -> None:
    """A slot nut, its neck's top on the XY plane, the slot along Y."""
    b = _Part(doc)
    n, w, h, k, c = (d["neck"] / 2.0, d["wide"] / 2.0, d["high"],
                     d["neck_h"], d["chamfer"])
    sketch = Sketch(SketchPlane((0.0, d["long"] / 2.0, 0.0), (0.0, 1.0, 0.0),
                                (0.0, 0.0, 1.0), name="XZ Plane"),
                    "Nut Sketch")
    # the sketch's x is Z, its y is X
    outline = [(0.0, -n), (-k, -n), (-k, -w), (c - h, -w), (-h, c - w),
               (-h, w - c), (c - h, w), (-k, w), (-k, n), (0.0, n)]
    for i, p in enumerate(outline):
        sketch.add_line(p, outline[(i + 1) % len(outline)])
    held = b._sketch("Nut", sketch)
    solid = ExtrudeFeature(name="Nut")
    solid.sketch_id = held.id
    solid.distance = "%g" % d["long"]
    solid.reversed = True
    doc.add_feature(solid)
    b.holes("Tapped Hole", 0.0, [(0.0, 0.0)], d["tap"], h)
    doc.material = "Steel, Mild"
    doc.ports = [
        Port("bore", BORE, (0.0, 0.0, 0.0), (0.0, 0.0, 1.0), d["tap"]),
        Port("seat", FACE, (0.0, 0.0, -k), (0.0, 0.0, 1.0), 0.0),
    ]


def heat_insert(doc: Document, d: Dict[str, float], length: float) -> None:
    """A brass insert melted into a printed part: its mouth on the XY
    plane, its body below.  Drawn at the size of the hole it goes in, as
    the knurl outside that is in the plastic it has pushed aside."""
    b = _Part(doc)
    b.disc("Insert", -d["length"], d["hole"], d["length"], d["tap"])
    doc.material = "Brass"
    doc.properties["Hole Diameter"] = "%g" % d["hole"]
    doc.properties["Hole Depth"] = "%g" % (d["length"] + 1.0)
    doc.ports = [
        Port("bore", BORE, (0.0, 0.0, 0.0), (0.0, 0.0, 1.0), d["tap"]),
        Port("seat", FACE, (0.0, 0.0, 0.0), (0.0, 0.0, 1.0), 0.0),
    ]


# how a GT2 belt sits about its pitch line: the land the teeth stand on is
# 0.254 inside it, the back 0.376 outside
BELT_IN, BELT_OUT = 0.254, 0.376


def gt2_belt(doc: Document, teeth1: float, teeth2: float, centre: float,
             width: float) -> None:
    """A closed belt round two pulleys, the first about the origin and the
    second ``centre`` along X, its middle on the XY plane.  The band only:
    five hundred teeth would be drawn for nothing."""
    r1, r2 = teeth1 / math.pi, teeth2 / math.pi
    if centre <= r1 + r2:
        raise ValueError("the pulleys run into each other at %g mm" % centre)
    lean = math.asin((r1 - r2) / centre)

    def loop(s: Sketch, off: float) -> None:
        a, b = r1 + off, r2 + off
        # where the straight runs leave each pulley
        up, down = math.pi / 2 - lean, lean - math.pi / 2
        at = lambda x, r, t: (x + r * math.cos(t), r * math.sin(t))  # noqa: E731
        s.add_line(at(0.0, a, up), at(centre, b, up))
        s.add_line(at(0.0, a, down), at(centre, b, down))
        s.add_arc((0.0, 0.0), a, up, 2 * math.pi + down)
        s.add_arc((centre, 0.0), b, down, up)

    def draw(s: Sketch) -> None:
        loop(s, BELT_OUT)
        loop(s, -BELT_IN)
    _Part(doc).extrude("Belt", -width / 2.0, draw, width)
    doc.material = "Rubber, EPDM"
    doc.ports = [
        Port("first", BORE, (0.0, 0.0, width / 2.0), (0.0, 0.0, 1.0),
             2 * (r1 - BELT_IN)),
        Port("second", BORE, (centre, 0.0, width / 2.0), (0.0, 0.0, 1.0),
             2 * (r2 - BELT_IN)),
    ]


def lead_screw(doc: Document, d: Dict[str, float], length: float) -> None:
    """A trapezoidal lead screw, its rod from the XY plane up +Z."""
    b = _Part(doc)
    b.disc("Rod", 0.0, d["d"], length)
    doc.ports = [
        Port("bottom", SHAFT, (0.0, 0.0, 0.0), (0.0, 0.0, -1.0), d["d"]),
        Port("top", SHAFT, (0.0, 0.0, length), (0.0, 0.0, 1.0), d["d"]),
    ]
    doc.properties["Lead"] = "%g" % d["lead"]


def lead_nut(doc: Document, d: Dict[str, float], length: float) -> None:
    """The flanged nut for it: flange on the XY plane, body below."""
    b = _Part(doc)
    b.disc("Flange", 0.0, d["flange"], d["flange_h"], d["d"])
    b.disc("Body", -d["body_h"], d["body"], d["body_h"], d["d"])
    r = d["pcd"] / 2.0
    b.holes("Flange Holes", d["flange_h"],
            [(r * math.cos(k * math.pi / 2), r * math.sin(k * math.pi / 2))
             for k in range(4)], d["hole"], d["flange_h"])
    doc.ports = [
        Port("bore", BORE, (0.0, 0.0, d["flange_h"]), (0.0, 0.0, 1.0),
             d["d"]),
        Port("mount", FACE, (0.0, 0.0, 0.0), (0.0, 0.0, -1.0), 0.0),
    ]


def extrusion(doc: Document, d: Dict[str, float], length: float) -> None:
    """A slotted aluminium extrusion along +Z from the XY plane."""
    b = _Part(doc)
    from .frames import slot_profile
    outline = slot_profile(d["a"], d["opening"], d["lip"], d["cavity"],
                           d["web"], d["depth"])
    b.polygon("Profile", 0.0, outline, length,
              holes=[((0.0, 0.0), d["core"])])
    doc.material = "Aluminium 6063"
    doc.ports = [
        Port("end", BORE, (0.0, 0.0, 0.0), (0.0, 0.0, -1.0), d["core"]),
        Port("other end", BORE, (0.0, 0.0, length), (0.0, 0.0, 1.0),
             d["core"]),
    ]


def o_ring(doc: Document, d: Dict[str, float], length: float) -> None:
    """An O-ring lying on the XY plane: its section revolved about Z."""
    from .features import RevolveFeature

    inner, cs = d["id"], d["cs"]
    sketch = Sketch(_xz(), "Section Sketch")
    sketch.add_circle((cs / 2.0, inner / 2.0 + cs / 2.0), cs / 2.0)
    held = SketchFeature(name="Section Sketch")
    held.sketch = sketch
    doc.add_feature(held)
    ring = RevolveFeature(name="Ring")
    ring.sketch_id = held.id
    ring.axis = "X"
    ring.operation = JOIN
    doc.add_feature(ring)
    doc.material = "Rubber, EPDM"
    doc.ports = [Port("bore", BORE, (0.0, 0.0, 0.0), (0.0, 0.0, -1.0),
                      inner)]


def spring(doc: Document, d: Dict[str, float], length: float, *,
           parametric: bool = False) -> None:
    """A compression spring standing on the XY plane: its wire wound up
    +Z, ``length`` the free length."""
    wire, outside = d["wire"], d["od"]
    free = length or d["free"]
    turns = max(free / max(d["pitch"], wire * 1.05), 1.0)
    pitch = (free - wire) / turns
    sketch = Sketch(_xz(), "Wire Sketch")
    sketch.add_circle((wire / 2.0, outside / 2.0 - wire / 2.0), wire / 2.0)
    held = SketchFeature(name="Wire Sketch")
    held.sketch = sketch
    doc.add_feature(held)
    coil = CoilFeature(name="Coil")
    coil.sketch_id = held.id
    coil.axis = "X"
    coil.method = "pitch_turns"
    coil.pitch = "%g" % pitch
    coil.turns = "%g" % round(turns, 3)
    if parametric:
        # The generator supplies named dimensions. Catalogue parts can
        # instead have a fixed length override and no such parameters.
        coil.method = "turns_height"
        coil.height = "free - wire"
        coil.turns = "max(free / max(pitch, wire * 1.05), 1)"
    doc.add_feature(coil)
    doc.material = "Steel, Mild"
    doc.ports = [
        Port("bottom", BORE, (0.0, 0.0, 0.0), (0.0, 0.0, -1.0),
             outside - 2 * wire),
        Port("top", BORE, (0.0, 0.0, free), (0.0, 0.0, 1.0),
             outside - 2 * wire),
    ]
    doc.properties["Free Length"] = "%g" % free


def board(doc: Document, d: Dict[str, float], length: float,
          holes: List[Tuple[float, float]] = (),
          parts: List[Tuple[float, float, float, float, float]] = (),
          keepouts: List[Tuple[float, float, float, float, float,
                               str]] = ()) -> None:
    """A circuit board on the XY plane from the origin, components on
    top as blocks, mounting holes through, and keep-outs where cables
    plug in."""
    b = _Part(doc)
    w, h, t = d["w"], d["h"], d["t"]
    b.polygon("Board", 0.0, [(0, 0), (w, 0), (w, h), (0, h)], t,
              holes=[((x, y), d["hole"]) for x, y in holes])
    for i, (x, y, pw, ph, pz) in enumerate(parts):
        b.polygon("Component %d" % (i + 1), t,
                  [(x, y), (x + pw, y), (x + pw, y + ph), (x, y + ph)], pz)
    doc.ports = [Port("hole %d" % (i + 1), BORE, (x, y, 0.0),
                      (0.0, 0.0, -1.0), d["hole"])
                 for i, (x, y) in enumerate(holes)] + [
        connector_port(name, (x, y, t), (x + kw, y + kh, t + kz), w, h)
        for x, y, kw, kh, kz, name in keepouts]
    doc.keepouts = [
        {"name": name, "min": [x, y, t], "max": [x + kw, y + kh, t + kz]}
        for x, y, kw, kh, kz, name in keepouts]


def connector_port(name: str, lo, hi, w: float, h: float) -> Port:
    """A keep-out's mouth as a connector port: the middle of the keep-out
    side that faces the board, looking away from it, the way the plug
    comes in."""
    cx, cy, cz = [(a + b) / 2.0 for a, b in zip(lo, hi)]
    if hi[0] <= 1e-6 or lo[0] >= w - 1e-6:          # off the left or right
        on_left = hi[0] <= w / 2.0
        x = hi[0] if on_left else lo[0]
        return Port(name, CONNECTOR, (x, cy, cz),
                    (-1.0 if on_left else 1.0, 0.0, 0.0),
                    min(hi[1] - lo[1], hi[2] - lo[2]))
    if hi[1] <= 1e-6 or lo[1] >= h - 1e-6:          # off the front or back
        on_front = hi[1] <= h / 2.0
        y = hi[1] if on_front else lo[1]
        return Port(name, CONNECTOR, (cx, y, cz),
                    (0.0, -1.0 if on_front else 1.0, 0.0),
                    min(hi[0] - lo[0], hi[2] - lo[2]))
    # over the board: the plug comes down from above
    return Port(name, CONNECTOR, (cx, cy, lo[2]), (0.0, 0.0, 1.0),
                min(hi[0] - lo[0], hi[1] - lo[1]))


# ---------------------------------------------------------------- tables

def _boards() -> Dict[str, Dict[str, Any]]:
    """Each board's outline, holes, the tall parts and the keep-outs in
    front of its connectors, from the boards' published drawings."""
    return {
        "Arduino Uno": dict(
            dims=dict(w=68.6, h=53.3, t=1.6, hole=3.2),
            holes=[(14.0, 2.5), (15.3, 50.7), (66.1, 7.6), (66.1, 35.5)],
            parts=[(-6.2, 32.0, 16.0, 12.0, 10.9),
                   (-1.8, 3.3, 14.0, 9.0, 11.0)],
            keepouts=[(-30.0, 32.0, 24.0, 12.0, 11.0, "USB cable"),
                      (-30.0, 3.3, 28.2, 9.0, 11.0, "power plug")]),
        "Raspberry Pi 4": dict(
            dims=dict(w=85.0, h=56.0, t=1.4, hole=2.7),
            holes=[(3.5, 3.5), (61.5, 3.5), (3.5, 52.5), (61.5, 52.5)],
            parts=[(65.0, 2.5, 22.0, 15.0, 13.5),
                   (65.0, 20.5, 22.0, 15.0, 15.0),
                   (65.0, 38.5, 22.0, 16.0, 15.0),
                   (7.0, 50.0, 51.0, 5.0, 8.5)],
            keepouts=[(87.0, 2.5, 30.0, 52.0, 15.0, "USB and network cables"),
                      (7.0, -30.0, 70.0, 30.0, 10.0, "HDMI and power")]),
        "ESP32 DevKitC": dict(
            dims=dict(w=54.4, h=27.9, t=1.6, hole=0.0),
            holes=[],
            parts=[(0.0, 4.9, 25.5, 18.0, 3.2), (49.0, 9.9, 6.0, 8.0, 3.0)],
            keepouts=[(55.4, 9.9, 25.0, 8.0, 3.5, "USB cable")]),
        "OLED 0.96in": dict(
            dims=dict(w=27.3, h=27.8, t=1.2, hole=2.0),
            holes=[(2.0, 2.0), (25.3, 2.0), (2.0, 25.8), (25.3, 25.8)],
            parts=[(0.0, 4.9, 27.3, 19.0, 1.6)],
            keepouts=[(9.0, 22.5, 10.0, 8.0, 12.0, "header and wires")]),
    }


def tables() -> List[Dict[str, Any]]:
    """The content families: each with its id, name, standard, category,
    builder, columns and rows, and its lengths where it is cut to one."""
    out: List[Dict[str, Any]] = [
        dict(id="nema-motor", name="Stepper Motor", standard="",
             category="Motion/Motors", build=nema_motor,
             columns=["a", "spacing", "hole", "hole_depth", "pilot",
                      "pilot_h", "shaft", "shaft_len"],
             rows=[["NEMA 14", 35.2, 26.0, 3.0, 4.5, 22.0, 2.0, 5.0, 20.0],
                   ["NEMA 17", 42.3, 31.0, 3.0, 4.5, 22.0, 2.0, 5.0, 24.0],
                   ["NEMA 23", 56.4, 47.14, 5.1, 5.0, 38.1, 1.6, 6.35,
                    21.0]],
             lengths=[34, 40, 48, 56, 76], default_length=40,
             vendor="Stepper motors are sold by frame and body length"),
        dict(id="gt2-pulley", name="GT2 Pulley", standard="",
             category="Motion/Pulleys and Belts", build=gt2_pulley,
             columns=["teeth", "bore", "width", "hub", "hub_h"],
             rows=[["16T 5 mm", 16, 5.0, 6.0, 0.0, 0.0],
                   ["20T 5 mm", 20, 5.0, 6.0, 13.0, 7.0],
                   ["20T 8 mm", 20, 8.0, 6.0, 13.0, 7.0],
                   ["36T 8 mm", 36, 8.0, 6.0, 16.0, 7.0],
                   ["60T 8 mm", 60, 8.0, 6.0, 20.0, 7.0],
                   ["20T 5 mm 10 wide", 20, 5.0, 10.0, 13.0, 7.0],
                   ["20T 5 mm idler", 20, 5.0, 6.0, 0.0, 0.0]]),
        dict(id="v-wheel", name="V-Slot Wheel", standard="",
             category="Motion/Aluminium Extrusion", build=v_wheel,
             columns=["od", "width", "chamfer", "bore", "bearing", "over",
                      "stand"],
             rows=[["V-wheel 24", 23.9, 10.2, 2.15, 5.0, 16.0, 11.0,
                    10.32]]),
        dict(id="t-nut", name="Slot Nut", standard="",
             category="Motion/Aluminium Extrusion", build=t_nut,
             columns=["neck", "wide", "high", "neck_h", "chamfer", "long",
                      "tap"],
             rows=[["M5 slot 6", 5.9, 10.0, 4.0, 0.8, 1.6, 5.9, 4.2],
                   ["M4 slot 6", 5.9, 10.0, 4.0, 0.8, 1.6, 5.9, 3.3],
                   ["M3 slot 6", 5.9, 10.0, 4.0, 0.8, 1.6, 5.9, 2.5]]
             + [["%s slot 8" % m, 7.9, 14.0, 6.0, 1.8, 2.5, 11.0, tap]
                for m, tap in (("M4", 3.3), ("M5", 4.2), ("M6", 5.0),
                               ("M8", 6.8))]
             + [["%s slot 10" % m, 9.8, 17.0, 9.0, 3.0, 4.0, 15.0, tap]
                for m, tap in (("M6", 5.0), ("M8", 6.8))]),
        dict(id="heat-insert", name="Heat-Set Insert", standard="",
             category="Fasteners/Inserts", build=heat_insert,
             columns=["hole", "length", "tap"],
             rows=[["M2", 3.2, 4.0, 1.6], ["M2.5", 4.0, 5.7, 2.05],
                   ["M3", 4.0, 5.7, 2.5], ["M4", 5.6, 8.1, 3.3],
                   ["M5", 6.4, 9.5, 4.2], ["M6", 8.0, 12.7, 5.0]],
             vendor="The usual long pattern; check yours against its "
                    "maker's sheet"),
        dict(id="lead-screw", name="Lead Screw", standard="Tr8",
             category="Motion/Lead Screws", build=lead_screw,
             columns=["d", "lead"],
             rows=[["Tr8x8", 8.0, 8.0], ["Tr8x2", 8.0, 2.0],
                   ["Tr8x4", 8.0, 4.0], ["Tr10x2", 10.0, 2.0],
                   ["Tr12x3", 12.0, 3.0]],
             lengths=[100, 150, 200, 300, 400, 500], default_length=300),
        dict(id="lead-nut", name="Lead Screw Nut", standard="Tr8",
             category="Motion/Lead Screws", build=lead_nut,
             columns=["d", "flange", "flange_h", "body", "body_h", "pcd",
                      "hole"],
             rows=[["Tr8", 8.0, 22.0, 3.5, 10.2, 11.5, 16.0, 3.5],
                   ["Tr10", 10.0, 25.0, 4.0, 13.0, 12.0, 19.0, 3.5],
                   ["Tr12", 12.0, 28.0, 4.0, 15.0, 12.0, 21.0, 4.5]]),
        dict(id="slot-extrusion", name="Slot Extrusion", standard="",
             category="Motion/Aluminium Extrusion",
             build=extrusion,
             columns=["a", "opening", "lip", "cavity", "web", "depth",
                      "core"],
             rows=[["2020", 20.0, 6.2, 1.8, 11.0, 1.5, 6.1, 4.2],
                   ["3030", 30.0, 8.2, 2.0, 16.5, 2.0, 9.0, 6.8],
                   ["4040", 40.0, 8.2, 4.3, 20.0, 2.5, 12.25, 6.8]],
             lengths=[100, 200, 250, 300, 400, 500, 1000], default_length=500),
        dict(id="o-ring", name="O-Ring", standard="ISO 3601",
             category="Seals/O-Rings", build=o_ring,
             columns=["id", "cs"],
             rows=[["%gx%g" % (i, c), i, c] for i, c in (
                 (3, 1), (4, 1.5), (5, 1.5), (6, 1.5), (8, 1.5), (8, 2),
                 (10, 2), (12, 2), (15, 2), (16, 2.5), (20, 2), (20, 2.5),
                 (25, 2.5), (25, 3), (30, 3), (35, 3), (40, 3), (40, 3.5),
                 (50, 3.5), (60, 4), (80, 5), (100, 5))]),
        dict(id="compression-spring", name="Compression Spring",
             standard="", category="Springs", build=spring,
             columns=["wire", "od", "pitch", "free"],
             rows=[["0.5x5", 0.5, 5.0, 1.6, 20.0],
                   ["0.8x8", 0.8, 8.0, 2.5, 25.0],
                   ["1x10", 1.0, 10.0, 3.2, 30.0],
                   ["1.5x15", 1.5, 15.0, 4.8, 40.0],
                   ["2x20", 2.0, 20.0, 6.4, 50.0]],
             lengths=[10, 15, 20, 25, 30, 40, 50, 60, 80], default_length=30),
    ]
    from . import motion_parts
    out += motion_parts.tables()
    boards = _boards()
    out.append(dict(
        id="board", name="Board", standard="", category="Electronics/Boards",
        build=_build_board, columns=["w", "h", "t", "hole"],
        rows=[[name, b["dims"]["w"], b["dims"]["h"], b["dims"]["t"],
               b["dims"]["hole"]] for name, b in boards.items()]))
    return out


def _build_board(doc: Document, d: Dict[str, float], length: float,
                 size: str = "") -> None:
    b = _boards()[size]
    board(doc, d, length, b["holes"], b["parts"], b["keepouts"])


def build(family_id: str, size: str, dims: Dict[str, float],
          length: float) -> Document:
    """One size of a content family as a part, its ports named."""
    table = next(t for t in tables() if t["id"] == family_id)
    doc = Document()
    for key, value in dims.items():
        doc.params.add(key, "%g" % value)
    if table["build"] is _build_board:
        _build_board(doc, dims, length, size)
    else:
        table["build"](doc, dims, length)
    return doc
