"""News from IITEG in the window: the bar a notice comes up in, the window
it opens to, and the badge beside Suggest or report that keeps notices
put off for later (see core/news.py)."""
from __future__ import annotations

import os
import threading
from typing import Dict, List, Optional

from PySide6 import QtCore, QtGui, QtWidgets

from ..core import news
from . import icons
from .theme import C

# a notice comes up this long after the window is up, never in the way of
# opening something
DELAY_MS = 4000


def news_enabled() -> bool:
    return _LIVE[0].state.enabled if _LIVE else news.State().enabled


_LIVE = []         # the window's controller, whose record is kept too


def set_news_enabled(on: bool) -> None:
    states = [c.state for c in _LIVE] or [news.State()]
    for state in states:
        state.enabled = bool(on)
        state.save()


def splash_picture(credit: str = "Model by @your-name") -> QtGui.QPixmap:
    """The loading screen as it looks now, the machine on it outlined as
    where a community model goes, and its credit under it."""
    from .. import __version__
    from .splash import Splash
    splash = Splash(__version__)
    splash.status = "Loading"
    picture = splash.grab()
    p = QtGui.QPainter(picture)
    p.setRenderHint(QtGui.QPainter.Antialiasing)
    # where the machine stands: right of the panel's middle, over its edge
    spot = QtCore.QRectF(picture.width() * 0.47, picture.height() * 0.04,
                         picture.width() * 0.51, picture.height() * 0.86)
    pen = QtGui.QPen(splash.colour, 3, QtCore.Qt.DashLine)
    p.setPen(pen)
    p.setBrush(QtCore.Qt.NoBrush)
    p.drawRoundedRect(spot, 14, 14)
    font = QtGui.QFont("Segoe UI", 15)
    font.setBold(True)
    p.setFont(font)
    text = "Your model here   \u2022   %s" % credit
    width = QtGui.QFontMetricsF(font).horizontalAdvance(text) + 36
    left = min(max(spot.center().x() - width / 2.0, 4.0),
               picture.width() - width - 4.0)
    label = QtCore.QRectF(left, spot.bottom() - 2, width, 34)
    p.setPen(QtCore.Qt.NoPen)
    label_ground = QtGui.QColor(splash.deep)
    label_ground.setAlpha(225)
    p.setBrush(label_ground)
    p.drawRoundedRect(label, 8, 8)
    p.setPen(QtGui.QColor("white"))
    p.drawText(label, QtCore.Qt.AlignCenter, text)
    p.end()
    splash.deleteLater()
    return picture


def notice_picture(notice: news.Notice) -> Optional[QtGui.QPixmap]:
    """A notice's picture: one the program draws, or one from IITEG's own
    sites, fetched (a few seconds at most) and kept; None without one."""
    if not notice.image:
        return None
    if notice.image == "app:splash":
        return splash_picture()
    import hashlib
    from ..core import prefs, update
    folder = prefs.config_path("news-pictures")
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, hashlib.sha1(
        notice.image.encode("utf-8")).hexdigest()[:16])
    if not os.path.exists(path):
        try:
            data = update.fetch(notice.image, timeout=5.0)
            with open(path, "wb") as handle:
                handle.write(data)
        except Exception:                               # noqa: BLE001
            return None
    picture = QtGui.QPixmap(path)
    return None if picture.isNull() else picture


