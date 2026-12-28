"""Constrain opens as one window, with nothing flashed up before it, and a
face picked in it is filled with its colour, not only outlined."""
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


folder = tempfile.mkdtemp(prefix="ic_constrain_")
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


class Seen(QtCore.QObject):
    """Every window that comes up."""

    def __init__(self):
        super().__init__()
        self.windows = []

    def eventFilter(self, thing, event):                # noqa: N802
        if event.type() == QtCore.QEvent.Show \
                and isinstance(thing, QtWidgets.QWidget) and thing.isWindow():
            self.windows.append(type(thing).__name__)
        return False


seen = Seen()
app.installEventFilter(seen)
for name, open_it in (("PlaceDialog", ui.constrain),
                      ("PlaceDialog", ui.assemble),
                      ("JointDialog", ui.joint)):
    seen.windows.clear()
    open_it()
    QTest.qWait(200)
    check("one window and no other: %s" % open_it.__name__,
          seen.windows == [name], seen.windows)
    if open_it.__name__ != "joint":
        ui.dialog.cancel()
ui.dialog.cancel()
QTest.qWait(100)


def top(oid):
    """A pixel on the top face."""
    found = [(x, y) for x in range(0, vp.width(), 8)
             for y in range(0, vp.height(), 8)
             if vp.component_under(x, y) == oid]
    low, high = min(p[1] for p in found), max(p[1] for p in found)
    return QtCore.QPoint(sum(p[0] for p in found) // len(found),
                         low + (high - low) // 4)


def colour(at):
    path = os.path.join(folder, "view.png")
    vp.grab_image(path)
    picture = QtGui.QImage(path)
    k = picture.width() / float(vp.width())
    return QtGui.QColor(picture.pixel(int(at.x() * k), int(at.y() * k)))


ui.constrain()
QTest.qWait(200)
# beside the arrow, which starts at the middle of the face
at = top(one.id) + QtCore.QPoint(-30, 0)
plain = colour(at)
QTest.mouseClick(vp, L, NONE, at)
QTest.qWait(200)
away = QtCore.QPoint(4, vp.height() // 2)
app.sendEvent(vp, QtGui.QMouseEvent(
    QtCore.QEvent.MouseMove, QtCore.QPointF(away),
    QtCore.QPointF(vp.mapToGlobal(away)), QtCore.Qt.NoButton,
    QtCore.Qt.NoButton, NONE))
QTest.qWait(200)
if len(sys.argv) > 1:
    vp.grab_image(sys.argv[1])
now = colour(at)
check("a face was picked", ui.dialog.constraint.a.valid)
check("and is filled in blue",
      now.blue() - now.red() > plain.blue() - plain.red() + 40,
      (plain.name(), now.name()))
ui.dialog.cancel()

print("ALL PASS" if not FAILS else "FAILED: %s" % FAILS, flush=True)
os._exit(1 if FAILS else 0)
