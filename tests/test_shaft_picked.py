"""Shaft placed by picking a face and a hole, no X/Y/Z (run hidden)."""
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
win.new_document(prompt=False)
win.new_primitive("box")
d = win._active_dialog
d.a.set_text("60")
d.b.set_text("40")
d.c.set_text("20")
d.commit()
pump()
win.viewport.fit_all()
pump()

hole = F.PrimitiveFeature()
hole.kind, hole.a, hole.b = "cylinder", "5", "20"
hole.origin = ["30", "20", "0"]
hole.operation = F.CUT
win.document.add_feature(hole)
win.rebuild()
pump()
dlg = win.new_feature(F.ShaftFeature) or win._active_dialog
pump(10)
check("asks for the start face first", dlg.start.picking)
check("no Start X / Y / Z rows", not hasattr(dlg, "ox"))
shape = win.document.shape
top = [f for f in kernel.faces(shape)
       if kernel.bounding_box(f)[2] > 19.9][0]
bore = [f for f in kernel.faces(shape)
        if abs(kernel.bounding_box(f)[0] - 25) < 0.01]
vp = win.viewport
vp.selected_faces = lambda: [top]
dlg.on_selection()
pump(10)
check("then the hole", dlg.centre.picking)
vp.selected_shapes = lambda: bore[:1]
dlg.on_selection()
pump(20)
f = dlg.feature
check("both kept", len(f.start_face) == 1 and len(f.centre_on) == 1)
dlg.commit()
pump(20)
check("built", not f.error, f.error)
box = kernel.bounding_box(win.document.shape)
check("the shaft stands up off the top face", box[5] > 50, box)
from OCP.BRepClass3d import BRepClass3d_SolidClassifier  # noqa: E402
from OCP.gp import gp_Pnt  # noqa: E402
from OCP.TopAbs import TopAbs_IN  # noqa: E402
inside = BRepClass3d_SolidClassifier(win.document.shape, gp_Pnt(30, 20, 45),
                                     1e-6).State() == TopAbs_IN
check("centred on the hole's axis", inside)

print("FAILED: %s" % FAILS if FAILS else "ALL PASS")
win.close()
os._exit(1 if FAILS else 0)
