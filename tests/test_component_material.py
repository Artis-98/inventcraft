"""A component's material set from an assembly while the part is open in a
tab is set there, not on a second copy."""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import harness  # noqa: E402,F401

from PySide6 import QtWidgets                                       # noqa: E402
from PySide6.QtTest import QTest                                    # noqa: E402

app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
from inventcraft.core.document import Document                      # noqa: E402
from inventcraft.core.features import PrimitiveFeature              # noqa: E402
from inventcraft.ui.main_window import MainWindow                   # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if extra != "" and not cond else ""),
          flush=True)
    if not cond:
        FAILS.append(name)


folder = tempfile.mkdtemp(prefix="ic_asmmat_")
part = Document()
part.add_feature(PrimitiveFeature(kind="box", a="20", b="20", c="20"))
part.rebuild()
path = part.save(os.path.join(folder, "Plate.icpart"))
win = MainWindow()
win.resize(1300, 850)
win.show()
win.new_assembly(prompt=False)
for _ in range(2):
    win.assembly_ui.place_library_file(path)
ui, vp = win.assembly_ui, win.viewport
one, two = win.assembly.occurrences
for o, x in ((one, 0.0), (two, 60.0)):
    o.grounded = False
    o.placement.position = (x, 0.0, 0.0)
ui.rebuild()
vp.fit_all()
QTest.qWait(400)

print("the material of a part open in a tab")
asm = win.assembly.save(os.path.join(folder, "Both.icasm")) \
    or win.assembly.path
win.open_path(path)
tab = win.session.active
part = win.document
part.add_feature(PrimitiveFeature(kind="box", a="5", b="5", c="40"))
win.rebuild()
part.modified = True
win.open_path(asm)
QTest.qWait(150)
win.local_update() if hasattr(win, "local_update") else None
win.assembly_ui.browser.select_occurrences([win.assembly.occurrences[0].id])
stamp = open(path, "rb").read()
check("the pickers are on the tab's own document",
      win._material_target() is part)
stale = win.session.is_stale(win.session.active)
win.set_material("Brass")
QTest.qWait(150)
check("the part in the tab is of it", part.material == "Brass", part.material)
check("and is to be saved", part.modified)
check("the file is not written, with work in the tab not saved",
      open(path, "rb").read() == stamp)
look = win.assembly.library.appearance(path)
check("the assembly shows it at once",
      look.colour == part.material_appearance.colour, look.colour)
check("and is behind on nothing it was not behind on",
      win.session.is_stale(win.session.active) == stale, stale)
part.save(path)
check("the tab's own save keeps it", Document.load(path).material == "Brass")

print("and of one that is not")
win.close_document(tab) if hasattr(win, "close_document") else \
    win.session.remove(tab)
win.assembly_ui.browser.select_occurrences([win.assembly.occurrences[0].id])
win.set_material("Steel, Mild")
check("goes to its file", Document.load(path).material == "Steel, Mild",
      Document.load(path).material)

print("and of one edited in place")


def in_place(size):
    win.edit_in_place(win.assembly.occurrences[0].id)
    QTest.qWait(150)
    win.document.push_undo()
    win.document.features[0].a = size
    win.document.modified = True
    win.rebuild()
    win.finish_in_place()
    QTest.qWait(150)
    win.assembly_ui.browser.select_occurrences(
        [win.assembly.occurrences[0].id])


in_place("25")
win.save_document()
win.assembly_ui.browser.select_occurrences([win.assembly.occurrences[0].id])
win.set_material("Brass")
check("with nothing left to save, goes to the file",
      Document.load(path).material == "Brass", Document.load(path).material)
in_place("30")
win.set_material("Steel, Mild")
check("with work still to save, waits for the assembly's save",
      Document.load(path).material == "Brass" and win.assembly.modified,
      (Document.load(path).material, win.assembly.modified))
win.save_document()
saved = Document.load(path)
check("and goes with it", (saved.material, saved.features[0].a)
      == ("Steel, Mild", "30"), (saved.material, saved.features[0].a))

print()
print("FAILED: %s" % FAILS if FAILS else "ALL PASSED")
sys.stdout.flush()
os._exit(1 if FAILS else 0)