class NewsBar(QtWidgets.QFrame):
    """The strip a notice comes up in, above the work, never in front."""

    open_requested = QtCore.Signal()
    later_requested = QtCore.Signal()
    dismiss_requested = QtCore.Signal()

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("NewsBar")
        self.setVisible(False)
        self.setStyleSheet(
            "#NewsBar { background: %s; border-bottom: 1px solid %s; }"
            % (C.accent_soft, C.accent))
        row = QtWidgets.QHBoxLayout(self)
        row.setContentsMargins(12, 7, 10, 7)
        row.setSpacing(10)
        mark = QtWidgets.QLabel()
        mark.setPixmap(icons.brand_pixmap(18, self.devicePixelRatioF()))
        mark.setStyleSheet("background: transparent;")
        row.addWidget(mark)
        self.message = QtWidgets.QLabel("")
        self.message.setStyleSheet("background: transparent; color: %s;"
                                   % C.text)
        self.message.setTextFormat(QtCore.Qt.PlainText)
        row.addWidget(self.message, 1)
        self.open_button = QtWidgets.QPushButton("Open")
        self.open_button.setProperty("primary", True)
        self.open_button.clicked.connect(self.open_requested.emit)
        row.addWidget(self.open_button)
        later = QtWidgets.QPushButton("Later")
        later.setToolTip("It comes back at the next start, and waits under "
                         "the news button until then")
        later.clicked.connect(self.later_requested.emit)
        row.addWidget(later)
        never = QtWidgets.QPushButton("Don't show again")
        never.clicked.connect(self.dismiss_requested.emit)
        row.addWidget(never)

    def show_notice(self, notice: news.Notice) -> None:
        first = notice.body.strip().splitlines()[0] if notice.body.strip() \
            else ""
        if len(first) > 120:
            first = first[:117] + "..."
        self.message.setText("%s   %s" % (notice.title, first)
                             if first else notice.title)
        if notice.kind == "changelog":
            # the notes are markdown: their first line, without the marks
            self.message.setText(notice.title)
        self.open_button.setText({"stars": "Rate", "question": "Answer",
                                  "project": "Send yours",
                                  "changelog": "What's new"}.get(
                                      notice.kind, "Read"))
        self.setVisible(True)


class StarRow(QtWidgets.QWidget):
    """One to five stars, picked by clicking."""

    changed = QtCore.Signal(int)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        row = QtWidgets.QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(2)
        self.value = 0
        self.buttons: List[QtWidgets.QToolButton] = []
        for n in range(1, 6):
            b = QtWidgets.QToolButton(self)
            b.setCursor(QtCore.Qt.PointingHandCursor)
            b.setAutoRaise(True)
            b.setToolTip("%d of 5" % n)
            b.clicked.connect(lambda _=False, k=n: self.set_value(k))
            row.addWidget(b)
            self.buttons.append(b)
        row.addStretch(1)
        self.set_value(0)

    def set_value(self, n: int) -> None:
        self.value = n
        for k, b in enumerate(self.buttons, 1):
            b.setText("★" if k <= n else "☆")
            b.setStyleSheet("QToolButton { font-size: 26px; color: %s;"
                            " border: none; }"
                            % (C.accent if k <= n else C.text_dim))
        self.changed.emit(n)


