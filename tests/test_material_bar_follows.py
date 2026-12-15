"""The material box on the ribbon shows the material of the part in
front: opened, or switched to, not the one that was there before."""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402,F401

from PySide6 import QtCore, QtWidgets  # noqa: E402

from inventcraft.core.document import Document  # noqa: E402
from inventcraft.core.features import PrimitiveFeature  # noqa: E402
from inventcraft.ui.main_window import MainWindow  # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if extra and not cond else ""))
    if not cond:
        FAILS.append(name)


def settle(ms=300):
    loop = QtCore.QEventLoop()
    QtCore.QTimer.singleShot(ms, loop.quit)
    loop.exec()


W = tempfile.mkdtemp(prefix="ic_matbar_")
paths = []
for name, material in (("oak", "Oak"), ("steel", "Steel, Mild")):
    d = Document()
    d.add_feature(PrimitiveFeature(kind="box", a="20", b="20", c="20"))
    d.material = material
    d.rebuild()
    paths.append(d.save(os.path.join(W, name)))

app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
win = MainWindow()
win.resize(1200, 800)
win.show()
settle()
win.open_path(paths[0])
settle()
bar = win.material_bar
check("opening an Oak part shows Oak", bar.material.currentData() == "Oak",
      bar.material.currentData())
win.open_path(paths[1])
settle()
check("opening a steel one shows steel",
      bar.material.currentData() == "Steel, Mild", bar.material.currentData())
win.activate(win.session.by_path(paths[0]))
settle()
check("and switching back shows Oak again",
      bar.material.currentData() == "Oak", bar.material.currentData())

print()
print("FAILED: %s" % FAILS if FAILS else "ALL PASSED")
sys.exit(1 if FAILS else 0)
