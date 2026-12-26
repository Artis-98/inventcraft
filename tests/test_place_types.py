"""Place Constraint's tabs: every type is made in the window, from
picks on real parts, and measured where the parts come to rest."""
import math
import os
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                ".."))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import harness  # noqa: E402,F401

import numpy as np                                                  # noqa: E402
from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut, BRepAlgoAPI_Fuse       # noqa: E402
from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox                     # noqa: E402
from OCP.BRepPrimAPI import BRepPrimAPI_MakeCylinder                # noqa: E402
from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt                           # noqa: E402
from PySide6 import QtWidgets                                       # noqa: E402

from inventcraft.core import asmtools, fileio, kernel, positions    # noqa: E402
from inventcraft.core.assembly import AssemblyDocument              # noqa: E402
from inventcraft.core.constraints3d import (                        # noqa: E402
    AXIS, PLANE, frame_from_shape, rotation_vector,
)
from inventcraft.core.document import Document                      # noqa: E402
from inventcraft.core.features import ImportFeature                 # noqa: E402
from inventcraft.ui import icons                                    # noqa: E402
from inventcraft.ui.main_window import MainWindow                   # noqa: E402

failures = []


def check(name, ok, got=None):
    print("  %s  %s%s" % ("ok  " if ok else "FAIL", name,
                          "" if ok or got is None else "  (%s)" % (got,)))
    if not ok:
        failures.append(name)


app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
win = MainWindow()
win.resize(1200, 800)
win.show()


def pump(n=6):
    for _ in range(n):
        app.processEvents()


folder = tempfile.mkdtemp()


def box(x, y, z, a, b, c):
    return BRepPrimAPI_MakeBox(gp_Pnt(x, y, z), a, b, c).Shape()


def rod(x, y, z, r, h):
    return BRepPrimAPI_MakeCylinder(
        gp_Ax2(gp_Pnt(x, y, z), gp_Dir(0, 0, 1)), r, h).Shape()


def part(name, shape):
    step = os.path.join(folder, name + ".step")
    fileio.write_step(shape, step)
    d = Document()
    d.add_feature(ImportFeature(path=step))
    d.rebuild()
    path = os.path.join(folder, name + ".icpart")
    d.save(path)
    return path


cut = lambda a, b: BRepAlgoAPI_Cut(a, b).Shape()      # noqa: E731
fuse = lambda a, b: BRepAlgoAPI_Fuse(a, b).Shape()    # noqa: E731
base = part("Base", box(0, 0, 0, 100, 60, 10))
block = part("Block", box(0, 0, 0, 30, 20, 8))
pin = part("Pin", rod(0, 0, 0, 5, 40))
# a channel 20 wide, from y = 10 to 30
channel = part("Channel", cut(box(0, 0, 0, 60, 40, 20),
                              box(-1, 10, 5, 62, 20, 20)))
# a slot 12 wide, its two round ends 40 apart at x = 20 and 60
slotted = part("Slotted", cut(box(0, 0, 0, 80, 40, 6), fuse(
    box(20, 14, -1, 40, 12, 8), fuse(rod(20, 20, -1, 6, 8),
                                     rod(60, 20, -1, 6, 8)))))

ui = win.assembly_ui


def stage(*paths, at=()):
    """A new assembly of these, set down where asked."""
    win.new_assembly(prompt=False)
    doc = win.assembly
    doc.path = os.path.join(folder, "A.icasm")
    out = []
    for i, path in enumerate(paths):
        o = doc.place(path)
        place, turn = at[i] if i < len(at) else ((i * 150, 0, 0), None)
        o.placement.position = list(place)
        if turn is not None:
            axis, degrees = turn
            o.placement.rotation = [v * math.radians(degrees) for v in axis]
        out.append(o)
    ui.rebuild()
    pump()
    return [doc] + out


def flat(o, x, y, z):
    """The flat face of a part that looks this way, farthest out."""
    best = None
    for f in kernel.faces(o.shape):
        frame = frame_from_shape(f)
        if frame and frame.kind == PLANE and np.dot(
                frame.direction, (x, y, z)) > 0.99:
            out = float(np.dot(frame.origin, (x, y, z)))
            if best is None or out > best[0]:
                best = (out, f)
    return win.assembly.attach(o, "face", best[1])


