"""Create New File, Document Settings and templates.

New lists the Templates folder by kind, with the standard mm and inch
parts and assemblies and the ISO and ANSI drawings. A part made from the
inch template is in inches; a drawing from the ANSI one is on its sheet,
nothing asked. Document Settings changes a part's look and keeps it in
the file, and Save As Template puts a copy in the Templates folder that
New then offers.
"""
import os
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
WORK = tempfile.mkdtemp(prefix="ic_newset_")
os.environ["INVENTCRAFT_TEMPLATES_DIR"] = os.path.join(WORK, "Templates")

import harness  # noqa: E402,F401

os.environ.setdefault("INVENTCRAFT_SETTINGS_ORG", "IITEG-tests")

from PySide6 import QtCore, QtWidgets                              # noqa: E402

from inventcraft.core import fileformat, templates                       # noqa: E402
from inventcraft.ui import dialogs, docsettings_ui                       # noqa: E402
from inventcraft.ui.main_window import MainWindow                        # noqa: E402

FAILS = []
app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
win = MainWindow()
win.resize(1100, 750)
win.show()


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + ("  " + str(extra) if extra and not cond else ""))
    if not cond:
        FAILS.append(name)


def settle(ms=250):
    end = time.monotonic() + ms / 1000.0
    while time.monotonic() < end:
        app.processEvents(QtCore.QEventLoop.AllEvents, 20)


settle(500)
print("Create New File")
dialog = dialogs.NewDocumentDialog(win)
names = {kind: [grid.item(i).text() for i in range(grid.count())]
         for kind, grid in zip((fileformat.PART, fileformat.ASSEMBLY,
                                fileformat.DRAWING, fileformat.CAM),
                               dialog.lists)}
check("parts in mm and inches", sorted(names[fileformat.PART])
      == ["Standard (in)", "Standard (mm)"], names[fileformat.PART])
check("assemblies too", sorted(names[fileformat.ASSEMBLY])
      == ["Standard (in)", "Standard (mm)"])
check("ISO and ANSI drawings first", names[fileformat.DRAWING][:2]
      == ["ANSI (in)", "ISO (mm)"], names[fileformat.DRAWING])
check("a CAM sheet to start", names[fileformat.CAM] == ["Standard"])
dialog.reject()

print("basic or advanced, and the units")
from PySide6.QtTest import QTest                                   # noqa: E402

from inventcraft.core import prefs                                       # noqa: E402


def fresh():
    """The window as the next one will open, from what is on disk."""
    prefs.reset()
    made = dialogs.NewDocumentDialog(win)
    made.show()
    settle(60)
    return made


def press(button):
    QTest.mouseClick(button, QtCore.Qt.LeftButton)
    settle(60)


def marked(window):
    return next(g.currentItem().text() for g in window.lists
                if g.currentItem() and g.currentItem().isSelected())


dialog = fresh()
check("it opens on the templates, as Inventor's", dialog.lists[0].isVisible()
      and not dialog.basic.isVisible()
      and dialog.side.value() == "advanced")
check("the millimetre part ready", marked(dialog) == "Standard (mm)",
      marked(dialog))
press(dialog.units.buttons["in"])
check("inches, and it is the inch one", marked(dialog) == "Standard (in)",
      marked(dialog))
press(dialog.side.buttons["basic"])
check("basic: three cards, no templates", dialog.basic.isVisible()
      and not dialog.lists[0].isVisible()
      and [c.kind for c in dialog.basic.cards] == [
          fileformat.PART, fileformat.ASSEMBLY, fileformat.DRAWING])
dialog.reject()
dialog = fresh()
check("cancelled, the program's units are what they were",
      prefs.prefs().units == "mm" and dialog.units.value() == "mm",
      prefs.prefs().units)
prefs.prefs().units = "ft"
prefs.prefs().save()
dialog = fresh()
dialog.accept()
check("nor by Create, when they were not touched",
      prefs.prefs().units == "ft", prefs.prefs().units)
press(dialog.units.buttons["in"])
dialog.accept()
dialog = fresh()
check("both stay as they were left", dialog.basic.isVisible()
      and dialog.units.value() == "in")
for card, name in zip(dialog.basic.cards, (
        "Standard (in)", "Standard (in)", "ANSI (in)")):
    dialog.chosen = None
    press(card)
    dialog.accept()
    check("%s in inches" % card.kind, dialog.chosen[0] == card.kind
          and dialog.chosen[1].name == name, dialog.chosen)
    dialog.show()
press(dialog.units.buttons["mm"])
dialog.chosen = None
QTest.mouseDClick(dialog.basic.cards[2], QtCore.Qt.LeftButton)
settle(60)
check("a double click makes it at once", not dialog.isVisible()
      and dialog.chosen and dialog.chosen[0] == fileformat.DRAWING
      and dialog.chosen[1].name == "ISO (mm)", dialog.chosen)
dialog = fresh()
press(dialog.side.buttons["advanced"])
dialog.reject()
dialog = fresh()
check("and back", dialog.lists[0].isVisible()
      and marked(dialog) == "Standard (mm)")
dialog.reject()

print("the template a card starts from")
from inventcraft.core import drawing as dwg                              # noqa: E402
from inventcraft.core.document import Document                           # noqa: E402

