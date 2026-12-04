"""The trees' right-click Collapse All and Expand All, kept through a
rebuild; and a row lit from the view no longer scrolls the tree to it.
"""

import os
import shutil
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402,F401
import faulthandler  # noqa: E402
faulthandler.dump_traceback_later(240, exit=True)

os.environ.setdefault("INVENTCRAFT_SETTINGS_ORG", "IITEG-tests")

from PySide6 import QtCore, QtWidgets                              # noqa: E402

from inventcraft.ui import browser as browser_mod                        # noqa: E402
from inventcraft.ui.main_window import MainWindow                        # noqa: E402

FAILS = []
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WORK = tempfile.mkdtemp(prefix="ic_fold_")
EX = os.path.join(WORK, "excavator")
shutil.copytree(os.path.join(ROOT, "examples", "walking-excavator"), EX)
app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
SHOWN = []
browser_mod.show_menu = lambda menu, at: SHOWN.append(
    [x.text() for x in menu.actions()])
SAID = []
# anything that would wait for a click answers at once
for kind in ("information", "warning", "critical", "question"):
    setattr(QtWidgets.QMessageBox, kind, staticmethod(
        lambda parent, title, text, *a, **k: SAID.append(title) or
        QtWidgets.QMessageBox.Ok))
QtWidgets.QDialog.exec = lambda self, *a, **k: SAID.append(
    self.windowTitle()) or 0


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if extra and not cond else ""))
    if not cond:
        FAILS.append(name)


def pump(n=6):
    for _ in range(n):
        app.processEvents()


def opened(tree):
    it = QtWidgets.QTreeWidgetItemIterator(tree)
    n = 0
    while it.value():
        if it.value().childCount() and it.value().isExpanded():
            n += 1
        it += 1
    return n


win = MainWindow()
win.resize(1300, 800)
win.show()
pump()

print("an assembly's tree")
win.open_path(os.path.join(EX, "subassemblies", "Boom.icasm"))
pump(15)
tree = win.assembly_ui.browser
first = tree.topLevelItem(0)
rect = tree.visualItemRect(first)
tree._menu(rect.center())
check("right-click on a row offers Collapse All and Expand All",
      SHOWN and "Collapse All" in SHOWN[-1] and "Expand All" in SHOWN[-1],
      SHOWN[-1:] )
browser_mod.fold_tree(tree, False)
pump()
tree._menu(QtCore.QPoint(5, tree.viewport().height() - 3))
check("and on empty space too", SHOWN[-1][-2:] == ["Collapse All",
                                                   "Expand All"], SHOWN[-1:])
browser_mod.fold_tree(tree, True)
pump()
check("Expand All opens every row", opened(tree) > 3, opened(tree))
browser_mod.fold_tree(tree, False)
pump()
check("Collapse All folds them, all but the assembly itself",
      opened(tree) == tree.topLevelItemCount()
      and tree.topLevelItem(0).isExpanded(), opened(tree))
win.assembly_ui.rebuild()
pump(8)
check("and a rebuild keeps them folded", opened(tree) <= tree.topLevelItemCount(),
      opened(tree))

print("hovering in the view")
browser_mod.fold_tree(tree, True)
pump()
tree.verticalScrollBar().setValue(0)
last = None
it = QtWidgets.QTreeWidgetItemIterator(tree)
while it.value():
    last = it.value()
    it += 1
from inventcraft.ui import assembly_browser as ab                        # noqa: E402
tree.light_row(last.data(0, ab.ROLE_KIND), last.data(0, ab.ROLE_ID))
pump()
check("a row far down is lit without the tree scrolling to it",
      tree.verticalScrollBar().value() == 0,
      tree.verticalScrollBar().value())

print("a part's tree")
parts = [os.path.join(dp, f) for dp, _d, fs in os.walk(EX) for f in fs
         if f.endswith(".icpart") and "OldVersions" not in dp]
win.open_path(sorted(parts)[0])
pump(12)
ptree = win.browser
ptree._menu(ptree.visualItemRect(ptree.topLevelItem(0)).center())
check("the part's tree has them too", "Collapse All" in SHOWN[-1],
      SHOWN[-1:])
browser_mod.fold_tree(ptree, False)
ptree.refresh()
pump()
check("a part's rebuild keeps it folded", opened(ptree) <= 1,
      opened(ptree))
browser_mod.fold_tree(ptree, True)
ptree.refresh()
pump()
check("and open", opened(ptree) >= 2, opened(ptree))

for entry in list(getattr(win.session, "documents", []) or []):
    try:
        entry.document.modified = False
    except Exception:
        pass
print("%d FAILURES" % len(FAILS) if FAILS else "ALL PASS")
os._exit(1 if FAILS else 0)
