"""Shaft collar with a grub screw, DIN 705 form A, bores 2 to 70.

One face is the XY plane, the shaft along Z; the screw comes in from +Y."""
from draw_second import Backbone, numbers

FAMILY = "din-705-collar"
NOTES = {
    "name": "Shaft Collar",
    "standard": "DIN 705",
    "category": "Motion/Shaft Collars",
    "source": "IS 2995:1988 Table 1, "
              "https://law.resource.org/pub/in/bis/S01/is.2995.1988.pdf, "
              "and the page on DIN 705 at "
              "https://www.fasten.it/en/norms/norm/din_705: the sizes both "
              "have alike; 2.5, 10 and 36, where they differ, are left "
              "out",
    "licence": "CC0-1.0",
    "keywords": "set collar adjusting ring stop ring lock shaft IS 2995",
    "choose": "bore",
}
COLUMNS = ["bore", "width", "outside", "screw", "tap"]
#        d1  b   d2   d3    core
ROWS = [
    [2, 3.5, 6, "M2", 1.6], [3, 5, 7, "M2", 1.6], [4, 5, 8, "M2.5", 2.05],
    [5, 6, 10, "M3", 2.5], [6, 8, 12, "M4", 3.3], [8, 8, 16, "M4", 3.3],
    [12, 12, 22, "M6", 5], [14, 12, 25, "M6", 5],
    [16, 12, 28, "M6", 5], [18, 14, 32, "M6", 5], [20, 14, 32, "M6", 5],
    [22, 14, 36, "M6", 5], [25, 16, 40, "M8", 6.8], [30, 16, 45, "M8", 6.8],
    [32, 16, 50, "M8", 6.8], [40, 18, 63, "M10", 8.5],
    [45, 18, 70, "M10", 8.5], [50, 18, 80, "M10", 8.5],
    [56, 18, 80, "M10", 8.5], [63, 20, 90, "M10", 8.5],
    [70, 20, 100, "M10", 8.5],
]


def build() -> Backbone:
    b = Backbone()
    numbers(b, COLUMNS, ROWS[5])
    b.param("chamfer", "0.1*width")
    s = b.drawing("Collar", "XZ")
    s.outline([("bore/2", "0"), ("outside/2 - chamfer", "0"),
               ("outside/2", "chamfer"), ("outside/2", "width - chamfer"),
               ("outside/2 - chamfer", "width"), ("bore/2", "width")])
    b.revolve("Collar", s)
    s = b.drawing("Screw Hole", b.plane("Screw Side", "-outside/2", "XZ"))
    s.circle("tap", "0", "width/2")
    b.cut("Screw Hole", s, "outside/2")
    return b


if __name__ == "__main__":
    build().save(FAMILY, NOTES, COLUMNS,
                 [["%g" % r[0]] + r for r in ROWS])
