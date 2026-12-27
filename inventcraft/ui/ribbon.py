"""Inventor-style ribbon: a tab strip over panels of command buttons."""

from __future__ import annotations

import html
import math
import os
from typing import Callable, Dict, List, Optional, Sequence, Tuple

from PySide6 import QtCore, QtGui, QtWidgets

from . import icons
from .theme import C


class _Squeezable:
    """A ribbon button that drops its caption when there is no room for it.

    On a scaled up display the ribbon is wider than the window, the layout
    squeezes the buttons, and Qt cut their captions down to "C...nt" and
    "Di...on", which says nothing.  A button too narrow for its words now
    shows only its icon, and hovering it says what it is.
    """

    # the arrow of a button with a list: half its width, its height, and
    # the gap between it and the caption
    ARROW, ARROW_HIGH, ARROW_GAP = 3.5, 4.0, 5.0

    def squeezed(self) -> bool:
        """Whether the caption would have to be cut short to fit."""
        if self.toolButtonStyle() == QtCore.Qt.ToolButtonIconOnly:
            return False
        return self.width() + 1 < self.sizeHint().width()

    def has_list(self) -> bool:
        """Whether an arrow on it opens a list, the button itself aside."""
        return (self.menu() is not None and self.popupMode()
                == QtWidgets.QToolButton.MenuButtonPopup)

    def _large(self) -> bool:
        return self.objectName() == "RibbonButton"

    def _lines(self) -> List[str]:
        """The caption's lines; a variant with no words of its own leaves
        an empty one after the name."""
        return self.text().rstrip().split("\n")

    def _bare(self) -> QtWidgets.QStyleOptionToolButton:
        """The button without the style's own arrow, which stands in a box
        at its right edge, away from the words it goes with."""
        option = QtWidgets.QStyleOptionToolButton()
        self.initStyleOption(option)
        option.features &= ~(
            QtWidgets.QStyleOptionToolButton.MenuButtonPopup
            | QtWidgets.QStyleOptionToolButton.HasMenu)
        option.subControls = QtWidgets.QStyle.SC_ToolButton
        return option

    def sizeHint(self) -> QtCore.QSize:                  # noqa: N802
        size = QtWidgets.QToolButton.sizeHint(self)
        if not self.has_list():
            return size
        arrow = 2 * self.ARROW + self.ARROW_GAP
        if self.toolButtonStyle() == QtCore.Qt.ToolButtonTextUnderIcon:
            metrics = self.fontMetrics()
            lines = self._lines()
            if len(lines) > 1:
                wide = max([metrics.horizontalAdvance(line)
                            for line in lines[:-1]]
                           + [metrics.horizontalAdvance(lines[-1]) + arrow])
            else:
                wide = metrics.horizontalAdvance(lines[0])
            size.setWidth(int(math.ceil(wide)) + 18)
        else:
            option = self._bare()
            plain = option.fontMetrics.size(QtCore.Qt.TextShowMnemonic,
                                            self.text())
            size.setWidth(int(self.iconSize().width() + 4 + plain.width()
                              + 14 + arrow))
        return size

    def _words_at(self):
        """Where the words of a large button go: ([(line, x, baseline)],
        the middle of the arrow).  The whole lot, arrow included, is in the
        middle of its half, by the letters and not by the font's line."""
        room = QtCore.QRectF(self.arrow_room())
        middle = room.center().x()
        metrics = QtGui.QFontMetricsF(self.fontMetrics())
        tall, step = metrics.capHeight(), round(metrics.height() * 0.95)
        lines = [] if self.squeezed() else self._lines()
        if not lines:
            return [], room.center()
        if len(lines) == 1:
            high = tall + 7.0 + self.ARROW_HIGH
            top = room.center().y() - high / 2.0
            return ([(lines[0], middle - metrics.horizontalAdvance(
                lines[0]) / 2.0, top + tall)],
                QtCore.QPointF(middle, top + high - self.ARROW_HIGH / 2.0))
        base = room.center().y() - (tall + step * (len(lines) - 1)) / 2.0 \
            + tall
        placed = []
        for k, line in enumerate(lines):
            wide = metrics.horizontalAdvance(line)
            if k == len(lines) - 1:
                wide += self.ARROW_GAP + 2 * self.ARROW
            placed.append((line, middle - wide / 2.0, base + k * step))
        return placed, QtCore.QPointF(middle + wide / 2.0 - self.ARROW,
                                      placed[-1][2] - tall / 2.0 + 0.5)

    def _paint_large(self, painter: QtGui.QPainter,
                     icon: QtGui.QIcon) -> None:
        """The icon in the middle of its half, by what is drawn of it and
        not by its frame, and the words in the middle of theirs."""
        ratio = self.devicePixelRatioF() or 1.0
        mode = QtGui.QIcon.Normal if self.isEnabled() else QtGui.QIcon.Disabled
        picture = icon.pixmap(self.iconSize(), ratio, mode)
        if not picture.isNull():
            ink = QtGui.QRegion(picture.mask()).boundingRect() \
                if picture.hasAlphaChannel() else picture.rect()
            if ink.isEmpty():
                ink = picture.rect()
            scale = picture.devicePixelRatio()
            at = QtCore.QPointF(
                self.width() / 2.0 - (ink.x() + ink.width() / 2.0) / scale,
                self.arrow_room().top() / 2.0
                - (ink.y() + ink.height() / 2.0) / scale)
            # on whole screen pixels, or it blurs
            painter.drawPixmap(QtCore.QPointF(
                round(at.x() * ratio) / ratio, round(at.y() * ratio) / ratio),
                picture)
        painter.setPen(QtGui.QColor(
            C.text if self.isEnabled() else C.text_disabled))
        painter.setFont(self.font())
        for line, x, base in self._words_at()[0]:
            painter.drawText(QtCore.QPointF(x, base), line)

    def arrow_at(self) -> QtCore.QPointF:
        """The middle of the arrow: after the last line of the caption, or
        under a caption of one line on a large button."""
        if self._large():
            return self._words_at()[1]
        room = QtCore.QRectF(self.rect())
        if self.toolButtonStyle() == QtCore.Qt.ToolButtonIconOnly:
            return QtCore.QPointF(room.right() - self.ARROW - 1.0,
                                  room.bottom() - self.ARROW_HIGH)
        return QtCore.QPointF(room.right() - self.ARROW_GAP - self.ARROW,
                              room.center().y() + 0.5)

    def arrow_room(self) -> QtCore.QRect:
        """Where a press opens the list: on a large button all that is
        under the icon, the words with the arrow, as in Inventor."""
        room = self.rect()
        if self._large():
            return room.adjusted(0, self.iconSize().height() + 6, 0, 0)
        left = int(self.arrow_at().x() - self.ARROW - 3)
        return room.adjusted(left, 0, 0, 0)

    def mousePressEvent(self, event) -> None:            # noqa: N802
        if (event.button() == QtCore.Qt.LeftButton and self.has_list()
                and self.isEnabled()):
            if self.arrow_room().contains(event.position().toPoint()):
                self.showMenu()
                return
            # the style keeps a strip for its own arrow, not drawn here: a
            # press there is on the button
            QtWidgets.QToolButton.setPopupMode(
                self, QtWidgets.QToolButton.DelayedPopup)
            menu = self.menu()
            self.setMenu(None)
            try:
                QtWidgets.QToolButton.mousePressEvent(self, event)
            finally:
                self.setMenu(menu)
                QtWidgets.QToolButton.setPopupMode(
                    self, QtWidgets.QToolButton.MenuButtonPopup)
            return
        QtWidgets.QToolButton.mousePressEvent(self, event)

    def paintEvent(self, event: QtGui.QPaintEvent) -> None:
        listed, on = self.has_list(), self.isChecked()
        if not self.squeezed() and not listed and not on:
            QtWidgets.QToolButton.paintEvent(self, event)
            return
        painter = QtWidgets.QStylePainter(self)
        painter.setRenderHint(QtGui.QPainter.Antialiasing)
        option = self._bare() if listed else QtWidgets.QStyleOptionToolButton()
        if not listed:
            self.initStyleOption(option)
        if on:
            # the tool in use has its icon in the scheme's colour too
            option.icon = self._lit_icon()
        if self.squeezed():
            option.toolButtonStyle = QtCore.Qt.ToolButtonIconOnly
            option.text = ""
        if listed:
            self._paint_halves(painter)
            option.state &= ~(QtWidgets.QStyle.State_MouseOver
                              | QtWidgets.QStyle.State_On
                              | QtWidgets.QStyle.State_Sunken)
        if listed and self._large():
            self._paint_large(painter, option.icon)
        else:
            painter.drawComplexControl(QtWidgets.QStyle.CC_ToolButton, option)
        if listed:
            at = self.arrow_at()
            painter.setPen(QtCore.Qt.NoPen)
            painter.setBrush(QtGui.QColor(
                C.text if self.isEnabled() else C.text_disabled))
            half, high = self.ARROW, self.ARROW_HIGH / 2.0
            painter.drawPolygon(QtGui.QPolygonF([
                QtCore.QPointF(at.x() - half, at.y() - high),
                QtCore.QPointF(at.x() + half, at.y() - high),
                QtCore.QPointF(at.x(), at.y() + high)]))

    def _paint_halves(self, painter: QtGui.QPainter) -> None:
        """The two parts of a button with a list, a line between them: the
        one under the pointer lit, and the icon's while its tool is on."""
        over = self.isEnabled() and self.underMouse()
        if not over and not self.isChecked():
            return
        words = self.arrow_room()
        whole = QtCore.QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        shape = QtGui.QPainterPath()
        shape.addRoundedRect(whole, 3.0, 3.0)
        rest = QtGui.QRegion(self.rect()).subtracted(QtGui.QRegion(words))
        on_words = over and words.contains(
            self.mapFromGlobal(QtGui.QCursor.pos()))
        for part, lit, down in (
                (rest.boundingRect(), over and not on_words,
                 self.isChecked() or self.isDown()),
                (words, on_words, False)):
            if not lit and not down:
                continue
            painter.save()
            painter.setClipRect(part)
            painter.fillPath(shape, QtGui.QColor(
                C.accent_soft if down else C.panel_alt))
            painter.restore()
        painter.setPen(QtGui.QPen(QtGui.QColor(
            C.accent if self.isChecked() else C.border_light), 1.0))
        painter.setBrush(QtCore.Qt.NoBrush)
        painter.drawPath(shape)
        if self._large():
            y = words.top() + 0.5
            painter.drawLine(QtCore.QPointF(whole.left(), y),
                             QtCore.QPointF(whole.right(), y))
        else:
            x = words.left() + 0.5
            painter.drawLine(QtCore.QPointF(x, whole.top()),
                             QtCore.QPointF(x, whole.bottom()))

    def _lit_icon(self) -> QtGui.QIcon:
        """The icon with the scheme's colour over it, its shading kept."""
        ratio = self.devicePixelRatioF() or 1.0
        picture = self.icon().pixmap(self.iconSize(), ratio)
        if picture.isNull():
            return self.icon()
        painter = QtGui.QPainter(picture)
        painter.setCompositionMode(QtGui.QPainter.CompositionMode_SourceAtop)
        colour = QtGui.QColor(C.accent)
        colour.setAlphaF(0.75)
        painter.fillRect(picture.rect(), colour)
        painter.end()
        return QtGui.QIcon(picture)

    def event(self, event: QtCore.QEvent) -> bool:
        if event.type() == QtCore.QEvent.HoverMove and self.has_list():
            self.update()               # it may be on the other part now
        if event.type() == QtCore.QEvent.ToolTip and self.squeezed():
            name = " ".join(self.text().split())
            tip = self.toolTip()
            text = name if not tip or tip == name else (
                tip if name.lower() in tip.lower() else "%s: %s" % (name, tip))
            QtWidgets.QToolTip.showText(event.globalPos(),
                                        named_tip(name, text), self)
            return True
        return QtWidgets.QToolButton.event(self, event)


