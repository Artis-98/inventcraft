"""A dimension put down stays on screen while its value is typed.

Placing it opened the value box and forgot what was being dimensioned, so
the next move of the mouse wiped it away and the number was typed blind.
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402,F401

os.environ.setdefault("INVENTCRAFT_SETTINGS_ORG", "IITEG-tests")

from PySide6 import QtCore, QtWidgets                              # noqa: E402

from inventcraft.ui.main_window import MainWindow                  # noqa: E402
from inventcraft.ui.theme import stylesheet                        # noqa: E402

FAILS = []
NONE = QtCore.Qt.NoModifier

app = QtWidgets.QApplication(sys.argv)
app.setStyle("Fusion")
app.setStyleSheet(stylesheet())
win = MainWindow()
win.resize(1400, 900)
win.show()
app.processEvents()
ed = win.editor
vp = win.viewport


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if extra and not cond else ""))
    if not cond:
        FAILS.append(name)


def rectangle(w, h):
    """A new part with one rectangle being drawn round the origin."""
    win.new_document(prompt=False)
    win.start_sketch_on_plane("XY")
    app.processEvents()
    vp.finish_animation()
    ed.snap_grid = False
    ed.set_tool("rect_centre")
    for u, v in ((0.0, 0.0), (w / 2, h / 2)):
        ed._on_move(u, v, NONE)
        ed._on_click(u, v, NONE)
    ed.set_tool("select")
    app.processEvents()


drawn = []
real = ed._render_dimension


def spy(c, offset=None, preview=False, colour=None):
    if preview:
        drawn.append((c.kind, tuple(offset)))
    return real(c, offset, preview=preview, colour=colour)


ed._render_dimension = spy


def place():
    """A line's dimension put down at (0, 45), its box open."""
    rectangle(50, 50)
    ed.set_tool("dimension")
    ed._on_move(5.0, 25.0, NONE)
    ed._on_click(5.0, 25.0, NONE)
    ed._on_move(0.0, 45.0, NONE)
    drawn.clear()
    ed._on_click(0.0, 45.0, NONE)
    app.processEvents()


place()
check("the box is open", ed.value_popup.isVisible())
check("something is drawn", bool(vp._preview))
put = ed._dim_placed and tuple(ed._dim_placed[1])
drawn.clear()
ed._on_move(-20.0, -30.0, NONE)
check("the mouse moving away leaves it", len(drawn) == 1, drawn)
check("where it was put", drawn and drawn[0][1] == put, (drawn, put))

ed.value_popup.field.setText("80")
ed.value_popup._accept()
app.processEvents()
dims = [c for c in ed.sketch.constraints.values() if c.is_dimension]
check("Enter makes the dimension", len(dims) == 1
      and abs(dims[0].value - 80.0) < 1e-6, dims)
drawn.clear()
ed._on_move(-20.0, -30.0, NONE)
check("and nothing is left of the preview",
      ed._dim_placed is None and not drawn, drawn)

for how, out in (("Cancel", ed.value_popup._cancel),
                 ("another tool", lambda: ed.set_tool("line"))):
    place()
    out()
    app.processEvents()
    drawn.clear()
    ed._on_move(-20.0, -30.0, NONE)
    check("%s takes it away" % how, ed._dim_placed is None and not drawn,
          drawn)
    ed.value_popup.hide()

print()
if FAILS:
    print("FAILED: %s" % FAILS)
    sys.exit(1)
print("all passed")
