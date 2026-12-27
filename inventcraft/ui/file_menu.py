"""The File menu as Inventor has it: the commands large on the left, and on
the right the recent documents, or what more the command pointed at can do.

It is still the menu it was, every command in it an action, so whatever
greys an action, finds it by name or runs it goes on as before; only what is
seen of it is drawn here.
"""

from __future__ import annotations

import os
from typing import Any, Callable, Dict, List, NamedTuple, Optional, Tuple, Union

from PySide6 import QtCore, QtGui, QtWidgets

from ..core import fileformat
from . import i18n, icons
from .theme import C

WIDTH, LEFT = 680, 255
ROW, LEAST_ROW = 50, 36
# a pointer on its way across to the page passes over other rows
SETTLE = 160


class Entry(NamedTuple):
    """A line of a page: an action of the menu by its English name, or
    something to call."""

    icon: str
    text: str
    about: str
    does: Union[str, Callable[[], Any]]


class Command(NamedTuple):
    icon: str
    text: str
    # the action a click runs; "" opens the page, which is all it has
    does: str = ""
    page: Tuple[Entry, ...] = ()


def _font(widget, pixels: float, bold: bool = False) -> QtGui.QFont:
    font = QtGui.QFont(widget.font())
    font.setPixelSize(int(pixels))
    font.setBold(bold)
    return font


class _Row(QtWidgets.QAbstractButton):
    """Something to click, with a picture."""

    entered = QtCore.Signal()

    def __init__(self, parent, picture: str, text: str, about: str = "",
                 size: int = 28) -> None:
        super().__init__(parent)
        self.picture, self.about, self.size_ = picture, about, size
        self.setText(text)
        self.setAccessibleName(text)
        self.setAccessibleDescription(about)
        self.setFocusPolicy(QtCore.Qt.NoFocus)
        self.setAttribute(QtCore.Qt.WA_Hover)
        self.more = self.hot = False
        self.keys = ""                  # its shortcut, at the right end
        self.side = 12

    def enterEvent(self, event) -> None:
        super().enterEvent(event)
        self.entered.emit()

    def paintEvent(self, _event) -> None:
        p = QtGui.QPainter(self)
        w, h, on = self.width(), self.height(), self.isEnabled()
        if on and (self.hot or self.underMouse()):
            p.fillRect(self.rect(), QtGui.QColor(C.accent_soft))
        mark = icons.icon(self.picture, self.size_).pixmap(
            QtCore.QSize(self.size_, self.size_), self.devicePixelRatioF())
        p.setOpacity(1.0 if on else 0.4)
        p.drawPixmap(self.side, (h - self.size_) // 2, mark)
        p.setOpacity(1.0)
        left = self.side + self.size_ + 13
        room = QtCore.QRect(left, 0, w - left - (28 if self.more else 8), h)
        if self.keys:
            p.setFont(_font(self, 11))
            p.setPen(QtGui.QColor(C.text_dim if on else C.text_disabled))
            p.drawText(room, QtCore.Qt.AlignVCenter | QtCore.Qt.AlignRight,
                       self.keys)
            room.setRight(room.right() - 8
                          - p.fontMetrics().horizontalAdvance(self.keys))
        ink = QtGui.QColor(C.text if on else C.text_disabled)
        p.setPen(ink)
        p.setFont(_font(self, 15))
        middle = QtCore.Qt.AlignVCenter | QtCore.Qt.AlignLeft

        def line(box, text, cut=QtCore.Qt.ElideRight):
            p.drawText(box, middle, p.fontMetrics().elidedText(
                text, cut, box.width()))
        if self.about:
            half = h // 2
            line(room.adjusted(0, 3, 0, -half + 3), self.text())
            p.setFont(_font(self, 12))
            p.setPen(QtGui.QColor(C.text_dim if on else C.text_disabled))
            line(room.adjusted(0, half, 0, -4), self.about,
                 QtCore.Qt.ElideMiddle)
        else:
            line(room, self.text())
        if self.more:
            p.setRenderHint(QtGui.QPainter.Antialiasing)
            p.setPen(QtCore.Qt.NoPen)
            p.setBrush(ink)
            x, y = w - 18, h / 2.0
            p.drawPolygon(QtGui.QPolygonF([
                QtCore.QPointF(x, y - 4), QtCore.QPointF(x + 5, y),
                QtCore.QPointF(x, y + 4)]))


class _Pin(QtWidgets.QAbstractButton):
    """Kept at the head of the list, or not."""

    def __init__(self, parent, on: bool) -> None:
        super().__init__(parent)
        self.setCheckable(True)
        self.setChecked(on)
        self.setFixedWidth(34)
        self.setFocusPolicy(QtCore.Qt.NoFocus)
        self.setAttribute(QtCore.Qt.WA_Hover)
        self.setToolTip("Keep it at the top of the list")
        self.setAccessibleName("Keep it at the top of the list")

    def paintEvent(self, _event) -> None:
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.Antialiasing)
        on = self.isChecked()
        ink = QtGui.QColor(C.accent if on else C.text if self.underMouse()
                           else C.text_disabled)
        p.translate(self.width() / 2.0, self.height() / 2.0)
        p.rotate(0 if on else 90)
        p.setPen(QtGui.QPen(ink, 1.4))
        p.setBrush(ink if on else QtCore.Qt.NoBrush)
        p.drawRect(QtCore.QRectF(-3, -7, 6, 8))
        p.drawLine(QtCore.QPointF(-6, 1), QtCore.QPointF(6, 1))
        p.drawLine(QtCore.QPointF(0, 1), QtCore.QPointF(0, 8))


