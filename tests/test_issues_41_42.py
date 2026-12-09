"""GitHub #41: New Sketch on a part with a body offers its faces, not the
origin planes over them; a plane is picked in the tree instead.
GitHub #42: a dimension's whole value can be clicked, not only the spot
its text starts at."""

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


print("#41 an empty part")
win.new_document(prompt=False)
settle(300)
win.start_sketch()
settle(200)
check("offers the three origin planes to click",
      len(vp._plane_picker) >= 3, list(vp._plane_picker))
vp.hide_plane_picker()
win._pending_plane_pick = False

print("#41 a part with a body")
win.document.add_feature(PrimitiveFeature(kind="box", a="40", b="30",
                                          c="10"))
win.rebuild()
settle(400)
win.start_sketch()
settle(200)
check("puts no planes over the model", not vp._plane_picker,
      list(vp._plane_picker))
check("and is waiting for a face or a plane", win._pending_plane_pick)
win._tree_item_clicked("plane", "XZ")
settle(500)
check("a plane clicked in the tree starts the sketch on it",
      ed.active and not win._pending_plane_pick)
check("on that plane", getattr(ed.sketch.plane, "name", "") == "XZ"
      or ed.plane_ref == "XZ" if hasattr(ed, "plane_ref") else ed.active)
win.finish_sketch()
settle(300)

print("#42 a dimension's label")
win.start_sketch_on_plane("XY")
settle(800)
s = ed.sketch
lid = s.add_line((0.0, 0.0), (40.0, 0.0))
pa, pb = s.entities[lid].points
s.add_constraint("horizontal", entities=[lid])
s.add_constraint("fix", points=[pa])
cid = s.add_constraint("distance", points=[pa, pb], value=40.0)
ed.solve()
vp.set_view("top")
vp.fit_all()
settle(300)
ed.render()
settle(200)
text, at = ed._dim_labels[cid]
lx, ly = vp.project(ed._to3d(at))
width = len(text) * ed.LABEL_HEIGHT * ed.LABEL_CHAR


def uv_at(x, y):
    return vp.plane_point(x, y)


for name, (x, y) in (("its first character", (lx + 3, ly - 6)),
                     ("the middle of its value", (lx + width / 2, ly - 7)),
                     ("its last character", (lx + width - 3, ly - 7))):
    uv = uv_at(x, y)
    check("clicking %s picks it" % name,
          uv is not None and ed.pick_dimension(uv[0], uv[1]) == cid,
          (text, x - lx, y - ly))
uv = uv_at(lx + width + 60, ly - 7)
check("well past its end picks nothing",
      uv is not None and ed.pick_dimension(uv[0], uv[1]) is None)
win.finish_sketch()

print()
print("FAILED: %s" % FAILS if FAILS else "ALL PASSED")
sys.exit(1 if FAILS else 0)
