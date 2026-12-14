"""Plane, Axis and Point on the Assemble tab (GitHub #46): made from the
dialog, listed in the tree, drawn in the view, and taken by a constraint
when clicked."""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402,F401

os.environ.setdefault("INVENTCRAFT_SETTINGS_ORG", "IITEG-tests")

from PySide6 import QtCore, QtWidgets                              # noqa: E402

from inventcraft.core import constraints3d                               # noqa: E402
from inventcraft.core.assembly import AssemblyDocument                   # noqa: E402
from inventcraft.core.document import Document                           # noqa: E402
from inventcraft.core.features import PrimitiveFeature                   # noqa: E402
from inventcraft.ui import assembly_ui as aui                            # noqa: E402
from inventcraft.ui.assembly_browser import ROLE_ID, ROLE_KIND           # noqa: E402
from inventcraft.ui.main_window import MainWindow                        # noqa: E402

FAILS = []
WORK = tempfile.mkdtemp(prefix="ic_asm_work_ui_")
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
doc.add_feature(PrimitiveFeature(kind="box", a="40", b="30", c="10"))
doc.rebuild()
BOX = doc.save(os.path.join(WORK, "box"))
asm = AssemblyDocument()
asm.path = os.path.join(WORK, "Bench.icasm")
asm.save(asm.path)
win.open_path(asm.path)
settle(600)
ui = win.assembly_ui
ui.place_library_file(BOX)
settle(300)
ui.place_library_file(BOX)
settle(300)
a = win.assembly

print("Plane from the ribbon")
answers = {"offset": "30"}
real_exec = aui.WorkItemDialog.exec


def accept(self):
    self.offset_edit.setText(answers["offset"])
    return QtWidgets.QDialog.Accepted


aui.WorkItemDialog.exec = accept
win.viewport.clear_selection()
ui.new_work("plane")
settle(200)
check("the assembly has a work plane", len(a.work) == 1
      and a.work[0].kind == "plane" and a.work[0].offset == "30",
      [w.to_dict() for w in a.work])
item = a.work[0]
rows = [i for i in ui.browser._iter_items()
        if i.data(0, ROLE_KIND) == "work"]
check("listed in the tree on its own, among the components, as Inventor "
      "lists it", len(rows) == 1 and rows[0].text(0) == item.name
      and rows[0].parent().data(0, ROLE_KIND) == "root")
check("and on show in the view",
      "work:%d" % item.id in getattr(win.viewport, "_plane_display", {}),
      list(getattr(win.viewport, "_plane_display", {}))[:8])

print("Axis and Point")
ui.new_work("axis")
answers["offset"] = "5"
ui.new_work("point")
settle(200)
check("both made", [w.kind for w in a.work] == ["plane", "axis", "point"])

print("pointing at it in the tree lights it up")
rows = [i for i in ui.browser._iter_items()
        if i.data(0, ROLE_KIND) == "work"]
ui.browser._entered(rows[0], 0)
settle(100)
check("drawn while the pointer is on it", bool(ui._hover_drawn))
ui.browser._set_hovered(("", 0, 0))

print("a constraint takes it when clicked")
second = a.occurrences[1]
ui.constrain(constraints3d.MATE)
settle(300)
dialog = ui.dialog
check("the constraint dialog is open", dialog is not None)
from inventcraft.core import kernel                                      # noqa: E402
bottom = next(f for f in kernel.faces(second.placed())
              if abs(constraints3d.frame_from_shape(
                  second.unplaced(f)).direction[2] + 1) < 1e-6)
win.viewport.selected_component_shapes = lambda: [(second.id, bottom)]
dialog.on_selection()
del win.viewport.selected_component_shapes
ui.browser.work_clicked.emit(item.id)
settle(200)
check("its second end is the work plane",
      dialog.constraint.b.occurrence == 0
      and dialog.constraint.b.text == "work:%d" % item.id,
      dialog.constraint.b.to_dict())
dialog.accept() if hasattr(dialog, "accept") else None
settle(400)
held = [c for c in a.constraints if c.b.text == "work:%d" % item.id]
check("the constraint is made", len(held) == 1,
      [c.to_dict() for c in a.constraints])
check("and the box sits on the plane, 30 up",
      abs(second.placement.position[2] - 30.0) < 1e-3,
      second.placement.position)

print("Delete")
ui.work_action("delete", item.id)
settle(200)
check("the plane and the constraint to it are gone",
      a.work_item(item.id) is None and not held[0] in a.constraints)
win.assembly_ui.document.undo() if hasattr(a, "undo") else None

aui.WorkItemDialog.exec = real_exec
print()
print("FAILED: %s" % FAILS if FAILS else "ALL PASSED")
sys.exit(1 if FAILS else 0)
