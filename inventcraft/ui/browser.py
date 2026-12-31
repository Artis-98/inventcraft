"""The model browser: the feature tree down the left-hand side."""

from __future__ import annotations

from typing import Dict, List, Optional, Tuple

from PySide6 import QtCore, QtGui, QtWidgets

from ..core import kernel
from ..core.document import Document
from ..core.features import Feature, SketchFeature
from . import i18n, icons
from .theme import C

ROLE_ID = QtCore.Qt.UserRole + 1
ROLE_KIND = QtCore.Qt.UserRole + 2
ROLE_INDEX = QtCore.Qt.UserRole + 3
ROLE_SHARED = QtCore.Qt.UserRole + 4
ROLE_VISIBLE = QtCore.Qt.UserRole + 5

ORIGIN_PLANES = (("XY Plane", "XY"), ("XZ Plane", "XZ"), ("YZ Plane", "YZ"))
# and the rest of Inventor's Origin folder
ORIGIN_AXES = (("X Axis", "X"), ("Y Axis", "Y"), ("Z Axis", "Z"))


def add_drawing_actions(menu: QtWidgets.QMenu, doc, words: str, create,
                        show) -> None:
    """A drawing made from the document, and the one it has already."""
    made = menu.addAction(icons.icon("doc_drawing", 16), words)
    made.triggered.connect(lambda: create())
    add_open_drawing(menu, getattr(doc, "path", "") or "", show)
    menu.addSeparator()


def add_open_drawing(menu: QtWidgets.QMenu, path: str, show) -> None:
    from ..core.drawing import paired
    there = bool(paired(path))
    entry = menu.addAction(icons.icon("doc_drawing", 16), "Open Drawing")
    entry.setEnabled(there)
    entry.setToolTip("The drawing of the same name, in the same folder"
                     if there else "There is no drawing of the same name in "
                     "the same folder")
    entry.triggered.connect(lambda: show())


def add_file_actions(menu: QtWidgets.QMenu, doc, properties, location,
                     copy=None, move=None) -> None:
    """icProperties and Open File Location, for a document or a component.

    The same two entries wherever a file is right-clicked in a tree: the
    part at the top of its own tree, an assembly at the top of its, and
    each component an assembly places.
    """
    props = menu.addAction(icons.icon("properties", 16), "icProperties...")
    props.setToolTip("Title, part number, material and your own properties")
    props.triggered.connect(lambda: properties())
    if copy is not None:
        # the file itself, to paste into an assembly as a component
        grab = menu.addAction(icons.icon("duplicate", 16), "Copy")
        grab.setShortcut(QtGui.QKeySequence("Ctrl+C"))
        grab.setShortcutVisibleInContextMenu(True)
        grab.setToolTip("Copy it, to paste into an assembly with Ctrl+V")
        grab.triggered.connect(lambda: copy())
    path = getattr(doc, "path", "") or ""
    where = menu.addAction(icons.icon("folder_open", 16), "Open File Location")
    where.setEnabled(bool(path))
    where.setToolTip("Show the file in Explorer" if path
                     else "It has no file yet: save it first")
    where.triggered.connect(lambda: location())
    if move is not None:
        add_move_action(menu, path, move)


def add_move_action(menu: QtWidgets.QMenu, path: str, move) -> None:
    """The file's own name and folder, apart from the name in the tree."""
    put = menu.addAction(icons.icon("rename", 16), "Rename or Move File...")
    put.setEnabled(bool(path))
    put.setToolTip("Give the file another name or folder; every file "
                   "that uses it is kept working" if path
                   else "It has no file yet: save it first")
    put.triggered.connect(lambda: move())


# Scroll the tree to the row the pointer lights in the view. Off for now
# (2026-12-04): it jumped about as the pointer moved over the model.
# Kept, to come back as an option.
FOLLOW_HOVER_SCROLL = False

# Group Sketches and Work Features: the part tree's sketches that are no
# feature's own, and its work planes and axes, gathered into two folders
# under Origin instead of standing in the history between the features.
# A choice of yours, kept on this computer; off, the tree is Inventor's.
GROUP_KEY = "tree/group_sketches_and_work"
WORK_TYPES = ("workplane", "workaxis", "workpoint", "ucs")


def _settings() -> QtCore.QSettings:
    """Where the rest of the app's settings are (projects.SettingsStore),
    whoever made the QApplication."""
    import os
    from .. import APP_NAME
    # in the format the program uses: the two names alone would always mean
    # the registry, also for a copy that keeps its own (core/portable.py)
    return QtCore.QSettings(QtCore.QSettings.defaultFormat(),
                            QtCore.QSettings.UserScope,
                            os.environ.get("INVENTCRAFT_SETTINGS_ORG", "IITEG"),
                            APP_NAME)


def grouping() -> bool:
    return _settings().value(GROUP_KEY, False, type=bool)


def set_grouping(on: bool) -> None:
    _settings().setValue(GROUP_KEY, bool(on))



def show_tree_menu(menu, tree, pos) -> None:
    """A tree's right-click menu, with Collapse All and Expand All at its
    foot whatever was clicked, and shown."""
    if menu is None:
        menu = QtWidgets.QMenu(tree)
    if menu.actions():
        menu.addSeparator()
    menu.addAction("Collapse All").triggered.connect(
        lambda: fold_tree(tree, False))
    menu.addAction("Expand All").triggered.connect(
        lambda: fold_tree(tree, True))
    show_menu(menu, tree.viewport().mapToGlobal(pos))


def show_menu(menu, at) -> None:
    """Put a menu up; a test replaces this to read the menu instead."""
    menu.exec(at)


def fold_tree(tree, open_: bool) -> None:
    """Collapse All or Expand All, remembered where the tree remembers
    what is open, so a rebuild keeps it."""
    if open_:
        tree.expandAll()
    else:
        tree.collapseAll()
        # the document itself stays open: its parts or features are what
        # you fold the tree to see
        for i in range(tree.topLevelItemCount()):
            tree.topLevelItem(i).setExpanded(True)
    remember = getattr(tree, "_remember_expansion", None)
    if remember is not None:
        try:
            remember()
        except Exception:                               # noqa: BLE001
            pass
    keep = getattr(tree, "_keep_folding", None)
    if keep is not None:
        keep(open_)


