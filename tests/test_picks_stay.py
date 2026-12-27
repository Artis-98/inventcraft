"""What is picked in an assembly stays picked when it is drawn anew."""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import harness  # noqa: E402,F401

from PySide6 import QtCore, QtWidgets                               # noqa: E402
from PySide6.QtTest import QTest                                    # noqa: E402

app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
from OCP.StdSelect import StdSelect_BRepOwner                       # noqa: E402
from OCP.TopAbs import TopAbs_EDGE, TopAbs_FACE                     # noqa: E402

from inventcraft.core import kernel                                 # noqa: E402
from inventcraft.core.document import Document                      # noqa: E402
from inventcraft.core.features import PrimitiveFeature              # noqa: E402
from inventcraft.ui.main_window import MainWindow                   # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if extra != "" and not cond else ""),
          flush=True)
    if not cond:
        FAILS.append(name)


folder = tempfile.mkdtemp(prefix="ic_picks_")
part = Document()
part.add_feature(PrimitiveFeature(kind="box", a="20", b="20", c="20"))
part.rebuild()
path = part.save(os.path.join(folder, "Plate.icpart"))
win = MainWindow()
win.resize(1300, 850)
win.show()
win.new_assembly(prompt=False)
for _ in range(2):
    win.assembly_ui.place_library_file(path)
ui, vp = win.assembly_ui, win.viewport
one, two = win.assembly.occurrences
for o, x in ((one, 0.0), (two, 60.0)):
    o.grounded = False
    o.placement.position = (x, 0.0, 0.0)
ui.rebuild()
vp.fit_all()
QTest.qWait(400)


def spot(oid):
    """The middle of where a component is on the screen."""
    seen = [(x, y) for x in range(0, vp.width(), 12)
            for y in range(0, vp.height(), 12)
            if vp.component_under(x, y) == oid]
    assert seen, "component %d is not in sight" % oid
    return QtCore.QPoint(sum(p[0] for p in seen) // len(seen),
                         sum(p[1] for p in seen) // len(seen))


L, NONE = QtCore.Qt.LeftButton, QtCore.Qt.NoModifier


def picked():
    return [(o, s.ShapeType()) for o, s in vp.selected_component_shapes()]


print("what is picked stays, drawn anew")
at = spot(one.id) + QtCore.QPoint(25, 0)
QTest.mouseClick(vp, L, NONE, at)
QTest.qWait(150)
before = picked()
check("a click picks a face or an edge of it",
      [o for o, _k in before] == [one.id], before)
ui.rebuild()
check("the same is picked after a redraw", picked() == before, picked())
ui.rebuild()
check("and after another", picked() == before, picked())
vp.select_components([one.id, two.id])
check("components are picked by number",
      sorted(vp.selected_components()) == [one.id, two.id],
      vp.selected_components())
ui.rebuild()
check("and stay so", sorted(vp.selected_components()) == [one.id, two.id],
      vp.selected_components())
one.visible = False
ui.rebuild()
check("one hidden is let go", vp.selected_components() == [two.id],
      vp.selected_components())
one.visible = True
vp.clear_selection()
ui.rebuild()
check("nothing picked, nothing comes back", vp.selected_components() == [])

print("only the very same face or edge")


def pick(oid, kind, *which):
    """Pick these faces or edges of one component, by number."""
    vp.clear_selection()
    ais = vp._component_ais[oid]
    pieces = kernel.faces if kind == TopAbs_FACE else kernel.edges
    for n in which:
        vp.context.AddOrRemoveSelected(StdSelect_BRepOwner(
            pieces(ais.Shape())[n], ais, 0), False)


def middles():
    return sorted(tuple(round(v, 1) for v in kernel.bounding_box(s))
                  for _o, s in vp.selected_component_shapes())


def become(**new):
    """The part is another one now, saved by somebody else."""
    other = Document()
    other.add_feature(PrimitiveFeature(**new))
    other.rebuild()
    other.save(path)
    win.assembly.library.forget(path)
    ui.rebuild()


pick(one.id, TopAbs_FACE, 2, 4)
at = middles()
ui.rebuild()
check("two faces come back where they were", middles() == at, middles())
one.placement.position = (0.0, 40.0, 0.0)
ui.rebuild()
check("and go with a component that is moved",
      len(middles()) == 2 and middles() != at, middles())
pick(one.id, TopAbs_EDGE, *range(12))
pick_more = vp._component_ais[one.id]
for face in kernel.faces(pick_more.Shape())[:3]:
    vp.context.AddOrRemoveSelected(StdSelect_BRepOwner(face, pick_more, 0),
                                   False)
ui.rebuild()
check("many of them stay what they are, not the whole component",
      len(picked()) == 15 and {k for _o, k in picked()}
      == {TopAbs_EDGE, TopAbs_FACE}, picked())
for kind, name in ((TopAbs_FACE, "face"), (TopAbs_EDGE, "edge")):
    become(kind="box", a="20", b="20", c="20")
    pick(one.id, kind, 0)
    become(kind="box", a="35", b="12", c="9")
    check("a part changed has no %s picked that nobody picked" % name,
          picked() == [], picked())
pick(one.id, TopAbs_FACE, 5)
become(kind="cylinder", a="10", b="30")
check("nor is it picked whole", picked() == [], picked())

print("one assembly's picks are not another's")
first = win.session.active
win.assembly.save(os.path.join(folder, "First.icasm"))
win.new_assembly(prompt=False)
win.assembly_ui.place_library_file(path)
QTest.qWait(150)
second = win.session.active
other = win.assembly.occurrences[0].id
check("both number theirs alike", other == one.id, (other, one.id))
vp.select_components([other])
win.activate(first)
QTest.qWait(150)
check("back in the first, nothing is picked", picked() == [], picked())
vp.select_components([one.id])
win.activate(second)
QTest.qWait(150)
check("nor in the second", picked() == [], picked())
vp.select_components([other])
second.document.modified = False
win.close_entry(second)
QTest.qWait(150)
check("nor when it is closed", win.session.active is first
      and picked() == [], picked())

print()
print("FAILED: %s" % FAILS if FAILS else "ALL PASSED")
sys.stdout.flush()
os._exit(1 if FAILS else 0)
