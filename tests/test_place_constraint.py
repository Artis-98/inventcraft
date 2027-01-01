"""The Place Constraint window goes by Inventor's words, and all of what
it says is in the language in use."""
import os
import sys

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)

import harness  # noqa: E402,F401  keeps out of the real settings
from PySide6 import QtWidgets

from inventcraft.core import constraints3d
from inventcraft.ui import i18n, icons
from inventcraft.ui.assembly_ui import KIND_ICONS, ConstraintDialog
from inventcraft.ui.main_window import MainWindow

failures = 0


def check(name, ok, got=None):
    global failures
    print(("  ok    " if ok else "  FAIL  ") + name
          + ("" if ok or got is None else "   got %r" % (got,)))
    failures += not ok


app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
win = MainWindow()
win.show()
win.new_assembly(prompt=False)
app.processEvents()

dialog = ConstraintDialog(win.assembly_ui)
check("it is Place Constraint", dialog.windowTitle() == "Place Constraint",
      dialog.windowTitle())
check("Mate has Constrain's own icon", KIND_ICONS["mate"] == "c3d_constrain")
images = [icons.pixmap(n, 24).toImage() for n in KIND_ICONS.values()]
check("no two types share a picture",
      all(a != b for i, a in enumerate(images) for b in images[:i]))
dialog.close()

i18n.load("de")
dialog = ConstraintDialog(win.assembly_ui)
tips = [b.toolTip() for box in (dialog.kind, dialog.solution)
        for b in box.findChildren(QtWidgets.QAbstractButton)]
english = [w for w in list(constraints3d.KIND_HINTS.values())
           + list(constraints3d.SOLUTION_HINTS.values()) + ["Mate -"]]
check("the types and solutions are explained in the language in use",
      tips and not [t for t in tips if any(w in t for w in english)], tips)
check("and so is the line under them",
      dialog._hint() not in constraints3d.SOLUTION_HINTS.values(),
      dialog._hint())

print("%d failure(s)" % failures)
sys.stdout.flush()
os._exit(1 if failures else 0)
