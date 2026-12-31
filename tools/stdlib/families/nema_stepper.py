"""The two big stepper motors, NEMA 34 and NEMA 42; the smaller ones are in
core/content.py.  The face is the XY plane, the shaft up Z.  How long the
body and the shaft are no standard says, so both are the user's own."""
from draw_second import Backbone, numbers

FAMILY = "nema-stepper"
NOTES = {
    "name": "Large Stepper Motor",
    "standard": "NEMA ICS 16",
    "category": "Motion/Motors",
    "source": "BOSL2 by Revar Desmera and its contributors, "
              "https://github.com/BelfrySCAD/BOSL2 commit e3d3317, "
              "nema_steppers.scad, and nowhere else. Shafts of other "
              "diameters are sold too: check yours",
    "licence": "BSD-2-Clause",
    "keywords": "stepping motor NEMA 34 NEMA 42 CNC drive",
    "choose": "frame",
}
COLUMNS = ["frame", "square", "pilot_height", "pilot", "spacing", "hole",
           "hole_depth", "shaft"]
ROWS = [
    ["NEMA 34", 86, 2, 73, 69.6, 6.5, 10, 14],
    ["NEMA 42", 110, 1.5, 55.5, 88.9, 8.5, 12.7, 19],
]
FREE = ["body_length 40 300", "shaft_length 10 120"]


def build() -> Backbone:
    b = Backbone()
    numbers(b, COLUMNS, ROWS[0])
    b.param("body_length", 80)
    b.param("shaft_length", 35, "from the face")
    b.param("corner", "0.05*square")
    b.param("half", "square/2")
    b.param("flat", "half - corner")
    s = b.drawing("Body")
    s.outline([("-flat", "-half"), ("flat", "-half"), ("half", "-flat"),
               ("half", "flat"), ("flat", "half"), ("-flat", "half"),
               ("-half", "flat"), ("-half", "-flat")])
    b.extrude("Body", s, "body_length", down=True)
    s = b.drawing("Pilot")
    s.circle("pilot")
    b.extrude("Pilot", s, "pilot_height")
    s = b.drawing("Shaft")
    s.circle("shaft")
    b.extrude("Shaft", s, "shaft_length")
    s = b.drawing("Mounting Holes")
    s.corners("spacing", "hole")
    b.cut("Mounting Holes", s, "hole_depth", down=True)
    return b


if __name__ == "__main__":
    build().save(FAMILY, NOTES, COLUMNS, [[r[0]] + r for r in ROWS], FREE)
