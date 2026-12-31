"""Every size of the ISO 8139 rod eye, against the standard's table."""
from family_checks_second import (bores, box, check, done, faces, family,
                                  make, near)

# thread: d, pitch, CN, EN, CE, LE min, ER max, AX min
TABLE = {
    "M10x1.25": (10, 1.25, 10, 14, 43, 15, 14, 20),
    "M12x1.25": (12, 1.25, 12, 16, 50, 17, 16, 22),
    "M16x1.5": (16, 1.5, 16, 21, 64, 22, 21, 28),
    "M20x1.5": (20, 1.5, 20, 25, 77, 26, 25, 33),
    "M27x2": (27, 2, 30, 37, 110, 36, 35, 51),
}

fam = family("iso-8139-rod-eye")
check("all the threads", fam.sizes() == list(TABLE), fam.sizes())
for size, (d, p, cn, en, ce, le, er, ax) in TABLE.items():
    shape = make(fam, size).shape
    x0, y0, z0, x1, y1, z1 = box(shape)
    wide = max(en, 1.6 * d)
    check(size + ": outer sizes", near(
        (x0, z0, x1, z1),
        (-wide / 2, 0, wide / 2, ce + 1.1 * cn), 1e-3), box(shape))
    eye = [h for h in bores(shape, cn) if near(abs(h[2][0]), 1.0)]
    check(size + ": the eye's bore", len(eye) == 1
          and near(eye[0][1], (0, 0, ce), 1e-3)
          and near((eye[0][3], eye[0][4]), (-en / 2, en / 2), 1e-3), eye)
    rod = [h for h in bores(shape, d - p) if near(abs(h[2][2]), 1.0)]
    check(size + ": the rod's hole", len(rod) == 1
          and near((rod[0][3], rod[0][4]), (0, ax), 1e-3), rod)
    shank = [f for f in faces(shape, 1.6 * d, False)
             if near(abs(f[2][2]), 1.0)]
    check(size + ": the eye no bigger than the standard's largest",
          d / 2 < z1 - ce <= er and max(y1, -y0) <= er, (y1, z1))
    check(size + ": room round the eye", shank and max(
        f[4] for f in shank) <= ce - le, shank)
done()
