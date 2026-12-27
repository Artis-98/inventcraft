"""Exploded views in an assembly: showing them, and pulling parts out.

The assembly's Explode panel picks which exploded view is shown (or
Assembled) and which step of it.  With one shown, Tweak drags components
out of the assembly, each drag a move squared to the nearest axis when it
is close to one; Add Move types one exactly, a slide or a turn; Moves lists
them all to change or take away.  None of it moves anything for real: see
core/explode.py.
"""

from __future__ import annotations

import math
from typing import List, Optional

import numpy as np
from PySide6 import QtCore, QtWidgets

from ..core import explode
from . import icons

TRAIL_COLOUR = "#7a8494"
TWEAK = "explode"


class ExplodeState:
    """What the assembly window is showing of its exploded views."""

    def __init__(self) -> None:
        self.name = ""           # "" is assembled
        self.step = 0            # 0 is all of it pulled apart
        self.delta = np.zeros(3)

    def view(self, document) -> Optional[explode.ExplodedView]:
        if not self.name or document is None:
            return None
        found = explode.find(document, self.name)
        if found is None:
            self.name = ""
            self.step = 0
        return found


def shown_items(controller, items: List[dict]) -> List[dict]:
    """The components' pictures, moved and hidden as the exploded view
    being shown says."""
    state = controller.explode
    document = controller.document
    view = state.view(document)
    if view is None:
        return items
    step = state.step or None
    moved = view.transforms(step)
    keep = set(view.shown([i["id"] for i in items], step))
    out = []
    for item in items:
        if item["id"] not in keep:
            continue
        if item["id"] in moved:
            from OCP.TopLoc import TopLoc_Location
            item = dict(item)
            item["shape"] = item["shape"].Moved(TopLoc_Location(
                explode.trsf_of(moved[item["id"]])))
        out.append(item)
    return out


def places(controller):
    """Where the exploded view being shown puts each component it shows:
    {id: a location, or None where it stays}; None with no such view."""
    view = controller.explode.view(controller.document)
    if view is None:
        return None
    from OCP.TopLoc import TopLoc_Location
    step = controller.explode.step or None
    moved = view.transforms(step)
    ids = [o.id for o in controller.document.occurrences]
    return {oid: TopLoc_Location(explode.trsf_of(moved[oid]))
            if oid in moved else None for oid in view.shown(ids, step)}


def draw_trails(controller) -> None:
    state = controller.explode
    document = controller.document
    view = state.view(document)
    if view is None:
        return
    viewport = controller.viewport
    for _oid, _step, path in view.trails_of(explode.centres(document),
                                            state.step or None):
        for a, b in zip(path, path[1:]):
            viewport.draw_edge(a, b, TRAIL_COLOUR, 1.4, dashed=True)


def tweak_moved(controller, delta) -> None:
    """A drag with Tweak armed: only the picture moves until it ends."""
    state = controller.explode
    state.delta = state.delta + np.array(delta, float)
    oid = controller._dragging
    from OCP.gp import gp_Trsf, gp_Vec
    move = gp_Trsf()
    move.SetTranslation(gp_Vec(*[float(c) for c in state.delta]))
    for each in _dragged(controller, oid):
        controller.viewport.move_component(each, move)
    controller.viewport.redraw()


def _dragged(controller, oid: int) -> List[int]:
    """What a tweak takes: what is picked, when the grabbed one is among
    it, or just the one grabbed."""
    picked = list(controller.viewport.selected_components()
                  or controller.browser.selected_occurrence_ids())
    return picked if oid in picked else [oid]


def tweak_finished(controller) -> None:
    state = controller.explode
    document = controller.document
    view = state.view(document)
    oid = controller._dragging
    delta = state.delta
    state.delta = np.zeros(3)
    controller._drag_snapshot = None
    if view is None or document is None:
        return
    distance = float(np.linalg.norm(delta))
    if distance < 0.5:
        controller.show_components(keep_camera=True)
        return
    direction = explode._snap(delta / distance)
    distance = float(np.dot(delta, direction))
    step = state.step or (view.last_step() + 1)
    document.push_undo()
    view.add(explode.Move(step=step, occurrences=_dragged(controller, oid),
                          direction=list(direction),
                          distance=round(distance, 1)))
    document.modified = True
    controller.show_components(keep_camera=True)
    controller.host.status_message.setStyleSheet("")
    controller.host.status_message.setText(
        "Moved %.1f mm, in step %d of %s" % (distance, step, view.name))
    if hasattr(controller.host, "sync_explode_bar"):
        controller.host.sync_explode_bar()


