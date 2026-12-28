"""Unsaved work kept while the window is open, and offered again after a
crash. The keeping is core/recovery.py's; here is when, and the window
that asks."""

from __future__ import annotations

import json
import os
import time
from typing import List

from PySide6 import QtCore, QtWidgets

from ..core import fileformat, recovery
from ..core import prefs as core_prefs
from . import cadform


class RecoveryController(QtCore.QObject):
    """Keeps a copy of what is not saved, every minute or as set."""

    def __init__(self, window) -> None:
        super().__init__(window)
        self.window = window
        self.keeper = recovery.Keeper()
        self.timer = QtCore.QTimer(self)
        self.timer.timeout.connect(self.tick)
        self.apply_preferences()

    def apply_preferences(self) -> None:
        minutes = core_prefs.prefs().recovery_minutes
        if minutes > 0:
            self.timer.start(minutes * 60000)
        else:
            self.timer.stop()
            for key in self.keeper.keys:
                self.keeper.drop(key)

    # ----------------------------------------------------------- keeping

    def _unsaved(self):
        """(key, document, title) of all that has unsaved changes: the
        tabs, and the parts edited inside an assembly."""
        win = self.window
        seen = set()
        for entry in win.session.documents:
            seen.add(id(entry.document))
            sketching = win.editor.active and entry is win.session.active
            if getattr(entry.document, "modified", False) or sketching:
                yield "tab-%s" % entry.key, entry.document, entry.label
        for path, document in win._in_place_docs.items():
            if id(document) not in seen \
                    and getattr(document, "modified", False) \
                    and getattr(document, "path", ""):
                yield ("part-%08x" % (hash(path) & 0xffffffff), document,
                       os.path.basename(document.path))

    def tick(self) -> None:
        """Keep what changed since the last time, drop what is saved."""
        win = self.window
        if self.keeper is None or not self.timer.isActive():
            return
        if win._active_dialog is not None or \
                QtWidgets.QApplication.mouseButtons() != QtCore.Qt.NoButton:
            # half a feature, or half a drag: what is kept is the state
            # before it, and the next look is soon
            QtCore.QTimer.singleShot(5000, self._again)
            return
        started = time.perf_counter()
        wanted = set()
        for key, document, title in self._unsaved():
            wanted.add(key)
            try:
                state = document.snapshot()
                if win.editor.active and document is win.document:
                    # the part is rolled back while its sketch is edited
                    data = json.loads(state)
                    data["rollback"] = win._saved_rollback
                    state = json.dumps(data)
                blobs = getattr(document, "file_blobs", None) \
                    or getattr(document, "image_blobs", None)
                self.keeper.keep(key, state, title,
                                 getattr(document, "path", "") or "",
                                 document.doc_type,
                                 blobs() if blobs else None)
            except Exception:                           # noqa: BLE001
                # a full disk or a folder gone: never in the way of work
                continue
        for key in self.keeper.keys:
            if key not in wanted:
                self.keeper.drop(key)
        took = time.perf_counter() - started
        minutes = core_prefs.prefs().recovery_minutes
        # never more than a hundredth of the time
        self.timer.setInterval(int(max(minutes * 60000, took * 100000)))

    def _again(self) -> None:
        if self.window._active_dialog is None:
            self.tick()

    def settled(self) -> None:
        """Something was saved or closed: what was kept of it goes now."""
        kept = set(self.keeper.keys)
        for key in kept - {key for key, _d, _t in self._unsaved()}:
            self.keeper.drop(key)

    def finish(self) -> None:
        self.timer.stop()
        self.keeper.finish()

    # ------------------------------------------------------ bringing back

    # started again at once after a crash, the one before may not be quite
    # gone yet, and what it left looks as if it were still in use
    LOOK_AGAIN = 15000

    def on_start(self, again: bool = True) -> None:
        left = recovery.left_behind()
        if left:
            RecoveryDialog(self.window, self, left).exec()
        elif again and recovery.others_running():
            QtCore.QTimer.singleShot(
                self.LOOK_AGAIN, lambda: self.on_start(False))

    def bring_back(self, item: recovery.Left) -> bool:
        """The saved file opened with the unsaved state on top of it, as
        an edit: Undo goes back to the file."""
        win = self.window
        item.trying()
        state = item.state()
        before = win.session.active
        there = bool(item.path) and os.path.exists(item.path)
        if there:
            if not win.open_path(item.path):
                return False
        elif item.type == fileformat.ASSEMBLY:
            win.new_assembly(prompt=False)
        elif item.type == fileformat.DRAWING:
            win.new_drawing(prompt=False)
        elif item.type == fileformat.CAM:
            win.new_cam(prompt=False)
        else:
            win.new_document(prompt=False)
        entry = win.session.active
        if entry is None or (entry is before and not there):
            return False
        document = entry.document
        if document.doc_type != item.type:
            return False
        if item.path and not there:
            # the file is gone: its place still says where its parts are
            document.path = item.path
        images = getattr(document, "images", None)
        if isinstance(images, dict):
            images.update(item.picture_data())
        saved = document.snapshot()
        document._undo.append(state)
        win.undo()
        document._redo.clear()
        if there:
            document._undo.append(saved)
        document.modified = True
        win.update_title()
        win.refresh_tabs()
        item.forget()
        self.tick()
        return True


