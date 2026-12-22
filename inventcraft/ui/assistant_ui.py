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


class Relationships(QtWidgets.QDialog):
    """Inventor's Relationships: a feature's parents and children, and,
    under them, what a change would do, tried on a copy before it is made.
    Works for a parameter too."""

    HOW = {"sketch": "its sketch", "uses": "uses it",
           "picks": "a face or edge of it", "placed on": "lies on it",
           "reads it": "reads it"}

    def __init__(self, host, document, of=None) -> None:
        super().__init__(host)
        self.host, self.document = host, document
        self.setObjectName("relationships")
        self.setWindowTitle("Relationships")
        self.setWindowIcon(icons.icon("projects", 24))
        self.resize(560, 520)
        layout = QtWidgets.QVBoxLayout(self)
        row = QtWidgets.QHBoxLayout()
        row.addWidget(QtWidgets.QLabel("Of"))
        self.of = QtWidgets.QComboBox()
        self.of.setMaxVisibleItems(24)
        row.addWidget(self.of, 1)
        layout.addLayout(row)
        self.trees = {}
        lists = QtWidgets.QHBoxLayout()
        for key, title in (("parents", "Parents"), ("children", "Children")):
            tree = QtWidgets.QTreeWidget()
            tree.setHeaderLabels([title, "Why"])
            tree.setRootIsDecorated(False)
            tree.setToolTip("Click to light it in the tree, double-click to "
                            "go on from it")
            tree.itemClicked.connect(self._light)
            tree.itemDoubleClicked.connect(self._go)
            lists.addWidget(tree, 1)
            self.trees[key] = tree
        layout.addLayout(lists, 1)

        box = QtWidgets.QGroupBox("What if")
        grid = QtWidgets.QGridLayout(box)
        self.change = QtWidgets.QComboBox()
        self.change.currentIndexChanged.connect(self._sync)
        grid.addWidget(self.change, 0, 0)
        self.value = QtWidgets.QLineEdit()
        self.value.setPlaceholderText("new value or expression")
        self.value.returnPressed.connect(self.try_it)
        grid.addWidget(self.value, 0, 1)
        self.go = QtWidgets.QPushButton("Check")
        self.go.setAutoDefault(False)
        self.go.setToolTip("Tried on a copy: the part stays as it is")
        self.go.clicked.connect(self.try_it)
        grid.addWidget(self.go, 0, 2)
        self.answer = QtWidgets.QPlainTextEdit()
        self.answer.setObjectName("relationships_answer")
        self.answer.setReadOnly(True)
        self.answer.setMaximumHeight(130)
        grid.addWidget(self.answer, 1, 0, 1, 3)
        layout.addWidget(box)
        close = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.Close)
        close.rejected.connect(self.close)
        layout.addWidget(close)

        for f in document.features:
            self.of.addItem(icons.icon(f.icon, 16), f.name, ("feature", f.id))
        for name in document.params.names():
            self.of.addItem(icons.icon("params", 16), name,
                            ("parameter", name))
        self.of.currentIndexChanged.connect(self.fill)
        self.show_of(of)

    def show_of(self, of) -> None:
        """A feature's id, or a parameter's name."""
        want = ("feature", of) if isinstance(of, int) else ("parameter", of)
        at = next((i for i in range(self.of.count())
                   if tuple(self.of.itemData(i)) == want), 0)
        if at == self.of.currentIndex():
            self.fill()
        else:
            self.of.setCurrentIndex(at)

    def fill(self, *_args) -> None:
        from ..core import impact
        self.answer.clear()
        for tree in self.trees.values():
            tree.clear()
        held = self.of.currentData()
        if held is None:
            return
        kind, key = held
        try:
            got = impact.relations(self.document, key)
        except KeyError:
            return
        rows = {"parents": got.get("parents") or [
                    {"name": n, "how": "worked out from it"}
                    for n in got.get("from", [])],
                "children": [{"name": n, "how": "worked out from it"}
                             for n in got.get("parameters", [])
                             if kind == "parameter"
                             and n in self.document.params]
                + got["children"]}
        for where, tree in self.trees.items():
            for r in rows[where]:
                why = self.HOW.get(r["how"], r["how"])
                if r.get("through"):
                    why += ", through another"
                f = next((f for f in self.document.features
                          if f.name == r["name"]), None)
                item = QtWidgets.QTreeWidgetItem(tree, [r["name"], why])
                item.setIcon(0, icons.icon(f.icon if f is not None
                                           else "params", 16))
                item.setData(0, QtCore.Qt.UserRole,
                             f.id if f is not None else r["name"])
            if not rows[where]:
                QtWidgets.QTreeWidgetItem(tree, ["None", ""])
            tree.resizeColumnToContents(0)
        self.change.clear()
        if kind == "feature":
            self.change.addItem("it were deleted", "remove")
            self.change.addItem("it were suppressed", "suppress")
        else:
            self.change.addItem("it were", "to")
        self._sync()

    def _sync(self, *_args) -> None:
        to = self.change.currentData() == "to"
        self.value.setVisible(to)
        if to:
            self.value.setText(self.document.params[
                self.of.currentData()[1]].expression)

    def _light(self, item, _col=0) -> None:
        fid = item.data(0, QtCore.Qt.UserRole)
        browser = getattr(self.host, "browser", None)
        if isinstance(fid, int) and browser is not None:
            browser.select_features([fid])

    def _go(self, item, _col=0) -> None:
        of = item.data(0, QtCore.Qt.UserRole)
        if of is not None:
            self.show_of(of)

    def try_it(self):
        from ..core import impact, modelparams
        kind, key = self.of.currentData()
        how = self.change.currentData()
        if kind == "parameter":
            text = self.value.text().strip()

            def change(copy):
                modelparams.set_expression(copy, key, text)
        elif how == "remove":
            def change(copy):
                copy.remove_feature(key)
        else:
            def change(copy):
                copy.feature(key).suppressed = True
        QtWidgets.QApplication.setOverrideCursor(QtCore.Qt.WaitCursor)
        try:
            got = impact.effect(self.document, change,
                                key if how == "remove" else None)
        except Exception as exc:                        # noqa: BLE001
            self.answer.setPlainText(str(exc))
            return None
        finally:
            QtWidgets.QApplication.restoreOverrideCursor()
        lines = []
        if got["breaks"]:
            lines.append("These would fail:")
            lines += ["  %s" % b["error"] for b in got["breaks"]]
        else:
            lines.append("Nothing breaks.")
        lines += got.get("requirements_failing", [])
        lines += got.get("watch", [])
        from ..core import units
        unit = self.document.units
        lines.append("Volume %s to %s" % tuple(
            units.volume_text(v, unit, 7) for v in got["volume_mm3"]))
        if got["size_mm"][0] and got["size_mm"][1]:
            lines.append("Size %s to %s" % tuple(
                " x ".join(units.fmt(units.to_unit(v, unit)) for v in s)
                for s in got["size_mm"]))
        self.answer.setPlainText("\n".join(lines))
        return got
