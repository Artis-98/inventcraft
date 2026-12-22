"""The title blocks that come with InventCraft, and the projection symbol.

Every new drawing holds them as resources; a drawing made before one of
them existed can still be given it, in Sheet Setup.
"""

from __future__ import annotations

import math
from typing import Dict, List, Tuple

STANDARD = "Standard"
MODERN = "Modern"

INK = "#16202c"         # the name's cell
ACCENT = "#1f6fd6"      # the stripe and the state's name
TINT = "#eef3f9"        # behind what is looked for first
LABEL = "#5d6b7a"       # the small words
NO_COMPANY = "InventCraft"      # until the drawing has a company
RULE = 0.18             # the lines between cells, in millimetres
EDGE = 0.5

Line = Tuple[float, float, float, float]


def projection_symbol(angle: str, x: float, y: float, height: float
                      ) -> Tuple[List[Line], List[Line]]:
    """The projection symbol of ISO 5456-2, its bottom left on x, y: a cone
    with its point cut off, seen from the side and from its small end.  In
    first angle the end view is on the right of the side view, in third
    angle on the left.  (outlines, centre lines), each a list of lines."""
    big, small = height / 2.0, height / 4.0
    long, gap = height, height * 0.42
    middle = y + big
    side = x if angle != "third" else x + height + gap
    end = (x + long + gap if angle != "third" else x) + big

    outline: List[Line] = [
        (side, middle - small, side, middle + small),
        (side, middle + small, side + long, middle + big),
        (side + long, middle + big, side + long, middle - big),
        (side + long, middle - big, side, middle - small)]
    for r in (big, small):
        at = [(end + r * math.cos(math.radians(a)),
               middle + r * math.sin(math.radians(a)))
              for a in range(0, 361, 10)]
        outline.extend((a[0], a[1], b[0], b[1]) for a, b in zip(at, at[1:]))

    over = height * 0.14
    centre: List[Line] = []

    def chain(x1: float, y1: float, x2: float, y2: float) -> None:
        """Long, short, long: enough of a centre line at this size."""
        for a, b in ((0.0, 0.40), (0.46, 0.54), (0.60, 1.0)):
            centre.append((x1 + (x2 - x1) * a, y1 + (y2 - y1) * a,
                           x1 + (x2 - x1) * b, y1 + (y2 - y1) * b))
    chain(side - over, middle, side + long + over, middle)
    chain(end - big - over, middle, end + big + over, middle)
    chain(end, middle - big - over, end, middle + big + over)
    return outline, centre


def symbol_width(height: float) -> float:
    return height * 2.42


