"""Free Mode, used as someone new to it would: press the button, grab a part,
turn gravity over, stop.  A swing of two links, and a loose block."""
import math
import os
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402,F401

os.environ.setdefault("INVENTCRAFT_SETTINGS_ORG", "IITEG-tests")

import numpy as np  # noqa: E402
from PySide6 import QtCore, QtGui, QtWidgets  # noqa: E402

from inventcraft.core import constraints3d as c3  # noqa: E402
from inventcraft.core import kernel  # noqa: E402
from inventcraft.core.assembly import (AssemblyConstraint,  # noqa: E402
                                       AssemblyDocument)
from inventcraft.core.document import Document  # noqa: E402
from inventcraft.core.features import CUT, PrimitiveFeature  # noqa: E402
from inventcraft.simulation import study as st  # noqa: E402

app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
from inventcraft.ui import icons, theme  # noqa: E402
from inventcraft.ui import main_window as mw  # noqa: E402

theme.set_theme(os.environ.get("IC_THEME", "light"))
icons.use_theme(theme.current_theme())
theme.apply_colours()
app.setStyleSheet(theme.stylesheet())
FAILS = []
WORK = tempfile.mkdtemp(prefix="ic_free_")
SHOTS = os.environ.get("IC_SHOT")


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + ("" if cond else "  " + ascii(extra)), flush=True)
    if not cond:
        FAILS.append(name)


def pump(n=20):
    for _ in range(n):
        app.processEvents()
        time.sleep(0.004)


def part(name, material, *some):
    d = Document()
    for kind, size, at, cut in some:
        f = PrimitiveFeature()
        f.kind = kind
        f.a, f.b, f.c = [str(v) for v in tuple(size) + (0,)][:3]
        f.origin = [str(v) for v in at]
        if cut:
            f.operation = CUT
        d.add_feature(f)
    d.material = material
    d.rebuild()
    return d.save(os.path.join(WORK, name + ".icpart"))


def face(o, way=None, at=None, radius=None):
    for f in kernel.faces(o.shape):
        frame = c3.frame_from_shape(f)
        if frame is None:
            continue
        if radius is not None:
            if frame.kind in c3.AXIAL and abs(frame.radius - radius) < 1e-6:
                return f
        elif frame.kind == c3.PLANE and np.dot(
                st.outward(f), way) > 0.999 and abs(np.dot(
                    kernel.shape_centre(f), way) - at) < 1e-6:
            return f
    raise AssertionError("no such face")


# drawn with the axles along Z and up along Y, then stood up
stand = part("Stand", "Aluminium 6061",
             ("box", (260, 10, 160), (-130, -10, -50), False),
             ("box", (24, 262, 12), (-12, 0, 0), False),
             ("cylinder", (5, 34), (0, 250, 0), False))
arm = part("Arm", "Steel, mild",
           ("box", (110, 16, 8), (0, -8, 0), False),
           ("box", (16, 16, 8), (-8, -8, 0), False),
           ("cylinder", (5, 10), (0, 0, -1), True),
           ("cylinder", (4, 22), (100, 0, 0), False))
bob = part("Bob", "Brass",
           ("box", (90, 14, 8), (0, -7, 0), False),
           ("cylinder", (17, 14), (92, 0, -3), False),
           ("cylinder", (4, 10), (0, 0, -1), True))
cube = part("Block", "Wood", ("box", (30, 30, 30), (0, 0, 0), False))
asm = AssemblyDocument()
asm.path = os.path.join(WORK, "Swing.icasm")
a, b, c, d = (asm.place(p, n) for p, n in (
    (stand, "Stand"), (arm, "Arm"), (bob, "Bob"), (cube, "Block")))
for o, at in ((a, [0.0, 0.0, 0.0]), (b, [0.0, -16.0, 250.0]),
              (c, [100.0, -28.0, 250.0]), (d, [-100.0, -20.0, 120.0])):
    o.placement = c3.Placement(at, [math.pi / 2, 0.0, 0.0])
asm.rebuild()


def join(kind, one, fa, two, fb, offset="0"):
    asm.add_constraint(AssemblyConstraint(
        kind=kind, a=asm.attach(one, "face", fa),
        b=asm.attach(two, "face", fb), offset=offset))


