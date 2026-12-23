"""The Simulation environment (#275): in, a support and a load put on by
clicking the model, solved, coloured, and out with the model as it was."""
import math
import os
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402,F401

os.environ.setdefault("INVENTCRAFT_SETTINGS_ORG", "IITEG-tests")

from PySide6 import QtCore, QtTest, QtWidgets  # noqa: E402

from inventcraft.core import kernel, materials  # noqa: E402
from inventcraft.core.assembly import AssemblyDocument  # noqa: E402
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
WORK = tempfile.mkdtemp(prefix="ic_simw_")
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


def box(name, size, holes=()):
    d = Document()
    b = PrimitiveFeature()
    b.kind = "box"
    b.a, b.b, b.c = [str(v) for v in size]
    d.add_feature(b)
    for x, y in holes:
        h = PrimitiveFeature()
        h.kind, h.a, h.b = "cylinder", "5", str(size[2] * 3)
        h.origin = [str(x), str(y), str(-size[2])]
        h.operation = CUT
        d.add_feature(h)
    d.material = STEEL
    d.rebuild()
    path = os.path.join(WORK, name + ".icpart")
    d.save(path)
    return path


def shot(name):
    if SHOTS:
        os.makedirs(SHOTS, exist_ok=True)
        pump(40)
        win.viewport.grab_image(os.path.join(SHOTS, name + ".png"))
        win.grab().save(os.path.join(SHOTS, name + "_window.png"))


def click(point):
    """Click the model where a point of it is on screen."""
    x, y = win.viewport.project(point)
    at = QtCore.QPoint(int(x), int(y))
    QtTest.QTest.mouseMove(win.viewport, at)
    pump(6)
    QtTest.QTest.mouseClick(win.viewport, QtCore.Qt.LeftButton,
                            QtCore.Qt.NoModifier, at)
    pump(10)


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

print("a part")
win.open_path(box("Beam", (100, 10, 10)))
pump()
sim, vp = win.simulation, win.viewport
buttons = win.ribbon._buttons
check("a part has Environments, without Studio",
      buttons[mw.TAB_ENVIRONMENTS].isVisible()
      and not win._studio_button.isVisibleTo(win._studio_button.parent()))
check("in, with its tab and its panel", sim.enter()
      and buttons[mw.TAB_SIMULATION].isVisible() and sim.dock.isVisible())
check("and nothing changed", not win.document.studies
      and not win.document.modified)
sim.simulate()
check("Simulate with nothing on it says what is missing",
      "support" in sim.panel.step.text(), sim.panel.step.text())

print("a support and a load, clicked on")
vp.set_view("iso")
vp.fit_all()
pump(40)
seen = vp.view_direction()
end = next(x for x in (0, 100) if (x - 50) * seen[0] > 0)
dialog = sim.add(core.FIXED)
pump()
check("no OK before there is a pick", not dialog.ok.isEnabled())
click((end, 5, 5))
check("the end is taken", len(dialog.item.targets) == 1
      and dialog.ok.isEnabled(), dialog.said.text())
click((end, 5, 5))
check("and let go when clicked again", not dialog.item.targets)
click((end, 5, 5))
dialog.accept()
pump()
dialog = sim.add(core.FORCE)
dialog.take(core.capture(win.document, next(
    f for f in kernel.faces(win.document.shape)
    if math.dist(kernel.shape_centre(f), (100 - end, 5, 5)) < 0.1)))
dialog.way.setCurrentIndex(next(i for i, (t, _d) in enumerate(
    __import__("inventcraft.ui.simulation_ui", fromlist=["WAYS"]).WAYS)
    if t == "-Z"))
dialog.value.setText("oops(")
check("a size that is none is said at once", not dialog.ok.isEnabled()
      and dialog.said.text(), dialog.said.text())
dialog.value.setText("50 * 2")
check("and an expression is one", dialog.ok.isEnabled(),
      dialog.said.text())
dialog.accept()
pump()
check("kept with the part", len(win.document.studies) == 1
      and len(win.document.studies[0]["items"]) == 2)
check("in the tree", sim.panel.tree.topLevelItem(1).child(0).text(0)
      == "Force 1  (50 * 2 N)", sim.panel.tree.topLevelItem(1).childCount())
check("drawn on the model", len(sim._marks) > 2)
shot("part_setup")
dialog = sim.add(core.PIN)
dialog.take(core.capture(win.document, kernel.faces(win.document.shape)[0]))
check("a pin refuses a flat face", not dialog.ok.isEnabled()
      and "round" in dialog.said.text(), dialog.said.text())
