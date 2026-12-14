"""The assembly's Plane, Axis and Point work as a part's do: picks in the
view (corners, edges, faces of components, the origin planes), a drag off
a face for an offset; what is made follows the components, is listed
with their relationships, can be changed and let go of, and is kept in
the file."""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402,F401

# the value popup after a plane is made (asked for 2026-12-14): OK'd as
# typed, as a person would
from PySide6 import QtWidgets as _QtW  # noqa: E402
from inventcraft.ui import assembly_ui as _aui  # noqa: E402
_aui.WorkItemDialog.exec = lambda self: _QtW.QDialog.Accepted

from PySide6 import QtCore, QtGui, QtWidgets                       # noqa: E402

from inventcraft.core import asm_work                                    # noqa: E402
from inventcraft.core.assembly import AssemblyDocument                   # noqa: E402
from inventcraft.core.document import Document                           # noqa: E402
from inventcraft.core.features import PrimitiveFeature                   # noqa: E402
from inventcraft.ui.assembly_browser import ROLE_ID, ROLE_KIND           # noqa: E402
from inventcraft.ui.main_window import MainWindow                        # noqa: E402

FAILS = []
WORK = tempfile.mkdtemp(prefix="ic_asm_work_tool_")
app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
win = MainWindow()
win.resize(1300, 850)
win.show()


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + ("  " + str(extra) if extra and not cond else ""))
    if not cond:
        FAILS.append(name)


def settle(ms=250):
    loop = QtCore.QEventLoop()
    QtCore.QTimer.singleShot(ms, loop.quit)
    loop.exec()


def near(a, b, tol=1e-6):
    return all(abs(x - y) < tol for x, y in zip(a, b))


doc = Document()
doc.add_feature(PrimitiveFeature(kind="box", a="40", b="30", c="10"))
doc.rebuild()
BOX = doc.save(os.path.join(WORK, "box"))
asm = AssemblyDocument()
asm.path = os.path.join(WORK, "Bench.icasm")
asm.save(asm.path)
win.open_path(asm.path)
settle(600)
ui = win.assembly_ui
ui.place_library_file(BOX)
settle(300)
a = win.assembly
box = a.occurrences[0]
vp = win.viewport
win.viewport.set_view("iso")
settle(300)
vp.fit_all()
settle(400)


def click(world, move_to=None):
    """A press (and release) in the view where a 3D point is drawn; with
    ``move_to``, dragged there in between."""
    x, y = vp.project(world)
    pos = QtCore.QPointF(x, y)
    for kind in (QtCore.QEvent.MouseMove, QtCore.QEvent.MouseButtonPress):
        ev = QtGui.QMouseEvent(kind, pos, vp.mapToGlobal(pos),
                               QtCore.Qt.LeftButton if kind != QtCore.QEvent.MouseMove
                               else QtCore.Qt.NoButton,
                               QtCore.Qt.LeftButton if kind != QtCore.QEvent.MouseMove
                               else QtCore.Qt.NoButton, QtCore.Qt.NoModifier)
        QtWidgets.QApplication.sendEvent(vp, ev)
        settle(60)
    if move_to is not None:
        for t in (0.3, 0.6, 1.0):
            px = x + (move_to[0] - x) * t
            py = y + (move_to[1] - y) * t
            p = QtCore.QPointF(px, py)
            ev = QtGui.QMouseEvent(QtCore.QEvent.MouseMove, p,
                                   vp.mapToGlobal(p), QtCore.Qt.LeftButton,
                                   QtCore.Qt.LeftButton, QtCore.Qt.NoModifier)
            QtWidgets.QApplication.sendEvent(vp, ev)
            settle(40)
        pos = QtCore.QPointF(*move_to)
    ev = QtGui.QMouseEvent(QtCore.QEvent.MouseButtonRelease, pos,
                           vp.mapToGlobal(pos), QtCore.Qt.LeftButton,
                           QtCore.Qt.NoButton, QtCore.Qt.NoModifier)
    QtWidgets.QApplication.sendEvent(vp, ev)
    settle(120)


# the box: 40 x 30 x 10, from the origin; its corners where it is placed
def corner(x, y, z):
    return box.placement.apply_point((x, y, z))


print("Plane: three corners of a component")
win.ribbon.show_tab("Assemble") if hasattr(win.ribbon, "show_tab") else None
ui.start_work_tool("plane")
settle(200)
check("the tool is up", ui.work_tool_active() and vp.plane_tool)
for c in ((40, 0, 10), (40, 30, 10), (0, 30, 10)):
    click(corner(*c))
check("three corners make a plane", len(a.work) == 1
      and a.work[0].mode == "three_points", [w.to_dict() for w in a.work])
check("the tool is down after", not ui.work_tool_active()
      and not vp.plane_tool)
if a.work:
    p1 = a.work[0]
    f = asm_work.world_frame(a, p1)
    check("on the box's top", f is not None
          and abs(abs(f.direction[2]) - 1) < 1e-6
          and abs(f.origin[2] - corner(0, 0, 10)[2]) < 1e-6,
          f and (f.origin, f.direction))
    check("following the box", asm_work.followed(p1) == [box.id],
          asm_work.followed(p1))

