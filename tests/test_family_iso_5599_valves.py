"""The five port valves and sub-bases of ISO 5599-1 and ISO 15407-1: every
size's slots, screws and outline read off the solid, and that valve and
base are each other's mirror."""
from family_checks_second import (bores, box, check, done, family, make,
                                  near)

# ISO 5599-1: A, B, C, D, G, L1, L2, P, W, X, screw's core and clearance
BIG = {"1": (4.5, 9, 9, 14, 3, 32.5, 32.5, 8.5, 38, 16.5, 4.2, 5.5, 5),
       "2": (7, 12, 10, 19, 3, 40.5, 40.5, 10, 50, 22, 5, 6.6, 6),
       "3": (10, 16, 11.5, 24, 4, 53, 53, 13, 64, 29, 6.8, 9, 8),
       "4": (13, 20, 14.5, 29, 4, 64.5, 77.5, 15.5, 74, 36.5, 6.8, 9, 8),
       "5": (17, 25, 18, 34, 5, 79.5, 91.5, 19, 88, 42, 8.5, 11, 10),
       "6": (20, 30, 22, 44, 5, 95, 105, 22.5, 108, 50.5, 8.5, 11, 10)}
# ISO 15407-1: A, B, D, F, G, G1, G2, L, P, W, X, X1, core, clearance, T
SMALL = {"18": (3.5, 7, 6.25, 3, 2, 8, 6, 25, 6, 18, 6.5, 5.25, 2.5, 3.4, 3),
         "26": (5.5, 9.5, 9.5, 5, 3, 13, 9, 33, 8.5, 26, 9, 8.5, 3.3, 4.5,
                4)}


def upright(shape, diameter):
    return [h for h in bores(shape, diameter) if near(abs(h[2][2]), 1.0)]


def spots(holes):
    return sorted((round(h[1][0], 3) + 0.0, round(h[1][1], 3) + 0.0)
                  for h in holes)


def slot(x, low, high, width):
    """Both ends' middles of a slot from low to high."""
    return [(round(x, 3), round(low + width / 2, 3)),
            (round(x, 3), round(high - width / 2, 3))]


def surface(size):
    """(the wide slots, the pilot slots, the screws), where they are."""
    if size in BIG:
        a, b, c, d, g, _l1, _l2, p, _w, x = BIG[size][:10]
        long, wide, pilots = c + a / 2, [], []
        for at in (-2 * b, 0, 2 * b):
            wide += slot(at, -long, x - long, a)
        for at in (-b, b):
            wide += slot(at, long - x, long, a)
        for at in (-(2 * b + p), 2 * b + p):
            pilots += slot(at, -g, c + g / 2, g)
        return wide, pilots, [(-2 * b, d), (2 * b, d), (-b, -d), (b, -d)]
    a, b, d, _f, g, g1, g2, _l, p, _w, x, x1 = SMALL[size][:12]
    wide, pilots = slot(0, -x / 2, x / 2, a), []
    for at in (-2 * b, 2 * b):
        wide += slot(at, -x1, x - x1, a)
    for at in (-b, b):
        wide += slot(at, x1 - x, x1, a)
    for at in (-(2 * b + p), 2 * b + p):
        pilots += slot(at, -g2, g1 - g2, g)
    return wide, pilots, [(0, -d), (0, d)]


def face(said, shape, size, screw, side, deep):
    """The mounting surface, whichever way the part goes from it."""
    a = (BIG.get(size) or SMALL[size])[0]
    g = (BIG.get(size) or SMALL[size])[4]
    wide, pilots, screws = surface(size)
    # a base's own holding holes may be as wide, far out in its corners
    there = [h for h in upright(shape, a) if abs(h[1][1]) < 1.2 * a + 9]
    check(said + "the five ports", near(spots(there), sorted(wide), 1e-3),
          spots(there))
    check(said + "open at the surface", all(
        near(h[3] if side > 0 else h[4], 0) for h in there), there)
    there = upright(shape, g)
    check(said + "the two pilot ports", near(
        spots(there), sorted(pilots), 1e-3), spots(there))
    there = upright(shape, screw)
    check(said + "the screws", near(spots(there), sorted(screws), 1e-3)
          and all(near(h[4] - h[3], deep) and near(
              h[3] if side > 0 else h[4], 0) for h in there), there)


for family_id, table in (("iso-5599-1", BIG), ("iso-15407-1", SMALL)):
    valve, base = family(family_id + "-valve"), family(family_id
                                                       + "-sub-base")
    check(family_id + ": all the sizes", base.sizes() == list(table)
          and valve.sizes() == ["%s %s" % (n, s) for n in table
                                for s in ("single", "double")])
    for size, row in table.items():
        core, clear, thread = row[-3:]
        left, right, w = (row[6], row[5], row[8]) if table is BIG \
            else (row[7], row[7], row[9])
        for coils in ("single", "double"):
            name = "%s %s" % (size, coils)
            shape, said = make(valve, name).shape, "valve %s: " % name
            there = valve.row(name)
            out = there["coil_length"]
            check(said + "stays inside the standard's outline", near(
                box(shape), (-left - out, -w / 2, 0, right + (
                    out if coils == "double" else 0), w / 2,
                    there["height"]), 1e-3), box(shape))
            face(said, shape, size, clear, 1, there["height"])
        shape, said = make(base, size).shape, "sub-base %s: " % size
        there = base.row(size)
        x0, y0, z0, x1, y1, z1 = box(shape)
        check(said + "no smaller than the standard's outline",
              x0 <= -left and x1 >= right and y1 - y0 >= w
              and near(z1, 0) and near(y0, -y1), box(shape))
        face(said, shape, size, core, -1, 2 * thread)
        side = [h for h in bores(shape, there["port"])
                if near(abs(h[2][1]), 1.0)]
        b = row[1]
        check(said + "a threaded port to each of the five", near(
            sorted((h[1][0], h[3] < y0 + 1e-3) for h in side),
            sorted([(-2 * b, True), (0, True), (2 * b, True),
                    (-b, False), (b, False)]), 1e-3), side)
        if table is SMALL:
            pin = upright(shape, 3.2)
            check(said + "the locating hole", near(spots(pin), [
                (-(2 * b + row[3]), row[2])], 1e-3)
                and near((pin[0][3], pin[0][4]), (-4, 0)), pin)
done()
