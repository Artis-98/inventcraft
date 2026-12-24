"""Motion with forces, against what the textbooks say."""
import math
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import numpy as np  # noqa: E402
from scipy.special import ellipk  # noqa: E402

from inventcraft.simulation import motion_solver as mo  # noqa: E402

FAILS, G = [], 9810.0


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if not cond else ""))
    if not cond:
        FAILS.append(name)


def near(got, want, off=0.01):
    return abs(got - want) <= off * abs(want)


GROUND = {"name": "ground", "mass": 1, "centre": [0, 0, 0],
          "inertia": np.eye(3).tolist(), "fixed": True}


def block(mass, centre, a, b, c, **more):
    """A block of kg and mm."""
    m = mass / 1000.0
    return dict({"name": "block", "mass": m, "centre": centre,
                 "inertia": (m / 12 * np.diag([b * b + c * c, a * a + c * c,
                                               a * a + b * b])).tolist()},
                **more)


def box(a, b, c, at=(0, 0, 0)):
    p = np.array([[x, y, z] for x in (-a / 2, a / 2) for y in (-b / 2, b / 2)
                  for z in (-c / 2, c / 2)]) + at
    t = np.array([[0, 1, 3], [0, 3, 2], [4, 6, 7], [4, 7, 5], [0, 4, 5],
                  [0, 5, 1], [2, 3, 7], [2, 7, 6], [0, 2, 6], [0, 6, 4],
                  [1, 5, 7], [1, 7, 3]])
    return p, t


def hinge(a, b, at, way=(0, 1, 0), con=1):
    ends = dict(a=a, b=b, oa=at, ob=at, da=way, db=way, con=con)
    return [dict(ends, type=mo.CROSS), dict(ends, type=mo.PERP),
            dict(ends, type=mo.ALONG)]


def go(length, frames=200, meshes=None, **job):
    began = time.time()
    world = mo.World(dict({"gravity": [0, 0, -G], "size": 100}, **job),
                     meshes)
    got = mo.run(world, length, frames)
    print("    %.1f s of motion in %.1f s" % (length, time.time() - began))
    return world, got


def crossings(t, y):
    k = np.flatnonzero((y[:-1] < 0) & (y[1:] >= 0))
    return t[k] - y[k] * (t[k + 1] - t[k]) / (y[k + 1] - y[k])


print("a pendulum on an axle, let go at 60 degrees")
L, a0 = 200.0, math.radians(60)
rod = block(0.5, [L / 2 * math.sin(a0), 0, -L / 2 * math.cos(a0)], 10, 10,
            L)
c, s = math.cos(a0), math.sin(a0)
turn = np.array([[c, 0, -s], [0, 1, 0], [s, 0, c]])
rod["inertia"] = (turn @ np.array(rod["inertia"]) @ turn.T).tolist()
w, got = go(10, 2000, bodies=[GROUND, rod], rows=hinge(0, 1, [0, 0, 0]))
m = 0.0005
about = m * (10 ** 2 + L * L) / 12 + m * (L / 2) ** 2
want = 4 * ellipk(math.sin(a0 / 2) ** 2) * math.sqrt(
    about / (m * G * L / 2))
# x goes through nothing on its way back every other time
found = np.diff(crossings(got["t"], got["x"][:, 1, 0])).mean()
check("the time of a swing", near(found, want, 5e-4), (found, want))
check("its energy after ten seconds", np.ptp(got["energy"]) < 2e-3 * m * G
      * L / 2, np.ptp(got["energy"]) / (m * G * L / 2))
fast2 = 2 * m * G * L / 2 * (1 - math.cos(a0)) / about
check("the pull on the axle at the bottom", near(
    got["push"].max(), m * (G + fast2 * L / 2), 0.002),
    (got["push"].max(), m * (G + fast2 * L / 2)))
r = got["x"][:, 1]
check("never off its axle", np.abs(np.linalg.norm(r, axis=1) - L / 2).max()
      < 1e-6)

print("two of them, one below the other")
some = [GROUND, block(1, [100, 0, 0], 200, 10, 10),
        block(1, [300, 0, 0], 200, 10, 10)]
w, got = go(4, 200, bodies=some, rows=hinge(0, 1, [0, 0, 0])
            + hinge(1, 2, [200, 0, 0], con=2))
check("energy kept through the tumble", np.ptp(got["energy"])
      < 0.005 * 0.001 * G * 400, np.ptp(got["energy"]) / (0.001 * G * 400))

