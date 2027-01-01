"""The 3D print environment's windows: Print Check, Body Colours and
Export All.

Print Check is one window for getting a part onto a printer: pick the
printer, the filament and which way up, and it says what a slicer would
say too late (fit, overhangs, bridges, thin walls, holes on their side),
what it costs in time and plastic, which way up is best and why, lays the
copies out on plates and writes them as 3MF, and spreads a batch over all
three printers.
"""

from __future__ import annotations

import os
from typing import Optional

from PySide6 import QtCore, QtGui, QtWidgets

from ..core import exportall, printareas, printing


class PrintDialog(QtWidgets.QDialog):
    """Print Check for the part in front."""

    UPS = (("+Z", "Z up"), ("-Z", "Z down"), ("+X", "X up"),
           ("-X", "X down"), ("+Y", "Y up"), ("-Y", "Y down"))

    def __init__(self, host, parent=None):
        super().__init__(parent or host)
        self.host = host
        self.setWindowTitle("Print Check")
        self.setObjectName("print_check")
        self.resize(560, 640)
        lay = QtWidgets.QVBoxLayout(self)

        form = QtWidgets.QFormLayout()
        self.printer = QtWidgets.QComboBox()
        for name, p in printing.PRINTERS.items():
            self.printer.addItem("%s   %g x %g x %g" % ((name,) + p.bed),
                                 name)
        self.printer.setCurrentIndex(1)
        form.addRow("Printer", self.printer)
        self.filament = QtWidgets.QComboBox()
        for name in printing.FILAMENTS:
            self.filament.addItem(name, name)
        form.addRow("Filament", self.filament)
        row = QtWidgets.QHBoxLayout()
        self.up = QtWidgets.QComboBox()
        for key, label in self.UPS:
            self.up.addItem(label, key)
        row.addWidget(self.up, 1)
        self.suggest_button = QtWidgets.QPushButton("Suggest")
        self.suggest_button.setToolTip("Try all six ways up and say which "
                                       "is best, and why")
        row.addWidget(self.suggest_button)
        form.addRow("Up", row)
        self.infill = QtWidgets.QSpinBox()
        self.infill.setRange(0, 100)
        self.infill.setValue(15)
        self.infill.setSuffix(" %")
        form.addRow("Infill", self.infill)
        lay.addLayout(form)

        self.findings = QtWidgets.QListWidget()
        self.findings.setObjectName("print_findings")
        lay.addWidget(self.findings, 2)
        self.estimate_label = QtWidgets.QLabel("")
        self.estimate_label.setObjectName("print_estimate")
        lay.addWidget(self.estimate_label)

        self.ways = QtWidgets.QTableWidget(0, 4)
        self.ways.setHorizontalHeaderLabels(["Up", "Supports", "On bed",
                                             "Why"])
        self.ways.horizontalHeader().setStretchLastSection(True)
        self.ways.verticalHeader().setVisible(False)
        self.ways.setEditTriggers(QtWidgets.QAbstractItemView.NoEditTriggers)
        self.ways.setSelectionBehavior(
            QtWidgets.QAbstractItemView.SelectRows)
        self.ways.hide()
        lay.addWidget(self.ways, 1)

        box = QtWidgets.QGroupBox("Plates")
        grid = QtWidgets.QGridLayout(box)
        grid.addWidget(QtWidgets.QLabel("Copies"), 0, 0)
        self.copies = QtWidgets.QSpinBox()
        self.copies.setRange(1, 999)
        grid.addWidget(self.copies, 0, 1)
        grid.addWidget(QtWidgets.QLabel("Elephant foot"), 0, 2)
        self.foot = QtWidgets.QDoubleSpinBox()
        self.foot.setRange(0.0, 1.0)
        self.foot.setSingleStep(0.05)
        self.foot.setSuffix(" mm")
        self.foot.setToolTip("A chamfer round the bottom edge, so the "
                             "squashed first layer comes back to size")
        grid.addWidget(self.foot, 0, 3)
        self.export_button = QtWidgets.QPushButton("Export 3MF...")
        self.export_button.setToolTip("The copies laid out on the "
                                      "printer's plates, one 3MF a plate")
        grid.addWidget(self.export_button, 1, 0, 1, 2)
        self.plan_button = QtWidgets.QPushButton("Plan on all printers")
        self.plan_button.setToolTip("Spread the copies over the three "
                                    "printers so they finish together")
        grid.addWidget(self.plan_button, 1, 2, 1, 2)
        lay.addWidget(box)
        self.plan_text = QtWidgets.QPlainTextEdit()
        self.plan_text.setReadOnly(True)
        self.plan_text.setObjectName("print_plan")
        self.plan_text.setMaximumHeight(90)
        self.plan_text.hide()
        lay.addWidget(self.plan_text)

        buttons = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.Close)
        buttons.rejected.connect(self.close)
        lay.addWidget(buttons)

        for combo in (self.printer, self.filament, self.up):
            combo.currentIndexChanged.connect(self.run_check)
        self.infill.valueChanged.connect(self.run_check)
        self.suggest_button.clicked.connect(self.suggest)
        self.ways.cellClicked.connect(self._take_way)
        self.export_button.clicked.connect(lambda: self.export_3mf())
        self.plan_button.clicked.connect(self.make_plan)
        self.report: Optional[printing.Report] = None
        self.estimate: Optional[printing.Estimate] = None
        self.choices = []
        QtCore.QTimer.singleShot(0, self.run_check)

    # -- what is being printed -----------------------------------------------

    def shape(self):
        document = self.host.active_document
        return getattr(document, "shape", None)

    def name(self) -> str:
        return getattr(self.host.active_document, "title", "") or "Part"

    def settings(self):
        return (self.printer.currentData(), self.up.currentData(),
                self.filament.currentData())

    # -- the check ---------------------------------------------------------------

    def run_check(self) -> None:
        shape = self.shape()
        self.findings.clear()
        if shape is None:
            self.findings.addItem("There is no body to print.")
            self.estimate_label.setText("")
            return
        printer_name, up, filament = self.settings()
        QtWidgets.QApplication.setOverrideCursor(QtCore.Qt.WaitCursor)
        try:
            self.report = printing.check(shape, printer_name, up)
            self.estimate = printing.estimate(
                shape, printer_name, up, filament,
                self.infill.value() / 100.0, report=self.report)
        finally:
            QtWidgets.QApplication.restoreOverrideCursor()
        style = self.style()
        good = style.standardIcon(QtWidgets.QStyle.SP_DialogApplyButton)
        bad = style.standardIcon(QtWidgets.QStyle.SP_MessageBoxWarning)
        for f in self.report.findings:
            item = QtWidgets.QListWidgetItem(good if f.ok else bad, f.text)
            item.setData(QtCore.Qt.UserRole, f.kind)
            self.findings.addItem(item)
        self.estimate_label.setText("About %s." % self.estimate.text())

    def suggest(self) -> None:
        shape = self.shape()
        if shape is None:
            return
        self.choices = printing.suggest(shape, self.printer.currentData())
        self.ways.setRowCount(len(self.choices))
        for row, c in enumerate(self.choices):
            label = dict(self.UPS).get(c.up, c.up)
            cells = [label + ("  (best)" if row == 0 else ""),
                     "none" if c.support_area < 1 else
                     "%.0f mm2" % c.support_area,
                     "%.0f mm2" % c.contact_area, "; ".join(c.reasons)]
            for col, text in enumerate(cells):
                self.ways.setItem(row, col, QtWidgets.QTableWidgetItem(text))
        self.ways.resizeColumnsToContents()
        self.ways.show()
        self.up.setCurrentIndex(self.up.findData(self.choices[0].up))

    def _take_way(self, row: int, _col: int) -> None:
        if 0 <= row < len(self.choices):
            self.up.setCurrentIndex(self.up.findData(self.choices[row].up))

    # -- plates ----------------------------------------------------------------

    def export_3mf(self, path: str = "") -> list:
        from ..core import threemf
        shape = self.shape()
        if shape is None:
            return []
        printer_name, up, _filament = self.settings()
        if not path:
            start = self.host.in_project(self.name() + ".3mf")
            path, _ = QtWidgets.QFileDialog.getSaveFileName(
                self, "Export 3MF", start, "3MF (*.3mf)")
            if not path:
                return []
        size = printing.extents(shape, up)
        try:
            plates = printing.pack([(self.name(), size,
                                     self.copies.value())],
                                   printing.printer(printer_name))
        except ValueError as exc:
            QtWidgets.QMessageBox.warning(self, "Export 3MF", str(exc))
            return []
        document = self.host.active_document
        parts = threemf.pieces_of(document) if hasattr(
            document, "coloured_bodies") else []
        colour = parts[0][2] if len(parts) == 1 else None
        painted = any(len(p) > 3 and p[3].get("face_colours") for p in parts)
        # Chamfering changes the face indices used for triangle colours.
        if painted and self.foot.value():
            QtWidgets.QMessageBox.warning(
                self, "Export 3MF", "Set Elephant foot to 0 mm to export face colours.")
            return []
        if len(parts) > 1 or painted:
            # a multi-material part: each plate copy is its bodies, each
            # in its own colour
            written = self._export_bodies(path, plates, parts, up)
        else:
            written = threemf.write_plates(
                path, plates, {self.name(): shape}, {self.name(): up},
                {self.name(): colour}, self.foot.value())
        self.host.status_message.setText(
            "Exported %s" % ", ".join(os.path.basename(w) for w in written))
        return written

    def _export_bodies(self, path, plates, parts, up):
        """A multi-material part on plates: each copy is all its solids,
        each solid its own object in its own colour."""
        from ..core import kernel, threemf
        settings = [dict(p[3]) if len(p) > 3 else {} for p in parts]
        special = threemf.has_settings(parts)
        parts = [p[:3] for p in parts]
        # laid down by the plastic; the slicer's areas go along with it
        whole = kernel.compound([p[1] for p, s in zip(parts, settings)
                                 if not s.get("as")])
        ready = {}
        for turned in (False, True):
            ready[turned] = printing.orient(
                whole, up, turned, along=[p[1] for p in parts])[1:]
        base, ext = os.path.splitext(path)
        written = []
        for i, plate in enumerate(plates):
            out = []
            for placed in plate:
                for (name, _b, colour), body, own in zip(
                        parts, ready[placed.turned], settings):
                    out.append(("%s %s %d" % (self.name(), name,
                                              placed.copy + 1),
                                kernel.translate(body, (placed.x,
                                                        placed.y, 0.0)),
                                colour) + ((dict(own, group="%s %d" % (
                                    self.name(), placed.copy + 1)),)
                                    if special else (own,) if own else ()))
            target = path if len(plates) == 1 else "%s plate %d%s" % (
                base, i + 1, ext or ".3mf")
            written.append(threemf.write(target, out))
        return written

    def make_plan(self) -> list:
        shape = self.shape()
        if shape is None:
            return []
        _printer, up, filament = self.settings()
        try:
            plans = printing.plan([printing.Job(self.name(), shape,
                                                self.copies.value(), up)],
                                  filament=filament)
        except ValueError as exc:
            self.plan_text.setPlainText(str(exc))
            self.plan_text.show()
            return []
        last = max(p.minutes for p in plans)
        lines = [p.text() for p in plans]
        lines.append("All done in %s." % printing.hours_text(last))
        self.plan_text.setPlainText("\n".join(lines))
        self.plan_text.show()
        return plans


