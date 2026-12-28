"""Ctrl+Z in a sketch on a drawing or in an assembly goes back through it.

It went back through the drawing instead: the views placed before went, and
the sketch, still open, was put on a sheet that was no longer there, so what
was drawn in it was gone after Finish Sketch.
"""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ["INVENTCRAFT_NO_WORKERS"] = "1"

import harness  # noqa: E402,F401

from PySide6 import QtCore, QtTest, QtWidgets  # noqa: E402

from inventcraft.core.sketch import STANDARD_PLANES, Sketch  # noqa: E402
from inventcraft.ui.main_window import MainWindow  # noqa: E402

FAILS = []
app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
win = MainWindow()
win.resize(1200, 800)
win.show()
Qt = QtCore.Qt


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + ("  " + ascii(extra) if extra != "" and not cond else ""))
    if not cond:
        FAILS.append(name)


def pump(n=6):
    for _ in range(n):
        app.processEvents()


def line(y):
    win.editor.begin_change()
    win.editor.sketch.add_line((0.0, y), (30.0, y))
    win.editor._touch()
    pump()


def lines():
    return len(win.editor.sketch.entities)


def key(which):
    QtTest.QTest.keyClick(win.sheet_canvas, which, Qt.ControlModifier)
    pump()


for name, back, on in (
        ("the arrows", lambda: win.qat_undo.click(),
         lambda: win.qat_redo.click()),
        ("the keys", lambda: key(Qt.Key_Z), lambda: key(Qt.Key_Y))):
    print(name)
    win.new_drawing(prompt=False)
    win.drawing.path = os.path.join(tempfile.mkdtemp(), "Sheet.icdraw")
    ui = win.drawing_ui
    ui.new_sheet()                      # something on the drawing before it
    win.save_document()
    ui.begin_drawing_sketch(win.drawing.active(), None)
    pump()
    first = lines()
    line(10.0)
    line(20.0)
    line(30.0)
    drawn = lines()
    back()
    pump()
    check("one line goes, the drawing stays", lines() < drawn
          and len(win.drawing.sheets) == 2, (lines(), drawn,
                                             len(win.drawing.sheets)))
    on()
    pump()
    check("and comes again", lines() == drawn, (lines(), drawn))
    back()
    pump()
    left = lines()
    win.finish_sketch()
    pump()
    kept = [s for sheet in win.drawing.sheets for s in sheet.sketches]
    check("finished, it is on the sheet", len(kept) == 1
          and first < left < drawn, (len(kept), first, left, drawn))
    back()
    pump()
    check("back past it, a line at a time as before",
          len(win.drawing.sheets) == 2)

print("in an assembly")
win.new_assembly(prompt=False)
asm = win.assembly
asm.push_undo()
asm.name = "Rig"
asm.modified = True
tool = win.asm_sketch
tool.begin(Sketch(STANDARD_PLANES["XY"], ""), 0)
pump()
line(10.0)
line(20.0)
drawn, depth = lines(), len(asm._undo)
key(Qt.Key_Z)
check("a line goes, the assembly stays", lines() < drawn
      and len(asm._undo) == depth, (lines(), drawn))
key(Qt.Key_Y)
check("and comes again", lines() == drawn)
win.finish_sketch()
pump()
check("finished, it is in the assembly", len(win.assembly.sketches) == 1)

for entry in list(win.session.documents):
    entry.document.modified = False
print("FAILED: %s" % FAILS if FAILS else "ALL PASSED")
sys.stdout.flush()
os._exit(1 if FAILS else 0)
