"""What an ISO 15552 cylinder is held by, each a part of its own and chosen
by the cylinder's bore: the foot, the flange, the rear clevis, the rear eye
and the centre trunnion.

The face against the cylinder's cover is the XY plane and the cylinder
stands on it up Z, so the mounting drops onto either cover.  The trunnion
goes round the tube instead: its pins' axis is X and the cylinder's Z."""
import sys

from draw_second import Backbone, numbers

MITCAD = ("MitCad, https://github.com/mitcad/Mitcad commit 7016b9d, "
          "tools/libraries/pneumatic-cylinders, MIT")
ISO_6431 = (
    "ISO 6431:1983, as its public preview prints it, "
    "https://cdn.standards.iteh.ai/samples/12785/"
    "b1f6b69a60fa465282b670405fd12279/ISO-6431-1983.pdf, and "
    "IS 10143:1995, which is ISO 6431:1992, "
    "https://law.resource.org/pub/in/bis/S01/is.10143.1995.pdf")
COVER_FROM = "; the holes on the cover are ISO 15552:2018 Table 2's"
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
#
# reach is ISO 6431's XD - ZJ, and thickness is reach - L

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


# -------------------------------------------------------------- rear eye

EYE = COVER + ["thickness", "pin", "eye_width", "reach", "eye_radius"]
#              -   CD  EW  FL  MR
EYES = table([[10, 10, 26, 22, 11], [10, 12, 28, 25, 13],
              [12, 12, 32, 27, 13], [12, 16, 40, 32, 17],
              [16, 16, 50, 36, 17], [16, 20, 60, 41, 21],
              [20, 25, 70, 50, 26]])


def eye() -> Backbone:
    """A plate on the cover and one lug behind it, the pin along X."""
    b = Backbone()
    numbers(b, EYE, EYES[0])
    s = b.drawing("Plate")
    s.rectangle("square", "square")
    b.extrude("Plate", s, "thickness", down=True)
    s = b.drawing("Lug")
    s.rectangle("eye_width", "2*eye_radius")
    b.extrude("Lug", s, "reach", down=True)
    s = b.drawing("Lug End", "YZ")
    s.circle("2*eye_radius", "0", "-reach")
    b.extrude("Lug End", s, "eye_width", both=True)
    s = b.drawing("Pin Hole", "YZ")
    s.circle("pin", "0", "-reach")
    b.cut("Pin Hole", s, "2*eye_width", both=True)
    # the pilot ends inside the plate, so the lug stays whole
    s = b.drawing("Cover Screw Holes")
    s.corners("spacing", "screw_hole")
    b.cut("Cover Screw Holes", s, "thickness", down=True)
    s = b.drawing("Pilot Hole")
    s.circle("pilot + 1")
    b.cut("Pilot Hole", s, "thickness/2 + 2", down=True)
    return b


# -------------------------------------------------------------- trunnion

TRUNNION = ["bore", "pin", "pin_length", "shoulders", "height", "opening",
            "length", "mid_stroke_0"]
#             TD  TL  TM   UW   -      -   XV
TRUNNIONS = [[32, 12, 12, 50, 65, 47, 20, 73],
             [40, 16, 16, 63, 75, 54.6, 24, 82.5],
             [50, 16, 16, 75, 95, 65.8, 24, 90],
             [63, 20, 20, 90, 105, 79.9, 28, 97.5],
             [80, 20, 20, 110, 130, 98.7, 28, 110],
             [100, 25, 25, 132, 145, 122.2, 36, 120],
             [125, 25, 25, 160, 175, 147.6, 36, 145]]


def trunnion() -> Backbone:
    """A frame round the tube with a pin on either side."""
    b = Backbone()
    numbers(b, TRUNNION[:-1], TRUNNIONS[0])
    s = b.drawing("Frame")
    s.rectangle("shoulders", "height")
    b.extrude("Frame", s, "length", both=True)
    s = b.drawing("Pins", "YZ")
    s.circle("pin")
    b.extrude("Pins", s, "shoulders + 2*pin_length", both=True)
    s = b.drawing("Opening")
    s.rectangle("opening", "opening")
    b.cut("Opening", s, "2*length", both=True)
    return b


MADE = {
    "iso-15552-foot": (foot, notes(
        "Cylinder Foot", ISO_6431 + ", both Table 7" + COVER_FROM + ". The "
        "plate's own outline and thickness are typical, from " + MITCAD,
        "angle bracket mounting pneumatic MS1"), FOOT, FEET),
    "iso-15552-flange": (flange, notes(
        "Cylinder Flange", MITCAD + "; the flange's holes found the same in "
        "ISO 6431:1992 Table 3, as its public preview prints it, "
        "https://cdn.standards.iteh.ai/samples/12786/"
        "d0b4428d4ced4ce19a67658690aeba88/ISO-6431-1992.pdf, where width is "
        "only held under a largest. Width, square and thickness vary from "
        "maker to maker", "plate mounting pneumatic MF1 MF2"), FLANGE, FLANGES),
    "iso-15552-rear-clevis": (clevis, notes(
        "Cylinder Rear Clevis", ISO_6431 + ", both Table 5" + COVER_FROM
        + ". Found the same in " + MITCAD,
        "swivel mounting pin pneumatic MP2"), CLEVIS, CLEVISES),
    "iso-15552-rear-eye": (eye, notes(
        "Cylinder Rear Eye", ISO_6431 + ", both Table 6" + COVER_FROM
        + ". The eye is as round as the standard allows at most",
        "swivel mounting pin tenon plain eye pneumatic MP4"), EYE, EYES),
    "iso-15552-trunnion": (trunnion, notes(
        "Cylinder Centre Trunnion", ISO_6431 + ", both Table 8. The pins "
        "and their shoulders are the standard's, height is its largest; "
        "the opening is made to go round this library's cylinder and it and "
        "the length are typical only", "swivel mounting pins middle "
        "intermediate pneumatic MT4"), TRUNNION, TRUNNIONS),
}

if __name__ == "__main__":
    for family_id in sys.argv[1:] or MADE:
        draw, said, columns, rows = MADE[family_id]
        draw().save(family_id, said, columns,
                    [["%d" % r[0]] + r for r in rows])
