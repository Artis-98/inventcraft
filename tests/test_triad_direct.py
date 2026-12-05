"""Direct Edit: a face clicked gets X, Y, Z arrows; pulling one moves the
face, the Move fields following (run hidden).  Optional picture: pass a
folder."""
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

win.new_feature(F.DirectEditFeature)
pump()
dlg = win._active_dialog
top = max(kernel.faces(win.document.shape),
          key=lambda f: kernel.bounding_box(f)[2])
dlg.feature.refs = RefSet()
dlg.feature.refs.capture_from(win.document.shape, "face", [top])
dlg.picker.set_count(1, "face")
dlg._centre = None
dlg.preview()
pump(20)
tri = dlg._triad
check("arrows stand on the picked face", tri is not None
      and tri.origin is not None
      and abs(tri.origin[2] - 20.0) < 1e-6, tri.origin if tri else None)

# a press on the Z arrow's middle, pulled up the screen
vp = win.viewport
length = tri._length()
mid = tuple(tri.origin[i] + tri.axes[2][i] * length * 0.6 for i in range(3))
x, y = vp.project(mid)
grab = vp.grabber(x, y)
check("a press on the Z arrow grabs it", grab is not None
      and grab.kind == "move" and grab.index == 2,
      (grab.kind, grab.index) if grab else None)
far = tuple(tri.origin[i] + tri.axes[2][i] * (length * 0.6 + 10.0)
            for i in range(3))
fx, fy = vp.project(far)
grab.move(fx, fy)
pump(20)
grab.finish()
pump(20)
dz = dlg.dz.value()
check("pulled 10 up, Move Z says about 10", abs(dz - 10.0) < 1.0, dz)
dlg.commit()
pump(20)
box = kernel.bounding_box(win.document.shape)
check("the top face went up with it", abs(box[5] - 20.0 - dz) < 1e-3, box)
check("no arrows left behind", vp.grabber is None
      or getattr(vp.grabber, "__self__", None) is not tri)

if len(sys.argv) > 1:
    # a picture: a fresh edit with the arrows up
    win.new_feature(F.DirectEditFeature)
    pump()
    dlg = win._active_dialog
    side = max(kernel.faces(win.document.shape),
               key=lambda f: kernel.bounding_box(f)[0])
    dlg.feature.refs = RefSet()
    dlg.feature.refs.capture_from(win.document.shape, "face", [side])
    dlg.picker.set_count(1, "face")
    dlg.dx.set_text("8")
    dlg.preview()
    pump(30)
    img = win.grab().toImage()
    p = QtGui.QPainter(img)
    view = os.path.join(WORK, "vp.png")
    if vp.grab_image(view):
        p.drawImage(QtCore.QRect(vp.mapTo(win, QtCore.QPoint(0, 0)),
                                 vp.size()), QtGui.QImage(view))
    dimg = dlg.grab().toImage()
    p.drawImage(img.width() - dimg.width() - 24, 120, dimg)
    p.end()
    img.save(os.path.join(sys.argv[1], "direct_edit_arrows.png"))
    print("shot")

print("FAILED: %s" % FAILS if FAILS else "ALL PASS")
win.close()
os._exit(1 if FAILS else 0)
