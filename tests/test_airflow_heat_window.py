"""Airflow in an assembly, on its own so it runs beside the other: a lid
with a hair of a gap, and a warm board in it."""
import os
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402,F401

os.environ.setdefault("INVENTCRAFT_SETTINGS_ORG", "IITEG-tests")

from PySide6 import QtCore, QtGui, QtTest, QtWidgets  # noqa: E402

from inventcraft.core import kernel                                    # noqa: E402
from inventcraft.core.assembly import AssemblyDocument  # noqa: E402
from inventcraft.core.document import Document  # noqa: E402
from inventcraft.core.features import CUT, PrimitiveFeature  # noqa: E402
from inventcraft.simulation import airflow as air  # noqa: E402
from inventcraft.simulation import airflow_view as view  # noqa: E402
from inventcraft.simulation import study as st  # noqa: E402

app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
from inventcraft.ui import icons, theme  # noqa: E402
from inventcraft.ui import main_window as mw  # noqa: E402

theme.set_theme(os.environ.get("IC_THEME", "light"))
icons.use_theme(theme.current_theme())
theme.apply_colours()
app.setStyleSheet(theme.stylesheet())
FAILS = []
WORK = tempfile.mkdtemp(prefix="ic_airw_")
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


def add(d, kind, size, at, cut=False):
    f = PrimitiveFeature()
    f.kind = kind
    f.a, f.b, f.c = [str(v) for v in tuple(size) + (0,)][:3]
    f.origin = [str(v) for v in at]
    if cut:
        f.operation = CUT
    d.add_feature(f)


def shot(name):
    if SHOTS:
        os.makedirs(SHOTS, exist_ok=True)
        pump(30)
        if flow.dialog is not None:
            flow.dialog.grab().save(os.path.join(SHOTS, name + "_form.png"))
        path = os.path.join(SHOTS, name + ".png")
        vp.grab_image(path)
        # a window's own picture leaves the 3D view black: put it in
        whole = win.grab()
        at = vp.mapTo(win, QtCore.QPoint(0, 0))
        paint = QtGui.QPainter(whole)
        paint.drawImage(QtCore.QRectF(at, QtCore.QSizeF(vp.size())),
                        QtGui.QImage(path))
        paint.end()
        whole.save(os.path.join(SHOTS, name + "_window.png"))


def click(point):
    x, y = vp.project(point)
    at = QtCore.QPoint(int(x), int(y))
    QtTest.QTest.mouseMove(vp, at)
    pump(6)
    QtTest.QTest.mouseClick(vp, QtCore.Qt.LeftButton, QtCore.Qt.NoModifier,
                            at)
    pump(10)


def solve():
    ok = flow.simulate()
    began = time.time()
    end = began + 300
    while flow.running and time.time() < end:
        pump(5)
    pump()
    print("  %.0f s" % (time.time() - began), flush=True)
    return ok and not flow.running


win = mw.MainWindow()
win.resize(1500, 950)
win.show()
pump()
flow, vp = win.airflow, win.viewport
buttons = win.ribbon._buttons

print("an assembly: box, lid with a hair of a gap, board")


def saved(name, *steps):
    d = Document()
    for step in steps:
        add(d, *step)
    d.rebuild()
    path = os.path.join(WORK, name + ".icpart")
    d.save(path)
    return path


asm = AssemblyDocument()
asm.place(saved("Box", ("box", (140, 90, 47.5), (0, 0, 0)),
                ("box", (135, 85, 60), (2.5, 2.5, 2.5), True),
                *[("box", (10, 40, 4), (135, 40, 10 + 7 * k), True)
                  for k in range(5)]))
lid = asm.place(saved("Lid", ("box", (140, 90, 2.5), (0, 0, 0)),
                      ("cylinder", (15, 10), (30, 30, -3), True)))
lid.placement.position = [0, 0, 47.7]
board = asm.place(saved("Board", ("box", (110, 65, 1.6), (0, 0, 0)),
                        ("box", (24, 24, 12), (45, 18, 1.6))))
