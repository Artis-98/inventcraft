"""A component pressed and dragged straight off is the one selected, in the
view and the tree, from the first move and not only once let go."""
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


folder = tempfile.mkdtemp(prefix="ic_dragsel_")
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


press(one.id)
release(one.id, 0)
check("a click selects the first", lit() == ([one.id],) * 3, lit())
press(two.id)
check("a press alone changes nothing yet", lit() == ([one.id],) * 3, lit())
move(two.id, 30)
check("the second is selected as soon as it is pulled",
      lit() == ([two.id],) * 3, lit())
was = list(two.placement.position)
move(two.id, 50)
check("and goes on following the mouse",
      list(two.placement.position) != was, two.placement.position)
release(two.id, 50)
check("still selected once let go", lit() == ([two.id],) * 3, lit())

print("several selected")
at = {o.id: spot(o.id) for o in (one, two)}
from OCP.AIS import AIS_SelectionScheme                              # noqa: E402

vp.clear_selection()
for o in (one, two):
    vp._detect(at[o.id].x(), at[o.id].y())
    vp.context.SelectDetected(AIS_SelectionScheme.AIS_SelectionScheme_Add)
tree.select_occurrences([one.id, two.id])
check("both selected", lit()[0] == sorted([one.id, two.id]), lit())
press(one.id)
move(one.id, -30)
check("dragging one of them keeps them all",
      lit()[0] == sorted([one.id, two.id]), lit())
release(one.id, -30)

print("a click beside them")
vp.clear_selection()
tree.select_occurrences([one.id])
ui._occurrence_selected(one.id)
beside = QtCore.QPoint(8, vp.height() // 2)
check("there is nothing there", vp.component_under(8, vp.height() // 2)
      is None)
QTest.mouseClick(vp, L, QtCore.Qt.ControlModifier, beside)
QTest.qWait(100)
check("with Ctrl it keeps what is selected", lit()[1:] == ([one.id],) * 2,
      lit())
QTest.mouseClick(vp, L, NONE, beside)
QTest.qWait(100)
check("a plain one lets go of all of it", lit() == ([],) * 3, lit())
ui.constrain()
QTest.qWait(200)
tree.select_occurrences([one.id])
QTest.mouseClick(vp, L, NONE, beside)
QTest.qWait(100)
check("with a window open nothing is let go",
      tree.selected_occurrence_ids() == [one.id])
ui.dialog.cancel()

print("ALL PASS" if not FAILS else "FAILED: %s" % FAILS, flush=True)
os._exit(1 if FAILS else 0)
