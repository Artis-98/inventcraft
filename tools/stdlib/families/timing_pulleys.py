"""Pulleys for timing belts: with straight sided teeth (XL, L, T5, T10) and
with round ones (5M, 8M).

    python tools/stdlib/families/timing_pulleys.py

The outer face of one flange is on XY, the axis is Z.  A groove is drawn once
by the standard's own measures, from its bottom, a rounding, a straight
flank and the rounding of the tooth's edge, and copied round.
The straight ones stop at 30 teeth and the round ones at 32: with more a
placed pulley takes over a second.
"""
import math

from drive_backbone import Backbone, table

# profile: twice the pitch line's height over the teeth, the groove's width
# at the bottom, depth, flank angle, rounding at the bottom (the largest)
# and at the edge, least flange height (ISO 5294 tables 2 and 7)
INCH = {
    "XL": (5.08, 0.508, 1.32, 1.65, 25, 0.41, 0.64, 1.0),
    "L": (9.525, 0.762, 3.05, 2.67, 20, 1.19, 1.17, 1.5),
}
# belt width: least toothed width between flanges (ISO 5294 table 4)
INCH_WIDTHS = {"XL": {6.4: 7.1, 9.5: 10.4},
               "L": {12.7: 14, 19.1: 20.3, 25.4: 26.7}}
INCH_TEETH = [10, 11, 12, 14, 15, 16, 18, 20, 22, 24, 28, 30]

# profile: 2a, flank angle, roundings, flange height; the groove's width at
# the outside and depth up to 20 teeth, and above (DIN 7721-2 tables 1, 8)
METRIC = {
    "T5": (5, 1.0, 25, 0.4, 0.6, 1.2, (2.96, 1.25), (3.32, 1.95)),
    "T10": (10, 2.0, 25, 0.6, 0.8, 2.2, (6.02, 2.6), (6.57, 3.4)),
}
METRIC_WIDTHS = {"T5": {10: 11.5, 16: 17.5, 25: 26.5},
                 "T10": {16: 18, 25: 27, 32: 34, 50: 52}}
# DIN 7721-2 table 4: pitch diameters
METRIC_PITCH = {
    "T5": {10: 16.05, 12: 19.25, 14: 22.45, 15: 24.05, 16: 25.6, 18: 28.8,
           19: 30.4, 20: 32, 22: 35.25, 25: 39.95, 28: 44.75},
    "T10": {12: 38.35, 14: 44.7, 15: 47.9, 16: 51.1, 18: 57.45, 19: 60.65,
            20: 63.8, 22: 70.2, 25: 79.75, 28: 89.25},
}

# profile: pitch, 2a, flange height, and by the least number of teeth the
# groove's depth, half its flat bottom, bottom radius, flank angle, rounding
# of the edge (ISO 13050 table 14, profile H)
ROUND = {
    "5M": (5, 1.144, 2.7, (
        (12, 1.989, 0.307, 1.265, 10, 0.432),
        (17, 2.009, 0.320, 1.270, 6, 0.508),
        (26, 2.052, 0.081, 1.438, 2, 0.488))),
    "8M": (8, 1.372, 4.1, (
        (22, 3.295, 0, 2.675, 11.3, 0.874),
        (28, 3.604, 0, 2.629, 7, 1.024))),
}
# what the outside diameter is larger by (ISO 13050 table 16)
MORE = {("8M", 28): 0.15, ("8M", 29): 0.15, ("8M", 30): 0.10,
        ("8M", 31): 0.08, ("8M", 32): 0.05, ("8M", 33): 0.03}
ROUND_WIDTHS = {"5M": {9: 11, 15: 17, 25: 27}, "8M": {20: 22, 30: 32, 50: 53}}
ROUND_TEETH = {"5M": [12, 14, 15, 16, 18, 20, 22, 24, 26, 28, 30, 32],
               "8M": [22, 24, 26, 28, 30, 32]}
PLATE = 1.5                             # a flange's thickness, our own


