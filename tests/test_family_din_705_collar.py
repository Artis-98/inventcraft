"""Every size of the shaft collar."""
from family_checks_second import (bores, box, check, done, faces, family,
                                  make, near)

# bore: width, outside, core of the screw
TABLE = {
    "2": (3.5, 6, 1.6), "3": (5, 7, 1.6), "4": (5, 8, 2.05),
    "5": (6, 10, 2.5), "6": (8, 12, 3.3), "8": (8, 16, 3.3),
    "12": (12, 22, 5), "14": (12, 25, 5),
    "16": (12, 28, 5), "18": (14, 32, 5), "20": (14, 32, 5),
    "22": (14, 36, 5), "25": (16, 40, 6.8), "30": (16, 45, 6.8),
    "32": (16, 50, 6.8), "40": (18, 63, 8.5), "45": (18, 70, 8.5),
    "50": (18, 80, 8.5), "56": (18, 80, 8.5), "63": (20, 90, 8.5),
    "70": (20, 100, 8.5),
}

fam = family("din-705-collar")
check("all the bores", fam.sizes() == list(TABLE), fam.sizes())
for size, (b, d2, tap) in TABLE.items():
    shape = make(fam, size).shape
    check(size + ": outer sizes", near(
        box(shape), (-d2 / 2, -d2 / 2, 0, d2 / 2, d2 / 2, b), 1e-2),
        box(shape))
    outside = faces(shape, d2, False)
    check(size + ": round outside", len(outside) == 1, outside)
    hole = [h for h in bores(shape, float(size))
            if near(abs(h[2][2]), 1.0)]
    check(size + ": the shaft's bore", len(hole) == 1 and near(
        hole[0][1], (0, 0, 0)) and near((hole[0][3], hole[0][4]), (0, b)),
        hole)
    screw = [h for h in bores(shape, tap) if near(abs(h[2][1]), 1.0)]
    check(size + ": one screw hole, in the middle", len(screw) == 1
          and near(screw[0][1], (0, 0, b / 2)) and screw[0][3] > 0, screw)
done()
