"""Heat carried off by moving air, against answers known by hand."""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402,F401

os.environ.setdefault("INVENTCRAFT_SETTINGS_ORG", "IITEG-tests")

import numpy as np  # noqa: E402

from inventcraft.simulation import air_heat as ah  # noqa: E402
from inventcraft.simulation import airflow as air  # noqa: E402
from inventcraft.simulation import airflow_solver as fs  # noqa: E402
from inventcraft.simulation import study as st  # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + ("" if cond else "  " + ascii(extra)), flush=True)
    if not cond:
        FAILS.append(name)


if st.available():
    print("not here: " + st.available())
    sys.exit(0)

FLUX, GAP = 500.0, 10.0
WIDE = 2 * GAP / 1000


def slit(n, long, deep):
    """Air between two warm plates, ``n`` cubes apart."""
    h = GAP / n
    shape = (int(long / h) + 4, n + 6, deep)
    kind = np.full(shape, fs.WALL, "u1")
    kind[2:-2, 3:3 + n] = fs.FLUID
    kind[1, 3:3 + n], kind[-2, 3:3 + n] = fs.FAN, fs.VENT
    body = np.full(shape, -1)
    body[2:-2, 2], body[2:-2, 3 + n] = 0, 1
    return h, kind, body


def cooling(n, h, kind, body, u):
    """W/m2K near the far end, and all of the answer."""
    area = (kind == fs.FLUID).any(1).sum() * h * h * 1e-6
    r = ah.temperatures(kind == fs.FLUID, body, kind == fs.FAN,
                        kind == fs.VENT, u, h, [0.05, 0.05],
                        [FLUX * area] * 2, 20.0, 0.0)
    x = int(kind.shape[0] * 0.8)
    t, v = r["t"][x], u[x, 3:3 + n, :, 0]
    wall = t[2].mean() - FLUX * h / 2000 / 0.05
    r["in"] = 2 * FLUX * area
    return FLUX / (wall - (t[3:3 + n] * v).sum() / v.sum()), r


print("a slit, its flow known: Nu 8.235")
for n in (4, 12):
    h, kind, body = slit(n, 600.0, 3)
    y = (np.arange(n) + 0.5) / n
    u = np.zeros(kind.shape + (3,))
    u[1:-1, 3:3 + n, :, 0] = (y * (1 - y) / (y * (1 - y)).mean()
                              * 0.25)[None, :, None]
    got, r = cooling(n, h, kind, body, u)
    check("%d cubes across" % n, abs(got * WIDE / ah.AIR / 8.235 - 1) < 0.02,
          got * WIDE / ah.AIR)
    check("all the heat leaves with the air", abs(r["vented"] / r["in"] - 1)
          < 1e-3, (r["vented"], r["in"]))

print("the flow solved too")
n, speed = 12, 0.3
h, kind, body = slit(n, 200.0, 12)
vin = np.zeros(kind.shape + (3,), "f4")
vin[1, 3:3 + n, :, 0] = 0.06
scale = speed / 0.06
NU = 1.52e-5 / scale / (h / 1000)
try:
    going = fs.flow(kind, vin, NU)
except fs.NoCard:
    going = fs.flow(kind, vin, NU, slow=True)
start = np.zeros(kind.shape + (3,), "f4")
start[kind == fs.FLUID, 0] = 0.06
going.begin(start)
steps = int(kind.shape[0] / 0.06)
going.run((4 if going.name != "the processor" else 2) * steps)
going.run(steps, keep=True)
u = going.speed() * scale + vin * scale
got, r = cooling(n, h, kind, body, u)
check("as the book has it, within 5%", abs(got / (8.235 * ah.AIR / WIDE) - 1)
      < 0.05, got)
check("no air lost on the way", abs(r["vented"] / r["in"] - 1) < 1e-3,
      (r["vented"], r["in"]))
rise = r["in"] / (ah.HOLDS * speed * GAP / 1000 * 12 * h / 1000)
check("the air leaves as warm as it has to", abs(r["leaves"] / rise - 1)
      < 0.01, (r["leaves"], rise))

s = air.AirStudy(air="30")
s.add(air.Opening(air.WARM, flow="3"))
check("kept as it was", air.AirStudy.from_dict(s.to_dict()).to_dict()
      == s.to_dict() and s.openings[0].name == "Heat Source 1")

print("a warm part of an assembly, moved")
from inventcraft.core import kernel                                 # noqa: E402
from inventcraft.core.assembly import AssemblyDocument              # noqa: E402
from inventcraft.core.document import Document                      # noqa: E402
from inventcraft.core.features import PrimitiveFeature              # noqa: E402
doc, chip = Document(), PrimitiveFeature()
chip.kind, chip.a, chip.b, chip.c = "box", "30", "20", "4"
doc.add_feature(chip)
doc.rebuild()
path = os.path.join(tempfile.mkdtemp(), "Chip.icpart")
doc.save(path)
asm = AssemblyDocument()
held = [asm.place(path, "Chip %d" % (k + 1)) for k in range(2)]
held[1].placement.position = [0, 0, 400]
asm.rebuild()
study = air.AirStudy()
face = kernel.faces(held[1].shape)[0]
study.add(air.Opening(air.WARM, flow="3", targets=[
    st.capture(asm, face, held[1].id)]))
bodies = st.bodies_of(asm, study)
parts = air._warmth(asm, study, bodies, study.openings)
check("the one that was clicked", [p["power"] for p in parts] == [0, 3],
      parts)

print("%d FAILED: %s" % (len(FAILS), FAILS) if FAILS else "all passed")
sys.stdout.flush()
os._exit(1 if FAILS else 0)
