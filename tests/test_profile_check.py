"""One accepted repair is one sketch undo step."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import harness  # noqa: F401

from PySide6 import QtCore, QtWidgets
from inventcraft.ui.main_window import MainWindow
from inventcraft.ui.profile_check import ProfileCheck
from inventcraft.core.sketch_review import inspect_profile

app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
win = MainWindow()
win.start_sketch_on_plane("XY")
ed = win.editor
ed.sketch.add_line((0, 0), (10, 0))
ed.sketch.add_line((10, 0.06), (10, 5))
dlg = ProfileCheck(ed)
assert not dlg.apply.isEnabled()
gap = next(row for row in (dlg.table.topLevelItem(i) for i in range(dlg.table.topLevelItemCount()))
           if row.flags() & QtCore.Qt.ItemIsUserCheckable and row.text(0).lower().startswith("gap"))
gap.setCheckState(0, QtCore.Qt.Checked)
assert dlg.apply.isEnabled(), dlg.message.text()
assert inspect_profile(ed.sketch)["fixes"]
dlg.accept()
assert not inspect_profile(ed.sketch)["fixes"]
assert ed.undo()
assert inspect_profile(ed.sketch)["fixes"]
print("PASS profile undo")
