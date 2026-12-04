"""0.6.0's drawn icons (batches 5 and 6): the analysis and list tools,
which read better flat than as renders.  Same grid, tones and arrow heads
as redraw_2026_11.py, whose helpers these use.

    python tools/icons/draw_060.py [OUT] [names]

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


@icon
def zebra():
    # a curved panel with the light's bars bending over it
    clip = ('<clipPath id="z"><path d="M3 19C6 9 12 5 21 5V19Z"/>'
            '</clipPath>')
    bars = "".join(
        '<path d="M%.1f 20C%.1f 12 %.1f 8 %.1f 3" stroke="%s" '
        'stroke-width="2.1" fill="none" />'
        % (x, x + 2.5, x + 5.5, x + 9.5, LINE) for x in (1.0, 5.0, 9.0, 13.0))
    return svg('<defs>%s</defs>' % clip,
               '<path d="M3 19C6 9 12 5 21 5V19Z" fill="%s" />' % SOLID,
               '<g clip-path="url(#z)">%s</g>' % bars,
               path("M3 19C6 9 12 5 21 5", ACCENT, 1.6),
               path("M3 19H21V5", LINE, 1.3))


@icon
def curvature():
    # a curve with its comb: longer teeth where it bends tighter
    pts = []
    teeth = []
    for k in range(13):
        t = k / 12.0
        x = 3 + 18 * t
        y = 18 - 10 * math.sin(t * math.pi) ** 1.6
        pts.append((x, y))
    d = "M" + " L".join("%.2f %.2f" % p for p in pts)
    for k in range(1, 12):
        (x0, y0), (x1, y1) = pts[k - 1], pts[k + 1]
        tx, ty = x1 - x0, y1 - y0
        n = math.hypot(tx, ty)
        nx, ny = ty / n, -tx / n
        if ny > 0:
            nx, ny = -nx, -ny
        bend = 1.0 + 4.5 * math.sin(k / 12.0 * math.pi) ** 4
        x, y = pts[k]
        teeth.append("M%.2f %.2fL%.2f %.2f" % (x, y, x + nx * bend,
                                               y + ny * bend))
    return svg(path("".join(teeth), ACCENT, 1.1),
               path(d, LINE, 2.0))


@icon
def thermal():
    # a printed bracket on something hot, the heat rising off it
    waves = "".join("M%.1f 12.4c-1.6 -1.6 1.6 -3.2 0 -4.8c-1.6 -1.6 1.6 "
                    "-3.2 0 -4.8" % x for x in (8.0, 12.0, 16.0))
    return svg('<rect x="3" y="15" width="18" height="6" rx="1.2" fill="%s"'
               ' />' % SOLID,
               '<rect x="6" y="13" width="12" height="2.4" fill="%s" />'
               % ACCENT,
               path(waves, ACCENT, 1.5))


@icon
def hand_checks():
    # a beam on two supports, a load on it and the bend it takes
    return svg(path("M3 10.5Q12 15 21 10.5", LINE, 2.2),
               poly([(2.4, 15.6), (5.4, 15.6), (3.9, 11.6)], SOLID),
               poly([(18.6, 15.6), (21.6, 15.6), (20.1, 11.6)], SOLID),
               path("M12 3V9", ACCENT, 1.4),
               arrow_head(12, 12.2, 90, 2.4, ACCENT),
               path("M3 19.5H21", LINE, 1.0, dash="1.6 1.2"))


@icon
def assembly_order():
    # parts going on one after another: numbered, the next one coming
    return svg(box(-6, -6, 0, 12, 12, 2.6, SOLID, oy=17),
               box(-4, -4, 0, 8, 8, 2.2, SOLID, oy=13.4),
               box(-2.5, -2.5, 0, 5, 5, 2.0, ACCENT, oy=7.2),
               path("M18.6 3.4V8.6", LINE, 1.2),
               arrow_head(18.6, 10.6, 90, 2.0))


@icon
def asm_features():
    # the list of the assembly's own features: a hole, a cut, a keep-out
    return svg(path("M5 4V19.5M5 7.5H8.6M5 13H8.6M5 18.5H8.6", LINE, 1.5),
               '<circle cx="14" cy="7.4" r="2.6" fill="none" stroke="%s" '
               'stroke-width="1.7" />' % ACCENT,
               '<rect x="11" y="10.8" width="6.2" height="4.4" fill="%s" />'
               % SOLID,
               '<rect x="11" y="16.4" width="6.2" height="4.4" fill="none" '
               'stroke="%s" stroke-width="1.4" stroke-dasharray="1.6 1.2" />'
               % ACCENT)


def main(argv):
    out = argv[0] if argv and not argv[0] in ICONS else OUT
    names = [a for a in argv if a in ICONS] or sorted(ICONS)
    os.makedirs(out, exist_ok=True)
    for name in names:
        with open(os.path.join(out, name + ".svg"), "w", encoding="utf-8",
                  newline="\n") as fp:
            fp.write(ICONS[name]())
        print("wrote", name)


if __name__ == "__main__":
    main(sys.argv[1:])


def fallbacks(out=OUT):
    """An SVG beside every render that has no drawing of its own: the
    render itself inside it, for anything that only reads SVG."""
    import base64
    import glob
    made = []
    for png in glob.glob(os.path.join(out, "*.png")):
        if png.endswith(".dark.png"):
            continue
        svg_path = png[:-4] + ".svg"
        if os.path.exists(svg_path):
            continue
        data = base64.b64encode(open(png, "rb").read()).decode("ascii")
        with open(svg_path, "w", encoding="utf-8", newline="\n") as fp:
            fp.write('<svg xmlns="http://www.w3.org/2000/svg" '
                     'xmlns:xlink="http://www.w3.org/1999/xlink" '
                     'viewBox="0 0 24 24"><image width="24" height="24" '
                     'xlink:href="data:image/png;base64,%s" /></svg>' % data)
        made.append(os.path.basename(svg_path))
    return made
