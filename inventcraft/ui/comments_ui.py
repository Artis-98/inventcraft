"""Collaborate, Comments: what people say about a part or an assembly,
pinned to its faces (core/comments.py), and the panel they are read in."""
from __future__ import annotations

from typing import Any, List, Optional

from PySide6 import QtCore, QtGui, QtWidgets

from ..core import comments as core
from ..core import prefs
from . import icons
from .theme import C


def my_name() -> str:
    held = prefs.prefs()
    return held.name or held.initials or "Me"


class CommentTool:
    """Picks where a comment goes, draws the pins, keeps the panel."""

    def __init__(self, host) -> None:
        self.host = host
        self.picking = False
        self.shown = True
        self.dock: Optional[QtWidgets.QDockWidget] = None
        self.panel: Optional[CommentPanel] = None
        # where each pin was drawn, for clicking it, and the drawings
        self.spots: List[Any] = []
        self.drawn: List[Any] = []
        vp = host.viewport
        others = vp.grabber
        vp.grabber = lambda x, y: self.grab_at(x, y) or (
            others(x, y) if others is not None else None)

    @property
    def document(self):
        host = self.host
        if host.in_assembly:
            return host.assembly
        return host.document if host.in_part else None

    # -- making one

    def start(self) -> None:
        host, document = self.host, self.document
        if document is None:
            return
        if host.in_part and document.shape is None or \
                host.in_assembly and not document.occurrences:
            self.write(None, 0, None)       # nothing to pin it to yet
            return
        if host.in_part and host.editor.active:
            host.finish_sketch()
        picked = self._picked()
        if picked is not None:
            self.write(*picked)
            return
        self.picking = True
        host.viewport.clear_selection()
        host.viewport.set_selection_mode("annotate")
        host.status_message.setStyleSheet("")
        host.status_message.setText(
            "Comment: click the face, edge or corner it is about, or press "
            "Enter for one about the whole document. Esc to leave.")

    def stop(self) -> bool:
        if not self.picking:
            return False
        self.picking = False
        vp = self.host.viewport
        vp.clear_selection()
        vp.set_selection_mode("assembly" if self.host.in_assembly
                              else "face")
        self.host.status_message.setText("")
        return True

    def _picked(self):
        """(what, component, where) of the one thing picked, or None."""
        from OCP.TopAbs import TopAbs_EDGE, TopAbs_FACE, TopAbs_VERTEX
        host, vp = self.host, self.host.viewport
        kinds = (TopAbs_FACE, TopAbs_EDGE, TopAbs_VERTEX)
        at = vp.picked_point()
        if host.in_assembly:
            for oid, shape in vp.selected_component_shapes():
                occurrence = host.assembly.occurrence(oid)
                if occurrence is None or shape.ShapeType() not in kinds:
                    continue
                if at is not None:
                    # as the component itself has it: turned back
                    p = occurrence.placement
                    at = [sum(p.matrix()[r][k] * (at[r] - p.position[r])
                              for r in range(3)) for k in range(3)]
                return occurrence.unplaced(shape), oid, at
            return None
        for shape in vp.selected_shapes() or []:
            if shape.ShapeType() in kinds:
                return shape, 0, at
        return None

    def on_selection(self) -> bool:
        """A click while it asks where.  True when taken."""
        if not self.picking:
            return False
        picked = self._picked()
        if picked is not None:
            self.stop()
            self.write(*picked)
        return True

    def on_enter(self) -> bool:
        if not self.stop():
            return False
        self.write(None, 0, None)
        return True

    def write(self, on, component: int, at) -> None:
        text, ok = QtWidgets.QInputDialog.getMultiLineText(
            self.host, "Comment", "What about it?" if on is not None
            else "About the whole document:")
        if not ok or not text.strip():
            return
        document = self.document
        document.push_undo()
        try:
            c = core.add(document, text, my_name(), on, component, at)
        except ValueError as exc:
            document._undo.pop()
            self.host.status_message.setText(str(exc))
            return
        self.shown = True
        self.show_panel()
        self.changed(c.id)

    # -- on the model

    def draw(self) -> None:
        """The pins, on the overlay the window redraws after a change."""
        vp = self.host.viewport
        vp.erase(self.drawn)
        self.spots, self.drawn = [], []
        document = self.document
        if document is None or not getattr(document, "comments", None):
            if self.panel is not None:
                self.panel.reload()
            return
        away = self._not_now()
        for c in core.place(document):
            if away or not self.shown or c.point is None or (
                    c.done and not self.showing_done):
                continue
            self.drawn += [
                vp.draw_icon("comment_done" if c.done else "comment_pin",
                             c.point, "", 44.0),
                vp.draw_text("   %d" % c.number, c.point,
                             C.text_dim if c.done else C.text_bright, 15.0)]
            self.spots.append((c.id, c.point))
        if self.panel is not None:
            self.panel.reload()

    def _not_now(self) -> bool:
        """Not in a picture being made, nor where parts are not in place."""
        studio = getattr(self.host, "studio", None)
        if studio is not None and getattr(studio, "active", False):
            return True
        if not self.host.in_assembly:
            return False
        ui = self.host.assembly_ui
        return ui.explode.view(ui.document) is not None

    @property
    def showing_done(self) -> bool:
        return self.panel is not None and self.panel.done_box.isChecked()

    def pin_at(self, x: int, y: int) -> Optional[int]:
        best, gap = None, 16
        for cid, point in self.spots:
            sx, sy = self.host.viewport.project(point)
            d = max(abs(sx - x), abs(sy - y))
            if d < gap:
                best, gap = cid, d
        return best

    def grab_at(self, x: int, y: int):
        """A press on a pin: let go of, it opens in the panel."""
        cid = None if self.picking or self.document is None \
            else self.pin_at(x, y)
        return _Press(self, cid) if cid is not None else None

    def redraw(self) -> None:
        self.draw()
        self.host.viewport.redraw()

    def toggle_pins(self) -> None:
        self.shown = not self.shown
        self.redraw()

    # -- the panel

    def show_panel(self) -> None:
        if self.dock is None:
            self.panel = CommentPanel(self)
            self.dock = QtWidgets.QDockWidget("Comments", self.host)
            self.dock.setObjectName("CommentsDock")
            self.dock.setWidget(self.panel)
            self.host.addDockWidget(QtCore.Qt.RightDockWidgetArea, self.dock)
        self.dock.show()
        self.dock.raise_()
        self.panel.reload(force=True)

    def toggle_panel(self) -> None:
        if self.dock is not None and self.dock.isVisible():
            self.dock.hide()
        else:
            self.show_panel()

    def changed(self, current: int = 0) -> None:
        self.redraw()
        self.host._update_title()
        if self.panel is not None:
            self.panel.reload(force=True)
            if current:
                self.panel.go_to(current)

    def look(self, c) -> None:
        """Show what a comment is on: the pin in the middle of the view."""
        if c.point is None:
            return
        vp = self.host.viewport
        x, y = vp.project(c.point)
        if not (0 < x < vp.width() and 0 < y < vp.height()):
            vp.centre_on(c.point)


