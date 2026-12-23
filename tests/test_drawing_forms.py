"""The drawing windows in Inventor's shape: what each fills in from and
writes back, and the views, breaks and tables placed with one beside the
sheet.
"""
import os
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402,F401

os.environ.setdefault("INVENTCRAFT_SETTINGS_ORG", "IITEG-tests")

from PySide6 import QtCore, QtWidgets                           # noqa: E402

from inventcraft.core import drawing as dwg                           # noqa: E402
from inventcraft.core.features import CUT, PrimitiveFeature           # noqa: E402
from inventcraft.ui import drawing_ui as dui                          # noqa: E402
from inventcraft.ui.main_window import MainWindow                     # noqa: E402

FAILS = []
WORK = tempfile.mkdtemp(prefix="ic_revisions_")


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if extra and not cond else ""))
    if not cond:
        FAILS.append(name)


app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)


def pump(n=20):
    for _ in range(n):
        app.processEvents()


win = MainWindow()
win.resize(1400, 900)
win.show()
win.new_document(prompt=False)
win.new_primitive("box")
d = win._active_dialog
d.a.set_text("80")
d.b.set_text("40")
d.c.set_text("10")
d.commit()
for x in ("20", "60"):
    hole = PrimitiveFeature()
    hole.kind, hole.a, hole.b = "cylinder", "4", "20"
    hole.origin = [x, "20", "-5"]
    hole.operation = CUT
    win.document.add_feature(hole)
win.document.rebuild()
part = os.path.join(WORK, "Plate.icpart")
win.document.path = part
win.save_document()
pump()

win.new_drawing(prompt=False)
pump()
win.drawing.path = os.path.join(WORK, "Sheet.icdraw")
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
doc = win.drawing
sheet = doc.active()
base = sheet.views[0]

from inventcraft.core import views as viewgen                         # noqa: E402
from inventcraft.ui import drawing_forms as forms                     # noqa: E402


def click(x, y):
    ui._placer.move((x, y), QtCore.QPointF(0, 0), False)
    ui._placer.press((x, y), QtCore.QPointF(0, 0))
    pump()


print("a detail, with its window")
ui.canvas.select([base.id])
ui.add_detail()
pump()
tool = ui._placer
form = tool.form
check("Detail View stands beside the sheet once the view is picked",
      form is not None and form.isVisible()
      and form.windowTitle() == "Detail View")
check("OK waits for the circle", not form.ok.isEnabled())
click(base.x, base.y)
click(base.x + 12, base.y)
check("then it is ready", form.ok.isEnabled())
form.name.setText("k")
form.scale.setEditText("5:1")
form.style_keys.click(dwg.VISIBLE_ONLY)
form.show_scale.setChecked(True)
form.ok.click()
pump(40)
made = sheet.views[-1]
check("made as the window says", (made.kind, made.letter, made.scale,
                                  made.display, made.scale_visible)
      == (dwg.DETAIL, "K", 5.0, dwg.VISIBLE_ONLY, True),
      (made.kind, made.letter, made.scale, made.display))
check("beside the view, not over it", abs(made.x - base.x) > 20, made.x)
check("and the window is gone with it", tool.form is None)
ui.end_placement()

print("a section")
ui.canvas.select([base.id])
ui.add_section()
pump()
click(base.x - 45, base.y)
click(base.x + 45, base.y)
check("ready when its line is drawn", ui._placer.form.ok.isEnabled())
click(base.x, base.y - 70)
pump(40)
cut = sheet.views[-1]
check("a click still places it, following the base view",
      cut.kind == dwg.SECTION and cut.scale == 0.0 and cut.display == ""
      and cut.letter, (cut.kind, cut.scale, cut.display))
ui.canvas.select([base.id])
ui.add_auxiliary()
pump()
gone = ui._placer.form
gone.buttons.button(QtWidgets.QDialogButtonBox.Cancel).click()
pump()
check("Cancel ends the command", ui._placer is None
      and ui.canvas.placer is None)

print("a view's own window")
box = forms.ViewDialog(win, doc, sheet, cut)
check("it says it follows the base view", box.from_base.isChecked()
      and not box.own_scale.isChecked())
box.style_keys.click(dwg.SHADED)
box.name.setText("q")
box.apply()
check("a style picked is its own", cut.display == dwg.SHADED
      and cut.letter == "Q")

print("Break")
ui.add_break()
pump()
form = ui._placer.form
form.gap.setValue(3.0)
form.symbols.setValue(2)
form.across.click()
click(base.x - 15, base.y - 5)
click(base.x + 5, base.y + 40)
check("the way asked for, with its gap and signs", len(base.breaks) == 1
      and base.breaks[0][0] == 0.0 and base.breaks[0][3:] == [3.0, 2.0],
      base.breaks)
