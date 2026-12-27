"""A dimension runs to an edge of the part with nothing projected for it,
as in SolidWorks, where Application Options says so: the sketch stays clean,
the dimension follows the part, and what held it goes with it (run hidden).  Optional: a folder for a
picture."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import harness  # noqa: E402,F401

from PySide6 import QtCore, QtWidgets                               # noqa: E402

app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
from inventcraft.core import prefs                                  # noqa: E402
from inventcraft.core.document import Document                      # noqa: E402
from inventcraft.core.features import (PrimitiveFeature,           # noqa: E402
                                       SketchFeature)
from inventcraft.core.sketch import Sketch, SketchPlane            # noqa: E402
from inventcraft.ui.main_window import MainWindow                   # noqa: E402
from inventcraft.ui import theme                                    # noqa: E402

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


if len(sys.argv) > 1:
    theme.set_theme("slate")
win = MainWindow()
win.resize(1500, 950)
win.show()
win.new_document(prompt=False)
box = PrimitiveFeature(kind="box", a="80", b="50", c="20")
win.document.add_feature(box)
win.rebuild()
pump()
plane = SketchPlane(origin=(0, 0, 20), normal=(0, 0, 1), xdir=(1, 0, 0))
feature = SketchFeature(sketch=Sketch(plane))
win.document.add_feature(feature)
win.rebuild()
win.edit_sketch(feature.id)
pump()
ed = win.editor
s = ed.sketch
line = s.add_line((50, 10), (50, 30))
hole = s.add_circle((20, 25), 5)
s.add_constraint("vertical", entities=[line])
ed.render()
drawn = set(s.entities)


def click(u, v):
    ed._on_move(u, v, NONE)
    ed._on_click(u, v, NONE)
    pump(2)


def value(text):
    ed._value_apply(text)
    pump(4)


def dims():
    return [c for c in s.constraints.values() if c.is_dimension]


print("as it comes: an edge of the part is not taken")
check("the setting is off", prefs.Preferences().dimension_to_edges is False
      and prefs.Preferences.from_dict({}).dimension_to_edges is False)
ed.set_tool("dimension")
ed._on_move(80, 30, NONE)
check("nothing lights up", ed._edge_lit is None)
click(50, 20)
click(80, 30)
check("and nothing is put into the sketch", set(s.entities) == drawn
      and not s.projections, s.projections)
ed.set_tool("select")
prefs.prefs().dimension_to_edges = True
check("the setting is kept", prefs.Preferences.from_dict(
    prefs.prefs().to_dict()).dimension_to_edges is True)

print("a line to an edge of the part")
ed.set_tool("dimension")
ed._on_move(80, 30, NONE)
check("the edge lights up under the pointer", ed._edge_lit is not None)
click(50, 20)
click(80, 30)
check("nothing is drawn for it", ed._dim_target is not None
      and ed._dim_target["kind"] != "distance"
      or len(ed._dim_picks) == 2, ed._dim_target)
click(65, 40)
value("25")
check("the dimension is there", len(dims()) == 1, dims())
x = s.points[s.entities[line].points[0]].x
check("and the line went to 25 from the edge", abs(x - 55) < 1e-6, x)
check("no projected line to be seen or picked",
      set(s.entities) - s.unseen()[0] == drawn
      and ed.pick(80, 45) == (None, None))

print("undo and redo")
ed.undo()
pump()
check("undo leaves nothing of the edge", not dims()
      and set(s.entities) == drawn and not s.projections,
      (set(s.entities) - drawn, s.projections))
ed.redo()
pump()
check("redo brings the dimension back", len(dims()) == 1, dims())
check("and the edge it runs to, still out of sight",
      len(s.unseen()[0]) == 1
      and set(s.entities) - s.unseen()[0] == drawn,
      (set(s.entities) - drawn, s.projections))

print("a circle to an edge")
ed.set_tool("dimension")
centre = s.entities[hole].points[0]
click(20, 25)
click(0, 40)
click(10, 60)
value("15")
check("its centre is 15 from the side", abs(s.points[centre].x - 15) < 1e-6,
      s.points[centre].x)

print("given up")
before = len(s.unseen()[0])
ed.set_tool("dimension")
click(50, 0)
check("held while it is being placed", len(s.unseen()[0]) == before + 1)
ed.escape()
check("and let go of", len(s.unseen()[0]) == before, s.unseen())

print("a size of the part itself")
ed.set_tool("dimension")
click(40, 50)
click(40, 70)
pump()
own = [c for c in dims() if not c.driving]
check("only reads it", len(own) == 1
      and abs(own[0].value - 80) < 1e-6, [(c.value, c.driving)
                                          for c in dims()])
ed.set_tool("select")
if len(sys.argv) > 1:
    win.viewport.fit_all()
    pump(20)
    win.viewport.view.Dump(os.path.join(sys.argv[1], "cota_borda.png"))

print("the part changes")
again = Document.from_dict(win.document.to_dict()) if hasattr(
    Document, "from_dict") else win.document
kept = next(f for f in again.features if f.id == feature.id).sketch
check("saved and read back", len(kept.unseen()[0]) == len(s.unseen()[0]))
win.finish_sketch()
pump()
box.a = "100"
win.rebuild()
pump()
s = feature.sketch
x = s.points[s.entities[line].points[0]].x
check("the line keeps its 25 from the edge", abs(x - 75) < 1e-6, x)

print("and the dimension goes")
win.edit_sketch(feature.id)
pump()
ed.delete_dimensions([c.id for c in ed.sketch.constraints.values()
                      if c.is_dimension])
check("nothing of the edge is left", not ed.sketch.projections
      and set(ed.sketch.entities) == drawn, ed.sketch.projections)

print("ALL PASS" if not FAILS else "FAILED: %s" % FAILS, flush=True)
os._exit(1 if FAILS else 0)
