"""Lengths in a second unit, sizes to be inspected, the box round a basic
size, centrelines on the views that are ticked, and agents asking for all
of it and for section depths, slices, rectangular details and tables."""
import os
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402,F401

os.environ.setdefault("INVENTCRAFT_SETTINGS_ORG", "IITEG-tests")

from PySide6 import QtCore, QtWidgets  # noqa: E402

from inventcraft.bridge.errors import BridgeError  # noqa: E402
from inventcraft.bridge.host import InProcessHost  # noqa: E402
from inventcraft.core import drawing as dwg, hlr, views as viewgen  # noqa
from inventcraft.core.document import Document  # noqa: E402
from inventcraft.core.features import CUT, PrimitiveFeature  # noqa: E402
from inventcraft.ui import drawing_forms, drawing_ui  # noqa: E402
from inventcraft.ui.main_window import MainWindow  # noqa: E402

FAILS = []
WORK = tempfile.mkdtemp(prefix="ic_second_")
SHOTS = os.environ.get("IC_SHOT")


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + ("  " + str(extra) if not cond else ""))
    if not cond:
        FAILS.append(name)


print("what it says")
style = dwg.Style("Dimension", 0.25)
plain = dwg.Annotation(kind=dwg.LINEAR, points=[[0, 0], [50.8, 0]])
check("nothing asked for, nothing said", plain.caption(1.0, style) == "50.8")
style.second = "in"
check("inches in brackets", plain.caption(1.0, style) == "50.8 [2.000 in]",
      plain.caption(1.0, style))
check("true at half scale", plain.caption(0.5, style)
      == "101.6 [4.000 in]", plain.caption(0.5, style))
tol = dwg.Annotation(kind=dwg.DIAMETER, points=[[0, 0], [12.7, 0]],
                     tolerance="symmetric", upper=0.254, prefix="4x ")
check("the tolerance too", tol.caption(1.0, style)
      == "4x ⌀25.4 ±0.25 [1.000 ±0.010 in]", tol.caption(1.0, style))
fit = dwg.Annotation(kind=dwg.DIAMETER, points=[[0, 0], [5, 0]],
                     tolerance="fit", fit="H7")
check("a fit keeps to its own unit", fit.caption(1.0, style)
      == "⌀10 H7 (+0.015/0) [0.394 in]", fit.caption(1.0, style))
angle = dwg.Annotation(kind=dwg.ANGULAR, points=[[10, 0], [0, 0], [0, 10]])
check("an angle has none", angle.caption(1.0, style) == "90.0°")
plain.second = "none"
check("one can go without", plain.caption(1.0, style) == "50.8")
plain.second = "ft"
check("or have its own", plain.caption(1.0, style) == "50.8 [0.167 ft]")
basic = dwg.Annotation(kind=dwg.LINEAR, points=[[0, 0], [20, 0]],
                       tolerance="basic", inspect="A|100%")
check("a basic size in brackets, or bare for its box",
      basic.caption() == "[20]" and basic.caption(boxed=True) == "20")
for note in (plain, basic):
    back = dwg.Annotation.from_dict(note.to_dict())
    check("saved and read back", (back.second, back.inspect)
          == (note.second, note.inspect))
check("the style is saved", dwg.Style.from_dict(style.to_dict()) == style
      and "second" not in dwg.Style().to_dict())

print("rings of holes")
marks = [((30 * c, 30 * s), 5.0) for c, s in ((1, 0), (-0.5, 0.8660254),
                                              (-0.5, -0.8660254))]
check("three evenly round", len(viewgen.bolt_circles(marks)) == 1
      and abs(viewgen.bolt_circles(marks)[0][1] - 30) < 1e-3)
check("a rectangle's four corners are none", not viewgen.bolt_circles(
    [((x, y), 4.0) for x in (0, 60) for y in (0, 40)]))
check("nor are holes of three sizes", not viewgen.bolt_circles(
    [(m[0], n) for n, m in enumerate(marks, 3)]))

part = Document()
part.add_feature(PrimitiveFeature(name="Disc", kind="cylinder", a="50",
                                  b="16"))
