"""The hexagon socket screw plugs of DIN 908 and the coupling plugs of
ISO 6150, every size."""
from family_checks_second import (box, check, done, faces, family, flats,
                                  make, near, shafts)

# thread: its diameter, d2, c, i, s, t
SCREWS = {
    "G1/8": (9.728, 14, 3, 8, 5, 5), "G1/4": (13.157, 18, 3, 12, 6, 7),
    "G3/8": (16.662, 22, 3, 12, 8, 7.5),
    "G1/2": (20.955, 26, 4, 14, 10, 7.5),
    "G3/4": (26.441, 32, 4, 16, 12, 9), "G1": (33.249, 39, 5, 16, 17, 9),
    "G1 1/4": (41.91, 49, 5, 16, 22, 10.5),
    "G1 1/2": (47.803, 55, 5, 16, 24, 10.5),
    "M10x1": (10, 14, 3, 8, 5, 5), "M12x1.5": (12, 17, 3, 12, 6, 7),
    "M14x1.5": (14, 19, 3, 12, 6, 7), "M16x1.5": (16, 21, 3, 12, 8, 7.5),
    "M18x1.5": (18, 23, 4, 12, 8, 7.5), "M20x1.5": (20, 25, 4, 14, 10, 7.5),
    "M22x1.5": (22, 27, 4, 14, 10, 7.5), "M24x1.5": (24, 29, 4, 14, 12, 7.5),
    "M26x1.5": (26, 31, 4, 16, 12, 9), "M27x2": (27, 32, 4, 16, 12, 9),
    "M30x1.5": (30, 36, 4, 16, 17, 9), "M30x2": (30, 36, 4, 16, 17, 9),
    "M33x2": (33, 39, 5, 16, 17, 9), "M36x1.5": (36, 42, 5, 16, 19, 10.5),
    "M36x2": (36, 42, 5, 16, 19, 10.5), "M42x1.5": (42, 49, 5, 16, 22, 10.5),
    "M42x2": (42, 49, 5, 16, 22, 10.5), "M48x2": (48, 55, 5, 16, 24, 10.5)}
screw = family("din-908-screw-plug")
check("all the threads", screw.sizes() == list(SCREWS))
for size, (d, d2, c, i, s, t) in SCREWS.items():
    shape, said = make(screw, size).shape, "%s: " % size
    check(said + "outer sizes", near(box(shape), (
        -d2 / 2, -d2 / 2, -i, d2 / 2, d2 / 2, c), 1e-3), box(shape))
    turned = {round(h[0], 3): (h[3], h[4]) for h in shafts(shape)}
    check(said + "collar and thread", near(sorted(turned), [d, d2], 1e-3)
          and near(turned[round(d, 3)], (-i, 0), 1e-3), turned)
    check(said + "a socket as wide and as deep as the key",
          near(flats(shape, 1), [-s / 2, s / 2], 1e-3)
          and near(flats(shape, 2), sorted([-i, 0, c - t, c]), 1e-3),
          (flats(shape, 1), flats(shape, 2)))

# ISO 6150, series A: d1, d2, d3, l1, l2, l3, l4
A = {"6": (4.5, 6, 4.5, 16, 7, 3, .5), "10": (8, 10, 8, 20, 8.5, 5.5, 1),
     "13": (11, 13, 11, 21, 8.5, 5.5, 1),
     "15": (13, 15, 13, 24, 8.5, 5.5, 1),
     "18": (16, 18, 16, 27, 8.5, 5.5, 1)}
# series B: d1, d2, d3, d6, l1, l5, l6, l7
B = {"7": (4.55, 6.5, 4.45, 7, 20, 5, 8, 2.5),
     "12": (8.2, 11, 7.9, 11.9, 23.6, 5.4, 9.4, 2.8),
     "15": (11, 14.4, 11.6, 15.2, 26.1, 7.65, 12.3, 2.6),
     "17": (14.4, 16.8, 14.3, 16.8, 34.8, 9.55, 14.7, 2.8),
     "23": (20.55, 23, 20.45, 23, 35, 6.5, 10.7, 3)}
plug = family("iso-6150-coupling-plug")
check("both series", plug.sizes() == ["A " + n for n in A]
      + ["B " + n for n in B])
for size in plug.sizes():
    series, n = size.split()
    shape, said = make(plug, size).shape, "coupling plug %s: " % size
    if series == "A":
        d1, d2, d3, l1, l2, l3, l4 = A[n]
        up, down = (d2 - d1) / 2, (d2 - d3) / 2
        want = [(d1, l1 - (l2 - l4 - up), l1), (d2, l1 - l2, l1 - l2 + l4),
                (d3, l1 - l2 - l3 + down, l1 - l2 - down),
                (d2, 0, l1 - l2 - l3)]
    else:
        d1, d2, d3, d6, l1, l5, l6, l7 = B[n]
        want = [(d1, l1 - l5, l1),
                (d2, l1 - l6 + (d2 - d3) / 2, l1 - l5 - (d2 - d1) / 2),
                (d3, l1 - l6 - l7, l1 - l6),
                (d6, 0, l1 - l6 - l7 - (d6 - d3) / 2)]
    got = [(h[0], h[3], h[4]) for h in faces(shape, None, False)]
    check(said + "nose, land, groove and shank", all(any(
        near(w, g, 1e-3) for g in got) for w in want), (want, got))
    check(said + "a shoulder on the plane", 0 in [
        round(z, 6) for z in flats(shape, 2)] and near(
        box(shape)[5], l1, 1e-3), flats(shape, 2))
    row = plug.row(size)
    check(said + "wall left everywhere", row["bore"] < min(d1, d3) - 1)
done()
