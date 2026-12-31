"""Every large linear ball bearing of the library, built and measured."""
from family_checks_first import (check, done, holes, is_box, made, rounds,
                                 shipped)

fam = shipped("linear-ball-bearing")
check("11 sizes", len(fam.rows) == 11, len(fam.rows))
for row in fam.rows:
    size, d, r, length = row["size"], row["d"], row["D"] / 2, row["L"]
    doc = made(fam, size)
    is_box(size, doc, (-r, -r, 0, r, r, length))
    check(size + " bore", holes(doc, d, "Z") == [(0.0, 0.0)])
    check(size + " nothing else round", len(rounds(doc)) == 2)
done("%d bearings" % len(fam.rows))
