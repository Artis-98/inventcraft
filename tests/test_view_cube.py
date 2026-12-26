"""The ViewCube is Inventor's: a square light box, and 26 areas to click.

The middle of each face, a strip folded over each edge and a small cube at
each corner.  They are shapes of our own over OpenCASCADE's cube, so they
must never be taken for the part.
"""
import collections
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402,F401

from PySide6 import QtCore, QtGui, QtWidgets                     # noqa: E402

from inventcraft.core import kernel                                   # noqa: E402
from inventcraft.core.features import PrimitiveFeature               # noqa: E402
from inventcraft.ui.main_window import MainWindow                     # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if extra and not cond else ""))
    if not cond:
        FAILS.append(name)


app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
win = MainWindow()
win.resize(1300, 850)
win.show()
win.new_document(prompt=False)
win.document.add_feature(PrimitiveFeature())
win.rebuild()
vp = win.viewport


def pump(n=15):
    for _ in range(n):
        app.processEvents()


def look_from(name):
    vp.set_view(name)
    vp.finish_animation()
    pump()


def side_at(dx, dy):
    """The name of what is lit ``dx, dy`` pixels from the cube's middle."""
    if not vp.over_cube(vp.width() - vp.CUBE_CENTRE[0] + dx,
                        vp.CUBE_CENTRE[1] + dy):
        return None
    return str(vp._cube_side()).split("V3d_")[-1].split(":")[0].rstrip(">")


def areas():
    found = collections.Counter()
    for dx in range(-46, 47, 2):
        for dy in range(-46, 47, 2):
            name = side_at(dx, dy)
            if name:
                found[name] += 1
    return found


pump()
print("26 areas")
check("a face, an edge and a corner for every way to look",
      len(vp._cube_areas) == 26
      and len({str(side) for _a, side in vp._cube_areas}) == 26,
      len(vp._cube_areas))
faces = collections.Counter()
for area, side in vp._cube_areas:
    faces[kernel.face_count(area.Shape(), 9)] += 1
check("corners fold over three faces, edges over two",
      faces == {1: 6, 2: 12, 3: 8}, dict(faces))

look_from("front")
seen = areas()
check("square on, a face shows itself, its four edges and four corners",
      len(seen) == 9, dict(seen))
check("each with room to be clicked (GitHub #45)",
      min(seen.values() or [0]) >= 16, dict(seen))
check("and the middle is the face", side_at(0, 0) == "Yneg", side_at(0, 0))
look_from("iso")
check("from a corner, that corner is in the middle",
      side_at(0, 0) == "XposYnegZpos", side_at(0, 0))

print("a click looks from there")


def view_direction():
    camera = vp.view.Camera()
    d = camera.Direction()
    return (d.X(), d.Y(), d.Z())


def click(dx, dy):
    took = vp.cube_click(vp.width() - vp.CUBE_CENTRE[0] + dx,
                         vp.CUBE_CENTRE[1] + dy)
    for _ in range(40):
        app.processEvents()
        QtCore.QThread.msleep(20)
    return took, view_direction()


def near(a, b):
    size = sum(c * c for c in b) ** 0.5
    return all(abs(x - y / size) < 1e-3 for x, y in zip(a, b))


took, way = click(-24, 16)
check("a face", took and near(way, (0, 1, 0)), (took, way))
took, way = click(21, -21)
check("a corner", took and near(way, (-1, 1, -1)), (took, way))
look_from("front")
took, way = click(0, -21)
check("an edge", took and near(way, (0, 1, -1)), (took, way))
check("and nothing of the cube is left selected",
      vp.selected_shapes() == [], vp.selected_shapes())

print("it is not the part")
look_from("iso")
vp.set_selection_mode("face")
vp.select_in_box(QtCore.QPoint(vp.width() - 165, 5),
                 QtCore.QPoint(vp.width() - 5, 165))
vp.context.InitSelected()
check("a box drawn round the cube selects none of it",
      not vp.context.MoreSelected())
check("and it still answers after", side_at(0, 0) == "XposYnegZpos")

print("a picture without it")
folder = tempfile.mkdtemp()


def corner(clean):
    path = os.path.join(folder, "view.png")
    vp.grab_image(path, clean=clean)
    image = QtGui.QImage(path)
    r = image.width() / float(vp.width())
    return image.pixelColor(int(image.width() - 40 * r), int(84 * r))


light, bare = corner(False), corner(True)
check("the box is light in a dark scheme", light.lightness() > 190,
      light.name())
check("a document's own picture leaves all of it out",
      bare.lightness() != light.lightness(), bare.name())
again = corner(False)
check("and it is back after", again == light, (again.name(), light.name()))
check("with its areas on top", side_at(0, 0) == "XposYnegZpos",
      side_at(0, 0))

win.document.modified = False
win.close()

print()
if FAILS:
    print("%d FAILED: %s" % (len(FAILS), ", ".join(FAILS)))
    sys.exit(1)
print("all passed")
sys.exit(0)
