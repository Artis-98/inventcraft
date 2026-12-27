"""Constraints put on one after another, or on what is picked beforehand;
their glyphs stay up, and one under the pointer lights up what it holds
(run hidden)."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import harness  # noqa: E402,F401

from PySide6 import QtCore, QtWidgets                               # noqa: E402

app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
from inventcraft.ui.main_window import MainWindow                   # noqa: E402
from inventcraft.ui.theme import C                                  # noqa: E402

FAILS = []
NONE = QtCore.Qt.NoModifier


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if extra != "" and not cond else ""),
          flush=True)
    if not cond:
        FAILS.append(name)


def pump(n=12):
    for _ in range(n):
        app.processEvents()


win = MainWindow()
win.resize(1500, 950)
win.show()
win.new_document(prompt=False)
win.start_sketch_on_plane("XY")
pump()
ed = win.editor
s = ed.sketch
rounds = [s.add_circle((-60 + 40 * i, 0), 4 + 2 * i) for i in range(4)]
flat = [s.add_line((-60, 40 + 10 * i), (0, 42 + 11 * i)) for i in range(2)]
ed.render()
win.viewport.fit_all()
pump()
said = []
ed._complain = said.append


def click(u, v, modifiers=NONE):
    ed._on_move(u, v, NONE)
    ed._on_click(u, v, modifiers)
    ed._on_release(u, v, NONE) if hasattr(ed, "_on_release") else None
    pump(2)


def rim(i):
    c = s.points[s.entities[rounds[i]].points[0]]
    return (c.x, c.y - s.entities[rounds[i]].radius)


def sizes():
    return [round(s.entities[e].radius, 6) for e in rounds]


def equals():
    return [c for c in s.constraints.values() if c.kind == "equal"]


print("picked beforehand")
click(*rim(0))
click(*rim(1), QtCore.Qt.ShiftModifier)
check("Shift adds to the pick", len(ed.selected_entities) == 2,
      ed.selected_entities)
ed.start_constraint("equal")
check("the two are equal at once", len(equals()) == 1
      and sizes()[0] == sizes()[1], sizes())
check("and nothing is left running", ed._pending_constraint is None)
check("its glyph stays on the sketch",
      equals()[0].id in [b[0] for b in ed._badges], ed._badges)

print("the pointer over a glyph")
cid = equals()[0].id
spot = next(b[1] for b in ed._badges if b[0] == cid)
seen = []
real = win.viewport.draw_shape
win.viewport.draw_shape = lambda shape, colour="", width=1, **k: (
    seen.append((colour, width)), real(shape, colour, width, **k))[1]
ed._on_move(*spot, NONE)
win.viewport.draw_shape = real
check("lights up both circles",
      sum(c == C.sketch_hover for c, _w in seen) == 2, seen)
ed._on_move(100, 100, NONE)

print("several picked beforehand")
ed.undo()
s = ed.sketch
ed.clear_selection()
for i in range(4):
    click(*rim(i), QtCore.Qt.ShiftModifier)
ed.start_constraint("equal")
check("all of them are equal", len(equals()) == 3
      and len(set(sizes())) == 1, (sizes(), said))


print("one that is there already")
del said[:]
for i in range(2):
    click(*rim(i), QtCore.Qt.ShiftModifier)
ed.start_constraint("equal")
THERE = "The sketch already has that constraint."
check("is said to be there, and not put on twice", len(equals()) == 3
      and said == [THERE], (len(equals()), said))
check("and its glyph shows where", any(
    c.id in [b[0] for b in ed._badges] for c in equals()
    if set(c.entities) == set(rounds[:2])), ed._badges)
del said[:]
for i in (2, 3):
    click(*rim(i), QtCore.Qt.ShiftModifier)
ed.start_constraint("equal")
check("and so is one that follows from the others", not said
      and len(set(sizes())) == 1, (len(equals()), said))
ed.clear_selection()
extra = s.add_circle((90, 0), 3)
ed.selected_entities = [rounds[0], rounds[1], extra]
before = len(equals())
ed.start_constraint("equal")
check("the rest still go on", len(equals()) == before + 1 and not said
      and abs(s.entities[extra].radius - sizes()[0]) < 1e-6,
      (before, len(equals()), s.entities[extra].radius, sizes(), said))

print("one after another")
for c in equals():
    s.remove_constraint(c.id)
for i, e in enumerate(rounds):
    s.entities[e].radius = 4 + 2 * i
ed.clear_selection()
ed.render()
check("none left", not equals())
ed._on_key(QtCore.Qt.Key_Equal, "=")
check("= is Equal", ed._pending_constraint == "equal")
for i in range(4):
    click(*rim(i))
check("four circles, two pairs", len(equals()) == 2
      and sizes()[0] == sizes()[1] and sizes()[2] == sizes()[3]
      and sizes()[0] != sizes()[2], (sizes(), said))
click(*rim(0))
click(100, 100)
check("an empty spot lets go of half a pair", not ed.selected_entities
      and ed._pending_constraint == "equal")

print("its button")
lit = lambda: [k for k, b in win.constraint_buttons.items() if b.isChecked()]
check("is lit while it runs", lit() == ["equal"], lit())
win.constraint_buttons["parallel"].click()
check("another takes its place", lit() == ["parallel"]
      and ed._pending_constraint == "parallel", lit())
win.constraint_buttons["parallel"].click()
check("clicked again it is let go", not lit()
      and ed._pending_constraint is None, lit())
win.constraint_buttons["equal"].click()
win.set_sketch_tool("line")
check("a drawing tool puts it out", not lit()
      and ed._pending_constraint is None, lit())
win.set_sketch_tool("select")
win.constraint_buttons["equal"].click()
ed.escape()
check("and so does Esc", not lit(), lit())

print("the keys")
win._show_constraints(False)
check("F9 puts the glyphs away", not ed._badges, ed._badges)
win._show_constraints(True)
check("F8 shows them all", len(ed._badges) == len(equals()), ed._badges)
win._show_constraints(False)
ed.selected_entities = [flat[0]]
ed._on_key(QtCore.Qt.Key_Minus, "-")
a, b = (s.points[p] for p in s.entities[flat[0]].points)
check("- levels the line picked", abs(a.y - b.y) < 1e-6, (a.y, b.y))
tip = next(b.toolTip() for b in win.findChildren(QtWidgets.QToolButton)
           if b.toolTip().startswith("Equal"))
check("the tip says the key and what it does", tip.startswith("Equal (=): "),
      tip)

print("ALL PASS" if not FAILS else "FAILED: %s" % FAILS, flush=True)
os._exit(1 if FAILS else 0)
