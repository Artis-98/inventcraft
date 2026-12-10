"""The picture saved in a document, which Explorer now shows as its
thumbnail, is cut round the model, wherever the view has it: a part
panned to a corner and zoomed far out still fills its thumbnail."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402,F401

os.environ.setdefault("INVENTCRAFT_SETTINGS_ORG", "IITEG-tests")

from PySide6 import QtCore, QtGui, QtWidgets                       # noqa: E402

from inventcraft.core.features import PrimitiveFeature                   # noqa: E402
from inventcraft.ui.main_window import MainWindow                        # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + ("  " + str(extra) if extra and not cond else ""))
    if not cond:
        FAILS.append(name)


app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
win = MainWindow()
win.resize(1300, 850)
win.show()


def settle(ms=300):
    loop = QtCore.QEventLoop()
    QtCore.QTimer.singleShot(ms, loop.quit)
    loop.exec()


def filled(png: bytes) -> float:
    """How much of the picture is not background: 0 to 1."""
    image = QtGui.QImage.fromData(png)
    corner = image.pixelColor(2, image.height() - 3)
    hit = total = 0
    for y in range(0, image.height(), 4):
        for x in range(0, image.width(), 4):
            c = image.pixelColor(x, y)
            total += 1
            if (abs(c.red() - corner.red()) + abs(c.green() - corner.green())
                    + abs(c.blue() - corner.blue())) > 40:
                hit += 1
    return hit / float(total or 1)


def middle_of_mass(png: bytes):
    image = QtGui.QImage.fromData(png)
    corner = image.pixelColor(2, image.height() - 3)
    sx = sy = n = 0
    for y in range(0, image.height(), 4):
        for x in range(0, image.width(), 4):
            c = image.pixelColor(x, y)
            if (abs(c.red() - corner.red()) + abs(c.green() - corner.green())
                    + abs(c.blue() - corner.blue())) > 40:
                sx, sy, n = sx + x, sy + y, n + 1
    return (sx / n / image.width(), sy / n / image.height()) if n else (0, 0)


win.new_document(prompt=False)
win.document.add_feature(PrimitiveFeature(kind="box", a="40", b="40",
                                          c="40"))
win.rebuild()
settle(500)
vp = win.viewport
vp.set_view("iso")
vp.fit_all()
settle(300)
fitted = win._thumbnail()
check("a thumbnail is made", bool(fitted))

# far out and off to one side, as a view is often left when saving
vp.view.SetScale(vp.view.Scale() * 0.25)
vp.view.Pan(int(vp.width() * 0.3), int(vp.height() * 0.25))
vp.view.Redraw()
settle(300)
moved = win._thumbnail()
fill_fit, fill_moved = filled(fitted), filled(moved)
cx, cy = middle_of_mass(moved)
check("zoomed out and panned away, the part still fills it",
      fill_moved > 0.25 and fill_moved > fill_fit * 0.6,
      (round(fill_fit, 3), round(fill_moved, 3)))
check("and sits in the middle of it",
      abs(cx - 0.5) < 0.12 and abs(cy - 0.5) < 0.12, (cx, cy))

print("a long thin part, wider than the view is tall")
win.new_document(prompt=False)
win.document.add_feature(PrimitiveFeature(kind="box", a="600", b="25",
                                          c="25"))
win.rebuild()
settle(400)
vp = win.viewport
vp.set_view("iso")
vp.fit_all()
settle(300)
long_png = win._thumbnail()
image = QtGui.QImage.fromData(long_png)


def edge_hits(image):
    """Rows where the left and right edges differ: the background is the
    same on both sides of a row, a part touching one edge is not."""
    hits = 0
    for y in range(image.height()):
        for k in (0, 1):
            a = image.pixelColor(k, y)
            b = image.pixelColor(image.width() - 1 - k, y)
            if (abs(a.red() - b.red()) + abs(a.green() - b.green())
                    + abs(a.blue() - b.blue())) > 30:
                hits += 1
    return hits


check("it is not cut off at the sides", edge_hits(image) == 0,
      edge_hits(image))
check("and still fills the picture across", filled(long_png) > 0.05,
      filled(long_png))

print()
print("FAILED: %s" % FAILS if FAILS else "ALL PASSED")
sys.exit(1 if FAILS else 0)
