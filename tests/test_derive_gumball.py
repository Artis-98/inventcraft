"""Derive: the part brought in is put where it goes by hand.

It mostly comes in buried in the one it goes into. Arrows and arcs stand on
its middle from the moment it is chosen: an arrow pulls it out, an arc
turns it about that axis, any of the three, through its middle. They are
there while a face is being picked too, and a click that lands on one picks
what is under it. Move X to Rotate Z follow, folded until wanted.
"""
import math
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import harness  # noqa: E402,F401

os.environ.setdefault("INVENTCRAFT_SETTINGS_ORG", "IITEG-tests")
WORK = tempfile.mkdtemp(prefix="ic_gumball_")
os.environ["INVENTCRAFT_CONFIG_DIR"] = os.path.join(WORK, "cfg")
SHOTS = os.environ.get("IC_SHOTS", "")

import numpy as np                                                  # noqa: E402
from PySide6 import QtCore, QtGui, QtWidgets                        # noqa: E402

app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
from inventcraft.core import constraints3d as c3                    # noqa: E402
from inventcraft.core import kernel, placing                        # noqa: E402
from inventcraft.core.document import Document                      # noqa: E402
from inventcraft.core.features import PrimitiveFeature              # noqa: E402
from inventcraft.ui.main_window import MainWindow                   # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + ("  " + str(extra) if not cond else ""))
    if not cond:
        FAILS.append(name)


def pump(ms=60):
    loop = QtCore.QEventLoop()
    QtCore.QTimer.singleShot(ms, loop.quit)
    loop.exec()


def saved(name, a, b, c):
    doc = Document()
    doc.add_feature(PrimitiveFeature(kind="box", a=a, b=b, c=c))
    doc.rebuild()
    return doc.save(os.path.join(WORK, name))


def near(a, b, tol=0.02):
    return all(abs(p - q) <= tol for p, q in zip(a, b))


print("the turns read back")
worst = 0.0
for turns in ((0, 0, 0), (30, 0, 0), (0, 40, 0), (0, 0, -75), (20, -35, 110),
              (0, 90, 0), (25, 90, 0), (170, -90, 15), (-120, 60, 179)):
    first = placing.start_of((0, 0, 0), turns).matrix()
    again = placing.start_of((0, 0, 0), placing.turns_of(first)).matrix()
    worst = max(worst, float(np.abs(first - again).max()))
check("any of them, straight up included", worst < 1e-6, worst)
place = placing.start_of((5, 6, 7), (20, -35, 110))
middle = place.apply_point((10, 5, 2))
where, turns = placing.turned_about(place, 0, 50, middle)
after = placing.start_of(where, turns)
check("turned about a point, the point stays",
      near(after.apply_point((10, 5, 2)), middle, 1e-9))
check("and it is turned about X by that much", np.abs(
    after.matrix() - c3.rotation_matrix((math.radians(50), 0, 0))
    @ place.matrix()).max() < 1e-9)

BLOCK, PIN = saved("Block", "100", "80", "60"), saved("Pin", "40", "20", "10")
win = MainWindow()
win.resize(1300, 850)
win.show()
win.open_path(BLOCK)
pump(900)
win.viewport.set_view("iso")
win.viewport.fit_all()
pump()
win.derive_part(PIN)
pump(200)
dialog = win._active_dialog
made, triad, vp = dialog.feature, dialog._triad, win.viewport


def middle_now():
    b = kernel.bounding_box(dialog._body_now())
    return [(b[i] + b[i + 3]) / 2 for i in range(3)]


def size_now():
    b = kernel.bounding_box(dialog._body_now())
    return [b[i + 3] - b[i] for i in range(3)]


def mouse(kind, at, button=QtCore.Qt.LeftButton, held=QtCore.Qt.LeftButton):
    p = QtCore.QPointF(*at)
    event = QtGui.QMouseEvent(kind, p, vp.mapToGlobal(p), button, held,
                              QtCore.Qt.NoModifier)
    {QtCore.QEvent.MouseButtonPress: vp.mousePressEvent,
     QtCore.QEvent.MouseMove: vp.mouseMoveEvent,
     QtCore.QEvent.MouseButtonRelease: vp.mouseReleaseEvent}[kind](event)


def drag(start, end, steps=6):
    a, b = vp.project(start), vp.project(end)
    mouse(QtCore.QEvent.MouseButtonPress, a)
    for i in range(1, steps + 1):
        mouse(QtCore.QEvent.MouseMove, [
            a[k] + (b[k] - a[k]) * i / steps for k in (0, 1)],
            QtCore.Qt.NoButton)
        pump(10)
    mouse(QtCore.QEvent.MouseButtonRelease, b, held=QtCore.Qt.NoButton)
    pump()


