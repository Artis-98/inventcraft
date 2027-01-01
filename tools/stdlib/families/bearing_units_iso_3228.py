"""Insert bearing units: a pillow block, a square and an oval flange.

    python tools/stdlib/families/bearing_units_iso_3228.py

The pillow block stands on XY with its shaft along X at the standard's
height.  A flanged unit has its mounting face on XY and the shaft along Z.
The housing is the standard's outline, the bearing one body with it: a
placed unit is one part, as it is bought.

The lengths and widths of a housing are the largest the standard allows, so
a maker's own may be a little smaller; what is screwed on is exact.
"""
from drive_backbone import Backbone, table

# d: D; bearing with set screws in the inner ring, B = S + S1, widest outer
# ring (ISO 9628:1992 table 2)
BEARING = {
    20: (47, 12.7, 18.3, 17), 25: (52, 14.3, 19.8, 17),
    30: (62, 15.9, 22.2, 19), 35: (72, 17.5, 25.4, 20),
    40: (80, 19, 30.2, 21), 45: (85, 19, 30.2, 22),
    50: (90, 19, 32.6, 24), 55: (100, 22.2, 33.4, 25),
    60: (110, 25.4, 39.7, 27),
}
# Da: L, A, J, H, H1, N, N1 (ISO 3228 table 1)
PILLOW = {
    47: (134, 39, 96, 33.3, 17, 10.5, 16),
    52: (142, 39, 105, 36.5, 17, 10.5, 16),
    62: (167, 48, 121, 42.9, 20, 13, 19),
    72: (172, 48, 126, 47.6, 20, 13, 19),
    80: (186, 55, 136, 49.2, 20, 13, 19),
    85: (192, 55, 146, 54, 22, 13, 19),
    90: (208, 61, 159, 57.2, 23, 17, 20.5),
    100: (233, 61, 172, 63.5, 25, 17, 20.5),
    110: (243, 71, 186, 69.9, 27, 17, 22),
}
# Da: L, A, J, A1, A2, N (ISO 3228:2013 table 3)
SQUARE = {
    47: (88, 34, 63.5, 15, 19, 10.5), 52: (97, 35, 70, 15, 19, 11.5),
    62: (110, 38, 82.5, 16, 20, 11.5), 72: (119, 38, 92, 17, 21, 13),
    80: (132, 43, 101.5, 17, 24, 13), 85: (139, 45, 105, 18, 24, 13),
    90: (145, 48, 111, 20, 28, 17), 100: (164, 51, 130, 21, 31, 17),
    110: (177, 55, 143, 21, 34, 17),
}
# Da: H, L, A, J, A1, A2, N (ISO 3228:1993 table 3)
OVAL = {
    47: (113, 62, 34, 90, 15, 19, 10.5), 52: (125, 70, 35, 99, 15, 19, 11.5),
    62: (142, 83, 38, 116.5, 16, 20, 11.5), 72: (156, 96, 38, 130, 17, 21, 13),
    80: (172, 105, 43, 143.5, 17, 24, 13), 85: (180, 112, 45, 148.5, 18, 24, 13),
    90: (190, 117, 48, 157, 20, 28, 17), 100: (222, 134, 51, 184, 21, 31, 17),
    110: (238, 142, 60, 202, 21, 34, 17),
}
# no part of the standard: the round of the housing about the bearing, and
# how thick the inner ring is where it stands out
OWN = [("boss", "1.27*Da"), ("ring", "d + 0.36*(Da - d)")]
INSERT = ["d", "Da", "S", "S1", "C"]


def start(columns, row):
    return Backbone([(c, str(v)) for c, v in zip(columns, row)] + OWN)


def bearing(b, plane: str, middle: str, height: str, deep: str) -> None:
    """The bearing in its housing: a recess on either side leaves the outer
    ring, and the inner ring goes through it.  ``middle`` is where it sits
    along the shaft, from ``plane``, ``height`` how high the shaft is and
    ``deep`` how deep the recesses are."""
    for name, offset, down in (("Front Recess", "%s + C/2" % middle, False),
                               ("Rear Recess", "%s - C/2" % middle, True)):
        here = b.plane(name + " Plane", plane, offset)
        s = b.sketch(name, here)
        b.circle(s, "0", height, "Da")
        b.extrude(name, s, deep, here, operation="cut", down=down)
    end = b.plane("Bearing End", plane, "%s - S" % middle)
    for name, size, operation in (("Inner Ring", "ring", "join"),
                                  ("Bore", "d", "cut")):
        s = b.sketch(name, end)
        b.circle(s, "0", height, size)
        b.extrude(name, s, "S + S1", end, operation=operation)


