"""The right click on a component in the view offers what Inventor's does,
in its order, and each entry does what it says."""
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


folder = tempfile.mkdtemp(prefix="ic_menu_")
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


doc = win.assembly


def menu_of(o):
    vp.clear_selection()
    vp._detect(at[o.id].x(), at[o.id].y())
    vp.context.SelectDetected()
    vp.selection_changed.emit()
    menu = QtWidgets.QMenu()
    ui.context_menu(menu)
    return menu


held = []                  # a menu let go takes its entries with it


def entry(menu, words):
    return next((a for a in menu.actions() if a.text() == words), None)


def do(o, words):
    held.append(menu_of(o))
    entry(held[-1], words).trigger()
    QTest.qWait(80)


menu = menu_of(two)
said = [a.text() for a in menu.actions() if a.text()]
order = ["Edit in Place", "Open in New Tab", "Open File Location", "Copy File Path", "Copy", "Paste", "Delete",
         "Isolate", "Undo Isolate", "Free Move", "Free Rotate",
         "Component", "Visible", "Grounded", "Transparent", "Suppressed",
         "icProperties..."]
check("all there, in Inventor's order",
      [w for w in said if w in order] == order, said)
check("nothing isolated, nothing to undo",
      not entry(menu, "Undo Isolate").isEnabled())
check("nothing holds it, no relationships to show",
      not entry(menu, "Show Relationships").isEnabled())

do(two, "Copy File Path")
check("the path of its file", os.path.normcase(app.clipboard().text())
      == os.path.normcase(os.path.abspath(path)), app.clipboard().text())
do(two, "Transparent")
menu = menu_of(two)
check("transparent", two.transparent
      and entry(menu, "Transparent").isChecked())
do(two, "Transparent")
do(two, "Isolate")
check("isolated", sorted(vp._component_ais) == [two.id])
do(two, "Undo Isolate")
check("and back", sorted(vp._component_ais) == [one.id, two.id])
do(two, "Free Move")
check("Free Move", ui.tool == "move")
win.toggle_component_tool(None)
do(two, "Free Rotate")
check("Free Rotate", ui.tool == "rotate")
win.toggle_component_tool(None)
tree.clearSelection()
menu = menu_of(two)
tree.clearSelection()
entry(menu, "Find in Browser").trigger()
check("found in the tree", tree.selected_occurrence_ids() == [two.id])
print("on its row in the tree")
from inventcraft.ui import assembly_browser as ab                   # noqa: E402

ab.show_tree_menu = lambda m, *_a: held.append(m)
row = tree._find_tree_item(ab.ROLE_KIND, ab.ROLE_ID, "occurrence", two.id)
tree._menu(tree.visualItemRect(row).center())
menu = held[-1]
listed = [a.text() for a in menu.actions() if a.text()]
check("the same, in the same order", [w for w in listed if w in order]
      == [w for w in order if w != "Paste"], listed)
check("Find in Window for Find in Browser, and its name",
      "Find in Window" in listed and "Rename" in " ".join(listed)
      and "Find in Browser" not in listed and "Paste" not in listed, listed)
entry(menu, "Find in Window").trigger()
QTest.qWait(80)
check("brings it to the middle of the view", vp.component_under(
    vp.width() // 2, vp.height() // 2) == two.id)
vp.fit_all()
QTest.qWait(80)

print("copies")
do(two, "Copy")
menu = menu_of(two)
check("copied, Paste is offered", entry(menu, "Paste").isEnabled())
do(two, "Paste")
check("and pasted", len(win.assembly.occurrences) == 3,
      len(win.assembly.occurrences))
win.undo()
QTest.qWait(80)
one, two = win.assembly.occurrences
menu = menu_of(one)
tree.select_occurrences([one.id, two.id])
menu = QtWidgets.QMenu()
ui.context_menu(menu)
entry(menu, "Visible").trigger()
QTest.qWait(80)
check("Visible is for all that are selected",
      not one.visible and not two.visible, (one.visible, two.visible))

print("ALL PASS" if not FAILS else "FAILED: %s" % FAILS, flush=True)
os._exit(1 if FAILS else 0)