def inner(o, x, y, z):
    """The same, nearest in."""
    found = [(float(np.dot(frame_from_shape(f).origin, (x, y, z))), i, f)
             for i, f in enumerate(kernel.faces(o.shape))
             if frame_from_shape(f) and frame_from_shape(f).kind == PLANE
             and np.dot(frame_from_shape(f).direction, (x, y, z)) > 0.99]
    return win.assembly.attach(o, "face", min(found)[2])


def round_(o, at=None):
    for f in kernel.faces(o.shape):
        frame = frame_from_shape(f)
        if frame and frame.kind == AXIS and (
                at is None or math.dist(frame.origin[:2], at) < 1e-6):
            return win.assembly.attach(o, "face", f)


def window(style, *picks):
    ui.constrain()
    pump()
    d = ui.dialog
    if style:
        d.kind.buttons[style].click()
    for p in picks:
        d._take(d._armed, p.occurrence, p)
    pump()
    return d


def at(o, *p):
    return np.array(o.placement.apply_point(p))


def way(o, *v):
    return np.array(o.placement.apply_direction(v))


def near(a, b, tol=1e-3):
    return bool(np.allclose(a, b, atol=tol))


def deg(u, v):
    return math.degrees(math.acos(float(np.clip(np.dot(u, v), -1, 1))))


print("the window")
doc, b, k = stage(base, block)
d = window(None)
check("three tabs, Inventor's own first", [d.tabs.tabText(i) for i in range(d.tabs.count())]
      == list(positions.TABS) == ["Assembly", "Motion", "Advanced"])
offered = [[k for k, x in d.kind.buttons.items() if not x.isHidden()
            and positions.STYLES[k].tab == tab] for tab in positions.TABS]
check("Inventor's five come first", offered[0] == [
    "coincident", "angle", "tangent", "insert", "symmetric"], offered[0])
check("and what another type says as well is not offered",
      not set(positions.SPARE) & set(sum(offered, []))
      and [len(x) for x in offered] == [5, 2, 4], offered)
check("Motion has Inventor's two, by its names",
      [positions.STYLES[k].label for k in offered[1]]
      == ["Rotation", "Rotation-Translation"], offered[1])
check("every type has its name beside its sign",
      all(x.text().strip() for x in d.kind.buttons.values())
      and len(d.kind.buttons) == len(positions.STYLES))
images = [icons.pixmap(s.icon, 24).toImage()
          for s in positions.STYLES.values()]
check("and no two share a sign",
      all(a != c for i, a in enumerate(images) for c in images[:i]))
check("nothing to add before the picks", not d.ok_button.isEnabled())
top, under = flat(b, 0, 0, 1), flat(k, 0, 0, -1)
d._take(d._armed, b.id, top)
d._take(d._armed, k.id, under)
pump()
check("two flat faces: a Mate, and it is there already",
      d.style == "coincident" and near(at(k, 0, 0, 0)[2], 10), d.style)
check("  with an Offset and a Solution", d.offset.isVisible()
      and d.way_said.text() == "Mate")
d.offset.set_text("6")
pump()
check("  the offset holds the two apart", near(at(k, 0, 0, 0)[2], 16),
      at(k, 0, 0, 0))
check("  and the tree says so", positions.summary(d.constraint)
      == "Mate  6 mm", positions.summary(d.constraint))
d.solution.set_value("flush")
d._solution_changed("flush")
pump()
check("  turned over it is Flush", d.way_said.text() == "Flush"
      and d.constraint.kind == "flush"
      and near(way(k, 0, 0, -1), (0, 0, 1)), way(k, 0, 0, -1))
check("what cannot be made of them is greyed",
      not d.kind.buttons["concentric"].isEnabled()
      and d.kind.buttons["distance"].isEnabled())
d.cancel()
pump()
doc = win.assembly
check("Cancel leaves nothing", not doc.constraints and near(
    doc.occurrences[1].placement.position, (150, 0, 0)))

