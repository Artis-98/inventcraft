"""Every trapezoidal screw of the library, built and measured."""
from family_checks_first import (box, check, close, done, ends, is_box, made,
                                 refused, rounds, shipped)

# typed again from ISO 2904 table 2, to find a slip in the rule of the core
CORES = {(14, 3): 10.5, (16, 4): 11.5, (20, 4): 15.5, (22, 8): 13,
         (24, 5): 18.5, (28, 8): 19, (30, 6): 23, (32, 10): 21, (36, 3): 32.5,
         (38, 7): 30, (40, 7): 32, (44, 12): 31, (50, 8): 41, (60, 9): 50,
         (60, 14): 44}

fam = shipped("trapezoidal-screw-iso-2904")
check("22 diameters", len(fam.rows) == 62, len(fam.rows))
for row in fam.rows:
    size, d, core = row["size"], row["d"], row["core"]
    if (d, row["pitch"]) in CORES:
        check(size + " core", core == CORES.pop((d, row["pitch"])), core)
    for length in (row["L_least"], row["L_most"]):
        doc = made(fam, size, {"L": length})
        is_box(size, doc, (-d / 2, -d / 2, 0, d / 2, d / 2, length))
        bar = rounds(doc)
        cut = (d - core) / 2
        check(size + " outside", len(bar) == 1 and close(bar[0][0], d)
              and ends(bar[0]) == [(0, 0, cut), (0, 0, length - cut)], bar)
        check(size + " lead", str(doc.properties.get("Lead"))
              in ("%g" % row["pitch"], str(row["pitch"])),
              doc.properties.get("Lead"))
check("every core typed again was looked at", not CORES, CORES)
check("too long is refused",
      refused(lambda: made(fam, "Tr20x4", {"L": 3001})))
done("%d screws" % len(fam.rows))