def pillow() -> None:
    b = start(P_COLUMNS, next(pillow_rows())[1:])
    b.doc.params.add("body", "1.5*C")
    b.doc.params.evaluate_all()
    s = b.sketch("Foot")
    b.outline(s, [("-A/2", "-L/2"), ("A/2", "-L/2"), ("A/2", "L/2"),
                  ("-A/2", "L/2")])
    b.extrude("Foot", s, "H1")
    side = b.plane("Housing Side", "YZ", "-body/2")
    s = b.sketch("Housing", side)
    b.outline(s, [("-boss/2", "0"), ("boss/2", "0"), ("boss/2", "H"),
                  ("-boss/2", "H")], arcs={2: ("0", "H", True)})
    b.extrude("Housing", s, "body", side)
    # no deeper than the housing, or they would cut into the foot
    bearing(b, "YZ", "0", "H", "(body - C)/2")

    s = b.sketch("Bolt Slots")
    for sign in ("", "-"):
        y0, y1 = (sign + "(J/2 - (N1 - N)/2)", sign + "(J/2 + (N1 - N)/2)")
        if sign:
            y0, y1 = y1, y0
        b.outline(s, [("N/2", y0), ("N/2", y1), ("-N/2", y1), ("-N/2", y0)],
                  arcs={1: ("0", y1, True), 3: ("0", y0, True)})
    b.extrude("Bolt Slots", s, "H1", operation="cut")
    b.doc.material = "Steel, Mild"
    b.face("base")
    b.save("bearing-unit-pillow-iso-3228")


def square() -> None:
    b = start(S_COLUMNS, next(square_rows())[1:])
    b.doc.params.add("corner", "(L - J)/2")
    b.doc.params.evaluate_all()
    s = b.sketch("Flange")
    e, i = "L/2", "J/2"
    points, arcs = [], {}
    for n, (sx, sy) in enumerate((("", ""), ("-", ""), ("-", "-"),
                                  ("", "-"))):
        ends = [(sx + e, sy + i), (sx + i, sy + e)]
        points += ends if sx == sy else ends[::-1]
        arcs[2 * n] = (sx + i, sy + i, True)
    b.outline(s, points, arcs)
    b.extrude("Flange", s, "A1")
    s = b.sketch("Housing")
    b.circle(s, "0", "0", "boss")
    b.extrude("Housing", s, "A")
    bearing(b, "XY", "A2", "0", "A")
    s = b.sketch("Bolt Holes")
    for x in ("J/2", "-J/2"):
        for y in ("J/2", "-J/2"):
            b.circle(s, x, y, "N")
    b.extrude("Bolt Holes", s, "A1", operation="cut")
    b.doc.material = "Steel, Mild"
    b.face("base")
    b.save("bearing-unit-square-iso-3228")


def oval() -> None:
    b = start(O_COLUMNS, next(oval_rows())[1:])
    for name, text in (("end_r", "(H - J)/2"),
                       ("lean", "acos((L - 2*end_r)/J)")):
        b.doc.params.add(name, text)
    b.doc.params.evaluate_all()
    # two ends and the middle, joined by the lines that touch both
    mx, my = "L/2*cos(lean)", "L/2*sin(lean)"
    ex, ey = "(J/2 + end_r*cos(lean))", "end_r*sin(lean)"
    s = b.sketch("Flange")
    b.outline(s, [(ex, "-" + ey), (ex, ey), (mx, my), ("-" + mx, my),
                  ("-" + ex, ey), ("-" + ex, "-" + ey), ("-" + mx, "-" + my),
                  (mx, "-" + my)],
              arcs={0: ("J/2", "0", True), 2: ("0", "0", True),
                    4: ("-J/2", "0", True), 6: ("0", "0", True)})
    b.extrude("Flange", s, "A1")
    s = b.sketch("Housing")
    b.circle(s, "0", "0", "boss")
    b.extrude("Housing", s, "A")
    bearing(b, "XY", "A2", "0", "A")
    s = b.sketch("Bolt Holes")
    for x in ("J/2", "-J/2"):
        b.circle(s, x, "0", "N")
    b.extrude("Bolt Holes", s, "A1", operation="cut")
    b.doc.material = "Steel, Mild"
    b.face("base")
    b.save("bearing-unit-oval-iso-3228")


