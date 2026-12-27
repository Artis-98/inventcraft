"""A command comes up with its main value selected, which takes a number
typed over the model as well (run hidden)."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import harness  # noqa: E402,F401

from PySide6 import QtCore, QtWidgets  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402

app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)

from inventcraft.core.features import (FilletFeature,  # noqa: E402
                                       PrimitiveFeature)
from inventcraft.ui.main_window import MainWindow  # noqa: E402
from inventcraft.ui.widgets import ExpressionEdit  # noqa: E402


FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if extra != "" and not cond else ""),
          flush=True)
    if not cond:
        FAILS.append(name)


def section(name):
    print(name, flush=True)


def pump(n=12):
    for _ in range(n):
        app.processEvents()




win = MainWindow()
win.resize(1500, 900)
win.show()
win.new_document(prompt=False)
pump()

section("the main value")
win.document.add_feature(PrimitiveFeature(kind="box", a="40", b="40", c="40"))
win.rebuild()
win.new_feature(FilletFeature)
pump()
dialog = win._active_dialog
box = ExpressionEdit.main_value(dialog)
check("the radius is it", box is dialog.size, box)
check("selected, ready to be typed over",
      box.edit.selectedText() == box.edit.text() != "", box.edit.text())
box.set_text("7")
QTest.keyClick(win.viewport, QtCore.Qt.Key_5)
QTest.keyClick(box.edit, QtCore.Qt.Key_2)
check("a number typed over the model is its value",
      box.text() == "52", box.text())
dialog.cancel()
pump()
check("with no command open it is nobody's",
      not ExpressionEdit.type_ahead("5"))

print("ALL PASS" if not FAILS else "FAILED: %s" % FAILS, flush=True)
os._exit(1 if FAILS else 0)
