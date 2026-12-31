"""Every size of the ISO 6432 cylinder, against the standard's tables."""
from family_checks_second import (box, bores, check, done, faces, family,
                                  make, near, refused)

from inventcraft.core import families

# bore: D max, AM, KK, BE, WF, XC, L, CD, EW
TABLE = {
    "8": (20, 12, 4, 12, 16, 64, 6, 4, 8),
    "10": (22, 12, 4, 12, 16, 64, 6, 4, 8),
    "12": (26, 16, 6, 16, 22, 75, 9, 6, 12),
    "16": (27, 16, 6, 16, 22, 82, 9, 6, 12),
    "20": (40, 20, 8, 22, 24, 95, 12, 8, 16),
    "25": (40, 22, 10, 22, 28, 104, 12, 8, 16),
}

fam = family("iso-6432-cylinder")
check("all the bores", fam.sizes() == list(TABLE), fam.sizes())


def looked_at(size, stroke, out):
    dmax, am, kk, be, wf, xc, l_, cd, ew = TABLE[size]
    shape = make(fam, size, {"stroke": stroke, "extension": out}).shape
    said = "%s, stroke %g, out %g: " % (size, stroke, out)
    pin = wf - xc - stroke
    x0, y0, z0, x1, y1, z1 = box(shape)
    check(said + "no thicker than the standard allows",
          x1 - x0 <= dmax and y1 - y0 <= dmax and x1 - x0 > be
          and near(x0, -x1, 1e-3), box(shape))
    check(said + "its length", near((z0, z1), (pin - cd, wf + out + am),
                                    1e-3), (z0, z1))
    holes = [h for h in bores(shape, cd) if near(abs(h[2][0]), 1.0)]
    check(said + "the pin's hole", len(holes) == 1 and near(
        holes[0][1], (0.0, 0.0, pin), 1e-3) and near(
        (holes[0][3], holes[0][4]), (-ew / 2, ew / 2), 1e-3), holes)
    nose = [f for f in faces(shape, be, False) if near(f[3], 0.0)]
    check(said + "the nose thread stands on the head",
          len(nose) == 1 and nose[0][4] < wf, nose)
    # as thick as the rod here, so the two are one face from the nose on
    check(said + "the rod's thread", any(
        t[3] < wf and near(t[4], wf + out + am, 1e-3)
        for t in faces(shape, kk, False)))
    caps = [f for f in faces(shape, None, False)
            if near(f[3], pin + l_, 1e-3) and near(abs(f[2][2]), 1.0)]
    check(said + "the pin from the cap's face", len(caps) == 1, caps)


for size in TABLE:
    looked_at(size, 50, 0)
looked_at("8", 5, 5)
looked_at("8", 500, 500)
looked_at("25", 5, 0)
looked_at("25", 500, 120)
check("a stroke too long is refused",
      refused(lambda: families.make(fam, "8", {"stroke": 501})))
done()
