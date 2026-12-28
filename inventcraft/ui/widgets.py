"""Small reusable input widgets."""

from __future__ import annotations

import weakref
from typing import Callable, List, Optional

from PySide6 import QtCore, QtGui, QtWidgets

from ..core import units as unitlib
from ..core.params import (
    ExpressionError, ParameterTable, decimal_points, evaluate,
)
from . import i18n, icons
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
        if self.unit not in ("mm", "deg") or not self.compact:
            return
        text = decimal_points(self.edit.text().strip())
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
        typed = decimal_points(self.edit.text().strip())
        # the unit the box writes after a plain number is only for show
        shown = "deg" if self.unit == "deg" else self.doc_unit
        if self.unit in ("mm", "deg") and typed.endswith(" " + shown):
            bare = typed[:-len(shown)].strip()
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
        # still as it was when it came up selected: typing replaces it
        whole = self.edit.hasFocus() and not self.edit.isModified()
        self.edit.setText(self._for_display(str(text)))
        self._dress()
        if whole:
            self.edit.selectAll()

    # the command window whose main value takes what is typed
    _leading: Optional["weakref.ref"] = None

    def showEvent(self, event) -> None:                  # noqa: N802
        """A command's window comes up with its main value, the first one
        in it, selected: what is typed goes there, as in Inventor."""
        super().showEvent(event)
        window = self.window()
        if window.windowType() == QtCore.Qt.Tool \
                and not window.property("led"):
            window.setProperty("led", True)
            QtCore.QTimer.singleShot(0, window, lambda: self._lead(window))

    @staticmethod
    def _lead(window) -> None:
        box = ExpressionEdit.main_value(window)
        if box is not None:
            ExpressionEdit._leading = weakref.ref(window)
            box.focus()

    @staticmethod
    def main_value(window) -> Optional["ExpressionEdit"]:
        """The first length or angle to be seen in a window, or with
        neither its first value."""
        boxes = [b for b in window.findChildren(ExpressionEdit)
                 if b.isVisibleTo(window) and b.isEnabled()
                 and b.edit.isEnabled() and not b.edit.isReadOnly()]

        def place(box):
            at = box.mapTo(window, QtCore.QPoint(0, 0))
            return (box.unit not in ("mm", "deg"), at.y(), at.x())
        return min(boxes, key=place) if boxes else None

    @classmethod
    def type_ahead(cls, text: str) -> bool:
        """A number typed over the model, after picking there, starts the
        open command's value again; whether there was one to take it."""
        window = cls._leading() if cls._leading is not None else None
        if len(text) != 1 or text not in "0123456789.,-+(":
            return False
        try:
            if window is None or not window.isVisible():
                return False
            last = cls.last_used()
            box = last if last is not None and last.window() is window \
                else cls.main_value(window)
            if box is None:
                return False
            window.activateWindow()
            box.focus()
            box.edit.insert(text)
            return True
        except RuntimeError:            # its window has been closed
            return False

    def setText(self, text: str) -> None:
        """As a plain line takes it."""
        self.set_text(str(text))

    def set_unit(self, unit: str) -> None:
        """The same number as a length, an angle or plain."""
        if unit == self.unit:
            return
        text = self.text()
        self.unit = unit
        self.set_text(text)

    def set_params(self, params: ParameterTable) -> None:
        self.params = params
        self._validate()

    def focus(self) -> None:
        ExpressionEdit._last = weakref.ref(self)
        self.edit.setFocus()
        self.edit.selectAll()


def _choice_icon(name: str, size: int = 20) -> QtGui.QIcon:
    """A choice's icon, or with "sign:" one of cadform's drawn signs."""
    if name.startswith("sign:"):
        from .cadform import dots_icon
        return dots_icon(name[5:])
    return icons.icon(name, size)


class SegmentedControl(QtWidgets.QWidget):
    """A row of mutually exclusive icon buttons, like Inventor's op selector."""

    changed = QtCore.Signal(str)

    def __init__(self, options, parent=None, vertical: bool = False,
                 big: bool = False) -> None:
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
            btn.setObjectName("FormButton")
            btn.setIcon(_choice_icon(icon_name, 40 if big else 20))
            btn.setIconSize(QtCore.QSize(40, 40) if big
                            else QtCore.QSize(20, 20))
            btn.setCheckable(True)
            btn.setToolTip(tip)
            btn.setAccessibleName(tip)
            btn.setFixedSize(*((58, 44) if big else (30, 26)))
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


