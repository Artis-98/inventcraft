"""Pulleys for wedge and V-belts, any number of grooves.

    python tools/stdlib/families/v_belt_pulley_iso_4183.py

One side of the rim is on XY, the axis is Z.
"""
from drive_backbone import Backbone, table

FAMILY = "v-belt-pulley-iso-4183"
# section: pitch width, height over the pitch line, depth under it, groove
# to groove, edge to first groove, the last diameter with 34 degrees; above
# it the groove has 38 (IS 3142 table 1)
SECTIONS = {
    "SPZ": (8.5, 2, 9, 12, 8, 80),
    "SPA": (11, 2.75, 11, 15, 10, 118),
    "SPB": (14, 3.5, 14, 19, 12.5, 190),
    "SPC": (19, 4.8, 19, 25.5, 17, 315),
}
# pitch diameters both sources have
DIAMETERS = {
    "SPZ": (71, 80, 90, 100, 112, 125, 140, 160, 180, 200, 250, 315),
    "SPA": (100, 112, 125, 140, 160, 180, 200, 224, 250, 280, 315, 400),
    "SPB": (160, 180, 200, 224, 250, 280, 315, 355, 400),
    "SPC": (224, 250, 280, 315, 355, 400),
}


def backbone() -> None:
    b = Backbone([
        ("dp", "125"), ("lp", "11"), ("b", "2.75"), ("h", "11"), ("space", "15"),
        ("f", "10"), ("angle", "38"), ("grooves", "2"), ("bore", "20"),
        ("outside", "dp + 2*b"), ("rim", "(grooves - 1)*space + 2*f"),
        ("top", "lp/2 + b*tan(angle/2)"), ("low", "lp/2 - h*tan(angle/2)"),
        # the cut goes on past the rim with the same slope
        ("over", "0.2*b"), ("wide", "top + over*tan(angle/2)")])
    s = b.sketch("Rim")
    b.circle(s, "0", "0", "outside")
    b.extrude("Rim", s, "rim")
    out, root = "outside/2 + over", "dp/2 - h"
    cut = b.revolve("Belt Groove", [
        ("f - wide", out), ("f - low", root), ("f + low", root),
        ("f + wide", out)], operation="cut")
    b.pattern("Belt Grooves", cut, "grooves", "space")
    s = b.sketch("Bore")
    b.circle(s, "0", "0", "bore")
    b.extrude("Bore", s, "rim", operation="cut")
    b.doc.material = "Steel, Mild"
    b.face("side")
    b.save(FAMILY)


def rows():
    for section, (lp, b, h, e, f, last) in SECTIONS.items():
        for dp in DIAMETERS[section]:
            root = dp - 2 * h
            yield ["%s %d" % (section, dp), section, dp, dp + 2 * b, lp, b, h,
                   e, f, 34 if dp <= last else 38, max(10, root // 8),
                   int(root * 0.6)]


COLUMNS = ["section", "dp", "od", "lp", "b", "h", "space", "f", "angle",
           "bore_least", "bore_most"]

if __name__ == "__main__":
    backbone()
    table(FAMILY, [
        ("name", "V-Belt Pulley"),
        ("standard", "ISO 4183"),
        ("category", "Motion/Belt Drives"),
        ("source", "grooves and diameters: IS 3142:1993 tables 1 and 2, "
         "after ISO 4183:1989, https://law.resource.org/pub/in/bis/S01/"
         "is.3142.1993.pdf; the same in https://github.com/lorip01505/"
         "mechanical-handbook-ai commit "
         "79439ba287e8cae70dfa87925dc5cf409e829404, MIT, and SPZ and SPA in "
         "https://github.com/cadbuildr/stdlib commit "
         "fd127fc28c21e8866e49024c73f4ee7990744545, MIT"),
        ("typical", "the groove's height over the pitch line and its depth "
         "under it are the least the standard allows; the bore's range and "
         "the most grooves are our own; hubs, webs, keyways and clamping "
         "bushes are in no part of it and are not drawn"),
        ("keywords", "V-belt wedge belt sheave vee belt wheel SPZ SPA SPB "
         "SPC narrow classical section Z A B C multi groove"),
        ("licence", "facts of a public standard, CC0-1.0"),
        ("choose", "section, dp"),
        ("free", "grooves 1 8 1"),
        ("free", "bore bore_least bore_most 0.5"),
    ], COLUMNS, list(rows()))
