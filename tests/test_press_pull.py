"""Press Pull: a face pulled changes the feature that made it.

An extrusion's end its distance, its side the sketch's dimension, a hole
its diameter and depth, a fillet its radius; a face nothing drives gets a
Direct Edit, and pulled again that same edit.  Then the same by dragging
in the window.
"""
import math
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ["INVENTCRAFT_NO_WORKERS"] = "1"
import harness                                                    # noqa: E402

from OCP.BRepAdaptor import BRepAdaptor_Surface                    # noqa: E402

from inventcraft.core import kernel, presspull                           # noqa: E402
from inventcraft.core.document import Document                           # noqa: E402
from inventcraft.core.features import (CUT, ChamferFeature,              # noqa: E402
                                 DirectEditFeature, ExtrudeFeature,
                                 FilletFeature, HoleFeature,
                                 PrimitiveFeature, RevolveFeature,
                                 SketchFeature)
from inventcraft.core.naming import RefSet                               # noqa: E402
from inventcraft.core.sketch import Sketch, SketchPlane                  # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if extra != "" and not cond else ""),
          flush=True)
    if not cond:
        FAILS.append(name)


def near(a, b, tol=1e-4):
    return abs(a - b) <= tol * max(1.0, abs(b))


def rect(w=40.0, h=30.0, z=0.0, dims=True, fixed=True):
    s = Sketch(SketchPlane(origin=(0, 0, z), normal=(0, 0, 1),
                           xdir=(1, 0, 0)))
    lines = s.add_rectangle((0, 0), (w, h))
    corner = s.entities[lines[0]].points
    if dims:
        if fixed:
            s.points[corner[0]].fixed = True
        s.add_constraint("distance", points=list(corner), value=w)
        side = s.entities[lines[1]].points
        s.add_constraint("distance", points=list(side), value=h)
    return s


def sketch(doc, s):
    f = SketchFeature()
    f.sketch = s
    doc.add_feature(f)
    return f


def block(**kw):
    d = Document()
    s = sketch(d, rect())
    e = ExtrudeFeature(sketch_id=s.id, distance="20", **kw)
    d.add_feature(e)
    r = d.rebuild()
    assert r.ok, r.message
    return d, s, e


def face_at(doc, axis, high=True):
    pick = max if high else min
    flat = [f for f in kernel.faces(doc.shape)
            if kernel.face_normal(f) is not None
            and abs(kernel.face_normal(f)[axis]) > 0.99]
    return pick(flat, key=lambda f: kernel.shape_centre(f)[axis])


def round_face(doc, r=None):
    for f in kernel.faces(doc.shape):
        s = BRepAdaptor_Surface(f)
        if s.GetType().name == "GeomAbs_Cylinder" and (
                r is None or near(s.Cylinder().Radius(), r)):
            return f
    return None


def pulled(doc, face, d):
    plan = presspull.plan_for(doc, doc.shape, face)
    if plan is None:
        return None
    plan.set(doc, d)
    report = doc.rebuild()
    assert report.ok, report.message
    return plan


print("ends of an extrusion")
d, s, e = block()
plan = pulled(d, face_at(d, 2), 5)
check("its end changes the distance", plan is not None and e.distance == "25"
      and near(kernel.volume(d.shape), 40 * 30 * 25),
      plan and (plan.what, e.distance))
check("said in words", plan and plan.what == "Distance of %s" % e.name,
      plan and plan.what)
plan.set(d, 0)
check("back to nothing is as it was", e.distance == "20")
check("the bottom has nothing to change",
      presspull.plan_for(d, d.shape, face_at(d, 2, False)) is None)
d, s, e = block(extent="symmetric")
plan = pulled(d, face_at(d, 2, False), 3)
check("symmetric: both ends go", e.distance == "26"
      and near(kernel.bounding_box(d.shape)[2], -13), e.distance)
d, s, e = block(extent="asymmetric", distance2="6")
plan = pulled(d, face_at(d, 2, False), 2)
check("asymmetric: the end that was pulled", (e.distance, e.distance2)
      == ("20", "8"), (e.distance, e.distance2))
d, s, e = block(reversed=True)
plan = pulled(d, face_at(d, 2, False), 4)
check("reversed", e.distance == "24", e.distance)
d, s, e = block()
d.params.add("tall", "20")
e.distance = "tall"
d.rebuild()
plan = pulled(d, face_at(d, 2), 5)
check("an equation is kept, the pull on top of it",
      e.distance == "(tall) + 5"
      and near(kernel.volume(d.shape), 40 * 30 * 25), e.distance)

