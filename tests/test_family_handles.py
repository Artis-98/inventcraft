"""Ball knobs, palm grips, star grips, knurled nuts and screws, every
size."""
import math

from family_checks_second import (bores, box, check, done, family, flats,
                                  make, near, refused, shafts)

CORE = {"M2": 1.6, "M2.5": 2.05, "M3": 2.5, "M4": 3.3, "M5": 4.2, "M6": 5,
        "M8": 6.8, "M10": 8.5, "M12": 10.2, "M16": 14, "M20": 17.5}


def tapped(said, shape, thread, low, high):
    own = bores(shape, CORE[thread])
    check(said + "its thread's core hole", len(own) == 1 and near(
        own[0][1], (0, 0, 0)) and near((own[0][3], own[0][4]), (low, high),
                                       1e-3), own)


# DIN 319: d, d2, d1, h, h1
BALLS = {"16": ("M4", 8, 15, 6), "20": ("M5", 12, 18, 7.5),
         "25": ("M6", 15, 22.5, 9), "32": ("M8", 18, 29, 12),
         "40": ("M10", 22, 37, 15), "50": ("M12", 28, 46, 18)}
ball = family("din-319-ball-knob")
check("all the balls", ball.sizes() == list(BALLS))
for size, (thread, foot, h, t) in BALLS.items():
    shape, said, d = make(ball, size).shape, "ball %s: " % size, float(size)
    check(said + "outer sizes", near(box(shape), (
        -d / 2, -d / 2, 0, d / 2, d / 2, h), 1e-3), box(shape))
    check(said + "the flat at its foot", abs(
        2 * math.sqrt(h * (d - h)) - foot) <= 1, foot)
    tapped(said, shape, thread, 0, t)

# DIN 6335: d1, d4, d2, h1, h3
PALMS = {"32": ("M6", 12, 21, 10), "40": ("M8", 14, 26, 14),
         "50": ("M10", 18, 34, 20), "63": ("M12", 20, 42, 25),
         "80": ("M16", 25, 52, 30), "100": ("M20", 32, 65, 38)}
# DIN 6336: the same and the waist
STARS = {"32": ("M6", 12, 21, 10, 26), "40": ("M8", 14, 26, 13, 34),
         "50": ("M10", 18, 34, 17, 42), "63": ("M12", 20, 42, 21, 52),
         "80": ("M16", 25, 52, 25, 64)}
for family_id, table in (("din-6335-palm-grip", PALMS),
                         ("din-6336-star-grip", STARS)):
    fam = family(family_id)
    check(family_id + ": all the sizes", fam.sizes() == list(table))
    for size, (thread, hub, h, h3, *waist) in table.items():
        shape, d = make(fam, size).shape, float(size)
        said = "%s %s: " % (family_id, size)
        x0, y0, z0, x1, y1, z1 = box(shape)
        check(said + "height", near((z0, z1), (0, h), 1e-3))
        own = [s for s in shafts(shape, hub) if near(s[1], (0, 0, 0))]
        check(said + "hub", len(own) == 1 and near(own[0][3], 0)
              and near(own[0][4], h3, 1e-3), own)
        tapped(said, shape, thread, 0, h)
        if waist:
            rim = [s for s in shafts(shape, d) if near(s[1], (0, 0, 0))]
            check(said + "as wide as it is called", len(rim) == 1, rim)
            cut = [s for s in bores(shape) if not near(s[1], (0, 0, 0))]
            check(said + "waist between the points", len(cut) == 7 and all(
                near(math.hypot(*c[1][:2]) - c[0] / 2, waist[0] / 2, 1e-3)
                for c in cut), cut)
        else:
            check(said + "as wide as it is called", near(
                (x0, y0, x1, y1), (-d / 2, -d / 2, d / 2, d / 2), 1e-3),
                box(shape))

# DIN 464, 466, 467, 653: dk, k, ds, h, low h
KNURLED = {"M2": (9, 2, 4.5, 5.3, 2.5), "M2.5": (11, 2.5, 5, 6.5, 3),
           "M3": (12, 2.5, 6, 7.5, 3), "M4": (16, 3.5, 8, 9.5, 4),
           "M5": (20, 4, 10, 11.5, 5), "M6": (24, 5, 12, 15, 6),
           "M8": (30, 6, 16, 18, 8), "M10": (36, 8, 20, 23, 10)}
LENGTHS = {464: [(3, 10), (3, 12), (4, 16), (5, 18), (6, 20), (8, 25),
                 (12, 30), (18, 40)],
           653: [(4, 16), (5, 18), (6, 20), (8, 25), (10, 30), (12, 30),
                 (16, 35), (20, 40)]}
for number, what in ((466, "nut"), (467, "nut"), (464, "screw"),
                     (653, "screw")):
    fam = family("din-%d-knurled-%s" % (number, what))
    check("DIN %d: all the threads" % number, fam.sizes() == list(KNURLED))
    for i, (size, (dk, k, ds, high, low)) in enumerate(KNURLED.items()):
        least, long = LENGTHS[number][i] if what == "screw" else (0, 0)
        values = {"length": long} if long else None
        check("DIN %d %s: as long as it comes" % (number, size), not long
              or fam.free[0].limits(fam.row(size)) == (least, long))
        shape = make(fam, size, values).shape
        said = "DIN %d %s: " % (number, size)
        h = {466: high, 464: high, 467: low, 653: k}[number]
        d = float(size[1:])
        check(said + "outer sizes", near(box(shape), (
            -dk / 2, -dk / 2, -long, dk / 2, dk / 2, h),
            1e-3), box(shape))
        turned = {s[0]: (s[3], s[4]) for s in shafts(shape)}
        want = {float(dk): (h - k, h)}
        if h > k:
            want[float(ds)] = (0, h - k)
        if values:
            want[d] = (-long, 0)
        check(said + "head, collar and thread", near(
            sorted(turned), sorted(want), 1e-3) and all(near(
                turned[min(turned, key=lambda v: abs(v - w))], want[w], 1e-3)
                for w in want), turned)
        if what == "nut":
            tapped(said, shape, size, 0, h)
    if what == "screw":
        check("DIN %d: no longer than the table lets it" % number, refused(
            lambda: __import__("inventcraft.core.families", fromlist=["x"])
            .make(fam, "M6", {"length": 400})))
done()
