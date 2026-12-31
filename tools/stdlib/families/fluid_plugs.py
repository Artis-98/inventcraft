"""Two turned parts of a pipe system: the hexagon socket screw plug of
DIN 908 and the plug of a quick coupling to ISO 6150.

Both have their shoulder on the XY plane: the screw plug's collar stands
up Z and its thread goes down, the coupling plug goes up into its socket."""
import sys

from draw_fluid import half_section, hexagon
from draw_second import Backbone, numbers

# ------------------------------------------------------------- DIN 908

SCREW = ["thread", "major", "collar", "collar_height", "thread_length",
         "flats", "socket_depth"]
#   d1            d2  c   i   s   t
SCREWS = [
    ["G1/8", 9.728, 14, 3, 8, 5, 5], ["G1/4", 13.157, 18, 3, 12, 6, 7],
    ["G3/8", 16.662, 22, 3, 12, 8, 7.5], ["G1/2", 20.955, 26, 4, 14, 10, 7.5],
    ["G3/4", 26.441, 32, 4, 16, 12, 9], ["G1", 33.249, 39, 5, 16, 17, 9],
    ["G1 1/4", 41.91, 49, 5, 16, 22, 10.5],
    ["G1 1/2", 47.803, 55, 5, 16, 24, 10.5],
    ["M10x1", 10, 14, 3, 8, 5, 5], ["M12x1.5", 12, 17, 3, 12, 6, 7],
    ["M14x1.5", 14, 19, 3, 12, 6, 7], ["M16x1.5", 16, 21, 3, 12, 8, 7.5],
    ["M18x1.5", 18, 23, 4, 12, 8, 7.5], ["M20x1.5", 20, 25, 4, 14, 10, 7.5],
    ["M22x1.5", 22, 27, 4, 14, 10, 7.5], ["M24x1.5", 24, 29, 4, 14, 12, 7.5],
    ["M26x1.5", 26, 31, 4, 16, 12, 9], ["M27x2", 27, 32, 4, 16, 12, 9],
    ["M30x1.5", 30, 36, 4, 16, 17, 9], ["M30x2", 30, 36, 4, 16, 17, 9],
    ["M33x2", 33, 39, 5, 16, 17, 9], ["M36x1.5", 36, 42, 5, 16, 19, 10.5],
    ["M36x2", 36, 42, 5, 16, 19, 10.5], ["M42x1.5", 42, 49, 5, 16, 22, 10.5],
    ["M42x2", 42, 49, 5, 16, 22, 10.5], ["M48x2", 48, 55, 5, 16, 24, 10.5]]


def screw_plug() -> Backbone:
    b = Backbone()
    numbers(b, SCREW, SCREWS[0])
    s = b.drawing("Collar")
    s.circle("collar")
    b.extrude("Collar", s, "collar_height")
    s = b.drawing("Thread")
    s.circle("major")
    b.extrude("Thread", s, "thread_length", down=True)
    s = b.drawing("Socket", b.plane("Top", "collar_height"))
    hexagon(s, "flats")
    b.cut("Socket", s, "socket_depth", down=True)
    return b


# ------------------------------------------------------------ ISO 6150

# d1, d2 and d3 of the standard by name: a part's own dimensions are
# called d1, d2 ... already
PLUG = ["series", "nominal", "tip", "land", "neck", "shank", "reach",
        "groove", "groove_width", "nose", "bore", "shoulder",
        "shoulder_length"]
# nose: how long d1 is from the tip.  groove: the tip to the flat of the
# groove, groove_width that flat.  Series A gives l2 and l3 at the rim of
# the groove and l4, the land's width, so they are turned into these.
SERIES_A = [[6, 4.5, 6, 4.5, 11, 16, 7, 3, .5],
            [10, 8, 10, 8, 15, 20, 8.5, 5.5, 1],
            [13, 11, 13, 11, 18, 21, 8.5, 5.5, 1],
            [15, 13, 15, 13, 20, 24, 8.5, 5.5, 1],
            [18, 16, 18, 16, 23, 27, 8.5, 5.5, 1]]
