"""The ViewCube's faces are named in the window's language, and fit."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402,F401

from PySide6 import QtGui, QtWidgets                            # noqa: E402

from OCP.AIS import AIS_ViewCube                                    # noqa: E402
from OCP.V3d import V3d_TypeOfOrientation as Side                 # noqa: E402

from inventcraft.ui import i18n, theme, viewport                      # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if extra and not cond else ""))
    if not cond:
        FAILS.append(name)


app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
SIDES = (Side.V3d_Yneg, Side.V3d_Ypos, Side.V3d_Zpos, Side.V3d_Zneg,
         Side.V3d_Xneg, Side.V3d_Xpos)
ENGLISH = ["FRONT", "BACK", "TOP", "BOTTOM", "LEFT", "RIGHT"]


def named(code):
    i18n.load(code)
    cube = AIS_ViewCube()
    height = viewport.Viewport._name_cube_faces(cube)
    return [cube.BoxSideLabel(s).ToCString() for s in SIDES], height


words, height = named("en")
check("in English at one size that suits the cube", words == ENGLISH and 9.0 < height <= 12.0,
      (words, height))
for code in i18n.languages():
    if code == "en":
        continue
    words, height = named(code)
    check("%s names all six" % code, not set(words) & set(ENGLISH)
          and len(set(words)) == 6, words)
    font = QtGui.QFont(theme.view_font(heavier=True))
    font.setPixelSize(100)
    wide = max(QtGui.QFontMetricsF(font).horizontalAdvance(w)
               for w in words) * height / 100.0
    check("%s fits the face" % code, wide <= viewport.CUBE_SIDE * 0.9
          and height >= 8.0, (wide, height))
i18n.load("en")

print()
if FAILS:
    print("%d FAILED: %s" % (len(FAILS), ", ".join(FAILS)))
    sys.exit(1)
print("all passed")
sys.exit(0)
