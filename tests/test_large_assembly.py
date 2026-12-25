"""The short cuts a large assembly takes: each is only worth having while it
gives the same answer as the long way round."""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
WORK = tempfile.mkdtemp(prefix="ic_large_")
os.environ["INVENTCRAFT_CONFIG_DIR"] = os.path.join(WORK, "cfg")
import harness  # noqa: E402,F401

from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox  # noqa: E402
from OCP.gp import gp_Trsf, gp_Vec  # noqa: E402
from OCP.TopLoc import TopLoc_Location  # noqa: E402
from PySide6 import QtCore, QtWidgets  # noqa: E402

from inventcraft.bridge.host import InProcessHost  # noqa: E402
from inventcraft.core import constraints3d as c3, fileformat  # noqa: E402
from inventcraft.core import kernel  # noqa: E402
from inventcraft.ui.assembly_browser import ROLE_ID, ROLE_KIND  # noqa: E402
from inventcraft.ui.main_window import MainWindow  # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if str(extra) and not cond else ""),
          flush=True)
    if not cond:
        FAILS.append(name)


print("files looked at once")
part = os.path.join(WORK, "Block.icpart")
h = InProcessHost()
d = h.call("new_document", {})["doc"]
h.call("build", {"doc": d, "ops": [
    {"op": "sketch", "id": "s", "plane": "XY",
     "entities": [{"rect": {"center": [0, 0], "size": [20, 20]}}]},
    {"op": "extrude", "name": "B", "sketch": "$s", "distance": 10}]})
h.call("save_document", {"doc": d, "path": part})
ref = fileformat.ComponentRef(path="Late.icpart", name="Late.icpart")
late = os.path.join(WORK, "Late.icpart")
with fileformat.one_look():
    check("not there yet", ref.resolve(WORK) is None)
    open(late, "wb").close()
    check("within one look the answer stays", ref.resolve(WORK) is None)
check("and the next look sees it", ref.resolve(WORK) == late)
os.remove(late)
check("without one, every time", ref.resolve(WORK) is None)

print("copies of a body checked once")
box = BRepPrimAPI_MakeBox(10.0, 10.0, 10.0).Shape()


def at(shape, x):
    t = gp_Trsf()
    t.SetTranslation(gp_Vec(x, 0, 0))
    return shape.Moved(TopLoc_Location(t))


many = kernel.compound([at(box, 20.0 * i) for i in range(30)])
check("thirty copies are one body", len(kernel._bodies_once(many)) == 1)
check("and sound", kernel.sound(many))
bad = kernel.compound(kernel.faces(box)[:1])
from OCP.BRep import BRep_Builder  # noqa: E402
from OCP.TopoDS import TopoDS_Shell, TopoDS_Solid  # noqa: E402
b, shell, broken = BRep_Builder(), TopoDS_Shell(), TopoDS_Solid()
b.MakeShell(shell)
for f in kernel.faces(box)[:5]:
    b.Add(shell, f)
b.MakeSolid(broken)
b.Add(broken, shell)
check("a box with a side missing is not", not kernel.sound(broken))
check("nor is an assembly with it among good ones", not kernel.sound(
    kernel.compound([at(box, 0), at(box, 50), at(broken, 100)])))

print("the window")
a = h.call("new_document", {"type": "assembly"})["doc"]
for i in range(6):
    h.call("place_component", {"doc": a, "file": part, "grounded": i == 0,
                               "transform": {"position": [40 * i, 0, 0]}})
asm = os.path.join(WORK, "Six.icasm")
h.call("save_document", {"doc": a, "path": asm})
app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
win = MainWindow()
win.show()


def settle(ms=300):
    t = QtCore.QElapsedTimer()
    t.start()
    while t.elapsed() < ms:
        QtWidgets.QApplication.processEvents(QtCore.QEventLoop.AllEvents, 20)


win.open_path(asm)
settle(1200)
doc, ui = win.assembly, win.assembly_ui
tree = ui.browser


def rows():
    return {i.data(0, ROLE_ID): i for i in tree._all_items()
            if i.data(0, ROLE_KIND) == "occurrence"}


check("six are listed", len(rows()) == 6, len(rows()))
made = []
real = tree._refresh
tree._refresh = lambda: (made.append(1), real())[1]
third = doc.occurrences[2]
third.placement = c3.Placement([80.0, 77.0, 0.0])
ui.resolve()
check("a move leaves the browser as it is", not made, made)
check("but says where the part is now",
      "77" in rows()[third.id].toolTip(0), rows()[third.id].toolTip(0))
third.name = "Renamed"
ui.resolve()
check("a new name makes it again", len(made) == 1
      and rows()[third.id].text(0) == "Renamed", made)
third.grounded = True
ui.resolve()
check("so does grounding", len(made) == 2
      and "never moves" in rows()[third.id].toolTip(0), made)

gone = doc.occurrences[1].id
last = doc.occurrences[-1]
check("the last is found", doc.occurrence(last.id) is last)
doc.remove_occurrence(gone)
check("found after one before it went", doc.occurrence(last.id) is last)
check("the one that went is not", doc.occurrence(gone) is None)
ui.rebuild()
settle()
check("five drawn, five listed", len(win.viewport._component_ais) == 5
      and len(rows()) == 5)

print("FAILED: %s" % FAILS if FAILS else "ALL PASSED")
sys.stdout.flush()
os._exit(1 if FAILS else 0)
