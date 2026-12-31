"""Every IEC motor of the library, built and measured on its solid."""
from family_checks_first import (box, check, close, done, ends, holes, made,
                                 refused, rounds, same, shipped)

fam = shipped("motor-iec-60072")
check("12 frames, 9 with four mountings, 2 with three and 56 with two",
      len(fam.rows) == 44, len(fam.rows))
for row in fam.rows:
    size = row["size"]
    h, d, e = row["H"], row["D"], row["E"]
    for length in (row["L_least"], row["L_most"]):
        doc = made(fam, size, {"L": length})
        x0, y0, z0, x1, y1, z1 = box(doc)
        check(size + " from the back to the shaft's end",
              close(x1, e, 1e-3) and close(x0, -length, 1e-3), (x0, x1))
        # what is turned about the shaft: (diameter, from, to)
        turned = [(c[0], ends(c)[0][0], ends(c)[1][0])
                  for c in rounds(doc, False) if abs(abs(c[2][0]) - 1) < 1e-9]
        check(size + " all about the shaft, at the frame's height", all(
            close(c[1][1], 0) and close(c[1][2], h) for c in rounds(doc)
            if abs(abs(c[2][0]) - 1) < 1e-9
            and not close(c[0], row["S"])))
        shaft = [c for c in turned if close(c[0], d)]
        check(size + " shaft", len(shaft) == 1 and close(shaft[0][2], e)
              and shaft[0][1] == (row["T"] if row["flange"] else 0), shaft)
        wide = max(row["front"], row["body"]) / 2
        feet = "foot" in row["mounting"]
        if feet:
            a, b, c = row["A"] / 2, row["B"], row["C"]
            got = holes(doc, row["K"], "Z")
            check(size + " foot holes", same(
                got, [(x, y) for x in (-c, -c - b) for y in (-a, a)]), got)
            low = min(p[2] for f in rounds(doc, True)
                      if close(f[0], row["K"]) for p in ends(f))
            check(size + " stands on the floor", low == 0, low)
        check(size + " top and bottom", close(z1, h + wide, 1e-3) and close(
            z0, min(h - wide, 0 if feet else h), 1e-3), (z0, z1))
        spigot = [c for c in turned if c[0] > d + 1e-6 and c[1] == 0]
        if row["mounting"] == "B3 foot":
            check(size + " no spigot", not spigot, spigot)
        else:
            m = row["M"] / 2 ** 1.5
            got = holes(doc, row["S"], "X")
            check(size + " flange holes", same(
                got, [(y, h + z) for y in (-m, m) for z in (-m, m)]), got)
            check(size + " spigot", len(spigot) == 1
                  and close(spigot[0][0], row["N"])
                  and close(spigot[0][2], row["T"]), spigot)
            check(size + " flange", [c for c in turned if close(
                c[0], row["front"]) and close(c[2], 0.0)
                and close(c[1], -row["thick"])], turned)
check("a body shorter than the least is refused",
      refused(lambda: made(fam, "80 B3", {"L": 100})))
done("%d motors" % len(fam.rows))
