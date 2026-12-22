"""3D Sketch (279): curves in space come out where they should, follow what
they were picked on, sweep, survive a file and an undo, and draw by clicks."""
import json
import math
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402,F401

from PySide6 import QtCore, QtGui, QtWidgets  # noqa: E402

from inventcraft.bridge.errors import BridgeError  # noqa: E402
from inventcraft.bridge.host import InProcessHost  # noqa: E402
from inventcraft.core import kernel as k, sketch3d as s3  # noqa: E402

FAILS = []
SHOT = os.environ.get("IC_SHOT")


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)[:600]) if extra != "" and not cond else ""))
    if not cond:
        FAILS.append(name)


def near(a, b, tol=1e-3):
    return abs(a - b) <= tol


host = InProcessHost()


def part(*ops):
    h = host.call("new_document", {"type": "part"})["doc"]
    try:
        r = host.call("build", {"doc": h, "ops": list(ops)})
    except BridgeError as exc:
        r = {"ok": False, "error": {"message": str(exc)}}
    return host.workspace.get(h).document, r, h


def space(d):
    return d.curve_features()[0]


RUN = {"op": "sketch3d", "id": "run", "curves": [
    {"line": [[0, 0, 0], ["L", 0, 0], {"by": [0, 60, 0]},
              {"by": [0, 0, 50]}], "bend": 12}]}
PIPE = [{"op": "workplane", "id": "wp", "mode": "line_point",
         "refs": ["$run.start", "$run.start.point"]},
        {"op": "sketch", "id": "pr", "plane": "$wp", "entities": [
            {"circle": {"center": [0, 0], "diameter": 10}}]},
        {"op": "sweep", "id": "pipe", "sketch": "$pr", "path_id": "$run"}]
SIZE = {"op": "parameter", "name": "L", "value": "80"}

print("a bent pipe")
d, r, h = part(SIZE, RUN, *PIPE)
want = 80 + 60 + 50 - 4 * 12 + 12 * math.pi
check("built", r.get("ok"), r)
check("its length", near(space(d).length(), want), space(d).length())
check("swept to the exact volume", near(k.volume(d.shape), 25 * math.pi
                                        * want, .01), k.volume(d.shape))
check("a line's legs and bends keep their numbers",
      [s["id"] for s in space(d).solved] == [1001, 1501, 1002, 1502, 1003],
      space(d).solved)
d.params.set("L", "100") if hasattr(d.params, "set") else \
    host.call("build", {"doc": h, "ops": [dict(SIZE, value="100")]})
d.rebuild()
check("longer by its parameter", near(k.volume(d.shape), 25 * math.pi
                                      * (want + 20), .01), k.volume(d.shape))
d.rename_parameter("L", "reach")
d.rebuild()
check("the parameter renamed", d.last_report.ok
      and space(d).curves[0]["points"][1]["x"] == "reach",
      space(d).curves)
path = os.path.join(tempfile.mkdtemp(prefix="ic_3ds_"), "pipe.icpart")
host.call("save_document", {"doc": h, "path": path})
other = InProcessHost()
again = other.workspace.get(other.call(
    "open_document", {"path": path})["doc"]).document
check("opened again as it was", near(k.volume(again.shape),
                                     k.volume(d.shape), 1e-6)
      and space(again).field_dict() == space(d).field_dict())
again.forget_results()
again.rebuild()
check("and builds afresh", again.last_report.ok and near(
    k.volume(again.shape), k.volume(d.shape), 1e-6),
    again.last_report.errors)

print("other curves")
d, r, h = part({"op": "sketch3d", "id": "run", "curves": [
    {"helix": {"start": [20, 0, 0], "pitch": 8, "turns": 4}}]}, *PIPE)
want = math.hypot(4 * 40 * math.pi, 32)
check("a helix's length", r.get("ok") and near(space(d).length(), want,
                                               1e-3), r)
check("and a spring on it", near(k.volume(d.shape) / (25 * math.pi * want),
                                 1, 1e-4), k.volume(d.shape))
d, r, h = part({"op": "sketch3d", "curves": [
    {"line": [[0, 0, 0], [50, 0, 0]]},
    {"spline": [[50, 0, 0], [80, 20, 30], [90, 60, 40]], "smooth": True}]})
wire = k.chain_wire([s3.edge_of(s) for s in space(d).solved])
check("a smooth spline leaves without a corner", not k._has_corners(wire))
d, r, h = part({"op": "sketch3d", "curves": [
    {"line": [[0, 0, 0], [30, 0, 0], [30, 20, 0], [0, 20, 0]],
     "closed": True, "bend": 4}]})
