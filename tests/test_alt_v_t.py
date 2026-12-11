"""Alt+V and Alt+T in an assembly (GitHub #52): the picked components
hidden and shown, see-through and solid; and they are on the Shortcuts
page, so they can be changed."""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402,F401

from PySide6 import QtCore, QtWidgets                              # noqa: E402
from PySide6.QtTest import QTest                                   # noqa: E402

from inventcraft.core.assembly import AssemblyDocument                   # noqa: E402
from inventcraft.core.document import Document                           # noqa: E402
from inventcraft.core.features import PrimitiveFeature                   # noqa: E402
from inventcraft.ui import shortcuts                                     # noqa: E402
from inventcraft.ui.main_window import MainWindow                        # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + ("  " + str(extra) if extra and not cond else ""))
    if not cond:
        FAILS.append(name)


def settle(ms=200):
    loop = QtCore.QEventLoop()
    QtCore.QTimer.singleShot(ms, loop.quit)
    loop.exec()


W = tempfile.mkdtemp(prefix="ic_alt_vt_")
d = Document()
d.add_feature(PrimitiveFeature(kind="box", a="20", b="20", c="20"))
d.rebuild()
BOX = d.save(os.path.join(W, "cube"))
asm = AssemblyDocument()
asm.path = os.path.join(W, "Pair.icasm")
asm.save(asm.path)
app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
win = MainWindow()
win.resize(1200, 800)
win.show()
settle(400)
win.open_path(asm.path)
settle(300)
ui = win.assembly_ui
ui.place_library_file(BOX)
ui.place_library_file(BOX)
settle(300)
a = win.assembly
first, second = a.occurrences
ui.selected_occurrences = lambda: [first.id]
win.activateWindow()
win.viewport.setFocus()
settle(100)

QTest.keyClick(win.viewport, QtCore.Qt.Key_V, QtCore.Qt.AltModifier)
settle(150)
check("Alt+V hides the picked one", not first.visible and second.visible)
QTest.keyClick(win.viewport, QtCore.Qt.Key_V, QtCore.Qt.AltModifier)
settle(150)
check("and Alt+V again shows it", first.visible)
QTest.keyClick(win.viewport, QtCore.Qt.Key_T, QtCore.Qt.AltModifier)
settle(150)
check("Alt+T makes it see-through", first.transparent
      and not second.transparent)
QTest.keyClick(win.viewport, QtCore.Qt.Key_T, QtCore.Qt.AltModifier)
settle(150)
check("and solid again", not first.transparent)
check("both on the Shortcuts page",
      shortcuts.DEFAULTS.get("visibility") == "Alt+V"
      and shortcuts.DEFAULTS.get("transparency") == "Alt+T")

print()
print("FAILED: %s" % FAILS if FAILS else "ALL PASSED")
sys.exit(1 if FAILS else 0)
