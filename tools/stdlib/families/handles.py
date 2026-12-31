"""What a hand turns: the ball knob of DIN 319, the palm grip of DIN 6335,
the star grip of DIN 6336, and knurled nuts and screws, DIN 466, 467, 464
and 653.

Grips and nuts stand on the XY plane and go up Z with the thread in their
middle.  The screws have the face that bears on XY and their thread goes
down.  Knurling is not drawn."""
import math
import sys

from draw_fluid import side, slot_across
from draw_second import Backbone, numbers

LAW = "https://law.resource.org/pub/in/bis/S01/is."
FASTEN = "https://www.fasten.it/en/norms/norm/din_%s"
CKI = "https://www.cki-com.ru/catalog/product/din%s/"
CORE = {"M2": 1.6, "M2.5": 2.05, "M3": 2.5, "M4": 3.3, "M5": 4.2, "M6": 5,
        "M8": 6.8, "M10": 8.5, "M12": 10.2, "M16": 14, "M20": 17.5}


def notes(name, standard, source, keywords, choose,
          category="Machine Parts/Knobs and Handles"):
    return {"name": name, "standard": standard, "category": category,
            "source": source,
            "licence": "MIT", "keywords": keywords, "choose": choose}


# --------------------------------------------------------------- DIN 319

BALL = ["diameter", "thread", "tap", "height", "thread_depth"]
#          d1  d2      h     t
BALLS = [[16, "M4", 15, 6], [20, "M5", 18, 7.5], [25, "M6", 22.5, 9],
         [32, "M8", 29, 12], [40, "M10", 37, 15], [50, "M12", 46, 18]]
BALLS = [[d, m, CORE[m], h, t] for d, m, h, t in BALLS]


def ball_knob() -> Backbone:
    """A ball cut flat at its foot, so that it is ``height`` high."""
    b = Backbone()
    numbers(b, BALL, BALLS[0])
    b.param("middle", "height - diameter/2")
    b.param("foot", "2*sqrt(height*(diameter - height))")
    s = b.drawing("Ball", "XZ")
    value = b.value
    r, up = value("diameter/2"), value("middle")
    low = math.atan2(-up, value("foot/2"))
    arc = s.add_arc((0.0, up), r, low, math.pi / 2)
    centre, first, last = s.entities[arc].points
    s._at(centre, "0", "middle")
    s._at(first, "foot/2", "0")
    s._at(last, "0", "height")
    s.add_line_ids(last, s.origin)
    s.add_line_ids(s.origin, first)
    b.revolve("Ball", s)
    s = b.drawing("Thread")
    s.circle("tap")
    b.cut("Thread", s, "thread_depth")
    return b


# ------------------------------------------------------ DIN 6335 and 6336

GRIP = ["diameter", "thread", "tap", "hub", "height", "hub_height"]
#          d1  d4     d2  h1  h3
PALMS = [[32, "M6", 12, 21, 10], [40, "M8", 14, 26, 14],
         [50, "M10", 18, 34, 20], [63, "M12", 20, 42, 25],
         [80, "M16", 25, 52, 30], [100, "M20", 32, 65, 38]]
STARS = [[32, "M6", 12, 21, 10, 26], [40, "M8", 14, 26, 13, 34],
         [50, "M10", 18, 34, 17, 42], [63, "M12", 20, 42, 21, 52],
         [80, "M16", 25, 52, 25, 64]]
PALMS = [r[:2] + [CORE[r[1]]] + r[2:] for r in PALMS]
STAR = GRIP + ["waist"]
STARS = [r[:2] + [CORE[r[1]]] + r[2:] for r in STARS]


def grip(b, head):
    s = b.drawing("Hub")
    s.circle("hub")
    b.extrude("Hub", s, "height")
    head(b.plane("Head Foot", "hub_height"), "height - hub_height")
    s = b.drawing("Thread")
    s.circle("tap")
    b.cut("Thread", s, "height")
    return b


def palm() -> Backbone:
    b = Backbone()
    numbers(b, GRIP, PALMS[0])
    b.param("arm", "0.3*diameter", "typical")

    def head(plane, thick):
        s = b.drawing("Arms X", plane)
        reach = "(diameter - arm)/2"
        slot_across(s, "0", "-" + reach, reach, "arm", along_x=True)
        b.extrude("Arms X", s, thick)
        s = b.drawing("Arms Y", plane)
        slot_across(s, "0", "-" + reach, reach, "arm")
        b.extrude("Arms Y", s, thick)
        s = b.drawing("Palm", plane)
        s.circle("0.55*diameter")
        b.extrude("Palm", s, thick)
    return grip(b, head)


def star(points=7) -> Backbone:
    b = Backbone()
    numbers(b, STAR, STARS[0])
    b.param("scallop", "0.26*diameter", "typical")

    def head(plane, thick):
        s = b.drawing("Head", plane)
        s.circle("diameter")
        b.extrude("Head", s, thick)
        s = b.drawing("Scallops", plane)
        for i in range(points):
            turn = 360.0 * (i + 0.5) / points + 90
            s.circle("scallop", *[
                side(b, "%.9f*(waist + scallop)/2" % f(math.radians(turn)))
                for f in (math.cos, math.sin)])
        b.cut("Scallops", s, thick)
    return grip(b, head)


# --------------------------------------- DIN 466, 467 nuts, 464, 653 screws

NUT = ["thread", "tap", "head", "head_height", "collar", "height"]
LIMITS = ["shortest", "longest"]
SCREW = ["thread", "major", "head", "head_height"] + LIMITS + ["collar",
                                                               "height"]