P_COLUMNS = INSERT + ["L", "A", "J", "H", "H1", "N", "N1"]
S_COLUMNS = INSERT + ["L", "A", "J", "A1", "A2", "N"]
O_COLUMNS = INSERT + ["H", "L", "A", "J", "A1", "A2", "N"]


def _rows(letters, housings):
    for d, (da, s, s1, c) in BEARING.items():
        yield ["%s%d" % (letters, 200 + d // 5), d, da, s, s1, c] \
            + list(housings[da])


def pillow_rows():
    return _rows("UCP", PILLOW)


def square_rows():
    return _rows("UCF", SQUARE)


def oval_rows():
    return _rows("UCFL", OVAL)


NEW = ("https://cdn.standards.iteh.ai/samples/53719/"
       "c2837cd5df80466cadd129a4b265e556/ISO-3228-2013.pdf")
OLD = ("https://cdn.standards.iteh.ai/samples/8437/"
       "84d8782ad61f4e0f948e9d35e099f2bf/ISO-3228-1993.pdf")
BORES = ("; the bearing: ISO 9628:1992 table 2, https://cdn.standards.iteh."
         "ai/samples/17442/479020a83be040349e54a2377ae1694c/"
         "ISO-9628-1992.pdf")
OPEN = ("https://github.com/liwuzhan/cad-parts commit "
        "e65285e5a7c6347cb94e4a674b84abc637f2d3ab, MIT")
TYPICAL = ("the length and widths of the housing are the largest the "
           "standard allows, a maker's may be smaller, and the holes the "
           "smallest; how round the housing is about the bearing%s and the "
           "inner ring's thickness are our own; grease nipple and set screws "
           "are not drawn")


def head(name, source, typical, words):
    return [("name", name), ("standard", "ISO 3228"),
            ("category", "Motion/Bearing Units"), ("source", source + BORES),
            ("typical", typical),
            ("left out", "shafts below 20: the sources differ in which "
             "bearing they take; above 60: no open source has the bearing"),
            ("keywords", "housed insert bearing mounted ball bearing cast "
             "housing ISO 9628 JIS B 1557 JIS B 1559 GB/T 7810 " + words),
            ("licence", "facts of public standards, CC0-1.0"),
            ("choose", "d")]


if __name__ == "__main__":
    pillow()
    table("bearing-unit-pillow-iso-3228", head(
        "Pillow Block Bearing Unit",
        "ISO 3228 table 1, the same in the free samples of 2013, " + NEW
        + " and 1993, " + OLD + "; shaft, height and bolt distance the same "
        "within the slots' length in " + OPEN,
        TYPICAL % ", how wide it is there",
        "UCP pillow block plummer block foot"),
        P_COLUMNS, list(pillow_rows()))
    square()
    table("bearing-unit-square-iso-3228", head(
        "Square Flange Bearing Unit",
        "ISO 3228 table 3 in the free sample of 2013, " + NEW + ", the bolt "
        "distances the same in that of 1993, " + OLD + ", and within half a "
        "millimetre in " + OPEN, TYPICAL % "",
        "UCF square flange four bolt flanged"),
        S_COLUMNS, list(square_rows()))
    oval()
    table("bearing-unit-oval-iso-3228", head(
        "Oval Flange Bearing Unit",
        "ISO 3228:1993 table 3 in its free sample, " + OLD + "; the bolt "
        "distances the same within half a millimetre in " + OPEN,
        TYPICAL % "", "UCFL oval flange two bolt rhombic flanged"),
        O_COLUMNS, list(oval_rows()))
