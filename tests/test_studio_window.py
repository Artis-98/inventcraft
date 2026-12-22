"""Studio in the window: in and out of it, the dialogs, the timeline's bars
and keys under the mouse, playing, undo, and the animation written out.
"""

import math
import os
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402,F401

os.environ.setdefault("INVENTCRAFT_SETTINGS_ORG", "IITEG-tests")

from PySide6 import QtCore, QtGui, QtTest, QtWidgets             # noqa: E402

from inventcraft.bridge import ops                               # noqa: E402
from inventcraft.bridge.workspace import Workspace               # noqa: E402
from inventcraft.core import explode, studio                     # noqa: E402
from inventcraft.core.studio import Action                       # noqa: E402
from inventcraft.ui import main_window as mw                     # noqa: E402
from inventcraft.ui import video                                 # noqa: E402

FAILS = []
WORK = tempfile.mkdtemp(prefix="ic_studioui_")
app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if not cond else ""))
    if not cond:
        FAILS.append(name)


def pump(n=4):
    for _ in range(n):
        app.processEvents()


ws = Workspace()


def call(which, **kw):
    got = ops.OPS[which](ws, **kw)
    if isinstance(got, dict) and got.get("ok") is False:
        raise RuntimeError(got)
    return got


h = call("new_document")["doc"]
call("build", doc=h, ops=[
    {"op": "sketch", "id": "s", "plane": "XY", "entities": [
        {"rect": {"center": [10, 0], "size": [30, 6]}}]},
    {"op": "extrude", "sketch": "$s", "distance": 5}])
arm_file = os.path.join(WORK, "Arm.icpart")
call("save_document", doc=h, path=arm_file)
h = call("new_document", type="assembly")["doc"]
for _ in range(2):
    call("place_component", doc=h, file=arm_file)
d = ws.get(h).document
a, b = [o.name for o in d.occurrences]
call("constrain", doc=h, kind="mate", a=b + "/origin.Z", b=a + "/origin.Z")
call("constrain", doc=h, kind="flush", a=b + "/origin.XY",
     b=a + "/origin.XY", offset=6)
call("constrain", doc=h, kind="angle", a=b + "/origin.XZ",
     b=a + "/origin.XZ", angle=40, name="Turn")
hinge = os.path.join(WORK, "Hinge.icasm")
call("save_document", doc=h, path=hinge)

win = mw.MainWindow()
win.resize(1400, 900)
win.show()
pump()
win.open_path(hinge)
pump()
asm, st, vp = win.assembly, win.studio, win.viewport
turn = next(c for c in asm.constraints if c.name == "Turn")
arm = asm.occurrences[1]


def drawn(oid=None):
    """How far a component's picture is turned from where it was drawn."""
    t = vp.context.Location(vp._component_ais[oid or arm.id])
    t = t.Transformation()
    return math.degrees(math.atan2(t.Value(2, 1), t.Value(1, 1)))


print("in")
button = win.ribbon._buttons
check("Environments has it", button[mw.TAB_ENVIRONMENTS].isVisible()
      and not button[mw.TAB_STUDIO].isVisible())
check("Studio opens with its tab and the timeline", st.enter()
      and button[mw.TAB_STUDIO].isVisible() and st.dock.isVisible())
check("and changes nothing", not asm.modified and not asm.animations)

print("Animate Constraints")
box = st.animate("constraint", turn.id)
pump()
check("the one asked for, where it stands",
      box.which.currentText() == "Turn" and "40 deg" in box.note.text(),
      box.note.text())
B = QtWidgets.QDialogButtonBox
check("no OK until it says where to", not box.buttons.button(
    B.Ok).isEnabled())
box.end_value.setText("130")
pump()
check("typing shows where it ends", abs(abs(drawn()) - 90) < 0.01, drawn())
check("the assembly has not moved", turn.offset == "40"
      and not asm.modified)
box.duration.setValue(2)
box._again()
check("Apply adds it and goes on after it", len(asm.animations) == 1
      and box.start.value() == 2.0 and st.time == 2.0, box.start.value())
box.end_value.setText("40")
box.constant.setChecked(True)
box._ok()
pump()
film = asm.animations[0]
check("OK adds the next", [(x.start, x.end, x.finish, x.speed)
                           for x in film.actions]
      == [(0, 2, "130", "smooth"), (2, 4, "40", "constant")],
      [x.to_dict() for x in film.actions])
turn.low, turn.high = "0", "90"
box = st.edit(film.actions[0].id)
check("limits are said, and going past them", "limits 0 to 90"
      in box.note.text() and "stops at its limit, 90" in box.note.text(),
      box.note.text())
box.reject()
turn.low = turn.high = ""
st.sync()

print("the timeline")
st.go(1)
check("half way at half time", abs(abs(drawn()) - 45) < 0.01, drawn())
lanes = st.panel.lanes
lanes.resize(900, 200)
check("one row, two bars", len(lanes.rows) == 1
      and len(lanes.rows[0][2]) == 2 and lanes.rows[0][0] == "Turn")


def drag(x0, x1, y):
    M = QtCore.QPoint
    QtTest.QTest.mousePress(lanes, QtCore.Qt.LeftButton,
                            QtCore.Qt.NoModifier, M(int(x0), int(y)))
    for x in (x0 + 5 * (1 if x1 > x0 else -1), x1):
        ev = QtGui.QMouseEvent(
            QtCore.QEvent.MouseMove, QtCore.QPointF(x, y),
            lanes.mapToGlobal(QtCore.QPointF(x, y)), QtCore.Qt.NoButton,
            QtCore.Qt.LeftButton, QtCore.Qt.NoModifier)
        app.sendEvent(lanes, ev)
    QtTest.QTest.mouseRelease(lanes, QtCore.Qt.LeftButton,
                              QtCore.Qt.NoModifier, M(int(x1), int(y)))
    pump()


