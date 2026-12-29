"""Derive: which solids of a part with several come in.

Measured in Inventor 2027: those on show are marked to start with, each
comes in by its own name, renaming one or losing another does not mix them
up, and one made in the part later stays out until it is marked.
"""
import os
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402

from PySide6 import QtCore, QtWidgets  # noqa: E402

from inventcraft.core import derive, kernel  # noqa: E402
from inventcraft.core.assembly import AssemblyDocument  # noqa: E402
from inventcraft.core.derive import DeriveFeature  # noqa: E402
from inventcraft.core.document import Document  # noqa: E402
from inventcraft.core.features import PrimitiveFeature  # noqa: E402
from inventcraft.ui.main_window import MainWindow  # noqa: E402

FAILS = []
WORK = tempfile.mkdtemp(prefix="ic_derive_solids_")
app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if extra != "" and not cond else ""))
    if not cond:
        FAILS.append(name)


def pump(ms=120):
    end = time.monotonic() + ms / 1000.0
    while time.monotonic() < end:
        app.processEvents(QtCore.QEventLoop.AllEvents, 20)


def add_box(doc, height, operation="new"):
    """A 10 by 10 box this high, by itself."""
    made = PrimitiveFeature()
    made.kind = "box"
    made.a, made.b, made.c = "10", "10", str(height)
    made.operation = operation
    doc.add_feature(made)
    doc.rebuild()
    return made


def saved(doc, path=""):
    time.sleep(0.02)
    return doc.save(path or doc.path)


def heights(doc):
    """{what each solid is called: its height}"""
    out = {}
    for b in doc.bodies:
        box = kernel.bounding_box(b.shape)
        out[doc.solid_label(b.name)] = round(box[5] - box[2])
    return out


print("the part, and what is told of its solids")
cup = Document()
one, two, three, four = [add_box(cup, h) for h in (10, 20, 30, 40)]
names = [b.name for b in cup.bodies]
check("four solids", len(names) == 4, names)
cup.rename_solid(names[0], "Copo")
cup.set_body_visible(names[3], False)
CUP = saved(cup, os.path.join(WORK, "cup.icpart"))
found = derive.source_solids(CUP)
check("by the names on screen, each by the feature that made it",
      [(s.label, s.made, s.visible) for s in found]
      == [("Copo", one.id, True), (names[1], two.id, True),
          (names[2], three.id, True), (names[3], four.id, False)],
      [(s.label, s.made, s.visible) for s in found])

print("from a file, in the window")
win = MainWindow()
win.show()
win.new_part() if hasattr(win, "new_part") else win.new_document()
pump()
win.derive_part(CUP)
pump()
dialog = win._active_dialog
rows = [dialog.chosen.item(i) for i in range(dialog.chosen.count())]
check("the four are listed, the hidden one not ticked",
      dialog.chosen.isVisibleTo(dialog)
      and [r.checkState() == QtCore.Qt.Checked for r in rows]
      == [True, True, True, False], len(rows))
check("it asks for the first pick",
      dialog.status.text().startswith("Click a face"), dialog.status.text())
dialog.scale.set_text("0")
dialog.preview()
pump()
check("a scale that cannot be: it says so, not what to click",
      "scale must be more than zero" in dialog.status.text()
      and not dialog.ok_button.isEnabled(), dialog.status.text())
dialog.scale.set_text("1")
dialog.preview()
pump()
check("put right, it asks for the pick again",
      dialog.status.text().startswith("Click a face"), dialog.status.text())
rows[1].setCheckState(QtCore.Qt.Unchecked)
pump()
dialog.commit()
pump()
doc = win.document
f = doc.features[-1]
check("two came in, the first by the name it has there",
      not f.error and sorted(heights(doc).values()) == [10, 30]
      and heights(doc).get("Copo") == 10, (f.error, heights(doc)))
third = next(e["as"] for e in f.only if e["made"] == three.id)
first = next(e["as"] for e in f.only if e["made"] == one.id)

