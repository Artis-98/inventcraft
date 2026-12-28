"""The eye in front of a component in the assembly's tree hides and shows
it, and Show All Components on the top row brings all back (run hidden)."""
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
from inventcraft.ui import assembly_browser as ab                   # noqa: E402
from inventcraft.ui.main_window import MainWindow                   # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if extra != "" and not cond else ""),
          flush=True)
    if not cond:
        FAILS.append(name)


folder = tempfile.mkdtemp(prefix="ic_eye_")
part = Document()
part.add_feature(PrimitiveFeature(kind="box", a="20", b="20", c="20"))
part.rebuild()
path = part.save(os.path.join(folder, "Plate.icpart"))
win = MainWindow()
win.resize(1300, 850)
win.show()
win.new_assembly(prompt=False)
for _ in range(3):
    win.assembly_ui.place_library_file(path)
QTest.qWait(300)
doc, tree = win.assembly, win.assembly_ui.browser
occs = doc.occurrences
occs[0].grounded = True
win.assembly_ui.rebuild()
QTest.qWait(200)
opened = []
tree.occurrence_activated.disconnect()
tree.occurrence_activated.connect(opened.append)


def row(o):
    return tree._find_tree_item(ab.ROLE_KIND, ab.ROLE_ID, "occurrence", o.id)


def eye(o):
    r = tree.visualItemRect(row(o))
    return QtCore.QPoint(r.left() + ab.DOT // 2, r.center().y())


def click(o):
    QTest.mouseClick(tree.viewport(), QtCore.Qt.LeftButton,
                     QtCore.Qt.NoModifier, eye(o))
    QTest.qWait(100)


def showing():
    return [o.visible for o in occs]


def on_screen():
    return sorted(win.viewport._component_ais)


click(occs[1])
check("a click hides it", showing() == [True, False, True], showing())
check("in the view too", occs[1].id not in on_screen(), on_screen())
check("and picks nothing", not tree.selected_occurrence_ids())
click(occs[1])
check("another shows it", all(showing()), showing())
click(occs[0])
check("a grounded one, which has no dot, has its eye",
      showing() == [False, True, True], showing())
tree._entered(row(occs[2]), 0)
QTest.qWait(50)
over = tree.grab().toImage()
if len(sys.argv) > 1:
    over.save(sys.argv[1])
tree.leaveEvent(QtCore.QEvent(QtCore.QEvent.Leave))
QTest.qWait(50)
check("the pointer on the row makes its dot an eye",
      tree.grab().toImage() != over)
tree.select_occurrences([occs[1].id, occs[2].id])
click(occs[1])
check("one of several picked: all of them", not any(showing()), showing())
QTest.mouseDClick(tree.viewport(), QtCore.Qt.LeftButton,
                  QtCore.Qt.NoModifier, eye(occs[0]))
QTest.qWait(100)
check("a double click on it opens nothing", not opened, opened)

menus = []
ab.show_tree_menu = lambda menu, *_a: menus.append(menu)
root = tree.topLevelItem(0)
for o in occs:
    o.visible = False
tree._menu(tree.visualItemRect(root).center())
every = next(a for a in menus[-1].actions()
             if a.text() == "Show All Components")
check("Show All Components on the top row", every.isEnabled())
every.trigger()
QTest.qWait(100)
check("shows them all", all(showing()) and len(on_screen()) == 3,
      (showing(), on_screen()))
tree.clearSelection()
win.viewport.clear_selection()
win.assembly_ui.isolate(occs[1].id)
QTest.qWait(100)
check("one isolated", on_screen() == [occs[1].id], on_screen())
tree._menu(tree.visualItemRect(tree.topLevelItem(0)).center())
next(a for a in menus[-1].actions()
     if a.text() == "Show All Components").trigger()
QTest.qWait(100)
check("it ends an Isolate too", len(on_screen()) == 3, on_screen())

print("the pencil")
o = occs[1]
index = tree.indexFromItem(row(o))
QTest.mouseClick(tree.viewport(), QtCore.Qt.LeftButton,
                 QtCore.Qt.NoModifier, tree.pencil_rect(index).center())
QTest.qWait(100)
check("opens its component in place", opened == [o.id], opened)
tree.active = o.id
check("and the one being edited has none",
      tree.pencil_rect(index).isNull())
tree.active = None

print("the origin")


def of(kind, key=None):
    it = QtWidgets.QTreeWidgetItemIterator(tree)
    while it.value():
        item = it.value()
        if item.data(0, ab.ROLE_KIND) == kind and (
                key is None or item.data(0, ab.ROLE_ID) == key):
            return item
        it += 1


def click_row(kind, key=None):
    item = of(kind, key)
    parent = item.parent()
    while parent is not None:
        parent.setExpanded(True)
        parent = parent.parent()
    r = tree.visualItemRect(item)
    QTest.mouseClick(tree.viewport(), QtCore.Qt.LeftButton,
                     QtCore.Qt.NoModifier,
                     QtCore.QPoint(r.left() + 6, r.center().y()))
    QTest.qWait(100)


check("hidden to begin with", of("origin").data(0, ab.ROLE_HIDDEN))
click_row("origin")
check("its eye shows the three planes", not tree.hidden_planes,
      tree.hidden_planes)
click_row("plane", "XZ")
check("a plane's hides that one", tree.hidden_planes == {"XZ"},
      tree.hidden_planes)
click_row("origin")
check("and the origin's hides the rest",
      tree.hidden_planes == {"XY", "XZ", "YZ"}, tree.hidden_planes)
click_row("occurrence_origin", occs[2].id)
check("a component's origin too", len(tree.shown_origins) == 6,
      tree.shown_origins)
if len(sys.argv) > 1:
    tree._entered(row(occs[1]), 0)
    QTest.qWait(50)
    tree.grab().save(sys.argv[1])

# the pin of a grounded component is a push pin, not a dot: a wide cap, a
# narrower neck and a wide collar along its axis, the needle down to its point
from inventcraft.ui import icons  # noqa: E402
import math  # noqa: E402
for ratio in (1, 2):
    img = icons.pinned("doc_part").pixmap(
        QtCore.QSize(16, 16), ratio).toImage()
    lean, tip, k = math.radians(42), (6.4, 15.4), 0.86

    def red(up, side):
        x = tip[0] + k * (up * math.sin(lean) + side * math.cos(lean))
        y = tip[1] - k * (up * math.cos(lean) - side * math.sin(lean))
        c = img.pixelColor(int(x * ratio), int(y * ratio))
        return c.alpha() > 120 and c.red() > c.green() + 60 \
            and c.red() > c.blue() + 60 and c.green() < 130

    def wide(up):
        return sum(red(up, i / 10) for i in range(-60, 61)) / 10
    check("a pin at %d00 percent: collar wider than neck" % ratio,
          wide(6.2) > wide(9.0) + 1, (wide(6.2), wide(9.0)))
    check("  and a needle below it, not red", wide(2.0) == 0 and
          img.pixelColor(int(8 * ratio), int(13.7 * ratio)).alpha() > 60,
          wide(2.0))

print("ALL PASS" if not FAILS else "FAILED: %s" % FAILS, flush=True)
os._exit(1 if FAILS else 0)
