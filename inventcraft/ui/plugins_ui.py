"""Plugins in the window: the Plugins tab (a button per builder), a
builder's dialog made from its fields, and Manage Plugins (what is
installed, trusting one of your own, the folder they go in)."""
from __future__ import annotations

import os
from typing import Any, Dict, List

from PySide6 import QtCore, QtGui, QtWidgets

from ..plugin_api import BOOL, CHOICE, INTEGER, NUMBER


def fill_tab(host, tab) -> None:
    """A panel per loaded plugin with its builders, and Manage."""
    from ..core import plugins
    reg = plugins.registry()
    for plugin in reg.plugins.values():
        if not plugin.loaded or not plugin.builders:
            continue
        panel = tab.add_panel(plugin.name)
        for bid in plugin.builders:
            b = reg.builders[bid]
            title = b.title if len(b.title) < 12 else b.title.replace(
                " ", "\n", 1)
            panel.add_big(b.icon, title, b.description).clicked.connect(
                lambda _c=False, k=bid: open_builder(host, k))
    panel = tab.add_panel("Plugins")
    panel.add_big("library", "Manage\nPlugins",
                  "What is installed, trusting one of your own, and the "
                  "folder plugins go in").clicked.connect(
        lambda: manage(host))


def run_builder(host, builder_id: str, values: Dict[str, Any]):
    """The builder's steps built into the open part when it is empty,
    else into a new part, as one undoable change."""
    from ..bridge import ops
    from ..bridge.workspace import Workspace
    from ..core import plugins
    builder = plugins.registry().builder(builder_id)
    steps = builder.steps(values)
    doc = getattr(host, "document", None)
    if not getattr(host, "in_part", False) or doc is None \
            or getattr(doc, "features", None):
        host.new_document(prompt=False)
        doc = host.document
    ws = Workspace()
    entry = ws.add(doc, "part")
    result = ops.call(ws, "build", {"doc": entry.handle, "ops": steps})
    host.rebuild()
    try:
        host.viewport.fit_all()
    except Exception:                                   # noqa: BLE001
        pass
    host.status_message.setText("%s made: %s" % (
        builder.title, result.get("summary", "").split(" | ")[0]))
    return result


class BuilderDialog(QtWidgets.QDialog):
    """A builder's questions, OK builds."""

    def __init__(self, host, builder) -> None:
        super().__init__(host)
        self.host, self.builder = host, builder
        self.setWindowTitle(builder.title)
        layout = QtWidgets.QVBoxLayout(self)
        if builder.description:
            note = QtWidgets.QLabel(builder.description)
            note.setWordWrap(True)
            note.setProperty("hint", True)
            layout.addWidget(note)
        form = QtWidgets.QFormLayout()
        layout.addLayout(form)
        self.widgets: Dict[str, QtWidgets.QWidget] = {}
        for f in builder.fields:
            if f.kind == BOOL:
                w = QtWidgets.QCheckBox()
                w.setChecked(bool(f.default))
            elif f.kind == CHOICE:
                w = QtWidgets.QComboBox()
                for c in f.choices:
                    value, label = (c if isinstance(c, (list, tuple))
                                    else (c, str(c)))
                    w.addItem(str(label), value)
                w.setCurrentIndex(max(0, w.findData(f.default)))
            elif f.kind == INTEGER:
                w = QtWidgets.QSpinBox()
                w.setRange(int(f.low if f.low is not None else -10 ** 6),
                           int(f.high if f.high is not None else 10 ** 6))
                w.setValue(int(f.default))
            elif f.kind == NUMBER:
                w = QtWidgets.QDoubleSpinBox()
                w.setDecimals(2)
                w.setRange(float(f.low if f.low is not None else -1e7),
                           float(f.high if f.high is not None else 1e7))
                w.setValue(float(f.default))
                if f.unit:
                    w.setSuffix(" " + f.unit)
            else:
                w = QtWidgets.QLineEdit(str(f.default))
            if f.tip:
                w.setToolTip(f.tip)
            form.addRow(f.label, w)
            self.widgets[f.key] = w
        self.message = QtWidgets.QLabel("")
        self.message.setWordWrap(True)
        layout.addWidget(self.message)
        buttons = QtWidgets.QDialogButtonBox(
            QtWidgets.QDialogButtonBox.Ok | QtWidgets.QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.build)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.result_value = None

    def values(self) -> Dict[str, Any]:
        out: Dict[str, Any] = {}
        for f in self.builder.fields:
            w = self.widgets[f.key]
            if isinstance(w, QtWidgets.QCheckBox):
                out[f.key] = w.isChecked()
            elif isinstance(w, QtWidgets.QComboBox):
                out[f.key] = w.currentData()
            elif isinstance(w, (QtWidgets.QSpinBox,
                                QtWidgets.QDoubleSpinBox)):
                out[f.key] = w.value()
            else:
                out[f.key] = w.text()
        return out

    def build(self) -> None:
        try:
            self.result_value = run_builder(self.host, self.builder.id,
                                            self.values())
        except Exception as exc:                        # noqa: BLE001
            self.message.setText(str(exc))
            return
        self.accept()


