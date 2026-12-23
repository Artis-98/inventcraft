"""Small reusable input widgets."""

from __future__ import annotations

import weakref
from typing import Callable, List, Optional

from PySide6 import QtCore, QtGui, QtWidgets

from ..core import units as unitlib
from ..core.params import ExpressionError, ParameterTable, evaluate
from . import icons
from .theme import C


class DocumentView:
    """What an expression box asks of a document that is not a part.

    Its parameters to evaluate against, an assembly's with its parts'
    values as well, and the units a bare number is typed in.
    """

    def __init__(self, document) -> None:
        self._document = document

    def scope(self):
        out = dict(getattr(self._document, "component_values", {}) or {})
        out.update(self._document.params.scope())
        return out

    @property
    def units(self) -> str:
        return getattr(self._document, "units", "mm") or "mm"



class NameCompleter(QtCore.QObject):
    """Names offered as you type in an expression: the parameter, function
    or constant the word under the cursor could be, picked with Enter or a
    click, and only that word replaced (Qt's own completer takes the whole
    field)."""

    def __init__(self, edit: QtWidgets.QLineEdit, names) -> None:
        super().__init__(edit)
        self.edit = edit
        self.names = names              # a callable: the names in scope
        self.model = QtCore.QStringListModel(self)
        self.completer = QtWidgets.QCompleter(self.model, self)
        self.completer.setWidget(edit)
        self.completer.setCaseSensitivity(QtCore.Qt.CaseInsensitive)
        self.completer.setCompletionMode(
            QtWidgets.QCompleter.PopupCompletion)
        self.completer.activated.connect(self.insert)
        edit.textEdited.connect(self._typed)

    def _word(self):
        text, at = self.edit.text(), self.edit.cursorPosition()
        start = at
        while start > 0 and (text[start - 1].isalnum()
                             or text[start - 1] == "_"):
            start -= 1
        return start, text[start:at]

    def _typed(self, _text: str) -> None:
        from ..core.params import completions
        start, word = self._word()
        if not word or word[0].isdigit():
            self.completer.popup().hide()
            return
        try:
            offered = completions(word, list(self.names() or []))
        except Exception:                               # noqa: BLE001
            offered = []
        offered = [n for n in offered if n != word]
        if not offered:
            self.completer.popup().hide()
            return
        self.model.setStringList(offered)
        self.completer.setCompletionPrefix("")
        rect = self.edit.cursorRect()
        rect.setWidth(max(160, self.completer.popup().sizeHintForColumn(0)
                          + 24))
        self.completer.complete(rect)

    def insert(self, name: str) -> None:
        start, word = self._word()
        text, at = self.edit.text(), self.edit.cursorPosition()
        self.edit.setText(text[:start] + name + text[at:])
        self.edit.setCursorPosition(start + len(name))
        self.edit.textEdited.emit(self.edit.text())


def value_menu(edit: QtWidgets.QLineEdit, params, unit: str, insert,
               measure=None) -> QtWidgets.QMenu:
    """What the arrow on a value box opens, as Inventor's does: Measure,
    List Parameters, and the values typed lately."""
    menu = QtWidgets.QMenu(edit)
    if measure is not None:
        menu.addAction("Measure", measure)
    names = {}
    if params is not None:
        try:
            names = dict(params.scope())
        except Exception:                               # noqa: BLE001
            names = {}
    listed = menu.addMenu("List Parameters")
    listed.setStyleSheet("QMenu { menu-scrollable: 1; }")
    listed.setEnabled(bool(names))
    for name in list(names)[:200]:
        listed.addAction("%s  =  %.6g" % (name, names[name]),
                         lambda n=name: insert(n))
    recent = ExpressionEdit.recent.get(unit) or []
    if recent:
        menu.addSeparator()
    for text in recent:
        menu.addAction(text, lambda t=text: edit.setText(t))
    return menu


