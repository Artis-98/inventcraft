"""Recognize Threads: the threads modelled in an imported body, listed, and
turned into Thread features at a click (idea 265)."""
from __future__ import annotations

from PySide6 import QtCore, QtWidgets

from . import icons


class RecognizeThreads(QtWidgets.QDialog):
    """Every modelled thread found, ticked; under them the plain holes the
    size of a tap's drill, not ticked, since those are a guess."""

    def __init__(self, host) -> None:
        super().__init__(host)
        from ..core import threadfind
        self.host, self.document = host, host.document
        self.setObjectName("recognize_threads")
        self.setWindowTitle("Recognize Threads")
        self.setWindowIcon(icons.icon("thread", 24))
        self.resize(560, 420)
        layout = QtWidgets.QVBoxLayout(self)
        self.head = QtWidgets.QLabel()
        self.head.setWordWrap(True)
        layout.addWidget(self.head)
        self.list = QtWidgets.QTreeWidget()
        self.list.setHeaderLabels(["Thread", "Where", "Length", "Hand"])
        layout.addWidget(self.list, 1)
        buttons = QtWidgets.QDialogButtonBox(
            QtWidgets.QDialogButtonBox.Ok | QtWidgets.QDialogButtonBox.Cancel)
        self.ok = buttons.button(QtWidgets.QDialogButtonBox.Ok)
        buttons.accepted.connect(self.apply)
        buttons.rejected.connect(self.close)
        layout.addWidget(buttons)

        QtWidgets.QApplication.setOverrideCursor(QtCore.Qt.WaitCursor)
        try:
            self.found = threadfind.in_document(self.document)
            self.holes = [h for b in self.document.bodies if b.valid
                          for h in threadfind.drilled(b.shape)
                          if not any(t.internal and abs(
                              2 * t.inner - h["diameter"]) < 1e-3
                              for _s, t in self.found)]
        finally:
            QtWidgets.QApplication.restoreOverrideCursor()
        self.rows = []
        blocked = QtWidgets.QTreeWidgetItem(self.list, ["Modelled threads"])
        for solid, t in self.found:
            body = next(b for b in self.document.bodies if b.name == solid)
            held = threadfind.crossed(body.shape, t)
            row = QtWidgets.QTreeWidgetItem(blocked, [
                t.designation, "in a hole" if t.internal else "on a shaft",
                self._length(t.length),
                "left" if t.left_hand else "right"])
            if held:
                row.setText(1, "something is cut through it: it stays "
                               "modelled")
                row.setDisabled(True)
            else:
                row.setCheckState(0, QtCore.Qt.Checked)
                self.rows.append((row, (solid, t), None))
        if self.holes:
            guess = QtWidgets.QTreeWidgetItem(
                self.list, ["Holes a tap's drill would leave"])
            for h in self.holes:
                row = QtWidgets.QTreeWidgetItem(guess, [
                    h["size"].designation,
                    "a plain %s hole" % self._length(h["diameter"]),
                    self._length(h["length"]), "right"])
                row.setCheckState(0, QtCore.Qt.Unchecked)
                self.rows.append((row, None, h))
            guess.setExpanded(True)
        if not self.found:
            blocked.setText(0, "No modelled threads")
        blocked.setExpanded(True)
        for col in range(4):
            self.list.resizeColumnToContents(col)
        self.head.setText(
            "Ticked threads become Thread features: the helix comes off, "
            "and the size, pitch and hand go to drawings and the parts "
            "list." if self.found or self.holes else
            "This body has no modelled threads, and no holes the size of a "
            "tap's drill.")
        self.list.itemChanged.connect(self._sync)
        self._sync()

    def _length(self, mm: float) -> str:
        from ..core import units
        unit = self.document.units
        return "%s %s" % (units.fmt(units.to_unit(mm, unit)), unit)

    def _ticked(self):
        return [r for r in self.rows
                if r[0].checkState(0) == QtCore.Qt.Checked]

    def _sync(self, *_args) -> None:
        self.ok.setEnabled(bool(self._ticked()))

    def apply(self):
        from ..core import threadfind
        rows = self._ticked()
        self.document.push_undo()
        QtWidgets.QApplication.setOverrideCursor(QtCore.Qt.WaitCursor)
        try:
            got = threadfind.turn_into_features(
                self.document, [r[1] for r in rows if r[1]],
                [r[2] for r in rows if r[2]])
        except Exception as exc:                        # noqa: BLE001
            self.document.undo_last_mark()
            self.head.setText("%s. The part is as it was." % exc)
            return None
        finally:
            QtWidgets.QApplication.restoreOverrideCursor()
        self.host.rebuild()
        self.host.status_message.setText(
            "%d thread(s) are features now" % got["threads"])
        self.accept()
        return got
