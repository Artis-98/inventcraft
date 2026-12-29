"""Measure's window: Inventor's groups, and what SolidWorks says besides.

The plate and its two edges are SolidWorks' own reading (2020 SP5): 100 x
10 x 40, two upright edges at opposite corners: parallel, 100.50 mm apart,
100 along X and 10 along Z, 80 mm of edge between them.
"""
import math
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402,F401

from PySide6 import QtCore, QtGui, QtWidgets  # noqa: E402

from inventcraft.core import features as F  # noqa: E402
from inventcraft.core import kernel, prefs, sketch  # noqa: E402
from inventcraft.core.document import Document  # noqa: E402
from inventcraft.ui.main_window import MainWindow  # noqa: E402

FAILS = []
SHOTS = os.environ.get("IC_SHOTS")


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if extra != "" and not cond else ""))
    if not cond:
        FAILS.append(name)


app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
if SHOTS:
    from inventcraft.ui import theme
    prefs.prefs().theme = os.environ.get("IC_THEME", "midnight")
    theme.apply_colours()
    app.setStyle("Fusion")
    app.setStyleSheet(theme.stylesheet())
win = MainWindow()
win.resize(1300, 850)
win.show()


def pump(n=4):
    for _ in range(n):
        app.processEvents()


def shot(name):
    if SHOTS:
        pump()
        m.grab().save(os.path.join(SHOTS, name + ".png"))


doc = Document()


def pushed(draw, **fields):
    made = F.SketchFeature()
    made.sketch = sketch.Sketch(sketch.SketchPlane(
        (0, 0, 0), (0, 0, 1), (1, 0, 0)))
    draw(made.sketch)
    doc.add_feature(made)
    out = F.ExtrudeFeature()
    out.sketch_id = made.id
    for key, value in fields.items():
        setattr(out, key, value)
    doc.add_feature(out)


pushed(lambda s: s.add_rectangle((0, 0), (100, 10)), distance="40")
pushed(lambda s: s.add_circle((30, 5), 3), distance="80", operation="cut")
doc.rebuild()
win.open_path(doc.save(os.path.join(tempfile.mkdtemp(prefix="ic_plate_"),
                                    "Plate.icpart")))
loop = QtCore.QEventLoop()             # the view is there to draw in
QtCore.QTimer.singleShot(900, loop.quit)
loop.exec()
part = win.document.shape


def edge(*middle):
    return min(kernel.edges(part), key=lambda e: math.dist(
        kernel.shape_centre(e), middle))


def face(*middle):
    return min(kernel.faces(part), key=lambda f: math.dist(
        kernel.shape_centre(f), middle))


def value(section, label, group=""):
    for key, _title, rows in m.sections():
        for row in rows if key == section else ():
            if row.label == label and row.group == group:
                return row.value
    return None


def near(a, b, tol=1e-6):
    return a is not None and abs(a - b) < tol


def texts():
    return {w.findChildren(QtWidgets.QLabel)[0].text(): w.said.text()
            for w in m.readout.rows}


win.open_measure()
pump()
m = win.measure_dialog

print("one pick")
top = face(50, 5, 40)
m.take(top)
check("a face: its area", near(value("pick0", "Area"),
                               1000 - math.pi * 9, 1e-3))
check("and round it, its hole's edge too", near(
    value("pick0", "Perimeter"), 220 + 6 * math.pi, 1e-3),
    value("pick0", "Perimeter"))
m.restart()
hole = face(30, 5, 20)
m.take(hole)
check("a hole: radius and diameter", near(value("pick0", "Radius"), 3)
      and near(value("pick0", "Diameter"), 6))
check("its two edges round it, not its seam", near(
    value("pick0", "Perimeter"), 12 * math.pi, 1e-3),
    value("pick0", "Perimeter"))
m.restart()
m.take(edge(30, 5, 40))
check("a round edge: where its middle is", [
    value("pick0", a + " Position", "Center") for a in "XYZ"]
    == [30, 5, 40], m.sections())

print("two edges, as SolidWorks reads them")
m.restart()
a, b = edge(0, 0, 20), edge(100, 10, 20)
m.take(a)
shot("one")
m.take(b)
check("100.50 apart", near(
    value("results", "Minimum Distance"), math.hypot(100, 10)))
check("parallel, and it says so",
      value("results", "Relation") == "Parallel")
check("both together", near(value("results", "Total Length"), 80))
check("X, Y and Z of it", [value("results", c + " Position", "Delta")
                           for c in "XYZ"] == [100, 10, 0])
shot("edges")
m.restart()
m.take(top)
m.take(face(0, 5, 20))
check("two square faces", value("results", "Relation") == "Perpendicular"
      and near(value("results", "Angle"), 90))
