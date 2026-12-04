"""The Suggest button: a suggestion or a problem, sent straight to IITEG.

It lands on IITEG's own board, read by the people building InventCraft,
not in a public tracker. Offline it waits in a small queue beside the
preferences and goes the next time the application starts with a
connection. Nothing is sent but what is typed, the version, the
operating system, and the pictures added to it: screenshots of the window
or picture files, at most a few, made small before they go.
"""
from __future__ import annotations

import base64
import json
import os
import platform
import threading
import urllib.request
from typing import Dict, List

from PySide6 import QtCore, QtGui, QtWidgets

from .. import __version__
from ..core import prefs

ENDPOINT = "https://api.iiteg.com/inventcraft-feedback.php"
QUEUE = "feedback-queue.json"
# pictures sent with one message: how many, and how big each may be
MAX_PICTURES = 3
PICTURE_SIDE = 1600
PICTURE_BYTES = 1_500_000


def _queue_path() -> str:
    return prefs.config_path(QUEUE)


def _read_queue() -> List[Dict[str, str]]:
    try:
        with open(_queue_path(), encoding="utf-8") as handle:
            data = json.load(handle)
        return data if isinstance(data, list) else []
    except (OSError, ValueError):
        return []


def _write_queue(items: List[Dict[str, str]]) -> None:
    try:
        os.makedirs(os.path.dirname(_queue_path()), exist_ok=True)
        with open(_queue_path(), "w", encoding="utf-8") as handle:
            json.dump(items, handle)
    except OSError:
        pass


def _post(message: Dict[str, object], timeout: float) -> int:
    """The server's answer to one message: its HTTP status, 0 for none."""
    import urllib.error
    body = json.dumps(message).encode("utf-8")
    request = urllib.request.Request(
        ENDPOINT, data=body, method="POST",
        headers={"Content-Type": "application/json",
                 "User-Agent": "InventCraft/%s" % __version__})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as reply:
            return int(reply.status)
    except urllib.error.HTTPError as exc:
        return int(exc.code)
    except Exception:
        return 0


def send(message: Dict[str, object], timeout: float = 30.0) -> bool:
    """One message to the server; True when it took it.

    A server that turns the pictures down (too big, or one that does not
    take pictures yet) still gets the words: sent again without them, and
    saying so, rather than kept back for ever."""
    status = _post(message, timeout)
    if 200 <= status < 300:
        return True
    if message.get("images") and status in (400, 413, 422):
        plain = dict(message)
        count = len(plain.pop("images"))
        plain["text"] = "%s\n\n(%d picture(s) could not be sent)" % (
            plain.get("text", ""), count)
        return 200 <= _post(plain, timeout) < 300
    return False


def flush_queue() -> None:
    """Whatever waited while offline, sent now, in the background."""
    waiting = _read_queue()
    if not waiting:
        return

    def run():
        left = [m for m in waiting if not send(m)]
        _write_queue(left)
    threading.Thread(target=run, daemon=True).start()


def message(kind: str, text: str, email: str = "",
            pictures=()) -> Dict[str, object]:
    out = {"kind": kind, "text": text, "email": email,
           "version": __version__,
           "os": "%s %s" % (platform.system(), platform.release())}
    if pictures:
        out["images"] = [{"name": name, "data": base64.b64encode(
            data).decode("ascii")} for name, data in pictures]
    return out


def picture_bytes(image: QtGui.QImage) -> bytes:
    """A picture made small enough to send: no side over PICTURE_SIDE,
    a PNG for a screenshot's sharp lines, a JPEG when the PNG is too big
    (a photo, say)."""
    if image.isNull():
        return b""
    if max(image.width(), image.height()) > PICTURE_SIDE:
        image = image.scaled(PICTURE_SIDE, PICTURE_SIDE,
                             QtCore.Qt.KeepAspectRatio,
                             QtCore.Qt.SmoothTransformation)

    def encode(fmt: str, quality: int = -1) -> bytes:
        buffer = QtCore.QBuffer()
        buffer.open(QtCore.QIODevice.WriteOnly)
        image.save(buffer, fmt, quality)
        return bytes(buffer.data())
    data = encode("PNG")
    for quality in (85, 70, 55):
        if len(data) <= PICTURE_BYTES:
            break
        data = encode("JPG", quality)
    return data if len(data) <= PICTURE_BYTES else b""