win.edit_feature(f.id)
pump()
dialog = win._active_dialog
rows = [dialog.chosen.item(i) for i in range(dialog.chosen.count())]
check("opened again, ticked as it was left",
      [r.checkState() == QtCore.Qt.Checked for r in rows]
      == [True, False, True, False])
rows[0].setCheckState(QtCore.Qt.Unchecked)
pump()
check("one out: the other keeps the name it has here",
      [b.name for b in doc.bodies] == [third] or [
          e["as"] for e in f.only] == [third],
      ([b.name for b in doc.bodies], f.only))
rows[2].setCheckState(QtCore.Qt.Unchecked)
pump()
check("the last one cannot be left out",
      rows[2].checkState() == QtCore.Qt.Checked and len(f.only) == 1
      and "At least one" in dialog.status.text(), dialog.status.text())
rows[0].setCheckState(QtCore.Qt.Checked)
pump()
check("back again, by the name it had", sorted(e["as"] for e in f.only)
      == sorted([first, third]), f.only)
rows[3].setCheckState(QtCore.Qt.Checked)
pump()
dialog.cancel()
pump()
f = win.document.features[-1]
win.document.rebuild()
check("cancelled: as before", len(f.only) == 2
      and sorted(heights(win.document).values()) == [10, 30],
      (f.only, heights(win.document)))

print("the part changes")
doc = Document()
f = DeriveFeature(name="cup", source=CUP, source_name="cup")
f.only = [s.entry() for s in derive.source_solids(CUP)
          if s.made in (one.id, three.id)]
doc.add_feature(f)
doc.rebuild()
MINE = saved(doc, os.path.join(WORK, "mine.icpart"))
own = {e["made"]: e["as"] for e in f.only}


def again():
    doc.rebuild()
    return heights(doc)


cup.rename_solid(names[0], "Caneca")
saved(cup)
check("renamed there, it is still that one", again()
      == {"Caneca": 10, own[three.id]: 30}, heights(doc))
add_box(cup, 50)
saved(cup)
check("a new one stays out", sorted(again().values()) == [10, 30])
cup.set_body_visible(names[2], False)
saved(cup)
check("one hidden there later stays in", sorted(again().values()) == [10, 30])
cup.remove_feature(two.id)
cup.rebuild()
saved(cup)
check("the one before it gone and the names there moved up: the same two",
      sorted(again().values()) == [10, 30]
      and {e["made"]: e["as"] for e in f.only} == own,
      (heights(doc), f.only))
three.c = "35"
cup.rebuild()
saved(cup)
check("one of them changed: it follows", sorted(again().values())
      == [10, 35], heights(doc))
cup.remove_feature(one.id)
cup.rebuild()
saved(cup)
check("one of them gone: the other alone", not f.error
      and list(again().values()) == [35]
      and [b.name for b in doc.bodies] == [own[three.id]],
      (f.error, heights(doc), [b.name for b in doc.bodies]))
back = Document.load(saved(doc))
check("the file keeps the choice",
      [e["made"] for e in back.features[0].only] == [one.id, three.id]
      and list(heights(back).values()) == [35], back.features[0].only)
cup.remove_feature(three.id)
cup.rebuild()
saved(cup)
doc.rebuild()
check("none of them left: it says so", "none of the solids chosen" in
      (f.error or ""), f.error)

print("a part of one solid, and a file from before")
lone = Document()
drawn = add_box(lone, 10)
LONE = saved(lone, os.path.join(WORK, "lone.icpart"))
doc = Document()
f = DeriveFeature(name="lone", source=LONE, source_name="lone",
                  only=derive.starting(derive.source_solids(LONE)))
doc.add_feature(f)
doc.rebuild()
lone.remove_feature(drawn.id)
add_box(lone, 15)
saved(lone)
check("its solid drawn all over again: that one", again()
      and list(heights(doc).values()) == [15], (f.error, heights(doc)))
