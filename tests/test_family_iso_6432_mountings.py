"""The flange, the foot and the nose nut of ISO 6432, every bore, and that
each goes on the nose of the cylinder of the same bore."""
from family_checks_second import (bores, box, check, done, family, flats,
                                  make, near)

# bore: BE, WF; W, FB, TF, UF, UR; XS, NH, TR, US, AO, AB; KW, KV
SIZES = {
    "8": (12, 16, 13, 4.5, 30, 45, 25, 24, 16, 25, 35, 6, 4.5, 7, 19),
    "10": (12, 16, 13, 4.5, 30, 53, 30, 24, 16, 25, 42, 6, 4.5, 7, 19),
    "12": (16, 22, 18, 5.5, 40, 55, 30, 32, 20, 32, 47, 7, 5.5, 8, 24),
    "16": (16, 22, 18, 5.5, 40, 55, 30, 32, 20, 32, 47, 7, 5.5, 8, 24),
    "20": (22, 24, 19, 6.6, 50, 70, 40, 36, 25, 40, 55, 8, 6.6, 11, 32),
    "25": (22, 28, 23, 6.6, 50, 70, 40, 40, 25, 40, 55, 8, 6.6, 11, 32)}
AU = {"8": 14, "10": 14, "12": 16, "16": 16, "20": 20, "25": 20}

cylinder = family("iso-6432-cylinder")
flange, foot, nut = [family("iso-6432-" + n)
                     for n in ("flange", "foot", "nose-nut")]
check("all the bores", flange.sizes() == foot.sizes() == nut.sizes()
      == list(SIZES))


def nose(said, shape, size, be, wf, thick):
    there = cylinder.row(size)
    own = [h for h in bores(shape, be) if near(h[1], (0, 0, 0))]
    check(said + "goes over the cylinder's nose", len(own) == 1 and near(
        (own[0][3], own[0][4]), (-thick, 0), 1e-3)
        and near((there["nose"], there["rod_out"]), (be, wf)), own)


for size, (be, wf, w, fb, tf, uf, ur, xs, nh, tr, us, ao, ab, kw,
           kv) in SIZES.items():
    shape, said = make(flange, size).shape, "flange %s: " % size
    thick = wf - w
    check(said + "outer sizes", near(box(shape), (
        -uf / 2, -ur / 2, -thick, uf / 2, ur / 2, 0), 1e-3), box(shape))
    nose(said, shape, size, be, wf, thick)
    out = [h for h in bores(shape, fb) if near(abs(h[2][2]), 1.0)]
    check(said + "two holes", near(sorted((h[1][0], h[1][1]) for h in out),
                                   [(-tf / 2, 0), (tf / 2, 0)], 1e-3), out)

    shape, said = make(foot, size).shape, "foot %s: " % size
    x0, y0, z0, x1, y1, z1 = box(shape)
    check(said + "outer sizes", near((x0, y0, z0, x1, z1), (
        -us / 2, -nh, -thick, us / 2, xs - wf + ao), 1e-3), box(shape))
    check(said + "the plate no further than allowed",
          xs - wf + thick <= AU[size])
    nose(said, shape, size, be, wf, thick)
    down = [h for h in bores(shape, ab) if near(abs(h[2][1]), 1.0)]
    check(said + "two holes in the foot", near(
        sorted((h[1][0], h[1][2]) for h in down),
        [(-tr / 2, xs - wf), (tr / 2, xs - wf)], 1e-3) and all(
        near((h[3], h[4]), (-nh, -nh + thick), 1e-3) for h in down), down)
    there = cylinder.row(size)
    check(said + "clear of the cylinder's head",
          nh - thick > there["head"] / 2, there["head"])

    shape, said = make(nut, size).shape, "nut %s: " % size
    x0, y0, z0, x1, y1, z1 = box(shape)
    check(said + "flats and height", near(
        (y0, y1, z0, z1, x1 - x0), (-kv / 2, kv / 2, -kw, 0,
                                    kv * 2 / 3 ** 0.5), 1e-3)
        and near(flats(shape, 1), [-kv / 2, kv / 2], 1e-3), box(shape))
    nose(said, shape, size, be, wf, kw)
done()
