"""Every insert bearing unit of the library, built and measured, against
ISO 3228 and ISO 9628."""
from family_checks_first import (check, close, done, ends, holes, is_box,
                                 made, rounds, same, shipped)

# shaft: Da, S, S1
BEARING = {20: (47, 12.7, 18.3), 25: (52, 14.3, 19.8), 30: (62, 15.9, 22.2),
           35: (72, 17.5, 25.4), 40: (80, 19, 30.2), 45: (85, 19, 30.2),
           50: (90, 19, 32.6), 55: (100, 22.2, 33.4), 60: (110, 25.4, 39.7)}
# shaft: L max, A max, J, H, N min, N1 min
PILLOW = {20: (134, 39, 96, 33.3, 10.5, 16), 25: (142, 39, 105, 36.5, 10.5, 16),
          30: (167, 48, 121, 42.9, 13, 19), 35: (172, 48, 126, 47.6, 13, 19),
          40: (186, 55, 136, 49.2, 13, 19), 45: (192, 55, 146, 54, 13, 19),
          50: (208, 61, 159, 57.2, 17, 20.5),
          55: (233, 61, 172, 63.5, 17, 20.5),
          60: (243, 71, 186, 69.9, 17, 22)}
# shaft: L max, J, A2, N min
SQUARE = {20: (88, 63.5, 19, 10.5), 25: (97, 70, 19, 11.5),
          30: (110, 82.5, 20, 11.5), 35: (119, 92, 21, 13),
          40: (132, 101.5, 24, 13), 45: (139, 105, 24, 13),
          50: (145, 111, 28, 17), 55: (164, 130, 31, 17),
          60: (177, 143, 34, 17)}
# shaft: H max, L max, J, A2, N min
OVAL = {20: (113, 62, 90, 19, 10.5), 25: (125, 70, 99, 19, 11.5),
        30: (142, 83, 116.5, 20, 11.5), 35: (156, 96, 130, 21, 13),
        40: (172, 105, 143.5, 24, 13), 45: (180, 112, 148.5, 24, 13),
        50: (190, 117, 157, 28, 17), 55: (222, 134, 184, 31, 17),
        60: (238, 142, 202, 34, 17)}


def bore(size, doc, d, k, low, high):
    """The shaft's bore, and from where to where the inner ring is."""
    found = [c for c in rounds(doc, True)
             if close(c[0], d) and close(abs(c[2][k]), 1)]
    check(size + " one bore", len(found) == 1, found)
    if found:
        got = [p[k] for p in ends(found[0])]
        check(size + " inner ring", close(got[0], low, 1e-3)
              and close(got[1], high, 1e-3), got)


def seat(size, doc, da, k, middle):
    """Both recesses are as wide as the bearing and leave it in its place."""
    found = [[p[k] for p in ends(c)] for c in rounds(doc, True)
             if close(c[0], da) and close(abs(c[2][k]), 1)]
    check(size + " seat", len(found) == 2, found)
    if len(found) == 2:
        low, high = sorted(found)
        check(size + " bearing's middle",
              close((low[1] + high[0]) / 2, middle, 1e-3), (low, high))


for name, table in (("pillow", PILLOW), ("square", SQUARE), ("oval", OVAL)):
    fam = shipped("bearing-unit-%s-iso-3228" % name)
    check(name + ": 9 sizes", sorted(r["d"] for r in fam.rows)
          == sorted(table), len(fam.rows))
    for row in fam.rows:
        size, d = row["size"], int(row["d"])
        da, s, s1 = BEARING[d]
        doc = made(fam, size)
        if name == "pillow":
            length, wide, j, h, n, n1 = PILLOW[d]
            is_box(size, doc, (-max(wide / 2, s), -length / 2, 0,
                               max(wide / 2, s1), length / 2,
                               h + 1.27 * da / 2))
            bore(size, doc, d, 0, -s, s1)
            seat(size, doc, da, 0, 0)
            check(size + " axis height", holes(doc, d, "X") == [(0.0, h)])
            slots = [y for x, y in holes(doc, n, "Z")]
            out = (n1 - n) / 2
            check(size + " bolt slots", same([(y,) for y in slots], [
                (v,) for v in (-j / 2 - out, -j / 2 + out,
                               j / 2 - out, j / 2 + out)]), slots)
        elif name == "square":
            length, j, a2, n = SQUARE[d]
            is_box(size, doc, (-length / 2, -length / 2, 0, length / 2,
                               length / 2, a2 + s1))
            bore(size, doc, d, 2, a2 - s, a2 + s1)
            seat(size, doc, da, 2, a2)
            check(size + " bolt holes", same(holes(doc, n, "Z"), [
                (x, y) for x in (-j / 2, j / 2) for y in (-j / 2, j / 2)]),
                holes(doc, n, "Z"))
        else:
            high, wide, j, a2, n = OVAL[d]
            is_box(size, doc, (-high / 2, -wide / 2, 0, high / 2, wide / 2,
                               a2 + s1))
            bore(size, doc, d, 2, a2 - s, a2 + s1)
            seat(size, doc, da, 2, a2)
            check(size + " bolt holes", same(holes(doc, n, "Z"), [
                (-j / 2, 0), (j / 2, 0)]), holes(doc, n, "Z"))
done("27 bearing units")
