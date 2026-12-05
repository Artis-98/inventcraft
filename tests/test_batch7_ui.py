"""0.6.0 batch 7 in the window: the Parameters window's tolerances, CSV,
names offered and reasons given; the appearance browser's balls; the rule
debugger; the Design Assistant; drawing standards in the Styles Editor;
on a drawing, Auto Dimension, the GD&T and layout checks and a
dimension's tolerance from the model; the datasheet; render presets;
Suggest Steps; and an assembly section's cuts in each part's colour.
"""
import os
import shutil
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402,F401
import faulthandler  # noqa: E402
faulthandler.dump_traceback_later(600, exit=True)

os.environ.setdefault("INVENTCRAFT_SETTINGS_ORG", "IITEG-tests")

from PySide6 import QtWidgets                                     # noqa: E402

FAILS = []
SAID = []
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WORK = tempfile.mkdtemp(prefix="ic_batch7ui_")
os.environ["APPDATA"] = WORK            # a standard saved goes here
app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
for kind in ("information", "warning", "critical", "question"):
    setattr(QtWidgets.QMessageBox, kind, staticmethod(
        lambda parent, title, text, *a, **k: SAID.append(text) or
        QtWidgets.QMessageBox.Ok))

from inventcraft.core import drawing as dwg                              # noqa: E402
from inventcraft.core.features import CUT, PrimitiveFeature              # noqa: E402
from inventcraft.ui.main_window import MainWindow                        # noqa: E402


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if extra and not cond else ""))
    if not cond:
        FAILS.append(name)


def pump(n=8):
    for _ in range(n):
        app.processEvents()


win = MainWindow()
win.resize(1400, 900)
win.show()
pump()

# ==========================================================================
print("a plate with two holes")
win.new_document(prompt=False)
win.new_primitive("box")
d = win._active_dialog
d.a.set_text("80")
d.b.set_text("40")
d.c.set_text("10")
d.commit()
for x in ("20", "60"):
    hole = PrimitiveFeature()
    hole.kind, hole.a, hole.b = "cylinder", "2.75", "20"
    hole.origin = [x, "20", "-5"]
    hole.operation = CUT
    win.document.add_feature(hole)
doc = win.document
doc.params.add("width", "80", comment="the plate")
doc.rebuild()
part = os.path.join(WORK, "Plate.icpart")
doc.path = part
win.save_document()
pump()

print("59, 61, 62: the Parameters window")
from inventcraft.ui.panels import ParametersDialog, TOLERANCE, EXPRESSION  # noqa
dlg = ParametersDialog(doc, win)
row = dlg.row_of("width")
dlg.table.item(row, TOLERANCE).setText("±0.2")
pump()
check("a tolerance typed in the table", doc.tolerances.get("width") ==
      "±0.2")
row = dlg.row_of("width")
check("and its limits on its tooltip", "79.8" in dlg.table.item(
    row, TOLERANCE).toolTip(), dlg.table.item(row, TOLERANCE).toolTip())
csv_path = os.path.join(WORK, "params.csv")
check("exported", dlg.export_csv(csv_path) >= 3)
text = open(csv_path, encoding="utf-8-sig").read().replace(
    "width,user,80", "width,user,90")
open(csv_path, "w", encoding="utf-8").write(text + "gap,user,width/30,,mm,,\n")
rep = dlg.import_csv(csv_path)
check("and read back in", rep is not None and "gap" in rep.added
      and abs(doc.params["width"].value - 90) < 1e-9, rep and rep.lines())
doc.params.add("bad", "widht * 2")
dlg.reload()
row = dlg.row_of("bad")
dlg.table.setCurrentCell(row, EXPRESSION)
pump()
check("a broken row says why", "did you mean width" in
      dlg.message.text(), dlg.message.text())
from inventcraft.ui.widgets import NameCompleter                         # noqa: E402
edit = QtWidgets.QLineEdit()
completer = NameCompleter(edit, lambda: ["width", "wall", "gap"])
edit.setText("wi")
edit.setCursorPosition(2)
completer._typed("wi")
check("names offered as typed", completer.model.stringList()[:1] ==
      ["width"], completer.model.stringList())
completer.insert("width")
check("and the word put in", edit.text() == "width")
doc.params.remove("bad")
# the plate is 80 wide: the parameter back to what it measures
doc.params.set_expression("width", "80")
doc.rebuild()
win.save_document()
dlg.close()

print("64: appearances")
from inventcraft.ui.materials_ui import MaterialBrowser                  # noqa: E402
browser = MaterialBrowser(win, appearance=True)
check("a grid of balls", browser.list.viewMode() ==
      QtWidgets.QListView.IconMode and browser.list.count() >= 45,
      browser.list.count())
browser.select("Anodised, Red")
pump()
check("its detail", "metal" in browser.detail.text(), browser.detail.text())
browser.close()

print("65: the rule debugger")
from inventcraft.core import rules as core_rules                         # noqa: E402
from inventcraft.ui.rules_ui import RuleEditor                           # noqa: E402
editor = RuleEditor(core_rules.Rule(name="R", source=(
    "total = 0\nfor i in range(3):\n    total += i\nparams.width = 80 + "
    "total")), doc, win)
