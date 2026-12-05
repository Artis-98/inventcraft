"""Joint Between Bodies from the ribbon: two plates, fingers found by
themselves (run hidden).  A picture when given a folder."""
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


from inventcraft.core import printjoints as pj  # noqa: E402

win = MainWindow()
win.resize(1500, 900)
win.show()
pump()
win.new_document(prompt=False)
doc = win.document
a = F.PrimitiveFeature()
a.kind, a.a, a.b, a.c = "box", "100", "6", "50"
doc.add_feature(a)
b = F.PrimitiveFeature()
b.kind, b.a, b.b, b.c = "box", "6", "80", "50"
b.operation = F.NEW_BODY
doc.add_feature(b)
win.rebuild()
pump()
dlg = win.new_print_feature(pj.BodyJointFeature) or win._active_dialog
pump()
check("the dialog offers the two bodies and finding them",
      dlg.widgets["body_a"][0].count() == 3)
dlg.widgets["count"][0].setValue(5)
dlg.preview()
pump(10)
check("previewed without a fault", not dlg.feature.error, dlg.feature.error)
look = dlg.grab().toImage()
dlg.commit()
pump(10)
f = win.document.features[-1]
check("committed", isinstance(f, pj.BodyJointFeature) and not f.error,
      f.error)
check("still two bodies", len(kernel.solids(win.document.shape)) == 2)
if len(sys.argv) > 1:
    win.viewport.fit_all()
    pump(10)
    img = win.grab().toImage()
    p = QtGui.QPainter(img)
    view = os.path.join(WORK, "vp.png")
    vp = win.viewport
    if vp.grab_image(view):
        p.drawImage(QtCore.QRect(vp.mapTo(win, QtCore.QPoint(0, 0)),
                                 vp.size()), QtGui.QImage(view))
    p.drawImage(img.width() - look.width() - 24, 120, look)
    p.end()
    img.save(os.path.join(sys.argv[1], "body_joint.png"))

print("FAILED: %s" % FAILS if FAILS else "ALL PASS")
win.close()
os._exit(1 if FAILS else 0)
