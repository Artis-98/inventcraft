"""The drawing tree: resources, then every sheet and what is on it."""

from __future__ import annotations

from typing import List, Optional

from PySide6 import QtCore, QtGui, QtWidgets

from ..core import drawing as dwg
from ..core.drawing import DrawingDocument, Sheet, View
from ..core.drawingstates import PRIMARY
from . import i18n, icons
from .browser import InlineRenameMixin
from .theme import C

ROLE_KIND = QtCore.Qt.UserRole + 1      # sheet, view, note, resource, group
ROLE_ID = QtCore.Qt.UserRole + 2

KIND_ICONS = {
    dwg.BASE: "box", dwg.PROJECTED: "pattern", dwg.SECTION: "section",
    dwg.DETAIL: "measure", dwg.AUXILIARY: "plane",
}


class DrawingBrowser(InlineRenameMixin, QtWidgets.QTreeWidget):
    """Mirrors the document, and is how sheets are switched."""

    sheet_activated = QtCore.Signal(int)
    sheet_rename_requested = QtCore.Signal(int, str)
    # what to do ("activate", "rename"), the state, and its new name
    state_requested = QtCore.Signal(str, str, str)
    view_selected = QtCore.Signal(int)
    view_activated = QtCore.Signal(int)
    annotation_selected = QtCore.Signal(int)
    context_requested = QtCore.Signal(QtCore.QPoint)

    def __init__(self, host) -> None:
        super().__init__(host)
        self.host = host
        self.doc: Optional[DrawingDocument] = None
        self.setHeaderHidden(True)
        self.setIndentation(14)
        self.setExpandsOnDoubleClick(False)
        # several sheets at once, to suppress or bring back together
        self.setSelectionMode(QtWidgets.QAbstractItemView.ExtendedSelection)
        self._init_inline_rename()
        self.setContextMenuPolicy(QtCore.Qt.CustomContextMenu)
        self.customContextMenuRequested.connect(self.context_requested.emit)
        self.itemSelectionChanged.connect(self._selected)
        self.itemDoubleClicked.connect(self._activated)

    # ------------------------------------------------------------- building

    def set_document(self, doc: Optional[DrawingDocument]) -> None:
        self.doc = doc
        self.refresh()

    def refresh(self) -> None:
        expanded = self._expanded()
        selected = self._selection()
        self.blockSignals(True)
        self.clear()
        doc = self.doc
        if doc is not None:
            self._resources(doc)
            self._states(doc)
            for index, sheet in enumerate(doc.sheets):
                self._sheet(doc, sheet, index)
        self.blockSignals(False)
        self._restore(expanded, selected)

    def _resources(self, doc: DrawingDocument) -> None:
        root = QtWidgets.QTreeWidgetItem(self, [i18n.tr("Drawing Resources")])
        root.setData(0, ROLE_KIND, "group")
        root.setIcon(0, icons.icon("params", 16))
        for title, names in (("Borders", sorted(doc.borders)),
                             ("Title Blocks", sorted(doc.title_blocks))):
            group = QtWidgets.QTreeWidgetItem(root, [i18n.tr(title)])
            group.setData(0, ROLE_KIND, "group")
            for name in names:
                item = QtWidgets.QTreeWidgetItem(group, [name])
                item.setData(0, ROLE_KIND, "resource")
                item.setIcon(0, icons.icon("open", 16))

    def _states(self, doc: DrawingDocument) -> None:
        """The drawing's states, where a part has its Model States."""
        states = doc.states
        folder = QtWidgets.QTreeWidgetItem(
            self, [i18n.tr("Drawing States") + ": %s" % states.active])
        folder.setIcon(0, icons.icon("params", 16))
        folder.setData(0, ROLE_KIND, "states")
        folder.setForeground(0, QtGui.QBrush(QtGui.QColor(C.text_dim)))
        folder.setToolTip(0, i18n.tr(
            "Which sheets are suppressed, several ways. Double-click one to "
            "put the drawing in it; right-click for more."))
        states.sync(doc)
        for name in states.names():
            count = len(doc.sheets) - len(states.states[name])
            text = name if len(states) == 1 else "%s   %d/%d" % (
                name, count, len(doc.sheets))
            item = QtWidgets.QTreeWidgetItem(folder, [text])
            item.setIcon(0, icons.icon("params", 16))
            item.setData(0, ROLE_KIND, "state")
            item.setData(0, ROLE_ID, name)
            if name == states.active:
                font = item.font(0)
                font.setBold(True)
                item.setFont(0, font)
                item.setText(0, "%s  (%s)" % (text, i18n.tr("active")))
        folder.setExpanded(len(states) > 1)

    def _sheet(self, doc: DrawingDocument, sheet: Sheet, index: int) -> None:
        active = sheet.id == doc.active_sheet
        label = "%s  (%s)" % (sheet.name, sheet.size)
        item = QtWidgets.QTreeWidgetItem(self, [label])
        item.setData(0, ROLE_KIND, "sheet")
        item.setData(0, ROLE_ID, sheet.id)
        item.setIcon(0, icons.icon("doc_drawing", 16))
        if sheet.suppressed:
            # greyed and struck out, as a suppressed component is, with
            # nothing under it: none of it is there in this state
            font = item.font(0)
            font.setStrikeOut(True)
            item.setFont(0, font)
            item.setForeground(0, QtGui.QBrush(QtGui.QColor(C.text_dim)))
            item.setToolTip(0, i18n.tr(
                "Suppressed: not exported, printed or counted"))
            return
        if active:
            font = item.font(0)
            font.setBold(True)
            item.setFont(0, font)
            item.setForeground(0, QtGui.QBrush(QtGui.QColor(C.ok)))

        if sheet.border:
            child = QtWidgets.QTreeWidgetItem(item, [sheet.border + " border"])
            child.setData(0, ROLE_KIND, "border")
            child.setData(0, ROLE_ID, sheet.id)
        if sheet.title_block:
            child = QtWidgets.QTreeWidgetItem(
                item, [sheet.title_block + " title block"])
            child.setData(0, ROLE_KIND, "title_block")
            child.setData(0, ROLE_ID, sheet.id)

        # views nest under their parents, the way they are derived
        placed = {}
        for view in sheet.views:
            if view.parent and any(v.id == view.parent for v in sheet.views):
                continue
            placed[view.id] = self._view(item, doc, sheet, view)
        remaining = [v for v in sheet.views if v.id not in placed]
        guard = 0
        while remaining and guard < 50:
            guard += 1
            for view in list(remaining):
                parent_item = placed.get(view.parent)
                if parent_item is None:
                    continue
                placed[view.id] = self._view(parent_item, doc, sheet, view)
                remaining.remove(view)
        for view in remaining:          # a broken parent link: show it anyway
            placed[view.id] = self._view(item, doc, sheet, view)

        for drawn in sheet.sketches:
            parent_item = placed.get(drawn.view, item) if drawn.view else item
            child = QtWidgets.QTreeWidgetItem(parent_item, [drawn.name])
            child.setData(0, ROLE_KIND, "sketch")
            child.setData(0, ROLE_ID, drawn.id)
            child.setIcon(0, icons.icon("sketch", 16))

        for table in sheet.parts_lists:
            child = QtWidgets.QTreeWidgetItem(
                item, ["Hole Table   %d hole(s)" % len(table.rows)
                       if table.kind == "holes" else
                       (table.title or "Table") + "   %d row(s)"
                       % len(table.rows) if table.kind == dwg.TABLE else
                       "Parts List   %d item(s)" % len(table.rows)])
            child.setData(0, ROLE_KIND, "parts_list")
            child.setData(0, ROLE_ID, table.id)
            child.setIcon(0, icons.icon("material", 16))
            if table.error:
                child.setForeground(0, QtGui.QBrush(QtGui.QColor(C.error)))
                child.setToolTip(0, table.error)

    def _view(self, parent, doc: DrawingDocument, sheet: Sheet,
              view: View) -> QtWidgets.QTreeWidgetItem:
        text = view.label
        if view.scale_visible or view.scale:
            text += "   %s" % dwg.scale_text(doc.view_scale(sheet, view))
        item = QtWidgets.QTreeWidgetItem(parent, [text])
        item.setData(0, ROLE_KIND, "view")
        item.setData(0, ROLE_ID, view.id)
        item.setIcon(0, icons.icon(KIND_ICONS.get(view.kind, "box"), 16))
        if view.error:
            item.setForeground(0, QtGui.QBrush(QtGui.QColor(C.error)))
            item.setToolTip(0, view.error)
        elif view.stale:
            item.setForeground(0, QtGui.QBrush(QtGui.QColor(C.warn)))
            item.setToolTip(0, "The model has changed - press Update")

        # Dimensions and notes are not listed, as Inventor lists none: a
        # view with a hundred of them buried its own children.  One that
        # has lost what it was attached to still says so on the view.
        sick = sum(1 for note in sheet.annotations_for(view.id) if note.sick)
        if sick and not view.error:
            item.setForeground(0, QtGui.QBrush(QtGui.QColor(C.warn)))
            item.setToolTip(0, "%d annotation(s) here have lost what they "
                               "were attached to" % sick)
        return item

    # ------------------------------------------------------------- selection

    def _selected(self) -> None:
        item = self.currentItem()
        if item is None:
            return
        kind = item.data(0, ROLE_KIND)
        ident = item.data(0, ROLE_ID)
        if kind == "view" and ident:
            self.view_selected.emit(int(ident))
        elif kind in ("note", "parts_list") and ident:
            self.annotation_selected.emit(int(ident))

    def _activated(self, item: QtWidgets.QTreeWidgetItem, _column: int) -> None:
        kind = item.data(0, ROLE_KIND)
        ident = item.data(0, ROLE_ID)
        if kind == "sheet" and ident:
            self.sheet_activated.emit(int(ident))
        elif kind == "view" and ident:
            self.view_activated.emit(int(ident))
        elif kind == "state" and ident:
            self.state_requested.emit("activate", str(ident), "")
        else:
            item.setExpanded(not item.isExpanded())

    def selected_kind(self):
        item = self.currentItem()
        if item is None:
            return (None, None)
        return (item.data(0, ROLE_KIND), item.data(0, ROLE_ID))

    def selected_sheets(self) -> List[int]:
        """The ids of every sheet picked in the tree."""
        return [int(i.data(0, ROLE_ID)) for i in self.selectedItems()
                if i.data(0, ROLE_KIND) == "sheet"]

    def rename_state_inline(self, name: str,
                            item: Optional[QtWidgets.QTreeWidgetItem] = None
                            ) -> None:
        if item is None:
            item = self._find_tree_item(ROLE_KIND, ROLE_ID, "state", name)
        self.begin_inline_rename(
            item, name,
            lambda text: self.state_requested.emit("rename", name, text))

    def select_view(self, view_id: int) -> None:
        for item in self._walk():
            if (item.data(0, ROLE_KIND) == "view"
                    and item.data(0, ROLE_ID) == view_id):
                self.blockSignals(True)
                self.setCurrentItem(item)
                self.blockSignals(False)
                return

    # -------------------------------------------------------------- helpers

    def _walk(self) -> List[QtWidgets.QTreeWidgetItem]:
        out: List[QtWidgets.QTreeWidgetItem] = []
        stack = [self.topLevelItem(i) for i in range(self.topLevelItemCount())]
        while stack:
            item = stack.pop()
            if item is None:
                continue
            out.append(item)
            stack.extend(item.child(i) for i in range(item.childCount()))
        return out

    def _expanded(self):
        return {(i.data(0, ROLE_KIND), i.data(0, ROLE_ID), i.text(0))
                for i in self._walk() if i.isExpanded()}

    def _selection(self):
        item = self.currentItem()
        return ((item.data(0, ROLE_KIND), item.data(0, ROLE_ID))
                if item else None)

    def _restore(self, expanded, selected) -> None:
        for item in self._walk():
            key = (item.data(0, ROLE_KIND), item.data(0, ROLE_ID),
                   item.text(0))
            if key in expanded or item.data(0, ROLE_KIND) in ("sheet",):
                item.setExpanded(True)
            if selected and (item.data(0, ROLE_KIND),
                             item.data(0, ROLE_ID)) == selected:
                self.blockSignals(True)
                self.setCurrentItem(item)
                self.blockSignals(False)

    def rename_sheet_inline(self, sheet_id: int,
                            item: Optional[QtWidgets.QTreeWidgetItem] = None
                            ) -> None:
        sheet = self.doc.sheet(sheet_id) if self.doc else None
        if sheet is None:
            return
        if item is None:
            item = self._find_tree_item(ROLE_KIND, ROLE_ID, "sheet", sheet_id)
        self.begin_inline_rename(
            item, sheet.name,
            lambda text: self.sheet_rename_requested.emit(sheet_id, text))

    def keyPressEvent(self, event: QtGui.QKeyEvent) -> None:
        if event.key() == QtCore.Qt.Key_F2:
            item = self.currentItem()
            if item is not None and item.data(0, ROLE_KIND) == "sheet":
                self.rename_sheet_inline(int(item.data(0, ROLE_ID)), item)
                return
            if item is not None and item.data(0, ROLE_KIND) == "state":
                name = str(item.data(0, ROLE_ID))
                if name != PRIMARY:
                    self.rename_state_inline(name, item)
                return
        super().keyPressEvent(event)