debugger = editor.debug_now()
pump()
check("its steps", debugger.steps.count() == 9, debugger.steps.count())
debugger.steps.setCurrentRow(debugger.steps.count() - 1)
check("the variables there", debugger.values.rowCount() >= 1)
check("the part as it was", abs(doc.params["width"].value - 80) < 1e-9)
debugger.close()
editor.close()

print("66: the Design Assistant")
ex = os.path.join(WORK, "excavator")
shutil.copytree(os.path.join(ROOT, "examples", "walking-excavator"), ex)
web = next(os.path.join(dp, f) for dp, _d, fs in os.walk(ex) for f in fs
           if f == "Boom 14mm web.icpart")
from inventcraft.ui.assistant_ui import DesignAssistant                  # noqa: E402
assistant = DesignAssistant(win, web)
assistant.folder.setText(ex)
found = assistant.search()
check("what uses a part", found and any(
    p.endswith("Boom.icasm") for p in found["assembly"]))
assistant.close()
assistant = win.show_design_assistant()
check("from the File menu, on the plate", assistant is not None
      and assistant.tabs.count() == 4)
assistant.close()

print("134: the datasheet")
pdf = win.write_datasheet(os.path.join(WORK, "Plate datasheet.pdf"))
check("a PDF datasheet", pdf and os.path.getsize(pdf) > 2000)

print("140: render presets")
from inventcraft.ui.render_ui import RenderDialog                        # noqa: E402
render = RenderDialog(win.viewport, win)
render.show()
pump()
before = win.viewport.camera_state()
render.render_preset("section")
pump()
check("a section preset leaves no cut behind",
      win.viewport.clip_plane("section") is None)
check("and the view where it was", win.viewport.camera_state() == before)
render.close()

# ==========================================================================
print("a drawing of it")
win.new_drawing(prompt=False)
pump()
win.drawing.path = os.path.join(WORK, "Plate.icdraw")
win.save_document()
pump()
ui = win.drawing_ui
ui.place_base_view()
pump()
session = ui._placer
session.dialog.scale.setEditText("1:1")
session.projections.wait()
session.dialog.place_requested.emit()
pump(40)
sheet = win.drawing.active()
view = sheet.views[0]
from inventcraft.core import hlr                                          # noqa: E402
view.direction = list(hlr.ORIENTATIONS["top"][0])
view.up = list(hlr.ORIENTATIONS["top"][1])
view.projection = None
ui.rebuild(force=True)
pump(30)

print("132: Auto Dimension")
made = ui.auto_dimension(view.id)
kinds = [n.kind for n in made]
check("the plate's sizes, its holes and their note", kinds.count(
    dwg.LINEAR) == 2 and dwg.LEADER in kinds, kinds)
check("the note names the screw", any("M5 clearance" in (n.text or "")
                                      for n in made),
      [n.text for n in made if n.kind == dwg.LEADER])

print("127: a dimension's tolerance from the model")
doc_part = __import__("inventcraft.core.document", fromlist=["Document"])
dim = next(n for n in made if n.kind == dwg.LINEAR)
from inventcraft.ui.drawing_ui import DimensionDialog                    # noqa: E402
box = DimensionDialog(win, win.drawing, sheet, dim)
got = box.from_model()
check("found on the model", got is not None and got[0] == "width"
      and box.method.currentData() == "symmetric", (got, SAID[-1:]))
box.close()

print("127, 137: checks")
report = ui.check_gdt()
check("GD&T check runs", report is not None)
check("layout check runs", isinstance(ui.check_layout(), list))

print("67: the Styles Editor's standards")
from inventcraft.ui.drawing_ui import StylesEditorDialog                 # noqa: E402
styles = StylesEditorDialog(win, win.drawing)
styles.standard.setCurrentText("ANSI")
styles.use_standard()
check("ANSI's styles taken", abs(styles.styles["visible"].line_width - 0.6)
      < 1e-9 and styles.projection == "ANSI")
check("and kept as mine", styles.save_standard("Shop").endswith("Shop.json"))
styles.close()

# ==========================================================================
print("an assembly: steps and its section")
win.open_path(os.path.join(ex, "subassemblies", "Boom.icasm"))
pump(20)
win.explode_panel.new_view()
pump(10)
said = win.explode_panel.suggest_steps()
check("Suggest Steps runs", isinstance(said, list))
sw = win.explode_panel.steps_window
check("and shows its steps in a window", sw.isVisible()
      and sw.list.count() >= 2, sw.list.count())
sw.list.setCurrentRow(1)
pump(5)
check("a step picked is shown", win.assembly_ui.explode.step == 1
      if hasattr(win.assembly_ui, "explode") else True)
sw.close()
win.viewport.set_clip("section", ((0, 0, 0), (1, 0, 0)), True)
pump(5)
ids = [o.id for o in win.assembly.occurrences][:1]
win.viewport.select_components(ids)
win.viewport.recut_for_selection()
pump(5)
check("an assembly section with a part picked", bool(
    getattr(win.viewport, "_part_cuts", {})))
win.viewport.set_clip("section", None)

for entry in list(getattr(win.session, "documents", []) or []):
    try:
        entry.document.modified = False
    except Exception:
        pass
print("%d FAILURES" % len(FAILS) if FAILS else "ALL PASS")
os._exit(1 if FAILS else 0)
