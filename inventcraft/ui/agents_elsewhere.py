"""Agents on other computers: switch the network server on while this
window is open, and give each computer a key of its own (mcp/access.py)."""
from __future__ import annotations

import os
import socket
import subprocess
import sys
import time

from PySide6 import QtCore, QtGui, QtWidgets

from ..mcp import access

PORT = 8765
BIND = "0.0.0.0"            # every network this computer is on


class Server:
    """The network server, a process of its own that ends with this one:
    it stops when the pipe to it closes, however that comes about."""

    def __init__(self) -> None:
        self.process = None
        # one port, for the server and for what the keys say
        self.folder, self.address, self.port = "", "", PORT
        self.log = None

    @property
    def running(self) -> bool:
        return self.process is not None and self.process.poll() is None

    def start(self, folder: str) -> None:
        import tempfile

        from ..mcp import selftest
        if self.running:
            return
        port = self.port
        probe = socket.socket()
        try:
            probe.bind((BIND, port))
        except OSError:
            raise ValueError("Port %d is in use by another program." % port)
        finally:
            probe.close()
        exe, args = selftest._command()
        env = dict(os.environ)
        if not getattr(sys, "frozen", False):
            here = os.path.dirname(os.path.dirname(os.path.dirname(
                os.path.abspath(__file__))))
            env["PYTHONPATH"] = here + os.pathsep + env.get("PYTHONPATH", "")
        self.log = tempfile.TemporaryFile()
        self.process = subprocess.Popen(
            [exe, *args, "--transport", "streamable-http", "--bind",
             BIND, "--port", str(port), "--https", "--until-closed",
             "--host", "auto", "--allow-dir", folder],
            cwd=folder, env=env, stdin=subprocess.PIPE, stdout=self.log,
            stderr=self.log,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        self.folder = folder
        self.address = (access.addresses() or [socket.gethostname()])[0]

    def answers(self) -> bool:
        try:
            socket.create_connection(("127.0.0.1", self.port), 0.2).close()
            return True
        except OSError:
            return False

    def said(self) -> str:
        """The last thing it wrote, for when it did not start."""
        try:
            self.log.seek(0)
            lines = self.log.read().decode("utf-8", "replace").strip()
            return lines.splitlines()[-1] if lines else ""
        except (OSError, ValueError, AttributeError):
            return ""

    def stop(self) -> None:
        process, self.process = self.process, None
        if process is None:
            return
        try:
            process.stdin.close()
            process.wait(5)
        except (OSError, subprocess.TimeoutExpired):
            process.kill()


def server_of(window) -> Server:
    held = getattr(window, "agent_network", None)
    if held is None:
        held = window.agent_network = Server()
    return held


def _when(stamp: float, none: str) -> str:
    return time.strftime("%Y-%m-%d %H:%M", time.localtime(stamp)) \
        if stamp else none


class AgentsElsewhereDialog(QtWidgets.QDialog):
    """Preferences, AI: Other Computers."""

    def __init__(self, window, parent=None) -> None:
        super().__init__(parent or window)
        self.setWindowTitle("Agents on Other Computers")
        self.server = server_of(window)
        self.resize(640, 460)
        outer = QtWidgets.QVBoxLayout(self)
        note = QtWidgets.QLabel(
            "An agent on another computer in your network can work with "
            "InventCraft here. Each computer has a key of its own. It works "
            "while this window is open, over an encrypted connection, and "
            "only in the folder you choose.")
        note.setWordWrap(True)
        note.setProperty("hint", True)
        outer.addWidget(note)

        row = QtWidgets.QHBoxLayout()
        self.folder = QtWidgets.QLineEdit(self.server.folder)
        self.folder.setPlaceholderText("The folder they may use")
        self.browse = QtWidgets.QPushButton("Browse...")
        self.browse.clicked.connect(self._browse)
        row.addWidget(QtWidgets.QLabel("Folder"))
        row.addWidget(self.folder, 1)
        row.addWidget(self.browse)
        outer.addLayout(row)
        self.on_box = QtWidgets.QCheckBox("Let other computers connect")
        self.on_box.clicked.connect(self._switch)
        outer.addWidget(self.on_box)
        self.state = QtWidgets.QLabel()
        self.state.setWordWrap(True)
        self.state.setTextInteractionFlags(QtCore.Qt.TextSelectableByMouse)
        outer.addWidget(self.state)

        self.table = QtWidgets.QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(
            ["Computer", "May", "Made", "Last used", "Works until"])
        self.table.verticalHeader().hide()
        self.table.setSelectionBehavior(
            QtWidgets.QAbstractItemView.SelectRows)
        self.table.setEditTriggers(
            QtWidgets.QAbstractItemView.NoEditTriggers)
        self.table.horizontalHeader().setSectionResizeMode(
            0, QtWidgets.QHeaderView.Stretch)
        for c in range(1, 5):
            self.table.horizontalHeader().setSectionResizeMode(
                c, QtWidgets.QHeaderView.ResizeToContents)
        self.table.itemSelectionChanged.connect(self._picked)
        outer.addWidget(self.table, 1)
        row = QtWidgets.QHBoxLayout()
        self.new_btn = QtWidgets.QPushButton("New Key...")
        self.new_btn.clicked.connect(self._new)
        self.gone_btn = QtWidgets.QPushButton("Take Back")
        self.gone_btn.setToolTip("The key stops working at once")
        self.gone_btn.clicked.connect(self._revoke)
        close = QtWidgets.QPushButton("Close")
        close.clicked.connect(self.accept)
        row.addWidget(self.new_btn)
        row.addWidget(self.gone_btn)
        row.addStretch(1)
        row.addWidget(close)
        outer.addLayout(row)
        self.timer = QtCore.QTimer(self)
        self.timer.timeout.connect(self.refresh)
        self.timer.start(1000)
        self.shown = None
        self.refresh()

    # -- what is on screen

    def refresh(self) -> None:
        rows = access.keys()
        if rows != self.shown:
            self.shown = rows
            at = self.table.currentRow()
            self.table.setRowCount(len(rows))
            for i, r in enumerate(rows):
                over = r["expires"] and r["expires"] < time.time()
                for c, text in enumerate((
                        r["name"], "Look only" if r["scope"] == access.READ
                        else "Everything", _when(r["created"], ""),
                        _when(r["used"], "Not yet"),
                        "Run out" if over else _when(r["expires"],
                                                     "You take it back"))):
                    self.table.setItem(i, c, QtWidgets.QTableWidgetItem(text))
            if 0 <= at < len(rows):
                self.table.selectRow(at)
        self._picked()
        s = self.server
        on = s.running
        self.on_box.setChecked(on)
        for w in (self.folder, self.browse):
            w.setEnabled(not on)
        if on:
            self.state.setText(
                "On, at https://%s:%d/mcp\nThe first time, the computer's "
                "firewall may ask whether to allow it." % (s.address, s.port)
                if s.answers() else "Starting...")
        elif s.process is not None:
            self.state.setText("It did not start. " + s.said())
            s.stop()
        elif not self.state.text().startswith("It did not"):
            self.state.setText("Off." if rows else
                               "Off. Make a key first: nothing connects "
                               "without one.")

    def _picked(self) -> None:
        self.gone_btn.setEnabled(bool(self.table.selectedItems()))

    # -- the buttons

    def _browse(self) -> None:
        got = QtWidgets.QFileDialog.getExistingDirectory(
            self, "The folder agents on other computers may use",
            self.folder.text())
        if got:
            self.folder.setText(got)

    def _switch(self, on: bool) -> None:
        self.state.setText("")
        if not on:
            self.server.stop()
        elif not access.keys():
            self.state.setText("")
        elif not os.path.isdir(self.folder.text().strip()):
            self._browse()
        if on and access.keys() and os.path.isdir(
                self.folder.text().strip()):
            try:
                self.server.start(self.folder.text().strip())
            except (OSError, ValueError) as exc:
                self.state.setText("It did not start. %s" % exc)
        self.refresh()

    def _new(self) -> None:
        ask = NewKeyDialog(self)
        if ask.exec() != QtWidgets.QDialog.Accepted:
            return
        try:
            _row, secret = access.new_key(ask.name.text(),
                                          ask.look.isChecked(),
                                          ask.days.currentData())
            cert, _key = access.certificate()
        except (OSError, ValueError) as exc:
            QtWidgets.QMessageBox.warning(self, "New Key", str(exc))
            return
        self.refresh()
        address = self.server.address if self.server.running else (
            access.addresses() or [socket.gethostname()])[0]
        KeyMadeDialog(self, ask.name.text().strip(), access.client_setup(
            address, self.server.port, secret), cert).exec()

    def _revoke(self) -> None:
        at = self.table.currentRow()
        if not self.shown or not 0 <= at < len(self.shown):
            return
        try:
            access.revoke(self.shown[at]["id"])
        except ValueError:
            pass
        self.table.clearSelection()
        self.refresh()


class NewKeyDialog(QtWidgets.QDialog):
    def __init__(self, parent) -> None:
        super().__init__(parent)
        self.setWindowTitle("New Key")
        form = QtWidgets.QFormLayout(self)
        self.name = QtWidgets.QLineEdit()
        self.name.setPlaceholderText("Laptop")
        form.addRow("For the computer", self.name)
        self.look = QtWidgets.QCheckBox("Look only: it cannot change "
                                        "anything")
        form.addRow("", self.look)
        self.days = QtWidgets.QComboBox()
        for text, days in (("I take it back", 0), ("A day", 1),
                           ("30 days", 30), ("90 days", 90),
                           ("A year", 365)):
            self.days.addItem(text, days)
        form.addRow("Works until", self.days)
        buttons = QtWidgets.QDialogButtonBox(
            QtWidgets.QDialogButtonBox.Ok | QtWidgets.QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        ok = buttons.button(QtWidgets.QDialogButtonBox.Ok)
        ok.setEnabled(False)
        self.name.textChanged.connect(
            lambda t: ok.setEnabled(bool(t.strip())))
        form.addRow(buttons)


class KeyMadeDialog(QtWidgets.QDialog):
    """The key, seen this once, in the words the other computer needs."""

    def __init__(self, parent, name: str, told, cert: str) -> None:
        super().__init__(parent)
        self.setWindowTitle("Key for %s" % name)
        self.resize(620, 420)
        outer = QtWidgets.QVBoxLayout(self)

        def text(words: str) -> None:
            label = QtWidgets.QLabel(words)
            label.setWordWrap(True)
            outer.addWidget(label)

        def copied(value: str, rows: int, button: str, act) -> None:
            row = QtWidgets.QHBoxLayout()
            box = QtWidgets.QPlainTextEdit(value)
            box.setReadOnly(True)
            box.setFixedHeight(rows * 18 + 14)
            box.setFont(QtGui.QFontDatabase.systemFont(
                QtGui.QFontDatabase.FixedFont))
            press = QtWidgets.QPushButton(button)
            press.clicked.connect(act)
            row.addWidget(box, 1)
            row.addWidget(press, 0, QtCore.Qt.AlignTop)
            outer.addLayout(row)

        def copy(value: str):
            return lambda: QtWidgets.QApplication.clipboard().setText(value)

        text("The key is shown only now. Anyone who has it can connect, so "
             "send it the way you would a password.")
        text("1. Copy this file to %s. It lets it know this computer." % name)
        copied(cert, 1, "Show File", lambda: self._show(cert))
        text("2. There, set this for the agent, with the place you put the "
             "file:")
        copied(told["trust"], 1, "Copy", copy(told["trust"]))
        text("3. With Claude Code, run this:")
        copied(told["claude"], 3, "Copy", copy(told["claude"]))
        text("Any other client takes these settings:")
        copied(told["json"], 6, "Copy", copy(told["json"]))
        outer.addStretch(1)
        done = QtWidgets.QPushButton("Done")
        done.clicked.connect(self.accept)
        outer.addWidget(done, 0, QtCore.Qt.AlignRight)

    def _show(self, path: str) -> None:
        if sys.platform == "win32":
            subprocess.Popen(["explorer", "/select,",
                              os.path.normpath(path)])
        else:
            QtGui.QDesktopServices.openUrl(QtCore.QUrl.fromLocalFile(
                os.path.dirname(path)))
