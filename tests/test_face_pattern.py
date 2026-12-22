"""Face Pattern: cells over flat and curved faces, cut, sunk or raised."""
import math
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402,F401

from inventcraft.bridge import ops  # noqa: E402
from inventcraft.bridge.workspace import Workspace  # noqa: E402
from inventcraft.core import facepattern as fp  # noqa: E402
from inventcraft.core import kernel  # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)[:500]) if extra != "" and not cond else ""))
    if not cond:
        FAILS.append(name)


print("the cells laid out flat")
for pattern, _label in fp.PATTERNS:
    got = fp.cells(pattern, (0, 120, 0, 60), 10, 2, 120.0, 3)
    # moved once round they are the same cells: no two of them closer than
    # the web, across the seam too
    near = 99.0
    for i, p in enumerate(got[:40]):
        for q in got[:i] + [[(x + 120, y) for x, y in c] for c in got]:
            if math.dist(fp.middle(p), fp.middle(q)) < 45:
                near = min(near, min(
                    math.dist(a, b) for a in fp._sampled(p, 1.0)
                    for b in fp._sampled(q, 1.0)))
    check("%s: %d cells, never nearer than the web" % (pattern, len(got)),
          near > 1.98 and all(fp.area(p) > 0 for p in got), near)
check("the same number lays out the same cells", fp.cells(
    "voronoi", (0, 50, 0, 50), 8, 2, 0, 4) == fp.cells(
        "voronoi", (0, 50, 0, 50), 8, 2, 0, 4) != fp.cells(
            "voronoi", (0, 50, 0, 50), 8, 2, 0, 5))

print("on parts")
ws = Workspace()
B = ops.OPS["build"]


def part(steps):
    h = ops.OPS["new_document"](ws, type="part")["doc"]
    r = B(ws, doc=h, ops=steps)
    assert r["ok"], r
    return h, ws.get(h).document


def tube(cut=False, wall=3):
    rings = [{"circle": {"center": [0, 0], "diameter": 40}}]
    if wall:
        rings.append({"circle": {"center": [0, 0],
                                 "diameter": 40 - 2 * wall}})
    steps = [{"op": "sketch", "id": "s", "plane": "XY", "entities": rings},
             {"op": "extrude", "id": "e", "sketch": "$s", "distance": 40}]
    if cut:
        steps += [{"op": "sketch", "id": "h", "plane": "YZ", "entities": [
            {"circle": {"center": [0, 20], "diameter": 20}}]},
            {"op": "extrude", "sketch": "$h", "distance": 60,
             "operation": "cut"}]
    return part(steps)


def outside(shape):
    return max((f for f in kernel.faces(shape) if not fp.Chart(f).flat),
               key=kernel.face_area)


def add(doc, face, **values):
    f = fp.FacePatternFeature()
    for k, v in values.items():
        setattr(f, k, v)
    f.refs.capture_from(doc.shape, "face", [face])
    before = kernel.volume(doc.shape)
    doc.add_feature(f)
    doc.rebuild()
    good = not f.error and kernel.is_valid(doc.shape) \
        and len(kernel.explore(doc.shape, SOLID)) == 1
    return f, before, kernel.volume(doc.shape), good


from OCP.TopAbs import TopAbs_SOLID as SOLID  # noqa: E402

for mode, less in (("through", True), ("recess", True), ("raise", False),
                   ("ribs", False)):
    _h, d = tube()
    f, was, now, good = add(d, outside(d.shape), mode=mode, cell="9")
    check("a tube, %s: one sound solid" % mode, good and (now < was) == less
          and f.count > 20, (f.error, was, now, f.count))
    if mode == "through":
        # the far wall is not touched and the bore stays: a ray out from
        # the axis goes through a hole once
        box = kernel.bounding_box(d.shape)
        check("inside its own walls", abs(box[3] - 20) < 1e-3, box)
        again = d.to_dict()
        from inventcraft.core.document import Document
        e = Document()
        e.load_dict(again)
        e.rebuild()
        check("opened again the same", abs(kernel.volume(e.shape) - now)
              < 1e-3)
