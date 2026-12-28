"""A part edited in place in an assembly is unsaved work of that assembly:
the star on its tab, saved with it, and asked about when the tab or the
program is closed.

To 0.6.7 neither said a word, and the edit was gone.
"""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ["INVENTCRAFT_NO_WORKERS"] = "1"
os.environ.setdefault("INVENTCRAFT_SETTINGS_ORG", "IITEG-tests")

import harness  # noqa: E402

from PySide6 import QtWidgets  # noqa: E402

from inventcraft.core.assembly import AssemblyDocument  # noqa: E402
from inventcraft.core.document import Document  # noqa: E402
from inventcraft.core.features import PrimitiveFeature  # noqa: E402
from inventcraft.ui import filemove_ui  # noqa: E402
from inventcraft.ui.main_window import MainWindow  # noqa: E402

BOX = QtWidgets.QMessageBox
FAILS = []
app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
win = MainWindow()
win.resize(1200, 800)
win.show()


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + ("  " + str(extra) if extra != "" and not cond else ""))
    if not cond:
        FAILS.append(name)


def assembly(folder, name, *files):
    asm = AssemblyDocument()
    asm.path = os.path.join(folder, name)
    for path in files:
        asm.place(path)
    return asm.save(asm.path)


def start(name, *files):
    """Everything shut, a folder of its own, the assemblies in it opened."""
    for entry in list(win.session.documents):
        entry.document.modified = False
        win.session.remove(entry)
    win._in_place_docs.clear()
    folder = tempfile.mkdtemp(prefix="ic_unsaved_%s_" % name)
    doc = Document()
    doc.add_feature(PrimitiveFeature(kind="box", a="40", b="30", c="10",
                                     body_name="Solid1"))
    plate = doc.save(os.path.join(folder, "Plate.icpart"))
    harness.reset()
    return folder, plate


def length(path):
    return Document.load(path, build=False).features[0].a


def edit(text="55", deep=False):
    """The first component stepped into, its length changed in the box's
    window, OK, and back up."""
    win.edit_in_place(win.assembly.occurrences[0].id)
    if deep:
        win.edit_in_place(win.assembly.occurrences[0].id)
    win.edit_feature(win.document.features[0].id)
    dialog = win._active_dialog
    dialog.feature.a = text
    dialog.store = lambda: None
    dialog.commit()
    while win.in_place:
        win.finish_in_place()


def asked():
    said = [text for _kind, _title, text in harness.shown]
    harness.shown.clear()
    return said


def star():
    return win.windowTitle().endswith("*"), any(
        e["modified"] for e in win.session.tab_entries())


print("closing the tab")
folder, plate = start("tab")
rig = assembly(folder, "Rig.icasm", plate)
win.open_path(rig)
check("opened: no star", star() == (False, False), star())
edit()
entry = win.session.active
check("a star in the title and on the tab", star() == (True, True), star())
harness.answer(question=BOX.Cancel)
check("Cancel: the tab stays", not win.close_entry(entry)
      and entry in win.session.documents)
said = asked()
check("asked once, by the part's name", len(said) == 1
      and "Plate.icpart" in said[0], said)
check("and nothing is changed by it", star() == (True, True)
      and length(plate) == "40" and win._in_place_docs)
harness.answer(question=BOX.Discard)
check("Don't save: it closes", win.close_entry(entry) and len(asked()) == 1)
win.open_path(rig)
check("the file as it was, and the assembly shows that", length(plate) == "40"
      and not win._in_place_docs and star() == (False, False))
edit()
harness.answer(question=BOX.Save)
check("Save: it closes", win.close_entry(win.session.active)
      and len(asked()) == 1)
check("and the part's own file has the change", length(plate) == "55",
      length(plate))

print("saving")
win.open_path(rig)
edit("60")
win.save_document()
check("saving the assembly saves the part", length(plate) == "60"
      and not asked())
check("and the star goes", star() == (False, False), star())
check("closed without a question", win.close_entry(win.session.active)
      and not asked())
win.open_path(rig)
edit("61")
check("Save All saves it too", win.save_all() and length(plate) == "61")

print("changed while a window was open over it")
over = QtWidgets.QDialog(win)
over.setModal(True)
over.show()
win.edit_in_place(win.assembly.occurrences[0].id)
win.document.push_undo()
win.document.features[0].a = "62"
win.rebuild()
over.close()
win.finish_in_place()
check("the star comes as soon as it is gone", star() == (True, True), star())
win.save_document()
check("and it is saved with the assembly", length(plate) == "62",
      length(plate))

print("closing the program, all tabs, and Restart Now")
edit("70")
harness.answer(question=BOX.Cancel)
check("Cancel stops it", not win._confirm_discard() and len(asked()) == 1)
check("and a restart", not win.restart_app() and len(asked()) == 1
      and not win._closing_for_update)
win.close_all()
check("and Close All", len(asked()) == 1 and len(win.session.documents) == 1)
harness.answer(question=BOX.Save)
check("Save goes on, saved", win._confirm_discard() and len(asked()) == 1
      and length(plate) == "70", length(plate))
edit("71")
harness.answer(question=BOX.Discard)
check("Don't save goes on, not saved", win._confirm_discard()
      and len(asked()) == 1 and length(plate) == "70")