check("a closed line", near(space(d).length(), 100 - 32 + 8 * math.pi),
      space(d).length())

TUBE = [{"op": "sketch", "id": "b", "plane": "XY", "entities": [
            {"circle": {"center": [0, 0], "diameter": 40}}]},
        {"op": "extrude", "id": "e", "sketch": "$b", "distance": 60},
        {"op": "workplane", "id": "off", "base": "XZ", "offset": 40},
        {"op": "sketch", "id": "s", "plane": "$off", "entities": [
            {"id": "l1", "line": [[-10, 10], [10, 40]]},
            {"id": "c1", "circle": {"center": [0, 30], "diameter": 15}}]},
        {"op": "workplane", "id": "tilt", "mode": "placed",
         "origin": [0, 0, 30], "normal": [0, 1, 1]}]
ROUND = {"faces": {"kind": "cylinder"}}
for name, curve, size, at in (
        ("a circle carried onto a tube", {"project": "$s.c1", "onto": ROUND},
         47.567, lambda p: p[1] < 0),
        ("and onto its far side",
         {"project": "$s.c1", "onto": ROUND, "far": True}, 47.567,
         lambda p: p[1] > 0),
        ("where a tilted plane crosses it", {"meet": [ROUND, "$tilt"]},
         152.808, lambda p: near(math.hypot(p[0], p[1]), 20, 1e-6)),
        ("a sketch's line as it is", {"include": "$s.l1"},
         math.hypot(20, 30), lambda p: near(p[1], -40))):
    d, r, h = part(*TUBE, {"op": "sketch3d", "curves": [curve]})
    ok = r.get("ok") and near(space(d).length(), size, .005)
    check(name, ok and at(s3.ends(space(d).solved[0])[0][0]),
          r if not r.get("ok") else space(d).length())

d, r, h = part(*TUBE)
f = s3.Sketch3DFeature()
sk = d.sketch_features()[-1]
pid = sk.sketch.entities[next(iter(sk.sketch.entities))].points[0]
f.curves = [{"kind": "line", "points": [
    {"x": "0", "y": "0", "z": "0", "ref": {"sketch": sk.id, "point": pid}},
    {"x": "0", "y": "0", "z": "7", "from": "last"}]}]
d.add_feature(f)
d.rebuild()
q = sk.sketch.points[pid]
check("a point follows a sketch's point", f.solved and math.dist(
    f.solved[0]["a"], sk.sketch.plane.to_3d(q.x, q.y)) < 1e-6
      and f.depends_on() == [sk.id], (f.error, f.solved))

print("what cannot be")


def why(curve):
    d, r, h = part({"op": "sketch3d", "curves": [curve]})
    return "" if r.get("ok") else str(r["error"])


t = why({"line": [[0, 0, 0], [10, 0, 0], [10, 10, 0]], "bend": 20})
check("bends too big say how big they may not be", "smaller bend" in t, t)
t = why({"line": [[0, 0, 0], [10, 0, 0], [0, 0, 0]], "bend": 1})
check("straight back", "straight back" in t, t)
t = why({"arc": [[0, 0, 0], [5, 0, 0], [10, 0, 0]]})
check("an arc of points in a line", "no arc" in t, t)
t = why({"curve": 3})
check("an unknown curve names the ones there are", "helix" in t, t)

print("in the window")
from inventcraft.core.features import SweepFeature  # noqa: E402
from inventcraft.ui.main_window import MainWindow, TAB_SKETCH3D  # noqa
app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
win = MainWindow()
win.resize(1500, 950)
win.show()


def pump(n=12):
    for _ in range(n):
        app.processEvents()


def click(p):
    vp = win.viewport
    x, y = vp.project(p) if len(p) == 3 else p
    at = QtCore.QPointF(x, y)
    for kind, held in ((QtCore.QEvent.MouseMove, QtCore.Qt.NoButton),
                       (QtCore.QEvent.MouseButtonPress,
                        QtCore.Qt.LeftButton),
                       (QtCore.QEvent.MouseButtonRelease,
                        QtCore.Qt.NoButton)):
        button = QtCore.Qt.NoButton if kind == QtCore.QEvent.MouseMove \
            else QtCore.Qt.LeftButton
        app.sendEvent(vp, QtGui.QMouseEvent(
            kind, at, QtCore.QPointF(vp.mapToGlobal(at.toPoint())), button,
            held, QtCore.Qt.NoModifier))
    pump()


def key(which):
    for kind in (QtCore.QEvent.KeyPress, QtCore.QEvent.KeyRelease):
        app.sendEvent(win.viewport, QtGui.QKeyEvent(
            kind, which, QtCore.Qt.NoModifier))
    pump()


