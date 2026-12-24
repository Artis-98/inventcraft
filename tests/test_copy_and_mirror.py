"""Copies that keep the constraints between them, and mirror images held as
their originals are held, the other way about."""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402,F401
import numpy as np  # noqa: E402

from inventcraft.core import asmcopy, asmtools, kernel  # noqa: E402
from inventcraft.core import constraints3d as c3  # noqa: E402
from inventcraft.core.assembly import (AssemblyConstraint,  # noqa: E402
                                       AssemblyDocument)
from inventcraft.core.document import Document  # noqa: E402
from inventcraft.core.features import CUT, PrimitiveFeature  # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if not cond else ""))
    if not cond:
        FAILS.append(name)


WORK = tempfile.mkdtemp(prefix="ic-copy-")


def part(name, *some):
    d = Document()
    for kind, a, b, c, at, op in some:
        f = PrimitiveFeature()
        f.kind, f.a, f.b, f.c = kind, str(a), str(b), str(c)
        f.origin = tuple(str(v) for v in at)
        if op:
            f.operation = op
        d.add_feature(f)
    d.rebuild()
    return d.save(os.path.join(WORK, name + ".icpart"))


def face(o, way=None, at=None, radius=None, near=None):
    best = None
    for f in kernel.faces(o.shape):
        frame = c3.frame_from_shape(f)
        if frame is None:
            continue
        if radius is not None:
            if frame.kind not in c3.AXIAL or abs(frame.radius - radius) > 1e-6:
                continue
        elif frame.kind != c3.PLANE or np.dot(frame.direction, way) < 0.999 \
                or at is not None and abs(np.dot(frame.origin, way) - at) \
                > 1e-6:
            continue
        far = 0 if near is None else np.linalg.norm(
            np.subtract(frame.origin, near))
        if best is None or far < best[0]:
            best = (far, f)
    assert best, "no such face"
    return best[1]


# a frame the same on both sides of X = 0, with a hole through each end; a
# bracket that is not its own mirror image; a wheel that is
frame = part("Frame", ("box", 200, 40, 10, (-100, -20, 0), None),
             ("cylinder", 5, 30, 0, (-80, 0, -5), CUT),
             ("cylinder", 5, 30, 0, (80, 0, -5), CUT))
bracket = part("Bracket", ("box", 60, 20, 6, (0, -10, 0), None),
               ("box", 10, 10, 30, (50, 0, 6), None),
               ("cylinder", 5, 30, 0, (12, 0, -5), CUT),
               ("cylinder", 3, 30, 0, (40, -4, -5), CUT))
wheel = part("Wheel", ("cylinder", 15, 8, 0, (0, 0, 0), None),
             ("cylinder", 3, 30, 0, (0, 0, -5), CUT))


def join(d, kind, a, fa, b, fb, **more):
    c = AssemblyConstraint(kind=kind, a=d.attach(a, "face", fa),
                           b=d.attach(b, "face", fb), **more)
    if kind in c3.JOINTS:
        c.flip = asmtools.nearer_flip(d, c)
    return d.add_constraint(c)


def bench(joints=False):
    d = AssemblyDocument()
    d.path = os.path.join(WORK, "Bench.icasm")
    a, b, w = d.place(frame), d.place(bracket), d.place(wheel)
    a.grounded, b.grounded, w.grounded = True, False, False
    b.placement.position = [70.0, 0.0, 12.0]
    w.placement.position = [120.0, 0.0, 40.0]
    d.rebuild()
    hole = face(a, radius=5, near=(80, 0, 5))
    if joints:
        join(d, c3.HINGE, a, hole, b, face(b, radius=5), loose=True, gap="8",
             low="-20", high="50")
        d.resolve()
        join(d, c3.HINGE, b, face(b, radius=3), w, face(w, radius=3),
             loose=True, gap="7")
    else:
        join(d, c3.MATE, a, hole, b, face(b, radius=5))
        join(d, c3.MATE, a, face(a, (0, 0, 1)), b, face(b, (0, 0, -1)),
             offset="0")
        join(d, c3.ANGLE, a, face(a, (1, 0, 0)), b, face(b, (1, 0, 0)),
             offset="25", about=[0.0, 0.0, 1.0])
        d.resolve()
        join(d, c3.MATE, b, face(b, radius=3), w, face(w, radius=3))
        join(d, c3.MATE, b, face(b, (0, 0, 1), 6), w, face(w, (0, 0, -1)),
             offset="1.5")
    said = d.rebuild()
    assert said.ok, said.message
    return d, a, b, w


def mirror_image(d, old, new):
    """Whether the new bodies are the old ones mirrored about X = 0."""
    from OCP.BRepBuilderAPI import BRepBuilderAPI_Transform
    from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt, gp_Trsf
    turn = gp_Trsf()
    turn.SetMirror(gp_Ax2(gp_Pnt(0, 0, 0), gp_Dir(1, 0, 0)))
    for i, k in zip(old, new):
        a = BRepBuilderAPI_Transform(d.occurrence(i).placed(), turn,
                                     True).Shape()
        b = d.occurrence(k).placed()
        v = kernel.volume(a)
        if abs(asmtools._common_volume(a, b) - v) > 1e-3 * v:
            return False
    return True


print("copies with the constraints between them")
d, a, b, w = bench()
made = asmcopy.copy_components(d, [b.id, w.id], 2,
                               asmcopy.beside(d, [b.id, w.id]))
check("two copies of two", len(made) == 4)
check("each with the two constraints between bracket and wheel",
      len(d.constraints) == 5 + 4, [c.name for c in d.constraints])
