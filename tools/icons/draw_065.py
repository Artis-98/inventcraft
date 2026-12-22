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


def bubble(x, y, w, h, fill, r=2.6):
    """A speech bubble, its tail at the lower left."""
    return '<path d="M%g %gh%ga%g %g 0 0 1 %g %gv%ga%g %g 0 0 1 %g %g' \
           'h%gl%g %gv%ga%g %g 0 0 1 %g %gv%ga%g %g 0 0 1 %g %gz" ' \
           'fill="%s" stroke="%s" stroke-width="1" ' \
           'stroke-linejoin="round" />' % (
               x + r, y, w - 2 * r, r, r, r, r, h - 2 * r, r, r, -r, r,
               -(w - 2 * r - 3), -3.6, 3.4, -3.4, r, r, -r + 0.6, -r,
               -(h - 2 * r), r, r, r, -r, fill, LINE)


write("comment", bubble(3.5, 4, 17, 12.5, GOLD),
      line("M7.5 8.6H16.5M7.5 12H13.5", DARK, 1.5))
write("comments", bubble(8, 2.8, 13, 9, GREY, 2.2),
      bubble(3, 9, 13.5, 9.5, GOLD, 2.2))
# on the model: small, so no more than a shape and a ring
# the pin's point is the picture's middle, where it is drawn
write("comment_pin", '<path d="M12 12C9.7 8.9 8.1 7.1 8.1 4.9a3.9 3.9 0 0 1 '
      '7.8 0C15.9 7.1 14.3 8.9 12 12z" fill="#f2a100" stroke="#ffffff" '
      'stroke-width="0.8" /><circle cx="12" cy="4.9" r="1.4" '
      'fill="#ffffff" />')
write("comment_done", '<circle cx="12" cy="12" r="4" fill="#6f8f6f" '
      'stroke="#ffffff" stroke-width="0.8" />'
      '<path d="M10.2 12.1l1.3 1.4 2.4-2.8" fill="none" stroke="#ffffff" '
      'stroke-width="1.1" stroke-linecap="round" stroke-linejoin="round" />')
# a page with a picture on it
write("project_page", rect(4.5, 2.5, 15, 19, "#f4f5f7", 1.2),
      rect(7, 5, 10, 6.5, GOLD, 0.6),
      line("M7.2 14.2H16.8M7.2 17H16.8", GREY, 1.5))
# a part on its way out
write("publish", shape([(4, 13.5), (12, 9.6), (20, 13.5), (12, 17.4)], GREY),
      shape([(4, 13.5), (12, 17.4), (12, 22), (4, 18)], "#5f6b77"),
      shape([(20, 13.5), (12, 17.4), (12, 22), (20, 18)], "#98a3ae"),
      line("M12 12.6V3.4M8.4 6.6L12 2.8L15.6 6.6", GOLD, 2.4))

# sheets left out, and the sets of them: beside New Sheet and Sheet Setup,
# drawn as those are, in one flat grey with the gold for what it does
FLAT = 'fill="#7a8693" fill-opacity="%s"'
write("suppress_sheet",
      '<path d="M3.65 5.65H20.35V18.35H3.65Z" %s />' % (FLAT % "0.4"),
      '<path d="M3.65 5.65H20.35V18.35H3.65Z" fill="none" stroke="#7a8693" '
      'stroke-width="1.4" stroke-dasharray="2.45 1.65" />',
      line("M5.6 20L18.4 4", "#b9820f", 1.8))
write("drawing_state",
      '<path d="M7.4 3.9H20.6V13.6H7.4Z" %s />' % (FLAT % "0.35"),
      '<path d="M5.4 6.6H18.6V16.3H5.4Z" %s />' % (FLAT % "0.5"),
      '<path d="M3.4 9.3H16.6V19H3.4Z" fill="#7a8693" />',
      line("M6.4 14.2L9 16.6L13.6 11.8", "#ffffff", 1.8))
# a feature and the note that says what it is for
write("why", rect(3, 13.5, 9, 7.5, GREY, 0.8),
      bubble(7.5, 2.5, 13.5, 9.5, GOLD, 2.2),
      line("M10.8 6H17.6M10.8 8.8H14.8", DARK, 1.4))
write("bend_part", shape([(3, 20.5), (3, 16), (11, 16), (13.6, 14.8),
                          (15, 12), (15, 3), (19.5, 3), (19.5, 13),
                          (17.6, 18), (12.6, 20.5)], GREY),
      line("M11 14.6V21.9", GOLD, 1.8))
write("twist", shape([(8, 2.5), (16, 2.5), (13.4, 8), (16.5, 13.5),
                      (14, 21.5), (7, 21.5), (10, 14.5), (7, 8.4)], GOLD),
      line("M12 2.5L10.4 8.6L13 14.2L10.5 21.5", LINE, 1.0))
write("sketch3d", shape([(3, 17), (11, 13.4), (21, 17), (13, 21)], GREY),
      line("M4.5 15.5L11 18Q14 19 16.5 17.4Q19 16 19 13V4", GOLD, 2.0),
      '<circle cx="4.5" cy="15.5" r="1.9" fill="%s"/>'
      '<circle cx="19" cy="4" r="1.9" fill="%s"/>' % (LINE, LINE))
write("sketch3d_project", shape([(3, 15), (8, 11), (21, 11), (21, 17),
                                 (16, 21), (3, 21)], GREY),
      line("M5 6L19 3", LINE, 1.8), line("M5 18Q11 11.5 19 13", GOLD, 2.2))
write("press_pull", shape([(3, 15), (8, 11.6), (21, 11.6), (21, 17.6),
                           (16, 21), (3, 21)], GREY),
      shape([(7, 14.6), (10, 12.4), (17, 12.4), (14.2, 14.6)], GOLD),
      line("M12 12V3.4M8.8 6.4L12 3L15.2 6.4", LINE, 2.0))