print("Standard")
doc, b, k = stage(base, block, at=[((0, 0, 0), None), ((0, 0, 25), None)])
d = window("distance", flat(b, 0, 0, 1), flat(k, 0, 0, -1))
check("a distance starts from what it is", d.offset.text() == "15"
      and near(at(k, 0, 0, 0)[2], 25), d.offset.text())
d.offset.set_text("40")
pump()
check("  and goes where it is told", near(at(k, 0, 0, 0)[2], 50),
      at(k, 0, 0, 0))
d.other_side.click()
pump()
check("  or as far the other way", near(at(k, 0, 0, 0)[2], -30),
      at(k, 0, 0, 0))
d.commit()
pump()
c = doc.constraints[-1]
check("it is a mate to the file and a Distance to a person",
      (c.kind, c.style, c.name) == ("mate", "distance", "Distance:1"),
      (c.kind, c.style, c.name))
again = AssemblyDocument.from_dict(doc.to_dict()) \
    if hasattr(AssemblyDocument, "from_dict") else None
ui.edit_constraint(c.id)
pump()
check("opened again it is still a Distance",
      ui.dialog.kind.value() == "distance"
      and not ui.dialog.kind.buttons["distance"].isHidden()
      and ui.dialog.offset.text() == "-40", ui.dialog.offset.text())
ui.dialog.cancel()
pump()

doc, b, p = stage(base, pin)
d = window(None, flat(b, 0, 0, 1), round_(p))
check("a flat and a round face: Tangent", d.style == "tangent"
      and near(abs(at(p, 0, 0, 0)[2] - 10), 5), at(p, 0, 0, 0))
d.kind.buttons["perpendicular"].click()
pump()
check("Perpendicular stands the pin up", near(abs(way(p, 0, 0, 1)[2]), 1))
d.cancel()
pump()
doc, one, two = stage(pin, pin)
d = window(None, round_(one), round_(two))
check("two round faces: a Mate too, on one axis", d.style == "coincident"
      and near(at(two, 0, 0, 0)[:2], (0, 0)), (d.style, at(two, 0, 0, 0)))
check("  which has no offset to give", not d.offset.isVisible())
d.cancel()
pump()

doc, b, k = stage(base, block, at=[((0, 0, 0), None),
                                   ((40, 7, 31), ((0, .6, .8), 33))])
before = k.placement.copy()
d = window("lock", flat(b, 0, 0, 1), flat(k, 0, 0, -1))
check("Lock moves nothing", near(k.placement.position, before.position)
      and near(k.placement.matrix(), before.matrix())
      and not d.constraint.error, d.constraint.error)
d.commit()
pump()
check("  and leaves nothing free", doc.resolve().dof == 0,
      doc.resolve().dof)

print("Angle: from what it is, to either side, the whole way round")
doc, b, k = stage(base, block, at=[((0, 0, 0), None),
                                   ((40, 7, 31), ((0, 1, 0), 25))])
d = window("angle", flat(b, 0, 0, 1), flat(k, 0, 0, 1))
check("it starts at the 25 it is", d.offset.text() == "25"
      and near(k.placement.position, (40, 7, 31)), d.offset.text())
d.offset.set_text("70")
pump()
x = way(k, 1, 0, 0)
check("told 70 it opens to 70 the same way round",
      near(deg((1, 0, 0), x), 70, .01) and x[2] < 0, x)
d.other_side.click()
pump()
x = way(k, 1, 0, 0)
check("the other way is the same angle on the other side",
      near(deg((1, 0, 0), x), 70, .01) and x[2] > 0, x)
d.offset.set_text("200")
pump()
check("200 is not 160", near(way(k, 1, 0, 0),
                             (math.cos(math.radians(200)), 0,
                              math.sin(math.radians(200)))),
      way(k, 1, 0, 0))
d.cancel()
pump()
doc, b, k = stage(base, block)
d = window("angle", flat(b, 0, 0, 1), flat(k, 0, 0, 1))
check("flat on each other it is 0", d.offset.text() == "0")
d.offset.set_text("30")
pump()
check("  and opens all the same", near(
    deg((0, 0, 1), way(k, 0, 0, 1)), 30, .01) and not d.constraint.error,
    d.constraint.error)
