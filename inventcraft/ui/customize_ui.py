"""Manage, Customize: the model on sliders and lists (core/customize.py),
and Set Up, where whoever made it says which values those are."""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from PySide6 import QtCore, QtWidgets

from ..core import customize
from . import icons
from .rules_ui import FormDialog

SETUP = 2               # what the panel ends with when Set Up is pressed


def show(window, document) -> None:
    """The panel, again after each Set Up, until it is done with."""
    if not customize.candidates(document):
        QtWidgets.QMessageBox.information(
            window, "Customize",
            "There is nothing to customize yet. Add user parameters in "
            "Parameters and use them in the model's dimensions: each one "
            "that is a number can have a slider or a list here.")
        return
    while True:
        undo, redo = list(document._undo), list(document._redo)
        before, state = document.params.to_list(), document.snapshot()
        document.push_undo()
        panel = CustomizeDialog(window, document)
        answer = panel.exec()
        if document.params.to_list() == before:
            # looked at and left alone: not a step to undo
            document._undo[:], document._redo[:] = undo, redo
        else:
            # however many times it was built on the way, one step
            document._undo[:] = undo + [state]
        if answer != SETUP:
            return
        SetUpDialog(window, document).exec()
        if not customize.candidates(document):
            return


class CustomizeDialog(FormDialog):
    """What FormDialog does for a rule, for the model's own values."""

    def __init__(self, window, document) -> None:
        self._opened: Dict[str, str] = {
            p.name: p.expression for p in document.params}
        super().__init__(window, document, "Customize",
                         customize.controls(document))
        self.setWindowIcon(icons.icon("customize", 24))
        self.reset_btn = self.buttons.addButton(
            "Start Again", QtWidgets.QDialogButtonBox.ResetRole)
        self.reset_btn.setToolTip("Every value as it was when this opened")
        self.reset_btn.clicked.connect(self._reset)
        self.setup_btn = self.buttons.addButton(
            "Set Up...", QtWidgets.QDialogButtonBox.ActionRole)
        self.setup_btn.setToolTip("Choose which values are here, their "
                                  "names and their limits")
        self.setup_btn.clicked.connect(self._set_up)
        self.export_btn = self.buttons.addButton(
            "Export...", QtWidgets.QDialogButtonBox.ActionRole)
        self.export_btn.setToolTip("Save the model as it is now: STL or 3MF "
                                   "for printing, STEP for another program")
        self.export_btn.clicked.connect(self._export)
        self.export_btn.setVisible(hasattr(window, "export_geometry"))

    def _reset(self) -> None:
        for name, expression in self._opened.items():
            if name in self.document.params:
                self.document.params.set_expression(name, expression)
        self._pending.stop()
        self._rebuild()
        self._show_values()

    def _show_values(self) -> None:
        """The controls where the parameters are."""
        by_name = {c.param: c for c in self.controls}
        for name, widget in self.widgets.items():
            c, value = by_name[name], self._value(name)
            widget.blockSignals(True)
            if c.kind == "slider":
                widget.setValue(int(round((value - c.low) / (c.step or 1))))
                label = widget.parentWidget().findChild(QtWidgets.QLabel)
                label.setText(("%g %s" % (value, c.unit)).strip())
            elif c.kind == "switch":
                widget.setChecked(value != 0)
            elif c.kind == "choice":
                widget.setCurrentIndex(next(
                    (i for i, v in enumerate(c.values)
                     if abs(v - value) < 1e-9), -1))
            else:
                widget.setValue(value)
            widget.blockSignals(False)

    def _settle(self) -> None:
        """What the last drag asked for, built now."""
        if self._pending.isActive():
            self._pending.stop()
            self._rebuild()

    def _export(self) -> None:
        self._settle()
        self.host.export_geometry()

    def _set_up(self) -> None:
        # what was changed so far stays; it is one step to undo
        self._settle()
        self.done(SETUP)


SHOW, LABEL, KIND, LOW, HIGH, STEP, OPTIONS = range(7)
KIND_NAMES = (("slider", "Slider"), ("number", "Number"),
              ("choice", "List"), ("switch", "Yes or No"))


def options_text(options) -> str:
    """Options as they are typed: Small = 20, Large = 30."""
    return ", ".join("%g" % v if words == "%g" % v
                     else "%s = %g" % (words, v) for words, v in options)


def options_from(text: str) -> List[Any]:
    out: List[Any] = []
    for part in text.replace(";", ",").split(","):
        if part.strip():
            words, sign, value = part.rpartition("=")
            out.append([words.strip(), value.strip()] if sign
                       else value.strip())
    return out