UP, OUT, BACK = (0, 1, 0), (0, 0, 1), (0, 0, -1)
join(c3.MATE, a, face(a, radius=5), b, face(b, radius=5))
join(c3.MATE, a, face(a, OUT, 12), b, face(b, BACK, 0), "4")
join(c3.MATE, b, face(b, radius=4), c, face(c, radius=4))
join(c3.MATE, b, face(b, OUT, 8), c, face(c, BACK, 0), "4")
said = asm.rebuild()
assert said.ok, said.message
asm.save(asm.path)

win = mw.MainWindow()
win.resize(1500, 900)
win.show()
pump(20)
go, vp = win.free, win.viewport
SAID = []
go._sorry = lambda text: (SAID.append(text), go._sync(), False)[-1]


def shot(name):
    if not SHOTS:
        return
    path = os.path.join(SHOTS, name + ".png")
    vp.grab_image(path)
    whole = win.grab()
    paint = QtGui.QPainter(whole)
    paint.drawImage(QtCore.QRectF(vp.mapTo(win, QtCore.QPoint(0, 0)),
                                  QtCore.QSizeF(vp.size())),
                    QtGui.QImage(path))
    paint.end()
    whole.save(os.path.join(SHOTS, name + "_window.png"))


FILM = [0]


def wait(until, most=25.0, film=False):
    began = time.time()
    while not until() and time.time() - began < most:
        app.processEvents()
        time.sleep(0.004)
        if film and SHOTS:
            os.makedirs(os.path.join(SHOTS, "free"), exist_ok=True)
            vp.grab_image(os.path.join(SHOTS, "free", "%03d.png" % FILM[0]))
            FILM[0] += 1
    return until()


def later(seconds, film=False):
    end = time.time() + seconds
    wait(lambda: time.time() > end, seconds + 1, film)


def mouse(kind, x, y, buttons=QtCore.Qt.LeftButton):
    at = QtCore.QPointF(x, y)
    button = QtCore.Qt.NoButton if kind == QtCore.QEvent.MouseMove \
        else QtCore.Qt.LeftButton
    app.sendEvent(vp, QtGui.QMouseEvent(
        kind, at, vp.mapToGlobal(at), button, buttons,
        QtCore.Qt.NoModifier))


def spot(o, local):
    """Where on the screen a point of a component is now."""
    p = go._at.get(o.id, o.placement)
    w = p.matrix() @ np.array(local, float) + np.array(p.position)
    return w, vp.project(tuple(w))


PRESS, MOVE, RELEASE = (QtCore.QEvent.MouseButtonPress,
                        QtCore.QEvent.MouseMove,
                        QtCore.QEvent.MouseButtonRelease)

print("a part alone")
win.open_path(stand)
pump(20)
check("a part is sent on to an assembly, in words", not go.enter()
      and "assembl" in SAID[-1], SAID)

print("one press")
win.open_path(asm.path)
pump(60)
doc = win.active_document
a, b, c, d = doc.occurrences
was = {o.id: (list(o.placement.position), list(o.placement.rotation))
       for o in doc.occurrences}
win.free_button.click()
check("it is on, and the button shows it", go.active
      and win.free_button.isChecked() and go.bar.isVisible(), SAID)
check("a loose part gets a floor by itself, bumping is off",
      go.bar.floor.isChecked() and not go.bar.touch.isChecked())
check("it moves", wait(lambda: go._at and go._at[c.id].position[2] < 200,
                       film=True), go._at)
later(1.2, True)
shot("free1")
check("the bar says what to do", "Grab" in go.bar.said.text()
      or "Slow" in go.bar.said.text(), go.bar.said.text())
check("the block lies on the floor", abs(go._at[d.id].position[2] + 10) < 1,
      go._at[d.id].position)
check("the model is not touched", all(
    (list(o.placement.position), list(o.placement.rotation)) == was[o.id]
    for o in doc.occurrences))

print("grab it")
later(1.0, True)
w, (x, y) = spot(c, (92, 0, 11))
mouse(PRESS, x, y)
check("the bob is in the hand", go.held is not None, go.bar.said.text())
right, up, ahead = (np.array(v) for v in vp.screen_basis())
for k in range(40):
    mouse(MOVE, x + 3 * k, y - 3 * k)
    later(0.02, k % 2 == 0)
