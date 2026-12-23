"""Vibration and buckling against answers known by hand."""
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
from inventcraft.core.document import Document  # noqa: E402
from inventcraft.core.features import PrimitiveFeature  # noqa: E402
from inventcraft.simulation import study as st  # noqa: E402

FAILS = []
POOL = ThreadPoolExecutor(3)
STEEL = next(n for n, m in materials.library().materials.items()
             if abs(m.youngs_modulus - 210.0) < 1e-6 and m.yield_strength > 0)
E = 210000.0
RHO = materials.library().materials[STEEL].density * 1e-9


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + ("" if cond else "  " + ascii(extra)), flush=True)
    if not cond:
        FAILS.append(name)


def bar(length, wide, thick):
    d = Document()
    f = PrimitiveFeature()
    f.kind, f.a, f.b, f.c = "box", str(length), str(wide), str(thick)
    d.add_feature(f)
    d.material = STEEL
    d.rebuild()
    return d


def end(d, x):
    return next(f for f in kernel.faces(d.shape) if abs(
        kernel.bounding_box(f)[0] - x) < 1e-3 and abs(
        kernel.bounding_box(f)[3] - x) < 1e-3)


def study(d, kind, held=True, push=None, **more):
    s = st.Study(kind=kind, **more)
    if held:
        s.add(st.Item(st.FIXED, targets=[st.capture(d, end(d, 0.0))]))
    if push:
        s.add(st.Item(st.FORCE, value=str(push), direction=(-1, 0, 0),
                      targets=[st.capture(d, end(d, 200.0))]))
    return s


def euler(n2, inertia, area, length):
    """The frequency of a slender beam: n2 is (beta L) squared."""
    return n2 / (2 * math.pi) * math.sqrt(
        E * inertia / (RHO * area)) / length ** 2


def off(got, want):
    return abs(got / want - 1)


def begin(d, s):
    """Prepared here, solved on a thread: the cases run side by side."""
    folder = tempfile.mkdtemp(prefix="ic_modes_")
    job = st.prepare(d, s, folder)
    return POOL.submit(st.solve, job, s)


def lines_of(r):
    return "\n".join(r.lines())


if st.available():
    print("not here: " + st.available())
    sys.exit(0)

L, B, H = 200.0, 20.0, 5.0
flat, tall = B * H ** 3 / 12, H * B ** 3 / 12
d = bar(L, B, H)
os.environ["INVENTCRAFT_DIRECT"] = "1000"
again = begin(d, study(d, st.VIBRATION, modes=2))
loose = begin(d, study(d, st.VIBRATION, held=False, modes=2))
again, loose = again.result(), loose.result()
del os.environ["INVENTCRAFT_DIRECT"]
held = begin(d, study(d, st.VIBRATION, speed="6200"))
free = begin(d, study(d, st.VIBRATION, held=False))
fine = begin(d, study(d, st.VIBRATION, held=False, fineness=2.0))
columns = [(name, begin(d, study(d, st.BUCKLING, push=100, modes=3, **more)))
           for name, more in (("small", {}), ("big", {"fineness": 2.0}))]
pull = study(d, st.BUCKLING, push=100, modes=2)
pull.items[1].flip = True
pulled = begin(d, pull)

print("a beam held at one end")
r = held.result()
hz = r.summary["values"]
print("  " + lines_of(r).replace("\n", "\n  "))
for at, name, want in ((0, "the first", euler(3.5160, flat, B * H, L)),
                       (1, "sideways", euler(3.5160, tall, B * H, L)),
                       (2, "the second", euler(22.034, flat, B * H, L))):
    check("%s, within 2%%" % name, off(hz[at], want) < 0.02,
          (hz[at], want))
check("the first is shaken along Z, by 61% of the weight",
      abs(r.summary["share"][0][2] - 0.613) < 0.01, r.summary["share"][0])
check("a motor at 6200 rpm is told to be too near",
      "it will shake" in lines_of(r) and "shape 1" in lines_of(r))
check("shapes as big as one", all(abs(np.linalg.norm(
    s, axis=1).max() - 1) < 1e-4 for s in r.shapes))
r.pick = 1
check("coloured by any of them", st.bands(r, "displacement", 5.0).high
      > 0.99)

print("the same one free in the air")
r = free.result()
want = euler(22.373, flat, B * H, L)
check("its first, within 2%, and six ways it is free",
      off(r.summary["values"][0], want) < 0.02 and r.summary["loose"] == 6,
      (r.summary["values"], want))
fine = fine.result()
check("the same from the solver for big meshes",
      fine.summary["nodes"] > 3200 and off(
          fine.summary["values"][0], want) < 0.02
      and off(fine.summary["values"][3], r.summary["values"][3]) < 0.02,
      (fine.summary["nodes"], fine.summary["values"], r.summary["values"]))

check("free ones too", off(loose.summary["values"][0],
                           r.summary["values"][0]) < 1e-3,
      (loose.summary["values"], r.summary["values"]))
check("and by the way the biggest are solved", off(
    again.summary["values"][0], hz[0]) < 1e-3, (again.summary["values"], hz))

print("a column")
want = math.pi ** 2 * E * flat / (4 * L * L)
for name, r in columns:
    r = r.result()
    got = r.summary["values"][0] * 100
    check("Euler's load, within 1%%, on a %s mesh" % name,
          off(got, want) < 0.01, (got, want, r.summary["nodes"]))
    check("the next is sideways or nine times", off(
        r.summary["values"][1] * 100, 9 * want) < 0.03, (
            r.summary["values"], want))
print("  " + lines_of(r).replace("\n", "\n  "))


def refused(s):
    try:
        s.result() if hasattr(s, "result") else st.run(d, s)
    except st.StudyError as exc:
        return str(exc)
    return ""


got = refused(pulled)
check("a pull does not buckle, or only far off", "pull" in got, got)
check("a column with nothing on it", "nothing pushes" in refused(
    study(d, st.BUCKLING)))
s = study(d, st.VIBRATION, speed="700", modes=4)
check("kept as it was", st.Study.from_dict(s.to_dict()).to_dict()
      == s.to_dict() and "kind" not in st.Study().to_dict())

print("%d FAILED: %s" % (len(FAILS), FAILS) if FAILS else "all passed")
sys.stdout.flush()
os._exit(1 if FAILS else 0)
