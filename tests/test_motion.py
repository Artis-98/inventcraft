"""Motion with forces on a real assembly: the joints it finds, what it says
when nothing can move, and the answer."""
import math
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402,F401
import numpy as np  # noqa: E402

from inventcraft.core import constraints3d as c3  # noqa: E402
from inventcraft.core import kernel  # noqa: E402
from inventcraft.core.asmtools import MotionLink  # noqa: E402
from inventcraft.core.assembly import (AssemblyConstraint,  # noqa: E402
                                       AssemblyDocument)
from inventcraft.core.document import Document  # noqa: E402
from inventcraft.core.features import CUT, PrimitiveFeature  # noqa: E402
from inventcraft.simulation import motion as mo  # noqa: E402
from inventcraft.simulation import study as st  # noqa: E402
from inventcraft.simulation.motion_solver import World  # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if not cond else ""))
    if not cond:
        FAILS.append(name)


WORK = tempfile.mkdtemp(prefix="ic-motion-")


def part(name, *some, material="Steel, mild"):
    d = Document()
    for kind, a, b, c, at, op in some:
        f = PrimitiveFeature()
        f.kind, f.a, f.b, f.c = kind, str(a), str(b), str(c)
        f.origin = tuple(str(v) for v in at)
        if op:
            f.operation = op
        d.add_feature(f)
    d.material = material
    d.rebuild()
    return d.save(os.path.join(WORK, name + ".icpart"))


def face(o, way=None, at=None, radius=None):
    """A component's flat face looking a way, or its round one."""
    for f in kernel.faces(o.shape):
        frame = c3.frame_from_shape(f)
        if frame is None:
            continue
        if radius is not None:
            if frame.kind in c3.AXIAL and abs(frame.radius - radius) < 1e-6:
                return f
        elif frame.kind == c3.PLANE and np.dot(
                st.outward(f), way) > 0.999 and (at is None or abs(np.dot(
                    kernel.shape_centre(f), way) - at) < 1e-6):
            return f
    raise AssertionError("no such face")


def join(asm, kind, a, fa, b, fb, offset="0"):
    return asm.add_constraint(AssemblyConstraint(
        kind=kind, a=asm.attach(a, "face", fa), b=asm.attach(b, "face", fb),
        offset=str(offset)))


DOC = [None]


def target(o, f):
    return st.capture(DOC[0], f, o.id)


stand = part("Stand", ("box", 60, 60, 10, (-30, -30, 0), None),
             ("cylinder", 5, 30, 0, (0, 0, 10), None))
rod = part("Rod", ("box", 20, 220, 8, (-10, -210, 0), None),
           ("cylinder", 30, 20, 0, (0, -200, 0), None),
           ("cylinder", 5, 8, 0, (0, 0, 0), CUT))


def pendulum(angle="60"):
    asm = AssemblyDocument()
    asm.path = os.path.join(WORK, "Pendulum.icasm")
    a, b = asm.place(stand, "Stand"), asm.place(rod, "Rod")
    asm.rebuild()
    join(asm, c3.MATE, a, face(a, radius=5), b, face(b, radius=5))
    join(asm, c3.FLUSH, a, face(a, (0, 0, 1), 10), b,
         face(b, (0, 0, -1), 0)).kind = c3.MATE
    if angle:
        join(asm, c3.ANGLE, a, face(a, (1, 0, 0)), b, face(b, (1, 0, 0)),
             angle)
    said = asm.rebuild()
    assert said.ok, said.message
    return asm, a, b


print("a pendulum, hung at an angle")
asm, a, b = pendulum()
study = mo.MotionStudy(down=(0, -1, 0), length=4.0)
try:
    mo.run(asm, study)
    check("the angle holds it, and it says so", False)
except mo.CannotMove as exc:
    check("the angle holds it, and it says so", "Angle:1" in str(exc)
          and exc.holding[0] == asm.constraints[2].id, exc)
DOC[0] = asm
study.let_go = [asm.constraints[2].id]
before = [list(o.placement.position) for o in asm.occurrences]
got = mo.run(asm, study)
for line in got.lines():
    print("   ", line)
