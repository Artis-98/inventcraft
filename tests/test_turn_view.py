"""A drawing view turned another way, and what is drawn on it.

Turning a base view used to leave its centre marks and lines where they
were, about a side no longer there. As Inventor has it, what is tied to
the model goes with it; the automated marks are put on for the new side;
what only lies on the paper is shown as lost. An isometric has a direction
of its own: double-clicked it gets the cube, and its base turned later
does not turn it.
"""
import os
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402,F401

os.environ.setdefault("INVENTCRAFT_SETTINGS_ORG", "IITEG-tests")

from PySide6 import QtCore, QtWidgets                              # noqa: E402

from inventcraft.core import drawing as dwg                        # noqa: E402
from inventcraft.core import hlr                                   # noqa: E402
from inventcraft.core.document import Document                     # noqa: E402
from inventcraft.core.drawing import Annotation                    # noqa: E402
from inventcraft.core.features import CUT, PrimitiveFeature        # noqa: E402
from inventcraft.ui import drawing_ui                              # noqa: E402
from inventcraft.ui.drawing_tools import CentreMarkTool, CentrelineTool  # noqa: E402,E501
from inventcraft.ui.main_window import MainWindow                  # noqa: E402
from inventcraft.ui.sheetcube import looking_at                    # noqa: E402

FAILS = []
WORK = tempfile.mkdtemp(prefix="ic_turn_")
SHOTS = os.environ.get("IC_SHOTS", "")
app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
win = MainWindow()
win.resize(1300, 850)
win.show()


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + ("  " + str(extra) if not cond else ""))
    if not cond:
        FAILS.append(name)


def settle(ms=250):
    end = time.monotonic() + ms / 1000.0
    while time.monotonic() < end:
        app.processEvents(QtCore.QEventLoop.AllEvents, 20)
    ui.refine_now(60)


def near(a, b, tol=0.01):
    return all(abs(x - y) <= tol for x, y in zip(a, b))


def shot(name):
    if SHOTS:
        os.makedirs(SHOTS, exist_ok=True)
        ui.canvas.grab().save(os.path.join(SHOTS, name + ".png"))


# 60 x 40 x 20, a hole of 12 straight down it, off the middle
part = Document()
part.add_feature(PrimitiveFeature(name="Block", kind="box", a="60", b="40",
                                  c="20"))
part.add_feature(PrimitiveFeature(name="Hole", kind="cylinder", a="6",
                                  b="20", operation=CUT,
                                  origin=("20", "15", "0")))
part.rebuild()
BLOCK = part.save(os.path.join(WORK, "Block"))

win.new_drawing(prompt=False)
ui = win.drawing_ui
settle(300)
win.drawing.path = os.path.join(WORK, "Turn.icdraw")
win.save_document()
doc = win.drawing
sheet = doc.active()
base = ui.create_views({"path": BLOCK, "scale": 1.0, "name": "Block"},
                       *hlr.ORIENTATIONS["front"], 100.0, 180.0,
                       [(100.0, 90.0), (190.0, 250.0)])
settle()
top, iso = [v for v in sheet.views if v.parent == base.id]


def of(view, kind):
    return [a for a in sheet.annotations
            if a.view == view.id and a.kind == kind]


def turn(name):
    ui.apply_view_edit(
        base, {"path": BLOCK, "scale": 1.0, "name": "Block"},
        *hlr.ORIENTATIONS[name], base.x, base.y,
        [(top.x, top.y), (iso.x, iso.y)], [top.id, iso.id])
    settle()


class Pick:
    def __init__(self, view, a, radius=0.0):
        self.view, self.a, self.radius = view.id, a, radius


print("put on by hand")
mark = CentreMarkTool(ui, sheet)
mark.picks = [Pick(top, tuple(of(top, dwg.CENTRE_MARK)[0].points[0]), 6.0)]
mark.make(None)
hand = of(top, dwg.CENTRE_MARK)[-1]
check("a centre mark is tied to its circle", hand.anchored, hand.anchors)
line = CentrelineTool(ui, sheet)
line.picks = [Pick(top, (-30.0, -20.0)), Pick(top, (-30.0, 20.0))]
line.make(None)
drawn = of(top, dwg.CENTRELINE)[-1]
check("a centre line to the points it runs between, and still runs past",
      drawn.anchored and near(sorted(p[1] for p in drawn.points),
                              (-22.0, 22.0)), drawn.points)
size = Annotation(kind=dwg.LINEAR, view=base.id, axis="x",
                  points=[[-30.0, -10.0], [30.0, -10.0]])
ui._anchor_exact(doc, sheet, base, size)
doc.add_annotation(sheet, size)
loose = doc.add_annotation(sheet, Annotation(
    kind=dwg.LINEAR, view=base.id, points=[[-7.0, 3.0], [11.0, 3.0]]))
words = doc.add_annotation(sheet, Annotation(
    kind=dwg.NOTE, view=base.id, points=[[0.0, 30.0]], text="Deburr"))
check("the dimension is tied, the other is not",
      size.anchored and not loose.anchored)

