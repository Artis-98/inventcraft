"""Parallel keys: writes parallel-key-iso-773.icpart and .csv.

    python tools/stdlib/families/parallel-key-iso-773.py

The underside is on XY with its middle at the origin, the key runs along X.
"""
from drive_backbone import Backbone, table

FAMILY = "parallel-key-iso-773"

# b x h, the shafts it is for (above, up to), t1 deep in the shaft, t2 in the
# hub, the shortest and longest it is made
KEYS = [
    (2, 2, 6, 8, 1.2, 1.0, 6, 20), (3, 3, 8, 10, 1.8, 1.4, 6, 36),
    (4, 4, 10, 12, 2.5, 1.8, 8, 45), (5, 5, 12, 17, 3, 2.3, 10, 56),
    (6, 6, 17, 22, 3.5, 2.8, 14, 70), (8, 7, 22, 30, 4, 3.3, 18, 90),
    (10, 8, 30, 38, 5, 3.3, 22, 110), (12, 8, 38, 44, 5, 3.3, 28, 140),
    (14, 9, 44, 50, 5.5, 3.8, 36, 160), (16, 10, 50, 58, 6, 4.3, 45, 180),
    (18, 11, 58, 65, 7, 4.4, 50, 200), (20, 12, 65, 75, 7.5, 4.9, 56, 220),
    (22, 14, 75, 85, 9, 5.4, 63, 250), (25, 14, 85, 95, 9, 5.4, 70, 280),
    (28, 16, 95, 110, 10, 6.4, 80, 320), (32, 18, 110, 130, 11, 7.4, 90, 360),
    (36, 20, 130, 150, 12, 8.4, 100, 400),
]


def backbone() -> None:
    b = Backbone([("b", "8"), ("h", "7"), ("L", "40")])
    s = b.sketch("Round Ends")
    x, y = "(L - b)/2", "b/2"
    b.outline(s, [("-" + x, "-" + y), (x, "-" + y), (x, y), ("-" + x, y)],
              arcs={1: (x, "0", True), 3: ("-" + x, "0", True)})
    b.extrude("Round Ends", s, "h")
    s = b.sketch("Square Ends")
    b.outline(s, [("-L/2", "-" + y), ("L/2", "-" + y), ("L/2", y),
                  ("-L/2", y)])
    b.extrude("Square Ends", s, "h")
    b.doc.material = "Steel"
    b.face("underside")
    b.save(FAMILY)


def rows():
    for form, square in (("A round ends", 0), ("B square ends", 1)):
        for b, h, above, to, t1, t2, least, most in KEYS:
            yield ["%s %dx%d" % (form[0], b, h), form, "%dx%d" % (b, h),
                   "%d to %d" % (above, to), b, h, t1, t2, least, most,
                   1 - square, square]


if __name__ == "__main__":
    backbone()
    table(FAMILY, [
        ("name", "Parallel Key"),
        ("standard", "ISO 773 / DIN 6885-1"),
        ("category", "Motion/Keys"),
        ("source", "IS 2048:1983 tables 1 and 3, "
         "https://law.resource.org/pub/in/bis/S01/is.2048.1983.pdf; the same "
         "after BS 4235-1 at https://roymech.org/Useful_Tables/Keyways/"
         "keyways.html; sections 2x2 to 16x10 and their keyways also in "
         "cadbuildr stdlib, https://github.com/cadbuildr/stdlib commit "
         "fd127fc28c21e8866e49024c73f4ee7990744545, MIT"),
        ("typical", "the small chamfer on the edges is not drawn"),
        ("keywords", "key keyway feather shaft hub DIN 6885 "
         "BS 4235"),
        ("licence", "facts of a public standard, CC0-1.0"),
        ("choose", "form, section"),
        ("free", "L L_least L_most 1"),
    ], ["form", "section", "shaft", "b", "h", "t1", "t2", "L_least",
        "L_most", "on:Round Ends", "on:Square Ends"], list(rows()))