SERIES_B = [[7, 4.55, 6.5, 4.45, 7, 20, 5, 8, 2.5],
            [12, 8.2, 11, 7.9, 11.9, 23.6, 5.4, 9.4, 2.8],
            [15, 11, 14.4, 11.6, 15.2, 26.1, 7.65, 12.3, 2.6],
            [17, 14.4, 16.8, 14.3, 16.8, 34.8, 9.55, 14.7, 2.8],
            [23, 20.55, 23, 20.45, 23, 35, 6.5, 10.7, 3]]


def _a(n, d1, d2, d3, d4, l1, l2, l3, l4):
    slope = (d2 - d3) / 2
    return ["A", n, d1, d2, d3, d2, l1, l2 + slope, l3 - 2 * slope,
            l2 - l4 - (d2 - d1) / 2, d3 - 2, d4, 5]


def _b(n, d1, d2, d3, d6, l1, l5, l6, l7):
    return ["B", n, d1, d2, d3, d6, l1, l6, l7, l5, d3 - 2, d6 + 4, 5]


PLUGS = [_a(*r) for r in SERIES_A] + [_b(*r) for r in SERIES_B]


def coupling_plug() -> Backbone:
    b = Backbone()
    numbers(b, PLUG[1:], PLUGS[0][1:])
    b.param("up", "(land - tip)/2", "every slope is 45 degrees")
    b.param("down", "(land - neck)/2")
    b.param("back", "(shank - neck)/2")
    half_section(b, "Plug", [
        ("bore/2", "-shoulder_length"), ("shoulder/2", "-shoulder_length"),
        ("shoulder/2", "0"), ("shank/2", "0"),
        ("shank/2", "reach - groove - groove_width - back"),
        ("neck/2", "reach - groove - groove_width"),
        ("neck/2", "reach - groove"),
        ("land/2", "reach - groove + down"), ("land/2", "reach - nose - up"),
        ("tip/2", "reach - nose"), ("tip/2", "reach"), ("bore/2", "reach")])
    return b


def notes(name, standard, category, source, keywords, choose):
    return {"name": name, "standard": standard, "category": category,
            "source": source, "licence": "MIT", "keywords": keywords,
            "choose": choose}


MADE = {
    "din-908-screw-plug": (screw_plug, notes(
        "Hexagon Socket Screw Plug", "DIN 908", "Piping/Threaded Fittings",
        "DIN 908:2012-04 as https://www.fasten.it/en/norms/norm/din_908 "
        "gives it; the G threads found the same in IS 12096:1987 Table 1, "
        "https://law.resource.org/pub/in/bis/S01/is.12096.1987.pdf, collar, "
        "length and flats of all the threads in "
        "https://www.cki-com.ru/catalog/product/din908/. The thread is "
        "drawn plain and its undercut left out",
        "blanking plug oil drain vent collar inside hexagon hydraulic "
        "pneumatic", "thread"), SCREW, SCREWS),
    "iso-6150-coupling-plug": (coupling_plug, notes(
        "Quick Coupling Plug", "ISO 6150", "Pneumatics/Fittings",
        "ISO 6150:1988 Tables 1 and 2, as its public preview prints them, "
        "https://cdn.standards.iteh.ai/samples/12391/"
        "e0446fae88c24d7ab32fbf34b204f74f/SIST-ISO-6150-1997.pdf, and IS "
        "15097:2002, https://law.resource.org/pub/in/bis/S01/"
        "is.15097.2002.pdf. What goes into the socket is the standard's; the "
        "bore, the shoulder and what is behind it are typical only, and the "
        "hose tail or thread there is left out. Series A is for 10 bar, "
        "series B for 16 bar", "compressed air hose nipple connector",
        "series, nominal"), PLUG, PLUGS),
}

if __name__ == "__main__":
    for family_id in sys.argv[1:] or MADE:
        draw, said, columns, rows = MADE[family_id]
        names = ["%s %s" % (r[0], r[1]) if columns is PLUG else r[0]
                 for r in rows]
        draw().save(family_id, said, columns,
                    [[n] + r for n, r in zip(names, rows)])
