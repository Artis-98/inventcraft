"""Carriages for the profiled linear guide rails: writes
linear-guide-carriage.icpart and .csv.

    python tools/stdlib/families/linear-guide-carriage.py

Drawn where it sits on its rail: the rail's foot on XY, running along X, the
carriage's middle at the origin.
"""
import importlib

from draw_second import Backbone, numbers

from inventcraft.core.ports import FACE, Port

rail = importlib.import_module("linear-guide-rail")
FAMILY = "linear-guide-carriage"
NOTES = {
    "name": "Linear Guide Carriage",
    "standard": "Profiled, 15 to 30",
    "category": "Motion/Linear Guides",
    "source": "width, height over the rail's foot, screw holes and rail "
              "width: the flanged ones %slinear-carriages.json, MIT; the "
              "narrow blocks %s, MIT" % (rail.MITCAD, rail.MODELAR),
    "one source": "each form rests on its one file; the low narrow block of "
                  "each size, higher ones are not in it",
    "typical": "the length over the end caps differs from maker to maker, "
               "as do the gap under the carriage, the flange's thickness and "
               "how deep the threads go: these are our own; threads are "
               "drawn at their core",
    "keywords": "profile rail bearing block slider runner guideway linear "
                "motion ball guide flanged narrow",
    "licence": "MIT, MIT MitCad.txt, MIT nos-modelar.txt",
    "choose": "guide, form",
}
COLUMNS = ["guide", "rail_width", "form", "width", "height", "length",
           "body_width", "spacing_x", "spacing_y", "prop:Thread", "core", "deep", "flange",
           "gap", "rail_height", "on:Flange"]
CORE = {"M4": 3.3, "M5": 4.2, "M6": 5, "M8": 6.8}
# our own: size: length, gap under it, flange, the tallest rail it clears
OWN = {15: (60, 4, 7, 16), 20: (75, 5, 9, 20), 25: (85, 5, 10, 24),
       30: (100, 6, 0, 28)}
RAIL = {15: 15, 20: 20, 25: 23, 30: 28}
# size: width, height, holes along and across the rail, thread
FLANGED = {15: (47, 24, 30, 38, "M5"), 20: (63, 30, 40, 53, "M6"),
           25: (70, 36, 45, 57, "M8")}
NARROW = {15: (34, 24, 26, 26, "M4"), 20: (44, 30, 36, 32, "M5"),
          25: (48, 36, 35, 35, "M6"), 30: (60, 42, 40, 40, "M8")}


def rows():
    for form, sizes in (("Flanged", FLANGED), ("Narrow", NARROW)):
        for size, (width, height, along, across, thread) in sizes.items():
            length, gap, flange, tall = OWN[size]
            big = int(thread[1:])
            wide = form == "Flanged"
            yield ["%d %s" % (size, form.lower()), str(size), RAIL[size], form,
                   width, height, length, across - big - 1 if wide else width,
                   along, across, thread, CORE[thread],
                   flange if wide else big, flange or 7, gap, tall,
                   int(wide)]


def build() -> Backbone:
    b = Backbone()
    numbers(b, COLUMNS, next(rows())[1:])
    b.param("cap", "length/8", "the end cap on either side")
    b.param("slot", "rail_width + 1")
    b.param("roof", "rail_height + 0.5")

    def saddle(name, half, top, length):
        s = b.drawing(name, "YZ")
        s.outline([("slot/2", "gap"), (half, "gap"), (half, top),
                   ("-" + half, top), ("-" + half, "gap"),
                   ("-slot/2", "gap"), ("-slot/2", "roof"),
                   ("slot/2", "roof")])
        b.extrude(name, s, length, both=True)

    saddle("End Caps", "(body_width/2 - 0.5)", "(height - 1)", "length")
    saddle("Body", "(body_width/2)", "height", "length - 2*cap")
    top = b.plane("Top", "height")
    s = b.drawing("Flange", top)
    s.rectangle("length - 2*cap", "width")
    b.extrude("Flange", s, "flange", down=True)
    s = b.drawing("Threaded Holes", top)
    for x in ("-", ""):
        for y in ("-", ""):
            s.circle("core", x + "spacing_x/2", y + "spacing_y/2")
    b.cut("Threaded Holes", s, "deep", down=True)
    b.doc.material = "Steel"
    b.doc.ports.append(Port("rail", FACE, (0.0, 0.0, 0.0), (0.0, 0.0, -1.0),
                            0.0))
    return b


if __name__ == "__main__":
    build().save(FAMILY, NOTES, COLUMNS, list(rows()))