class _FieldWords(QtWidgets.QLabel):
    """What a pick field holds, in words: the field's button shows them, so
    this label itself is never seen, and what it says stays English for the
    code that reads it back."""

    def __init__(self, field: "SelectionField") -> None:
        super().__init__(field)
        self.hide()
        self._field = field

    def setText(self, text: str) -> None:
        super().setText(text)
        self._field.words_changed()


class SelectionField(QtWidgets.QWidget):
    """Inventor's pick field: an arrow, red while it still wants something,
    then what it is for or what it has.  Pressed in, clicks in the view go
    to it, and the line under it lights up."""

    pick_toggled = QtCore.Signal(bool)
    cleared = QtCore.Signal()

    def __init__(self, label: str, parent=None, needed: bool = True) -> None:
        super().__init__(parent)
        layout = QtWidgets.QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(2)

        # one that may be left empty keeps a plain arrow
        self.needed = needed
        self.prompt = label[:1].upper() + label[1:]
        self._mark: Optional[str] = None
        self.button = QtWidgets.QPushButton(self.prompt)
        self.button.setObjectName("PickField")
        self.button.setCheckable(True)
        self.button.setAutoDefault(False)
        self.button.setMinimumWidth(112)
        layout.addWidget(self.button, 1)

        self.clear_btn = QtWidgets.QToolButton()
        self.clear_btn.setIcon(icons.icon("cancel", 13))
        self.clear_btn.setToolTip("Clear Selections")
        self.clear_btn.setAutoRaise(True)
        self.clear_btn.setFixedSize(20, 22)
        keep = self.clear_btn.sizePolicy()
        keep.setRetainSizeWhenHidden(True)
        self.clear_btn.setSizePolicy(keep)
        layout.addWidget(self.clear_btn)

        self.count = _FieldWords(self)
        self.count.setText("")

        self.button.toggled.connect(self.pick_toggled.emit)
        self.clear_btn.clicked.connect(self.cleared.emit)

    @property
    def filled(self) -> bool:
        return self.count.text() not in ("", "none selected")

    def words_changed(self) -> None:
        from .cadform import arrow_icon
        filled = self.filled
        words = i18n.tr(self.count.text() if filled else self.prompt)
        words = words[:1].upper() + words[1:]
        self.button.setText(words)
        # already in the language: not to be looked up again when it shows
        self.button.setProperty("_i18n_text", words)
        self.button.setIcon(arrow_icon(filled, needed=self.needed))
        self.clear_btn.setVisible(filled)

    def set_mark(self, colour: Optional[str]) -> None:
        """Edge the button in the colour its pick is shown in."""
        self._mark = colour
        self.button.setStyleSheet(
            "#PickField { border-left: 4px solid %s; }" % colour
            if colour else "")

    def set_count(self, n: int, noun: str = "edge") -> None:
        self.count.setText("none selected" if n == 0 else "%d %s%s" % (
            n, noun, "" if n == 1 else "s"))

    @property
    def picking(self) -> bool:
        return self.button.isChecked()

    def set_picking(self, on: bool) -> None:
        self.button.setChecked(on)


# what the groups of a panel are called on screen
SECTION_WORDS = {"Input Geometry": "Selection", "Behavior": "Parameters",
                 "Output": "Result",
                 "Advanced Properties": "Additional options"}


# and its rows
ROW_WORDS = {"Boolean": "Operation", "Solids": "Target bodies",
             "Distance A": "Distance", "Distance B": "Distance 2",
             "Taper A": "Draft angle", "Taper B": "Draft angle 2",
             "Angle A": "Angle", "Angle B": "Angle 2",
             "Toolbodies": "Tool bodies", "Basebody": "Base body",
             "Occurrence Base Point": "Instance origin", "Number": "Count"}