print("sides, by the sketch")
for axis, high, what, size in ((0, True, 40, 48), (1, True, 30, 38)):
    d, s, e = block()
    plan = pulled(d, face_at(d, axis, high), 8)
    box = kernel.bounding_box(d.shape)
    check("the %s side changes its dimension" % "XY"[axis],
          plan is not None and near(box[3 + axis], size)
          and near(box[axis], 0), plan and (plan.what, box))
    check("and reads the new value", plan and near(plan.now(d), size),
          plan and plan.now(d))
d, s, e = block()
check("a side held where it is: nothing in the sketch moves it",
      presspull.plan_for(d, d.shape, face_at(d, 0, False)) is None)
d = Document()
s = sketch(d, rect(fixed=False))
e = ExtrudeFeature(sketch_id=s.id, distance="20")
d.add_feature(e)
d.rebuild()
plan = pulled(d, face_at(d, 0, False), 6)
box = kernel.bounding_box(d.shape)
check("one held nowhere: that side goes, the other stays",
      plan is not None and near(box[0], -6) and near(box[3], 40),
      (plan and plan.what, box))
d = Document()
s = sketch(d, rect(dims=False))
e = ExtrudeFeature(sketch_id=s.id, distance="20")
d.add_feature(e)
d.rebuild()
plan = pulled(d, face_at(d, 0), 8)
box = kernel.bounding_box(d.shape)
check("a line nothing dimensions goes itself", plan is not None
      and near(box[3], 48) and near(box[0], 0) and near(box[4], 30),
      (plan and plan.what, box))

print("holes and pockets")
d, s, e = block()
hs = Sketch(SketchPlane(origin=(0, 0, 20), normal=(0, 0, 1),
                        xdir=(1, 0, 0)))
cid = hs.add_circle((20, 15), 5)
hs.add_constraint("diameter", entities=[cid], value=10)
h = sketch(d, hs)
cut = ExtrudeFeature(sketch_id=h.id, distance="8", operation=CUT,
                     reversed=True)
d.add_feature(cut)
r = d.rebuild()
assert r.ok, r.message
wall = round_face(d)
plan = pulled(d, wall, -1)
check("a cut's round wall: the circle's diameter", plan is not None
      and near(kernel.volume(d.shape), 24000 - math.pi * 36 * 8),
      plan and (plan.what, kernel.volume(d.shape)))
floor = min((f for f in kernel.faces(d.shape)
             if near(kernel.shape_centre(f)[2], 12)),
            key=kernel.area if hasattr(kernel, "area") else id)
plan = pulled(d, floor, 3)
check("its floor pulled up: shallower", cut.distance == "5", cut.distance)
for kind, extra in (("simple", {}), ("counterbore",
                                     {"cb_diameter": "14", "cb_depth": "4"})):
    d, s, e = block()
    hs = Sketch(SketchPlane(origin=(0, 0, 20), normal=(0, 0, 1),
                            xdir=(1, 0, 0)))
    hs.add_point(20, 15)
    h = sketch(d, hs)
    hole = HoleFeature(sketch_id=h.id, diameter="8", depth="12",
                       through=False, hole_type=kind, **extra)
    d.add_feature(hole)
    r = d.rebuild()
    assert r.ok, r.message
    pulled(d, round_face(d, 4), -1)
    check("%s hole's wall: its diameter" % kind,
          hole.diameter == "10" and round_face(d, 5) is not None,
          hole.diameter)
    if kind == "counterbore":
        pulled(d, round_face(d, 7), -1)
        check("the counterbore's wall", hole.cb_diameter == "16",
              hole.cb_diameter)

print("rounds and chamfers")
for cls, key, name in ((FilletFeature, "radius", "fillet"),
                       (ChamferFeature, "distance", "chamfer")):
    d, s, e = block()
    top = [x for x in kernel.edges(d.shape)
           if near(kernel.shape_centre(x)[2], 10)][:1]
    f = cls(**{key: "4"})
    f.refs = RefSet()
    f.refs.capture_from(d.shape, "edge", top)
    d.add_feature(f)
    r = d.rebuild()
    assert r.ok, r.message
    made = [x for x in kernel.faces(d.shape)
            if (kernel.face_normal(x) is None if cls is FilletFeature
                else max(map(abs, kernel.face_normal(x))) < 0.9)][0]
    plan = pulled(d, made, -1)
    now = float(getattr(f, key))
    check("a %s pushed in gets bigger" % name, plan is not None and now > 5,
          now)