class ExpressionEdit(QtWidgets.QWidget):
    """A text field holding a parametric expression, with a live readout.

    ``unit`` says what the field holds: "mm" a length, "deg" an angle, ""
    a plain number.  A length is shown and typed in the document's units
    (``params.units``), and what is typed is stored with its units written
    in; see core.units.
    """

    changed = QtCore.Signal()

    # the box last typed in: a dimension clicked in the view goes into it
    _last: Optional["weakref.ref"] = None
    # the values typed lately, by kind, newest first
    recent: dict = {}

    def __init__(self, value: str = "0", params: Optional[ParameterTable] = None,
                 unit: str = "mm", parent=None, optional: Optional[str] = None,
                 compact: bool = False) -> None:
        super().__init__(parent)
        self.params = params
        # a compact one shows its value as a tip rather than beside it
        self.compact = compact
        # what Measure in its menu starts, when whoever holds it can
        self.measure: Optional[Callable[[], None]] = None
        self.unit = unit
        # A field a feature leaves empty when it is not used (a fillet's
        # End radius, a chamfer's second distance): empty is an answer
        # there, said in grey, not an error in red.  A field that opens
        # empty is one of those unless told otherwise; ``optional`` is
        # what empty means, shown in the box.
        if optional is None and str(value).strip() == "":
            optional = " " if compact else "not used"
        self.optional = optional or ""
        value = self._for_display(value)

        layout = QtWidgets.QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(5)

        self.edit = QtWidgets.QLineEdit(str(value))
        self.edit.setMinimumWidth(96)
        if self.optional:
            self.edit.setPlaceholderText(self.optional)
        layout.addWidget(self.edit, 1)
        # the parameters' names offered as they are typed
        self.completer = NameCompleter(
            self.edit, lambda: list(self.params.scope())
            if self.params is not None else [])

        self.more = QtWidgets.QToolButton()
        self.more.setText("\u25b8")
        self.more.setAutoRaise(True)
        self.more.setFocusPolicy(QtCore.Qt.NoFocus)
        self.more.setFixedSize(16, 22)
        self.more.setStyleSheet("QToolButton { border: none; padding: 0; }")
        self.more.setToolTip("Measure, parameters and recent values")
        self.more.clicked.connect(self._open_menu)
        layout.addWidget(self.more)
        self.edit.installEventFilter(self)

        self.readout = QtWidgets.QLabel("")
        self.readout.setProperty("hint", True)
        self.readout.setVisible(not compact)
        self.readout.setMinimumWidth(0 if compact else 74)
        self.readout.setAlignment(QtCore.Qt.AlignRight | QtCore.Qt.AlignVCenter)
        layout.addWidget(self.readout)

        self.edit.textChanged.connect(self._validate)
        self._validate()
        self._dress()

    def eventFilter(self, obj, event) -> bool:
        kind = event.type()
        if kind == QtCore.QEvent.FocusIn:
            ExpressionEdit._last = weakref.ref(self)
        elif kind == QtCore.QEvent.FocusOut:
            self._dress()
            self._remember()
        return False

    def _dress(self) -> None:
        """A plain number in a compact box reads with its unit, 10 mm."""
        if not self.compact or self.unit not in ("mm", "deg"):
            return
        text = self.edit.text().strip()
        try:
            float(text)
        except ValueError:
            return
        self.edit.setText("%s %s" % (text, "deg" if self.unit == "deg"
                                     else self.doc_unit))

    def _remember(self) -> None:
        text = self.edit.text().strip()
        if not text or not self.valid:
            return
        held = ExpressionEdit.recent.setdefault(self.unit, [])
        if text in held:
            held.remove(text)
        held.insert(0, text)
        del held[6:]

    @classmethod
    def last_used(cls) -> Optional["ExpressionEdit"]:
        """The box last typed in, while it can still be seen."""
        box = cls._last() if cls._last is not None else None
        try:
            if box is not None and box.isVisible() and box.edit.isEnabled():
                return box
        except RuntimeError:            # its window has been closed
            pass
        return None

    def insert(self, name: str) -> None:
        """Type a name in where the caret is, over what is selected."""
        self.edit.insert(name)
        self.window().activateWindow()
        self.edit.setFocus()

    def _open_menu(self) -> None:
        menu = value_menu(self.edit, self.params, self.unit, self.insert,
                          self.measure)
        menu.exec(self.more.mapToGlobal(QtCore.QPoint(
            self.more.width(), 0)))

    def _scope(self):
        return self.params.scope() if self.params is not None else {}

    @property
    def _length(self) -> bool:
        return self.unit == "mm"

    @property
    def doc_unit(self) -> str:
        return unitlib.known(getattr(self.params, "units", "mm") or "mm")

    def _for_display(self, stored: str) -> str:
        if not self._length:
            return str(stored)
        return unitlib.for_display(str(stored), self.doc_unit)

    def _validate(self) -> None:
        text = self.text()
        if self.optional and not text.strip():
            self.readout.setText("not used")
            self.readout.setStyleSheet("color: %s;" % C.text_dim)
            self.edit.setProperty("invalid", False)
            self._valid = True
            self.edit.style().unpolish(self.edit)
            self.edit.style().polish(self.edit)
            self.changed.emit()
            return
        try:
            value = evaluate(text, self._scope())
            if self._length:
                self.readout.setText("= %s" % unitlib.length_text(
                    value, self.doc_unit))
            else:
                self.readout.setText("= %.4g %s" % (value, self.unit))
            self.readout.setStyleSheet("color: %s;" % C.text_dim)
            self.edit.setProperty("invalid", False)
            self.edit.setToolTip(self.readout.text() if self.compact else "")
            self._valid = True
        except ExpressionError as exc:
            self.readout.setText(str(exc)[:22])
            self.readout.setStyleSheet("color: %s;" % C.error)
            self.edit.setProperty("invalid", True)
            self.edit.setToolTip(str(exc))
            self._valid = False
        self.edit.style().unpolish(self.edit)
        self.edit.style().polish(self.edit)
        self.changed.emit()

    @property
    def valid(self) -> bool:
        return getattr(self, "_valid", False)

    def text(self) -> str:
        """What to store: in a length field, with the units written in."""
        typed = self.edit.text().strip()
        if self.compact and self.unit == "deg" and typed.endswith("deg"):
            bare = typed[:-3].strip()
            try:
                float(bare)
                typed = bare
            except ValueError:
                pass
        if not self._length:
            return typed
        return unitlib.for_storage(typed, self.doc_unit)

    def value(self, default: float = 0.0) -> float:
        try:
            return evaluate(self.text(), self._scope())
        except ExpressionError:
            return default

    def set_text(self, text: str) -> None:
        self.edit.setText(self._for_display(str(text)))
        self._dress()

    def set_params(self, params: ParameterTable) -> None:
        self.params = params
        self._validate()

    def focus(self) -> None:
        ExpressionEdit._last = weakref.ref(self)
        self.edit.setFocus()
        self.edit.selectAll()


