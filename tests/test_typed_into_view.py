"""A rectangle typed larger than the window comes into view; one that is in
it already leaves the view alone."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import harness  # noqa: E402,F401

from PySide6 import QtCore, QtWidgets  # noqa: E402

from inventcraft.ui.main_window import MainWindow  # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + ascii(extra)) if extra != "" and not cond else ""),
          flush=True)
    if not cond:
        FAILS.append(name)


app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)


def pump(ms):
    end = QtCore.QTime.currentTime().addMSecs(ms)
    while QtCore.QTime.currentTime() < end:
        app.processEvents()


win = MainWindow()
win.resize(1400, 900)
win.show()
pump(600)
win.new_document(prompt=False)
win.start_sketch_on_plane("XY")
pump(1500)
ed, vp = win.editor, win.viewport


def rectangle(start, width, height):
    ed.set_tool("rect")
    ed._on_click(start[0], start[1], QtCore.Qt.NoModifier)
    ed._on_move(start[0] + 4, start[1] + 3, QtCore.Qt.NoModifier)
    for ch in width:
        ed.live.type_key(ord(ch), ch)
    ed.live.type_key(QtCore.Qt.Key_Tab, "\t")
    for ch in height:
        ed.live.type_key(ord(ch), ch)
    ed._commit_live()
    pump(1500)


def seen():
    x0, y0, x1, y1 = ed.sketch.bounds()
    return [vp.project(ed.sketch.plane.to_3d(u, v))
            for u in (x0, x1) for v in (y0, y1)]


span = vp.view_span()
rectangle((0.0, 0.0), "5", "4")
check("a small one leaves the view alone",
      abs(vp.view_span() - span) < 1e-6 * span, (span, vp.view_span()))
rectangle((0.0, 0.0), "1200", "700")
check("a large one is all there", all(
    0 <= x <= vp.width() and 0 <= y <= vp.height() for x, y in seen()),
    (seen(), vp.width(), vp.height()))
check("and is as large as was typed",
      abs(ed.sketch.bounds()[2] - ed.sketch.bounds()[0] - 1200) < 1e-6,
      ed.sketch.bounds())
print("%d failure(s)" % len(FAILS))
sys.stdout.flush()
os._exit(1 if FAILS else 0)
