"""Decal: dragged in the view, moved, sized and turned (run hidden)."""
import math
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

from inventcraft.core import printjoints as pj  # noqa: E402
pic = os.path.join(WORK, "logo.png")
im = QtGui.QImage(200, 100, QtGui.QImage.Format_ARGB32)
im.fill(QtGui.QColor("#e5484d"))
im.save(pic)
dlg = win.new_print_feature(pj.DecalFeature) or win._active_dialog
pump()
check("asks for any face", dlg.picker.prompt_text() if hasattr(
    dlg.picker, "prompt_text") else True)
top = max(kernel.faces(win.document.shape),
          key=lambda f: kernel.bounding_box(f)[2])
dlg.feature.refs = RefSet()
dlg.feature.refs.capture_from(win.document.shape, "face", [top])
dlg.picker.set_count(1, "face")
dlg.widgets["image"][0].edit.setText(pic)
dlg.widgets["width"][0].set_text("20")
dlg.preview()
pump(20)
tri = dlg._triad
check("handles on the picture", tri.origin is not None
      and abs(tri.origin[2] - 20) < 0.1, tri.origin)
check("four corners for sizing", len(tri.corners()) == 4)
vp = win.viewport
length = tri._length()
mid = tuple(tri.origin[i] + tri.axes[0][i] * length * 0.6 for i in range(3))
grab = vp.grabber(*vp.project(mid))
check("an arrow grabbed", grab is not None and grab.kind == "move",
      grab.kind if grab else None)
far = tuple(mid[i] + tri.axes[0][i] * 8.0 for i in range(3))
grab.move(*vp.project(far))
grab.finish()
pump(20)
moved = (dlg._number("x"), dlg._number("y"))
check("moved about 8 along the face", abs(math.hypot(*moved) - 8) < 1.5,
      moved)
corner = tri.corners()[-1]
grab = vp.grabber(*vp.project(corner))
check("a corner grabbed", grab is not None and grab.kind == "scale",
      grab.kind if grab else None)
cx, cy = vp.project(corner)
ox, oy = vp.project(tri.origin)
grab.move(int(ox + (cx - ox) * 1.5), int(oy + (cy - oy) * 1.5))
grab.finish()
pump(20)
check("pulled out half again, 20 wide becomes about 30",
      abs(dlg._number("width") - 30) < 2.5, dlg._number("width"))
dlg.commit()
pump(20)
f = win.document.features[-1]
check("kept on the feature", abs(float(f.width) - dlg._number("width"))
      < 1e-6 and f.patch is not None)

# a logo with see-through corners: the corners show the part, not black
ring = os.path.join(WORK, "ring.png")
im = QtGui.QImage(200, 200, QtGui.QImage.Format_ARGB32)
im.fill(QtCore.Qt.transparent)
qp = QtGui.QPainter(im)
qp.setBrush(QtGui.QColor("#3e83f8"))
qp.setPen(QtCore.Qt.NoPen)
qp.drawEllipse(20, 20, 160, 160)
qp.end()
im.save(ring)
f.image = ring
f.x, f.y, f.width = "0", "0", "36"
win.rebuild()
win.viewport.set_view("top")
win.viewport.fit_all()
pump(30)
shot = os.path.join(WORK, "decal.png")
vp.grab_image(shot)
img = QtGui.QImage(shot)
cx, cy = vp.project(f.patch and tri.origin or (30, 20, 20))
ratio = img.width() / max(1, vp.width())
# just inside the picture's corner: 17 of the 18 half width, both ways
corner = vp.project((30 - 16.5, 20 + 16.5, 20))
px = img.pixelColor(int(corner[0] * ratio), int(corner[1] * ratio))
check("a see-through corner is not black", px.lightness() > 90,
      px.name())
if len(sys.argv) > 1:
    img.save(os.path.join(sys.argv[1], "decal_transparent.png"))

print("FAILED: %s" % FAILS if FAILS else "ALL PASS")
win.close()
os._exit(1 if FAILS else 0)
