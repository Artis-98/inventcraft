"""One mate on a loose part brings it in square, not twisted on the face it
comes to lie on; and what is in place already is not touched.

The solver stops at the first place that meets a constraint, and one mate
leaves the turn about the face open: a part a quarter or a half turn away
came out anything up to thirty degrees askew.
"""
import math
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402,F401

from inventcraft.core import constraints3d as c3  # noqa: E402
from inventcraft.core import kernel, placing  # noqa: E402
from inventcraft.core.assembly import (AssemblyConstraint,  # noqa: E402
                                       AssemblyDocument)
from inventcraft.core.document import Document  # noqa: E402
from inventcraft.core.features import PrimitiveFeature  # noqa: E402

FAILS = []
WORK = tempfile.mkdtemp(prefix="ic_square_")
WAYS = {"end": (1, 0, 0), "other end": (-1, 0, 0), "side": (0, 1, 0),
        "other side": (0, -1, 0), "top": (0, 0, 1), "underside": (0, 0, -1)}


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + ("  " + str(extra) if extra != "" and not cond else ""))
    if not cond:
        FAILS.append(name)


def box(name, a, b, c):
    doc = Document()
    doc.add_feature(PrimitiveFeature(kind="box", a=str(a), b=str(b),
                                     c=str(c)))
    doc.rebuild()
    return doc.save(os.path.join(WORK, name + ".icpart"))


def flat(shape, way):
    held = [(f, c3.frame_from_shape(f)) for f in kernel.faces(shape)]
    return next(f for f, fr in held if sum(
        p * q for p, q in zip(fr.direction, way)) > 0.99)


def mated(asm, kind, one, way, other, there, turned=False, flip=False):
    ends = [placing.picked_end(o.id, o.shape, flat(o.shape, w))
            for o, w in ((one, way), (other, there))]
    c = AssemblyConstraint(kind=kind, flip=flip)
    c.a, c.b = reversed(ends) if turned else ends
    asm.add_constraint(c)
    asm.resolve()
    return c


def size(o):
    b = kernel.exact_bounding_box(o.placed())
    return [round(b[i + 3] - b[i], 3) for i in range(3)], round(b[2], 3)


BLOCK, CUP = box("block", 100, 60, 40), box("cup", 24, 16, 10)


def pair(count=1):
    asm = AssemblyDocument()
    asm.path = os.path.join(WORK, "Rig.icasm")
    asm.place(BLOCK)
    for _ in range(count):
        asm.place(CUP)
    for i, o in enumerate(asm.occurrences):
        o.grounded = i == 0
    asm.resolve()
    return asm


wide = {"end": [10, 16, 24], "side": [24, 10, 16], "top": [24, 16, 10]}
wide.update({"other end": wide["end"], "other side": wide["side"],
             "underside": wide["top"]})
for turned in (False, True):
    for name, way in WAYS.items():
        asm = pair()
        c = mated(asm, c3.MATE, asm.occurrences[1], way, asm.occurrences[0],
                  (0, 0, 1), turned)
        got = size(asm.occurrences[1])
        # a half turn may be made about either side: both are square
        check("its %s on the block%s: square" % (
            name, ", the block picked first" if turned else ""),
            not c.error and got == (wide[name], 40.0), (got, c.error))

print("on a part that is itself held, and leaning")
asm = pair(2)
base, first, second = asm.occurrences
base.placement = placing.start_of((5, 6, 7), (20, 30, 40))
mated(asm, c3.MATE, first, WAYS["end"], base, (0, 0, 1))
was = first.placement.matrix().copy()
c = mated(asm, c3.MATE, second, WAYS["side"], first, (0, 1, 0))
got = second.placement.matrix()
least = math.acos(-float(first.placement.matrix()[1, 1]))
turn = math.acos(max(-1.0, min(1.0, (float(got.trace()) - 1.0) / 2.0)))
check("the second is turned as little as lies it on the first",
      not c.error and abs(turn - least) < 1e-6,
      (c.error, math.degrees(turn), math.degrees(least)))
check("which has not turned", abs(
    first.placement.matrix() - was).max() < 1e-6)

print("a flip a mate does not look at changes nothing")
for kind in (c3.MATE, c3.FLUSH):
    ways = []
    for flip in (False, True):
        asm = pair()
        cup = asm.occurrences[1]
        c = mated(asm, kind, cup, WAYS["end"], asm.occurrences[0],
                  (0, 0, 1), flip=flip)
        first = cup.placement.matrix().copy(), list(cup.placement.position)
        asm.rebuild()
        ways.append(first)
        check("%s, flip %s: built again it stays" % (kind, flip),
              not c.error and abs(cup.placement.matrix() - first[0]).max()
              < 1e-9 and max(abs(p - q) for p, q in zip(
                  cup.placement.position, first[1])) < 1e-9)
    check("%s: the same with and without" % kind,
          abs(ways[0][0] - ways[1][0]).max() < 1e-9)

print("what is in place stays there")
asm = pair()
cup = asm.occurrences[1]
c = mated(asm, c3.MATE, cup, WAYS["end"], asm.occurrences[0], (0, 0, 1))
turn = c3.rotation_matrix((0.0, 0.0, 0.3))
cup.placement = c3.Placement(cup.placement.position, [
    float(v) for v in c3.rotation_vector(turn @ cup.placement.matrix())])
asm.resolve()
put = list(cup.placement.position) + list(cup.placement.rotation)
path = asm.save(asm.path)
again = AssemblyDocument.load(path)
again.resolve()
o = again.occurrences[1]
check("turned by hand on its face and opened again, it is where it was", max(
    abs(p - q) for p, q in zip(put, list(o.placement.position)
                               + list(o.placement.rotation))) < 1e-9, put)

print("FAILED: %s" % FAILS if FAILS else "ALL PASSED")
sys.exit(1 if FAILS else 0)
