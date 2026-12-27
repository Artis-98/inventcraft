"""Derive: another part's body brought into this one, following it.

A mould's block with the moulded part inside it.  The block is edited in
place, the part is picked where it stands, and cut out of the block two
percent bigger.  The cavity follows the part when it moves and when it
changes, stays when the block is opened on its own, and stays for good
once the link is broken.
"""
import os
import shutil
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402,F401

from PySide6 import QtWidgets  # noqa: E402

from inventcraft.core import kernel, packandgo  # noqa: E402
from inventcraft.core.assembly import AssemblyDocument  # noqa: E402
from inventcraft.core.derive import DeriveFeature  # noqa: E402
from inventcraft.core.document import Document  # noqa: E402
from inventcraft.core.features import PrimitiveFeature  # noqa: E402
from inventcraft.ui.main_window import MainWindow  # noqa: E402

FAILS = []
WORK = tempfile.mkdtemp(prefix="ic_derive_")


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if extra != "" and not cond else ""))
    if not cond:
        FAILS.append(name)


def near(a, b, tol=0.01):
    return abs(a - b) < tol


def volume(doc):
    return kernel.volume(doc.shape)


def box(name, a, b, c):
    doc = Document()
    made = PrimitiveFeature()
    made.kind = "box"
    made.a, made.b, made.c = str(a), str(b), str(c)
    doc.add_feature(made)
    doc.rebuild()
    return doc.save(os.path.join(WORK, name + ".icpart"))


def resized(path, a):
    """The part's file saved again, ``a`` long."""
    doc = Document.load(path)
    doc.features[0].a = str(a)
    doc.rebuild()
    time.sleep(0.02)
    doc.save(path)


part_file = box("cup", 20, 10, 10)
block_file = box("block", 100, 60, 40)
BLOCK = 100 * 60 * 40.0

print("from a file, no assembly")
doc = Document.load(block_file)
f = DeriveFeature(name="cup", source="cup.icpart", source_name="cup",
                  operation="cut")
f.transform[3], f.transform[7], f.transform[11] = 30, 20, 10
doc.add_feature(f)
doc.rebuild()
check("cut out of the block", not f.error
      and near(volume(doc), BLOCK - 2000), (f.error, volume(doc)))
f.scale = "1.02"
doc.rebuild()
check("bigger by its scale", near(volume(doc), BLOCK - 2000 * 1.02 ** 3),
      volume(doc))
box_now = kernel.bounding_box(f._made[1])
check("about the part's own origin", near(box_now[0], 30)
      and near(box_now[3], 50.4), box_now)
f.about = "centre"
doc.rebuild()
box_now = kernel.bounding_box(f._made[1])
check("or about its centre of mass", near(box_now[0], 29.8)
      and near(box_now[3], 50.2), box_now)
doc.params.add("shrink", "0.05")
f.scale = "1 + shrink"
doc.rebuild()
check("a parameter for the scale", not f.error
      and near(volume(doc), BLOCK - 2000 * 1.05 ** 3), (f.error, volume(doc)))
f.scale = "0"
doc.rebuild()
check("a scale of nothing is refused", bool(f.error), f.error)
f.scale, f.about = "1", "origin"
doc.rebuild()
alone = os.path.join(WORK, "alone.icpart")
doc.save(alone)
check("the part is among the files it needs",
      any(p.endswith("cup.icpart") for p in packandgo.references(alone)),
      packandgo.references(alone))

resized(part_file, 24)
doc.rebuild()
check("the part saved again, the cavity follows",
      near(volume(doc), BLOCK - 2400), volume(doc))
f.held = True
resized(part_file, 26)
doc.rebuild()
check("the link suppressed, it stays", near(volume(doc), BLOCK - 2400),
      volume(doc))
f.held = False
doc.rebuild()
check("back on, it follows again", near(volume(doc), BLOCK - 2600),
      volume(doc))
doc.save(alone)

apart = os.path.join(WORK, "elsewhere")
os.makedirs(apart)
moved = os.path.join(apart, "alone.icpart")
shutil.copy(alone, moved)
other = Document.load(moved)
check("sent on its own, it opens with the body it had",
      not other.features[1].error and near(volume(other), BLOCK - 2600),
      (other.features[1].error, volume(other)))
