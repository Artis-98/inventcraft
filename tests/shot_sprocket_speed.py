"""Timing a 200 tooth sprocket in the window, step by step: the Pattern
dialog's preview, its OK, a rebuild, and where the time goes.  Not a
pass or fail test: it prints the numbers (run on the hidden desktop)."""
import cProfile
import math
import os
import pstats
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import harness  # noqa: E402,F401

os.environ.setdefault("INVENTCRAFT_SETTINGS_ORG", "IITEG-tests")
from PySide6 import QtWidgets  # noqa: E402

app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
from inventcraft.core.features import (ExtrudeFeature, PatternFeature,  # noqa
                                 SketchFeature)
from inventcraft.core.sketch import STANDARD_PLANES, Sketch  # noqa: E402
from inventcraft.ui.main_window import MainWindow  # noqa: E402

N = int(os.environ.get("TEETH", "200"))


def pump(n=6):
    for _ in range(n):
        app.processEvents()


win = MainWindow()
win.resize(1400, 900)
win.show()
pump()
win.new_document(prompt=False)
doc = win.document
R = 12.7 / (2 * math.sin(math.pi / N))
s = SketchFeature(name="Disc")
s.sketch = Sketch(STANDARD_PLANES["XY"], "Disc")
s.sketch.add_circle((0, 0), R + 4.0)
doc.add_feature(s)
e = ExtrudeFeature()
e.distance = "7"
e.profiles.add(s.id, (0, 0))
doc.add_feature(e)
g = SketchFeature(name="Gap")
g.sketch = Sketch(STANDARD_PLANES["XY"], "Gap")
g.sketch.add_circle((R, 0), 4.35)
doc.add_feature(g)
c = ExtrudeFeature()
c.distance = "20"
c.operation = "cut"
c.profiles.add(g.id, (R, 0))
doc.add_feature(c)
t = time.time()
win.rebuild()
pump()
print("disc and one gap in the window: %.2f s" % (time.time() - t))

t = time.time()
win.new_feature(PatternFeature, parents=[c.id], mode="circular")
pump()
d = win._active_dialog
print("Pattern dialog open: %.2f s" % (time.time() - t))

prof = cProfile.Profile()
for typed in ("2", "20", "200"[:len(str(N))] if N == 200 else str(N)):
    d.count1.set_text(typed)
    t = time.time()
    prof.enable()
    d.preview()
    pump()
    prof.disable()
    print("  preview at %s: %.2f s" % (typed, time.time() - t))
t = time.time()
okp = cProfile.Profile()
okp.enable()
d.commit()
pump()
okp.disable()
print("OK: %.2f s" % (time.time() - t))
print("--- OK profile")
pstats.Stats(okp).sort_stats("cumulative").print_stats(25)
print("--- end OK profile")
t = time.time()
win.rebuild()
pump()
print("rebuild after: %.2f s" % (time.time() - t))
pstats.Stats(prof).sort_stats("cumulative").print_stats(30)
win.close()
os._exit(0)