print("held by two open assemblies")
folder, plate = start("two")
rig = assembly(folder, "Rig.icasm", plate)
other = assembly(folder, "Other.icasm", plate)
win.open_path(other)
win.open_path(rig)
edit()
harness.answer(question=BOX.Cancel)
check("the program asks once", not win._confirm_discard()
      and len(asked()) == 1)
harness.answer(question=BOX.Discard)
check("the first closes without a question", win.close_entry(
    win.session.by_path(rig)) and not asked())
check("the other still has the change, and the star", star()[1]
      and len(win.session.by_path(other).unsaved_parts) == 1)
harness.answer(question=BOX.Save)
check("and asks when it closes", win.close_entry(win.session.by_path(other))
      and len(asked()) == 1 and length(plate) == "55", length(plate))

print("with a tab of its own as well")
folder, plate = start("own")
win.open_path(assembly(folder, "Rig.icasm", plate))
edit()
win.open_path(plate)
check("the tab goes on with the edit", win.document.features[0].a == "55")
harness.answer(question=BOX.Discard)
check("asked about once, not twice", win._confirm_discard()
      and len(asked()) == 1)
check("closing the assembly does not ask about it", win.close_entry(
    next(e for e in win.session.documents if not e.is_part)) and not asked())

print("a material set in the assembly, the part's tab open")
folder, plate = start("material")
win.open_path(plate)
win.open_path(assembly(folder, "Rig.icasm", plate))
win.assembly_ui.browser.select_occurrences([win.assembly.occurrences[0].id])
win.set_material("Copper")
shown = [text for text in map(win.doc_tabs.tabText,
                              range(win.doc_tabs.count()))
         if text.startswith("Plate")]
check("the part's tab gets its star at once", shown == ["Plate.icpart *"],
      shown)

print("inside a sub-assembly")
folder, plate = start("deep")
sub = assembly(folder, "Sub.icasm", plate)
win.open_path(assembly(folder, "Top.icasm", sub))
edit(deep=True)
check("the star on the one on top", star() == (True, True), star())
harness.answer(question=BOX.Save)
check("asked once, and saved", win.close_entry(win.session.active)
      and len(asked()) == 1 and length(plate) == "55", length(plate))

print("its component taken out since")
folder, plate = start("gone")
win.open_path(assembly(folder, "Rig.icasm", plate))
edit()
win.assembly.remove_occurrence(win.assembly.occurrences[0].id)
win.save_document()
edit_kept = length(plate)
check("saved with the assembly all the same", edit_kept == "55", edit_kept)

print("its file renamed or moved")
folder, plate = start("move")
rig = assembly(folder, "Rig.icasm", plate)
win.open_path(rig)
edit()
os.mkdir(os.path.join(folder, "parts"))
moved = os.path.join(folder, "parts", "Lid.icpart")
check("the file moves", filemove_ui.move(win, plate, moved, [rig]))
check("with the change in it", length(moved) == "55", length(moved))
check("nothing is left at, or written to, the old place",
      not os.path.exists(plate))
check("the assembly shows it, and nothing is left to save",
      win.assembly.component_path(win.assembly.occurrences[0]) is not None
      and not win.session.active.modified and not win._in_place_docs)
edit("58")
win.save_document()
check("changed again and saved, it is the new file that has it",
      length(moved) == "58" and not os.path.exists(plate), length(moved))
edit("59")
held = next(iter(win._in_place_docs.values()))
held.save = lambda *a, **k: (_ for _ in ()).throw(OSError("in use"))
harness.shown.clear()
check("one that cannot be saved stops the move", not filemove_ui.move(
    win, moved, os.path.join(folder, "Third.icpart"), [rig]))
check("the change is still there, and the file where it was",
      held in win._in_place_docs.values() and held.modified
      and os.path.exists(moved), list(win._in_place_docs))
held.modified = False

print("while nothing happens the files are left alone")
folder, plate = start("quiet")
inner = assembly(folder, "Inner.icasm", plate)
other = assembly(folder, "Other.icasm", plate)
win.open_path(assembly(folder, "Rig.icasm", inner, other))
edit(deep=True)
win._star_watch.stop()
win._keep_star_right()
looked, real = [], os.stat
os.stat = lambda *a, **k: (looked.append(a[0]), real(*a, **k))[1]
for _ in range(5):
    win._keep_star_right()
os.stat = real
check("a part held unsaved: no file is asked for its star", not looked,
      len(looked))
check("which is on", win.windowTitle().endswith("*"))
held = next(d for d in win._in_place_docs.values() if d.modified)
held.save(held.path)
win._keep_star_right()
check("it goes when the part is saved", not win.windowTitle().endswith("*"))
held.modified = True
win._keep_star_right()
check("comes back when it is changed", win.windowTitle().endswith("*"))
held.save(held.path)
win._keep_star_right()
win.assembly.modified = True
win._keep_star_right()
check("and comes for the assembly's own", win.windowTitle().endswith("*"))
win.assembly.modified = False
win._star_watch.start(300)

print("a file that cannot be written")
folder, plate = start("locked")
win.open_path(assembly(folder, "Rig.icasm", plate))
edit()
held = next(iter(win._in_place_docs.values()))
held.save = lambda *a, **k: (_ for _ in ()).throw(OSError("in use"))
harness.answer(question=BOX.Save)
check("the tab stays, with the change", not win.close_entry(
    win.session.active) and held.modified and win.session.documents)

print("%d failures" % len(FAILS))
sys.stdout.flush()
os._exit(1 if FAILS else 0)
