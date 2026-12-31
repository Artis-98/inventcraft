"""Part families in the windows: the library's tree, picking a size,
Change Size, and making a family of the open part (ui/families_ui.py)."""
import os
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402

os.environ.setdefault("INVENTCRAFT_SETTINGS_ORG", "IITEG-tests")

from PySide6 import QtCore, QtWidgets  # noqa: E402

from inventcraft.core import families, kernel, prefs  # noqa: E402
from inventcraft.core import standard_parts as sp  # noqa: E402
from inventcraft.core.document import Document  # noqa: E402
from inventcraft.core.features import PrimitiveFeature  # noqa: E402
from inventcraft.ui.families_ui import (FamilyDialog, SAME, TABLE,  # noqa: E402
                                        TYPED, thumbnail)
from inventcraft.ui.library_dialog import (LibraryDialog, ROLE_FAMILY,  # noqa: E402
                                           ROLE_FILE)
from inventcraft.ui.main_window import MainWindow  # noqa: E402
from inventcraft.ui.theme import stylesheet  # noqa: E402

FAILS = []
WORK = tempfile.mkdtemp(prefix="ic_famui_")
MINE = os.path.join(WORK, "Mine")
os.makedirs(MINE)
# in this run only: the settings are not saved
prefs.prefs().save = lambda *a, **k: None
prefs.prefs().library_folders = [MINE]
prefs.prefs().hidden_standards = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + ("  " + str(extra) if extra != "" and not cond else ""))
    if not cond:
        FAILS.append(name)


app = QtWidgets.QApplication(sys.argv)
app.setStyle("Fusion")
app.setStyleSheet(stylesheet())
win = MainWindow()
win.resize(1200, 800)
win.show()
app.processEvents()

part = Document()
for name, value in (("w", "10"), ("stroke", "50")):
    part.params.add(name, value)
part.add_feature(PrimitiveFeature(kind="box", a="w", b="w", c="stroke",
                                  body_name="Body"))
foot = PrimitiveFeature(kind="box", a="2*w", b="2*w", c="5",
                        body_name="Foot")
foot.name = "Foot"
part.add_feature(foot)
part.rebuild()
PART = os.path.join(WORK, "Block.icpart")
part.save(PART)

print("a family of the open part")
check("a part not saved is asked to be", win.make_part_family(False) is None
      and "Save" in harness.text("information"))
win.open_path(PART)
app.processEvents()
ed = win.make_part_family(run=False)
check("it starts with one size and nothing varying",
      ed.grid.rowCount() == 1 and ed.columns == [], ed.columns)
check("the part's parameters are there to choose",
      {"w", "stroke"} <= set(ed.how), list(ed.how))
ed.how["w"].setCurrentIndex(ed.how["w"].findData(TABLE))
ed.how["stroke"].setCurrentIndex(ed.how["stroke"].findData(TYPED))
ed.ticks["on:Foot"].setCheckState(0, QtCore.Qt.Checked)
ed.ticks["prop:Stock Number"].setCheckState(0, QtCore.Qt.Checked)
ed.add_column("mounting")
check("columns for what was chosen", ed.columns == [
    "w", "on:Foot", "prop:Stock Number", "mounting"], ed.columns)
check("a value typed when placing has its limits", ed.free.rowCount() == 1
      and not ed.free_box.isHidden())
for c, text in ((1, "10"), (2, "200"), (3, "5")):
    ed.free.item(0, c).setText(text)
ed.grid.setCurrentCell(0, 0)
ed.paste("10 plain\t10\t\t0010\tplain\n10 foot\t10\t\t0010\tfoot\n"
         "20 foot\t20\t\t0020\tfoot")
check("cells from a spreadsheet add rows", ed.grid.rowCount() == 3)
check("two order numbers alike are said, and it cannot be filed",
      "same order number, 0010" in ed.note.text() and not ed.ok.isEnabled(),
      ed.note.text())
ed.grid.item(1, 3).setText("0011")
ed.grid.item(0, 2).setCheckState(QtCore.Qt.Unchecked)
for r in (1, 2):
    ed.grid.item(r, 2).setCheckState(QtCore.Qt.Checked)
check("put right, it can", ed.ok.isEnabled(), ed.note.text())
ed.grid.item(2, 1).setText("wide")
check("a word where a number goes is said",
      "20 foot: w has to be a number" in ed.note.text(), ed.note.text())
ed.grid.item(2, 1).setText("0")
check("trying every size names the one that does not build",
      not ed.check() and "20 foot" in ed.note.text(), ed.note.text())
ed.grid.item(2, 1).setText("20")
ed.choose = ["w", "mounting"]
ed.look()
out = os.path.join(WORK, "sizes.csv")
ed.write_csv(out)
before = ed.family()
named = ed.family()
named.labels = {"w": "Width"}
ed.show_family(named)
check("what its dimensions are called stays with it",
      ed.family().labels == {"w": "Width"} and ed.read_csv(out)
      and ed.family().labels == {"w": "Width"}, ed.family().labels)
ed.show_family(before)
ed.remove_size()
check("the table goes out to CSV and comes back the same",
      ed.read_csv(out) and ed.family().rows == before.rows
      and ed.family().free == before.free
      and ed.family().choose == before.choose, ed.family())
