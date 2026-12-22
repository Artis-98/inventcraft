"""The windows of the must-have batch: Relationships and its What if (259),
and the round that fits offered in the Fillet dialog (266)."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402,F401

os.environ.setdefault("INVENTCRAFT_SETTINGS_ORG", "IITEG-tests")

from PySide6 import QtCore, QtWidgets                              # noqa: E402

from inventcraft.bridge import ops                                 # noqa: E402
from inventcraft.bridge.workspace import Workspace                 # noqa: E402
from inventcraft.core.features import FilletFeature                # noqa: E402
from inventcraft.ui.main_window import MainWindow                  # noqa: E402
from inventcraft.ui.theme import stylesheet                        # noqa: E402

FAILS = []
SHOTS = os.environ.get("INVENTCRAFT_SHOTS", "")


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)[:600]) if extra != "" and not cond else ""))
    if not cond:
        FAILS.append(name)


app = QtWidgets.QApplication(sys.argv)
app.setStyle("Fusion")
app.setStyleSheet(stylesheet())
win = MainWindow()
win.resize(1300, 850)
win.show()


def pump(n=6):
    for _ in range(n):
        app.processEvents()


def wait(ms):
    loop = QtCore.QEventLoop()
    QtCore.QTimer.singleShot(ms, loop.quit)
    loop.exec()


def shot(widget, name):
    if SHOTS:
        widget.grab().save(os.path.join(SHOTS, name + ".png"))


def build(steps):
    """Steps built into the part on screen."""
    ws = Workspace()
    ws.add(win.document)
    out = ops.call(ws, "build", {"ops": steps})
    win.rebuild()
    pump()
    return out


win.new_document(prompt=False)
pump()
made = build([
    {"op": "parameter", "name": "t", "value": 12},
    {"op": "sketch", "id": "s", "entities": [
        {"rect": {"size": [60, 40], "corner": [0, 0]}}]},
    {"op": "extrude", "sketch": "$s", "distance": "t", "name": "Plate"},
    {"op": "sketch", "id": "h", "plane": "Plate.end", "entities": [
        {"circle": {"d": 10, "center": [20, 20]}}]},
    {"op": "extrude", "sketch": "$h", "distance": 12, "name": "Boss"},
    {"op": "fillet", "radius": 2, "edges": ["Boss.end"], "name": "Rim"}])
check("a part to ask about", made["ok"], made["summary"])
doc = win.document
by = {f.name: f for f in doc.features}

print("Relationships")
menu = win.browser.menu_for(next(
    i for i in win.browser._iter_items()
    if i.text(0).startswith("Boss")))
entry = next((a for a in menu.actions()
              if a.text() == "Relationships..."), None)
check("it is in a feature's menu", entry is not None,
      [a.text() for a in menu.actions()])
entry.trigger()
pump()
window = win._relationships


def names(key):
    tree = window.trees[key]
    return [tree.topLevelItem(i).text(0)
            for i in range(tree.topLevelItemCount())]


check("opened on that feature", window.of.currentText() == "Boss")
check("its parents", "Plate" in names("parents"), names("parents"))
check("its children", names("children") == ["Rim"], names("children"))
got = window.try_it()
check("deleting it would break the round, said before",
      [b["name"] for b in got["breaks"]] == ["Rim"]
      and "Rim" in window.answer.toPlainText(), got)
check("and the part is as it was", not doc.last_report.errors
      and len(doc.features) == 5, doc.last_report.errors)
shot(window, "relationships")
window._go(window.trees["parents"].topLevelItem(
    names("parents").index("Plate")))
check("a double click goes on from there",
      window.of.currentText() == "Plate")
window.show_of("t")
check("a parameter and what reads it", names("children") == ["Plate"],
      names("children"))
window.value.setText("20")
got = window.try_it()
check("a parameter tried at another value", not got["breaks"]
      and abs(got["size_mm"][1][2] - 32) < 1e-6
      and doc.params["t"].value == 12, got)
window.value.setText("t*nothing")
window.try_it()
check("nonsense is said, not raised", window.answer.toPlainText() != "",
      window.answer.toPlainText())
window.close()
pump()

print("a round that fits")
rim = by["Rim"]
win.edit_feature(rim.id)
pump()
wait(50)
dialog = win._active_dialog
check("the dialog is open", isinstance(getattr(dialog, "feature", None),
                                       FilletFeature))
check("nothing to offer while it works", dialog.use_largest.isHidden())
dialog.size.set_text("9")
dialog.preview()
pump()
check("too large: the largest is offered",
      not dialog.use_largest.isHidden()
      and "5 mm" in dialog.use_largest.text(), dialog.use_largest.text())
shot(dialog, "fillet_fits")
dialog.use_largest.click()
pump()
check("one click takes it, and it builds",
      dialog.ok_button.isEnabled() and dialog.use_largest.isHidden()
      and abs(float(dialog.feature.radius) - 5) < 1e-6,
      dialog.feature.radius)
dialog.cancel()
pump()

print("Recognize Threads")
import tempfile                                                    # noqa: E402

ws = Workspace()
ops.call(ws, "new_document", {})
ops.call(ws, "build", {"ops": [
    {"op": "sketch", "id": "s", "entities": [
        {"rect": {"size": [40, 20], "center": [10, 0]}},
        {"circle": {"d": 8.5, "center": [0, 0]}},
        {"circle": {"d": 4.2, "center": [22, 0]}}]},
    {"op": "extrude", "id": "e", "sketch": "$s", "distance": 10},
    {"op": "thread", "refs": {"faces": {
         "kind": "cylinder", "near": [0, 0, 5], "count": 1}},
     "designation": "M10", "diameter": 10, "pitch": 1.5, "modelled": True}]})
path = os.path.join(tempfile.mkdtemp(prefix="ic_thread_ui_"), "block.step")
ops.call(ws, "export", {"path": path})
win.new_document(prompt=False)
pump()
build([{"op": "import", "path": path}])
from inventcraft.ui import browser as browser_mod                  # noqa: E402

row = next(i for i in win.browser._iter_items()
           if i.data(0, browser_mod.ROLE_KIND) == "feature"
           and i.data(0, browser_mod.ROLE_ID) == win.document.features[0].id)
menu = win.browser.menu_for(row)
entry = next((a for a in menu.actions()
              if a.text() == "Recognize Threads..."), None)
check("it is in an imported body's menu", entry is not None,
      [a.text() for a in menu.actions()])
entry.trigger()
pump()
reader = win._thread_reader
ticks = [(r[0].text(0), r[0].checkState(0) == QtCore.Qt.Checked)
         for r in reader.rows]
check("the thread ticked, the drilled hole not", ticks
      == [("M10", True), ("M5", False)], ticks)
shot(reader, "threads")
for r in reader.rows:
    r[0].setCheckState(0, QtCore.Qt.Unchecked)
check("nothing ticked, nothing to do", not reader.ok.isEnabled())
for r in reader.rows:
    r[0].setCheckState(0, QtCore.Qt.Checked)
reader.ok.click()
pump()
sizes = sorted(f.designation for f in win.document.features
               if f.type_name == "thread")
check("both are Thread features", sizes == ["M10", "M5"], sizes)
check("and it all builds", not win.document.last_report.errors,
      win.document.last_report.errors)
if SHOTS:
    win.viewport.grab_image(os.path.join(SHOTS, "threaded.png"))
win.undo()
pump()
check("one undo takes it back", len(win.document.features) == 1,
      [f.name for f in win.document.features])

print("a face projected as its sketch starts")
from inventcraft.core import kernel, prefs                         # noqa: E402

win.new_document(prompt=False)
pump()
build([{"op": "parameter", "name": "W", "value": 40},
       {"op": "sketch", "id": "s", "entities": [
    {"rect": {"size": ["W", 20], "corner": [0, 0]}},
    {"circle": {"d": 6, "center": [10, 10]}}]},
    {"op": "extrude", "sketch": "$s", "distance": 8, "name": "Base"}])


def top():
    return max(kernel.faces(win.document.shape),
               key=lambda f: kernel.shape_centre(f)[2])


kept_choice = prefs.prefs().sketch_autoproject
prefs.prefs().sketch_autoproject = False
win.sketch_on_face(top())
pump()
check("off, as before: the sketch starts empty",
      not win.editor.sketch.projected_entities())
win.finish_sketch()
pump()
prefs.prefs().sketch_autoproject = True
win.sketch_on_face(top())
pump()
sketch = win.editor.sketch
held = [sketch.entities[e] for e in sketch.projected_entities()]
check("on: the outline and the hole are there", len(held) == 5, len(held))
win.finish_sketch()
pump()
last = win.document.features[-1].id


def width():
    sk = win.document.feature(last).sketch
    xs = [sk.points[p].x for e in sk.projected_entities()
          for p in sk.entities[e].points]
    return max(xs) - min(xs)


check("40 wide, as the face is", abs(width() - 40) < 1e-6, width())
win.document.params["W"].expression = "50"
win.rebuild()
pump()
check("and it follows the model", abs(width() - 50) < 1e-6
      and not win.document.last_report.errors,
      (width(), win.document.last_report.errors))
prefs.prefs().sketch_autoproject = kept_choice

print("\n%d failed" % len(FAILS) if FAILS else "\nall passed")
os._exit(1 if FAILS else 0)