def modern():
    """Everything a sheet has to say about itself, laid out so what is
    looked for first is the biggest: title, part number, revision, sheet.
    180 mm wide, which is what ISO 7200 asks and an A4 has room for."""
    from .drawing import (PROPERTY, STATIC, SYMBOL_KEY, TextField,
                          TitleBlock)

    w, h = 180.0, 46.0
    block = TitleBlock(name=MODERN, width=w, height=h)
    block.fills = [
        [158.0, 30.0, 22.0, 16.0, TINT],
        [142.0, 0.0, 38.0, 10.0, TINT],
        [0.0, 0.0, 84.0, 10.0, TINT],
        [0.0, 30.0, 50.0, 16.0, INK],
        [50.0, 30.0, 1.4, 16.0, ACCENT],
    ]
    block.lines = [
        [0.0, 0.0, w, 0.0, EDGE], [0.0, h, w, h, EDGE],
        [0.0, 0.0, 0.0, h, EDGE], [w, 0.0, w, h, EDGE],
        [0.0, 30.0, w, 30.0, EDGE],
        [0.0, 20.0, w, 20.0, RULE], [0.0, 10.0, w, 10.0, RULE],
        [50.0, 30.0, 50.0, h, RULE], [158.0, 30.0, 158.0, h, RULE],
        # material, mass, tolerances, size
        [50.0, 10.0, 50.0, 30.0, RULE], [84.0, 0.0, 84.0, 30.0, RULE],
        [142.0, 0.0, 142.0, 30.0, RULE],
        # drawn, checked, date, projection; part number, scale, units, sheet
        [112.0, 0.0, 112.0, 20.0, RULE],
    ]

    def label(text: str, x: float, y: float) -> TextField:
        return TextField(text.lower().replace(" ", "_") + "_label", STATIC,
                         text, x=x, y=y, height=1.8, colour=LABEL)

    def value(key: str, x: float, y: float, height: float = 3.0,
              bold: bool = False, align: str = "left",
              colour: str = "") -> TextField:
        return TextField(key.split(".")[-1].lower(), PROPERTY, key, x=x, y=y,
                         height=height, bold=bold, align=align,
                         colour=colour)

    block.fields = [
        # the drawing's Company, from its iProperties or Preferences
        TextField("company", PROPERTY, "Drawing.Company", NO_COMPANY,
                  x=25.0, y=35.5, height=5.0, bold=True, align="centre",
                  colour="#ffffff"),
        label("TITLE", 54.4, 42.4),
        value("Drawing.State", 155.5, 42.4, 1.9, True, "right", ACCENT),
        value("Drawing.Title", 54.4, 33.6, 6.4, True),
        label("REV", 160.0, 42.4),
        value("Drawing.Revision", 169.0, 33.4, 7.0, True, "centre"),

        label("MATERIAL", 2.0, 26.9), value("Model.Material", 2.0, 22.0),
        label("MASS", 52.0, 26.9), value("Model.Mass", 52.0, 22.0),
        label("GENERAL TOLERANCES", 86.0, 26.9),
        value("Drawing.Tolerances", 86.0, 22.0),
        label("SIZE", 144.0, 26.9), value("Sheet.Size", 144.0, 22.0),

        label("DRAWN BY", 2.0, 16.9), value("Drawing.Author", 2.0, 12.0),
        label("CHECKED BY", 52.0, 16.9),
        value("Drawing.CheckedBy", 52.0, 12.0),
        label("DATE", 86.0, 16.9), value("Drawing.Date", 86.0, 12.0),
        label("UNITS", 114.0, 16.9), value("Drawing.Units", 114.0, 12.0),
        label("PROJECTION", 144.0, 16.9),
        TextField("projection_symbol", PROPERTY, SYMBOL_KEY, x=160.5, y=11.6,
                  height=6.8),
        value("Drawing.Projection", 144.0, 12.2, 1.9),

        label("PART NUMBER", 2.0, 6.9),
        value("Model.PartNumber", 2.0, 1.7, 3.8, True),
        value("Drawing.FileName", 82.0, 6.9, 1.8, align="right",
              colour=LABEL),
        label("SCALE", 86.0, 6.9), value("Sheet.Scale", 86.0, 1.9),
        label("STANDARD", 114.0, 6.9), value("Sheet.Standard", 114.0, 1.9),
        label("SHEET", 144.0, 6.9),
        TextField("sheet", STATIC, "<Sheet.Number> / <Sheet.Count>",
                  x=166.0, y=2.4, height=5.0, bold=True, align="centre"),
    ]
    return block


def shipped() -> Dict[str, object]:
    """Every title block InventCraft comes with, by name, fresh copies."""
    from .drawing import standard_title_block
    return {STANDARD: standard_title_block(), MODERN: modern()}


def is_old_standard(block) -> bool:
    """Whether this is the Standard block as it first shipped, never
    edited: the one that gave the sheet's number and not how many."""
    from .drawing import PROPERTY, standard_title_block
    if block is None or block.sketch is not None:
        return False
    old = standard_title_block()
    for item in old.fields:
        if item.name == "sheet":
            item.kind, item.text = PROPERTY, "Sheet.Number"
    held, was = block.to_dict(), old.to_dict()
    held.pop("name"), was.pop("name")
    return held == was
