"""An assembly shows its parts as they are now, however they were edited:
in a tab, in place first and in a tab after, or saved by another window
(run hidden)."""
import os
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import harness  # noqa: E402,F401

from PySide6 import QtCore, QtWidgets                               # noqa: E402

from inventcraft.core import kernel                                 # noqa: E402
from inventcraft.core.assembly import AssemblyDocument              # noqa: E402
from inventcraft.core.document import Document                      # noqa: E402
from inventcraft.core.features import (PrimitiveFeature,            # noqa: E402
                                       SketchFeature)
from inventcraft.core.sketch import STANDARD_PLANES, Sketch         # noqa: E402
from inventcraft.ui import export_dialog                            # noqa: E402
from inventcraft.ui.main_window import MainWindow                   # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if extra != "" and not cond else ""),
          flush=True)
    if not cond:
        FAILS.append(name)


def settle(ms=250):
    loop = QtCore.QEventLoop()
    QtCore.QTimer.singleShot(ms, loop.quit)
    loop.exec()


W = tempfile.mkdtemp(prefix="ic_outside_")
d = Document()
d.add_feature(PrimitiveFeature(kind="box", a="40", b="30", c="10"))
drawn = Sketch(STANDARD_PLANES["XY"])
drawn.add_circle((0, 0), 5)
d.add_feature(SketchFeature(sketch=drawn))
d.rebuild()
BOX = d.save(os.path.join(W, "box"))
app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
win = MainWindow()
win.resize(1300, 850)
win.show()
settle(400)
top = AssemblyDocument()
top.path = os.path.join(W, "Top.icasm")
top.save(top.path)
win.open_path(top.path)
settle()
win.assembly_ui.place_library_file(BOX)
settle()
win.assembly.save(top.path)
asm = win.session.active
oid = win.assembly.occurrences[0].id


def length():
    box = kernel.bounding_box(win.assembly.shape)
    return round(box[3] - box[0], 1)


def ring():
    """The radius of the part's sketch as the assembly has it."""
    for _o, _sid, sketch in win.assembly_ui._component_sketches():
        return next(round(e.radius, 1) for e in sketch.entities.values()
                    if e.kind == "circle")


def in_tab(size, radius=None, save=False, close=False):
    win.open_path(BOX)
    settle()
    win.document.push_undo()
    win.document.features[0].a = str(size)
    if radius:
        for e in win.document.features[1].sketch.entities.values():
            if e.kind == "circle":
                e.radius = radius
    win.rebuild()
    settle()
    if save:
        win.document.save(BOX)
    entry = win.session.active
    if close:
        win.close_entry(entry)
    win.activate(asm)
    settle()


def elsewhere(size, radius):
    """Another program writes the file."""
    other = Document.load(BOX)
    other.features[0].a = str(size)
    for e in other.features[1].sketch.entities.values():
        if e.kind == "circle":
            e.radius = radius
    other.rebuild()
    other.save(BOX)
    os.utime(BOX, (time.time() + 5 * size, time.time() + 5 * size))


print("in a tab")
in_tab(50, 6)
check("not saved", (length(), ring()) == (50.0, 6), (length(), ring()))
in_tab(60, 7, save=True)
check("saved", (length(), ring()) == (60.0, 7), (length(), ring()))
in_tab(70, 8, save=True, close=True)
check("saved and closed", (length(), ring()) == (70.0, 8),
      (length(), ring()))

print("in place first")
win.assembly_ui.host.edit_in_place(oid)
settle()
win.document.push_undo()
win.document.features[0].a = "80"
win.document.modified = True
win.rebuild()
win.finish_in_place()
settle()
check("in place", length() == 80.0, length())
win.open_path(BOX)
settle()
check("its tab opens with what was done in place",
      win.document.features[0].a == "80", win.document.features[0].a)
in_tab(90, 9, save=True)
check("then in a tab", (length(), ring()) == (90.0, 9), (length(), ring()))
in_tab(100, 10, save=True, close=True)
check("saved and closed", (length(), ring()) == (100.0, 10),
      (length(), ring()))

print("written by another window")
elsewhere(110, 11)
win.back_in_front()
settle()
check("taken when this one is in front again", (length(), ring())
      == (110.0, 11), (length(), ring()))
win.edit_in_place(oid)
settle()
win.finish_in_place()
elsewhere(120, 12)
win.back_in_front()
settle()
check("also after a look at it in place", (length(), ring())
      == (120.0, 12), (length(), ring()))
win.save_document()
check("and saving the assembly leaves the part's file be",
      Document.load(BOX).features[0].a == "120",
      Document.load(BOX).features[0].a)

print("changed on both sides")
YES, NO = (harness.QtWidgets.QMessageBox.Yes, harness.QtWidgets.QMessageBox.No)


def here(size):
    """Changed in place and not saved."""
    win.activate(asm)
    settle()
    win.edit_in_place(oid)
    settle()
    win.document.push_undo()
    win.document.features[0].a = str(size)
    win.document.modified = True
    win.rebuild()
    win.finish_in_place()
    settle()


here(130)
elsewhere(140, 13)
with harness.answering(question=NO):
    win.save_document()
check("saving the assembly asks before it saves over the newer file",
      Document.load(BOX).features[0].a == "140",
      Document.load(BOX).features[0].a)
with harness.answering(question=YES):
    win.open_path(BOX)
settle()
check("opened, the file as it is now", win.document.features[0].a == "140",
      win.document.features[0].a)
win.activate(asm)
settle()
check("and the assembly has the same", length() == 140.0, length())
win.close_entry(win.session.by_path(BOX))
here(150)
elsewhere(160, 14)
with harness.answering(question=NO):
    win.open_path(BOX)
settle()
check("or what was changed here, if that is the answer",
      win.document.features[0].a == "150", win.document.features[0].a)

print("saved from its tab")
win.close_entry(win.session.by_path(BOX))
here(170)
win.open_path(BOX)
settle()
win.save_document()
win.document.push_undo()
win.document.features[0].a = "180"
win.document.modified = True
win.rebuild()
win.activate(asm)
settle()
harness.shown.clear()
win.save_document()
check("is not taken for a file written somewhere else",
      not harness.asked("question"), harness.shown)
check("and goes with the assembly", Document.load(BOX).features[0].a == "180",
      Document.load(BOX).features[0].a)

print("saved under another name from its tab")
win.close_entry(win.session.by_path(BOX))
here(190)
win.open_path(BOX)
settle()
OTHER = os.path.join(W, "other.icpart")


class Asked:
    def __init__(self, *_a, **_k):
        pass

    def run(self):
        return OTHER, None, None


asked, export_dialog.ExportFileDialog = export_dialog.ExportFileDialog, Asked
win.save_document(as_new=True)
export_dialog.ExportFileDialog = asked
win.document.push_undo()
win.document.features[0].a = "200"
win.document.modified = True
win.rebuild()
win.activate(asm)
settle()
check("the assembly still shows the part it places", length() == 180.0,
      length())
win.save_document()
check("and both files are what they should be",
      (Document.load(BOX).features[0].a, Document.load(OTHER).features[0].a)
      == ("180", "190"), (Document.load(BOX).features[0].a,
                          Document.load(OTHER).features[0].a))

print("ALL PASS" if not FAILS else "FAILED: %s" % FAILS, flush=True)
os._exit(1 if FAILS else 0)
