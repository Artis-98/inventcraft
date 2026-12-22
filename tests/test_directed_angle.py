"""An angle constraint measured one way round: it can be turned off zero,
goes all the way about, and passes its motion on."""

import math
import os
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.dirname(__file__))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from inventcraft.bridge import ops                                    # noqa: E402
from inventcraft.bridge.workspace import Workspace                    # noqa: E402
from inventcraft.core import asmtools                                 # noqa: E402

failures = []


def check(what, ok, detail=""):
    print("  %s  %s" % ("ok  " if ok else "FAIL", what))
    if not ok:
        failures.append(what)
        print("        ", detail)


ws = Workspace()


def call(op, **kw):
    return ops.OPS[op](ws, **kw)


def refused(op, **kw):
    try:
        call(op, **kw)
    except Exception as exc:
        return str(exc)
    return ""


with tempfile.TemporaryDirectory() as tmp:
    part = call("new_document")["doc"]
    call("build", doc=part, ops=[
        {"op": "sketch", "id": "s", "plane": "XY",
         "entities": [{"rect": {"center": [10, 0], "size": [30, 6]}}]},
        {"op": "extrude", "sketch": "$s", "distance": 5}])
    path = os.path.join(tmp, "Arm.icpart")
    call("save_document", doc=part, path=path)
    asm = call("new_document", type="assembly")["doc"]
    d = ws.get(asm).document
    for _ in range(3):
        call("place_component", doc=asm, file=path)
    names = [o.name for o in d.occurrences]
    for n in names[1:]:
        call("constrain", doc=asm, kind="mate", a=n + "/origin.Z",
             b=names[0] + "/origin.Z")
        call("constrain", doc=asm, kind="flush", a=n + "/origin.XY",
             b=names[0] + "/origin.XY")

    def turned(name):
        m = next(o for o in d.occurrences if o.name == name
                 ).placement.matrix()
        return math.degrees(math.atan2(m[1][0], m[0][0])) % 360

    def off(got, want):
        return abs((got - want + 180) % 360 - 180)

    side = {"a": names[0] + "/origin.XZ", "b": names[1] + "/origin.XZ"}
    r = call("constrain", doc=asm, kind="angle", angle=2.5, dry_run=True,
             **side)
    check("a small plain angle is reached from zero", r["constraint"], r)
    check("about is for angles", "about" in refused(
        "constrain", doc=asm, kind="flush", about=names[0] + "/origin.Z",
        **side))
    check("about lies on a", "same component" in refused(
        "constrain", doc=asm, kind="angle", angle=5,
        about=names[1] + "/origin.Z", **side))
    check("about is square to a", "square" in refused(
        "constrain", doc=asm, kind="angle", angle=5,
        about=names[0] + "/origin.Y", **side))
    for i, n in enumerate(names[1:]):
        r = call("constrain", doc=asm, kind="angle", name="Turn%d" % i,
                 angle=0, a=side["a"], b=n + "/origin.XZ",
                 about=names[0] + "/origin.Z")
        check("%s has nothing left free" % n, r["dof"][n] == 0, r["dof"])
    one, two = [c for c in d.constraints if c.kind == "angle"]
    worst = 0.0
    for a in (1, 30, 95, 170, 180, 190, 275, 359, 360, 400, -20, 160):
        call("edit_feature", doc=asm, feature="Turn0", params={"angle": a})
        worst = max(worst, off(turned(names[1]), a))
    check("it turns the full circle the way asked", worst < 0.02, worst)

    asmtools.add_motion(d, "gear", one.id, two.id, "-4", "10")
    d.resolve()
    steps = asmtools.drive(d, one.id, 0, 360, 24)
    worst = 0.0
    for s in steps:
        for o, want in ((d.occurrences[1], s.value),
                        (d.occurrences[2], 10 - 4 * s.value)):
            m = s.placements[o.id].matrix()
            worst = max(worst, off(
                math.degrees(math.atan2(m[1][0], m[0][0])), want))
    check("a gear joint follows it four times round the other way",
          worst < 0.02, worst)

    where = os.path.join(tmp, "Arms.icasm")
    call("save_document", doc=asm, path=where)
    ws2 = Workspace()
    again = ws2.get(ops.OPS["open_document"](ws2, path=where)["doc"]).document
    check("the axis is saved with it", [c.about for c in again.constraints
                                        if c.kind == "angle"]
          == [one.about, two.about], one.about)

# a screw in its tapped hole is not a clash; the same screw too long is
with tempfile.TemporaryDirectory() as tmp:
    part = call("new_document")["doc"]
    call("build", doc=part, ops=[
        {"op": "sketch", "id": "s", "plane": "XY",
         "entities": [{"rect": {"center": [0, 0], "size": [30, 30]}},
                      {"circle": {"center": [0, 0], "d": 4.2}}]},
        {"op": "extrude", "sketch": "$s", "distance": 10},
        {"op": "sketch", "id": "t", "plane": "XY",
         "entities": [{"rect": {"center": [0, 0], "size": [30, 30]}}]},
        {"op": "extrude", "sketch": "$t", "distance": 3}])
    path = os.path.join(tmp, "Block.icpart")
    call("save_document", doc=part, path=path)
    asm = call("new_document", type="assembly")["doc"]
    call("save_document", doc=asm, path=os.path.join(tmp, "A.icasm"))
    call("place_component", doc=asm, file=path)
    call("library_search", doc=asm, place=1,
         text="M5 socket head cap screw 10 long")
    screw = ws.get(asm).document.occurrences[-1].name

    def seen(x, z):
        call("edit_feature", doc=asm, feature=screw, params={
            "transform": {"position": [x, 0, z]}})
        got = call("assembly_check", doc=asm)["interference"]
        return got["count"], (got.get("threads") or {}).get("count", 0)

    check("a screw in its tapped hole is screwed in", seen(0, 14) == (0, 1),
          seen(0, 14))
    check("one into the bottom of it is a clash", seen(0, 11) == (1, 0),
          seen(0, 11))
    check("one beside its hole is a clash", seen(1.5, 14) == (1, 0),
          seen(1.5, 14))
    check("a head sunk into the part is a clash", seen(0, 8) == (1, 0),
          seen(0, 8))

print("%d failure(s)" % len(failures))
sys.exit(1 if failures else 0)
