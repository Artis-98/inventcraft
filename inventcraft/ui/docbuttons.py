"""The open document's own buttons, in the top right corner of its view.

Inventor keeps them there, under the ribbon: put this document aside, or
close it.  The window's own, further up, are the whole program's.
"""

from __future__ import annotations

from PySide6 import QtCore, QtGui, QtWidgets

from .theme import C


class _Sign(QtWidgets.QAbstractButton):
    """A dash or a cross in thin lines, on a patch of its own when the
    pointer is on it."""

    def __init__(self, cross: bool, parent=None) -> None:
        super().__init__(parent)
        self.cross = cross
        self.setFixedSize(26, 20)
        self.setFocusPolicy(QtCore.Qt.NoFocus)
        self.setCursor(QtCore.Qt.ArrowCursor)
        self.setAttribute(QtCore.Qt.WA_Hover)

    def paintEvent(self, _event) -> None:                   # noqa: N802
        p = QtGui.QPainter(self)
        hot = self.underMouse()
        if hot:
            p.fillRect(self.rect(), QtGui.QColor(
                C.error if self.cross else C.border_light))
        p.setRenderHint(QtGui.QPainter.Antialiasing, self.cross)
        p.setPen(QtGui.QPen(QtGui.QColor(
            "#ffffff" if hot and self.cross else C.text), 1.4))
        x, y = self.width() / 2.0, self.height() / 2.0
        if self.cross:
            p.drawLine(QtCore.QPointF(x - 4, y - 4), QtCore.QPointF(x + 4, y + 4))
            p.drawLine(QtCore.QPointF(x - 4, y + 4), QtCore.QPointF(x + 4, y - 4))
        else:
            p.drawLine(QtCore.QPointF(x - 4, y + 4), QtCore.QPointF(x + 4, y + 4))


class DocumentButtons(QtWidgets.QWidget):
    """Laid over the corner of the pages, whichever document is shown."""

    aside_requested = QtCore.Signal()
    close_requested = QtCore.Signal()

    def __init__(self, over: QtWidgets.QWidget) -> None:
        super().__init__(over)
        self._over = over
        # a window of its own, or the 3D view, which is one, covers it
        self.setAttribute(QtCore.Qt.WA_DontCreateNativeAncestors)
        self.setAttribute(QtCore.Qt.WA_NativeWindow)
        row = QtWidgets.QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(0)
        self.aside = _Sign(False, self)
        self.aside.setToolTip(
            "Set the document aside: it stays open in its tab")
        self.aside.clicked.connect(lambda: self.aside_requested.emit())
        self.close_sign = _Sign(True, self)
        self.close_sign.setToolTip("Close the document")
        self.close_sign.clicked.connect(lambda: self.close_requested.emit())
        row.addWidget(self.aside)
        row.addWidget(self.close_sign)
        self.setFixedSize(self.sizeHint())
        over.installEventFilter(self)
        self.hide()

    def show_over(self, wanted: bool) -> None:
        """There with a document in front, gone with none."""
        self.setVisible(wanted)
        self._place()

    def _place(self) -> None:
        self.move(self._over.width() - self.width(), 0)
        self.raise_()

    def eventFilter(self, watched, event) -> bool:          # noqa: N802
        if watched is self._over and event.type() == QtCore.QEvent.Resize:
            self._place()
        return False

    def paintEvent(self, _event) -> None:                   # noqa: N802
        # the colour the view behind has at its very top
        top = C.bg_top
        colour = QtGui.QColor.fromRgbF(*(
            12.92 * c if c <= 0.0031308 else 1.055 * c ** (1 / 2.4) - 0.055
            for c in (max(0.0, min(1.0, float(v))) for v in top)))
        QtGui.QPainter(self).fillRect(self.rect(), colour)
