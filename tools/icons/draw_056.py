"""0.5.6's drawn icons: every command that borrowed another's icon gets
its own.  Same grid, tones and arrow heads as redraw_2026_11.py.

    python tools/icons/draw_056.py [OUT] [names]

OUT defaults to the app's icon folder.
"""
import math
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from redraw_2026_11 import (ACCENT, LINE, OUT, SOLID, arrow_head,  # noqa
                            box, iso, path, poly, svg)

ICONS = {}


def icon(fn):
    ICONS[fn.__name__] = fn
    return fn


def rect(x, y, w, h, fill, rx=0.8, stroke="", sw=1.4, dash=""):
    extra = (' stroke="%s" stroke-width="%g"' % (stroke, sw)) if stroke \
        else ""
    if dash:
        extra += ' stroke-dasharray="%s"' % dash
    return ('<rect x="%g" y="%g" width="%g" height="%g" rx="%g" '
            'fill="%s"%s />' % (x, y, w, h, rx, fill, extra))


def circle(cx, cy, r, fill="none", stroke="", sw=1.6):
    extra = (' stroke="%s" stroke-width="%g"' % (stroke, sw)) if stroke \
        else ""
    return '<circle cx="%g" cy="%g" r="%g" fill="%s"%s />' % (
        cx, cy, r, fill, extra)


def text(x, y, s, size=6.5, colour=LINE, weight="700", anchor="middle"):
    return ('<text x="%g" y="%g" font-family="Segoe UI, Arial, sans-serif" '
            'font-size="%g" font-weight="%s" fill="%s" text-anchor="%s">%s'
            '</text>' % (x, y, size, weight, colour, anchor, s))


def rows(x, y, w, n, step=3.6, colour=LINE, sw=1.4):
    return path("".join("M%g %gH%g" % (x, y + k * step, x + w)
                        for k in range(n)), colour, sw)


def tick(x, y, s=1.0, colour=ACCENT, sw=1.8):
    return path("M%g %gl%g %gl%g %g" % (x, y, 2.2 * s, 2.2 * s, 4.4 * s,
                                        -4.8 * s), colour, sw)


# ------------------------------------------------------------- sheet metal

@icon
def punch():
    # a plate with a D shaped hole, the punch coming down into it
    return svg(rect(2.5, 14, 19, 6.5, SOLID, 0.6),
               '<path d="M9.5 15.3h4.2v4h-4.2a2 2 0 0 1 0 -4z" fill="#fff" '
               'stroke="%s" stroke-width="1.2" />' % LINE,
               rect(9.6, 2.5, 4.2, 8, ACCENT, 0.4),
               arrow_head(11.7, 13.2, 90, 2.6, ACCENT))


@icon
def punch_library():
    # a rack of punch shapes: round, square, obround, keyhole
    return svg(rect(2.5, 3, 19, 18, "none", 1.2, LINE, 1.4),
               circle(7.5, 8.2, 2.6, ACCENT),
               rect(13.8, 5.6, 5.2, 5.2, SOLID, 0.4),
               rect(4.4, 14, 6.4, 3.6, SOLID, 1.8),
               circle(16.4, 14.6, 2.2, ACCENT),
               rect(15.5, 15.6, 1.8, 3.4, ACCENT, 0.6))


@icon
def sheet_check():
    # a bent sheet and a tick: the rules met
    return svg(path("M3 7V17H14", SOLID, 3.0, cap="butt"),
               path("M3 7V17H14", LINE, 1.0),
               '<circle cx="17" cy="9" r="5" fill="%s" />' % ACCENT,
               path("M14.6 9.2l1.7 1.7l3.3 -3.6", "#ffffff", 1.6))


