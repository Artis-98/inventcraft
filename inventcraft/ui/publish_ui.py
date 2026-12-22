"""Collaborate, Share: the project on one page (core/projectpage.py), and
a model made ready for Printables or MakerWorld (core/publish.py)."""
from __future__ import annotations

import os
import tempfile
from typing import List, Optional, Tuple

from PySide6 import QtCore, QtGui, QtWidgets

from ..core import projectpage, publish
from . import desktop, i18n, icons

# the pictures a model page wants: the corner view first, it is the cover
VIEWS = (("1 Cover", "iso"), ("2 Front", "front"), ("3 Right", "right"),
         ("4 Top", "top"))


class Publisher:
    """The two buttons, and the pictures both of them need."""

    def __init__(self, host) -> None:
        self.host = host

    # -- pictures

    def picture(self, width: int = 1600, height: int = 1200
                ) -> Optional[bytes]:
        """The model as it is on screen, on white, as PNG bytes."""
        vp = self.host.viewport
        if not getattr(vp, "_ready", False):
            return None
        handle, path = tempfile.mkstemp(suffix=".png")
        os.close(handle)
        try:
            if not (vp.render_image(path, width, height, shadows=False,
                                    white=True, edges=True)
                    or vp.grab_image(path, clean=True)):
                return None
            with open(path, "rb") as f:
                return f.read() or None
        except Exception:
            return None
        finally:
            try:
                os.remove(path)
            except OSError:
                pass

    def pictures(self) -> List[Tuple[str, bytes]]:
        """One from each of the usual sides, the view put back after."""
        vp = self.host.viewport
        held = vp.camera_state()
        out = []
        try:
            for label, name in VIEWS:
                vp.set_view(name)
                data = self.picture()
                if data:
                    out.append((label, data))
        finally:
            vp.restore_camera(held)
        return out

    # -- the buttons

    def _project(self):
        try:
            return self.host.start_page.projects.active()
        except Exception:
            return None

    def _folder(self) -> str:
        """The project's folder, or where the document in front is saved."""
        path = getattr(self.host.active_document, "path", "") or ""
        project = self._project()
        folder = getattr(project, "folder", "") or ""
        if path and folder:
            inside = os.path.normcase(os.path.abspath(path)).startswith(
                os.path.normcase(os.path.abspath(folder)) + os.sep)
            if inside:
                return folder
        return os.path.dirname(os.path.abspath(path)) if path else folder

    def project_page(self) -> Optional[str]:
        folder = self._folder()
        if not folder or not os.path.isdir(folder):
            QtWidgets.QMessageBox.information(
                self.host, i18n.tr("Project Page"),
                i18n.tr("Save this first: a project page describes the "
                        "folder its files are in."))
            return None
        project = self._project()
        if project is not None and os.path.normcase(
                project.folder) != os.path.normcase(folder):
            project = None
        dialog = ProjectPageDialog(self.host, folder, project)
        if dialog.exec() != QtWidgets.QDialog.Accepted:
            return None
        if project is not None and project.about != dialog.words():
            project.about = dialog.words()
            try:
                project.save()
            except Exception:
                pass            # the page is still worth making
        hero = self.picture() if dialog.hero.isChecked() else None
        QtWidgets.QApplication.setOverrideCursor(QtCore.Qt.WaitCursor)
        try:
            path = projectpage.write(
                folder, dialog.title.text().strip(), dialog.words(), hero,
                parts=dialog.parts.isChecked(),
                comments=dialog.comments.isChecked(),
                files=dialog.files.isChecked())
        except (OSError, ValueError) as exc:
            QtWidgets.QApplication.restoreOverrideCursor()
            QtWidgets.QMessageBox.warning(
                self.host, i18n.tr("Project Page"), str(exc))
            return None
        QtWidgets.QApplication.restoreOverrideCursor()
        self.host.status_message.setText(
            i18n.tr("Project page written: {path}").format(path=path))
        desktop.open_path(path)
        return path

    def publish(self) -> Optional[publish.Result]:
        document = self.host.active_document
        folder = self._folder()
        if document is None or getattr(document, "shape", None) is None \
                and not getattr(document, "occurrences", None):
            QtWidgets.QMessageBox.information(
                self.host, i18n.tr("Publish"),
                i18n.tr("There is nothing to publish yet: open a part or an "
                        "assembly with something in it."))
            return None
        if not folder or not os.path.isdir(folder):
            QtWidgets.QMessageBox.information(
                self.host, i18n.tr("Publish"),
                i18n.tr("Save this first: what is made goes in a Publish "
                        "folder beside it."))
            return None
        dialog = PublishDialog(self.host, document)
        if dialog.exec() != QtWidgets.QDialog.Accepted:
            return None
        QtWidgets.QApplication.setOverrideCursor(QtCore.Qt.WaitCursor)
        try:
            done = publish.prepare(
                document, folder, dialog.title.text(), dialog.words(),
                publish.split_tags(dialog.tags.text()),
                dialog.licence.currentText(), dialog.format.currentData(),
                self.pictures())
        except (OSError, ValueError) as exc:
            QtWidgets.QApplication.restoreOverrideCursor()
            QtWidgets.QMessageBox.warning(self.host, i18n.tr("Publish"),
                                          str(exc))
            return None
        QtWidgets.QApplication.restoreOverrideCursor()
        QtWidgets.QApplication.clipboard().setText(done.text)
        site, address = publish.SITES[dialog.site.currentData()]
        desktop.open_folder(done.folder)
        QtGui.QDesktopServices.openUrl(QtCore.QUrl(address))
        said = i18n.tr("{n} files and {m} pictures are ready. The text is "
                       "copied: drop the files on {site} and paste it."
                       ).format(n=len(done.models), m=len(done.pictures),
                                site=site)
        if done.skipped:
            said += "\n\n" + i18n.tr("Left out:") + "\n" + "\n".join(
                done.skipped)
        QtWidgets.QMessageBox.information(self.host, i18n.tr("Publish"),
                                          said)
        return done


