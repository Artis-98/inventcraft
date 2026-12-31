"""Every size of the profiled linear guide rail."""
from family_checks_second import (bores, box, check, done, family, make, near,
                                  refused)

from inventcraft.core import families

# width, hole spacing, hole, head, head depth, least and most height
TABLE = {"15": (15, 60, 4.5, 7.5, 5.3, 15, 16),
         "20": (20, 60, 6, 9.5, 8.5, 17.5, 20),
         "25": (23, 60, 7, 11, 9, 22, 24),
         "30": (28, 80, 9, 14, 12, 26, 28)}

fam = family("linear-guide-rail")
check("all the rails", fam.sizes() == list(TABLE), fam.sizes())


def looked_at(size, length, tall, count):
    w, pitch, hole, head, deep, least, most = TABLE[size]
    h = most if tall else least
    shape = make(fam, size, {"length": length, "height": h}).shape
    said = "%s, %g long, %g high: " % (size, length, h)
    check(said + "outer size", near(
        box(shape), (0, -w / 2, 0, length, w / 2, h), 1e-3), box(shape))
    first = (length - (count - 1) * pitch) / 2
    want = [first + i * pitch for i in range(count)]
    for what, dia, low in (("screw holes", hole, 0), ("heads", head,
                                                      h - deep)):
        got = sorted(bores(shape, dia), key=lambda b: b[1][0])
        check(said + "%d %s" % (count, what), len(got) == count and all(
            near(b[1][:2], (x, 0), 1e-3) and near(abs(b[2][2]), 1)
            and near(b[3], low, 1e-3)
            for b, x in zip(got, want)), got[:2])
    check(said + "room at the ends", first >= head and first < pitch / 2
          + head, first)


for size, row in TABLE.items():
    looked_at(size, 100, False, int((100 - 2 * row[3]) // row[1]) + 1)
    looked_at(size, 1000, True,
              int((1000 - 2 * row[3]) // row[1]) + 1)
looked_at("15", 3000, False, 50)
check("too low a rail is refused", refused(
    lambda: families.make(fam, "25", {"height": 20})))
check("too long is refused", refused(
    lambda: families.make(fam, "15", {"length": 3001})))
done()
