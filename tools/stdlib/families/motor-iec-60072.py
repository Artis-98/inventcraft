"""IEC motors by frame and mounting: writes motor-iec-60072.icpart and .csv.

    python tools/stdlib/families/motor-iec-60072.py

The motor lies as it does in a machine: the feet stand on XY, the shaft is
at the frame's height over it and points along +X, its shoulder on YZ.  A
motor without feet lies the same way, so changing the mounting leaves the
shaft where it is.
"""
from drive_backbone import Backbone, table

FAMILY = "motor-iec-60072"

# frame: H, A, B, C, K of the feet; D, E of the shaft
FRAMES = {
    "56": (56, 90, 71, 36, 5.8, 9, 20),
    "63": (63, 100, 80, 40, 7, 11, 23),
    "71": (71, 112, 90, 45, 7, 14, 30),
    "80": (80, 125, 100, 50, 10, 19, 40),
    "90S": (90, 140, 100, 56, 10, 24, 50),
    "90L": (90, 140, 125, 56, 10, 24, 50),
    "100L": (100, 160, 140, 63, 12, 28, 60),
    "112M": (112, 190, 140, 70, 12, 28, 60),
    "132S": (132, 216, 140, 89, 12, 38, 80),
    "132M": (132, 216, 178, 89, 12, 38, 80),
    "160M": (160, 254, 210, 108, 14.5, 42, 110),
    "160L": (160, 254, 254, 108, 14.5, 42, 110),
}
# flange number: N spigot, P outside, S free hole, tapped hole and what it
# is drilled, T spigot height, how thick (for guidance, IS 2223)
FLANGES = {
    65: (50, 80, 5.8, "M5", 4.2, 2.5, None),
    75: (60, 90, 5.8, "M5", 4.2, 2.5, None),
    85: (70, 105, 7, "M6", 5.0, 2.5, None),
    100: (80, 120, 7, "M6", 5.0, 3, None),
    115: (95, 140, 10, "M8", 6.8, 3, 9),
    130: (110, 160, 10, "M8", 6.8, 3.5, 9),
    165: (130, 200, 12, "M10", 8.5, 3.5, 10),
    215: (180, 250, 14.5, "M12", 10.2, 4, 11),
    265: (230, 300, 14.5, "M12", 10.2, 4, 12),
    300: (250, 350, 18.5, "M16", 14.0, 5, 13),
}
# which flange a frame has: with free holes (B5), with tapped ones (B14)
# 56 with free holes: IS 1231 gives it 115, everyday practice 100, and no
# second open source settles it, so it is left out
ON_FRAME = {"56": (115, 65), "63": (115, 75), "71": (130, 85),
            "80": (165, 100), "90S": (165, 115), "90L": (165, 115),
            "100L": (215, 130), "112M": (215, 130), "132S": (265, 165),
            "132M": (265, 165), "160M": (300, None), "160L": (300, None)}
# typical and no part of the standard: the body's diameter and about how long
# it is behind the shaft's shoulder (56 and 160: the other frames carried on)
BODY = {"56": (108, 170), "63": (120, 190), "71": (136, 220),
        "80": (152, 250),
        "90S": (170, 280), "90L": (170, 305), "100L": (190, 340),
        "112M": (215, 370), "132S": (255, 430), "132M": (255, 470),
        "160M": (310, 580), "160L": (310, 620)}
FRONT = 10                              # an end shield without a flange


def backbone() -> None:
    b = Backbone([
        ("H", "80"), ("A", "125"), ("B", "100"), ("C", "50"), ("K", "10"),
        ("D", "19"), ("E", "40"),
        ("M", "165"), ("N", "130"), ("S", "12"), ("T", "3.5"),
        ("front", "200"), ("thick", "%g" % FRONT), ("deep", "%g" % FRONT),
        ("neck", "129"), ("body", "152"), ("L", "250"),
        ("foot", "H/10"), ("edge", "1.5*K"), ("neck_end", "thick + 0.35*C")])
    b.revolve("Motor", [(x, r and "H + " + r or "H") for x, r in (
        ("E", ""), ("E", "D/2"), ("0", "D/2"), ("0", "front/2"),
        ("-thick", "front/2"), ("-thick", "neck/2"),
        ("-neck_end", "neck/2"), ("-neck_end", "body/2"),
        ("-L", "body/2"), ("-L", ""))], about=9)

    s = b.sketch("Spigot", "YZ")
    b.circle(s, "0", "H", "N")
    b.extrude("Spigot", s, "T", "YZ")

    s = b.sketch("Flange Holes", "YZ")
    at = "M/2*sqrt(0.5)"
    for y in (at, "-" + at):
        for sign in "+-":
            b.circle(s, y, "H %s %s" % (sign, at), "S")
    b.extrude("Flange Holes", s, "deep", "YZ", operation="cut", down=True)

    near, far = "-(C - edge)", "-(C + B + edge)"
    for name, y, high in (("Feet", "A/2 + edge", "foot"),
                          ("Pedestal", "0.35*body", "H")):
        s = b.sketch(name)
        b.outline(s, [(far, "-(%s)" % y), (near, "-(%s)" % y), (near, y),
                      (far, y)])
        b.extrude(name, s, high)
    s = b.sketch("Foot Holes")
    for x in ("-C", "-(C + B)"):
        for y in ("A/2", "-A/2"):
            b.circle(s, x, y, "K")
    b.extrude("Foot Holes", s, "foot", operation="cut")

    b.doc.material = "Aluminium 6061"
    b.save(FAMILY)