# ------------------------------------------------------------------ dialogs

DIRECTIONS = (("+X", (1, 0, 0)), ("-X", (-1, 0, 0)), ("+Y", (0, 1, 0)),
              ("-Y", (0, -1, 0)), ("+Z", (0, 0, 1)), ("-Z", (0, 0, -1)))


class AddMoveDialog(QtWidgets.QDialog):
    """A move typed exactly: the picked components slid along an axis, or
    turned about one through their middle."""

    def __init__(self, parent, view: explode.ExplodedView, step: int,
                 count: int) -> None:
        super().__init__(parent)
        self.setWindowTitle("Add Move")
        self.setWindowIcon(icons.icon("free_move", 24))
        form = QtWidgets.QFormLayout(self)
        form.addRow(QtWidgets.QLabel(
            "%d component%s picked" % (count, "" if count == 1 else "s")))
        self.kind = QtWidgets.QComboBox()
        self.kind.addItem("Slide", explode.MOVE)
        self.kind.addItem("Turn", explode.TURN)
        self.direction = QtWidgets.QComboBox()
        for label, d in DIRECTIONS:
            self.direction.addItem(label, d)
        self.direction.setCurrentIndex(4)
        self.distance = QtWidgets.QDoubleSpinBox()
        self.distance.setRange(-100000, 100000)
        self.distance.setDecimals(1)
        self.distance.setValue(50.0)
        self.distance.setSuffix(" mm")
        self.step = QtWidgets.QSpinBox()
        self.step.setRange(1, 999)
        self.step.setValue(step or view.last_step() + 1)
        self.trail = QtWidgets.QCheckBox("Leave a trail")
        self.trail.setChecked(True)
        form.addRow("Kind", self.kind)
        form.addRow("Along", self.direction)
        form.addRow("Distance", self.distance)
        form.addRow("Step", self.step)
        form.addRow("", self.trail)
        self.kind.currentIndexChanged.connect(self._kind)
        buttons = QtWidgets.QDialogButtonBox(
            QtWidgets.QDialogButtonBox.Ok | QtWidgets.QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)

    def _kind(self) -> None:
        turn = self.kind.currentData() == explode.TURN
        self.distance.setSuffix(" deg" if turn else " mm")
        if turn and abs(self.distance.value()) > 360:
            self.distance.setValue(90.0)

    def move(self, ids: List[int], origin) -> explode.Move:
        return explode.Move(
            step=self.step.value(), occurrences=list(ids),
            kind=self.kind.currentData(),
            direction=[float(c) for c in self.direction.currentData()],
            distance=self.distance.value(),
            origin=[float(c) for c in origin], trail=self.trail.isChecked())


