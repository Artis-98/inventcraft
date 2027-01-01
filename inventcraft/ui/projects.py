"""Choosing which project the work goes into.

The core knows what a project is; this is the window that lists them, makes
one, and says which is in use.
"""

from __future__ import annotations

import os
from typing import Any, Optional

from PySide6 import QtCore, QtGui, QtWidgets

from .. import APP_NAME
from ..core import project as core
from . import icons
from .theme import C


class SettingsStore:
    """The project list, kept where the rest of this app's settings are."""

    def __init__(self) -> None:
        # the organisation can be overridden so a test run does not disturb
        # the projects somebody is actually working in
        self._settings = QtCore.QSettings(
            QtCore.QSettings.defaultFormat(), QtCore.QSettings.UserScope,
            os.environ.get("INVENTCRAFT_SETTINGS_ORG", "IITEG"), APP_NAME)

    def get(self, key: str, default: Any = None) -> Any:
        return self._settings.value(key, default)

    def set(self, key: str, value: Any) -> None:
        self._settings.setValue(key, value)


def manager() -> core.ProjectManager:
    """A manager pointed at this machine's real Documents folder."""
    # INVENTCRAFT_DOCUMENTS stands in for Documents, so a test run keeps its
    # projects, and the recent files in them, out of the real one
    documents = os.environ.get("INVENTCRAFT_DOCUMENTS") or         QtCore.QStandardPaths.writableLocation(
            QtCore.QStandardPaths.DocumentsLocation)
    return core.ProjectManager(SettingsStore(), home=documents or None)


def trouble_text(why: str, folder: str) -> str:
    """Why files cannot be written in a folder, in words, and what helps."""
    if why == core.MISSING:
        return ("%s is not there and cannot be made. If Documents was moved "
                "to OneDrive or another drive, check that it is connected."
                % folder)
    if why == core.PROTECTED:
        return ("Windows does not let InventCraft write in %s. This is "
                "usually Controlled folder access, its protection against "
                "ransomware. To allow InventCraft: Windows Security, Virus "
                "and threat protection, Manage ransomware protection, Allow "
                "an app through Controlled folder access, then add "
                "InventCraft.exe." % folder)
    if why == core.DAMAGED:
        return ("The project file in %s cannot be read. It was left as it is."
                % folder)
    return ("InventCraft cannot write in %s. The folder is read only, "
            "belongs to somebody else, or its disk is full." % folder)


class ElsewhereNote(QtWidgets.QFrame):
    """On the home page: documents go somewhere else than expected, why,
    and the ways to change that.  Hidden when all is well."""

    changed = QtCore.Signal()

    def __init__(self, projects: core.ProjectManager, parent=None) -> None:
        super().__init__(parent)
        self.projects = projects
        self._read = None
        self.setObjectName("elsewhere_note")
        self.setStyleSheet(
            "#elsewhere_note { border: 1px solid %s; border-radius: 6px; }"
            % C.accent)
        box = QtWidgets.QVBoxLayout(self)
        box.setContentsMargins(14, 10, 14, 10)
        box.setSpacing(8)
        self.text = QtWidgets.QLabel()
        self.text.setWordWrap(True)
        self.text.setTextInteractionFlags(QtCore.Qt.TextSelectableByMouse)
        box.addWidget(self.text)
        row = QtWidgets.QHBoxLayout()
        self.choose_button = QtWidgets.QPushButton("Choose Folder...")
        self.choose_button.clicked.connect(self.choose)
        row.addWidget(self.choose_button)
        self.again_button = QtWidgets.QPushButton("Try Again")
        self.again_button.clicked.connect(self.again)
        row.addWidget(self.again_button)
        self.keep_button = QtWidgets.QPushButton("Keep This Folder")
        self.keep_button.clicked.connect(self.keep)
        row.addWidget(self.keep_button)
        row.addStretch(1)
        box.addLayout(row)
        self.hide()

    def refresh(self) -> None:
        said = self.projects.elsewhere()
        if said is None or said == self._read:
            self.hide()
            return
        if not said["used"]:
            head = ("No folder was found to keep documents in. Choose one "
                    "before you save.")
        elif said["used"] == said["wanted"]:
            head = ("This project can be opened, but nothing can be saved "
                    "in its folder.")
        else:
            head = "New documents go in %s." % said["used"]
        self.text.setText("%s\n%s" % (
            head, trouble_text(said["why"], said["wanted"])))
        self.keep_button.setVisible(bool(said["used"]))
        self.show()

    def choose(self) -> None:
        folder = QtWidgets.QFileDialog.getExistingDirectory(
            self, "Folder for your documents", os.path.expanduser("~"))
        if folder:
            self._use(folder)

    def again(self) -> None:
        said = self.projects.elsewhere()
        if said is None:
            self.changed.emit()
            return
        why = core.write_trouble(said["wanted"])
        if why:
            QtWidgets.QMessageBox.warning(
                self, "Try Again", trouble_text(why, said["wanted"]))
        elif said["used"] == said["wanted"]:
            self.changed.emit()
        else:
            self._use(said["wanted"])

    def keep(self) -> None:
        self._read = self.projects.elsewhere()
        self.projects.accept_elsewhere()
        self.hide()

    def _use(self, folder: str) -> None:
        why = core.write_trouble(folder)
        try:
            if why:
                raise core.ProjectError(trouble_text(why, folder))
            self.projects.use_folder(folder)
        except core.ProjectError as exc:
            QtWidgets.QMessageBox.warning(self, "Choose Folder", str(exc))
            return
        self.changed.emit()


