"""What an ISO 15552 cylinder is held by, each a part of its own and chosen
by the cylinder's bore: the foot, the flange and the rear clevis.

The face against the cylinder's cover is the XY plane and the cylinder
stands on it up Z, so the mounting drops onto either cover."""
import sys

from draw_second import Backbone, numbers

MITCAD = ("MitCad, https://github.com/mitcad/Mitcad commit 7016b9d, "
          "tools/libraries/pneumatic-cylinders, MIT")
ALONE = (MITCAD + ", and nowhere else: it says it compared the tables of "
         "several makers, the standard's own is not public. Check it "
         "against the one you buy")
COVER = ["bore", "square", "spacing", "screw_hole", "pilot"]
COVERS = [[32, 45, 32.5, 6.6, 30], [40, 54, 38, 6.6, 35],
          [50, 64, 46.5, 9, 40], [63, 75, 56.5, 9, 45],
          [80, 93, 72, 11, 45], [100, 110, 89, 11, 55],
          [125, 134, 110, 13.5, 60]]


def table(rows):
    return [cover + row for cover, row in zip(COVERS, rows)]


def notes(name, source, keywords):
    return {"name": name, "standard": "ISO 15552",
            "category": "Pneumatics/Cylinder Mountings", "source": source,
            "licence": "MIT", "keywords": keywords, "choose": "bore"}


def cover_holes(b, depth):
    """The four screws into the cover, and room for its pilot."""
    s = b.drawing("Cover Screw Holes")
    s.corners("spacing", "screw_hole")
    b.cut("Cover Screw Holes", s, depth, down=True)
    s = b.drawing("Pilot Hole")
    s.circle("pilot + 1")
    b.cut("Pilot Hole", s, depth, down=True)


# ------------------------------------------------------------------ foot

FOOT = COVER + ["axis_height", "thickness", "foot_spacing", "foot_offset",
                "foot_hole"]
#              AH  AT TR  AU  AB
FEET = table([[32, 4, 32, 24, 7], [36, 4, 36, 28, 9], [45, 5, 45, 32, 9],
              [50, 5, 50, 32, 9], [63, 6, 63, 41, 12], [71, 6, 75, 41, 14],
              [90, 8, 90, 45, 16]])


def foot() -> Backbone:
    """An angle: its plate on the cover, its foot away from the cylinder,
    ``axis_height`` under the cylinder's axis."""
    b = Backbone()
    numbers(b, FOOT, FEET[0])
    s = b.drawing("Plate")
    s.outline([("-square/2", "-axis_height"), ("square/2", "-axis_height"),
               ("square/2", "square/2"), ("-square/2", "square/2")])
    b.extrude("Plate", s, "thickness", down=True)
    b.param("half", "foot_spacing/2 + foot_hole")
    s = b.drawing("Foot")
    s.outline([("-half", "-axis_height"), ("half", "-axis_height"),
               ("half", "-(axis_height - thickness)"),
               ("-half", "-(axis_height - thickness)")])
    b.extrude("Foot", s, "foot_offset + foot_hole", down=True)
    cover_holes(b, "thickness")
    # XZ looks along -Y, so its planes are counted that way
    s = b.drawing("Foot Holes", b.plane("Base", "axis_height", "XZ"))
    s.circle("foot_hole", "-foot_spacing/2", "-foot_offset")
    s.circle("foot_hole", "foot_spacing/2", "-foot_offset")
    b.cut("Foot Holes", s, "thickness", down=True)
    return b


# ---------------------------------------------------------------- flange

FLANGE = COVER + ["width", "thickness", "flange_spacing",
                  "flange_spacing_2", "flange_hole"]
#                 UF   MF  TF   R   FB
FLANGES = table([[80, 10, 64, 32, 7], [90, 10, 72, 36, 9],
                 [110, 12, 90, 45, 9], [120, 12, 100, 50, 9],
                 [150, 16, 126, 63, 12], [170, 16, 150, 75, 14],
                 [205, 20, 180, 90, 16]])


def flange() -> Backbone:
    b = Backbone()
    numbers(b, FLANGE, FLANGES[0])
    s = b.drawing("Flange")
    s.rectangle("width", "square")
    b.extrude("Flange", s, "thickness", down=True)
    cover_holes(b, "thickness")
    s = b.drawing("Flange Holes")
    for x in ("-", ""):
        for y in ("-", ""):
            s.circle("flange_hole", x + "flange_spacing/2",
                     y + "flange_spacing_2/2")
    b.cut("Flange Holes", s, "thickness", down=True)
    return b


# ----------------------------------------------------------- rear clevis

CLEVIS = COVER + ["thickness", "pin", "gap", "reach", "width"]
#                  -   CD  CB  FL  UB
CLEVISES = table([[10, 10, 26, 22, 45], [10, 12, 28, 25, 52],
                  [12, 12, 32, 27, 60], [12, 16, 40, 32, 70],
                  [16, 16, 50, 36, 90], [16, 20, 60, 41, 110],
                  [20, 25, 70, 50, 130]])


def clevis() -> Backbone:
    """A plate on the cover and two lugs behind it, the pin along X."""
    b = Backbone()
    numbers(b, CLEVIS, CLEVISES[0])
    s = b.drawing("Plate")
    s.rectangle("square", "square")
    b.extrude("Plate", s, "thickness", down=True)
    s = b.drawing("Lugs")
    s.rectangle("width", "2*pin")
    b.extrude("Lugs", s, "reach", down=True)
    s = b.drawing("Lug Ends", "YZ")
    s.circle("2*pin", "0", "-reach")
    b.extrude("Lug Ends", s, "width", both=True)
    s = b.drawing("Gap", b.plane("Plate Back", "-thickness"))
    s.rectangle("gap", "3*pin")
    b.cut("Gap", s, "reach + 2*pin", down=True)
    s = b.drawing("Pin Hole", "YZ")
    s.circle("pin", "0", "-reach")
    b.cut("Pin Hole", s, "2*width", both=True)
    cover_holes(b, "thickness")
    return b


MADE = {
    "iso-15552-foot": (foot, notes(
        "Cylinder Foot", ALONE, "angle bracket mounting pneumatic MS1"), FOOT, FEET),
    "iso-15552-flange": (flange, notes(
        "Cylinder Flange", MITCAD + "; the flange's holes found the same in "
        "ISO 6431:1992 Table 3, as its public preview prints it, "
        "https://cdn.standards.iteh.ai/samples/12786/"
        "d0b4428d4ced4ce19a67658690aeba88/ISO-6431-1992.pdf, where width is "
        "only held under a largest. Width, square and thickness vary from "
        "maker to maker", "plate mounting pneumatic MF1 MF2"), FLANGE, FLANGES),
    "iso-15552-rear-clevis": (clevis, notes(
        "Cylinder Rear Clevis", ALONE, "swivel mounting pin pneumatic MP2"),
                              CLEVIS, CLEVISES),
}

if __name__ == "__main__":
    for family_id in sys.argv[1:] or MADE:
        draw, said, columns, rows = MADE[family_id]
        draw().save(family_id, said, columns,
                    [["%d" % r[0]] + r for r in rows])
