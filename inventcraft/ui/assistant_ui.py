"""The Design Assistant window: what this file uses, what uses it, and
inside a part what reads each parameter and each feature."""
from __future__ import annotations

import os

from PySide6 import QtCore, QtWidgets

from ..core import designassist as da
from . import icons


class DesignAssistant(QtWidgets.QDialog):
    def __init__(self, host, path: str, document=None) -> None:
        super().__init__(host)
        self.host = host
        self.path = path
        self.document = document
        self.setWindowTitle("Design Assistant: %s" % (
            os.path.basename(path) if path else "unsaved"))
        self.setWindowIcon(icons.icon("projects", 24))
        self.resize(620, 520)
        layout = QtWidgets.QVBoxLayout(self)
        self.tabs = QtWidgets.QTabWidget()
        layout.addWidget(self.tabs, 1)

        self.uses_tree = QtWidgets.QTreeWidget()
        self.uses_tree.setHeaderHidden(True)
        self.uses_tree.itemDoubleClicked.connect(self._open)
        self.tabs.addTab(self.uses_tree, "Uses")

        page = QtWidgets.QWidget()
        column = QtWidgets.QVBoxLayout(page)
        row = QtWidgets.QHBoxLayout()
        self.folder = QtWidgets.QLineEdit(
            da.search_folders(path)[0] if path else "")
        self.folder.setToolTip("Where to look for files that use this one")
        browse = QtWidgets.QPushButton("Folder...")
        browse.clicked.connect(self._browse)
        look = QtWidgets.QPushButton("Search")
        look.clicked.connect(self.search)
        row.addWidget(self.folder, 1)
        row.addWidget(browse)
        row.addWidget(look)
        column.addLayout(row)
        self.used_tree = QtWidgets.QTreeWidget()
        self.used_tree.setHeaderHidden(True)
        self.used_tree.itemDoubleClicked.connect(self._open)
        column.addWidget(self.used_tree, 1)
        self.tabs.addTab(page, "Used By")

        if document is not None and hasattr(document, "model_parameters"):
            self.params_tree = QtWidgets.QTreeWidget()
            self.params_tree.setHeaderLabels(["Parameter", "Read by"])
            self.tabs.addTab(self.params_tree, "Parameters")
            self.features_tree = QtWidgets.QTreeWidget()
            self.features_tree.setHeaderLabels(["Feature", "Built on by"])
            self.tabs.addTab(self.features_tree, "Features")
            self._fill_inside()

        close = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.Close)
        close.rejected.connect(self.close)
        layout.addWidget(close)
        self.fill_uses()
        # a file not saved yet uses nothing and nothing uses it: open on
        # what it has inside it instead of an empty page
        if (not path or not os.path.exists(path)) and hasattr(
                self, "params_tree"):
            self.tabs.setCurrentWidget(self.params_tree)

    def _add(self, parent, text, path=""):
        item = QtWidgets.QTreeWidgetItem(parent, [text])
        item.setData(0, QtCore.Qt.UserRole, path)
        if path:
            item.setToolTip(0, path)
        return item

    def fill_uses(self) -> None:
        self.uses_tree.clear()
        if not self.path or not os.path.exists(self.path):
            self._add(self.uses_tree, "Save the file to see what it uses.")
            return
        tree = da.uses(self.path)

        def put(parent, node):
            item = self._add(parent, os.path.basename(node.path) + (
                "   (missing)" if node.missing else ""), node.path)
            for c in node.children:
                put(item, c)
            return item
        top = put(self.uses_tree, tree)
        top.setExpanded(True)
        if not tree.children:
            self._add(top, "It uses no other file.")

    def search(self):
        self.used_tree.clear()
        if not self.path:
            return None
        folder = self.folder.text().strip()
        QtWidgets.QApplication.setOverrideCursor(QtCore.Qt.WaitCursor)
        try:
            found = da.used_by(self.path, [folder] if folder else None)
        finally:
            QtWidgets.QApplication.restoreOverrideCursor()
        any_ = False
        for kind, title in (("assembly", "Assemblies"),
                            ("drawing", "Drawings"),
                            ("part", "Parts derived from it"),
                            ("other", "Other files")):
            if not found[kind]:
                continue
            any_ = True
            head = self._add(self.used_tree, "%s (%d)" % (title,
                                                          len(found[kind])))
            for p in found[kind]:
                self._add(head, os.path.relpath(p, folder) if folder
                          else p, p)
            head.setExpanded(True)
        if not any_:
            self._add(self.used_tree, "Nothing under %s uses it." % folder)
        return found

    def _fill_inside(self) -> None:
        for name, users in da.parameter_users(self.document).items():
            QtWidgets.QTreeWidgetItem(self.params_tree, [
                name, ", ".join(users) or "nothing"])
        for name, users in da.feature_users(self.document).items():
            QtWidgets.QTreeWidgetItem(self.features_tree, [
                name, ", ".join(users) or "nothing"])
        for t in (self.params_tree, self.features_tree):
            t.resizeColumnToContents(0)

    def _browse(self) -> None:
        folder = QtWidgets.QFileDialog.getExistingDirectory(
            self, "Search in", self.folder.text())
        if folder:
            self.folder.setText(folder)

    def _open(self, item, _col=0) -> None:
        path = item.data(0, QtCore.Qt.UserRole)
        if path and os.path.exists(path):
            self.host.open_path(path)