import math  # noqa: E402
for n in range(6):
    part.add_feature(PrimitiveFeature(
        name="Hole%d" % n, kind="cylinder", a="4", b="16", operation=CUT,
        origin=(str(35 * math.cos(n * math.pi / 3)),
                str(35 * math.sin(n * math.pi / 3)), "0")))
part.add_feature(PrimitiveFeature(name="Bore", kind="cylinder", a="12",
                                  b="16", operation=CUT))
part.rebuild()
DISC = part.save(os.path.join(WORK, "Disc"))

print("agents")
host = InProcessHost()
made = host.call("drawing_create", {"source": DISC})
doc_id = made["doc"]
top = host.call("drawing_base_view", {"doc": doc_id, "orientation": "top"})["view"]
sec = host.call("drawing_section_view", {
    "doc": doc_id, "parent": top["name"], "depth": 10.0,
    "cut": {"direction": "vertical", "at": 0}})["view"]
check("a section as deep as asked", sec["kind"] == "section", sec)
cut = host.call("drawing_section_view", {
    "doc": doc_id, "parent": top["name"], "slice": True,
    "cut": {"direction": "horizontal", "at": 0}})["view"]
check("a slice", cut["kind"] == "section", cut)
det = host.call("drawing_detail_view", {
    "doc": doc_id, "parent": top["name"], "centre": [35, 0],
    "size": [30, 16]})["view"]
check("a rectangular detail", det["size_mm"] == [30.0, 16.0], det)
host.call("drawing_tool", {"doc": doc_id, "action": "dimension_style",
                           "args": {"second": "in", "places": 2}})
dims = host.call("drawing_dimension", {
    "doc": doc_id, "view": top["name"], "kind": "overall", "axis": "x"}
    )["dimensions"]
check("told in both units", dims[0]["text"] == "100 [3.94 in]", dims)
host.call("edit_feature", {"doc": doc_id, "feature": str(dims[0]["id"]),
                           "params": {"tolerance": "symmetric", "upper": 0.1,
                                      "inspect": "1|100%"}})
said = [a for a in host.call("model_tree", {"doc": doc_id})["sheets"][0][
    "annotations"] if a["id"] == dims[0]["id"]][0]
check("a tolerance and an inspection", said["text"]
      == "100 ±0.10 [3.94 ±0.00 in]" and said["inspect"] == "1|100%", said)
try:
    host.call("edit_feature", {"doc": doc_id, "feature": str(dims[0]["id"]),
                               "params": {"second": "yards"}})
    check("a unit there is not is refused", False)
except BridgeError as exc:
    check("a unit there is not is refused", "in, ft" in str(exc), exc)
got = host.call("drawing_note", {"doc": doc_id, "view": top["name"],
                                 "kind": "centre_marks"})
check("seven centres and the ring six are on", got["count"] == 8, got)
got = host.call("drawing_tool", {"doc": doc_id, "action": "table", "args": {
    "headings": ["Nr", "What"], "rows": [["1", "Deburr"], ["2", "Paint"]],
    "title": "STEPS", "at": [20, 60]}})
tree = host.call("model_tree", {"doc": doc_id})["sheets"][0]
check("a table of anything", tree["parts_lists"][-1]["rows"] == 2
      and len(tree["parts_lists"][-1]["columns"]) == 2,
      (got, tree.get("parts_lists")))

app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
win = MainWindow()
win.resize(1500, 950)
win.show()


def settle(ms=250):
    end = time.monotonic() + ms / 1000.0
    while time.monotonic() < end:
        app.processEvents(QtCore.QEventLoop.AllEvents, 20)


print("in the window")
win.new_drawing(prompt=False)
settle(300)
win.drawing.path = os.path.join(WORK, "Disc.icdraw")
win.save_document()
settle(200)
ui = win.drawing_ui
sheet = win.drawing.active()
base = ui.create_views({"path": DISC, "scale": 1.0, "name": "Top",
                        "centres": False}, *hlr.ORIENTATIONS["top"],
                       120.0, 170.0, [(120.0, 70.0)])
settle(200)
ui.refine_now(60)
settle(100)
sheet.annotations = []
other = [v for v in sheet.views if v.id != base.id][0]