class SegmentedControl(QtWidgets.QWidget):
    """A row of mutually exclusive icon buttons, like Inventor's op selector."""

    changed = QtCore.Signal(str)

    def __init__(self, options, parent=None, vertical: bool = False) -> None:
        """``options`` is a list of (key, icon name, tooltip); ``vertical``
        stacks them, for the strip down the side of a dialog."""
        super().__init__(parent)
        layout = (QtWidgets.QVBoxLayout(self) if vertical
                  else QtWidgets.QHBoxLayout(self))
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(2)

        self._group = QtWidgets.QButtonGroup(self)
        self._group.setExclusive(True)
        self._buttons = {}

        for key, icon_name, tip in options:
            btn = QtWidgets.QToolButton(self)
            btn.setObjectName("RibbonButton")
            btn.setIcon(icons.icon(icon_name, 20))
            btn.setIconSize(QtCore.QSize(20, 20))
            btn.setCheckable(True)
            btn.setToolTip(tip)
            btn.setFixedSize(30, 26)
            btn.setCursor(QtCore.Qt.PointingHandCursor)
            btn.clicked.connect(lambda _=False, k=key: self.changed.emit(k))
            self._group.addButton(btn)
            layout.addWidget(btn)
            self._buttons[key] = btn

        layout.addStretch(1)
        if options:
            self._buttons[options[0][0]].setChecked(True)
            self._current = options[0][0]

    def value(self) -> str:
        for key, btn in self._buttons.items():
            if btn.isChecked():
                return key
        return self._current

    def set_value(self, key: str) -> None:
        btn = self._buttons.get(key)
        if btn is not None:
            btn.setChecked(True)


class SelectionField(QtWidgets.QWidget):
    """A button that puts the viewport into a pick mode and counts the picks."""

    pick_toggled = QtCore.Signal(bool)
    cleared = QtCore.Signal()

    def __init__(self, label: str, parent=None) -> None:
        super().__init__(parent)
        layout = QtWidgets.QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(5)

        self.button = QtWidgets.QPushButton(label)
        self.button.setCheckable(True)
        self.button.setIcon(icons.icon("select", 15))
        self.button.setMinimumWidth(112)
        layout.addWidget(self.button)

        self.count = QtWidgets.QLabel("none")
        self.count.setProperty("hint", True)
        layout.addWidget(self.count, 1)

        self.clear_btn = QtWidgets.QToolButton()
        self.clear_btn.setIcon(icons.icon("cancel", 14))
        self.clear_btn.setToolTip("Clear selection")
        self.clear_btn.setAutoRaise(True)
        layout.addWidget(self.clear_btn)

        self._mark: Optional[str] = None
        self.button.toggled.connect(self._restyle)
        self.button.toggled.connect(self.pick_toggled.emit)
        self.clear_btn.clicked.connect(self.cleared.emit)

    def set_mark(self, colour: Optional[str]) -> None:
        """Underline the button in the colour its pick is shown in."""
        self._mark = colour
        self._restyle()

    def _restyle(self, _on: bool = False) -> None:
        """Lit up in the accent while it is the field that clicks go to,
        so which one is taking picks is plain to see; underlined in its
        pick's colour if it has one."""
        rules = []
        if self.button.isChecked():
            rules.append("background: %s; color: %s; border: 1px solid %s;"
                         " font-weight: 600;"
                         % (C.accent_soft, C.text, C.accent))
        if self._mark:
            rules.append("border-bottom: 3px solid %s;" % self._mark)
        self.button.setStyleSheet(
            "QPushButton { %s }" % " ".join(rules) if rules else "")

    def set_count(self, n: int, noun: str = "edge") -> None:
        if n == 0:
            self.count.setText("none selected")
            self.count.setStyleSheet("color: %s;" % C.text_dim)
        else:
            self.count.setText("%d %s%s" % (n, noun, "" if n == 1 else "s"))
            self.count.setStyleSheet("color: %s;" % C.ok)

    @property
    def picking(self) -> bool:
        return self.button.isChecked()

    def set_picking(self, on: bool) -> None:
        self.button.setChecked(on)


