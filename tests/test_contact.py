"""Parts that only touch, and tightened bolts: what presses, rubs, slips
and lifts off, against what balance and the book say."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import harness  # noqa: E402

harness.needs_mesher()
SRC = open(os.path.join(os.path.dirname(os.path.abspath(__file__)),
                        "test_simulation.py"), encoding="utf-8").read()
exec(compile(SRC[:SRC.index("\nprint(")], "test_simulation", "exec"))

from types import SimpleNamespace  # noqa: E402

from OCP.BRep import BRep_Builder  # noqa: E402
from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut, BRepAlgoAPI_Fuse  # noqa: E402
from OCP.BRepPrimAPI import (  # noqa: E402
    BRepPrimAPI_MakeBox, BRepPrimAPI_MakeCylinder)
from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt  # noqa: E402
from OCP.TopoDS import TopoDS_Compound  # noqa: E402


def block(a, b):
    return BRepPrimAPI_MakeBox(gp_Pnt(*a), gp_Pnt(*b)).Shape()


def rod(r, z0, z1, x=0.0, y=0.0):
    return BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(x, y, z0), gp_Dir(0, 0, 1)),
                                    r, z1 - z0).Shape()


def cut(a, *tools):
    for t in tools:
        a = BRepAlgoAPI_Cut(a, t).Shape()
    return a


def fuse(a, b):
    return BRepAlgoAPI_Fuse(a, b).Shape()


def model(**parts):
    """Bodies by name, as a document has them."""
    whole, make = TopoDS_Compound(), BRep_Builder()
    make.MakeCompound(whole)
    for s in parts.values():
        make.Add(whole, s)
    return SimpleNamespace(
        shape=whole, material=STEEL, params=None, title="t",
        bodies=[SimpleNamespace(name=n.capitalize(), shape=s, material=STEEL)
                for n, s in parts.items()])


def why(doc, study):
    try:
        st.run(doc, study)
    except st.StudyError as exc:
        return str(exc)
    return ""


def joint(got, a, b):
    return next(j for j in got.summary["joints"]
                if {j["a"], j["b"]} == {a, b})


print("a block on a block")
two = model(low=block((0, 0, 0), (20, 20, 20)),
            top=block((0, 0, 20), (20, 20, 40)))


def pushed(side, up=0.0, **more):
    s = st.Study(kind=st.CONTACT, friction="0.2", **more)
    item(two, s, st.FIXED, (10, 10, 0))
    item(two, s, st.FORCE, (10, 10, 40), value="1000",
         direction=(0, 0, 1 if up else -1))
    if side:
        item(two, s, st.FORCE, (20, 10, 21 + 9), value=str(side),
             direction=(-1, 0, 0))
    return s


got = st.run(two, pushed(0))
j = joint(got, "Low", "Top")
check("all of the push goes through the joint", near(j["force"], 1000,
                                                     0.005), j)
check("and nothing rubs sideways in all", j["side"] < 5, j)
check("the floor takes it", near(got.summary["reactions"][0]["force"][2],
                                 1000, 0.005), got.summary["reactions"])
flat = got.pressure[(np.abs(got.x[:, 2] - 20) < 1e-6)]
check("pressed at about 2.5 MPa", 2.0 < np.median(flat) < 3.0,
      np.median(flat))
got = st.run(two, pushed(150))
j = joint(got, "Low", "Top")
check("friction of 0.2 holds 150 N", near(j["side"], 150, 0.01)
      and j["slips"] == 0, j)
check("not 250", "comes loose" in why(two, pushed(250)),
      why(two, pushed(250)))
check("nothing pulls it up", "comes loose" in why(two, pushed(0, 1)))
s = pushed(0, 1)
item(two, s, st.GLUED, (10, 10, 20))
got = st.run(two, s)
check("unless it is glued", near(
    got.summary["reactions"][0]["force"][2], -1000, 0.005)
    and not got.summary["joints"], got.summary)

print("a bolt through two plates")
hole = rod(4.5, -50, 50)
bolted = model(
    low=cut(block((-15, -15, -10), (15, 15, 0)), hole),
    top=cut(block((-15, -15, 0), (15, 15, 10)), hole),
    bolt=fuse(rod(4, -18, 10), rod(6.5, 10, 15)),
    nut=cut(rod(6.5, -16.5, -10), rod(4, -50, 50)))


def pulled(force, tight="10"):
    s = st.Study(kind=st.CONTACT)
    item(bolted, s, st.FIXED, [(-15, 0, -5), (15, 0, -5)])
    item(bolted, s, st.BOLT, (0, 0, -4), value=tight)
    if force:
        item(bolted, s, st.FORCE, [(-15, 0, 5), (15, 0, 5)],
             value=str(force), direction=(0, 0, 1))
    return st.run(bolted, s)


got = pulled(0)
b = got.summary["bolts"][0]
check("tightened to what was asked", near(b["loaded"], 10000, 0.002), b)
check("the plates are clamped as hard", near(
    joint(got, "Low", "Top")["force"], 10000, 0.01), got.summary["joints"])
check("and so is the plate under the head", near(
    joint(got, "Bolt", "Top")["force"], 10000, 0.01))
# in the shank, 10 kN over its 50.3 mm2
at = (np.linalg.norm(got.x[:, :2], axis=1) < 3) & (abs(got.x[:, 2]) < 3)
check("the shank is stretched at 199 MPa", near(
    float(np.median(got.stress[at][:, 2])), 10000 / (np.pi * 16), 0.04),
      float(np.median(got.stress[at][:, 2])))
check("the threads were found", any("screwed into Nut" in n for n in
                                    got.summary["notes"]),
      got.summary["notes"])
some = pulled(4000)
b, j = some.summary["bolts"][0], joint(some, "Low", "Top")
check("pulled at with 4 kN the bolt feels little of it",
      9900 < b["loaded"] < 11600, b)
check("the clamping gives way by the rest", near(
    b["loaded"] - 4000, j["force"], 0.02), (b, j))
much = pulled(16000)
b = much.summary["bolts"][0]
check("past what it was tightened to the bolt has it all", near(
    b["loaded"], 16000, 0.03), b)
print("    " + "\n    ".join(much.lines()))

print("a pin in a lug")
lug = model(lug=cut(block((-20, -15, 0), (60, 15, 10)), rod(5, -5, 15)),
            pin=rod(5, 0, 10))
s = st.Study(kind=st.CONTACT, friction="0")
item(lug, s, st.FIXED, [(0, 0, 0), (0, 0, 10)])
s.items[0].targets = [
    st.capture(lug, spot(lug.bodies[1].shape, "face", p))
    for p in ((0, 0, 0), (0, 0, 10))]
item(lug, s, st.FORCE, (60, 0, 5), value="2000", direction=(1, 0, 0))
got = st.run(lug, s)
j = joint(got, "Lug", "Pin")
check("the pin touches on one side only", 0.3 < j["closed"] < 0.6, j)
ring = np.abs(np.hypot(got.x[:, 0], got.x[:, 1]) - 5) < 1e-3
behind = ring & (got.x[:, 0] > 3)
front = ring & (got.x[:, 0] < -3)
check("on the side that is pulled", got.pressure[front].min() > 1
      and got.pressure[behind].max() < 1e-6,
      (got.pressure[front].min(), got.pressure[behind].max()))
check("and opens on the other", got.gap[behind].max() > 1e-4)

print("%d FAILED: %s" % (len(FAILS), FAILS) if FAILS else "all passed")
sys.stdout.flush()
os._exit(1 if FAILS else 0)
