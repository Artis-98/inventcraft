"""Start 2D Sketch with a flat face already picked begins on that face, as
Inventor does, rather than asking for it a second time.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402,F401

from PySide6 import QtCore, QtGui, QtWidgets                        # noqa: E402

from inventcraft.core.features import PrimitiveFeature              # noqa: E402
from inventcraft.ui.main_window import MainWindow                   # noqa: E402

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


app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
win = MainWindow()
win.resize(1200, 800)
win.show()
vp = win.viewport


def click(p, modifiers=QtCore.Qt.NoModifier):
    """A real press and release on a point of the model."""
    at = QtCore.QPointF(*vp.project(p))
    none, left = QtCore.Qt.NoButton, QtCore.Qt.LeftButton
    for kind, button, held in (
            (QtCore.QEvent.MouseMove, none, none),
            (QtCore.QEvent.MouseButtonPress, left, left),
            (QtCore.QEvent.MouseButtonRelease, left, none)):
        app.sendEvent(vp, QtGui.QMouseEvent(
            kind, at, vp.mapToGlobal(at), button, held, modifiers))
        pump(60)


def part(kind="box", **sizes):
    win.new_document(prompt=False)
    win.document.add_feature(PrimitiveFeature(kind=kind, **sizes))
    win.rebuild()
    vp.set_view("top")
    vp.fit_all()
    pump(300)
    from inventcraft.core import kernel
    b = kernel.bounding_box(win.document.shape)
    return ((b[0] + b[3]) / 2, (b[1] + b[4]) / 2, b[5])


top = part(a="40", b="30", c="20")
check("nothing picked", not vp.selected_faces())
win.start_sketch()
pump()
check("with nothing picked it asks", not win.editor.active
      and win._pending_plane_pick)
click(top)
check("and a click on a face answers", win.editor.active)
win.finish_sketch()
pump()

top = part(a="40", b="30", c="20")
click(top)
check("a face is picked", len(vp.selected_faces()) == 1,
      len(vp.selected_faces()))
win.start_sketch()
pump()
check("the sketch begins at once", win.editor.active)
if win.editor.active:
    plane = win.editor.sketch.plane
    check("on that face", abs(plane.origin[2] - top[2]) < 1e-6
          and plane.normal[2] > 0.999, (plane.origin, plane.normal))
check("and nothing is left asked for", not win._pending_plane_pick)
if win.editor.active:
    win.finish_sketch()
pump()

part(kind="cylinder", a="20", b="20")
faces = vp.selected_faces
from inventcraft.core import kernel                                 # noqa: E402
from inventcraft.core.features import plane_from_face               # noqa: E402
round_one = next(f for f in kernel.faces(win.document.shape)
                 if plane_from_face(f) is None)
vp.selected_faces = lambda: [round_one]
win.start_sketch()
vp.selected_faces = faces
pump()
check("a round face is no answer: it asks", not win.editor.active
      and win._pending_plane_pick)

print()
print("all passed" if not FAILS else "FAILED: %s" % FAILS)
sys.exit(1 if FAILS else 0)
