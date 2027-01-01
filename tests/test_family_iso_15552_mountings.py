"""The foot, the flange, the rear clevis, the rear eye and the centre
trunnion of ISO 15552, every bore, and that each goes on the cylinder of
the same bore."""
from family_checks_second import (bores, box, check, done, faces, family,
                                  make, near, shafts, square_of)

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

# ISO 6431: UB, CB, CD, MR, L, XD of MP2 and, EW for CB, of MP4
REAR = {"32": (45, 26, 10, 11, 12, 142), "40": (52, 28, 12, 13, 15, 160),
        "50": (60, 32, 12, 13, 15, 170), "63": (70, 40, 16, 17, 20, 190),
        "80": (90, 50, 16, 17, 20, 210), "100": (110, 60, 20, 21, 25, 230),
        "125": (130, 70, 25, 26, 30, 275)}
# and of MT4: UW, TD, TL, TM, XV
PINS = {"32": (65, 12, 12, 50, 73), "40": (75, 16, 16, 63, 82.5),
        "50": (95, 16, 16, 75, 90), "63": (105, 20, 20, 90, 97.5),
        "80": (130, 20, 20, 110, 110), "100": (145, 25, 25, 132, 120),
        "125": (175, 25, 25, 160, 145)}
# SA of MS1
ANGLE = {"32": 142, "40": 161, "50": 170, "63": 185, "80": 210, "100": 220,
         "125": 250}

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
    there = cylinder.row(size)
    ub2, cb2, cd2, _mr, least, xd = REAR[size]
    check(said + "as ISO 6431 has it", (ub, cb, cd) == (ub2, cb2, cd2)
          and fl - t >= least
          and near(there["rod_out"] + there["length"] + fl, xd))
    check("foot %s: as ISO 6431 has it" % size, near(
        there["length"] + 2 * FOOT[size][3], ANGLE[size]))

eye = family("iso-15552-rear-eye")
check("eyes for all the bores", eye.sizes() == list(REAR))
for size, (_ub, ew, cd, mr, least, xd) in REAR.items():
    shape, said = make(eye, size).shape, "rear eye %s: " % size
    there, e = cylinder.row(size), COVER[size][2]
    fl = xd - there["rod_out"] - there["length"]
    check(said + "outer sizes", near(box(shape), (
        -e / 2, -e / 2, -(fl + mr), e / 2, e / 2, 0), 1e-3), box(shape))
    row = eye.row(size)
    screws = [h for h in bores(shape, row["screw_hole"])
              if near(abs(h[2][2]), 1.0)]
    check(said + "four screws into the cover", near(
        square_of(screws) or 0, COVER[size][0], 1e-3), screws)
    room = [h for h in bores(shape) if near(abs(h[2][2]), 1.0)
            and near(h[1], (0, 0, 0))]
    check(said + "goes over the cylinder's pilot", len(room) == 1
          and room[0][0] > there["pilot"]
          and -room[0][3] > there["pilot_rear"], room)
    check(said + "room between the plate and the pin",
          fl - row["thickness"] >= least)
    pin = [f for f in faces(shape, cd) if near(abs(f[2][0]), 1.0)]
    check(said + "the pin through the eye", len(pin) == 1 and near(
        (pin[0][3], pin[0][4]), (-ew / 2, ew / 2), 1e-3)
        and near(pin[0][1], (0, 0, -fl), 1e-3), pin)

trunnion = family("iso-15552-trunnion")
check("trunnions for all the bores", trunnion.sizes() == list(PINS))
for size, (uw, td, tl, tm, xv) in PINS.items():
    shape, said = make(trunnion, size).shape, "trunnion %s: " % size
    row, there = trunnion.row(size), cylinder.row(size)
    check(said + "outer sizes", near(box(shape), (
        -tm / 2 - tl, -uw / 2, -row["length"] / 2, tm / 2 + tl, uw / 2,
        row["length"] / 2), 1e-3), box(shape))
    pins = [f for f in shafts(shape, td) if near(abs(f[2][0]), 1.0)]
    check(said + "two pins on one axis", len(pins) == 1 and near(
        pins[0][1], (0, 0, 0), 1e-3) and near(
        (pins[0][3], pins[0][4]), (-tm / 2 - tl, tm / 2 + tl), 1e-3), pins)
    check(said + "goes round the cylinder's tube", 0 <= row["opening"]
          - 0.94 * there["square"] < 0.2, row["opening"])
    check(said + "its place without a stroke", near(row["mid_stroke_0"], xv)
          and near(there["rod_out"] + there["length"] / 2, xv), xv)
done()
