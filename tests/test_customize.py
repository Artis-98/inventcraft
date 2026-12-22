"""Customize (212): a model on sliders and lists, by hand and by an agent."""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402,F401

from PySide6 import QtCore, QtWidgets  # noqa: E402

from inventcraft.bridge.host import InProcessHost  # noqa: E402
from inventcraft.core import customize  # noqa: E402
from inventcraft.core.document import Document  # noqa: E402
from inventcraft.ui import customize_ui  # noqa: E402
from inventcraft.ui.main_window import MainWindow  # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)[:400]) if extra != "" and not cond else ""))
    if not cond:
        FAILS.append(name)


print("what a control may be")
for bad in ({"low": 1}, {"kind": "slider", "low": 1}, {"low": 5, "high": 2},
            {"low": 0, "high": 1, "step": 0}, {"options": []},
            {"kind": "choice"}, {"options": ["big"]}, {"kind": "dial"},
            {"colour": 1}, {"low": float("nan"), "high": 2}, [1],
            {"low": 0, "high": 1e9, "step": 0.001}):
    try:
        got = customize.check(bad)
        check("refused: %s" % (bad,), bad == {"low": 1}, got)
    except ValueError:
        check("refused: %s" % (bad,), bad != {"low": 1})
check("the kind follows from the rest", [customize.check(c)["kind"] for c in (
    {"low": 1, "high": 2}, {"options": [1, ["Big", 2]]}, {})]
    == ["slider", "choice", "number"])

print("an agent sets one up")
host = InProcessHost()
h = host.call("new_document", {"type": "part"})["doc"]
host.call("build", {"doc": h, "ops": [
    {"op": "parameter", "name": "wide_side", "value": 40, "comment": "Across",
     "control": {"label": "Width", "low": 20, "high": 80, "step": 5}},
    {"op": "parameter", "name": "tall", "value": 10, "control": {
        "options": [["Low", 10], ["High", 30]]}},
    {"op": "parameter", "name": "hole", "value": 1, "unit": "ul",
     "control": {"kind": "switch"}},
    {"op": "parameter", "name": "deep", "value": 23.7},
    {"op": "parameter", "name": "half", "value": "wide_side / 2"},
    {"op": "primitive", "kind": "box", "a": "wide_side",
     "b": "deep", "c": "tall"}]})
doc = host.workspace.get(h).document
rows = customize.controls(doc)
check("three on the panel, in order", [(r.kind, r.label) for r in rows] == [
    ("slider", "Width"), ("choice", "Tall"), ("switch", "Hole")], rows)
said = host.call("build", {"doc": h, "ops": [
    {"op": "parameter", "name": "deep", "value": 9,
     "control": {"low": 5, "high": 1}}]})
check("a wrong one is refused, saying why", not said["ok"]
      and "low has to be under high" in str(said["error"]), said)
host.call("build", {"doc": h, "ops": [
    {"op": "parameter", "name": "deep", "value": 23.7, "control": None}]})
check("null takes it off", doc.params["deep"].control is None)
folder = tempfile.mkdtemp(prefix="ic_custom_")
path = os.path.join(folder, "box.icpart")
doc.save(path)
again = Document.load(path) if hasattr(Document, "load") else None
if again is not None:
    check("kept in the file", again.params["tall"].control
          == doc.params["tall"].control)

print("one nobody set up")
plain = Document()
for name, value, unit in (("width", "40", "mm"), ("n", "6", "ul"),
                          ("tilt", "30", "deg"), ("gap", "0", "mm"),
                          ("shift", "-8", "mm"), ("w2", "width*2", "mm")):
    plain.params.add(name, value, unit=unit)
got = {r.param: r for r in customize.controls(plain)}
check("every plain number, no expression", list(got) == [
    "width", "n", "tilt", "gap", "shift"], list(got))
check("half to double, in sensible steps", (got["width"].low,
      got["width"].high, got["width"].step) == (20, 80, 2)
      or 0 < got["width"].step <= 2 and got["width"].low == 20, got["width"])
check("a count in whole ones", got["n"].step == 1 and got["n"].high == 12)
check("below nothing too", got["shift"].low == -16 and got["shift"].high
      == -4, got["shift"])

