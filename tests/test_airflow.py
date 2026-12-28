"""Airflow through an enclosure: the solver against answers known by hand,
the space inside found from the model, leaks said where they are, and the
same air found where it sits."""
import json
import math
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402,F401

os.environ.setdefault("INVENTCRAFT_SETTINGS_ORG", "IITEG-tests")

import numpy as np  # noqa: E402

from inventcraft.core import kernel  # noqa: E402
from inventcraft.core.document import Document  # noqa: E402
from inventcraft.core.features import CUT, PrimitiveFeature  # noqa: E402
from inventcraft.simulation import airflow as air  # noqa: E402
from inventcraft.simulation import airflow_solver as lbm  # noqa: E402
from inventcraft.simulation import airflow_view as view  # noqa: E402
from inventcraft.simulation import study as st  # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + ("" if cond else "  " + ascii(extra)))
    if not cond:
        FAILS.append(name)


def flow(kind, vin, nu, slow=False, **more):
    """On the card, or on the processor where there is none that can."""
    try:
        return lbm.flow(kind, vin, nu, slow=slow, **more)
    except lbm.NoCard:
        return lbm.flow(kind, vin, nu, slow=True, **more)


def duct(slow, n, steps):
    """A square duct pushed along: how far from the series answer."""
    kind = np.ones((4, n + 2, n + 2), "u1")
    kind[:, 1:-1, 1:-1] = 0
    nu, push = 0.1, 1e-5
    f = flow(kind, None, nu, slow=slow, eddies=0, push=(push, 0, 0))
    f.run(steps)
    got = f.speed()[0, 1:-1, 1:-1, 0]
    at = (np.arange(n) + 0.5) / n
    y, z = np.meshgrid(at, at, indexing="ij")
    want = np.zeros_like(y)
    for a in range(1, 40, 2):
        for b in range(1, 40, 2):
            want += (16 * push * n * n / (nu * np.pi ** 4)
                     * np.sin(a * np.pi * y) * np.sin(b * np.pi * z)
                     / (a * b * (a * a + b * b)))
    return f.name, float(np.abs(got - want).mean() / want.mean())


print("a duct, worked out by hand")
name, off = duct(True, 12, 1500)
check("on the processor", off < 0.02, off)
name, off = duct(False, 24, 6000) \
    if not os.environ.get("INVENTCRAFT_NO_CARD") else ("none", 0.0)
print("  (on %s)" % name)
check("and on the card", off < 0.02, off)


def solid(d, kind, a, b, c, at, cut=False):
    f = PrimitiveFeature()
    f.kind, f.a, f.b, f.c = kind, str(a), str(b), str(c)
    f.origin = [str(v) for v in at]
    if cut:
        f.operation = CUT
    d.add_feature(f)
    return f


def enclosure(vent_x=84, third=False):
    """100 x 60 x 40 inside, 2 mm walls, two holes in its lid."""
    d = Document()
    solid(d, "box", 104, 64, 44, (0, 0, 0))
    solid(d, "box", 100, 60, 40, (2, 2, 2), cut=True)
    solid(d, "cylinder", 12, 10, 0, (20, 32, 38), cut=True)
    solid(d, "cylinder", 12, 10, 0, (vent_x, 32, 38), cut=True)
    if third:
        solid(d, "cylinder", 4, 10, 0, (52, 8, 38), cut=True)
    d.rebuild()
    return d


def rim(d, x, y, z=44.0):
    """The rim of the hole there."""
    for e in kernel.edges(d.shape):
        x0, y0, z0, x1, y1, z1 = kernel.bounding_box(e)
        if abs(z0 - z) < 0.05 and abs(z1 - z) < 0.05 and x1 - x0 < 30 \
                and math.hypot((x0 + x1) / 2 - x, (y0 + y1) / 2 - y) < 0.5:
            return st.capture(d, e)
    raise AssertionError("no rim at %s, %s" % (x, y))


def study(d, vent_x=84, fineness=0.06, z=44.0, **fan):
    s = air.AirStudy(fineness=fineness)
    s.add(air.Opening(air.BLOWER, targets=[rim(d, 20, 32, z)],
                      flow=fan.get("flow", "1"), out=fan.get("out", False)))
    s.add(air.Opening(air.OPENING, targets=[rim(d, vent_x, 32, z)]))
    return s




