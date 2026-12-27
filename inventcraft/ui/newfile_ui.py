"""The basic side of Create New File: a part, an assembly or a drawing,
each a card, and the two choices under them, units and Basic or Advanced.

Most days that is all there is to choose.  Advanced is the Templates
folder, with whatever somebody saved there, as Inventor has it.
"""
from __future__ import annotations

from typing import List

from PySide6 import QtCore, QtGui, QtWidgets

from ..core import fileformat
from . import i18n, icons
from .ribbon import RibbonButton
from .theme import C

CARDS = (
    (fileformat.PART, "doc_part", "Part",
     "One piece, from sketches and features"),
    (fileformat.ASSEMBLY, "doc_assembly", "Assembly", "Parts put together"),
    (fileformat.DRAWING, "doc_drawing", "Drawing",
     "Views and dimensions on a sheet"),
)
PICTURE = 88


class Either(QtWidgets.QWidget):
    """One of two, side by side and both in sight, the one that holds
    filled in."""

    chosen = QtCore.Signal(str)

    def __init__(self, options, value: str, parent=None) -> None:
        """``options`` is (key, words, tip) twice."""
        super().__init__(parent)
        line = QtWidgets.QHBoxLayout(self)
        line.setContentsMargins(0, 0, 0, 0)
        line.setSpacing(0)
        self.buttons = {}
        for key, words, tip in options:
            half = _Half(words, first=not self.buttons, parent=self)
            half.setToolTip(tip)
            half.setChecked(key == value)
            half.clicked.connect(lambda _=False, k=key: self.chosen.emit(k))
            line.addWidget(half)
            self.buttons[key] = half

    def value(self) -> str:
        return next(k for k, b in self.buttons.items() if b.isChecked())


class _Half(QtWidgets.QAbstractButton):
    def __init__(self, words: str, first: bool, parent) -> None:
        super().__init__(parent)
        self.first = first
        # "Basic" is a dimension's too, and another word there
        here = i18n.placed(words, " (new)")
        self.setText(here if here != words else i18n.tr(words))
        self.setAccessibleName(self.text())
        self.setCheckable(True)
        self.setAutoExclusive(True)
        self.setAttribute(QtCore.Qt.WA_Hover)
        self.setCursor(QtCore.Qt.PointingHandCursor)

    def sizeHint(self) -> QtCore.QSize:
        words = self.fontMetrics().horizontalAdvance(self.text())
        return QtCore.QSize(words + 26, self.fontMetrics().height() + 12)

    minimumSizeHint = sizeHint

    def paintEvent(self, _event) -> None:
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.Antialiasing)
        on = self.isChecked()
        # the round end is past the edge where the other half begins
        box = QtCore.QRectF(self.rect()).adjusted(
            0.75, 0.75, -0.75, -0.75)
        whole = QtCore.QRectF(box)
        if self.first:
            whole.setRight(whole.right() + 10)
        else:
            whole.setLeft(whole.left() - 10)
        p.setPen(QtGui.QPen(QtGui.QColor(
            C.accent if self.hasFocus() else C.border_light), 1.0))
        p.setBrush(QtGui.QColor(
            C.accent if on else
            C.accent_soft if self.underMouse() else C.panel_alt))
        p.drawRoundedRect(whole, 5, 5)
        p.setPen(QtGui.QColor(C.on_accent if on else C.text))
        p.drawText(self.rect(), QtCore.Qt.AlignCenter, self.text())