class SectionBand(QtWidgets.QToolButton):
    """The heading of a group of rows: a band across the panel that a click
    folds the group under, and opens again."""

    def __init__(self, title: str, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("SectionBand")
        self.setProperty("section", True)
        self.setText(title)
        self.setCheckable(True)
        self.setToolButtonStyle(QtCore.Qt.ToolButtonTextBesideIcon)
        self.setSizePolicy(QtWidgets.QSizePolicy.Expanding,
                           QtWidgets.QSizePolicy.Fixed)
        self.setFixedHeight(26)
        self.setFocusPolicy(QtCore.Qt.NoFocus)
        self.toggled.connect(self._arrow)
        self.setChecked(True)

    def _arrow(self, on: bool) -> None:
        self.setArrowType(QtCore.Qt.DownArrow if on else QtCore.Qt.RightArrow)


class FormRows(QtWidgets.QWidget):
    """Inventor's property panel: a name on the left, its field on the
    right, in groups that fold under their headings."""

    LABEL_WIDTH = 86
    # the groups left folded, by title, for every panel opened after
    shut: set = set()
    # those folded to begin with, once: opened by hand they stay open
    begun: set = set()

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.grid = QtWidgets.QGridLayout(self)
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setHorizontalSpacing(8)
        self.grid.setVerticalSpacing(6)
        self.grid.setColumnStretch(1, 1)
        self._row = 0
        self._labels: "dict[int, QtWidgets.QLabel]" = {}
        # every row in order: a heading, or a field under the last one
        self._items: list = []
        self._sections: "dict[str, SectionBand]" = {}
        self._off: set = set()          # headings hidden on purpose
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
            self._labels[id(widget)] = self._label(label)
        self._items.append(widget)
        self._put(widget)
        return widget

    def _label(self, text: str) -> QtWidgets.QLabel:
        out = QtWidgets.QLabel(ROW_WORDS.get(text, text))
        out.setObjectName("RowLabel")
        out.setContentsMargins(6, 0, 0, 0)
        out.setMinimumWidth(self.LABEL_WIDTH)
        return out

    def _put(self, item) -> None:
        """Lay one row in the grid, after the last."""
        label = self._labels.get(id(item))
        if isinstance(item, SectionBand):
            self.grid.addWidget(item, self._row, 0, 1, 2)
        elif label is not None:
            self.grid.addWidget(label, self._row, 0)
            self.grid.addWidget(item, self._row, 1)
        else:
            self.grid.addWidget(item, self._row, 0, 1, 2)
        self._row += 1

    def rows(self) -> list:
        return [w for w in self._items if not isinstance(w, SectionBand)]

    def arrange(self, layout, fold_rest: Optional[bool] = None,
                fold: Sequence[str] = ()) -> str:
        """Put the rows into Inventor's groups, order and words, whatever
        order they were made in: ``layout`` is (heading, [(label, widget)])
        pairs, a label of None left as it is.  Rows it does not name go
        under Advanced Properties.  The notes among them are taken out and
        returned, to be said as a tip instead.  ``fold_rest``: whether the
        additional options start folded; False, open whatever was left.
        ``fold``: other groups that start so."""
        rows = self.rows()
        notes, left = [], {}
        for w in rows:
            if isinstance(w, QtWidgets.QFrame) and not isinstance(
                    w, QtWidgets.QLabel) and w.property("ruler"):
                w.setParent(None)
                w.deleteLater()
            elif isinstance(w, QtWidgets.QLabel) and w.property("hint") \
                    and id(w) not in self._labels:
                notes.append(w.text())
                w.setParent(None)
                w.deleteLater()
            else:
                left[id(w)] = w
        groups = []
        for title, entries in layout:
            mine = []
            for label, w in entries:
                if w is None or left.pop(id(w), None) is None:
                    continue
                if label is not None:
                    old = self._labels.pop(id(w), None)
                    if label and old is not None:
                        old.setText(ROW_WORDS.get(label, label))
                        self._labels[id(w)] = old
                    elif label:
                        made = self._labels[id(w)] = self._label(label)
                        made.setVisible(not w.isHidden())
                    elif old is not None:
                        old.setParent(None)
                        old.deleteLater()
                mine.append(w)
            if mine:
                groups.append([title, mine])
        if left:
            rest = list(left.values())
            last = next((g for g in groups if g[0] == "Advanced Properties"),
                        None)
            if last is None:
                groups.append(["Advanced Properties", rest])
            else:
                last[1].extend(rest)
        for band in self._sections.values():
            band.setParent(None)
            band.deleteLater()
        self._sections, self._items, self._row = {}, [], 0
        while self.grid.count():
            self.grid.takeAt(0)
        for title, mine in groups:
            rest = title == "Advanced Properties"
            held = rest and fold_rest is False and title in self.shut
            if held:
                self.shut.discard(title)
            self.add_section(title, folded=bool(rest and fold_rest)
                             or title in fold)
            if held:
                self.shut.add(title)
            for w in mine:
                self._items.append(w)
                self._put(w)
        for title in self._sections:
            self._section_shown(title)
        return "\n\n".join(notes)

    def set_label(self, widget: QtWidgets.QWidget, text: str) -> None:
        """Retitle a row whose meaning changes with the mode it is in."""
        label = self._labels.get(id(widget))
        if label is not None:
            label.setText(ROW_WORDS.get(text, text))

    def has(self, widget: QtWidgets.QWidget) -> bool:
        """Whether a widget is a row of its own here."""
        return id(widget) in self._labels

    def set_visible(self, widget: QtWidgets.QWidget, on: bool) -> None:
        """Show or hide a row, label and all, so no orphan caption is left."""
        self._wanted[id(widget)] = bool(on)
        band = self._band_of(widget)
        self._show_row(widget, bool(on) and not self._put_away(widget)
                       and (band is None or band.isChecked()))
        if band is not None:
            self._section_shown(next(t for t, b in self._sections.items()
                                     if b is band))

    def _show_row(self, widget: QtWidgets.QWidget, on: bool) -> None:
        widget.setVisible(on)
        label = self._labels.get(id(widget))
        if label is not None:
            label.setVisible(on)

    # -- the groups ---------------------------------------------------------

    def add_section(self, title: str, folded: bool = False) -> SectionBand:
        """A heading over the rows that follow; ``folded``, put away until
        it is first opened."""
        head = SectionBand(SECTION_WORDS.get(title, title))
        if folded and title not in self.begun:
            self.begun.add(title)
            self.shut.add(title)
        self._items.append(head)
        self._put(head)
        self._sections[title] = head
        if title in self.shut:
            # the rows are not there yet: folded once the panel is up
            QtCore.QTimer.singleShot(0, head, lambda: head.setChecked(False))
        head.toggled.connect(lambda on, t=title: self._folded_by_hand(t, on))
        return head

    def _band_of(self, widget) -> Optional[SectionBand]:
        band = None
        for item in self._items:
            if isinstance(item, SectionBand):
                band = item
            elif item is widget:
                return band
        return None

    def _rows_of(self, title: str) -> list:
        head, out, inside = self._sections.get(title), [], False
        for item in self._items:
            if isinstance(item, SectionBand):
                inside = item is head
            elif inside:
                out.append(item)
        return out

    def _folded_by_hand(self, title: str, on: bool) -> None:
        (self.shut.discard if on else self.shut.add)(title)
        for w in self._rows_of(title):
            wanted = self._wanted.setdefault(id(w), not w.isHidden())
            self._show_row(w, on and wanted and not self._put_away(w))
        window = self.window()
        if window is not self and window.isVisible():
            QtCore.QTimer.singleShot(0, window, window.adjustSize)

    def _section_shown(self, title: str) -> None:
        """A heading over nothing is no heading."""
        head = self._sections.get(title)
        if head is None:
            return
        rows = self._rows_of(title)
        head.setVisible(title not in self._off and (not rows or any(
            self._wanted.get(id(w), not w.isHidden())
            and not self._put_away(w) for w in rows)))

    def rename_section(self, title: str, words: str) -> None:
        """Another heading over the same rows; it is still asked for by
        the title it was made with."""
        self._sections[title].setText(words)

    def set_section_visible(self, title: str, on: bool) -> None:
        (self._off.discard if on else self._off.add)(title)
        self._section_shown(title)

    def add_separator(self) -> None:
        line = QtWidgets.QFrame()
        line.setProperty("ruler", True)
        line.setFrameShape(QtWidgets.QFrame.HLine)
        line.setStyleSheet("color: %s;" % C.border)
        self._items.append(line)
        self._put(line)