print("the panel")
app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
win = MainWindow()
win.show()
win.open_path(path) if hasattr(win, "open_path") else None
doc = win.document
check("the part is open", "wide_side" in doc.params)


def volume():
    from OCP.BRepGProp import BRepGProp
    from OCP.GProp import GProp_GProps
    props = GProp_GProps()
    BRepGProp.VolumeProperties_s(doc.shape, props)
    return round(props.Mass(), 1)


steps = len(doc._undo)
seen = {}
shots = os.environ.get("IC_SHOT")


def drive(dialog):
    w = dialog.widgets
    seen["values"] = [doc.params[n].value for n in ("wide_side", "tall")]
    w["wide_side"].setValue(8)              # 20 + 8 x 5
    w["tall"].setCurrentIndex(1)
    w["hole"].setChecked(False)
    dialog._settle()
    seen["driven"] = volume()
    if shots:
        dialog.show()
        app.processEvents()
        dialog.grab().save(shots)
        dialog.hide()
    if seen.get("how") == "cancel":
        dialog.reject()
        return QtWidgets.QDialog.Rejected
    if seen.get("how") == "reset":
        dialog._reset()
        seen["reset"] = (volume(), w["wide_side"].value(),
                         w["tall"].currentIndex(), w["hole"].isChecked())
        return QtWidgets.QDialog.Rejected
    return QtWidgets.QDialog.Accepted


customize_ui.CustomizeDialog.exec = drive
first = volume()
check("built at 40 x 23.7 x 10", first == 9480.0, first)
seen["how"] = "cancel"
win.customize()
check("the model follows", seen["driven"] == round(60 * 23.7 * 30, 1), seen)
check("Cancel: as it was, nothing to undo", volume() == first
      and len(doc._undo) == steps, (volume(), len(doc._undo), steps))
seen["how"] = "reset"
win.customize()
check("Start Again puts values and controls back",
      seen["reset"] == (first, 4, 0, True), seen)
seen["how"] = "ok"
win.customize()
check("OK keeps it, as one step", volume() == seen["driven"]
      and len(doc._undo) == steps + 1, (len(doc._undo), steps))
win.undo()
doc = win.document
check("and one undo takes all of it back", volume() == first, volume())

doc.params.set_expression("wide_side", "41.3")
win.rebuild()
seen["how"] = "look"
customize_ui.CustomizeDialog.exec = lambda d: QtWidgets.QDialog.Accepted
win.customize()
check("opening it to look changes nothing",
      doc.params["wide_side"].expression == "41.3")

print("Set Up")


def set_up(dialog):
    t = dialog.table
    names = [t.item(r, 0).text() for r in range(t.rowCount())]
    seen["ticked"] = [n for r, n in enumerate(names) if t.item(r, 0)
                      .checkState() == QtCore.Qt.Checked]
    row = names.index("deep")
    t.item(row, 0).setCheckState(QtCore.Qt.Checked)
    t.item(row, customize_ui.LABEL).setText("Depth")
    dialog.kinds[row].setCurrentIndex(2)
    t.item(row, customize_ui.OPTIONS).setText("Small = ten")
    if shots:
        dialog.show()
        app.processEvents()
        dialog.grab().save(shots + ".setup.png")
        dialog.hide()
    dialog.accept()
    seen["said"] = dialog.message.text()
    t.item(row, customize_ui.OPTIONS).setText("Small = 12, 20; Large = 30")
    dialog.accept()
    return QtWidgets.QDialog.Accepted


answers = [customize_ui.SETUP, QtWidgets.QDialog.Accepted]
customize_ui.CustomizeDialog.exec = lambda d: answers.pop(0)
customize_ui.SetUpDialog.exec = set_up
win.customize()
check("the ones there are ticked", seen["ticked"]
      == ["wide_side", "tall", "hole"], seen["ticked"])
check("a wrong list says so", "deep" in seen["said"], seen["said"])
check("a list as typed", doc.params["deep"].control == {
    "kind": "choice", "label": "Depth",
    "options": [["Small", 12.0], ["20", 20.0], ["Large", 30.0]]},
    doc.params["deep"].control)

print()
print("FAILED: %s" % FAILS if FAILS else "ALL PASSED")
sys.stdout.flush()
os._exit(1 if FAILS else 0)
