"""A coloured face must not cover an active or visible sketch (#198)."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import harness  # noqa: E402,F401
from OCP.AIS import AIS_Shape
from OCP.Graphic3d import Graphic3d_ZLayerId_Topmost
from OCP.TopAbs import TopAbs_EDGE
from PySide6 import QtWidgets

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
doc.set_sketch_visible(fid, True)
win._draw_visible_sketches()
check_strokes("finished")
os._exit(0)
