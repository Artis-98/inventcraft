"""Wind on a sign and water in a tank, put on in the Simulation window."""
import os
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402,F401

os.environ.setdefault("INVENTCRAFT_SETTINGS_ORG", "IITEG-tests")

from PySide6 import QtCore, QtGui, QtWidgets  # noqa: E402

from inventcraft.core import kernel, materials  # noqa: E402
from inventcraft.core.document import Document  # noqa: E402
from inventcraft.core.features import CUT, PrimitiveFeature  # noqa: E402
from inventcraft.simulation import study as core  # noqa: E402

app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
from inventcraft.ui import main_window as mw  # noqa: E402

from inventcraft.ui import icons, theme  # noqa: E402

theme.set_theme(os.environ.get("IC_THEME", "light"))
icons.use_theme(theme.current_theme())
theme.apply_colours()
app.setStyleSheet(theme.stylesheet())
FAILS = []
WORK = tempfile.mkdtemp(prefix="ic_modw_")
SHOTS = os.environ.get("IC_SHOT")
STEEL = next(n for n, m in materials.library().materials.items()
             if abs(m.youngs_modulus - 210.0) < 1e-6 and m.yield_strength > 0)


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + ("" if cond else "  " + ascii(extra)))
    if not cond:
        FAILS.append(name)


def pump(n=20):
    for _ in range(n):
        app.processEvents()
        time.sleep(0.004)


def part(name, solids):
    d = Document()
    for kind, sizes, at, cut in solids:
        f = PrimitiveFeature()
        f.kind = kind
        f.a, f.b, f.c = [str(v) for v in sizes]
        f.origin = [str(v) for v in at]
        if cut:
            f.operation = CUT
        d.add_feature(f)
    d.material = STEEL
    d.rebuild()
    path = os.path.join(WORK, name + ".icpart")
    d.save(path)
    return path


def face_at(d, x=None, z=None):
    """The biggest flat face there."""
    def fits(f):
        b = kernel.bounding_box(f)
        return (x is None or abs(b[0] - x) + abs(b[3] - x) < 1e-3) and (
            z is None or abs(b[2] - z) + abs(b[5] - z) < 1e-3)
    return max((f for f in kernel.faces(d.shape) if fits(f)),
               key=kernel.face_area)


def shot(name):
    if SHOTS:
        os.makedirs(SHOTS, exist_ok=True)
        pump(40)
        win.viewport.grab_image(os.path.join(SHOTS, name + ".png"))
        if sim.dialog is not None:
            sim.dialog.grab().save(os.path.join(SHOTS, name + "_form.png"))
        whole = win.grab()
        at = vp.mapTo(win, QtCore.QPoint(0, 0))
        paint = QtGui.QPainter(whole)
        paint.drawImage(QtCore.QRectF(at, QtCore.QSizeF(vp.size())),
                        QtGui.QImage(os.path.join(SHOTS, name + ".png")))
        paint.end()
        whole.save(os.path.join(SHOTS, name + "_window.png"))


def solve():
    ok = sim.simulate()
    end = time.time() + 600
    while sim.running and time.time() < end:
        pump(5)
    pump()
    return ok


win = mw.MainWindow()
win.resize(1500, 950)
win.show()
pump()

sim, vp = win.simulation, win.viewport

print("a sign in the wind")
win.open_path(part("Sign", (
    ("box", (160, 160, 10), (0, 0, 0), False),
    ("box", (30, 30, 700), (65, 65, 10), False),
    ("box", (12, 500, 300), (95, -170, 400), False))))
pump()
sim.enter()
sim.keep_item(core.Item(core.FIXED, targets=[
    core.capture(win.document, face_at(win.document, z=0.0))]))
check("Wind and Water are on the ribbon", all(
    win.ribbon.findChildren(QtWidgets.QToolButton) and any(
        b.text().replace("\n", " ").strip() == t for b in
        win.ribbon.findChildren(QtWidgets.QToolButton))
    for t in ("Wind", "Water")))
d = sim.add(core.WIND)
pump()
check("no face is asked for", d.ok.isEnabled() and not d.pick.isVisible(),
      d.said.text())
check("and what it comes to is said", "108 km/h" in d.said.text()
      and "731 N" in d.said.text(), d.said.text())
d.preset.setCurrentIndex(1)
pump()
check("a flat sign takes more", d.item.factor == "1.8"
      and not d.number.isVisible(), d.item.factor)
d.preset.setCurrentIndex(d.preset.count() - 1)
pump()
check("or a number of your own", d.number.isVisible())
d.number.setText("x")
check("which has to be one", not d.ok.isEnabled())
d.preset.setCurrentIndex(1)
d.value.setText("0")
check("no wind is refused", not d.ok.isEnabled())
d.value.setText("25")
shot("w1_wind")
d.accept()
pump()
load = sim.study.items[-1]
check("kept, blowing along X", load.kind == core.WIND and tuple(
    load.direction) == (1, 0, 0) and load.factor == "1.8", load)
check("arrows show it coming", bool(sim._marks))
check("solved", solve() and sim.result is not None, sim.failed)
check("what it pushes with is told", "pushes with" in " ".join(
    sim.result.lines()), sim.result.lines())
shot("w2_wind_result")
d = sim.edit(load.id)
pump()
check("opened again as it was", d.preset.currentIndex() == 1
      and d.way.currentText() == "+X" and d.value.text() == "25",
      (d.preset.currentIndex(), d.way.currentText()))
d.reject()
sim.leave()

print("water in a tank")
START = time.time()
win.open_path(part("Tank", (
    ("box", (400, 250, 300), (0, 0, 0), False),
    ("box", (392, 242, 300), (4, 4, 4), True))))
pump()
sim.enter()
doc = win.document
sim.keep_item(core.Item(core.FIXED, targets=[
    core.capture(doc, face_at(doc, z=0.0))]))
d = sim.add(core.WATER)
check("it asks what is wet", not d.ok.isEnabled() and "Click" in
      d.said.text(), d.said.text())


def inner(f):
    b = kernel.bounding_box(f)
    return b[0] > 1 and b[3] < 399 and b[1] > 1 and b[4] < 249


for f in [f for f in kernel.faces(doc.shape) if inner(f)]:
    d.take(core.capture(doc, f))
d.value.setText("280")
sim.study.fineness = 0.5
pump()
check("five wet faces, and the push at the bottom", len(d.item.targets) == 5
      and "0.00275 MPa" in d.said.text(), d.said.text())
d.accept()
pump()
check("solved too", solve() and sim.result is not None, sim.failed)
print("  %.0f s, %s" % (time.time() - START, sim.result and
                       sim.result.lines()[-3:]))
check("the walls bulge", sim.result is not None
      and sim.result.summary["max_displacement"] > 0.001)
shot("w3_water")
sim.leave()
print("%d FAILED: %s" % (len(FAILS), FAILS) if FAILS else "ALL PASSED")
sys.stdout.flush()
os._exit(1 if FAILS else 0)