class _LastCommand:
    """The last command run from the ribbon, to run again with Enter or
    the 3D view's Repeat entry, as Inventor does (FreeCAD #22932)."""

    button = None
    text = ""

    @classmethod
    def remember(cls, button: QtWidgets.QToolButton) -> None:
        # a toggle (a sketch tool, a visibility switch) is a mode, not a
        # command: running it again would only switch it back off
        if button.isCheckable():
            return
        text = " ".join(button.text().split())
        if not text:
            return
        cls.button = button
        cls.text = text


def last_command() -> str:
    """What Repeat would run, or "" when there is nothing to repeat."""
    button = _LastCommand.button
    try:
        if button is None or not button.isEnabled():
            return ""
    except RuntimeError:             # its C++ side has gone
        _LastCommand.button = None
        return ""
    return _LastCommand.text


def repeat_last() -> bool:
    """Run the last ribbon command again; False when there is none."""
    if not last_command():
        return False
    _LastCommand.button.click()
    return True


def named_tip(name: str, text: str) -> str:
    """A tip as it is shown: the command's name, where the tip begins with
    it, in bold, and as wide as it was without: Qt folds a tip with bold in
    it into a narrow column."""
    if not name or text[:len(name)].lower() != name.lower():
        return text
    said, rest = text[:len(name)], text[len(name):]
    return '<div style="white-space:pre"><b>%s</b>%s</div>' % (
        html.escape(said), html.escape(rest).replace("\n", "<br>"))


class _LeftOut:
    """A button the level leaves out, whatever the document would show."""

    left_out = False
    _wanted = True
    # a plugin's button on one of our panels: no level knows it by name
    from_plugin = False
    # what plugins put in the list under its arrow: id -> (title, tip, run)
    added: Dict[str, Tuple] = {}

    def add_entry(self, key: str, icon: QtGui.QIcon, title: str, tip: str,
                  run) -> None:
        """One more thing in the list under the arrow; a button without
        an arrow gets one, and still does its own work when clicked."""
        if not self.added:
            self.added, self._added_actions = {}, []
            self._own_menu = self.menu() is None
            if self._own_menu:
                self.setMenu(QtWidgets.QMenu(self))
                self._own_width = self.maximumWidth()
                self.setPopupMode(QtWidgets.QToolButton.MenuButtonPopup)
                self.setMaximumWidth(self._own_width + 14)
                self.updateGeometry()
            else:
                self._added_actions.append(self.menu().addSeparator())
        self.menu().setToolTipsVisible(True)
        action = self.menu().addAction(icon, title.replace("&", "&&"))
        action.setToolTip(tip or title)
        action.triggered.connect(lambda _c=False: run())
        self._added_actions.append(action)
        self.added[key] = (title, tip, run)

    def drop_entries(self) -> None:
        """What plugins added taken off again, before a Reload."""
        if not self.added:
            return
        menu = self.menu()
        for action in self._added_actions:
            menu.removeAction(action)
        if self._own_menu:
            self.setMenu(None)
            menu.deleteLater()
            self.setPopupMode(QtWidgets.QToolButton.DelayedPopup)
            self.setMaximumWidth(self._own_width)
            self.updateGeometry()
        self.added = {}

    def _pick(self, key: str) -> None:
        if key in self.added:
            self.added[key][2]()

    def setVisible(self, on: bool) -> None:              # noqa: N802
        self._wanted = bool(on)
        super().setVisible(self._wanted and not self.left_out)

    def leave_out(self, on: bool) -> None:
        if on != self.left_out:
            self.left_out = on
            super().setVisible(self._wanted and not on)

    def tip_name(self) -> str:
        return " ".join(self.text().replace("&&", "&").split())

    def tip_text(self) -> str:
        """What hovering says: the command's name, a colon and what it
        does, as the words beside a small icon go when there is no room."""
        name, tip = self.tip_name(), self.toolTip()
        if not name or not tip or getattr(self, "options", None) \
                or tip.lower().startswith(name.lower()):
            return tip
        return "%s: %s" % (name, tip)

    def event(self, event: QtCore.QEvent) -> bool:
        # put together here and not kept: name and words are translated
        # each by itself, as they are about to be shown
        if event.type() == QtCore.QEvent.ToolTip and self.toolTip():
            QtWidgets.QToolTip.showText(
                event.globalPos(), named_tip(self.tip_name(),
                                             self.tip_text()), self)
            return True
        return super().event(event)

    def english(self) -> str:
        """The name it goes by in any language: its own, or for one with a
        list of variants the first of them."""
        options = getattr(self, "options", None)
        text = "%s %s" % tuple(options[0][2:4]) if options else self.command
        return " ".join(text.split())


# How big the pictures are, near what Inventor's come to: a drawing here
# leaves a margin in its frame, where Inventor's fill theirs of 32 and 16.
BIG_ICON = 36
SMALL_ICON = 20
# a button of an icon over two lines of words, and one of three in a column
BIG_HEIGHT = 80
SMALL_HEIGHT = 24


