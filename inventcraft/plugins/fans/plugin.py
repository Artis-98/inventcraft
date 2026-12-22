"""Propellers, axial fans and impellers.

A blade is lofted through aerofoils set at stations out from the middle.
Each is turned to the angle that gives the whole blade one pitch, as a screw
has, so every part of it moves the air at the same speed.
"""
import math

from inventcraft.plugin_api import (BOOL, CHOICE, INTEGER, NUMBER, Builder,
                                    Field)

THINNEST = 0.8              # a trailing edge that prints: two lines
CCW, CW = "Anticlockwise", "Clockwise"
# along the chord from the trailing edge (0) to the nose (1)
STEPS = (0.0, 0.12, 0.3, 0.5, 0.7, 0.85, 0.95, 0.99)
GROUND = [0, 0, 1]


def num(value):
    return round(value, 4)


def aerofoil(chord, thick, camber, beta, hand):
    """An aerofoil's outline, nose up by ``beta``: two curves and the flat
    of its trailing edge, about the middle of its chord."""
    thick = max(thick, THINNEST * 1.25)

    def at(t, side):
        # the four digit NACA half thickness, x from the nose
        x = 1.0 - t
        half = 5 * thick * (0.2969 * math.sqrt(x) - 0.126 * x
                            - 0.3516 * x * x + 0.2843 * x ** 3
                            - 0.1015 * x ** 4)
        # and never thinner than prints, but at the nose
        half = max(half, min(THINNEST / 2, math.sqrt(x) * thick))
        up = 4 * camber * chord * x * (1 - x) + side * half
        along = (t - 0.5) * chord
        c, s = math.cos(beta), math.sin(beta)
        return [num(hand * (along * c - up * s)), num(along * s + up * c)]
    top = [at(t, 1) for t in STEPS] + [at(1.0, 0)]
    low = [at(1.0, 0)] + [at(t, -1) for t in reversed(STEPS)]
    return [{"spline": top}, {"spline": low}, {"line": [low[-1], top[0]]}]


def station(tag, name, r, z, shapes):
    return {"op": "sketch", "id": tag, "name": name, "entities": shapes,
            "plane": {"origin": [num(r), 0, num(z)], "normal": [1, 0, 0],
                      "x": [0, 1, 0]}}


def flat(tag, name, z, shapes):
    return {"op": "sketch", "id": tag, "name": name, "entities": shapes,
            "plane": {"origin": [0, 0, num(z)], "normal": GROUND,
                      "x": [1, 0, 0]}}


def disc(tag, name, z, height, across, operation="join", inside=0):
    rings = [{"circle": {"center": [0, 0], "d": num(across)}}]
    if inside:
        rings.append({"circle": {"center": [0, 0], "d": num(inside)}})
    return [flat(tag, name + " outline", z, rings),
            {"op": "extrude", "id": tag + "x", "name": name,
             "sketch": "$" + tag, "distance": num(height),
             "operation": operation}]


def shaft_hole(v, hub, low, high):
    """The shaft's hole, with its flat for a D shaft, and screw holes."""
    d, cut = v["bore"], v["flat"]
    steps = []
    if d:
        if d + 2 * THINNEST > hub:
            raise ValueError("The shaft leaves no wall in a hub this small")
        if cut >= d / 2:
            raise ValueError("The shaft's flat is deeper than half of it")
        if cut:
            a = math.degrees(math.acos((d / 2 - cut) / (d / 2)))
            r = d / 2
            y = r * math.sin(math.radians(a))
            x = r - cut
            # not rounded: the two have to meet
            shape = [{"arc": {"center": [0, 0], "r": r, "start": a,
                              "end": 360 - a}},
                     {"line": [[x, -y], [x, y]]}]
        else:
            shape = [{"circle": {"center": [0, 0], "d": num(d)}}]
        steps += [flat("bore", "Shaft hole outline", low - 1, shape),
                  {"op": "extrude", "name": "Shaft hole", "sketch": "$bore",
                   "distance": num(high - low + 2), "operation": "cut"}]
    if v["screws"]:
        ring, across = v["screw_circle"], v["screw_hole"]
        if ring + across + 2 * THINNEST > hub or \
                (d and ring - across - d < 2 * THINNEST):
            raise ValueError(
                "The screw holes do not fit between the shaft's and the "
                "edge of the hub")
        steps += [flat("screws", "Screw holes outline", low - 1, [
            {"circle": {"center": [num(ring / 2 * math.cos(q)),
                                   num(ring / 2 * math.sin(q))],
                        "d": across}}
            for q in (2 * math.pi * k / v["screws"]
                      for k in range(v["screws"]))]),
            {"op": "extrude", "name": "Screw holes", "sketch": "$screws",
             "profiles": "all", "distance": num(high - low + 2),
             "operation": "cut"}]
    return steps


