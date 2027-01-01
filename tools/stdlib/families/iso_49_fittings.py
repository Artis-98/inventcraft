"""Threaded pipe fittings in malleable cast iron, ISO 49 and EN 10242: the
elbow A1, the male and female elbow A4, the tee B1 and the cross C1.

The axes meet at the origin.  The run of a tee or a cross lies along X and
the branch goes up Z; an elbow has its ends on +X and +Z, the male one on
+Z.  A tapped end is drawn as its core hole as deep as the pipe goes in,
so the pipe's end stands at the bottom of it, z from the middle."""
import sys

from draw_fluid import ball
from draw_second import CUT, JOIN, Backbone, numbers

SOURCE = (
    "ISO 49:1983 Tables 3 and 6, as its public preview prints them, "
    "https://cdn.standards.iteh.ai/samples/3684/"
    "e37b35c7d34141eda577ccaed535d0b1/ISO-49-1983.pdf; the lengths found the "
    "same in ISO/R 49:1957 Table 4.1, https://cdn.standards.iteh.ai/samples/"
    "86/430e1b6737fe48528cdf6204a2dcf324/ISO-R-49-1957.pdf, and in IS "
    "1879:2010 Tables 4, 10 and 15, https://law.resource.org/pub/in/bis/S10/"
    "is.1879.2010.pdf, the lengths of engagement in EN 10242:2025 Table 5. "
    "Centre to end is exact; wall and the band at the ends are IS 1879's and "
    "typical only, as ISO 49 leaves them to the maker. Threads are drawn "
    "plain, at their core inside and at their largest outside")
COLUMNS = ["thread", "major", "core", "bore", "a", "engagement", "wall",
           "band", "band_width"]
#    R        major    core   DN   a   in  wall band  width
ROWS = [
    ["1/8", 9.728, 8.6, 6, 19, 7, 2, 1, 3],
    ["1/4", 13.157, 11.4, 8, 21, 10, 2.5, 1.3, 3.6],
    ["3/8", 16.662, 15, 10, 25, 10, 2.5, 1.3, 4],
    ["1/2", 20.955, 18.6, 15, 28, 13, 2.5, 1.5, 4.6],
    ["3/4", 26.441, 24.1, 20, 33, 15, 3, 1.5, 4.6],
    ["1", 33.249, 30.3, 25, 38, 17, 3, 1.8, 5.1],
    ["1 1/4", 41.91, 39, 32, 45, 19, 3.5, 1.8, 5.1],
    ["1 1/2", 47.803, 44.8, 40, 50, 19, 3.5, 2, 5.6],
    ["2", 59.614, 56.7, 50, 58, 24, 4, 2.3, 6.1],
    ["2 1/2", 75.184, 72.2, 65, 69, 27, 4.5, 2.5, 6.1],
    ["3", 87.884, 84.9, 80, 78, 30, 5, 2.8, 6.1],
    ["4", 113.03, 110.1, 100, 96, 36, 6, 3.3, 7.1],
    ["5", 138.43, 135.5, 125, 115, 40, 6.5, 4, 8.1],
    ["6", 163.83, 160.9, 150, 131, 40, 7.5, 4.6, 8.9]]
MALE = dict(zip([r[0] for r in ROWS], [25, 28, 32, 37, 43, 52, 60, 65, 74, 88,
                                       98, 118]))
WAYS = {"Right": ("YZ", False), "Left": ("YZ", True), "Top": ("XY", False),
        "Bottom": ("XY", True)}


def arm(b, way, name, diameter, start, end, operation=JOIN):
    """A round piece of one arm, from ``start`` to ``end`` off the middle."""
    base, down = WAYS[way]
    plane = base if start == "0" else b.plane(
        "%s %s Start" % (way, name), ("-(%s)" if down else "%s") % start,
        base)
    s = b.drawing("%s %s" % (way, name), plane)
    s.circle(diameter)
    b.extrude("%s %s" % (way, name), s, "%s - (%s)" % (end, start),
              operation, down=down)


def fitting(ways, columns=COLUMNS, male=""):
    def build() -> Backbone:
        b = Backbone()
        numbers(b, columns, ROWS[0] + ([MALE["1/8"]] if male else []))
        b.param("outside", "major + 2*wall")
        if len(ways) == 2:
            ball(b, "Middle", "outside")
        for way in ways:
            if way == male:
                arm(b, way, "Arm", "outside", "0", "b - engagement")
                arm(b, way, "Thread", "major", "b - engagement", "b")
                continue
            arm(b, way, "Arm", "outside", "0", "a")
            arm(b, way, "Band", "outside + 2*band", "a - band_width", "a")
        for way in ways:
            arm(b, way, "Bore", "bore", "0", "b" if way == male else "a",
                CUT)
            if way != male:
                arm(b, way, "Core", "core", "a - engagement", "a", CUT)
        return b
    return build


def notes(name, keywords):
    return {"name": name, "standard": "ISO 49",
            "category": "Piping/Threaded Fittings", "source": SOURCE,
            "licence": "MIT", "choose": "thread",
            "keywords": keywords + " malleable cast iron pipe threaded BSP "
                                   "EN 10242 ISO 7-1 Rp"}


HALF = COLUMNS + ["b"]
MADE = {
    "iso-49-elbow": (fitting(["Right", "Top"]), notes(
        "Threaded Elbow", "90 degree bend A1 female"), COLUMNS, ROWS),
    "iso-49-elbow-male": (fitting(["Right", "Top"], HALF, "Top"), notes(
        "Threaded Elbow, Male and Female", "90 degree street bend A4"),
                          HALF, [r + [MALE[r[0]]] for r in ROWS
                                 if r[0] in MALE]),
    "iso-49-tee": (fitting(["Right", "Left", "Top"]), notes(
        "Threaded Tee", "T branch B1 female"), COLUMNS, ROWS),
    # there is no 1/8 cross, and none over 4
    "iso-49-cross": (fitting(["Right", "Left", "Top", "Bottom"]), notes(
        "Threaded Cross", "four way C1 female"), COLUMNS, ROWS[1:-2]),
}

if __name__ == "__main__":
    for family_id in sys.argv[1:] or MADE:
        draw, said, columns, rows = MADE[family_id]
        draw().save(family_id, said, columns, [[r[0]] + r for r in rows])
