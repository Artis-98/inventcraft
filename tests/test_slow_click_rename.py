"""A click, a wait and a click on a name renames it, as in the Explorer;
a double click still opens it.  And the field shows the whole name (run
hidden).  Optional: a folder for a picture of the row."""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import harness  # noqa: E402,F401

from PySide6 import QtCore, QtGui, QtWidgets                        # noqa: E402
from PySide6.QtTest import QTest                                    # noqa: E402

app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
from inventcraft.core.document import Document                      # noqa: E402
from inventcraft.core.features import PrimitiveFeature              # noqa: E402
from inventcraft.ui import assembly_browser as asm                  # noqa: E402
from inventcraft.ui.main_window import MainWindow                   # noqa: E402

FAILS = []
WAIT = QtWidgets.QApplication.doubleClickInterval() + 150


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if extra != "" and not cond else ""),
          flush=True)
    if not cond:
        FAILS.append(name)


folder = tempfile.mkdtemp(prefix="ic_slow_")
part = Document()
part.add_feature(PrimitiveFeature(kind="box", a="20", b="20", c="20"))
part.rebuild()
path = part.save(os.path.join(folder, "Plate.icpart"))

win = MainWindow()
win.resize(1300, 850)
win.show()
win.new_assembly(prompt=False)
QTest.qWait(200)
win.assembly_ui.place_library_file(path)
QTest.qWait(200)
occ = win.assembly.occurrences[0]
tree = next(t for t in win.findChildren(asm.AssemblyBrowser)
            if t.isVisible())
opened = []
tree.occurrence_activated.disconnect()
tree.occurrence_activated.connect(opened.append)


def row():
    return tree._find_tree_item(asm.ROLE_KIND, asm.ROLE_ID, "occurrence",
                                occ.id)


def spot():
    r = tree.visualItemRect(row())
    return QtCore.QPoint(r.left() + min(60, r.width() // 2), r.center().y())


def field():
    return next((e for e in tree.viewport().findChildren(QtWidgets.QLineEdit)
                 if e.isVisible()), None)


def click():
    QTest.mouseClick(tree.viewport(), QtCore.Qt.LeftButton,
                     QtCore.Qt.NoModifier, spot())


tree.clearSelection()
tree.setCurrentItem(None)
tree.setFocus()
click()
QTest.qWait(WAIT)
check("one click only selects", field() is None and row().isSelected())
click()
check("the second does nothing at once", field() is None)
QTest.qWait(WAIT)
box = field()
check("and after a moment it is renamed", box is not None)
if box is not None:
    option = QtWidgets.QStyleOptionFrame()
    box.initStyleOption(option)
    room = box.style().subElementRect(
        QtWidgets.QStyle.SE_LineEditContents, option, box)
    check("the field has room for the letters",
          room.height() >= box.fontMetrics().height(),
          (room.height(), box.fontMetrics().height()))
    if len(sys.argv) > 1:
        tree.grab(QtCore.QRect(0, 0, 330, 90)).save(
            os.path.join(sys.argv[1], "renomear.png"))
    box.setText("Base")
    QTest.keyClick(box, QtCore.Qt.Key_Return)
    QTest.qWait(200)
    check("with the name typed", occ.label == "Base" or occ.name == "Base",
          (occ.label, occ.name))
tree.setFocus()
click()
QTest.qWait(WAIT)
if field() is not None:
    QTest.keyClick(field(), QtCore.Qt.Key_Escape)
    QTest.qWait(100)
QTest.mouseClick(tree.viewport(), QtCore.Qt.LeftButton,
                 QtCore.Qt.NoModifier, spot())
QTest.mouseDClick(tree.viewport(), QtCore.Qt.LeftButton,
                  QtCore.Qt.NoModifier, spot())
QTest.qWait(WAIT)
check("a double click opens it and renames nothing",
      opened == [occ.id] and field() is None, (opened, field()))

print("ALL PASS" if not FAILS else "FAILED: %s" % FAILS, flush=True)
os._exit(1 if FAILS else 0)
