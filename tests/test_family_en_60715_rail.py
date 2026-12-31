"""Every size of the DIN rail."""
import math

from family_checks_second import (box, check, done, faces, family, flats,
                                  make, near, refused)

from inventcraft.core import families, kernel

# size: height, thickness, the slot's width or none
TABLE = {
    "TH 35-7.5": (7.5, 1.0, 0),
    "TH 35-7.5 slots 15x5.2": (7.5, 1.0, 5.2),
    "TH 35-7.5 slots 15x6.2": (7.5, 1.0, 6.2),
    "TH 35-15": (15, 1.5, 0),
    "TH 35-15 slots 15x5.2": (15, 1.5, 5.2),
}

fam = family("en-60715-rail")
check("all the rails", fam.sizes() == list(TABLE), fam.sizes())


def looked_at(size, length, slots):
    h, t, wide = TABLE[size]
    shape = make(fam, size, {"length": length}).shape
    said = "%s, %g long: " % (size, length)
    check(said + "outer sizes", near(
        box(shape), (0, -17.5, 0, length, 17.5, h), 1e-3), box(shape))
    check(said + "27 over the hat, its walls inside that", near(sorted(
        {round(y, 3) for y in flats(shape, 1)} - ({-wide / 2, wide / 2})),
        [-17.5, -13.5, -13.5 + t, 13.5 - t, 13.5, 17.5], 1e-3),
        flats(shape, 1))
    ends = sorted({round(f[1][0], 3) for f in faces(shape, wide or None)
                   if near(abs(f[2][2]), 1.0)})
    want = slots if wide else 0
    check(said + "%d slots" % want, len(ends) == 2 * want, ends)
    area = (35 + 2 * (h - t)) * t
    slot = (15 - wide) * wide + math.pi * wide * wide / 4 if wide else 0
    check(said + "its volume", near(kernel.volume(shape),
                                    area * length - want * slot * t, 0.01),
          kernel.volume(shape))
    if want:
        middles = [(a + b) / 2 for a, b in zip(ends[::2], ends[1::2])]
        check(said + "the slots 25 apart, 15 long, about the middle",
              all(near(b - a, 25, 1e-3) for a, b in zip(middles,
                                                        middles[1:]))
              and near(ends[1] - ends[0], 15 - wide, 1e-3)
              and near(sum(middles) / len(middles), length / 2, 1e-3)
              and ends[0] - wide / 2 >= 2.5 - 1e-6, ends)


for size in TABLE:
    looked_at(size, 200, 8)
looked_at("TH 35-7.5 slots 15x5.2", 20, 1)
looked_at("TH 35-7.5 slots 15x6.2", 45, 2)
looked_at("TH 35-15 slots 15x5.2", 2000, 80)
looked_at("TH 35-7.5", 2000, 0)
looked_at("TH 35-15", 20, 0)
check("too long is refused",
      refused(lambda: families.make(fam, "TH 35-7.5", {"length": 2001})))
done()