class InlineRenameMixin:
    """In-place renaming on a QTreeWidget without a modal QInputDialog.

    The tree keeps EditTriggers disabled so double-clicking still opens or
    edits the item.  Calling ``begin_inline_rename(item, current, on_commit)``
    temporarily marks that row editable, seeds the editor with the clean raw
    name (without decorative suffixes like "!" or "(active)"), and commits or
    restores the original display text in ``closeEditor``.
    """

    def _init_inline_rename(self) -> None:
        self.setEditTriggers(QtWidgets.QAbstractItemView.NoEditTriggers)
        self._inline_edit = None
        # a click, a wait and a click on a name, as the Explorer has it
        self._slow_click = None
        self._slow_timer = QtCore.QTimer(self)
        self._slow_timer.setSingleShot(True)
        self._slow_timer.timeout.connect(self._slow_click_done)

    # -- the second click on the row that was selected already.  What F2
    # -- would rename there is renamed, once it cannot be a double click.

    def mousePressEvent(self, event) -> None:           # noqa: N802
        self._slow_timer.stop()
        self._slow_click = None
        at = event.position().toPoint()
        item = self.itemAt(at)
        if (item is not None and event.button() == QtCore.Qt.LeftButton
                and event.modifiers() == QtCore.Qt.NoModifier
                and self.hasFocus() and item is self.currentItem()
                and self.selectedItems() == [item]
                and self.visualItemRect(item).contains(at)):
            self._slow_click = (item, at)
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event) -> None:         # noqa: N802
        super().mouseReleaseEvent(event)
        if self._slow_click is None:
            return
        far = event.position().toPoint() - self._slow_click[1]
        if far.manhattanLength() < QtWidgets.QApplication.startDragDistance():
            self._slow_timer.start(
                QtWidgets.QApplication.doubleClickInterval())
        else:
            self._slow_click = None

    def mouseDoubleClickEvent(self, event) -> None:     # noqa: N802
        self._slow_timer.stop()
        self._slow_click = None
        super().mouseDoubleClickEvent(event)

    def _slow_click_done(self) -> None:
        held, self._slow_click = self._slow_click, None
        if held is None or not self.hasFocus() \
                or QtWidgets.QApplication.mouseButtons():
            return
        # a command open takes what is clicked here
        window = self.window()
        if getattr(window, "_active_dialog", None) is not None or getattr(
                getattr(window, "assembly_ui", None), "dialog",
                None) is not None:
            return
        try:
            if held[0] is not self.currentItem() \
                    or self.selectedItems() != [held[0]]:
                return
        except RuntimeError:            # the tree was built again
            return
        self.keyPressEvent(QtGui.QKeyEvent(
            QtCore.QEvent.KeyPress, QtCore.Qt.Key_F2, QtCore.Qt.NoModifier))

    def _find_tree_item(self, kind_role: int, id_role: int,
                        kind: str, ident) -> Optional[QtWidgets.QTreeWidgetItem]:
        stack = [self.topLevelItem(i) for i in range(self.topLevelItemCount())]
        while stack:
            item = stack.pop()
            if (item.data(0, kind_role) == kind
                    and item.data(0, id_role) == ident):
                return item
            for i in range(item.childCount()):
                stack.append(item.child(i))
        return None

    @staticmethod
    def add_rename_action(menu: QtWidgets.QMenu, callback,
                          enabled: bool = True) -> QtGui.QAction:
        """Add a Rename menu item with the F2 shortcut hint."""
        action = menu.addAction("Rename")
        action.setShortcut(QtGui.QKeySequence(QtCore.Qt.Key_F2))
        action.setShortcutVisibleInContextMenu(True)
        action.setEnabled(enabled)
        action.triggered.connect(callback)
        return action

    def begin_inline_rename(self, item: Optional[QtWidgets.QTreeWidgetItem],
                            current: str, on_commit) -> bool:
        if item is None:
            return False
        display = item.text(0)
        self._inline_edit = (item, current, display, on_commit)
        self.blockSignals(True)
        try:
            item.setFlags(item.flags() | QtCore.Qt.ItemIsEditable)
            item.setText(0, current)
        finally:
            self.blockSignals(False)
        self.setCurrentItem(item, 0, QtCore.QItemSelectionModel.NoUpdate)
        self.editItem(item, 0)
        editor = self.indexWidget(self.indexFromItem(item, 0)) \
            or self.viewport().findChild(QtWidgets.QLineEdit)
        if editor is not None:
            # a field's own margins leave no room for the words in a row
            editor.setStyleSheet("padding: 0px 2px;")
        return True

    def closeEditor(self, editor: QtWidgets.QWidget,
                    hint: QtWidgets.QAbstractItemDelegate.EndEditHint) -> None:
        pending = getattr(self, "_inline_edit", None)
        super().closeEditor(editor, hint)
        if pending is None:
            return
        self._inline_edit = None
        item, raw_name, display_text, on_commit = pending
        cancelled = hint == QtWidgets.QAbstractItemDelegate.RevertModelCache
        try:
            new_text = item.text(0).strip() if not cancelled else ""
            self.blockSignals(True)
            try:
                item.setFlags(item.flags() & ~QtCore.Qt.ItemIsEditable)
                if cancelled or not new_text or new_text == raw_name:
                    item.setText(0, display_text)
            finally:
                self.blockSignals(False)
        except RuntimeError:
            # The tree was rebuilt while the editor was open.
            return
        if not cancelled and new_text and new_text != raw_name:
            on_commit(new_text)