d.cancel()
pump()

print("Inventor's three angles")


def turned(k):
    """How far the block is turned round Y, as measured in Inventor."""
    x = way(k, 1, 0, 0)
    return math.degrees(math.atan2(-x[2], x[0]))


def solve(d, key):
    d.turning.set_value(key)
    d.turning.changed.emit(key)
    pump()


def told(d, k, value):
    d.offset.set_text(value)
    pump()
    return turned(k)


def leaning(by, key="directed"):
    doc, b, k = stage(base, block, at=[((0, 0, 0), None),
                                       ((40, 7, 31), ((0, 1, 0), by))])
    d = window("angle", flat(b, 0, 0, 1), flat(k, 0, 0, 1))
    if key != "directed":
        solve(d, key)
    return doc, b, k, d


doc, b, k, d = leaning(25)
check("Directed is the one chosen", d._turns() == "directed"
      and d.turning.isVisible() and not d.axis.isVisible()
      and d.offset.text() == "25")
check("  -70 is the other side of 70", near(told(d, k, "70"), 70, .01)
      and near(told(d, k, "-70"), -70, .01), turned(k))
check("  and 200 is not 160", near(told(d, k, "200"), -160, .01), turned(k))
d.commit()
pump()
c = doc.constraints[-1]
check("  the file says which it is", c.solution == "directed" and
      type(c).from_dict(c.to_dict()).solution == "directed")
doc, b, k, d = leaning(25, "undirected")
check("Undirected starts from what it is too", d.offset.text() == "25"
      and near(turned(k), 25, .01) and not d.other_side.isVisible())
check("  and -70 is 70", near(told(d, k, "70"), 70, .01)
      and near(told(d, k, "-70"), 70, .01), turned(k))
d.commit()
pump()
ui.edit_constraint(doc.constraints[-1].id)
pump()
d = ui.dialog
check("  opened again it is still Undirected", d._turns() == "undirected"
      and not doc.constraints[-1].about)
solve(d, "directed")
check("  changed to Directed it starts from where it is",
      d.offset.text() == "70" and near(turned(k), 70, .01),
      (d.offset.text(), turned(k)))
d.cancel()
pump()
c = doc.constraints[-1]
check("  and Cancel leaves it as it was", c.solution == "undirected"
      and not c.about and c.offset == "-70", (c.solution, c.offset))
for start in (25, -25):
    doc, b, k, d = leaning(start, "vector")
    check("Reference Vector from %d waits for a third pick" % start,
          d._armed is d.axis and d.axis.isVisible()
          and not d.ok_button.isEnabled() and not doc.constraints)
    d._take(d.axis, b.id, flat(b, 0, 1, 0))
    pump()
    check("  then starts from what it is", near(float(d.offset.text()), start)
          and near(turned(k), start, .01) and d.ok_button.isEnabled(),
          (d.offset.text(), turned(k)))
    check("  and 70 is the same place from either",
          near(told(d, k, "70"), 70, .01), turned(k))
    d.other_side.click()
    pump()
    check("  as -70 is", near(turned(k), -70, .01), turned(k))
    d.commit()
    pump()
    check("  and it is kept", doc.constraints[-1].solution == "vector"
          and near(doc.constraints[-1].about, (0, 1, 0)),
          doc.constraints[-1].about)
doc, b, k = stage(base, block)
d = window("angle", flat(b, 0, 0, 1), flat(k, 0, 0, 1))
d.commit()
pump()
ui.edit_constraint(doc.constraints[-1].id)
pump()
check("a Directed one at 0, with no axis yet, is Directed when opened again",
      ui.dialog._turns() == "directed")
ui.dialog.cancel()
pump()
c = doc.constraints[-1]
c.solution, c.style, c.about = "", "", [0.0, 1.0, 0.0]
ui.edit_constraint(c.id)
pump()
check("one from an older file goes by its axis: picked by hand",
      ui.dialog._turns() == "vector")
ui.dialog.cancel()
pump()

