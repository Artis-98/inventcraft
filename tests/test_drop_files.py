"""Parts dragged from the Explorer onto the window are placed in the
assembly that is open, where they are let go of (run hidden)."""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import harness  # noqa: E402,F401

from PySide6 import QtCore, QtGui, QtWidgets                        # noqa: E402

app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
from inventcraft.core import kernel                                 # noqa: E402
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


def pump(n=10):
    for _ in range(n):
        app.processEvents()


folder = tempfile.mkdtemp(prefix="ic_drop_")


def part(name, size):
    doc = Document()
    doc.add_feature(PrimitiveFeature(kind="box", a=str(size), b=str(size),
                                     c=str(size)))
    doc.rebuild()
    path = os.path.join(folder, name)
    return doc.save(path)


one, two, three = (part("One.icpart", 40), part("Two.icpart", 10),
                   part("Three.icpart", 10))
other = os.path.join(folder, "notes.txt")
with open(other, "w") as f:
    f.write("not a part")

win = MainWindow()
win.resize(1400, 900)
win.show()
pump()


def drag(paths, over, at=None):
    """Files over a widget, and let go of there: whether they were taken."""
    mime = QtCore.QMimeData()
    mime.setUrls([QtCore.QUrl.fromLocalFile(p) for p in paths])
    at = at if at is not None else over.rect().center()
    enter = QtGui.QDragEnterEvent(at, QtCore.Qt.CopyAction, mime,
                                  QtCore.Qt.LeftButton, QtCore.Qt.NoModifier)
    enter.ignore()
    app.sendEvent(over, enter)
    if not enter.isAccepted():
        return False
    drop = QtGui.QDropEvent(QtCore.QPointF(at), QtCore.Qt.CopyAction, mime,
                            QtCore.Qt.LeftButton, QtCore.Qt.NoModifier)
    app.sendEvent(over, drop)
    pump(20)
    return drop.isAccepted()


view = win.viewport
win.new_document(prompt=False)
pump()
check("a part being modelled takes none", not drag([one], view))
win.new_assembly(prompt=False)
pump()
doc = win.assembly
check("nor does an assembly take what is no part", not drag([other], view))
check("a part dropped on the view is taken", drag([one], view))
check("and placed, grounded on the origin as the first one is",
      len(doc.occurrences) == 1 and doc.occurrences[0].grounded
      and doc.occurrences[0].placement.position == [0.0, 0.0, 0.0],
      doc.occurrences)

spot = QtCore.QPoint(int(view.width() * 0.7), int(view.height() * 0.35))
span = view.view_span()
check("two more, and a file that is not one",
      drag([two, other, three], view, spot) and len(doc.occurrences) == 3,
      [o.name for o in doc.occurrences])
b = kernel.bounding_box(doc.occurrences[1].placed())
x, y = view.project(tuple((b[i] + b[i + 3]) / 2.0 for i in range(3)))
check("the first of them lies under the pointer",
      abs(x - spot.x()) <= 2 and abs(y - spot.y()) <= 2, (x, y, spot))
check("  on the ground", abs(b[2]) < 1e-6, b)
c = kernel.bounding_box(doc.occurrences[2].placed())
check("the next beside it, not inside", c[0] > b[3] or c[3] < b[0], (b, c))
check("the view stays as it was", abs(view.view_span() - span) < 1e-6)
win.undo()
pump()
check("one Undo takes both away", len(win.assembly.occurrences) == 1,
      len(win.assembly.occurrences))
tree = win.assembly_ui.browser if hasattr(win.assembly_ui, "browser") else None
if tree is not None:
    check("the tree takes them too", drag([two], tree.viewport())
          and len(win.assembly.occurrences) == 2)

win.show_start_page()
pump()
count = len(win.assembly.occurrences)
check("Home takes none for an assembly that is out of sight",
      not drag([two], win.start_page)
      and len(win.assembly.occurrences) == count)

print("ALL PASS" if not FAILS else "FAILED: %s" % FAILS, flush=True)
os._exit(1 if FAILS else 0)