def both_ways(out):
    """The same small box on the card and in numpy, a thousand steps in."""
    kind = np.ones((20, 12, 12), "u1")
    kind[1:-1, 1:-1, 1:-1] = 0
    kind[3:8, 3:8, 0], kind[12:17, 4:9, 0] = 2, 3
    vin = np.zeros(kind.shape + (3,), "f4")
    vin[kind == 2] = (0, 0, -0.08 if out else 0.08)
    got = []
    for slow in (True, False):
        f = flow(kind, vin, 0.01, slow=slow)
        f.start_age(500.0)
        f.run(700)
        f.run(100, True)
        got.append((f.speed(), f.ages()))
    (u, a), (v, b) = got
    here = kind == 0
    return (float(np.abs(u - v)[here].max()) / 0.08,
            float(np.abs(a - b)[here].max() / a[here].mean()))


for out in (False, True):
    off = both_ways(out)
    check("the two solvers agree, %s" % ("drawing" if out else "blowing"),
          max(off) < 0.03, off)

print("the space inside")
d = enclosure()
s = study(d)
model = air.model_of(d, s)
space = air.space_of(model, 1.5)
want = 100 * 60 * 40 + 2 * math.pi * 144 * 2
check("found, and as big as it is", abs(space.volume - want) < 0.05 * want,
      (space.volume, want))
check("kept with its openings", air.AirStudy.from_dict(
    s.to_dict()).to_dict() == s.to_dict())
wall = air.space_of(model, 5.0)
check("a wall thinner than a cube does not leak",
      abs(wall.volume - want) < 0.25 * want, (wall.volume, want))


two = Document()
solid(two, "box", 104, 64, 42, (0, 0, 0))
solid(two, "box", 100, 60, 60, (2, 2, 2), cut=True)
two.rebuild()
top = Document()
solid(top, "box", 104, 64, 2, (0, 0, 42.3))
solid(top, "cylinder", 12, 10, 0, (20, 32, 38), cut=True)
solid(top, "cylinder", 12, 10, 0, (84, 32, 38), cut=True)
top.rebuild()
fits = air.model_of(top, study(top, z=44.3))
fits.solids.insert(0, air.triangles(two.shape, 0.05))
fits.low = np.zeros(3)
sizes = []
for k in range(12):
    try:
        sizes.append(air.space_of(fits, 1.5 + 0.083 * k).volume)
    except st.StudyError as exc:
        sizes.append(str(exc))
check("a lid that fits with 0.3 mm to spare does not leak, wherever the "
      "cubes fall", all(isinstance(v, float) and abs(v - want) < 0.06 * want
                        for v in sizes), sizes)


print("a graphics card that takes the solver down with it")
real, tries = st.Solving, []


class Dies(real):
    """Ends at once and leaves nothing behind."""

    def __init__(self, folder, *more) -> None:
        with open(os.path.join(folder, "job.json"), encoding="utf-8") as fh:
            tries.append(json.load(fh)["slow"])
        super().__init__(folder, *more)
        self.process.kill()


st.Solving = Dies
try:
    air.run(d, study(d))
    why = ""
except st.StudyError as exc:
    why = str(exc)
finally:
    st.Solving = real
check("is tried on the processor before giving up", tries == [False, True]
      # killed: on Linux that is how the system ends one short of memory
      and ("without an answer" in why or "more memory" in why),
      (tries, why))


def refused(d, s):
    try:
        air.space_of(air.model_of(d, s), 1.5)
    except st.StudyError as exc:
        return str(exc)
    return ""


d3 = enclosure(third=True)
why = refused(d3, study(d3))
check("a hole nobody marked is said, and where",
      "not closed" in why and "(52, 8, 4" in why, why)
s = study(d)
s.openings.pop()
check("nowhere to go", "add a vent" in refused(d, s), refused(d, s))
s = study(d)
s.openings.pop(0)
check("nothing to move it", "add a fan" in refused(d, s), refused(d, s))
s = study(d, flow="0")
check("a fan that gives nothing", "more than nothing" in refused(d, s))

print("openings")
g = Document()
solid(g, "box", 104, 64, 44, (0, 0, 0))
solid(g, "box", 100, 60, 40, (2, 2, 2), cut=True)
solid(g, "cylinder", 12, 10, 0, (20, 32, 38), cut=True)
for k in range(3):
    solid(g, "box", 6, 40, 10, (70 + 10 * k, 12, 38), cut=True)
g.rebuild()
picked = []
for e in kernel.edges(g.shape):
    b = kernel.bounding_box(e)
    if min(abs(b[2] - 44), 9) < .05 and abs(b[5] - 44) < .05 \
            and b[4] - b[1] > 39 and b[4] - b[1] < 41 and any(
                abs(b[0] - (70 + 10 * k)) < .05 for k in range(3)):
        some = air.rim_of(g, e)
        check("one edge clicked is the whole rim", len(some) == 4, len(some))
        picked += [st.capture(g, x) for x in some]