class BodyColoursDialog(QtWidgets.QDialog):
    """A colour per solid of a multi-body part: what a multi-material
    printer prints each in, and the colours the STEP and 3MF carry; and
    what each is to the slicer (core/printareas): plastic, an infill area,
    a support blocker."""

    def __init__(self, host, parent=None):
        super().__init__(parent or host)
        self.host = host
        self.setWindowTitle("Body Colours")
        self.setObjectName("body_colours")
        lay = QtWidgets.QVBoxLayout(self)
        note = QtWidgets.QLabel(
            "A colour for each solid of this part: the filament a "
            "multi-material printer prints it in, and the colour it has "
            "in STEP and 3MF files. Click a colour to change it. A solid "
            "can also be an area for the slicer: denser infill, or where "
            "no support goes. It is then left out of the mass, the STEP "
            "and the STL, and goes in the 3MF for Bambu Studio and "
            "OrcaSlicer.")
        note.setWordWrap(True)
        note.setProperty("hint", True)
        lay.addWidget(note)
        self.table = QtWidgets.QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(
            ["Solid", "Colour", "Prints as", "Infill %", "Walls"])
        self.table.setMinimumSize(560, 200)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.verticalHeader().setVisible(False)
        lay.addWidget(self.table)
        buttons = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.Close)
        buttons.rejected.connect(self.close)
        lay.addWidget(buttons)
        self.fill()

    def document(self):
        return self.host.active_document

    def fill(self) -> None:
        doc = self.document()
        names = [b.name for b in doc.bodies if b.valid]
        self.table.setRowCount(len(names))
        for row, name in enumerate(names):
            self.table.setItem(row, 0, QtWidgets.QTableWidgetItem(name))
            cell = QtWidgets.QWidget()
            h = QtWidgets.QHBoxLayout(cell)
            h.setContentsMargins(2, 0, 2, 0)
            swatch = QtWidgets.QPushButton()
            swatch.setObjectName("colour_" + name)
            own = doc.body_colours.get(name, "")
            swatch.setText(own or "as the part")
            if own:
                swatch.setStyleSheet("background:%s; color:%s" % (
                    own, "#000" if QtGui.QColor(own).lightness() > 128
                    else "#fff"))
            swatch.clicked.connect(lambda _c=False, n=name: self.pick(n))
            h.addWidget(swatch, 1)
            clear = QtWidgets.QToolButton()
            clear.setText("x")
            clear.setToolTip("Back to the part's colour")
            clear.clicked.connect(lambda _c=False, n=name:
                                  self.set_colour(n, ""))
            h.addWidget(clear)
            self.table.setCellWidget(row, 1, cell)
            held = doc.print_areas.get(name, {})
            kind = QtWidgets.QComboBox()
            kind.setObjectName("prints_" + name)
            for key, label in printareas.KINDS:
                kind.addItem(label, key)
            kind.setCurrentIndex(kind.findData(held.get("as", "")))
            kind.activated.connect(
                lambda _i, n=name, w=kind: self.set_print(
                    n, "as", w.currentData()))
            self.table.setCellWidget(row, 2, kind)
            plain = held.get("as", "") in (printareas.PART,
                                           printareas.INFILL)
            for column, key in ((3, "infill"), (4, "walls")):
                field = QtWidgets.QLineEdit(str(held.get(key, "")))
                field.setObjectName("%s_%s" % (key, name))
                field.setPlaceholderText("slicer's")
                field.setEnabled(plain)
                field.editingFinished.connect(
                    lambda n=name, k=key, w=field: self.set_print(
                        n, k, w.text()))
                self.table.setCellWidget(row, column, field)
        self.table.resizeColumnToContents(0)
        self.table.resizeColumnToContents(2)
        self.table.setColumnWidth(1, 130)

    def set_print(self, name: str, key: str, value) -> None:
        """One of a solid's print settings changed."""
        doc = self.document()
        held = dict(doc.print_areas.get(name, {}))
        if str(held.get(key, "")) == str(value):
            return
        held[key] = value
        if key == "as" and value == printareas.INFILL \
                and "infill" not in held:
            held["infill"] = 40         # an area with nothing to say is none
        doc.push_undo()
        try:
            doc.set_print_area(name, held)
        except ValueError as exc:
            self.host.status_message.setText(str(exc))
            self.fill()
            return
        self.host.redisplay_body_colours()
        self.fill()

    def pick(self, name: str) -> None:
        doc = self.document()
        start = QtGui.QColor(doc.colour_of(name))
        colour = QtWidgets.QColorDialog.getColor(start, self, name)
        if colour.isValid():
            self.set_colour(name, colour.name())

    def set_colour(self, name: str, colour: str) -> None:
        doc = self.document()
        if colour:
            doc.body_colours[name] = colour
        else:
            doc.body_colours.pop(name, None)
        doc.note_change()
        self.host.redisplay_body_colours()
        self.fill()


