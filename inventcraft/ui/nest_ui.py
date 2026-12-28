"""The Nest window: what to lay out, on what, and how.

The search runs on a thread of its own and only ever sees plain numbers;
whatever it finds better is laid on the sheet here, so the nest is seen
getting tighter and can be stopped as soon as it will do.
"""

from __future__ import annotations

import json
import threading
from typing import List, Optional

from PySide6 import QtCore, QtGui, QtWidgets

from ..core.cam import STRAIGHT_CUTS, TRUE_SHAPE, CamDocument
from ..core.toolpath import ToolpathReport
from . import i18n, icons
from .theme import C
from .widgets import ExpressionEdit, FormRows

TURN_LABELS = (("none", "Not turned"), ("180", "Half turns (grain)"),
               ("90", "Quarter turns"), ("45", "Every 45 degrees"),
               ("15", "Every 15 degrees"))


class _Wire(QtCore.QObject):
    """From the search's thread to the window's."""

    better = QtCore.Signal(object, object)
    done = QtCore.Signal(object, object, str)


class NestDialog(QtWidgets.QDialog):
    """Lays the parts out on as few sheets as it can."""

    def __init__(self, controller) -> None:
        super().__init__(controller.host)
        self.controller = controller
        self.doc: CamDocument = controller.document
        self._snapshot = self.doc.snapshot()
        self._was_modified = self.doc.modified
        self._closed = False
        self._job = None
        self._stop = threading.Event()
        self._latest = None
        self.wire = _Wire(self)
        self.wire.better.connect(self._better)
        self.wire.done.connect(self._done)
        # not every find is drawn: a lot of parts takes a while to
        self._drawing = QtCore.QTimer(self)
        self._drawing.setSingleShot(True)
        self._drawing.setInterval(400)
        self._drawing.timeout.connect(self._show_latest)

        self.setWindowTitle("Nest Parts")
        self.setWindowIcon(icons.icon("nest", 24))
        self.setWindowFlags(QtCore.Qt.Tool | QtCore.Qt.WindowTitleHint
                            | QtCore.Qt.WindowCloseButtonHint)
        self.setModal(False)
        self.setMinimumWidth(460)

        root = QtWidgets.QVBoxLayout(self)
        root.setContentsMargins(12, 10, 12, 10)
        root.setSpacing(9)
        settings = self.doc.nest

        form = FormRows()
        root.addWidget(form)
        self.mode = QtWidgets.QComboBox()
        self.mode.addItem("True shape", TRUE_SHAPE)
        self.mode.addItem("Straight cuts, edge to edge", STRAIGHT_CUTS)
        self.mode.setToolTip(
            "True shape lays parts in the bays and holes of others. "
            "Straight cuts keeps to what a saw or a guillotine can cut")
        self.mode.setCurrentIndex(max(0, self.mode.findData(settings.mode)))
        self.mode.currentIndexChanged.connect(self._mode_changed)
        form.add("Layout", self.mode)
        self.turns = self._turn_box(settings.turns, False)
        form.add("Turning", self.turns)

        self.parts = self._table(("Part", "Quantity", "Turning"))
        root.addWidget(self.parts, 2)
        self._rows: List[int] = []
        self._fill_parts()

        self.sheets = self._table(("Sheet width", "Sheet height",
                                   "How many"))
        root.addWidget(self.sheets, 1)
        self._fill_sheets()
        line = QtWidgets.QHBoxLayout()
        self.add_size = QtWidgets.QPushButton("Add Sheet Size")
        self.add_size.clicked.connect(lambda: self._add_size(["", "", ""]))
        self.drop_size = QtWidgets.QPushButton("Remove Size")
        self.drop_size.clicked.connect(self._remove_size)
        line.addWidget(self.add_size)
        line.addWidget(self.drop_size)
        line.addStretch(1)
        root.addLayout(line)

        form = FormRows()
        root.addWidget(form)
        self.gap = ExpressionEdit(settings.gap, self.doc.params, "mm",
                                  optional="automatic", compact=True)
        self.gap.setToolTip("Between parts. Left empty it is room for the "
                            "cutter and its lead")
        form.add("Gap", self.gap)
        self.seconds = QtWidgets.QSpinBox()
        self.seconds.setRange(1, 3600)
        self.seconds.setSuffix(" s")
        self.seconds.setValue(int(settings.seconds))
        self.seconds.setToolTip("How long it goes on looking for better")
        form.add("Time", self.seconds)
        self.keep = QtWidgets.QCheckBox("Leave parts placed by hand")
        self.keep.setChecked(settings.keep_manual)
        form.add("", self.keep)

        self.note = QtWidgets.QLabel("")
        self.note.setWordWrap(True)
        self.note.setMinimumHeight(34)
        root.addWidget(self.note)

        buttons = QtWidgets.QHBoxLayout()
        self.start = QtWidgets.QPushButton("Nest")
        self.start.setProperty("primary", True)
        self.start.setDefault(True)
        self.start.clicked.connect(self.start_or_stop)
        buttons.addWidget(self.start)
        buttons.addStretch(1)
        self.ok = QtWidgets.QPushButton("OK")
        self.ok.clicked.connect(self.commit)
        cancel = QtWidgets.QPushButton("Cancel")
        cancel.clicked.connect(self.cancel)
        buttons.addWidget(self.ok)
        buttons.addWidget(cancel)
        root.addLayout(buttons)
        self._mode_changed()

    # -------------------------------------------------------------- filling

    @staticmethod
    def _table(heads) -> QtWidgets.QTableWidget:
        table = QtWidgets.QTableWidget(0, len(heads))
        table.setHorizontalHeaderLabels(list(heads))
        table.verticalHeader().hide()
        table.horizontalHeader().setSectionResizeMode(
            QtWidgets.QHeaderView.Stretch)
        table.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectRows)
        return table

    @staticmethod
    def _turn_box(value: str, blank: bool) -> QtWidgets.QComboBox:
        box = QtWidgets.QComboBox()
        if blank:
            box.addItem("As above", "")
        for key, label in TURN_LABELS:
            box.addItem(label, key)
        box.setCurrentIndex(max(0, box.findData(value)))
        return box

    def _fill_parts(self) -> None:
        seen = set()
        for placed in self.doc.active():
            if placed.id in seen:
                continue
            same = self.doc.copies(placed)
            seen.update(p.id for p in same)
            row = self.parts.rowCount()
            self.parts.insertRow(row)
            self._rows.append(placed.id)
            name = QtWidgets.QTableWidgetItem(placed.ref.label
                                              or placed.label)
            name.setFlags(name.flags() & ~QtCore.Qt.ItemIsEditable)
            if placed.error:
                name.setForeground(QtGui.QBrush(QtGui.QColor(C.error)))
                name.setToolTip(placed.error)
            self.parts.setItem(row, 0, name)
            many = QtWidgets.QSpinBox()
            many.setRange(1, 9999)
            many.setValue(len(same))
            self.parts.setCellWidget(row, 1, many)
            self.parts.setCellWidget(row, 2, self._turn_box(placed.turns,
                                                            True))

    def _fill_sheets(self) -> None:
        width, height = self.doc.own_size()
        self._add_size(["%g" % width, "%g" % height, self.doc.nest.count])
        for column in (0, 1):
            item = self.sheets.item(0, column)
            item.setFlags(item.flags() & ~QtCore.Qt.ItemIsEditable)
            item.setToolTip("Set in Sheet and Tool")
        for row in self.doc.nest.sizes:
            self._add_size(row)

    def _add_size(self, values) -> None:
        row = self.sheets.rowCount()
        self.sheets.insertRow(row)
        for column, value in enumerate(values):
            item = QtWidgets.QTableWidgetItem(value)
            if column == 2:
                item.setToolTip("Left empty: as many as it takes")
            self.sheets.setItem(row, column, item)

    def _remove_size(self) -> None:
        row = self.sheets.currentRow()
        if row > 0:                     # the first is the document's own
            self.sheets.removeRow(row)

    def _mode_changed(self) -> None:
        self.keep.setEnabled(self.mode.currentData() != STRAIGHT_CUTS)

    # ------------------------------------------------------------- settings

    def take(self) -> None:
        """What the window says, into the document."""
        nest = self.doc.nest
        nest.mode = self.mode.currentData()
        nest.turns = self.turns.currentData()
        nest.gap = self.gap.text().strip()
        nest.seconds = float(self.seconds.value())
        nest.keep_manual = self.keep.isChecked()

        def cell(row, column):
            item = self.sheets.item(row, column)
            return item.text().strip() if item is not None else ""

        nest.count = cell(0, 2)
        nest.sizes = [[cell(row, c) for c in range(3)]
                      for row in range(1, self.sheets.rowCount())
                      if cell(row, 0) and cell(row, 1)]
        for row, part_id in enumerate(self._rows):
            placed = self.doc.part(part_id)
            if placed is None:
                continue
            for same in self.doc.copies(placed):
                same.turns = self.parts.cellWidget(row, 2).currentData()
            self.doc.set_quantity(placed,
                                  self.parts.cellWidget(row, 1).value())
        self.doc.modified = True

    # -------------------------------------------------------------- nesting

    @property
    def running(self) -> bool:
        return self._job is not None

    def start_or_stop(self) -> None:
        if self.running:
            self._stop.set()
            return
        self.take()
        try:
            job = self.doc.nest_job()
        except ValueError as exc:
            self._say(str(exc), C.error)
            return
        self._job, self._latest = job, None
        self._stop = stop = threading.Event()
        wire, seconds = self.wire, self.doc.nest.seconds
        self.start.setText("Stop")
        for widget in (self.mode, self.turns, self.parts, self.sheets,
                       self.add_size, self.drop_size, self.gap, self.seconds,
                       self.keep, self.ok):
            widget.setEnabled(False)
        self._say("Looking for the first layout...")

        def work() -> None:
            layout, wrong = None, ""
            try:
                layout = job.search.run(
                    seconds, lambda found: wire.better.emit(job, found),
                    stop.is_set)
            except Exception as exc:                    # noqa: BLE001
                wrong = str(exc) or type(exc).__name__
            try:
                wire.done.emit(job, layout, wrong)
            except RuntimeError:
                pass                    # the window has gone

        threading.Thread(target=work, name="inventcraft-nest",
                         daemon=True).start()

    def _better(self, job, found) -> None:
        if job is not self._job:
            return
        self._latest = found
        if not self._drawing.isActive():
            self._drawing.start()

    def _show_latest(self) -> None:
        if self._job is None or self._latest is None:
            return
        found, self._latest = self._latest, None
        self.doc.apply_nest(self._job, found)
        # the cuts are of the layout before: worked out again at the end
        self.doc.last_report.toolpath = ToolpathReport()
        self.controller.draw(keep_camera=True)
        self.controller.browser.refresh()
        self._say(self.describe(found) + "  "
                  + i18n.tr("Still looking..."))

    def _done(self, job, layout, wrong: str) -> None:
        if job is not self._job:
            return
        self._job, self._latest = None, None
        self._drawing.stop()
        self.start.setText("Nest")
        for widget in (self.mode, self.turns, self.parts, self.sheets,
                       self.add_size, self.drop_size, self.gap, self.seconds,
                       self.ok):
            widget.setEnabled(True)
        self._mode_changed()
        if wrong:
            self._say(wrong, C.error)
            return
        if not layout.placed and self._stop.is_set():
            self._say("Stopped before anything was laid out.")
            self.controller.rebuild()
            return
        self.doc.apply_nest(job, layout)
        report = self.controller.rebuild(keep_camera=False)
        if layout.left_out:
            self._say(self.describe(layout), C.warn)
        elif report.toolpath.errors:
            self._say(report.toolpath.errors[0], C.error)
        else:
            self._say(self.describe(layout), C.text)

    def describe(self, layout) -> str:
        """How good a layout is."""
        text = [i18n.tr("%d sheet(s), %.1f %% used." % (
            len(layout.sheets), 100.0 * self.doc.used_share()))]
        if layout.offcut is not None:
            _sheet, x0, y0, x1, y1 = layout.offcut
            text.append(i18n.tr("Biggest offcut %.0f x %.0f mm."
                                % (x1 - x0, y1 - y0)))
        if layout.left_out:
            text.append(i18n.tr("%d part(s) did not fit."
                                % len(layout.left_out)))
        return " ".join(text)

    def _say(self, text: str, colour: Optional[str] = None) -> None:
        self.note.setStyleSheet("color: %s;" % (colour or C.text_dim))
        self.note.setText(text)

    # -------------------------------------------------------------- closing

    def commit(self) -> None:
        if self.running:
            return
        self.take()
        self._closed = True
        self.controller.rebuild()
        self.close()

    def cancel(self) -> None:
        self._put_back()
        self.close()

    def _put_back(self) -> None:
        self._stop.set()
        self._job = None
        self._drawing.stop()
        self._closed = True
        self.doc.load_dict(json.loads(self._snapshot))
        self.controller.rebuild()

    def closeEvent(self, event: QtGui.QCloseEvent) -> None:
        if not self._closed:            # by its X: a close() from in here
            self._put_back()            # would not be heard
        self.controller.dialog_finished(self)
        super().closeEvent(event)

    def keyPressEvent(self, event: QtGui.QKeyEvent) -> None:
        if event.key() == QtCore.Qt.Key_Escape:
            self.cancel()
            return
        super().keyPressEvent(event)
