"""Tables of anything on a drawing, and what a parts list and a revision
table can be asked for: a title, other headings, an order, a CSV file."""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402,F401

os.environ.setdefault("INVENTCRAFT_SETTINGS_ORG", "IITEG-tests")

from PySide6 import QtCore, QtTest, QtWidgets  # noqa: E402

from inventcraft.core import bom, drawing as dwg  # noqa: E402
from inventcraft.ui import drawing_forms, drawing_ui  # noqa: E402
from inventcraft.ui.main_window import MainWindow  # noqa: E402

FAILS = []
WORK = tempfile.mkdtemp(prefix="ic_tables_")
SHOTS = os.environ.get("IC_SHOT")


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + ("  " + str(extra) if not cond else ""))
    if not cond:
        FAILS.append(name)


print("the list's own order")
parts = dwg.PartsList(columns=["item", "part_number", "material"])
parts.rows = [bom.Row(item=n + 1, part_number=p, material=m, key=p)
              for n, (p, m) in enumerate((("Bolt 10", "Steel"),
                                          ("Bolt 9", "Brass"),
                                          ("", "Steel"), ("Arm", "")))]
parts.sort = "part_number"
parts.arrange()
check("9 before 10, nothing to go by last",
      [r.part_number for r in parts.rows] == ["Arm", "Bolt 9", "Bolt 10", ""],
      [r.part_number for r in parts.rows])
check("the items keep their numbers", [r.item for r in parts.rows]
      == [4, 2, 1, 3])
parts.descending = parts.renumber = True
parts.arrange()
check("turned round and numbered afresh, the empty one still last",
      [(r.item, r.part_number) for r in parts.rows]
      == [(1, "Bolt 10"), (2, "Bolt 9"), (3, "Arm"), (4, "")])
tall = parts.height()
parts.title = "FRAME"
check("a title is a row more", parts.height() == tall + parts.row_height)
parts.titles = {"part_number": "NAME"}
parts.heading_below = True
back = dwg.PartsList.from_dict(parts.to_dict())
check("all of it is saved", all(getattr(back, k) == getattr(parts, k)
                                for k in dwg.PartsList.SAID))
check("a plain list is saved as it was", not any(
    k in dwg.PartsList().to_dict() for k in dwg.PartsList.SAID))
check("the headings it shows", parts.cells()[0]
      == ["ITEM", "NAME", "MATERIAL"], parts.cells()[0])

app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
win = MainWindow()
win.resize(1400, 900)
win.show()


def pump(n=20):
    for _ in range(n):
        QtWidgets.QApplication.processEvents()


win.new_drawing(prompt=False)
pump()
ui, doc = win.drawing_ui, win.drawing
sheet = doc.active()

print("typed in")
box = drawing_forms.TableDialog(win)
box.title.setText("CABLES")
box.grid.setCurrentCell(0, 0)
box.paste("Nr\tFrom\tTo\n1\tMotor\tBox\n2\tSensor\tBox\n3\tLamp\tBox\n"
          "4\tFan\tBox\n")
check("pasted cells make the room they need", box.grid.rowCount() == 5
      and box.cells()[4] == ["4", "Fan", "Box"], box.cells())
box.add_column()
box.add_row()
table = box.made()
check("empty rows and columns are left out", len(table.columns) == 3
      and [r.value(table.columns[1]) for r in table.rows if
           r.value(table.columns[1])] == ["Motor", "Sensor", "Lamp", "Fan"],
      table.cells())
path = os.path.join(WORK, "t.csv")
with open(path, "wb") as fh:
    fh.write("Größe;Länge\r\n1,5;\"a;b\"\r\n".encode("cp1252"))
check("a CSV from a German spreadsheet", drawing_forms.read_cells(path)
      == [["Größe", "Länge"], ["1,5", "a;b"]],
      drawing_forms.read_cells(path))
with open(path, "wb") as fh:
    fh.write("A,B\n1,2\n".encode("utf-16"))
check("and one in UTF-16", drawing_forms.read_cells(path)
      == [["A", "B"], ["1", "2"]], drawing_forms.read_cells(path))

print("put on the sheet")
drawing_ui.TableDialog.exec = lambda d: (
    d.set_cells([["Nr", "From", "To"], ["1", "Motor", "Box"],
                 ["2", "Sensor", "Box"]]),
    d.title.setText("CABLES"), QtWidgets.QDialog.Accepted)[-1]
ui.place_table()
ui._placer.press((60.0, 200.0), None)
pump()
placed = sheet.parts_lists[-1]
check("where the click was", placed.kind == dwg.TABLE
      and (placed.x, placed.y) == (60.0, 200.0), (placed.x, placed.y))