class MovesDialog(QtWidgets.QDialog):
    """Every move of an exploded view: its step, distance and trail to
    change, or the move to take away."""

    COLUMNS = ("Step", "Components", "Kind", "Along", "Distance", "Trail")

    def __init__(self, parent, document, view: explode.ExplodedView) -> None:
        super().__init__(parent)
        self.document = document
        self.view = view
        self.setWindowTitle("Moves: %s" % view.name)
        self.resize(680, 420)
        layout = QtWidgets.QVBoxLayout(self)
        self.table = QtWidgets.QTableWidget(0, len(self.COLUMNS))
        self.table.setHorizontalHeaderLabels(list(self.COLUMNS))
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.verticalHeader().setVisible(False)
        layout.addWidget(self.table, 1)
        row = QtWidgets.QHBoxLayout()
        remove = QtWidgets.QPushButton("Delete Move")
        remove.clicked.connect(self._remove)
        renumber = QtWidgets.QPushButton("Renumber Steps")
        renumber.setToolTip("Count the steps 1, 2, 3 again, closing gaps")
        renumber.clicked.connect(self._renumber)
        row.addWidget(remove)
        row.addWidget(renumber)
        row.addStretch(1)
        layout.addLayout(row)
        buttons = QtWidgets.QDialogButtonBox(
            QtWidgets.QDialogButtonBox.Ok | QtWidgets.QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.moves = [explode.Move.from_dict(m.to_dict())
                      for m in view.moves]
        self._fill()

    def _label(self, oid: int) -> str:
        occurrence = self.document.occurrence(oid)
        return occurrence.label if occurrence is not None else "#%d" % oid

    def _fill(self) -> None:
        t = self.table
        t.setRowCount(len(self.moves))
        for r, move in enumerate(self.moves):
            step = QtWidgets.QSpinBox()
            step.setRange(1, 999)
            step.setValue(move.step)
            t.setCellWidget(r, 0, step)
            names = ", ".join(self._label(o) for o in move.occurrences)
            if move.carry:
                names += "  (taking %d along)" % len(move.carry)
            t.setItem(r, 1, QtWidgets.QTableWidgetItem(names))
            t.setItem(r, 2, QtWidgets.QTableWidgetItem(
                "Turn" if move.kind == explode.TURN else "Slide"))
            t.setItem(r, 3, QtWidgets.QTableWidgetItem(
                "%.2f, %.2f, %.2f" % tuple(move.direction)))
            distance = QtWidgets.QDoubleSpinBox()
            distance.setRange(-100000, 100000)
            distance.setDecimals(1)
            distance.setValue(move.distance)
            distance.setSuffix(" deg" if move.kind == explode.TURN
                               else " mm")
            t.setCellWidget(r, 4, distance)
            trail = QtWidgets.QCheckBox()
            trail.setChecked(move.trail)
            t.setCellWidget(r, 5, trail)
            for c in (1, 2, 3):
                t.item(r, c).setFlags(QtCore.Qt.ItemIsEnabled
                                      | QtCore.Qt.ItemIsSelectable)
        t.resizeColumnsToContents()

    def _read(self) -> None:
        for r, move in enumerate(self.moves):
            move.step = self.table.cellWidget(r, 0).value()
            move.distance = self.table.cellWidget(r, 4).value()
            move.trail = self.table.cellWidget(r, 5).isChecked()

    def _remove(self) -> None:
        self._read()
        rows = sorted({i.row() for i in self.table.selectedIndexes()},
                      reverse=True)
        if not rows and self.table.currentRow() >= 0:
            rows = [self.table.currentRow()]
        for r in rows:
            del self.moves[r]
        self._fill()

    def _renumber(self) -> None:
        self._read()
        order = {s: n + 1 for n, s in
                 enumerate(sorted({m.step for m in self.moves}))}
        for move in self.moves:
            move.step = order[move.step]
        self._fill()

    def apply(self) -> bool:
        self._read()
        before = [m.to_dict() for m in self.view.moves]
        after = [m.to_dict() for m in self.moves]
        if before == after:
            return False
        self.document.push_undo()
        self.view.moves = self.moves
        self.document.modified = True
        return True


# ------------------------------------------------------------ the panel

class ExplodePanel(QtCore.QObject):
    """The Explode panel's actions, for the main window."""

    def __init__(self, host) -> None:
        super().__init__(host)
        self.host = host

    @property
    def controller(self):
        return self.host.assembly_ui

    @property
    def document(self):
        return self.host.assembly

    def views(self) -> List[explode.ExplodedView]:
        return explode.views_of(self.document)

    def show(self, name: str, step: int = 0) -> None:
        state = self.controller.explode
        state.name = name or ""
        state.step = int(step or 0)
        if not state.name and self.controller.tool == TWEAK:
            self.controller.begin_tool(None)
        self.controller.show_components(keep_camera=True)
        self.host.sync_explode_bar()

    def new_view(self) -> None:
        """A new exploded view, worked out from the constraints."""
        document = self.document
        if document is None:
            return
        QtWidgets.QApplication.setOverrideCursor(QtCore.Qt.WaitCursor)
        try:
            view = explode.auto_explode(document)
        finally:
            QtWidgets.QApplication.restoreOverrideCursor()
        document.push_undo()
        document.exploded.append(view)
        document.modified = True
        self.show(view.name, 0)
        self.host.status_message.setStyleSheet("")
        self.host.status_message.setText(
            "%s: %d moves in %d steps, worked out from the constraints. "
            "Tweak drags parts to tidy it." % (view.name, len(view.moves),
                                              len(view.steps())))

    def suggest_steps(self):
        """The shown exploded view's steps put in an order the parts can
        really go in."""
        document = self.document
        state = getattr(self.controller, "explode", None)
        name = getattr(state, "name", "") if state is not None else ""
        view = explode.find(document, name) if document is not None \
            and name else None
        if view is None and document is not None and document.exploded:
            view = document.exploded[-1]
        if view is None:
            self.host.status_message.setText("Make an exploded view first.")
            return []
        document.push_undo()
        QtWidgets.QApplication.setOverrideCursor(QtCore.Qt.WaitCursor)
        try:
            said = explode.suggest_steps(document, view)
        finally:
            QtWidgets.QApplication.restoreOverrideCursor()
        document.modified = True
        self.show(view.name, 0)
        self.host.status_message.setText(
            "; ".join(said) if said else
            "Every part can go in, in the steps as they are.")
        self.steps_window = StepsWindow(self, view, said)
        self.steps_window.show()
        return said

    def empty_view(self) -> None:
        document = self.document
        if document is None:
            return
        document.push_undo()
        view = explode.ExplodedView(explode.unique_name(document))
        document.exploded.append(view)
        document.modified = True
        self.show(view.name, 0)

    def delete_view(self) -> None:
        document = self.document
        state = self.controller.explode
        view = state.view(document)
        if view is None:
            return
        answer = QtWidgets.QMessageBox.question(
            self.host, "Delete Exploded View",
            "Delete the exploded view %s and its %d moves?  Drawings that "
            "show it will say it is gone." % (view.name, len(view.moves)))
        if answer != QtWidgets.QMessageBox.Yes:
            return
        document.push_undo()
        document.exploded.remove(view)
        document.modified = True
        self.show("", 0)

    def rename_view(self) -> None:
        document = self.document
        view = self.controller.explode.view(document)
        if view is None:
            return
        name, ok = QtWidgets.QInputDialog.getText(
            self.host, "Rename Exploded View", "Name", text=view.name)
        name = name.strip()
        if not ok or not name or name == view.name:
            return
        if explode.find(document, name) is not None:
            QtWidgets.QMessageBox.information(
                self.host, "Rename Exploded View",
                "There is already one called %s." % name)
            return
        document.push_undo()
        view.name = name
        document.modified = True
        self.show(name, self.controller.explode.step)

    def toggle_tweak(self) -> None:
        if self.controller.explode.view(self.document) is None:
            self.new_view() if not self.views() else self.show(
                self.views()[0].name)
        tool = None if self.controller.tool == TWEAK else TWEAK
        self.controller.begin_tool(tool)
        if tool:
            state = self.controller.explode
            self.host.status_message.setText(
                "Tweak: drag a part out of the assembly; picked parts go "
                "together.  It goes in %s.  Esc to stop."
                % ("step %d" % state.step if state.step
                   else "a new last step"))

    def add_move(self) -> None:
        document = self.document
        controller = self.controller
        view = controller.explode.view(document)
        if view is None:
            if not self.views():
                self.empty_view()
            else:
                self.show(self.views()[0].name)
            view = controller.explode.view(document)
        ids = list(controller.viewport.selected_components()
                   or controller.browser.selected_occurrence_ids())
        if not ids:
            QtWidgets.QMessageBox.information(
                self.host, "Add Move",
                "Pick the components to move first, in the view or the "
                "browser.")
            return
        dialog = AddMoveDialog(self.host, view, controller.explode.step,
                               len(ids))
        if dialog.exec() != QtWidgets.QDialog.Accepted:
            return
        middles = explode.centres(document)
        points = [middles[i] for i in ids if i in middles]
        origin = (np.mean(points, axis=0) if points else np.zeros(3))
        document.push_undo()
        view.add(dialog.move(ids, origin))
        document.modified = True
        self.show(view.name, controller.explode.step)

    def make_manual(self) -> None:
        """A picture manual of the exploded view shown, as a new drawing:
        a parts page and a page per step."""
        import os
        from ..core import manual, views as viewgen
        from ..core.drawing import DrawingDocument
        document = self.document
        view = self.controller.explode.view(document)
        if view is None:
            views = self.views()
            if not views:
                QtWidgets.QMessageBox.information(
                    self.host, "Make Manual",
                    "Make an exploded view first: Auto Explode works one "
                    "out from the constraints.")
                return
            view = views[0]
        if not view.steps():
            QtWidgets.QMessageBox.information(
                self.host, "Make Manual",
                "%s has no moves yet, so no steps to show." % view.name)
            return
        if not document.path or document.modified:
            answer = QtWidgets.QMessageBox.question(
                self.host, "Make Manual",
                "The manual is drawn from the saved assembly.  Save it "
                "now?")
            if answer != QtWidgets.QMessageBox.Yes \
                    or not self.host.save_document():
                return
        stem = os.path.splitext(os.path.basename(document.path))[0]
        start = os.path.join(os.path.dirname(document.path),
                             "%s Manual.icdraw" % stem)
        from ..core import fileformat
        path, _ = QtWidgets.QFileDialog.getSaveFileName(
            self.host, "Make Manual", start,
            fileformat.type_filter(fileformat.DRAWING))
        if not path:
            return
        QtWidgets.QApplication.setOverrideCursor(QtCore.Qt.WaitCursor)
        try:
            drawing = DrawingDocument()
            drawing.path = path
            drawing.properties["Title"] = "%s, assembly" % stem
            manual.build(drawing, document.path, view.name,
                         library=document.library, title=stem)
            viewgen.Generator().rebuild(drawing)
            drawing.save(path)
        except Exception as exc:
            QtWidgets.QApplication.restoreOverrideCursor()
            QtWidgets.QMessageBox.warning(self.host, "Make Manual",
                                          "Could not make it: %s" % exc)
            return
        QtWidgets.QApplication.restoreOverrideCursor()
        self.host.open_path(path)

    def edit_moves(self) -> None:
        document = self.document
        view = self.controller.explode.view(document)
        if view is None:
            return
        dialog = MovesDialog(self.host, document, view)
        if dialog.exec() == QtWidgets.QDialog.Accepted and dialog.apply():
            self.show(view.name, self.controller.explode.step)


class StepsWindow(QtWidgets.QDialog):
    """What Suggest Steps found: what it moved, or that the order already
    works, and every step with the parts that go on in it.  Picking a
    step shows it in the view; Play runs them in order."""

    def __init__(self, panel, view, said) -> None:
        super().__init__(panel.host)
        self.panel, self.view = panel, view
        self.setWindowTitle("Suggested Steps")
        self.resize(420, 420)
        layout = QtWidgets.QVBoxLayout(self)
        head = QtWidgets.QLabel(
            "Moved so every part can go in:\n  " + "\n  ".join(said)
            if said else "The steps already work: each part can go in "
            "after the ones before it, nothing in its way. Nothing was "
            "changed.")
        head.setWordWrap(True)
        layout.addWidget(head)
        self.list = QtWidgets.QListWidget()
        doc = panel.document
        self.list.addItem("All steps, pulled apart")
        self.list.item(0).setData(QtCore.Qt.UserRole, 0)
        for step in view.steps():
            names = []
            for oid in view.in_step(step):
                occ = doc.occurrence(oid) if doc is not None else None
                names.append(occ.label if occ is not None else str(oid))
            title = view.titles.get(step, "")
            item = QtWidgets.QListWidgetItem("Step %d%s: %s" % (
                step, " (%s)" % title if title else "",
                ", ".join(names) or "moves only"))
            item.setData(QtCore.Qt.UserRole, step)
            self.list.addItem(item)
        self.list.currentItemChanged.connect(self._pick)
        layout.addWidget(QtWidgets.QLabel("Pick a step to see it:"))
        layout.addWidget(self.list, 1)
        row = QtWidgets.QHBoxLayout()
        play = QtWidgets.QPushButton("Play")
        play.clicked.connect(self.play)
        close = QtWidgets.QPushButton("Close")
        close.clicked.connect(self.close)
        row.addWidget(play)
        row.addStretch(1)
        row.addWidget(close)
        layout.addLayout(row)
        self._timer = QtCore.QTimer(self)
        self._timer.setInterval(900)
        self._timer.timeout.connect(self._next)

    def _pick(self, item, _old=None) -> None:
        if item is not None:
            self.panel.show(self.view.name,
                            int(item.data(QtCore.Qt.UserRole) or 0))

    def play(self) -> None:
        self.list.setCurrentRow(0)
        self._timer.start()

    def _next(self) -> None:
        row = self.list.currentRow() + 1
        if row >= self.list.count():
            self._timer.stop()
            return
        self.list.setCurrentRow(row)
