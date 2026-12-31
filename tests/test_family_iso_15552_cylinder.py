"""Every size of the ISO 15552 cylinder, against the standard's table."""
from family_checks_second import (bores, box, check, done, faces, family,
                                  make, near, refused, square_of)

from inventcraft.core import families

# bore: E max, TG, core of RT, BG, l8, WH, A, B, VA, KK, PL
TABLE = {
    "32": (50, 32.5, 5.0, 16, 94, 26, 22, 30, 4, 10, 13),
    "40": (58, 38, 5.0, 16, 105, 30, 24, 35, 4, 12, 14),
    "50": (70, 46.5, 6.8, 16, 106, 37, 32, 40, 4, 16, 14),
    "63": (85, 56.5, 6.8, 16, 121, 37, 32, 45, 4, 16, 16),
    "80": (105, 72, 8.5, 17, 128, 46, 40, 45, 4, 20, 16),
    "100": (130, 89, 8.5, 17, 138, 51, 40, 55, 4, 20, 18),
    "125": (157, 110, 10.2, 20, 160, 65, 54, 60, 6, 27, 18),
}

fam = family("iso-15552-cylinder")
check("all the bores", fam.sizes() == list(TABLE), fam.sizes())


def looked_at(size, stroke, out):
    e, tg, tap, bg, l8, wh, a, b, va, kk, pl = TABLE[size]
    shape = make(fam, size, {"stroke": stroke, "extension": out}).shape
    out = min(out, stroke)
    said = "%s, stroke %g, out %g: " % (size, stroke, out)
    rear = -(l8 + stroke)
    want = (-e / 2, -e / 2, rear - va, e / 2, e / 2, wh + out + a)
    check(said + "outer sizes", near(box(shape), want, 1e-3), box(shape))
    holes = bores(shape, tap)
    # the same four axes, at both ends
    spots = {(round(h[1][0], 3), round(h[1][1], 3)) for h in holes}
    check(said + "four holes on their square", len(spots) == 4
          and near(square_of([(0, s) for s in spots]) or 0.0, tg, 1e-3),
          spots)
    ends = sorted({(round(lo, 3), round(hi, 3))
                   for _d, _p, _w, lo, hi in faces(shape, tap)})
    check(said + "the holes' depth at each end",
          near(ends, sorted([(-bg, 0.0), (rear, rear + bg)]), 1e-3), ends)
    pilots = [(round(s[3], 3), round(s[4], 3)) for s in faces(shape, b, False)]
    check(said + "a pilot at each end", (rear - va, rear) in pilots
          and any(near(p[0], 0.0) for p in pilots), pilots)
    thread = faces(shape, kk, False)
    check(said + "the rod's thread", any(
        near((t[3], t[4]), (wh + out, wh + out + a), 1e-3) for t in thread),
        thread)
    ports = sorted(round(h[1][2], 3) for h in bores(shape)
                   if near(abs(h[2][1]), 1.0))
    check(said + "a port in each cover",
          near(ports, [rear + pl, -pl], 1e-3), ports)


for size in TABLE:
    looked_at(size, 100, 0)
looked_at("32", 5, 5)
looked_at("32", 1250, 1250)
looked_at("125", 5, 0)
looked_at("125", 1250, 700)
looked_at("50", 80, 200)        # no further out than the stroke

check("a stroke too long is refused",
      refused(lambda: families.make(fam, "32", {"stroke": 1251})))
check("half a millimetre of stroke is refused",
      refused(lambda: families.make(fam, "32", {"stroke": 50.5})))
done()
