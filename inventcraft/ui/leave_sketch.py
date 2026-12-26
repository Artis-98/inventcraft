"""Asked when a document is saved or closed with a sketch being edited.

The part is rolled back to the sketch while it is edited, so the sketch is
finished first, as Inventor has it.  How often to ask is chosen in the same
window.
"""

from __future__ import annotations

from PySide6 import QtCore, QtWidgets

from ..core import prefs as core_prefs

ALWAYS, ONCE, NOT_NOW, NEVER = "always", "once", "session", "never"

# only one sketch is ever open, so once per operation comes to the same as
# always; it is there as it is in Inventor
HOW_OFTEN = ((ALWAYS, "Always show this message"),
             (ONCE, "Prompt only once per operation"),
             (NOT_NOW, "Do not show this message again this session"),
             (NEVER, "Do not show this message again ever"))

# until the program is closed
_quiet = False


def reset() -> None:
    """Ask again in this session.  For tests, and for Preferences."""
    global _quiet
    _quiet = False


class LeaveSketchDialog(QtWidgets.QDialog):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        from .. import APP_NAME
        self.setWindowTitle(APP_NAME)
        root = QtWidgets.QVBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 14)
        root.setSpacing(16)
        top = QtWidgets.QHBoxLayout()
        top.setSpacing(14)
        sign = QtWidgets.QLabel()
        sign.setPixmap(self.style().standardIcon(
            QtWidgets.QStyle.SP_MessageBoxQuestion).pixmap(
                QtCore.QSize(32, 32), self.devicePixelRatioF()))
        top.addWidget(sign, 0, QtCore.Qt.AlignTop)
        words = QtWidgets.QLabel(
            "The document cannot be saved or closed while a sketch is being "
            "edited. Finish the sketch and continue?")
        words.setWordWrap(True)
        words.setMinimumWidth(380)
        top.addWidget(words, 1)
        root.addLayout(top)

        row = QtWidgets.QHBoxLayout()
        row.setSpacing(8)
        self.how_often = QtWidgets.QComboBox()
        for key, text in HOW_OFTEN:
            self.how_often.addItem(text, key)
        row.addWidget(self.how_often)
        row.addSpacing(24)
        row.addStretch(1)
        self.ok = QtWidgets.QPushButton("OK")
        self.ok.setDefault(True)
        self.ok.clicked.connect(self.accept)
        cancel = QtWidgets.QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        for button in (self.ok, cancel):
            button.setMinimumWidth(84)
            row.addWidget(button)
        root.addLayout(row)


def may_leave(parent=None) -> bool:
    """Whether to finish the sketch and go on; asks, unless told not to."""
    global _quiet
    mine = core_prefs.prefs()
    if _quiet or not mine.ask_leaving_sketch:
        return True
    dialog = LeaveSketchDialog(parent)
    if dialog.exec() != QtWidgets.QDialog.Accepted:
        return False
    chosen = dialog.how_often.currentData()
    if chosen == NOT_NOW:
        _quiet = True
    elif chosen == NEVER:
        mine.ask_leaving_sketch = False
        try:
            mine.save()
        except OSError:
            _quiet = True               # it holds for this session at least
    return True