def groove(b, name: str, flat: bool):
    """One groove about X.  Its flank is the line n.p = side with n =
    (-sin, cos) of the flank's angle, both roundings touch it."""
    sin, cos = "sin(flank)", "cos(flank)"
    s = b.sketch(name, "Groove Plane")
    # where the flank ends below, and above on the tooth's rounding
    x1, y1 = "low_x - rb*" + sin, ("bed + rb*" if flat else "rb*") + cos
    x2, y2 = "tip_x + rt*" + sin, "tip_y - rt*" + cos
    x3, y3 = "tip_x*od/(od - 2*rt)", "tip_y*od/(od - 2*rt)"
    x4, y4 = "1.15*tip_x*od/(od - 2*rt)", "1.15*tip_y*od/(od - 2*rt)"

    def neg(y):
        return "-(%s)" % y
    if flat:
        b.outline(s, [(x4, neg(y4)), (x3, neg(y3)), (x2, neg(y2)),
                      (x1, neg(y1)), ("low_x - rb", "-bed"),
                      ("low_x - rb", "bed"), (x1, y1), (x2, y2), (x3, y3),
                      (x4, y4)],
                  arcs={1: ("tip_x", "-tip_y", True),
                        3: ("low_x", "-bed", False),
                        5: ("low_x", "bed", False),
                        7: ("tip_x", "tip_y", True)})
    else:
        b.outline(s, [(x4, neg(y4)), (x3, neg(y3)), (x2, neg(y2)),
                      (x1, neg(y1)), (x1, y1), (x2, y2), (x3, y3), (x4, y4)],
                  arcs={1: ("tip_x", "-tip_y", True),
                        3: ("low_x", "0", False),
                        5: ("tip_x", "tip_y", True)})
    cut = b.extrude(name, s, "width", "Groove Plane", operation="cut")
    return cut, b.pattern(name + "s", cut, "z")


def backbone(family: str, columns, row) -> None:
    b = Backbone([(c, str(v)) for c, v in zip(columns, row)
                  if not isinstance(v, str) and ":" not in c
                  and not c.startswith("bore_")] + [
        ("bore", str(row[columns.index("bore_least")])),
        ("plate", "%g" % PLATE), ("low_x", "od/2 - depth + rb"),
        # a groove without a flat bottom does not use the one drawn with it
        ("bed", "max(half, 0.1)"),
        ("side", "half*cos(flank) - low_x*sin(flank) + rb"),
        ("far", "sqrt((od/2 - rt)**2 - (side + rt)**2)"),
        ("tip_x", "far*cos(flank) - (side + rt)*sin(flank)"),
        ("tip_y", "far*sin(flank) + (side + rt)*cos(flank)")])
    start = b.plane("Groove Plane", "XY", "plate")
    s = b.sketch("Toothed Rim", start)
    b.circle(s, "0", "0", "od")
    b.extrude("Toothed Rim", s, "width", start)
    s = b.sketch("Flange")
    b.circle(s, "0", "0", "od + 2*flange")
    b.extrude("Flange", s, "plate")
    end = b.plane("Far Flange Plane", "XY", "plate + width")
    s = b.sketch("Far Flange", end)
    b.circle(s, "0", "0", "od + 2*flange")
    b.extrude("Far Flange", s, "plate", end)
    s = b.sketch("Bore")
    b.circle(s, "0", "0", "bore")
    b.extrude("Bore", s, "width + 2*plate", operation="cut")
    # last, so the teeth go through one cut and no more
    flat = "on:Flat Groove" not in columns
    if flat:
        groove(b, "Tooth Groove", True)
    else:
        groove(b, "Flat Groove", True)
        for feature in groove(b, "Round Groove", False):
            feature.suppressed = True
    b.doc.material = "Aluminium 6061"
    b.face("side")
    b.save(family)


def bores(od: float, depth: float):
    """From about a fifth of the rim to where a third of it is left."""
    root = od - 2 * depth
    return max(3, math.floor(root / 5)), math.floor(root * 0.62)


def straight_rows():
    for name, (p, a2, wide, depth, angle, rb, rt, high) in INCH.items():
        t, c = (f(math.radians(angle)) for f in (math.tan, math.cos))
        half = wide / 2 + rb * t - rb / c
        for belt, width in INCH_WIDTHS[name].items():
            for z in INCH_TEETH:
                od = z * p / math.pi - a2
                yield [name, belt, z, p, round(od, 3), width, depth,
                       round(half, 4), rb, angle, rt, high]
    for name, (p, a2, angle, rb, rt, high, few, many) in METRIC.items():
        t, c = (f(math.radians(angle)) for f in (math.tan, math.cos))
        for belt, width in METRIC_WIDTHS[name].items():
            for z, d in METRIC_PITCH[name].items():
                od = d - a2
                wide, depth = few if z <= 20 else many
                # the width is measured straight across at the outside
                out = math.sqrt((od / 2) ** 2 - (wide / 2) ** 2)
                half = wide / 2 - (out - od / 2 + depth) * t \
                    + rb * t - rb / c
                yield [name, belt, z, p, round(od, 3), width, depth,
                       round(half, 4), rb, angle, rt, high]