class ModelBrowser(InlineRenameMixin, QtWidgets.QTreeWidget):
    """Feature tree with the usual right-click verbs."""

    feature_activated = QtCore.Signal(int)          # double-click -> edit
    feature_selected = QtCore.Signal(int)
    plane_activated = QtCore.Signal(str)            # new sketch on a plane
    delete_requested = QtCore.Signal(int)
    rename_requested = QtCore.Signal(int, str)
    # a solid by the name the part knows it by, and what to call it
    solid_rename_requested = QtCore.Signal(str, str)
    # the Flat Pattern: ("open" | "dxf" | "edit" | "suppress" | "delete",
    # the flat feature's index, or -1)
    flat_requested = QtCore.Signal(str, int)
    suppress_toggled = QtCore.Signal(int)
    suppress_rule_requested = QtCore.Signal(int)
    why_requested = QtCore.Signal(int)
    relationships_requested = QtCore.Signal(int)
    recognize_threads_requested = QtCore.Signal()
    # a derived part's link: "open", "suppress" or "break", its feature id
    derive_requested = QtCore.Signal(str, int)
    share_toggled = QtCore.Signal(int)
    plane_visibility_toggled = QtCore.Signal(str)
    planes_visibility_requested = QtCore.Signal(list, bool)
    # one click on a plane, axis, point or feature: (kind, id as text)
    item_clicked = QtCore.Signal(str, str)
    # "hide", "show", "others" or "all", and the body's name
    body_visibility_requested = QtCore.Signal(str, str)
    # what is picked in the tree now, (kind, id as text), or ("", "")
    picked_changed = QtCore.Signal(str, str)
    # what the pointer is over, the same way; ("", "") once it leaves
    hovered_changed = QtCore.Signal(str, str)
    sketch_on_plane_requested = QtCore.Signal(str)
    # a work plane's own actions: ("offset" or "redefine", its feature id)
    plane_action_requested = QtCore.Signal(str, int)
    # a model annotation's actions: ("text", "tolerance", "toggle" or
    # "delete", its id)
    annotation_requested = QtCore.Signal(str, int)
    move_requested = QtCore.Signal(int, int)
    reorder_requested = QtCore.Signal(int, int)     # feature id, new index
    rollback_requested = QtCore.Signal(object)      # index or None
    delete_below_requested = QtCore.Signal()
    # model states: (what to do, the state's name, a new name when renaming)
    model_state_requested = QtCore.Signal(str, str, str)
    visibility_toggled = QtCore.Signal(int)
    # the part itself, from its node at the top of the tree
    properties_requested = QtCore.Signal()
    open_location_requested = QtCore.Signal()
    create_drawing_requested = QtCore.Signal()
    open_drawing_requested = QtCore.Signal()
    move_file_requested = QtCore.Signal()
    copy_requested = QtCore.Signal()

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setHeaderHidden(True)
        self.setRootIsDecorated(True)
        self.setIndentation(14)
        self.setAlternatingRowColors(False)
        self.setSelectionMode(QtWidgets.QAbstractItemView.ExtendedSelection)
        self.setContextMenuPolicy(QtCore.Qt.CustomContextMenu)
        self.setExpandsOnDoubleClick(False)
        self._init_inline_rename()
        self.setIconSize(QtCore.QSize(16, 16))
        self.setUniformRowHeights(True)

        # dragging the End of Part marker rolls the model back; dragging a
        # feature reorders the tree
        self.setDragEnabled(True)
        self.setAcceptDrops(True)
        self.setDropIndicatorShown(True)
        self.setDragDropMode(QtWidgets.QAbstractItemView.InternalMove)

        self.customContextMenuRequested.connect(self._menu)
        self.itemDoubleClicked.connect(self._double_clicked)
        self.itemSelectionChanged.connect(self._selection_changed)
        self.itemClicked.connect(self._clicked)
        # the pointer passing over a row shows what it is, before a click
        self.setMouseTracking(True)
        self.itemEntered.connect(self._entered)
        self._hovered = ("", "")

        self._doc: Optional[Document] = None
        self._hidden_sketches: set = set()
        # consumed sketches start hidden, the way Inventor tucks a sketch
        # away under the feature that used it; these were shown again
        self._shown_sketches: set = set()
        self._expanded_state: Dict[str, bool] = {}
        # once rows are opened or closed by hand (or Collapse All), a
        # rebuild puts them back the way they were left
        self._user_folded = False
        self.itemExpanded.connect(self._folded_by_hand)
        self.itemCollapsed.connect(self._folded_by_hand)

    # ------------------------------------------------------------- building

    @staticmethod
    def _cached_body_volume(shape) -> Optional[float]:
        """Return cached volume in mm3 if already measured, else None.

        Avoids triggering expensive BRepGProp.VolumeProperties_s integration
        over dense B-spline bodies on every tree refresh.
        """
        if shape is None:
            return None
        try:
            parts = kernel._measured_pieces(shape)
            total = 0.0
            for part in parts:
                ans = kernel._measured(part, "volume")
                if ans is None:
                    return None
                total += ans[0]
            return total
        except Exception:
            return None

    def viewportEvent(self, event: QtCore.QEvent) -> bool:
        if event.type() == QtCore.QEvent.ToolTip and self._doc is not None:
            item = self.itemAt(event.pos())
            if item is not None and item.data(0, ROLE_KIND) == "body":
                tip = item.toolTip(0) or ""
                if " cm3" not in tip:
                    name = item.data(0, ROLE_ID)
                    body = next((b for b in getattr(self._doc, "bodies", [])
                                 if b.valid and b.name == name), None)
                    if body is not None:
                        label = (self._doc.solid_label(body.name)
                                 if hasattr(self._doc, "solid_label")
                                 else body.name)
                        try:
                            vol = kernel.volume_and_centre(body.shape)[0]
                            item.setToolTip(
                                0, "%s  -  %.3f cm3" % (label, vol / 1000.0))
                        except Exception:
                            item.setToolTip(0, label)
        return super().viewportEvent(event)

    def set_document(self, doc: Document) -> None:
        self._doc = doc
        self.refresh()

    def refresh(self) -> None:
        doc = self._doc
        if doc is None:
            return

        selected = self.selected_feature_ids()
        scroll = self.verticalScrollBar().value()
        if self._user_folded:
            self._remember_expansion()
        self.blockSignals(True)
        self.clear()

        root = QtWidgets.QTreeWidgetItem(self, [doc.title])
        root.setIcon(0, icons.icon("doc_part", 16))
        root.setData(0, ROLE_KIND, "root")
        font = root.font(0)
        font.setBold(True)
        root.setFont(0, font)

        # The Solid Bodies folder is there as soon as there is a body, one
        # or several, as in Inventor.  Shown only from two up, hiding one
        # body and deleting the other left a hidden body with no row to
        # show it again from.
        bodies = [b for b in getattr(doc, "bodies", []) if b.valid]
        if bodies:
            folder = QtWidgets.QTreeWidgetItem(
                root, [i18n.tr("Solid Bodies") + "(%d)" % len(bodies)])
            folder.setIcon(0, icons.icon("box", 16))
            folder.setData(0, ROLE_KIND, "bodies")
            folder.setForeground(0, QtGui.QBrush(QtGui.QColor(C.text_dim)))
            for body in bodies:
                label = (doc.solid_label(body.name)
                         if hasattr(doc, "solid_label") else body.name)
                item = QtWidgets.QTreeWidgetItem(folder, [label])
                item.setIcon(0, icons.icon("box", 16))
                item.setData(0, ROLE_KIND, "body")
                item.setData(0, ROLE_ID, body.name)
                self._mark_plane_visibility(
                    item, doc.body_visible(body.name)
                    if hasattr(doc, "body_visible") else True)
                vol = self._cached_body_volume(body.shape)
                if vol is not None:
                    item.setToolTip(
                        0, "%s  -  %.3f cm3" % (label, vol / 1000.0))
                else:
                    item.setToolTip(0, label)
                prints = getattr(doc, "print_areas", {}).get(body.name)
                if prints:
                    from ..core import printareas
                    item.setText(0, "%s (%s)" % (label,
                                                 printareas.text(prints)))
            folder.setExpanded(True)

        quilts = [q for q in getattr(doc, "quilts", None) or [] if q.valid]
        if quilts:
            folder = QtWidgets.QTreeWidgetItem(
                root, [i18n.tr("Surfaces") + "(%d)" % len(quilts)])
            folder.setIcon(0, icons.icon("surface_patch", 16))
            folder.setData(0, ROLE_KIND, "bodies")
            folder.setForeground(0, QtGui.QBrush(QtGui.QColor(C.text_dim)))
            for q in quilts:
                item = QtWidgets.QTreeWidgetItem(folder, [q.name])
                item.setIcon(0, icons.icon("surface_patch", 16))
                item.setData(0, ROLE_KIND, "body")
                item.setData(0, ROLE_ID, q.name)
                self._mark_plane_visibility(item, doc.body_visible(q.name))
            folder.setExpanded(True)

        self._add_model_states(root, doc)

        notes = getattr(doc, "annotations", None) or []
        if notes:
            folder = QtWidgets.QTreeWidgetItem(
                root, [i18n.tr("Annotations") + " (%d)" % len(notes)])
            folder.setIcon(0, icons.icon("dimension", 16))
            folder.setData(0, ROLE_KIND, "annotations")
            folder.setForeground(0, QtGui.QBrush(QtGui.QColor(C.text_dim)))
            for note in notes:
                shown = note.display or ""
                item = QtWidgets.QTreeWidgetItem(
                    folder, ["%s  %s" % (note.label(), shown)])
                item.setIcon(0, icons.icon(
                    {"hole": "an_hole", "frame": "an_fcf",
                     "datum": "an_datum"}.get(note.kind, "dimension"), 16))
                item.setData(0, ROLE_KIND, "annotation")
                item.setData(0, ROLE_ID, note.id)
                if note.lost:
                    item.setForeground(0, QtGui.QBrush(QtGui.QColor(C.error)))
                    item.setToolTip(0, i18n.tr(
                        "What it measured is gone from the model"))
                self._mark_plane_visibility(
                    item, not note.hidden and doc.annotations_visible)
            folder.setExpanded(False)

        origin = QtWidgets.QTreeWidgetItem(root, [i18n.tr("Origin")])
        origin.setIcon(0, icons.icon("plane", 16))
        origin.setData(0, ROLE_KIND, "origin")
        origin.setForeground(0, QtGui.QBrush(QtGui.QColor(C.text_dim)))
        for label, key in ORIGIN_PLANES:
            label = i18n.tr(label)
            item = QtWidgets.QTreeWidgetItem(origin, [label])
            item.setIcon(0, icons.icon("plane", 16))
            item.setData(0, ROLE_KIND, "plane")
            item.setData(0, ROLE_ID, key)
            self._mark_plane_visibility(item, doc.plane_visible(key))
            item.setToolTip(0, "Double-click to start a sketch on %s\n"
                               "Right-click to show or hide it" % label)
        for label, key in ORIGIN_AXES:
            label = i18n.tr(label)
            item = QtWidgets.QTreeWidgetItem(origin, [label])
            item.setIcon(0, icons.icon("axis", 16))
            item.setData(0, ROLE_KIND, "axis")
            item.setData(0, ROLE_ID, key)
            item.setToolTip(0, "While sketching, Project Geometry and a "
                               "click here bring the %s onto the sketch"
                               % label)
        centre = QtWidgets.QTreeWidgetItem(origin, [i18n.tr("Center Point")])
        centre.setIcon(0, icons.icon("point", 16))
        centre.setData(0, ROLE_KIND, "origin_point")
        centre.setData(0, ROLE_ID, "O")

        rollback = doc.rollback_index
        end: Optional[QtWidgets.QTreeWidgetItem] = None

        def add_end_marker() -> QtWidgets.QTreeWidgetItem:
            marker = QtWidgets.QTreeWidgetItem(root, [i18n.tr("End of Part")])
            marker.setIcon(0, icons.icon("rollback", 16))
            marker.setData(0, ROLE_KIND, "end")
            marker.setForeground(0, QtGui.QBrush(QtGui.QColor(C.accent)))
            f = marker.font(0)
            f.setBold(True)
            marker.setFont(0, f)
            marker.setToolTip(0, "Drag this marker to roll the model back "
                                 "to any point in the tree")
            return marker

        consumers = self._consumers(doc)

        # the two folders, made only when grouping and there is something
        # to go in them, in that order, straight after Origin
        folders: Dict[str, QtWidgets.QTreeWidgetItem] = {}
        if grouping():
            loose = [f for f in doc.features
                     if consumers.get(f.id) is None or self.is_shared(f)]
            for key, label, icon, test in (
                    ("sketches", "Sketches", "sketch",
                     lambda f: isinstance(f, SketchFeature)),
                    ("work", "Work Features", "plane",
                     lambda f: f.type_name in WORK_TYPES)):
                if any(test(f) for f in loose):
                    folder = QtWidgets.QTreeWidgetItem(root, [i18n.tr(label)])
                    folder.setIcon(0, icons.icon(icon, 16))
                    folder.setData(0, ROLE_KIND, "group_" + key)
                    folder.setForeground(0, QtGui.QBrush(QtGui.QColor(
                        C.text_dim)))
                    folder.setToolTip(0, "Grouped: right-click and untick "
                                         "Group Sketches and Work Features "
                                         "to see them in the history again")
                    folders[key] = folder

        def group_of(feature):
            if not folders:
                return None
            if isinstance(feature, SketchFeature):
                return folders.get("sketches")
            if feature.type_name in WORK_TYPES:
                return folders.get("work")
            return None

        def add_feature_item(parent, feature, index: int, as_shared: bool):
            item = QtWidgets.QTreeWidgetItem(parent, [feature.name])
            icon = ("sketch_shared"
                    if as_shared and isinstance(feature, SketchFeature)
                    else feature.icon)
            sketch = getattr(feature, "sketch", None) \
                if isinstance(feature, SketchFeature) else None
            pinned = (sketch is not None and getattr(
                sketch, "solve_message", "") == "fully constrained")
            # and a grounded work point its pin too (GitHub #59)
            pinned = pinned or (feature.type_name == "workpoint"
                                and getattr(feature, "mode", "") ==
                                "grounded")
            # a fully constrained sketch wears a pin, as in Inventor
            item.setIcon(0, icons.pinned(icon, 16) if pinned
                         else icons.icon(icon, 16))
            item.setData(0, ROLE_ID, feature.id)
            item.setData(0, ROLE_KIND, "feature")
            item.setData(0, ROLE_INDEX, index)
            item.setData(0, ROLE_SHARED, as_shared)
            item.setToolTip(0, feature.summary() + (
                "\nFully constrained" if pinned else ""))

            rolled_back = rollback is not None and index >= rollback
            if feature.error:
                item.setForeground(0, QtGui.QBrush(QtGui.QColor(C.error)))
                item.setToolTip(0, "%s\n\n%s" % (feature.summary(),
                                                 feature.error))
                item.setText(0, feature.name + "   !")
            elif feature.suppressed:
                item.setForeground(0, QtGui.QBrush(QtGui.QColor(C.tree_faint)))
                f = item.font(0)
                f.setItalic(True)
                item.setFont(0, f)
            elif rolled_back:
                item.setForeground(0, QtGui.QBrush(QtGui.QColor(C.tree_hidden)))
            elif as_shared:
                item.setForeground(0, QtGui.QBrush(QtGui.QColor(C.ok)))
                item.setToolTip(0, "%s\n\nShared sketch - available to any "
                                   "feature in the tree." % feature.summary())
            elif isinstance(feature, SketchFeature):
                item.setForeground(0, QtGui.QBrush(QtGui.QColor(C.text_dim)))
            if getattr(feature, "intent", ""):
                # what it is for, as whoever made it wrote it down
                item.setToolTip(0, "%s\n\nWhy: %s" % (item.toolTip(0),
                                                     feature.intent))

            from ..core.features import UCSFeature, WorkPlaneFeature
            if (isinstance(feature, UCSFeature) and not feature.error
                    and not feature.suppressed and not rolled_back):
                self._add_ucs_items(item, feature)
            if (isinstance(feature, (WorkPlaneFeature, UCSFeature))
                    and not feature.error and not feature.suppressed
                    and not rolled_back):
                self._mark_plane_visibility(item,
                                            doc.plane_visible(feature.name))
            if (isinstance(feature, SketchFeature)
                    and feature.id in self._hidden_sketches
                    and consumers.get(feature.id) is None):
                item.setForeground(0, QtGui.QBrush(QtGui.QColor(C.tree_hidden)))
                item.setIcon(0, self._dimmed_icon(item.icon(0)))
            return item

        for index, feature in enumerate(doc.features):
            consumed_by = consumers.get(feature.id)

            # The marker goes in at the first feature past it, whatever
            # that feature is.  It used to wait for a row of its own at
            # exactly that index, and the feature there is often a sketch
            # tucked under the extrude that used it, with no row at the
            # top: the marker then never found its place and landed at
            # the very bottom, with the model rolled back above it.
            if rollback is not None and end is None and index >= rollback:
                end = add_end_marker()

            # A consumed sketch lives under the feature that used it. It only
            # keeps a top-level row as well when it has been shared.
            if consumed_by is not None:
                if self.is_shared(feature):
                    add_feature_item(group_of(feature) or root, feature,
                                     index, as_shared=True)
                continue

            item = add_feature_item(group_of(feature) or root, feature, index,
                                    as_shared=False)

            for child_index, child in self._consumed_by(doc, consumers,
                                                        feature.id):
                add_feature_item(item, child, child_index, as_shared=False)
            if feature.type_name == "derive" and feature.source:
                # the part it comes from, under it as a sketch is under the
                # extrude it made: there to be opened and changed
                base = QtWidgets.QTreeWidgetItem(item, [feature.source_name])
                base.setIcon(0, icons.icon("doc_part", 16))
                base.setData(0, ROLE_KIND, "derive_source")
                base.setData(0, ROLE_ID, feature.id)
                base.setToolTip(0, "Double-click to open the part this body "
                                   "comes from; it follows once that is saved")
            if item.childCount():
                item.setExpanded(False)

        if end is None:
            end = add_end_marker()

        # Inventor's second tree: the Flat Pattern, after the folded part,
        # with the features of its own under it
        sheet = getattr(doc, "sheet_metal", None)
        if sheet is not None:
            flat = QtWidgets.QTreeWidgetItem(root, [i18n.tr("Flat Pattern")])
            flat.setIcon(0, icons.icon("sm_flat", 16))
            flat.setData(0, ROLE_KIND, "flat")
            flat.setToolTip(0, "Double-click to lay the part flat and add "
                               "the flat pattern's own features")
            for index, feature in enumerate(sheet.flat_features):
                child = QtWidgets.QTreeWidgetItem(flat, [feature.name])
                child.setIcon(0, icons.icon("sm_perforation", 16))
                child.setData(0, ROLE_KIND, "flat_feature")
                child.setData(0, ROLE_ID, index)
                if feature.error:
                    child.setForeground(0, QtGui.QBrush(QtGui.QColor(
                        C.error)))
                    child.setText(0, feature.name + "   !")
                    child.setToolTip(0, feature.error)
                elif feature.suppressed:
                    child.setForeground(0, QtGui.QBrush(QtGui.QColor(
                        C.tree_faint)))
            flat.setExpanded(True)

        self.expandItem(root)
        if self._user_folded:
            for item in self._iter_items():
                was = self._expanded_state.get(self._path(item))
                if was is not None and item.childCount():
                    item.setExpanded(was)
        self.blockSignals(False)

        self.select_features(selected)
        self.verticalScrollBar().setValue(scroll)

    @staticmethod
    def _dimmed_icon(icon: QtGui.QIcon, size: int = 16) -> QtGui.QIcon:
        """Grayscale, faded version of a tree icon for hidden objects."""
        pix = icon.pixmap(size, size)
        if pix.isNull():
            return icon
        gray = pix.toImage().convertToFormat(QtGui.QImage.Format_ARGB32)
        for y in range(gray.height()):
            for x in range(gray.width()):
                col = gray.pixelColor(x, y)
                if col.alpha():
                    lum = int(0.299 * col.red() + 0.587 * col.green()
                              + 0.114 * col.blue())
                    col.setRgb(lum, lum, lum, int(col.alpha() * 0.45))
                    gray.setPixelColor(x, y, col)
        return QtGui.QIcon(QtGui.QPixmap.fromImage(gray))

    @classmethod
    def _mark_plane_visibility(cls, item: QtWidgets.QTreeWidgetItem,
                               visible: bool) -> None:
        """Dim a tree row's text and icon when it is hidden."""
        item.setData(0, ROLE_VISIBLE, visible)
        if visible:
            item.setForeground(0, QtGui.QBrush(QtGui.QColor(C.text)))
        else:
            item.setForeground(0, QtGui.QBrush(QtGui.QColor(C.tree_hidden)))
            item.setIcon(0, cls._dimmed_icon(item.icon(0)))

    # ------------------------------------------------------- sketch nesting

    @staticmethod
    def _consumers(doc: Document) -> Dict[int, int]:
        """sketch feature id -> id of the first feature that consumes it."""
        sketch_ids = {f.id for f in doc.sketch_features()
                      + doc.curve_features()}
        out: Dict[int, int] = {}
        for feature in doc.features:
            if isinstance(feature, SketchFeature):
                continue
            for dependency in feature.depends_on():
                if dependency in sketch_ids and dependency not in out:
                    out[dependency] = feature.id
        return out

    @staticmethod
    def _consumed_by(doc: Document, consumers: Dict[int, int],
                     feature_id: int) -> List[Tuple[int, Feature]]:
        """(document index, sketch) pairs nested under ``feature_id``."""
        out = []
        for index, feature in enumerate(doc.features):
            if consumers.get(feature.id) == feature_id:
                out.append((index, feature))
        return out

    def is_shared(self, feature: Feature,
                  doc: Optional[Document] = None) -> bool:
        """A sketch is shared when flagged, or when two features want it."""
        doc = doc or self._doc
        if doc is None or not (isinstance(feature, SketchFeature)
                               or feature.type_name == "sketch3d"):
            return False
        if getattr(feature, "shared", False):
            return True
        users = sum(1 for f in doc.features
                    if not isinstance(f, SketchFeature)
                    and feature.id in f.depends_on())
        return users > 1

    # ------------------------------------------------------------ selection

    def selected_feature_ids(self) -> List[int]:
        out = []
        for item in self.selectedItems():
            if item.data(0, ROLE_KIND) == "feature":
                out.append(int(item.data(0, ROLE_ID)))
        return out

    def select_features(self, ids: List[int], show: bool = False) -> None:
        """Mark features' rows; ``show`` brings the last of them in sight,
        opening what it is folded into."""
        if not ids:
            return
        self.blockSignals(True)
        self.clearSelection()
        for item in self._iter_items():
            if (item.data(0, ROLE_KIND) == "feature"
                    and item.data(0, ROLE_ID) in ids):
                item.setSelected(True)
                if show:
                    self.scrollToItem(item)
        self.blockSignals(False)

    # -- the row lit up from the model -----------------------------------

    def light_row(self, kind: str, key) -> None:
        """Light up the row of what the pointer is over on the model, in
        the colour the model lights it, and scroll to it (GitHub #31)."""
        old = getattr(self, "_lit_item", None)
        if old is not None:
            try:
                brush, font = getattr(self, "_lit_was", (None, None))
                old.setForeground(0, brush if brush is not None
                                  else QtGui.QBrush())
                if font is not None:
                    old.setFont(0, font)
            except RuntimeError:
                pass                 # the tree was rebuilt under it
        self._lit_item = None
        if not kind:
            return
        for item in self._iter_items():
            if item.data(0, ROLE_KIND) == kind \
                    and str(item.data(0, ROLE_ID)) == str(key):
                # in the blue the model lights it, and bold: the theme
                # paints the rows' backgrounds over any colour put there
                self._lit_was = (item.foreground(0), item.font(0))
                item.setForeground(0, QtGui.QBrush(QtGui.QColor("#0d59ff")))
                font = QtGui.QFont(item.font(0))
                font.setBold(True)
                item.setFont(0, font)
                self._lit_item = item
                # the tree used to scroll to what the pointer is over,
                # and jumped about as the pointer crossed the model; it
                # lights the row and leaves the scrolling to the user
                if FOLLOW_HOVER_SCROLL:
                    self.scrollToItem(item)
                return

    def _path(self, item) -> str:
        """A row's place in the tree, by the names down to it: the same
        row after a rebuild has the same path."""
        names = []
        while item is not None:
            names.append("%s|%s" % (item.data(0, ROLE_KIND),
                                    item.data(0, ROLE_ID)
                                    if item.data(0, ROLE_ID) is not None
                                    else item.text(0)))
            item = item.parent()
        return "/".join(reversed(names))

    def _remember_expansion(self) -> None:
        for item in self._iter_items():
            if item.childCount():
                self._expanded_state[self._path(item)] = item.isExpanded()

    def _folded_by_hand(self, _item=None) -> None:
        if not self.signalsBlocked():
            self._user_folded = True

    def _keep_folding(self, _open: bool) -> None:
        self._user_folded = True
        self._remember_expansion()

    def _iter_items(self):
        it = QtWidgets.QTreeWidgetItemIterator(self)
        while it.value():
            yield it.value()
            it += 1

    def _entered(self, item: QtWidgets.QTreeWidgetItem, _col: int) -> None:
        self._set_hovered((str(item.data(0, ROLE_KIND) or ""),
                           str(item.data(0, ROLE_ID) or ""))
                          if item is not None else ("", ""))

    def _set_hovered(self, hovered) -> None:
        if hovered != self._hovered:
            self._hovered = hovered
            self.hovered_changed.emit(*hovered)

    def leaveEvent(self, event) -> None:
        self._set_hovered(("", ""))
        super().leaveEvent(event)

    def mouseMoveEvent(self, event) -> None:
        # over empty space below the rows, nothing is hovered
        if self.itemAt(event.position().toPoint()) is None:
            self._set_hovered(("", ""))
        super().mouseMoveEvent(event)

    def _print_as_menu(self, menu, name: str) -> None:
        """Prints As: plastic, or an area the slicer reads."""
        from ..core import printareas
        held = getattr(self._doc, "print_areas", {}).get(name, {})
        sub = menu.addMenu(i18n.tr("Prints As"))
        for key, label in printareas.KINDS:
            act = sub.addAction(i18n.tr(label))
            act.setCheckable(True)
            act.setChecked(held.get("as", "") == key)
            act.triggered.connect(
                lambda _=False, k=key: self.body_visibility_requested.emit(
                    "print:" + k, name))

    def _add_ucs_items(self, row, feature) -> None:
        """A UCS's own planes, axes and centre point under it, as Origin
        has the part's: each to sketch on, turn about or pick."""
        from ..core.features import UCS_AXES, UCS_PLANES
        for keys, icon, kind in ((UCS_PLANES, "plane", "plane"),
                                 (UCS_AXES, "axis", "axis"),
                                 ((("O", ""),), "point", "ucs_point")):
            for key, _label in keys:
                name = feature.member(key)
                item = QtWidgets.QTreeWidgetItem(row, [name])
                item.setIcon(0, icons.icon(icon, 16))
                item.setData(0, ROLE_KIND, kind)
                item.setData(0, ROLE_ID, name)
                if kind == "plane":
                    self._mark_plane_visibility(
                        item, self._doc.plane_visible(name))
                    item.setToolTip(0, "Double-click to start a sketch on "
                                       "%s\nRight-click to show or hide it"
                                    % name)
        row.setExpanded(False)

    def _clicked(self, item: QtWidgets.QTreeWidgetItem, _col: int) -> None:
        kind = item.data(0, ROLE_KIND)
        if kind in ("plane", "axis", "origin_point", "ucs_point", "feature",
                    "body"):
            self.item_clicked.emit(str(kind), str(item.data(0, ROLE_ID)))

    def _selection_changed(self) -> None:
        ids = self.selected_feature_ids()
        if ids:
            self.feature_selected.emit(ids[0])
        items = self.selectedItems()
        item = items[0] if items else None
        if item is None:
            self.picked_changed.emit("", "")
        else:
            self.picked_changed.emit(str(item.data(0, ROLE_KIND) or ""),
                                     str(item.data(0, ROLE_ID) or ""))

    # which sketches are hidden or shown by hand: the part's own record,
    # saved with it, so an assembly shows what the part does
    @property
    def _hidden_sketches(self) -> set:
        doc = getattr(self, "_doc", None)
        if doc is not None and hasattr(doc, "hidden_sketches"):
            return doc.hidden_sketches
        return self.__dict__.setdefault("_hidden_fallback", set())

    @_hidden_sketches.setter
    def _hidden_sketches(self, value) -> None:
        doc = getattr(self, "_doc", None)
        if doc is not None and hasattr(doc, "hidden_sketches"):
            doc.hidden_sketches = set(value)
        else:
            self.__dict__["_hidden_fallback"] = set(value)

    @property
    def _shown_sketches(self) -> set:
        doc = getattr(self, "_doc", None)
        if doc is not None and hasattr(doc, "shown_sketches"):
            return doc.shown_sketches
        return self.__dict__.setdefault("_shown_fallback", set())

    @_shown_sketches.setter
    def _shown_sketches(self, value) -> None:
        doc = getattr(self, "_doc", None)
        if doc is not None and hasattr(doc, "shown_sketches"):
            doc.shown_sketches = set(value)
        else:
            self.__dict__["_shown_fallback"] = set(value)

    def is_sketch_hidden(self, feature_id: int,
                         doc: Optional[Document] = None) -> bool:
        """Hidden by hand, or used by a feature and not shown again.

        A shared sketch stays visible: sharing is how you say a sketch is
        still wanted on its own.
        """
        doc = doc or self._doc
        if doc is not None and hasattr(doc, "sketch_visible"):
            return not doc.sketch_visible(feature_id)
        if feature_id in self._hidden_sketches:
            return True
        if feature_id in self._shown_sketches:
            return False
        if doc is None or feature_id not in self._consumers(doc):
            return False
        feature = doc.feature(feature_id)
        return not self.is_shared(feature, doc)

    def show_construction(self, feature_id: int, on: bool) -> None:
        """A hidden sketch's construction lines kept on screen, or not."""
        held = self._doc.shown_construction
        (held.add if on else held.discard)(feature_id)
        self._doc.modified = True
        self.visibility_toggled.emit(feature_id)

    def toggle_sketch_visibility(self, feature_id: int) -> None:
        if self.is_sketch_hidden(feature_id):
            self._hidden_sketches.discard(feature_id)
            self._shown_sketches.add(feature_id)
        else:
            self._hidden_sketches.add(feature_id)
            self._shown_sketches.discard(feature_id)
        if self._doc is not None and hasattr(self._doc, "modified"):
            self._doc.modified = True
        self.refresh()
        self.visibility_toggled.emit(feature_id)

    # ------------------------------------------------------------- commands

    def _double_clicked(self, item: QtWidgets.QTreeWidgetItem, _col: int) -> None:
        kind = item.data(0, ROLE_KIND)
        if kind == "feature":
            from ..core.features import WorkPlaneFeature

            fid = int(item.data(0, ROLE_ID))
            feature = self._doc.feature(fid) if self._doc else None
            # a plane is something you sketch on, so that is what opening it
            # should do; redefining it lives on the right-click menu
            if isinstance(feature, WorkPlaneFeature):
                self.sketch_on_plane_requested.emit(feature.name)
            else:
                self.feature_activated.emit(fid)
        elif kind == "derive_source":
            self.derive_requested.emit("open", int(item.data(0, ROLE_ID)))
        elif kind == "plane":
            self.plane_activated.emit(str(item.data(0, ROLE_ID)))
        elif kind == "annotation":
            self.annotation_requested.emit("text", int(item.data(0, ROLE_ID)))
        elif kind == "end":
            self.rollback_requested.emit(None)
        elif kind == "flat":
            self.flat_requested.emit("open", -1)
        elif kind == "flat_feature":
            self.flat_requested.emit("edit", int(item.data(0, ROLE_ID)))
        elif kind == "state":
            self.model_state_requested.emit(
                "activate", str(item.data(0, ROLE_ID)), "")

    def _add_model_states(self, root, doc) -> None:
        """The Model States folder, at the top of the tree as in Inventor."""
        states = getattr(doc, "model_states", None)
        if states is None:
            return
        folder = QtWidgets.QTreeWidgetItem(
            root, [i18n.tr("Model States") + ": %s" % states.active])
        folder.setIcon(0, icons.icon("params", 16))
        folder.setData(0, ROLE_KIND, "states")
        folder.setForeground(0, QtGui.QBrush(QtGui.QColor(C.text_dim)))
        folder.setToolTip(0, "Variations of this part. Double-click one to "
                             "make it the part; right-click for more.")
        for name in states.names():
            item = QtWidgets.QTreeWidgetItem(folder, [name])
            item.setIcon(0, icons.icon("params", 16))
            item.setData(0, ROLE_KIND, "state")
            item.setData(0, ROLE_ID, name)
            if name == states.active:
                f = item.font(0)
                f.setBold(True)
                item.setFont(0, f)
                item.setText(0, "%s  (active)" % name)
        folder.setExpanded(len(states) > 1)

    def _menu(self, pos: QtCore.QPoint) -> None:
        menu = self.menu_for(self.itemAt(pos)) or QtWidgets.QMenu(self)
        self.add_group_action(menu)
        show_tree_menu(menu, self, pos)

    def add_group_action(self, menu: QtWidgets.QMenu) -> QtGui.QAction:
        """The tick for Group Sketches and Work Features, at the menu's
        foot."""
        if menu.actions():
            menu.addSeparator()
        act = menu.addAction("Group Sketches and Work Features")
        act.setCheckable(True)
        act.setChecked(grouping())
        act.toggled.connect(self.set_grouped)
        return act

    def set_grouped(self, on: bool) -> None:
        set_grouping(on)
        self.refresh()

    def menu_for(self, item) -> Optional[QtWidgets.QMenu]:
        """The right-click menu for a tree item, or None if it has none.

        Built apart from showing it, so what somebody gets can be read
        back without putting a menu on screen.
        """
        if item is None or self._doc is None:
            return None
        kind = item.data(0, ROLE_KIND)
        menu = QtWidgets.QMenu(self)

        if kind == "derive_source":
            fid = int(item.data(0, ROLE_ID))
            menu.addAction(
                icons.icon("open", 16), "Open Base Component"
            ).triggered.connect(
                lambda: self.derive_requested.emit("open", fid))
            return menu

        if kind in ("states", "state"):
            name = str(item.data(0, ROLE_ID) or "")
            states = self._doc.model_states
            if kind == "state":
                act = menu.addAction("Activate")
                act.setEnabled(name != states.active)
                act.triggered.connect(lambda: self.model_state_requested.emit(
                    "activate", name, ""))
                copy = menu.addAction("Copy")
                copy.triggered.connect(lambda: self.model_state_requested.emit(
                    "copy", name, ""))
                self.add_rename_action(
                    menu, lambda: self._rename_state(name, item),
                    enabled=name != "Primary")
                menu.addSeparator()
                delete = menu.addAction(icons.icon("delete", 16), "Delete")
                delete.setEnabled(name != "Primary")
                delete.triggered.connect(
                    lambda: self.model_state_requested.emit(
                        "delete", name, ""))
            else:
                new = menu.addAction("New Model State")
                new.triggered.connect(lambda: self.model_state_requested.emit(
                    "new", "", ""))
            return menu

        if kind == "annotation":
            aid = int(item.data(0, ROLE_ID))
            note = next((a for a in getattr(self._doc, "annotations", [])
                         if a.id == aid), None)
            boxed = note is not None and note.kind in ("frame", "datum")
            menu.addAction("Edit..." if boxed else "Edit Text..."
                           ).triggered.connect(
                lambda: self.annotation_requested.emit("text", aid))
            if not boxed:
                menu.addAction("Tolerance...").triggered.connect(
                    lambda: self.annotation_requested.emit(
                        "tolerance", aid))
            menu.addAction("Show" if note is not None and note.hidden
                           else "Hide").triggered.connect(
                lambda: self.annotation_requested.emit("toggle", aid))
            menu.addSeparator()
            menu.addAction(icons.icon("delete", 16), "Delete").triggered.connect(
                lambda: self.annotation_requested.emit("delete", aid))
            return menu

        if kind == "flat":
            menu.addAction(icons.icon("sm_flat", 16), "Edit Flat Pattern"
                           ).triggered.connect(
                lambda: self.flat_requested.emit("open", -1))
            menu.addAction(icons.icon("export_dxf", 16), "Save Copy As DXF..."
                           ).triggered.connect(
                lambda: self.flat_requested.emit("dxf", -1))
            return menu
        if kind == "flat_feature":
            index = int(item.data(0, ROLE_ID))
            features = self._doc.sheet_metal.flat_features
            feature = features[index] if index < len(features) else None
            menu.addAction("Edit Feature").triggered.connect(
                lambda: self.flat_requested.emit("edit", index))
            menu.addAction("Unsuppress" if feature is not None
                           and feature.suppressed else "Suppress"
                           ).triggered.connect(
                lambda: self.flat_requested.emit("suppress", index))
            menu.addSeparator()
            menu.addAction(icons.icon("delete", 16), "Delete"
                           ).triggered.connect(
                lambda: self.flat_requested.emit("delete", index))
            return menu

        if kind == "body":
            name = str(item.data(0, ROLE_ID))
            shown = self._doc.body_visible(name)
            vis = menu.addAction(icons.icon("hide", 16),
                                 "Hide" if shown else "Show")
            self._set_visibility_shortcut(vis)
            vis.triggered.connect(
                lambda: self.body_visibility_requested.emit(
                    "hide" if shown else "show", name))
            others = menu.addAction("Hide Others")
            others.setEnabled(len(self._doc.bodies) + len(
                getattr(self._doc, "quilts", None) or []) > 1)
            others.triggered.connect(
                lambda: self.body_visibility_requested.emit("others", name))
            every = menu.addAction("Show All")
            every.setEnabled(bool(self._doc.hidden_bodies))
            every.triggered.connect(
                lambda: self.body_visibility_requested.emit("all", name))
            if any(q.name == name for q in
                   getattr(self._doc, "quilts", None) or []):
                return menu             # a surface is not printed or cut
            menu.addSeparator()
            self._print_as_menu(menu, name)
            self.add_rename_action(
                menu, lambda: self._rename_solid(name, item))
            return menu

        if kind == "plane":
            key = str(item.data(0, ROLE_ID))
            act = menu.addAction(icons.icon("sketch", 16), "New Sketch")
            act.triggered.connect(lambda: self.plane_activated.emit(key))
            menu.addSeparator()
            self._add_visibility_action(menu, key)

        elif kind == "feature":
            fid = int(item.data(0, ROLE_ID))
            feature = self._doc.feature(fid)
            if feature is None:
                return None

            from ..core.features import UCSFeature, WorkPlaneFeature

            if isinstance(feature, UCSFeature):
                self._add_visibility_action(menu, feature.name)
                again = menu.addAction(icons.icon("redefine", 16),
                                       "Redefine")
                again.setToolTip("Pick its origin, X and Y again")
                again.triggered.connect(
                    lambda: self.plane_action_requested.emit("ucs", fid))
                menu.addSeparator()
            if isinstance(feature, WorkPlaneFeature):
                sketch_on = menu.addAction(icons.icon("sketch", 16),
                                           "New Sketch")
                sketch_on.triggered.connect(
                    lambda: self.sketch_on_plane_requested.emit(feature.name))
                menu.addSeparator()
                self._add_visibility_action(menu, feature.name)
                menu.addSeparator()
                edit = menu.addAction(icons.icon("edit", 16), "Edit Plane")
                edit.triggered.connect(lambda: self.feature_activated.emit(fid))
                offset = menu.addAction("Edit Offset...")
                offset.triggered.connect(
                    lambda: self.plane_action_requested.emit("offset", fid))
                redefine = menu.addAction(icons.icon("redefine", 16),
                                          "Redefine")
                redefine.setToolTip("Pick what the plane is made from again: "
                                    "a face, lines, points")
                redefine.triggered.connect(
                    lambda: self.plane_action_requested.emit("redefine", fid))
            else:
                edit = menu.addAction(icons.icon("edit", 16), "Edit Feature")
                edit.triggered.connect(lambda: self.feature_activated.emit(fid))

            if isinstance(feature, SketchFeature) \
                    or feature.type_name == "sketch3d":
                vis = menu.addAction(
                    icons.icon("sketch", 16),
                    "Show Sketch" if self.is_sketch_hidden(fid)
                    else "Hide Sketch")
                self._set_visibility_shortcut(vis)
                vis.triggered.connect(lambda: self.toggle_sketch_visibility(fid))
                if isinstance(feature, SketchFeature) and any(
                        e.construction
                        for e in feature.sketch.entities.values()):
                    lines = menu.addAction("Show Construction Lines")
                    lines.setCheckable(True)
                    lines.setToolTip("Keep this sketch's construction lines "
                                     "on screen when the sketch is hidden")
                    lines.setChecked(fid in self._doc.shown_construction)
                    lines.toggled.connect(
                        lambda on: self.show_construction(fid, on))

                consumed = fid in self._consumers(self._doc)
                share = menu.addAction(
                    icons.icon("sketch_shared", 16),
                    "Unshare Sketch" if feature.shared else "Share Sketch")
                share.setEnabled(consumed or feature.shared)
                share.setToolTip(
                    "A shared sketch stays visible at the top of the tree so "
                    "other features can use it too.")
                share.triggered.connect(lambda: self.share_toggled.emit(fid))

                redefine = menu.addAction(icons.icon("redefine", 16),
                                          "Redefine")
                redefine.setToolTip("Move the sketch to another plane or "
                                    "face; what is built on it follows")
                redefine.triggered.connect(
                    lambda: self.plane_action_requested.emit(
                        "redefine_sketch", fid))

            self.add_rename_action(
                menu, lambda: self._rename(fid, feature.name, item))

            menu.addSeparator()
            label = "Unsuppress" if feature.suppressed else "Suppress"
            sup = menu.addAction(icons.icon("suppress", 16), label)
            sup.triggered.connect(lambda: self.suppress_toggled.emit(fid))
            rule = menu.addAction("Suppress If...")
            rule.setToolTip("Leave it out while a condition on the "
                            "parameters holds: w < 100")
            if getattr(feature, "suppress_if", ""):
                rule.setText("Suppress If %s..." % feature.suppress_if)
            rule.triggered.connect(lambda: self.suppress_rule_requested.emit(
                fid))
            why = menu.addAction(icons.icon("why", 16), "Why...")
            why.setToolTip("What it is there for, for whoever changes it "
                           "next")
            why.triggered.connect(lambda: self.why_requested.emit(fid))

            if feature.type_name in ("import", "stored_body"):
                read = menu.addAction(icons.icon("thread", 16),
                                      "Recognize Threads...")
                read.setToolTip("Turn the threads modelled in this body "
                                "into Thread features")
                read.triggered.connect(
                    self.recognize_threads_requested.emit)

            if feature.type_name == "derive" and feature.source:
                menu.addSeparator()
                menu.addAction(
                    icons.icon("open", 16), "Open Base Component"
                ).triggered.connect(
                    lambda: self.derive_requested.emit("open", fid))
                held = menu.addAction(
                    "Unsuppress Link with Base Component" if feature.held
                    else "Suppress Link with Base Component")
                held.setToolTip("Leave the body as it is while the part it "
                                "comes from changes")
                held.triggered.connect(
                    lambda: self.derive_requested.emit("suppress", fid))
                menu.addAction(
                    "Break Link with Base Component").triggered.connect(
                    lambda: self.derive_requested.emit("break", fid))
                menu.addSeparator()

            related = menu.addAction(icons.icon("projects", 16),
                                     "Relationships...")
            related.setToolTip("Its parents and children, and what "
                               "deleting or changing it would do")
            related.triggered.connect(
                lambda: self.relationships_requested.emit(fid))

            index = self._doc.index_of(fid)
            roll = menu.addAction(icons.icon("rollback", 16), "Roll to Here")
            roll.triggered.connect(
                lambda: self.rollback_requested.emit(index))
            if self._doc.rollback_index is not None:
                back = menu.addAction("Roll to End")
                back.triggered.connect(lambda: self.rollback_requested.emit(None))

            menu.addSeparator()
            up = menu.addAction("Move Up")
            up.setEnabled(index > 0)
            up.triggered.connect(lambda: self.move_requested.emit(fid, -1))
            down = menu.addAction("Move Down")
            down.setEnabled(index < len(self._doc.features) - 1)
            down.triggered.connect(lambda: self.move_requested.emit(fid, 1))

            menu.addSeparator()
            dele = menu.addAction(icons.icon("delete", 16), "Delete")
            dele.triggered.connect(lambda: self.delete_requested.emit(fid))

        elif kind == "end":
            act = menu.addAction(icons.icon("rollback", 16), "Roll to End")
            act.triggered.connect(lambda: self.rollback_requested.emit(None))
            rolled = self._doc.rollback_index
            menu.addSeparator()
            drop = menu.addAction(icons.icon("delete_below", 16),
                                  "Delete All Features Below")
            drop.setEnabled(rolled is not None
                            and rolled < len(self._doc.features))
            drop.triggered.connect(self.delete_below_requested.emit)
        elif kind == "root":
            add_drawing_actions(menu, self._doc,
                                "Create Drawing from Part",
                                self.create_drawing_requested.emit,
                                self.open_drawing_requested.emit)
            add_file_actions(menu, self._doc,
                             self.properties_requested.emit,
                             self.open_location_requested.emit,
                             self.copy_requested.emit,
                             self.move_file_requested.emit)
        else:
            return None

        return menu

    def selected_plane_names(self) -> List[str]:
        """Origin planes and work planes currently selected in the tree."""
        if self._doc is None:
            return []
        from ..core.features import UCSFeature, WorkPlaneFeature
        names: List[str] = []
        seen = set()
        for item in self.selectedItems():
            kind = item.data(0, ROLE_KIND)
            name = None
            if kind == "plane":
                name = str(item.data(0, ROLE_ID))
            elif kind == "feature":
                feat = self._doc.feature(int(item.data(0, ROLE_ID)))
                if isinstance(feat, (WorkPlaneFeature, UCSFeature)):
                    name = feat.name
            if name and name not in seen:
                seen.add(name)
                names.append(name)
        return names

    @staticmethod
    def _set_visibility_shortcut(action: QtGui.QAction) -> None:
        """Show the configured visibility shortcut (Alt+V) on the menu row.

        Qt hides QAction shortcuts inside context menus unless
        shortcutVisibleInContextMenu is turned on explicitly.
        """
        from . import shortcuts
        keys = shortcuts.effective().get("visibility", "")
        if keys:
            action.setShortcut(QtGui.QKeySequence(keys))
            action.setShortcutVisibleInContextMenu(True)

    def _add_visibility_action(self, menu: QtWidgets.QMenu, name: str) -> None:
        """A checkable Visible entry - the tick shows the current state."""
        if self._doc is None:
            return
        action = menu.addAction("Visible")
        action.setCheckable(True)
        visible = self._doc.plane_visible(name)
        action.setChecked(visible)
        self._set_visibility_shortcut(action)
        selected = self.selected_plane_names()
        if name in selected and len(selected) > 1:
            target = not visible
            action.triggered.connect(
                lambda: self.planes_visibility_requested.emit(selected, target))
        else:
            action.triggered.connect(
                lambda: self.plane_visibility_toggled.emit(name))

    def _rename_state(self, name: str,
                      item: Optional[QtWidgets.QTreeWidgetItem] = None) -> None:
        if item is None:
            item = self._find_tree_item(ROLE_KIND, ROLE_ID, "state", name)
        self.begin_inline_rename(
            item, name,
            lambda text: self.model_state_requested.emit("rename", name, text))

    def _rename_solid(self, name: str,
                      item: Optional[QtWidgets.QTreeWidgetItem] = None) -> None:
        current = self._doc.solid_label(name)
        if item is None:
            item = self._find_tree_item(ROLE_KIND, ROLE_ID, "body", name)
        self.begin_inline_rename(
            item, current,
            lambda text: self.solid_rename_requested.emit(name, text))

    def _rename(self, fid: int, current: str,
                item: Optional[QtWidgets.QTreeWidgetItem] = None) -> None:
        if item is None:
            item = self._find_tree_item(ROLE_KIND, ROLE_ID, "feature", fid)
        self.begin_inline_rename(
            item, current,
            lambda text: self.rename_requested.emit(fid, text))

    # ---------------------------------------------------------- drag & drop

    def _feature_row(self, item: Optional[QtWidgets.QTreeWidgetItem]) -> int:
        """The document index an item stands for.

        Rows carry their index explicitly because nested sketches mean the
        tree order no longer matches the feature list one-for-one.
        """
        if self._doc is None or item is None:
            return -1
        kind = item.data(0, ROLE_KIND)
        if kind == "feature":
            index = item.data(0, ROLE_INDEX)
            return -1 if index is None else int(index)
        if kind == "end":
            root = self.topLevelItem(0)
            if root is None:
                return -1
            # the marker's index is that of the top-level row after it
            found = False
            for i in range(root.childCount()):
                child = root.child(i)
                if child is item:
                    found = True
                    continue
                if found and child.data(0, ROLE_KIND) == "feature":
                    return int(child.data(0, ROLE_INDEX))
            return len(self._doc.features)
        return -1

    def dragEnterEvent(self, event: QtGui.QDragEnterEvent) -> None:
        item = self.currentItem()
        kind = item.data(0, ROLE_KIND) if item else None
        if kind in ("end", "feature"):
            event.accept()
        else:
            event.ignore()

    def dragMoveEvent(self, event: QtGui.QDragMoveEvent) -> None:
        target = self.itemAt(event.position().toPoint())
        if target is not None and target.data(0, ROLE_KIND) in ("feature", "end"):
            event.accept()
        else:
            event.ignore()

    def dropEvent(self, event: QtGui.QDropEvent) -> None:
        """Handle the move ourselves - the tree is rebuilt from the document."""
        source = self.currentItem()
        target = self.itemAt(event.position().toPoint())
        event.setDropAction(QtCore.Qt.IgnoreAction)
        event.accept()

        if source is None or self._doc is None:
            return
        if target is None:
            # let go of below everything: a sketch taken out of its
            # feature is shared all the same (GitHub #66)
            holder = source.parent()
            fid = source.data(0, ROLE_ID)
            feature = self._doc.feature(int(fid)) \
                if source.data(0, ROLE_KIND) == "feature" else None
            if isinstance(feature, SketchFeature) and holder is not None \
                    and holder.data(0, ROLE_KIND) == "feature" \
                    and not getattr(feature, "shared", False):
                self.share_toggled.emit(feature.id)
            return

        row = self._feature_row(target)
        if row < 0:
            return
        position = self.dropIndicatorPosition()
        below = position in (
            QtWidgets.QAbstractItemView.BelowItem,
            QtWidgets.QAbstractItemView.OnViewport)

        kind = source.data(0, ROLE_KIND)
        if kind == "end":
            # Let go of the marker on a feature and it goes after that
            # feature, so the feature is in: that is what Inventor does,
            # and what anyone dragging it down a row expects.  Only the
            # thin line above a row puts it before.
            after = below or position == QtWidgets.QAbstractItemView.OnItem
            index = row + (1 if after else 0)
            total = len(self._doc.features)
            self.rollback_requested.emit(None if index >= total else index)
        elif kind == "feature":
            fid = int(source.data(0, ROLE_ID))
            feature = self._doc.feature(fid)
            holder = source.parent()
            nested = (holder is not None
                      and holder.data(0, ROLE_KIND) == "feature")
            is_sketch = isinstance(feature, SketchFeature)
            if is_sketch and nested and target is not holder \
                    and target.parent() is not holder:
                # Inventor's reference sketch: a sketch dragged out of the
                # feature that used it is shared, on its own in the tree,
                # for more features to use (GitHub #66)
                if not getattr(feature, "shared", False):
                    self.share_toggled.emit(fid)
                return
            if is_sketch and getattr(feature, "shared", False) \
                    and target.data(0, ROLE_KIND) == "feature" \
                    and position == QtWidgets.QAbstractItemView.OnItem:
                user = self._doc.feature(int(target.data(0, ROLE_ID)))
                if user is not None and fid in user.depends_on():
                    # dropped back on a feature that uses it: inside it
                    # again
                    self.share_toggled.emit(fid)
                    return
            if target.data(0, ROLE_KIND) == "end":
                new_index = len(self._doc.features) - 1
            else:
                new_index = row + (1 if below else 0)
                if self._doc.index_of(fid) < new_index:
                    new_index -= 1
            self.reorder_requested.emit(fid, new_index)

    def keyPressEvent(self, event: QtGui.QKeyEvent) -> None:
        if event.key() == QtCore.Qt.Key_Delete:
            for fid in self.selected_feature_ids():
                self.delete_requested.emit(fid)
                return
        elif event.key() == QtCore.Qt.Key_F2:
            item = self.currentItem()
            if item is not None and self._doc is not None:
                kind = item.data(0, ROLE_KIND)
                if kind == "feature":
                    fid = int(item.data(0, ROLE_ID))
                    feature = self._doc.feature(fid)
                    if feature:
                        self._rename(fid, feature.name, item)
                elif kind == "body":
                    self._rename_solid(str(item.data(0, ROLE_ID)), item)
                elif kind == "state":
                    name = str(item.data(0, ROLE_ID) or "")
                    if name and name != "Primary":
                        self._rename_state(name, item)
            return
        super().keyPressEvent(event)
