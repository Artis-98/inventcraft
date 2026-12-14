"""Inventor's list of ways to make a work plane, axis or point (GitHub
#59): the options off each button's menu, in a part and an assembly."""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402,F401

from PySide6 import QtWidgets  # noqa: E402

from inventcraft.core import kernel, workgeom  # noqa: E402
from inventcraft.core.features import PrimitiveFeature  # noqa: E402
from inventcraft.ui.main_window import MainWindow  # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if extra and not cond else ""))
    if not cond:
        FAILS.append(name)


def near(a, b, tol=1e-6):
    return all(abs(x - y) < tol for x, y in zip(a, b))


app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
win = MainWindow()
win.show()
win.new_document(prompt=False)
doc = win.document
doc.add_feature(PrimitiveFeature(kind="box", a="40", b="30", c="20"))
win.rebuild()
pick = win.work_pick


def face_at_z(z):
    return next(f for f in kernel.faces(doc.shape)
                if abs(kernel.shape_centre(f)[2] - z) < 1e-6
                and workgeom.frame_of(f).kind == "plane")


print("Midplane between Two Planes: the box's top and bottom")
win._part_work_option("plane", "midplane")
check("picking, and saying what to pick", pick.active
      and "Midplane" in win.status_message.text(), win.status_message.text())
pick._take(pick._captured("face", face_at_z(0)))
pick._take({"plane": "XZ"}) if False else None
pick._take(pick._captured("face", face_at_z(20)))
made = doc.features[-1]
check("a work plane made", made.type_name == "workplane"
      and made.mode == "midplane" and not made.error, made.summary())
check("half way up", abs(doc.planes[made.name].origin[2] - 10) < 1e-6,
      doc.planes[made.name].origin)

print("Parallel to Plane through Point: its offset asked for, as a part's")
win._part_work_option("plane", "plane_point")
pick._take({"plane": "XY"})
pick._take(pick._captured("vertex", next(
    v for v in kernel.explore(doc.shape, kernel.TopAbs_VERTEX))))
dialog = win._active_dialog
check("the plane's own dialog opens to type the offset",
      dialog is not None and type(dialog).__name__ == "WorkPlaneDialog",
      type(dialog).__name__ if dialog else None)
count = len(doc.features)
dialog.cancel()
app.processEvents()
check("Cancel takes it back out", len(doc.features) == count - 1,
      (len(doc.features), count))

print("a pick that is not what is asked is refused")
win._part_work_option("plane", "plane_point")
pick._take({"plane": "XY"})
before = len(pick.frames)
pick._take({"plane": "XZ"})
check("a plane where a point is wanted: refused", len(pick.frames) == before
      and "not a point" in win.status_message.text(),
      win.status_message.text())
pick.cancel()

print("Grounded point on a corner, then an axis Normal to Plane through it")
from OCP.BRep import BRep_Tool  # noqa: E402
from OCP.TopoDS import TopoDS  # noqa: E402
corner = next(v for v in kernel.explore(doc.shape, kernel.TopAbs_VERTEX)
              if all(abs(a - b) < 1e-6 for a, b in zip(
                  (lambda q: (q.X(), q.Y(), q.Z()))(
                      BRep_Tool.Pnt_s(TopoDS.Vertex_s(v))), (40, 30, 20))))
win._part_work_option("point", "grounded")
pick._take(pick._captured("vertex", corner))
point = doc.features[-1]
check("a grounded work point", point.type_name == "workpoint"
      and point.mode == "grounded"
      and doc.work_points.get(point.name) == (40.0, 30.0, 20.0),
      doc.work_points)
win._part_work_option("axis", "plane_point")
pick.on_tree("plane", "XY")
pick.on_tree("feature", str(point.id))
axis = doc.features[-1]
check("an axis square to XY through it", axis.type_name == "workaxis"
      and near(doc.axes[axis.name].origin, (40, 30, 20))
      and near([abs(c) for c in doc.axes[axis.name].direction], (0, 0, 1)),
      (doc.axes.get(axis.name).origin if axis.name in doc.axes else None))

