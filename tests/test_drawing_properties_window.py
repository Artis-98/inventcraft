"""icProperties and Document Settings on a drawing are the drawing's own.

Both opened the empty part the window keeps behind a sheet: a title typed
there was lost, and the drawing's standard could not be found.
"""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ["INVENTCRAFT_NO_WORKERS"] = "1"

import harness  # noqa: E402,F401

from PySide6 import QtWidgets  # noqa: E402

from inventcraft.core import drawing as dwg  # noqa: E402
from inventcraft.core.document import Document  # noqa: E402
from inventcraft.ui import docsettings_ui  # noqa: E402
from inventcraft.ui.main_window import MainWindow  # noqa: E402

failures = []


def check(name, ok, said=""):
    print("  %s  %s  %s" % ("PASS" if ok else "FAIL", name, said))
    if not ok:
        failures.append(name)


app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
win = MainWindow()
win.show()
win.new_drawing(prompt=False)
win.drawing.properties["Author"] = "Somebody"

print("icProperties")
win.show_properties()
app.processEvents()
form = win.doc_properties
check("are the drawing's", form.document is win.drawing)
form.edits["Title"].setText("Bracket")
form.edits["Title"].editingFinished.emit()
check("a title typed is the drawing's",
      win.drawing.properties.get("Title") == "Bracket",
      win.drawing.properties)
check("and in its title block", dwg.properties_for(
    win.drawing, win.drawing.active())["Drawing.Title"] == "Bracket")
check("and something to save", win.drawing.modified)
check("the author is still there",
      win.drawing.properties.get("Author") == "Somebody")
check("its unit is mm, or in", form.units_combo.currentData() == "mm"
      and form.units_combo.isEnabled() and [
          form.units_combo.itemData(i) for i in range(form.units_combo.count())
          if form.units_combo.model().item(i).isEnabled()] == ["mm", "in"])
path = win.drawing.save(os.path.join(tempfile.mkdtemp(), "Bracket"))
check("and in the file", dwg.DrawingDocument.load(path).properties.get(
    "Title") == "Bracket")

print("Document Settings")
seen = []


def turn(dialog):
    seen.append(dialog)
    dialog.standard.setCurrentIndex(dialog.standard.findData(
        "ANSI" if dialog.document.standard == "ISO" else "ISO"))
    dialog.accept()


docsettings_ui.DocumentSettingsDialog.exec = turn
was = win.drawing.standard
win.document_settings()
check("are the drawing's", seen[0].document is win.drawing)
check("its unit is mm, or in", seen[0].units.currentData() == "mm"
      and seen[0].units.isEnabled())
check("the standard is taken", win.drawing.standard != was,
      win.drawing.standard)
win.drawing.undo()
check("and one undo takes it back", win.drawing.standard == was)

print("a part")
win._adopt(Document(), "part")
win.show_properties()
check("has its own again", form.document is win.document
      and form.units_combo.isEnabled())

print("\n%d failed" % len(failures))
sys.stdout.flush()
os._exit(1 if failures else 0)
