"""The Realistic visual style: ray traced while the view rests, with
shadows; drawn the quick way while it moves, and traced again a moment
after it stops; the other styles never traced."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402,F401

os.environ.setdefault("INVENTCRAFT_SETTINGS_ORG", "IITEG-tests")

from PySide6 import QtCore, QtWidgets                              # noqa: E402
from OCP.Graphic3d import Graphic3d_RenderingMode                 # noqa: E402

from inventcraft.core.features import PrimitiveFeature                   # noqa: E402
from inventcraft.ui.main_window import MainWindow                        # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + ("  " + str(extra) if extra and not cond else ""))
    if not cond:
        FAILS.append(name)


def settle(ms=300):
    loop = QtCore.QEventLoop()
    QtCore.QTimer.singleShot(ms, loop.quit)
    loop.exec()


app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
win = MainWindow()
win.resize(1200, 800)
win.show()
win.new_document(prompt=False)
win.document.add_feature(PrimitiveFeature(kind="box", a="40", b="40",
                                          c="40"))
win.rebuild()
vp = win.viewport
TRACED = Graphic3d_RenderingMode.Graphic3d_RM_RAYTRACING


def traced():
    return vp.view.ChangeRenderingParams().Method == TRACED


def ambient():
    from OCP.Graphic3d import Graphic3d_TypeOfLightSource as Kind
    return [l.Intensity() for l in vp.viewer.ActiveLights()
            if l.Type() == Kind.Graphic3d_TypeOfLightSource_Ambient][0]


plain = ambient()
check("Shaded with Edges is not traced", not traced())
win.set_visual_style("realistic")
settle(200)
check("Realistic is traced at rest", traced())
check("with shadows", vp.view.ChangeRenderingParams().IsShadowEnabled)
check("softened: more light from all round", ambient() > plain * 2,
      (ambient(), plain))
check("and no outlines on the faces",
      all(not a.Attributes().FaceBoundaryDraw() for a in vp._solids()))
vp.begin_moving()
check("moving, it is drawn the quick way", not traced())
vp.end_moving()
check("just stopped, still quick", not traced())
settle(vp.REALISTIC_REST_MS + 250)
check("a moment after, traced again", traced())
vp.apply_spacemouse(0, 0, 0, 0.3, 0, 0)
check("the SpaceMouse moving it, quick", not traced())
settle(vp.REALISTIC_REST_MS + 250)
check("and traced once it rests", traced())
win.set_visual_style("shaded")
check("another style is not traced", not traced())
check("and its light is as it was", abs(ambient() - plain) < 1e-9,
      (ambient(), plain))

print()
print("FAILED: %s" % FAILS if FAILS else "ALL PASSED")
sys.exit(1 if FAILS else 0)