class ProjectsDialog(QtWidgets.QDialog):
    """Inventor's Projects window: the list, and which one is in use."""

    activated = QtCore.Signal(str)

    def __init__(self, projects: core.ProjectManager, parent=None) -> None:
        super().__init__(parent)
        self.projects = projects
        self.setWindowTitle("Projects")
        self.setWindowIcon(icons.icon("open", 24))
        self.setMinimumSize(560, 380)

        root = QtWidgets.QVBoxLayout(self)
        root.setContentsMargins(14, 12, 14, 12)
        root.setSpacing(9)

        note = QtWidgets.QLabel(
            "The active project decides where documents are saved and which "
            "recent files the home page shows. Its file sits in the folder "
            "it speaks for, so the whole folder can be moved or copied.")
        note.setWordWrap(True)
        note.setProperty("hint", True)
        root.addWidget(note)

        self.list = QtWidgets.QListWidget()
        self.list.setAlternatingRowColors(True)
        self.list.itemActivated.connect(lambda _i: self.make_active())
        self.list.currentItemChanged.connect(lambda *_: self._sync())
        root.addWidget(self.list, 1)

        row = QtWidgets.QHBoxLayout()
        self.new_button = QtWidgets.QPushButton("New Project...")
        self.new_button.clicked.connect(self.new_project)
        row.addWidget(self.new_button)

        self.browse_button = QtWidgets.QPushButton("Add Existing...")
        self.browse_button.clicked.connect(self.browse)
        row.addWidget(self.browse_button)

        # GitHub #36: what a project holds can be changed after it is made
        self.edit_button = QtWidgets.QPushButton("Edit...")
        self.edit_button.setToolTip("Rename the project, or open its folder")
        self.edit_button.clicked.connect(self.edit)
        row.addWidget(self.edit_button)

        self.remove_button = QtWidgets.QPushButton("Remove")
        self.remove_button.setToolTip(
            "Take it off this list. The folder and its files are left alone.")
        self.remove_button.clicked.connect(self.remove)
        row.addWidget(self.remove_button)
        row.addStretch(1)
        root.addLayout(row)

        buttons = QtWidgets.QHBoxLayout()
        buttons.addStretch(1)
        self.active_button = QtWidgets.QPushButton("Make Active")
        self.active_button.setProperty("primary", True)
        self.active_button.clicked.connect(self.make_active)
        buttons.addWidget(self.active_button)
        close = QtWidgets.QPushButton("Close")
        close.clicked.connect(self.accept)
        buttons.addWidget(close)
        root.addLayout(buttons)

        self.refresh()

    # ---------------------------------------------------------------- state

    def refresh(self) -> None:
        active = os.path.normcase(self.projects.active_path())
        self.list.clear()
        for entry in self.projects.known():
            item = QtWidgets.QListWidgetItem()
            item.setData(QtCore.Qt.UserRole, entry.path)
            live = os.path.normcase(entry.path) == active
            item.setText("%s%s\n%s"
                         % (entry.name, "   (active)" if live else "",
                            entry.folder))
            item.setIcon(icons.icon("open", 28))
            if live:
                font = item.font()
                font.setBold(True)
                item.setFont(font)
                item.setForeground(QtGui.QBrush(QtGui.QColor(C.ok)))
            self.list.addItem(item)
            if live:
                # after adding, not before: an item the list does not own yet
                # cannot be made the current one
                self.list.setCurrentItem(item)
        self._sync()

    def _sync(self) -> None:
        path = self.selected()
        active = os.path.normcase(self.projects.active_path())
        chosen = bool(path)
        self.active_button.setEnabled(
            chosen and os.path.normcase(path or "") != active)
        self.edit_button.setEnabled(chosen)
        # the active project always stays on the list: removing it would
        # leave the application with nowhere to save
        self.remove_button.setEnabled(
            chosen and os.path.normcase(path or "") != active)

    def selected(self) -> Optional[str]:
        item = self.list.currentItem()
        return item.data(QtCore.Qt.UserRole) if item else None

    # --------------------------------------------------------------- actions

    def make_active(self) -> None:
        path = self.selected()
        if not path:
            return
        try:
            self.projects.activate(path)
        except core.ProjectError as exc:
            QtWidgets.QMessageBox.warning(self, "Projects", str(exc))
            self.refresh()
            return
        self.refresh()
        if self.projects.synced is not None:
            QtWidgets.QMessageBox.information(
                self, "Git", "\n".join(self.projects.synced.lines()))
        self.activated.emit(path)

    def new_project(self) -> None:
        folder = QtWidgets.QFileDialog.getExistingDirectory(
            self, "Folder for the new project",
            self.projects.active().folder or "")
        if not folder:
            return
        suggested = os.path.basename(os.path.normpath(folder)) or "Project"
        name, ok = QtWidgets.QInputDialog.getText(
            self, "New Project", "Project name:",
            QtWidgets.QLineEdit.Normal, suggested)
        if not ok:
            return
        try:
            created = self.projects.create(name, folder)
        except core.ProjectError as exc:
            QtWidgets.QMessageBox.warning(self, "New Project", str(exc))
            return
        self.refresh()
        self.activated.emit(created.path)

    def edit(self) -> None:
        path = self.selected()
        if not path:
            return
        try:
            project = core.Project.load(path)
        except core.ProjectError as exc:
            QtWidgets.QMessageBox.warning(self, "Edit Project", str(exc))
            return
        dialog = ProjectEditDialog(project, self)
        if dialog.exec() != QtWidgets.QDialog.Accepted:
            return
        try:
            self.projects.rename(path, dialog.name())
            self.projects.set_up(path, dialog.up())
            self.projects.set_units(path, dialog.units())
            if dialog.git_text.isChecked() != project.git:
                lines = self.projects.set_git(path,
                                              dialog.git_text.isChecked())
                QtWidgets.QMessageBox.information(self, "Git",
                                                  "\n".join(lines))
        except core.ProjectError as exc:
            QtWidgets.QMessageBox.warning(self, "Edit Project", str(exc))
            return
        self.refresh()
        if os.path.normcase(path) == os.path.normcase(
                self.projects.active_path()):
            self.activated.emit(path)

    def browse(self) -> None:
        path, _ = QtWidgets.QFileDialog.getOpenFileName(
            self, "Add an existing project", "",
            "InventCraft project (*%s)" % core.EXTENSION)
        if not path:
            return
        try:
            self.projects.activate(path)
        except core.ProjectError as exc:
            QtWidgets.QMessageBox.warning(self, "Projects", str(exc))
            return
        self.refresh()
        self.activated.emit(path)

    def remove(self) -> None:
        path = self.selected()
        if not path:
            return
        answer = QtWidgets.QMessageBox.question(
            self, "Remove project",
            "Take %s off the list?\n\nThe folder and everything in it is "
            "left exactly as it is." % os.path.basename(path),
            QtWidgets.QMessageBox.Yes | QtWidgets.QMessageBox.Cancel)
        if answer != QtWidgets.QMessageBox.Yes:
            return
        self.projects.forget(path)
        self.refresh()


