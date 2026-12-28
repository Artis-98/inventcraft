"""A cut that takes nothing says so, also where it tidies the faces.

On a bent sheet the empty cut made flat faces lying side by side one, and
fewer faces were taken for something cut away: no word about it.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402,F401

from inventcraft.core import features as F, kernel  # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + ("  " + ascii(extra) if extra != "" and not cond else ""))
    if not cond:
        FAILS.append(name)


class Held:
    def __init__(self, shape):
        self.shape = shape


class Build:
    """As much of a rebuild as a cut asks for."""

    def __init__(self, before, after):
        self.live, self.after, self.log = [Held(before)], after, []

    def apply(self, *_a, **_k):
        self.live = [Held(self.after)]


class Step:
    name, id = "Cut", 1


box = kernel.box(40, 40, 20)
# the same block with two of its sides in two pieces each
halves = kernel.boolean(kernel.box(40, 40, 8), kernel.box(
    40, 40, 12, (0, 0, 8)), "join", unify=False) if "unify" in \
    kernel.boolean.__code__.co_varnames else None
if halves is None:
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Fuse
    halves = kernel.explore(BRepAlgoAPI_Fuse(kernel.box(40, 40, 8), kernel.box(
        40, 40, 12, (0, 0, 8))).Shape(), kernel.TopAbs_SOLID)[0]
check("the block in pieces has more faces", len(kernel.faces(halves)) > 6,
      len(kernel.faces(halves)))
for name, before, after, took in (
        ("nothing taken", box, box.Located(box.Location()), False),
        ("nothing taken, faces made one", halves, box, False),
        ("a hole", box, kernel.boolean(
            box, kernel.box(5, 5, 50, (10, 10, -10)), "cut"), True),
        ("a corner off, faces made one", halves, kernel.box(40, 40, 19),
         True)):
    build = Build(before, after)
    got = F._apply_checked(build, Step(), None, F.CUT)
    check(name, got == took, got)
    check(name + ": said" if not took else name + ": no word",
          bool(build.log) != took, build.log)

print("FAILED: %s" % FAILS if FAILS else "ALL PASSED")
sys.exit(1 if FAILS else 0)