def answer(dialog):
    answer.ticked = dialog.chosen()
    dialog.smallest.setValue(5.0)
    dialog.largest.setValue(20.0)
    return QtWidgets.QDialog.Accepted


kept = dict(drawing_forms.CentrelinesDialog.KEPT)
drawing_ui.CentrelinesDialog.exec = answer
ui.canvas.select([base.id])
ui.pick_centrelines()
notes = sheet.annotations
check("the selected view is ticked, the other left alone",
      answer.ticked == [base.id] and {n.view for n in notes} == {base.id},
      (answer.ticked, {n.view for n in notes}))
rings = [n for n in notes if n.shape == dwg.RING]
check("only what is between the sizes: six and their ring",
      len(notes) == 7 and len(rings) == 1
      and abs(rings[0].value - 35) < 1e-3, len(notes))
ui.pick_centrelines()
check("run again, not twice", len(sheet.annotations) == 7,
      len(sheet.annotations))
rings = [n for n in sheet.annotations if n.shape == dwg.RING]
drawing_forms.CentrelinesDialog.KEPT = kept
settle(50)
where = ui.canvas.layout().to_device(base.x + 35 * 0.8660254,
                                     base.y + 35 * 0.5)
check("the ring is picked by its line", ui.canvas.annotation_at(
    int(where[0]), int(where[1])) == rings[0].id)

win.drawing.styles["dimension"].second = "in"
size = win.drawing.add_annotation(sheet, dwg.Annotation(
    kind=dwg.LINEAR, view=base.id, axis="x", points=[[-50, 0], [50, 0]],
    offset=[0.0, 62.0]))
form = drawing_forms.DimensionDialog(win, win.drawing, sheet, size)
form.inspected.setChecked(True)
form.inspect_label.setText("A")
form.method.setCurrentIndex(form.method.findData("symmetric"))
form.upper.setValue(0.1)
check("the preview has all of it", form.preview.text()
      == "( A  |  100 ±0.10 [3.937 ±0.004 in]  |  100% )",
      form.preview.text())
form.apply()
check("and the dimension", size.inspect == "A|100%" and size.second == "")
form.inspected.setChecked(False)
form.second.setCurrentIndex(form.second.findData("none"))
form.apply()
check("taken off again", size.inspect == "" and size.second == "none")
size.inspect, size.second = "A|100%", ""
for n, note in enumerate((
        dwg.Annotation(kind=dwg.LINEAR, axis="y", points=[[50, -50], [50, 50]],
                       offset=[16.0, 0.0], tolerance="basic"),
        dwg.Annotation(kind=dwg.DIAMETER, points=[[0, 0], [8.5, 8.5]],
                       offset=[52.0, 30.0], inspect="B|10%",
                       tolerance="fit", fit="H7"),
        dwg.Annotation(kind=dwg.LINEAR, axis="y", points=[[-50, -50],
                                                          [-50, 50]],
                       offset=[-14.0, 0.0], inspect="|", second="none"),
        dwg.Annotation(kind=dwg.ANGULAR, points=[[35, 0], [0, 0],
                                                 [17.5, 30.3]],
                       offset=[0.0, 22.0], tolerance="basic"))):
    note.view = base.id
    win.drawing.add_annotation(sheet, note)
ui.canvas.select([])
ui.canvas.fit()
settle(200)
picture = ui.canvas.grab()
check("drawn", not picture.isNull())
if SHOTS:
    picture.save(os.path.join(SHOTS, "units_sheet.png"))
    c = drawing_forms.CentrelinesDialog(win, sheet.views, [base.id])
    c.show()
    f = drawing_forms.DimensionDialog(win, win.drawing, sheet, size)
    f.tabs.setCurrentIndex(3)
    f.show()
    settle(100)
    c.grab().save(os.path.join(SHOTS, "centre_form.png"))
    f.grab().save(os.path.join(SHOTS, "inspect_form.png"))

print("\n%s" % ("ALL PASSED" if not FAILS else "FAILED: %s" % FAILS))
sys.stdout.flush()
os._exit(bool(FAILS))
