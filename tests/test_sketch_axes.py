"""A sketch shows its two axes from edge to edge of the view, however near
or far it is seen and wherever its plane is, and they go when it is
finished; the zoom to fit takes no notice of them.
"""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402,F401

from PySide6 import QtCore, QtGui, QtWidgets                        # noqa: E402

from inventcraft.ui.main_window import MainWindow                   # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if extra and not cond else ""))
    if not cond:
        FAILS.append(name)


def pump(ms=250):
    loop = QtCore.QEventLoop()
    QtCore.QTimer.singleShot(ms, loop.quit)
    loop.exec()


app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
win = MainWindow()
win.resize(1300, 800)
win.show()
win.new_document(prompt=False)
vp = win.viewport
where = os.path.join(tempfile.mkdtemp(), "view.png")


def picture():
    vp.view.Redraw()
    vp.view.Dump(where)
    return QtGui.QImage(where)


def crossing():
    """How much of the view's sides have the axes at them: the share of a
    row near the bottom, and of a column near the left, a line stands out
    in, as (vertical seen at both ends, horizontal seen at both ends)."""
    image = picture()
    w, h = image.width(), image.height()

    def stands_out(cells):
        light = [QtGui.QColor(c).lightnessF() for c in cells]
        return any(abs(a - (b + c) / 2) > 0.12 for a, b, c in zip(
            light[4:-4], light[:-8], light[8:]))

    def row(y):
        return stands_out([image.pixel(x, y)
                           for x in range(int(w * .3), int(w * .7))])

    def column(x):
        return stands_out([image.pixel(x, y)
                           for y in range(int(h * .3), int(h * .7))])
    return row(8) and row(h - 9), column(8) and column(w - 5)     # clear of the buttons


pump()
check("no axes over a part", crossing() == (False, False), crossing())
win.start_sketch_on_plane("XY")
pump(900)
check("a sketch has both, edge to edge", crossing() == (True, True),
      crossing())
for name, factor in (("near", 40.0), ("far", 0.0005)):
    vp.view.SetZoom(factor, True)
    pump()
    check("  seen from %s too" % name, crossing() == (True, True),
          crossing())

s = win.editor.sketch

s.add_line((0.0, 0.0), (20.0, 10.0))
win.editor.render()
vp.fit_all()
pump(900)
check("the fit is to the line, not to the axes", vp.view_span() < 200,
      vp.view_span())
win.editor.finish() if hasattr(win.editor, "finish") else None
vp.leave_plane_mode()
pump()
check("they go with the sketch", not vp._sketch_axes)

print()
print("all passed" if not FAILS else "FAILED: %s" % FAILS)
os._exit(1 if FAILS else 0)
