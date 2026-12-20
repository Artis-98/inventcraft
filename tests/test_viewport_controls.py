"""Camera gestures, sketch rotation, native render restoration and live agent controls."""
import base64
import math
import os
from pathlib import Path
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import harness  # noqa: F401
os.environ["INVENTCRAFT_CONFIG_DIR"] = tempfile.mkdtemp()
os.environ.setdefault("INVENTCRAFT_SETTINGS_ORG", "IITEG-tests")
from PySide6 import QtCore, QtTest, QtWidgets
from inventcraft.core.features import PrimitiveFeature, plane_from_face
from inventcraft.core import kernel, prefs, viewsetup
from inventcraft.core.sketch import SketchPlane
from inventcraft.ui.main_window import MainWindow
from inventcraft.bridge.errors import BridgeError
from inventcraft.bridge.render import view_direction

plane = SketchPlane()
for side in (-1, 1):
    for up in ((1, 0, 0), (0, 1, 0), (-1, 0, 0), (0, -1, 0)):
        toward = (0, 0, side)
        assert viewsetup.sketch_orientation(plane, toward, up) == (toward, up)
        assert viewsetup.sketch_orientation(plane, toward, up, False) == (plane.normal, plane.ydir)

app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
win = MainWindow()
win.show()
win.new_document(prompt=False)
win.document.add_feature(PrimitiveFeature(kind="box", a="60", b="30", c="15"))
win.rebuild()
QtTest.QTest.qWait(350)
vp = win.viewport
bridge = win.agent_bridge
bridge.workspace.sync()
doc = bridge.workspace.active


def control(action="state", **kw):
    return bridge.execute("viewport_control", dict(doc=doc, action=action, **kw))


def near(a, b):
    return math.dist(a, b) < 1e-6


def key(code, mods=QtCore.Qt.NoModifier):
    QtTest.QTest.keyClick(vp, code, mods)
    vp.finish_animation()


control("apply", view="front", lighting="soft", orthographic=False)
control("apply", view="right", orthographic=True)
key(QtCore.Qt.Key_F5)
assert near(control()["direction"], [0, 1, 0]) and not control()["orthographic"]
key(QtCore.Qt.Key_F5, QtCore.Qt.ShiftModifier)
assert near(control()["direction"], [-1, 0, 0]) and control()["orthographic"]
assert len(vp._scene_lights) == 4
control("apply", view="iso", fov=32)
assert control()["fov"] == 32 and not control()["orthographic"]
before = control()
try:
    control("apply", fov=60, quick={"bump": 8})
except BridgeError:
    assert before == control()
else:
    raise AssertionError("invalid render changed camera")
count = len(vp._solids())
rendered = control(quick=dict(width=400, height=300, scene="warm", floor="matte",
                              soft_shadows=True, fov=55))
assert base64.b64decode(rendered["png_base64"]).startswith(b"\x89PNG")
assert before == control() and len(vp._solids()) == count
from inventcraft.core.materials import Appearance
look = Appearance(name="Pattern", texture="brick.png", texture_scale=40.)
vp._set_textures("model", [(win.document.shape, look)])
overlays = vp._textures["model"]
assert len(overlays) == 6
files = [ais.TextureFile() for ais in overlays]
flat = control(quick=dict(width=400, height=300, scene="studio"))
raised = control(quick=dict(width=400, height=300, scene="studio", bump=1.5))
assert raised["png_base64"] != flat["png_base64"]
assert files == [ais.TextureFile() for ais in overlays]
assert not any(ais.HasTransformation() for ais in overlays)
vp._set_textures("model", [])
key(QtCore.Qt.Key_PageUp)
assert vp.nav_mode == "look_at"
key(QtCore.Qt.Key_Escape)
assert vp.nav_mode is None
prefs.prefs().sketch_look_at = True
prefs.prefs().sketch_minimum_rotation = True
for side in (1, -1):
    vp.aim((0, 0, -side), (0, -1, 0))
    win.start_sketch_on_plane("XY")
    QtTest.QTest.qWait(50)
    vp.finish_animation()
    assert near(vp.view_direction(), (0, 0, side))
    assert near(vp.camera_state()[2], (0, -1, 0))
    win.finish_sketch()
    vp.finish_animation()

face = next(f for f in kernel.faces(win.document.shape)
            if abs(plane_from_face(f).normal[2]) > .99)
vp.aim((0, 0, -1), (-1, 0, 0))
assert win.sketch_on_face(face)
vp.finish_animation()
assert near(vp.camera_state()[2], (-1, 0, 0))
win.finish_sketch()
vp.finish_animation()
win.document.view.set_front((1, 0, 0), (0, 0, 1))
for style in ("lines", "shaded_edges"):
    result = bridge.execute("render_view", dict(doc=doc, view="front", style=style))
    assert near(result["direction"], (1, 0, 0))
try:
    view_direction([0, 0, 1], up=[0, 0, 2])
except BridgeError as exc:
    assert exc.kind == "BAD_VIEW"
else:
    raise AssertionError("parallel camera axes")
win.document.modified = False
win.close()
print("PASS viewport controls")
