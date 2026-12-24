"""Bent past yield: a bar in pure bending against the textbook, what stays
when the load is off, and when it gives way."""
import os
import shutil
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import harness  # noqa: E402

harness.needs_mesher()
SRC = open(os.path.join(os.path.dirname(os.path.abspath(__file__)),
                        "test_simulation.py"), encoding="utf-8").read()
exec(compile(SRC[:SRC.index("\nprint(")], "test_simulation", "exec"))

from types import SimpleNamespace  # noqa: E402

from OCP.BRep import BRep_Builder  # noqa: E402
from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox  # noqa: E402
from OCP.gp import gp_Pnt  # noqa: E402
from OCP.TopoDS import TopoDS_Compound  # noqa: E402

L, H, B = 100.0, 10.0, 6.0
Y = materials.library().materials[STEEL].yield_strength
FIRST = Y * B * H * H / 6 / 1000            # N m, where it begins to yield
# it is turned by a block on its end that never yields: the push of a
# moment is spread as in a bar that springs, which would crush the end
whole, make = TopoDS_Compound(), BRep_Builder()
make.MakeCompound(whole)
some = [BRepPrimAPI_MakeBox(gp_Pnt(a, 0, 0), gp_Pnt(b, B, H)).Shape()
        for a, b in ((0, L), (L, L + 10))]
for one in some:
    make.Add(whole, one)
bar = SimpleNamespace(
    shape=whole, material=STEEL, params=None, title="t",
    bodies=[SimpleNamespace(name="Bar", shape=some[0], material=STEEL),
            SimpleNamespace(name="End", shape=some[1], material="Generic")])


def turned(times, soft=True, kind="bent", fine=1.5):
    s = st.Study(kind=st.PERMANENT if kind == "bent" else st.STRESS,
                 fineness=fine)
    item(bar, s, st.FRICTIONLESS, (0, B / 2, H / 2))
    item(bar, s, st.FIXED, (0, B / 2, 0), what="edge")
    s.items[-1].kind = st.FIXED
    item(bar, s, st.MOMENT, (L + 10, B / 2, H / 2), value=str(times * FIRST),
         direction=(0, 1, 0))
    folder = tempfile.mkdtemp(prefix="ic_bend_")
    try:
        job = st.prepare(bar, s, folder)
        if soft:
            for b in job.data["bodies"]:
                b["harden"] = 0.0
        return st.solve(job, s)
    finally:
        shutil.rmtree(folder, ignore_errors=True)


def curve(got, u):
    """How much the middle of the bar is curved, 1/mm."""
    x = got.x
    on = (np.abs(x[:, 2] - H / 2) < H * 0.2) & (x[:, 0] > 25) & (
        x[:, 0] < 75)
    return 2 * np.polyfit(x[on, 0], u[on, 2], 2)[0]


print("a bar turned past yield")
spring = Y / (E * H / 2)                    # curvature where it begins
got = turned(1.25, fine=2.2)
want = spring / math.sqrt(3 - 2 * 1.25)
have = abs(curve(got, got.u))
check("curved as the textbook has it", near(have, want, 0.03),
      (have, want))
left = abs(curve(got, got.stays))
check("and as much stays", near(left, want - 1.25 * spring, 0.12),
      (left, want - 1.25 * spring))
check("it begins at a load 1.25 times smaller", near(
    got.summary["first"], 0.8, 0.07), got.summary["first"])
# the stress left at the outside: 1.25 yields less one, the other way
mid = (np.abs(got.x[:, 0] - 50) < 15) & (np.abs(got.x[:, 2] - H) < 1e-6)
check("the skin is left squeezed by a quarter of its strength", near(
    float(np.median(got.rest[mid])), 0.25 * Y, 0.12),
      float(np.median(got.rest[mid])))
print("    " + "\n    ".join(got.lines()))

print("not that far, and too far")
got = turned(0.6)
check("under yield nothing stays", got.summary["stays"] < 1e-6
      and "springs back" in got.lines()[0], got.lines())
plain = turned(0.6, kind="stress")
check("and it is as a stress study has it", near(
    got.summary["max_displacement"], plain.summary["max_displacement"],
    1e-4))
got = turned(1.7)
check("past one and a half times it folds up", got.summary["breaks"]
      and 0.8 < got.summary["held"] < 0.91, (got.summary["held"],
                                              got.lines()[:2]))
got = turned(1.7, soft=False)
check("steel that grows stronger holds a bit more", got.summary["held"]
      > 0.88, got.lines()[:3])

print("%d FAILED: %s" % (len(FAILS), FAILS) if FAILS else "all passed")
sys.stdout.flush()
os._exit(1 if FAILS else 0)
