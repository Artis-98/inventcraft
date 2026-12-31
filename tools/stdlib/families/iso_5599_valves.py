"""Five port valves and the sub-bases they are bolted to: ISO 5599-1 sizes
1 to 6 and ISO 15407-1 sizes 18 and 26.

The mounting surface is the XY plane of both, ports 5, 4, 1, 2, 3 in a row
along X with port 1 at the origin and pilot port 14 on the left, so a valve
and its base placed on the same origin fit.  The surface, its slots and its
screws are the standard's; what is above it and under it is not in any
standard, and is drawn plain and typical."""
import sys

from draw_fluid import slot_across
from draw_second import Backbone, numbers

ITEH = "https://cdn.standards.iteh.ai/samples/"
ISO_5599 = (
    "ISO 5599-1:1989 Tables 1 and 2, as its public preview prints them, "
    + ITEH + "11670/ab79e5d886d3468682115717cbedbc43/ISO-5599-1-1989.pdf; "
    "found the same in ISO 5599-1:1978, " + ITEH +
    "2798/f8dd9eedf0074fb392a694b7b5f4518e/ISO-5599-1-1978.pdf, and in "
    "ISO 5599-2:1990, " + ITEH +
    "11671/17427b5a9a26446fbc6425460593db2a/ISO-5599-2-1990.pdf")
ISO_15407 = (
    "ISO 15407-1:2000 Table 1, as its public preview prints it, " + ITEH +
    "27625/72fe445526e140e188b03bf2968a24d8/ISO-15407-1-2000.pdf; found the "
    "same in ISO 15407-2:2003 Table 1, " + ITEH +
    "27626/1832fb87bdb44ea4bf553d839c77db7d/ISO-15407-2-2003.pdf")
BODY = (". The slots, screw holes and largest outline of the mounting "
        "surface are the standard's; the body over it and its solenoids are "
        "typical only, every maker's differ")
BASE = (". The slots, screw threads and smallest outline of the mounting "
        "surface are the standard's; thickness, the threaded ports in the "
        "sides and the holes that hold the base are typical only, every "
        "maker's differ")


def notes(name, standard, source, keywords, choose):
    return {"name": name, "standard": standard,
            "category": "Pneumatics/Valves", "source": source,
            "licence": "MIT", "keywords": keywords, "choose": choose}


VALVE_WORDS = ("solenoid directional control valve 5/2 pneumatic air "
               "electropneumatic spool")
BASE_WORDS = "subbase manifold plate valve pneumatic air ports"

# ------------------------------------------------------------ ISO 5599-1

FACE = ["A", "B", "C", "D", "G", "L1", "L2", "P", "W", "X", "screw_size"]
#   A    B  C     D   G  L1    L2    P     W    X     T
FACES = {
    1: [4.5, 9, 9, 14, 3, 32.5, 32.5, 8.5, 38, 16.5, 5],
    2: [7, 12, 10, 19, 3, 40.5, 40.5, 10, 50, 22, 6],
    3: [10, 16, 11.5, 24, 4, 53, 53, 13, 64, 29, 8],
    4: [13, 20, 14.5, 29, 4, 64.5, 77.5, 15.5, 74, 36.5, 8],
    5: [17, 25, 18, 34, 5, 79.5, 91.5, 19, 88, 42, 10],
    6: [20, 30, 22, 44, 5, 95, 105, 22.5, 108, 50.5, 10]}
THREADS = {3: "M3", 4: "M4", 5: "M5", 6: "M6", 8: "M8", 10: "M10"}
CORES = {3: 2.5, 4: 3.3, 5: 4.2, 6: 5, 8: 6.8, 10: 8.5}
CLEAR = {3: 3.4, 4: 4.5, 5: 5.5, 6: 6.6, 8: 9, 10: 11}


def surface(b):
    """What the slots are drawn from, in the standard's own letters."""
    b.param("near", "C", "the round ends' middles, on the long side")
    b.param("far", "X - C - A", "and on the short one")


def slots(b, name, depth, up):
    """The five ports and the two pilot ports, all in one cut."""
    s = b.drawing(name)
    for x, low, high in (("-2*B", "-near", "far"), ("-B", "-far", "near"),
                         ("0", "-near", "far"), ("B", "-far", "near"),
                         ("2*B", "-near", "far")):
        slot_across(s, x, low, high, "A")
    for x in ("-(2*B + P)", "2*B + P"):
        slot_across(s, x, "-G/2", "C", "G")
    b.cut(name, s, depth, down=not up)