#          dk  k    ds  h   low h
KNURLED = {"M2": [9, 2, 4.5, 5.3, 2.5], "M2.5": [11, 2.5, 5, 6.5, 3],
           "M3": [12, 2.5, 6, 7.5, 3], "M4": [16, 3.5, 8, 9.5, 4],
           "M5": [20, 4, 10, 11.5, 5], "M6": [24, 5, 12, 15, 6],
           "M8": [30, 6, 16, 18, 8], "M10": [36, 8, 20, 23, 10]}
HIGH_NUTS = [[m, CORE[m]] + v[:4] for m, v in KNURLED.items()]
LOW_NUTS = [[m, CORE[m]] + v[:3] + v[4:] for m, v in KNURLED.items()]
# the shortest and the longest there are
HIGH_LONG = [[3, 10], [3, 12], [4, 16], [5, 18], [6, 20], [8, 25], [12, 30],
             [18, 40]]
LOW_LONG = [[4, 16], [5, 18], [6, 20], [8, 25], [10, 30], [12, 30], [16, 35],
            [20, 40]]
HIGH_SCREWS = [[m, float(m[1:])] + v[:2] + long + v[2:4]
               for (m, v), long in zip(KNURLED.items(), HIGH_LONG)]
LOW_SCREW = SCREW[:6]
LOW_SCREWS = [r[:4] + long for r, long in zip(HIGH_SCREWS, LOW_LONG)]


def body(b, collar=True):
    """The knurled head on top, its collar under it."""
    if collar:
        s = b.drawing("Collar")
        s.circle("collar")
        b.extrude("Collar", s, "height")
        s = b.drawing("Head", b.plane("Head Foot", "height - head_height"))
    else:
        s = b.drawing("Head")
    s.circle("head")
    b.extrude("Head", s, "head_height")


def nut() -> Backbone:
    b = Backbone()
    numbers(b, NUT, HIGH_NUTS[0])
    body(b)
    s = b.drawing("Thread")
    s.circle("tap")
    b.cut("Thread", s, "height")
    return b


def screw(columns, collar):
    def build() -> Backbone:
        b = Backbone()
        row = dict(zip(SCREW, HIGH_SCREWS[0]))
        own = [c for c in columns if c not in LIMITS]
        numbers(b, own, [row[c] for c in own])
        b.param("length", 6)
        body(b, collar)
        s = b.drawing("Thread")
        s.circle("major")
        b.extrude("Thread", s, "length", down=True)
        return b
    return build


def knurled(name, number, table, words):
    return notes(name, "DIN %s" % number, (FASTEN + "; found the same in IS "
                 "%s and in " + CKI + ". Fillets and knurling are left out")
                 % (number, table, number),
                 "knurled thumb hand tightened round " + words, "thread",
                 "Fasteners/%s/Knurled" % (
                     "Nuts" if "Nut" in name else "Screws"))


NUTS_IN = ("3460:1991 Table 1, which is taken from DIN 466 and 467, " + LAW
           + "3460.1991.pdf,")
SCREWS_IN = "3726:2003 Table 1, " + LAW + "3726.2003.pdf,"
LENGTH = ["length shortest longest 1"]
MADE = {
    "din-319-ball-knob": (ball_knob, notes(
        "Ball Knob", "DIN 319", "DIN 319:2013-04 form C, "
        + FASTEN % 319 + "; found the same in " + CKI % 319 + ". The flat at "
        "the foot is what height leaves of the ball, within 1 mm of the "
        "standard's rounded value. The recess round the thread is left out",
        "handle lever end round plastic", "diameter"), BALL, BALLS),
    "din-6335-palm-grip": (palm, notes(
        "Palm Grip", "DIN 6335", "DIN 6335:2008-05 form D, "
        + FASTEN % 6335 + "; found the same in IS 2804:1998 Table 1, " + LAW
        + "2804.1998.pdf, and in " + CKI % 6335 + ". Diameter, height, hub "
        "and thread are the standard's, the shape of the four arms typical. "
        "The wider hole over the thread, on which they differ, is left out",
        "cross handle clamping knob four lobe", "diameter"), GRIP, PALMS),
    "din-6336-star-grip": (star, notes(
        "Star Grip", "DIN 6336", "IS 2909:1998 Table 1, which is taken from "
        "DIN 6336, " + LAW + "2909.1998.pdf; found the same, and "
        "the waist with it, in https://www.wegertseder.com/Download/techdat/"
        "DIN-6336-Sterngriffe-D-mit-Durchgangsgewinde.pdf and in "
        + CKI % 6336 + ", but that the last has M16 50 high. Diameter, waist, height, hub and "
        "thread are the standard's, the number and the shape of the points "
        "typical. The wider hole over the thread, on which they differ, is "
        "left out", "star knob clamping handle lobe", "diameter"), STAR,
        STARS),
    "din-466-knurled-nut": (nut, knurled(
        "Knurled Nut, High", 466, NUTS_IN, "thumb nut"), NUT, HIGH_NUTS),
    "din-467-knurled-nut": (nut, knurled(
        "Knurled Nut, Low", 467, NUTS_IN, "thumb nut thin"), NUT, LOW_NUTS),
    "din-464-knurled-screw": (screw(SCREW, True), knurled(
        "Knurled Screw, High", 464, SCREWS_IN, "thumb screw"), SCREW,
        HIGH_SCREWS, LENGTH),
    "din-653-knurled-screw": (screw(LOW_SCREW, False), knurled(
        "Knurled Screw, Low", 653, SCREWS_IN, "thumb screw thin"), LOW_SCREW,
        LOW_SCREWS, LENGTH),
}

if __name__ == "__main__":
    for family_id in sys.argv[1:] or MADE:
        draw, said, columns, rows = MADE[family_id][:4]
        draw().save(family_id, said, columns,
                    [["%s" % r[0]] + r for r in rows], *MADE[family_id][4:])