other.features[1].let_go()
other.rebuild()
kept = other.save(os.path.join(apart, "broken.icpart"))
again = Document.load(kept)
check("the link broken, the body is still in the file",
      near(volume(again), BLOCK - 2600)
      and not packandgo.references(kept), volume(again))

own = Document.load(part_file)
back = DeriveFeature(name="block", source="alone.icpart",
                     source_name="alone")
own.add_feature(back)
own.rebuild()
check("a part made from this one is refused", bool(back.error), back.error)

resized(part_file, 20)

print("in the assembly, the block edited in place")
asm = AssemblyDocument()
cup_o = asm.place(part_file)
block_o = asm.place(block_file)
block_o.grounded, cup_o.grounded = True, False
cup_o.placement.position = [30.0, 20.0, 10.0]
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
cup_o, block_o = doc.occurrences
win.edit_in_place(block_o.id)
pump()
win.new_feature(DeriveFeature)
pump()
dialog = win._active_dialog
labels = [dialog.part.itemText(i) for i in range(dialog.part.count())]
check("the part beside it is offered", cup_o.label in labels, labels)
check("and the block itself is not", block_o.label not in labels, labels)
check("one from the assembly has no constraints to set",
      dialog.held.isHidden() and dialog.dx.isHidden()
      and not dialog.pick.isHidden())
check("nothing chosen yet, nothing to create",
      not dialog.ok_button.isEnabled())
where = dialog.part.findData(cup_o.id)
dialog.part.setCurrentIndex(where)
dialog._chosen(where)
pump()
check("a solid of its own to begin with",
      dialog.operation.value() == "new"
      and len(win.document.bodies) == 2, dialog.operation.value())
dialog.operation.set_value("cut")
dialog.scale.set_text("1.02")
dialog.preview()
pump()
made = dialog.feature
part = win.document
check("cut where it stands, bigger", not made.error
      and near(volume(part), BLOCK - 2000 * 1.02 ** 3),
      (made.error, volume(part)))
box_now = kernel.bounding_box(made._made[1])
check("in the block's own frame", near(box_now[0], 30)
      and near(box_now[1], 20) and near(box_now[2], 10), box_now)
dialog.commit()
pump()
check("one link kept by the assembly",
      [(k.kind, k.feature, k.source) for k in doc.adaptive]
      == [("derive", made.id, cup_o.id)],
      [(k.kind, k.feature, k.source) for k in doc.adaptive])
item = win.browser._feature_items.get(made.id) \
    if hasattr(win.browser, "_feature_items") else None
menu = win._in_place_feature_menu(made.id) if item is None \
    else win.browser.menu_for(item)
texts = [a.text() for a in menu.actions()] if menu is not None else []
check("the tree offers to suppress and to break the link",
      "Break Link with Base Component" in texts
      and "Suppress Link with Base Component" in texts, texts)
win.finish_in_place()
pump()

print("the part moves, and is edited in place")
cup_o.placement.position = [50.0, 20.0, 10.0]
win.assembly_ui.rebuild()
pump()
held = win._in_place_document(block_file)
made = held.feature(made.id)
box_now = kernel.bounding_box(made._made[1])
check("the cavity moves with it", near(box_now[0], 50), box_now)
win.edit_in_place(cup_o.id)
pump()
win.document.features[0].c = "15"
win.document.modified = True
win.rebuild()
pump()
win.finish_in_place()
pump()
check("not saved yet, and the cavity is as deep as the part",
      near(volume(held), BLOCK - 3000 * 1.02 ** 3), volume(held))
key = made.key
win.assembly_ui.rebuild()
pump()
check("nothing changed, nothing done again", made.key == key)

print("the link broken")
win.edit_in_place(block_o.id)
pump()
QtWidgets.QMessageBox.question = staticmethod(
    lambda *a, **k: QtWidgets.QMessageBox.Yes)
win.derive_action("break", made.id)
pump()
win.finish_in_place()
pump()
cup_o.placement.position = [10.0, 20.0, 10.0]
win.assembly_ui.rebuild()
pump()
made = held.feature(made.id)
box_now = kernel.bounding_box(made._made[1])
check("the part moves and the cavity stays", near(box_now[0], 50), box_now)
check("and the assembly keeps no link", not doc.adaptive, doc.adaptive)

print()
print("FAILED: %s" % FAILS if FAILS else "ALL PASSED")
sys.exit(1 if FAILS else 0)