dialog = fresh()
press(dialog.side.buttons["basic"])
sheet = dialog.basic.cards[2]
check("each card says which", [c.template for c in dialog.basic.cards]
      == ["Standard (mm)", "Standard (mm)", "ISO (mm)"])
asked = []
dialog.basic.choosing.disconnect()
dialog.basic.choosing.connect(asked.append)
press(sheet.foot)
check("its foot asks for the templates, and picks its card",
      asked == [sheet] and sheet.isChecked() and dialog.isVisible())
menu = dialog.template_menu(sheet)
rows = {a.text(): a for a in menu.actions() if a.text()}
check("its arrow offers the others, and to load one",
      rows["ISO (mm)"].isChecked() and not rows["ISO A4"].isChecked()
      and "Load Template..." in rows, list(rows))
rows["ISO A4"].trigger()
check("another chosen shows there", sheet.template == "ISO A4")
press(dialog.units.buttons["in"])
check("inches keep their own", sheet.template == "ANSI (in)",
      sheet.template)
press(dialog.units.buttons["mm"])
dialog.reject()

# somebody's sheet, with a view of a part on it, from another folder
ELSE = os.path.join(WORK, "Escola")
os.makedirs(ELSE)
own = dwg.DrawingDocument()
own.add_sheet("A2").name = "Folha da escola"
own.add_view(own.active(), dwg.View(
    kind=dwg.BASE, x=100.0, y=100.0, ref=fileformat.ComponentRef(
        path="Tampa.icpart", name="Tampa.icpart", label="Tampa")))
SCHOOL = own.save(os.path.join(ELSE, "Escola A2.icdraw"))
dialog = fresh()
harness.opening(SCHOOL)
dialog._load_template(fileformat.DRAWING)
kept = os.path.join(templates.shared_folder(), "Escola A2.icdraw")
check("loaded: in the Templates folder, and the one used",
      os.path.isfile(kept)
      and dialog.basic.cards[2].template == "Escola A2"
      and "Escola A2" in [dialog.lists[2].item(i).text()
                          for i in range(dialog.lists[2].count())])
check("without the view that was on it",
      not dwg.DrawingDocument.load(kept).active().views
      and len(dwg.DrawingDocument.load(SCHOOL).active().views) == 1)
press(dialog.basic.cards[2])
dialog.accept()
check("Create starts from it", dialog.chosen[1].path == kept, dialog.chosen)
again = templates.bring_in(SCHOOL, fileformat.DRAWING)
check("loaded twice, the first is not written over",
      again.name == "Escola A2 (2)" and os.path.isfile(kept))
check("one of the folder itself is not copied", templates.bring_in(
    kept, fileformat.DRAWING).name == "Escola A2")
prefs.reset()
win.new_drawing()
settle(300)
check("a new drawing from anywhere in the program is on it",
      win.drawing.active().name == "Folha da escola",
      win.drawing.active().name)
part = Document().save(os.path.join(ELSE, "Peca.icpart"))
dialog = fresh()
told = []
real = QtWidgets.QMessageBox.warning
QtWidgets.QMessageBox.warning = staticmethod(lambda *a: told.append(a[2]))
harness.opening(part)
dialog._load_template(fileformat.DRAWING)
QtWidgets.QMessageBox.warning = real
check("a file of another kind is refused", len(told) == 1
      and dialog.basic.cards[2].template == "Escola A2", told)
os.remove(kept)
dialog._fill_lists()
dialog._show_defaults()
check("its file gone: the standard one again",
      dialog.basic.cards[2].template == "ISO (mm)")
press(dialog.side.buttons["advanced"])
dialog.reject()

print("from the inch template")
inch = next(t for t in templates.of_type(fileformat.PART)
            if t.name == "Standard (in)")
win.new_document(template=inch)
settle(300)
check("the part is in inches", win.document.units == "in",
      win.document.units)
check("not tied to the template", not win.document.path)

print("a drawing from ANSI")
ansi = next(t for t in templates.available() if t.name == "ANSI (in)")
win.new_drawing(template=ansi)
settle(300)
sheet = win.drawing.active()
check("on the template's sheet, nothing asked",
      sheet.size == "Tabloid" and win.drawing.standard == "ANSI",
      (sheet.size, win.drawing.standard))

print("Document Settings")
win.new_document(prompt=False)
settle(300)
settings = docsettings_ui.DocumentSettingsDialog(win, win.document)
settings.style.setCurrentIndex(settings.style.findData("shaded"))
settings.ortho.setCurrentIndex(1)
settings.apply()
settle(100)
check("the look changes", (win.viewport.display_mode,
                           win.viewport.is_orthographic())
      == ("shaded", False))
check("and is kept with the part", win.document.view.style == "shaded"
      and win.document.view.orthographic is False)
written = templates.save_copy_as_template(win.document, "Shaded part")
check("Save As Template writes it to the Templates folder",
      os.path.dirname(written) == templates.shared_folder())
check("and New offers it", "Shaded part" in [
    t.name for t in templates.of_type(fileformat.PART)])
check("the part itself stays unsaved", not win.document.path)
settings.reject()

for entry in list(win.session.documents):
    entry.document.modified = False
win.close()
print()
print("FAILED: %s" % FAILS if FAILS else "ALL PASSED")
sys.exit(1 if FAILS else 0)
