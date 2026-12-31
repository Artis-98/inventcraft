"""Every size of the ISO 21287 cylinder, against the standard's table."""
from family_checks_second import (bores, box, check, done, faces, family,
                                  make, near, refused, square_of)

from inventcraft.core import families

# bore: E max, TG, core of RT, BG, ZA, WH, A, KK, PL
TABLE = {
    "20": (38, 22, 4.2, 15, 37, 6, 16, 8, 5),
    "25": (41, 26, 4.2, 15, 39, 6, 16, 8, 5),
    "32": (50, 32.5, 5.0, 16, 44, 7, 19, 10, 7.5),
    "40": (58, 38, 5.0, 16, 45, 7, 19, 10, 7.5),
    "50": (70, 46.5, 6.8, 16, 45, 8, 22, 12, 7.5),
    "63": (80, 56.5, 6.8, 16, 49, 8, 22, 12, 7.5),
    "80": (96, 72, 8.5, 17, 54, 10, 28, 16, 7.5),
    "100": (116, 89, 8.5, 17, 67, 10, 28, 16, 7.5),
}

fam = family("iso-21287-cylinder")
check("all the bores", fam.sizes() == list(TABLE), fam.sizes())


def looked_at(size, stroke, out):
    e, tg, tap, bg, za, wh, a, kk, pl = TABLE[size]
    shape = make(fam, size, {"stroke": stroke, "extension": out}).shape
    said = "%s, stroke %g, out %g: " % (size, stroke, out)
    rear = -(za + stroke)
    check(said + "outer sizes", near(
        box(shape), (-e / 2, -e / 2, rear, e / 2, e / 2, wh + out + a),
        1e-3), box(shape))
    up = [h for h in faces(shape, tap) if near(abs(h[2][2]), 1.0)]
    for end, lo, hi in (("front", -bg, 0.0), ("rear", rear, rear + bg)):
        holes = [h for h in up if near((h[3], h[4]), (lo, hi), 1e-3)]
        check(said + "four holes at the " + end,
              near(square_of(holes) or 0.0, tg, 1e-3), up)
    check(said + "the rod's thread", any(
        near((t[3], t[4]), (wh + out, wh + out + a), 1e-3)
        for t in faces(shape, kk, False)))
    ports = sorted(round(h[1][2], 3) for h in bores(shape)
                   if near(abs(h[2][1]), 1.0))
    check(said + "a port at each end", near(ports, [rear + pl, -pl], 1e-3),
          ports)


for size in TABLE:
    looked_at(size, 25, 0)
looked_at("20", 5, 5)
looked_at("20", 500, 500)
looked_at("100", 5, 0)
looked_at("100", 500, 200)
check("a stroke past the standard's is refused",
      refused(lambda: families.make(fam, "20", {"stroke": 501})))
done()