print("a boom on a strut, every joint a hinge: held sideways twice")
# nothing fits to the last thousandth, and that is no load
for skew in (0.0, 1e-3):
    boom = block(10, [600, 0, 0], 100, 60, 60)
    strut = [block(0.001, [80, 0, -220], 20, 20, 20),
             block(0.001, [220, 0, -80], 20, 20, 20)]
    d45 = [math.sqrt(.5), 0, math.sqrt(.5)]
    slide = dict(a=2, b=3, oa=[80, 0, -220], ob=[220, 0, -80], da=d45,
                 db=d45, con=4)
    last = hinge(1, 3, [300, 0, 0], con=3)
    last[2]["ob"] = [300, skew, 0]
    last[0]["db"] = [skew * 1e-2, 1, 0]
    w, got = go(0.2, 40, bodies=[GROUND, boom] + strut,
                rows=hinge(0, 1, [0, 0, 0]) + hinge(0, 2, [0, 0, -300], con=2)
                + last + [dict(slide, type=mo.CROSS),
                          dict(slide, type=mo.PERP),
                          dict(slide, type=mo.ALONG, offset=math.sqrt(
                              2) * 140)])
    want = 0.01 * G * 600 / (300 * math.sqrt(.5))
    check("the strut carries what the boom weighs, %g mm out" % skew,
          near(w.push[4], want, 0.002) and near(w.push[3], want, 0.002),
          (w.push, want))

print("a thing turning freely")
spun = block(1, [0, 0, 0], 30, 60, 100, w=[0.1, 12.0, 0.1])
w, got = go(3, 300, bodies=[spun], gravity=[0, 0, 0])
I = np.array(spun["inertia"])
L_ = np.einsum("tij,jk,tlk,tl->ti", got["R"][:, 0], I, got["R"][:, 0],
               got["w"][:, 0])
check("it tips over, keeping its momentum", np.abs(L_ - L_[0]).max() < 1e-5
      * np.linalg.norm(L_[0]) and got["R"][:, 0, 1, 1].min() < -0.9,
      (np.abs(L_ - L_[0]).max(), got["R"][:, 0, 1, 1].min()))
check("and its energy", np.ptp(got["energy"]) < 1e-3 * got["energy"][0])

print("a weight on a spring")
slide = dict(a=0, b=1, oa=[0, 0, 0], ob=[0, 0, 0], da=[0, 0, 1],
             db=[0, 0, 1], con=1)
upright = [dict(slide, type=mo.CROSS), dict(slide, type=mo.PERP), dict(
    slide, type=mo.DOT, da=[1, 0, 0], db=[0, 1, 0])]
w, got = go(4, 800, bodies=[GROUND, block(2, [0, 0, 0], 20, 20, 20)],
            rows=upright, springs=[dict(a=0, b=1, oa=[0, 0, 100],
                                        ob=[0, 0, 0], stiff=1.0, damp=0.0,
                                        rest=100.0)])
z = got["x"][:, 1, 2]
sag = 0.002 * G
check("how far it sags", near(-z.min(), 2 * sag, 1e-3), (z.min(), sag))
check("how often", near(np.diff(crossings(got["t"], z + sag)).mean(),
                        2 * math.pi * math.sqrt(0.002 / 1.0), 1e-3))

print("a crank and a slider")
crank, rod = block(0.2, [25, 0, 0], 50, 5, 5), block(0.3, [125, 0, 0], 150,
                                                     5, 5)
piston = block(0.4, [200, 0, 0], 20, 20, 20)
line = dict(a=0, b=3, oa=[200, 0, 0], ob=[200, 0, 0], da=[1, 0, 0],
            db=[1, 0, 0], con=4)
rows = hinge(0, 1, [0, 0, 0]) + hinge(1, 2, [50, 0, 0], con=2) + hinge(
    2, 3, [200, 0, 0], con=3) + [dict(line, type=mo.PERP),
                                 dict(line, type=mo.CROSS)]
turning = dict(a=0, b=1, oa=[0, 0, 0], ob=[0, 0, 0], da=[0, 1, 0],
               turns=True, speed=2 * math.pi * 5, most=0)
w, got = go(1, 200, bodies=[GROUND, crank, rod, piston], rows=rows,
            motors=[turning])
angle = np.unwrap(np.arctan2(-got["x"][:, 1, 2], got["x"][:, 1, 0]))
want = 50 * np.cos(angle) + np.sqrt(150 ** 2 - (50 * np.sin(angle)) ** 2)
check("the piston where the crank puts it", np.abs(
    got["x"][:, 3, 0] - want).max() < 1e-4,
    np.abs(got["x"][:, 3, 0] - want).max())
check("five turns in a second", near(angle[-1], 10 * math.pi, 2e-3),
      angle[-1] / math.pi)

