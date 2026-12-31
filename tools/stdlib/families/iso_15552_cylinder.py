"""Pneumatic cylinder, ISO 15552, bores 32 to 125.

The front cover's face is the XY plane and the rod comes out of it up Z,
so the cylinder drops onto the plate it is screwed to.  ``stroke`` makes it
longer, ``extension`` slides the rod out, never past the stroke."""
from draw_second import Backbone, numbers

FAMILY = "iso-15552-cylinder"
NOTES = {
    "name": "Pneumatic Cylinder",
    "standard": "ISO 15552",
    "category": "Pneumatics/Cylinders",
    "source": "ISO 15552:2018 Table 2, as its public preview prints it, "
              "https://cdn.standards.iteh.ai/samples/66921/"
              "dfef77e8d3c54609b1532f15ac6a75cb/ISO-15552-2018.pdf; "
              "found the same in MitCad, https://github.com/mitcad/Mitcad "
              "commit 7016b9d, tools/libraries/pneumatic-cylinders, MIT, "
              "which the rod diameter and the ports' core holes are from. "
              "square is the largest the standard allows, a maker's may be "
              "smaller",
    "licence": "MIT",
    "keywords": "pneumatic air cylinder actuator piston profile tie rod ISO 6431 VDMA 24562",
    "choose": "bore",
}
COLUMNS = ["bore", "square", "spacing", "mount_thread", "tap", "tap_depth",
           "length", "rod", "rod_out", "pilot", "pilot_front", "pilot_rear",
           "nose_out", "rod_thread", "thread", "thread_length", "port_thread",
           "port", "port_in"]
#        AL    E    TG    RT    core   BG  l8   MM  WH  B  VD VA l2  KK
#        (nominal)  A   EE  core  PL
ROWS = [
    [32, 50, 32.5, "M6", 5, 16, 94, 12, 26, 30, 4, 4, 20, "M10x1.25", 10,
     22, "G1/8", 8.8, 13],
    [40, 58, 38, "M6", 5, 16, 105, 16, 30, 35, 4, 4, 22, "M12x1.25", 12,
     24, "G1/4", 11.4, 14],
    [50, 70, 46.5, "M8", 6.8, 16, 106, 20, 37, 40, 4, 4, 29, "M16x1.5", 16,
     32, "G1/4", 11.4, 14],
    [63, 85, 56.5, "M8", 6.8, 16, 121, 20, 37, 45, 4, 4, 29, "M16x1.5", 16,
     32, "G3/8", 15, 16],
    [80, 105, 72, "M10", 8.5, 17, 128, 25, 46, 45, 4, 4, 35, "M20x1.5", 20,
     40, "G3/8", 15, 16],
    [100, 130, 89, "M10", 8.5, 17, 138, 25, 51, 55, 4, 4, 38, "M20x1.5", 20,
     40, "G1/2", 18.6, 18],
    [125, 157, 110, "M12", 10.2, 20, 160, 32, 65, 60, 6, 6, 50, "M27x2", 27,
     54, "G1/2", 18.6, 18],
]
FREE = ["stroke 5 1250 1", "extension 0 1250"]


def build() -> Backbone:
    b = Backbone()
    numbers(b, COLUMNS, ROWS[0])
    b.param("stroke", 100)
    b.param("extension", 0, "how far the rod is out, up to the stroke")
    b.param("body", "length + stroke", "between the covers' faces")
    b.param("cover", "max(2*port_in, tap_depth + 4)")
    b.param("reach", "rod_out + min(extension, stroke)",
            "the rod's shoulder from the front face")

    s = b.drawing("Tube")
    s.rectangle("0.94*square", "0.94*square")
    b.extrude("Tube", s, "body", down=True)
    s = b.drawing("Front Cover")
    s.rectangle("square", "square")
    b.extrude("Front Cover", s, "cover", down=True)
    rear = b.plane("Rear Face", "-body")
    s = b.drawing("Rear Cover", rear)
    s.rectangle("square", "square")
    b.extrude("Rear Cover", s, "cover")

    s = b.drawing("Front Pilot")
    s.circle("pilot")
    b.extrude("Front Pilot", s, "pilot_front")
    s = b.drawing("Nose")
    s.circle("0.85*pilot")
    b.extrude("Nose", s, "nose_out")
    s = b.drawing("Rear Pilot", rear)
    s.circle("pilot")
    b.extrude("Rear Pilot", s, "pilot_rear", down=True)

    s = b.drawing("Rod")
    s.circle("rod")
    b.extrude("Rod", s, "reach")
    end = b.plane("Rod Shoulder", "reach")
    s = b.drawing("Rod Thread", end)
    s.circle("thread")
    b.extrude("Rod Thread", s, "thread_length")

    s = b.drawing("Front Mounting Holes")
    s.corners("spacing", "tap")
    b.cut("Front Mounting Holes", s, "tap_depth", down=True)
    s = b.drawing("Rear Mounting Holes", rear)
    s.corners("spacing", "tap")
    b.cut("Rear Mounting Holes", s, "tap_depth")

    side = b.plane("Port Side", "-square/2", "XZ")
    s = b.drawing("Ports", side)
    s.circle("port", "0", "-port_in")
    s.circle("port", "0", "-(body - port_in)")
    b.cut("Ports", s, "(square - bore)/2")
    return b


if __name__ == "__main__":
    build().save(FAMILY, NOTES, COLUMNS,
                 [["%d" % r[0]] + r for r in ROWS], FREE)
