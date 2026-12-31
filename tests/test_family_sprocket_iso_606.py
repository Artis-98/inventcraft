"""Every sprocket of the library, built and measured on its solid."""
# shards: 4
import os

from family_checks_first import (box, check, close, done, ends, holes, made,
                                 math, refused, rounds, shipped)

fam = shipped("sprocket-iso-606")
check("6 chains, 21 numbers of teeth", len(fam.rows) == 126, len(fam.rows))
# run in parts by run.py, each its own share of the wheels
part, parts = map(int, os.environ.get("INVENTCRAFT_SHARD", "0/1").split("/"))
for row in fam.rows[part::parts]:
    size, z, p, d1 = row["size"], int(row["teeth"]), row["p"], row["d1"]
    # the pitch circle from the chain alone: z chords of a pitch each
    pitch = p / math.sin(math.pi / z)
    for bore in (row["bore_least"], row["bore_most"]):
        doc = made(fam, size, {"bore": bore})
        x0, y0, z0, x1, y1, z1 = box(doc)
        wide = (0.93 if p <= 12.7 else 0.95) * row["b1"]
        check(size + " tooth width", close(z0, 0, 1e-3)
              and close(z1, wide, 1e-3), (z0, z1))
        check(size + " bore", holes(doc, bore, "Z") == [(0.0, 0.0)])
        seats = [c for c in rounds(doc, True)
                 if close(c[0], 1.01 * d1) and abs(c[2][2]) > 0.999]
        at = [math.hypot(c[1][0], c[1][1]) for c in seats]
        turned = sorted(math.degrees(math.atan2(c[1][1], c[1][0])) % 360
                        for c in seats)
        check(size + " a roller seat for each tooth", len(seats) == z,
              len(seats))
        check(size + " rollers on the pitch circle",
              all(close(v, pitch / 2, 1e-3) for v in at), at[:2])
        check(size + " a chain pitch apart", all(
            close((b - a) % 360, 360.0 / z, 1e-3)
            for a, b in zip(turned, turned[1:] + turned[:1])))
        # the tips: what is left of the wheel's outside
        tips = [c for c in rounds(doc, False)
                if math.hypot(*c[1][:2]) < 1e-6 and c[0] > pitch]
        check(size + " a tip on each tooth", len(tips) == z, len(tips))
        least = pitch + p * (1 - 1.6 / z) - d1
        most = pitch + 1.25 * p - d1
        check(size + " tip diameter between the limits", tips and all(
            least <= c[0] <= most for c in tips), (least, most))
        check(size + " relief on the tips", all(
            close(ends(c)[0][2], 0.13 * p, 1e-3)
            and close(ends(c)[1][2], wide - 0.13 * p, 1e-3) for c in tips))
        check(size + " outside", max(-x0, -y0, x1, y1) <= most / 2 + 1e-6)
check("a bore past the rim is refused",
      refused(lambda: made(fam, "05B x 11", {"bore": 25})))
done("%d sprockets" % len(fam.rows))
