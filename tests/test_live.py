"""Free Mode's engine: keeps up with the clock, a hand can move a part but
not tear it off its joint nor push it through another."""
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import tempfile  # noqa: E402

import numpy as np  # noqa: E402

from inventcraft.simulation import live, motion_solver as mo  # noqa: E402
from inventcraft.simulation.motion import MotionJob  # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if not cond else ""), flush=True)
    if not cond:
        FAILS.append(name)


def hinge(a, b, at, con):
    e = dict(a=a, b=b, oa=at, ob=at, da=(0, 1, 0), db=(0, 1, 0), con=con)
    return [dict(e, type=mo.CROSS), dict(e, type=mo.PERP),
            dict(e, type=mo.ALONG)]


def box(a, b, c, at):
    p = np.array([[x, y, z] for x in (-a / 2, a / 2) for y in (-b / 2, b / 2)
                  for z in (-c / 2, c / 2)]) + at
    t = np.array([[0, 1, 3], [0, 3, 2], [4, 6, 7], [4, 7, 5], [0, 4, 5],
                  [0, 5, 1], [2, 3, 7], [2, 7, 6], [0, 2, 6], [0, 6, 4],
                  [1, 5, 7], [1, 7, 3]])
    return p, t


def chain(n):
    """Links on pins, one below the other's end, beside a post."""
    bodies = [dict(mass=1, centre=[0, 0, 0], inertia=np.eye(3).tolist(),
                   fixed=True)]
    rows, skins = [], {}
    skins["p0"], skins["t0"] = box(20, 60, 400, (-60, 0, -100))
    for i in range(n):
        at = (30 + 60 * i, 0, 0)
        bodies.append(dict(mass=2e-4, centre=list(at), inertia=np.diag(
            [.004, .06, .06]).tolist()))
        rows += hinge(i, i + 1, [60 * i, 0, 0], i + 1)
        skins["p%d" % (i + 1)], skins["t%d" % (i + 1)] = box(56, 10, 10, at)
    pairs = [(a, b) for a in range(n + 1) for b in range(a + 1, n + 1)]
    rubs = [dict(way="axle", a=i, b=i + 1, con=i + 1, oa=[60 * i, 0, 0],
                 da=[0, 1, 0], radius=3) for i in range(n)]
    return dict(bodies=bodies, rows=rows, rubs=rubs, joined=[
        (i, i + 1) for i in range(n)], gravity=[0, 0, -9810],
                size=60.0 * n, pairs=pairs, bounce=0.3, slip=0.3,
                floor=dict(at=[0, 0, -900], way=[0, 0, 1])), skins


# The solver imports scipy.linalg lazily on its first step. Measure all
# 1.5 seconds of each fresh world, without charging DLL loading to part 1.
import scipy.linalg  # noqa: E402,F401

print("in step with the clock")
for n, touching in ((1, False), (6, False), (12, False), (4, True)):
    data, skins = chain(n)
    folder = tempfile.mkdtemp()
    np.savez(os.path.join(folder, "skins.npz"), **skins)
    engine = live.Engine(folder, dict(data, touching=touching))
    began = time.perf_counter()
    while engine.world.t < 1.5:
        engine.step()
    took = time.perf_counter() - began
    print("    %2d parts%s: 1.5 s in %.2f s" % (
        n, ", bumping" if touching else "", took))
    if n <= 6:
        check("%d parts%s go at real speed" % (
            n, ", bumping," if touching else ""),
            # the borrowed machines of a test run are slower than a desk's
            took < (3.0 if os.environ.get("CI") else 1.5), took)

print("a hand")
data, skins = chain(3)
folder = tempfile.mkdtemp()
np.savez(os.path.join(folder, "skins.npz"), **skins)
engine = live.Engine(folder, dict(data, touching=True))
w = engine.world
engine.hear(("grab", 3, [28, 0, 0], [120, 0, 60]))
for _k in range(500):
    engine.step()
at = w.x[3] + w.R[3] @ [28, 0, 0]
check("the part goes where the hand is", np.linalg.norm(at - [120, 0, 60])
      < 2, at)
engine.hear(("to", [900, 0, 300]))
for _k in range(400):
    engine.step()
check("out of reach it stays on its joints", np.abs(w.off(w.x, w.R)).max()
      < 0.05, np.abs(w.off(w.x, w.R)).max())
# through the post, which is at x from -70 to -50
engine.hear(("to", [-160, 0, -20]))
deep = 0.0
for _k in range(700):
    engine.step()
    for i in (1, 2, 3):
        p = w.skins[i].points @ w.R[i].T + w.x[i]
        # how far inside the post, which is 20 x 60 x 400
        inside = np.min([10 - np.abs(p[:, 0] + 60), 30 - np.abs(p[:, 1]),
                         200 - np.abs(p[:, 2] + 100)], axis=0)
        deep = max(deep, float(inside.max()))
    last = max(float(np.min([
        10 - np.abs(p[:, 0] + 60), 30 - np.abs(p[:, 1]),
        200 - np.abs(p[:, 2] + 100)], axis=0).max()) for p in (
            w.skins[i].points @ w.R[i].T + w.x[i] for i in (1, 2, 3)))
# a knock goes in a millimetre or three for a few steps, more or less by
# how the computer rounds; it is never half way, and comes out on its side
check("and it cannot be pushed through the post", deep < 5.0 and last < 1.0
      and min(w.x[i][0] for i in (1, 2, 3)) > -50, (deep, last))
engine.hear(("let",))
for _k in range(1200):
    engine.step()
check("let go it comes to rest", np.abs(w.v).max() < 400, np.abs(w.v).max())
# clear of the post first: on that side a 60 mm link cannot come up past it
engine.hear(("grab", 3, [28, 0, 0], [170, 0, 20]))
for _k in range(250):
    engine.step()
engine.hear(("let",))
engine.hear(("gravity", [0, 0, 9810]))
for _k in range(900):
    engine.step()
check("gravity turned over, it hangs upwards", w.x[1, 2] > 20, w.x[1])

print("through the other process")
data, skins = chain(3)
folder = tempfile.mkdtemp()
np.savez(os.path.join(folder, "skins.npz"), **skins)
job = MotionJob(folder, data, ["", "a", "b", "c"], [[], [], [], []], {}, [],
                [], {})
go = live.Live(job, False, False)
go.connect()
began = time.perf_counter()
steps, last = [], None
while time.perf_counter() - began < 4:
    go.listen()
    got = go.now()
    if got is not None:
        if last is not None:
            steps.append(np.linalg.norm(got[0][3] - last))
        last = got[0][3]
    time.sleep(1 / 60)
steps = np.array(steps[15:])
check("it moves", steps.max() > 0.5, steps.max())
jerk = np.abs(np.diff(steps, 2)).max()
if os.environ.get("CI"):
    # a borrowed computer gives this one its turn when it likes
    print("  jerk %.1f of %.1f, not judged here" % (jerk, steps.max()))
else:
    check("without a jerk", jerk < 0.5 * steps.max(), (jerk, steps.max()))
pin = max(np.abs(np.linalg.norm(got[0][1] - [0, 0, 0]) - 30), 0)
check("and what is shown stays on its pin", pin < 0.05, pin)
check("at full speed", go.pace > 0.9, go.pace)
go.close()
check("and ends when told", go.solving.process.wait(5) is not None)

print("%d FAILED: %s" % (len(FAILS), FAILS) if FAILS else "all passed")
sys.stdout.flush()
os._exit(1 if FAILS else 0)
