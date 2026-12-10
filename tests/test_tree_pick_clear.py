"""A feature picked in the tree lights up the faces it made; a click on
nothing in the view lets it go, and the faces go dark with it."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402,F401

os.environ.setdefault("INVENTCRAFT_SETTINGS_ORG", "IITEG-tests")

from PySide6 import QtCore, QtGui, QtWidgets                       # noqa: E402

from inventcraft.core import kernel                                      # noqa: E402
from inventcraft.core.features import FilletFeature, PrimitiveFeature    # noqa: E402
from inventcraft.ui.browser import ROLE_ID, ROLE_KIND                    # noqa: E402
from inventcraft.ui.main_window import MainWindow                        # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + ("  " + str(extra) if extra and not cond else ""))
    if not cond:
        FAILS.append(name)


def settle(ms=300):
    loop = QtCore.QEventLoop()
    QtCore.QTimer.singleShot(ms, loop.quit)
    loop.exec()


app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
win = MainWindow()
win.resize(1300, 850)
win.show()
win.new_document(prompt=False)
doc = win.document
doc.add_feature(PrimitiveFeature(kind="box", a="40", b="40", c="80"))
doc.rebuild()
fillet = FilletFeature()
fillet.radius = "5"
fillet.all_edges = True
doc.add_feature(fillet)
win.rebuild(keep_camera=False)
settle(400)
check("the fillet built", not fillet.error and doc.shape is not None,
      fillet.error)

row = next(i for i in win.browser._iter_items()
           if i.data(0, ROLE_KIND) == "feature"
           and i.data(0, ROLE_ID) == fillet.id)
win.browser.setCurrentItem(row)
row.setSelected(True)
settle(200)
check("picked in the tree, its faces are lit", bool(win._tree_pick_drawn))

# a click on empty space, far from the part
vp = win.viewport
corner = QtCore.QPointF(8, vp.height() - 8)
for kind, button in ((QtCore.QEvent.MouseButtonPress, QtCore.Qt.LeftButton),
                     (QtCore.QEvent.MouseButtonRelease, QtCore.Qt.LeftButton)):
    ev = QtGui.QMouseEvent(kind, corner, vp.mapToGlobal(corner), button,
                           button if kind == QtCore.QEvent.MouseButtonPress
                           else QtCore.Qt.NoButton, QtCore.Qt.NoModifier)
    QtWidgets.QApplication.sendEvent(vp, ev)
settle(300)
check("a click on nothing lets it go", not win.browser.selectedItems())
check("and the faces go dark", not win._tree_pick_drawn)

print()
print("FAILED: %s" % FAILS if FAILS else "ALL PASSED")
sys.exit(1 if FAILS else 0)