class ProjectEditDialog(QtWidgets.QDialog):
    """A project's own settings: its name, and where its folder is."""

    def __init__(self, project: core.Project, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Edit Project")
        self.setMinimumWidth(460)
        form = QtWidgets.QFormLayout(self)
        self.name_edit = QtWidgets.QLineEdit(project.name)
        form.addRow("Name", self.name_edit)

        where = QtWidgets.QHBoxLayout()
        folder = QtWidgets.QLabel(project.folder)
        folder.setTextInteractionFlags(QtCore.Qt.TextSelectableByMouse)
        folder.setWordWrap(True)
        where.addWidget(folder, 1)
        show = QtWidgets.QPushButton("Open Folder")
        from .desktop import open_path
        show.clicked.connect(lambda: open_path(project.folder))
        where.addWidget(show)
        form.addRow("Folder", where)

        self.up_combo = QtWidgets.QComboBox()
        self.up_combo.addItem("Z up, InventCraft's own", "Z")
        self.up_combo.addItem("Y up, as SolidWorks, Fusion and Inventor's templates", "Y")
        self.up_combo.setCurrentIndex(max(0, self.up_combo.findData(
            project.up)))
        self.up_combo.setToolTip(
            "Which way Top points for every new part and assembly made in "
            "this project. Files already made keep their own.")
        form.addRow("Up axis", self.up_combo)

        self.units_combo = QtWidgets.QComboBox()
        self.units_combo.addItem("As in Application Options", "")
        for unit in ("mm", "cm", "m", "in", "ft"):
            self.units_combo.addItem(unit, unit)
        self.units_combo.setCurrentIndex(max(0, self.units_combo.findData(
            project.units)))
        self.units_combo.setToolTip(
            "What new parts and assemblies in this project are drawn in, "
            "and which of its templates they start from. Its own templates "
            "go in the Templates folder beside the project file.")
        form.addRow("Units", self.units_combo)

        git = QtWidgets.QPushButton("Make Git Friendly")
        git.setToolTip(
            "So git diff shows what changed inside parts, assemblies and "
            "drawings, line by line, instead of \"binary files differ\"")

        def make_git_friendly():
            lines = core.make_git_friendly(project.folder)
            QtWidgets.QMessageBox.information(self, "Git", "\n".join(lines))
        git.clicked.connect(make_git_friendly)
        form.addRow("Version control", git)
        self.git_text = QtWidgets.QCheckBox(
            "Keep every file as a folder of text for git")
        self.git_text.setObjectName("git_text")
        self.git_text.setChecked(project.git)
        self.git_text.setToolTip(
            "Bracket.icpart gets a folder beside it, Bracket.icpart.src: a "
            "file for each feature, and a page with its picture, parameters "
            "and mass. That folder goes in git, so a change can be read and "
            "merged on GitHub, and the file is made from it after a pull.")
        form.addRow("", self.git_text)
        actions = QtWidgets.QPushButton("Add GitHub Check")
        actions.setToolTip(
            "Every push and pull request on GitHub then rebuilds and checks "
            "each part and assembly of this project, and says which no "
            "longer builds or meets its requirements")

        def add_check():
            from ..core import gitcheck
            try:
                path = gitcheck.write(project.folder)
                text = "Written: %s\nIt starts with the next push." % path
            except (OSError, ValueError) as exc:
                text = str(exc)
            QtWidgets.QMessageBox.information(self, "GitHub", text)
        actions.clicked.connect(add_check)
        form.addRow("", actions)

        note = QtWidgets.QLabel(
            "The folder is wherever the project file is. To move a project, "
            "move the whole folder, then add its project file again with Add "
            "Existing: the recent files and the parts that assemblies place "
            "are found in the new place.")
        note.setWordWrap(True)
        note.setProperty("hint", True)
        form.addRow(note)

        buttons = QtWidgets.QDialogButtonBox(
            QtWidgets.QDialogButtonBox.Ok | QtWidgets.QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)

    def name(self) -> str:
        return self.name_edit.text().strip()

    def up(self) -> str:
        return self.up_combo.currentData() or "Z"

    def units(self) -> str:
        return self.units_combo.currentData() or ""
