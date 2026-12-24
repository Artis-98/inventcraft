"""Vibration and buckling in the Simulation environment: a motor bracket
that rings, shown moving, and a thin strut that buckles."""
import os
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402,F401

os.environ.setdefault("INVENTCRAFT_SETTINGS_ORG", "IITEG-tests")

from PySide6 import QtWidgets  # noqa: E402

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
        win.grab().save(os.path.join(SHOTS, name + "_window.png"))


def solve():
    ok = sim.simulate()
    end = time.time() + 120
    while sim.running and time.time() < end:
        pump(5)
    pump()
    return ok


win = mw.MainWindow()
win.resize(1500, 950)
win.show()
pump()

print("a motor bracket")
win.open_path(part("Bracket", (
    ("box", (4, 70, 50), (0, 0, 0), False),
    ("box", (90, 70, 4), (0, 0, 46), False),
    ("cylinder", (11, 20, 0), (50, 35, 40), True)) + tuple(
        ("cylinder", (1.7, 20, 0), (50 + a, 35 + b, 40), True)
        for a in (-15.5, 15.5) for b in (-15.5, 15.5))))
pump()
sim, vp = win.simulation, win.viewport
sim.enter()
item = core.Item(core.FIXED, targets=[
    core.capture(win.document, face_at(win.document, x=0.0))])
sim.keep_item(item)
panel = sim.panel
panel.kind.setCurrentIndex(panel.kind.findData(core.VIBRATION))
panel.kind.activated.emit(panel.kind.currentIndex())
pump()
check("a study of how it rings", sim.study.kind == core.VIBRATION
      and win.document.studies[0]["kind"] == core.VIBRATION)
rows = [panel.tree.topLevelItem(i).text(0)
        for i in range(panel.tree.topLevelItemCount())]
check("its shapes and the motor are in the tree", "Shapes  (6)" in rows
      and "Motor speed  (not given)" in rows and "no part" in rows[1], rows)


def fill(box):
    box.show()
    fill.seen = (box.shapes.isVisible(), box.turns.isVisible())
    box.shapes.setValue(4)
    box.speed.setText("60 * 500")
    box.accept()
    return QtWidgets.QDialog.Accepted


from inventcraft.ui import simulation_ui  # noqa: E402

simulation_ui.SettingsDialog.exec = fill
sim.settings()
check("four shapes and a motor", sim.study.modes == 4
      and sim.study.speed == "60 * 500" and fill.seen == (True, False),
      (sim.study.modes, sim.study.speed, fill.seen))
check("no load is asked for", solve() and sim.result is not None,
      sim.failed)
check("four shapes to look at", panel.what.count() == 4
      and "Hz" in panel.what.itemText(0) and panel.play.isVisible()
      and not panel.scale.isVisible(), panel.what.count())
check("and what the motor does", "30000 rpm" in panel.out.toPlainText(),
      panel.out.toPlainText())
vp.set_view("iso")
vp.fit_all()
shot("bracket_1")
panel.what.setCurrentIndex(1)
check("another shape is another picture", sim.result.pick == 1
      and len(sim._map) > 5)
shot("bracket_2")

print("moving")
start = time.time()
panel.play.setChecked(True)
made = time.time() - start
check("its pictures are made", len(sim._frames) > 5 and made < 12, made)
shown = set()
end = time.time() + 1.5
while time.time() < end:
    app.processEvents()
    shown.add(tuple(any(vp.context.IsDisplayed(a) for a in f)
                    for f in sim._frames))
    time.sleep(0.01)
check("one at a time, one after another", len(shown) > 5
      and all(sum(s) == 1 for s in shown), (len(shown), made))
if SHOTS:
    sim._clock.stop()
    for i in range(24):
        sim._tick()
        vp.grab_image(os.path.join(SHOTS, "move_%02d.png" % i))
    sim._clock.start()
panel.what.setCurrentIndex(0)
pump()
check("and goes on in another shape", sim._clock.isActive()
      and sim.result.pick == 0)
panel.play.setChecked(False)
pump()
check("at rest again", not sim._frames and not sim._clock.isActive()
      and all(vp.context.IsDisplayed(a) for a in sim._map))
panel.play.setChecked(True)
sim.leave()
pump()
check("out while it moves: the part as it was", not sim._frames
      and not sim._clock.isActive()
      and vp.context.IsDisplayed(vp.model_ais))
sim.enter()
pump()
check("in again, the study is still there", sim.study.speed == "60 * 500"
      and panel.kind.currentData() == core.VIBRATION)
sim.leave()

print("a strut")
win.open_path(part("Strut", (
    ("box", (200, 20, 5), (0, 0, 0), False),)))
pump()
sim.enter()
sim.keep_item(core.Item(core.FIXED, targets=[
    core.capture(win.document, face_at(win.document, x=0.0))]))
sim.keep_item(core.Item(core.FORCE, value="1000", direction=(-1, 0, 0),
              targets=[core.capture(win.document,
                                    face_at(win.document, x=200.0))]))
check("stress first", solve() and isinstance(sim.result, core.Result)
      and not panel.play.isVisible() and panel.scale.isVisible(),
      sim.failed)
sim.set_kind(core.BUCKLING)
check("the same loads, another question", sim.result is None
      and len(sim.study.items) == 2)
check("solved", solve() and isinstance(sim.result, core.ModesResult),
      sim.failed)
check("2.7 times, by hand", abs(sim.result.summary["values"][0] - 2.698)
      < 0.03, sim.result.summary["values"])
check("and that this is little is said", "3 is usual"
      in panel.out.toPlainText())
vp.set_view("iso")
vp.fit_all()
shot("strut")
win.undo()
pump()
check("undone: a stress study again", sim.study.kind == core.STRESS
      and panel.kind.currentData() == core.STRESS)
sim.leave()

win.document.modified = False
print("ALL PASSED" if not FAILS else "FAILED: %s" % FAILS)
sys.stdout.flush()
os._exit(1 if FAILS else 0)
