"""A view whose window has closed is not drawn into, whatever is still owed."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402,F401

os.environ.setdefault("INVENTCRAFT_SETTINGS_ORG", "IITEG-tests")

from PySide6 import QtCore, QtWidgets                               # noqa: E402

from inventcraft.ui.main_window import MainWindow                   # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if extra and not cond else ""))
    if not cond:
        FAILS.append(name)


app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
win = MainWindow()
win.resize(1200, 800)
win.show()


def settle(ms):
    loop = QtCore.QEventLoop()
    QtCore.QTimer.singleShot(ms, loop.quit)
    loop.exec()


win.new_document(prompt=False)
settle(400)
vp = win.viewport
# told by asking, not by crashing: a stand-in counts what reaches the view
asked = []


class Counting:
    def __init__(self, view):
        self._view = view

    def __getattr__(self, name):
        return getattr(self._view, name)

    def Redraw(self):
        asked.append(1)


real, vp.view = vp.view, Counting(vp.view)
vp.redraw()
check("an open one is drawn", asked)
vp.view = real

win.document.modified = False
win.close()
settle(100)
check("the view's window went with the program's", not vp.internalWinId())
asked.clear()
vp.view = Counting(real)
vp.redraw()
vp.view = real
check("and nothing is drawn into it", not asked)

print()
print("all passed" if not FAILS else "FAILED: %s" % FAILS)
sys.exit(1 if FAILS else 0)
