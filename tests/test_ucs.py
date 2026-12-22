"""A user coordinate system (Inventor's UCS): picked or typed, sketched on,
turned about, measured and exported from, renamed, and a body brought home
to the origin from it (ideas 269 and 44)."""
import json
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402,F401

from PySide6 import QtWidgets  # noqa: E402

from inventcraft.bridge import ops  # noqa: E402
from inventcraft.bridge.workspace import Workspace  # noqa: E402
from inventcraft.core import fileio, kernel  # noqa: E402
from inventcraft.core.document import Document  # noqa: E402
from inventcraft.core.features import (  # noqa: E402
    MoveFeature, PrimitiveFeature, UCSFeature)
from inventcraft.ui.browser import ROLE_ID, ROLE_KIND  # noqa: E402
from inventcraft.ui.main_window import MainWindow  # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)[:600]) if extra != "" and not cond else ""))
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


def corner(at):
    from OCP.BRep import BRep_Tool
    from OCP.TopoDS import TopoDS
    for v in kernel.explore(doc.shape, kernel.TopAbs_VERTEX):
        p = BRep_Tool.Pnt_s(TopoDS.Vertex_s(v))
        if near((p.X(), p.Y(), p.Z()), at):
            return pick._captured("vertex", v)
    raise AssertionError(at)


print("three picks, as Inventor: origin, X, the side of Y")
pick.start("ucs", "points")
check("asks for the origin", "origin" in win.status_message.text(),
      win.status_message.text())
pick._take(corner((40, 0, 20)))
pick._take(corner((40, 30, 20)))
pick._take(corner((40, 0, 20)))
check("a Y on the origin itself is refused", len(pick.frames) == 2,
      win.status_message.text())
pick._take(corner((0, 0, 20)))
ucs = doc.features[-1]
top = doc.planes.get("UCS1: XY Plane")
check("made, and named as Inventor names it", ucs.type_name == "ucs"
      and ucs.name == "UCS1" and top is not None, (ucs.name, ucs.error))
check("origin, X and Y where they were picked", near(top.origin, (40, 0, 20))
      and near(top.xdir, (0, 1, 0)) and near(top.ydir, (-1, 0, 0)),
      (top.origin, top.xdir, top.ydir))
check("its axes and its point", near(doc.axes["UCS1: X Axis"].direction,
                                     (0, 1, 0))
      and near(doc.work_points["UCS1: Center Point"], (40, 0, 20)))
check("its planes are off until asked for",
      not any("UCS1" in n for n in doc.visible_planes()))
win.toggle_plane_visibility("UCS1: XY Plane")
check("and shown one by one", [n for n in doc.visible_planes()
                               if "UCS1" in n] == ["UCS1: XY Plane"])

print("in the tree")
row = None
it = QtWidgets.QTreeWidgetItemIterator(win.browser)
while it.value() and row is None:
    if it.value().data(0, ROLE_KIND) == "feature" \
            and int(it.value().data(0, ROLE_ID)) == ucs.id:
        row = it.value()
    it += 1
kids = [row.child(i).text(0) for i in range(row.childCount())]
check("three planes, three axes and a point under it", len(kids) == 7
      and kids[0] == "UCS1: YZ Plane" and kids[-1] == "UCS1: Center Point",
      kids)

print("used, and followed when renamed")
win.start_sketch_on_plane("UCS1: XY Plane")
check("a sketch started on its plane", win.editor.active
      and near(win.editor.sketch.plane.origin, (40, 0, 20)))
win.finish_sketch()
sketch = next(f for f in reversed(doc.features) if f.type_name == "sketch")
check("kept by name", sketch.plane_ref == "UCS1: XY Plane", sketch.plane_ref)
win.rename_feature(ucs.id, "Jig")
check("the sketch follows a rename", sketch.plane_ref == "Jig: XY Plane",
      sketch.plane_ref)
win.rebuild()
check("still builds", not sketch.error and not ucs.error, sketch.error)
win.plane_action("ucs", ucs.id)
for at in ((40, 0, 20), (40, 30, 20), (0, 0, 20)):
    pick._take(corner(at))
check("Redefine picks the same one again", ucs.name == "Jig"
      and len(ucs.refs) == 3 and len(doc.coordinate_systems()) == 1
      and near(doc.planes["Jig: XY Plane"].origin, (40, 0, 20)))

print("by numbers, turned")
win._new_ucs()
dialog = win._active_dialog
check("its dialog", type(dialog).__name__ == "UCSDialog",
      type(dialog).__name__)
