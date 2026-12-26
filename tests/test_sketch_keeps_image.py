"""What a sketch's Mirror, Split and Pattern hold to, measured in Inventor.

A mirrored circle kept its old size when the other changed; Split stopped
at a line that would only cross if it ran on, and held the two pieces in
line; and Delete took a pattern's original, all the copies with it.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402,F401

from PySide6 import QtWidgets                                  # noqa: E402

from inventcraft.core import sketchedit                        # noqa: E402
from inventcraft.core.sketch import Sketch                     # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if not cond else ""))
    if not cond:
        FAILS.append(name)


def near(a, b):
    return abs(a - b) < 1e-4


print("a mirrored circle")
for which in (0, 1):
    s = Sketch()
    axis = s.add_line((0, -50), (0, 50))
    a = s.add_circle((20, 10), 5)
    b = s.mirror([a], axis)[0]
    s.add_constraint("diameter", entities=[(a, b)[which]], value=16.0)
    s.solve({})
    sizes = [s.entities[e].radius for e in (a, b)]
    check("a diameter on the %s is that of both"
          % ("copy" if which else "original"),
          near(sizes[0], 8) and near(sizes[1], 8), sizes)
    check("and they still mirror each other", not s.conflicting and near(
        s.points[s.entities[a].points[0]].x,
        -s.points[s.entities[b].points[0]].x), s.solve_message)
s = Sketch()
axis = s.add_line((0, -50), (0, 50))
a = s.add_circle((0, 10), 5)
b = s.mirror([a], axis)[0]
s.add_constraint("diameter", entities=[a], value=16.0)
s.solve({})
check("one standing on the line too", near(s.entities[b].radius, 8)
      and not s.conflicting, s.solve_message)
s = Sketch()
axis = s.add_line((0, -50), (0, 50))
a = s.add_ellipse((30, 0), (40, 0), 4)
b = s.mirror([a], axis)[0]
s.entities[a].radius = 6
s.solve({})
check("an ellipse is as wide as its image",
      near(s.entities[a].radius, s.entities[b].radius),
      (s.entities[a].radius, s.entities[b].radius))
s = Sketch()
axis = s.add_line((0, -50), (0, 50))
a = s.add_arc((20, 0), 10, 0.2, 1.5)
b = s.mirror([a], axis)[0]
s.add_constraint("radius", entities=[a], value=12.0)
s.solve({})
check("an arc, which its points already hold", near(
    s.entities[b].radius, 12) and not s.conflicting, s.solve_message)

print("Split")
s = Sketch()
a = s.add_line((0, 0), (60, 0))
s.add_line((20, 8), (20, 25))
made = sketchedit.split(s, a, (45, 0))
xs = sorted({round(s.points[p].x, 6) for e in made
             for p in s.entities[e].points})
check("at a line that would cross if it ran on", xs == [0, 20, 60], xs)
s = Sketch()
a = s.add_line((0, 0), (60, 0))
s.add_line((20, 8), (20, 25))
s.add_line((40, -5), (40, 5))
made = sketchedit.split(s, a, (22, 0))
xs = sorted({round(s.points[p].x, 6) for e in made
             for p in s.entities[e].points})
check("but one that does cross comes first", xs == [0, 40, 60], xs)
check("the pieces are not held in line", not any(
    c.kind == "collinear" for c in s.constraints.values()))
check("and meet at one point", len(made) == 2 and len(
    set(s.entities[made[0]].points) & set(s.entities[made[1]].points)) == 1)
s = Sketch()
a = s.add_line((0, 0), (60, 0))
s.add_line((0, 20), (60, 20))
check("still refused with nothing to cut it",
      not sketchedit.split(s, a, (45, 0)) and len(s.entities) == 2)
s = Sketch()
a = s.add_circle((30, 0), 15)
s.add_line((30, 0), (60, 0))
check("and a circle cut in one place",
      not sketchedit.split(s, a, (30, 15)) and len(s.entities) == 2)

print("Delete and patterns")
from inventcraft.ui.main_window import MainWindow              # noqa: E402

app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
win = MainWindow()
win.show()
ed = win.editor
said = []
ed._complain = said.append


def fresh(kind="rect"):
    win.new_document(prompt=False)
    win.start_sketch_on_plane("XY")
    s = ed.sketch
    said.clear()
    a = s.add_circle((20, 10), 3)
    if kind == "rect":
        guide = s.add_line((0, -15), (60, -15))
        p = sketchedit.SketchPattern(kind="rect", sources=[a], line1=guide,
                                     count1="4", spacing1="10")
    else:
        guide = s.add_circle((0, 0), 5)
        p = sketchedit.SketchPattern(kind="circ", sources=[a], count1="4",
                                     axis=s.entities[guide].points[0],
                                     fitted=True)
    made = sketchedit.add_pattern(s, p, {})
    ed.solve()
    return s, a, guide, made


def delete(*eids, points=()):
    ed.selected_entities = list(eids)
    ed.selected_points = list(points)
    ed.delete_selected()


for kind in ("rect", "circ"):
    s, a, guide, made = fresh(kind)
    delete(a)
    check(kind + ": the original stays, and it says why",
          a in s.entities and len(s.entities) == 5 and len(said) == 1, said)
    delete(guide)
    check(kind + ": so does what it goes along or round",
          guide in s.entities and len(s.patterns) == 1 and len(said) == 2)
    delete(points=[s.entities[guide].points[0]])
    check(kind + ": by one of its points too", guide in s.entities)
    said.clear()
    delete(made[0])
    check(kind + ": a copy goes on its own",
          made[0] not in s.entities and len(s.entities) == 4 and not said)
    loose = s.add_line((0, 80), (10, 80))
    delete(a, loose)
    check(kind + ": what else was picked still goes",
          loose not in s.entities and a in s.entities and len(said) == 1)
    said.clear()
    delete(*list(s.entities))
    check(kind + ": all of it picked, all of it goes",
          not s.entities and not s.patterns and not said, len(s.entities))
s, a, guide, made = fresh()
sketchedit.dissolve(s, next(iter(s.patterns)))
delete(a)
check("a pattern let go holds nothing", a not in s.entities and not said)

print()
if FAILS:
    print("FAILED: %s" % FAILS)
    sys.stdout.flush()
    os._exit(1)
print("all good")
sys.stdout.flush()
os._exit(0)