@icon
def bend_table():
    # a bend over a small numbered table
    return svg(path("M3 9.5V3.5M3 9.5H9", ACCENT, 2.4),
               rect(10.5, 3, 11, 18, "none", 0.8, LINE, 1.3),
               path("M10.5 7.4H21.5M10.5 11.8H21.5M10.5 16.2H21.5M14 3V21",
                    LINE, 1.0),
               path("M15.5 5.2H20M15.5 9.6H19M15.5 14H20M15.5 18.4H18.5",
                    SOLID, 1.2),
               circle(12.25, 9.6, 0.8, ACCENT), circle(12.25, 14, 0.8, ACCENT),
               circle(12.25, 18.4, 0.8, ACCENT),
               rect(2.5, 13, 6, 8, SOLID, 0.6))


@icon
def shop():
    # the plasma table from above: bed, gantry and the torch
    return svg(rect(2.5, 6, 19, 13, SOLID, 0.8),
               path("M2.5 10H21.5M2.5 14H21.5", "#ffffff", 0.8, opacity=0.6),
               rect(11, 3.5, 3, 18, LINE, 0.6),
               circle(12.5, 12, 1.9, ACCENT))


# -------------------------------------------------------------- frames

@icon
def corners_intent():
    # a table corner: two rails mitred, the leg cut square under them
    return svg(poly([(3, 5), (15, 5), (12, 8), (3, 8)], SOLID),
               poly([(15, 5), (15, 17), (12, 17), (12, 8)], SOLID, 0.7),
               path("M15 5L12 8", ACCENT, 1.8),
               rect(12, 17.6, 3, 4, LINE, 0.3),
               path("M17.5 4.5l2.2 2.2l3.3 -3.6", ACCENT, 1.8))


@icon
def saw_cutlist():
    # stock bars with the pieces marked off, a saw cut between
    return svg(rect(2.5, 4, 19, 4, SOLID, 0.4),
               rect(2.5, 10, 19, 4, SOLID, 0.4),
               rect(2.5, 16, 12, 4, SOLID, 0.4),
               path("M10 3V9M15.5 3V9M8 9.5V15M17 9.5V15", ACCENT, 1.6),
               path("M17 16.5L21.5 21M21.5 16.5L17 21", LINE, 1.2))


@icon
def base_plate():
    # a post standing on a plate with a bolt hole at each corner
    return svg(box(-8, -8, 0, 16, 16, 1.8, SOLID, oy=15),
               box(-2.2, -2.2, 1.8, 4.4, 4.4, 9, ACCENT, oy=15),
               *[circle(*iso(x, y, 1.8, oy=15), 0.9, LINE)
                 for x, y in ((-6, -6), (6, -6), (-6, 6), (6, 6))])


@icon
def gusset():
    # two members at a right angle, a triangle plate in the corner
    return svg(rect(3, 3, 4, 18, SOLID, 0.4),
               rect(3, 17, 18, 4, SOLID, 0.4),
               poly([(7, 7.5), (7, 17), (16.5, 17)], ACCENT),
               path("M7 7.5L16.5 17", LINE, 1.1))


@icon
def welds():
    # two members meeting, the fillet weld beads along the joint
    return svg(rect(3, 13, 18, 5, SOLID, 0.4),
               rect(9.5, 3, 5, 10, SOLID, 0.4),
               poly([(6.5, 13), (9.5, 13), (9.5, 10)], ACCENT),
               poly([(14.5, 10), (14.5, 13), (17.5, 13)], ACCENT),
               path("M3 21H21", LINE, 1.0, dash="1.4 1.2"))


@icon
def weld_symbols():
    # the drawing's weld symbol: arrow, reference line, fillet triangle
    return svg(path("M3 20L10 11H21", LINE, 1.5),
               arrow_head(3, 20, 128, 3.0),
               poly([(13, 11), (13, 5.8), (18.2, 11)], ACCENT),
               circle(10, 11, 1.6, "none", LINE, 1.2))


# -------------------------------------------------------------- pipes