for field, text in zip(dialog.at, ("10", "5", "0")):
    field.set_text(text)
dialog.turns[2].set_text("90")
dialog.commit()
app.processEvents()
flat = doc.coordinate_systems().get("UCS1")
check("moved and turned", flat is not None and near(flat.origin, (10, 5, 0))
      and near(flat.xdir, (0, 1, 0)), flat)

if os.environ.get("IC_SHOT"):
    win.viewport.fit_all()
    app.processEvents()
    win.viewport.grab_image(os.environ["IC_SHOT"])
    win.grab().save(os.environ["IC_SHOT"] + ".win.png")

print("measured from it")
from inventcraft.ui.measure import MeasureDialog  # noqa: E402
measure = MeasureDialog(win)
from OCP.TopAbs import TopAbs_VERTEX  # noqa: E402
vertex = kernel.explore(doc.shape, TopAbs_VERTEX)[0]
centre = kernel.shape_centre(vertex)
measure.take(vertex)
measure.frame.setCurrentIndex(measure.frame.findData("UCS1"))
want = (centre[1] - 5, -(centre[0] - 10), centre[2])
text = measure.readout.toPlainText()
check("a point reads in the UCS", all(
    ("%s %g" % (a, v)) in text for a, v in zip("XYZ", want)), (text, want))
measure.close()

print("a file written in it")
from inventcraft.ui.export_dialog import (  # noqa: E402
    ExportOptions, OptionsDialog, write_shape)
work = tempfile.mkdtemp(prefix="ic_ucs_")
options = OptionsDialog(None, "step", ExportOptions(), 1, ["Jig", "UCS1"])
options.frame.setCurrentIndex(options.frame.findData("Jig"))
options._ok()
path = write_shape(doc.shape, os.path.join(work, "a.step"), "step",
                   options.options, doc)
box = kernel.bounding_box(fileio.read_shape(path))
check("the picked corner is its zero", near(box, (0, 0, -20, 30, 40, 0),
                                            1e-3), box)

print("saved and opened")
again = Document()
again.load_dict(json.loads(json.dumps(doc.to_dict())))
check("the same", again.rebuild().ok
      and near(again.planes["Jig: XY Plane"].xdir, (0, 1, 0))
      and again.plane_visible("Jig: XY Plane"))

print("a body brought to the origin off its UCS (44)")
again.add_feature(MoveFeature(name="Home", origin="ucs", origin_at="Jig"))
again.rebuild()
check("lies on the origin, squared up", near(kernel.bounding_box(
    again.shape), (0, 0, -20, 30, 40, 0), 1e-6),
    kernel.bounding_box(again.shape))

print("over the bridge")
ws = Workspace()
O = ops.OPS
h = O["new_document"](ws, type="part")["doc"]
got = O["build"](ws, doc=h, ops=[
    {"op": "sketch", "id": "s0", "plane": "XY", "entities": [
        {"rect": {"center": [0, 0], "size": [40, 20]}}]},
    {"op": "extrude", "id": "b", "sketch": "$s0", "distance": 10},
    {"op": "ucs", "id": "u", "origin": [20, 0, 10], "ry": 90},
    {"op": "sketch", "id": "s1", "plane": "$u.XY", "entities": [
        {"circle": {"center": [5, 0], "d": 4}}]},
    {"op": "extrude", "id": "peg", "sketch": "$s1", "distance": 8,
     "operation": "join"},
    {"op": "ucs", "id": "v", "refs": ["$u.O", "$u.Z", "Y"]},
])
d = ws.get(h).document
check("built", got.get("ok"), got)
check("a peg out of the side, on the UCS's plane", near(
    kernel.bounding_box(d.shape), (-20, -10, 0, 28, 10, 10), 1e-3),
    kernel.bounding_box(d.shape))
v = d.coordinate_systems().get("v") or list(
    d.coordinate_systems().values())[-1]
check("one made from another's point and axes", near(v.origin, (20, 0, 10))
      and near(v.xdir, (1, 0, 0)) and near(v.ydir, (0, 1, 0)), v)
name = list(d.coordinate_systems())[0]
out = os.path.join(work, "b.stl")
O["export"](ws, path=out, doc=h, frame=name)
check("exported in it", os.path.getsize(out) > 100)
ir = json.dumps(__import__("inventcraft.bridge.ir", fromlist=["x"]).to_ir(d))
check("read back as ops", '"op": "ucs"' in ir and '"ry": "90"' in ir,
      ir[:300])

print()
print("FAILED: %s" % FAILS if FAILS else "ALL PASSED")
sys.exit(1 if FAILS else 0)