def on_arc(about, degrees, middle):
    r = triad._length() * 0.8
    out = list(middle)
    out[(about + 1) % 3] += r * math.cos(math.radians(degrees))
    out[(about + 2) % 3] += r * math.sin(math.radians(degrees))
    return out


def shot(name):
    if SHOTS:
        os.makedirs(SHOTS, exist_ok=True)
        vp.grab_image(os.path.join(SHOTS, name + ".png"))
        dialog.grab().save(os.path.join(SHOTS, name + "_box.png"))


print("chosen, and buried in the block")
check("the window asks for a face to hold it by", dialog.first.pick.picking)
check("the handles are there at once, on its middle",
      triad.origin is not None and near(triad.origin, (20, 10, 5)),
      triad.origin)
check("an arc for each axis", [k for k, _p in triad.turns()] == [0, 1, 2],
      triad.turns())
band = dialog.form._sections["Position"]
check("Position is folded", not band.isChecked() and dialog.dx.isHidden())
shot("start")

print("a click on a handle is a click on what is under it")
heard = []
was = win.viewport.selected_shapes
vp.selection_changed.connect(lambda: heard.append(1))
tip = [triad.origin[0], triad.origin[1], triad.origin[2]
       + triad._length() * 0.5]
at = vp.project(tip)
mouse(QtCore.QEvent.MouseButtonPress, at)
mouse(QtCore.QEvent.MouseButtonRelease, at, held=QtCore.Qt.NoButton)
pump()
check("the view answers it as a pick", heard and near(middle_now(),
                                                      (20, 10, 5)), heard)

print("pulled out by an arrow")
if not dialog.first.pick.picking:
    dialog.arm(dialog.first.pick)
    pump()
o = triad.origin
grip = [o[0], o[1], o[2] + triad._length() * 0.6]
before = middle_now()
drag(grip, [grip[0], grip[1], grip[2] + 50])
now = middle_now()
check("up it goes, and nowhere else", near(now[:2], before[:2])
      and abs(now[2] - before[2] - 50) < 2.0, (before, now))
check("Move Z says so", abs(dialog.dz.value() - 50) < 2.0
      and dialog.dx.text() in ("0", "0 mm"), dialog.dz.text())
check("still picking what it was", dialog.first.pick.picking)

print("turned by the arcs, about its middle")
for about, want in ((2, (20, 40, 10)), (0, (20, 10, 40)), (1, (10, 20, 40))):
    # a quarter each: 40 x 20 x 10 turned about Z, then X, then Y
    was_size, start = size_now(), middle_now()
    drag(on_arc(about, 5, start), on_arc(about, 94, start))
    size = size_now()
    expect = list(was_size)
    i, j = (about + 1) % 3, (about + 2) % 3
    expect[i], expect[j] = expect[j], expect[i]
    check("about %s, a quarter, square" % "XYZ"[about],
          near(size, expect, 0.05), (was_size, size))
    check("its middle where it was", near(middle_now(), start, 0.05),
          (start, middle_now()))
shot("turned")
start = middle_now()
drag(on_arc(2, 20, start), on_arc(2, 50, start))
turned = placing.start_of((0, 0, 0), [dialog.rx.value(), dialog.ry.value(),
                                      dialog.rz.value()]).matrix()
check("anything between as well, the numbers with it", np.abs(
    turned - made._stand.placement.matrix()).max() < 1e-4
    and not made.error, made.error)
check("its middle still", near(middle_now(), start, 0.05))

band.setChecked(True)
pump()
check("Position opened, its numbers are there", not dialog.dx.isHidden()
      and not dialog.rz.isHidden())

print("kept")
before = middle_now()
dialog.commit()
pump()
again = Document.load(win.document.save(os.path.join(WORK, "Both.icpart")))
again.rebuild()
kept = again.features[-1]
b = kernel.bounding_box(kept._made[1])
check("saved and opened, it stands there", near(
    [(b[i] + b[i + 3]) / 2 for i in range(3)], before, 0.05), before)

print("one that follows the assembly")
win.edit_feature(win.document.features[-1].id)
pump()
dialog = win._active_dialog
check("Position left open stays open",
      dialog.form._sections["Position"].isChecked())
dialog.feature.placed = False
dialog._place_triad()
check("is moved there, not here: no handles", dialog._triad.origin is None)
dialog.feature.placed = True
dialog.cancel()
pump()

win.document.modified = False
print()
print("FAILED: %s" % FAILS if FAILS else "ALL PASSED")
sys.stdout.flush()
os._exit(1 if FAILS else 0)
