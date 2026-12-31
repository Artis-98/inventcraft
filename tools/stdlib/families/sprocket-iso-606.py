"""Plate wheels for roller chain: writes sprocket-iso-606.icpart and .csv.

    python tools/stdlib/families/sprocket-iso-606.py

One face of the wheel is on XY, its axis is Z.  The tooth gap is drawn once,
between the least and the greatest form the standard allows, and copied
round.  The sides of the tips are straight from end to end of the standard's
rounding, and the numbers of teeth stop at 38: a rounded side takes the
kernel three times as long, and 57 teeth over a second.
"""
import math

from drive_backbone import Backbone, table

FAMILY = "sprocket-iso-606"

# chain: pitch, roller diameter, width between the inner plates, depth of
# the inner plate, and the hole a wheel comes with
CHAINS = {
    "05B": (8.0, 5.0, 3.0, 7.11, 6),
    "06B": (9.525, 6.35, 5.72, 8.26, 8),
    "08B": (12.7, 8.51, 7.75, 11.81, 10),
    "10B": (15.875, 10.16, 9.65, 14.73, 12),
    "12B": (19.05, 12.07, 11.68, 16.13, 14),
    "16B": (25.4, 15.88, 17.02, 21.08, 16),
}
TEETH = list(range(11, 31)) + [38]


def backbone() -> None:
    b = Backbone([
        ("p", "12.7"), ("d1", "8.51"), ("b1", "7.75"), ("z", "17"),
        ("share", "0.93"), ("bore", "10"),
        ("width", "share*b1"), ("pitch_d", "p/sin(180/z)"),
        ("tip_d", "pitch_d + p*(1.125 - 0.8/z) - d1"),
        ("seat_r", "0.505*d1"), ("seat_a", "130 - 90/z"),
        ("flank_r", "(0.12*d1*(z + 2) + 0.008*d1*(z**2 + 180))/2"),
        ("relief", "0.13*p"), ("relief_d", "tip_d - 2*p*sqrt(1 - 0.87**2)"),
        # the middle of a flank, and where the flank meets the tip circle
        ("cx", "pitch_d/2 - (seat_r + flank_r)*cos(seat_a/2)"),
        ("cy", "(seat_r + flank_r)*sin(seat_a/2)"),
        ("far", "hypot(cx, cy)"),
        ("tip_a", "atan2(cy, cx) - acos(((tip_d/2)**2 + far**2 - flank_r**2)"
                  "/(tip_d*far))")])
    b.revolve("Disc", [
        ("0", "0"), ("width", "0"), ("width", "relief_d/2"),
        ("width - relief", "tip_d/2"), ("relief", "tip_d/2"),
        ("0", "relief_d/2")])

    s = b.sketch("Bore")
    b.circle(s, "0", "0", "bore")
    b.extrude("Bore", s, "width", operation="cut")

    s = b.sketch("Tooth Gap")
    ex, ey = "pitch_d/2 - seat_r*cos(seat_a/2)", "seat_r*sin(seat_a/2)"
    fx, fy = "tip_d/2*cos(tip_a)", "tip_d/2*sin(tip_a)"
    ox, oy = "0.55*tip_d*cos(tip_a)", "0.55*tip_d*sin(tip_a)"
    b.outline(s, [(fx, "-" + fy), (ex, "-" + ey), (ex, ey), (fx, fy),
                  (ox, oy), (ox, "-" + oy)],
              arcs={0: ("cx", "-cy", True), 1: ("pitch_d/2", "0", False),
                    2: ("cx", "cy", True)})
    gap = b.extrude("Tooth Gap", s, "width", operation="cut")
    b.pattern("Teeth", gap, "z")
    b.doc.material = "Steel"
    b.face("side")
    b.save(FAMILY)


def rows():
    for chain, (p, d1, b1, h2, bore) in CHAINS.items():
        for z in TEETH:
            # what is left inside the chain's plates, less a rim
            shroud = p / math.tan(math.pi / z) - 1.04 * h2 - 0.76
            yield ["%s x %d" % (chain, z), chain, z, z, p, d1, b1,
                   0.93 if p <= 12.7 else 0.95, bore,
                   math.floor(0.7 * shroud)]


if __name__ == "__main__":
    backbone()
    table(FAMILY, [
        ("name", "Roller Chain Sprocket"),
        ("standard", "ISO 606"),
        ("category", "Motion/Chain Drives"),
        ("source", "chain sizes, tooth form and rim: ISO 606:1982 as "
         "IS 2403:1991, https://law.resource.org/pub/in/bis/S01/"
         "is.2403.1991.pdf, table 1 and clauses 5.2 to 5.5; 06B, 08B and "
         "10B and the tooth form the same in cadbuildr stdlib, "
         "https://github.com/cadbuildr/stdlib commit "
         "fd127fc28c21e8866e49024c73f4ee7990744545, all six chains the same "
         "in https://github.com/lorip01505/mechanical-handbook-ai commit "
         "79439ba287e8cae70dfa87925dc5cf409e829404, both MIT"),
        ("typical", "the bore's range is our own; hubs are in no standard "
         "and are not drawn; the teeth's side relief is drawn straight"),
        ("keywords", "roller chain wheel gear plate wheel simplex 05B 06B "
         "08B 10B 12B 16B"),
        ("licence", "facts of a public standard, CC0-1.0"),
        ("choose", "chain, teeth"),
        ("free", "bore bore_least bore_most 0.5"),
    ], ["chain", "teeth", "z", "p", "d1", "b1", "share", "bore_least",
        "bore_most"], list(rows()))
