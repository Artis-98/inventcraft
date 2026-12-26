"""One font: the 3D view's lettering and the value fields in the window's.

OpenCASCADE falls back to a serif when it is not told, so dimensions and
plane names looked like another program's.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402,F401

from PySide6 import QtGui, QtWidgets                            # noqa: E402

from inventcraft.ui import theme                                      # noqa: E402
from inventcraft.ui.main_window import MainWindow                     # noqa: E402
from inventcraft.ui.sketchinput import ValuePopup                     # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if extra and not cond else ""))
    if not cond:
        FAILS.append(name)


app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
app.setStyleSheet(theme.stylesheet())
win = MainWindow()
win.show()
win.new_document(prompt=False)
app.processEvents()

wanted = theme.view_font()
check("the font is one this computer has",
      wanted in QtGui.QFontDatabase.families(), wanted)
check("the one the window is in", QtGui.QFontInfo(win.browser.font()).family()
      == wanted, (QtGui.QFontInfo(win.browser.font()).family(), wanted))
label = win.viewport.draw_text("50 \u00f8", (0, 0, 0), theme.C.sketch_dim)
name = label.Attributes().TextAspect().Aspect().Font().ToCString()
check("a text in the view is in it", name == wanted, name)
from OCP.V3d import V3d_TypeOfAxe                                # noqa: E402
name = win.viewport.view.Trihedron(True).LabelAspect(
    V3d_TypeOfAxe.V3d_X).Aspect().Font().ToCString()
check("the letters of the axes too", name == wanted, name)
popup = ValuePopup(win)
popup.field.ensurePolished()
check("and the field a dimension is typed in",
      QtGui.QFontInfo(popup.field.font()).family() == wanted,
      QtGui.QFontInfo(popup.field.font()).family())
win.document.modified = False
win.close()

print()
if FAILS:
    print("%d FAILED: %s" % (len(FAILS), ", ".join(FAILS)))
    sys.exit(1)
print("all passed")
sys.exit(0)