board.placement.position = [15, 12, 7]
asm.rebuild()
path = os.path.join(WORK, "Unit.icasm")
asm.save(path)
win.open_path(path)
pump()
check("in, from an assembly", flow.enter())
vp.set_view("iso")
vp.fit_all()
pump(40)
seen = vp.view_direction()
d = flow.add(air.BLOWER)
# the rim nearest the eye
click((30, 45, 50.2))
check("the lid's rim, on the lid", len(d.item.targets) == 1
      and d.item.targets[0].occurrence, (d.said.text(), seen))
d.accept()
pump()
d = flow.add(air.OPENING)
for k in range(5):
    click((140, 60, 10 + 7 * k))
click((140, 20, 25))
check("a face hit by mistake costs nothing", "Clear the opening" in
      win.status_message.text(), win.status_message.text())
check("the box's slots", len(d.item.targets) == 20, (
    len(d.item.targets), d.said.text()))
d.accept()
pump()
flow.study.fineness = 0.3
check("solved, the hair of a gap no matter", solve()
      and flow.result is not None, flow.failed)
check("drawn", bool(flow._map) and bool(flow._glass))
shot("7_assembly")

print("and a warm chip on the board")
check("no heat to look at yet",
      not flow.panel.what.buttons["heat"].isVisible())
d = flow.add(air.WARM)
check("a part is asked for", "face of the part" in d.said.text(),
      d.said.text())
chip = max(kernel.faces(board.shape),
           key=lambda f: kernel.shape_centre(f)[2])
d.take([st.capture(asm, chip, board.id)])
d.flow.setText("nothing(")
check("a size that is none is said", not d.ok.isEnabled())
d.flow.setText("2 * 3")
check("six watts", d.ok.isEnabled() and "6 W" in d.summary.text(),
      (d.said.text(), d.summary.text()))
d.accept()
pump()
check("solved with its heat", solve() and flow.result.t is not None,
      flow.failed)
warm = flow.result.summary["warm"]
print("  " + ascii(flow.panel.out.toPlainText()).replace("\\n", "\n  "))
check("six watts in and out", abs(warm["vented"] + warm["shed"] - 6) < 0.06,
      warm)
check("the board is the warmest", max(warm["bodies"], key=lambda b: b[
    "high"])["name"].startswith("Board"), warm)
flow.panel.what.set_value("heat")
flow.panel.axis.set_value("2")
flow.show_result()
check("drawn by its heat", bool(flow._map)
      and flow.panel.what.buttons["heat"].isVisible()
      and not flow.panel.stale.isVisible())
shot("8_heat")
flow.panel.what.set_value("paths")
flow.panel.by.set_value("heat")
flow.show_result()
check("the paths by how warm the air is", flow.panel.by.isVisible()
      and flow.panel.legend.title.startswith("Temperature")
      and flow.panel.legend.bands.high < warm["high"],
      (flow.panel.legend.title, flow.panel.legend.bands.high))
got = flow.result
shown = view.paths(got, what="heat")
speed = view.paths(got)
check("told apart from the speed, and never over the warmest part",
      len(shown.points) == len(speed.points)
      and (shown.colours != speed.colours).any()
      and shown.low == warm["air"]
      and warm["leaves"] < shown.high < warm["high"],
      (shown.low, shown.high))
shot("9_warm_paths")
flow.panel.play.setChecked(True)
pump(30)
at = flow._at
pump(60)
check("and the air is seen going", len(flow._frames) > 8 and flow._at != at,
      (len(flow._frames), at))
if SHOTS:
    flow._clock.stop()
    for k in range(len(flow._frames)):
        flow._tick()
        vp.grab_image(os.path.join(SHOTS, "go_%02d.png" % k))
flow.panel.what.set_value("speed")
flow.show_result()
check("which stops with another view", not flow._frames)
flow.leave()
print("%d FAILED: %s" % (len(FAILS), FAILS) if FAILS else "ALL PASSED")
sys.stdout.flush()
os._exit(1 if FAILS else 0)
