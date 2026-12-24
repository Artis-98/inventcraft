"""Small signs of 0.6.6: python tools/icons/draw_066.py [folder]."""
import os
import sys

sys.argv, FOLDER = sys.argv[:1], sys.argv[1:]
from draw_simulation import (  # noqa: E402
    GOLD, GREY, HERE, INK, area, arrow, line, rect)

OUT = FOLDER[0] if FOLDER else os.path.join(
    HERE, "..", "..", "inventcraft", "ui", "assets", "icons")


def cube(x, y, s, top, left, right):
    h = s * 0.5
    return (area("M%g %gL%g %gL%g %gL%g %gZ" % (
        x, y, x + s, y - h, x + 2 * s, y, x + s, y + h), top)
        + area("M%g %gL%g %gV%gL%g %gZ" % (
            x, y, x + s, y + h, y + h + s, x, y + s), left)
        + area("M%g %gL%g %gV%gL%g %gZ" % (
            x + 2 * s, y, x + s, y + h, y + h + s, x + 2 * s, y + s), right))


ICONS = {
    # a bright idea
    "bulb": area("M12 2A7 7 0 0 0 7.6 14.4C8.6 15.3 9 16 9 17H15C15 16 15.4 "
                 "15.3 16.4 14.4A7 7 0 0 0 12 2Z", "#f2c14e", INK, 1.6)
    + line("M9.6 19.6H14.4M10.6 22H13.4", INK, 1.8)
    + line("M12 16.6V11.4M9.8 9.4L12 11.4L14.2 9.4", INK, 1.4),
    # a view, and its name under it
    "view_label": '<rect x="3" y="2.6" width="18" height="10.6" rx="1.2" '
                  'fill="#ffffff" stroke="%s" stroke-width="1.8"/>' % INK
    + rect(7.6, 5.4, 8.8, 5, GREY, 0.4)
    + line("M3.4 21.6L6.4 15.8L9.4 21.6M4.5 19.8H8.3", GOLD, 1.9)
    + line("M12.4 18.8H14.4", GOLD, 1.9)
    + line("M16.6 17.4L18.8 15.8V21.6M16.9 21.6H20.7", GOLD, 1.9),
    # two, held together, and the same two again
    "copy_components": cube(1.4, 5.6, 4.6, "#aeb7c0", GREY, "#5d6873")
    + cube(12.8, 12.2, 4.6, "#dcae52", GOLD, "#8f640b")
    + arrow(11.4, 6.2, 18.6, 9.4, 3.2, 1.8, "#c8402f"),
    # a lid shut, and open over it in a chain line
    "dv_overlay": rect(3, 13.2, 14, 7.6, GREY, 0.8)
    + rect(2.2, 9.8, 15.6, 3.4, GOLD, 0.8)
    + '<path d="M3.2 9.2L13.2 1.8L15.4 4.8L8.6 9.4" fill="none" stroke="%s" '
      'stroke-width="1.5" stroke-dasharray="3.4 1.4 0.6 1.4" '
      'stroke-linecap="round" stroke-linejoin="round"/>' % INK
    + '<path d="M16.6 4.2A9 9 0 0 1 20.6 10.4" fill="none" stroke="#c8402f" '
      'stroke-width="1.6" stroke-linecap="round"/>'
    + line("M18.6 8.9L20.7 11L22 8.4", "#c8402f", 1.6),
    # three holes on a ring, all marked at once
    "an_autocentre": '<circle cx="12" cy="12" r="7" fill="none" stroke="%s" '
                     'stroke-width="1.5" stroke-dasharray="3.6 1.5 0.7 1.5"/>'
                     % GOLD
    + "".join('<circle cx="%g" cy="%g" r="2.9" fill="#ffffff" stroke="%s" '
              'stroke-width="1.6"/>' % (x, y, INK)
              + line("M%g %gH%gM%g %gV%g" % (x - 1.4, y, x + 1.4, x, y - 1.4,
                                              y + 1.4), GOLD, 1.1)
              for x, y in ((12, 4.6), (5.6, 15.6), (18.4, 15.6))),
    # a mark of one's own, put down with a stamp
    "own_symbol": area("M8.6 2.4H15.4V7.6L14 11.4H18.4V15.2H5.6V11.4H10L8.6 "
                       "7.6Z", GREY, INK, 1.5)
    + line("M4 21.4H20", INK, 1.4)
    + area("M12 16.8L13.2 18.9L15.6 19.2L13.8 20.9H10.2L8.4 19.2L10.8 18.9Z",
           GOLD),
    # a table of anything
    "general_table": rect(2.6, 3.4, 18.8, 4.6, GOLD, 0.6)
    + '<rect x="2.6" y="3.4" width="18.8" height="17.2" rx="1" fill="none" '
      'stroke="%s" stroke-width="1.6"/>' % INK
    + line("M2.6 8H21.4M2.6 12.2H21.4M2.6 16.4H21.4M9 3.4V20.6M15.2 3.4V20.6",
           INK, 1.2),
    "fence_round": area("M3 21V11H11V3H21V21Z", GREY, INK, 1.2)
    + '<circle cx="12" cy="11.6" r="6.4" fill="none" stroke="%s" '
      'stroke-width="2"/>' % GOLD,
    "fence_rect": area("M3 21V11H11V3H21V21Z", GREY, INK, 1.2)
    + '<rect x="5.4" y="6.6" width="13.2" height="10" fill="none" stroke="%s"'
      ' stroke-width="2"/>' % GOLD,
}

if __name__ == "__main__":
    os.makedirs(OUT, exist_ok=True)
    for name, body in ICONS.items():
        with open(os.path.join(OUT, name + ".svg"), "w", encoding="utf-8",
                  newline="\n") as fh:
            fh.write('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 '
                     '24 24">%s</svg>' % body)
    print("%d icons" % len(ICONS))