@icon
def pipe_bends():
    # a pipe bent twice, the bender's die round the bend
    return svg(path("M3 19H9A5 5 0 0 0 14 14V10A5 5 0 0 1 19 5H21",
                    SOLID, 3.6, cap="butt"),
               path("M3 19H9A5 5 0 0 0 14 14V10A5 5 0 0 1 19 5H21",
                    LINE, 0.9),
               '<path d="M9 15.6A3 3 0 0 0 11 13" fill="none" stroke="%s" '
               'stroke-width="2.2" />' % ACCENT,
               circle(8.6, 14.2, 2.0, "none", ACCENT, 1.4))


@icon
def line_number():
    # a pipe with a tag on it and the flow arrow
    return svg(path("M2.5 16H21.5", SOLID, 4.0, cap="butt"),
               rect(6, 3.5, 12, 6.5, "#ffffff", 1.0, LINE, 1.3),
               path("M8.5 6.8H15.5", LINE, 1.6),
               path("M12 10V13.8", LINE, 1.1),
               path("M5 21H15", ACCENT, 1.4),
               arrow_head(18.5, 21, 0, 2.6, ACCENT))


@icon
def spool_drawing():
    # a drawing sheet with an isometric pipe run on it
    return svg(rect(2.5, 3, 19, 18, "#ffffff", 0.8, LINE, 1.3),
               path("M5 17L10 14V8L16 5L19 6.6", SOLID, 2.6),
               rect(13, 15.5, 7, 4, "none", 0.3, LINE, 0.9),
               path("M13 17.5H20", LINE, 0.6))


@icon
def wire_lengths():
    # a cable with a plug on each end and the length measured
    return svg(path("M5 15C5 6 19 18 19 9", ACCENT, 2.2),
               rect(2.8, 15, 4.4, 4, LINE, 0.6),
               rect(16.8, 5, 4.4, 4, LINE, 0.6),
               path("M3 21.5H21", LINE, 0.9),
               arrow_head(3, 21.5, 180, 2.0), arrow_head(21, 21.5, 0, 2.0))


# ----------------------------------------------------------------- CAM

@icon
def write_gcode():
    # a file of G-code lines and the arrow out to the machine
    return svg(rect(3, 2.5, 13, 19, "#ffffff", 1.0, LINE, 1.3),
               path("M10 5.4A2.4 2.4 0 1 0 10 8.6V7.3H8.6", ACCENT, 1.4),
               rows(5, 11.6, 8.4, 3, 3.2, SOLID, 1.3),
               path("M15 15.5H20", ACCENT, 1.6),
               arrow_head(22, 15.5, 0, 3.0, ACCENT))


@icon
def gcode_simulate():
    # a toolpath drawn part way, the tool on it, a play mark
    return svg(rect(2.5, 4.5, 14, 14, "none", 0.6, SOLID, 1.0, "1.4 1.2"),
               path("M5 15V7H14V12", ACCENT, 1.8),
               path("M14 12V15H5", SOLID, 1.0, dash="1.2 1.2"),
               circle(14, 12, 1.7, LINE),
               poly([(17, 9), (17, 18), (22.5, 13.5)], LINE))


# ------------------------------------------------------------ drawings

@icon
def auto_dimension():
    # a part with dimensions laid on it by themselves: a spark
    return svg(rect(4, 9, 12, 10, SOLID, 0.4),
               path("M4 6H16M4 4.6V7.4M16 4.6V7.4", LINE, 1.1),
               path("M19 9V19M17.6 9H20.4M17.6 19H20.4", LINE, 1.1),
               poly([(20, 1.8), (20.8, 4), (23, 4.6), (20.8, 5.2), (20, 7.4),
                     (19.2, 5.2), (17, 4.6), (19.2, 4)], ACCENT))


@icon
def gdt_check():
    # a feature control frame and a tick over it
    return svg(rect(2.5, 9, 16, 6.5, "#ffffff", 0.3, LINE, 1.3),
               path("M8 9V15.5M13 9V15.5", LINE, 1.1),
               circle(5.25, 12.25, 1.8, "none", LINE, 1.0),
               rect(9.4, 10.6, 2.4, 3.3, LINE, 0.2),
               rect(14.4, 10.6, 2.4, 3.3, LINE, 0.2),
               '<circle cx="18" cy="6" r="4.2" fill="%s" />' % ACCENT,
               path("M16 6.2l1.4 1.4l2.8 -3", "#ffffff", 1.4))