print("a turned part")
d = Document()
s = Sketch(SketchPlane(origin=(0, 0, 0), normal=(0, -1, 0), xdir=(1, 0, 0)))
lines = s.add_rectangle((0, 0), (10, 30))
s.points[s.entities[lines[0]].points[0]].fixed = True
s.add_constraint("distance", points=list(s.entities[lines[0]].points),
                 value=10)
s.add_constraint("distance", points=list(s.entities[lines[1]].points),
                 value=30)
sf = sketch(d, s)
rev = RevolveFeature(sketch_id=sf.id)
d.add_feature(rev)
r = d.rebuild()
assert r.ok, r.message
plan = pulled(d, round_face(d), 2)
check("a revolve's side changes the profile", plan is not None
      and near(kernel.volume(d.shape), math.pi * 32 ** 2 * 10),
      kernel.volume(d.shape))

print("nothing to change: a Direct Edit, and that one again")
d = Document()
d.add_feature(PrimitiveFeature(kind="box", a="40", b="30", c="20"))
d.rebuild()
top = face_at(d, 2)
check("a plain solid's face has no plan",
      presspull.plan_for(d, d.shape, top) is None)
edit = DirectEditFeature(mode="size", distance="5")
edit.refs = RefSet()
edit.refs.capture_from(d.shape, "face", [top])
d.add_feature(edit)
r = d.rebuild()
assert r.ok, r.message
plan = pulled(d, face_at(d, 2), 3)
check("pulled again, the same edit", plan is not None
      and edit.distance == "8" and near(kernel.volume(d.shape),
                                        40 * 30 * 28), edit.distance)
plan = pulled(d, face_at(d, 2), -12)
check("and in past where it began", edit.distance == "-4"
      and near(kernel.volume(d.shape), 40 * 30 * 16), edit.distance)

print("dragged in the window")
import tempfile                                                   # noqa: E402
os.environ.setdefault("INVENTCRAFT_SETTINGS_ORG", "IITEG-tests")
os.environ["INVENTCRAFT_CONFIG_DIR"] = tempfile.mkdtemp(prefix="ic_pull_")
from PySide6 import QtCore, QtGui, QtWidgets                      # noqa: E402
app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
from inventcraft.ui.main_window import MainWindow                       # noqa: E402
SHOT = os.environ.get("IC_SHOT")
win = MainWindow()
win.resize(1500, 950)
win.show()


def pump(n=8):
    for _ in range(n):
        app.processEvents()


def mouse(kind, p, button, held, mods=QtCore.Qt.NoModifier):
    vp = win.viewport
    at = QtCore.QPointF(*p)
    app.sendEvent(vp, QtGui.QMouseEvent(
        kind, at, QtCore.QPointF(vp.mapToGlobal(at.toPoint())), button,
        held, mods))
    pump(3)


def drag(start, end, steps=6, let_go=True):
    """From one point of the model to another, by the left button."""
    vp = win.viewport
    a, b = vp.project(start), vp.project(end)
    mouse(QtCore.QEvent.MouseMove, a, QtCore.Qt.NoButton,
          QtCore.Qt.NoButton)
    mouse(QtCore.QEvent.MouseButtonPress, a, QtCore.Qt.LeftButton,
          QtCore.Qt.LeftButton)
    for k in range(1, steps + 1):
        t = k / steps
        mouse(QtCore.QEvent.MouseMove,
              (a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t),
              QtCore.Qt.NoButton, QtCore.Qt.LeftButton)
    if let_go:
        mouse(QtCore.QEvent.MouseButtonRelease, b, QtCore.Qt.LeftButton,
              QtCore.Qt.NoButton)


def shot(name):
    if SHOT:
        win.viewport.grab_image(os.path.join(SHOT, name + ".png"))


pump()
win.new_document(prompt=False)
doc = win.document
s = sketch(doc, rect())
e = ExtrudeFeature(sketch_id=s.id, distance="20")
doc.add_feature(e)
win.rebuild()
win.viewport.view_iso() if hasattr(win.viewport, "view_iso") else None
win.viewport.fit_all()
pump()
steps = len(doc.features)
win.press_pull()
pump()
dlg = win._active_dialog
check("the command opens", type(dlg).__name__ == "PressPullDialog")
drag((20, 15, 20), (20, 15, 28), let_go=False)
check("the top follows the pointer", abs(float(e.distance) - 28) <= 1.0,
      e.distance)
check("and the part with it, before the button is let go",
      near(kernel.bounding_box(doc.shape)[5], float(e.distance)),
      kernel.bounding_box(doc.shape))
shot("pp_drag")
mouse(QtCore.QEvent.MouseButtonRelease, win.viewport.project((20, 15, 28)),
      QtCore.Qt.LeftButton, QtCore.Qt.NoButton)
