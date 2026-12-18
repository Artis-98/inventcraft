"""Hole on a picked face makes a sketch of its own (GitHub #76).

A plate with a cylinder extruded from a sketch on its top: Hole with the
cylinder's top face picked used to take the newest sketch, the cylinder's,
which then belonged to both features and stood alone in the tree, green,
ahead of the extrusion. Now the Hole gets its own sketch on that face with
a point at the middle of the round face, and the cylinder keeps its own.
With nothing picked, Hole takes the newest sketch nothing uses yet.
"""
import math
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402,F401

from PySide6 import QtCore, QtGui, QtWidgets  # noqa: E402

from inventcraft.core import kernel  # noqa: E402
from inventcraft.core.document import Document  # noqa: E402
from inventcraft.core.features import (  # noqa: E402
    JOIN, ExtrudeFeature, HoleFeature, PrimitiveFeature, ProfileSelection,
    SketchFeature, plane_from_face)
from inventcraft.core.sketch import Sketch, SketchPlane  # noqa: E402

FAILS = []
WORK = tempfile.mkdtemp(prefix="ic_hole_face_")


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if extra and not cond else ""))
    if not cond:
        FAILS.append(name)


doc = Document()
box = PrimitiveFeature()
box.kind, box.a, box.b, box.c = "box", "100", "60", "10"
box.origin = [-50, -30, 0]
doc.add_feature(box)
ring = SketchFeature(name="Sketch1")
ring.sketch = Sketch(SketchPlane((0.0, 0.0, 10.0)), "Sketch1")
ring.sketch.add_circle((0.0, 0.0), 20.0)
doc.add_feature(ring)
boss = ExtrudeFeature(name="Extrude1")
boss.sketch_id, boss.distance, boss.operation = ring.id, "20", JOIN
doc.add_feature(boss)
doc.rebuild()
path = os.path.join(WORK, "boss.icpart")
doc.save(path)

from inventcraft.ui.main_window import MainWindow  # noqa: E402

app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)


def settle(ms=300):
    end = QtCore.QTime.currentTime().addMSecs(ms)
    while QtCore.QTime.currentTime() < end:
        app.processEvents()


win = MainWindow()
win.resize(1400, 900)
win.show()
win.open_path(path)
settle(800)
d = win.document
top = next(f for f in kernel.faces(d.shape)
           if plane_from_face(f) is not None
           and abs(kernel.shape_centre(f)[2] - 30.0) < 1e-6)
real = win.viewport.selected_faces
win.viewport.selected_faces = lambda: [top]
win.new_feature(HoleFeature)
win.viewport.selected_faces = real
settle(400)
dialog = win._active_dialog
hole = dialog.feature
own = d.feature(hole.sketch_id)
check("the Hole has a sketch of its own, not the cylinder's",
      own is not None and own.id != ring.id, hole.sketch_id)
if own is not None:
    pts = [p for p in own.sketch.points.values() if not p.origin]
    at = own.sketch.plane.to_3d(pts[0].x, pts[0].y) if pts else None
    check("with one point, in the middle of the round face",
          len(pts) == 1 and math.dist(at, (0.0, 0.0, 30.0)) < 1e-6, at)
    check("on the face, just before the Hole",
          d.index_of(own.id) == d.index_of(hole.id) - 1
          and abs(own.sketch.plane.origin[2] - 30.0) < 1e-6
          or abs(own.sketch.plane.distance_to((0.0, 0.0, 30.0))) < 1e-6)
dialog.diameter.setText("12") if hasattr(dialog.diameter, "setText") \
    else None
dialog.commit()
settle(500)
check("the cylinder keeps its own sketch alone",
      [f.name for f in d.features if getattr(f, "sketch_id", 0) == ring.id]
      == ["Extrude1"])
volume = kernel.volume(d.shape)
full = 100 * 60 * 10 + math.pi * 400 * 20
check("and the hole is cut down the middle of the cylinder",
      volume < full - 1.0, (volume, full))
top_rows = [win.browser.topLevelItem(0).child(i).text(0)
            for i in range(win.browser.topLevelItem(0).childCount())]
check("no sketch stands alone in the tree", not any(
    t.startswith("Sketch") for t in top_rows), top_rows)

