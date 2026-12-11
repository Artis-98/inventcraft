"""Two halves of a rectangle split by a line both extrude (GitHub #55):
with more than one region nothing is taken for you, so clicking both
takes both, wherever the line is; with one region it is taken."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402,F401

from PySide6 import QtCore, QtWidgets                              # noqa: E402

from inventcraft.core import kernel                                      # noqa: E402
from inventcraft.core.features import ExtrudeFeature, SketchFeature      # noqa: E402
from inventcraft.core.sketch import STANDARD_PLANES, Sketch              # noqa: E402
from inventcraft.ui.main_window import MainWindow                        # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + ("  " + str(extra) if extra and not cond else ""))
    if not cond:
        FAILS.append(name)


def pump(ms=120):
    loop = QtCore.QEventLoop()
    QtCore.QTimer.singleShot(ms, loop.quit)
    loop.exec()


app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
win = MainWindow()
win.resize(1200, 800)
win.show()
pump(300)


def rectangle(split=None):
    s = Sketch(STANDARD_PLANES["XY"])
    pts = [s.add_point(x, y) for x, y in ((0, 0), (100, 0), (100, 60), (0, 60))]
    for a, b in zip(pts, pts[1:] + pts[:1]):
        s.add_line_ids(a, b)
    if split is not None:
        s.add_line_ids(s.add_point(split, 0), s.add_point(split, 60))
    return s


for split in (30, 50, 50.5, 70):
    win.new_document(prompt=False)
    feature = SketchFeature()
    feature.name = "Split"
    feature.sketch = rectangle(split)
    win.document.add_feature(feature)
    win.rebuild()
    pump()
    win.new_feature(ExtrudeFeature)
    dlg = win._active_dialog
    pump()
    check("split at %g: nothing taken for you" % split,
          len(dlg.feature.profiles) == 0, len(dlg.feature.profiles))
    for region in win._profile_regions:
        dlg.on_profile_clicked(region["sketch_id"], region["centre"])
    pump()
    check("split at %g: both halves taken" % split,
          len(dlg.feature.profiles) == 2, len(dlg.feature.profiles))
    dlg.feature.distance = "10"
    dlg.accept()
    pump(200)
    shape = win.document.shape
    volume = kernel.volume(shape) if shape is not None else 0.0
    check("split at %g: the whole 100 x 60 extruded" % split,
          abs(volume - 100 * 60 * 10) < 1.0, volume)

print("one region: taken for you")
win.new_document(prompt=False)
feature = SketchFeature()
feature.name = "Plain"
feature.sketch = rectangle()
win.document.add_feature(feature)
win.rebuild()
pump()
win.new_feature(ExtrudeFeature)
dlg = win._active_dialog
pump()
check("the only region is taken", len(dlg.feature.profiles) == 1,
      len(dlg.feature.profiles))
dlg.reject()

print()
print("FAILED: %s" % FAILS if FAILS else "ALL PASSED")
sys.exit(1 if FAILS else 0)
