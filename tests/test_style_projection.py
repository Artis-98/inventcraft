"""Styles Editor: a standard that only turns the projection, first angle
or third, is taken on OK.  It was dropped when no style was changed."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ["INVENTCRAFT_NO_WORKERS"] = "1"

import harness  # noqa: E402,F401

from PySide6 import QtWidgets  # noqa: E402

from inventcraft.ui.main_window import MainWindow  # noqa: E402

app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
win = MainWindow()
win.show()
win.new_drawing(prompt=False)


def iso(dialog):
    dialog.standard.setCurrentText("ISO")
    dialog.use_standard()
    dialog.accept()
    return dialog.result()


QtWidgets.QDialog.exec = iso
win.drawing_ui.edit_styles()
win.drawing.standard = "ANSI"           # its styles as ISO has them
win.drawing_ui.edit_styles()
good = win.drawing.standard == "ISO"
print("  %s  first angle is taken  %s" % ("PASS" if good else "FAIL",
                                          win.drawing.standard))
win.drawing.undo()
back = win.drawing.standard == "ANSI"
print("  %s  and one undo takes it back  %s" % (
    "PASS" if back else "FAIL", win.drawing.standard))
win.drawing.modified = False
sys.stdout.flush()
os._exit(0 if good and back else 1)