print("Hole first, then the face (GitHub #76, second report)")
win2 = MainWindow()
win2.resize(1400, 900)
win2.show()
win2.open_path(path)
settle(800)
d2 = win2.document
ring2 = next(f for f in d2.features if f.name == "Sketch1")
faces2 = [f for f in kernel.faces(d2.shape) if plane_from_face(f) is not None]
top2 = next(f for f in faces2 if abs(kernel.shape_centre(f)[2] - 30.0) < 1e-6)
plate2 = next(f for f in faces2 if abs(kernel.shape_centre(f)[2] - 10.0) < 1e-6)
win2.viewport.selected_faces = lambda: []
win2.new_feature(HoleFeature)
settle(400)
dlg = win2._active_dialog
hole2 = dlg.feature
check("with no free sketch it borrows none, the cylinder's least of all",
      hole2.sketch_id == 0 and dlg.sketch.currentIndex() == -1,
      (hole2.sketch_id, dlg.sketch.currentIndex()))
check("and asks for a face", "face" in dlg.centres_label.text(),
      dlg.centres_label.text())
sx, sy = win2.viewport.project((10.0, 0.0, 30.0))
hit = win2.hole_face_at(int(round(sx)), int(round(sy)))
check("the face under the pointer is found by a ray",
      hit is not None and abs(kernel.shape_centre(hit)[2] - 30.0) < 1e-6,
      None if hit is None else kernel.shape_centre(hit))
win2.hole_face_at = lambda x, y: top2
ev = QtGui.QMouseEvent(QtCore.QEvent.MouseButtonPress, QtCore.QPointF(5, 5),
                       QtCore.QPointF(5, 5), QtCore.Qt.LeftButton,
                       QtCore.Qt.LeftButton, QtCore.Qt.NoModifier)
check("a click on a face is taken by the Hole",
      dlg.eventFilter(win2.viewport, ev) is True)
settle(300)
own2 = d2.feature(hole2.sketch_id)
check("which then has a sketch of its own on that face",
      own2 is not None and own2.id != ring2.id
      and d2.index_of(own2.id) == d2.index_of(hole2.id) - 1,
      hole2.sketch_id)
check("shown in the dialog", int(dlg.sketch.currentData() or 0) == hole2.sketch_id)
first = hole2.sketch_id
win2.hole_face_at = lambda x, y: plate2
dlg.eventFilter(win2.viewport, ev)
settle(300)
check("another face moves it there, the first sketch gone",
      d2.feature(first) is None and hole2.sketch_id not in (0, first)
      and abs(d2.feature(hole2.sketch_id).sketch.plane.distance_to(
          (0.0, 0.0, 10.0))) < 1e-6
      if hasattr(d2.feature(hole2.sketch_id).sketch.plane, "distance_to")
      else d2.feature(first) is None, hole2.sketch_id)
win2.hole_face_at = lambda x, y: top2
dlg.eventFilter(win2.viewport, ev)
settle(300)
dlg.commit()
settle(500)
check("the cylinder keeps its own sketch alone here too",
      [f.name for f in d2.features if getattr(f, "sketch_id", 0) == ring2.id]
      == ["Extrude1"])
check("and the hole is cut", kernel.volume(d2.shape) < full - 1.0)
rows2 = [win2.browser.topLevelItem(0).child(i).text(0)
         for i in range(win2.browser.topLevelItem(0).childCount())]
check("no sketch stands alone in the tree", not any(
    t.startswith("Sketch") for t in rows2), rows2)
sketches_before = len(d2.sketch_features())
win2.new_feature(HoleFeature)
settle(300)
win2._active_dialog.cancel()
settle(300)
check("cancelling an empty Hole leaves nothing behind",
      len(d2.sketch_features()) == sketches_before
      and sum(isinstance(f, HoleFeature) for f in d2.features) == 1,
      [f.name for f in d2.features])
win2.close()

print("with nothing picked")
loose = SketchFeature(name="Points")
loose.sketch = Sketch(SketchPlane((0.0, 0.0, 10.0)), "Points")
loose.sketch.add_point(35.0, 20.0)
d.add_feature(loose)
d.add_feature(SketchFeature(name="Unused"), d.index_of(loose.id))
d.rebuild()
win.viewport.selected_faces = lambda: []
win.new_feature(HoleFeature)
win.viewport.selected_faces = real
settle(300)
check("it takes the newest sketch nothing uses yet",
      win._active_dialog.feature.sketch_id == loose.id,
      win._active_dialog.feature.sketch_id)
win._active_dialog.reject()
settle(200)

print()
print("FAILED: %s" % FAILS if FAILS else "ALL PASSED")
sys.exit(1 if FAILS else 0)
