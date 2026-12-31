"""Every parallel key of the library, built and measured on its solid."""
from family_checks_first import (check, close, done, ends, is_box, kernel,
                                 made, math, refused, rounds, shipped)

fam = shipped("parallel-key-iso-773")
check("17 sections, two forms", len(fam.rows) == 34, len(fam.rows))
for row in fam.rows:
    size, b, h = row["size"], row["b"], row["h"]
    # the keyway takes the key with a little play over it
    check(size + " fits its keyways",
          0 < row["t1"] + row["t2"] - h <= 0.4 + 1e-9)
    for length in (row["L_least"], row["L_most"]):
        doc = made(fam, size, {"L": length})
        is_box(size, doc, (-length / 2, -b / 2, 0, length / 2, b / 2, h))
        full, got = b * h * length, kernel.volume(doc.shape)
        turned = rounds(doc, False)
        if row["form"].startswith("A"):
            check(size + " round ends", len(turned) == 2 and all(
                close(c[0], b) and close(abs(c[1][0]), (length - b) / 2)
                and [p[2] for p in ends(c)] == [0, h] for c in turned), turned)
            full -= (4 - math.pi) * b * b / 4 * h
        else:
            check(size + " square ends", not turned, turned)
        check(size + " volume", close(got, full, full * 1e-6), (got, full))
check("too long is refused",
      refused(lambda: made(fam, "A 8x7", {"L": 91})))
done("%d keys" % len(fam.rows))
