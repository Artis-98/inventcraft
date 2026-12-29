"""The Hole goes where the face is clicked, as in Inventor, not in its middle.

Every further click on the face is one more hole, close to the middle of a
round edge it goes there, and undo takes the clicks back one at a time.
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
    HoleFeature, PrimitiveFeature, SketchFeature, plane_from_face)

FAILS = []
WORK = tempfile.mkdtemp(prefix="ic_hole_click_")


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + ascii(extra)) if extra != "" and not cond else ""),
          flush=True)
    if not cond:
        FAILS.append(name)


doc = Document()
box = PrimitiveFeature()
box.kind, box.a, box.b, box.c = "box", "100", "60", "10"
box.origin = [-50, -30, 0]
doc.add_feature(box)
post = PrimitiveFeature(name="Post")
post.kind, post.a, post.b = "cylinder", "15", "20"
post.origin = [30, 0, 0]
doc.add_feature(post)
doc.rebuild()
path = os.path.join(WORK, "plate.icpart")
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
vp = win.viewport


def click(p):
    """A press on the view where the point ``p`` of the part is seen."""
    x, y = vp.project(p)
    at = QtCore.QPointF(x, y)
    for kind in (QtCore.QEvent.MouseButtonPress,
                 QtCore.QEvent.MouseButtonRelease):
        win._active_dialog.eventFilter(vp, QtGui.QMouseEvent(
            kind, at, at, QtCore.Qt.LeftButton, QtCore.Qt.LeftButton,
            QtCore.Qt.NoModifier))
    settle(150)


def holes(hole=None):
    """Where the Hole drills, in the part."""
    hole = hole or win._active_dialog.feature
    own = d.feature(hole.sketch_id)
    if own is None:
        return []
    return [own.sketch.plane.to_3d(own.sketch.points[p].x,
                                   own.sketch.points[p].y)
            for p in hole.centres(own.sketch)]


def close(a, b, tol=0.6):
    # a pixel of the view is about a quarter of a millimetre here
    return len(a) == len(b) and all(
        math.dist(p, q) < tol for p, q in zip(a, b))


names = [f.name for f in d.features]
steps = len(d._undo) if hasattr(d, "_undo") else 0
real = vp.selected_faces
vp.selected_faces = lambda: []
win.new_feature(HoleFeature)
settle(300)
dialog = win._active_dialog
A, B, C = (-35.0, 12.0, 10.0), (-10.0, -15.0, 10.0), (5.0, 20.0, 10.0)
check("before the first click it asks for one, and has not failed",
      dialog.waiting() and dialog.status.text().startswith("Pick the flat")
      and not dialog.ok_button.isEnabled(), dialog.status.text())
print("clicks on the face")
click(A)
check("the hole is where the click was", close(holes(), [A]), holes())
click(B)
click(C)
check("two more clicks, two more holes", close(holes(), [A, B, C]), holes())
check("and the part has them", len([f for f in kernel.faces(d.shape)
                                    if plane_from_face(f) is None]) == 4)
told, below = dialog.centres_label, dialog.sketch
check("what the window says stands clear of the row below",
      told.height() >= told.heightForWidth(told.width())
      and told.geometry().bottom() < below.geometry().top(),
      (told.geometry(), below.geometry()))
print("a click on the very edge")
real_spot, count = win.hole_spot, len(dialog._clicks)
x0, y0 = vp.project((-50.0, 0.0, 10.0))
beside = [(x, y) for y in range(int(y0) - 3, int(y0) + 4)
          for x in range(int(x0) - 6, int(x0) + 7)
          for f in [win.hole_face_at(x, y)]
          if f is not None and dialog._same_face(f)
          and win.hole_spot(f, x, y) is None]
print("  pixels there with the face and no spot: %d" % len(beside))
win.hole_spot = lambda face, x, y: None
click((-30.0, -20.0, 10.0))
win.hole_spot = real_spot
check("the face without a spot on it: the holes stay",
      close(holes(), [A, B, C]), holes())
check("and there is nothing to undo", len(dialog._clicks) == count)
print("undo, a click at a time")
win.undo()
settle(200)
check("the last hole goes", close(holes(), [A, B]), holes())
click(A)
check("a click on a hole's point leaves it out", close(holes(), [B]), holes())
win.undo()
settle(200)
check("undo brings it back", close(holes(), [A, B]), holes())
click((0.0, -30.0, 5.0))
side = holes()
check("another face: it starts there", len(side) == 1
      and abs(side[0][1] + 30) < 1e-6, side)
win.undo()
settle(200)
check("undo: back on the first", close(holes(), [A, B]), holes())
win.undo()
win.undo()
settle(200)
check("and it asks again", dialog.status.text().startswith("Pick the flat"),
      dialog.status.text())
check("undo to none", holes() == [] and win._active_dialog is dialog
      and "face" in dialog.centres_label.text(), holes())
win.undo()
settle(100)
check("and no further", win._active_dialog is dialog
      and dialog.feature in d.features)

print("close to the middle of a round edge")
click((30.4, 0.3, 20.0))
check("it goes there", close(holes(), [(30.0, 0.0, 20.0)], 1e-6), holes())
win._on_escape()
settle(300)
check("Esc leaves nothing", win._active_dialog is None
      and [f.name for f in d.features] == names, [f.name for f in d.features])

print("a face picked before Hole")
top = next(f for f in kernel.faces(d.shape) if plane_from_face(f) is not None
           and abs(kernel.shape_centre(f)[2] - 10.0) < 1e-6)
vp.selected_faces = lambda: [top]
win.new_feature(HoleFeature)
vp.selected_faces = real
settle(300)
check("starts in its middle", len(holes()) == 1, holes())
click(B)
check("and the first click puts it where it is wanted",
      close(holes(), [B]), holes())
click(A)
win._active_dialog.commit()
settle(400)
hole = next(f for f in d.features if isinstance(f, HoleFeature))
check("OK keeps both", close(holes(hole), [B, A]), holes(hole))
out = os.path.join(WORK, "out.icpart")
d.save(out)
again = Document.load(out)
again.rebuild()
check("the file gives the same part",
      abs(kernel.volume(again.shape) - kernel.volume(d.shape)) < 1e-6)
win.undo()
settle(300)
check("one undo takes the whole Hole", [f.name for f in d.features] == names,
      [f.name for f in d.features])
win.redo()
settle(300)
check("redo brings it", sum(isinstance(f, HoleFeature)
                            for f in d.features) == 1)
print("dimensioned to an edge afterwards")
hole = next(f for f in d.features if isinstance(f, HoleFeature))
own = d.feature(hole.sketch_id)
win.edit_feature(own.id)
settle(300)
editor = win.editor
edge = next(e for e in kernel.edges(d.shape) if math.dist(
    kernel.shape_centre(e), (-50.0, 0.0, 10.0)) < 1e-6)
made = editor.project_one(edge, body=d.shape)
check("an edge is projected into its sketch", made == 1, made)
sketch = editor.sketch
ends = next(e.points for e in sketch.entities.values()
            if e.kind == "line")
pid = next(p for p in hole.centres(sketch))
sketch.add_constraint("distance_pl", [pid, ends[0], ends[1]], [], 30.0, "30")
win.finish_sketch()
settle(300)
check("30 from the left edge", abs(holes(hole)[0][0] + 20.0) < 1e-4,
      holes(hole))
plate = d.features[0]
plate.a, plate.origin = "120", [-70, -30, 0]
win.rebuild()
settle(300)
check("and still 30 when the plate grows there",
      abs(holes(hole)[0][0] + 40.0) < 1e-4, holes(hole))
win.document.modified = False
win.close()

print("FAILED: %s" % FAILS if FAILS else "ALL PASSED")
sys.stdout.flush()
os._exit(1 if FAILS else 0)