print("Advanced")
doc, ch, k = stage(channel, block)
d = window("width", inner(ch, 0, 1, 0), inner(ch, 0, -1, 0),
           flat(k, 0, 1, 0), flat(k, 0, -1, 0))
mid = at(k, 15, 10, 4)
check("Width: the tab is in the middle of the gap", near(mid[1], 20),
      (mid, d.constraint.error, d.status.text()))
check("  and square to it", near(abs(way(k, 0, 1, 0)[1]), 1))
d.commit()
pump()
copy_ = type(doc.constraints[-1]).from_dict(doc.constraints[-1].to_dict())
check("  and it is kept in the file", copy_.style == "width"
      and len(copy_.a.faces) == 2 and len(copy_.b.faces) == 2)
ui.edit_constraint(doc.constraints[-1].id)
pump()
check("  and read back with its four faces", ui.dialog.complete
      and len([1 for v in ui.dialog.raw.values() if v]) == 4)
ui.dialog.cancel()
pump()
doc, ch, p = stage(channel, pin)
d = window("width", inner(ch, 0, 1, 0), inner(ch, 0, -1, 0), round_(p))
check("a pin is a tab too, by itself", near(at(p, 0, 0, 0)[1], 20),
      at(p, 0, 0, 0))
d.cancel()
pump()

doc, b, k = stage(base, block)
d = window("profile", flat(b, 0, 0, 1), flat(k, 0, 0, -1))
check("Profile Center: centre on centre", near(at(k, 15, 10, 0),
                                               (50, 30, 10)),
      at(k, 15, 10, 0))
check("  with the edges lined up", near(abs(way(k, 1, 0, 0)[0]), 1))
d.offset.set_text("3")
pump()
check("  and a distance between", near(at(k, 15, 10, 0)[2], 13))
d.commit()
pump()
check("  nothing left free", doc.resolve().dof == 0)

holed = part("Holed", cut(box(0, 0, 0, 30, 20, 8), rod(24, 10, -1, 3, 10)))
doc, b, k = stage(base, holed)
d = window("profile", flat(b, 0, 0, 1), flat(k, 0, 0, -1))
check("  a hole to one side does not pull it over",
      near(at(k, 15, 10, 0), (50, 30, 10)), at(k, 15, 10, 0))
d.cancel()
pump()

doc, b, one, two = stage(base, block, block, at=[
    ((0, 0, 0), None), ((5, 0, 30), None), ((90, 0, 30), None)])
d = window("symmetric", win.assembly.attach(b, "face", [
    f for f in kernel.faces(b.shape)
    if near(frame_from_shape(f).direction, (-1, 0, 0))][0]),
    flat(one, -1, 0, 0), flat(two, 1, 0, 0))
check("Symmetric: the same distance either side", not d.constraint.error
      and near(at(one, 0, 0, 0)[0], -at(two, 30, 0, 0)[0]),
      (at(one, 0, 0, 0), at(two, 30, 0, 0), d.status.text()))
d.cancel()
pump()
doc, b, one, two = stage(base, block, block)
d = window("symmetric", flat(one, 1, 0, 0), flat(b, 1, 0, 0),
           flat(two, 1, 0, 0))
check("  about something that can move it says why not",
      not d.ok_button.isEnabled() and "grounded" in d.status.text(),
      d.status.text())
d.cancel()
pump()

doc, b, k = stage(base, block, at=[((0, 0, 0), None), ((0, 0, 25), None)])
d = window("limit_distance", flat(b, 0, 0, 1), flat(k, 0, 0, -1))
d.limits["low"][1].set_text("5")
d.limits["high"][1].set_text("20")
d.commit()
pump()
check("Limit Distance leaves it where it is, between the two",
      near(at(k, 0, 0, 0)[2], 25), at(k, 0, 0, 0))
doc.begin_drag(k.id) if hasattr(doc, "begin_drag") else None
doc.drag_to(k.id, k.placement.translated((0, 0, 3)))
check("  it can be pulled inside them", near(at(k, 0, 0, 0)[2], 28),
      at(k, 0, 0, 0))