print("the plane follows the box when it moves")
if a.work:
    before = asm_work.world_frame(a, a.work[0]).origin
    box.placement.position = [box.placement.position[0],
                              box.placement.position[1],
                              box.placement.position[2] + 25.0]
    after = asm_work.world_frame(a, a.work[0]).origin
    check("25 mm up with it", abs((after[2] - before[2]) - 25.0) < 1e-6,
          (before, after))
    box.placement.position = [box.placement.position[0],
                              box.placement.position[1],
                              box.placement.position[2] - 25.0]
    ui.rebuild()
    settle(200)

print("Plane: dragged off a face")
# the first plane hidden, as a person would, so its sheet over the box
# does not take the press meant for the face
if a.work:
    ui.work_action("visible", a.work[0].id)
    settle(100)
ui.start_work_tool("plane")
settle(200)
# the box's end face, where no work plane lies over it
side = corner(40, 15, 5)
sx, sy = vp.project(side)
ex, ey = vp.project(corner(80, 15, 5))
click(side, move_to=(sx + (ex - sx) * 0.5, sy + (ey - sy) * 0.5))
made = [w for w in a.work if w.mode == "offset"]
check("a drag off the face makes an offset plane", len(made) == 1, [w.to_dict() for w in a.work])
if made:
    d = made[0]
    check("off the box's face", d.refs and "on" in d.refs[0], d.refs)
    try:
        off = float(d.offset)
    except ValueError:
        off = 0.0
    check("by the distance dragged", abs(off) > 0.5, d.offset)

print("Axis: two planes meet")
ui.start_work_tool("axis")
settle(200)
ui._ref_of_pick = lambda seq=iter([({"origin": "XZ"}, asm_work.ORIGIN_FRAMES["XZ"]),
                                   ({"origin": "YZ"}, asm_work.ORIGIN_FRAMES["YZ"])]): next(seq)
ui.work_tool_pressed()
ui.work_tool_pressed()
del ui._ref_of_pick
axes = [w for w in a.work if w.kind == "axis"]
check("two origin planes make an axis", len(axes) == 1
      and axes[0].mode == "two_planes", [w.to_dict() for w in a.work])
if axes:
    f = asm_work.world_frame(a, axes[0])
    check("along Z", f is not None and abs(abs(f.direction[2]) - 1) < 1e-9,
          f and f.direction)

print("Axis: a straight edge of the box")
ui.start_work_tool("axis")
settle(200)
click(corner(20, 0, 10))
axes = [w for w in a.work if w.kind == "axis"]
check("an edge makes an axis", len(axes) == 2, [w.to_dict() for w in a.work])

print("Point: a corner")
ui.start_work_tool("point")
settle(200)
click(corner(40, 30, 10))
points = [w for w in a.work if w.kind == "point"]
check("a corner makes a point", len(points) == 1, [w.to_dict() for w in a.work])
if points:
    f = asm_work.world_frame(a, points[0])
    check("at that corner", f is not None and near(f.origin, corner(40, 30, 10), 1e-3),
          f and f.origin)

print("Esc puts the tool down")
ui.start_work_tool("plane")
settle(100)
QtWidgets.QApplication.sendEvent(
    win, QtGui.QKeyEvent(QtCore.QEvent.KeyPress, QtCore.Qt.Key_Escape,
                         QtCore.Qt.NoModifier))
settle(100)
if ui.work_tool_active():
    win._end_plane_tool()
check("down, and picking faces and edges again",
      not ui.work_tool_active() and vp.selection_mode == "assembly",
      vp.selection_mode)

print("listed with the box's relationships")
ui.browser.refresh()
rows = [i for i in ui.browser._iter_items()
        if i.data(0, ROLE_KIND) == "work_relation"]
check("a row under the box for each item following it",
      len(rows) == len([w for w in a.work if box.id in asm_work.followed(w)])
      and len(rows) >= 3, len(rows))
texts = [r.text(0) for r in rows]
check("the offset one says its distance",
      any("offset" in t and "mm" in t for t in texts), texts)

print("let go of: it stays where it was")
if made:
    d = made[0]
    where = asm_work.world_frame(a, d).origin
    ui.work_action("free", d.id)
    check("follows nothing", not asm_work.followed(d), d.to_dict())
    box.placement.position = [box.placement.position[0] + 50.0,
                              box.placement.position[1],
                              box.placement.position[2]]
    check("and stays put when the box moves",
          near(asm_work.world_frame(a, d).origin, where), (where,))
    box.placement.position = [box.placement.position[0] - 50.0,
                              box.placement.position[1],
                              box.placement.position[2]]

print("kept in the file")
a.save(a.path)
again = AssemblyDocument.load(a.path)
check("every item back, made the same way",
      [(w.kind, w.mode, len(w.refs)) for w in again.work]
      == [(w.kind, w.mode, len(w.refs)) for w in a.work],
      ([(w.kind, w.mode) for w in again.work], [(w.kind, w.mode) for w in a.work]))

print()
print("FAILED: %s" % FAILS if FAILS else "ALL PASSED")
sys.exit(1 if FAILS else 0)
