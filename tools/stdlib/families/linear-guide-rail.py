"""Profiled linear guide rails, sizes 15 to 30: writes linear-guide-rail
.icpart and .csv.

    python tools/stdlib/families/linear-guide-rail.py

The rail lies on the XY plane and runs along X from the origin, as the
library's miniature rails do; its screw holes are spread about its middle.
"""
from draw_second import Backbone, numbers

from inventcraft.core.features import PatternFeature

FAMILY = "linear-guide-rail"
MITCAD = ("MitCad, https://github.com/mitcad/Mitcad commit 7016b9d9cbb2, "
          "tools/libraries/profiles/")
MODELAR = ("nos-modelar, https://github.com/warbookbr/nos-modelar commit "
           "addf2b754f09, procedural/familias/guia-linear/tabela.js")
NOTES = {
    "name": "Linear Guide Rail",
    "standard": "Profiled, 15 to 30",
    "category": "Motion/Linear Guides",
    "source": "width, hole spacing and holes: %slinear-rails.json, MIT, for "
              "15 to 25, and %s, MIT, for 15 to 30; the two have them alike"
              % (MITCAD, MODELAR),
    "one source": "size 30 rests on nos-modelar alone",
    "typical": "the height, which differs from maker to maker: set it to "
               "yours; the ball grooves, the distance of the last hole from "
               "the end and the range of lengths are our own",
    "keywords": "profile rail guideway linear motion ball guide square rail",
    "licence": "MIT, MIT MitCad.txt, MIT nos-modelar.txt",
    "choose": "guide",
}
COLUMNS = ["guide", "width", "pitch", "hole", "head", "head_depth", 
           "height_least", "height_most"]
ROWS = [
    ["15", "15", 15, 60, 4.5, 7.5, 5.3, 15, 16],
    ["20", "20", 20, 60, 6, 9.5, 8.5, 17.5, 20],
    ["25", "25", 23, 60, 7, 11, 9, 22, 24],
    ["30", "30", 28, 80, 9, 14, 12, 26, 28],
]
FREE = ["length 100 3000", "height height_least height_most 0.5"]


def build() -> Backbone:
    b = Backbone()
    numbers(b, COLUMNS, ROWS[0][1:])
    b.param("length", 240)
    b.param("height", 15)
    # no hole nearer an end than its head is wide
    b.param("count", "floor((length - 2*head)/pitch + 0.000001) + 1")
    b.param("first", "(length - (count - 1)*pitch)/2")
    s = b.drawing("Rail", "YZ")
    right = [("width/2", "0"), ("width/2", "0.4*height"),
             ("width/2 - width/12", "0.52*height"),
             ("width/2 - width/12", "0.68*height"),
             ("width/2", "0.8*height"), ("width/2", "height")]
    s.outline(right + [("-(%s)" % x, y) for x, y in reversed(right)])
    b.extrude("Rail", s, "length")
    top = b.plane("Top", "height")
    for name, size, deep in (("Screw Hole", "hole", "height"),
                             ("Head Hole", "head", "head_depth")):
        s = b.drawing(name, top)
        s.circle(size, "first")
        b.cut(name, s, deep, down=True)
        held = PatternFeature(name=name + "s")
        held.parents = [b.doc.features[-1].id]
        held.count1, held.spacing1, held.dir1 = "count", "pitch", "X"
        b.doc.add_feature(held)
    b.doc.material = "Steel"
    return b


if __name__ == "__main__":
    build().save(FAMILY, NOTES, COLUMNS, ROWS, FREE)
