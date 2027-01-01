"""A wall from 0.6.9 that is made the same now keeps what was picked on it:
its thickness can be changed and the fillet goes with it."""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import harness  # noqa: E402,F401  no real settings, no question left open
from PySide6 import QtWidgets
from inventcraft.core import features as F, kernel, sketch as K
from inventcraft.core.document import Document
from inventcraft.ui.main_window import MainWindow


def pump():
    for _ in range(6):
        app.processEvents()


def part(version, thickness):
    doc = Document()
    s = F.SketchFeature()
    s.sketch = K.Sketch(K.STANDARD_PLANES["XY"], "s")
    s.sketch.add_rectangle((0, 0), (60, 40))
    doc.add_feature(s)
    step = F.ExtrudeFeature(distance="20", sketch_id=s.id, thin=True,
                            thickness=thickness, thin_side="one")
    step.thin_version = version
    doc.add_feature(step)
    doc.rebuild()
    t = float(thickness)

    def inner_top(edge):
        x0, y0, z0, x1, y1, _z = kernel.bounding_box(edge)
        return z0 > 19.9 and abs(y0 - t) < .1 and abs(y1 - t) < .1 \
            and x1 - x0 > 20
    found = [e for e in kernel.edges(doc.shape) if inner_top(e)]
    assert len(found) == 1
    fillet = F.FilletFeature(radius="0.5")
    fillet.refs.capture_from(doc.shape, "edge", found)
    doc.add_feature(fillet)
    doc.rebuild()
    assert not doc.last_report.errors
    return doc


app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
want = kernel.volume(part(2, "3").shape)
folder = tempfile.mkdtemp()
path = part(1, "2").save(os.path.join(folder, "older.icpart"))
win = MainWindow()
win.show()
for again in ("first", "saved and opened"):
    assert win.open_path(path)
    pump()
    doc = win.document
    step, fillet = doc.features[1:]
    assert step.thin_version == 1
    win.edit_feature(step.id)
    pump()
    dialog = win._active_dialog
    assert not any("Check the edges" in label.text() for label in
                   dialog.findChildren(QtWidgets.QLabel))
    dialog.thickness.set_text("3")
    dialog.preview()
    pump()
    dialog.commit()
    pump()
    step, fillet = doc.features[1:]
    assert step.thin_version == 2 and step.thickness == "3"
    assert not doc.last_report.errors, doc.last_report.errors
    assert not fillet.check_wall and not doc.last_report.warnings
    assert abs(kernel.volume(doc.shape) - want) < .01
    print("PASS the fillet follows the wall,", again, flush=True)
    while doc.features[1].thin_version != 1:
        win.undo()
        pump()
    doc.save(path)

# not built, so not known to be the same: guarded as before
doc = part(1, "2")
assert not doc.wall_dependents(doc.features[1])
doc.features[1].suppressed = True
assert doc.wall_dependents(doc.features[1])
print("PASS a wall that was not built stays guarded", flush=True)
# Exercise the window's real shutdown instead of tearing down native
# libraries with the viewer still active.
assert win.close()
pump()
assert not win.isVisible()
print("PASS main window closed", flush=True)