@icon
def check_layout():
    # a sheet with views, two of them overlapping, flagged
    return svg(rect(2.5, 3, 19, 18, "#ffffff", 0.8, LINE, 1.3),
               rect(5, 6, 7, 6, SOLID, 0.4),
               rect(9.5, 9.5, 7, 6, SOLID, 0.4),
               rect(9.5, 9.5, 2.5, 2.5, ACCENT, 0.2),
               path("M15 18H19", LINE, 1.1))


@icon
def styles_editor():
    # a dimension with a style swatch and the brush that sets it
    return svg(path("M3 17H15M3 15V19M15 15V19", LINE, 1.2),
               arrow_head(3, 17, 180, 2.2), arrow_head(15, 17, 0, 2.2),
               rect(4, 4, 7, 7, ACCENT, 0.6),
               path("M13.5 11.5L20.5 4.5", LINE, 2.2),
               poly([(12.2, 12.8), (13.5, 11.5), (14.6, 12.6), (12.4, 14)],
                    ACCENT))


# --------------------------------------------------------------- others

@icon
def shaft():
    # a stepped shaft side on: shoulders, a keyway
    return svg(rect(2.5, 9, 5, 6, SOLID, 0.3),
               rect(7.5, 6, 8, 12, SOLID, 0.3),
               rect(15.5, 8, 6, 8, SOLID, 0.3),
               rect(9.5, 6, 4, 1.8, ACCENT, 0.2),
               path("M2 12H22", LINE, 0.9, dash="2.4 1.2 0.6 1.2"))


@icon
def compare():
    # two versions side by side, the change lit on the second
    return svg(rect(2.5, 5, 8, 14, SOLID, 0.6),
               rect(13.5, 5, 8, 14, SOLID, 0.6),
               rect(13.5, 5, 8, 5, ACCENT, 0.6),
               path("M10.8 12H13.2", LINE, 1.0),
               arrow_head(13.4, 12, 0, 2.0))


@icon
def knurl():
    # a round knob with the diamond knurl on it, the crossing lines
    # cut to the knob's outline here (Qt's SVG has no clip paths)
    x0, y0, x1, y1 = 5.0, 4.0, 19.0, 20.0

    def clipped(ax, ay, bx, by):
        # Liang-Barsky on the knob's box
        t0, t1, dx, dy = 0.0, 1.0, bx - ax, by - ay
        for pk, qk in ((-dx, ax - x0), (dx, x1 - ax), (-dy, ay - y0),
                       (dy, y1 - ay)):
            if pk == 0:
                if qk < 0:
                    return None
                continue
            t = qk / pk
            if pk < 0:
                t0 = max(t0, t)
            else:
                t1 = min(t1, t)
        if t0 >= t1:
            return None
        return (ax + dx * t0, ay + dy * t0, ax + dx * t1, ay + dy * t1)
    segs = []
    for x in range(-12, 26, 3):
        for a, b in (((x, 2), (x + 9, 22)), ((x + 9, 2), (x, 22))):
            c = clipped(a[0], a[1], b[0], b[1])
            if c:
                segs.append("M%.2f %.2fL%.2f %.2f" % c)
    return svg(rect(5, 4, 14, 16, SOLID, 1.2),
               path("".join(segs), LINE, 0.9),
               rect(5, 4, 14, 16, "none", 1.2, LINE, 1.3),
               rect(9, 1.5, 6, 2.5, ACCENT, 0.4))


