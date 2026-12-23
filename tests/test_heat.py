"""Heat in solid parts against answers known by hand."""
import math
import os
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402,F401

os.environ.setdefault("INVENTCRAFT_SETTINGS_ORG", "IITEG-tests")

import numpy as np  # noqa: E402

from inventcraft.core import kernel, materials  # noqa: E402
from inventcraft.core.assembly import AssemblyDocument  # noqa: E402
from inventcraft.core.constraints3d import Placement  # noqa: E402
from inventcraft.core.document import Document  # noqa: E402
from inventcraft.core.features import PrimitiveFeature  # noqa: E402
from inventcraft.simulation import study as st  # noqa: E402

FAILS = []
POOL = ThreadPoolExecutor(3)
WORK = tempfile.mkdtemp(prefix="ic_heat_")
STEEL = "Steel, Mild"
K = materials.library().materials[STEEL].conductivity


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + ("" if cond else "  " + ascii(extra)), flush=True)
    if not cond:
        FAILS.append(name)


def bar(size, material=STEEL, at=(0, 0, 0)):
    d = Document()
    f = PrimitiveFeature()
    f.kind = "box"
    f.a, f.b, f.c = [str(v) for v in size]
    f.origin = tuple(str(v) for v in at)
    d.add_feature(f)
    d.material = material
    d.rebuild()
    return d


def end(shape, axis, at):
    return next(f for f in kernel.faces(shape) if abs(
        kernel.bounding_box(f)[axis] - at) < 1e-3 and abs(
        kernel.bounding_box(f)[axis + 3] - at) < 1e-3)


def study(still=0.0, **more):
    return st.Study(kind=st.HEAT, still=still, **more)


def on(d, s, kind, face, value, occurrence=0, **more):
    s.add(st.Item(kind, value=str(value), targets=[
        st.capture(d, face, occurrence) if occurrence
        else st.capture(d, face)], **more))
    return s


def begin(d, s):
    folder = tempfile.mkdtemp(prefix="ic_heat_")
    return POOL.submit(st.solve, st.prepare(d, s, folder), s)


def at_x(r, x):
    return float(r.t[np.abs(r.x[:, 0] - x) < 1e-3].mean())


if st.available():
    print("not here: " + st.available())
    sys.exit(0)

L, B, H = 100.0, 10.0, 10.0
d = bar((L, B, H))
a, b = end(d.shape, 0, 0.0), end(d.shape, 0, L)

# through a wall: 20 W along a rod, kept at 20 degrees at the far end
s = on(d, study(), st.TEMPERATURE, a, 20)
through = begin(d, on(d, s, st.HEATING, b, 20))
# a cooling fin: warm at its root, the air at its sides, none at the tip's
s = on(d, study(25.0, air="20"), st.TEMPERATURE, a, 100)
s = on(d, s, st.COOLING, b, 25)
fin = begin(d, s)
# warm all through, cooled by the air alone
s = on(d, study(10.0, air="22"), st.HEATING, b, 5, whole=True)
alone = begin(d, s)
# the same on many elements, the way the biggest are solved
os.environ["INVENTCRAFT_DIRECT"] = "1000"
s = on(d, study(25.0, air="20", fineness=3.0), st.TEMPERATURE, a, 100)
s = on(d, s, st.COOLING, b, 25)
fine = begin(d, s)
fine.result()
del os.environ["INVENTCRAFT_DIRECT"]

print("20 W along a rod")
r = through.result()
want = 20 + 20 * (L / 1000) / (K * B * H * 1e-6)
check("the warm end, as by hand", abs(at_x(r, L) - want) < 0.01 * want,
      (at_x(r, L), want))
check("a straight slope", abs(at_x(r, 0) - 20) < 1e-6 and abs(
    r.t.max() - want) < 0.5, (r.t.min(), r.t.max()))
check("what goes in comes out", abs(r.summary["out"][0]["watts"] - 20)
      < 0.01, r.summary["out"])
