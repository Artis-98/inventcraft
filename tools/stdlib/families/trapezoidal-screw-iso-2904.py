"""Trapezoidal screws above Tr12: writes trapezoidal-screw-iso-2904.icpart
and .csv.

    python tools/stdlib/families/trapezoidal-screw-iso-2904.py

A round bar of the thread's outside from XY up +Z, both ends chamfered down
to its core, as the library's Tr8 to Tr12 are plain bars too.
"""
from drive_backbone import Backbone, table

FAMILY = "trapezoidal-screw-iso-2904"

# nominal diameter: pitches, the preferred one in the middle or last
PITCHES = {14: (2, 3), 16: (2, 4), 18: (2, 4), 20: (2, 4), 22: (3, 5, 8),
           24: (3, 5, 8), 26: (3, 5, 8), 28: (3, 5, 8), 30: (3, 6, 10),
           32: (3, 6, 10), 34: (3, 6, 10), 36: (3, 6, 10), 38: (3, 7, 10),
           40: (3, 7, 10), 42: (3, 7, 10), 44: (3, 7, 12), 46: (3, 8, 12),
           48: (3, 8, 12), 50: (3, 8, 12), 52: (3, 8, 12), 55: (3, 9, 14),
           60: (3, 9, 14)}
# the play between the crest of one thread and the root of the other
PLAY = {2: 0.25, 3: 0.25, 4: 0.25, 5: 0.25, 6: 0.5, 7: 0.5, 8: 0.5, 9: 0.5,
        10: 0.5, 12: 0.5, 14: 1.0}


def backbone() -> None:
    b = Backbone([("d", "20"), ("pitch", "4"), ("core", "15.5"),
                  ("L", "300"), ("cut", "(d - core)/2")])
    b.revolve("Screw", [
        ("0", "0"), ("L", "0"), ("L", "core/2"), ("L - cut", "d/2"),
        ("cut", "d/2"), ("0", "core/2")])
    b.doc.material = "Steel"
    b.face("end")
    b.save(FAMILY)


def rows():
    for d, pitches in PITCHES.items():
        for p in pitches:
            core = d - p - 2 * PLAY[p]
            yield ["Tr%dx%d" % (d, p), d, p, d - p / 2, core, p, 4 * d,
                   3000]


if __name__ == "__main__":
    backbone()
    table(FAMILY, [
        ("name", "Trapezoidal Screw"),
        ("standard", "ISO 2904"),
        ("category", "Motion/Lead Screws"),
        ("source", "diameters and pitches: ISO 2902:1977 as IS 7008-2:1988, "
         "https://law.resource.org/pub/in/bis/S01/is.7008.2.1988.pdf, the "
         "same in bd_warehouse, https://github.com/gumyr/bd_warehouse "
         "commit 27da3e2a1c9377f7731a4931f0e45a2f0751b9ed, Apache-2.0, "
         "src/bd_warehouse/thread.py; pitch and core diameters: ISO "
         "2904:1977 as IS 7008-3:1988, is.7008.3.1988.pdf beside it, "
         "table 2"),
        ("typical", "the range of lengths is our own; the thread is drawn as "
         "its outside diameter; single start"),
        ("keywords", "trapezoidal lead screw spindle Tr acme jack vice"),
        ("licence", "facts of a public standard, CC0-1.0"),
        ("choose", "d, pitch"),
        ("free", "L L_least L_most 1"),
    ], ["d", "pitch", "pitch_d", "core", "prop:Lead", "L_least", "L_most"],
        list(rows()))