class Card(QtWidgets.QAbstractButton):
    """A kind of document, in two parts as the ribbon's buttons that keep
    others: its picture, its name and what it is, to pick it, and at the
    foot the template it starts from, with an arrow for the others."""

    opened = QtCore.Signal()
    # its foot pressed, for the templates there are
    choosing = QtCore.Signal(object)

    def __init__(self, kind: str, picture: str, text: str, about: str,
                 parent=None) -> None:
        super().__init__(parent)
        self.kind, self.picture = kind, picture
        self.about = i18n.tr(about)
        self.setText(i18n.tr(text))
        self.setAccessibleName(self.text())
        self.setAccessibleDescription(self.about)
        self.setCheckable(True)
        self.setAutoExclusive(True)
        self.setAttribute(QtCore.Qt.WA_Hover)
        self.setCursor(QtCore.Qt.PointingHandCursor)
        self.setMinimumSize(200, 260)
        self.setSizePolicy(QtWidgets.QSizePolicy.Expanding,
                           QtWidgets.QSizePolicy.Expanding)
        self.template = ""
        self.foot = _Foot(self)
        self.foot.clicked.connect(self._choose)

    def _choose(self) -> None:
        self.setChecked(True)
        self.choosing.emit(self)

    def show_template(self, name: str) -> None:
        self.template = name
        self.foot.setAccessibleName(name)
        self.foot.update()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self.foot.setGeometry(0, self.height() - _Foot.HIGH,
                              self.width(), _Foot.HIGH)

    def mouseDoubleClickEvent(self, event) -> None:
        super().mouseDoubleClickEvent(event)
        if event.button() == QtCore.Qt.LeftButton:
            self.opened.emit()

    def paint_part(self, p: QtGui.QPainter, part: QtCore.QRect,
                   lit: bool) -> None:
        """The card's own shape, as much of it as is in ``part``."""
        on = self.isChecked()
        p.save()
        p.setClipRect(part)
        p.setPen(QtGui.QPen(QtGui.QColor(
            C.accent if on else C.border_light), 2.0 if on else 1.0))
        p.setBrush(QtGui.QColor(C.accent_soft if on else C.panel))
        shape = QtCore.QRectF(self.rect()).adjusted(1.5, 1.5, -1.5, -1.5)
        p.drawRoundedRect(shape, 6, 6)
        if lit:
            glow = QtGui.QColor(C.text)
            glow.setAlphaF(0.10)
            p.setPen(QtCore.Qt.NoPen)
            p.setBrush(glow)
            p.drawRoundedRect(shape, 6, 6)
        p.restore()

    def event(self, event) -> bool:
        # the line between the two is there while the pointer is on either
        if event.type() in (QtCore.QEvent.HoverEnter,
                            QtCore.QEvent.HoverLeave):
            self.foot.update()
        return super().event(event)

    def paintEvent(self, _event) -> None:
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.Antialiasing)
        high = self.height() - _Foot.HIGH
        self.paint_part(p, QtCore.QRect(0, 0, self.width(), high),
                        self.underMouse() and not self.foot.underMouse())
        mark = icons.icon(self.picture, PICTURE).pixmap(
            QtCore.QSize(PICTURE, PICTURE), self.devicePixelRatioF())
        top = max(12, (high - PICTURE - 92) // 2)
        p.drawPixmap((self.width() - PICTURE) // 2, top, mark)
        font = QtGui.QFont(self.font())
        font.setPixelSize(17)
        font.setBold(True)
        p.setFont(font)
        p.setPen(QtGui.QColor(C.text))
        line = QtCore.QRect(8, top + PICTURE + 12, self.width() - 16, 24)
        p.drawText(line, QtCore.Qt.AlignCenter, self.text())
        font.setPixelSize(13)
        font.setBold(False)
        p.setFont(font)
        p.setPen(QtGui.QColor(C.text if self.isChecked() else C.text_dim))
        p.drawText(QtCore.QRect(14, line.bottom() + 6, self.width() - 28, 48),
                   QtCore.Qt.AlignHCenter | QtCore.Qt.AlignTop
                   | QtCore.Qt.TextWordWrap, self.about)


class _Foot(QtWidgets.QAbstractButton):
    """The lower part of a card: the template's name and, under it, the
    ribbon's small arrow."""

    HIGH = 52

    def __init__(self, card: Card) -> None:
        super().__init__(card)
        self.card = card
        self.setAttribute(QtCore.Qt.WA_Hover)
        self.setCursor(QtCore.Qt.PointingHandCursor)
        self.setToolTip("Choose the template it starts from, or load "
                        "another")

    def event(self, event) -> bool:
        if event.type() in (QtCore.QEvent.HoverEnter,
                            QtCore.QEvent.HoverLeave):
            self.card.update()
        return super().event(event)

    def paintEvent(self, _event) -> None:
        card = self.card
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.Antialiasing)
        lit = self.underMouse() or self.hasFocus()
        p.save()
        p.translate(0, -self.y())
        card.paint_part(p, self.geometry(), lit)
        p.restore()
        if lit or card.underMouse():
            p.setPen(QtGui.QPen(QtGui.QColor(
                C.accent if card.isChecked() else C.border_light), 1.0))
            p.drawLine(QtCore.QPointF(2, 0.5),
                       QtCore.QPointF(self.width() - 2, 0.5))
        font = QtGui.QFont(self.font())
        font.setPixelSize(13)
        p.setFont(font)
        p.setPen(QtGui.QColor(C.text))
        words = QtCore.QRect(12, 8, self.width() - 24, 20)
        p.drawText(words, QtCore.Qt.AlignCenter, p.fontMetrics().elidedText(
            card.template, QtCore.Qt.ElideMiddle, words.width()))
        # the ribbon's own arrow, on a card half as big again
        half = 1.5 * RibbonButton.ARROW
        high = 1.5 * RibbonButton.ARROW_HIGH / 2.0
        x, y = self.width() / 2.0, words.bottom() + 9.0
        p.setPen(QtCore.Qt.NoPen)
        p.setBrush(QtGui.QColor(C.text))
        p.drawPolygon(QtGui.QPolygonF([
            QtCore.QPointF(x - half, y - high),
            QtCore.QPointF(x + half, y - high),
            QtCore.QPointF(x, y + high)]))


class Cards(QtWidgets.QWidget):
    """The three side by side."""

    opened = QtCore.Signal()
    choosing = QtCore.Signal(object)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        row = QtWidgets.QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(12)
        self.cards: List[Card] = []
        for each in CARDS:
            card = Card(*each, parent=self)
            card.opened.connect(self.opened)
            card.choosing.connect(self.choosing)
            row.addWidget(card, 1)
            self.cards.append(card)
        self.cards[0].setChecked(True)

    def kind(self) -> str:
        return next(c.kind for c in self.cards if c.isChecked())
