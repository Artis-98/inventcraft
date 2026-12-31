"""The foot, the flange and the rear clevis of ISO 15552, every bore, and
that each goes on the cylinder of the same bore."""
from family_checks_second import (bores, box, check, done, faces, family,
                                  make, near, square_of)

# bore: TG, screw's clearance, E, pilot of the cylinder
COVER = {"32": (32.5, 6.6, 45, 30), "40": (38, 6.6, 54, 35),
         "50": (46.5, 9, 64, 40), "63": (56.5, 9, 75, 45),
         "80": (72, 11, 93, 45), "100": (89, 11, 110, 55),
         "125": (110, 13.5, 134, 60)}
# AH, AT, TR, AU, AB
FOOT = {"32": (32, 4, 32, 24, 7), "40": (36, 4, 36, 28, 9),
        "50": (45, 5, 45, 32, 9), "63": (50, 5, 50, 32, 9),
        "80": (63, 6, 63, 41, 12), "100": (71, 6, 75, 41, 14),
        "125": (90, 8, 90, 45, 16)}
# UF, MF, TF, R, FB, UF max of ISO 6431
FLANGE = {"32": (80, 10, 64, 32, 7, 86), "40": (90, 10, 72, 36, 9, 96),
          "50": (110, 12, 90, 45, 9, 115), "63": (120, 12, 100, 50, 9, 130),
          "80": (150, 16, 126, 63, 12, 165),
          "100": (170, 16, 150, 75, 14, 187),
          "125": (205, 20, 180, 90, 16, 224)}
# plate, CD, CB, FL, UB
CLEVIS = {"32": (10, 10, 26, 22, 45), "40": (10, 12, 28, 25, 52),
          "50": (12, 12, 32, 27, 60), "63": (12, 16, 40, 32, 70),
          "80": (16, 16, 50, 36, 90), "100": (16, 20, 60, 41, 110),
          "125": (20, 25, 70, 50, 130)}

cylinder = family("iso-15552-cylinder")


def on_the_cover(said, shape, size, thick):
    tg, screw, _e, pilot = COVER[size]
    flat = [f for f in faces(shape, screw) if near(abs(f[2][2]), 1.0)
            and near((f[3], f[4]), (-thick, 0), 1e-3)
            and near(abs(f[1][0]), tg / 2) and near(abs(f[1][1]), tg / 2)]
    check(said + "four screws into the cover",
          near(square_of(flat) or 0.0, tg, 1e-3), flat)
    there = cylinder.row(size)
    room = [h for h in bores(shape) if near(abs(h[2][2]), 1.0)
            and near(h[1], (0, 0, 0)) and h[0] > there["pilot"]]
    check(said + "goes over the cylinder's pilot, onto its threads",
          len(room) == 1 and near(there["pilot"], pilot)
          and near(there["spacing"], tg), room)


foot = family("iso-15552-foot")
check("feet for all the bores", foot.sizes() == list(FOOT))
for size, (ah, at, tr, au, ab) in FOOT.items():
    shape, said = make(foot, size).shape, "foot %s: " % size
    e = COVER[size][2]
    wide = max(e, tr + 2 * ab)
    check(said + "outer sizes", near(box(shape), (
        -wide / 2, -ah, -(au + ab), wide / 2, e / 2, 0), 1e-3), box(shape))
    on_the_cover(said, shape, size, at)
    down = [h for h in bores(shape, ab) if near(abs(h[2][1]), 1.0)]
    check(said + "two holes in the foot", len(down) == 2 and near(
        sorted((h[1][0], h[1][2]) for h in down),
        [(-tr / 2, -au), (tr / 2, -au)], 1e-3) and all(
        near((h[3], h[4]), (-ah, -ah + at), 1e-3) for h in down), down)

flange = family("iso-15552-flange")
check("flanges for all the bores", flange.sizes() == list(FLANGE))
for size, (uf, mf, tf, r, fb, most) in FLANGE.items():
    shape, said = make(flange, size).shape, "flange %s: " % size
    e = COVER[size][2]
    check(said + "outer sizes", uf <= most and near(box(shape), (
        -uf / 2, -e / 2, -mf, uf / 2, e / 2, 0), 1e-3), box(shape))
    on_the_cover(said, shape, size, mf)
    out = [h for h in bores(shape, fb) if near(abs(h[1][0]), tf / 2)]
    check(said + "four holes in the flange", near(
        sorted((h[1][0], h[1][1]) for h in out),
        [(x * tf / 2, y * r / 2) for x in (-1, 1) for y in (-1, 1)],
        1e-3), out)

clevis = family("iso-15552-rear-clevis")
check("clevises for all the bores", clevis.sizes() == list(CLEVIS))
for size, (t, cd, cb, fl, ub) in CLEVIS.items():
    shape, said = make(clevis, size).shape, "rear clevis %s: " % size
    e = COVER[size][2]
    check(said + "outer sizes", near(box(shape), (
        -e / 2, -e / 2, -(fl + cd), e / 2, e / 2, 0), 1e-3), box(shape))
    on_the_cover(said, shape, size, t)
    pin = [f for f in faces(shape, cd) if near(abs(f[2][0]), 1.0)]
    check(said + "a pin through both lugs, the gap between them", near(
        sorted((f[3], f[4]) for f in pin),
        [(-ub / 2, -cb / 2), (cb / 2, ub / 2)], 1e-3)
        and all(near(f[1], (0, 0, -fl), 1e-3) for f in pin), pin)
done()
