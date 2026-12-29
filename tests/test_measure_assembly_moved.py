"""Measure in an assembly lets go of a component that has moved: its old
numbers do not stay on show as if they were still so."""
import math
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import harness  # noqa: E402,F401
from PySide6 import QtCore, QtWidgets  # noqa: E402

from inventcraft.core import features as F  # noqa: E402
from inventcraft.core import kernel  # noqa: E402
from inventcraft.core.document import Document  # noqa: E402
from inventcraft.ui.main_window import MainWindow  # noqa: E402

FAILS = []


def check(name, ok, got=""):
    print("  %s  %s%s" % ("ok  " if ok else "FAIL", name,
                          "" if ok else "  %r" % (got,)))
    if not ok:
        FAILS.append(name)


def pump(ms=250):
    end = QtCore.QTime.currentTime().addMSecs(ms)
    while QtCore.QTime.currentTime() < end:
        app.processEvents()


app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
folder = tempfile.mkdtemp(prefix="ic_measure_")
part = Document()
part.add_feature(F.PrimitiveFeature(kind="box", a="20", b="20", c="10"))
part.rebuild()
path = part.save(os.path.join(folder, "block.icpart"))

win = MainWindow()
win.resize(1200, 800)
win.show()
pump()
win.new_assembly()
pump()
asm, ui = win.assembly, win.assembly_ui
first, second = (asm.place(path) for _ in range(2))
second.placement.position = [60.0, 0.0, 0.0]
ui.rebuild()
pump()


def top(o):
    """The component's top as a click in the view gives it."""
    whole = o.shape.Moved(o.placement.location())
    x, y, z = o.placement.position
    return min(kernel.faces(whole), key=lambda f: math.dist(
        kernel.shape_centre(f), (x + 10, y + 10, z + 10)))


win.open_measure()
pump()
m = win.measure_dialog
m.take(top(first))
m.take(top(second))
check("two tops are measured", len(m.picks) == 2)
ui.resolve()
pump()
check("solved again and nothing moved: they stay", len(m.picks) == 2)
ui.rebuild()
pump()
check("drawn again and nothing moved: they stay", len(m.picks) == 2)

asm.push_undo()
second.placement.position = [60.0, 0.0, 30.0]
ui.resolve()
pump()
check("one moved: the old numbers are gone", not m.picks,
      m.readout.toPlainText())

second = asm.occurrences[1]
m.take(top(asm.occurrences[0]))
m.take(top(second))
check("picked again", len(m.picks) == 2)
win.undo()
pump()
check("undo puts it back: gone again", not m.picks, m.readout.toPlainText())
m.close()
pump()

print("FAILED: %s" % FAILS if FAILS else "ALL PASSED")
sys.stdout.flush()
os._exit(1 if FAILS else 0)
