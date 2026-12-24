"""The six joints: python tools/icons/draw_joints.py [folder]."""
import os
import sys

sys.argv, FOLDER = sys.argv[:1], sys.argv[1:]
from draw_simulation import (  # noqa: E402
    GOLD, GREY, HERE, area, arrow, circle, line, rect)

OUT = FOLDER[0] if FOLDER else os.path.join(
    HERE, "..", "..", "inventcraft", "ui", "assets", "icons")
RED = "#c8402f"


def bent(d, x, y, deg):
    """A curved arrow: its line, and a head at its end looking a way."""
    return line(d, RED, 1.6) + (
        '<path d="M-2.6 -2L0 0L-2.6 2" transform="translate(%g %g) '
        'rotate(%g)" fill="none" stroke="%s" stroke-width="1.6" '
        'stroke-linecap="round" stroke-linejoin="round"/>' % (x, y, deg, RED))


def both(x0, y0, x1, y1):
    mx, my = (x0 + x1) / 2, (y0 + y1) / 2
    return arrow(mx, my, x1, y1, 3, 1.6, RED) + arrow(mx, my, x0, y0, 3, 1.6,
                                                      RED)


ICONS = {
    "joint_rigid": rect(2, 13, 13, 7.5, GREY) + rect(9, 6, 13, 7, GOLD)
    + circle(12, 9.6, 1.7, "#ffffff") + circle(12, 16.6, 1.7, "#ffffff")
    + line("M12 9.6V16.6", width=1.8),
    "joint_hinge": area("M8.5 14.5L3 21H10.5L13.5 17Z", GREY)
    + rect(1.8, 15.8, 9.5, 5.4, GREY)
    + area("M10.2 13.2L18.6 3.6L22 6.6L13.6 16.2Z", GOLD)
    + circle(11.2, 15.6, 3.4, "#ffffff") + circle(11.2, 15.6, 1.4, "#2b3540")
    + bent("M20.8 11.5A9.8 9.8 0 0 1 18.6 20.6", 18.6, 20.6, 125),
    "joint_slider": area("M2 14.5H22V21H2Z", GREY)
    + area("M2 14.5H22V17H2Z", "#aeb7c0") + rect(7.2, 8.6, 9.6, 6.6, GOLD)
    + both(3, 4.6, 21, 4.6),
    "joint_cylinder": rect(9.4, 8.2, 13, 9.6, GREY, 1.4)
    + rect(1.8, 10.6, 12, 4.8, GOLD, 1.2)
    + '<ellipse cx="9.8" cy="13" rx="2" ry="4.8" fill="none" '
      'stroke="#2b3540" stroke-width="1"/>'
    + both(3, 21.4, 14, 21.4)
    + bent("M3.4 8.2A3.6 3.6 0 0 1 8.4 7.2", 8.4, 7.2, 35),
    "joint_planar": area("M1.8 16.5L8.6 10H22.2L15.4 16.5Z", "#aeb7c0")
    + area("M1.8 16.5H15.4V20H1.8Z", GREY)
    + area("M15.4 16.5L22.2 10V13.5L15.4 20Z", GREY)
    + area("M8.2 13L10.6 10.8H16L13.6 13Z", GOLD)
    + area("M8.2 7.4L10.6 5.2H16L13.6 7.4Z", "#d9a94a")
    + area("M8.2 7.4H13.6V13H8.2Z", GOLD)
    + area("M13.6 7.4L16 5.2V10.8L13.6 13Z", "#8f640b")
    + arrow(17.6, 7.6, 22.4, 7.6, 2.8, 1.6, RED)
    + arrow(6.6, 7.6, 1.8, 7.6, 2.8, 1.6, RED),
    "joint_ball": area("M3 21.5V14.5A9 9 0 0 0 6.4 11.4A6.6 6.6 0 0 0 "
                       "17.6 11.4A9 9 0 0 0 21 14.5V21.5Z", GREY)
    + area("M10.4 1.8H13.6V6H10.4Z", GOLD)
    + circle(12, 11, 5.6, GOLD)
    + '<path d="M8.8 9.4A4 4 0 0 1 11.4 7.2" fill="none" stroke="#ffffff" '
      'stroke-width="1.4" stroke-linecap="round"/>'
    + bent("M16.4 3.4A9 9 0 0 1 20.4 8.2", 20.4, 8.2, 70),
}

if __name__ == "__main__":
    os.makedirs(OUT, exist_ok=True)
    for name, body in ICONS.items():
        with open(os.path.join(OUT, name + ".svg"), "w", encoding="utf-8",
                  newline="\n") as fh:
            fh.write('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 '
                     '24 24">%s</svg>' % body)
    print("%d icons" % len(ICONS))
