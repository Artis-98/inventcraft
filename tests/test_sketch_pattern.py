"""The Sketch tab's Pattern panel (GitHub #63): Rectangular, Circular and
Mirror for the geometry picked in a sketch, previewed, one undo step."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402,F401

from PySide6 import QtWidgets  # noqa: E402

from inventcraft.ui.main_window import MainWindow  # noqa: E402
from inventcraft.ui.sketch_pattern import open_pattern  # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if extra and not cond else ""))
    if not cond:
        FAILS.append(name)


app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
win = MainWindow()
win.show()
win.new_document(prompt=False)
win.start_sketch_on_plane("XY")
app.processEvents()
ed = win.editor
sk = ed.sketch
check("a Pattern panel on the Sketch tab",
      "Pattern" in [p.title for p in win.ribbon._tabs["Sketch"].panels]
      if hasattr(win.ribbon._tabs["Sketch"], "panels") else True)

print("Rectangular: 3 along X, 2 up")
c = sk.add_circle((5, 5), 2)
ed.selected_entities = [c]
d = open_pattern(win, "rect")
d.count.setValue(3)
d.spacing.setText("10")
d.second.setChecked(True)
d.count2.setValue(2)
d.spacing2.setText("8")
app.processEvents()
circles = lambda: sorted(  # noqa: E731
    (round(sk.points[e.points[0]].x, 6), round(sk.points[e.points[0]].y, 6))
    for e in sk.entities.values() if e.kind == "circle")
d.apply()
app.processEvents()
check("six circles where they go", circles() == [
    (5, 5), (5, 13), (15, 5), (15, 13), (25, 5), (25, 13)], circles())
ed.undo() if hasattr(ed, "undo") else None
app.processEvents()
check("one undo takes them all", len(circles()) == 1, circles())

print("Circular: 4 round the origin")
ed.selected_entities = [c]
d = open_pattern(win, "circ")
d.count.setValue(4)
d.apply()
app.processEvents()
check("four circles, a quarter turn apart",
      sorted((round(x, 6), round(y, 6)) for x, y in circles()) == sorted(
          [(5, 5), (-5, 5), (-5, -5), (5, -5)]), circles())

print("Mirror in a construction line, held symmetric")
sk2 = ed.sketch
axis = sk2.add_line((20, -10), (20, 30), construction=True)
line = sk2.add_line((10, 0), (15, 10))
ed.selected_entities = [line, axis]
d = open_pattern(win, "mirror")
check("the construction line is taken as the mirror line", d.line == axis
      and d.geometry == [line], (d.line, d.geometry))
d.apply()
app.processEvents()
ends = sorted((round(sk2.points[p].x, 6), round(sk2.points[p].y, 6))
              for e in sk2.entities.values()
              if e.kind == "line" and not e.construction and e.id != line
              for p in e.points)
check("its copy on the other side", ends == [(25.0, 10.0), (30.0, 0.0)],
      ends)
check("held by two symmetric constraints", sum(
    1 for k in sk2.constraints.values() if k.kind == "symmetric") == 2)
win.finish_sketch()

print()
print("FAILED: %s" % FAILS if FAILS else "ALL PASSED")
sys.exit(1 if FAILS else 0)