class ExportAllDialog(QtWidgets.QDialog):
    """Every format at once into one folder."""

    def __init__(self, host, parent=None):
        super().__init__(parent or host)
        self.host = host
        self.setWindowTitle("Export All")
        self.setObjectName("export_all")
        lay = QtWidgets.QVBoxLayout(self)
        self.boxes = {}
        for kind in exportall.KINDS:
            box = QtWidgets.QCheckBox(exportall.LABELS[kind])
            box.setChecked(True)
            self.boxes[kind] = box
            lay.addWidget(box)
            if kind == "3mf":
                self.keep = QtWidgets.QCheckBox("Keep position")
                self.keep.setToolTip(
                    "The 3MF stays where it is modelled, for parts laid out "
                    "on the plate in the model. Off, it goes to the corner")
                self.keep.setStyleSheet("margin-left: 22px;")
                box.toggled.connect(self.keep.setEnabled)
                lay.addWidget(self.keep)
        row = QtWidgets.QHBoxLayout()
        document = host.active_document
        self.folder = QtWidgets.QLineEdit(os.path.join(
            host.project_folder(), getattr(document, "title", "") or "Part"))
        row.addWidget(self.folder, 1)
        browse = QtWidgets.QPushButton("...")
        browse.clicked.connect(self._browse)
        row.addWidget(browse)
        lay.addLayout(row)
        self.result = QtWidgets.QLabel("")
        self.result.setWordWrap(True)
        lay.addWidget(self.result)
        buttons = QtWidgets.QDialogButtonBox(
            QtWidgets.QDialogButtonBox.Ok | QtWidgets.QDialogButtonBox.Close)
        buttons.button(QtWidgets.QDialogButtonBox.Ok).setText("Export")
        buttons.accepted.connect(lambda: self.export())
        buttons.rejected.connect(self.close)
        lay.addWidget(buttons)

    def _browse(self) -> None:
        folder = QtWidgets.QFileDialog.getExistingDirectory(
            self, "Export All into", self.folder.text())
        if folder:
            self.folder.setText(folder)

    def export(self) -> dict:
        kinds = [k for k, box in self.boxes.items() if box.isChecked()]
        document = self.host.active_document
        try:
            done = exportall.export_all(document, self.folder.text(), kinds,
                                        getattr(document, "title", ""),
                                        keep=self.keep.isChecked())
        except Exception as exc:  # noqa: BLE001
            QtWidgets.QMessageBox.critical(self, "Export All", str(exc))
            return {}
        lines = ["Wrote " + ", ".join(os.path.basename(p)
                                       for p in done["written"])]
        for kind, why in done["skipped"]:
            lines.append("%s skipped: %s" % (kind.upper(), why))
        self.result.setText("\n".join(lines))
        self.host.status_message.setText(lines[0])
        return done