win._on_escape()
pump()
check("Esc closes the dialog and stays in", sim.dialog is None
      and sim.active)

print("solved")
check("it starts", solve())
check("and answers", sim.result is not None and not sim.failed, sim.failed)
check("as by hand", abs(sim.result.summary["max_displacement"] - 0.1905)
      < 0.006, sim.result.summary["max_displacement"])
check("the colours stand in for the part", len(sim._map) > 5
      and not vp.context.IsDisplayed(vp.model_ais))
check("the numbers are in the panel", "Highest stress" in
      sim.panel.out.toPlainText())
vp.fit_all()
shot("part_result")
for i in range(sim.panel.what.count()):
    sim.panel.what.setCurrentIndex(i)
check("every kind of colour draws", len(sim._map) > 5)
sim.panel.what.setCurrentIndex(0)
sim.toggle_result()
check("Show Result off: the part again", not sim._map
      and vp.context.IsDisplayed(vp.model_ais))
sim.toggle_result()

print("changed since")
win.document.features[0].a = "120"
win.rebuild()
pump()
check("a longer part takes the colours off and says so", not sim._map
      and sim.stale and "changed" in sim.panel.step.text(),
      sim.panel.step.text())
check("the picks went along", all(core.placed(win.document, t) is not None
      for i in sim.study.items for t in i.targets))
sim.gravity(True)
sim.suppress(sim.study.items[1].id)
check("Gravity alone will do", solve() and sim.result is not None
      and sim.result.summary["weight"] > 0, sim.failed)
win.undo()
pump()
check("Undo brings the load back", not sim.study.items[1].suppressed)

print("studies")
sim.new()
check("another one", sim.study.name == "Study 2" and not sim.study.items
      and len(win.document.studies) == 2)
sim.rename("Lifted")
sim.open("Study 1")
check("and back to the first", len(sim.study.items) == 2)
sim.open("Lifted")
sim.delete_study()
check("deleted", [s["name"] for s in win.document.studies] == ["Study 1"])
sim.leave()
pump()
check("out: the part, its tab, and no marks", not sim.active
      and not sim._marks and vp.context.IsDisplayed(vp.model_ais)
      and not buttons[mw.TAB_SIMULATION].isVisible()
      and win.view_picker is None)

check("its finish went and came back with it", all(
    vp.context.IsDisplayed(a) for some in vp._textures.values()
    for a in some))

print("a welded bracket")
base = box("Base", (120, 60, 8), ((15, 15), (15, 45), (105, 15), (105, 45)))
rib = box("Rib", (8, 60, 70))
asm = AssemblyDocument()
low, up = asm.place(base), asm.place(rib)
up.placement.position = [56, 0, 8]
asm.rebuild()
path = os.path.join(WORK, "Bracket.icasm")
asm.save(path)
win.open_path(path)
pump()
check("in, from an assembly", sim.enter() and win._studio_button.isVisibleTo(
    win._studio_button.parent()))
doc = win.assembly
low, up = doc.occurrences
vp.set_view("iso")
vp.fit_all()
pump(40)
seen = vp.view_direction()
dialog = sim.add(core.FIXED)
for f in kernel.faces(low.shape):
    c = kernel.shape_centre(f)
    if any(math.dist(c[:2], q) < 0.5 for q in ((15, 15), (15, 45), (105, 15),
                                               (105, 45))):
        dialog.take(core.capture(doc, f, low.id))
check("four bolt holes held", len(dialog.item.targets) == 4)
dialog.accept()
dialog = sim.add(core.FORCE)
click((60, 30, 78))
check("a click on a component takes its own face",
      len(dialog.item.targets) == 1
      and dialog.item.targets[0].occurrence == up.id,
      [t.to_dict() for t in dialog.item.targets])
dialog.value.setText("800")
dialog.way.setCurrentIndex(1)
dialog.accept()
pump()
shot("weld_setup")
check("solved", solve() and sim.result is not None, sim.failed)
check("both components are put away for the colours", not any(
    vp.context.IsDisplayed(a) for a in vp._component_ais.values()))
check("and the finish laid on them", not any(
    vp.context.IsDisplayed(a) for some in vp._textures.values()
    for a in some))
check("the reactions balance", abs(sim.result.summary["reactions"][0][
    "force"][0] + 800) < 1, sim.result.summary["reactions"])
vp.fit_all()
shot("weld_result")
sim.leave()
pump()
check("and they come back", all(vp.context.IsDisplayed(a)
                                for a in vp._component_ais.values()))

win.document.modified = False
print("ALL PASSED" if not FAILS else "FAILED: %s" % FAILS)
sys.stdout.flush()
os._exit(1 if FAILS else 0)