print("the base view turned to look down the hole")
iso_look = ui.generator.orientation(doc, sheet, iso)
turn("top")
marks, lines = of(base, dwg.CENTRE_MARK), of(base, dwg.CENTRELINE)
check("the line of the old side is gone, a mark on the hole instead",
      len(marks) == 1 and not lines, (len(marks), len(lines)))
check("where the hole is", marks and near(marks[0].points[0], (-10.0, -5.0)),
      marks and marks[0].points)
auto = [a for a in of(top, dwg.CENTRELINE) if a.text == dwg.AUTO_CENTRES]
check("the view under it, now from the side, a line instead of its mark",
      len(auto) == 1 and not [a for a in of(top, dwg.CENTRE_MARK)
                              if a.text == dwg.AUTO_CENTRES], auto)
check("the mark put on by hand is still on its hole",
      hand in sheet.annotations and not hand.sick
      and abs(hand.points[0][0] + 10.0) < 0.01, hand.points)
check("the dimension still reads the block", not size.sick
      and abs(size.measure() - 60.0) < 0.01, size.points)
check("the one only on the paper is shown as lost", loose.sick)
check("words stay as they are", not words.sick
      and near(words.points[0], (0.0, 30.0)))

print("again, to where the hole is not seen square")
shot("top")
turn("iso")
check("no mark and no line", not of(base, dwg.CENTRE_MARK)
      and not of(base, dwg.CENTRELINE))
turn("front")
check("and back: the line is there again",
      len(of(base, dwg.CENTRELINE)) == 1 and not of(base, dwg.CENTRE_MARK))
check("the hand's mark back where it was",
      near(hand.points[0], (-10.0, -5.0)), hand.points)
check("kept in the file", dwg.View.from_dict(base.to_dict()).centres)

print("views placed without them stay without")
bare = ui.create_views({"path": BLOCK, "scale": 1.0, "name": "Bare",
                        "centrelines": False},
                       *hlr.ORIENTATIONS["front"], 300.0, 90.0, [])
settle()
ui.apply_view_edit(bare, {"path": BLOCK, "scale": 1.0, "name": "Bare"},
                   *hlr.ORIENTATIONS["top"], bare.x, bare.y, [], [])
settle()
check("turned, none", not of(bare, dwg.CENTRE_MARK)
      and not of(bare, dwg.CENTRELINE))

print("a projection dragged to the other side")
side = ui.create_projected(base.id, 180.0, 180.0)
settle()
seen = ui.generator.orientation(doc, sheet, side)[0]
end = Annotation(kind=dwg.LINEAR, view=side.id, axis="x",
                 points=[[-20.0, -10.0], [20.0, -10.0]])
ui._anchor_exact(doc, sheet, side, end)
doc.add_annotation(sheet, end)
first = end.points[0][0]
side.x = 20.0
ui._canvas_changed()
check("it looks from the other side, its dimension with it",
      not near(ui.generator.orientation(doc, sheet, side)[0], seen)
      and abs(end.points[0][0] + first) < 0.01, end.points)

print("the isometric, with the cube")
ui.edit_view(iso.id)
session = ui._placer
check("double-clicked, it has the cube beside it",
      isinstance(session, drawing_ui.TurnViewSession), session)
check("turning with its base view, until it is turned",
      session.dialog.follows.isChecked())
session.projections.wait()
app.processEvents()
shot("cube")
want = looking_at((1.0, 1.0, 1.0))
session.set_orientation(*want)
check("the cube turned: no longer with the base",
      not session.dialog.follows.isChecked())
session.projections.wait()
app.processEvents()
shot("turned")
session.dialog.accept()
settle()
check("OK turns it", near(iso.direction, want[0]) and near(
    ui.generator.orientation(doc, sheet, iso)[0], want[0]), iso.direction)
check("and drawn so", iso.projection is not None and iso.projection.ok
      and near(iso.drawn_as[0], want[0]))
turn("right")
check("its base turned, it still looks where it was told",
      near(ui.generator.orientation(doc, sheet, iso)[0], want[0]))
ui.edit_view(iso.id)
check("opened again it says so", not ui._placer.dialog.follows.isChecked())
ui._placer.dialog.reject()
app.processEvents()
check("Cancel changes nothing", near(iso.direction, want[0])
      and ui._placer is None)
ui.edit_view(iso.id)
ui._placer.dialog.follows.setChecked(True)
ui._placer.dialog.accept()
settle()
check("back with the base view", not iso.direction)
turn("front")
check("as it was to begin with", near(ui.generator.orientation(
    doc, sheet, iso)[0], iso_look[0]))
doc.undo()
check("undone without a fault", doc.active() is not None)

print("View Properties of a view pointed by the cube")
sheet = win.drawing.active()
base = [v for v in sheet.views if v.name == "Block"][0]
base.direction, base.up = [list(v) for v in looking_at((-1.0, 1.0, 1.0))]
base.orientation = "front"
box = drawing_ui.ViewDialog(win, win.drawing, sheet, base)
box.apply()
check("OK leaves it looking where it did", len(base.direction) == 3,
      base.direction)
box.deleteLater()

win.drawing.modified = False
win.close()
print()
print("FAILED: %s" % FAILS if FAILS else "ALL PASSED")
sys.stdout.flush()
os._exit(1 if FAILS else 0)