ui.rebuild(force=True)
pump()
check("a rebuild leaves it alone", len(placed.rows) == 2
      and not placed.error, placed.error)
check("as a drawing file keeps it", dwg.PartsList.from_dict(
    placed.to_dict()).cells() == placed.cells() == [
        ["Nr", "From", "To"], ["1", "Motor", "Box"], ["2", "Sensor", "Box"]],
    placed.cells())
csv = os.path.join(WORK, "out.csv")
ui.save_table(placed.id, csv)
check("saved for a spreadsheet and read back",
      drawing_forms.read_cells(csv) == placed.cells())

print("double-clicked")
opened = []
drawing_ui.TableDialog.exec = lambda d: (
    opened.append(d.cells()), d._set(1, 1, "Pump"),
    QtWidgets.QDialog.Accepted)[-1]
canvas = ui.canvas


def twice(x, y):
    dev = canvas.layout().to_device(x, y)
    QtTest.QTest.mouseDClick(canvas, QtCore.Qt.LeftButton,
                             QtCore.Qt.NoModifier,
                             QtCore.QPoint(int(dev[0]), int(dev[1])))
    pump()


where = placed.box()
twice((where[0] + where[2]) / 2, (where[1] + where[3]) / 2)
check("opens with what it says", opened and opened[0][1][1] == "Motor",
      opened)
check("and takes the change", placed.cells()[1][1] == "Pump",
      placed.cells())
win.undo()
pump()
check("one undo puts it back", win.drawing.active().parts_lists[-1]
      .cells()[1][1] == "Motor")

print("the revision table")
doc, sheet = win.drawing, win.drawing.active()
rev = doc.add_revision_table(sheet)
doc.revisions = [dwg.RevisionRow("A", "First", "2026-01-01", "AA"),
                 dwg.RevisionRow("B", "Longer arm", "2026-02-01", "AA")]


def look(dialog):
    dialog.title.setText("CHANGES")
    dialog.shows["approved"].setChecked(False)
    dialog.wide.setValue(50.0)
    dialog.newest.setChecked(True)
    return QtWidgets.QDialog.Accepted


drawing_ui.RevisionsDialog.exec = look
before = rev.box(2)
twice((before[0] + before[2]) / 2, (before[1] + before[3]) / 2)
rev = win.drawing.active().revision_tables[0]
check("double-clicked, it takes its looks", rev.title == "CHANGES"
      and rev.columns == ["rev", "description", "date"]
      and rev.newest_first and rev.width() == 12 + 50 + 24,
      rev.to_dict())
check("a title more, a column less", rev.box(2)[3] - rev.box(2)[1]
      == before[3] - before[1] + rev.row_height)
check("saved with it", dwg.RevisionTable.from_dict(rev.to_dict()) == rev)
check("one from before has all its columns", len(
    dwg.RevisionTable.from_dict({"id": 1}).shown()) == 4)

print("the list's window")
parts.id = 0
form = drawing_forms.PartsListDialog(win, parts)
check("its columns first, in its order", [
    form.columns.item(i).text() for i in range(3)]
    == ["ITEM", "NAME", "MATERIAL"])
form.columns.setCurrentRow(2)
form.called.setText("STUFF")
form._rename("STUFF")
form.wide.setValue(44.0)
moved = form.columns.takeItem(2)
form.columns.insertItem(0, moved)
form.apply()
check("renamed, widened and moved", parts.columns
      == ["material", "item", "part_number"]
      and parts.heading_of("material") == "STUFF"
      and parts.column_width("material") == 44.0, parts.to_dict())
if SHOTS:
    parts.x, parts.y, parts.corner = 400.0, 60.0, "bottom-right"
    parts.kind = "parts"
    win.drawing.add_parts_list(win.drawing.active(), parts)
    ui.canvas.select([], [])
    ui.canvas.fit()
    pump()
    ui.canvas.grab().save(os.path.join(SHOTS, "tables_sheet.png"))
    form.show()
    t = drawing_forms.TableDialog(win, win.drawing.active().parts_lists[0])
    t.show()
    pump()
    form.grab().save(os.path.join(SHOTS, "list_form.png"))
    t.grab().save(os.path.join(SHOTS, "table_form.png"))
    r = drawing_ui.RevisionsDialog(win, win.drawing, rev)
    r.show()
    pump()
    r.grab().save(os.path.join(SHOTS, "rev_form.png"))

print("\n%s" % ("ALL PASSED" if not FAILS else "FAILED: %s" % FAILS))
sys.stdout.flush()
os._exit(bool(FAILS))
