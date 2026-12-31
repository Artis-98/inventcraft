"""The NEMA 34 and 42 stepper motors."""
from family_checks_second import (bores, box, check, done, faces, family,
                                  make, near, refused, square_of)

from inventcraft.core import families

# frame: width, pilot height and diameter, spacing, hole, depth, shaft
TABLE = {"NEMA 34": (86, 2, 73, 69.6, 6.5, 10, 14),
         "NEMA 42": (110, 1.5, 55.5, 88.9, 8.5, 12.7, 19)}

fam = family("nema-stepper")
check("both frames", fam.sizes() == list(TABLE), fam.sizes())
for size, (a, ph, pd, gap, hole, deep, d) in TABLE.items():
    for body, out in ((40, 10), (120, 37), (300, 120)):
        shape = make(fam, size, {"body_length": body,
                                 "shaft_length": out}).shape
        said = "%s, %d long: " % (size, body)
        check(said + "outer sizes", near(box(shape), (
            -a / 2, -a / 2, -body, a / 2, a / 2, out), 1e-3), box(shape))
        four = bores(shape, hole)
        check(said + "four holes", near(square_of(four) or 0, gap, 1e-3)
              and all(near((h[3], h[4]), (-deep, 0)) for h in four), four)
        check(said + "pilot and shaft", near(
            [(f[3], f[4]) for f in faces(shape, pd, False)], [(0, ph)])
            and near([(f[3], f[4]) for f in faces(shape, d, False)],
                     [(ph, out)]), faces(shape, None, False))
check("a body too long is refused", refused(
    lambda: families.make(fam, "NEMA 34", {"body_length": 301})))
done()
