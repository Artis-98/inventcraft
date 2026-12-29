"""Place Component: the part hangs on the pointer until the click, as in
Inventor. More clicks place more, each a step of its own; Esc or a right
click ends it and leaves nothing behind."""
import math
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import harness  # noqa: E402,F401

from PySide6 import QtCore, QtGui, QtWidgets  # noqa: E402

from inventcraft.core import kernel  # noqa: E402
from inventcraft.core.document import Document  # noqa: E402
from inventcraft.core.features import PrimitiveFeature  # noqa: E402

FAILS = []
WORK = tempfile.mkdtemp(prefix="ic_carry_")


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + ascii(extra)) if extra != "" and not cond else ""),
          flush=True)
    if not cond:
        FAILS.append(name)


def part(name, a, b, c):
    doc = Document()
    doc.add_feature(PrimitiveFeature(kind="box", a=a, b=b, c=c))
    doc.rebuild()
    path = os.path.join(WORK, name + ".icpart")
    doc.save(path)
    return path


PLATE, PEG = part("plate", "100", "60", "10"), part("peg", "20", "20", "10")

from inventcraft.ui.main_window import MainWindow  # noqa: E402

app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)


def pump(ms=200):
    end = QtCore.QTime.currentTime().addMSecs(ms)
    while QtCore.QTime.currentTime() < end:
        app.processEvents()


win = MainWindow()
win.resize(1400, 900)
win.show()
pump(500)
win.new_assembly()
pump(300)
ui, vp, asm = win.assembly_ui, win.viewport, win.assembly


def place(*files):
    QtWidgets.QFileDialog.getOpenFileNames = staticmethod(
        lambda *a, **k: (list(files), ""))
    ui.place_component()
    pump()


def mouse(kind, spot, button=QtCore.Qt.NoButton, held=None):
    at = QtCore.QPointF(*spot)
    app.sendEvent(vp, QtGui.QMouseEvent(
        kind, at, vp.mapToGlobal(at), button,
        button if held is None else held, QtCore.Qt.NoModifier))


def move(spot):
    mouse(QtCore.QEvent.MouseMove, spot)


def click(spot, button=QtCore.Qt.LeftButton, slide=0):
    mouse(QtCore.QEvent.MouseButtonPress, spot, button)
    mouse(QtCore.QEvent.MouseButtonRelease, (spot[0] + slide, spot[1]),
          button, QtCore.Qt.NoButton)
    pump()


def middle(occurrence):
    b = kernel.bounding_box(occurrence.placed())
    return tuple((b[i] + b[i + 3]) / 2.0 for i in range(3))


def under(occurrence, spot):
    x, y = vp.project(middle(occurrence))
    return math.hypot(x - spot[0], y - spot[1]) < 3


print("the first part of an assembly")
place(PLATE)
check("stands on the origin, grounded, without a click",
      len(asm.occurrences) == 1 and asm.occurrences[0].grounded
      and asm.occurrences[0].placement.position == [0.0, 0.0, 0.0])
check("and one more hangs on the pointer", ui._carried is not None)
win._on_escape()
check("until Esc", ui._carried is None and len(asm.occurrences) == 1)

print("the next one")
place(PEG)
w, h = vp.width(), vp.height()
A, B, D = (w * 0.3, h * 0.35), (w * 0.62, h * 0.7), (w * 0.4, h * 0.75)
move(A)
check("hangs there and is not in the assembly yet",
      ui._carried is not None and len(asm.occurrences) == 1
      and len(ui._carried._shown) == 1)
check("it is under the pointer", under(ui._carried.parts[0], A))
move(B)
check("and goes with it", under(ui._carried.parts[0], B))
click(B)
check("the click places it there", len(asm.occurrences) == 2
      and under(asm.occurrences[1], B) and not asm.occurrences[1].grounded)
click(D)
check("another click, another one", len(asm.occurrences) == 3
      and under(asm.occurrences[2], D))
click(A, slide=60)
check("a drag is not a click", len(asm.occurrences) == 3)
menus = []
win.viewport.context_menu_requested.connect(menus.append)
click(A, QtCore.Qt.RightButton)
check("a right click ends it, with no menu and nothing more placed",
      ui._carried is None and not menus and len(asm.occurrences) == 3)
move(A)
check("nothing hangs there any more", ui._carried is None)
win.undo()
pump()
check("undo takes back one click", len(asm.occurrences) == 2)
win.undo()
pump()
check("and the one before", len(asm.occurrences) == 1)

print("what ends it")
place(PEG)
move(A)
win._on_escape()
check("Esc, and undo has nothing of it", ui._carried is None
      and len(asm.occurrences) == 1)
place(PEG)
ui.begin_tool("move")
pump()
check("another command", ui._carried is None, ui._carried)
ui.begin_tool(None)
place(PEG)
move(A)
rig = win.session.active
win.new_document(prompt=False)
pump(400)
check("another document in front", ui._carried is None)
win.activate(rig)
pump(400)
asm = win.assembly
place(PLATE, PEG)
move(A)
click(A)
check("two files hang together and are placed together",
      len(asm.occurrences) == 3, len(asm.occurrences))
one, two = (o.placement.position for o in asm.occurrences[1:])
check("beside each other", abs(one[0] - two[0]) > 60 - 1e-6, (one, two))
win.undo()
pump()
check("as one step", len(asm.occurrences) == 1)
ui.close_dialogs()
place(PEG)
os.remove(PEG)
said = []
QtWidgets.QMessageBox.warning = staticmethod(lambda *a, **k: said.append(a))
click(A)
check("a file gone meanwhile: it says so and ends", said
      and ui._carried is None and len(asm.occurrences) == 1)
win.assembly.modified = False
win.close()

print("FAILED: %s" % FAILS if FAILS else "ALL PASSED")
sys.stdout.flush()
os._exit(1 if FAILS else 0)
