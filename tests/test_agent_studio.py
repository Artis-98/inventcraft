"""Studio and appearances as an agent uses them: animations written by
name, looked at, filmed by the window; looks made and adjusted."""
import base64
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import harness                                                   # noqa: E402,F401

from PySide6 import QtGui, QtWidgets                             # noqa: E402

from inventcraft.bridge import ops, studio_ops                   # noqa: E402
from inventcraft.bridge.errors import BridgeError                # noqa: E402
from inventcraft.bridge.workspace import Workspace               # noqa: E402
from inventcraft.core import materials, prefs, studio            # noqa: E402

app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
FAILS = []
WORK = tempfile.mkdtemp(prefix="ic_agentstudio_")
ws = Workspace()


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)[:600]) if extra != "" and not cond else ""))
    if not cond:
        FAILS.append(name)


def call(which, **kw):
    got = ops.OPS[which](ws, **kw)
    if isinstance(got, dict) and got.get("ok") is False:
        raise RuntimeError(got)
    return got


def refused(which, kind, run=call, **kw):
    try:
        run(which, **kw)
    except BridgeError as exc:
        return exc.kind == kind
    return False


h = call("new_document")["doc"]
call("build", doc=h, ops=[
    {"op": "sketch", "id": "s", "plane": "XY", "entities": [
        {"rect": {"center": [10, 0], "size": [30, 6]}}]},
    {"op": "extrude", "sketch": "$s", "distance": 5}])
arm_file = os.path.join(WORK, "Arm.icpart")
call("save_document", doc=h, path=arm_file)
h = call("new_document", type="assembly")["doc"]
for name in ("Base", "Arm"):
    call("place_component", doc=h, file=arm_file, name=name)
d = ws.get(h).document
call("constrain", doc=h, kind="mate", a="Arm/origin.Z", b="Base/origin.Z")
call("constrain", doc=h, kind="flush", a="Arm/origin.XY", b="Base/origin.XY",
     offset=6)
call("constrain", doc=h, kind="angle", a="Arm/origin.XZ", b="Base/origin.XZ",
     angle=0, name="Turn")
call("assembly_tool", doc=h, action="limits", constraint="Turn", low="0",
     high="90")
hinge = os.path.join(WORK, "Hinge.icasm")
call("save_document", doc=h, path=hinge)

print("writing one")
got = call("studio", doc=h)
check("what can move is listed, with its limits", any(
    c["target"] == "Turn" and c.get("high") == 90
    for c in got["can_move"]["constraints"]), got)
rev = ws.get(h).revision
got = call("studio", doc=h, action="set", name="Open", fps=10, steps=[
    {"kind": "constraint", "target": "Turn", "start": 0, "end": 1, "from": 0,
     "to": 80},
    {"kind": "component", "components": "Arm", "start": 1, "end": 2,
     "direction": "+Z", "to": 20},
    {"kind": "camera", "start": 0, "end": 2, "view": "front"}])
info = got["animation"]
check("three steps, two seconds, nothing wrong", len(info["steps"]) == 3
      and info["length"] == 2 and not info["problems"], info)
check("one change to the document", ws.get(h).revision == rev + 1)
got = call("studio", doc=h, action="add", name="Open", steps=[
    {"id": 1, "target": "Turn", "start": 0, "end": 1, "from": 0, "to": 120}])
check("a step replaced, past its limit said", len(got["animation"]["steps"])
      == 3 and any("limit" in p for p in got["animation"]["problems"]), got)
call("studio", doc=h, action="add", name="Open", steps=[
    {"id": 1, "target": "Turn", "start": 0, "end": 1, "from": 0, "to": 80}])
check("a dry run leaves it", call(
    "studio", doc=h, action="delete", name="Open", dry_run=True)
    and len(d.animations) == 1)
for bad, kind in (({"target": "Nothing", "to": 1}, "NO_CONSTRAINT"),
                  ({"kind": "explode", "target": "X", "to": 1}, "NOT_FOUND"),
                  ({"kind": "wobble"}, "BAD_VALUE"),
                  ({"kind": "camera"}, "BAD_VALUE"),
                  ({"target": "Turn"}, "BAD_VALUE")):
    check("%s is refused" % bad, refused(
        "studio", kind, doc=h, action="add", name="Open", steps=[bad]))
check("and nothing of it stays", len(d.animations[0].actions) == 3)

print("looking at it")
stood = [list(o.placement.position) for o in d.occurrences]
got = call("studio", doc=h, action="frames", at=[0, 1, 2], width=320,
           height=240)