def open_builder(host, builder_id: str) -> BuilderDialog:
    from ..core import plugins
    dlg = BuilderDialog(host, plugins.registry().builder(builder_id))
    host._plugin_dialog = dlg
    dlg.show()
    return dlg


class ManageDialog(QtWidgets.QDialog):
    """Every plugin found: shipped or yours, loaded or why not."""

    def __init__(self, host) -> None:
        super().__init__(host)
        self.host = host
        self.setWindowTitle("Manage Plugins")
        self.resize(620, 380)
        layout = QtWidgets.QVBoxLayout(self)
        note = QtWidgets.QLabel(
            "A plugin adds builders and features to InventCraft. Yours go "
            "in the plugins folder; they run Python on this computer, so "
            "each waits until you trust it. What a builder makes are "
            "ordinary features: the part opens anywhere, plugin or not.")
        note.setWordWrap(True)
        note.setProperty("hint", True)
        layout.addWidget(note)
        self.table = QtWidgets.QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["Plugin", "Version", "From",
                                              "State"])
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectRows)
        self.table.setEditTriggers(QtWidgets.QAbstractItemView.NoEditTriggers)
        layout.addWidget(self.table, 1)
        row = QtWidgets.QHBoxLayout()
        self.trust_button = QtWidgets.QPushButton("Trust and Load")
        self.trust_button.clicked.connect(self.trust)
        folder = QtWidgets.QPushButton("Open Plugins Folder")
        folder.clicked.connect(self.open_folder)
        close = QtWidgets.QPushButton("Close")
        close.clicked.connect(self.close)
        row.addWidget(self.trust_button)
        row.addWidget(folder)
        row.addStretch(1)
        row.addWidget(close)
        layout.addLayout(row)
        self.fill()

    def fill(self) -> None:
        from ..core import plugins
        reg = plugins.registry()
        self.ids: List[str] = list(reg.plugins)
        self.table.setRowCount(len(self.ids))
        for r, pid in enumerate(self.ids):
            p = reg.plugins[pid]
            state = ("loaded: %s" % ", ".join(
                reg.builders[b].title for b in p.builders)
                if p.loaded else p.error if p.error
                else "waiting for you to trust it")
            for c, text in enumerate((p.name, p.version,
                                      "InventCraft" if p.shipped else "yours",
                                      state)):
                item = QtWidgets.QTableWidgetItem(text)
                item.setToolTip(p.description or p.folder)
                self.table.setItem(r, c, item)
        self.table.resizeColumnsToContents()

    def trust(self) -> None:
        from ..core import plugins
        r = self.table.currentRow()
        if r < 0:
            return
        p = plugins.registry().plugins[self.ids[r]]
        if p.shipped or p.loaded:
            return
        answer = QtWidgets.QMessageBox.question(
            self, "Trust %s" % p.name,
            "%s runs Python from\n%s\non this computer, with your rights. "
            "Trust it only if you know where it came from." % (
                p.name, p.folder))
        if answer != QtWidgets.QMessageBox.Yes:
            return
        plugins.trust(p.id)
        self.fill()
        self.host.status_message.setText(
            "%s loaded; its buttons show on the Plugins tab after a "
            "restart." % p.name)

    def open_folder(self) -> str:
        from ..core import plugins
        folder = plugins.user_folder()
        os.makedirs(folder, exist_ok=True)
        QtGui.QDesktopServices.openUrl(QtCore.QUrl.fromLocalFile(folder))
        return folder


def manage(host) -> ManageDialog:
    dlg = ManageDialog(host)
    host._plugin_dialog = dlg
    dlg.show()
    return dlg
