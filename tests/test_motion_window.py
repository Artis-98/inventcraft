"""The Motion environment, used the way someone new to it would: only what
the panel tells them to press.  A pendulum on an axle."""
import math
import os
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402,F401

os.environ.setdefault("INVENTCRAFT_SETTINGS_ORG", "IITEG-tests")

import numpy as np  # noqa: E402
from PySide6 import QtWidgets  # noqa: E402

from inventcraft.core import constraints3d as c3  # noqa: E402
from inventcraft.core import kernel  # noqa: E402
from inventcraft.core.assembly import (AssemblyConstraint,  # noqa: E402
                                       AssemblyDocument)
from inventcraft.core.document import Document  # noqa: E402
from inventcraft.core.features import CUT, PrimitiveFeature  # noqa: E402
from inventcraft.simulation import motion as mo  # noqa: E402
from inventcraft.simulation import study as st  # noqa: E402

app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
from inventcraft.ui import icons, theme  # noqa: E402
from inventcraft.ui import main_window as mw  # noqa: E402

theme.set_theme(os.environ.get("IC_THEME", "light"))
icons.use_theme(theme.current_theme())
theme.apply_colours()
app.setStyleSheet(theme.stylesheet())
FAILS = []
WORK = tempfile.mkdtemp(prefix="ic_motw_")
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


# drawn with the axle along Z and up along Y, then stood up
stand = part("Stand", "Aluminium 6061",
             ("box", (170, 12, 90), (-85, -262, -30), False),
             ("box", (26, 264, 12), (-13, -250, -12), False),
             ("cylinder", (5, 30), (0, 0, 0), False))
rod = part("Pendulum", "Steel, mild",
           ("box", (10, 190, 6), (-5, -190, 0), False),
           ("cylinder", (13, 12), (0, 0, 0), False),
           ("cylinder", (30, 18), (0, -195, 0), False),
           ("cylinder", (5, 40), (0, 0, -10), True))
asm = AssemblyDocument()
asm.path = os.path.join(WORK, "Pendulum.icasm")
a, b = asm.place(stand, "Stand"), asm.place(rod, "Pendulum")
a.placement = c3.Placement([0.0, 0.0, 262.0], [math.pi / 2, 0.0, 0.0])
asm.rebuild()


def join(kind, fa, fb, offset="0"):
    asm.add_constraint(AssemblyConstraint(
        kind=kind, a=asm.attach(a, "face", fa), b=asm.attach(b, "face", fb),
        offset=offset))


join(c3.MATE, face(a, radius=5), face(b, radius=5))
join(c3.MATE, face(a, (0, 0, 1), 0), face(b, (0, 0, -1), 0), "4")
join(c3.ANGLE, face(a, (1, 0, 0), 13), face(b, (1, 0, 0), 5), "55")
said = asm.rebuild()
assert said.ok, said.message
asm.save(asm.path)

win = mw.MainWindow()
win.resize(1500, 900)
win.show()
pump(20)


def shot(name):
    if not SHOTS:
        return
    from PySide6 import QtCore, QtGui
    pump(10)
    go, vp = win.motion, win.viewport
    if go.dialog is not None:
        go.dialog.grab().save(os.path.join(SHOTS, name + "_form.png"))
    path = os.path.join(SHOTS, name + ".png")
    vp.grab_image(path)
    # a window's own picture leaves the 3D view black: put it in
    whole = win.grab()
    paint = QtGui.QPainter(whole)
    paint.drawImage(QtCore.QRectF(vp.mapTo(win, QtCore.QPoint(0, 0)),
                                  QtCore.QSizeF(vp.size())),
                    QtGui.QImage(path))
    paint.end()
    whole.save(os.path.join(SHOTS, name + "_window.png"))


print("a part alone")
win.open_path(stand)
pump(20)
check("a part is sent on to an assembly, in words", not win.motion.enter())

print("the pendulum")
win.open_path(asm.path)
pump(60)
go = win.motion
doc = win.active_document
check("in", go.enter() and go.active)
pump(30)
guide = go.panel.guide
check("it says nothing can move, and Simulate waits", guide.next().title
      == "Nothing can move yet" and not guide.run.isEnabled())
want = "Let go of Angle:1"
check("and offers the angle that holds it first", want == next(
    iter(guide.buttons)), list(guide.buttons))
shot("motion1")
guide.buttons[want].click()
pump(30)
check("pressed, both steps are done", guide.next() is None
      and guide.run.isEnabled(), [s.title for s in guide.steps])
guide.run.click()
began = time.time()
while go.running and time.time() - began < 60:
    pump(5)
pump(10)
check("it has an answer", go.result is not None, go.failed)
check("and plays it by itself", go.panel.play.isChecked()
      and go._clock.isActive())
was = go.when
pump(60)
check("time goes on", go.when != was, go.when)
go.panel.play.setChecked(False)
swing = go.result.swing(1)
check("the swing is told", swing and 0.8 < swing < 1.1 and any(
    "back and forth every" in t for t in go.result.lines()), go.result.lines())
oid = doc.occurrences[1].id
go.go_to(swing / 2)
ais = go.viewport._component_ais[oid]
moved = ais.LocalTransformation()
check("the picture is where the answer has it", not np.allclose(
    [moved.Value(i, 4) for i in (1, 2, 3)], 0))
check("and the model is not touched", np.allclose(
    doc.occurrences[1].placement.position, b.placement.position, atol=1e-6))
go.go_to(swing * 0.62)
pump(20)
shot("motion2")
if SHOTS:
    os.makedirs(os.path.join(SHOTS, "swing"), exist_ok=True)
    for k in range(24):
        go.go_to(swing * k / 24)
        pump(2)
        go.viewport.grab_image(os.path.join(SHOTS, "swing",
                                            "%02d.png" % k))
go.toggle_result()
pump(5)
moved = go.viewport._component_ais[oid].LocalTransformation()
check("Show Result off puts it back", np.allclose(
    [moved.Value(i, 4) for i in (1, 2, 3)], 0, atol=1e-6))

print("a motor on it")
second = go.new()
check("another study keeps what was let go", go.study.name == "Motion 2"
      and go.study.let_go)
guide.buttons["Motor"].click()
pump(20)
dialog = go.dialog
check("the window asks for the axle", dialog is not None
      and not dialog.ok.isEnabled() and "round" in dialog.said.text())
own = doc.occurrences[1]
dialog.take(st.capture(doc, face(own, (0, 0, 1), 18), own.id))
check("a flat face is answered in words", "not round" in dialog.said.text()
      and not dialog.item.targets, dialog.said.text())
dialog.take(st.capture(doc, face(own, radius=5), own.id))
check("the hole is taken", dialog.ok.isEnabled(), dialog.said.text())
pump(10)
shot("motion3")
dialog.accept()
pump(20)
check("in the list", len(go.study.items) == 1
      and "Motor 1" in guide.steps[1].said, guide.steps[1].said)
go.simulate(wait=True)
pump(20)
check("it turns at sixty", go.result is not None and abs(np.median(
    go.result.curve(1, "turning")) - 60) < 0.6, go.failed)
go.set("length", 2.0)
check("a change says to run it again", go.stale and "again"
      in go.panel.step.text(), go.panel.step.text())
go.leave()
pump(10)
check("out, and kept with the assembly", not go.active
      and [s.name for s in mo.studies_of(doc)] == ["Motion 1", "Motion 2"],
      [s.name for s in mo.studies_of(doc)])

print("%d FAILED: %s" % (len(FAILS), FAILS) if FAILS else "ALL PASSED")
sys.stdout.flush()
os._exit(1 if FAILS else 0)
