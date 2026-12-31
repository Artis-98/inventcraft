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


def slot_across(s: Drawing, x: str, low: str, high: str, width: str) -> None:
    """A slot along Y with round ends at ``x``; ``low`` and ``high`` are
    the middles of its two ends."""
    b = s.part
    r = "(%s)/2" % width
    ends = []
    for at, turn in ((low, math.pi), (high, 0.0)):
        eid = s.add_arc((b.value(x), b.value(at)), b.value(r), turn,
                        turn + math.pi)
        centre, first, last = s.entities[eid].points
        s._at(centre, side(b, x), side(b, at))
        for pid, sign in ((first, "-" if turn else "+"),
                          (last, "+" if turn else "-")):
            s._at(pid, side(b, "(%s) %s %s" % (x, sign, r)), side(b, at))
        ends.append((first, last))
    (low_left, low_right), (high_right, high_left) = ends
    s.add_line_ids(low_right, high_right)
    s.add_line_ids(high_left, low_left)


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