def screws(s, diameter):
    """Over ports 5 and 3, and under ports 4 and 2."""
    for x, y in (("-2*B", "D"), ("2*B", "D"), ("-B", "-D"), ("B", "-D")):
        s.circle(diameter, x, y)


def block(b, name, left, right, width, height, down=False):
    s = b.drawing(name)
    s.outline([("-(%s)" % left, "-(%s)/2" % width),
               (right, "-(%s)/2" % width), (right, "(%s)/2" % width),
               ("-(%s)" % left, "(%s)/2" % width)])
    b.extrude(name, s, height, down=down)


def solenoid(b, name, plane, left):
    s = b.drawing(name, plane)
    s.outline([("-coil/2", "coil_up"), ("coil/2", "coil_up"),
               ("coil/2", "coil_up + coil"), ("-coil/2", "coil_up + coil")])
    b.extrude(name, s, "coil_length", down=left)


TOP = ["screw", "height", "coil", "coil_length", "coil_up"]
VALVE = ["solenoids", "on:Solenoid 12"] + FACE + TOP
#          H    typical coil: width, length, and how high it sits
TOPS = {1: [42, 30, 40, 6], 2: [50, 30, 40, 10], 3: [62, 36, 45, 14],
        4: [74, 36, 45, 20], 5: [88, 36, 45, 26], 6: [104, 36, 45, 34]}
VALVES = [["%d %s" % (n, said), said, both] + face + [CLEAR[face[-1]]]
          + TOPS[n] for n, face in FACES.items()
          for said, both in (("single", 0), ("double", 1))]


def valve(columns, rows, ports, holes):
    def build() -> Backbone:
        b = Backbone()
        numbers(b, columns, rows[0][1:])
        if "C" in columns:
            surface(b)
        block(b, "Body", "L2", "L1", "W", "height")
        solenoid(b, "Solenoid 14", b.plane("Left End", "-L2", "YZ"), True)
        solenoid(b, "Solenoid 12", b.plane("Right End", "L1", "YZ"), False)
        ports(b, "Ports", "A", True)
        s = b.drawing("Screw Holes")
        holes(s, "screw")
        b.cut("Screw Holes", s, "height")
        return b
    return build


UNDER = ["thread", "tap", "port_thread", "port", "pilot_thread", "pilot",
         "base_width", "ear", "hold_x", "hold_y", "hold"]
SUB = FACE + UNDER
#            ports           pilots      width, ear and holding holes
UNDERS = {1: ["G1/4", 11.4, "G1/8", 8.8, 54, 12, 38.5, 21, 5.5],
          2: ["G3/8", 15, "G1/8", 8.8, 66, 12, 46.5, 27, 5.5],
          3: ["G1/2", 18.6, "G1/8", 8.8, 84, 14, 60, 35, 6.6],
          4: ["G3/4", 24.1, "G1/8", 8.8, 98, 16, 72.5, 41, 9],
          5: ["G1", 30.3, "G1/8", 8.8, 112, 16, 87.5, 48, 9],
          6: ["G1 1/4", 39, "G1/8", 8.8, 136, 20, 105, 58, 11]}
SUBS = [["%d" % n] + face + [THREADS[face[-1]], CORES[face[-1]]] + UNDERS[n]
        for n, face in FACES.items()]


def sub_base(columns, rows, ports, holes, deep="0"):
    def build() -> Backbone:
        b = Backbone()
        numbers(b, columns, rows[0][1:])
        if "C" in columns:
            surface(b)
        b.param("port_down", "max(port/2 + 5, %s)" % deep,
                "the side ports' axes under the surface")
        block(b, "Base", "L2 + ear", "L1 + ear", "base_width",
              "2*port_down", down=True)
        ports(b, "Ports", "port_down", False)
        s = b.drawing("Screw Threads")
        holes(s, "tap")
        b.cut("Screw Threads", s, "2*screw_size", down=True)
        s = b.drawing("Holding Holes")
        for x in ("-(hold_x + L2 - L1)", "hold_x"):
            for y in ("-hold_y", "hold_y"):
                s.circle("hold", x, y)
        b.cut("Holding Holes", s, "2*port_down", down=True)
        # XZ looks along -Y, so its planes are counted that way
        s = b.drawing("Ports 5 1 3", b.plane("Front", "base_width/2", "XZ"))
        for x in ("-2*B", "0", "2*B"):
            s.circle("port", x, "-port_down")
        b.cut("Ports 5 1 3", s, "base_width/2", down=True)
        s = b.drawing("Ports 4 2", b.plane("Back", "-base_width/2", "XZ"))
        for x in ("-B", "B"):
            s.circle("port", x, "-port_down")
        b.cut("Ports 4 2", s, "base_width/2")
        for name, plane, at, far, down in (
                ("Pilot Port 14", "Left End", "-(L2 + ear)",
                 "L2 + ear - 2*B - P", False),
                ("Pilot Port 12", "Right End", "L1 + ear",
                 "L1 + ear - 2*B - P", True)):
            s = b.drawing(name, b.plane(plane, at, "YZ"))
            s.circle("pilot", "0", "-port_down")
            b.cut(name, s, far, down=down)
        return b
    return build