check("their areas together", near(value("results", "Total Area"),
                                   1400 - math.pi * 9, 1e-3))
m.restart()
m.take(top)
m.take(face(50, 5, 0))
check("two faces apart: the gap square to them",
      near(value("results", "Normal Distance"), 40))

print("how it is written")
check("three places to begin with, two for an angle",
      texts().get("Minimum Distance") == "40.000 mm"
      and texts().get("Angle") == "180.00\u00b0", texts())
m.precision.setCurrentIndex(m.precision.findData(1))
m.dual.setCurrentIndex(m.dual.findData("in"))
check("as asked for, and in inches beside it",
      texts().get("Minimum Distance") == "40.0 mm [1.6 in]", texts())
check("kept for the next time", prefs.prefs().measure.get("dual") == "in"
      and prefs.load().measure.get("decimals") == 1, prefs.prefs().measure)
m.dual.setCurrentIndex(0)
m.precision.setCurrentIndex(m.precision.findData(3))

print("adding up")


def line_of(label):
    pump()
    return next(w for w in m.readout.rows
                if w.findChildren(QtWidgets.QLabel)[0].text() == label)


line = line_of("Minimum Distance")
check("the signs wait for the cursor",
      len(line.signs) == 2 and not line.signs[0].isVisible())
line.enterEvent(QtGui.QEnterEvent(
    QtCore.QPointF(), QtCore.QPointF(), QtCore.QPointF()))
check("and are there under it", line.signs[1].isVisible())
shot("sum0")
line.signs[1].click()
pump()
m.restart()
m.take(edge(0, 0, 20))
line_of("Length").signs[1].click()
pump()
check("a sum over two measurements", near(value("sum", "Length"), 80),
      m.sections())
line_of("Length").signs[0].click()
pump()
check("and one taken off again", near(value("sum", "Length"), 40))
m.take(edge(100, 10, 20))
shot("sum")
m.clear.click()
pump()
check("cleared", value("sum", "Length") is None and m.clear.isHidden())

print("two circles")
from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeEdge  # noqa: E402
from OCP.gp import gp_Ax2, gp_Circ, gp_Dir, gp_Pnt  # noqa: E402


def circle(x, y, z, r):
    return BRepBuilderAPI_MakeEdge(gp_Circ(gp_Ax2(
        gp_Pnt(x, y, z), gp_Dir(0, 0, 1)), r)).Edge()


def results():
    return [r for key, _t, rows in m.sections() if key == "results"
            for r in rows]


def delta():
    return [value("results", c + " Position", "Delta") for c in "XYZ"]


m.restart()
m.take(circle(0, 0, 0, 10))
m.take(circle(36, 48, 0, 5))
check("the least, the greatest and between their centres",
      near(value("results", "Minimum Distance"), 45)
      and near(value("results", "Maximum Distance"), 75)
      and near(value("results", "Center to Center"), 60), results())
check("the least is the one drawn, to begin with",
      results()[0].label == "Minimum Distance" and results()[0].main
      and all(near(a, b) for a, b in zip(delta(), (27, 36, 0))), delta())
m.kind.setCurrentIndex(m.kind.findData("centres"))
check("asked for the centres: they come first, with their X, Y and Z",
      results()[0].label == "Center to Center"
      and all(near(a, b) for a, b in zip(delta(), (36, 48, 0))), delta())
check("and the line runs between them",
      all(near(a, b) for a, b in zip(m._anchor(), (18, 24, 0))), m._anchor())
m.kind.setCurrentIndex(m.kind.findData("maximum"))
check("the greatest, from side to far side",
      all(near(a, b) for a, b in zip(delta(), (45, 60, 0))), delta())
before = len(m._drawn)
check("no colours until asked", not any(r.colour for r in results()))
m.kind.setCurrentIndex(m.kind.findData("centres"))
m.delta_lines.setChecked(True)
_d, pa, pb = m._drawn_distance()
path = m.delta_path(pa, pb)
check("Delta Lines: X, then Y, end to end (nothing along Z)",
      len(path) == 2 and len(m._drawn) == before + 2
      and all(near(a, b) for a, b in zip(path[0][1], (36, 0, 0)))
      and path[0][1] == path[1][0]
      and all(near(a, b) for a, b in zip(path[1][1], pb)),
      (path, before, len(m._drawn)))
said = {r.label: r.colour for r in results() if r.group == "Delta"}
check("and their numbers are in the lines' colours",
      said["X Position"] == path[0][2] and said["Y Position"] == path[1][2]
      and len(set(said.values())) == 3, said)
shot("circles")
if SHOTS:
    win.viewport.set_view("iso")
    win.viewport.fit_all()
    pump()
    win.viewport.grab_image(os.path.join(SHOTS, "vista.png"))