def bladed(v, sections, out, hub, hub_height, ring=0.0):
    """The part from one blade's ``sections`` (r, chord, thickness, camber,
    angle): blade, its copies, trimmed round, the hub, the ring, the hole."""
    hand = 1 if v["turns"] == CCW else -1
    deep = max(c * math.sin(b) + t for r, c, t, _m, b in sections)
    root = max(c * math.sin(b) + t for r, c, t, _m, b in sections
               if r <= hub / 2 + 1e-6)
    high = hub_height or math.ceil(root + 1.0)
    rim = math.ceil(sections[-1][1] * math.sin(sections[-1][4])
                    + sections[-1][2] + 1.0) if ring else 0
    middle = max(high, rim) / 2
    steps = [station("s%d" % i, "Blade section %d" % (i + 1), r, middle,
                     aerofoil(c, t, m, b, hand))
             for i, (r, c, t, m, b) in enumerate(sections)]
    steps += [{"op": "loft", "id": "blade", "name": "Blade",
               "sections": ["$s%d" % i for i in range(len(sections))]},
              {"op": "pattern", "name": "Blades", "mode": "circular",
               "parents": ["$blade"], "count1": v["blades"], "axis": "Z"}]
    # the hub first: blades that do not touch are not one body to trim
    steps += disc("hub", "Hub", middle - high / 2, high, hub)
    trim = 2 * out - ring if ring else 2 * out
    steps += disc("trim", "Trimmed round", middle - deep - high,
                  2 * (deep + high), trim, "intersect")
    if ring:
        steps += disc("ring", "Ring", middle - rim / 2, rim, 2 * out,
                      "join", 2 * (out - ring))
    return steps + shaft_hole(v, hub, middle - high / 2 - deep,
                              middle + high / 2 + deep)


def root_station(hub, chord, beta):
    """How far in the first section goes to lie inside the hub, and the
    chord it may have there."""
    r = hub / 2
    across = min(chord * math.cos(beta), 1.5 * r)
    return 0.9 * math.sqrt(r * r - (across / 2) ** 2), across / math.cos(beta)


def make_propeller(v):
    out, hub, pitch = v["diameter"] / 2, v["hub"], v["pitch"]
    if hub > 0.6 * v["diameter"]:
        raise ValueError("The hub is nearly as wide as the propeller")
    most = v["chord"] or 0.11 * v["diameter"]

    def angle(r):
        return math.atan(pitch / (2 * math.pi * r))

    def chord(f):
        # full a little under half way out, drawn in to a round tip
        c = most * (0.62 + 0.38 * math.sin(min(1.0, f / 0.45) * math.pi / 2))
        if f > 0.45:
            c = most * (1 - 0.35 * ((f - 0.45) / 0.55) ** 1.5)
        if f > 0.8:
            c *= math.sqrt(max(0.0, 1 - ((f - 0.8) / 0.215) ** 2))
        return c

    r0, c0 = root_station(hub, chord(hub / 2 / out), angle(hub / 2))
    first = hub / 2 / out
    sections = [(r0, c0, 0.16 * c0, 0.03, angle(hub / 2))]
    for f in (0.35, 0.5, 0.65, 0.8, 0.9, 0.97, 1.0):
        if f < first + 0.08:
            continue
        c = chord(f)
        sections.append((f * out, c, (0.15 - 0.06 * f) * c, 0.04,
                         angle(f * out)))
    return bladed(v, sections, out, hub, v["hub_height"])


def make_axial(v):
    out, hub, n = v["diameter"] / 2, v["hub"], v["blades"]
    ring = v["ring_wall"] if v["ring"] else 0.0
    if hub / 2 > 0.8 * out - ring:
        raise ValueError("The hub leaves no room for blades")
    pitch = 2 * math.pi * out * math.tan(math.radians(v["angle"]))

    def angle(r):
        return math.atan(pitch / (2 * math.pi * r))

    def chord(r):
        return v["cover"] / 100 * 2 * math.pi * r / n / math.cos(angle(r))

    r0, c0 = root_station(hub, chord(hub / 2), angle(hub / 2))
    t = v["blade"]
    sections = [(r0, c0, t * 1.2, 0.06, angle(hub / 2))]
    for k in (0.3, 0.65, 1.0):
        r = hub / 2 + (out - hub / 2) * k
        sections.append((r, chord(r), t, 0.05, angle(r)))
    return bladed(v, sections, out, hub, v["hub_height"], ring)