class NoticeDialog(QtWidgets.QDialog):
    """A notice in full, with what it asks for.  ``result_action`` after:
    "answered", "later" or "dismissed"."""

    def __init__(self, host, notice: news.Notice) -> None:
        super().__init__(host)
        self.host, self.notice = host, notice
        self.result_action = "later"
        self.setWindowTitle("News from InventCraft")
        self.resize(560, 420)
        layout = QtWidgets.QVBoxLayout(self)
        title = QtWidgets.QLabel(notice.title)
        title.setWordWrap(True)
        title.setStyleSheet("font-size: 17px; font-weight: 600;")
        layout.addWidget(title)
        picture = notice_picture(notice)
        if picture is not None and not picture.isNull():
            shown = QtWidgets.QLabel()
            shown.setPixmap(picture.scaledToWidth(
                520, QtCore.Qt.SmoothTransformation))
            shown.setAlignment(QtCore.Qt.AlignCenter)
            layout.addWidget(shown)
        if notice.kind == "changelog":
            # the release notes in full, as written: headings, bold, lists
            self.resize(680, 620)
            notes = QtWidgets.QTextBrowser()
            notes.setOpenExternalLinks(False)
            notes.setOpenLinks(False)
            notes.setMarkdown(notice.body)
            layout.addWidget(notes, 1)
        elif notice.body:
            body = QtWidgets.QLabel(notice.body)
            body.setTextFormat(QtCore.Qt.PlainText)
            body.setWordWrap(True)
            layout.addWidget(body)
        if notice.link:
            link = QtWidgets.QPushButton(notice.link.get("label") or "Open")
            link.clicked.connect(lambda: QtGui.QDesktopServices.openUrl(
                QtCore.QUrl(notice.link["url"])))
            layout.addWidget(link, 0, QtCore.Qt.AlignLeft)

        self.stars = self.text = self.choice = None
        self.file_edit = self.tag_edit = self.consent = None
        kind = notice.kind
        if kind == "stars":
            self.stars = StarRow(self)
            layout.addWidget(self.stars)
            self.text = QtWidgets.QPlainTextEdit()
            self.text.setPlaceholderText("Anything to add? (optional)")
            self.text.setFixedHeight(80)
            layout.addWidget(self.text)
        elif kind == "question":
            if notice.choices:
                self.choice = QtWidgets.QButtonGroup(self)
                for n, label in enumerate(notice.choices):
                    radio = QtWidgets.QRadioButton(label)
                    self.choice.addButton(radio, n)
                    layout.addWidget(radio)
            self.text = QtWidgets.QPlainTextEdit()
            self.text.setPlaceholderText(
                "Your answer" if not notice.choices
                else "Anything to add? (optional)")
            self.text.setFixedHeight(90)
            layout.addWidget(self.text)
        elif kind == "project":
            self._project_fields(layout)

        if notice.kind != "changelog":
            layout.addStretch(1)
        self.status = QtWidgets.QLabel("")
        self.status.setWordWrap(True)
        self.status.setStyleSheet("color: %s;" % C.warn)
        layout.addWidget(self.status)
        buttons = QtWidgets.QHBoxLayout()
        never = QtWidgets.QPushButton("Don't show again")
        never.clicked.connect(lambda: self._close("dismissed"))
        later = QtWidgets.QPushButton("Later")
        later.setToolTip("It comes back at the next start, and waits under "
                         "the news button until then")
        later.clicked.connect(lambda: self._close("later"))
        buttons.addWidget(never)
        buttons.addStretch(1)
        buttons.addWidget(later)
        self.send_button = QtWidgets.QPushButton(
            "OK" if kind in ("info", "changelog") else "Send")
        self.send_button.setProperty("primary", True)
        self.send_button.setDefault(True)
        self.send_button.clicked.connect(self._send)
        buttons.addWidget(self.send_button)
        layout.addLayout(buttons)

    def _project_fields(self, layout) -> None:
        notice = self.notice
        for n, step in enumerate(notice.steps, 1):
            label = QtWidgets.QLabel("%d.  %s" % (n, step))
            label.setWordWrap(True)
            layout.addWidget(label)
        assembly = QtWidgets.QPushButton(icons.icon("save_as", 16),
                                         "Save Copy As Part...")
        assembly.setToolTip("Turn the open assembly into one part file, "
                            "each component a body in its own colours, "
                            "to send as one file")
        assembly.clicked.connect(self._save_as_part)
        layout.addWidget(assembly, 0, QtCore.Qt.AlignLeft)
        pick = QtWidgets.QHBoxLayout()
        self.file_edit = QtWidgets.QLineEdit()
        self.file_edit.setPlaceholderText("The .icpart to send")
        entry = getattr(getattr(self.host, "session", None), "active", None)
        path = getattr(getattr(entry, "document", None), "path", "") or ""
        if path.lower().endswith(".icpart"):
            self.file_edit.setText(path)
        browse = QtWidgets.QPushButton("Browse...")
        browse.clicked.connect(self._browse)
        pick.addWidget(self.file_edit, 1)
        pick.addWidget(browse)
        layout.addLayout(pick)
        self.tag_edit = QtWidgets.QLineEdit()
        self.tag_edit.setPlaceholderText(
            "Credit as: your name or @tag, as it should show")
        layout.addWidget(self.tag_edit)
        self.consent = QtWidgets.QCheckBox(
            "I made this, and it may be shown on InventCraft's loading "
            "screen and website with this credit")
        layout.addWidget(self.consent)

    def _browse(self) -> None:
        path, _ = QtWidgets.QFileDialog.getOpenFileName(
            self, "The part to send", self.file_edit.text() or "",
            "InventCraft part (*.icpart)")
        if path:
            self.file_edit.setText(path)

    def _save_as_part(self) -> None:
        if not getattr(self.host, "in_assembly", False):
            self.status.setText("Open the assembly first, then press this "
                                "again.")
            return
        written = self.host.save_copy_as_part()
        if written:
            self.file_edit.setText(written)
            self.status.setText("")

    def answer(self) -> Optional[Dict]:
        """What was given, or None with the reason shown, when something
        is still missing."""
        kind = self.notice.kind
        out: Dict = {}
        if kind == "stars":
            if not self.stars.value:
                self.status.setText("Pick how many stars first.")
                return None
            out["stars"] = self.stars.value
            if self.text.toPlainText().strip():
                out["text"] = self.text.toPlainText().strip()[:4000]
        elif kind == "question":
            if self.choice is not None and self.choice.checkedButton():
                out["choice"] = self.choice.checkedButton().text()
            if self.text.toPlainText().strip():
                out["text"] = self.text.toPlainText().strip()[:4000]
            if not out:
                self.status.setText("Write or pick an answer first.")
                return None
        elif kind == "project":
            path = self.file_edit.text().strip()
            problem = news.check_project(path)
            if problem:
                self.status.setText(problem)
                return None
            if not self.tag_edit.text().strip():
                self.status.setText("Say how to credit you.")
                return None
            if not self.consent.isChecked():
                self.status.setText("Tick the box to say it may be shown.")
                return None
            out = {"file": path, "tag": self.tag_edit.text().strip()[:80],
                   "consent": True}
        return out

    def _send(self) -> None:
        if self.notice.kind in ("info", "changelog"):
            self._close("answered")
            return
        given = self.answer()
        if given is None:
            return
        QtWidgets.QApplication.setOverrideCursor(QtCore.Qt.WaitCursor)
        try:
            sent = news.send_answer(self.notice, given)
        finally:
            QtWidgets.QApplication.restoreOverrideCursor()
        if not sent:
            self.status.setText("It could not be sent just now. Try again "
                                "later: it waits under the news button.")
            return
        QtWidgets.QMessageBox.information(self, "Thank you",
                                          "Sent. Thank you!")
        self._close("answered")

    def _close(self, action: str) -> None:
        self.result_action = action
        self.accept()