shots = [QtGui.QImage.fromData(base64.b64decode(p["png_base64"]))
         for p in got["pictures"]]
check("a picture each, not alike", len(shots) == 3
      and all(s.width() == 320 for s in shots)
      and shots[0] != shots[1] and shots[1] != shots[2])
check("with the values then", abs(got["pictures"][1]["values"]["Turn"] - 80)
      < 1e-6, got["pictures"][1]["values"])
check("the assembly stays where it was",
      stood == [list(o.placement.position) for o in d.occurrences])
check("an MP4 needs the window", refused(
    "studio", "BAD_PATH", doc=h, action="film", path=WORK + "/a.mp4"))
got = call("studio", doc=h, action="film", path=os.path.join(WORK, "f.png"),
           width=160, height=120)
check("numbered pictures do not", got["frames"] == 21
      and os.path.isfile(got["last"]), got)
call("studio", doc=h, action="add", name="Open", steps=[
    {"kind": "fade", "components": ["Base"], "start": 0, "end": 1, "to": 0}])
got = call("studio", doc=h, action="frames", at=[0, 1], width=320, height=240)
check("faded out at the end", got["pictures"][0]["png_base64"]
      != got["pictures"][1]["png_base64"])
call("save_document", doc=h)

print("appearances")
got = call("appearances", query="paint", limit=5)
check("found by name", got["total"] >= 1 and len(got["appearances"]) <= 5)
check("the reliefs that ship", "bumps/orange-peel.png" in got["bump_maps"],
      got["bump_maps"])
base = got["appearances"][0]["name"]
got = call("appearances", action="set", name="Agent Paint", base=base, values={
    "colour": "#aa3311", "bump": 1.2, "bump_map": "bumps/orange-peel.png",
    "bump_scale": 12, "bump_rotation": 30})["appearance"]
check("a new one from another", got["colour"] == "#aa3311"
      and got["bump_rotation"] == 30 and not got["ships"], got)
check("what it came from is as it was", materials.library().appearance(
    base).colour != "#aa3311")
materials.reset_library()
check("kept in the library", materials.library().appearance(
    "Agent Paint").bump == 1.2)
for values, kind in (({"bump": 9}, "BAD_VALUE"), ({"shine": 1}, "BAD_VALUE"),
                     ({"colour": "red"}, "BAD_VALUE"),
                     ({"texture": "nowhere.png"}, "NOT_FOUND")):
    check("%s is refused" % values, refused(
        "appearances", kind, action="set", name="Agent Paint",
        values=values))
call("appearances", action="set", name=base, values={"roughness": 0.9})
got = call("appearances", action="reset", name=base)["appearance"]
check("one that ships goes back", "adjusted" not in got, got)
check("and is not deleted", refused("appearances", "BAD_VALUE",
                                    action="delete", name=base))

print("in the window")
from inventcraft.ui.main_window import MainWindow               # noqa: E402

win = MainWindow()
win.resize(1200, 800)
win.show()
win.open_path(hinge)
for _ in range(6):
    app.processEvents()
bridge = win.agent_bridge
bridge.workspace.sync()
g = bridge.workspace.active


def live(which, **kw):
    return bridge.execute(which, dict(doc=g, **kw))


got = live("studio", action="add", name="Open", steps=[
    {"kind": "camera", "start": 2, "end": 2.5, "turns": 0.25}])
check("written from outside, there in the timeline", len(
    win.studio.animation.actions) == 5 and not win.studio.active, got)
film = os.path.join(WORK, "open.mp4")
got = live("studio", action="film", name="Open", path=film, width=320,
           height=240, fps=10, smooth=False)
check("filmed", got["frames"] == 26 and os.path.getsize(film) > 2000, got)
check("and Studio closed again after it", not win.studio.active)
from inventcraft.ui import video                                 # noqa: E402

check("as long as it says", abs((video.seconds(film) or 0) - 2.6) < 0.25,
      video.seconds(film))
live("appearances", action="set", name="Agent Paint", values={"bump": 0.4})
check("a look changed in the window's own library",
      materials.library().appearance("Agent Paint").bump == 0.4)
got = live("viewport_control", workspace="woodwork")
check("the workspace, when asked", got["workspace"] == "Woodwork"
      and prefs.prefs().workspace == "Woodwork"
      and "Machining" in got["workspaces"], got.get("workspace"))
live("viewport_control", workspace="General")

print()
print("%d failure(s)" % len(FAILS))
sys.stdout.flush()
os._exit(1 if FAILS else 0)