m.restart()
m.take(face(30, 5, 20))
m.take(circle(30, 45, 40, 5))
check("a hole goes by its axis", near(value("results", "Center to Center"),
                                      40), results())

print("the greatest distance, against what it is by hand")
from OCP.BRepPrimAPI import BRepPrimAPI_MakeSphere  # noqa: E402

flat = max(kernel.faces(kernel.box(100, 60, 10)),
           key=lambda f: kernel.shape_centre(f)[2])
disc = max(kernel.faces(kernel.cylinder(20, 40, (30, 30, 0), (0, 0, 1))),
           key=lambda f: kernel.shape_centre(f)[2])
half = BRepBuilderAPI_MakeEdge(gp_Circ(gp_Ax2(
    gp_Pnt(0, 0, 0), gp_Dir(0, 0, 1)), 40), 0.3, 2.0).Edge()
ball = kernel.faces(BRepPrimAPI_MakeSphere(gp_Pnt(500, 0, 0), 15).Face())[0]
corner = kernel.explore(flat, kernel.TopAbs_VERTEX)
across = max(kernel.explore(flat, kernel.TopAbs_VERTEX),
             key=lambda v: -kernel.shape_centre(v)[0])
for name, one, two, want in (
        ("a face and a disc over it", flat, disc,
         math.hypot(math.hypot(70, 30) + 20, 30)),
        ("the other way about", disc, flat,
         math.hypot(math.hypot(70, 30) + 20, 30)),
        ("a disc and a corner", disc, edge(100, 10, 20), None),
        ("an arc and a circle by it", half, circle(-60, -90, 0, 7),
         math.hypot(60, 90) + 47),
        ("an arc the farthest of whose circle is not there", half,
         circle(100, 0, 0, 5), 105 + 40 * 0),
        ("a ball and a circle", ball, circle(0, 0, 0, 10), 525)):
    m.restart()
    m.take(one)
    m.take(two)
    got = value("results", "Maximum Distance")
    if name.startswith("an arc the"):
        end = (40 * math.cos(2.0), 40 * math.sin(2.0))
        want = math.dist(end, (100, 0)) + 5
    if want is None:
        want = max(math.hypot(math.dist((x, y), (30, 30)) + 20, 40 - z)
                   for x, y, z in ((100, 10, 0), (100, 10, 40)))
    check(name, near(got, want), (got, want))
from OCP.gp import gp_Elips  # noqa: E402

m.restart()
m.take(BRepBuilderAPI_MakeEdge(gp_Elips(gp_Ax2(
    gp_Pnt(0, 0, 0), gp_Dir(0, 0, 1)), 30, 10)).Edge())
m.take(circle(0, 200, 0, 5))
check("an ellipse, to a hundredth",
      abs(value("results", "Maximum Distance") - 215) < 0.01,
      value("results", "Maximum Distance"))
m.restart()
m.take(edge(0, 0, 20))
m.take(edge(100, 10, 20))
check("nothing with a centre: the least again",
      results()[0].label == "Minimum Distance"
      and value("results", "Center to Center") is None)
m.delta_lines.setChecked(False)
m.kind.setCurrentIndex(0)

print("a click on nothing")
win.viewport.empty_clicked.emit()
check("forgets the picks", not m.picks)

print("the part changes while its numbers are on show")
m.take(face(0, 5, 20))
rebuilt = value("pick0", "Area")
win.rebuild()
pump()
check("built again and nothing else: they stay",
      near(value("pick0", "Area"), rebuilt), m.sections())
win.document.features[1].distance = "50"
win.rebuild()
pump()
check("made taller: the old area is gone", not m.picks, m.sections())
part = win.document.shape
m.take(face(0, 5, 25))
check("picked again, the new one", near(value("pick0", "Area"), 500),
      m.sections())
win.document.features[1].distance = "40"
win.rebuild()
pump()
part = win.document.shape

print("folding")
m.take(edge(0, 0, 20))
m.take(edge(100, 10, 20))
pump()
band = next(w for w in m.readout.findChildren(QtWidgets.QToolButton)
            if w.isVisible() and w.text().startswith("Selection 1"))
tall = m.height()
band.click()
pump()
check("a group folds, and the window with it", m.height() < tall,
      (tall, m.height()))
m.restart()
m.take(edge(0, 0, 20))
band = next(w for w in m.readout.findChildren(QtWidgets.QToolButton)
            if w.isVisible() and w.text().startswith("Selection 1"))
check("and stays folded for the next", not band.isChecked())
band.click()
m.close()
pump()
win.viewport.empty_clicked.emit()       # nobody there to hear it any more

print()
print("FAILED: %s" % FAILS if FAILS else "ALL PASSED")
sys.stdout.flush()
os._exit(1 if FAILS else 0)