with open(os.path.join(WORK, "bad.csv"), "w") as fp:
    fp.write("w,h\n1,2\n")
check("a CSV that is no table of sizes is said plainly",
      not ed.read_csv(os.path.join(WORK, "bad.csv"))
      and "first column has to be size" in ed.note.text(), ed.note.text())
ed.look()
ed.name.setText("Test Block")
ed.category.setText("Blocks")
check("filed", ed.file() and ed.filed is not None, ed.note.text())
FID = ed.filed.id if ed.filed else ""
check("the open part is still the user's own file",
      win.document.path == PART)
ed = win.make_part_family(run=False)
ed.how["w"].setCurrentIndex(ed.how["w"].findData(SAME))
check("a value the same in every size has no column", "w" not in ed.columns)
ed.reject()

print("in the library")
dialog = LibraryDialog()
dialog.open_folder("My Folders/Mine/Blocks")
keys = [(dialog.view.item(i).data(ROLE_FAMILY),
         dialog.view.item(i).data(ROLE_FILE))
        for i in range(dialog.view.count())]
check("the family is in its folder, its backbone not beside it",
      keys == [(FID, None)], keys)
dialog.view.setCurrentItem(dialog.view.item(0))
check("it can be placed, and edited", dialog.place.isEnabled()
      and not dialog.change.isHidden())
dialog.standards._set_all(False)
app.processEvents()
dialog.open_folder("My Folders/Mine/Blocks")
check("the Standards filter hides it", dialog.view.count() == 0)
dialog.standards._set_all(True)
with open(os.path.join(MINE, "broken.csv"), "w") as fp:
    fp.write("# choose: w\nw\n1\n")
dialog = LibraryDialog()
check("a wrong one is said, the rest is there", "broken.csv" in
      dialog.wrong.text() and not dialog.wrong.isHidden()
      and dialog.folder_at("Fasteners/Nuts") is not None,
      dialog.wrong.text())
os.remove(os.path.join(MINE, "broken.csv"))

print("picking a size")
pick = FamilyDialog(None, sp.family(FID))
check("a list for each column to choose by",
      list(pick.lists) == ["w", "mounting"])
check("the first size, its order number shown",
      pick.order.text() == "0010", pick.order.text())
pick.lists["mounting"].setCurrentIndex(
    pick.lists["mounting"].findData("foot"))
pick.lists["w"].setCurrentIndex(pick.lists["w"].findData(20.0))
check("only what goes with a 20 is offered",
      [pick.lists["mounting"].itemText(i) for i in
       range(pick.lists["mounting"].count())] == ["foot"]
      and pick.order.text() == "0020")
box = pick.frees["stroke"]
check("the stroke has its limits", (box.minimum(), box.maximum())
      == (10.0, 200.0))
box.setValue(63.0)
pick._to_step(pick.table.free[0])
check("and goes in its steps", box.value() == 65.0, box.value())
start = time.time()
pick.show_part()
print("        shown in %.2f s" % (time.time() - start))
check("the part itself is shown", pick.preview.shape is not None
      and pick.ok.isEnabled(), pick.note.text())
image = pick.preview.grab().toImage()
colours = {image.pixel(x, y) for x in range(0, image.width(), 5)
           for y in range(0, image.height(), 5)}
check("and drawn", len(colours) > 3, len(colours))
pick._ok()
check("what was picked", pick.chosen == {
    "family": FID, "size": "20 foot", "values": {"stroke": 65.0}},
    pick.chosen)
check("a picture for a file", thumbnail(part)[:4] == b"\x89PNG")

print("placed, and its size changed")
win.new_assembly(prompt=False)
app.processEvents()
win.assembly.path = os.path.join(WORK, "Stand.icasm")
win.save_document()
app.processEvents()
start = time.time()
block = win.assembly_ui.place_standard(pick.chosen)
took = time.time() - start
app.processEvents()
print("        placed in %.2f s" % took)
check("placed in under a second", block is not None and took < 1.0, took)
FamilyDialog.exec = lambda self: (
    self.lists["w"].setCurrentIndex(self.lists["w"].findData(10.0)),
    self._ok(), QtWidgets.QDialog.Accepted)[2]
check("Change Size opens the same window on it",
      win.assembly_ui.change_size(block.id))
app.processEvents()
box = kernel.bounding_box(block.shape)
check("a 10 with its foot, the stroke as it was",
      abs(box[3] - box[0] - 20) < 0.01 and abs(box[5] - box[2] - 65) < 0.01,
      box)
win.undo()
app.processEvents()
back = win.assembly.occurrences[0]
check("undo gives the 20 back", "20 foot" in
      win.assembly.component_path(back))
prefs.prefs().library_folders = []
check("with its family gone the part stays",
      not win.assembly_ui.change_size(back.id)
      and "no longer in the library" in harness.text("warning"))

for entry in list(getattr(win.session, "documents", []) or []):
    try:
        entry.document.modified = False
    except Exception:                                       # noqa: BLE001
        pass
print("\n%d failure(s)" % len(FAILS))
sys.exit(1 if FAILS else 0)
