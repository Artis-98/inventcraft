"""A part made or edited inside an assembly: its features in the
assembly's tree behave as in the part's own tree (GitHub #39).

A fully constrained sketch wears its pin, a feature can be renamed and
deleted from its right-click menu and with F2 and Delete, and the pointer
over a feature lights it up in the view."""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402,F401

os.environ.setdefault("INVENTCRAFT_SETTINGS_ORG", "IITEG-tests")

from PySide6 import QtCore, QtGui, QtWidgets                       # noqa: E402

from inventcraft.core.assembly import AssemblyDocument                   # noqa: E402
from inventcraft.core.document import Document                           # noqa: E402
from inventcraft.core.features import (PrimitiveFeature,                 # noqa: E402
                                       SketchFeature)
from inventcraft.core.sketch import Sketch                               # noqa: E402
from inventcraft.ui.assembly_browser import (ROLE_ID, ROLE_KIND,         # noqa: E402
                                             ROLE_OWNER)
from inventcraft.ui.main_window import MainWindow                        # noqa: E402

FAILS = []
WORK = tempfile.mkdtemp(prefix="ic_inplace_feat_")
app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
win = MainWindow()
win.resize(1300, 850)
win.show()


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + ("  " + str(extra) if extra and not cond else ""))
    if not cond:
        FAILS.append(name)


def settle(ms=250):
    loop = QtCore.QEventLoop()
    QtCore.QTimer.singleShot(ms, loop.quit)
    loop.exec()


doc = Document()
sk = Sketch()
sk.add_point(5.0, 5.0, fixed=True)
doc.add_feature(SketchFeature(name="Pinned", sketch=sk))
doc.add_feature(PrimitiveFeature(kind="box", a="40", b="30", c="10"))
doc.add_feature(PrimitiveFeature(kind="box", a="10", b="10", c="30"))
doc.rebuild()
PLATE = doc.save(os.path.join(WORK, "plate"))
asm = AssemblyDocument()
asm.path = os.path.join(WORK, "Bench.icasm")
asm.save(asm.path)
win.open_path(asm.path)
settle(600)
ui = win.assembly_ui
ui.place_library_file(PLATE)
settle(300)
oid = win.assembly.occurrences[0].id
win.edit_in_place(oid)
settle(500)
tree = ui.browser
check("editing the part in place", win.in_part and bool(win.in_place))


def features():
    return {int(i.data(0, ROLE_ID)): i for i in tree._iter_items()
            if i.data(0, ROLE_KIND) == "feature"
            and i.data(0, ROLE_OWNER) == oid}


part = win.document
ids = [f.id for f in part.features]
sketch_id, box_id, post_id = ids[0], ids[1], ids[2]
rows = features()
check("the three features are listed", set(rows) == set(ids), rows)
check("the fully constrained sketch says so",
      "Fully constrained" in rows[sketch_id].toolTip(0),
      rows[sketch_id].toolTip(0))

menu = tree.part_menu(box_id)
names = [a.text().replace("&", "") for a in menu.actions()] if menu else []
check("a feature gets the part tree's own menu",
      any(n.startswith("Rename") for n in names)
      and any(n.startswith("Delete") for n in names), names)

# rename through the part tree's handler, the one its menu calls
win.browser.rename_requested.emit(box_id, "Base Plate")
settle(200)
check("Rename renames it in the part", part.feature(box_id).name
      == "Base Plate")
check("and the assembly's tree shows the new name",
      features()[box_id].text(0) == "Base Plate")

# hover: the faces it made are drawn lit up
tree._entered(features()[box_id], 0)
settle(150)
check("the pointer over a feature lights it up",
      bool(getattr(win, "_tree_pick_drawn", [])))
tree._set_hovered(("", 0, 0))
settle(150)
check("and moving off puts it out",
      not getattr(win, "_tree_pick_drawn", []))

# Delete key on a selected feature row
tree.clearSelection()
features()[post_id].setSelected(True)
QtWidgets.QApplication.sendEvent(tree, QtGui.QKeyEvent(
    QtCore.QEvent.KeyPress, QtCore.Qt.Key_Delete, QtCore.Qt.NoModifier))
settle(400)
for box in QtWidgets.QApplication.topLevelWidgets():
    if isinstance(box, QtWidgets.QMessageBox) and box.isVisible():
        box.accept()
settle(300)
check("Delete on a feature deletes it from the part",
      part.feature(post_id) is None, [f.name for f in part.features])
check("still in the part, in the assembly",
      win.in_part and bool(win.in_place))

win.finish_in_place()
settle(300)
check("back in the assembly", win.in_assembly and not win.in_place)

print()
print("FAILED: %s" % FAILS if FAILS else "ALL PASSED")
sys.exit(1 if FAILS else 0)