check("so much through each square metre", abs(np.median(r.values("flow"))
      - 20 / (B * H * 1e-6) / 1000) < 2, np.median(r.values("flow")))

print("a fin")
h = 25.0
m = math.sqrt(h * 2 * (B + H) / 1000 / (K * B * H * 1e-6))
end_ = h / (m * K)
mL = m * L / 1000


def by_hand(x):
    left = mL - m * x / 1000
    return 20 + 80 * (math.cosh(left) + end_ * math.sinh(left)) / (
        math.cosh(mL) + end_ * math.sinh(mL))


r = fin.result()
check("its tip, as by hand", abs(at_x(r, L) - by_hand(L)) < 0.3,
      (at_x(r, L), by_hand(L)))
gives = math.sqrt(h * 2 * (B + H) / 1000 * K * B * H * 1e-6) * 80 * (
    math.sinh(mL) + end_ * math.cosh(mL)) / (
    math.cosh(mL) + end_ * math.sinh(mL))
out = {o["name"]: o["watts"] for o in r.summary["out"]}
check("and what it sheds", abs(-out["Temperature 1"] - gives) < 0.02 * gives
      and abs(sum(out.values())) < 1e-3, (out, gives))
big = fine.result()
check("the same from the solver for big meshes",
      big.summary["nodes"] > 8000 and abs(at_x(big, L) - by_hand(L)) < 0.3,
      (big.summary["nodes"], at_x(big, L)))

print("5 W all through, still air")
r = alone.result()
area = (2 * (L * B + L * H)) * 1e-6 + 2 * B * H * 1e-6
want = 22 + 5 / (10 * area)
check("every face sheds, that one too", abs(r.t.mean() - want) < 0.01 * want,
      (r.t.mean(), want))
print("  " + "\n  ".join(r.lines()))

print("a chip on a printed plate")
bar((60, 60, 3), "PLA").save(os.path.join(WORK, "Plate.icpart"))
bar((10, 10, 2), "Copper").save(os.path.join(WORK, "Chip.icpart"))
whole = AssemblyDocument()
plate = whole.place(os.path.join(WORK, "Plate.icpart"))
chip = whole.place(os.path.join(WORK, "Chip.icpart"))
chip.placement = Placement([25.0, 25.0, 3.0], [0.0, 0.0, 0.0])
whole.rebuild()
top = max(kernel.faces(chip.shape),
          key=lambda f: kernel.shape_centre(f)[2])
r = begin(whole, on(whole, study(10.0), st.HEATING, top, 1.5, chip.id,
                    whole=True)).result()
print("  " + "\n  ".join(r.lines()))
names = {b["name"].split(":")[0]: b for b in r.summary["bodies"]}
check("the chip is warmest, and even", names["Chip"]["high"]
      == r.summary["high"] and names["Chip"]["high"] - names["Chip"]["low"]
      < 1, names)
check("the plate is told to soften", "TOO HOT, it softens at 55"
      in "\n".join(r.lines()))
check("1.5 W in, 1.5 W to the air", abs(r.summary["out"][0]["watts"] - 1.5)
      < 0.01, r.summary["out"])


def refused(make):
    try:
        begin(d, make()).result()
    except st.StudyError as exc:
        return str(exc)
    return ""


print("said in words")
check("nothing on it", "nothing warms" in refused(study))
check("nowhere for it to go", "nothing takes the heat out" in refused(
    lambda: on(d, study(), st.HEATING, b, 5)))
check("only cooled", "nothing warms it" in refused(
    lambda: on(d, study(), st.COOLING, b, 5)))
s = on(d, study(8.0, air="30"), st.COOLING, b, 40, air="15")
s.items[0].whole = True
check("kept as it was", st.Study.from_dict(s.to_dict()).to_dict()
      == s.to_dict())
s = on(d, study(), st.HEATING, b, 5)
s.kind = st.STRESS
check("a stress study leaves the heat out", "support" in refused(lambda: s))

print("%d FAILED: %s" % (len(FAILS), FAILS) if FAILS else "all passed")
sys.stdout.flush()
os._exit(1 if FAILS else 0)