check("said on the panel", "Distance of" in dlg.status.text(),
      dlg.status.text())
# by the arrow, which goes along with the face: no way back in between
base = float(e.distance)
arrow = dlg._triad
grip = win.viewport.project((20, 15, base + arrow._length() / 2))
seen = []
mouse(QtCore.QEvent.MouseMove, grip, QtCore.Qt.NoButton, QtCore.Qt.NoButton)
mouse(QtCore.QEvent.MouseButtonPress, grip, QtCore.Qt.LeftButton,
      QtCore.Qt.LeftButton)
for k in range(1, 31):
    mouse(QtCore.QEvent.MouseMove, (grip[0], grip[1] - 2 * k),
          QtCore.Qt.NoButton, QtCore.Qt.LeftButton)
    seen.append(float(e.distance))
mouse(QtCore.QEvent.MouseButtonRelease, (grip[0], grip[1] - 60),
      QtCore.Qt.LeftButton, QtCore.Qt.NoButton)
check("the arrow pulls steadily", seen[-1] > base + 1
      and all(b > a for a, b in zip(seen, seen[1:])), seen)
dlg.becomes.edit.setText("35")
pump()
dlg.preview()
check("the size can be typed", e.distance == "35", e.distance)
if SHOT:
    dlg.grab().save(os.path.join(SHOT, "pp_dlg.png"))
top = float(e.distance)
# the next face, without OK: the first pull is kept
drag((40, 15, 17), (46, 15, 17))
check("the next face takes the last as done", win._active_dialog is not dlg
      and e.distance == "35")
w = kernel.bounding_box(doc.shape)[3]
check("a side changes the sketch", 44 <= w <= 48, w)
win._active_dialog.commit()
pump()
check("nothing new in the tree", len(doc.features) == steps,
      [f.name for f in doc.features])
check("the tool is let go of", win.viewport.grabber is None
      or "PressPull" not in repr(win.viewport.grabber))
win.undo()
pump()
check("one undo, one pull", near(kernel.bounding_box(win.document.shape)[3],
                                 40) and near(kernel.bounding_box(
                                     win.document.shape)[5], 35),
      kernel.bounding_box(win.document.shape))
doc = win.document

win.press_pull()
pump()
dlg = win._active_dialog
dlg.way_box.setCurrentIndex(1)
drag((20, 15, 35), (20, 15, 30))
check("New Offset leaves the extrusion alone",
      doc.features[1].distance == "35"
      and dlg.feature.type_name == "direct" and not dlg.feature.suppressed,
      (doc.features[1].distance, dlg.kind))
dlg.commit()
pump()
check("as a step of its own", doc.features[-1].type_name == "direct"
      and kernel.bounding_box(doc.shape)[5] < 33, [f.name for f in
                                                   doc.features])
win.undo()
pump()
doc = win.document

win.press_pull()
pump()
dlg = win._active_dialog
edge = [x for x in kernel.edges(doc.shape)
        if near(kernel.shape_centre(x)[2], 17.5)
        and near(kernel.shape_centre(x)[0], 40)
        and near(kernel.shape_centre(x)[1], 0)][0]
check("an edge is taken", dlg.take(edge))
dlg.pull_to(4)
pump()
dlg.pull_done()
check("an edge pulled is a fillet", doc.features[-1].type_name == "fillet"
      and round_face(doc, 4) is not None, dlg.status.text())
shot("pp_edge")
dlg.commit()
pump()
check("kept", doc.features[-1].type_name == "fillet"
      and not doc.features[-1].suppressed)
win.press_pull()
pump()
dlg = win._active_dialog
before = doc.snapshot()
drag((20, 15, 35), (20, 15, 45))
dlg.cancel()
pump()
check("Cancel puts it back", near(kernel.bounding_box(win.document.shape)[5],
                                  35))
doc = win.document
s2 = sketch(doc, Sketch(SketchPlane(origin=(0, 0, 35), normal=(0, 0, 1),
                                    xdir=(1, 0, 0))))
s2.sketch.add_circle((20, 15), 6)
win.rebuild()
pump()
win.press_pull()
pump()
drag((20, 15, 35), (20, 15, 35), steps=1)
pump()
dlg = win._active_dialog
check("a region clicked opens Extrude with it",
      type(dlg).__name__ == "ExtrudeDialog"
      and len(dlg.feature.profiles) == 1, type(dlg).__name__)
if dlg is not None:
    dlg.cancel()

print("ALL PASSED" if not FAILS else "FAILED: %s" % FAILS, flush=True)
os._exit(1 if FAILS else 0)
