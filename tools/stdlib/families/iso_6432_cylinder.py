"""Round pneumatic cylinder, ISO 6432, bores 8 to 25.

The head's face, which the plate it is held in lies against, is the XY
plane; the nose thread goes through the plate up Z with the rod in it, and
the eye is at the far end, its pin along X."""
from draw_second import Backbone, numbers

FAMILY = "iso-6432-cylinder"
NOTES = {
    "name": "Round Pneumatic Cylinder",
    "standard": "ISO 6432",
    "category": "Pneumatics/Cylinders",
    "source": "ISO 6432:1985 Tables 1, 3 and 4, as its public preview "
              "prints them, https://cdn.standards.iteh.ai/samples/12787/"
              "ad920c8be66c48459ea0cce473c8c365/ISO-6432-1985.pdf; found the "
              "same in MitCad, https://github.com/mitcad/Mitcad commit "
              "7016b9d, tools/libraries/pneumatic-cylinders, MIT, which what "
              "the standard leaves open is from: rod, tube and head "
              "diameters, head and nose lengths, core holes. Those vary "
              "from maker to maker",
    "licence": "MIT",
    "keywords": "pneumatic air cylinder actuator piston mini round small",
    "choose": "bore",
}
COLUMNS = ["bore", "rod", "rod_thread", "thread", "thread_length",
           "nose_thread", "nose", "nose_length", "rod_out", "pin_to_rod",
           "pin", "eye_width", "pin_to_cap", "tube", "head", "head_length",
           "port_thread", "port"]
#        AL  MM  KK        AM  BE          -   WF  XC   CD EW L  -   -   -
ROWS = [
    [8, 4, "M4x0.7", 4, 12, "M12x1.25", 12, 12, 16, 64, 4, 8, 6, 10, 14, 10,
     "M5", 4.2],
    [10, 4, "M4x0.7", 4, 12, "M12x1.25", 12, 12, 16, 64, 4, 8, 6, 12, 14, 10,
     "M5", 4.2],
    [12, 6, "M6x1", 6, 16, "M16x1.5", 16, 16, 22, 75, 6, 12, 9, 14, 18, 12,
     "M5", 4.2],
    [16, 6, "M6x1", 6, 16, "M16x1.5", 16, 16, 22, 82, 6, 12, 9, 18, 20, 12,
     "M5", 4.2],
    [20, 8, "M8x1.25", 8, 20, "M22x1.5", 22, 20, 24, 95, 8, 16, 12, 22, 26,
     14, "G1/8", 8.8],
    [25, 10, "M10x1.25", 10, 22, "M22x1.5", 22, 22, 28, 104, 8, 16, 12, 28,
     30, 14, "G1/8", 8.8],
]
FREE = ["stroke 5 500 1", "extension 0 500"]


def build() -> Backbone:
    b = Backbone()
    numbers(b, COLUMNS, ROWS[0])
    b.param("stroke", 50)
    b.param("extension", 0, "how far the rod is out, up to the stroke")
    b.param("reach", "rod_out + min(extension, stroke)",
            "the rod's shoulder from the head's face")
    b.param("pin_at", "pin_to_rod - rod_out + stroke",
            "the rear pin below the head's face")
    b.param("body", "pin_at - pin_to_cap", "from the head's face to the cap's")

    s = b.drawing("Tube")
    s.circle("tube")
    b.extrude("Tube", s, "body", down=True)
    s = b.drawing("Head")
    s.circle("head")
    b.extrude("Head", s, "head_length", down=True)
    s = b.drawing("Cap", b.plane("Cap Face", "-body"))
    s.circle("head")
    b.extrude("Cap", s, "head_length")

    s = b.drawing("Nose Thread")
    s.circle("nose")
    b.extrude("Nose Thread", s, "nose_length")
    s = b.drawing("Rod")
    s.circle("rod")
    b.extrude("Rod", s, "reach")
    s = b.drawing("Rod Thread", b.plane("Rod Shoulder", "reach"))
    s.circle("thread")
    b.extrude("Rod Thread", s, "thread_length")

    s = b.drawing("Eye", "YZ")
    s.outline([("-pin", "-pin_at"), ("pin", "-pin_at"), ("pin", "-body"),
               ("-pin", "-body")])
    b.extrude("Eye", s, "eye_width", both=True)
    s = b.drawing("Eye End", "YZ")
    s.circle("2*pin", "0", "-pin_at")
    b.extrude("Eye End", s, "eye_width", both=True)
    s = b.drawing("Pin Hole", "YZ")
    s.circle("pin", "0", "-pin_at")
    b.cut("Pin Hole", s, "2*eye_width", both=True)

    s = b.drawing("Ports", b.plane("Port Side", "-head/2", "XZ"))
    s.circle("port", "0", "-head_length/2")
    s.circle("port", "0", "-(body - head_length/2)")
    b.cut("Ports", s, "(head - rod)/3")
    return b


if __name__ == "__main__":
    build().save(FAMILY, NOTES, COLUMNS,
                 [["%d" % r[0]] + r for r in ROWS], FREE)