# ----------------------------------------------------------- ISO 15407-1

SMALL = ["A", "B", "D", "F", "G", "G1", "G2", "L1", "L2", "P", "W", "X",
         "X1", "pin_hole", "pin_depth", "screw_size"]
SMALLS = {18: [3.5, 7, 6.25, 3, 2, 8, 6, 25, 25, 6, 18, 6.5, 5.25, 3.2, 4,
               3],
          26: [5.5, 9.5, 9.5, 5, 3, 13, 9, 33, 33, 8.5, 26, 9, 8.5, 3.2, 4,
               4]}


def small_slots(b, name, depth, up):
    s = b.drawing(name)
    far, near = "X1 - A/2", "X - X1 - A/2"
    for x, low, high in (("-2*B", "-(%s)" % far, near),
                         ("-B", "-(%s)" % near, far),
                         ("0", "-(X - A)/2", "(X - A)/2"),
                         ("B", "-(%s)" % near, far),
                         ("2*B", "-(%s)" % far, near)):
        slot_across(s, x, low, high, "A")
    for x in ("-(2*B + P)", "2*B + P"):
        slot_across(s, x, "-(G2 - G/2)", "G1 - G2 - G/2", "G")
    b.cut(name, s, depth, down=not up)
    if not up:
        s = b.drawing("Locating Hole")
        s.circle("pin_hole", "-(2*B + F)", "D")
        b.cut("Locating Hole", s, "pin_depth", down=True)


def small_screws(s, diameter):
    s.circle(diameter, "0", "D")
    s.circle(diameter, "0", "-D")


SMALL_TOPS = {18: [34, 16, 30, 6], 26: [44, 22, 38, 8]}
SMALL_VALVE = ["solenoids", "on:Solenoid 12"] + SMALL + TOP
SMALL_VALVES = [["%d %s" % (n, said), said, both] + face
                + [CLEAR[face[-1]]] + SMALL_TOPS[n]
                for n, face in SMALLS.items()
                for said, both in (("single", 0), ("double", 1))]
SMALL_SUB = SMALL + UNDER
SMALL_UNDERS = {18: ["G1/8", 8.8, "M5", 4.2, 40, 9, 29, 15, 4.5],
                26: ["G1/4", 11.4, "M5", 4.2, 52, 11, 38, 20, 5.5]}
SMALL_SUBS = [["%d" % n] + face + [THREADS[face[-1]], CORES[face[-1]]]
              + SMALL_UNDERS[n] for n, face in SMALLS.items()]


MADE = {
    "iso-5599-1-valve": (
        valve(VALVE, VALVES, slots, screws), notes(
            "Solenoid Valve", "ISO 5599-1", ISO_5599 + BODY, VALVE_WORDS,
            "valve_size, solenoids"), VALVE, VALVES),
    "iso-5599-1-sub-base": (
        sub_base(SUB, SUBS, slots, screws), notes(
            "Valve Sub-base", "ISO 5599-1", ISO_5599 + BASE, BASE_WORDS,
            "valve_size"), SUB, SUBS),
    "iso-15407-1-valve": (
        valve(SMALL_VALVE, SMALL_VALVES, small_slots, small_screws), notes(
            "Compact Solenoid Valve", "ISO 15407-1", ISO_15407 + BODY,
            VALVE_WORDS, "valve_size, solenoids"), SMALL_VALVE,
        SMALL_VALVES),
    "iso-15407-1-sub-base": (
        # port 1's side port lies under a screw
        sub_base(SMALL_SUB, SMALL_SUBS, small_slots, small_screws,
                 "2*screw_size + 1.5 + port/2"), notes(
            "Compact Valve Sub-base", "ISO 15407-1", ISO_15407 + BASE,
            BASE_WORDS, "valve_size"), SMALL_SUB, SMALL_SUBS),
}

if __name__ == "__main__":
    for family_id in sys.argv[1:] or MADE:
        draw, said, columns, rows = MADE[family_id]
        draw().save(family_id, said, ["valve_size"] + columns,
                    [[r[0], r[0].split()[0]] + r[1:] for r in rows])
