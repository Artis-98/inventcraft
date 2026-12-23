"""The AI Chat panel: say what to build or change, and Claude does it in
this window with the agents' own tools (``inventcraft/chat``).

The person's own Anthropic key pays for it, so the panel says so before the
first message and keeps a running total. Every change is an undo step, the
Stop button ends it, and code or an overwritten file is asked about first.
"""
from __future__ import annotations

import asyncio
import html
import os
import threading
from typing import Any, Dict, List, Optional

from PySide6 import QtCore, QtGui, QtWidgets

from ..chat import keys, session
from ..core import prefs
from . import icons
from .theme import C

KEYS_PAGE = "https://platform.claude.com/settings/keys"
NOTE = ("What you write here, and what the assistant reads from your models "
        "and pictures of them, goes to Anthropic. Your own key pays for it. "
        "Nothing is sent until you press Send.")
EXAMPLES = (
    "A wall bracket for a 40 mm pipe",
    "A 120 x 80 x 40 mm box with a lid",
    "A knob for a 6 mm shaft")


def missing() -> str:
    """'' when the libraries the chat needs are there."""
    try:
        import anthropic  # noqa: F401
        import mcp        # noqa: F401
        return ""
    except ImportError as exc:
        return "This copy of InventCraft was put together without the AI " \
               "chat (%s)." % exc


class _Line(QtCore.QObject):
    """What the conversation's thread says, brought to the window's."""
    said = QtCore.Signal(object, str, object)
    asked = QtCore.Signal(object)
    checked = QtCore.Signal(str, str)