second = film.actions[1]
y = lanes.bar(0, second).center().y()
drag(lanes.x_of(4), lanes.x_of(6), y)
check("a key drags the end", abs(second.end - 6) < 0.11
      and second.start == 2, (second.start, second.end))
drag(lanes.x_of(4), lanes.x_of(5.5), y)
check("the bar drags the whole", abs(second.start - 3.5) < 0.11
      and abs(second.length - 4) < 0.11, (second.start, second.end))
drag(lanes.x_of(5.5), lanes.x_of(5.5 - (second.start - 2.04)), y)
check("and catches on the key next to it", second.start == 2.0,
      second.start)
QtTest.QTest.mouseClick(lanes, QtCore.Qt.LeftButton, QtCore.Qt.NoModifier,
                        QtCore.QPoint(int(lanes.x_of(1)), 10))
check("a click on the ruler goes there", abs(st.time - 1) < 0.02, st.time)
lanes.selected = second.id
st.panel.setFocus()
QtTest.QTest.keyClick(st.panel, QtCore.Qt.Key_Delete)
check("Delete deletes the one picked", film.actions == [film.actions[0]])
win.undo()
pump()
film = asm.animations[0]
check("and Ctrl+Z brings it back", len(film.actions) == 2 and st.active
      and st.animation is film)
back = st.mirror(film.actions[1].id)
check("Mirror goes back where it came from", back.finish == "130"
      and back.start == film.actions[1].end, back.to_dict())
st.delete(back.id)

print("a component, a fade, the camera")
box = st.animate("component", [arm.id])
box.end_value.setText("25")
box.axis.setCurrentIndex(2)
box._ok()
box = st.animate("fade", [arm.id])
box.specify.setChecked(True)
box.start.setValue(6)
box.end.setValue(8)
box.end_value.setText("0")
box._ok()
box = st.animate("camera")
box.round.setChecked(True)
check("one of the two, and the time still chosen", not
      box.to_view.isChecked() and box.from_previous.isChecked())
box.specify.setChecked(True)
box.start.setValue(0)
box._ok()
eye = vp.camera_state()[0]
st.go(1.5)
check("the camera goes round", math.dist(vp.camera_state()[0], eye) > 1)
ais = vp._component_ais[arm.id]
st.go(7)
check("half gone", abs(ais.Transparency() - 0.5) < 0.02, ais.Transparency())
st.go(8)
check("gone", not vp.context.IsDisplayed(ais))
st.go(0)
check("and back", vp.context.IsDisplayed(ais) and ais.Transparency() < 0.01)

print("playing")
st.set_length(0.1)
check("no shorter than what is in it", film.length == film.last >= 8,
      film.length)
short = st.new()
st.put(Action(kind="constraint", target=str(turn.id), start=0, end=0.4,
              finish="100"))
short.length = 0.4
st.sync()
st.play()
until = time.time() + 5
while st.playing and time.time() < until:
    app.processEvents()
check("plays to the end and stops", not st.playing and st.time == 0.4
      and abs(abs(drawn()) - 60) < 0.01, (st.time, drawn()))
check("the assembly is where it was throughout", turn.offset == "40"
      and st.doc is asm)

print("written out")
dlg = st.render_animation()
dlg.size.addItem("small", (320, 180))
dlg.size.setCurrentIndex(dlg.size.count() - 1)
dlg.smooth.setChecked(False)
path = os.path.join(WORK, "Turn.mp4")
n = dlg.render(path)
long = video.seconds(path)
check("an MP4 of every picture", n == 13 and os.path.getsize(path) > 2000
      and long and abs(long - 13 / 30) < 0.06, (n, long, dlg.note.text()))
dlg.format.setCurrentIndex(1)
dlg.style_box.setCurrentIndex(1)
dlg.end.setValue(0.1)
n = dlg.render(os.path.join(WORK, "Turn.png"))
shots = sorted(f for f in os.listdir(WORK) if f.endswith(".png"))
one = QtGui.QImage(os.path.join(WORK, shots[0])) if shots else None
check("or numbered pictures", n == 4 and shots[0] == "Turn 0001.png"
      and len(shots) == 4 and (one.width(), one.height()) == (320, 180),
      shots)
real = st.film


def stop_soon(path_, times, *args, progress=None, **kw):
    return real(path_, times, *args, progress=lambda k: k < 2, **kw)


st.film = stop_soon
n = dlg.render(os.path.join(WORK, "Half.png"))
st.film = real
check("stopped, nothing is left", n == 0 and not any(
    f.startswith("Half") for f in os.listdir(WORK)))
dlg.reject()

print("out")
st.go(0.4)
win.studio.leave()
pump()
check("everything where it was", abs(drawn()) < 1e-6 and not st.dock.isVisible()
      and not button[mw.TAB_STUDIO].isVisible() and st._player is None)
asm.save(hinge)
win.studio.enter()
pump()
check("there again next time", [f.name for f in asm.animations]
      == ["Animation1", "Animation2"])
asm.exploded.append(explode.ExplodedView("Out", [explode.Move(
    step=1, occurrences=[arm.id], direction=[0, 0, 1], distance=30.0)]))
check("exploded views can be animated", st.choices("explode")
      == [("Out", "Out")])
win.open_path(arm_file)
pump()
check("another document leaves it", not st.active and st.dialog is None
      and not button[mw.TAB_STUDIO].isVisible())

print()
print("%d failure(s)" % len(FAILS))
sys.stdout.flush()
os._exit(1 if FAILS else 0)