class FileMenu(QtWidgets.QMenu):
    """The commands on the left, their pages on the right."""

    def __init__(self, host) -> None:
        super().__init__(host)
        self.host = host
        self.commands: List[Optional[Command]] = []
        # what a line reads instead of its own words, by its action
        self.said: Dict[str, str] = {}
        self.panel: Optional[QtWidgets.QWidget] = None
        self.rows: List[Tuple[Command, _Row]] = []
        self.at = -1
        self.shown_page = ""
        self._wanted = -1
        self._settle = QtCore.QTimer(self)
        self._settle.setSingleShot(True)
        self._settle.setInterval(SETTLE)
        self._settle.timeout.connect(lambda: self.point_at(self._wanted))

    # ----------------------------------------------------------- its size

    def _row_height(self) -> int:
        rows = sum(1 for c in self.commands if c) or 1
        lines = 12 * (len(self.commands) - rows) + 24
        screen = self.host.screen() if self.host is not None else None
        tall = screen.availableGeometry().height() - 90 if screen else 900
        return max(LEAST_ROW, min(ROW, (tall - lines) // rows))

    def sizeHint(self) -> QtCore.QSize:
        rows = sum(1 for c in self.commands if c)
        return QtCore.QSize(WIDTH, rows * self._row_height()
                            + 12 * (len(self.commands) - rows) + 24)

    # ----------------------------------------------------------- building

    def named(self, name: str) -> Optional[QtGui.QAction]:
        for action in self.actions():
            if self.name_of(action) == name:
                return action
        return None

    @staticmethod
    def name_of(action: QtGui.QAction) -> str:
        """An action's English name, whatever language it is shown in."""
        return action.property("command") or i18n.english(
            action.text()).split("\t")[0]

    def _keys_of(self, does) -> str:
        action = self.named(does) if does and isinstance(does, str) else None
        return action.text().partition("\t")[2] if action else ""

    def _enabled(self, does) -> bool:
        if not isinstance(does, str):
            return True
        action = self.named(does)
        return action is not None and action.isEnabled()

    def run(self, does) -> None:
        """Put the menu away, then do it."""
        self.close()
        if isinstance(does, str):
            action = self.named(does)
            if action is None or not action.isEnabled():
                return
            does = action.trigger
        QtCore.QTimer.singleShot(0, self.host, does)

    def build(self) -> None:
        """Afresh each time it opens: what is greyed, what is recent and
        the colours are all as they are now."""
        if self.panel is not None:
            self.panel.hide()
            self.panel.deleteLater()
        size = self.sizeHint()
        self.panel = panel = QtWidgets.QWidget(self)
        panel.setObjectName("FilePanel")
        panel.setAttribute(QtCore.Qt.WA_StyledBackground)
        panel.setStyleSheet(
            "#FilePanel QWidget { background: transparent; }"
            "#FilePanel { background: %s; border: 1px solid %s; }"
            "#FilePanel #FileLeft { background: %s; }"
            "#FilePanel #FileLine { background: %s; }"
            "#FilePanel #FileFoot { background: %s; color: %s; border: 1px solid %s;"
            " border-radius: 0; padding: 6px 14px; }"
            "#FilePanel #FileFoot:hover { background: %s; }"
            % (C.panel_alt, C.border, C.panel, C.border_light, C.panel,
               C.text, C.border_light, C.accent_soft))
        panel.setGeometry(0, 0, size.width(), size.height())
        left = QtWidgets.QFrame(panel)
        left.setObjectName("FileLeft")
        left.setGeometry(1, 1, LEFT, size.height() - 2)
        self.rows = []
        y, tall = 11, self._row_height()
        for command in self.commands:
            if command is None:
                line = QtWidgets.QFrame(left)
                line.setObjectName("FileLine")
                line.setGeometry(14, y + 5, LEFT - 28, 1)
                y += 12
                continue
            row = _Row(left, command.icon, i18n.tr(command.text),
                       size=32 if tall > 40 else 24)
            row.side = 18
            row.more = bool(command.page)
            row.setEnabled(self._enabled(command.does) if command.does
                           else True)
            row.keys = self._keys_of(command.does)
            row.setGeometry(0, y, LEFT, tall)
            index = len(self.rows)
            row.entered.connect(lambda i=index: self._over(i))
            row.clicked.connect(lambda _=False, i=index: self.choose(i))
            self.rows.append((command, row))
            y += tall
        self.right = QtWidgets.QWidget(panel)
        self.right.setGeometry(LEFT + 1, 1, size.width() - LEFT - 2,
                               size.height() - 60)
        QtWidgets.QVBoxLayout(self.right).setContentsMargins(12, 10, 10, 0)
        foot = QtWidgets.QWidget(panel)
        foot.setGeometry(LEFT + 1, size.height() - 58,
                         size.width() - LEFT - 2, 56)
        buttons = QtWidgets.QHBoxLayout(foot)
        buttons.setContentsMargins(12, 8, 14, 12)
        buttons.addStretch(1)
        for text, does in (("Options", "Application Options..."),
                           ("Exit InventCraft", "Exit")):
            button = QtWidgets.QPushButton(i18n.tr(text), foot)
            button.setObjectName("FileFoot")
            button.setFocusPolicy(QtCore.Qt.NoFocus)
            button.setAutoDefault(False)
            button.clicked.connect(lambda _=False, d=does: self.run(d))
            buttons.addWidget(button)
        self.at = -1
        self._show_recent()
        panel.show()

    def _page(self, picture: str, title: str) -> QtWidgets.QVBoxLayout:
        """An empty page with its heading; what it fills scrolls."""
        outer = self.right.layout()
        while outer.count():
            old = outer.takeAt(0).widget()
            if old is not None:
                old.hide()
                old.deleteLater()
        head = QtWidgets.QWidget()
        line = QtWidgets.QHBoxLayout(head)
        line.setContentsMargins(6, 2, 0, 6)
        line.setSpacing(8)
        mark = QtWidgets.QLabel()
        mark.setPixmap(icons.icon(picture, 22).pixmap(22, 22))
        line.addWidget(mark)
        name = QtWidgets.QLabel(i18n.tr(title))
        name.setFont(_font(name, 17, True))
        name.setStyleSheet("font-size: 17px; font-weight: 600;")
        line.addWidget(name, 1)
        outer.addWidget(head)
        area = QtWidgets.QScrollArea()
        area.setWidgetResizable(True)
        area.setFrameShape(QtWidgets.QFrame.NoFrame)
        area.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarAlwaysOff)
        body = QtWidgets.QWidget()
        body.setObjectName("FilePage")
        area.setWidget(body)
        inside = QtWidgets.QVBoxLayout(body)
        inside.setContentsMargins(0, 0, 0, 0)
        inside.setSpacing(2)
        outer.addWidget(area, 1)
        self.shown_page = title
        self.entries: List[_Row] = []
        return inside

    def _show_page(self, command: Command) -> None:
        inside = self._page(command.icon, command.text)
        for entry in command.page:
            row = _Row(None, entry.icon, i18n.tr(self.said.get(
                       entry.does, entry.text) if isinstance(entry.does, str)
                       else entry.text),
                       i18n.tr(entry.about))
            row.setFixedHeight(50)
            row.setEnabled(self._enabled(entry.does))
            row.keys = self._keys_of(entry.does)
            row.entered.connect(self._settle.stop)
            row.clicked.connect(lambda _=False, d=entry.does: self.run(d))
            inside.addWidget(row)
            self.entries.append(row)
        inside.addStretch(1)

    def _show_recent(self) -> None:
        inside = self._page("recent_docs", "Recent Documents")
        project = self.host.start_page.projects.active()
        for entry in project.recent_in_order():
            path = entry["path"]
            here = os.path.exists(path)
            name = os.path.basename(path)
            row = _Row(None, {
                fileformat.ASSEMBLY: "doc_assembly",
                fileformat.CAM: "doc_cam",
                fileformat.DRAWING: "doc_drawing"}.get(
                    entry.get("type") or "", "doc_part"),
                name if here else "%s %s" % (name, i18n.tr("(missing)")),
                os.path.normpath(os.path.dirname(path)))
            row.setToolTip(os.path.normpath(path))
            row.setEnabled(here)
            row.entered.connect(self._settle.stop)
            row.clicked.connect(lambda _=False, p=path: self.run(
                lambda: self.host.open_path(p)))
            pin = _Pin(None, bool(entry.get("pinned")))
            pin.clicked.connect(lambda on, p=path: self._pinned(p, on))
            line = QtWidgets.QWidget()
            line.setFixedHeight(46)
            both = QtWidgets.QHBoxLayout(line)
            both.setContentsMargins(0, 0, 0, 0)
            both.setSpacing(0)
            row.setSizePolicy(QtWidgets.QSizePolicy.Expanding,
                              QtWidgets.QSizePolicy.Expanding)
            pin.setSizePolicy(QtWidgets.QSizePolicy.Fixed,
                              QtWidgets.QSizePolicy.Expanding)
            both.addWidget(row, 1)
            both.addWidget(pin)
            inside.addWidget(line)
            row.pin = pin
            self.entries.append(row)
        if not project.recent:
            none = QtWidgets.QLabel(i18n.tr("Nothing opened yet."))
            none.setContentsMargins(6, 4, 0, 0)
            none.setStyleSheet("color: %s;" % C.text_dim)
            inside.addWidget(none)
        inside.addStretch(1)

    def _pinned(self, path: str, on: bool) -> None:
        self.host.start_page.projects.active().pin(path, on)
        # once the click that asked for it is over
        QtCore.QTimer.singleShot(0, self, self._recent_again)

    def _recent_again(self) -> None:
        if self.isVisible() and self.shown_page == "Recent Documents":
            self._show_recent()

    # ----------------------------------------------------------- pointing

    def _over(self, index: int) -> None:
        self._wanted = index
        self._settle.start()

    def point_at(self, index: int) -> None:
        """A command's page, or the recent documents for one without."""
        if not 0 <= index < len(self.rows):
            return
        self._settle.stop()
        self.at = index
        for i, (_command, row) in enumerate(self.rows):
            row.hot = i == index
            row.update()
        command, row = self.rows[index]
        if command.page and row.isEnabled():
            if self.shown_page != command.text:
                self._show_page(command)
        elif self.shown_page != "Recent Documents":
            self._show_recent()

    def choose(self, index: int) -> None:
        command, _row = self.rows[index]
        if command.does:
            self.run(command.does)
        else:
            self.point_at(index)

    # -- what a menu would have done with its own drawing --------------------

    def showEvent(self, event) -> None:
        self.build()
        super().showEvent(event)

    def hideEvent(self, event) -> None:
        self._settle.stop()
        super().hideEvent(event)

    def paintEvent(self, _event) -> None:
        """All of it is the panel's."""

    def _inside(self, event) -> bool:
        return self.rect().contains(event.position().toPoint())

    def mousePressEvent(self, event) -> None:
        if not self._inside(event):
            super().mousePressEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if not self._inside(event):
            super().mouseReleaseEvent(event)

    def mouseMoveEvent(self, _event) -> None:
        pass

    def keyPressEvent(self, event) -> None:
        key = event.key()
        if key in (QtCore.Qt.Key_Down, QtCore.Qt.Key_Up) and self.rows:
            step = 1 if key == QtCore.Qt.Key_Down else -1
            at = self.at if self.at >= 0 or step > 0 else 0
            for _ in self.rows:
                at = (at + step) % len(self.rows)
                if self.rows[at][1].isEnabled():
                    break
            self.point_at(at)
        elif key in (QtCore.Qt.Key_Return, QtCore.Qt.Key_Enter):
            if self.at >= 0 and self.rows[self.at][1].isEnabled():
                self.choose(self.at)
        elif key == QtCore.Qt.Key_Escape:
            self.close()
