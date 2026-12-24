"""What to do next, at the top of every simulation: a few steps in plain
words, a tick on those done, and on the one that is next the buttons that
do it.  Nobody has to find anything in the ribbon to get an answer."""
from __future__ import annotations

from dataclasses import dataclass, field
from dataclasses import field as dataclass_field
from typing import Callable, List, Optional, Sequence, Tuple

from PySide6 import QtCore, QtWidgets

from . import i18n, icons
from .theme import C


@dataclass
class Step:
    """One thing to do: what it is, whether it is done, what helps, and
    its buttons as (icon, words, tip, what it does)."""

    title: str
    done: bool = False
    help: str = ""                      # said while it is the next one
    said: str = ""                      # said once it is done
    buttons: Sequence[Tuple[str, str, str, Callable]] = field(
        default_factory=list)
    needed: bool = True
    # what is asked right there, each a Field
    fields: Sequence["Field"] = dataclass_field(default_factory=list)


@dataclass
class Field:
    """A number to type, or one of a few to choose (``some``: words and
    what they stand for)."""

    label: str
    value: str
    put: Callable[[str], None]
    unit: str = ""
    tip: str = ""
    some: Sequence[Tuple[str, str]] = ()


class Guide(QtWidgets.QFrame):
    """The steps, and Simulate under them."""

    def __init__(self, simulate: Callable[[], None]) -> None:
        super().__init__()
        self.setObjectName("SimGuide")
        self.setStyleSheet(
            "#SimGuide { background: %s; border: 1px solid %s; "
            "border-radius: 6px; }" % (C.panel, C.border))
        self._root = QtWidgets.QVBoxLayout(self)
        self._root.setContentsMargins(10, 8, 10, 10)
        self._root.setSpacing(7)
        self._rows = QtWidgets.QWidget()
        self._root.addWidget(self._rows)
        QtWidgets.QVBoxLayout(self._rows).setContentsMargins(0, 0, 0, 0)
        self.run = QtWidgets.QPushButton("Simulate")
        self.run.setMinimumHeight(32)
        self.run.clicked.connect(lambda: simulate())
        self._root.addWidget(self.run)
        self.steps: List[Step] = []
        self.buttons: dict = {}
        self.fields: dict = {}

    def next(self) -> Optional[Step]:
        return next((s for s in self.steps if s.needed and not s.done), None)

    def _field(self, one: Field) -> QtWidgets.QWidget:
        def put(value: str) -> None:
            if value != one.value:
                # once the panel is not drawing itself any more
                QtCore.QTimer.singleShot(0, self, lambda: one.put(value))
        if one.some:
            w = QtWidgets.QComboBox()
            for text, data in one.some:
                w.addItem(text, data)
            at = w.findData(one.value)
            if at < 0:
                w.addItem(one.value, one.value)
                at = w.count() - 1
            w.setCurrentIndex(at)
            w.activated.connect(lambda _i: put(w.currentData()))
            w.setSizeAdjustPolicy(
                QtWidgets.QComboBox.AdjustToMinimumContentsLengthWithIcon)
            w.setMinimumContentsLength(10)
        else:
            w = QtWidgets.QLineEdit(one.value)
            w.editingFinished.connect(lambda: put(w.text().strip()))
        w.setToolTip(one.tip)
        return w

    def show_steps(self, steps: Sequence[Step], running: bool = False
                   ) -> None:
        self.steps, self.buttons, self.fields = list(steps), {}, {}
        old = self._rows
        self._rows = QtWidgets.QWidget()
        lines = QtWidgets.QVBoxLayout(self._rows)
        lines.setContentsMargins(0, 0, 0, 0)
        lines.setSpacing(6)
        now = self.next()
        for i, s in enumerate(steps):
            row = QtWidgets.QHBoxLayout()
            row.setSpacing(8)
            mark = QtWidgets.QLabel("\u2713" if s.done else str(i + 1))
            mark.setFixedSize(20, 20)
            mark.setAlignment(QtCore.Qt.AlignCenter)
            colour = C.ok if s.done else (C.accent if s is now
                                          else C.text_dim)
            mark.setStyleSheet(
                "border-radius: 10px; border: 1px solid %s; color: %s; "
                "font-weight: 600;" % (colour, colour))
            row.addWidget(mark, 0, QtCore.Qt.AlignTop)
            words = QtWidgets.QVBoxLayout()
            words.setSpacing(3)
            title = QtWidgets.QLabel(s.title)
            title.setWordWrap(True)
            title.setStyleSheet("font-weight: 600;" if s is now else "")
            words.addWidget(title)
            text = s.said if s.done else (s.help if s is now else "")
            if text:
                more = QtWidgets.QLabel(text)
                more.setWordWrap(True)
                more.setStyleSheet("color: %s;" % C.text_dim)
                words.addWidget(more)
            if s.buttons:
                held = QtWidgets.QGridLayout()
                held.setSpacing(4)
                # long names one to a line
                wide = 1 if any(len(i18n.tr(b[1])) > 14 for b in s.buttons) else 2
                for k, (icon, name, tip, what) in enumerate(s.buttons):
                    b = QtWidgets.QPushButton(name)
                    if icon:
                        b.setIcon(icons.icon(icon, 16))
                    b.setToolTip(tip)
                    b.setAutoDefault(False)
                    # once the panel is not drawing itself any more
                    b.clicked.connect(lambda _c=False, w=what:
                                      QtCore.QTimer.singleShot(0, self, w))
                    self.buttons[name] = b
                    held.addWidget(b, k // wide, k % wide)
                words.addLayout(held)
            if s.fields:
                asked = QtWidgets.QGridLayout()
                asked.setSpacing(4)
                asked.setColumnStretch(1, 1)
                for k, one in enumerate(s.fields):
                    w = self._field(one)
                    self.fields[one.label] = w
                    label = QtWidgets.QLabel(one.label)
                    label.setToolTip(one.tip)
                    asked.addWidget(label, k, 0)
                    asked.addWidget(w, k, 1)
                    asked.addWidget(QtWidgets.QLabel(one.unit), k, 2)
                words.addLayout(asked)
            row.addLayout(words, 1)
            lines.addLayout(row)
        self._root.replaceWidget(old, self._rows)
        old.hide()
        old.deleteLater()
        ready = now is None and not running
        self.run.setEnabled(ready)
        self.run.setToolTip("" if ready else "Working on it" if running
                            else "First: %s" % i18n.tr(now.title))
        self.run.setStyleSheet(
            "background: %s; color: %s; font-weight: 600; "
            "border-radius: 4px;" % (C.accent, C.on_accent) if ready else "")