check("each with a name of its own",
      len({c.name for c in d.constraints}) == len(d.constraints),
      [c.name for c in d.constraints])
stood = {i: list(d.occurrence(i).placement.position) for i in made}
said = d.rebuild()
check("they stand where they were put", said.ok and all(np.allclose(
    stood[i], d.occurrence(i).placement.position, atol=1e-3) for i in made),
    said.message)
one, wheel1 = d.occurrence(made[0]), d.occurrence(made[1])
d.begin_drag(wheel1.id)
d.drag_to(wheel1.id, wheel1.placement.translated((0, 0, 30)))
check("a copied wheel is held to its copied bracket",
      abs(wheel1.placement.position[2] - stood[made[1]][2]) < 1e-3)
free = asmcopy.copy_components(d, [b.id, w.id], 1, (0, 300, 0), keep=False)
check("without them, nothing is tied", not asmcopy.between(d, free))

print("carried to another assembly")
d.params.set_expression("lift", "1.5") if "lift" in [
    p.name for p in d.params] else d.params.add("lift", "1.5")
d.constraints[4].offset = "lift"
held = asmcopy.ties(d, [b.id, w.id])
other = AssemblyDocument()
x, y = other.place(bracket), other.place(wheel)
x.placement, y.placement = b.placement.copy(), w.placement.copy()
other.rebuild()
n = asmcopy.tie(other, held, {b.id: x.id, w.id: y.id})
said = other.rebuild()
check("the constraints come along", n == 2 and said.ok and not said.errors,
      (n, said.message))
check("a parameter not there is the number it was",
      other.constraints[1].offset == "1.5", other.constraints[1].offset)

for joints in (False, True):
    print("mirrored, held by %s" % ("joints" if joints else "constraints"))
    d, a, b, w = bench(joints)
    if joints:
        d.begin_drag(b.id)
        d.drag_to(b.id, b.placement.rotated(
            (0, 0, np.radians(30)), d.world_frame(d.constraints[0].a).origin))
        d.resolve()
        d.begin_drag(w.id)
        d.rebuild()
    before = len(d.constraints)
    lost = []
    made = asmtools.mirror_components(d, [b.id, w.id], (0, 0, 0), (1, 0, 0),
                                      WORK, keep=True, lost=lost)
    check("every constraint made again", len(d.constraints) == 2 * before
          and not lost, (len(d.constraints), lost))
    stood = {i: d.occurrence(i).placement.copy() for i in made}
    said = d.rebuild()
    check("they all hold", said.ok and not said.errors, said.message)
    for i in made:
        now, was = d.occurrence(i).placement, stood[i]
        check("  nothing moves: %s" % d.occurrence(i).label, np.allclose(
            now.position, was.position, atol=2e-3) and np.allclose(
                now.matrix(), was.matrix(), atol=1e-4),
            (now.position, was.position))
    check("the mirror image of what is there", mirror_image(
        d, [b.id, w.id], made))
    check("the mirrored bracket hangs in the frame's other hole", any(
        {c.a.occurrence, c.b.occurrence} == {a.id, made[0]}
        for c in d.constraints))
    if not joints:
        d.constraints[2].offset = d.constraints[before + 2].offset = "70"
        said = d.rebuild()
        check("turned alike, they are still mirror images", said.ok
              and mirror_image(d, [b.id, w.id], made), said.message)
    else:
        d2 = d.constraints[before]
        check("the stops change sides", (float(d2.low), float(d2.high))
              in ((-50.0, 20.0), (-20.0, 50.0)), (d2.low, d2.high))
        was = asmtools.present_value(d, d.constraints[0])
        now = asmtools.present_value(d, d2)
        check("it is turned as far the other way", abs(abs(now) - abs(was))
              < 0.05, (was, now))
        d.constraints[0].loose = d2.loose = False
        d.constraints[0].offset = "50"
        d2.offset = "-50" if float(d2.low) == -50 else "50"
        said = d.rebuild()
        frames = [d.world_frame(c.a).origin for c in (
            d.constraints[1], d.constraints[before + 1])]
        check("at their stops they are still mirror images", said.ok
              and abs(frames[0][0] + frames[1][0]) < 1e-3
              and abs(frames[0][1] - frames[1][1]) < 1e-3, frames)

print("a link between two that are mirrored")
d, a, b, w = bench(True)
asmtools.add_motion(d, "gear", d.constraints[0].id, d.constraints[1].id, "2")
asmtools.mirror_components(d, [b.id, w.id], (0, 0, 0), (1, 0, 0), WORK,
                           keep=True)
check("comes along", len(d.motions) == 2 and d.motions[1].driver
      == d.constraints[2].id and d.motions[1].ratio == "2",
      [m.to_dict() for m in d.motions])

print("what has nothing to go to is said")
d, a, b, w = bench()
lost = []
made = asmtools.mirror_components(d, [b.id], (0, 0, 0), (0, 1, 0), WORK,
                                  keep=True, lost=lost)
check("about another plane the hole is its own mirror image",
      d.constraints[0].name not in lost and d.rebuild().ok, lost)
check("only the wheel that stayed has no place on it", sorted(lost)
      == sorted(c.name for c in d.constraints[3:5]), lost)
d, a, b, w = bench()
lost = []
made = asmtools.mirror_components(d, [b.id], (30, 0, 0), (1, 0, 0), WORK,
                                  keep=True, lost=lost)
check("about a plane off the middle there is no hole to go to",
      d.constraints[0].name in lost and d.rebuild().ok, lost)

print("\n%s" % ("ALL PASSED" if not FAILS else "FAILED: %s" % FAILS))
sys.exit(bool(FAILS))
