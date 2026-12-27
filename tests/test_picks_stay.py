"""What is picked in an assembly stays picked when it is drawn anew."""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import harness  # noqa: E402,F401

from PySide6 import QtCore, QtWidgets                               # noqa: E402
from PySide6.QtTest import QTest                                    # noqa: E402

app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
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

print()
print("FAILED: %s" % FAILS if FAILS else "ALL PASSED")
sys.stdout.flush()
os._exit(1 if FAILS else 0)
