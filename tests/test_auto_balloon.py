"""Auto Balloon: clear of everything on the sheet, no leaders crossing,
small parts together on one leader, and Attach Balloon."""
import math
import os
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import harness  # noqa: E402,F401

from PySide6 import QtCore, QtWidgets                            # noqa: E402

from inventcraft.core import balloons                            # noqa: E402
from inventcraft.core import drawing as dwg                      # noqa: E402
from inventcraft.core import hlr                                 # noqa: E402

FAILS = []
WORK = tempfile.mkdtemp(prefix="ic_ab_")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MODEL = os.path.join(ROOT, "tests", "fixtures", "excavator",
                     "Excavator.icasm")
SHOT = sys.argv[1] if len(sys.argv) > 1 else ""


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + ("  " + str(extra) if not cond else ""))
    if not cond:
        FAILS.append(name)


def crosses(a, b, c, d):
    def turn(p, q, r):
        return (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0])
    return (turn(c, d, a) * turn(c, d, b) < 0
            and turn(a, b, c) * turn(a, b, d) < 0)


print("the matching takes more seats than parts")
got = balloons.shortest_matching([[5, 1, 9, 2], [4, 1, 0.5, 8]])
check("least all told", got == [1, 2], got)

print("grouping")


def part(name, x, y, size=4):
    return (name, (x, y), [(x - size / 2, y - size / 2),
                           (x + size / 2, y + size / 2)])


groups = balloons.grouped([
    part("frame", 0, 0, 80), part("bolt", 10, 10), part("washer", 12, 10),
    part("nut", 14, 11), part("knob", 40, 0), part("cover", 11, 10, 30)])
check("a bolt, washer and nut together, the rest apart",
      [[t[0] for t in g] for g in groups] == [
          ["frame"], ["bolt", "washer", "nut"], ["knob"], ["cover"]], groups)
row = balloons.grouped([part("p%d" % k, k * 4.0, 0) for k in range(12)])
check("a long row of small parts is not one place", len(row) > 2, len(row))

print("seats keep clear")
box = (0, 0, 60, 40)
blocked = [(65, -50, 200, 100), (-40, 45, 100, 80)]
frame = (-60, -60, 200, 100)
placed = balloons.seats([[part("a%d" % k, 6.0 * k + 3, 20)]
                         for k in range(10)], box, blocked, frame)
check("off what is there", not [s for _t, s in placed if any(
    balloons._hits(s, b) for b in blocked)], placed)
check("and inside the border", all(
    frame[0] < s[0] < frame[2] and frame[1] < s[1] < frame[3]
    for _t, s in placed))
check("each its own", len({s for _t, s in placed}) == 10)
none = balloons.seats([[part("a", 5, 5)]], box, [], (0, 0, 60, 40))
check("no room at all still gives a seat", len(none) == 1)

print("on a drawing")
from inventcraft.ui.main_window import MainWindow                # noqa: E402

app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
win = MainWindow()
win.resize(1300, 850)
win.show()


def settle(ms=250):
    end = time.monotonic() + ms / 1000.0
    while time.monotonic() < end:
        app.processEvents(QtCore.QEventLoop.AllEvents, 20)


win.new_drawing(prompt=False)
settle(300)
win.drawing.path = os.path.join(WORK, "Balloons.icdraw")
win.save_document()
settle(200)
ui = win.drawing_ui
d, u = hlr.ORIENTATIONS["front"]
view = ui.create_views({"path": MODEL, "scale": 0.05, "name": "Front"},
                       d, u, 200.0, 150.0, [])
ui.refine_now(300)
settle(200)
sheet = win.drawing.active()
ui.canvas.select([view.id])
ui.add_parts_list()
settle(200)
ui.canvas.select([view.id])
ui.auto_balloon()
settle(200)
notes = [a for a in sheet.annotations_for(view.id) if a.kind == dwg.BALLOON]
targets = {t[0] for t in ui.generator.balloon_targets(
    win.drawing, sheet, view)}
said = [c for n in notes for c in [n.component] + n.attached]
check("every part once", sorted(said) == sorted(targets),
      (len(said), len(targets)))
seats = [(n.points[0][0] + n.offset[0], n.points[0][1] + n.offset[1])
         for n in notes]
others = [a for a in sheet.annotations if a.kind != dwg.BALLOON]
keep, sheet.annotations = sheet.annotations, others
blocked = balloons.taken(win.drawing, sheet, view)
sheet.annotations = keep
check("clear of the parts list and title block", not [
    s for s in seats if any(balloons._hits(s, b, 3.6) for b in blocked)])
legs = [((n.points[0][0], n.points[0][1]), s) for n, s in zip(notes, seats)]
check("no leader crosses another", not [
    1 for i, a in enumerate(legs) for b in legs[i + 1:]
    if crosses(a[0], a[1], b[0], b[1])])
check("none on top of another", all(
    math.dist(a, b) > 7 for i, a in enumerate(seats) for b in seats[i + 1:]))
if SHOT:
    ui.canvas.fit()
    settle(200)
    ui.canvas.grab().save(SHOT)
before = len(sheet.annotations)
ui.canvas.select([view.id])
ui.auto_balloon()
check("again adds none", len(win.drawing.active().annotations) == before)

print("Attach Balloon")
sheet = win.drawing.active()
notes = [a for a in sheet.annotations_for(view.id) if a.kind == dwg.BALLOON]
first, second = [n for n in notes if not n.attached][:2]
ui.canvas.select([], [first.id])
menu = QtWidgets.QMenu()
ui.context_menu(menu)
names = [a.text() for a in menu.actions()]
check("on the right click", "Attach Balloon" in names
      and "Delete Balloon" in names, names)
sub = next(a.menu() for a in menu.actions() if a.text() == "Attach Balloon")
ui._fill_attach(sub, first)
check("listing the other parts", len(sub.actions()) >= 3)
ui.attach_balloon(first, second.component)
held = ui._balloon_note(first.id)
check("on the one leader", held.attached == [second.component]
      and ui._balloon_note(second.id) is None)
numbers = win.drawing.balloon_numbers(win.drawing.active(), held)
check("with its own number", len(numbers) == 2 and all(numbers), numbers)
ui.canvas.grab()
again = dwg.Annotation.from_dict(held.to_dict())
check("kept in the file", again.attached == held.attached)
win.drawing.undo()
check("one undo", ui._balloon_note(second.id) is not None
      and not ui._balloon_note(first.id).attached)

win.drawing.modified = False
print("%d failure(s)" % len(FAILS))
sys.stdout.flush()
os._exit(1 if FAILS else 0)
