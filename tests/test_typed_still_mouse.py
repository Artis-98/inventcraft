"""Click the centre, type the size, Enter, with the mouse left where it was:
the shape is made at that size, along X, as a line's already was.

Only the way from the centre to the pointer was asked for, which is none at
all there, so Enter drew nothing and the size typed was gone.
"""
import math
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402,F401

from PySide6 import QtCore, QtWidgets  # noqa: E402

from inventcraft.ui.main_window import MainWindow  # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + ascii(extra)) if extra != "" and not cond else ""))
    if not cond:
        FAILS.append(name)


def settle(ms=60):
    loop = QtCore.QEventLoop()
    QtCore.QTimer.singleShot(ms, loop.quit)
    loop.exec()


app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
win = MainWindow()
win.resize(1300, 850)
win.show()
win.new_document(prompt=False)
settle(300)
win.start_sketch_on_plane("XY")
settle(400)
ed = win.editor
NONE = QtCore.Qt.NoModifier


def draw(tool, *clicks):
    """Each click at a place, then what is typed there and Enter."""
    before = set(ed.sketch.entities)
    ed.set_tool(tool)
    for at, text in clicks:
        if at is not None:
            ed._on_move(*at, NONE)
            ed._on_click(*at, NONE)
            settle()
        for ch in text:
            if ch == "\t":
                ed._on_key(QtCore.Qt.Key_Tab, "")
            else:
                ed._on_key(0, ch)
        ed._on_key(QtCore.Qt.Key_Return, "")
        settle()
    ed.set_tool("select")
    return [ed.sketch.entities[e] for e in ed.sketch.entities
            if e not in before]


got = draw("circle", ((30.0, 20.0), "22"))
check("a circle of 22", len(got) == 1 and abs(got[0].radius - 11.0) < 1e-6,
      [getattr(g, "radius", None) for g in got])

got = draw("line", ((-60.0, 20.0), "25"))
check("a line of 25, as before", len(got) == 1, len(got))
ed.set_tool("select")

got = draw("polygon", ((80.0, 40.0), "\t18"))
check("a polygon", len(got) >= 3, len(got))
if got:
    corners = [ed.sketch.points[p] for g in got
               for p in getattr(g, "points", [])]
    if corners:
        check("18 across its corners",
              max(math.hypot(p.x - 80.0, p.y - 40.0) for p in corners)
              < 9.0 + 1e-6, len(corners))

for tool in ("rect3", "slot"):
    if tool == "slot" or hasattr(ed, "_tool_" + tool):
        got = draw(tool, ((-70.0, -40.0), "30"), (None, "10"))
        check("a %s, both sizes typed" % tool, len(got) >= 4, len(got))

for entry in list(win.session.documents):
    entry.document.modified = False
print("FAILED: %s" % FAILS if FAILS else "ALL PASSED")
sys.stdout.flush()
os._exit(1 if FAILS else 0)
