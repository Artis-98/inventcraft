"""Joints in an assembly: each leaves its own motion free and nothing else,
stops at its limits, is dragged and driven, and is the same thing to the
motion study."""
import math
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402,F401
import numpy as np  # noqa: E402

from inventcraft.core import asmtools, kernel, rigid  # noqa: E402
from inventcraft.core import constraints3d as c3  # noqa: E402
from inventcraft.core.assembly import (AssemblyConstraint,  # noqa: E402
                                       AssemblyDocument)
from inventcraft.core.document import Document  # noqa: E402
from inventcraft.core.features import CUT, PrimitiveFeature  # noqa: E402
from inventcraft.simulation import motion as mo  # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if not cond else ""))
    if not cond:
        FAILS.append(name)


WORK = tempfile.mkdtemp(prefix="ic-joints-")


def part(name, *some):
    d = Document()
    for kind, a, b, c, at, op in some:
        f = PrimitiveFeature()
        f.kind, f.a, f.b, f.c = kind, str(a), str(b), str(c)
        f.origin = tuple(str(v) for v in at)
        if op:
            f.operation = op
        d.add_feature(f)
    d.material = "Steel, mild"
    d.rebuild()
    return d.save(os.path.join(WORK, name + ".icpart"))


def shape_of(o, way=None, radius=None, ball=False):
    for f in kernel.faces(o.shape):
        frame = c3.frame_from_shape(f)
        if frame is None:
            continue
        if ball and frame.kind == c3.POINT:
            return f
        if radius is not None and frame.kind in c3.AXIAL \
                and abs(frame.radius - radius) < 1e-6:
            return f
        if way is not None and frame.kind == c3.PLANE and np.dot(
                frame.direction, way) > 0.999:
            return f
    raise AssertionError("no such face")


plate = part("plate", ("box", 100, 60, 10, (0, 0, 0), None),
             ("cylinder", 5, 30, 0, (20, 30, -5), CUT))
arm = part("arm", ("box", 80, 20, 8, (0, 0, 0), None),
           ("cylinder", 5, 30, 0, (10, 10, -5), CUT))
ball = part("ball", ("sphere", 10, 0, 0, (0, 0, 0), None))


def two(first=plate, second=arm, at=(5.0, 7.0, 60.0), turn=(0.2, 0.1, 0.4)):
    d = AssemblyDocument()
    a, b = d.place(first), d.place(second)
    a.grounded, b.grounded = True, False
    b.placement.position, b.placement.rotation = list(at), list(turn)
    d.rebuild()
    return d, a, b


def join(d, kind, a, fa, b, fb, **more):
    c = AssemblyConstraint(kind=kind, a=d.attach(a, "face", fa),
                           b=d.attach(b, "face", fb),
                           loose=kind in c3.VALUED, **more)
    if "flip" not in more:
        c.flip = asmtools.nearer_flip(d, c)
    d.add_constraint(c)
    return c, d.resolve()


UP, DOWN = (0, 0, 1), (0, 0, -1)
print("what each leaves free")
for kind, free in ((c3.RIGID, 0), (c3.HINGE, 1), (c3.SLIDER, 1),
                   (c3.CYLINDER, 2), (c3.PLANAR, 3), (c3.BALL, 3)):
    d, a, b = two()
    c, report = join(d, kind, a, shape_of(a, UP), b, shape_of(b, DOWN))
    check("%s: %d free" % (kind, free), report.ok and report.dof == free,
          (report.ok, report.dof, report.message))
    fa, fb = d.world_frame(c.a), d.world_frame(c.b)
    gap = np.subtract(fb.origin, fa.origin)
    if kind in (c3.RIGID, c3.HINGE, c3.BALL):
        check("  its points meet", np.linalg.norm(gap) < 1e-4, gap)
    if kind != c3.BALL:
        check("  face to face", np.dot(fa.direction, fb.direction)
              < -1 + 1e-6)

print("a hinge on two holes")
d, a, b = two(turn=(0.1, 0.0, 0.5))
c, report = join(d, c3.HINGE, a, shape_of(a, radius=5), b,
                 shape_of(b, radius=5), gap="9")
check("the holes line up", report.ok and report.dof == 1, report)
check("the arm stays the way up it was", b.placement.matrix()[2, 2] > 0.999)
check("nine apart", abs(b.placement.position[2] + 4 - 5 - 9) < 1e-4,
      b.placement.position)
now = asmtools.present_value(d, c)
check("its turn starts at nought", abs(now) < 1e-4, now)
check("and it says it is free", "free to move" in c.summary(), c.summary())
c.low, c.high = "-30", "45"
d.begin_drag(b.id)


def dragged(turns):
    want = b.placement.rotated((0, 0, math.radians(turns)),
                               d.world_frame(c.a).origin)
    d.drag_to(b.id, want)
    return asmtools.present_value(d, c)


check("dragged 20 degrees it goes 20", abs(dragged(20) - 20) < 0.05,
      asmtools.present_value(d, c))
check("dragged on past 45 it stops at 45", abs(dragged(60) - 45) < 0.05,
      asmtools.present_value(d, c))
