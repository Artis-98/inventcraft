"""The 3D Milling and Machine panels in the real window, and the three
reported problems fixed with them: mitred flange corners (#433), centre
lines picked and dimensioned to (#436), the weld dialog's stray angle box
(#437)."""
import os
import shutil
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402,F401

os.environ["DATUM_SETTINGS_ORG"] = "IITEG-tests"

from PySide6 import QtCore, QtWidgets  # noqa: E402

FAILS = []
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if extra and not cond else ""))
    if not cond:
        FAILS.append(name)


def settle(ms):
    t = QtCore.QElapsedTimer()
    t.start()
    while t.elapsed() < ms:
        QtWidgets.QApplication.processEvents(QtCore.QEventLoop.AllEvents, 20)


app = QtWidgets.QApplication(sys.argv)
QtWidgets.QMessageBox.question = staticmethod(
    lambda *a, **k: QtWidgets.QMessageBox.Yes)

print("mitred flange corners (#433)")
from OCP.BRepCheck import BRepCheck_Analyzer  # noqa: E402
from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox  # noqa: E402
from OCP.TopAbs import TopAbs_EDGE  # noqa: E402

from datum.core import features, kernel, sheetmetal  # noqa: E402

plate = BRepPrimAPI_MakeBox(100, 80, 2).Shape()
edges = []
for e in kernel.explore(plate, TopAbs_EDGE):
    b = kernel.bounding_box(e)
    if abs(b[2] - 2) < 1e-6 and abs(b[5] - 2) < 1e-6 and (
            (abs(b[1]) < 1e-6 and abs(b[4]) < 1e-6)
            or (abs(b[0]) < 1e-6 and abs(b[3]) < 1e-6)):
        edges.append(e)
for position in ("inside", "adjacent"):
    square = sheetmetal.flanges(plate, edges, 2.0, 2.0, 90.0, 20.0,
                                position=position)
    mitred = sheetmetal.flanges(plate, edges, 2.0, 2.0, 90.0, 20.0,
                                position=position, corner="miter")
    check("%s: mitred corner is one valid solid" % position,
          len(kernel.solids(mitred)) == 1
          and BRepCheck_Analyzer(mitred).IsValid())
    check("%s: mitred walls run on into the corner" % position,
          kernel.volume(mitred) > kernel.volume(square))
flange = features.FlangeFeature()
check("a flange made before keeps square corners", flange.corner == "square"
      and "corner" not in flange.field_dict())
flange.corner = "miter"
back = features.Feature.from_dict(flange.to_dict())
check("a mitred one says so in the file", back.corner == "miter")

print("the weld dialog (#437)")
from datum.core import drawing as dwg  # noqa: E402
from datum.ui.drawing_tools import SymbolDialog  # noqa: E402

for kind in (dwg.WELD, dwg.DATUM_ID):
    try:
        dialog = SymbolDialog(None, kind)
    except TypeError:
        dialog = SymbolDialog(None, kind, None)
    dialog.show()
    settle(100)
    check("%s: no angle box left over in its corner" % kind,
          not dialog.turn.isVisible())
    dialog.close()

print("centre lines picked (#436)")
from datum.core.drawing import Annotation, View  # noqa: E402
from datum.ui import drawpick  # noqa: E402


class _Sheet:
    def __init__(self):
        self.views = []
        self.annotations = []


sheet = _Sheet()
view = View(id=1, x=100.0, y=100.0)
from datum.core import hlr  # noqa: E402

view.projection = hlr.Projection(lines=[], box=(-50, -50, 50, 50))
sheet.views.append(view)
sheet.annotations.append(Annotation(id=2, kind=dwg.CENTRELINE, view=1,
                                    points=[[-20.0, 0.0], [20.0, 0.0]]))
sheet.annotations.append(Annotation(id=3, kind=dwg.CENTRE_MARK, view=1,
                                    points=[[10.0, 25.0]], value=6.0))
line = drawpick.nearest(sheet, (105.0, 100.4), 1.0)
check("a centre line is a line to dimension to",
      line is not None and line.kind == drawpick.LINE, line)
end = drawpick.nearest(sheet, (80.3, 100.0), 1.0)
check("its end is a point", end is not None and end.kind == drawpick.POINT
      and abs(end.a[0] + 20) < 1e-6, end)
mark = drawpick.nearest(sheet, (110.2, 125.1), 1.0)
check("a centre mark's centre is a point",
      mark is not None and mark.kind == drawpick.POINT, mark)

print("3D Milling and the Machine panel")
from datum.ui.main_window import MainWindow  # noqa: E402

work = tempfile.mkdtemp(prefix="datum_make_")
cart = os.path.join(work, "cart")
shutil.copytree(os.path.join(ROOT, "examples", "weld-cart"), cart)
win = MainWindow()
win.resize(1500, 950)
win.show()
win.open_path(os.path.join(cart, "Caster Plate.icpart"))
settle(2500)
win.show_milling()
settle(300)
mill = win._mill_windows[id(win.document)]
check("the panel is docked beside the view",
      win._mill_dock.isVisible() and win._mill_dock.widget() is mill)
mill.setups[0].operations = mill.setups[0].operations[:1]
mill.setups[0].resolution = 0.3
mill.add_setup()
mill.setups[1].operations = mill.setups[1].operations[:1]
mill.setups[1].resolution = 0.3
mill._keep()
mill.generate()
t = QtCore.QElapsedTimer()
t.start()
while not mill.results and t.elapsed() < 180000:
    settle(200)
check("two setups worked out", len(mill.results) == 2, mill.report.text())
check("kept in the part", len(win.document.machining) == 2)
check("the cutter is drawn", mill._cutter is not None)
mill.scrub.setValue(500)
mill._scrubbed(500)
settle(200)
check("scrubbing moves it", abs(mill._play_at) > 0)
name, text = mill.gcode(0)
check("G-code for a setup", name.endswith(".nc") and "M30" in text)

mill.open_machine()
settle(300)
mw = win._machine_window
check("the Machine panel opens with the program",
      mw.program and win._machine_dock.isVisible())
sim = [n for n, c in enumerate(mw.connections) if c.link == "simulator"]
if not sim:
    from datum.core import machine
    mw.connections.append(machine.Connection("Simulated machine", "grbl",
                                             "simulator"))
    mw._fill_chooser()
    sim = [len(mw.connections) - 1]
mw.chooser.setCurrentIndex(sim[0])
mw.toggle_connection()
settle(1000)
check("connected to the simulated machine", mw.connected())
mw._jog(1, 0, 0)
settle(1500)
check("jogging moves it", abs(mw.protocol.status.work[0] - 1.0) < 0.01,
      mw.protocol.status.work)
mw.start()
settle(2500)
check("the program runs", mw.protocol.job is not None
      and mw.protocol.job.done > 0, mw.protocol.status.state)
mw.stop()
settle(500)
check("and stops", mw.protocol.job.stopped)
mw.disconnect_machine()
settle(200)
check("disconnected", not mw.connected())

print()
if FAILS:
    print("%d FAILURES: %s" % (len(FAILS), ", ".join(FAILS)))
    sys.exit(1)
print("all passed")
