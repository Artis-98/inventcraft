"""Move Body: arrows at its middle drag it, the origin can be a picked
point (run hidden)."""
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

from inventcraft.core.features import MoveFeature  # noqa: E402
win.new_feature(MoveFeature)
pump()
dlg = win._active_dialog
dlg.preview()
pump(20)
tri = dlg._triad
check("arrows at the body's middle", tri is not None and tri.origin
      is not None and abs(tri.origin[0] - 30) < 1e-6
      and abs(tri.origin[2] - 10) < 1e-6, tri.origin if tri else None)
vp = win.viewport
length = tri._length()
mid = tuple(tri.origin[i] + tri.axes[0][i] * length * 0.6 for i in range(3))
# an arrow that goes along with what it moves, as every dialog's does: the
# pointer held still must keep reading the same
from inventcraft.ui.triad import Triad                              # noqa: E402

heard = []


def along(_kind, _index, amount):
    heard.append(amount)
    rider.place((0.0, 0.0, amount))


rider = Triad(vp, along)
rider.place((0.0, 0.0, 0.0))
held = rider._grab_at(*vp.project((0.0, 0.0, rider._length() / 2)))
there = vp.project((0.0, 0.0, rider._length() * 0.9))
for _ in range(4):
    held.move(*there)
rider.close()
check("an arrow that moves with the part reads the same for the same place",
      len(heard) == 4 and max(heard) - min(heard) < 1e-6
      and heard[0] > 1.0, heard)

grab = vp.grabber(*vp.project(mid))
check("the X arrow grabbed", grab is not None and grab.kind == "move"
      and grab.index == 0)
far = tuple(mid[i] + tri.axes[0][i] * 25.0 for i in range(3))
grab.move(*vp.project(far))
pump(20)
grab.finish()
pump(20)
dx = dlg.dx.value()
check("pulled 25 along X, Move X about 25", abs(dx - 25) < 2.0, dx)
# origin at a picked corner: the top far corner goes to 0,0,0
dlg.dx.set_text("0")
dlg.origin.setCurrentIndex(dlg.origin.findData("point"))
pump(10)
check("Point picking is on", dlg.point.picking)
from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeVertex  # noqa: E402
from OCP.gp import gp_Pnt  # noqa: E402
corner = BRepBuilderAPI_MakeVertex(gp_Pnt(60, 40, 20)).Vertex()
vp.selected_shapes = lambda: [corner]
dlg.on_selection()
pump(20)
check("the corner is kept", dlg.feature.origin_at == "60, 40, 20",
      dlg.feature.origin_at)
dlg.commit()
pump(20)
box = kernel.bounding_box(win.document.shape)
check("that corner is on the origin now", max(abs(box[3]), abs(box[4]),
                                              abs(box[5])) < 1e-6, box)
check("the arrows went with the dialog", getattr(vp.grabber, "__self__",
                                                   None) is not tri)

print("FAILED: %s" % FAILS if FAILS else "ALL PASS")
win.close()
os._exit(1 if FAILS else 0)
