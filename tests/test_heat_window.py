"""Heat in the Simulation environment: a chip under an aluminium heatsink on
a printed plate."""
import os
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402,F401

os.environ.setdefault("INVENTCRAFT_SETTINGS_ORG", "IITEG-tests")

from PySide6 import QtWidgets  # noqa: E402

from inventcraft.core import kernel  # noqa: E402
from inventcraft.core.assembly import AssemblyDocument  # noqa: E402
from inventcraft.core.constraints3d import Placement  # noqa: E402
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
WORK = tempfile.mkdtemp(prefix="ic_heatw_")
SHOTS = os.environ.get("IC_SHOT")

def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + ("" if cond else "  " + ascii(extra)))
    if not cond:
        FAILS.append(name)


def pump(n=20):
    for _ in range(n):
        app.processEvents()
        time.sleep(0.004)


def part(name, material, solids):
    d = Document()
    for kind, sizes, at, cut in solids:
        f = PrimitiveFeature()
        f.kind = kind
        f.a, f.b, f.c = [str(v) for v in sizes]
        f.origin = [str(v) for v in at]
        if cut:
            f.operation = CUT
        d.add_feature(f)
    d.material = material
    d.rebuild()
    path = os.path.join(WORK, name + ".icpart")
    d.save(path)
    return path


def top_of(occurrence):
    return max(kernel.faces(occurrence.shape), key=lambda f: (
        round(kernel.shape_centre(f)[2], 3), kernel.face_area(f)))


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

part("Plate", "PETG", (("box", (90, 70, 3), (0, 0, 0), False),))
part("Chip", "Copper", (("box", (16, 16, 2), (0, 0, 0), False),))
part("Heatsink", "Aluminium 6063", (
    ("box", (40, 40, 4), (0, 0, 0), False),) + tuple(
        ("box", (1.6, 40, 18), (0.2 + 7.6 * i, 0, 4), False)
        for i in range(6)))
doc = AssemblyDocument()
for name, at in (("Plate", (0, 0, 0)), ("Chip", (37, 27, 3)),
                 ("Heatsink", (25, 15, 5))):
    one = doc.place(os.path.join(WORK, name + ".icpart"))
    one.placement = Placement([float(v) for v in at], [0.0, 0.0, 0.0])
doc.rebuild()
path = os.path.join(WORK, "Cooler.icasm")
doc.save(path)
win.open_path(path)
pump()
doc = win.assembly
plate, chip, sink = doc.occurrences
sim, vp = win.simulation, win.viewport
sim.enter()
panel = sim.panel
shown = {g.title: g.isVisibleTo(g.parentWidget()) for g in sim.groups}
check("a stress study has no heat on its ribbon", shown == {
    "Constraints": True, "Loads": True, "Heat": False}, shown)
sim.set_kind(core.HEAT)
shown = {g.title: g.isVisibleTo(g.parentWidget()) for g in sim.groups}
check("a heat study has only that", shown == {
    "Constraints": False, "Loads": False, "Heat": True}, shown)
sim.simulate()
check("nothing warms it is said", "warms" in panel.step.text(),
      panel.step.text())

dialog = sim.add(core.HEATING)
check("a source is in watts, with no direction", dialog.way is None
      and dialog.flip is None and dialog.whole is not None)
dialog.take(core.capture(doc, top_of(chip), chip.id))
dialog.value.setText("4 * 2")
dialog.whole.setChecked(True)
check("fine", dialog.ok.isEnabled(), dialog.said.text())
dialog.accept()
dialog = sim.add(core.COOLING)
fins = [f for f in kernel.faces(sink.shape)
        if kernel.bounding_box(f)[5] > 10 and kernel.face_area(f) > 300]
for f in fins:
    dialog.take(core.capture(doc, f, sink.id))
dialog.value.setText("0")
check("cooling by nothing is refused", not dialog.ok.isEnabled()
      and "no heat" in dialog.said.text(), dialog.said.text())
dialog.value.setText("30")
dialog.air.setText("oops(")
check("and air that is no number", not dialog.ok.isEnabled())
dialog.air.setText("25")
dialog.accept()
pump()
rows = [panel.tree.topLevelItem(i) for i in range(
    panel.tree.topLevelItemCount())]
check("in the tree", rows[0].child(0).text(0) == "Heat Source 1  (4 * 2 W)"
      and rows[0].childCount() == 2
      and rows[2].text(0).startswith("Air around it  (22"),
      [r.text(0) for r in rows])
vp.set_view("iso")
vp.fit_all()
shot("cooler_setup")
check("solved", solve() and isinstance(sim.result, core.HeatResult),
      sim.failed)
s = sim.result.summary
check("8 W in, 8 W out", abs(sum(o["watts"] for o in s["out"]) - 8) < 0.02,
      s["out"])
check("the most by the fins", s["out"][0]["watts"] > 5, s["out"])
check("two pictures to look at, and nothing to scale or play",
      panel.what.count() == 2 and not panel.scale.isVisible()
      and not panel.play.isVisible())
vp.fit_all()
shot("cooler")
print("  " + ascii(panel.out.toPlainText()).replace("\\n", "\n  "))
panel.what.setCurrentIndex(1)
check("where it flows draws too", len(sim._map) > 5)
sim.set_kind(core.STRESS)
check("back to stress: the heat is kept but not asked about",
      len(sim.study.items) == 2 and panel.tree.topLevelItem(0).childCount()
      == 0 and sim.groups[0].isVisibleTo(sim.groups[0].parentWidget()))
sim.leave()

win.document.modified = False
print("ALL PASSED" if not FAILS else "FAILED: %s" % FAILS)
sys.stdout.flush()
os._exit(1 if FAILS else 0)