def _buttons(dialog, form, text: str) -> None:
    box = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.Cancel)
    go = box.addButton(i18n.tr(text), QtWidgets.QDialogButtonBox.AcceptRole)
    box.button(QtWidgets.QDialogButtonBox.Cancel).setAutoDefault(False)
    go.setDefault(True)
    box.accepted.connect(dialog.accept)
    box.rejected.connect(dialog.reject)
    form.addRow(box)


class ProjectPageDialog(QtWidgets.QDialog):
    def __init__(self, parent, folder: str, project=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Project Page")
        self.setWindowIcon(icons.icon("project_page", 24))
        self.setMinimumWidth(480)
        form = QtWidgets.QFormLayout(self)
        self.title = QtWidgets.QLineEdit(
            project.name if project is not None
            else os.path.basename(os.path.abspath(folder)))
        form.addRow("Title", self.title)
        self.about = QtWidgets.QPlainTextEdit(
            project.about if project is not None else "")
        self.about.setPlaceholderText(
            "What it is, who it is for, how far it has got")
        self.about.setFixedHeight(110)
        form.addRow("About", self.about)

        def tick(text: str) -> QtWidgets.QCheckBox:
            box = QtWidgets.QCheckBox(text)
            box.setChecked(True)
            form.addRow("", box)
            return box
        self.hero = tick("The view on screen as its picture")
        shown = getattr(parent, "viewport", None)
        possible = bool(getattr(shown, "_ready", False)) and not getattr(
            parent, "in_drawing", False)
        self.hero.setChecked(possible)
        self.hero.setEnabled(possible)
        self.parts = tick("Parts list")
        self.files = tick("Every file, with its picture")
        self.comments = tick("Open comments")
        hint = QtWidgets.QLabel(
            "One file, %s, in the project's folder. It opens in any browser "
            "and shows the files as they were last saved."
            % projectpage.PAGE_NAME)
        hint.setWordWrap(True)
        hint.setProperty("hint", True)
        form.addRow(hint)
        _buttons(self, form, "Make the Page")

    def words(self) -> str:
        return self.about.toPlainText().strip()


class PublishDialog(QtWidgets.QDialog):
    def __init__(self, parent, document) -> None:
        super().__init__(parent)
        self.setWindowTitle("Publish")
        self.setWindowIcon(icons.icon("publish", 24))
        self.setMinimumWidth(480)
        held = getattr(document, "properties", None) or {}
        form = QtWidgets.QFormLayout(self)
        self.site = QtWidgets.QComboBox()
        for key, (name, _address) in publish.SITES.items():
            self.site.addItem(name, key)
        form.addRow("Site", self.site)
        self.title = QtWidgets.QLineEdit(
            held.get("Title") or getattr(document, "title", ""))
        form.addRow("Name", self.title)
        self.about = QtWidgets.QPlainTextEdit(held.get("Description", ""))
        self.about.setPlaceholderText(
            "What it does and how to print it: material, supports, layers")
        self.about.setFixedHeight(110)
        form.addRow("Description", self.about)
        self.tags = QtWidgets.QLineEdit()
        self.tags.setPlaceholderText("bracket, camera, workshop")
        form.addRow("Tags", self.tags)
        self.licence = QtWidgets.QComboBox()
        self.licence.addItems(list(publish.LICENCES))
        form.addRow("Licence", self.licence)
        self.format = QtWidgets.QComboBox()
        self.format.addItem("3MF, with colours", "3mf")
        self.format.addItem("STL", "stl")
        form.addRow("Files", self.format)
        hint = QtWidgets.QLabel(
            "Makes a file for each part to print, four pictures and the "
            "text, in a Publish folder, then opens the site. You upload "
            "them there, signed in as yourself: nothing is sent from here.")
        hint.setWordWrap(True)
        hint.setProperty("hint", True)
        form.addRow(hint)
        _buttons(self, form, "Get It Ready")

    def words(self) -> str:
        return self.about.toPlainText().strip()
