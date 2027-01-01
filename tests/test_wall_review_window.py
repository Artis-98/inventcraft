"""An older extrusion needs review on OK only. Cancel preserves both stacks."""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import harness  # noqa: E402,F401  keeps out of the real settings
from test_wall_review import legacy
from test_wall_pockets import kernel
from PySide6 import QtWidgets
from inventcraft.ui.main_window import MainWindow


def pump():
    for _ in range(6):
        app.processEvents()


def state():
    return list(doc._undo), list(doc._redo), doc.snapshot(), doc.modified


app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
win = MainWindow()
win.show()
path = legacy().save(os.path.join(tempfile.mkdtemp(), "older.icpart"))
assert win.open_path(path)
pump()
doc = win.document
old = kernel.volume(doc.shape)
doc.push_undo()
doc.features[0].name = "Edited"
doc.push_undo()
doc.features[0].name = "Later"
win.undo()
pump()
before = state()
assert before[0] and before[1]
win.edit_feature(doc.features[1].id)
pump()
dialog = win._active_dialog
assert any("Check the edges" in label.text() for label in
           dialog.findChildren(QtWidgets.QLabel) if label.isVisible())
dialog.cancel()
pump()
assert before == state()
print("Cancel preserves Undo and Redo", flush=True)
win.edit_feature(doc.features[1].id)
pump()
win._active_dialog.commit()
pump()
assert doc.features[2].check_wall and not doc.features[2].error
assert doc.features[2].refs.refs[0].centre == (6, 6, 5)
assert doc.features[1].thin_version == 2
assert "Check this step" in str(doc.last_report.warnings)
print("OK flags fillet at (6,6)", flush=True)
win.undo()
pump()
assert abs(kernel.volume(doc.shape)-old) < 1e-6
assert not doc.features[2].check_wall and doc.features[1].thin_version == 1
assert "older version" in str(doc.last_report.warnings)
win.redo()
pump()
assert doc.features[2].check_wall
win.edit_feature(doc.features[2].id)
pump()
win._active_dialog.commit()
pump()
assert not doc.features[2].check_wall
print("Undo restores wall, Redo restores review, fillet OK clears review", flush=True)
os._exit(0)
