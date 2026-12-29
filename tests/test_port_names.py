"""A hole says its size and its number in words, and keeps the name its
connections are stored by, so old assemblies find their holes and 0.6.9
finds those of a new one."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import harness  # noqa: E402,F401

from inventcraft.core import kernel, ports  # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + ascii(extra)) if extra != "" and not cond else ""),
          flush=True)
    if not cond:
        FAILS.append(name)


plate = kernel.box(100, 40, 5)
for x in (20, 50, 80):
    plate = kernel.boolean(plate, kernel.cylinder(4.6, 5, (x, 20, 0),
                                                  (0, 0, 1)), "cut")
plate = kernel.boolean(plate, kernel.cylinder(5, 10, (50, 5, 5), (0, 0, 1)),
                       "join")
found = ports.found(plate)
names = [p.name for p in found]
check("stored as they always were",
      {"Bore 9.2.1", "Bore 9.2.6", "Shaft 10.1"} <= set(names), names)
check("found by that name", ports.find(found, "Bore 9.2.6") is not None)
said = {p.name: p.describe() for p in found}
check("read as the size and the number",
      said["Bore 9.2.6"] == "Bore 9.2 mm, no. 6", said)
check("a whole size too", said["Shaft 10.1"] == "Shaft 10 mm, no. 1", said)
own = ports.Port("Inlet", ports.BORE, (0, 0, 0), (0, 0, 1), 9.2)
check("a name somebody gave is not touched",
      own.describe() == "Inlet (bore 9.2 mm)", own.describe())
own = ports.Port("Bore 9.2", ports.BORE, (0, 0, 0), (0, 0, 1), 9.2)
check("nor one that only looks like it", own.said() == "Bore 9.2", own.said())
sys.exit(1 if FAILS else 0)
