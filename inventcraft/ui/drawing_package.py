"""File > Drawing Package. Work from saved files in isolated workspaces."""
from pathlib import Path

from PySide6 import QtCore, QtWidgets as W


def show(window):
    from ..bridge.drawing_package import generate
    from ..core import drawing

    current = getattr(window.active_document, "path", "") or ""
    if Path(current).suffix.lower() not in (".icpart", ".icasm"):
        current = ""
    dialog = W.QDialog(window)
    dialog.setWindowTitle("Drawing Package")
    form = W.QFormLayout(dialog)
    form.addRow(W.QLabel("Uses the last saved model. Save edits before publishing."))
    source = W.QLineEdit(current)
    source.setMinimumWidth(360)
    browse = W.QPushButton("Browse…")
    line = W.QHBoxLayout()
    line.addWidget(source)
    line.addWidget(browse)
    form.addRow("Model", line)
    output = W.QLineEdit()
    form.addRow("New folder", output)

    def choose():
        path, _ = W.QFileDialog.getOpenFileName(
            dialog, "Saved model", source.text(), "InventCraft (*.icpart *.icasm)")
        if path:
            source.setText(path)

    def suggest(path):
        if path:
            p = Path(path)
            output.setText(str(p.with_name(p.stem + " Drawings")) if p.name else "")

    suggest(current)
    browse.clicked.connect(choose)
    source.textChanged.connect(suggest)

    def choice(label, options, default):
        box = W.QComboBox()
        box.addItems(list(options))
        box.setCurrentText(default)
        form.addRow(label, box)
        return box

    size = choice("Paper", drawing.SHEET_ORDER, "A3")
    standard = choice("Projection", ["ISO", "ANSI"], "ISO")
    section = choice("Section", ["auto", "always", "never"], "auto")
    template = W.QLineEdit()
    template.setPlaceholderText("Default")
    form.addRow("Template name", template)
    parts = W.QCheckBox("Include unique component parts")
    parts.setChecked(True)
    detail = W.QCheckBox("Enlarge the first hole")
    flat = W.QCheckBox("Include sheet metal flat DXFs")
    flat.setChecked(True)
    for check in (parts, detail, flat):
        form.addRow(check)
    review = W.QGroupBox("Manufacturing review")
    review.setCheckable(True)
    review.setChecked(False)
    grid = W.QGridLayout(review)
    grid.addWidget(W.QLabel("Copy active models and list all parts. Draw and export STEP for the\n"
                            "root and sheet parts. Include flat DXFs and review tables."), 0, 0, 1, 4)
    limits = {}
    for i, (key, label) in enumerate([("web", "Between cuts"), ("edge", "To edge"),
                                      ("bend", "To bend"), ("radius", "Inside radius")]):
        field = W.QDoubleSpinBox()
        field.setRange(-0.01, 10000)
        field.setSingleStep(0.1)
        field.setSuffix(" mm")
        field.setSpecialValueText("Default")
        field.setValue(field.minimum())
        limits[key] = field
        col = (i % 2) * 2
        grid.addWidget(W.QLabel(label), 1 + i // 2, col)
        grid.addWidget(field, 1 + i // 2, col + 1)
    for check in (parts, flat):
        review.toggled.connect(check.setDisabled)
    form.addRow(review)
    buttons = W.QDialogButtonBox(W.QDialogButtonBox.Ok | W.QDialogButtonBox.Cancel)
    buttons.button(W.QDialogButtonBox.Ok).setText("Review plan…")
    buttons.accepted.connect(dialog.accept)
    buttons.rejected.connect(dialog.reject)
    form.addRow(buttons)
    while dialog.exec():
        options = dict(source=source.text(), folder=output.text(),
                       size=size.currentText(), standard=standard.currentText(),
                       template=template.text(), section=section.currentText(),
                       include_parts=parts.isChecked(), flat=flat.isChecked(),
                       detail=detail.isChecked())
        if review.isChecked():
            options.update(manufacturing=True, limits={
                k: f.value() for k, f in limits.items() if f.value() >= 0})
        try:
            rows = generate(**options, dry_run=True)["models"]
            confirm = W.QMessageBox(window)
            confirm.setWindowTitle("Review drawing plan")
            confirm.setText("Publish %d models as editable drawings, PDF and DXF?"
                            % sum(r.get('draw', True) for r in rows))
            confirm.setInformativeText(
                ("Includes native models, STEP, flat DXFs and CSVs.\n" if review.isChecked()
                 else "") + output.text())
            confirm.setDetailedText("\n".join("%d × %s" % (r["quantity"], r["source"])
                                               for r in rows))
            confirm.setStandardButtons(W.QMessageBox.Ok | W.QMessageBox.Cancel)
            if confirm.exec() != W.QMessageBox.Ok:
                continue
            bar = W.QProgressDialog("Publishing…", "Stop after model", 0, len(rows), window)
            bar.setWindowModality(QtCore.Qt.ApplicationModal)
            bar.setMinimumDuration(0)

            def tick(i, count, path):
                bar.setLabelText(Path(path).name)
                bar.setValue(i - 1)
                W.QApplication.processEvents()
                return not bar.wasCanceled()

            try:
                result = generate(**options, progress=tick)
            finally:
                bar.close()
            W.QMessageBox.information(window, "Drawing Package",
                                      result["summary"] + "\nSee manifest.json in " +
                                      result["folder"])
            return
        except Exception as exc:
            W.QMessageBox.warning(window, "Drawing Package", str(exc))
