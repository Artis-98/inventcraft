"""Rename or Move File: the name and folder of a part, an assembly or a
drawing changed from the tree, with every file that uses it kept working
(core/filemove.py).

The window says beforehand which files will be written.  What is open with
changes is saved first, and opened again after, where it was.
"""
from __future__ import annotations

import os
import time
from typing import List, Optional

from PySide6 import QtCore, QtWidgets

from ..core import drawing, filemove, fileformat
from ..core.assembly import open_any
from . import i18n, icons
from .session import same_file
from .theme import C


def _read(path: str):
    """A file read again for its tab.  ``open_any`` gives a drawing as
    what lists its files need, with none of its sheets."""
    if fileformat.type_for_path(path) == fileformat.DRAWING:
        return drawing.DrawingDocument.load(path)
    return open_any(path)


def _mentions(host, path: str) -> List[object]:
    """The open documents that are this file or use it, as they are now,
    saved or not, and the assemblies that hold one that does."""
    out = []
    for entry in host.session.documents:
        if same_file(entry.path, path) \
                or filemove.mentions(entry.document.snapshot(), entry.path,
                                     path) \
                or any(same_file(p, path) for p in entry.references):
            out.append(entry)
    return out


class Searching:
    """Goes through the folders with the window alive: after a moment it
    shows where it is, and can be called off."""

    AFTER = 0.4                         # seconds before it shows itself

    def __init__(self, host) -> None:
        self.host = host
        # made only when it is to be shown: Qt opens one that was not by
        # itself after 4 seconds, over the question asked by then
        self.box: Optional[QtWidgets.QProgressDialog] = None
        self.began = self.drawn = time.monotonic()

    def _made(self) -> QtWidgets.QProgressDialog:
        box = QtWidgets.QProgressDialog(self.host)
        box.setWindowTitle(i18n.tr("Rename or Move File"))
        box.setWindowModality(QtCore.Qt.ApplicationModal)
        box.setRange(0, 0)
        box.setAutoReset(False)
        box.setAutoClose(False)
        box.setMinimumWidth(460)
        return box

    def __call__(self, folder: str) -> None:
        now = time.monotonic()
        if now - self.began < self.AFTER or now - self.drawn < 0.05:
            return
        self.drawn = now
        if self.box is None:
            self.box = self._made()
        words = self.box.fontMetrics().elidedText(
            os.path.normpath(folder), QtCore.Qt.ElideMiddle, 420)
        self.box.setLabelText("%s\n%s" % (
            i18n.tr("Looking for the files that use it..."), words))
        if not self.box.isVisible():
            self.box.show()
        QtWidgets.QApplication.processEvents()
        if self.box.wasCanceled():
            raise filemove.Stopped()

    def close(self) -> None:
        if self.box is not None:
            self.box.close()
            self.box.deleteLater()


