"""A part derived from another behaves as any part does: a click on its body
marks the Derive, a dimension runs to its edge and follows the part it came
from, and an assembly shows it (run hidden)."""
import os
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import harness  # noqa: E402,F401

from PySide6 import QtCore, QtWidgets                               # noqa: E402
from PySide6.QtTest import QTest                                    # noqa: E402

app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
from inventcraft.core import kernel, prefs                          # noqa: E402
from inventcraft.core.assembly import AssemblyDocument              # noqa: E402
from inventcraft.core.derive import DeriveFeature                   # noqa: E402
from inventcraft.core.document import Document                      # noqa: E402
from inventcraft.core.features import (PrimitiveFeature,            # noqa: E402
                                       SketchFeature)
from inventcraft.core.sketch import Sketch, SketchPlane             # noqa: E402
from inventcraft.ui.main_window import MainWindow                   # noqa: E402

FAILS = []
NONE = QtCore.Qt.NoModifier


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


W = tempfile.mkdtemp(prefix="ic_derived_")
source = Document()
source.add_feature(PrimitiveFeature(kind="box", a="80", b="50", c="20"))
source.rebuild()
SOURCE = source.save(os.path.join(W, "source.icpart"))
made = Document()
made.path = os.path.join(W, "derived.icpart")
made.add_feature(DeriveFeature(name="source", source="source.icpart",
                               source_name="source"))
made.rebuild()
DERIVED = made.save(made.path)


def resized(a):
    """The part it came from, saved again, ``a`` long."""
    doc = Document.load(SOURCE)
    doc.features[0].a = str(a)
    doc.rebuild()
    time.sleep(0.02)
    doc.save(SOURCE)


def wide(shape):
    box = kernel.bounding_box(shape)
    return round(box[3] - box[0], 3)


prefs.prefs().click_marks_feature = True
prefs.prefs().dimension_to_edges = True
win = MainWindow()
win.resize(1400, 900)
win.show()
win.open_path(DERIVED)
settle(600)
doc, vp = win.document, win.viewport
derive = doc.features[0]
check("its body is the other part's", not derive.error
      and wide(doc.shape) == 80, (derive.error, wide(doc.shape)))

print("a click on its face")
vp.fit_all()
settle()
at = QtCore.QPoint(*vp.project((40, 25, 20)))
QTest.mouseMove(vp, at)
settle(60)
QTest.mouseClick(vp, QtCore.Qt.LeftButton, NONE, at)
settle()
check("marks the Derive", win.browser.selected_feature_ids() == [derive.id],
      win.browser.selected_feature_ids())

print("a dimension to its edge")
plane = SketchPlane(origin=(0, 0, 20), normal=(0, 0, 1), xdir=(1, 0, 0))
feature = SketchFeature(sketch=Sketch(plane))
doc.add_feature(feature)
win.rebuild()
win.edit_sketch(feature.id)
settle()
ed = win.editor
line = ed.sketch.add_line((50, 10), (50, 30))
ed.sketch.add_constraint("vertical", entities=[line])
ed.render()
ed.set_tool("dimension")
for spot in ((50, 20), (80, 30), (65, 40)):
    ed._on_move(*spot, NONE)
    ed._on_click(*spot, NONE)
    settle(30)
ed._value_apply("25")
settle()


def across(document):
    s = document.feature(feature.id).sketch
    return s.points[s.entities[line].points[0]].x


check("holds the line 25 from it", abs(across(doc) - 55) < 1e-6, across(doc))
win.finish_sketch()
settle()
win.save_document()
resized(100)
win.rebuild()
settle()
check("the other part grows, the body with it", wide(doc.shape) == 100,
      wide(doc.shape))
check("and the line keeps its 25", abs(across(doc) - 75) < 1e-6, across(doc))
win.save_document()
win.close_entry(win.session.active)
again = Document.load(DERIVED)
again.rebuild()
check("saved and read back the same", wide(again.shape) == 100
      and abs(across(again) - 75) < 1e-6, (wide(again.shape), across(again)))

print("in an assembly")
top = AssemblyDocument()
top.path = os.path.join(W, "Top.icasm")
top.save(top.path)
win.open_path(top.path)
settle()
win.assembly_ui.place_library_file(DERIVED)
settle()
check("is shown as it is", wide(win.assembly.shape) == 100,
      wide(win.assembly.shape))
win.assembly.save(top.path)
asm = win.session.active
win.open_path(DERIVED)
settle()
resized(120)
win.rebuild()
settle()
win.save_document()
win.activate(asm)
settle()
check("and follows when it was taken on in its tab",
      wide(win.assembly.shape) == 120, wide(win.assembly.shape))
harness.shown.clear()
win.save_document()
check("saving asks nothing", not harness.asked("question"), harness.shown)
kept = Document.load(DERIVED)
kept.rebuild()
check("the file has it too", wide(kept.shape) == 120, wide(kept.shape))

print("ALL PASS" if not FAILS else "FAILED: %s" % FAILS, flush=True)
os._exit(1 if FAILS else 0)
