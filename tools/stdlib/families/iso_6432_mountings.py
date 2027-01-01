"""What an ISO 6432 round cylinder is held by at its threaded nose: the
flange MF8, the foot MS3 and the nose nut MR3.

The face against the cylinder's head is the XY plane and the cylinder
stands on it up Z, so its nose goes through downwards, as with the
mountings of ISO 15552."""
import sys

from draw_fluid import hexagon
from draw_second import Backbone, numbers

SOURCE = ("ISO 6432:1985 %s, as its public preview prints it, "
          "https://cdn.standards.iteh.ai/samples/12787/"
          "ad920c8be66c48459ea0cce473c8c365/ISO-6432-1985.pdf; found the "
          "same in IS 12723:1988, https://law.resource.org/pub/in/bis/S01/"
          "is.12723.1988.pdf. ")
NOSE = ["bore", "nose_thread", "nose"]
NOSES = [[8, "M12x1.25", 12], [10, "M12x1.25", 12], [12, "M16x1.5", 16],
         [16, "M16x1.5", 16], [20, "M22x1.5", 22], [25, "M22x1.5", 22]]


def table(rows):
    return [nose + row for nose, row in zip(NOSES, rows)]


def notes(name, where, said, keywords):
    return {"name": name, "standard": "ISO 6432",
            "category": "Pneumatics/Cylinder Mountings",
            "source": SOURCE % where + said, "licence": "MIT",
            "keywords": keywords, "choose": "bore"}


def hole(b, name, diameter, depth):
    s = b.drawing(name)
    s.circle(diameter)
    b.cut(name, s, depth, down=True)


FLANGE = NOSE + ["width", "height", "thickness", "flange_spacing",
                 "flange_hole"]
#                  UF  UR WF-W TF  FB
FLANGES = table([[45, 25, 3, 30, 4.5], [53, 30, 3, 30, 4.5],
                 [55, 30, 4, 40, 5.5], [55, 30, 4, 40, 5.5],
                 [70, 40, 5, 50, 6.6], [70, 40, 5, 50, 6.6]])


def flange() -> Backbone:
    b = Backbone()
    numbers(b, FLANGE, FLANGES[0])
    s = b.drawing("Flange")
    s.rectangle("width", "height")
    b.extrude("Flange", s, "thickness", down=True)
    hole(b, "Nose Hole", "nose", "thickness")
    s = b.drawing("Flange Holes")
    s.circle("flange_hole", "-flange_spacing/2", "0")
    s.circle("flange_hole", "flange_spacing/2", "0")
    b.cut("Flange Holes", s, "thickness", down=True)
    return b


FOOT = NOSE + ["axis_height", "thickness", "width", "foot_spacing",
               "foot_offset", "foot_end", "foot_hole", "top"]
#               NH WF-W  US  TR XS-WF  AO  AB   -
FEET = table([[16, 3, 35, 25, 8, 6, 4.5, 12], [16, 3, 42, 25, 8, 6, 4.5, 12],
              [20, 4, 47, 32, 10, 7, 5.5, 15],
              [20, 4, 47, 32, 10, 7, 5.5, 15],
              [25, 5, 55, 40, 12, 8, 6.6, 20],
              [25, 5, 55, 40, 12, 8, 6.6, 20]])


def foot() -> Backbone:
    """An angle: its plate in front of the head, its foot back under the
    cylinder, ``axis_height`` under the axis."""
    b = Backbone()
    numbers(b, FOOT, FEET[0])
    s = b.drawing("Plate")
    s.outline([("-width/2", "-axis_height"), ("width/2", "-axis_height"),
               ("width/2", "top"), ("-width/2", "top")])
    b.extrude("Plate", s, "thickness", down=True)
    s = b.drawing("Foot")
    s.outline([("-width/2", "-axis_height"), ("width/2", "-axis_height"),
               ("width/2", "-(axis_height - thickness)"),
               ("-width/2", "-(axis_height - thickness)")])
    b.extrude("Foot", s, "foot_offset + foot_end")
    hole(b, "Nose Hole", "nose", "thickness")
    # XZ looks along -Y, so its planes are counted that way
    s = b.drawing("Foot Holes", b.plane("Base", "axis_height", "XZ"))
    s.circle("foot_hole", "-foot_spacing/2", "foot_offset")
    s.circle("foot_hole", "foot_spacing/2", "foot_offset")
    b.cut("Foot Holes", s, "thickness", down=True)
    return b


NUT = NOSE + ["flats", "height"]
#              KV  KW
NUTS = table([[19, 7], [19, 7], [24, 8], [24, 8], [32, 11], [32, 11]])


def nut() -> Backbone:
    b = Backbone()
    numbers(b, NUT, NUTS[0])
    s = b.drawing("Nut")
    hexagon(s, "flats")
    b.extrude("Nut", s, "height", down=True)
    hole(b, "Thread", "nose", "height")
    return b


MADE = {
    "iso-6432-flange": (flange, notes(
        "Round Cylinder Flange", "Table 2",
        "width and height are the largest it allows, the thickness is what "
        "its W leaves in front of the head", "plate mounting pneumatic nose "
        "MF8"), FLANGE, FLANGES),
    "iso-6432-foot": (foot, notes(
        "Round Cylinder Foot", "Table 5",
        "width and the foot's end are the largest it allows; the plate's "
        "thickness is the flange's and its height above the axis typical",
        "angle bracket mounting pneumatic nose MS3"), FOOT, FEET),
    "iso-6432-nose-nut": (nut, notes(
        "Round Cylinder Nose Nut", "Table 4",
        "flats and height are the largest it allows; the thread is drawn as "
        "a plain hole", "hexagon mounting nut pneumatic nose MR3"),
        NUT, NUTS),
}

if __name__ == "__main__":
    for family_id in sys.argv[1:] or MADE:
        draw, said, columns, rows = MADE[family_id]
        draw().save(family_id, said, columns,
                    [["%d" % r[0]] + r for r in rows])
