"""Studio's timeline without the window: constraints animated inside their
limits, parameters, components slid and turned, exploded views, fades and
the camera; the assembly as it was afterwards, and kept in its file.
"""

import math
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402,F401

from inventcraft.bridge import ops                               # noqa: E402
from inventcraft.bridge.workspace import Workspace               # noqa: E402
from inventcraft.core import asmtools, explode, studio           # noqa: E402
from inventcraft.core.assembly import AssemblyDocument           # noqa: E402
from inventcraft.core.studio import Action, Player               # noqa: E402

FAILS = []
WORK = tempfile.mkdtemp(prefix="ic_studio_")


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if not cond else ""))
    if not cond:
        FAILS.append(name)


ws = Workspace()


def call(which, **kw):
    got = ops.OPS[which](ws, **kw)
    if isinstance(got, dict) and got.get("ok") is False:
        raise RuntimeError(got)
    return got


def part(name, *what):
    h = call("new_document")["doc"]
    call("build", doc=h, ops=list(what))
    path = os.path.join(WORK, name + ".icpart")
    call("save_document", doc=h, path=path)
    return path


def near(a, b, tol=1e-3):
    return all(abs(x - y) < tol for x, y in zip(a, b))


arm_file = part("Arm", {"op": "sketch", "id": "s", "plane": "XY",
                        "entities": [{"rect": {"center": [10, 0],
                                               "size": [30, 6]}}]},
                {"op": "extrude", "sketch": "$s", "distance": 5})
h = call("new_document", type="assembly")["doc"]
for _ in range(2):
    call("place_component", doc=h, file=arm_file)
doc = ws.get(h).document
base, arm = doc.occurrences
A, B = base.name, arm.name
call("constrain", doc=h, kind="mate", a=B + "/origin.Z", b=A + "/origin.Z")
call("constrain", doc=h, kind="flush", a=B + "/origin.XY",
     b=A + "/origin.XY", offset=0, name="Lift")
call("constrain", doc=h, kind="angle", a=B + "/origin.XZ",
     b=A + "/origin.XZ", angle=40, name="Turn")
turn = next(c for c in doc.constraints if c.name == "Turn")
lift = next(c for c in doc.constraints if c.name == "Lift")


def degrees(moment):
    m = moment.placements[arm.id].matrix()
    return math.degrees(math.atan2(m[1, 0], m[0, 0]))


def height(moment, oid=None):
    return moment.placements[oid or arm.id].position[2]


print("a constraint")
film = studio.new_animation(doc, length=5)
check("named and kept with the assembly", film.name == "Animation1"
      and doc.animations == [film])
film.add(Action(kind="constraint", target=str(turn.id), start=1, end=3,
                finish="90", speed="constant"))
before = (arm.placement.copy(), turn.offset)
doc.modified = False
with Player(doc, film) as play:
    got = [abs(degrees(play.at(t))) for t in (0, 1, 2, 3, 5)]
check("from where it stands, evenly, and held after",
      near(got, (40, 40, 65, 90, 90), 0.01), got)
check("the assembly is as it was", turn.offset == before[1]
      and near(arm.placement.position, before[0].position)
      and near(arm.placement.rotation, before[0].rotation)
      and not doc.modified)

print("limits")
turn.low, turn.high = "10", "70"
with Player(doc, film) as play:
    late = play.at(3)
check("stops at its limit and says so", abs(abs(degrees(late)) - 70) < 0.01
      and late.limited == ["Turn stops at its limit, 70"], late.limited)
check("and check says it beforehand",
      "Turn stops at its limit, 70" in studio.check(doc, film),
      studio.check(doc, film))
turn.low = turn.high = ""

print("one after another")
film.add(Action(kind="constraint", target=str(turn.id), start=3, end=4,
                finish="0", speed="constant"))
with Player(doc, film) as play:
    got = [abs(degrees(play.at(t))) for t in (2, 3.5, 4)]
    # out of order and back again is the same picture
    again = abs(degrees(play.at(2)))
check("the second goes on from the first", near(got, (65, 45, 0), 0.01), got)
check("scrubbed back it is the same", abs(again - 65) < 0.01, again)
film.actions[1].start = 2.5
check("two at once are pointed out", any("at once" in w for w in
                                         studio.check(doc, film)))
film.actions[1].start = 3
check("smooth starts slow, ends slow, meets in the middle",
      studio.eased(0.1) < 0.05 and studio.eased(0.9) > 0.95
      and abs(studio.eased(0.5) - 0.5) < 1e-9)

print("round and round")
spin = studio.new_animation(doc, "Spin", length=4)
spin.add(Action(kind="constraint", target="Turn", start=0, end=4,
                begin="0", finish="720", speed="constant"))
total, last = 0.0, None
with Player(doc, spin) as play:
    for i in range(41):
        at = degrees(play.at(i * 0.1))
        if last is not None:
            total += (at - last + 180) % 360 - 180
        last = at