def make_impeller(v):
    out, eye, n = v["diameter"] / 2, v["inlet"] / 2, v["blades"]
    hub, t, back = v["hub"], v["blade"], v["plate"]
    tall, low = v["inlet_height"], v["outlet_height"]
    if eye > 0.8 * out:
        raise ValueError("The inlet leaves no room for blades")
    if hub > 2 * eye - 4:
        raise ValueError("The hub fills the inlet")
    if low > tall:
        raise ValueError("The blades are lower at the rim than at the inlet")
    if n * t > 0.6 * 2 * math.pi * eye:
        raise ValueError("That many blades close the inlet; use fewer or "
                         "thinner ones")
    hand = 1 if v["turns"] == CCW else -1
    b1, b2 = 30.0, v["outlet_angle"]
    start, end, rounds = eye - 0.5, out, 12
    # the middle line: at each radius it makes the angle there with the rim
    line, turn = [], 0.0
    grain = 200
    for k in range(grain + 1):
        f = k / grain
        r = start + (end - start) * f
        beta = math.radians(b1 + (b2 - b1) * f)
        if k:
            turn -= hand * (end - start) / grain / (r * math.tan(beta))
        line.append((r, turn, beta))
    left, right = [], []
    for k in range(0, grain + 1, grain // rounds):
        r, q, beta = line[k]
        # the line's own direction, and square to it
        a = q - hand * (math.pi / 2 - beta)
        x, y = r * math.cos(q), r * math.sin(q)
        nx, ny = -math.sin(a) * t / 2, math.cos(a) * t / 2
        left.append([num(x + nx), num(y + ny)])
        right.append([num(x - nx), num(y - ny)])
    right.reverse()
    steps = disc("plate", "Back plate", 0, back, 2 * out)
    steps += disc("hub", "Hub", 0, v["hub_height"] or back + tall * 0.6, hub)
    steps += [
        flat("blade", "Blade outline", back - 0.2, [
            {"spline": left}, {"line": [left[-1], right[0]]},
            {"spline": right}, {"line": [right[-1], left[0]]}]),
        {"op": "extrude", "id": "bladex", "name": "Blade",
         "sketch": "$blade", "distance": num(tall + 0.2),
         "operation": "join"},
        {"op": "pattern", "name": "Blades", "mode": "circular",
         "parents": ["$bladex"], "count1": n, "axis": "Z"}]
    steps += disc("trim", "Trimmed round", -1, back + tall + 2, 2 * out,
                  "intersect")
    side = {"origin": [0, 0, 0], "normal": [0, -1, 0], "x": [1, 0, 0]}
    top_in, top_out = back + tall, back + low
    if low < tall:
        steps += [{"op": "sketch", "id": "slope", "name": "Slope outline",
                   "plane": side, "entities": [{"polyline": [
                       [num(eye - 2), num(top_in)],
                       [num(eye), num(top_in)],
                       [num(out + 1), num(top_out - (top_in - top_out)
                                          / (out - eye))],
                       [num(out + 1), num(top_in + 1)],
                       [num(eye - 2), num(top_in + 1)]], "closed": True}]},
                  {"op": "revolve", "name": "Lower at the rim",
                   "sketch": "$slope", "axis": "Z", "operation": "cut"}]
    if v["cover"]:
        c = v["cover_wall"]
        steps += [{"op": "sketch", "id": "cover", "name": "Cover outline",
                   "plane": side, "entities": [{"polyline": [
                       [num(eye), num(top_in - 0.2)],
                       [num(out), num(top_out - 0.2)],
                       [num(out), num(top_out + c)],
                       [num(eye), num(top_in + c)]], "closed": True}]},
                  {"op": "revolve", "name": "Cover", "sketch": "$cover",
                   "axis": "Z", "operation": "join"}]
    return steps + shaft_hole(v, hub, 0, max(back + tall, v["hub_height"]))


def shaft_fields(bore, screws=0, circle=12, hole=2.2):
    return [
        Field("bore", "Shaft", NUMBER, bore, low=0, high=100,
              tip="The hole's diameter; 0 for none"),
        Field("flat", "Flat on the shaft", NUMBER, 0, low=0, high=20,
              tip="A D shaft: how much its flat takes off; 0 for a round "
                  "one"),
        Field("screws", "Screw holes", INTEGER, screws, low=0, high=12),
        Field("screw_circle", "Screw circle", NUMBER, circle, low=2,
              high=200, tip="The circle the screw holes are on"),
        Field("screw_hole", "Screw hole", NUMBER, hole, low=1, high=12),
        Field("turns", "Turns", CHOICE, CCW, choices=[CCW, CW],
              tip="Seen from above; it pushes the air down")]


def setup(api):
    api.add_builder(Builder(
        id="propeller", title="Propeller", make=make_propeller, icon="logo",
        description="A propeller from its diameter and pitch, its blades "
                    "twisted aerofoils.",
        fields=[
            Field("diameter", "Diameter", NUMBER, 127, low=30, high=1000),
            Field("pitch", "Pitch", NUMBER, 76, low=10, high=1000,
                  tip="How far it would travel in one turn"),
            Field("blades", "Blades", INTEGER, 3, low=2, high=8),
            Field("chord", "Blade width", NUMBER, 0, low=0, high=200,
                  tip="At its widest; 0 works it out"),
            Field("hub", "Hub diameter", NUMBER, 16, low=5, high=200),
            Field("hub_height", "Hub height", NUMBER, 0, low=0, high=200,
                  tip="0: as high as the blades need"),
            *shaft_fields(5)]))
    api.add_builder(Builder(
        id="axial", title="Axial Fan", make=make_axial, icon="logo",
        description="A fan with wide twisted blades, with or without a ring "
                    "round it.",
        fields=[
            Field("diameter", "Diameter", NUMBER, 112, low=30, high=1000),
            Field("blades", "Blades", INTEGER, 7, low=2, high=16),
            Field("angle", "Angle at the tip", NUMBER, 25, unit="deg",
                  low=8, high=50, tip="Steeper nearer the hub"),
            Field("cover", "Circle covered", NUMBER, 70, unit="%", low=20,
                  high=95, tip="How much of it the blades fill, seen from "
                               "above"),
            Field("blade", "Blade thickness", NUMBER, 2.0, low=1.0,
                  high=10),
            Field("ring", "Ring round the blades", BOOL, False),
            Field("ring_wall", "Ring thickness", NUMBER, 1.6, low=0.8,
                  high=10),
            Field("hub", "Hub diameter", NUMBER, 36, low=8, high=400),
            Field("hub_height", "Hub height", NUMBER, 0, low=0, high=200,
                  tip="0: as high as the blades need"),
            *shaft_fields(5)]))
    api.add_builder(Builder(
        id="impeller", title="Impeller", make=make_impeller, icon="logo",
        description="A centrifugal impeller for a blower or a pump, open or "
                    "with a cover.",
        fields=[
            Field("diameter", "Diameter", NUMBER, 80, low=20, high=600),
            Field("inlet", "Inlet diameter", NUMBER, 36, low=8, high=400),
            Field("blades", "Blades", INTEGER, 7, low=3, high=40),
            Field("outlet_angle", "Angle at the rim", NUMBER, 45,
                  unit="deg", low=20, high=150,
                  tip="Under 90 leans back (quiet, efficient), 90 is "
                      "straight out, over 90 leans forward"),
            Field("inlet_height", "Blade height at the inlet", NUMBER, 16,
                  low=2, high=200),
            Field("outlet_height", "Blade height at the rim", NUMBER, 9,
                  low=2, high=200),
            Field("blade", "Blade thickness", NUMBER, 1.6, low=0.8,
                  high=10),
            Field("plate", "Back plate", NUMBER, 2, low=0.8, high=20),
            Field("cover", "Cover", BOOL, False,
                  tip="A second plate over the blades, open at the inlet"),
            Field("cover_wall", "Cover thickness", NUMBER, 1.6, low=0.8,
                  high=10),
            Field("hub", "Hub diameter", NUMBER, 14, low=4, high=300),
            Field("hub_height", "Hub height", NUMBER, 0, low=0, high=300,
                  tip="From the bottom; 0 works it out"),
            *shaft_fields(5)]))
