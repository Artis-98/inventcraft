"""Ball screw shafts: writes ball-screw-iso-3408.icpart and .csv.

    python tools/stdlib/families/ball-screw-iso-3408.py

A plain round bar of the nominal diameter from XY up +Z, as the library's
trapezoidal screws are.
"""
from drive_backbone import Backbone, table

FAMILY = "ball-screw-iso-3408"
LEADS = (1, 2, 2.5, 3, 4, 5, 6, 8, 10, 12, 16, 20, 25, 32, 40)
# nominal diameter: its least and greatest lead, all of LEADS between them
RANGE = {6: (1, 2.5), 8: (1, 3), 10: (1, 6), 12: (2, 12), 16: (2, 16),
         20: (3, 20), 25: (4, 25), 32: (4, 32), 40: (5, 40), 50: (5, 40),
         63: (5, 40), 80: (6, 40), 100: (10, 40), 125: (10, 40),
         160: (12, 40)}


def rows():
    for d, (least, most) in RANGE.items():
        for lead in LEADS:
            if least <= lead <= most:
                yield ["%dx%g" % (d, lead), d, lead, lead, 4 * d, 6000]


if __name__ == "__main__":
    b = Backbone([("d", "20"), ("lead", "5"), ("L", "300")])
    b.revolve("Screw", [("0", "0"), ("L", "0"), ("L", "d/2"), ("0", "d/2")])
    b.doc.material = "Steel"
    b.face("end")
    b.save(FAMILY)
    table(FAMILY, [
        ("name", "Ball Screw"),
        ("standard", "ISO 3408-2"),
        ("category", "Motion/Lead Screws"),
        ("source", "nominal diameters and leads that both editions have: ISO "
         "3408-2:1991 as IS 14872-2:2000, table 2, https://law.resource.org/"
         "pub/in/bis/S01/is.14872.2.2000.pdf, and ISO 3408-2:2021, table 1, "
         "in its public preview, https://cdn.standards.iteh.ai/samples/75530/"
         "c04a3880c34c41768c5bd7f11def59ea/ISO-3408-2-2021.pdf"),
        ("typical", "a plain bar of the nominal diameter: the outside over "
         "the thread is a little less and differs from maker to maker; no "
         "ball track, no machined ends; the range of lengths is our own"),
        ("keywords", "ballscrew spindle recirculating ball lead screw shaft"),
        ("licence", "facts of a public standard, CC0-1.0"),
        ("choose", "d, lead"),
        ("free", "L L_least L_most 1"),
    ], ["d", "lead", "prop:Lead", "L_least", "L_most"], list(rows()))