class _Press:
    def __init__(self, tool: CommentTool, cid: int) -> None:
        self.tool, self.cid = tool, cid

    def move(self, x: int, y: int) -> None:
        pass

    def finish(self) -> None:
        self.tool.show_panel()
        self.tool.panel.go_to(self.cid)


class CommentPanel(QtWidgets.QWidget):
    def __init__(self, tool: CommentTool) -> None:
        super().__init__()
        self.tool = tool
        self.state: Any = None
        self.cards = {}
        outer = QtWidgets.QVBoxLayout(self)
        outer.setContentsMargins(6, 6, 6, 6)
        row = QtWidgets.QHBoxLayout()
        new = QtWidgets.QPushButton("New")
        new.setIcon(icons.icon("comment", 16))
        new.setToolTip("Pin a comment to a face, an edge or a corner")
        new.clicked.connect(tool.start)
        self.done_box = QtWidgets.QCheckBox("Show done")
        self.done_box.toggled.connect(lambda _on: tool.redraw())
        row.addWidget(new)
        row.addStretch(1)
        row.addWidget(self.done_box)
        outer.addLayout(row)
        self.area = QtWidgets.QScrollArea()
        self.area.setWidgetResizable(True)
        self.area.setFrameShape(QtWidgets.QFrame.NoFrame)
        outer.addWidget(self.area, 1)
        self.setMinimumWidth(260)

    def reload(self, force: bool = False) -> None:
        document = self.tool.document
        held = core.place(document) if document is not None else []
        state = (id(document), self.done_box.isChecked(),
                 [(c.to_dict(), c.lost) for c in held])
        if state == self.state and not force:
            return                  # a reply being typed is not lost
        self.state, self.cards = state, {}
        inside = QtWidgets.QWidget()
        column = QtWidgets.QVBoxLayout(inside)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(6)
        for c in held:
            if not c.done or self.done_box.isChecked():
                card = self.cards[c.id] = Card(self.tool, c)
                column.addWidget(card)
        if not self.cards:
            text = "No comments." if not held else "Every comment is done."
            empty = QtWidgets.QLabel(text)
            empty.setProperty("hint", True)
            column.addWidget(empty)
        column.addStretch(1)
        self.area.setWidget(inside)

    def go_to(self, cid: int) -> None:
        if cid not in self.cards:
            self.done_box.setChecked(True)
            self.reload()
        card = self.cards.get(cid)
        if card is None:
            return
        for other in self.cards.values():
            other.mark(other is card)
        QtCore.QTimer.singleShot(
            0, card, lambda: self.area.ensureWidgetVisible(card))