grille = air.AirStudy(fineness=0.1)
grille.add(air.Opening(air.BLOWER, targets=[rim(g, 20, 32)], flow="3.6",
                       unit="m\u00b3/h"))
grille.add(air.Opening(air.OPENING, targets=picked))
m = air.model_of(g, grille)
check("a grille is one vent of three slots", abs(air._area(
    m.openings[1][1]) - 720) < 1, air._area(m.openings[1][1]))
check("3.6 m3/h is a litre a second", abs(m.openings[0][3] - 1e6) < 1)
sp = air.space_of(m, 1.5)
check("and it lets the air through", (sp.owner == 1).sum() > 200
      and not sp.narrow, (int((sp.owner == 1).sum()), sp.narrow))
g.studies = [grille.to_dict(), st.Study("Study 1").to_dict()]
check("kept beside the static ones, and told apart",
      [x.name for x in air.studies_of(g)] == ["Airflow 1"]
      and [x.name for x in st.studies_of(g)] == ["Study 1"]
      and air.fresh_name(g) == "Airflow 2")

print("the air")
said = []
far = air.run(d, study(d), said.append)
m = far.summary
print("  " + "\n  ".join(far.lines()))
print("  %s, %d cubes, %.1f s" % (m["on"], m["cells"], m["seconds"]))
check("what goes in comes out", abs(m["openings"][0]["flow"] - 1) < 0.02
      and abs(m["openings"][1]["flow"] + 1) < 0.05, m["openings"])


def across(got, x=52):
    """Litres a second through the box, half way from fan to vent."""
    i = int((x - got.low[0]) / got.h)
    return float(got.u[i, :, :, 0].sum()) * got.h ** 2 / 1000


check("and all of it crosses the box", abs(across(far) - 1) < 0.03,
      across(far))
check("it says how far it is", any("%" in t for t in said), said[:3])
check("no air is younger than none or older than for ever",
      far.age[far.kind == 0].min() >= 0 and m["age"] > 0.3, m["age"])
near_d = enclosure(vent_x=47)
near = air.run(near_d, study(near_d, vent_x=47))
print("  " + "\n  ".join(near.lines()))
check("a vent beside the fan leaves the far end older", near.age[
    near.kind == 0].max() > far.age[far.kind == 0].max()
      and near.summary["age"] > m["age"],
      (near.summary["age"], m["age"]))
drawn = air.run(d, study(d, out=True))
o = drawn.summary["openings"]
check("a fan that draws takes it out and the vent lets it in",
      abs(o[0]["flow"] + 1) < 0.02 and abs(o[1]["flow"] - 1) < 0.05
      and abs(across(drawn) + 1) < 0.03, (o, across(drawn)))

print("what is shown")
t0 = time.time()
band, where = view.slice_at(far, 1, 0.5, view.SPEED)
area = np.linalg.norm(np.cross(
    band.points[band.triangles[:, 1]] - band.points[band.triangles[:, 0]],
    band.points[band.triangles[:, 2]] - band.points[band.triangles[:, 0]]),
    axis=1).sum() / 2
check("a slice through the middle, as big as the space",
      abs(where - 32) < 2 and abs(area - 4000) < 250, (where, area))
lines = view.trails(far)
ends = np.array([q[-1] for q in lines])
check("most paths from the fan end at the vent",
      np.mean(np.hypot(ends[:60, 0] - 84, ends[:60, 1] - 32) < 15) > 0.4,
      float(np.mean(np.hypot(ends[:60, 0] - 84, ends[:60, 1] - 32) < 15)))
tubes = view.paths(far)
check("drawn as tubes", len(tubes.triangles) > 3000
      and tubes.triangles.max() < len(tubes.points))
p, tri = view.pockets(near)
v = np.einsum("ij,ij->i", p[tri[:, 0]], np.cross(p[tri[:, 1]], p[tri[:, 2]])
              ).sum() / 6 / 1000
print("  pocket %.1f ml, %d triangles, %.1f s for all pictures" % (
    v, len(tri), time.time() - t0))
want = near.summary["stale"] / 100 * near.summary["volume"] * 1000
check("the old air is wrapped, facing out", 0.55 * want < v < 1.15 * want,
      (v, want))

print("%d FAILED: %s" % (len(FAILS), FAILS) if FAILS else "all passed")
sys.stdout.flush()
os._exit(1 if FAILS else 0)