check("two whole turns one way", abs(abs(total) - 720) < 0.1, total)
check("and no axis left behind", not turn.about, turn.about)

print("parameters, components, fades, exploded views")
doc.params.add("rise", "0")
lift.offset = "rise"
doc.rebuild()
mixed = studio.new_animation(doc, "Mixed", length=6)
mixed.add(Action(kind="parameter", target="rise", start=0, end=2,
                 finish="20", speed="constant"))
mixed.add(Action(kind="component", components=[arm.id], start=2, end=4,
                 finish="30", direction=[0, 0, 1], speed="constant"))
mixed.add(Action(kind="component", components=[base.id], motion="turn",
                 start=0, end=2, finish="180", speed="constant"))
mixed.add(Action(kind="fade", components=[base.id], start=4, end=6,
                 finish="0", speed="constant"))
with Player(doc, mixed) as play:
    half, two, four, five = (play.at(t) for t in (1, 2, 4, 5))
sign = 1 if height(two) > 0 else -1
check("a parameter lifts it", near((height(half) * sign, height(two) * sign),
                                   (10, 20)), (height(half), height(two)))
check("and it slides on from there", abs(height(four) - height(two) - 30)
      < 1e-3, (height(two), height(four)))
m = two.placements[base.id].matrix()
check("half a turn about the origin", abs(m[0, 0] + 1) < 1e-6
      and abs(m[1, 0]) < 1e-6, m)
check("half gone half way", abs(five.opacity[base.id] - 0.5) < 1e-9)
check("the parameter is back", doc.params["rise"].expression == "0"
      and near(arm.placement.position[2:], (0,)))
view = explode.ExplodedView("Out", [
    explode.Move(step=1, occurrences=[arm.id], direction=[0, 0, 1],
                 distance=40.0),
    explode.Move(step=2, occurrences=[base.id], direction=[0, 0, -1],
                 distance=40.0)])
doc.exploded.append(view)
apart = studio.new_animation(doc, "Apart", length=4)
apart.add(Action(kind="explode", target="Out", start=0, end=4, begin="0",
                 finish="100", speed="constant"))
with Player(doc, apart) as play:
    got = [(height(play.at(t)), height(play.at(t), base.id))
           for t in (0, 2, 4)]
check("the last step comes off first", near(sum(got, ()),
      (0, 0, 0, -40, 40, -40)), got)

print("the camera")
front = {"eye": [0, -100, 0], "at": [0, 0, 0], "up": [0, 0, 1],
         "scale": 100.0, "ortho": True}
side = {"eye": [100, 0, 0], "at": [0, 0, 0], "up": [0, 0, 1],
        "scale": 25.0, "ortho": True}
shot = studio.new_animation(doc, "Shot", length=6)
shot.add(Action(kind="camera", start=0, end=2, view_to=side,
                speed="constant"))
shot.add(Action(kind="camera", start=3, end=6, turns=1, speed="constant"))
with Player(doc, shot, front) as play:
    a, b, c, d = (play.at(t).camera for t in (0, 1, 4.5, 6))
check("from the view it starts in", near(a["eye"], front["eye"]), a)
check("round the model, not through it", near(b["eye"],
      (70.7107, -70.7107, 0)) and abs(b["scale"] - 50) < 1e-6, b)
check("half way round, then all the way", near(c["eye"], (-100, 0, 0))
      and near(d["eye"], side["eye"]), (c, d))

print("kept in the file")
path = os.path.join(WORK, "Hinge.icasm")
doc.save(path)
back = AssemblyDocument.load(path)
check("every animation, as it was", [x.to_dict() for x in back.animations]
      == [x.to_dict() for x in doc.animations])
doc.remove_occurrence(arm.id)
check("a component gone is out of them", not any(
    arm.id in x.components for f in doc.animations for x in f.actions)
    and any("not there" in w for w in studio.check(doc, film)))

print("inside a sub-assembly")
h2 = call("new_document", type="assembly")["doc"]
call("place_component", doc=h2, file=path)
top = ws.get(h2).document
sub = top.occurrences[0]
deep = studio.new_animation(top, length=2)
deep.add(Action(kind="constraint", target="%d/Turn" % sub.id, start=0,
                end=2, finish="90"))
with Player(top, deep) as play:
    first, end = play.at(0), play.at(2)
check("its joint moves in place", sub.id in end.shapes
      and end.shapes[sub.id] is not first.shapes[sub.id])
check("named after both", studio.label(top, deep.actions[0])
      == "%s / Turn" % sub.label)
check("and it is rigid again", not sub.flexible and not sub.flex,
      (sub.flexible, sub.flex))

print()
print("%d failure(s)" % len(FAILS))
sys.exit(1 if FAILS else 0)
