"""Every size of the carriage for the profiled linear guide rails."""
from family_checks_second import (bores, box, check, done, family, flats,
                                  make, near)

from inventcraft.core import kernel

# rail width, width, height, holes along and across, core of the thread,
# thread
TABLE = {"15 flanged": (15, 47, 24, 30, 38, 4.2, "M5"),
         "20 flanged": (20, 63, 30, 40, 53, 5, "M6"),
         "25 flanged": (23, 70, 36, 45, 57, 6.8, "M8"),
         "15 narrow": (15, 34, 24, 26, 26, 3.3, "M4"),
         "20 narrow": (20, 44, 30, 36, 32, 4.2, "M5"),
         "25 narrow": (23, 48, 36, 35, 35, 5, "M6"),
         "30 narrow": (28, 60, 42, 40, 40, 6.8, "M8")}
TALL = {"15": 16, "20": 20, "25": 24, "30": 28}

fam = family("linear-guide-carriage")
rails = family("linear-guide-rail")
check("all the carriages", fam.sizes() == list(TABLE), fam.sizes())
for size, (rail, wide, high, along, across, core, thread) in TABLE.items():
    doc = make(fam, size)
    shape = doc.shape
    got = box(shape)
    check(size + ": outer size", near(
        [got[1], got[4], got[5]], [-wide / 2, wide / 2, high], 1e-3), got)
    check(size + ": its middle at the origin, clear of the ground",
          near(got[0], -got[3], 1e-3) and got[2] > 3, got)
    holes = bores(shape, core)
    check(size + ": four holes where the standard screws go", near(
        sorted(h[1][:2] for h in holes),
        sorted((x * along / 2, y * across / 2) for x in (-1, 1)
               for y in (-1, 1)), 1e-3), holes)
    check(size + ": straight down from the top", all(
        near(abs(h[2][2]), 1) and near(h[4], high, 1e-3) for h in holes))
    check(size + ": the slot is 0.5 wider either side",
          rail / 2 + 0.5 in [round(y, 4) for y in flats(shape, 1)])
    check(size + ": its thread is written down",
          doc.properties.get("Thread") == thread, doc.properties)
    port = [p for p in doc.ports if p.name == "rail"]
    check(size + ": it sits on the rail's foot", len(port) == 1 and near(
        tuple(port[0].origin), (0, 0, 0)))
    # the tallest rail of the size runs through it and touches nothing
    number = size.split()[0]
    other = make(rails, number, {"length": 200, "height": TALL[number]}).shape
    other = kernel.translate(other, (-100, 0, 0))
    check(size + ": clear of its rail",
          near(kernel.common_volume(shape, other), 0, 1e-6))
    check(size + ": but round it, a rail 1 higher would touch",
          kernel.common_volume(shape, kernel.translate(other, (0, 0, 1))) > 0)
done()