def rows():
    for frame, (h, a, bb, c, k, d, e) in FRAMES.items():
        body, length = BODY[frame]
        least, most = round(length * 0.85, -1), round(length * 1.5, -1)
        neck = round(body * 0.85)
        big, small = ON_FRAME[frame]
        for mounting, number in (("B3 foot", None), ("B5 flange", big),
                                 ("B35 foot and flange", big),
                                 ("B14 face", small)):
            feet = "foot" in mounting
            if number is None and not feet:
                continue
            row = {"size": "%s %s" % (frame, mounting.split()[0]),
                   "frame": frame, "mounting": mounting, "H": h, "D": d,
                   "E": e, "body": body, "L_least": least, "L_most": most,
                   "front": neck, "thick": FRONT, "deep": FRONT,
                   "neck": neck - 4,
                   "on:Spigot": int(bool(number)),
                   "on:Flange Holes": int(bool(number)),
                   "on:Feet": int(feet), "on:Pedestal": int(feet),
                   "on:Foot Holes": int(feet)}
            # a size has a number for every parameter, also for the feet or
            # the flange it has not got
            row.update(A=a, B=bb, C=c, K=k)
            n, p, free, thread, drill, t, thick = FLANGES[number or big]
            row.update(M=number or big, N=n, T=t, S=free)
            if number:
                row.update(front=p)
                if mounting == "B14 face":
                    row.update(flange="FT%d" % number, S=drill,
                               thread=thread, deep=2 * int(thread[1:]),
                               neck=min(neck, p - 4))
                else:           # clear of the screws behind the flange
                    row.update(flange="FF%d" % number, thick=thick,
                               deep=thick, neck=min(neck, int(
                                   number - 3 * free)))
            if frame == "56" and number == 115:
                continue
            yield [row.get(c, "") for c in COLUMNS]


COLUMNS = ["size", "frame", "mounting", "flange", "H", "A", "B", "C", "K",
           "D", "E", "M", "N", "S", "thread", "T", "front", "thick", "deep",
           "neck", "body", "L_least", "L_most", "on:Spigot",
           "on:Flange Holes", "on:Feet", "on:Pedestal", "on:Foot Holes"]


if __name__ == "__main__":
    backbone()
    table(FAMILY, [
        ("name", "Electric Motor"),
        ("standard", "IEC 60072-1"),
        ("category", "Motion/Motors"),
        ("source", "feet and flanges: IEC 60072-1:2022 tables 1 and 2 in "
         "the free sample https://cdn.standards.iteh.ai/samples/104321/"
         "8d1e44b286384bae9a9257f9d87f7f2b/IEC-60072-1-2022.pdf, the same "
         "in IS 1231:1974 and IS 2223:1983, "
         "https://law.resource.org/pub/in/bis/S05/is.1231.1974.pdf and "
         "is.2223.1983.pdf beside it (also the shaft ends and which flange a "
         "frame has); shaft ends of 63 to 132 the same in cad-parts, "
         "https://github.com/liwuzhan/cad-parts commit "
         "e65285e5a7c6347cb94e4a674b84abc637f2d3ab, MIT"),
        ("typical", "body diameter and length vary by maker and are in no "
         "standard; from cad-parts for 63 to 132, our own for 56 and 160"),
        ("one source", "shaft ends of 56 and 160 and the flange of 160: "
         "IS 1231 and IS 2223 alone; 56 with a flange is left out, the "
         "sources differ"),
        ("keywords", "electric motor drive induction asynchronous three "
         "phase IEC frame B3 B5 B14 B35 foot flange face"),
        ("licence", "facts of public standards; body sizes MIT, "
         "MIT cad-parts.txt"),
        ("choose", "frame, mounting"),
        ("free", "L L_least L_most 1"),
    ], COLUMNS[1:], list(rows()))