add_box(lone, 25)
saved(lone)
old = Document()
g = DeriveFeature(name="lone", source=LONE, source_name="lone")
old.add_feature(g)
old.rebuild()
check("no choice kept: every solid, as it always was",
      sorted(heights(old).values()) == [15, 25]
      and "only" not in g.to_dict(), heights(old))

print("held by a face, and the solids before it left out")
from inventcraft.core import placing  # noqa: E402

doc = Document()
add_box(doc, 5)
f = DeriveFeature(name="lone", source=LONE, source_name="lone", placed=True,
                  only=[s.entry() for s in derive.source_solids(LONE)])
doc.add_feature(f)
doc.rebuild()


def top(shape, height):
    return next(x for x in kernel.faces(shape) if all(
        abs(kernel.bounding_box(x)[i] - height) < 1e-3 for i in (2, 5)))


c = placing.new_constraint(f)
c.a = placing.picked_end(placing.INSERTED, f._body[1], top(f._body[1], 25))
c.b = placing.picked_end(placing.HERE, doc.bodies[0].shape,
                         top(doc.bodies[0].shape, 5))
c.kind = "flush"
doc.rebuild()
tops = [round(kernel.bounding_box(b.shape)[5], 3) for b in doc.bodies[1:]]
check("the tall one's top is level with the block's", not f.error
      and tops == [-5, 5], (f.error, tops))
f.only = [e for e in f.only if e["made"] == derive.source_solids(LONE)[1].made]
f._read_at = None
doc.rebuild()
tops = [round(kernel.bounding_box(b.shape)[5], 3) for b in doc.bodies[1:]]
check("alone, it is held by the same face", not f.error and tops == [5],
      (f.error, tops))

print("beside it in the assembly, not saved yet")
pair = Document()
low, high = add_box(pair, 10), add_box(pair, 20)
PAIR = saved(pair, os.path.join(WORK, "pair.icpart"))
block = Document()
made = add_box(block, 5)
made.a, made.b = "50", "50"
block.rebuild()
BLOCK = saved(block, os.path.join(WORK, "block.icpart"))
asm = AssemblyDocument()
asm.path = os.path.join(WORK, "job.icasm")
b_o, p_o = asm.place(BLOCK), asm.place(PAIR)
p_o.placement.position = [100.0, 0.0, 0.0]
asm.rebuild()
JOB = asm.save(asm.path)
win.document.modified = False
win.open_path(JOB)
pump()
asm = win.assembly
b_o, p_o = asm.occurrences
win.edit_in_place(b_o.id)
pump()
win.derive_part()
pump()
dialog = win._active_dialog
check("picked beside it", dialog._take_occurrence(p_o.id)
      and dialog.chosen.count() == 2)
dialog.operation.set_value("new")
dialog.chosen.item(0).setCheckState(QtCore.Qt.Unchecked)
pump()
dialog.commit()
pump()
held = win.document
f = held.features[-1]
check("the high one alone, where it stands", not f.error
      and [e["made"] for e in f.only] == [high.id]
      and len(held.bodies) == 2 and round(kernel.bounding_box(
          held.bodies[1].shape)[5]) == 20, (f.error, heights(held)))
win.finish_in_place()
pump()
win.edit_in_place(p_o.id)
pump()
next(x for x in win.document.features if x.id == high.id).c = "22"
win.document.modified = True
win.rebuild()
pump()
win.finish_in_place()
pump()
check("changed there and not saved: it follows, still alone",
      round(kernel.bounding_box(held.bodies[1].shape)[5]) == 22
      and len(held.bodies) == 2, heights(held))
win.edit_in_place(b_o.id)
pump()
win.edit_feature(f.id)
pump()
dialog = win._active_dialog
dialog.chosen.item(0).setCheckState(QtCore.Qt.Checked)
pump()
dialog.commit()
pump()
f = win.document.features[-1]
check("ticked later: both, the other as it is now",
      sorted(heights(win.document).values()) == [5, 10, 22],
      heights(win.document))

print()
print("FAILED: %s" % FAILS if FAILS else "ALL PASSED")
sys.stdout.flush()
os._exit(1 if FAILS else 0)