def _ago(at: float) -> str:
    minutes = max(0, int((time.time() - at) / 60))
    if minutes < 1:
        return "just now"
    if minutes < 60:
        return "%d min ago" % minutes
    if minutes < 48 * 60:
        return "%d h ago" % (minutes // 60)
    return time.strftime("%Y-%m-%d %H:%M", time.localtime(at))


class RecoveryDialog(QtWidgets.QDialog):
    """The unsaved work a crash left, each with a tick."""

    def __init__(self, window, controller: RecoveryController,
                 left: List[recovery.Left]) -> None:
        super().__init__(window)
        self.controller = controller
        self.setWindowTitle("Unsaved Work")
        self.setMinimumWidth(480)
        root = QtWidgets.QVBoxLayout(self)
        root.setContentsMargins(16, 14, 16, 14)
        root.setSpacing(10)
        root.addLayout(cadform.heading(
            "Unsaved work found", "undo",
            "InventCraft keeps a copy of unsaved work while you draw. "
            "Preferences sets how often."))
        words = QtWidgets.QLabel(
            "InventCraft did not close properly last time. This was not "
            "saved. Open brings it back as it was; your saved files are "
            "not changed until you save.")
        words.setWordWrap(True)
        root.addWidget(words)
        self.boxes = []
        for item in left:
            box = QtWidgets.QCheckBox(item.title)
            box.setToolTip(item.path or "Never saved to a file")
            box.setChecked(not item.tried and not item.saved_since)
            said = "kept %s"
            if item.tried:
                said = "kept %s, InventCraft closed again while opening it"
            elif item.saved_since:
                said = "kept %s, the file was saved after this"
            elif not item.path:
                said = "kept %s, never saved"
            said %= _ago(item.at)
            root.addLayout(cadform.row(box, None, cadform.dimmed(said)))
            box.toggled.connect(self._sync)
            self.boxes.append((box, item))
        buttons = QtWidgets.QHBoxLayout()
        self.discard = QtWidgets.QPushButton("Delete All")
        self.discard.setToolTip("Let go of this work for good")
        self.discard.clicked.connect(self._discard)
        later = QtWidgets.QPushButton("Not Now")
        later.setToolTip("Keep it, and ask again next time")
        later.clicked.connect(self.reject)
        self.open = QtWidgets.QPushButton("Open")
        self.open.setProperty("primary", True)
        self.open.setDefault(True)
        self.open.clicked.connect(self._open)
        buttons.addWidget(self.discard)
        buttons.addStretch(1)
        buttons.addWidget(later)
        buttons.addWidget(self.open)
        root.addLayout(buttons)
        self._sync()

    def _sync(self) -> None:
        self.open.setEnabled(any(b.isChecked() for b, _i in self.boxes))

    def _discard(self) -> None:
        if QtWidgets.QMessageBox.question(
                self, "Unsaved Work", "Delete this unsaved work? It cannot "
                "be brought back.", QtWidgets.QMessageBox.Yes
                | QtWidgets.QMessageBox.No) != QtWidgets.QMessageBox.Yes:
            return
        for _box, item in self.boxes:
            item.forget()
        self.accept()

    def _open(self) -> None:
        wanted = [item for box, item in self.boxes if box.isChecked()]
        self.accept()
        failed = []
        for item in wanted:
            try:
                if not self.controller.bring_back(item):
                    failed.append(item.title)
            except Exception as exc:                    # noqa: BLE001
                failed.append("%s: %s" % (item.title, exc))
        if failed:
            QtWidgets.QMessageBox.warning(
                self.parent(), "Unsaved Work",
                "This could not be brought back, and is kept:\n\n"
                + "\n".join(failed))