class SetUpDialog(QtWidgets.QDialog):
    """Which user parameters the panel shows, and how."""

    def __init__(self, window, document) -> None:
        super().__init__(window)
        self.document = document
        self.setWindowTitle("Set Up Customize")
        self.setWindowIcon(icons.icon("customize", 24))
        self.resize(820, 420)
        outer = QtWidgets.QVBoxLayout(self)
        note = QtWidgets.QLabel(
            "Tick the values anyone may change. A list is typed as "
            "Small = 20, Large = 30, or just the numbers.")
        note.setProperty("hint", True)
        note.setWordWrap(True)
        outer.addWidget(note)
        self.params = customize.candidates(document)
        self.table = QtWidgets.QTableWidget(len(self.params), 7)
        self.table.setHorizontalHeaderLabels(
            ["Parameter", "Shown as", "Kind", "From", "To", "Step", "List"])
        self.table.verticalHeader().hide()
        head = self.table.horizontalHeader()
        for col in (SHOW, KIND, LOW, HIGH, STEP):
            head.setSectionResizeMode(col,
                                      QtWidgets.QHeaderView.ResizeToContents)
        for col in (LABEL, OPTIONS):
            head.setSectionResizeMode(col, QtWidgets.QHeaderView.Stretch)
        ready = customize.is_set_up(document)
        self.kinds: List[QtWidgets.QComboBox] = []
        for row, p in enumerate(self.params):
            c = p.control or customize.guess(p)
            tick = QtWidgets.QTableWidgetItem(p.name)
            tick.setFlags(QtCore.Qt.ItemIsEnabled
                          | QtCore.Qt.ItemIsUserCheckable)
            tick.setCheckState(QtCore.Qt.Checked if p.control or not ready
                               else QtCore.Qt.Unchecked)
            tick.setToolTip(p.comment)
            self.table.setItem(row, SHOW, tick)
            texts = {LABEL: c.get("label") or customize.name_of(p),
                     OPTIONS: options_text(c.get("options", []))}
            for col, key in ((LOW, "low"), (HIGH, "high"), (STEP, "step")):
                texts[col] = "%g" % c[key] if key in c else ""
            for col, text in texts.items():
                self.table.setItem(row, col, QtWidgets.QTableWidgetItem(text))
            kind = QtWidgets.QComboBox()
            for key, words in KIND_NAMES:
                kind.addItem(words, key)
            kind.setCurrentIndex(kind.findData(c["kind"]))
            kind.currentIndexChanged.connect(
                lambda _i, r=row: self._kind_changed(r))
            self.table.setCellWidget(row, KIND, kind)
            self.kinds.append(kind)
            self._kind_changed(row)
        outer.addWidget(self.table, 1)
        self.message = QtWidgets.QLabel()
        self.message.setWordWrap(True)
        outer.addWidget(self.message)
        buttons = QtWidgets.QDialogButtonBox(
            QtWidgets.QDialogButtonBox.Ok | QtWidgets.QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        outer.addWidget(buttons)

    def _kind_changed(self, row: int) -> None:
        """Only the cells its kind reads can be typed in."""
        kind = self.kinds[row].currentData()
        open_ = {"slider": (LOW, HIGH, STEP), "number": (LOW, HIGH, STEP),
                 "choice": (OPTIONS,), "switch": ()}[kind]
        for col in (LOW, HIGH, STEP, OPTIONS):
            item = self.table.item(row, col)
            item.setFlags(QtCore.Qt.ItemIsEnabled | QtCore.Qt.ItemIsEditable
                          | QtCore.Qt.ItemIsSelectable if col in open_
                          else QtCore.Qt.NoItemFlags)

    def _control(self, row: int) -> Optional[Dict[str, Any]]:
        if self.table.item(row, SHOW).checkState() != QtCore.Qt.Checked:
            return None

        def text(col: int) -> str:
            return self.table.item(row, col).text().strip()
        kind = self.kinds[row].currentData()
        out: Dict[str, Any] = {"kind": kind}
        if text(LABEL) != customize.name_of(self.params[row]):
            out["label"] = text(LABEL)
        if kind == "choice":
            out["options"] = options_from(text(OPTIONS))
        elif kind != "switch":
            for col, key in ((LOW, "low"), (HIGH, "high"), (STEP, "step")):
                if text(col):
                    out[key] = text(col).replace(",", ".")
        return customize.check(out)

    def accept(self) -> None:
        made = []
        for row, p in enumerate(self.params):
            try:
                made.append(self._control(row))
            except ValueError as exc:
                self.message.setText("%s: %s." % (p.name, exc))
                return
        if made != [p.control for p in self.params]:
            self.document.push_undo()
            for p, control in zip(self.params, made):
                p.control = control
            self.document.modified = True
        super().accept()
