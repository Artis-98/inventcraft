"""How often a load can come and go: the strength of the material against
Shigley's worked example, a bar whose stress is known by hand, welds
against their class, and what cannot be told said in words."""
import math
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import harness  # noqa: E402

harness.needs_mesher()
SRC = open(os.path.join(os.path.dirname(os.path.abspath(__file__)),
                        "test_simulation.py"), encoding="utf-8").read()
exec(compile(SRC[:SRC.index("\nprint(")], "test_simulation", "exec"))

from inventcraft.simulation import fatigue as fa  # noqa: E402

print("the strength itself")
KPSI = 6.894757
# Shigley 10th ed., example 6-2: 1050 hot rolled, 90 kpsi, polished
s = fa.strength(90 * KPSI, finish="none", sure=1.0)
check("it stands 45 kpsi for ever", near(s.limit / KPSI, 45, 0.001),
      s.limit / KPSI)
check("ten thousand times: 64.6 kpsi", near(s.at(1e4) / KPSI, 64.6, 0.01),
      s.at(1e4) / KPSI)
check("at 55 kpsi it lasts 77 500 times", near(float(s.times(55 * KPSI)),
                                               77500, 0.06),
      float(s.times(55 * KPSI)))
check("and there and back it is the same line", near(
    float(s.times(s.at(2e5))), 2e5, 1e-6))
check("a rough skin costs it", fa.strength(400, finish=fa.ROLLED).limit
      < fa.strength(400, finish=fa.MACHINED).limit
      < fa.strength(400, finish=fa.GROUND).limit)
# table 6-2 of the same: machined, 400 MPa: 4.51 x 400^-0.265 = 0.922
check("by as much as the book says", near(fa.strength(
    400, finish=fa.MACHINED, sure=1.0).limit, 200 * 0.922, 0.002))
al = fa.strength(310, kind="metal", finish="none", sure=1.0)
check("aluminium has no limit: it goes on losing", al.at(1e8) > al.at(5e8)
      and not al.ends)

print("a bar pulled")
bar = box((100, 10, 10))
A, SU = 100.0, materials.library().materials[STEEL].tensile_strength


def pulled(force, **more):
    study = st.Study(kind=st.FATIGUE, **more)
    item(bar, study, st.FRICTIONLESS, (0, 5, 5))
    item(bar, study, st.FRICTIONLESS, (50, 0, 5))
    item(bar, study, st.FRICTIONLESS, (50, 5, 0))
    item(bar, study, st.FORCE, (100, 5, 5), value=str(force),
         direction=(1, 0, 0))
    return study, st.run(bar, study)


# as thick as four times its volume over its skin
thick = 4 * 100 * 10 * 10 / (2 * 100 + 4 * 1000)
s = fa.strength(SU, kind="steel", finish=fa.MACHINED, thick=thick)
study, got = pulled(22000, cycle="back")
want = float(s.times(220.0))
check("back and forth, as many times as by hand", near(
    got.worst["times"], want, 0.02) and want < 1e6,
      (got.worst["times"], want))
check("and it says it is not enough", got.lines()[0].startswith(
    "It cracks after about") and got.worst["margin"] < 1, got.lines())
check("by how much the load must come down", near(
    got.worst["margin"], s.at(1e6) / 220.0, 0.01), got.worst["margin"])
_, half = pulled(22000, cycle="off")
check("on and off is half as bad, less what the pull takes", near(
    half.worst["margin"], 1 / (110 / s.at(1e6) + 110 / SU), 0.01),
      half.worst["margin"])
_, less = pulled(22000 * got.worst["margin"] * 0.99, cycle="back")
check("brought down to that it lasts", less.worst["margin"] >= 1
      and "It lasts" in less.lines()[0], less.lines()[:3])
_, squeezed = pulled(-22000, cycle="off")
check("squeezed instead it lasts longer", squeezed.worst["margin"]
      > half.worst["margin"] * 1.2)
_, weld = pulled(18000, cycle="off", finish=fa.WELDED)
check("a weld: two million times its class over the range, cubed", near(
    weld.worst["times"], 2e6 * (90 / 180) ** 3, 0.03), weld.worst["times"])
_, over = pulled(30000)
check("past yield it says so", over.worst["yields"] and any(
    "bends it for good" in t for t in over.lines()))
check("kept with the study", st.Study.from_dict(study.to_dict()).to_dict()
      == study.to_dict() and study.to_dict()["cycle"] == "back")
shown = st.bands(got, "life")
check("the colours are read as times", "thousand" in shown.words(shown.low),
      shown.words(shown.low))

print("a hole draws it")
plate = box((120, 40, 5), hole=(60, 20, 5))
study = st.Study(kind=st.FATIGUE, cycle="off", fineness=1.5)
item(plate, study, st.FIXED, (0, 20, 2.5))
item(plate, study, st.FORCE, (120, 20, 2.5), value="8000",
     direction=(1, 0, 0))
got = st.run(plate, study)
x, y, _z = got.worst["at"]
check("it cracks beside the hole, not at the wall", abs(x - 60) < 2
      and 4 < abs(y - 20) < 7, got.worst["at"])
print("    " + "\n    ".join(got.lines()))

print("what cannot be told")
nothing = box((10, 10, 10), material="Generic")
study = st.Study(kind=st.FATIGUE)
item(nothing, study, st.FIXED, (0, 5, 5))
item(nothing, study, st.FORCE, (10, 5, 5))
try:
    st.run(nothing, study)
    check("no strength on record is said", False)
except st.StudyError as exc:
    check("no strength on record is said", "material" in str(exc), str(exc))

print("%d FAILED: %s" % (len(FAILS), FAILS) if FAILS else "all passed")
sys.stdout.flush()
os._exit(1 if FAILS else 0)
