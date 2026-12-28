"""Ctrl and a drag from the assembly's tree to the view places another of
the component where it is let go; Ctrl and a click still picks one more."""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import harness  # noqa: E402,F401

from PySide6 import QtCore, QtWidgets                               # noqa: E402
from PySide6.QtTest import QTest                                    # noqa: E402

app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
from inventcraft.core.document import Document                      # noqa: E402
from inventcraft.core.features import PrimitiveFeature              # noqa: E402
from inventcraft.ui.main_window import MainWindow                   # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if extra != "" and not cond else ""),
          flush=True)
    if not cond:
        FAILS.append(name)


folder = tempfile.mkdtemp(prefix="ic_ctrl_")
part = Document()
part.add_feature(PrimitiveFeature(kind="box", a="20", b="20", c="20"))
part.rebuild()
path = part.save(os.path.join(folder, "Plate.icpart"))
win = MainWindow()
win.resize(1300, 850)
win.show()
win.new_assembly(prompt=False)
for _ in range(2):
    win.assembly_ui.place_library_file(path)
ui, vp, tree = win.assembly_ui, win.viewport, win.assembly_ui.browser
one, two = win.assembly.occurrences
for o, x in ((one, 0.0), (two, 60.0)):
    o.grounded = False
    o.placement.position = (x, 0.0, 0.0)
ui.rebuild()
vp.fit_all()
QTest.qWait(400)


def spot(oid):
    """The middle of where a component is on the screen."""
    seen = [(x, y) for x in range(0, vp.width(), 12)
            for y in range(0, vp.height(), 12)
            if vp.component_under(x, y) == oid]
    assert seen, "component %d is not in sight" % oid
    return QtCore.QPoint(sum(p[0] for p in seen) // len(seen),
                         sum(p[1] for p in seen) // len(seen))


L, NONE = QtCore.Qt.LeftButton, QtCore.Qt.NoModifier
at = {o.id: spot(o.id) for o in (one, two)}


def press(oid):
    QTest.mousePress(vp, L, NONE, at[oid])


def move(oid, dx):
    app.sendEvent(vp, __import__("PySide6.QtGui", fromlist=["x"]).QMouseEvent(
        QtCore.QEvent.MouseMove, QtCore.QPointF(at[oid] + QtCore.QPoint(dx, 0)),
        QtCore.QPointF(vp.mapToGlobal(at[oid] + QtCore.QPoint(dx, 0))),
        QtCore.Qt.NoButton, L, NONE))
    QTest.qWait(30)


def release(oid, dx):
    QTest.mouseRelease(vp, L, NONE, at[oid] + QtCore.QPoint(dx, 0))
    QTest.qWait(150)


def lit():
    return (sorted(set(vp.selected_components())),
            sorted(tree.selected_occurrence_ids()),
            sorted(vp._component_marked))


from PySide6 import QtGui                                           # noqa: E402
from inventcraft.ui import assembly_browser as ab                   # noqa: E402

CTRL = QtCore.Qt.ControlModifier
taken = []


class Drag(QtGui.QDrag):
    """A drag that is told where it ends instead of following the mouse."""

    def exec(self, *_a):
        taken.append(self.mimeData())
        return QtCore.Qt.CopyAction


ab.QtGui.QDrag, real = Drag, QtGui.QDrag


def row(o):
    item = tree._find_tree_item(ab.ROLE_KIND, ab.ROLE_ID, "occurrence", o.id)
    r = tree.visualItemRect(item)
    return QtCore.QPoint(r.left() + 40, r.center().y())


def pull(o):
    a = row(o)
    QTest.mousePress(tree.viewport(), L, CTRL, a)
    b = a + QtCore.QPoint(60, 0)
    app.sendEvent(tree.viewport(), QtGui.QMouseEvent(
        QtCore.QEvent.MouseMove, QtCore.QPointF(b),
        QtCore.QPointF(tree.viewport().mapToGlobal(b)),
        QtCore.Qt.NoButton, L, CTRL))
    QTest.mouseRelease(tree.viewport(), L, CTRL, b)


class Drop:
    """What the window is told of a drag over it."""

    def __init__(self, mime, at, kind=QtCore.QEvent.Drop):
        self.mime, self.at, self.kind, self.ok = mime, at, kind, None

    def mimeData(self): return self.mime                # noqa: E704
    def position(self): return QtCore.QPointF(self.at)  # noqa: E704
    def source(self): return tree                       # noqa: E704
    def type(self): return self.kind                    # noqa: E704
    def setDropAction(self, _a): pass                   # noqa: E704
    def setAccepted(self, on): self.ok = on             # noqa: E704
    def accept(self): self.ok = True                    # noqa: E704
    def ignore(self): self.ok = False                   # noqa: E704


def over(x, y):
    return vp.mapTo(win, QtCore.QPoint(x, y))


doc = win.assembly
QTest.mouseClick(tree.viewport(), L, NONE, row(one))
QTest.mouseClick(tree.viewport(), L, CTRL, row(two))
check("Ctrl and a click picks one more",
      sorted(tree.selected_occurrence_ids()) == [one.id, two.id],
      tree.selected_occurrence_ids())
check("and drags nothing", not taken)
QTest.mouseClick(tree.viewport(), L, CTRL, row(two))
check("again lets it go", tree.selected_occurrence_ids() == [one.id],
      tree.selected_occurrence_ids())

two.grounded = True
two.placement.rotation = [0.0, 0.0, 0.5]
ui.rebuild()
pull(two)
check("Ctrl and a pull drags it", len(taken) == 1, taken)
x, y = vp.width() // 2, vp.height() // 4
move_to = Drop(taken[0], over(x, y), QtCore.QEvent.DragMove)
win.dragMoveEvent(move_to)
check("the view takes it", move_to.ok is True)
beside = Drop(taken[0], QtCore.QPoint(5, 5), QtCore.QEvent.DragMove)
win.dragMoveEvent(beside)
check("the rest of the window does not", beside.ok is False)
before = [list(o.placement.position) for o in doc.occurrences]
win.dropEvent(Drop(taken[0], over(x, y)))
QTest.qWait(400)
check("one more is placed", len(doc.occurrences) == 3, len(doc.occurrences))
new = doc.occurrences[-1]
check("of the same file", doc.component_path(new) == doc.component_path(two))
check("under the pointer", vp.component_under(x, y) == new.id,
      vp.component_under(x, y))
check("turned as the one it came from",
      list(new.placement.rotation) == [0.0, 0.0, 0.5],
      new.placement.rotation)
check("free to move, whatever the first was", not new.grounded)
check("the others stay", before == [list(o.placement.position)
                                    for o in doc.occurrences[:2]])
check("and it is the one selected",
      tree.selected_occurrence_ids() == [new.id])
win.undo()
QTest.qWait(100)
check("one undo takes it away", len(win.assembly.occurrences) == 2)

print("ALL PASS" if not FAILS else "FAILED: %s" % FAILS, flush=True)
os._exit(1 if FAILS else 0)
