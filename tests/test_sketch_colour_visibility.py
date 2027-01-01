"""A coloured face must not cover an active or visible sketch (#198)."""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import harness  # noqa: E402,F401
from OCP.AIS import AIS_Shape
from OCP.Graphic3d import Graphic3d_ZLayerId_Topmost
from OCP.TopAbs import TopAbs_EDGE
from PySide6 import QtWidgets
from PySide6.QtGui import QImage

from inventcraft.core import kernel
from inventcraft.core.features import PrimitiveFeature
from inventcraft.ui.main_window import MainWindow


def check_strokes(mode):
    edges = [obj for obj in vp._overlay if isinstance(obj, AIS_Shape)
             and obj.Shape().ShapeType() == TopAbs_EDGE]
    assert len(edges) == 4, (mode, len(edges))
    assert all(obj.ZLayer() == Graphic3d_ZLayerId_Topmost for obj in edges), mode


app = QtWidgets.QApplication(sys.argv)
win = MainWindow()
win.show()
app.processEvents()
win.new_document()
doc, vp = win.document, win.viewport
block = PrimitiveFeature()
block.kind, block.operation = "box", "new"
block.a, block.b, block.c = "40", "30", "20"
doc.add_feature(block)
win.rebuild(keep_camera=False)
face = max(kernel.faces(doc.shape), key=lambda f: kernel.shape_centre(f)[2])
vp.finish_animation()
vp.view.SetProj(0., 0., 1.)
win.sketch_on_face(face)
vp.finish_animation()
fid = win._sketch_feature_id
s = win.editor.sketch
x, y = s.plane.to_2d(kernel.shape_centre(face))
s.add_rectangle((x-9, y-7), (x+9, y+7))
win.editor.render()
doc.body_appearances[doc.bodies[0].name] = "Plastic, Safety Orange"
win._material_changed()
check_strokes("active")
win.finish_sketch()
# Compare the middle of a stroke with and without the finished sketch.
# Keep the same camera and texture, including when looking through the box.
folder = tempfile.mkdtemp(prefix="ic_sketch_colour_")


def sample(name):
    for _ in range(5):
        app.processEvents()
    path = os.path.join(folder, name + ".png")
    assert vp.grab_image(path)
    image = QImage(path)
    u, v = vp.project(s.plane.to_3d(x+4, y+7))
    return image.copy(round(u * image.width() / vp.width()) - 5,
                      round(v * image.height() / vp.height()) - 5, 11, 11)


for side, direction in (("front", 1.), ("back", -1.)):
    vp.view.SetProj(0., 0., direction)
    vp.fit_all()
    vp.finish_animation()
    doc.set_sketch_visible(fid, True)
    win._draw_visible_sketches()
    shown = sample(side + "_shown")
    doc.set_sketch_visible(fid, False)
    win._draw_visible_sketches()
    hidden = sample(side + "_hidden")
    assert (shown != hidden) == (side == "front"), (side, folder)
os._exit(0)