later(0.8, True)
now, (px, py) = spot(c, (92, 0, 11))
shot("free2")
off = now - w
check("it follows the mouse", off @ right > 10 and off @ up > 10, off)
pin = spot(b, (100, 0, 12))[0] - spot(c, (0, 0, 0))[0]
check("and stays on its pin", np.linalg.norm(pin) < 0.5, pin)
mouse(RELEASE, x, y, QtCore.Qt.NoButton)
check("let go of", go.held is None)
at = go._at[c.id].position[2]
later(0.4, True)
check("it falls again", go._at[c.id].position[2] != at)
# its foot: the post has the links swinging before it
w, (x, y) = spot(a, (118, 0, 95))
mouse(PRESS, x, y)
mouse(RELEASE, x, y, QtCore.Qt.NoButton)
check("the stand says why it stays", "stands still" in go.bar.said.text(),
      go.bar.said.text())

print("gravity and bumping")
go.bar.arrows["up"].click()
check("upwards", tuple(go.down) == (0, 0, 1), go.down)
check("they fall up", wait(lambda: go._at[c.id].position[2] > 300, 8, True),
      go._at[c.id].position)
check("the block has a floor up there too", wait(
    lambda: abs(np.linalg.norm(go.live.states[-1][2][
        next(b for b, m in enumerate(go.live.job.members) if d.id in m)]))
    < 60, 8, True) and go._at[d.id].position[2] < 600,
      go._at[d.id].position)
go.bar.arrows["down"].click()
go.bar.touch.setChecked(True)
check("with bumping it goes on", wait(
    lambda: go._at[c.id].position[2] < 200, 12, True),
      go._at[c.id].position)
later(1.0, True)
shot("free3")
# Measure simulation progress across the whole observation, not just
# the worker's last half-second (which can straddle a scheduling pause).
go.live.listen()
start = go.live.states[-1][0]
began = time.perf_counter()
later(4.0)
go.live.listen()
pace = (go.live.states[-1][0] - start) / (time.perf_counter() - began)
print("    pace %.2f" % pace)
check("at real speed or near it", pace > 0.6, pace)

print("stop")
win._on_escape()
check("Esc stops it, bar gone, button up", not go.active
      and not go.bar.isVisible() and not win.free_button.isChecked())
moved = vp._component_ais[c.id].LocalTransformation()
check("every part is back", np.allclose(
    [moved.Value(i, 4) for i in (1, 2, 3)], 0, atol=1e-6))

print("keep it")
win.free_button.click()
wait(lambda: go._at and go._at[c.id].position[2] < 200)
go.bar.keep.click()
want = list(go._at[c.id].position)
pump(20)
check("kept where it was", not go.active and np.linalg.norm(
    np.array(doc.occurrence(c.id).placement.position) - want) < 1,
      (doc.occurrence(c.id).placement.position, want))
check("and the constraints still hold", doc.rebuild().ok)
win.undo()
pump(10)
check("undo puts it back", np.allclose(
    doc.occurrence(c.id).placement.position, was[c.id][0], atol=1e-3),
      doc.occurrence(c.id).placement.position)

print("an angle in the way")
doc.add_constraint(AssemblyConstraint(
    kind=c3.ANGLE, name="Lean", offset="30",
    a=doc.attach(doc.occurrence(a.id), "face", face(a, UP, 0)),
    b=doc.attach(doc.occurrence(b.id), "face", face(b, UP, 8))))
doc.add_constraint(AssemblyConstraint(
    kind=c3.ANGLE, name="Bend", offset="20",
    a=doc.attach(doc.occurrence(b.id), "face", face(b, UP, 8)),
    b=doc.attach(doc.occurrence(c.id), "face", face(c, UP, 7))))
doc.occurrence(d.id).grounded = True
win.assembly_ui.rebuild()
pump(10)
win.free_button.click()
check("angles that hold it all are let go of, and it says so", go.active
      and "Lean" in go._note and "Bend" in go._note, (SAID[-1:], go._note))
wait(lambda: go._at and go._at[c.id].position[2] < 190)
go.bar.keep.click()
want = list(go._at[c.id].position)
pump(20)
got = {k.name: k.offset for k in doc.constraints}
check("kept, the angles read what they are now", np.linalg.norm(
    np.array(doc.occurrence(c.id).placement.position) - want) < 1
      and float(got["Lean"]) != 30, (got, want,
                                     doc.occurrence(c.id).placement.position))

print("nothing can fall")
for o in doc.occurrences:
    o.grounded = True
win.assembly_ui.rebuild()
win.free_button.click()
check("told in words, and the button is up again", not go.active
      and "grounded" in SAID[-1] and not win.free_button.isChecked(), SAID)

print("%d FAILED: %s" % (len(FAILS), FAILS) if FAILS else "ALL PASSED")
sys.stdout.flush()
os._exit(1 if FAILS else 0)
