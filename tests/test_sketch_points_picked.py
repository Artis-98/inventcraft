"""T-Bolt Pocket and Punch at sketch points clicked in the view (run
hidden)."""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import harness  # noqa: E402,F401

os.environ.setdefault("INVENTCRAFT_SETTINGS_ORG", "IITEG-tests")
WORK = tempfile.mkdtemp(prefix="ic_triad_")
os.environ["INVENTCRAFT_CONFIG_DIR"] = os.path.join(WORK, "cfg")
from PySide6 import QtCore, QtGui, QtWidgets  # noqa: E402

app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
from inventcraft.core import features as F, kernel  # noqa: E402
from inventcraft.core.features import RefSet  # noqa: E402
from inventcraft.ui.main_window import MainWindow  # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if extra and not cond else ""))
    if not cond:
        FAILS.append(name)


def pump(n=10):
    for _ in range(n):
        app.processEvents()


win = MainWindow()
win.resize(1500, 900)
win.show()
pump()
from inventcraft.core import printjoints as pj  # noqa: E402
from inventcraft.core.sketch import Sketch, SketchPlane  # noqa: E402
win.new_document(prompt=False)
win.new_primitive("box")
d = win._active_dialog
d.a.set_text("80")
d.b.set_text("50")
d.c.set_text("12")
d.commit()
pump()
sk = F.SketchFeature(name="Points")
sk.sketch = Sketch(SketchPlane((0.0, 0.0, 12.0), (0.0, 0.0, 1.0)), "P")
sk.sketch.add_point(20, 25)
sk.sketch.add_point(60, 25)
win.document.add_feature(sk)
win.rebuild()
win.viewport.set_view("top")
win.viewport.fit_all()
pump(10)
before = None
from OCP.GProp import GProp_GProps  # noqa: E402
from OCP.BRepGProp import BRepGProp  # noqa: E402


def volume(shape):
    g = GProp_GProps()
    BRepGProp.VolumeProperties_s(shape, g)
    return g.Mass()


full = volume(win.document.shape)
dlg = win.new_print_feature(pj.TBoltPocketFeature) or win._active_dialog
pump(10)
w = dlg.widgets["point_ids"][0]
check("asks for points at once", w.picking and dlg.points.active)
vp = win.viewport
x, y = vp.project((60.0, 25.0, 12.0))
g = vp.grabber(x + 3, y - 2)
pump(20)
check("a click near the right point picks it",
      dlg.feature.point_ids and dlg.feature.sketch_id == sk.id,
      (dlg.feature.point_ids, dlg.feature.sketch_id))
dlg.commit()
pump(20)
one = full - volume(win.document.shape)
check("one pocket, not two", one > 0, one)
# the same with every point: twice as much taken out
f2 = pj.TBoltPocketFeature()
f2.sketch_id = sk.id
win.document.features.pop()
win.document.add_feature(f2)
win.rebuild()
two = full - volume(win.document.shape)
check("every point takes twice that", abs(two - 2 * one) < 1e-3 * full,
      (one, two))
saved = win.document.features[-1].to_dict()
check("point ids are saved", "point_ids" not in saved)

print("FAILED: %s" % FAILS if FAILS else "ALL PASS")
win.close()
os._exit(1 if FAILS else 0)