report = d.resolve()
check("against its stop it is still one free",
      report.ok and report.dof == 1, report.message)
check("and back the other way it stops at minus 30",
      abs(dragged(-110) + 30) < 0.05, asmtools.present_value(d, c))
stood = [list(b.placement.position), list(b.placement.rotation)]
steps = asmtools.drive(d, c.id, 0, 90, 9)
check("driven it goes to its limit and no further",
      abs(steps[-1].value - 45) < 1e-6 and not any(s.unmet for s in steps))
check("driving puts it back, free as it was", c.loose and np.allclose(
    stood[0], b.placement.position) and np.allclose(
        stood[1], b.placement.rotation))
c.loose, c.offset, c.low, c.high = False, "90", "", ""
report = d.resolve()
check("set to 90 it stands at 90 and nothing is free",
      report.dof == 0 and abs(asmtools.present_value(d, c) - 90) < 1e-4,
      (report.dof, asmtools.present_value(d, c)))

print("a slider")
d, a, b = two()
c, report = join(d, c3.SLIDER, a, shape_of(a, UP), b, shape_of(b, DOWN),
                 low="0", high="25")
check("it is stopped inside its limits", report.ok and -1e-5 <=
      asmtools.present_value(d, c) <= 25 + 1e-5,
      asmtools.present_value(d, c))
before = b.placement.matrix()
d.begin_drag(b.id)
d.drag_to(b.id, b.placement.translated((30, 0, 300)))
check("dragged off it slides to its stop and does not turn",
      abs(asmtools.present_value(d, c) - 25) < 1e-4
      and np.allclose(before, b.placement.matrix(), atol=1e-4))

print("a ball in its socket")
d, a, b = two(second=ball)
c, report = join(d, c3.BALL, a, shape_of(a, radius=5), b,
                 shape_of(b, ball=True))
check("the ball's centre is taken", c.b.frame.kind == c3.POINT
      and abs(c.b.frame.radius - 10) < 1e-9, c.b.frame)
check("it sits there and turns every way", report.ok and report.dof == 3)

print("kept in the file, and in a group fixed together")
d, a, b = two()
c, _ = join(d, c3.HINGE, a, shape_of(a, radius=5), b, shape_of(b, radius=5),
            gap="2", low="-10", high="80")
again = AssemblyConstraint.from_dict(c.to_dict())
check("read back the same", again.to_dict() == c.to_dict()
      and again.loose and again.gap == "2" and again.across == c.across)
extra = d.place(arm)
extra.placement.position = [200.0, 0, 0]
d.rebuild()
rigid.fix_together(d, [extra.id, b.id])
report = d.resolve()
check("moved with its group it is still a hinge", report.ok
      and report.dof == 1, (report.ok, report.dof))
check("and still turned as it was", abs(asmtools.present_value(d, c)) < 0.01,
      asmtools.present_value(d, c))

print("one joint that turns another")
d, a, b = two()
c1, _ = join(d, c3.HINGE, a, shape_of(a, radius=5), b, shape_of(b, radius=5))
e = d.place(arm)
e.placement.position = [60.0, 5.0, 40.0]
e.grounded = False
d.rebuild()
c2, _ = join(d, c3.HINGE, a, shape_of(a, UP), e, shape_of(e, DOWN))
asmtools.add_motion(d, "gear", c1.id, c2.id, "-0.5")
steps = asmtools.drive(d, c1.id, 0, 40, 2)
for o in d.active():
    o.placement = steps[-1].placements[o.id]
check("a gear between two hinges", abs(asmtools.present_value(d, c2) + 20)
      < 0.01, asmtools.present_value(d, c2))

print("in the motion study")
d, a, b = two(turn=(0, 0, 0.0))
c, _ = join(d, c3.HINGE, a, shape_of(a, radius=5), b, shape_of(b, radius=5),
            gap="9")
study = mo.MotionStudy(down=(0.0, -1.0, 0.0), length=1.0)
study.touching = False
some, holding = mo.can_move(d, study)
check("the arm can move", some == {b.id}, (some, holding))


def swung():
    """The most it turns, and how far it leaves its plane."""
    got = mo.run(d, study)
    turned = [np.degrees(np.arccos(np.clip((np.trace(
        got.R[0, 1].T @ R[1]) - 1) / 2, -1, 1))) for R in got.R]
    return float(max(turned)), float(np.ptp(got.x[:, 1, 2]))


most, off = swung()
check("let go sideways it swings", most > 60, most)
check("without leaving its plane", off < 0.01, off)
c.low, c.high = "-20", "20"
d.resolve()
most, off = swung()
check("with limits it swings to its stop", 19 < most < 21, most)
c.low = c.high = ""
c.loose, c.offset = False, "0"
d.resolve()
some, holding = mo.can_move(d, study)
check("set to a value it holds, and is what to let go of",
      not some and holding == [c.id], (some, holding))
study.let_go = [c.id]
most, off = swung()
check("let go of it is still a hinge", most > 60 and off < 0.01,
      (most, off))

print("\n%s" % ("ALL PASSED" if not FAILS else "FAILED: %s" % FAILS))
sys.exit(bool(FAILS))