def round_rows():
    for name, (p, a2, high, ranges) in ROUND.items():
        for belt, width in ROUND_WIDTHS[name].items():
            for z in ROUND_TEETH[name]:
                depth, half, rb, angle, rt = [
                    r for r in ranges if r[0] <= z][-1][1:]
                od = z * p / math.pi - a2 + MORE.get((name, z), 0)
                flat = int(half > 0)
                yield [name, belt, z, p, round(od, 3), width, depth,
                       half, rb, angle, rt, high] + [
                       flat, flat, 1 - flat, 1 - flat]


def sizes(rows):
    for row in rows:
        name, belt, z = row[:3]
        least, most = bores(row[4], row[6])
        yield ["%s x %d x %g" % (name, z, belt)] + row[:12] + [least, most] \
            + row[12:]


COLUMNS = ["profile", "belt", "z", "p", "od", "width", "depth", "half",
           "rb", "flank", "rt", "flange", "bore_least", "bore_most"]
SWITCHES = ["on:Flat Groove", "on:Flat Grooves", "on:Round Groove",
            "on:Round Grooves"]
KIT = ("https://github.com/rob089/solidcraft-gear-kit commit "
       "5dd62f12d37ce15929fa0f9206cc598ed03f0de8, src/pulley.rs, MIT")
STDLIB = ("https://github.com/cadbuildr/stdlib commit "
          "fd127fc28c21e8866e49024c73f4ee7990744545, MIT")
TYPICAL = ("the toothed width and the flanges' height are the least the "
           "standard allows; the flanges' thickness and the bore's range are "
           "our own; hubs, keyways and set screws are in no standard and "
           "are not drawn")

if __name__ == "__main__":
    straight = list(sizes(straight_rows()))
    backbone("timing-pulley-straight", COLUMNS, next(
        r for r in straight if r[0] == "T5 x 20 x 10")[1:])
    table("timing-pulley-straight", [
        ("name", "Timing Pulley, Straight Teeth"),
        ("standard", "ISO 5294, ISO 17396"),
        ("category", "Motion/Belt Drives"),
        ("source", "XL and L: ISO 5294:1989 tables 2, 4 and 7 as IS "
         "11507:2009, https://law.resource.org/pub/in/bis/S01/"
         "is.11507.2009.pdf, the grooves the same in " + STDLIB + "; T5 and "
         "T10: DIN 7721-2, now ISO 17396, tables 1, 4 and 8 as in " + KIT
         + ", the grooves up to 20 teeth the same in cadbuildr stdlib"),
        ("typical", TYPICAL + "; the most teeth here is no limit of the "
                    "standard; the rounding at the bottom of an XL or L "
         "groove is the largest allowed"),
        ("one source", "T10 grooves above 20 teeth: solidcraft-gear-kit"),
        ("keywords", "timing belt pulley synchronous toothed belt wheel "
         "trapezoidal XL L T5 T10 DIN 7721 ISO 5296"),
        ("licence", "MIT, MIT solidcraft-gear-kit.txt; facts of public "
         "standards"),
        ("choose", "profile, belt, z"),
        ("free", "bore bore_least bore_most 0.5"),
    ], COLUMNS, straight)

    rounded = list(sizes(round_rows()))
    backbone("timing-pulley-round", COLUMNS + SWITCHES, next(
        r for r in rounded if r[0] == "5M x 20 x 15")[1:])
    table("timing-pulley-round", [
        ("name", "Timing Pulley, Round Teeth"),
        ("standard", "ISO 13050"),
        ("category", "Motion/Belt Drives"),
        ("source", "ISO 13050:2022 tables 14 and 16, profile H, with the "
         "widths and flanges, as in " + KIT + "; the grooves and the outside "
         "diameters found the same in a second open program, "
         "https://github.com/henmedia/layerling "
         "apps/web/src/lib/pulleyBelts.ts, looked at only to compare"),
        ("typical", TYPICAL + "; the most teeth here is no limit of the "
                    "standard"),
        ("keywords", "timing belt pulley synchronous toothed belt wheel "
         "curvilinear 5M 8M H5M H8M 5 mm 8 mm pitch"),
        ("licence", "MIT, MIT solidcraft-gear-kit.txt"),
        ("choose", "profile, belt, z"),
        ("free", "bore bore_least bore_most 0.5"),
    ], COLUMNS + SWITCHES, rounded)