@icon
def export_all():
    # a stack of files going out together
    return svg(rect(6, 2.5, 11, 14, "#ffffff", 0.8, SOLID, 1.2),
               rect(4, 4.5, 11, 14, "#ffffff", 0.8, SOLID, 1.2),
               rect(2.5, 6.5, 11, 14, "#ffffff", 0.8, LINE, 1.3),
               path("M13 13.5H19.5", ACCENT, 1.8),
               arrow_head(22, 13.5, 0, 3.0, ACCENT))


# ------------------------------------------- older commands sharing icons

@icon
def move_parts():
    # parts on a sheet, one being dragged across it
    return svg(rect(2.5, 4, 19, 16, "none", 0.6, SOLID, 1.0, "1.4 1.2"),
               rect(4.5, 12, 6, 6, SOLID, 0.4),
               rect(12, 6, 6, 6, ACCENT, 0.4),
               path("M8 11L12 8", LINE, 1.2),
               arrow_head(13.2, 7.2, -37, 2.4))


@icon
def direct_edit():
    # a block with one face pulled out by a hand-drawn arrow
    return svg(box(-7, -5, 0, 10, 10, 8, SOLID, oy=14),
               poly([iso(3, -5, 0, oy=14), iso(3, 5, 0, oy=14),
                     iso(3, 5, 8, oy=14), iso(3, -5, 8, oy=14)], ACCENT),
               path("M%.1f %.1fL%.1f %.1f" % (iso(3, 0, 4, oy=14) +
                                              iso(9, 0, 4, oy=14)), LINE, 1.4),
               arrow_head(*iso(10, 0, 4, oy=14), 30, 2.6))


@icon
def pattern_component():
    # one component and its copies in a row
    return svg(box(-3, -3, 0, 6, 6, 5, ACCENT, ox=5, oy=14),
               box(-3, -3, 0, 6, 6, 5, SOLID, ox=12, oy=11),
               box(-3, -3, 0, 6, 6, 5, SOLID, ox=19, oy=8),
               path("M4 21H20", LINE, 1.0, dash="1.4 1.2"))


@icon
def auto_explode():
    # parts flying apart from an assembly, a spark
    return svg(rect(8, 13, 8, 7, SOLID, 0.4),
               rect(9.5, 4, 5, 5, ACCENT, 0.4),
               path("M12 9.5V12.5", LINE, 1.0, dash="1.2 1"),
               path("M4 10L6.5 12M20 10L17.5 12", LINE, 1.2),
               poly([(19.5, 2), (20.2, 4), (22.2, 4.6), (20.2, 5.2),
                     (19.5, 7.2), (18.8, 5.2), (16.8, 4.6), (18.8, 4)],
                    ACCENT))


@icon
def iclogic():
    # a rule: if, then, the curly brackets of code
    return svg(path("M8 3.5C5.5 3.5 6.5 9 4 12C6.5 15 5.5 20.5 8 20.5",
                    LINE, 1.6),
               path("M16 3.5C18.5 3.5 17.5 9 20 12C17.5 15 18.5 20.5 16 "
                    "20.5", LINE, 1.6),
               circle(12, 8, 1.6, ACCENT), path("M12 11V16.5", ACCENT, 2.0))


@icon
def add_move():
    # a step added to the explode: a part, its trail and a plus
    return svg(rect(3, 13, 7, 7, SOLID, 0.4),
               path("M6.5 12V6", LINE, 1.0, dash="1.2 1"),
               rect(3, 2.5, 7, 3.5, SOLID, 0.4, LINE, 0.8, "1 1"),
               '<circle cx="17" cy="11" r="5" fill="%s" />' % ACCENT,
               path("M17 8.2V13.8M14.2 11H19.8", "#ffffff", 1.6))


@icon
def cam_move_to():
    # a part on the sheet set to typed coordinates
    return svg(rect(2.5, 4, 19, 16, "none", 0.6, SOLID, 1.0, "1.4 1.2"),
               rect(10, 9, 7, 7, ACCENT, 0.4),
               path("M2.5 12.5H10M13.5 20V16", LINE, 1.1, dash="1.2 1"),
               circle(10, 16, 1.3, LINE))