class FileMoveDialog(QtWidgets.QDialog):
    def __init__(self, host, path: str) -> None:
        super().__init__(host)
        self.host, self.path = host, os.path.abspath(path)
        self.setWindowTitle(i18n.tr("Rename or Move File"))
        self.setMinimumWidth(520)
        layout = QtWidgets.QVBoxLayout(self)
        form = QtWidgets.QFormLayout()
        layout.addLayout(form)

        stem, ext = os.path.splitext(os.path.basename(self.path))
        line = QtWidgets.QHBoxLayout()
        self.name = QtWidgets.QLineEdit(stem)
        self.name.selectAll()
        self.name.textChanged.connect(self._check)
        line.addWidget(self.name, 1)
        line.addWidget(QtWidgets.QLabel(ext))
        form.addRow("Name", line)
        line = QtWidgets.QHBoxLayout()
        self.folder = QtWidgets.QLineEdit(
            os.path.normpath(os.path.dirname(self.path)))
        self.folder.textChanged.connect(self._check)
        line.addWidget(self.folder, 1)
        browse = QtWidgets.QToolButton()
        browse.setIcon(icons.icon("folder_open", 16))
        browse.setToolTip("Another folder")
        browse.clicked.connect(self._browse)
        line.addWidget(browse)
        form.addRow("Folder", line)

        # the drawing found by the same name goes on being found
        self.drawing = "" if fileformat.type_for_path(self.path) \
            == fileformat.DRAWING else drawing.paired(self.path)
        self.along = QtWidgets.QCheckBox(i18n.tr(
            "Rename its drawing too: %s" % os.path.basename(self.drawing)))
        self.along.setToolTip("Same name, same folder: Open Drawing goes on "
                              "finding it")
        self.along.setChecked(bool(self.drawing))
        self.along.setVisible(bool(self.drawing))
        self.along.toggled.connect(self._check)
        layout.addWidget(self.along)

        self.using = QtWidgets.QLabel()
        layout.addWidget(self.using)
        self.users = QtWidgets.QListWidget()
        self.users.setSelectionMode(QtWidgets.QAbstractItemView.NoSelection)
        self.users.setFixedHeight(120)
        layout.addWidget(self.users)
        self.first = QtWidgets.QLabel()
        self.first.setWordWrap(True)
        layout.addWidget(self.first)
        self.unknown = QtWidgets.QLabel()
        self.unknown.setWordWrap(True)
        self.unknown.setStyleSheet("color: %s;" % C.error)
        layout.addWidget(self.unknown)
        self.status = QtWidgets.QLabel()
        self.status.setWordWrap(True)
        layout.addWidget(self.status)

        self.buttons = QtWidgets.QDialogButtonBox(
            QtWidgets.QDialogButtonBox.Ok | QtWidgets.QDialogButtonBox.Cancel)
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        layout.addWidget(self.buttons)
        self._look()
        self._check()

    def _look(self) -> None:
        """Who uses it, said before anything is done."""
        self.entries = _mentions(self.host, self.path)
        # called off: there is no window to show then (ask)
        self.stopped = False
        self.sheet_users: List[str] = []
        self.unread: List[str] = []
        try:
            each = find_users(self.host, *[
                p for p in (self.path, self.drawing) if p],
                unread=self.unread)
        except filemove.Stopped:
            self.stopped = True
            each = [[]]
        found = each[0]
        if len(each) > 1:
            self.sheet_users = each[1]
        for entry in self.entries:
            if entry.path and not same_file(entry.path, self.path) \
                    and not any(same_file(entry.path, u) for u in found) \
                    and filemove.mentions(entry.document.snapshot(),
                                          entry.path, self.path):
                found.append(entry.path)
        near = os.path.dirname(self.path)
        for user in found:
            try:
                said = os.path.relpath(user, near)
            except ValueError:
                said = user
            item = QtWidgets.QListWidgetItem(said)
            item.setToolTip(user)
            self.users.addItem(item)
        self.found = found
        self.using.setText(i18n.tr(
            "%d file(s) use it and will be updated:" % len(found))
            if found else i18n.tr("No other file was found that uses it."))
        self.users.setVisible(bool(found))
        self.homeless = [e.label for e in self.entries if not e.path]
        unsaved = [e.label for e in self.entries if e.modified and e.path]
        unsaved += [os.path.basename(d.path) for d in unsaved_parts(self.host)
                    if os.path.basename(d.path) not in unsaved]
        self.first.setText(i18n.tr("Saved first, with its changes: %s"
                                   % ", ".join(unsaved)))
        self.first.setVisible(bool(unsaved))
        self.unknown.setText(i18n.tr(
            "Could not be read, so if they use it they will not be updated: "
            "%s" % ", ".join(map(os.path.basename, self.unread))))
        self.unknown.setToolTip("\n".join(self.unread))
        self.unknown.setVisible(bool(self.unread))

    def _browse(self) -> None:
        folder = QtWidgets.QFileDialog.getExistingDirectory(
            self, i18n.tr("Folder"), self.folder.text())
        if folder:
            self.folder.setText(os.path.normpath(folder))

    def with_drawing(self) -> str:
        """The drawing that goes along, or ""."""
        return self.drawing if self.along.isChecked() else ""

    def _check(self, *_args) -> None:
        said = filemove.problem(self.path, self.name.text(),
                                self.folder.text())
        if not said and self.with_drawing():
            to = drawing.beside(self.target())
            said = filemove.problem(self.drawing, os.path.basename(to),
                                    os.path.dirname(to))
        if self.homeless:
            said = "Save %s first: it uses this file and has no file of " \
                "its own yet." % ", ".join(self.homeless)
        untouched = said == filemove.ALREADY
        self.status.setText("" if untouched else i18n.tr(said))
        self.status.setStyleSheet("color: %s;" % C.error)
        self.buttons.button(QtWidgets.QDialogButtonBox.Ok).setEnabled(
            not said)

    def target(self) -> str:
        return filemove.target_for(self.path, self.name.text(),
                                   self.folder.text())


def unsaved_parts(host) -> List[object]:
    """Parts changed from inside an assembly, saved when it is."""
    host._look_at_held()
    return [d for d in host._in_place_docs.values()
            if getattr(d, "modified", False) and getattr(d, "path", "")
            and d is not host.assembly]


