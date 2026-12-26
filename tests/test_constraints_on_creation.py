"""A shape shows what holds it as soon as it is drawn, as in Inventor."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import harness  # noqa: E402,F401

from PySide6 import QtCore, QtWidgets

from inventcraft.ui.main_window import MainWindow

failures = 0


def check(name, ok, got=None):
    global failures
    print(("  ok    " if ok else "  FAIL  ") + name
          + ("" if ok or got is None else "   got %r" % (got,)))
    failures += not ok


app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
win = MainWindow()
win.resize(1400, 900)
win.show()
win.new_document(prompt=False)
win.start_sketch_on_plane("XY")
app.processEvents()
ed = win.editor
ed.snap_grid = False
s = ed.sketch


def click(u, v):
    ed._on_move(u, v, QtCore.Qt.NoModifier)
    ed._on_click(u, v, QtCore.Qt.NoModifier)


def shown():
    return sorted(s.constraints[b[0]].kind for b in ed._badges)


ed.set_tool("rect")
click(-60.0, -40.0)
check("nothing is shown before there is a shape", shown() == [], shown())
click(50.0, 30.0)
check("the rectangle shows what holds it",
      shown() == ["horizontal"] * 2 + ["vertical"] * 2, shown())
first = {b[0] for b in ed._badges}

ed.set_tool("select")
check("Esc out of the tool leaves them to be read", len(ed._badge_layout()) == 4)
ed.render()
spot = ed._badges[0][1]
click(*spot)
check("one can be picked there", ed.selected_constraint == ed._badges[0][0])
check("  and the rest stay", len(ed._badges) == 4, len(ed._badges))
click(*ed._badges[0][1])
click(200.0, 200.0)
check("a click away puts them out", shown() == [], shown())

ed.set_tool("rect")
click(100.0, 100.0)
click(160.0, 150.0)
now = {b[0] for b in ed._badges}
check("the next shape shows its own and not the last one's",
      len(now) == 4 and not now & first, (now, first))
ed.set_tool("circle")
check("another tool clears the view for itself", ed._badge_layout() == [])

print("%d failure(s)" % failures)
sys.stdout.flush()
os._exit(1 if failures else 0)
