"""A reference sketch by dragging (GitHub #66): a sketch dragged out of
the extrusion that used it is shared, shown on its own in the tree, and
dropped back on the extrusion it is inside it again."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402,F401

from PySide6 import QtCore, QtWidgets  # noqa: E402

from inventcraft.core import kernel  # noqa: E402
from inventcraft.core.features import (  # noqa: E402
    ExtrudeFeature, ProfileSelection, SketchFeature)
from inventcraft.core.sketch import STANDARD_PLANES, Sketch  # noqa: E402
from inventcraft.ui.browser import ROLE_ID, ROLE_KIND  # noqa: E402
from inventcraft.ui.main_window import MainWindow  # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if extra and not cond else ""))
    if not cond:
        FAILS.append(name)


app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
win = MainWindow()
win.show()
win.new_document(prompt=False)
doc = win.document
sk = SketchFeature()
sk.name = "Sketch1"
sk.sketch = Sketch(STANDARD_PLANES["XY"], "Sketch1")
sk.sketch.add_rectangle((0, 0), (30, 20))
doc.add_feature(sk)
win.rebuild()
ex = ExtrudeFeature()
ex.name = "Extrusion1"
ex.profiles = ProfileSelection()
ex.profiles.add(sk.id, kernel.sketch_regions(sk.sketch)[0]["centre"])
doc.add_feature(ex)
win.rebuild()
tree = win.browser


def row(fid):
    return next(it for it in tree.findItems(
        "", QtCore.Qt.MatchContains | QtCore.Qt.MatchRecursive)
        if it.data(0, ROLE_KIND) == "feature"
        and int(it.data(0, ROLE_ID)) == fid)


class Drop:
    def position(self):
        return QtCore.QPointF(0, 0)

    def setDropAction(self, _a):
        pass

    def accept(self):
        pass


def drag(source, target, where):
    tree.setCurrentItem(source)
    tree.itemAt = lambda _p: target
    tree.dropIndicatorPosition = lambda: where
    tree.dropEvent(Drop())
    del tree.itemAt
    del tree.dropIndicatorPosition
    app.processEvents()


check("the sketch starts inside the extrusion",
      row(sk.id).parent() is row(ex.id))
end = next(it for it in tree.findItems(
    "", QtCore.Qt.MatchContains | QtCore.Qt.MatchRecursive)
    if it.data(0, ROLE_KIND) == "end")
drag(row(sk.id), end, QtWidgets.QAbstractItemView.AboveItem)
check("dragged out: shared", sk.shared)
check("and on its own in the tree", row(sk.id).parent() is not row(ex.id))
check("the extrusion still built from it", not ex.error
      and doc.shape is not None)
drag(row(sk.id), row(ex.id), QtWidgets.QAbstractItemView.OnItem)
check("dropped back on the extrusion: inside it again", not sk.shared
      and row(sk.id).parent() is row(ex.id))
drag(row(sk.id), None, QtWidgets.QAbstractItemView.OnViewport)
check("let go of below everything: shared too", sk.shared)

print()
print("FAILED: %s" % FAILS if FAILS else "ALL PASSED")
sys.exit(1 if FAILS else 0)
