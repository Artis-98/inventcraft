"""The document's own buttons in the corner of its view: put it aside, and
close it.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402,F401

from PySide6 import QtCore, QtWidgets                               # noqa: E402

from inventcraft.ui.main_window import MainWindow                   # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if extra and not cond else ""))
    if not cond:
        FAILS.append(name)


app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
win = MainWindow()
win.resize(1200, 800)
win.show()
app.processEvents()
corner = win.doc_buttons


def in_corner():
    return (corner.isVisible() and corner.y() == 0
            and corner.x() + corner.width() == win.stack.width())


check("none on the start page", not corner.isVisible())
win.new_document(prompt=False)
app.processEvents()
check("in the corner of a document", in_corner(), corner.geometry())
win.resize(1000, 700)
app.processEvents()
check("still there when the window changes size", in_corner(),
      corner.geometry())
win.viewport.set_view("front")
win.viewport.finish_animation()
win.viewport._arrow_fade = 1.0
win.viewport._apply_arrow_fade()
check("the view is square, with its arrows", win.viewport.is_square())
under = [name for name, (at, strokes) in win.viewport.CUBE_BUTTONS.items()
         for points, _closed in strokes for x, y in points
         if at[0] - x < corner.width() and at[1] - y < corner.height()]
check("clear of the cube's house and arrows", not under, under)

first = win.session.active
corner.aside.click()
app.processEvents()
check("aside: the start page, and the document still open",
      win.on_start_page and len(win.session) == 1
      and not corner.isVisible())
win.activate(first)
app.processEvents()
check("back from its tab, with its buttons", in_corner())

win.new_drawing(prompt=False)
app.processEvents()
check("a drawing has them too", in_corner(), corner.geometry())
drawing = win.session.active
drawing_modified = drawing.modified
asked = []
QtWidgets.QMessageBox.question = staticmethod(
    lambda *a, **k: asked.append(1) or QtWidgets.QMessageBox.Discard)
corner.close_sign.click()
app.processEvents()
check("closes the document in front, and only it",
      win.session.active is first and len(win.session) == 1)
first.document.dirty = True
corner.close_sign.click()
app.processEvents()
check("the last one closed, they go", win.on_start_page
      and not corner.isVisible() and len(win.session) == 0)

print()
print("all passed" if not FAILS else "FAILED: %s" % FAILS)
sys.stdout.flush()
os._exit(1 if FAILS else 0)
