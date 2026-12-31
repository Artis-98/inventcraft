"""Every size of the ball screw shaft."""
from family_checks_first import (check, close, done, families, is_box,
                                 kernel, made, math, refused, rounds, shipped)

# nominal diameter: leads
TABLE = {6: "1 2 2.5", 8: "1 2 2.5 3", 10: "1 2 2.5 3 4 5 6",
         12: "2 2.5 3 4 5 6 8 10 12", 16: "2 2.5 3 4 5 6 8 10 12 16",
         20: "3 4 5 6 8 10 12 16 20", 25: "4 5 6 8 10 12 16 20 25",
         32: "4 5 6 8 10 12 16 20 25 32", 40: "5 6 8 10 12 16 20 25 32 40",
         50: "5 6 8 10 12 16 20 25 32 40", 63: "5 6 8 10 12 16 20 25 32 40",
         80: "6 8 10 12 16 20 25 32 40", 100: "10 12 16 20 25 32 40",
         125: "10 12 16 20 25 32 40", 160: "12 16 20 25 32 40"}
WANT = [(d, lead) for d, leads in TABLE.items() for lead in leads.split()]

fam = shipped("ball-screw-iso-3408")
check("all the diameters and leads",
      fam.sizes() == ["%dx%s" % row for row in WANT], fam.sizes())
for d, lead in WANT:
    size = "%dx%s" % (d, lead)
    doc = made(fam, size)
    is_box(size, doc, (-d / 2, -d / 2, 0, d / 2, d / 2, 4 * d))
    check(size + " its lead is written down",
          doc.properties.get("Lead") == lead, doc.properties)
    check(size + " one round bar", [close(r[0], d) for r in rounds(doc)]
          == [True])
    check(size + " its volume", close(kernel.volume(doc.shape),
                                      math.pi * d ** 3, 0.01 * d))
is_box("16x5, 1234 long", made(fam, "16x5", {"L": 1234}),
       (-8, -8, 0, 8, 8, 1234))
check("too long is refused",
      refused(lambda: families.make(fam, "16x5", {"L": 6001})))
done("%d ball screws" % len(WANT))