doc.drag_to(k.id, k.placement.translated((0, 0, 60)))
check("  and stops at the most", near(at(k, 0, 0, 0)[2], 30, .01),
      at(k, 0, 0, 0))
doc.drag_to(k.id, k.placement.translated((0, 0, -60)))
check("  and at the least", near(at(k, 0, 0, 0)[2], 15, .1),
      at(k, 0, 0, 0))
doc.end_drag()

doc, b, k = stage(base, block, at=[((0, 0, 0), None), ((0, 0, 25), None)])
d = window("coincident", flat(b, 0, 0, 1), flat(k, 0, 0, -1))
for key, value in (("low", "5"), ("high", "20")):
    d.limits[key][0].setChecked(True)
    d.limits[key][1].set_text(value)
pump()
check("a Mate with limits is held at no offset", not d.offset.isEnabled()
      and d.constraint.loose)
d.commit()
pump()
c = doc.constraints[-1]
check("  the tree says between which", positions.summary(c)
      == "Mate  between 5 and 20", positions.summary(c))
doc.begin_drag(k.id)
doc.drag_to(k.id, k.placement.translated((0, 0, 60)))
check("  it is pulled as far as the most", near(at(k, 0, 0, 0)[2], 30, .01),
      at(k, 0, 0, 0))
doc.drag_to(k.id, k.placement.translated((0, 0, -60)))
check("  and pushed to the least", near(at(k, 0, 0, 0)[2], 15, .1),
      at(k, 0, 0, 0))
doc.end_drag()
ui.edit_constraint(c.id)
pump()
d = ui.dialog
check("  opened again it has them", d.limits["high"][0].isChecked()
      and d.limits["low"][1].text() == "5" and not d.offset.isEnabled())
for on, _value in d.limits.values():
    on.setChecked(False)
pump()
check("  without them its offset holds again", d.offset.isEnabled()
      and not d.constraint.loose and not d.constraint.high)
d.cancel()
pump()

doc, b, k = stage(base, block, at=[((0, 0, 0), None),
                                   ((40, 7, 31), ((0, 1, 0), 60))])
d = window("angle", flat(b, 0, 0, 1), flat(k, 0, 0, 1))
d.limits["high"][0].setChecked(True)
pump()
check("a limit starts from where it is", d.limits["high"][1].text() == "60"
      and near(k.placement.position, (40, 7, 31)), d.limits["high"][1].text())
d.limits["high"][1].set_text("40")
pump()
check("an Angle's limit brings it back inside", near(
    deg((0, 0, 1), way(k, 0, 0, 1)), 40, .01), deg((0, 0, 1),
                                                   way(k, 0, 0, 1)))
d.cancel()
pump()

doc, b, k = stage(base, block, at=[((0, 0, 0), None),
                                   ((40, 7, 31), ((0, 1, 0), 60))])
d = window("limit_angle", flat(b, 0, 0, 1), flat(k, 0, 0, 1))
d.limits["high"][1].set_text("40")
d.limits["low"][1].set_text("10")
pump()
check("Limit Angle brings it back inside", near(
    deg((0, 0, 1), way(k, 0, 0, 1)), 40, .01), deg((0, 0, 1),
                                                   way(k, 0, 0, 1)))
d.cancel()
pump()

print("Mechanical")
doc, s, p = stage(slotted, pin)
d = window("slot", round_(s, (20, 20)), round_(p))
c = d.constraint
here = at(p, 0, 0, 0)
check("Slot: the pin is on its line, between its ends", not c.error
      and near(here[1], 20) and 20 - 1e-3 <= here[0] <= 60 + 1e-3,
      (here, d.status.text()))
d.centred.setChecked(True)
pump()
check("  or held in its middle", near(at(p, 0, 0, 0)[:2], (40, 20)),
      at(p, 0, 0, 0))
d.cancel()
pump()
doc, s, p = stage(slotted, pin)
d = window("slot", inner(s, 0, 1, 0), round_(p))
check("  a flat side will do as well", d.constraint.a.faces is not None
      and near(at(p, 0, 0, 0)[1], 20), d.status.text())
