"""A dimension's value goes where it is put along its line, out past an
end too, both while it is placed and when it is dragged afterwards."""
import math
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import harness  # noqa: E402,F401

from PySide6 import QtCore, QtWidgets

from inventcraft.core.sketch import Constraint
from inventcraft.ui import dimlines
from inventcraft.ui.main_window import MainWindow

failures = 0


def check(name, ok, got=None):
    global failures
    print(("  ok    " if ok else "  FAIL  ") + name
          + ("" if ok or got is None else "   got %r" % (got,)))
    failures += not ok


def near(a, b, tol=1e-6):
    return all(abs(x - y) <= tol for x, y in zip(a, b))


print("the layout")
box = dimlines.Text(12.0, 7.0, (1.0, 0.0), (0.0, 1.0))


def text_at(length, at):
    return dimlines.linear((0, 0), (length, 0), (0, 40), (length, 40),
                           (at, 40), box, 1.0).text[0]


check("off the middle, it stands where it was put",
      text_at(200, 60) == 60, text_at(200, 60))
check("over the first arrow it stays at that end",
      14 < text_at(200, 3) < 40, text_at(200, 3))
check("over the second, at that one",
      160 < text_at(200, 197) < 186, text_at(200, 197))
check("out past the end, it is where it was put",
      text_at(200, 260) == 260 and text_at(200, -70) == -70,
      (text_at(200, 260), text_at(200, -70)))
check("no room inside: it goes out on the side it was put",
      text_at(10, 2) < 0 and text_at(10, 8) > 10,
      (text_at(10, 2), text_at(10, 8)))

print("in a sketch")
app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
win = MainWindow()
win.resize(1400, 900)
win.show()
app.processEvents()
ed, vp = win.editor, win.viewport


def settle(ms=300):
    loop = QtCore.QEventLoop()
    QtCore.QTimer.singleShot(ms, loop.quit)
    loop.exec()


win.new_document(prompt=False)
settle()
win.start_sketch_on_plane("XY")
settle()
s = ed.sketch
ed.autoscale = False
line = s.add_line((-40.0, 0.0), (40.0, 0.0))
a, b = s.entities[line].points
s.add_constraint("horizontal", entities=[line])
ed.render()
vp.fit_all()
settle()


def value(cid):
    c = s.constraints[cid]
    return ed._lay_out_dimension(c, None, ed._dimension_label(c)).text


target = {"kind": "distance", "points": [a, b], "entities": [],
          "current": 80.0}
ed.set_tool("dimension")
ed._dim_target = target
ed._on_move(20.0, 15.0, QtCore.Qt.NoModifier)
check("being placed, it follows the cursor along the line",
      near((ed._dim_along, *ed._dim_offset), (20.0, 0.0, 15.0)),
      (ed._dim_along, ed._dim_offset))
ed._dim_target = None
ed._apply_new_dimension(target, ed._dim_offset, "80", ed._dim_along)
cid = max(s.constraints)
check("put down, it stays there", near(value(cid), (20.0, 15.0), 1e-3),
      value(cid))
check("and is found there", ed._dimension_label_hit(20.0, 15.0) == cid)

ed.set_tool("select")
before = ed._drag_snapshot()
ed._drag_dimension = cid
ed._on_drag_move(75.0, 15.0)
ed._drag_dimension = None
check("dragged out to the side, it stands beside the dimension",
      near(value(cid), (75.0, 15.0), 1e-3), value(cid))
check("which counts as a change, to be undone", ed._drag_moved(before))

c = s.constraints[cid]
again = Constraint.from_dict(c.to_dict())
check("it is saved", abs(again.label_along - 75.0) < 1e-6, again.label_along)
check("one in the middle is saved as it always was",
      "label_along" not in Constraint(1, "distance").to_dict())

# turned a quarter, the value turns with its line
s.remove_constraint(next(k for k, q in s.constraints.items()
                         if q.kind == "horizontal"))
for pid, spot in ((a, (0.0, -40.0)), (b, (0.0, 40.0))):
    s.points[pid].x, s.points[pid].y = spot
check("the line turned, it keeps its place along it",
      near(value(cid), (-15.0, 75.0), 1e-3), value(cid))

ed._scale_sketch(2.0)
check("the sketch scaled, so is that", abs(c.label_along - 150.0) < 1e-6,
      c.label_along)

print("%d failure(s)" % failures)
sys.stdout.flush()
os._exit(1 if failures else 0)