blk, r, h = part(
    {"op": "sketch", "id": "b", "plane": "XY", "entities": [
        {"rect": {"size": [40, 30], "center": [20, 15]}}]},
    {"op": "extrude", "sketch": "$b", "distance": 20})
path = os.path.join(os.path.dirname(path), "block.icpart")
host.call("save_document", {"doc": h, "path": path})
win.open_path(path)
pump(30)
win.navigate_view("home")
pump(40)
win.sketch_button._pick("sketch3d")
pump()
dlg = win._active_dialog
check("Start 3D Sketch opens its tab, the line in hand",
      win.ribbon.current_tab() == TAB_SKETCH3D and dlg.tool == "line"
      and win.tools3d["line"].isChecked()
      and win.sketch_button.current == "sketch")
click((40, 0, 20))
curve = dlg.curve()
check("a click on a corner takes the corner", curve and "vertex" in
      curve["points"][0].get("ref", {}), curve)
click((40, 0, 45))
check("near an axis it stays on it", len(curve["points"]) == 2
      and curve["points"][1]["x"] == curve["points"][1]["y"] == "0"
      and near(float(curve["points"][1]["z"]), 25, 1.5), curve["points"])
click((40, -30, 20 + float(curve["points"][1]["z"])))
check("and along another", len(curve["points"]) == 3
      and near(float(curve["points"][2]["y"]), -30, 1.5), curve["points"])
dlg.bend.set_text("6")
pump()
dlg.preview()
check("a bend at the corner", [s["kind"] for s in dlg.feature.solved]
      == ["line", "arc", "line"], dlg.feature.error or dlg.feature.solved)
if SHOT:
    pump(20)
    win.viewport.grab_image(os.path.join(SHOT, "s3_view.png"))
    dlg.grab().save(os.path.join(SHOT, "s3_dlg.png"))
    win.grab().save(os.path.join(SHOT, "s3_win.png"))
item = dlg.points.item(1, 2)
item.setText("40")
pump()
check("a number typed in moves it", near(s3.ends(
    dlg.feature.solved[-1])[1][0][2], 60, 1e-6), dlg.feature.solved)
key(QtCore.Qt.Key_Escape)
check("Esc ends the line, not the sketch", win._active_dialog is dlg
      and dlg.drawing() is None and dlg.tool == "line"
      and len(dlg.feature.curves) == 1)
click((0, 0, 20))
check("the next click begins another", len(dlg.feature.curves) == 2)
key(QtCore.Qt.Key_Escape)
check("one point is no line", len(dlg.feature.curves) == 1)
key(QtCore.Qt.Key_Escape)
check("Esc again puts the tool down", dlg.tool == ""
      and win._active_dialog is dlg)
win.tools3d["include"].click()
pump()
click((0, 15, 20))
check("an edge of the part included", len(dlg.feature.curves) == 2
      and dlg.feature.solved[-1]["kind"] == "line",
      (dlg.feature.curves, win.status_message.text()))
if len(dlg.feature.curves) == 2:
    dlg.curves.setCurrentRow(1)
    dlg._drop_curve()
check("and taken out again", len(dlg.feature.curves) == 1)
dlg.commit()
pump()
f = win.document.features[-1]
check("Finish keeps it and puts the tab away", f.type_name == "sketch3d"
      and not f.error and win._active_dialog is None
      and win.ribbon.current_tab() != TAB_SKETCH3D)
part_entry = win.session.active
win.sketch_button._pick("sketch3d")
pump()
left = win._active_dialog
win.new_assembly()
pump()
check("another document put in front ends it: tab and mouse let go",
      win._active_dialog is None and left._gone
      and win.ribbon._buttons[TAB_SKETCH3D].isHidden())
win.activate(part_entry)
pump()
found = win._plane_geometry_at(*win.viewport.project(
    s3.ends(f.solved[-1])[1][0]))
check("a work plane can be put at its end", found and found[0] == "point"
      and found[1].get("sketch3d") == f.id, found)
offered = [c for c in win.available_curves() if c["sketch_id"] == f.id]
check("Sweep offers its curves", len(offered) == 3, offered)
win.edit_feature(f.id)
pump()
check("opens again to edit", win._active_dialog is not None
      and win._active_dialog.points.rowCount() == 3)
win._active_dialog.cancel()
pump()
check("Cancel leaves it as it was", win.document.features[-1].field_dict()
      == f.field_dict())
win.document.modified = False

print()
print("FAILED: %s" % FAILS if FAILS else "ALL PASSED")
sys.stdout.flush()
os._exit(1 if FAILS else 0)
