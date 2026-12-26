"""Rotate at Angle: the view turned by an exact amount at each press.

Under the navigation bar's Orbit, as in Inventor: an increment, an arrow
for each way to turn, and Cancel to have the view back as it was.
"""

from __future__ import annotations

from PySide6 import QtCore, QtGui, QtWidgets

from .theme import C


def _turn_icon(kind: str, size: int = 22) -> QtGui.QIcon:
    """An arrow up, or one round, turned to point the way ``kind`` goes."""
    ratio = 2.0
    picture = QtGui.QPixmap(int(size * ratio), int(size * ratio))
    picture.setDevicePixelRatio(ratio)
    picture.fill(QtCore.Qt.transparent)
    p = QtGui.QPainter(picture)
    p.setRenderHint(QtGui.QPainter.Antialiasing)
    p.translate(size / 2.0, size / 2.0)
    pen = QtGui.QPen(QtGui.QColor(C.text), 1.8)
    pen.setCapStyle(QtCore.Qt.RoundCap)
    p.setPen(pen)
    head = QtGui.QPolygonF([QtCore.QPointF(-4.0, 0.0),
                            QtCore.QPointF(4.0, 0.0),
                            QtCore.QPointF(0.0, -5.0)])
    if kind.startswith("roll"):
        if kind == "roll_cw":
            p.scale(-1.0, 1.0)
        r = 6.5
        # over the top, from the right round to the left
        p.drawArc(QtCore.QRectF(-r, -r + 2.0, 2 * r, 2 * r),
                  -20 * 16, 200 * 16)
        p.translate(-r, 2.0)
        p.rotate(180.0)
    else:
        p.rotate({"up": 0, "right": 90, "down": 180, "left": 270}[kind])
        p.drawLine(QtCore.QPointF(0.0, 7.0), QtCore.QPointF(0.0, -1.0))
        p.translate(0.0, -2.0)
    p.setPen(QtCore.Qt.NoPen)
    p.setBrush(QtGui.QColor(C.text))
    p.drawPolygon(head)
    p.end()
    return QtGui.QIcon(picture)


class RotateAtAngle(QtWidgets.QDialog):
    """The view turned by the increment, about the middle of the model."""

    # what each arrow says, and where it is
    WAYS = (("roll_ccw", "Roll anticlockwise", 0, 0),
            ("up", "Rotate up", 0, 1),
            ("roll_cw", "Roll clockwise", 0, 2),
            ("left", "Rotate left", 1, 0),
            ("down", "Rotate down", 1, 1),
            ("right", "Rotate right", 1, 2))

    def __init__(self, viewport, parent=None) -> None:
        super().__init__(parent or viewport)
        self.viewport = viewport
        self._before = viewport.camera_state()
        self.setWindowTitle("Rotate at Angle")
        self.setWindowFlags(QtCore.Qt.Tool | QtCore.Qt.WindowTitleHint
                            | QtCore.Qt.WindowCloseButtonHint)
        self.setAttribute(QtCore.Qt.WA_DeleteOnClose)

        root = QtWidgets.QVBoxLayout(self)
        root.setContentsMargins(12, 10, 12, 10)
        root.setSpacing(10)
        row = QtWidgets.QHBoxLayout()
        row.addWidget(QtWidgets.QLabel("Increment"))
        self.angle = QtWidgets.QDoubleSpinBox()
        self.angle.setRange(0.1, 180.0)
        self.angle.setDecimals(1)
        self.angle.setSingleStep(5.0)
        self.angle.setSuffix("°")
        self.angle.setValue(15.0)
        row.addWidget(self.angle, 1)
        root.addLayout(row)

        grid = QtWidgets.QGridLayout()
        grid.setSpacing(4)
        self.ways = {}
        for kind, tip, line, column in self.WAYS:
            button = QtWidgets.QToolButton()
            button.setIcon(_turn_icon(kind))
            button.setIconSize(QtCore.QSize(22, 22))
            button.setFixedSize(38, 34)
            button.setToolTip(tip)
            button.setAutoRepeat(True)
            button.clicked.connect(
                lambda _=False, k=kind: self.viewport.turn_view(
                    k, self.angle.value()))
            grid.addWidget(button, line, column)
            self.ways[kind] = button
        middle = QtWidgets.QHBoxLayout()
        middle.addStretch(1)
        middle.addLayout(grid)
        middle.addStretch(1)
        root.addLayout(middle)

        ends = QtWidgets.QHBoxLayout()
        ends.setSpacing(6)
        for text, does in (("Reset", self.put_back), ("OK", self.accept),
                           ("Cancel", self.reject)):
            button = QtWidgets.QPushButton(text)
            button.setAutoDefault(False)
            button.clicked.connect(lambda _=False, f=does: f())
            ends.addWidget(button)
        root.addLayout(ends)

    def put_back(self) -> None:
        """The view as it was when this was opened."""
        if self._before is not None:
            self.viewport.restore_camera(self._before)

    def reject(self) -> None:
        self.put_back()
        super().reject()