class FormRows(QtWidgets.QWidget):
    """A tidy two-column label/field form."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.grid = QtWidgets.QGridLayout(self)
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setHorizontalSpacing(10)
        self.grid.setVerticalSpacing(7)
        self.grid.setColumnStretch(1, 1)
        self._row = 0
        self._labels: "dict[int, QtWidgets.QLabel]" = {}
        self._sections: "dict[str, QtWidgets.QLabel]" = {}
        # rows folded away at the Simple level; see fold
        self._extra: "dict[int, QtWidgets.QWidget]" = {}
        self._idle: "dict[int, QtWidgets.QWidget]" = {}
        self._wanted: "dict[int, bool]" = {}
        self.folded = False

    def fold(self, extra, idle=(), sections=()) -> None:
        """Put away the rows few need (``extra``), those of ``idle`` while
        they are switched off, and headings; ``unfold`` brings them back."""
        self._extra = {id(w): w for w in extra}
        self._idle = {id(w): w for w in idle}
        self._folded_sections = tuple(sections)
        for w in list(extra) + list(idle):
            self._wanted.setdefault(id(w), not w.isHidden())
        self.folded = bool(self._extra or self._idle)
        self.refold()

    def unfold(self) -> None:
        self.folded = False
        self.refold()

    def refold(self) -> None:
        for w in list(self._extra.values()) + list(self._idle.values()):
            self.set_visible(w, self._wanted.get(id(w), True))
        for title in getattr(self, "_folded_sections", ()):
            self.set_section_visible(title, not self.folded)

    def _put_away(self, widget) -> bool:
        return self.folded and (id(widget) in self._extra or (
            id(widget) in self._idle and not widget.isEnabledTo(self)))

    def add(self, label: str, widget: QtWidgets.QWidget) -> QtWidgets.QWidget:
        if label:
            lbl = QtWidgets.QLabel(label)
            lbl.setAlignment(QtCore.Qt.AlignRight | QtCore.Qt.AlignVCenter)
            lbl.setProperty("hint", True)
            self.grid.addWidget(lbl, self._row, 0)
            self.grid.addWidget(widget, self._row, 1)
            self._labels[id(widget)] = lbl
        else:
            self.grid.addWidget(widget, self._row, 0, 1, 2)
        self._row += 1
        return widget

    def set_label(self, widget: QtWidgets.QWidget, text: str) -> None:
        """Retitle a row whose meaning changes with the mode it is in."""
        label = self._labels.get(id(widget))
        if label is not None:
            label.setText(text)

    def has(self, widget: QtWidgets.QWidget) -> bool:
        """Whether a widget is a row of its own here."""
        return id(widget) in self._labels

    def set_visible(self, widget: QtWidgets.QWidget, on: bool) -> None:
        """Show or hide a row, label and all, so no orphan caption is left."""
        self._wanted[id(widget)] = bool(on)
        on = bool(on) and not self._put_away(widget)
        widget.setVisible(on)
        label = self._labels.get(id(widget))
        if label is not None:
            label.setVisible(on)

    def add_section(self, title: str) -> QtWidgets.QLabel:
        """A heading over the rows that follow, as Inventor groups its panels."""
        head = QtWidgets.QLabel(title)
        head.setProperty("section", True)
        head.setStyleSheet(
            "color: %s; font-size: 11px; font-weight: 600; padding-top: %dpx;"
            % (C.text_dim, 6 if self._row else 0))
        self.grid.addWidget(head, self._row, 0, 1, 2)
        self._row += 1
        self._sections[title] = head
        return head

    def set_section_visible(self, title: str, on: bool) -> None:
        head = self._sections.get(title)
        if head is not None:
            head.setVisible(on)

    def add_separator(self) -> None:
        line = QtWidgets.QFrame()
        line.setFrameShape(QtWidgets.QFrame.HLine)
        line.setStyleSheet("color: %s;" % C.border)
        self.grid.addWidget(line, self._row, 0, 1, 2)
        self._row += 1