class RibbonButton(_LeftOut, _Squeezable, QtWidgets.QToolButton):
    """Large button: icon on top, caption underneath."""

    def __init__(self, name: str, text: str, tip: str = "",
                 checkable: bool = False, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("RibbonButton")
        # its English name, whatever language it reads or state it shows
        self.command = text
        self.setIcon(icons.icon(name, BIG_ICON))
        self.setIconSize(QtCore.QSize(BIG_ICON, BIG_ICON))
        self.setText(text)
        self.setToolButtonStyle(QtCore.Qt.ToolButtonTextUnderIcon)
        self.setToolTip(tip or text)
        self.setCheckable(checkable)
        self.setAutoRaise(False)
        self.setMinimumWidth(48)
        # room for the longest single word a translation puts on one line
        self.setMaximumWidth(96)
        self.setFixedHeight(BIG_HEIGHT)
        self.setStyleSheet("font-size: 11px;")
        if len(text.split()) == 1:
            self._make_room()
        self.setCursor(QtCore.Qt.PointingHandCursor)
        self.clicked.connect(lambda _=False: _LastCommand.remember(self))

    def setText(self, text: str) -> None:
        """A caption too wide for one line goes onto two, broken at the
        space that leaves the lines most even: a translation is often
        longer than the English it replaces."""
        QtWidgets.QToolButton.setText(self, text)
        if " " not in text.strip() and "\n" not in text:
            # one long word cannot be broken: room for it, or its caption
            # was left off altogether
            self._make_room()
        if ("\n" not in text and " " in text.strip()
                and QtWidgets.QToolButton.sizeHint(self).width()
                > self.maximumWidth()):
            self.ensurePolished()
            QtWidgets.QToolButton.setText(
                self, _two_lines(text, QtGui.QFontMetrics(self.font())))


    def setPopupMode(self, mode) -> None:                # noqa: N802
        super().setPopupMode(mode)
        if self.has_list():
            self._make_room()

    def _make_room(self) -> None:
        self.ensurePolished()
        self.setMaximumWidth(max(self.maximumWidth(),
                                 min(128, self.sizeHint().width())))


def _two_lines(text: str, metrics: QtGui.QFontMetrics) -> str:
    words = text.split(" ")
    best = min(range(1, len(words)), key=lambda i: max(
        metrics.horizontalAdvance(" ".join(words[:i])),
        metrics.horizontalAdvance(" ".join(words[i:]))))
    return " ".join(words[:best]) + "\n" + " ".join(words[best:])


class RibbonSmallButton(_LeftOut, _Squeezable, QtWidgets.QToolButton):
    """Compact button: icon beside caption, stacked three per column."""

    def __init__(self, name: str, text: str, tip: str = "",
                 checkable: bool = False, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("RibbonSmallButton")
        self.command = text
        self.textless = False           # a user command kept to its icon
        self.setIcon(icons.icon(name, SMALL_ICON))
        self.setIconSize(QtCore.QSize(SMALL_ICON, SMALL_ICON))
        # an ampersand in a name, GD&T, is not a mnemonic
        self.setText(" " + text.replace("&", "&&"))
        self.setToolButtonStyle(QtCore.Qt.ToolButtonTextBesideIcon)
        self.setToolTip(tip or text)
        self.setCheckable(checkable)
        self.setFixedHeight(SMALL_HEIGHT)
        self.setCursor(QtCore.Qt.PointingHandCursor)
        self.setSizePolicy(QtWidgets.QSizePolicy.Minimum,
                           QtWidgets.QSizePolicy.Fixed)
        self.clicked.connect(lambda _=False: _LastCommand.remember(self))

    def set_compact(self, on: bool) -> None:
        """Icon only, packed tight, or icon and caption."""
        self.setToolButtonStyle(QtCore.Qt.ToolButtonIconOnly
                                if on or self.textless
                                else QtCore.Qt.ToolButtonTextBesideIcon)
        self.setMaximumWidth(28 if on or self.textless else 16777215)


class SplitMenuEntry(QtWidgets.QWidget):
    """One row of a split button's menu: the name over what it does.

    A plain menu action is a single line, and these variants only make sense
    as a pair - "Rectangle" tells you nothing without "Three Point Center"
    underneath it.
    """

    def __init__(self, icon_name: str, title: str, subtitle: str,
                 parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("SplitEntry")
        layout = QtWidgets.QHBoxLayout(self)
        layout.setContentsMargins(10, 4, 14, 4)
        layout.setSpacing(9)

        badge = QtWidgets.QLabel()
        badge.setPixmap(icons.pixmap(icon_name, 20, self.devicePixelRatioF()))
        badge.setFixedWidth(22)
        layout.addWidget(badge)

        text = QtWidgets.QVBoxLayout()
        text.setContentsMargins(0, 0, 0, 0)
        text.setSpacing(0)
        head = QtWidgets.QLabel(title)
        head.setStyleSheet("font-weight: 600; color: %s;" % C.text)
        sub = QtWidgets.QLabel(subtitle)
        sub.setStyleSheet("color: %s; font-size: 11px;" % C.text_dim)
        text.addWidget(head)
        text.addWidget(sub)
        layout.addLayout(text, 1)


def _settings() -> QtCore.QSettings:
    """Where the variant last used is kept; in a configuration folder of
    its own when there is one, so what one test drew with is not what the
    next one starts with."""
    folder = os.environ.get("INVENTCRAFT_CONFIG_DIR")
    if folder:
        return QtCore.QSettings(os.path.join(folder, "variants.ini"),
                                QtCore.QSettings.IniFormat)
    from .browser import _settings as store
    return store()


class RibbonSplitButton(RibbonButton):
    """A big button with a list of variants under an arrow.

    Inventor puts the rectangle, slot and polygon tools behind one button
    like this.  The button keeps showing whichever variant you used last, so
    the common case stays one click and the rest are one click plus a pick.
    """

    chosen = QtCore.Signal(str)

    def __init__(self, options, tip: str = "", parent=None,
                 toggles: bool = False, brief: bool = False) -> None:
        """``options`` is a list of (key, icon name, title, subtitle), and
        after them how the list words it, when that is longer than a
        caption can be.  One that ``toggles`` stays down while it is on: a
        click lets it up and says "" was chosen, or puts it down again.
        A ``brief`` one is captioned by the title alone, as Inventor's
        drawing tools are: Circle and not Circle Center Point, which made
        four of them as wide as seven.  Its tip has the variant."""
        first = options[0]
        self.brief = brief
        self.toggles = toggles
        super().__init__(first[1], first[2], tip, True, parent)
        self.options = list(options)
        self.current = first[0]
        # the variants used, newest first, and where that is kept
        self.used: list = []
        self._kept_as = ""

        menu = QtWidgets.QMenu(self)
        menu.setStyleSheet(
            "QMenu { padding: 4px; }"
            " #SplitEntry { background: transparent; }")
        for key, icon_name, title, subtitle, *worded in options:
            if worded:
                title, subtitle = worded
            action = QtWidgets.QWidgetAction(menu)
            entry = SplitMenuEntry(icon_name, title, subtitle, menu)
            action.setDefaultWidget(entry)
            action.triggered.connect(lambda _=False, k=key: self._pick(k))
            menu.addAction(action)
        self.setMenu(menu)
        self.setPopupMode(QtWidgets.QToolButton.MenuButtonPopup)
        # room for the arrow without squeezing the caption
        self.setMaximumWidth(108)
        self.set_current(first[0])
        self.clicked.connect(lambda _=False: self.chosen.emit(
            self.current if not toggles or self.isChecked() else ""))

    @property
    def keys(self):
        return [option[0] for option in self.options]

    def _pick(self, key: str) -> None:
        if key in self.added:
            super()._pick(key)
            return
        self.set_current(key)
        if self.toggles:
            self.setChecked(True)
        self.chosen.emit(key)

    def remember_as(self, name: str) -> None:
        """Keep the variant last used on this computer, under this name,
        and start with the one kept."""
        kept = str(_settings().value(name, "") or "").split(",")
        used = [k for k in kept if k in self.keys]
        if used:
            self.set_current(used[0])
        self.used = used or [self.current]
        self._kept_as = name

    def set_current(self, key: str) -> None:
        for option_key, icon_name, title, subtitle, *_w in self.options:
            if option_key != key:
                continue
            if key != self.current:
                self.used = [key] + [k for k in self.used if k != key]
                if self._kept_as:
                    _settings().setValue(self._kept_as, ",".join(self.used))
            self.current = key
            self.setIcon(icons.icon(icon_name, BIG_ICON))
            # the caption is the variant, because "Rectangle" alone does not
            # say which of the four is armed
            self.setText(title if self.brief else title + chr(10) + subtitle)
            self.setToolTip(" - ".join(w for w in (title, subtitle) if w))
            # as wide as the variant's words need, the arrow beside them:
            # at a fixed 108 "Component (P)" lost its caption to its icon
            self.setMaximumWidth(min(160, max(
                0 if self.brief else 108, self.sizeHint().width() + 2)))
            return


class PanelTitle(QtWidgets.QLabel):
    """A group's name, with an arrow when there is more under it: what is
    wanted seldom, kept off the ribbon as Inventor keeps it."""

    pressed_open = QtCore.Signal()

    def __init__(self, text: str, parent=None) -> None:
        super().__init__(text, parent)
        self.setObjectName("RibbonPanelTitle")
        self.setAlignment(QtCore.Qt.AlignHCenter | QtCore.Qt.AlignBottom)
        self.opens = False

    def set_opens(self) -> None:
        self.opens = True
        self.setCursor(QtCore.Qt.PointingHandCursor)
        # the same each side, so the name stays in the middle
        self.setContentsMargins(14, 0, 14, 0)

    def mousePressEvent(self, event) -> None:            # noqa: N802
        if self.opens and event.button() == QtCore.Qt.LeftButton:
            self.pressed_open.emit()
        else:
            super().mousePressEvent(event)

    def paintEvent(self, event) -> None:                 # noqa: N802
        super().paintEvent(event)
        if not self.opens:
            return
        words = self.fontMetrics().horizontalAdvance(self.text())
        x = (self.width() + words) / 2.0 + 8.0
        y = self.height() - self.fontMetrics().height() / 2.0
        painter = QtGui.QPainter(self)
        painter.setRenderHint(QtGui.QPainter.Antialiasing)
        painter.setPen(QtCore.Qt.NoPen)
        painter.setBrush(self.palette().color(self.foregroundRole()))
        painter.drawPolygon(QtGui.QPolygonF([
            QtCore.QPointF(x - 3.5, y - 1.5), QtCore.QPointF(x + 3.5, y - 1.5),
            QtCore.QPointF(x, y + 2.5)]))


class FoldButton(_Squeezable, QtWidgets.QToolButton):
    """What a group is folded into when the ribbon has no room for it: one
    button, and a press on it opens the whole group underneath."""

    pressed_open = QtCore.Signal()

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("RibbonButton")
        self.setIconSize(QtCore.QSize(BIG_ICON, BIG_ICON))
        self.setToolButtonStyle(QtCore.Qt.ToolButtonTextUnderIcon)
        self.setMinimumWidth(48)
        self.setMaximumWidth(128)
        self.setFixedHeight(BIG_HEIGHT)
        self.setStyleSheet("font-size: 11px;")
        self.setCursor(QtCore.Qt.PointingHandCursor)

    def has_list(self) -> bool:
        return True

    def arrow_room(self) -> QtCore.QRect:
        # all of it opens the group; the icon still stands above the words
        return self.rect().adjusted(0, self.iconSize().height() + 6, 0, 0)

    def _paint_halves(self, painter: QtGui.QPainter) -> None:
        if self.isEnabled() and self.underMouse():
            painter.setPen(QtGui.QPen(QtGui.QColor(C.border_light), 1.0))
            painter.setBrush(QtGui.QColor(C.panel_alt))
            painter.drawRoundedRect(QtCore.QRectF(self.rect()).adjusted(
                0.5, 0.5, -0.5, -0.5), 3.0, 3.0)

    def mousePressEvent(self, event) -> None:            # noqa: N802
        if event.button() == QtCore.Qt.LeftButton:
            self.pressed_open.emit()

    def keyPressEvent(self, event) -> None:              # noqa: N802
        if event.key() in (QtCore.Qt.Key_Space, QtCore.Qt.Key_Return,
                           QtCore.Qt.Key_Down):
            self.pressed_open.emit()
        else:
            super().keyPressEvent(event)


class RibbonPanel(QtWidgets.QWidget):
    """A titled group of commands inside a ribbon tab."""

    def __init__(self, title: str, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("RibbonPanel")
        # Qt does not paint a stylesheet background or border on a plain
        # QWidget subclass unless it is told to, so the separator the
        # theme has always asked for was quietly doing nothing.
        self.setAttribute(QtCore.Qt.WA_StyledBackground, True)
        self.title = title

        outer = QtWidgets.QVBoxLayout(self)
        outer.setContentsMargins(4, 4, 4, 1)
        outer.setSpacing(1)

        self._outer = outer
        # the buttons in one piece, to be moved to a popup and back
        self.inside = QtWidgets.QWidget(self)
        self.body = QtWidgets.QHBoxLayout(self.inside)
        self.body.setContentsMargins(0, 0, 0, 0)
        self.body.setSpacing(1)
        outer.addWidget(self.inside, 1)

        label = PanelTitle(title)
        outer.addWidget(label)
        self._more: Optional[QtWidgets.QFrame] = None
        self.label = label
        self.folded = False
        self._fold_button: Optional[FoldButton] = None
        self._popup: Optional[QtWidgets.QFrame] = None

        self._column: Optional[QtWidgets.QVBoxLayout] = None
        self._column_count = 0
        self.compact = False
        # left out by the workspace, whatever the document would show
        self.withheld = False
        self._wanted = True
        # with more small buttons than this it is icons at any width; None
        # keeps the words while there is room
        self.icons_past: Optional[int] = None

    def icons_only(self) -> bool:
        """Is this group a grid of icons even with room for its words?"""
        return self.icons_past is not None and sum(
            not b.left_out for b in self.small_buttons()) > self.icons_past

    def setVisible(self, on: bool) -> None:              # noqa: N802
        self._wanted = bool(on)
        super().setVisible(self._wanted and not self.withheld)

    def withhold(self, on: bool) -> None:
        if on != self.withheld:
            self.withheld = on
            super().setVisible(self._wanted and not on)

    # -- folded into one button ---------------------------------------------

    def _fold_parts(self) -> FoldButton:
        """The button this folds into, made when it is first wanted."""
        if self._fold_button is None:
            self._fold_button = FoldButton(self)
            self._fold_button.hide()
            self._fold_button.pressed_open.connect(self.open_fold)
            self._outer.insertWidget(0, self._fold_button, 0,
                                     QtCore.Qt.AlignTop)
            self._popup = QtWidgets.QFrame(self, QtCore.Qt.Popup)
            self._popup.setObjectName("RibbonFold")
            self._popup.setStyleSheet(
                "#RibbonFold { background: %s; border: 1px solid %s; }"
                % (C.ribbon, C.border_light))
            box = QtWidgets.QVBoxLayout(self._popup)
            box.setContentsMargins(6, 6, 6, 6)
        # its words as they stand, in whatever language, and the picture of
        # its first button
        text = self.label.text()
        metrics = self._fold_button.fontMetrics()
        if " " in text and metrics.horizontalAdvance(text) > 70:
            text = _two_lines(text, metrics)
        self._fold_button.setText(text)
        first = next((b for b in self.inside.findChildren(
            QtWidgets.QToolButton) if not b.isHidden()
            and not b.icon().isNull()), None)
        if first is not None:
            self._fold_button.setIcon(first.icon())
        return self._fold_button

    def open_width(self) -> int:
        """How wide it is with its buttons on the ribbon."""
        margins = self._outer.contentsMargins()
        return (max(self.inside.sizeHint().width(),
                    self.label.sizeHint().width())
                + margins.left() + margins.right())

    def folded_width(self) -> int:
        margins = self._outer.contentsMargins()
        button = self._fold_parts()
        button.ensurePolished()
        return (min(128, max(48, button.sizeHint().width()))
                + margins.left() + margins.right())

    def set_folded(self, on: bool) -> None:
        """The buttons in a popup under one, or back on the ribbon."""
        if on == self.folded:
            return
        self.folded = on
        button = self._fold_parts()
        self._popup.hide()
        if on:
            for b in self.inside.findChildren(QtWidgets.QToolButton):
                if not b.property("closes_fold"):
                    b.setProperty("closes_fold", True)
                    b.clicked.connect(self._popup.hide)
                    if isinstance(b, RibbonSplitButton):
                        b.chosen.connect(self._popup.hide)
            self._popup.layout().addWidget(self.inside)
        else:
            self._outer.insertWidget(0, self.inside, 1)
        self.inside.show()
        if self._more is not None:
            # its name goes along: it is the way to the rest
            (self._popup.layout() if on else self._outer).addWidget(
                self.label)
        self.label.setVisible(not on or self._more is not None)
        button.setVisible(on)
        self._outer.invalidate()
        self.updateGeometry()

    def open_fold(self) -> None:
        """Show what is folded away, under its button and on the screen."""
        if not self.folded:
            return
        popup = self._popup
        popup.adjustSize()
        at = self._fold_button.mapToGlobal(
            QtCore.QPoint(0, self._fold_button.height() + 2))
        screen = self._fold_button.screen()
        if screen is not None:
            room = screen.availableGeometry()
            at.setX(max(room.left(), min(at.x(),
                                         room.right() - popup.width())))
        popup.move(at)
        popup.show()

    def small_buttons(self) -> List["RibbonSmallButton"]:
        return [b for b in self.findChildren(RibbonSmallButton)
                if self._more is None or b.parentWidget() is not self._more]

    def add_more(self, name: str, text: str,
                 tip: str = "") -> RibbonSmallButton:
        """A command under the group's name, behind its arrow."""
        if self._more is None:
            self._more = QtWidgets.QFrame(self, QtCore.Qt.Popup)
            self._more.setObjectName("RibbonFold")
            self._more.setStyleSheet(
                "#RibbonFold { background: %s; border: 1px solid %s; }"
                % (C.ribbon, C.border_light))
            box = QtWidgets.QVBoxLayout(self._more)
            box.setContentsMargins(6, 6, 6, 6)
            box.setSpacing(1)
            self.label.set_opens()
            self.label.pressed_open.connect(self.open_more)
        btn = RibbonSmallButton(name, text, tip, False, self._more)
        btn.clicked.connect(self._more.hide)
        self._more.layout().addWidget(btn)
        return btn

    def open_more(self) -> None:
        self._more.adjustSize()
        self._more.move(self.label.mapToGlobal(
            QtCore.QPoint(0, self.label.height() + 2)))
        self._more.show()

    def leave_out(self, shows) -> None:
        """Leave out the buttons ``shows`` says no to, by English name, and
        any column of small ones left with nothing in it."""
        columns: Dict[QtWidgets.QWidget, bool] = {}
        for b in self.findChildren(QtWidgets.QToolButton):
            if not isinstance(b, _LeftOut):
                continue
            b.leave_out(not b.from_plugin and not shows(b.english()))
            if isinstance(b, RibbonSmallButton):
                holder = b.parentWidget()
                columns[holder] = columns.get(holder, False) \
                    or not b.left_out
        for holder, any_left in columns.items():
            if holder is not self:
                holder.setVisible(any_left)

    def set_compact(self, on: bool) -> None:
        """The whole group with captions, or the whole group as icons.

        All of a group one way or the other: some buttons worded and their
        neighbours bare looked broken, and bare buttons spread out at the
        width the words needed looked lost.  So the group goes over as one,
        and its icons pack into a tight grid.
        """
        if on == self.compact:
            return
        self.compact = on
        buttons = self.small_buttons()
        for button in buttons:
            button.set_compact(on)
        # Qt would only work the new sizes out on its next pass, and the
        # tab asks straight away whether it fits yet
        for column in {id(b.parentWidget()): b.parentWidget()
                       for b in buttons}.values():
            if column.layout() is not None:
                column.layout().invalidate()
            column.updateGeometry()
        self.body.invalidate()
        self.layout().invalidate()
        self.updateGeometry()

    def add_big(self, name: str, text: str, tip: str = "",
                checkable: bool = False) -> RibbonButton:
        self._column = None
        btn = RibbonButton(name, text, tip, checkable, self)
        self.body.addWidget(btn, 0, QtCore.Qt.AlignTop)
        return btn

    def add_split(self, options, tip: str = "", toggles: bool = False,
                  brief: bool = False) -> "RibbonSplitButton":
        """A big button whose arrow opens a list of variants."""
        self._column = None
        btn = RibbonSplitButton(options, tip, self, toggles, brief)
        self.body.addWidget(btn, 0, QtCore.Qt.AlignTop)
        return btn

    def add_small(self, name: str, text: str, tip: str = "",
                  checkable: bool = False) -> RibbonSmallButton:
        if self._column is None or self._column_count >= 3:
            self._column = QtWidgets.QVBoxLayout()
            self._column.setContentsMargins(0, 0, 0, 0)
            self._column.setSpacing(1)
            self._column.setAlignment(QtCore.Qt.AlignTop)
            holder = QtWidgets.QWidget(self)
            holder.setLayout(self._column)
            holder.setFixedHeight(BIG_HEIGHT)
            self.body.addWidget(holder, 0, QtCore.Qt.AlignTop)
            self._column_count = 0
        btn = RibbonSmallButton(name, text, tip, checkable, self)
        self._column.addWidget(btn)
        self._column_count += 1
        return btn

    def take_off(self, button: QtWidgets.QToolButton) -> None:
        """A button removed, and its column when that leaves it empty."""
        holder = button.parentWidget()
        layout = self.body if holder is self else holder.layout()
        layout.removeWidget(button)
        button.hide()
        button.setParent(None)
        button.deleteLater()
        if holder is self:
            return
        if self._column is holder.layout():
            self._column_count -= 1
        if not holder.layout().count():
            if self._column is holder.layout():
                self._column = None
            self.body.removeWidget(holder)
            holder.hide()
            holder.setParent(None)
            holder.deleteLater()

    def add_widget(self, widget: QtWidgets.QWidget) -> QtWidgets.QWidget:
        self._column = None
        self.body.addWidget(widget, 0, QtCore.Qt.AlignVCenter)
        return widget

    def add_separator(self) -> None:
        self._column = None
        line = QtWidgets.QFrame(self)
        line.setFrameShape(QtWidgets.QFrame.VLine)
        line.setStyleSheet("color: %s;" % C.border)
        line.setFixedWidth(1)
        self.body.addWidget(line)


class RibbonTab(QtWidgets.QWidget):
    def __init__(self, title: str, parent=None) -> None:
        super().__init__(parent)
        self.title = title
        self._layout = QtWidgets.QHBoxLayout(self)
        self._layout.setContentsMargins(2, 0, 2, 0)
        self._layout.setSpacing(0)
        self._layout.addStretch(1)
        self.panels: List[RibbonPanel] = []
        self._fitting = False

    def resizeEvent(self, event: QtGui.QResizeEvent) -> None:
        super().resizeEvent(event)
        self.fit()

    def showEvent(self, event: QtGui.QShowEvent) -> None:
        super().showEvent(event)
        # a translation puts its words on the buttons as they come on
        # screen, after the last fit: measured with the English, a German
        # or Russian tab overflowed and its big buttons lost their captions
        QtCore.QTimer.singleShot(0, self.fit)

    def _needed(self, folded=()) -> int:
        margins = self._layout.contentsMargins()
        return (sum(panel.folded_width() if panel in folded
                    else panel.open_width() for panel in self.panels
                    if not panel.isHidden())
                + margins.left() + margins.right())

    def minimumSizeHint(self) -> QtCore.QSize:           # noqa: N802
        # its groups fold to whatever room there is, so they must not hold
        # the window open: it could not be made narrower than its widest tab
        return QtCore.QSize(320, super().minimumSizeHint().height())

    def fit(self) -> None:
        """Take groups down to icons, most buttons first, until all fit.

        On a scaled up display, or a narrow window, the ribbon is wider
        than the room it has.  The group with the most small buttons saves
        the most by going to icons, so it goes first, then the next, until
        the whole ribbon fits; a wider window puts the words back.  With
        every group in icons and still no room, groups fold into one button
        each, from the right, as Inventor's do; one that is no wider than
        its button, like Finish Sketch, never does.
        """
        if self._fitting or not self.panels:
            return
        self._fitting = True
        try:
            room = self.width()
            for panel in self.panels:
                panel.set_compact(panel.icons_only())
            order = sorted((p for p in self.panels if p.small_buttons()),
                           key=lambda p: -len(p.small_buttons()))
            for panel in order:
                if self._needed() <= room:
                    break
                panel.set_compact(True)
            folded: List[RibbonPanel] = []
            for panel in reversed(self.panels):
                if self._needed(folded) <= room:
                    break
                if not panel.isHidden() \
                        and panel.folded_width() + 8 < panel.open_width():
                    folded.append(panel)
            for panel in self.panels:
                if panel in folded:
                    # there is room for its words where it opens
                    panel.set_compact(panel.icons_only())
                panel.set_folded(panel in folded)
        finally:
            self._fitting = False

    def clear_panels(self) -> None:
        """Every panel taken off: a tab filled again (the plugins')."""
        for panel in self.panels:
            self._layout.removeWidget(panel)
            panel.hide()
            panel.deleteLater()
        self.panels = []

    def add_panel(self, title: str) -> RibbonPanel:
        panel = RibbonPanel(title, self)
        self._layout.insertWidget(self._layout.count() - 1, panel)
        self.panels.append(panel)
        return panel

    def panel(self, title: str) -> Optional[RibbonPanel]:
        """A panel already there, by its title."""
        return next((p for p in self.panels if p.title == title), None)

    def arrange(self, *titles: str) -> None:
        """The panels named, in this order, before any others."""
        first = [p for t in titles for p in self.panels if p.title == t]
        for at, panel in enumerate(first):
            self._layout.removeWidget(panel)
            self._layout.insertWidget(at, panel)
        self.panels = first + [p for p in self.panels if p not in first]

    def add_panel_right(self, title: str) -> RibbonPanel:
        """A panel past the stretch, so it sits at the far right.

        For the one button that is not a modelling command: the way back
        out of an in-place edit belongs at the end of the ribbon, away
        from the tools, which is where every CAD package puts it.
        """
        panel = RibbonPanel(title, self)
        self._layout.addWidget(panel)
        self.panels.append(panel)
        return panel


class ShineButton(QtWidgets.QToolButton):
    """A button with a glint that runs across it now and then, so the eye
    finds it without it ever blinking: the Suggest button, which is how
    the people building InventCraft hear what is wanted."""

    EVERY_MS = 7000
    RUN_MS = 1100

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._glint = -1.0
        self._run = QtCore.QVariantAnimation(self)
        self._run.setStartValue(0.0)
        self._run.setEndValue(1.0)
        self._run.setDuration(self.RUN_MS)
        self._run.setEasingCurve(QtCore.QEasingCurve.InOutQuad)
        self._run.valueChanged.connect(self._moved)
        self._run.finished.connect(self._done)
        self._timer = QtCore.QTimer(self)
        self._timer.setInterval(self.EVERY_MS)
        self._timer.timeout.connect(self.shine)
        self._timer.start()
        QtCore.QTimer.singleShot(1500, self.shine)

    def shine(self) -> None:
        if self.isVisible() and not self.underMouse():
            self._run.start()

    def _moved(self, value) -> None:
        self._glint = float(value)
        self.update()

    def _done(self) -> None:
        self._glint = -1.0
        self.update()

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        if self._glint < 0:
            return
        painter = QtGui.QPainter(self)
        painter.setRenderHint(QtGui.QPainter.Antialiasing, True)
        rect = QtCore.QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        clip = QtGui.QPainterPath()
        clip.addRoundedRect(rect, 9, 9)
        painter.setClipPath(clip)
        band = rect.width() * 0.45
        x = -band + (rect.width() + 2 * band) * self._glint
        glint = QtGui.QLinearGradient(x - band / 2, 0, x + band / 2,
                                      rect.height())
        for at, alpha in ((0.0, 0), (0.5, 150), (1.0, 0)):
            colour = QtGui.QColor("#ffffff")
            colour.setAlpha(alpha)
            glint.setColorAt(at, colour)
        painter.fillRect(rect, QtGui.QBrush(glint))
        painter.end()


class Ribbon(QtWidgets.QWidget):
    """The whole ribbon: tab strip plus the stacked tab pages."""

    tab_changed = QtCore.Signal(str)
    # a right click on the tabs or a panel, and where
    menu_requested = QtCore.Signal(QtCore.QPoint)
    # the window buttons at the right of the title row
    minimise_requested = QtCore.Signal()
    # the arrow at the end of the quick access row
    quick_menu_requested = QtCore.Signal()
    maximise_requested = QtCore.Signal()
    close_requested = QtCore.Signal()

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("RibbonBar")

        root = QtWidgets.QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # Row 1: the quick access toolbar, on its own line above the tabs,
        # which is where Inventor puts it.
        self.qat_bar = QtWidgets.QWidget(self)
        # the row that is the window's title bar: this one, or the plain one
        # over it (put_tools_below)
        self.title_bar = self.qat_bar
        self.qat_bar.setObjectName("RibbonQat")
        # tall enough for the material pickers that sit on it; at 26 the
        # combo boxes were cut off half way up
        self.qat_bar.setFixedHeight(32)
        qat_layout = QtWidgets.QHBoxLayout(self.qat_bar)
        qat_layout.setContentsMargins(7, 2, 0, 2)
        qat_layout.setSpacing(2)

        # This row is the window's title bar too, as in Inventor: the mark
        # first, the program and the document in the middle, and the
        # window buttons at the right end.
        self.logo = QtWidgets.QLabel(self.qat_bar)
        self.logo.setPixmap(icons.brand_pixmap(
            20, self.devicePixelRatioF()))
        self.logo.setFixedSize(22, 22)
        self.logo.setAlignment(QtCore.Qt.AlignCenter)
        qat_layout.addWidget(self.logo)
        qat_layout.addSpacing(4)

        self.quick_access = QtWidgets.QHBoxLayout()
        self.quick_access.setContentsMargins(0, 0, 0, 0)
        self.quick_access.setSpacing(1)
        qat_layout.addLayout(self.quick_access)
        qat_layout.addSpacing(8)
        self._quick: List[Tuple[str, str, QtWidgets.QToolButton]] = []

        # Material and appearance sit up here rather than in a panel,
        # because what a part is made of is a property of the part and not
        # a command you run.  Next to the quick access icons rather than
        # out on the right, so they are near the rest of the controls
        # instead of marooned beside the file name.
        self.material_slot = QtWidgets.QHBoxLayout()
        self.material_slot.setContentsMargins(0, 0, 0, 0)
        self.material_slot.setSpacing(0)
        qat_layout.addLayout(self.material_slot)
        # which buttons the row has, as the arrow at the end of Inventor's
        self.quick_menu_button = QtWidgets.QToolButton(self.qat_bar)
        self.quick_menu_button.setObjectName("QuickButton")
        self.quick_menu_button.setArrowType(QtCore.Qt.DownArrow)
        self.quick_menu_button.setAutoRaise(True)
        self.quick_menu_button.setFixedSize(16, 22)
        self.quick_menu_button.setToolTip("Customize Quick Access Toolbar")
        self.quick_menu_button.setCursor(QtCore.Qt.PointingHandCursor)
        self.quick_menu_button.clicked.connect(
            lambda: self.quick_menu_requested.emit())
        qat_layout.addWidget(self.quick_menu_button)

        # where "editing X in place" and its way back appear, which is
        # only ever while that is true
        self.banner_slot = QtWidgets.QHBoxLayout()
        self.banner_slot.setContentsMargins(0, 0, 0, 0)
        self.banner_slot.setSpacing(6)
        qat_layout.addLayout(self.banner_slot)

        qat_layout.addStretch(1)

        # "InventCraft  Part1.icpart", in the very centre of the row whatever sits
        # either side of it, so it is laid over the row rather than in it;
        # clicks go through it to the row, which drags the window
        self.document_label = QtWidgets.QLabel("", self.qat_bar)
        self.document_label.setObjectName("WindowTitle")
        self.document_label.setAlignment(QtCore.Qt.AlignCenter)
        self.document_label.setStyleSheet(
            "color: %s; font-size: 12px;" % C.text_dim)
        self.document_label.setAttribute(
            QtCore.Qt.WA_TransparentForMouseEvents, True)
        self.qat_bar.installEventFilter(self)

        self.window_buttons = QtWidgets.QWidget(self.qat_bar)
        buttons = QtWidgets.QHBoxLayout(self.window_buttons)
        buttons.setContentsMargins(0, 0, 0, 0)
        buttons.setSpacing(0)
        self.minimise_button = self._window_button("min", "Minimise")
        self.maximise_button = self._window_button("max", "Maximise")
        self.close_button = self._window_button("close", "Close")
        self.close_button.setObjectName("WindowClose")
        self.minimise_button.clicked.connect(self.minimise_requested)
        self.maximise_button.clicked.connect(self.maximise_requested)
        self.close_button.clicked.connect(self.close_requested)
        for button in (self.minimise_button, self.maximise_button,
                       self.close_button):
            buttons.addWidget(button)
        # what sits at the row's right end before the window buttons: the
        # command search
        self._qat_layout = qat_layout
        self._right_widgets: List[QtWidgets.QWidget] = []
        qat_layout.addWidget(self.window_buttons)
        self.window_buttons.setVisible(False)

        # a title bar of its own, for who wants the buttons under it
        self._plain_title = QtWidgets.QWidget(self)
        self._plain_title.setObjectName("RibbonTitle")
        self._plain_title.setFixedHeight(32)
        plain = QtWidgets.QHBoxLayout(self._plain_title)
        plain.setContentsMargins(7, 0, 0, 0)
        plain.setSpacing(2)
        plain.addStretch(1)
        self._plain_title.setVisible(False)
        self._plain_title.installEventFilter(self)
        root.addWidget(self._plain_title)

        root.addWidget(self.qat_bar)

        # Row 2: the File button and the tab strip.
        self.strip = QtWidgets.QWidget(self)
        self.strip.setObjectName("RibbonTabStrip")
        self.strip.setFixedHeight(27)
        strip_layout = QtWidgets.QHBoxLayout(self.strip)
        strip_layout.setContentsMargins(6, 0, 8, 0)
        strip_layout.setSpacing(1)
        self._strip_layout = strip_layout

        # File behaves like Inventor's: a coloured button holding the document
        # commands, rather than a ribbon tab of its own.
        self.file_button = QtWidgets.QToolButton(self.strip)
        self.file_button.setObjectName("FileButton")
        self.file_button.setText("File")
        self.file_button.setPopupMode(QtWidgets.QToolButton.InstantPopup)
        self.file_button.setCursor(QtCore.Qt.PointingHandCursor)
        self.file_button.setStyleSheet(
            "#FileButton { background: %s; color: %s; font-weight: 600;"
            " padding: 6px 15px 5px 15px; border: none; }"
            "#FileButton:hover { background: %s; }"
            "#FileButton::menu-indicator { image: none; width: 0; }"
            % (C.file_button or C.accent_dark, C.on_file or C.on_accent,
               C.file_hover or C.accent))
        strip_layout.addWidget(self.file_button)
        strip_layout.addSpacing(4)
        strip_layout.addStretch(1)

        self.status_hint = QtWidgets.QLabel("")
        from . import i18n
        i18n.translated_label(self.status_hint)
        self.status_hint.setStyleSheet(
            "color: %s; font-size: 11px;" % C.text_dim)
        # cut short before it holds the window open
        self.status_hint.setMinimumWidth(1)
        strip_layout.addWidget(self.status_hint)

        # under the window's own buttons, at the right of the tab strip: a
        # suggestion or a problem, sent straight to the people building it
        self.suggest_button = ShineButton(self.strip)
        self.suggest_button.setText("Suggest or report")
        self.suggest_button.setToolTip(
            "Send a suggestion or a problem straight to IITEG")
        self.suggest_button.setCursor(QtCore.Qt.PointingHandCursor)
        self.suggest_button.setToolButtonStyle(
            QtCore.Qt.ToolButtonTextBesideIcon)
        self.suggest_button.setIcon(icons.icon("bulb", 14))
        self.suggest_button.setIconSize(QtCore.QSize(14, 14))
        self.suggest_button.setStyleSheet(
            "QToolButton { color: %s; border: 1px solid %s;"
            " border-radius: 9px; padding: 1px 9px 1px 6px;"
            " font-size: 11px; font-weight: 600; background: %s; }"
            "QToolButton:hover { color: %s; background: %s; }"
            % (C.text, C.accent, C.accent_soft, C.on_accent, C.accent))
        # the assistant, in reach whatever is open (ui/chat_ui.py)
        self.chat_button = QtWidgets.QToolButton(self.strip)
        self.chat_button.setText("AI Chat")
        self.chat_button.setToolTip(
            "Say what to build or change, and watch it being done")
        self.chat_button.setCursor(QtCore.Qt.PointingHandCursor)
        self.chat_button.setToolButtonStyle(
            QtCore.Qt.ToolButtonTextBesideIcon)
        self.chat_button.setIcon(icons.icon("ai_chat", 14))
        self.chat_button.setIconSize(QtCore.QSize(14, 14))
        self.chat_button.setStyleSheet(self.suggest_button.styleSheet())
        # news from IITEG put off for later waits here, beside it, and is
        # opened again from here (news_ui); hidden while there is none
        self.news_button = QtWidgets.QToolButton(self.strip)
        self.news_button.setText("1 news")
        self.news_button.setToolTip("News from InventCraft, put off for "
                                    "later")
        self.news_button.setCursor(QtCore.Qt.PointingHandCursor)
        self.news_button.setStyleSheet(
            "QToolButton { color: %s; border: 1px solid %s;"
            " border-radius: 9px; padding: 1px 9px;"
            " font-size: 11px; font-weight: 600; background: %s; }"
            "QToolButton:hover { color: %s; background: %s; }"
            % (C.on_accent, C.accent, C.accent, C.on_accent, C.accent_dark))
        self.news_button.setVisible(False)
        strip_layout.addSpacing(10)
        strip_layout.addWidget(self.news_button)
        strip_layout.addSpacing(6)
        strip_layout.addWidget(self.chat_button)
        strip_layout.addSpacing(6)
        strip_layout.addWidget(self.suggest_button)

        # it makes room by itself, see _fit_strip
        self.strip.setMinimumWidth(320)
        self._strip_extras = {b: b.text() for b in (
            self.chat_button, self.suggest_button)}
        self._strip_short = False
        self._strip_close = False
        root.addWidget(self.strip)

        self.stack = QtWidgets.QStackedWidget(self)
        self.stack.setFixedHeight(BIG_HEIGHT + 22)
        root.addWidget(self.stack)

        for part in (self.strip, self.stack):
            part.setContextMenuPolicy(QtCore.Qt.CustomContextMenu)
            part.customContextMenuRequested.connect(
                lambda at, w=part: self.menu_requested.emit(
                    w.mapToGlobal(at)))

        self._tabs: Dict[str, RibbonTab] = {}
        # tabs the document has, and those the workspace leaves out
        self._tab_wanted: Dict[str, bool] = {}
        self._withheld: set = set()
        self._buttons: Dict[str, QtWidgets.QToolButton] = {}
        self._group = QtWidgets.QButtonGroup(self)
        self._group.setExclusive(True)

    # -- construction -------------------------------------------------------

    def add_tab(self, title: str, contextual: bool = False,
                label: str = "") -> RibbonTab:
        """``label`` is what the tab reads when two tabs share a name, as
        the drawing's Annotate and the part's do; ``title`` is its key."""
        tab = RibbonTab(title, self)
        self._tabs[title] = tab
        self.stack.addWidget(tab)

        btn = QtWidgets.QToolButton(self.strip)
        btn.setObjectName("RibbonTabButton")
        btn.setText(label or title)
        btn.setCheckable(True)
        btn.setCursor(QtCore.Qt.PointingHandCursor)
        if contextual:
            # a filled tab says by itself that it is in front
            if not C.tab_fill:
                btn.setStyleSheet(
                    "#RibbonTabButton:checked { border-bottom: 2px solid %s; }"
                    " #RibbonTabButton { color: %s; }" % (C.warn, C.warn))
            btn.setVisible(False)
        btn.clicked.connect(lambda _=False, t=title: self.show_tab(t))
        self._group.addButton(btn)
        # insert before the stretch, which stands just before the hint: found
        # by the hint, not counted from the end, which put every tab out at
        # the right once the Suggest button was added after the hint
        self._strip_layout.insertWidget(
            self._strip_layout.indexOf(self.status_hint) - 1, btn)
        self._buttons[title] = btn

        if len(self._tabs) == 1:
            btn.setChecked(True)
        return tab

    # -- behaviour ----------------------------------------------------------

    # what each side of a tab's name gives up when they stand closer, the
    # difference between the two paddings in the style sheet
    TAB_CLOSER = 9

    def resizeEvent(self, event: QtGui.QResizeEvent) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._fit_strip()

    def _fit_strip(self) -> None:
        """Short of room for every tab's name, the chat and the suggestion
        button keep to their icons, and then the tabs stand closer: their
        names are what is looked for."""
        def wide(widgets):
            return sum(b.sizeHint().width() for b in widgets
                       if not b.isHidden())
        extras = list(self._strip_extras)
        words = wide(extras) if not self._strip_short \
            else self._strip_words
        self._strip_words = words
        tabs = [b for b in self._buttons.values() if not b.isHidden()]
        names = wide(tabs) + (2 * self.TAB_CLOSER * len(tabs)
                              if self._strip_close else 0)
        room = self.width() - names \
            - wide([self.file_button, self.news_button]) - 40
        short = words > room
        if short != self._strip_short:
            self._strip_short = short
            self.status_hint.setVisible(not short)
            for b in extras:
                b.setToolButtonStyle(
                    QtCore.Qt.ToolButtonIconOnly if short
                    else QtCore.Qt.ToolButtonTextBesideIcon)
        close = short and wide(extras) > room
        if close != self._strip_close:
            self._strip_close = close
            self.strip.setProperty("close", close)
            for b in self._buttons.values():
                b.style().unpolish(b)
                b.style().polish(b)
                b.updateGeometry()

    def show_tab(self, title: str) -> None:
        tab = self._tabs.get(title)
        if tab is None:
            return
        # one the workspace leaves out shows for as long as it is in front:
        # a command found by name brings its tab
        for other in self._withheld - {title}:
            self._buttons[other].setVisible(False)
        self._buttons[title].setVisible(True)
        self._tab_wanted[title] = True
        self._fit_strip()
        self._buttons[title].setChecked(True)
        self.stack.setCurrentWidget(tab)
        self.tab_changed.emit(title)

    def set_pages_enabled(self, enabled: bool) -> None:
        """Grey the tabs, leaving File and the quick access icons alive.

        On the home page there is no document for Extrude to act on, but
        there is still every reason to want Open, or Check for Updates.
        Disabling the whole ribbon took those away with the rest.
        """
        # the tab buttons, not the strip that holds them: File lives on
        # that strip, and a disabled parent takes its children with it
        self.stack.setEnabled(enabled)
        for button in self._buttons.values():
            button.setEnabled(enabled)

    def set_tab_visible(self, title: str, visible: bool) -> None:
        btn = self._buttons.get(title)
        if btn is not None:
            self._tab_wanted[title] = bool(visible)
            btn.setVisible(visible and title not in self._withheld)
            self._fit_strip()

    def arrange_tabs(self, titles) -> None:
        """The tab buttons in this order; any not named (a plugin's) stay
        after the one they came after."""
        order = [t for t in self._tabs if t not in titles]
        named = [t for t in titles if t in self._tabs]
        after = {}
        last = ""
        for t in self._tabs:
            if t in order:
                after.setdefault(last, []).append(t)
            else:
                last = t
        run = list(after.get("", []))
        for t in named:
            run += [t] + after.get(t, [])
        start = min(self._strip_layout.indexOf(b)
                    for b in self._buttons.values())
        for t in run:
            self._strip_layout.removeWidget(self._buttons[t])
        for n, t in enumerate(run):
            self._strip_layout.insertWidget(start + n, self._buttons[t])

    def tab_wanted(self, title: str) -> bool:
        """Whether the document has this tab, shown or left out."""
        return self._tab_wanted.get(title, not self._buttons[title].isHidden()
                                    if title in self._buttons else False)

    def withhold(self, shows) -> None:
        """Leave out the tabs and panels ``shows`` says no to: it is asked
        with a tab's key, with "tab/panel" and with "tab/panel/button"."""
        before = {t: self.tab_wanted(t) for t in self._buttons}
        self._withheld = {t for t in self._tabs if not shows(t)}
        for title, wanted in before.items():
            self.set_tab_visible(title, wanted)
        for title, tab in self._tabs.items():
            for panel in tab.panels:
                where = "%s/%s" % (title, panel.title)
                panel.withhold(not shows(where))
                panel.leave_out(lambda name, w=where: shows(
                    "%s/%s" % (w, name)))
            tab.fit()
        now = self.current_tab()
        if now in self._withheld and before.get(now):
            first = next((t for t in self._tabs if before[t]
                          and t not in self._withheld), None)
            if first:
                self.show_tab(first)

    def tab(self, title: str) -> Optional[RibbonTab]:
        return self._tabs.get(title)

    def current_tab(self) -> str:
        widget = self.stack.currentWidget()
        return getattr(widget, "title", "")

    def set_hint(self, text: str) -> None:
        self.status_hint.setText(text)

    def set_file_menu(self, menu: QtWidgets.QMenu) -> None:
        self.file_button.setMenu(menu)

    def add_quick_action(self, icon_name: str, tip: str) -> QtWidgets.QToolButton:
        """Small always-visible button beside File, like Inventor's QAT."""
        btn = QtWidgets.QToolButton(self.qat_bar)
        btn.setObjectName("QuickButton")
        btn.setIcon(icons.icon(icon_name, 16))
        btn.setIconSize(QtCore.QSize(16, 16))
        btn.setToolTip(tip)
        btn.setAutoRaise(True)
        btn.setFixedSize(24, 22)
        btn.setCursor(QtCore.Qt.PointingHandCursor)
        self.quick_access.addWidget(btn)
        self._quick.append((icon_name, tip.split(" (")[0], btn))
        return btn

    def quick_buttons(self) -> List[Tuple[str, str, bool]]:
        """Each quick access button: its key, its name, and if it shows."""
        return [(key, name, not b.isHidden()) for key, name, b in self._quick]

    def set_quick_off(self, off: Sequence[str]) -> None:
        """Take these buttons off the row, and the separators that then
        have nothing between them."""
        gone = {b for key, _name, b in self._quick if key in off}
        line = None                 # one waiting for a button after it
        any_yet = False
        for i in range(self.quick_access.count()):
            widget = self.quick_access.itemAt(i).widget()
            if isinstance(widget, QtWidgets.QToolButton):
                widget.setVisible(widget not in gone)
                if widget not in gone:
                    if line is not None and any_yet:
                        line.setVisible(True)
                    line, any_yet = None, True
            elif widget is not None:
                widget.setVisible(False)
                line = widget

    def add_quick_separator(self) -> None:
        line = QtWidgets.QFrame(self.qat_bar)
        line.setFrameShape(QtWidgets.QFrame.VLine)
        line.setFixedWidth(1)
        line.setStyleSheet("color: %s; margin: 3px 5px;" % C.border_light)
        self.quick_access.addWidget(line)

    def _window_button(self, kind: str, tip: str) -> QtWidgets.QToolButton:
        button = QtWidgets.QToolButton(self.window_buttons)
        button.setObjectName("WindowButton")
        button.setIcon(icons.window_icon(kind))
        button.setIconSize(QtCore.QSize(12, 12))
        button.setToolTip(tip)
        button.setAutoRaise(True)
        button.setFixedSize(46, 32)
        return button

    def show_window_buttons(self, on: bool) -> None:
        """The title row's own minimise, maximise and close, when it is
        the window's title bar."""
        self.window_buttons.setVisible(on)
        on = on and self.title_bar is self.qat_bar
        self.qat_bar.layout().setContentsMargins(7, 0 if on else 2,
                                                 0 if on else 8,
                                                 0 if on else 2)
        self._place_title()

    def put_tools_below(self, below: bool) -> None:
        """The mark, the title and the window buttons in a title bar of
        their own, with everything else in the row under it; or all in one
        row, as in Inventor."""
        bar = self._plain_title if below else self.qat_bar
        if bar is self.title_bar:
            return
        shown = not self.window_buttons.isHidden()
        self.title_bar = bar
        bar.layout().insertWidget(0, self.logo)
        bar.layout().addWidget(self.window_buttons)
        self.document_label.setParent(bar)
        self.document_label.show()
        self._plain_title.setVisible(below)
        self.show_window_buttons(shown)

    def set_maximised(self, maximised: bool) -> None:
        self.maximise_button.setIcon(
            icons.window_icon("restore" if maximised else "max"))
        self.maximise_button.setToolTip(
            "Restore Down" if maximised else "Maximise")

    def eventFilter(self, obj, event) -> bool:
        if obj is self.title_bar and event.type() in (
                QtCore.QEvent.Resize, QtCore.QEvent.LayoutRequest):
            # after the row has laid itself out, so the pickers are where
            # they are going to be
            QtCore.QTimer.singleShot(0, self._place_title)
        return super().eventFilter(obj, event)

    def _place_title(self) -> None:
        """The title in the middle of the row, or of the room there is.

        In the very centre when nothing is in the way; on a narrow window,
        where the material pickers reach the middle, centred in the gap
        between them and the window buttons, shortened if it must be.
        """
        bar = self.title_bar
        label = self.document_label
        text = getattr(self, "_title_text", label.text())
        metrics = label.fontMetrics()
        # two more than the words and their margins: a width told in whole
        # pixels can be a hair short of them on a scaled screen
        want = metrics.horizontalAdvance(text) + 14
        left_end = 0
        for child in bar.findChildren(QtWidgets.QWidget,
                                      options=QtCore.Qt.FindDirectChildrenOnly):
            if child in (label, self.window_buttons) or not child.isVisible() \
                    or child in self._right_widgets:
                continue
            left_end = max(left_end, child.geometry().right() + 1)
        right_start = (self.window_buttons.x() if self.window_buttons.isVisible()
                       else bar.width())
        for child in self._right_widgets:
            if child.isVisible() and child.parentWidget() is bar:
                right_start = min(right_start, child.x())
        gap_left, gap_right = left_end + 16, right_start - 16
        x = (bar.width() - want) // 2
        if x < gap_left or x + want > gap_right:
            x = max(gap_left, (gap_left + gap_right - want) // 2)
        width = max(0, min(want, gap_right - x))
        label.setText(metrics.elidedText(text, QtCore.Qt.ElideMiddle,
                                         max(0, width - 12)))
        label.setGeometry(x, 0, width, bar.height())

    def add_title_right(self, widget: QtWidgets.QWidget,
                        space: int = 8) -> None:
        """A widget on the title row's right, just left of the window
        buttons; the title keeps out of its way."""
        widget.setParent(self.qat_bar)
        self._qat_layout.insertWidget(
            self._qat_layout.indexOf(self.window_buttons), widget)
        self._qat_layout.insertSpacing(
            self._qat_layout.indexOf(self.window_buttons), space)
        self._right_widgets.append(widget)

    def set_document_label(self, text: str) -> None:
        self._title_text = "InventCraft  %s" % text if text else "InventCraft"
        self.document_label.setText(self._title_text)
        self._place_title()

