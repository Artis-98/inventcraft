"""Compact pneumatic cylinder, ISO 21287, bores 20 to 100, male rod thread.

The front face is the XY plane and the rod comes out of it up Z."""
from draw_second import Backbone, numbers

FAMILY = "iso-21287-cylinder"
NOTES = {
    "name": "Compact Pneumatic Cylinder",
    "standard": "ISO 21287",
    "category": "Pneumatics/Cylinders",
    "source": "ISO 21287:2004 Table 2, as its public preview prints it, "
              "https://cdn.standards.iteh.ai/samples/34465/"
              "2ba250bf03e04ceba730d4fcfbc445f8/ISO-21287-2004.pdf; found "
              "the same in MitCad, https://github.com/mitcad/Mitcad commit "
              "7016b9d, tools/libraries/pneumatic-cylinders, MIT, which the "
              "rod diameter (not in the standard) and the ports' core holes "
              "are from. square is the largest the standard allows, a "
              "maker's may be smaller",
    "licence": "MIT",
    "keywords": "pneumatic air cylinder actuator piston compact short stroke",
    "choose": "bore",
}
COLUMNS = ["bore", "square", "spacing", "mount_thread", "tap", "tap_depth",
           "length", "rod", "rod_out", "rod_thread", "thread",
           "thread_length", "port_thread", "port", "port_in"]
#        AL   E    TG    RT   core  BG  ZA  -   WH  KK           A  EE core PL
ROWS = [
    [20, 38, 22, "M5", 4.2, 15, 37, 10, 6, "M8x1.25", 8, 16, "M5", 4.2, 5],
    [25, 41, 26, "M5", 4.2, 15, 39, 10, 6, "M8x1.25", 8, 16, "M5", 4.2, 5],
    [32, 50, 32.5, "M6", 5, 16, 44, 12, 7, "M10x1.25", 10, 19, "G1/8", 8.8,
     7.5],
    [40, 58, 38, "M6", 5, 16, 45, 12, 7, "M10x1.25", 10, 19, "G1/8", 8.8,
     7.5],
    [50, 70, 46.5, "M8", 6.8, 16, 45, 16, 8, "M12x1.25", 12, 22, "G1/8",
     8.8, 7.5],
    [63, 80, 56.5, "M8", 6.8, 16, 49, 16, 8, "M12x1.25", 12, 22, "G1/8",
     8.8, 7.5],
    [80, 96, 72, "M10", 8.5, 17, 54, 20, 10, "M16x1.5", 16, 28, "G1/8", 8.8,
     7.5],
    [100, 116, 89, "M10", 8.5, 17, 67, 20, 10, "M16x1.5", 16, 28, "G1/8",
     8.8, 7.5],
]
FREE = ["stroke 5 500 1", "extension 0 500"]


def build() -> Backbone:
    b = Backbone()
    numbers(b, COLUMNS, ROWS[0])
    b.param("stroke", 25)
    b.param("extension", 0, "how far the rod is out, up to the stroke")
    b.param("body", "length + stroke", "between the end faces")
    b.param("reach", "rod_out + min(extension, stroke)",
            "the rod's shoulder from the front face")

    s = b.drawing("Body")
    s.rectangle("square", "square")
    b.extrude("Body", s, "body", down=True)
    s = b.drawing("Rod")
    s.circle("rod")
    b.extrude("Rod", s, "reach")
    s = b.drawing("Rod Thread", b.plane("Rod Shoulder", "reach"))
    s.circle("thread")
    b.extrude("Rod Thread", s, "thread_length")

    s = b.drawing("Front Mounting Holes")
    s.corners("spacing", "tap")
    b.cut("Front Mounting Holes", s, "tap_depth", down=True)
    s = b.drawing("Rear Mounting Holes", b.plane("Rear Face", "-body"))
    s.corners("spacing", "tap")
    b.cut("Rear Mounting Holes", s, "tap_depth")

    s = b.drawing("Ports", b.plane("Port Side", "-square/2", "XZ"))
    s.circle("port", "0", "-port_in")
    s.circle("port", "0", "-(body - port_in)")
    b.cut("Ports", s, "(square - bore)/2")
    return b


if __name__ == "__main__":
    build().save(FAMILY, NOTES, COLUMNS,
                 [["%d" % r[0]] + r for r in ROWS], FREE)
