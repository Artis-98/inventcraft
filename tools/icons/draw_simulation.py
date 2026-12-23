"""The simulation environment's icons: python tools/icons/draw_simulation.py
[folder]."""
import math
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = sys.argv[1] if len(sys.argv) > 1 else os.path.join(
    HERE, "..", "..", "inventcraft", "ui", "assets", "icons")
GREY, INK, GOLD = "#7a8693", "#2b3540", "#b9820f"
STRESS = ("#1a38b8", "#1a9ecc", "#38ad4d", "#f5d129", "#d11a1a")


def rect(x, y, w, h, fill=GREY, r=0.6):
    return '<rect x="%g" y="%g" width="%g" height="%g" rx="%g" fill="%s" ' \
           'stroke="%s" stroke-width="1"/>' % (x, y, w, h, r, fill, INK)


def line(d, stroke=INK, width=1.6):
    return '<path d="%s" fill="none" stroke="%s" stroke-width="%g" ' \
           'stroke-linecap="round" stroke-linejoin="round"/>' % (
               d, stroke, width)


def area(d, fill, stroke=INK, width=1.0):
    return '<path d="%s" fill="%s" stroke="%s" stroke-width="%g" ' \
           'stroke-linejoin="round"/>' % (d, fill, stroke, width)


def circle(x, y, r, fill="none", stroke=INK, width=1.0):
    return '<circle cx="%g" cy="%g" r="%g" fill="%s" stroke="%s" ' \
           'stroke-width="%g"/>' % (x, y, r, fill, stroke, width)


def arrow(x0, y0, x1, y1, head=3.4, width=2.0, colour=GOLD):
    n = math.hypot(x1 - x0, y1 - y0)
    ux, uy = (x1 - x0) / n, (y1 - y0) / n
    bx, by = x1 - ux * head, y1 - uy * head
    return line("M%.2f %.2fL%.2f %.2f" % (x0, y0, bx, by), colour, width) \
        + area("M%.2f %.2fL%.2f %.2fL%.2f %.2fZ" % (
            x1, y1, bx - uy * head * 0.6, by + ux * head * 0.6,
            bx + uy * head * 0.6, by - ux * head * 0.6), colour, colour, 0.6)


def write(name, *parts):
    with open(os.path.join(OUT, name + ".svg"), "w", encoding="utf-8",
              newline="\n") as f:
        f.write('<svg xmlns="http://www.w3.org/2000/svg" '
                'viewBox="0 0 24 24">%s</svg>' % "".join(parts))


def bent(y=8.0, drop=6.0, high=5.0):
    """A beam bent down at its free end, coloured from its root."""
    out, n = [], 5
    for i in range(n):
        a, b = i / n, (i + 1) / n
        xa, xb = 4.5 + 16.5 * a, 4.5 + 16.5 * b
        ya, yb = y + drop * a * a, y + drop * b * b
        out.append(area("M%.2f %.2fL%.2f %.2fL%.2f %.2fL%.2f %.2fZ" % (
            xa, ya, xb, yb, xb, yb + high, xa, ya + high),
            STRESS[n - 1 - i], INK, 0.5))
    return "".join(out)


wall = "".join(line("M4.5 %gL2 %g" % (y, y + 2.5), INK, 1.1)
               for y in (4, 7.5, 11, 14.5, 18)) + line("M4.5 3V21", INK, 1.8)
write("simulation", wall, bent(), arrow(20, 3.5, 20, 12.2))
write("sim_result", bent(5.5, 8, 6.5))
write("sim_run", wall, bent(9.5, 4), area("M13 2.5L20 6.5L13 10.5Z",
                                          "#2e9a46"))
write("sim_fixed", rect(5, 4, 14, 10), line("M3 14H21", INK, 1.8),
      *[line("M%g 14.6L%g 19" % (x, x - 3), INK, 1.2)
        for x in (6, 10, 14, 18, 21)])
write("sim_pin", rect(3.5, 3.5, 17, 11), circle(12, 9, 3.6, GOLD, INK, 1.4),
      area("M12 14.8L7.5 20H16.5Z", "#ffffff", INK, 1.4),
      line("M5 20.6H19", INK, 1.6))