b = base.breaks[0]
apart = dwg.shown(base, (b[2], 0))[0] - dwg.shown(base, (b[1], 0))[0]
check("the two sides are that far apart", abs(apart - 3.0) < 1e-9, apart)
there = dwg.unshown(base, dwg.shown(base, (b[2] + 4.0, 1.0)))
check("and a click still finds its place", abs(there[0] - b[2] - 4.0)
      < 1e-6, there)
form.ok.click()
pump()
check("OK is done breaking", ui._placer is None)
check("kept in the file", dwg.View.from_dict(base.to_dict()).breaks
      == base.breaks)

print("the symbols")
box = forms.SymbolDialog(win, dwg.SURFACE)
check("a plain one is stored as before", box.values()["text"] == "Ra 3.2"
      and box.values()["shape"] == dwg.SURFACE_REMOVAL, box.values())
box.method.setText("ground")
box.lay.setCurrentIndex(box.lay.findData("X"))
box.allowance.setText("0.5")
box.sampling.setText("0.8")
said = box.values()["text"]
check("all of it", said == "Ra 3.2|ground|X|0.5|0.8", said)
held = dwg.Annotation(kind=dwg.SURFACE, view=base.id, points=[[0, 20]],
                      offset=[0, 0], text=said, shape=dwg.SURFACE_REMOVAL)
check("and back", forms.SymbolDialog(win, dwg.SURFACE, "A", held)
      .values()["text"] == said)
doc.add_annotation(sheet, held)
ui.canvas.grab()
pump()
check("and drawn", ui.canvas.isVisible())
box = forms.SymbolDialog(win, dwg.WELD)
box.weld.setCurrentData("")
check("no weld, no OK", not box.ok.isEnabled())
box.weld2.setCurrentData("v_butt")
box.size2.setText("s5")
check("over the line is the other side", box.side() == "other"
      and dwg.weld_parts(box.values()["text"])[:2] == ("v_butt", "s5"),
      box.values()["text"])
held = dwg.Annotation(kind=dwg.WELD, text=box.values()["text"])
again = forms.SymbolDialog(win, dwg.WELD, "A", held)
check("and opens there again", again.side() == "other"
      and again.values()["text"] == held.text, again.values()["text"])

print("Edit Dimension")
note = dwg.Annotation(kind=dwg.LINEAR, points=[[0, 0], [25, 0]], axis="x",
                      view=base.id)
box = forms.DimensionDialog(win, doc, sheet, note)
box.words.setText("2x <<>> TYP")
check("round the value", box.preview.text() == "2x 25 TYP",
      box.preview.text())
box.method.setCurrentIndex(box.method.findData("fit"))
box.hole.setEditText("H7")
box.shaft.setEditText("g6")
box.apply()
check("a hole's and a shaft's", note.fit == "H7/g6" and note.prefix == "2x "
      and note.suffix == " TYP" and note.text == "")
box = forms.DimensionDialog(win, doc, sheet, note)
check("and opens so", (box.words.text(), box.hole.currentText(),
                       box.shaft.currentText())
      == ("2x <<>> TYP", "H7", "g6"))
box.instead.setChecked(True)
box.shown.setText("SEE NOTE")
box.apply()
check("shown instead", note.caption() == "SEE NOTE")

print("Edit Sheet")
box = forms.SheetDialog(win, doc, sheet)
check("its size is told", box.wide.text() == "%g mm" % sheet.extent()[0])
box.portrait.setChecked(True)
check("and turned", box.wide.text() == "%g mm" % sheet.extent()[1])
box.apply()
check("the page turns", sheet.orientation == dwg.PORTRAIT)
box = forms.SheetDialog(win, doc, sheet)
box.landscape.setChecked(True)
box.apply()

print("the tables, put where they are clicked")
answers = []
forms.RevisionTableDialog.exec = lambda self: (
    self.numeric.setChecked(True), answers.append(self.first()),
    QtWidgets.QDialog.Accepted)[-1]
ui.place_revision_table()
pump()
check("numbers start at 1", answers == ["1"] and doc.revisions[0].rev == "1")
click(200.0, 200.0)
table = sheet.revision_tables[0]
check("it stands where it was clicked", abs(table.x - 200) < 5
      and abs(table.y - 200) < 5 and ui._placer is None, (table.x, table.y))
win.undo()
pump()
sheet = win.drawing.active()
check("one undo takes it off", not sheet.revision_tables)
ui.place_revision_table()
pump()
ui._placer.escape()
pump()
check("Esc leaves it out", not win.drawing.active().revision_tables
      and ui._placer is None)

print("%d FAILED: %s" % (len(FAILS), FAILS) if FAILS else "all passed")
sys.stdout.flush()
os._exit(1 if FAILS else 0)
