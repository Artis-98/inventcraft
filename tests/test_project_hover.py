"""Project Geometry lights up what a click would take before it is
clicked (GitHub #38): a model edge by the view's own pre-highlight, and a
line of another sketch on show by the window, which the view cannot
pick."""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402,F401

os.environ.setdefault("INVENTCRAFT_SETTINGS_ORG", "IITEG-tests")

from PySide6 import QtCore, QtWidgets                              # noqa: E402

from inventcraft.core.features import PrimitiveFeature                   # noqa: E402
from inventcraft.ui.main_window import MainWindow                        # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if extra and not cond else ""))
    if not cond:
        FAILS.append(name)


app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
win = MainWindow()
win.resize(1400, 900)
win.show()
app.processEvents()
ed = win.editor
vp = win.viewport


def settle(ms=400):
    loop = QtCore.QEventLoop()
    QtCore.QTimer.singleShot(ms, loop.quit)
    loop.exec()


win.new_document(prompt=False)
win.document.add_feature(PrimitiveFeature(kind="box", a="40", b="30",
                                          c="10"))
win.rebuild()
settle(400)
# a sketch with a line well away from the box, left on show
win.start_sketch_on_plane("XY")
settle(800)
ed.sketch.add_line((80.0, 0.0), (180.0, 0.0))
ed.render()
win.finish_sketch()
settle(300)

win.start_sketch_on_plane("XY")
settle(800)
win.project_geometry()
vp.set_view("iso")
vp.fit_all()
settle(400)

print("a model edge: the view's own pre-highlight")
x, y = vp.project((20.0, 0.0, 10.0))
vp._detect(x, y)
check("the box's edge is found under the pointer",
      vp.context.HasDetected() and vp.context.HasDetectedShape())
win._hover_neighbour_edge(x, y)
check("and the window adds no second highlight of its own",
      win._hovered_edge is None)

print("a line of the other sketch")
x, y = vp.project((130.0, 0.0, 0.0))
vp._detect(x, y)
win._hover_neighbour_edge(x, y)
check("is lit up under the pointer", win._hovered_edge is not None)
check("and drawn", vp._hover_ais is not None)

print("empty space")
x, y = vp.project((130.0, 300.0, 0.0))
vp._detect(x, y)
win._hover_neighbour_edge(x, y)
check("puts it out", win._hovered_edge is None and vp._hover_ais is None)

print("another tool")
x, y = vp.project((130.0, 0.0, 0.0))
ed.set_tool("line")
win._hover_neighbour_edge(x, y)
check("lights nothing", win._hovered_edge is None)

print("the tree while projecting")
ed.set_tool("project")
win._tree_hovered("axis", "X")
check("an origin axis under the pointer in the tree is drawn",
      bool(win._tree_pick_drawn) or vp.show_origin)
win._tree_hovered("", "")
check("and put out after", not win._tree_pick_drawn)

print()
print("FAILED: %s" % FAILS if FAILS else "ALL PASSED")
sys.exit(1 if FAILS else 0)
