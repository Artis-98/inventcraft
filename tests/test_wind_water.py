"""Wind and water as loads, against what is worked out by hand."""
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


def pushed(doc, load, floor=0.0, fineness=1.0):
    s = st.Study(fineness=fineness)
    s.add(st.Item(kind=st.FIXED, targets=face(doc, 2, floor)))
    s.add(load)
    r = st.run(doc, s)
    return r.summary["applied"], r


if st.available():
    print("not here: " + st.available())
    sys.exit(0)

Q = 0.5 * 1.25 * 30 ** 2 * 1e-6                         # MPa at 30 m/s
print("wind")
cabinet = model(("box", (200, 100, 400), (0, 0, 0), False))
got, r = pushed(cabinet, st.Item(kind=st.WIND, value="30"))
check("on a cabinet's side: q x 1.3 x area", near(got[0], Q * 1.3 * 100 * 400,
      0.005) and abs(got[1]) + abs(got[2]) < 0.01 * got[0], got)
got, _r = pushed(cabinet, st.Item(kind=st.WIND, value="30",
                                  direction=(1, 1, 0)))
check("cornerwise: the outline it shows", near(
    (got[0] + got[1]) / 2 ** 0.5, Q * 1.3 * 400 * 300 / 2 ** 0.5, 0.01), got)
hollow = model(("box", (200, 100, 400), (0, 0, 0), False),
               ("box", (180, 80, 380), (10, 10, 10), True))
got, _r = pushed(hollow, st.Item(kind=st.WIND, value="30"))
check("none of it inside a closed box", near(got[0], Q * 1.3 * 100 * 400,
                                              0.01), got)
pole = model(("cylinder", (30, 500), (0, 0, 0), False))
got, _r = pushed(pole, st.Item(kind=st.WIND, value="30", factor="1.2"))
check("a round pole", near(got[0], Q * 1.2 * 60 * 500, 0.02), got)
posts = model(("box", (300, 100, 20), (0, 0, 0), False),
              ("box", (40, 40, 200), (20, 30, 20), False),
              ("box", (40, 40, 200), (220, 30, 20), False))
got, _r = pushed(posts, st.Item(kind=st.WIND, value="30"))
check("a post behind another is sheltered", near(
    got[0], Q * 1.3 * (100 * 20 + 40 * 200), 0.03), got)
got, _r = pushed(posts, st.Item(kind=st.WIND, value="30",
                                direction=(0, -1, 0)))
check("and from the side both are met", near(
    got[1], -Q * 1.3 * (300 * 20 + 2 * 40 * 200), 0.03), got)

print("water")
wall = model(("box", (20, 300, 1000), (0, 0, 0), False))
P = 1000 * 9.81e-9                                      # MPa a mm down
for deep in (1000, 500):
    got, r = pushed(wall, st.Item(kind=st.WATER, value=str(deep),
                                  targets=face(wall, 0, 20.0)))
    check("%d mm against a wall: half of rho g h2 b" % deep,
          near(got[0], -P * deep ** 2 / 2 * 300, 0.02), got)
check("said how much at the bottom", any("0.0049" in n for n in r.lines()),
      r.lines())
tank = model(("box", (300, 300, 300), (0, 0, 0), False),
             ("box", (280, 280, 300), (10, 10, 10), True))
inside = [t for axis, at in ((0, 10), (0, 290), (1, 10), (1, 290), (2, 10))
          for t in face(tank, axis, float(at))]
got, _r = pushed(tank, st.Item(kind=st.WATER, value="250", density="900",
                               targets=inside))
check("oil in a tank: its weight on the floor, the walls in balance",
      near(got[2], -900 * 9.81e-9 * 250 * 280 ** 2) and abs(got[0]) < 0.5,
      got)

print("said and kept")
s = st.Study()
s.add(st.Item(kind=st.WIND, value="20", factor="1.8", direction=(0, 1, 0)))
s.add(st.Item(kind=st.WATER, value="80", density="1025"))
check("kept as it was", st.Study.from_dict(s.to_dict()).to_dict()
      == s.to_dict(), s.to_dict())
for load, words in ((st.Item(kind=st.WIND, value="0"), "speed has to be"),
                    (st.Item(kind=st.WATER, value="-1", targets=face(
                        wall, 0, 20.0)), "depth has to be")):
    try:
        pushed(wall, load)
        said = ""
    except st.StudyError as exc:
        said = str(exc)
    check("refused: " + words, words in said, said)

print("%d FAILED: %s" % (len(FAILS), FAILS) if FAILS else "all passed")
sys.stdout.flush()
os._exit(1 if FAILS else 0)
