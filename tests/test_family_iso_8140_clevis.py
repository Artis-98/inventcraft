"""Every size of the ISO 8140 clevis, against the standard's table."""
import math

from family_checks_second import (bores, box, check, done, family, flats,
                                  make, near)

# thread: d, pitch, AV min, CK, CE, CL max, CM, LE min, ER max
TABLE = {
    "M10x1.25": (10, 1.25, 20, 10, 40, 20, 10, 20, 16),
    "M12x1.25": (12, 1.25, 22, 12, 48, 24, 12, 24, 19),
    "M16x1.5": (16, 1.5, 28, 16, 64, 32, 16, 32, 25),
    "M20x1.5": (20, 1.5, 33, 20, 80, 40, 20, 40, 32),
    "M27x2": (27, 2, 51, 30, 110, 55, 30, 54, 45),
}

fam = family("iso-8140-clevis")
check("all the threads", fam.sizes() == list(TABLE), fam.sizes())
for size, (d, p, av, ck, ce, cl, cm, le, er) in TABLE.items():
    shape = make(fam, size).shape
    x0, y0, z0, x1, y1, z1 = box(shape)
    check(size + ": outer sizes", near((x0, y0, z0, x1, y1), (
        -cl / 2, -cl / 2, 0, cl / 2, cl / 2), 1e-3) and z1 > ce + ck / 2,
        box(shape))
    pin = [h for h in bores(shape, ck) if near(abs(h[2][0]), 1.0)]
    check(size + ": the pin's hole through both sides", len(pin) == 1
          and near(pin[0][1], (0, 0, ce), 1e-3)
          and near((pin[0][3], pin[0][4]), (-cl / 2, cl / 2), 1e-3), pin)
    rod = [h for h in bores(shape, d - p) if near(abs(h[2][2]), 1.0)]
    check(size + ": the rod's hole", len(rod) == 1
          and near(rod[0][1], (0, 0, 0), 1e-3) and near(rod[0][3], 0.0)
          and rod[0][4] >= av, rod)
    walls = sorted({round(at, 3) for at in flats(shape, 0)})
    check(size + ": the gap", near(walls, [-cl / 2, -cm / 2, cm / 2, cl / 2],
                                   1e-3), walls)
    floor = [z for z in flats(shape, 2) if 0 < z < ce]
    check(size + ": the slot's depth", floor and near(max(floor), ce - le,
                                                      1e-3), floor)
    from inventcraft.core import kernel
    far = max(math.hypot(y, z - ce) for _x, y, z in
              (kernel.vertex_point(v) for v in kernel.explore(
                  shape, kernel.TopAbs_VERTEX)) if z > ce)
    check(size + ": turns within its largest radius", far <= er + 1e-6, far)
done()