class _Fetched(QtCore.QObject):
    done = QtCore.Signal(list)


class NewsController(QtCore.QObject):
    """Fetches the news once at start, brings one notice up, and keeps the
    badge beside Suggest or report up to date."""

    def __init__(self, host, button: QtWidgets.QToolButton,
                 bar: NewsBar) -> None:
        super().__init__(host)
        self.host, self.button, self.bar = host, button, bar
        self.notices: List[news.Notice] = []
        self.state = news.State()
        _LIVE[:] = [self]
        self.current: Optional[news.Notice] = None
        self._fetched = _Fetched()
        self._fetched.done.connect(self._arrived)
        bar.open_requested.connect(lambda: self.open(self.current))
        bar.later_requested.connect(lambda: self._act(self.current, "later"))
        bar.dismiss_requested.connect(
            lambda: self._act(self.current, "dismissed"))
        button.clicked.connect(self.show_menu)
        self._refresh_badge()

    def on_start(self) -> None:
        if not news_enabled():
            return
        QtCore.QTimer.singleShot(DELAY_MS, self.fetch)

    def fetch(self) -> None:
        def run():
            found = news.fetch()
            # after an update, this version's notes come first
            notes = news.whats_new()
            if notes is not None and notes.id not in {n.id for n in found}:
                found.insert(0, notes)
            self._fetched.done.emit(found)
        threading.Thread(target=run, daemon=True).start()

    def _arrived(self, notices: list) -> None:
        self.notices = notices
        self._refresh_badge()
        first = news.to_show(self.notices, self.state)
        if first is not None:
            self.current = first
            self.bar.show_notice(first)

    def waiting(self) -> List[news.Notice]:
        return news.waiting(self.notices, self.state)

    def _refresh_badge(self) -> None:
        count = len(self.waiting())
        self.button.setVisible(count > 0)
        self.button.setText("%d news" % count)

    def open(self, notice: Optional[news.Notice]) -> None:
        if notice is None:
            return
        self.bar.setVisible(False)
        dialog = NoticeDialog(self.host, notice)
        dialog.exec()
        self._act(notice, dialog.result_action)

    def _act(self, notice: Optional[news.Notice], action: str) -> None:
        if notice is None:
            return
        if action == "answered":
            self.state.answer(notice.id)
        elif action == "dismissed":
            self.state.dismiss(notice.id)
        else:
            self.state.put_off(notice.id)
        if notice is self.current:
            self.bar.setVisible(False)
            self.current = None
        self._refresh_badge()

    def show_menu(self) -> None:
        menu = QtWidgets.QMenu(self.host)
        for notice in self.waiting():
            menu.addAction(notice.title or notice.id).triggered.connect(
                lambda _=False, n=notice: self.open(n))
        menu.addSeparator()
        toggle = menu.addAction("Show news from InventCraft")
        toggle.setCheckable(True)
        toggle.setChecked(news_enabled())
        toggle.triggered.connect(set_news_enabled)
        menu.exec(self.button.mapToGlobal(
            QtCore.QPoint(0, self.button.height())))
