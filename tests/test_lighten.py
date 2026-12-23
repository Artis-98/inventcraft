"""Shape optimisation: its gradient, what it keeps, and that it beats a plain
thinner block."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402,F401

os.environ.setdefault("INVENTCRAFT_SETTINGS_ORG", "IITEG-tests")

from inventcraft.core import kernel, materials  # noqa: E402
from inventcraft.core.document import Document  # noqa: E402
from inventcraft.core.features import CUT, PrimitiveFeature  # noqa: E402
from inventcraft.simulation import study as st  # noqa: E402

FAILS = []
STEEL = next(n for n, m in materials.library().materials.items()
             if abs(m.youngs_modulus - 210.0) < 1e-6 and m.yield_strength > 0)


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + ("" if cond else "  " + ascii(extra)), flush=True)
    if not cond:
        FAILS.append(name)


def near(a, b, part=0.02):
    return abs(a - b) <= part * abs(b)


def model(*steps):
    d = Document()
    for kind, size, at, cut in steps:
        f = PrimitiveFeature()
        f.kind = kind
        f.a, f.b, f.c = [str(v) for v in tuple(size) + (0,)][:3]
        f.origin = [str(v) for v in at]
        if cut:
            f.operation = CUT
        d.add_feature(f)
    d.material = STEEL
    d.rebuild()
    return d


def face(doc, axis, where):
    """Every flat face square to an axis at a place along it."""
    out = []
    for f in kernel.faces(doc.shape):
        b = kernel.bounding_box(f)
        if abs(b[axis] - where) < 0.01 and abs(b[axis + 3] - where) < 0.01:
            out.append(st.capture(doc, f))
    return out


if st.available():
    print("not here: " + st.available())
    sys.exit(0)

import json  # noqa: E402
import tempfile  # noqa: E402

import numpy as np  # noqa: E402

from inventcraft.core import meshimport  # noqa: E402
from inventcraft.simulation import lighten as li  # noqa: E402
from inventcraft.simulation import solver as fe  # noqa: E402

beam = model(("box", (200, 20, 100), (0, 0, 0), False),
             ("box", (20, 40, 20), (190, -10, 40), True))


def study(**more):
    s = st.Study(kind=st.SHAPE, fineness=0.3, **more)
    s.add(st.Item(kind=st.FIXED, targets=face(beam, 0, 0.0)))
    s.add(st.Item(kind=st.FORCE, value="1000", direction=(0, 0, -1),
                  targets=face(beam, 0, 190.0)))
    return s


print("the way down is the right one")
folder = tempfile.mkdtemp()
st.prepare(beam, study(), folder)
with open(os.path.join(folder, "job.json"), encoding="utf-8") as fh:
    job = json.load(fh)
job["size"] *= 1.5
m = fe.make_mesh(folder, job)
fe._outward(m)
block = li.Block(m, job)
rng = np.random.default_rng(0)
x = rng.uniform(0.3, 1, len(block.tets))
step = 1e-4 * rng.standard_normal(len(x))


def give(x):
    block.u = None
    return float(block.f @ block.solve(li.WEAK + (1 - li.WEAK) * x ** 3,
                                       1e-10))


u = block.solve(li.WEAK + (1 - li.WEAK) * x ** 3, 1e-10)
slope = -3 * (1 - li.WEAK) * x ** 2 * block.work(u)
check("as small steps say", near(float(slope @ step),
                                 (give(x + step) - give(x - step)) / 2, 1e-3))
check("no load lost on its way to the corners", near(
    block.f.reshape(-1, 3).sum(0)[2], -1000, 1e-9))

print("a bracket's block")
r = st.run(beam, study())
s = r.summary
check("two fifths are left", near(s["kept"], 0.40, 0.03), s["kept"])
check("stiffer than a block two fifths as thick", s["stiff"] > 1.1 * 0.4,
      s["stiff"])
check("in one piece", s["pieces"] == 1, s["pieces"])
edges = np.sort(r.tris[:, [0, 1, 1, 2, 2, 0]].reshape(-1, 2), 1)
check("closed all round", (np.unique(edges, axis=0, return_counts=True)[1]
                           == 2).all())
low, high = r.x.min(0), r.x.max(0)
check("nowhere outside the block", (low > -0.01).all()
      and (high < np.array([200, 20, 100]) + 0.01).all(), (low, high))
check("reaching from the wall to the load", low[0] < 0.01
      and high[0] > 189.9, (low, high))
check("alike above and below", abs(r.x[:, 2].mean() - 50) < 3,
      r.x[:, 2].mean())
path = os.path.join(folder, "left.stl")
r.save(path)
back = meshimport.read(path) if hasattr(meshimport, "read") else None
check("saved as an STL", os.path.getsize(path) == 84 + 50 * len(r.tris))

print("said and kept")
s = study(keep=30.0, thin="8")
check("kept as it was", st.Study.from_dict(s.to_dict()).to_dict()
      == s.to_dict())
s = study(keep=5.0)
s.items[1].targets = face(beam, 1, 0.0)
try:
    st.run(beam, s)
    said = ""
except st.StudyError as exc:
    said = str(exc)
check("more is held than may be kept", "keep more" in said, said)

print("%d FAILED: %s" % (len(FAILS), FAILS) if FAILS else "all passed")
sys.stdout.flush()
os._exit(1 if FAILS else 0)
