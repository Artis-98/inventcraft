"""What the valves, fittings, plugs and handles are drawn with beside
draw_second: slots across, hexagons and balls."""
from __future__ import annotations

import math
from typing import Sequence, Tuple

from draw_second import Backbone, Drawing


def side(b: Backbone, text: str) -> str:
    """``text`` written the way a drawing wants a place: a minus in front
    when it is on the other side of the origin."""
    value = b.value(text)
    if abs(value) < 1e-9:
        return "0"
    return "(%s)" % text if value > 0 else "-(-(%s))" % text


def slot_across(s: Drawing, x: str, low: str, high: str, width: str,
                along_x: bool = False) -> None:
    """A slot along Y with round ends at ``x``; ``low`` and ``high`` are
    the middles of its two ends.  ``along_x`` lays it along X at that Y."""
    b = s.part
    r = "(%s)/2" % width

    def place(pid: int, across: str, at: str) -> None:
        spot = (side(b, across), side(b, at))
        s._at(pid, *(spot[::-1] if along_x else spot))

    ends = []
    for at, turn in ((low, math.pi), (high, 0.0)):
        middle = (b.value(x), b.value(at))
        # turned a quarter back, a slot along Y is one along X
        begin = turn - math.pi / 2 if along_x else turn
        eid = s.add_arc(middle[::-1] if along_x else middle, b.value(r),
                        begin, begin + math.pi)
        centre, first, last = s.entities[eid].points
        place(centre, x, at)
        signs = ("-", "+") if bool(turn) != along_x else ("+", "-")
        for pid, sign in zip((first, last), signs):
            place(pid, "(%s) %s %s" % (x, sign, r), at)
        ends.append((first, last))
    (low_first, low_last), (high_first, high_last) = ends
    s.add_line_ids(low_last, high_first)
    s.add_line_ids(high_last, low_first)


def hexagon(s: Drawing, flats: str) -> None:
    """Across flats along Y, its corners on X."""
    h, c = "(%s)/2" % flats, "(%s)/sqrt(3)" % flats
    s.outline([(c, "0"), (c + "/2", h), ("-%s/2" % c, h), ("-" + c, "0"),
               ("-%s/2" % c, "-" + h), (c + "/2", "-" + h)])


def ball(b: Backbone, name: str, diameter: str) -> None:
    """A ball about the origin."""
    r = "(%s)/2" % diameter
    s = b.drawing(name, "XZ")
    eid = s.add_arc((0.0, 0.0), b.value(r), -math.pi / 2, math.pi / 2)
    centre, low, high = s.entities[eid].points
    s.add_constraint("coincident", points=[s.origin, centre])
    s._at(low, "0", "-" + r)
    s._at(high, "0", r)
    s.add_line_ids(high, low)
    b.revolve(name, s)


def half_section(b: Backbone, name: str,
                 points: Sequence[Tuple[str, str]]) -> None:
    """A turned part: radius and height of each corner, about Z."""
    s = b.drawing(name, "XZ")
    s.outline([(side(b, r), side(b, z)) for r, z in points])
    b.revolve(name, s)
