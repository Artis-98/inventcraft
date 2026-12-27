"""A click on a face marks the feature that made it in the tree, where
Application Options says so, and nothing else changes (run hidden)."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import harness  # noqa: E402,F401

from PySide6 import QtCore, QtWidgets                               # noqa: E402
from PySide6.QtTest import QTest                                    # noqa: E402

app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
from inventcraft.core import prefs                                  # noqa: E402
from inventcraft.core import kernel                                 # noqa: E402
from inventcraft.core.features import (FilletFeature,               # noqa: E402
                                       PrimitiveFeature)
from inventcraft.core.naming import RefSet                          # noqa: E402
from inventcraft.ui.main_window import MainWindow                   # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if extra != "" and not cond else ""),
          flush=True)
    if not cond:
        FAILS.append(name)


def pump(n=15):
    for _ in range(n):
        app.processEvents()


win = MainWindow()
win.resize(1500, 950)
win.show()
win.new_document(prompt=False)
doc = win.document
box = PrimitiveFeature(kind="box", a="80", b="50", c="20")
doc.add_feature(box)
pin = PrimitiveFeature(kind="cylinder", a="8", b="12",
                       origin=("20", "25", "20"))
doc.add_feature(pin)
win.rebuild()
refs = RefSet()
corner = next(e for e in kernel.edges(doc.shape)
              if kernel.distance_to_point(e, (80, 0, 10)) < 1e-6)
refs.capture_from(doc.shape, "edge", [corner])
fillet = FilletFeature(radius="6", refs=refs)
doc.add_feature(fillet)
win.rebuild()
win.viewport.fit_all()
pump(30)
vp, tree = win.viewport, win.browser


def click(point, modifiers=QtCore.Qt.NoModifier):
    at = QtCore.QPoint(*vp.project(point))
    QTest.mouseMove(vp, at)
    pump(3)
    QTest.mouseClick(vp, QtCore.Qt.LeftButton, modifiers, at)
    pump()


print("as it comes: the tree is left alone")
check("the setting is off", prefs.Preferences().click_marks_feature is False
      and prefs.Preferences.from_dict({}).click_marks_feature is False)
click((60, 25, 20))
check("the face is picked and nothing is marked",
      len(vp.selected_faces()) == 1 and not tree.selected_feature_ids(),
      tree.selected_feature_ids())
prefs.prefs().click_marks_feature = True
check("the setting is kept", prefs.Preferences.from_dict(
    prefs.prefs().to_dict()).click_marks_feature is True)

print("with the setting on")
before = len(doc.undo_stack) if hasattr(doc, "undo_stack") else 0
click((60, 25, 20))
check("the block's top marks the block",
      tree.selected_feature_ids() == [box.id], tree.selected_feature_ids())
check("and stays the one face picked", len(vp.selected_faces()) == 1)
click((20, 25, 32))
check("the pin's end marks the pin",
      tree.selected_feature_ids() == [pin.id], tree.selected_feature_ids())
round_ = next(f for f in kernel.faces(doc.shape)
              if doc.feature_owning(f) == fillet.id)
vp.selected_faces = lambda: [round_]
win._on_viewport_selection()
check("a fillet's face marks the fillet",
      tree.selected_feature_ids() == [fillet.id],
      tree.selected_feature_ids())
del vp.selected_faces
QTest.mouseClick(vp, QtCore.Qt.LeftButton, QtCore.Qt.NoModifier,
                 QtCore.QPoint(15, vp.height() - 200))
pump()
check("a click on nothing lets go", not tree.selectedItems(),
      tree.selected_feature_ids())

print("while a command picks")
win.new_feature(FilletFeature)
pump()
click((60, 25, 20))
check("the tree is left alone", box.id not in tree.selected_feature_ids(),
      tree.selected_feature_ids())
win._active_dialog.cancel()
pump()
check("nothing was changed", len(doc.features) == 3, len(doc.features))

print("ALL PASS" if not FAILS else "FAILED: %s" % FAILS, flush=True)
os._exit(1 if FAILS else 0)
