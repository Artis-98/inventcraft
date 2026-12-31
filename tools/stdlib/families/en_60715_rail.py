"""DIN rail, EN 60715: the 35 mm top hat rail, plain or slotted.

The rail lies on the XY plane, its back on the panel, and runs along X from
the origin; the slots are spread evenly about its middle."""
from draw_second import Backbone, numbers

from inventcraft.core.features import PatternFeature

FAMILY = "en-60715-rail"
NOTES = {
    "name": "DIN Rail",
    "standard": "EN 60715",
    "category": "Electrical/DIN Rails",
    "source": "35 wide, 7.5 high, 27 over the hat, 1 thick and the slots "
              "15x6.2 every 25: build123d, https://github.com/build123d/"
              "build123d commit a57e0e9, examples/din_rail.py, Apache-2.0; "
              "the slots 15x5.2 every 25 and the 1.5 thick rail 15 high: "
              "cadbuildr fabrication, https://github.com/cadbuildr/"
              "fabrication commit f1886c9, cadbuildr/fabrication/sheetmetal/mounts.py, MIT. Width "
              "and thickness of the edge as Figure 2 of IEC 60715:2017 has "
              "them, in its public preview; the profiles as "
              "https://de.wikipedia.org/wiki/Tragschiene lists them",
    "licence": "Apache-2.0",
    "keywords": "top hat rail TH35 TS35 IEC 60715 terminal cabinet mounting",
    "choose": "profile, slots",
}
COLUMNS = ["profile", "slots", "width", "height", "hat", "wall",
           "slot_width", "slot_length", "pitch", "on:Slot", "on:Slots"]
ROWS = [
    ["TH 35-7.5", "none", 35, 7.5, 27, 1, 5.2, 15, 25, 0, 0],
    ["TH 35-7.5", "15x5.2", 35, 7.5, 27, 1, 5.2, 15, 25, 1, 1],
    ["TH 35-7.5", "15x6.2", 35, 7.5, 27, 1, 6.2, 15, 25, 1, 1],
    ["TH 35-15", "none", 35, 15, 27, 1.5, 5.2, 15, 25, 0, 0],
    ["TH 35-15", "15x5.2", 35, 15, 27, 1.5, 5.2, 15, 25, 1, 1],
]
FREE = ["length 20 2000"]


def build() -> Backbone:
    b = Backbone()
    numbers(b, COLUMNS, ROWS[0])
    b.param("length", 200)
    # none so near an end that less than 2.5 mm is left beside it
    b.param("count", "floor((length - slot_length - 5)/pitch + 0.000001) + 1")
    b.param("first", "(length - (count - 1)*pitch)/2")
    s = b.drawing("Rail", "YZ")
    half, hat = "width/2", "hat/2"
    s.outline([
        ("-" + half, "height"), ("-(hat/2 - wall)", "height"),
        ("-(hat/2 - wall)", "wall"), ("hat/2 - wall", "wall"),
        ("hat/2 - wall", "height"), (half, "height"),
        (half, "height - wall"), (hat, "height - wall"), (hat, "0"),
        ("-" + hat, "0"), ("-" + hat, "height - wall"),
        ("-" + half, "height - wall")])
    b.extrude("Rail", s, "length")
    s = b.drawing("Slot")
    s.slot("slot_length", "slot_width", "first")
    b.cut("Slot", s, "2*wall")
    held = PatternFeature(name="Slots")
    held.parents = [b.doc.features[-1].id]
    held.count1, held.spacing1, held.dir1 = "count", "pitch", "X"
    b.doc.add_feature(held)
    return b


if __name__ == "__main__":
    build().save(FAMILY, NOTES, COLUMNS, [
        [r[0] + (" slots " + r[1] if r[1] != "none" else "")] + r
        for r in ROWS], FREE)