check("the model is as it was", before == [
    list(o.placement.position) for o in asm.occurrences]
    and not any(c.error for c in asm.constraints))
body = got.job.data["bodies"][1]
m, far = body["mass"], np.linalg.norm(np.array(body["centre"])[:2])
about = body["inertia"][2][2] + m * far ** 2
from scipy.special import ellipk  # noqa: E402
want = 4 * ellipk(math.sin(math.radians(30)) ** 2) * math.sqrt(
    about / (m * mo.G * far))
check("it swings as often as it should", abs(got.swing(1) / want - 1) < 2e-3,
      (got.swing(1), want))
check("weighed by its material", abs(m * 1000 - kernel.volume(b.shape)
                                     * 7.85e-6) < 0.02, m * 1000)
places = got.at(got.swing(1) / 2)
turn = math.degrees(2 * math.asin(min(1, np.linalg.norm(np.array(
    places[b.id].rotation) - np.array(got.at(0)[b.id].rotation)) / 2)))
check("half a swing later it is over on the other side",
      abs(places[b.id].matrix()[1, 0] + got.at(0)[b.id].matrix()[1, 0])
      < 0.01, (places[b.id].matrix(), got.at(0)[b.id].matrix()))
check("where the components stand is where they start", np.allclose(
    got.at(0)[b.id].matrix(), b.placement.matrix(), atol=1e-5))

print("the same, rubbing on its axle")
study.joints = "dry"
slow = mo.run(asm, study)
lost = got.energy[0] - got.energy[-1], slow.energy[0] - slow.energy[-1]
check("loses its swing bit by bit", lost[1] > 5 * abs(lost[0]) + 1, lost)

print("a motor on the axle")
study = mo.MotionStudy(down=(0, -1, 0), length=1.0)
DOC[0] = asm
motor = study.add(mo.Item(kind=mo.MOTOR, value="120",
                          targets=[target(b, face(b, radius=5))]))
got = mo.run(asm, study)
check("turns it at 120, letting go of the angle itself", abs(np.median(
    got.curve(1, "turning")) - 120) < 0.6 and any(
        "Angle:1" in n for n in got.job.notes), got.lines())
check("and says its torque", any("Motor 1 gives up to" in t
                                 for t in got.lines()), got.lines())
top = m * mo.G * far / 1000
most = np.abs(got.drive[got.t > 0.25]).max() / 1000
check("which is what lifts the weight", abs(most / top - 1) < 0.02,
      (most, top))
motor.most = "%g" % (top / 3)
weak = mo.run(asm, study)
check("too weak a one never gets it over", np.abs(
    weak.x[:, 1] - weak.x[0, 1]).max() < far * 1.9
    and abs(np.abs(weak.drive).max() / 1000 - top / 3) < 1e-3)

print("things in the way of an answer, in words")
for name, item, words in (
        ("a motor on a flat face", mo.Item(kind=mo.MOTOR, targets=[
            target(b, face(b, (0, 0, 1), 20))]), "round"),
        ("a motor on nothing", mo.Item(kind=mo.MOTOR), "click the round"),
        ("a force on what stands still", mo.Item(kind=mo.PUSH, targets=[
            target(a, face(a, (0, 0, -1)))]), "Stand:1 cannot move"),
        ("a spring with one end", mo.Item(kind=mo.SPRING, targets=[
            target(a, face(a, (0, 0, -1)))]), "two ends")):
    study = mo.MotionStudy(let_go=[asm.constraints[2].id])
    study.add(item)
    try:
        mo.run(asm, study)
        check(name, False)
    except st.StudyError as exc:
        check(name, words in str(exc), exc)
alone = Document()
try:
    mo.run(alone, mo.MotionStudy())
    check("a part has nothing to move", False)
except st.StudyError as exc:
    check("a part has nothing to move", "assembly" in str(exc), exc)