@icon
def rename():
    # a name field with the cursor in it
    return svg(rect(2.5, 7, 19, 10, "#ffffff", 1.2, LINE, 1.3),
               path("M5.5 12H13", SOLID, 2.0),
               path("M16 9V15M14.6 9H17.4M14.6 15H17.4", ACCENT, 1.3))


@icon
def document_settings():
    # a document and the slider that sets how it is
    return svg(rect(4, 2.5, 13, 18, "#ffffff", 1.0, LINE, 1.3),
               path("M6.5 8H14.5M6.5 13H14.5", SOLID, 1.2),
               circle(9, 8, 1.6, ACCENT), circle(12.5, 13, 1.6, ACCENT),
               rect(15.5, 15, 6.5, 6.5, LINE, 1.2),
               path("M17 18.2H20.5", "#ffffff", 1.2))


@icon
def ic_properties():
    # a tag with the part's name and number on it
    return svg(poly([(3, 8), (8, 3), (21, 3), (21, 13), (8, 13)], SOLID),
               circle(7, 8, 1.3, "#ffffff"),
               path("M11 6.5H18M11 9.5H16", "#ffffff", 1.3),
               path("M5 17H21M5 20.5H16", LINE, 1.4))


@icon
def hole_table():
    # holes tagged, and the table of them
    return svg(circle(5.5, 6, 2.4, "none", LINE, 1.4),
               circle(5.5, 15, 2.4, "none", LINE, 1.4),
               path("M8.5 4.5L10.5 3.5M8.5 13.5L10.5 12.5", ACCENT, 1.2),
               rect(11, 3, 10.5, 18, "none", 0.6, LINE, 1.2),
               path("M11 7.5H21.5M11 12H21.5M11 16.5H21.5M15 3V21", LINE,
                    0.9),
               circle(13, 9.75, 0.8, ACCENT), circle(13, 14.25, 0.8, ACCENT))


@icon
def arrange_balloons():
    # balloons lined up in a neat column, their leaders not crossing
    return svg(*[circle(17, y, 2.6, "#ffffff", LINE, 1.3)
                 for y in (5, 12, 19)],
               path("M4 6L14.4 5M4 12L14.4 12M4 18L14.4 19", ACCENT, 1.2),
               *[circle(4, y, 1.1, LINE) for y in (6, 12, 18)])


@icon
def milling_3d():
    # an end mill over a curved surface, the passes on it
    return svg(path("M2.5 20C6 13 12 12 21.5 15V21H2.5Z", SOLID, 0,
                    fill=SOLID),
               path("M4 18.4C7.5 13.2 12.5 12.6 20.5 15.2", ACCENT, 1.0,
                    dash="1.2 1"),
               rect(10.5, 2.5, 4, 8.5, LINE, 0.4),
               path("M10.5 5.5L14.5 4.2M10.5 8.5L14.5 7.2", "#ffffff", 0.8))


@icon
def print_check():
    # a printed part on the bed and a tick: it will print
    return svg(rect(2.5, 18, 15, 3, LINE, 0.6),
               poly([(4, 18), (6, 10), (14, 10), (16, 18)], SOLID),
               path("M5 15H15M5.6 12.5H14.4", "#ffffff", 0.7, opacity=0.7),
               '<circle cx="18" cy="7" r="4.6" fill="%s" />' % ACCENT,
               path("M15.8 7.2l1.6 1.6l3 -3.3", "#ffffff", 1.5))


def main(argv):
    out = argv[0] if argv and argv[0] not in ICONS else OUT
    names = [a for a in argv if a in ICONS] or sorted(ICONS)
    os.makedirs(out, exist_ok=True)
    for name in names:
        with open(os.path.join(out, name + ".svg"), "w", encoding="utf-8",
                  newline="\n") as fp:
            fp.write(ICONS[name]())
        print("wrote", name)


if __name__ == "__main__":
    main(sys.argv[1:])
