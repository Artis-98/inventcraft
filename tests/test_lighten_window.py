"""The Lighter Shape study in the Simulation window: a bracket."""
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

print("a bracket's block")
win.open_path(part("Bracket", (
    ("box", (160, 50, 90), (0, 0, 0), False),
    ("cylinder", (8, 60, 0), (140, 25, -5), True))))
pump()
sim.enter()
doc = win.document
sim.keep_item(core.Item(core.FIXED, targets=[
    core.capture(doc, face_at(doc, x=0.0))]))
bore = min(kernel.faces(doc.shape), key=lambda f: abs(
    kernel.shape_centre(f)[0] - 140) + abs(kernel.face_area(f) - 4524) / 10)
sim.keep_item(core.Item(core.FORCE, value="800", direction=(0, 0, -1),
                        targets=[core.capture(doc, bore)]))
panel = sim.panel
panel.kind.setCurrentIndex(panel.kind.findData(core.SHAPE))
panel.kind.activated.emit(panel.kind.currentIndex())
pump()


def fill(box):
    box.show()
    fill.seen = (box.keep.isVisible(), box.turns.isVisible(),
                 box.shapes.isVisible())
    box.keep.setValue(30)
    box.fine.setValue(0.6)
    box.accept()
    return QtWidgets.QDialog.Accepted


from inventcraft.ui import simulation_ui  # noqa: E402

simulation_ui.SettingsDialog.exec = fill
sim.settings()
rows = [panel.tree.topLevelItem(i).text(0)
        for i in range(panel.tree.topLevelItemCount())]
check("how much to keep is asked and shown", fill.seen == (
    True, False, False) and "Keep  (30%)" in rows, (fill.seen, rows))
start = time.time()
check("solved", solve() and isinstance(sim.result, core.ShapeResult),
      sim.failed)
print("  %.0f s\n  %s" % (time.time() - start, ascii("\n".join(
    sim.result.lines())).replace("\\n", "\n  ")))
check("shown, with a button to save it", bool(sim._map)
      and panel.save.isVisible() and not panel.what.isVisible()
      and not panel.play.isVisible())
shot("s1_lighter")
path = os.path.join(WORK, "left.stl")
check("saved", sim.save_shape(path) == path and os.path.getsize(path) > 9999)
panel.kind.setCurrentIndex(panel.kind.findData(core.STRESS))
panel.kind.activated.emit(panel.kind.currentIndex())
pump()
check("a stress study again, its picture as before", solve()
      and isinstance(sim.result, core.Result) and panel.what.isVisible()
      and not panel.save.isVisible(), sim.failed)
sim.leave()
print("%d FAILED: %s" % (len(FAILS), FAILS) if FAILS else "ALL PASSED")
sys.stdout.flush()
os._exit(1 if FAILS else 0)