print("Intersection of Three Planes")
win._part_work_option("point", "three_planes")
for key in ("XZ", "YZ", made.name):
    pick.on_tree("plane", key)
three = doc.features[-1]
check("a point where they meet", near(doc.work_points[three.name],
                                      (0, 0, 10)), doc.work_points)
check("in the tree's work features", three.type_name in
      __import__("inventcraft.ui.browser", fromlist=["x"]).WORK_TYPES)

print("saved and opened again")
import json  # noqa: E402
from inventcraft.core.document import Document  # noqa: E402
again = Document()
again.load_dict(json.loads(json.dumps(doc.to_dict())))
check("rebuilds the same", again.rebuild().ok
      and near(again.work_points[three.name], (0, 0, 10)))

print("the same in an assembly")
from inventcraft.core.assembly import AssemblyDocument  # noqa: E402
from inventcraft.core import constraints3d as c3d  # noqa: E402
work = tempfile.mkdtemp(prefix="ic_work_options_")
part_path = doc.save(os.path.join(work, "block.icpart"))
asm = AssemblyDocument()
asm.place(part_path)
asm_path = asm.save(os.path.join(work, "a.icasm"))
win.open_assembly(asm_path)
app.processEvents()
ui = win.assembly_ui
win._asm_work_option("point", "three_planes")
frames = {k: c3d.Frame(c3d.PLANE, (0, 0, 0), n, 0.0, "")
          for k, n in (("XY", (0, 0, 1)), ("XZ", (0, 1, 0)),
                       ("YZ", (1, 0, 0)))}
for key in ("XY", "XZ", "YZ"):
    ui._ref_of_pick = lambda k=key: ({"origin": k}, frames[k])
    ui.work_tool_pressed()
del ui._ref_of_pick
items = win.assembly.work
check("an assembly work point from three planes", items
      and items[-1].kind == "point" and items[-1].mode == "three_planes"
      and not items[-1].error, [(w.kind, w.mode, w.error) for w in items])
print("Delete on a work point in the assembly's tree")
from inventcraft.ui.assembly_browser import ROLE_KIND as AK, ROLE_ID as AI  # noqa: E402,E501
from PySide6 import QtCore, QtGui  # noqa: E402
tree = ui.browser
row = next(it for it in tree._all_items() if it.data(0, AK) == "work")
gone = int(row.data(0, AI))
tree.clearSelection()
row.setSelected(True)
QtWidgets.QApplication.sendEvent(tree, QtGui.QKeyEvent(
    QtCore.QEvent.KeyPress, QtCore.Qt.Key_Delete, QtCore.Qt.NoModifier))
app.processEvents()
check("deleted", all(w.id != gone for w in win.assembly.work),
      [w.id for w in win.assembly.work])

win._asm_work_option("point", "grounded")
occ = win.assembly.occurrences[0]
ui._ref_of_pick = lambda: ({"on": {"occurrence": occ.id}},
                           c3d.Frame(c3d.POINT, (40, 30, 20), (0, 0, 1), 0.0,
                                     ""))
ui.work_tool_pressed()
del ui._ref_of_pick
grounded = win.assembly.work[-1]
check("a grounded one on the part's corner", grounded.mode == "fixed"
      and grounded.kind == "point", (grounded.kind, grounded.mode))
from inventcraft.core import asm_work  # noqa: E402
occ.placement.position = [100.0, 0.0, 0.0]
win.assembly_ui.rebuild()
check("it stays put when the part moves", near(
    asm_work.world_frame(win.assembly, grounded).origin, (40, 30, 20)),
    asm_work.world_frame(win.assembly, grounded).origin)

print()
print("FAILED: %s" % FAILS if FAILS else "ALL PASSED")
sys.exit(1 if FAILS else 0)