print("a spring, a floor and a block falling on it")
cube = part("Cube", ("box", 30, 30, 30, (-15, -15, 0), None))
fall = AssemblyDocument()
DOC[0] = fall
fall.path = os.path.join(WORK, "Fall.icasm")
one, two = fall.place(stand, "Stand"), fall.place(cube, "Cube")
two.placement = c3.Placement([100.0, 0.0, 60.0], [0.0, 0.0, 0.0])
fall.rebuild()
study = mo.MotionStudy(floor=True, length=1.0, bounce="none")
got = mo.run(fall, study)
check("lands on the floor, level with the stand", abs(
    got.x[-1, 1, 2] - 15) < 0.1, got.x[-1, 1])
check("and it is told", any("Cube:1 meets the floor" in t
                            for t in got.lines()), got.lines())
two.placement = c3.Placement([22.0, 0.0, 60.0], [0.0, 0.0, 0.0])
fall.rebuild()
got = mo.run(fall, study)
check("on the stand it stays on the stand", abs(
    got.x[-1, 1, 2] - 25) < 0.1 and any("meets the ground" in t for t in got.lines()), (got.x[-1, 1],
                                                    got.lines()))
study = mo.MotionStudy(length=1.0)
study.add(mo.Item(kind=mo.SPRING, value="2", targets=[
    target(one, face(one, (0, 0, -1))), target(two, face(
        two, (0, 0, -1)))]))
two.placement = c3.Placement([100.0, 0.0, 60.0], [0.0, 0.0, 0.0])
fall.rebuild()
got = mo.run(fall, study)
check("a spring keeps it from falling for good", got.x[-1, 1, 2] > -200
      and got.pull.max() > 1, got.lines())

print("gears, limits and what is fixed together")
gears = AssemblyDocument()
DOC[0] = gears
gears.path = os.path.join(WORK, "Gears.icasm")
base, g1 = gears.place(stand, "Stand"), gears.place(rod, "One")
g2, rider = gears.place(rod, "Two"), gears.place(cube, "Rider")
gears.rebuild()
for g in (g1, g2):
    join(gears, c3.MATE, base, face(base, radius=5), g, face(g, radius=5))
    join(gears, c3.MATE, base, face(base, (0, 0, 1), 10), g,
         face(g, (0, 0, -1), 0), "0" if g is g1 else "30")
    join(gears, c3.ANGLE, base, face(base, (1, 0, 0)), g,
         face(g, (1, 0, 0)), "10")
gears.motions.append(MotionLink(id=99, kind="gear", driver=gears.constraints[
    2].id, driven=gears.constraints[5].id, ratio="-0.5", offset="15"))
said = gears.rebuild()
from inventcraft.core import rigid  # noqa: E402
rider.placement = c3.Placement([0.0, 0.0, 200.0], [0.0, 0.0, 0.0])
rigid.fix_together(gears, [g2.id, rider.id])
study = mo.MotionStudy(gravity=False, length=0.5, touching=False)
study.add(mo.Item(kind=mo.MOTOR, value="60", targets=[target(
    g1, face(g1, radius=5))]))
got = mo.run(gears, study)
i, j = got.body_of(g1.id), got.body_of(g2.id)
check("the second turns half as fast, the other way", abs(
    got.w[-1, j, 2] / got.w[-1, i, 2] + 0.5) < 1e-3, got.w[-1])
check("and what is fixed to it goes along", got.body_of(rider.id) == j,
      got.job.members)

asm, a, b = pendulum()
asm.constraints[2].low, asm.constraints[2].high = "-45", "60"
study = mo.MotionStudy(down=(0, -1, 0), length=1.5, bounce="none")
got = mo.run(asm, study)
turn = [math.degrees(math.atan2(p[1, 0], p[0, 0])) for p in (
    got.at(t)[b.id].matrix() for t in np.linspace(0, 1.5, 200))]
check("limits are stops, and it moves between them", max(turn) - min(turn)
      > 100 and max(turn) - min(turn) < 105.5, (min(turn), max(turn)))

study = mo.MotionStudy.from_dict(study.to_dict())
asm.studies = [study.to_dict()]
asm.save(asm.path)
back = AssemblyDocument.load(asm.path)
check("kept with the file", mo.studies_of(back)[0].to_dict()
      == study.to_dict() and not st.studies_of(back))

print("%d FAILED: %s" % (len(FAILS), FAILS) if FAILS else "all passed")
sys.stdout.flush()
os._exit(1 if FAILS else 0)