write("sim_frictionless", rect(4, 4, 16, 9),
      *[circle(x, 16, 2.3, GOLD) for x in (6.6, 12, 17.4)],
      line("M3 19.6H21", INK, 1.8))
write("sim_force", rect(4, 13, 16, 7.5), arrow(12, 2.5, 12, 12.4, 4.4, 2.6))
write("sim_pressure", rect(3, 14, 18, 6.5),
      *[arrow(x, 4.5, x, 13.4, 3.2, 1.6) for x in (5, 9.7, 14.3, 19)],
      line("M4 4H20", GOLD, 1.6))
write("sim_moment", rect(9, 9, 6, 11.5),
      line("M4.6 10.5A8 5.2 0 1 1 18 11", GOLD, 2.2),
      area("M20.6 8.6L18.4 14L14.8 9.8Z", GOLD, GOLD, 0.6))
write("sim_bearing", area("M3 12H7A5 5 0 0 0 17 12H21V21H3Z", GREY),
      *[arrow(12, 7.4, 12 + 5.2 * math.sin(a), 12 + 4.6 * math.cos(a),
              2.6, 1.4) for a in (-0.9, 0, 0.9)],
      circle(12, 7, 3, "#d7dce1"))
write("sim_gravity", circle(12, 6.5, 4, GREY), arrow(12, 11.5, 12, 20.5, 4.2,
                                                     2.4),
      line("M4 21.6H20", INK, 1.4))
tri = [(3, 20), (8.5, 20), (15, 20), (21, 20), (3, 12), (9.5, 12.5),
       (15.5, 11), (21, 12.5), (3, 4), (9, 4.5), (15, 4), (21, 4)]
mesh = [area("M%s Z" % "L".join("%g %g" % p for p in (tri[0], tri[3],
                                                      tri[11], tri[8])),
             GREY)]
for a, b in ((0, 1), (1, 2), (2, 3), (4, 5), (5, 6), (6, 7), (8, 9), (9, 10),
             (10, 11), (0, 4), (4, 8), (3, 7), (7, 11), (1, 5), (2, 6),
             (5, 9), (6, 10), (1, 4), (2, 5), (3, 6), (5, 8), (6, 9),
             (7, 10)):
    mesh.append(line("M%g %gL%g %g" % (tri[a] + tri[b]), INK, 0.9))
write("sim_mesh", *mesh)
write("sim_temperature", area("M9.5 13.6V5a2.5 2.5 0 0 1 5 0V13.6a4.4 4.4 0 1 "
                              "1 -5 0Z", "#ffffff", INK, 1.4),
      circle(12, 17.2, 2.5, "#d1401a", "#d1401a"),
      line("M12 16V8", "#d1401a", 2.0),
      *[line("M17 %gH19.5" % y, INK, 1.2) for y in (5, 8, 11)])
write("sim_heat", rect(3.5, 15, 17, 5.5),
      *[line("M%g 12.5C%g 10.5 %g 9 %g 7.4C%g 5.8 %g 4.8 %g 3" % (
          x, x - 2, x + 2, x, x - 2, x + 0.6, x, ), "#d1401a", 1.8)
        for x in (7, 12, 17)])
write("sim_cooling", rect(3.5, 15, 17, 5.5),
      *[line("M3.5 %gH%gC%g %g %g %g %g %g" % (
          y, x, x + 4, y, x + 4, y - 4, x, y - 3.6), "#2f7fd1", 1.8)
        for y, x in ((7.5, 14), (11.5, 17))])
write("sim_wind", rect(15, 5, 6, 16),
      line("M2.5 8.5H9.4A2.3 2.3 0 1 0 7.2 5.6", GOLD, 2),
      arrow(2.5, 13, 13.6, 13, 4, 2),
      line("M2.5 17.5H8.6A2 2 0 1 1 6.8 20.4", GOLD, 2))
write("sim_water", area("M3 6Q5.2 4 7.4 6T11.8 6T15 5.6V21H3Z", "#7fc4ea",
                        "#2f7fd1", 1.2), rect(16, 3, 5, 18),
      arrow(10.8, 10, 15.4, 10, 2.6, 1.4),
      arrow(8, 14, 15.4, 14, 3, 1.7), arrow(4.6, 18, 15.4, 18, 3.4, 2))