def find_users(host, *paths: str, unread: Optional[List[str]] = None
               ) -> List[List[str]]:
    """The files that use each of these: in every project, in the folders of
    what is open, all the way down, and among those opened lately.  Raises
    ``filemove.Stopped`` when it is called off.  ``unread`` takes the files
    that could not be looked into."""
    manager = host.start_page.projects
    projects = [manager.active()] + manager.known()
    is_open = [e.path for e in host.session.documents if e.path]
    # an assembly's folder is a job's; Documents or the desktop is not
    around = [f for f in map(os.path.dirname, is_open)
              if not filemove._everybodys(f)]
    tell = Searching(host)
    try:
        return filemove.users_of_each(
            paths, [p.folder for p in projects] + around,
            [r.get("path", "") for p in projects for r in p.recent]
            + is_open, tell, unread)
    finally:
        tell.close()


def ask(host, path: str) -> bool:
    """The window, and then what it says."""
    if not path or not os.path.isfile(path):
        _tell(host, "It has no file yet: save it first.")
        return False
    if host.in_place:
        _tell(host, "Finish editing in place first.")
        return False
    if not host._out_of_sketch():
        return False
    host.close_dialogs()
    dialog = FileMoveDialog(host, path)
    host.file_move_dialog = dialog
    if dialog.stopped:
        _tell(host, CALLED_OFF)
        return False
    if dialog.exec() != QtWidgets.QDialog.Accepted:
        return False
    return move_with(host, path, dialog.target(), dialog.with_drawing(),
                     dialog.found, dialog.sheet_users)


def _tell(host, words: str) -> None:
    host.status_message.setStyleSheet("")
    host.status_message.setText(words)


def move_with(host, path: str, new: str, sheet: str = "",
              users: Optional[List[str]] = None,
              sheet_users: Optional[List[str]] = None) -> bool:
    """The file moved, and then its drawing by the same name."""
    if not move(host, path, new, users):
        return False
    if sheet_users is not None:
        sheet_users = [new if same_file(u, path) else u for u in sheet_users]
    if sheet and move(host, sheet, drawing.beside(new), sheet_users):
        _tell(host, i18n.tr("%s is now %s, and so is its drawing." % (
            os.path.basename(path), os.path.basename(new)
            if os.path.dirname(os.path.abspath(new))
            == os.path.dirname(os.path.abspath(path))
            else os.path.normpath(new))))
    return True


CALLED_OFF = "Search cancelled: nothing was renamed."


def move(host, path: str, new: str,
         users: Optional[List[str]] = None) -> bool:
    """The file moved, what uses it written, and the tabs of both as they
    were: the same order, the same one in front, seen from the same place.
    ``users`` are the files found to use it, looked for here if not given."""
    path = os.path.abspath(path)
    if users is None:
        try:
            users = find_users(host, path)[0]
        except filemove.Stopped:
            _tell(host, CALLED_OFF)
            return False
    entries = _mentions(host, path)
    if any(not e.path for e in entries):
        return False
    front = host.session.active
    # saved now, one of these may use it since the search
    users = users + [p for p in [e.path for e in entries]
                     + [d.path for d in unsaved_parts(host)]
                     if not same_file(p, path)
                     and not any(same_file(p, u) for u in users)]
    for entry in entries:
        if entry.modified and not host.save_document(entry=entry):
            return False
    host._save_components()
    if unsaved_parts(host):
        # one that could not be written, and that has been said: what is
        # held is read again from the files after this, and it would be gone
        return False
    if front is not None and host.session.active is not front:
        host.activate(front)
    try:
        done = filemove.move(path, new, users)
    except filemove.MoveError as exc:
        QtWidgets.QMessageBox.warning(host, i18n.tr("Rename or Move File"),
                                      i18n.tr(str(exc)))
        return False
    # read again from the files: undoing past this would point back
    held = {id(e.document) for e in host.session.documents}
    for key, document in list(host._in_place_docs.items()):
        if id(document) not in held or document in [
                e.document for e in entries]:
            del host._in_place_docs[key]
    host._stash_camera()
    order = [e.key for e in host.session.documents]
    for entry in sorted(entries, key=lambda e: not e.is_part):
        old = entry.path
        fresh = _read(done.new if same_file(old, path) else old)
        entry.document.modified = False
        camera = entry.camera
        was_front = entry is front
        host.close_entry(entry)
        made = host._adopt(fresh, entry.doc_type)
        made.camera = camera
        order[order.index(entry.key)] = made.key
        if was_front:
            front = made
    host.session.documents.sort(key=lambda e: order.index(e.key))
    if front is not None:
        host.session.active = None
        host.activate(front)
    host.refresh_tabs()
    for project in [host.start_page.projects.active()]:
        project.relink(path, done.new)
    host.start_page.refresh()
    _tell(host, i18n.tr("%s is now %s. Files updated: %d." % (
        os.path.basename(path), os.path.basename(done.new)
        if os.path.dirname(done.new) == os.path.dirname(path)
        else os.path.normpath(done.new), len(done.users))))
    return True