class KeyDialog(QtWidgets.QDialog):
    """The person's Anthropic key."""

    def __init__(self, parent=None, check=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Anthropic Key")
        self.setMinimumWidth(460)
        self._check = check or (lambda key: asyncio.run(
            session.check_key(key)))
        self._line = _Line(self)
        self._line.checked.connect(self._checked)
        layout = QtWidgets.QVBoxLayout(self)
        note = QtWidgets.QLabel(
            "The chat runs on Claude, with an API key of your own from the "
            "Claude Console. The Console is a separate account from a "
            "claude.ai plan, and what you use is billed there.\n\n"
            "The key is kept in this computer's password store, never in "
            "your files.")
        note.setWordWrap(True)
        layout.addWidget(note)
        get = QtWidgets.QPushButton("Get a key...")
        get.setToolTip(KEYS_PAGE)
        get.clicked.connect(lambda: QtGui.QDesktopServices.openUrl(
            QtCore.QUrl(KEYS_PAGE)))
        layout.addWidget(get, 0, QtCore.Qt.AlignLeft)
        self.field = QtWidgets.QLineEdit()
        self.field.setEchoMode(QtWidgets.QLineEdit.Password)
        self.field.setPlaceholderText(
            "A key is saved. Paste another to replace it."
            if keys.saved() else "Paste the key here (sk-ant-...)")
        self.field.textChanged.connect(self._typed)
        layout.addWidget(self.field)
        self.state = QtWidgets.QLabel()
        self.state.setWordWrap(True)
        self.state.setTextFormat(QtCore.Qt.PlainText)
        where = keys.elsewhere()
        if where and not keys.saved():
            self.state.setText("Without a key here, %s is used." % where)
        layout.addWidget(self.state)
        box = QtWidgets.QDialogButtonBox()
        self.ok_button = box.addButton(QtWidgets.QDialogButtonBox.Ok)
        self.ok_button.setEnabled(False)
        self.remove = box.addButton(
            "Remove Key", QtWidgets.QDialogButtonBox.DestructiveRole)
        self.remove.setEnabled(bool(keys.saved()))
        box.addButton(QtWidgets.QDialogButtonBox.Cancel)
        self.ok_button.clicked.connect(self._save)
        self.remove.clicked.connect(self._remove)
        box.rejected.connect(self.reject)
        layout.addWidget(box)

    def _typed(self, text: str) -> None:
        right = keys.looks_right(text)
        self.ok_button.setEnabled(right)
        self.state.setText("" if right or not text.strip() else
                           "A key starts with sk-ant- and has no spaces.")

    def _save(self) -> None:
        key = self.field.text().strip()
        self.ok_button.setEnabled(False)
        self.field.setEnabled(False)
        self.state.setText("Checking the key with Anthropic...")
        line = self._line

        def work():
            why = self._check(key)
            try:
                line.checked.emit(key, why)
            except RuntimeError:
                pass                       # the window was closed meanwhile
        threading.Thread(target=work, daemon=True).start()

    def _checked(self, key: str, why: str) -> None:
        self.field.setEnabled(True)
        if why:
            self.state.setText(why)
            self.ok_button.setEnabled(True)
            return
        if not self.isVisible():
            return                         # cancelled while it was checked
        if not keys.save(key):
            QtWidgets.QMessageBox.information(
                self, self.windowTitle(),
                "This computer has no password store InventCraft can use, "
                "so the key is kept only until you close the program.")
        self.accept()

    def _remove(self) -> None:
        keys.forget()
        self.accept()


def ask_person(parent, message: str, schema: Dict[str, Any]
               ) -> Optional[Dict[str, Any]]:
    """A question from the tools, such as whether code may run. The first
    yes/no in it is the question itself; the rest are ticks. None is no,
    and No is what Enter and Escape give."""
    fields = [(k, v) for k, v in (schema.get("properties") or {}).items()
              if v.get("type") == "boolean"]
    dialog = QtWidgets.QDialog(parent)
    dialog.setWindowTitle("The assistant asks")
    dialog.setMinimumSize(560, 340)
    layout = QtWidgets.QVBoxLayout(dialog)
    view = QtWidgets.QPlainTextEdit(message)
    view.setReadOnly(True)
    layout.addWidget(view, 1)
    ticks = {}
    for name, field in fields[1:]:
        tick = ticks[name] = QtWidgets.QCheckBox(
            field.get("title") or name.replace("_", " "))
        tick.setToolTip(field.get("description") or "")
        tick.setChecked(field.get("default") is True)
        layout.addWidget(tick)
    box = QtWidgets.QDialogButtonBox()
    yes = box.addButton("Allow", QtWidgets.QDialogButtonBox.AcceptRole)
    no = box.addButton("Don't allow", QtWidgets.QDialogButtonBox.RejectRole)
    yes.setAutoDefault(False)
    no.setDefault(True)
    no.setFocus()
    box.accepted.connect(dialog.accept)
    box.rejected.connect(dialog.reject)
    layout.addWidget(box)
    if dialog.exec() != QtWidgets.QDialog.Accepted:
        return None
    out = {name: tick.isChecked() for name, tick in ticks.items()}
    if fields:
        out[fields[0][0]] = True
    return out


class _Input(QtWidgets.QPlainTextEdit):
    """Enter sends, Shift+Enter is a new line."""
    send = QtCore.Signal()

    def keyPressEvent(self, event) -> None:                  # noqa: N802
        if event.key() in (QtCore.Qt.Key_Return, QtCore.Qt.Key_Enter) \
                and not event.modifiers() & QtCore.Qt.ShiftModifier:
            self.send.emit()
            return
        super().keyPressEvent(event)


class ChatPanel(QtWidgets.QWidget):
    def __init__(self, window) -> None:
        super().__init__(window)
        self.window_ = window
        self.talk: Optional[session.Talk] = None
        self.make_talk = session.Talk          # a test puts its own here
        self.ask = ask_person
        self._answer: Optional[QtWidgets.QLabel] = None
        self._written = ""
        self._tools: Dict[str, QtWidgets.QLabel] = {}
        self._last = ""
        # until the last word of the turn is on the panel, not only until
        # the conversation's own thread is done with it
        self.busy = False
        self.setObjectName("ChatPanel")
        self.setMinimumWidth(300)
        self._line = _Line(self)
        self._line.said.connect(self._said)
        self._line.asked.connect(self._asked)

        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(6)
        top = QtWidgets.QHBoxLayout()
        self.model = QtWidgets.QComboBox()
        self.model.setToolTip("Which Claude model answers")
        for ident, name, *_ in session.MODELS:
            self.model.addItem(name, ident)
        self.model.setCurrentIndex(max(0, self.model.findData(
            prefs.prefs().chat_model)))
        self.model.activated.connect(self._model_picked)
        top.addWidget(self.model)
        top.addStretch(1)
        self.new_button = QtWidgets.QPushButton("New Chat")
        self.new_button.setToolTip("Forget this conversation and start "
                                   "another; your models stay as they are")
        self.new_button.clicked.connect(self.new_chat)
        top.addWidget(self.new_button)
        self.key_button = QtWidgets.QPushButton("Key...")
        self.key_button.setToolTip("Your Anthropic key")
        self.key_button.clicked.connect(self.edit_key)
        top.addWidget(self.key_button)
        layout.addLayout(top)

        self.scroll = QtWidgets.QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QtWidgets.QFrame.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(
            QtCore.Qt.ScrollBarAlwaysOff)
        layout.addWidget(self.scroll, 1)
        # the newest line stays in sight, unless the person scrolled up
        bar = self.scroll.verticalScrollBar()
        self._at_end = True
        bar.valueChanged.connect(lambda v: setattr(
            self, "_at_end", v >= bar.maximum() - 30))
        bar.rangeChanged.connect(
            lambda _a, b: self._at_end and bar.setValue(b))

        self.input = _Input()
        self.input.setPlaceholderText(
            "Describe a part, or what to change")
        self.input.setFixedHeight(76)
        self.input.setTabChangesFocus(True)
        self.input.send.connect(self.send)
        layout.addWidget(self.input)
        row = QtWidgets.QHBoxLayout()
        self.cost = QtWidgets.QLabel()
        self.cost.setProperty("hint", True)
        self.cost.setToolTip("About what this chat has cost on your key so "
                             "far; the Claude Console has the exact figure")
        row.addWidget(self.cost, 1)
        self.stop_button = QtWidgets.QPushButton("Stop")
        self.stop_button.clicked.connect(self.stop)
        self.stop_button.hide()
        row.addWidget(self.stop_button)
        self.send_button = QtWidgets.QPushButton("Send")
        self.send_button.setProperty("primary", True)
        self.send_button.clicked.connect(self.send)
        row.addWidget(self.send_button)
        layout.addLayout(row)
        self._blank()

    # -- the list

    def _blank(self) -> None:
        """An empty conversation: what this is, and a few ways to start."""
        body = QtWidgets.QWidget()
        self.lines = QtWidgets.QVBoxLayout(body)
        self.lines.setContentsMargins(0, 0, 6, 0)
        self.lines.setSpacing(8)
        self.lines.addStretch(1)
        self.scroll.setWidget(body)
        self._answer, self._written, self._tools = None, "", {}
        self._at_end = True
        self.intro = QtWidgets.QWidget()
        column = QtWidgets.QVBoxLayout(self.intro)
        column.setContentsMargins(0, 0, 0, 0)
        for text, hint in ((
                "Say what you need and watch it being built. Every step is "
                "an ordinary feature you can edit or undo.", False),
                (NOTE, True)):
            label = QtWidgets.QLabel(text)
            label.setWordWrap(True)
            label.setProperty("hint", hint)
            label.setSizePolicy(QtWidgets.QSizePolicy.Ignored,
                                QtWidgets.QSizePolicy.Minimum)
            column.addWidget(label)
        for text in EXAMPLES:
            button = QtWidgets.QPushButton(text)
            button.setStyleSheet("text-align: left; padding: 5px 8px;")
            button.setSizePolicy(QtWidgets.QSizePolicy.Ignored,
                                 QtWidgets.QSizePolicy.Fixed)
            button.clicked.connect(
                lambda _c=False, t=text: self.fill(t))
            column.addWidget(button)
        self._add(self.intro)
        self.cost.clear()

    def _add(self, widget: QtWidgets.QWidget) -> None:
        self.lines.insertWidget(self.lines.count() - 1, widget)

    def _text(self, text: str, style: str = "", markdown: bool = False
              ) -> QtWidgets.QLabel:
        label = QtWidgets.QLabel()
        label.setWordWrap(True)
        label.setTextFormat(QtCore.Qt.MarkdownText if markdown
                            else QtCore.Qt.PlainText)
        label.setTextInteractionFlags(QtCore.Qt.TextSelectableByMouse)
        # a long word may break: without this it sets the panel's width
        label.setSizePolicy(QtWidgets.QSizePolicy.Ignored,
                            QtWidgets.QSizePolicy.Minimum)
        label.setStyleSheet(style)
        label.setText(text)
        self._add(label)
        return label

    def lines_text(self) -> List[str]:
        """What the panel shows, line by line."""
        body = self.scroll.widget()
        return [w.text() for w in body.findChildren(QtWidgets.QLabel)
                if w.text() and not self.intro.isAncestorOf(w)]

    # -- the person

    def fill(self, text: str) -> None:
        self.input.setPlainText(text)
        self.input.moveCursor(QtGui.QTextCursor.End)
        self.input.setFocus()

    def _model_picked(self, _index: int) -> None:
        chosen = prefs.prefs()
        chosen.chat_model = self.model.currentData()
        try:
            chosen.save()
        except OSError:
            pass
        if self.talk is not None:
            self.talk.model = chosen.chat_model

    def edit_key(self) -> bool:
        KeyDialog(self).exec()
        return keys.ready()

    def new_chat(self) -> None:
        self.close_talk()
        self._show_busy(False)
        self._blank()
        self.input.setFocus()

    def start(self, text: str) -> None:
        """From the start page: a new document made from a description."""
        if self.busy:
            self.fill(text)
            return
        self.new_chat()
        self.fill(text)
        self.send(prefix="Make this in a new document: ")

    def send(self, _checked: bool = False, prefix: str = "") -> None:
        text = self.input.toPlainText().strip()
        if not text or self.busy:
            return
        why = missing()
        if why:
            self._problem(why)
            return
        if not keys.ready() and not self.edit_key():
            return                    # what was written stays in the box
        bridge = self.window_.agent_bridge
        bridge.wanted = True
        bridge.apply_preferences()
        if not bridge.listening:
            self._problem("The assistant cannot reach this window: %s."
                          % (bridge.error or "the connection did not open"))
            self._let_go()
            return
        if self.talk is None:
            folder = self.window_.start_page.projects.active().folder
            os.makedirs(folder, exist_ok=True)
            line, slot = self._line, []

            # each conversation signs what it says, so the last words of
            # one that was closed are not shown in the next
            def tell(kind, data):
                try:
                    line.said.emit(slot[0] if slot else None, kind, data)
                except RuntimeError:
                    pass                          # the window is gone

            def ask(message, schema):
                wait = {"message": message, "schema": schema,
                        "answer": None, "ready": threading.Event()}
                try:
                    line.asked.emit(wait)
                except RuntimeError:
                    return None
                wait["ready"].wait()
                return wait["answer"]
            self.talk = self.make_talk(tell, ask, folder)
            slot.append(self.talk)
        self.talk.model = self.model.currentData()
        self._last = text
        self.intro.hide()
        self.input.clear()
        self._at_end = True
        self._text(text, "background: %s; color: %s; border-radius: 6px;"
                   " padding: 7px 9px;" % (C.accent_soft, C.text))
        self._show_busy(True)
        self.talk.send(prefix + text, self._context())

    def _context(self) -> str:
        """What is in front, so the assistant need not ask."""
        win, bridge = self.window_, self.window_.agent_bridge
        if win.on_start_page or win.session.active is None:
            return "[In the window now: the start page, no document.]"
        bridge.workspace.sync()
        entry = win.session.active
        picked = bridge.selection_brief()
        return "[In the window now: %s \"%s\", document %s. Picked: %s.]" % (
            entry.doc_type, entry.title, picked.get("doc") or "?",
            picked.get("summary"))

    def stop(self) -> None:
        if self.talk is not None:
            self.talk.stop()
        self.window_.agent_bridge.stop()

    def close_talk(self) -> None:
        """End the conversation, and with it the way into the window."""
        talk, self.talk = self.talk, None
        if talk is not None:
            if talk.busy:
                self.window_.agent_bridge.stop()
            talk.close()
        self._let_go()

    def _let_go(self) -> None:
        bridge = self.window_.agent_bridge
        bridge.wanted = False
        bridge.apply_preferences()

    # -- the assistant

    def _show_busy(self, on: bool) -> None:
        self.busy = on
        self.stop_button.setVisible(on)
        self.send_button.setVisible(not on)
        self.model.setEnabled(not on)

    def _asked(self, wait: Dict[str, Any]) -> None:
        try:
            wait["answer"] = self.ask(self.window_, wait["message"],
                                      wait["schema"])
        finally:
            wait["ready"].set()

    def _problem(self, text: str) -> None:
        self._text(text, "color: %s;" % C.warn)

    def _said(self, talk: Any, kind: str, data: Any) -> None:
        if talk is not self.talk or talk is None:
            return
        if kind == "text":
            if self._answer is None:
                self._written = ""
                self._answer = self._text("", markdown=True)
            self._written += data
            # its own words only: no HTML, so nothing is loaded or run
            self._answer.setText(html.escape(self._written, quote=False))
            return
        if kind == "cost":
            self.cost.setText("About $%.2f so far" % data if data >= 0.01
                              else "Under $0.01 so far")
            return
        self._answer = None
        if kind == "note":
            self._text(data, "color: %s;" % C.text_dim)
        elif kind == "tool":
            self._tools[data["id"]] = self._text(
                data["says"] + "...", "color: %s;" % C.text_dim)
        elif kind == "tool_done":
            label = self._tools.pop(data["id"], None)
            if label is not None:
                words = label.text()[:-3]
                label.setText(words if data["ok"] else
                              words + ": did not work, trying to fix it")
            if data["picture"]:
                self._picture(data["picture"])
        elif kind in ("done", "stopped", "problem"):
            self._show_busy(False)
            for label in self._tools.values():
                label.setText(label.text()[:-3] + ": stopped")
            self._tools = {}
            if kind == "stopped":
                self._text("Stopped. What was built so far stays; Ctrl+Z "
                           "takes it back.", "color: %s;" % C.text_dim)
            elif kind == "problem":
                self._problem(data)
                if not self.input.toPlainText().strip():
                    self.input.setPlainText(self._last)

    def _picture(self, data: bytes) -> None:
        picture = QtGui.QPixmap()
        if not picture.loadFromData(data):
            return
        label = QtWidgets.QLabel()
        ratio = self.devicePixelRatioF()
        picture = picture.scaledToWidth(
            int(min(260, max(160, self.width() - 60)) * ratio),
            QtCore.Qt.SmoothTransformation)
        picture.setDevicePixelRatio(ratio)
        label.setPixmap(picture)
        self._add(label)


def dock(window) -> QtWidgets.QDockWidget:
    """The panel in its dock on the right, made the first time."""
    found = getattr(window, "chat_dock", None)
    if found is None:
        found = QtWidgets.QDockWidget("AI Chat", window)
        found.setObjectName("ChatDock")
        found.setWindowIcon(icons.icon("ai_chat", 16))
        window.chat_panel = ChatPanel(window)
        found.setWidget(window.chat_panel)
        window.addDockWidget(QtCore.Qt.RightDockWidgetArea, found)
        window.resizeDocks([found], [360], QtCore.Qt.Horizontal)
        window.chat_dock = found
    return found


def show(window) -> ChatPanel:
    found = dock(window)
    found.show()
    found.raise_()
    window.chat_panel.input.setFocus()
    return window.chat_panel
