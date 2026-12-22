"""The drawings beside 0.6.5's rendered icons, for anything that wants an
SVG: python tools/icons/draw_065.py [folder]."""
import math
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = sys.argv[1] if len(sys.argv) > 1 else os.path.join(
    HERE, "..", "..", "inventcraft", "ui", "assets", "icons")
GREY, DARK, GOLD, LINE = "#7a8693", "#2b3540", "#b9820f", "#2b3540"
SEP = ("#f2b632", "#4cb8d4", "#e0635c", "#7cbf5a", "#a06cd0", "#f08a3c")


def shape(points, fill, stroke=LINE, width=1.0):
    return '<path d="M%sZ" fill="%s" stroke="%s" stroke-width="%g" ' \
           'stroke-linejoin="round" />' % (
               "L".join("%.2f %.2f" % p for p in points), fill, stroke, width)


def rect(x, y, w, h, fill, r=0.0):
    return '<rect x="%g" y="%g" width="%g" height="%g" rx="%g" fill="%s" ' \
           'stroke="%s" stroke-width="1" />' % (x, y, w, h, r, fill, LINE)


def line(d, stroke=LINE, width=1.6):
    return '<path d="%s" fill="none" stroke="%s" stroke-width="%g" ' \
           'stroke-linecap="round" stroke-linejoin="round" />' % (
               d, stroke, width)


def write(name, *parts):
    with open(os.path.join(OUT, name + ".svg"), "w", encoding="utf-8",
              newline="\n") as f:
        f.write('<svg xmlns="http://www.w3.org/2000/svg" '
                'viewBox="0 0 24 24">%s</svg>' % "".join(parts))


# a tube's side with hexagons in it
hexes = []
for j, y in enumerate((7.6, 12.2, 16.8)):
    for x in ((8.0, 12.0, 16.0) if j % 2 == 0 else (10.0, 14.0)):
        hexes.append(shape([(x + 1.75 * math.cos(math.radians(30 + 60 * k)),
                             y + 1.75 * math.sin(math.radians(30 + 60 * k)))
                            for k in range(6)], GOLD, width=0.5))
write("face_pattern", rect(4.5, 3.5, 15, 17, GREY, 1.5), *hexes)


def blocks(tints, halves=False):
    out, k = [], 0
    for x, h in ((3, 8.4), (9.2, 5.8), (15.4, 5.8)):
        for level in range(2):
            n = 2 if halves else 1
            for half in range(n):
                out.append(rect(x + half * 2.9, 20.5 - (level + 1) * h,
                                5.8 / n, h, SEP[tints[k]]))
                k += 1
    return out


write("sep_unique_component", *blocks((0, 0, 1, 1, 1, 1)))
write("sep_component", *blocks((0, 0, 1, 1, 2, 2)))
write("sep_unique_part", *blocks((0, 3, 1, 4, 1, 4)))
write("sep_part", *blocks((0, 3, 1, 4, 2, 5)))
write("sep_unique_body", *blocks((0, 3, 2, 5, 1, 4, 4, 1, 1, 4, 4, 1), True))
write("sep_body", *blocks((0, 3, 2, 5, 1, 4, 3, 0, 2, 5, 1, 4), True))

# blocks in a row between walls, and the gap that is left
write("stackup", rect(2.5, 5, 2.5, 14, DARK), rect(19, 5, 2.5, 14, DARK),
      rect(5, 11, 4.5, 8, GREY), rect(9.5, 8, 5, 11, GREY),
      rect(14.5, 13, 2, 6, GREY), line("M16.5 9H19", GOLD, 2.2))

# three axes from a corner
write("ucs", line("M9 15V4M6.8 6.4L9 3.6L11.2 6.4", GOLD),
      line("M9 15H20M17.6 12.8L20.4 15L17.6 17.2", DARK),
      line("M9 15L3.6 20.4M3.6 17.2V20.4H6.8", GREY),
      '<circle cx="9" cy="15" r="1.9" fill="%s" />' % GOLD)

# two plates in a corner with the bead between them
corner = (rect(4, 3.5, 4, 13, GREY), rect(4, 16.5, 16.5, 4, GREY),
          shape([(8, 10.5), (8, 16.5), (14, 16.5)], GOLD))
write("weld_joints", *corner)
page = rect(12.5, 3, 9, 11.5, "#f4f5f7", 0.8)
write("weld_report", *corner, page,
      line("M14.5 6H19.5M14.5 8.7H19.5M14.5 11.4H17.5", DARK, 1.1))

# a drawing sheet, ticked
write("make_check", rect(4, 3, 14, 18, "#f4f5f7", 1),
      line("M6.8 7.2H15M6.8 10.4H12", GREY, 1.3),
      line("M9.5 15.5L13 19L20.5 10.5", GOLD, 2.6))

# a part, and the sliders that change it
write("customize", rect(5, 2.8, 14, 8, GREY, 1),
      line("M3.5 15.2H20.5M3.5 20H20.5", DARK, 1.8),
      '<circle cx="15" cy="15.2" r="2.3" fill="%s" stroke="%s" />'
      % (GOLD, LINE),
      '<circle cx="8.5" cy="20" r="2.3" fill="%s" stroke="%s" />'
      % (GOLD, LINE))