d.cancel()
pump()
doc, s, p = stage(slotted, pin)
d = window("slot", round_(p), inner(s, 0, 1, 0))
check("  so will the pin first and then the slot",
      d.constraint.a.faces is not None
      and near(at(p, 0, 0, 0)[1], 20), d.status.text())
d.cancel()
pump()
doc, s, p = stage(slotted, pin)
long = next(e for e in kernel.edges(s.shape) for f in (frame_from_shape(e),)
            if f and f.kind == AXIS and not f.radius
            and abs(f.origin[1] - 14) < 1e-6 and abs(f.direction[0]) > .99)
d = window("slot", win.assembly.attach(s, "edge", long), round_(p))
check("  or a long edge of it", d.constraint.a.faces is not None
      and near(at(p, 0, 0, 0)[1], 20), d.status.text())
d.cancel()
pump()
doc, b, p = stage(base, pin)
d = window("slot", flat(b, 0, 0, 1), round_(p))
check("  and something that is no slot is refused",
      not d.ok_button.isEnabled(), d.status.text())
d.cancel()
pump()

doc, b, one, two = stage(base, pin, pin, at=[
    ((0, 0, 0), None), ((20, 30, 40), None), ((60, 30, 40), None)])
d = window("gear", round_(one), round_(two))
check("Gear says what is missing before it can be made",
      not d.ok_button.isEnabled() and "Mate" in d.status.text(),
      d.status.text())
d.cancel()
pump()
doc = win.assembly
b, one, two = doc.occurrences
for o, x in ((one, 20), (two, 60)):
    lower = flat(o, 0, 0, -1)
    d = window("hinge", flat(b, 0, 0, 1), lower)
    check("Hinge turns and does nothing else", doc.resolve().dof == (
        7 if o is one else 2), doc.resolve().dof)
    d.commit()
    pump()
d = window("gear", round_(one), round_(two))
check("  with a hinge each, it takes hold of them", d.ok_button.isEnabled()
      and d.offset.text() == "-1", (d.offset.text(), d.status.text()))
d.offset.set_text("-2")
d.commit()
pump()
check("  and is kept", len(doc.motions) == 1 and doc.motions[0].kind
      == "gear", doc.motions)
turned = way(two, 1, 0, 0).copy()
doc.constraints[0].offset = "%g" % (float(doc.constraints[0].offset) + 30)
doc.resolve()
check("  the driver turned 30, the driven goes 60 the other way",
      near(deg(turned, way(two, 1, 0, 0)), 60, .01),
      deg(turned, way(two, 1, 0, 0)))

doc, b, one, two = stage(base, block, block, at=[
    ((0, 0, 0), None), ((0, 0, 20), None), ((60, 0, 30), None)])
for o in (one, two):
    d = window("distance", flat(b, 0, 0, 1), flat(o, 0, 0, -1))
    d.commit()
    pump()
d = window("linear", flat(one, 1, 0, 0), flat(two, 1, 0, 0))
check("Linear Coupler takes hold of two distances", d.ok_button.isEnabled(),
      d.status.text())
d.offset.set_text("2")
d.commit()
pump()
check("  nothing jumps", near(at(two, 0, 0, 0)[2], 30), at(two, 0, 0, 0))
doc.constraints[0].offset = "15"
doc.resolve()
check("  and one slide makes the other", near(at(two, 0, 0, 0)[2], 40),
      at(two, 0, 0, 0))

doc, b, one, two = stage(base, pin, pin, at=[
    ((0, 0, 0), None), ((0, 0, 50), None),
    ((0, 0, 100), ((0, 1, 0), 30))])
d = window("universal", round_(one), round_(two))
check("Universal Joint moves nothing when it is made", near(
    two.placement.position, (0, 0, 100)) and not d.constraint.error
    and doc.resolve().dof == 11, (d.constraint.error, doc.resolve().dof))
d.commit()
pump()

path = os.path.join(folder, "Saved.icasm")
doc.save(path)
read = AssemblyDocument.load(path)
check("a file with one of them opens again", read.constraints[-1].kind
      == "universal" and read.constraints[-1].across)

print("%d failure(s)" % len(failures))
sys.stdout.flush()
os._exit(1 if failures else 0)