print("a motor with only so much torque")
disc = block(3, [0, 0, 0], 100, 20, 100)
w, got = go(1, 100, bodies=[GROUND, disc], rows=hinge(0, 1, [0, 0, 0]),
            motors=[dict(turning, speed=1e4, most=50.0)])
check("speeds up evenly", near(got["w"][-1, 1, 1], 50.0 / disc["inertia"][
    1][1], 0.002), (got["w"][-1, 1, 1], 50.0 / disc["inertia"][1][1]))
check("and says what it gave", near(got["drive"][-1, 0], 50, 1e-6))

print("two gears")
first = dict(type=mo.ANGLE, a=0, b=1, oa=[0, 0, 0], ob=[0, 0, 0],
             da=[1, 0, 0], db=[1, 0, 0], about=[0, 1, 0], con=9)
second = dict(first, b=2, link="gear", ratio=-0.5, shift=0.0, other=first)
w, got = go(1, 50, bodies=[GROUND, disc, block(3, [90, 0, 0], 100, 20, 100)],
            rows=hinge(0, 1, [0, 0, 0]) + hinge(0, 2, [90, 0, 0], con=2)
            + [second], motors=[dict(turning, speed=20.0)])
check("one turns half as fast, the other way", np.abs(
    got["w"][1:, 2, 1] + 10).max() < 1e-6, got["w"][-1])

print("a stop")
swing = dict(first, soft=True, low=None, high=math.radians(30))
w, got = go(2, 200, bodies=[GROUND, block(1, [50, 0, 0], 100, 10, 10)],
            rows=hinge(0, 1, [0, 0, 0]) + [swing])
angle = np.degrees(np.arctan2(-got["R"][:, 1, 2, 0], got["R"][:, 1, 0, 0]))
check("holds it at thirty degrees", near(angle[-1], 30, 0.001)
      and angle.max() < 30.1, (angle[-1], angle.max()))

print("touching")
floor = {"at": [0, 0, 0], "way": [0, 0, 1]}
cube = block(1, [0, 0, 110], 20, 20, 20)
skin = dict(zip(("p0", "t0"), box(20, 20, 20, (0, 0, 110))))
w, got = go(1.2, 600, skin, bodies=[cube], floor=floor, bounce=0.6)
z = got["x"][:, 0, 2] - 10
hit = math.sqrt(2 * 100 / G)
check("dropped 100 mm, when it lands", near(got["t"][np.flatnonzero(
    np.diff(z) > 0)[0]], hit, 0.02))
top = z[(got["t"] > hit * 1.1) & (got["t"] < hit * 2.1)].max()
check("bounces to 0.6 squared of it", near(top, 36, 0.05), top)
check("comes to rest on the floor", abs(z[-1]) < 0.05
      and np.linalg.norm(got["v"][-1, 0]) < 30, (z[-1], got["v"][-1, 0]))

tilt = math.radians(30)
down = [G * math.sin(tilt), 0, -G * math.cos(tilt)]
cube = block(1, [0, 0, 10], 40, 40, 20)
skin = dict(zip(("p0", "t0"), box(40, 40, 20, (0, 0, 10))))
w, got = go(0.5, 50, skin, bodies=[cube], floor=floor, gravity=down,
            slip=0.3)
want = G * (math.sin(tilt) - 0.3 * math.cos(tilt)) * 0.5 ** 2 / 2
check("slides down a slope as fast as its friction lets it",
      near(got["x"][-1, 0, 0], want, 0.01), (got["x"][-1, 0, 0], want))
w, got = go(0.5, 50, skin, bodies=[cube], floor=floor, gravity=down,
            slip=0.7)
check("or not at all", abs(got["x"][-1, 0, 0]) < 0.02, got["x"][-1, 0])

plate = dict(GROUND, name="plate")
skins = dict(zip(("p0", "t0"), box(200, 200, 4, (0, 0, -2))))
for i in (1, 2):
    skins.update(zip(("p%d" % i, "t%d" % i),
                     box(20, 20, 20, (0, 0, 30.0 * i))))
w, got = go(1, 50, skins, bodies=[plate] + [
    block(1, [0, 0, 30.0 * i], 20, 20, 20) for i in (1, 2)],
    pairs=[(0, 1), (0, 2), (1, 2)], slip=0.4)
check("two blocks dropped on a thin plate stay in a pile",
      np.abs(got["x"][-1, 1:, 2] - [10, 30]).max() < 0.1
      and np.abs(got["x"][-1, 1:, :2]).max() < 1, got["x"][-1])

print("%d FAILED: %s" % (len(FAILS), FAILS) if FAILS else "all passed")
sys.stdout.flush()
os._exit(1 if FAILS else 0)