class FeedbackDialog(QtWidgets.QDialog):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Suggest or Report a Problem")
        layout = QtWidgets.QVBoxLayout(self)
        intro = QtWidgets.QLabel(
            "Goes straight to the people building InventCraft. Say what "
            "you would like, or what went wrong and what you were doing.")
        intro.setWordWrap(True)
        layout.addWidget(intro)

        kinds = QtWidgets.QHBoxLayout()
        self.suggestion = QtWidgets.QRadioButton("Suggestion")
        self.problem = QtWidgets.QRadioButton("Problem")
        self.suggestion.setChecked(True)
        kinds.addWidget(self.suggestion)
        kinds.addWidget(self.problem)
        kinds.addStretch(1)
        layout.addLayout(kinds)

        self.text = QtWidgets.QPlainTextEdit()
        self.text.setPlaceholderText("Your suggestion or problem")
        layout.addWidget(self.text, 1)

        # screenshots and pictures: what something looks like says more
        # than a paragraph about it
        self.pictures = []          # (name, bytes)
        row = QtWidgets.QHBoxLayout()
        self.shot_button = QtWidgets.QPushButton("Screenshot of InventCraft")
        self.shot_button.setToolTip(
            "A picture of the InventCraft window as it is behind this box")
        self.shot_button.clicked.connect(self.add_screenshot)
        self.file_button = QtWidgets.QPushButton("Add picture...")
        self.file_button.setToolTip("A picture file: a screenshot or a photo")
        self.file_button.clicked.connect(self.add_picture_file)
        row.addWidget(self.shot_button)
        row.addWidget(self.file_button)
        row.addStretch(1)
        layout.addLayout(row)
        self.strip = QtWidgets.QHBoxLayout()
        self.strip.setSpacing(6)
        strip_host = QtWidgets.QWidget()
        strip_host.setLayout(self.strip)
        layout.addWidget(strip_host)

        self.email = QtWidgets.QLineEdit()
        self.email.setPlaceholderText("Email, only if you would like a reply")
        layout.addWidget(self.email)

        note = QtWidgets.QLabel("Sent with the version (%s), the operating "
                                "system and any pictures added, nothing "
                                "else." % __version__)
        note.setProperty("hint", True)
        layout.addWidget(note)

        buttons = QtWidgets.QDialogButtonBox()
        self.send_button = buttons.addButton(
            "Send", QtWidgets.QDialogButtonBox.AcceptRole)
        buttons.addButton(QtWidgets.QDialogButtonBox.Cancel)
        buttons.accepted.connect(self._send)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.resize(480, 360)

    # -- pictures --------------------------------------------------------

    def add_picture(self, image: QtGui.QImage, name: str) -> bool:
        if len(self.pictures) >= MAX_PICTURES:
            QtWidgets.QMessageBox.information(
                self, "Pictures",
                "At most %d pictures go with one message." % MAX_PICTURES)
            return False
        data = picture_bytes(image)
        if not data:
            QtWidgets.QMessageBox.information(
                self, "Pictures", "That picture could not be used.")
            return False
        self.pictures.append((name, data))
        self._show_strip()
        return True

    def add_screenshot(self) -> bool:
        """The main window as it stands, with this box out of the way."""
        window = self.parent()
        while window is not None and window.parent() is not None:
            window = window.parent()
        if window is None:
            return False
        self.hide()
        QtWidgets.QApplication.processEvents()
        try:
            shot = window.grab().toImage()
        finally:
            self.show()
        return self.add_picture(shot, "screenshot-%d.png"
                                % (len(self.pictures) + 1))

    def add_picture_file(self) -> bool:
        path, _f = QtWidgets.QFileDialog.getOpenFileName(
            self, "Add picture", "",
            "Pictures (*.png *.jpg *.jpeg *.bmp *.gif *.webp)")
        if not path:
            return False
        return self.add_picture(QtGui.QImage(path), os.path.basename(path))

    def _show_strip(self) -> None:
        while self.strip.count():
            item = self.strip.takeAt(0)
            if item.widget() is not None:
                item.widget().deleteLater()
        for index, (name, data) in enumerate(self.pictures):
            thumb = QtGui.QPixmap()
            thumb.loadFromData(data)
            button = QtWidgets.QToolButton()
            button.setIcon(QtGui.QIcon(thumb.scaled(
                96, 64, QtCore.Qt.KeepAspectRatio,
                QtCore.Qt.SmoothTransformation)))
            button.setIconSize(QtCore.QSize(96, 64))
            button.setToolTip("%s - click to take it out" % name)
            button.clicked.connect(lambda _c=False, i=index: self.remove(i))
            self.strip.addWidget(button)
        self.strip.addStretch(1)

    def remove(self, index: int) -> None:
        if 0 <= index < len(self.pictures):
            del self.pictures[index]
            self._show_strip()

    def _send(self) -> None:
        text = self.text.toPlainText().strip()
        if not text:
            self.text.setFocus()
            return
        item = message("problem" if self.problem.isChecked() else "suggestion",
                       text[:4000], self.email.text().strip(),
                       self.pictures)
        self.send_button.setEnabled(False)
        QtWidgets.QApplication.setOverrideCursor(QtCore.Qt.WaitCursor)
        try:
            sent = send(item)
        finally:
            QtWidgets.QApplication.restoreOverrideCursor()
        if not sent:
            _write_queue(_read_queue() + [item])
            QtWidgets.QMessageBox.information(
                self, "Kept for later",
                "There is no connection right now. It will be sent the "
                "next time InventCraft starts online.")
        else:
            QtWidgets.QMessageBox.information(self, "Thank you",
                                              "Sent. Thank you!")
        self.accept()
