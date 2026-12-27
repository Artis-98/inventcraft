"""Combine straight in the assembly: a part cut out of another where they
stand, without opening either, and the assembly's Undo taking it back."""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402,F401

from PySide6 import QtWidgets  # noqa: E402

from inventcraft.core import assembly as assembly_core, kernel  # noqa: E402
from inventcraft.core.assembly import AssemblyDocument  # noqa: E402
from inventcraft.core.document import Document  # noqa: E402
from inventcraft.core.features import PrimitiveFeature  # noqa: E402
from inventcraft.ui.main_window import MainWindow  # noqa: E402

FAILS = []
WORK = tempfile.mkdtemp(prefix="ic_combine_")


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if extra != "" and not cond else ""))
    if not cond:
        FAILS.append(name)


def near(a, b, tol=0.01):
    return abs(a - b) < tol


def box(name, a, b, c):
    doc = Document()
    made = PrimitiveFeature()
    made.kind = "box"
    made.a, made.b, made.c = str(a), str(b), str(c)
    doc.add_feature(made)
    doc.rebuild()
    return doc.save(os.path.join(WORK, name + ".icpart"))


cup, block = box("cup", 20, 10, 10), box("block", 100, 60, 40)
BLOCK = 100 * 60 * 40.0
asm = AssemblyDocument()
one, two, base = asm.place(cup), asm.place(cup), asm.place(block)
base.grounded, one.grounded, two.grounded = True, False, False
one.placement.position = [10.0, 20.0, 10.0]
two.placement.position = [60.0, 20.0, 10.0]
path = asm.save(os.path.join(WORK, "mould.icasm"))

app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
win = MainWindow()
win.resize(1300, 850)
win.show()


def pump(n=6):
    for _ in range(n):
        app.processEvents()


win.open_assembly(path)
pump()
doc = win.assembly
one, two, base = doc.occurrences
tools = win.assembly_ui.tools


def size():
    return kernel.volume(doc.occurrence(base.id).shape)


print("the window")
tools.combine()
pump()
form = win._active_dialog
ok = form.buttons.button(QtWidgets.QDialogButtonBox.Ok)
check("nothing picked, nothing to do", not ok.isEnabled())
check("the base is asked for first", form.role == "base", form.role)
form.take_component(base.id)
check("then what goes with it", form.role == "tools"
      and form.base == base.id, form.role)
form.take_component(base.id)
check("the base cannot be combined with itself", form.ids == [], form.ids)
form.take_component(one.id)
form.take_component(two.id)
check("two picked", form.ids == [one.id, two.id] and ok.isEnabled())
check("cutting to begin with", form.operation.value() == "cut")
form.scale.setText("1.02")
form.changed()
check("shown as big as it will be", near(
    kernel.volume(form.ghosts()[0]), 2000 * 1.02 ** 3))
form._ok()
pump()
CAVITY = 2000 * 1.02 ** 3
check("both cut out of the block", near(size(), BLOCK - 2 * CAVITY), size())
check("the parts themselves are as they were",
      near(kernel.volume(doc.occurrence(one.id).shape), 2000))
part = win._in_place_document(block)
check("two Derives in the block's own tree",
      [f.type_name for f in part.features]
      == ["primitive", "derive", "derive"],
      [f.type_name for f in part.features])

print("following")
one.placement.position = [15.0, 20.0, 10.0]
win.assembly_ui.rebuild()
pump()
made = part.features[1]
check("one moves, its cavity too",
      near(kernel.bounding_box(made._made[1])[0], 15),
      kernel.bounding_box(made._made[1]))

print("undo and redo")
win.undo()
pump()
check("undone, the block is whole again", near(size(), BLOCK)
      and len(part.features) == 1, (size(), len(part.features)))
win.redo()
pump()
check("redone, both cavities are back", near(size(), BLOCK - 2 * CAVITY),
      size())

print("undone, and something else done instead")
win.undo()
pump()
one, two, base = doc.occurrences
tools.combine_parts(base.id, [one.id], "cut")
win.undo()
one, two, base = doc.occurrences
tools.combine_parts(base.id, [two.id], "cut", "1.1")
win.undo()
win.redo()
pump()
check("only the last of them comes back", near(size(), BLOCK - 2000 * 1.1 ** 3)
      and len(part.features) == 2, (size(), len(part.features)))
win.undo()
one, two, base = doc.occurrences
tools.combine_parts(base.id, [one.id, two.id], "cut", "1.02")
pump()
one, two, base = doc.occurrences

print("what cannot be done")
problem = ""
try:
    tools.combine_parts(one.id, [base.id], "cut")
except ValueError as exc:
    problem = str(exc)
check("the block, made from the cup, cannot cut the cup", bool(problem))
problem = ""
try:
    tools.combine_parts(one.id, [two.id], "cut")
except ValueError as exc:
    problem = str(exc)
check("nor a part itself", "same part" in problem, problem)
links = len(doc.adaptive)
two.placement.position = [60.0, 20.0, 500.0]
problem = ""
try:
    tools.combine_parts(base.id, [two.id], "intersect")
except Exception as exc:                                    # noqa: BLE001
    problem = str(exc)
check("a result of nothing is refused, and nothing is left behind",
      bool(problem) and len(part.features) == 3
      and len(doc.adaptive) == links,
      (problem, len(part.features), len(doc.adaptive)))
two.placement.position = [60.0, 20.0, 10.0]
win.assembly_ui.rebuild()
pump()

print("saved, and opened again")
win._save_components()
doc.save(path)
again = assembly_core.open_any(path)
again.rebuild()
check("the same block", near(kernel.volume(again.occurrences[2].shape),
                             BLOCK - 2 * CAVITY),
      kernel.volume(again.occurrences[2].shape))
check("nothing to save again just for opening it",
      not any(k.error for k in again.adaptive),
      [k.error for k in again.adaptive])

print()
print("FAILED: %s" % FAILS if FAILS else "ALL PASSED")
sys.exit(1 if FAILS else 0)
