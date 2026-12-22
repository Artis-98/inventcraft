"""Manage, Why: what each feature is there for, in one list.

The reason is kept with the feature (Feature.intent). An agent writes it as
it builds; a person writes it here or from the browser. It shows when the
feature is pointed at in the browser, and agents read it before they change
anything.
"""
from __future__ import annotations

from typing import Dict

from PySide6 import QtCore, QtWidgets

from . import i18n, icons


def set_reasons(host, document, reasons: Dict[int, str]) -> int:
    """These features' reasons, by id, as one step to undo; how many
    changed.  Nothing is built again: a reason is not geometry."""
    changed = [(f, str(reasons[f.id]).strip()) for f in document.features
               if f.id in reasons
               and str(reasons[f.id]).strip() != (f.intent or "")]
    if not changed:
        return 0
    document.push_undo()
    for feature, text in changed:
        feature.intent = text
    document.modified = True
    host.browser.set_document(document)
    host.update_title()
    return len(changed)


def ask(host, document, feature_id: int) -> bool:
    """From the browser: the one feature's reason."""
    feature = document.feature(feature_id)
    if feature is None:
        return False
    text, ok = QtWidgets.QInputDialog.getText(
        host, "Why", "What %s is there for" % feature.name,
        QtWidgets.QLineEdit.Normal, feature.intent or "")
    return bool(ok) and set_reasons(host, document, {feature_id: text}) > 0


class WhyDialog(QtWidgets.QDialog):
    def __init__(self, host, document) -> None:
        super().__init__(host)
        self.host = host
        self.document = document
        self.setWindowTitle("Why")
        self.setWindowIcon(icons.icon("why", 24))
        self.resize(640, 520)
        root = QtWidgets.QVBoxLayout(self)
        hint = QtWidgets.QLabel(
            "What each feature is there for, for whoever changes it next. "
            "Agents write it as they build and read it before they change "
            "anything.")
        hint.setWordWrap(True)
        hint.setProperty("hint", True)
        root.addWidget(hint)
        self.missing = QtWidgets.QCheckBox("Only those with no reason yet")
        self.missing.toggled.connect(self._filter)
        root.addWidget(self.missing)

        self.table = QtWidgets.QTableWidget(len(document.features), 2)
        self.table.setHorizontalHeaderLabels(["Feature", "Why"])
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setSectionResizeMode(
            0, QtWidgets.QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(
            1, QtWidgets.QHeaderView.Stretch)
        for row, feature in enumerate(document.features):
            name = QtWidgets.QTableWidgetItem(
                icons.icon(feature.icon, 16), feature.name)
            name.setFlags(QtCore.Qt.ItemIsEnabled
                          | QtCore.Qt.ItemIsSelectable)
            name.setData(QtCore.Qt.UserRole, feature.id)
            self.table.setItem(row, 0, name)
            self.table.setItem(row, 1, QtWidgets.QTableWidgetItem(
                feature.intent or ""))
        root.addWidget(self.table, 1)

        box = QtWidgets.QDialogButtonBox(
            QtWidgets.QDialogButtonBox.Ok | QtWidgets.QDialogButtonBox.Cancel)
        copy = box.addButton(i18n.tr("Copy as Text"),
                             QtWidgets.QDialogButtonBox.ActionRole)
        copy.clicked.connect(lambda: QtWidgets.QApplication.clipboard(
        ).setText(self.as_text()))
        box.accepted.connect(self.accept)
        box.rejected.connect(self.reject)
        root.addWidget(box)

    def reasons(self) -> Dict[int, str]:
        return {int(self.table.item(r, 0).data(QtCore.Qt.UserRole)):
                self.table.item(r, 1).text()
                for r in range(self.table.rowCount())}

    def as_text(self) -> str:
        """The log on its own, in the order it was built."""
        return "\n".join(
            "%s: %s" % (self.table.item(r, 0).text(),
                        self.table.item(r, 1).text().strip())
            for r in range(self.table.rowCount())
            if self.table.item(r, 1).text().strip())

    def _filter(self, on: bool) -> None:
        for r in range(self.table.rowCount()):
            self.table.setRowHidden(
                r, on and bool(self.table.item(r, 1).text().strip()))

    def accept(self) -> None:
        # a reason still being typed counts
        self.table.setFocus()
        set_reasons(self.host, self.document, self.reasons())
        super().accept()


def show(host, document) -> None:
    if not document.features:
        QtWidgets.QMessageBox.information(
            host, "Why", "There are no features yet to give a reason for.")
        return
    WhyDialog(host, document).exec()
