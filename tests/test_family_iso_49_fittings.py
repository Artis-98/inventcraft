"""The threaded pipe fittings of ISO 49, every size: centre to end, how far
the pipe goes in, and that the way through is open."""
from family_checks_second import (bores, box, check, done, faces, family,
                                  make, near, shafts)

# R: a, b, z of ISO 49 Table 6, and the thread's largest diameter
SIZES = {"1/8": (19, 25, 12, 9.728), "1/4": (21, 28, 11, 13.157),
         "3/8": (25, 32, 15, 16.662), "1/2": (28, 37, 15, 20.955),
         "3/4": (33, 43, 18, 26.441), "1": (38, 52, 21, 33.249),
         "1 1/4": (45, 60, 26, 41.91), "1 1/2": (50, 65, 31, 47.803),
         "2": (58, 74, 34, 59.614), "2 1/2": (69, 88, 42, 75.184),
         "3": (78, 98, 48, 87.884), "4": (96, 118, 60, 113.03),
         "5": (115, None, 75, 138.43), "6": (131, None, 91, 163.83)}
KINDS = {"iso-49-elbow": "+x +z", "iso-49-elbow-male": "+x +m",
         "iso-49-tee": "+x -x +z", "iso-49-cross": "+x -x +z -z"}

for family_id, ways in KINDS.items():
    fam = family(family_id)
    want = [s for s in SIZES if family_id in ("iso-49-elbow", "iso-49-tee")
            or SIZES[s][1] and (s != "1/8" or "male" in family_id)]
    check(family_id + ": all the sizes", fam.sizes() == want, fam.sizes())
    for size in want:
        a, b, z, major = SIZES[size]
        shape, said = make(fam, size).shape, "%s %s: " % (family_id, size)
        row = fam.row(size)
        rim = row["major"] / 2 + row["wall"] + row["band"]
        x0, y0, z0, x1, y1, z1 = box(shape)
        check(said + "centre to end", near(x1, a, 1e-3)
              and near(z1, b if "+m" in ways else a, 1e-3)
              and near(x0, -a if "-x" in ways else -rim, 1.01 * row["band"])
              and near(z0, -a if "-z" in ways else -rim,
                       1.01 * row["band"])
              and near((y0, y1), (-rim, rim), 1e-3), box(shape))
        got = sorted((h[2][0] > 0.5, round(h[3], 3), round(h[4], 3))
                     for h in faces(shape, row["core"]))
        check(said + "the pipe goes in as far as z", near(got, sorted(
            ("x" in w, z if w[0] == "+" else -a, a if w[0] == "+" else -z)
            for w in ways.split() if "m" not in w), 1e-3), got)
        through = [h for h in bores(shape, row["bore"])]
        check(said + "open right through", len(through) == 2, through)
        check(said + "wall left round the thread", row["core"] < major
              and near(row["major"], major))
        if "+m" in ways:
            pipe = shafts(shape, major)
            check(said + "the male end", len(pipe) == 1 and near(
                pipe[0][4], b, 1e-3) and near(
                pipe[0][4] - pipe[0][3], a - z, 1e-3), pipe)
done()
