"""Picking a part of an assembly recolours its edges and draws nothing
anew, and looks just as it did when the whole assembly was shown again."""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import harness  # noqa: E402,F401
from PySide6 import QtCore, QtGui, QtWidgets  # noqa: E402

app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
from inventcraft.core.document import Document  # noqa: E402
from inventcraft.core.features import PrimitiveFeature  # noqa: E402
from inventcraft.ui.main_window import MainWindow  # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if extra and not cond else ""))
    if not cond:
        FAILS.append(name)


def pump(ms=150):
    loop = QtCore.QEventLoop()
    QtCore.QTimer.singleShot(ms, loop.quit)
    loop.exec()


WORK = tempfile.mkdtemp(prefix="ic_marks_")
part = Document()
part.add_feature(PrimitiveFeature(kind="box", a="40", b="30", c="20"))
part.rebuild()
path = os.path.join(WORK, "Block.icpart")
part.save(path)

win = MainWindow()
win.resize(1200, 800)
win.show()
win.new_assembly(prompt=False)
doc, ui, vp = win.assembly, win.assembly_ui, win.viewport
for i in range(3):
    occ = doc.place(path, "Block")
    occ.placement.position = [i * 60.0, 0.0, 0.0]
    occ.grounded = True
doc.rebuild()
ui.browser.refresh()
ui.show_components(keep_camera=False)
vp.set_view("iso")
vp.fit_all()
pump(900)
ids = [o.id for o in doc.occurrences]


def picture():
    vp.finish_animation()
    vp.context.ClearDetected(False)
    vp.view.Redraw()
    where = os.path.join(WORK, "p.png")
    vp.grab_image(where)
    return QtGui.QImage(where).convertToFormat(QtGui.QImage.Format_RGB32)


def unlike(a, b):
    """How many of the pixels, one in nine looked at, differ to the eye."""
    n = 0
    for y in range(0, a.height(), 3):
        for x in range(0, a.width(), 3):
            p, q = QtGui.QColor(a.pixel(x, y)), QtGui.QColor(b.pixel(x, y))
            n += max(abs(p.red() - q.red()), abs(p.green() - q.green()),
                     abs(p.blue() - q.blue())) > 40
    return n


plain = picture()
bodies = {i: vp._component_ais[i] for i in ids}
full = []
real = ui.show_components
ui.show_components = lambda *a, **k: (full.append(1), real(*a, **k))


def pick(i):
    ui.browser.select_occurrences([i])
    ui._occurrence_selected(i)
    pump()
    return picture()


first = pick(ids[0])
check("nothing drawn anew", not full and all(
    vp._component_ais[i] is bodies[i] for i in ids))
check("the picked one shows it", unlike(first, plain) > 60,
      unlike(first, plain))
real()
pump()
check("as it did when all of it was drawn again",
      unlike(first, picture()) < 15, unlike(first, picture()))
second = pick(ids[1])
check("the next one instead", unlike(second, first) > 60
      and vp._component_marked == {ids[1]}, vp._component_marked)
real()
pump()
check("and the first back as it was", unlike(second, picture()) < 15,
      unlike(second, picture()))
vp.mark_components([])
pump()
check("none picked is the plain assembly", unlike(plain, picture()) < 15,
      unlike(plain, picture()))
if len(sys.argv) > 1:
    second.save(sys.argv[1])

print()
print("all passed" if not FAILS else "%d FAILED: %s" % (len(FAILS), FAILS))
sys.stdout.flush()
os._exit(1 if FAILS else 0)