_h, d = tube(cut=True)
face = outside(d.shape)
f, was, now, good = add(d, face, cell="6", margin="2")
check("a hole across the seam is kept clear of", good and now < was,
      f.error)
_h, d = tube(wall=0)
f, was, now, good = add(d, outside(d.shape), cell="9")
check("a solid bar has no wall to go through, and says so",
      "solid" in str(f.error), f.error)
f, was, now, good = add(d, outside(d.shape), cell="9", angle="30",
                        mode="recess")
check("round a whole tube it cannot be turned, and says so",
      "angle" in str(f.error), f.error)

plate, d = part([{"op": "sketch", "id": "s", "plane": "XY", "entities": [
    {"rect": {"center": [0, 0], "size": [80, 50]}},
    {"circle": {"center": [10, 5], "diameter": 12}}]},
    {"op": "extrude", "id": "e", "sketch": "$s", "distance": 4}])
top = max(kernel.faces(d.shape), key=lambda f: kernel.shape_centre(f)[2])
f, was, now, good = add(d, top, pattern="voronoi", corner="1", margin="3",
                        angle="20")
check("a plate with a hole, turned and rounded", good and now < 0.75 * was,
      (f.error, was, now))
full = f.count
f.partial = False
d.rebuild()
check("whole cells only are fewer", 0 < f.count < full, (f.count, full))

print("an agent's")
h = ops.OPS["new_document"](ws, type="part")["doc"]
r = B(ws, doc=h, ops=[
    {"op": "sketch", "id": "s", "plane": "XY", "entities": [
        {"circle": {"center": [0, 0], "diameter": 40}},
        {"circle": {"center": [0, 0], "diameter": 34}}]},
    {"op": "extrude", "id": "e", "sketch": "$s", "distance": 40},
    {"op": "face_pattern", "refs": {"faces": {"kind": "cylinder",
                                               "largest": True}},
     "pattern": "circle", "mode": "through", "cell": 6, "web": 2}])
check("built with face_pattern", r["ok"]
      and r["after"]["volume"] < 0.9 * math.pi * (400 - 289) * 40, r)

print("the window")
from PySide6 import QtWidgets  # noqa: E402
from inventcraft.ui.main_window import MainWindow  # noqa: E402
from inventcraft.ui import dialogs  # noqa: E402
app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
win = MainWindow()
win.resize(1500, 900)
win.show()
words = {b.text().replace("\n", " ").strip() for b in
         win.findChildren(QtWidgets.QAbstractButton)}
check("a button for it", "Face Pattern" in words)
src = os.path.join(os.path.dirname(os.path.abspath(__file__)))
import tempfile  # noqa: E402
path = os.path.join(tempfile.mkdtemp(), "Lamp.icpart")
ws.get(h).document.save(path)
win.open_path(path)
app.processEvents()
feature = [x for x in win.document.features
           if x.type_name == "face_pattern"][0]
win.edit_feature(feature.id)
app.processEvents()
dlg = [w for w in (win._active_dialog,)
       if isinstance(w, dialogs.FacePatternDialog)]
check("editing opens its dialog", bool(dlg))
if dlg:
    w = dlg[0].widgets
    check("only what counts can be typed", not w["depth"][0].isEnabled()
          and not w["seed"][0].isEnabled())
    w["pattern"][0].setCurrentIndex(w["pattern"][0].findData("voronoi"))
    w["mode"][0].setCurrentIndex(w["mode"][0].findData("recess"))
    app.processEvents()
    check("and follows what is chosen", w["depth"][0].isEnabled()
          and w["seed"][0].isEnabled())
    if os.environ.get("IC_SHOT"):
        dlg[0].grab().save(os.environ["IC_SHOT"] + ".dlg.png")
        dlg[0].accept()
        win.viewport.fit_all()
        win.viewport.grab_image(os.environ["IC_SHOT"])

print()
print("FAILED: %s" % FAILS if FAILS else "ALL PASSED")
sys.stdout.flush()
os._exit(1 if FAILS else 0)