class Card(QtWidgets.QFrame):
    """One comment and what was answered."""

    def __init__(self, tool: CommentTool, c: core.Comment) -> None:
        super().__init__()
        self.tool, self.comment = tool, c
        self.setObjectName("CommentCard")
        self.mark(False)
        column = QtWidgets.QVBoxLayout(self)
        column.setContentsMargins(9, 7, 9, 8)
        column.setSpacing(4)
        self._said(column, "%d   %s" % (c.number, c.by or "Somebody"), c.at,
                   c.text)
        if c.lost:
            gone = QtWidgets.QLabel("What it was on is gone from the model.")
            gone.setStyleSheet("color: %s;" % C.warn)
            gone.setWordWrap(True)
            column.addWidget(gone)
        for r in c.replies:
            self._said(column, r["by"] or "Somebody", r["at"], r["text"], 14)
        if c.done:
            by = QtWidgets.QLabel("Done, %s" % (c.done_by or "somebody"))
            by.setProperty("hint", True)
            column.addWidget(by)
        self.answer = QtWidgets.QLineEdit()
        self.answer.setPlaceholderText("Reply")
        self.answer.returnPressed.connect(self._reply)
        column.addWidget(self.answer)
        row = QtWidgets.QHBoxLayout()
        self.done_btn = QtWidgets.QPushButton("Open Again" if c.done
                                              else "Done")
        self.done_btn.clicked.connect(self._settle)
        self.drop_btn = QtWidgets.QPushButton("Delete")
        self.drop_btn.clicked.connect(self._delete)
        row.addWidget(self.done_btn)
        row.addStretch(1)
        row.addWidget(self.drop_btn)
        column.addLayout(row)

    def _said(self, column, who: str, at: float, text: str,
              inset: int = 0) -> None:
        for words, hint in (("%s   %s" % (who, core.when(at)), True),
                            (text, False)):
            label = QtWidgets.QLabel(words)
            # as it was typed: a file from somebody else is not a page
            label.setTextFormat(QtCore.Qt.PlainText)
            label.setWordWrap(True)
            label.setContentsMargins(inset, 0, 0, 0)
            if hint:
                label.setProperty("hint", True)
            else:
                label.setTextInteractionFlags(
                    QtCore.Qt.TextSelectableByMouse)
            column.addWidget(label)

    def mark(self, on: bool) -> None:
        self.setStyleSheet(
            "#CommentCard { border: 1px solid %s; border-radius: 6px; }"
            % (C.accent if on else C.border))

    def mousePressEvent(self, event: QtGui.QMouseEvent) -> None:
        self.tool.panel.go_to(self.comment.id)
        self.tool.look(self.comment)

    def _change(self, act) -> None:
        document = self.tool.document
        c = next((c for c in document.comments
                  if c.id == self.comment.id), None)
        if c is None:
            return
        document.push_undo()
        act(document, c)
        document.modified = True
        self.tool.changed(c.id if c in document.comments and not c.done
                          else 0)

    def _reply(self) -> None:
        text = self.answer.text().strip()
        if text:
            self._change(lambda d, c: core.reply(d, c, text, my_name()))

    def _settle(self) -> None:
        self._change(lambda d, c: core.settle(d, c, not c.done, my_name()))

    def _delete(self) -> None:
        self._change(lambda d, c: d.comments.remove(c))
