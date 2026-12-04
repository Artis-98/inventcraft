"""Place from Library, beside Place, as Inventor's Content Center (#84).

The Assemble tab's Place is a split button: Place Component and Place from
Library.  The library window lays out its shelves and hands over to Place
Component for a file already on disk.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402,F401

os.environ.setdefault("INVENTCRAFT_SETTINGS_ORG", "IITEG-tests")

from PySide6 import QtCore, QtWidgets  # noqa: E402

from inventcraft.ui.library_dialog import LibraryDialog  # noqa: E402
from inventcraft.ui.main_window import MainWindow  # noqa: E402
from inventcraft.ui.theme import stylesheet  # noqa: E402

FAILS = []

app = QtWidgets.QApplication(sys.argv)
app.setStyle("Fusion")
app.setStyleSheet(stylesheet())
win = MainWindow()
win.resize(1200, 800)
win.show()
app.processEvents()


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if extra and not cond else ""))
    if not cond:
        FAILS.append(name)


print("the Place button")
button = win.place_button
check("has its variants", button.keys == ["place", "origin", "library"],
      button.keys)
check("is a plain button, not a tool that stays down",
      not button.isCheckable())
check("reads Place Component", "Place" in button.text(), button.text())

print("choosing each")
calls = []
win.assembly_ui.place_component = lambda: calls.append("file")


seen = []
click = {"file": False}


def fake_exec(dialog, *args, **kwargs):
    """The harness rejects every modal; this one is looked at first."""
    seen.append(dialog)
    if click["file"]:
        dialog.from_file.click()
        return QtWidgets.QDialog.Accepted
    return QtWidgets.QDialog.Rejected


LibraryDialog.exec = fake_exec

win._place_chosen("place")
check("Place opens Place Component", calls == ["file"], calls)

calls.clear()
win._place_chosen("library")
check("the library window opened", len(seen) == 1)
check("closing it places nothing", calls == [], calls)

click["file"] = True
win._place_chosen("library")
check("Place Component from inside it hands over", calls == ["file"], calls)

print("the library, browsed like folders")
from inventcraft.core import frames, kernel                          # noqa: E402
from inventcraft.core import standard_parts as sp                     # noqa: E402
from inventcraft.ui.library_dialog import (ROLE_FAMILY, ROLE_FILE,    # noqa: E402
                                     ROLE_PATH, StandardPartDialog)
dialog = LibraryDialog()


def shown():
    """What the right hand side shows: (name, folder path or family)."""
    out = []
    for i in range(dialog.view.count()):
        entry = dialog.view.item(i)
        out.append((entry.text(), entry.data(ROLE_PATH)
                    or entry.data(ROLE_FAMILY) or entry.data(ROLE_FILE)))
    return out


def entry_for(key):
    for i in range(dialog.view.count()):
        entry = dialog.view.item(i)
        if key in (entry.data(ROLE_PATH), entry.data(ROLE_FAMILY),
                   entry.data(ROLE_FILE)):
            return entry
    return None


tops = [name for name, _ in shown()]
check("it opens on the top folders: profiles, piping, cables, fasteners "
      "and those to come",
      tops[:4] == ["Structural Shapes", "Piping", "Cables", "Fasteners"]
      and "Online libraries" in tops and "Bearings" in tops, tops)
check("nothing to place until a part is picked",
      not dialog.place.isEnabled())
check("Back and Up have nowhere to go yet",
      not dialog.back.isEnabled() and not dialog.up.isEnabled())

dialog._double_clicked(entry_for("Structural Shapes"))
categories = sorted({f.category or "Custom" for f in frames.families()
                     if f.kind not in ("pipe", "cable")})
check("a double-click goes into a folder: the Frame Generator's categories",
      sorted(name for name, _ in shown()) == categories, shown())
check("and says where it is", "Structural Shapes" in dialog.where.text())
check("the folder tree follows",
      dialog.tree.currentItem().text(0) == "Structural Shapes")
square = frames.family("din-en-10219-2-square")
dialog._double_clicked(entry_for("Structural Shapes/" + square.category))
check("deeper: every family in that category, no more",
      [key for _, key in shown()] == [f.id for f in frames.families()
                                       if f.category == square.category],
      shown())
check("Place is still off with nothing picked", not dialog.place.isEnabled())
dialog.view.setCurrentItem(entry_for(square.id))
check("picking a family lights up Place", dialog.place.isEnabled())
check("and says what it is", "sizes" in dialog.about.text())
dialog.go_up()
check("Up goes back out to the categories",
      sorted(name for name, _ in shown()) == categories)
dialog.go_back()
check("Back goes to where it was", any(key == square.id
                                       for _, key in shown()), shown())

dialog.open_folder("Fasteners/Bolts/Socket Head")
check("the tree's folders open the same way",
      {"iso-4762", "din-7984"} <= {key for _, key in shown()}, shown())
check("and hold only what goes there",
      all(sp.family(key).category == "Fasteners/Bolts/Socket Head"
          for _, key in shown()), shown())
dialog.open_folder("Fasteners")
check("fasteners hold bolts, nuts and washers", {"Bolts", "Nuts",
                                                 "Washers"}
      <= {name for name, _ in shown()}, shown())
dialog.open_folder("Online libraries/GrabCAD and others")
check("a folder still empty says what is coming",
      "GrabCAD" in dialog.about.text() and dialog.view.count() == 0)

opened = []
StandardPartDialog.exec = lambda self: (opened.append(self.family.id),
                                        QtWidgets.QDialog.Rejected)[1]
dialog.open_folder("Fasteners/Washers")
dialog._double_clicked(entry_for("iso-7089"))
check("a double-click on a family opens its size window",
      opened == ["iso-7089"], opened)
del StandardPartDialog.exec

print("the size window")
angle = sp.family(frames.families()[0].id)
sizer = StandardPartDialog(None, angle, angle.sizes()[2], 750)
check("lists every size", sizer.table.rowCount() == len(angle.rows))
check("starts on the size given", sizer.size() == angle.sizes()[2])
check("and the length", sizer.length.currentText() == "750")
sizer.table.selectRow(4)
sizer.length.setEditText("1234")
sizer._ok()
check("hands back what was picked", sizer.chosen == {
    "family": angle.id, "size": angle.sizes()[4], "length": 1234.0},
    sizer.chosen)
washer = StandardPartDialog(None, sp.family("iso-7089"), "M8")
check("a washer has no length to ask", washer.length is None)

print("placed in an assembly")
import tempfile                                                 # noqa: E402
WORK = tempfile.mkdtemp(prefix="ic_library_")
del win.assembly_ui.place_component
win.new_assembly(prompt=False)
app.processEvents()
win.assembly.path = os.path.join(WORK, "Stand.icasm")
win.save_document()
app.processEvents()
doc = win.assembly
bolt = win.assembly_ui.place_standard(sp.spec("iso-4017", "M8", 30))
app.processEvents()
path = doc.component_path(bolt) if bolt else ""
check("a bolt is placed", bolt is not None and len(doc.occurrences) == 1)
check("its part is written in a Library folder beside the assembly",
      os.path.dirname(path) == os.path.join(WORK, "Library")
      and os.path.basename(path).startswith("ISO 4017 M8 x 30"), path)
box = kernel.bounding_box(bolt.shape)
check("30 long under a 5.3 head, 13 across flats",
      abs(box[2] + 30) < 0.01 and abs(box[5] - 5.3) < 0.01
      and abs((box[4] - box[1]) - 13) < 0.01, box)
beam = win.assembly_ui.place_standard(
    sp.spec(angle.id, angle.sizes()[0], 600))
app.processEvents()
check("a profile is placed the same way, 600 long", beam is not None and
      abs(kernel.bounding_box(beam.shape)[5]
          - kernel.bounding_box(beam.shape)[2] - 600) < 0.01)
again = win.assembly_ui.place_standard(sp.spec("iso-4017", "M8", 30))
app.processEvents()
check("the same size again uses the same file",
      doc.component_path(again) == path)

print("Change Size")
check("the component menu offers it",
      sp.spec_of(doc.component_path(bolt)) is not None)
menu = QtWidgets.QMenu()
win.viewport.selected_components = lambda: [bolt.id]
win.assembly_ui.context_menu(menu)
del win.viewport.selected_components
labels = [a.text() for a in menu.actions()]
check("and so does a right-click on it in the view",
      "Change Size..." in labels, labels)
check("which offers Place from Library too",
      "Place from Library..." in labels, labels)
win.assembly_ui.change_size(bolt.id, sp.spec("iso-4017", "M10", 40))
app.processEvents()
moved = doc.component_path(bolt)
check("the bolt is an M10 x 40 now", os.path.basename(moved)
      .startswith("ISO 4017 M10 x 40"), moved)
box = kernel.bounding_box(bolt.shape)
check("and is that size", abs(box[2] + 40) < 0.01
      and abs((box[4] - box[1]) - 16) < 0.01, box)
check("the other one is still M8", doc.component_path(again) == path)
win.undo()
app.processEvents()
back = win.assembly.occurrence(bolt.id)
check("undo gives the M8 back", back is not None and win.assembly
      .component_path(back) == path)

print("your own folders")
from inventcraft.core import fileio, prefs                            # noqa: E402
from inventcraft.core.document import Document                        # noqa: E402
from inventcraft.core.features import PrimitiveFeature                # noqa: E402
OWN = tempfile.mkdtemp(prefix="ic_own_library_")
os.makedirs(os.path.join(OWN, "M8"))
fileio.write_step(kernel.cylinder(4.0, 35.0),
                  os.path.join(OWN, "M8", "bolt M8x35.step"))
plain = Document()
block = PrimitiveFeature()
block.kind, block.a, block.b, block.c = "box", "20", "10", "5"
plain.add_feature(block)
plain.rebuild()
plain.save(os.path.join(OWN, "bracket.icpart"))
with open(os.path.join(OWN, "notes.txt"), "w") as handle:
    handle.write("not a part")

dialog = LibraryDialog()
check("My Folders is there before any is added",
      entry_for("My Folders") is not None)
dialog.add_own_folder(OWN)
name = os.path.basename(OWN)
check("Add Folder keeps it for next time",
      OWN in prefs.prefs().library_folders, prefs.prefs().library_folders)
check("and opens it", dialog.current.path == "My Folders/" + name,
      dialog.current.path)
check("its folders and its parts show, nothing else",
      sorted(n for n, _ in shown()) == ["M8", "bracket.icpart"], shown())
check("Remove Folder is offered in it", not dialog.remove_folder.isHidden())
dialog._double_clicked(entry_for("My Folders/%s/M8" % name))
step = os.path.join(OWN, "M8", "bolt M8x35.step")
check("a folder inside opens like any other",
      [key for _, key in shown()] == [step], shown())
dialog.view.setCurrentItem(entry_for(step))
check("a STEP file picked lights up Place", dialog.place.isEnabled())
dialog._place_picked()
check("Place hands the file over", dialog.chosen_file == step,
      dialog.chosen_file)
again = LibraryDialog()
check("a new window has it too", "My Folders/" + name in
      [again.folder_at("My Folders/" + name).path])

print("a STEP file placed")
bolt_step = win.assembly_ui.place_library_file(step)
app.processEvents()
part = doc.component_path(bolt_step) if bolt_step else ""
check("it goes in as a part kept in the Library folder",
      bolt_step is not None and os.path.dirname(part)
      == os.path.join(WORK, "Library") and part.endswith(".icpart"), part)
box = kernel.bounding_box(bolt_step.shape)
check("holding the STEP file's body", abs((box[5] - box[2]) - 35) < 0.01,
      box)
second = win.assembly_ui.place_library_file(step)
app.processEvents()
check("placed again, the same part is used",
      doc.component_path(second) == part)
bracket = win.assembly_ui.place_library_file(
    os.path.join(OWN, "bracket.icpart"))
app.processEvents()
check("a part from the folder is placed as it is",
      doc.component_path(bracket) == os.path.join(OWN, "bracket.icpart"))

again.remove_own_folder(name)
check("Remove Folder forgets it", OWN not in prefs.prefs().library_folders
      and os.path.isdir(OWN))

print()
if FAILS:
    print("%d FAILED" % len(FAILS))
    sys.exit(1)
print("all passed")
