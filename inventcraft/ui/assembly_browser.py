"""The assembly browser: occurrences, with their relationships underneath.

Inventor nests each constraint under the components it holds, so a part shows
you what is pinning it down without hunting through a flat list.  Same here:
every occurrence carries its own relationships, and a constraint therefore
appears twice - once under each of the two parts it relates.
"""

from __future__ import annotations

import os
from typing import Any, Dict, List, Optional, Tuple

from PySide6 import QtCore, QtGui, QtWidgets

from ..core import asm_work, fileformat
from ..core.assembly import AssemblyDocument
from .browser import InlineRenameMixin, show_tree_menu  # noqa: E402
from . import i18n, icons
from .theme import C

ROLE_ID = QtCore.Qt.UserRole + 1
ROLE_KIND = QtCore.Qt.UserRole + 2
# which component a feature row belongs to, so a click on one knows
# whether it is looking at the part that is currently being edited
ROLE_OWNER = QtCore.Qt.UserRole + 3
# a feature row's kind of feature, "workplane" and so on
ROLE_TYPE = QtCore.Qt.UserRole + 4
# a component that follows another (adaptive): a badge in front of its icon
ROLE_ADAPTIVE = QtCore.Qt.UserRole + 5
# how held a free component is: "full" when its constraints leave it no
# motion, "free" when it can still move; a dot in front of its icon
ROLE_FREEDOM = QtCore.Qt.UserRole + 6
BADGE = 16
DOT = 14
# whether a component shows: its dot is an eye, struck through, while not
ROLE_HIDDEN = QtCore.Qt.UserRole + 7


def _paint_eye(painter, centre, colour, struck: bool) -> None:
    painter.setPen(QtGui.QPen(colour, 1.3))
    painter.setBrush(QtCore.Qt.NoBrush)
    x, y = centre.x(), centre.y()
    lids = QtGui.QPainterPath(QtCore.QPointF(x - 6, y))
    lids.quadTo(x, y - 7.5, x + 6, y)
    lids.quadTo(x, y + 7.5, x - 6, y)
    painter.drawPath(lids)
    painter.setBrush(colour)
    painter.drawEllipse(centre, 1.4, 1.4)
    if struck:
        painter.drawLine(QtCore.QPointF(x - 5, y + 5),
                         QtCore.QPointF(x + 5, y - 5))


def _badges(index) -> int:
    """The room the marks in front of a row's icon take."""
    width = 0
    if index.data(ROLE_FREEDOM):
        width += DOT + 2
    if index.data(ROLE_ADAPTIVE):
        width += BADGE + 2
    return width


# Scroll the tree to the row the pointer lights in the view. Off for now
# (2026-12-04): it jumped about as the pointer moved over the model.
# Kept, to come back as an option.
FOLLOW_HOVER_SCROLL = False


class _BadgeDelegate(QtWidgets.QStyledItemDelegate):
    """Inventor puts marks in front of a component's icon: a dot, filled
    when its constraints hold it completely and hollow while it can still
    move (GitHub #34), and a second icon on an adaptive part. The row is
    drawn as usual, moved over, with the marks in the space left. With the
    pointer on the row the dot is an eye, to click for hiding and showing
    it, and it stays one, struck through, while the component is hidden."""

    def paint(self, painter, option, index) -> None:
        room = _badges(index)
        if not room:
            super().paint(painter, option, index)
            return
        widget = option.widget
        style = widget.style() if widget else QtWidgets.QApplication.style()
        whole = QtWidgets.QStyleOptionViewItem(option)
        self.initStyleOption(whole, index)
        whole.text = ""
        whole.icon = QtGui.QIcon()
        style.drawPrimitive(QtWidgets.QStyle.PE_PanelItemViewItem, whole,
                            painter, widget)
        rect = option.rect
        left = rect.left() + 1
        freedom = index.data(ROLE_FREEDOM)
        hidden = bool(index.data(ROLE_HIDDEN))
        over = freedom and index == QtCore.QModelIndex(
            getattr(widget, "_over", QtCore.QModelIndex()))
        if hidden or over:
            painter.save()
            painter.setRenderHint(QtGui.QPainter.Antialiasing, True)
            _paint_eye(painter, QtCore.QPointF(
                left + DOT / 2.0, rect.center().y() + 0.5),
                QtGui.QColor(C.text if over else C.text_dim), hidden)
            painter.restore()
        elif freedom in ("full", "free"):
            painter.save()
            painter.setRenderHint(QtGui.QPainter.Antialiasing, True)
            colour = QtGui.QColor(C.text)
            painter.setPen(QtGui.QPen(colour, 1.4))
            painter.setBrush(colour if freedom == "full"
                             else QtCore.Qt.NoBrush)
            centre = QtCore.QPointF(left + DOT / 2.0, rect.center().y() + 0.5)
            painter.drawEllipse(centre, 3.6, 3.6)
            painter.restore()
        if freedom:
            left += DOT + 2
        if index.data(ROLE_ADAPTIVE):
            top = rect.top() + (rect.height() - BADGE) // 2
            icons.icon("adaptive", BADGE).paint(
                painter, QtCore.QRect(left, top, BADGE, BADGE))
        moved = QtWidgets.QStyleOptionViewItem(option)
        moved.rect = rect.adjusted(room, 0, 0, 0)
        super().paint(painter, moved, index)
        if over and hasattr(widget, "pencil_rect"):
            spot = widget.pencil_rect(index)
            if not spot.isNull():
                painter.save()
                painter.setRenderHint(QtGui.QPainter.Antialiasing, True)
                painter.setPen(QtGui.QPen(QtGui.QColor(C.border_light)))
                painter.setBrush(QtGui.QColor(C.panel_alt))
                painter.drawRoundedRect(spot, 3, 3)
                painter.restore()
                icons.icon("edit", 14).paint(painter,
                                             spot.adjusted(2, 1, -2, -1))

    def sizeHint(self, option, index):
        size = super().sizeHint(option, index)
        size.setWidth(size.width() + _badges(index))
        return size

    def updateEditorGeometry(self, editor, option, index) -> None:
        """Over the name, which the marks have moved along."""
        moved = QtWidgets.QStyleOptionViewItem(option)
        moved.rect = option.rect.adjusted(_badges(index), 0, 0, 0)
        super().updateEditorGeometry(editor, moved, index)

ORIGIN_PLANES = (("XY Plane", "XY"), ("XZ Plane", "XZ"), ("YZ Plane", "YZ"))
# the rest of an origin, as Inventor lists it (GitHub #31)
ORIGIN_REST = (("X Axis", "X", "axis"), ("Y Axis", "Y", "axis"),
               ("Z Axis", "Z", "axis"), ("Center Point", "point", "point"))

# the frame that is the assembly open itself, as frames_ui.SELF
SELF_FRAME = -1



def relation_text(w) -> str:
    """A work item as its row among a component's relationships says it:
    "Work Plane1: offset 20 mm"."""
    off = (w.offset or "0").strip()
    try:
        float(off)
        off_text = "%s mm" % off
    except ValueError:
        off_text = off
    if w.mode == asm_work.OFFSET:
        if off not in ("", "0") and w.kind != "axis":
            return "%s: offset %s" % (w.name, off_text)
        return "%s: %s" % (w.name, "along it" if w.kind == "axis"
                           else "on it")
    return "%s: %s" % (w.name, asm_work.made_from(w.kind, w.mode))

class AssemblyBrowser(InlineRenameMixin, QtWidgets.QTreeWidget):
    """Tree of placed components and the relationships between them."""

    occurrence_selected = QtCore.Signal(int)
    occurrence_activated = QtCore.Signal(int)        # double-click -> edit in place
    open_requested = QtCore.Signal(int)              # the part in a tab of its own
    feature_activated = QtCore.Signal(int)           # a feature of the live part
    occurrence_delete_requested = QtCore.Signal(int)
    occurrence_rename_requested = QtCore.Signal(int, str)
    ground_toggled = QtCore.Signal(int)
    adaptive_toggled = QtCore.Signal(int)
    # a standard part from the library: open its size window again
    change_size_requested = QtCore.Signal(int)
    visibility_toggled = QtCore.Signal(int)
    # the eye clicked, or Show All: which components, and shown or not
    visibility_set = QtCore.Signal(object, bool)
    # the assembly's own origin planes, all of them shown or not
    planes_set = QtCore.Signal(bool)
    transparency_toggled = QtCore.Signal(int)
    reference_toggled = QtCore.Signal(int)
    weld_size_requested = QtCore.Signal(int)
    together_requested = QtCore.Signal(int)
    suppress_toggled = QtCore.Signal(int)
    isolate_requested = QtCore.Signal(int)
    replace_requested = QtCore.Signal(int)
    # a component whose file is gone: where it is now (GitHub #36)
    locate_requested = QtCore.Signal(int)
    # 0 for the assembly itself, else the component's occurrence id
    properties_requested = QtCore.Signal(int)
    open_location_requested = QtCore.Signal(int)
    create_drawing_requested = QtCore.Signal()
    open_drawing_requested = QtCore.Signal()
    move_file_requested = QtCore.Signal(int)

    constraint_selected = QtCore.Signal(int)
    constraint_activated = QtCore.Signal(int)        # double-click -> edit
    constraint_delete_requested = QtCore.Signal(int)
    # everything selected at once, as one undo step: components, then
    # relationships
    delete_requested = QtCore.Signal(list, list)
    constraint_suppress_toggled = QtCore.Signal(int)

    plane_visibility_toggled = QtCore.Signal(str)
    place_requested = QtCore.Signal()
    # a Frame Generator command on members of a frame: (what, the frame's
    # occurrence, the members' ids); "change", "miter", "corner",
    # "trim_face", "notch", "lengthen", "remove"
    frame_action_requested = QtCore.Signal(str, int, list)
    # what the pointer is over: ("occurrence", its id, 0) or
    # ("frame_member", its id, its frame's occurrence); ("", 0, 0) for
    # nothing, so the view can light up what the row is
    hovered_changed = QtCore.Signal(str, int, int)
    # an origin plane, axis or point of a placed part clicked: (its
    # occurrence, XY / X / point), for a constraint to take (GitHub #31)
    origin_clicked = QtCore.Signal(int, str)
    # the assembly's own work planes, axes and points (GitHub #46): one
    # clicked, and ("edit" | "visible" | "delete", its id)
    work_clicked = QtCore.Signal(int)
    work_action_requested = QtCore.Signal(str, int)
    # the assembly's own sketches (GitHub #56): "edit", "visible", "delete"
    sketch_action_requested = QtCore.Signal(str, int)
    # the part edited in place: its origin's planes ("visible" or "sketch",
    # key), and where its End of Part goes (index, -1 for the end), as the
    # part's own tree asks them (GitHub #60, #53)
    part_plane_requested = QtCore.Signal(str, str)
    part_rollback_requested = QtCore.Signal(int)
    # a placed part's origin plane or axis shown in the view, or hidden:
    # (occurrence, XY..Z), "" for all of them (GitHub #33)
    origin_visibility_toggled = QtCore.Signal(int, str)
    # a click on a row of the part being edited in place, as the part's own
    # tree says it: ("feature", its id) or ("plane", its name), for the
    # pick fields of a feature's window
    item_clicked = QtCore.Signal(str, str)
    # a work plane of the part edited in place: ("offset", "redefine" or
    # "sketch", its feature id)
    plane_action_requested = QtCore.Signal(str, int)
    # the part being edited in place: its solids and model states, the
    # same requests the part's own tree makes
    body_visibility_requested = QtCore.Signal(str, str)
    solid_rename_requested = QtCore.Signal(str, str)
    model_state_requested = QtCore.Signal(str, str, str)
    # positional representations: (what, name, new name) - activate, new,
    # update, rename, delete
    representation_requested = QtCore.Signal(str, str, str)
    # Copy on a component, or on the assembly at the top
    copy_requested = QtCore.Signal(int)
    # the assembly tools' menu entries, by name: limits, drive, flexible,
    # place_patterned, stack, fit (asm5_ui.AssemblyTools.action)
    action_requested = QtCore.Signal(str, int)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setHeaderHidden(True)
        self.setRootIsDecorated(True)
        self.setIndentation(14)
        self.setSelectionMode(QtWidgets.QAbstractItemView.ExtendedSelection)
        # the assembly's End of Features is dragged up and down (#56)
        self.setDragEnabled(True)
        self.setAcceptDrops(True)
        self.setDropIndicatorShown(True)
        self.setDragDropMode(QtWidgets.QAbstractItemView.InternalMove)
        self.setContextMenuPolicy(QtCore.Qt.CustomContextMenu)
        self.setExpandsOnDoubleClick(False)
        self._init_inline_rename()
        self.setIconSize(QtCore.QSize(16, 16))
        self.setUniformRowHeights(True)
        self.setItemDelegate(_BadgeDelegate(self))

        self.customContextMenuRequested.connect(self._menu)
        self.itemDoubleClicked.connect(self._double_clicked)
        self.itemClicked.connect(self._clicked)
        self.setMouseTracking(True)
        self.itemEntered.connect(self._entered)
        self._hovered: Tuple[str, int, int] = ("", 0, 0)
        # Assembly or Modeling: what a component expands into
        self.mode = "assembly"
        # the component being edited in place, bolded and the only one
        # whose features can be opened
        self.active = None
        self.active_path = ""
        # the part tree's own menu for a feature of the part edited in
        # place, handed in by the window: a feature id -> QMenu or None.
        # So a feature in here can be renamed, deleted, suppressed and the
        # rest exactly as in the part's own tree (GitHub #39)
        self.part_menu = None
        # and its Delete and F2: a feature id, and a feature id plus name
        self.part_delete = None
        self.part_rename = None
        # hands back the document behind a component path, so Modeling has
        # something to list.  The assembly only ever loaded the shapes.
        self.document_for = None
        self.itemSelectionChanged.connect(self._selection_changed)

        self._doc: Optional[AssemblyDocument] = None
        self._expanded: Dict[str, bool] = {}
        self.hidden_planes: set = {"XY", "XZ", "YZ"}
        # the placed parts' origin planes and axes shown in the view, as
        # "occurrence:XY"; hidden unless asked for, as in Inventor
        self.shown_origins: set = set()

    # ------------------------------------------------------------- building

    def set_mode(self, mode: str) -> None:
        """Assembly or Modeling, which is what a component expands into.

        Inventor's two views of the same tree: in Assembly you see what
        holds a component in place, in Modeling you see what it is made
        of. Same components either way, which is the point - the tree
        does not change shape when you step into a part.
        """
        if mode == self.mode:
            return
        self.mode = mode
        self.refresh()

    def set_active(self, occurrence_id, path: str = "") -> None:
        """Mark the component being edited, the way Inventor bolds it."""
        if (occurrence_id, path) == (self.active, self.active_path):
            return
        self.active = occurrence_id
        self.active_path = path
        if occurrence_id is not None:
            self.mode = "modeling"
        self.refresh()

    @staticmethod
    def _freedom(doc: AssemblyDocument) -> dict:
        """Each free component's motions left, for its dot; nothing when the
        sum cannot be done, so the tree still draws."""
        if not any(o.shape is not None and not o.grounded
                   for o in doc.occurrences):
            return {}
        try:
            return dict(doc.freedom().dof)
        except Exception:
            return {}

    def set_document(self, doc: AssemblyDocument) -> None:
        if doc is not self._doc:
            # the origins shown are this assembly's parts', by their ids
            self.shown_origins = set()
        self._doc = doc
        self.refresh()

    def refresh(self) -> None:
        with fileformat.one_look():
            self._refresh()

    def follow_moves(self) -> None:
        """Catch up after a solve. Moving a part changes nothing listed
        here but where it says the part is, and making a tree of thousands
        of rows again for that took longer than the solve; when anything
        else did change, it is made again."""
        doc = self._doc
        shown = getattr(self, "_shown", None)
        if doc is None or shown is None:
            self.refresh()
            return
        freedom = self._freedom(doc)
        if self._listed(doc, freedom) != shown:
            self.refresh()
            return
        for occurrence in doc.occurrences:
            row, tip = self._rows[occurrence.id]
            now = self._tip_of(doc, occurrence, freedom.get(occurrence.id))
            if now != tip:
                row.setToolTip(0, now)
                self._rows[occurrence.id] = (row, now)

    def _listed(self, doc, freedom) -> Any:
        """All that the tree shows but where the components stand, to tell
        whether it is out of date; None when it is not worth telling."""
        if self.mode == "modeling" or getattr(doc, "cuts", None) \
                or getattr(doc, "sketches", None):
            return None
        return (
            id(doc), doc.title, self.mode, self.active,
            sorted(self.hidden_planes), sorted(self.shown_origins),
            [(o.id, o.label, o.grounded, o.suppressed, o.visible,
              o.transparent, o.error, o.ref.name, o.ref.path)
             for o in doc.occurrences],
            dict(freedom),
            [(c.id, c.name, c.icon, c.error, c.suppressed, c.summary(),
              c.a.occurrence, c.b.occurrence, c.a.text, c.b.text)
             for c in doc.constraints],
            [(w.id, w.name, w.kind, w.mode, w.visible, w.error, w.describe(),
              relation_text(w), asm_work.followed(w))
             for w in getattr(doc, "work", None) or []],
            [(link.adaptive, link.target)
             for link in getattr(doc, "adaptive", None) or []],
            list(getattr(doc, "representations", None) or []),
            getattr(doc, "representation", None))

    @staticmethod
    def _tip_of(doc, occurrence, left) -> str:
        """What pointing at a component says."""
        if occurrence.error:
            return occurrence.error
        tip = occurrence.summary()
        if any(link.adaptive and link.target == occurrence.id
               for link in getattr(doc, "adaptive", None) or []):
            tip += "\nAdaptive: it follows the parts it was drawn from"
        if occurrence.grounded:
            tip += "\nGrounded: it never moves"
        elif left == 0:
            tip += "\nFully constrained: nothing left free"
        elif left is not None:
            tip += "\n%d of 6 motions still free" % left
        return tip

    def _refresh(self) -> None:
        doc = self._doc
        if doc is None:
            return

        selected = self.selected_occurrence_ids()
        scroll = self.verticalScrollBar().value()
        self._remember_expansion()
        self.blockSignals(True)
        self.clear()

        root = QtWidgets.QTreeWidgetItem(self, [doc.title])
        root.setIcon(0, icons.icon("frame_assembly" if getattr(
            doc, "frame", None) is not None else "doc_assembly", 16))
        root.setData(0, ROLE_KIND, "root")
        font = root.font(0)
        font.setBold(True)
        root.setFont(0, font)

        origin = QtWidgets.QTreeWidgetItem(root, [i18n.tr("Origin")])
        origin.setIcon(0, icons.icon("plane", 16))
        origin.setData(0, ROLE_KIND, "origin")
        origin.setData(0, ROLE_FREEDOM, "eye")
        origin.setData(0, ROLE_HIDDEN, all(
            key in self.hidden_planes for _label, key in ORIGIN_PLANES))
        origin.setForeground(0, QtGui.QBrush(QtGui.QColor(C.text_dim)))
        for label, key in ORIGIN_PLANES:
            label = i18n.tr(label)
            item = QtWidgets.QTreeWidgetItem(origin, [label])
            item.setIcon(0, icons.icon("plane", 16))
            item.setData(0, ROLE_KIND, "plane")
            item.setData(0, ROLE_ID, key)
            item.setData(0, ROLE_FREEDOM, "eye")
            if key in self.hidden_planes:
                item.setData(0, ROLE_HIDDEN, True)
                item.setText(0, "%s   (hidden)" % label)
                item.setForeground(0, QtGui.QBrush(QtGui.QColor(C.tree_hidden)))
        for label, key, icon in ORIGIN_REST:
            item = QtWidgets.QTreeWidgetItem(origin, [i18n.tr(label)])
            item.setIcon(0, icons.icon(icon, 16))
            item.setData(0, ROLE_KIND, "origin_item")
            item.setData(0, ROLE_ID, key)
            item.setData(0, ROLE_OWNER, 0)
            item.setToolTip(0, "Point at it to see it in the view")

        # the assembly's own work planes, axes and points (GitHub #46):
        # each a row of its own among the components, in the order it was
        # made, its relationships under it, as Inventor lists them
        work = list(getattr(doc, "work", None) or [])

        # the assembly's own features, as Inventor lists them: each at the
        # top of the tree with the sketch it was made from inside it, the
        # sketches nothing uses yet, then End of Features, which drags up
        # and down to leave the ones below it out (GitHub #56)
        self._feature_rows(root, doc)

        # positional representations, Inventor's Representations folder:
        # the one in use in its name, each a double click to switch to
        reps = getattr(doc, "representations", None)
        if reps is not None:
            from ..core.asmtools import MASTER
            active = doc.representation or MASTER
            folder = QtWidgets.QTreeWidgetItem(
                root, ["Representations: %s" % active])
            folder.setIcon(0, icons.icon("representations", 16))
            folder.setData(0, ROLE_KIND, "reps")
            folder.setToolTip(0, "Positions kept by name: open and shut, "
                                 "folded and working. Right click for New.")
            for name in [MASTER] + [n for n in reps if n != MASTER]:
                item = QtWidgets.QTreeWidgetItem(folder, [name])
                item.setIcon(0, icons.icon("representations", 16))
                item.setData(0, ROLE_KIND, "rep")
                item.setData(0, ROLE_ID, name)
                if name == active:
                    f = item.font(0)
                    f.setBold(True)
                    item.setFont(0, f)
                item.setToolTip(0, "Double click to switch to it")

        if not doc.occurrences:
            empty = QtWidgets.QTreeWidgetItem(
                root, ["No components yet - use Place Component"])
            empty.setData(0, ROLE_KIND, "empty")
            empty.setForeground(0, QtGui.QBrush(QtGui.QColor(C.text_dim)))
            f = empty.font(0)
            f.setItalic(True)
            empty.setFont(0, f)

        freedom = self._freedom(doc)
        self._shown = self._listed(doc, freedom)
        self._rows: Dict[int, Tuple[Any, str]] = {}
        holding: Dict[int, List[Any]] = {}
        for constraint in doc.constraints:
            for oid in {constraint.a.occurrence, constraint.b.occurrence}:
                holding.setdefault(oid, []).append(constraint)
        pending = sorted(work, key=lambda w: w.id)
        for occurrence in doc.occurrences:
            while pending and pending[0].id < occurrence.id:
                self._work_row(root, doc, pending.pop(0))
            item = QtWidgets.QTreeWidgetItem(root, [occurrence.label])
            # grounded wears a pin, as in Inventor, rather than saying so
            item.setIcon(0, (icons.pinned if occurrence.grounded
                             else icons.icon)(self._icon_of(occurrence), 16))
            left = freedom.get(occurrence.id)
            if occurrence.grounded or left is None:
                # no dot, but its room kept for the eye, and so the icons
                # line up
                item.setData(0, ROLE_FREEDOM, "ground")
            else:
                item.setData(0, ROLE_FREEDOM, "full" if left == 0 else "free")
            if not occurrence.visible:
                item.setData(0, ROLE_HIDDEN, True)
            item.setData(0, ROLE_ID, occurrence.id)
            item.setData(0, ROLE_KIND, "occurrence")
            if any(link.adaptive and link.target == occurrence.id
                   for link in getattr(doc, "adaptive", None) or []):
                item.setData(0, ROLE_ADAPTIVE, True)
            tip = self._tip_of(doc, occurrence, left)
            item.setToolTip(0, tip)
            self._rows[occurrence.id] = (item, tip)

            tags = []
            if occurrence.suppressed:
                tags.append("suppressed")
            if not occurrence.visible:
                tags.append("hidden")
            if tags:
                item.setText(0, "%s   (%s)" % (occurrence.label,
                                               ", ".join(tags)))

            if occurrence.error:
                item.setForeground(0, QtGui.QBrush(QtGui.QColor(C.error)))
                item.setText(0, occurrence.label + "   !")
            elif occurrence.suppressed:
                f = item.font(0)
                f.setItalic(True)
                item.setFont(0, f)
                item.setForeground(0, QtGui.QBrush(QtGui.QColor(C.tree_faint)))
            elif occurrence.grounded:
                item.setForeground(0, QtGui.QBrush(QtGui.QColor(C.ok)))

            if occurrence.id == self.active:
                f = item.font(0)
                f.setBold(True)
                item.setFont(0, f)
                item.setForeground(0, QtGui.QBrush(QtGui.QColor(C.accent)))

            if self.mode == "modeling":
                self._add_features(item, occurrence)
                continue
            self._add_members(item, occurrence)
            self._add_origin(item, occurrence)

            for constraint in holding.get(occurrence.id, ()):
                child = QtWidgets.QTreeWidgetItem(item, [constraint.name])
                child.setIcon(0, icons.icon(constraint.icon, 16))
                child.setData(0, ROLE_ID, constraint.id)
                child.setData(0, ROLE_KIND, "constraint")
                child.setToolTip(0, "%s\n%s" % (constraint.name,
                                                constraint.summary()))
                if constraint.error:
                    child.setForeground(0, QtGui.QBrush(QtGui.QColor(C.error)))
                    child.setText(0, constraint.name + "   !")
                elif constraint.suppressed:
                    f = child.font(0)
                    f.setItalic(True)
                    child.setFont(0, f)
                    child.setForeground(0,
                                        QtGui.QBrush(QtGui.QColor(C.tree_faint)))
                else:
                    child.setForeground(0,
                                        QtGui.QBrush(QtGui.QColor(C.text_dim)))

            # a work plane, axis or point made off this component, listed
            # with its relationships: it follows the component, and never
            # moves it, but is changed and let go of from here as one
            for w in work:
                if occurrence.id not in asm_work.followed(w):
                    continue
                child = QtWidgets.QTreeWidgetItem(
                    item, [relation_text(w)])
                child.setIcon(0, icons.icon(w.kind, 16))
                child.setData(0, ROLE_ID, w.id)
                child.setData(0, ROLE_KIND, "work_relation")
                child.setToolTip(0, "%s follows %s: %s.\nDouble-click to "
                                 "change it; right-click to let it go."
                                 % (w.name, occurrence.label, w.describe()))
                child.setForeground(0, QtGui.QBrush(QtGui.QColor(
                    C.error if w.error else C.text_dim)))

        for w in pending:
            self._work_row(root, doc, w)

        self.expandItem(root)
        self._restore_expansion()
        self._focus_active()
        # only the End of Features drags: every other row keeps a press and
        # a pull meaning picking several, as it always did
        for item in self._all_items():
            if item.data(0, ROLE_KIND) not in self.DRAGGED:
                item.setFlags(item.flags() & ~QtCore.Qt.ItemIsDragEnabled)
        self.blockSignals(False)

        self.select_occurrences(selected)
        self.verticalScrollBar().setValue(scroll)
        if self.viewport().underMouse():
            self._point_at(self.itemAt(self.viewport().mapFromGlobal(
                QtGui.QCursor.pos())))

    def _work_row(self, root, doc, w) -> None:
        """One work plane, axis or point, at the top of the tree with the
        constraints that hold on to it under it."""
        row = QtWidgets.QTreeWidgetItem(root, [w.name])
        # a grounded one wears a pin, as Inventor's (GitHub #59)
        row.setIcon(0, icons.pinned(w.kind, 16) if w.mode == "fixed"
                    else icons.icon(w.kind, 16))
        row.setData(0, ROLE_KIND, "work")
        row.setData(0, ROLE_ID, w.id)
        row.setToolTip(0, w.describe() + ("\n" + w.error if w.error else "")
                       + "\nClick it while making a constraint to pick it")
        if w.error:
            row.setForeground(0, QtGui.QBrush(QtGui.QColor(C.error)))
        elif not w.visible:
            row.setText(0, "%s   (hidden)" % w.name)
            row.setForeground(0, QtGui.QBrush(QtGui.QColor(C.tree_hidden)))
        tag = "work:%d" % w.id
        for constraint in doc.constraints:
            if not any(a.occurrence == 0 and a.text == tag
                       for a in (constraint.a, constraint.b)):
                continue
            child = QtWidgets.QTreeWidgetItem(row, [constraint.name])
            child.setIcon(0, icons.icon(constraint.icon, 16))
            child.setData(0, ROLE_ID, constraint.id)
            child.setData(0, ROLE_KIND, "constraint")
            child.setToolTip(0, "%s\n%s" % (constraint.name,
                                            constraint.summary()))
            child.setForeground(0, QtGui.QBrush(QtGui.QColor(
                C.error if constraint.error else C.text_dim)))

    def _add_origin(self, item, occurrence) -> None:
        """The part's own origin, its planes, axes and point, under it as
        Inventor lists them: to see one by pointing at it, and to click
        into a constraint (GitHub #31).  Hidden in the view as they are."""
        folder = QtWidgets.QTreeWidgetItem(item, [i18n.tr("Origin")])
        folder.setIcon(0, icons.icon("plane", 16))
        folder.setData(0, ROLE_KIND, "occurrence_origin")
        folder.setData(0, ROLE_FREEDOM, "eye")
        folder.setData(0, ROLE_HIDDEN, not any(
            entry.startswith("%d:" % occurrence.id)
            for entry in self.shown_origins))
        folder.setData(0, ROLE_ID, occurrence.id)
        folder.setForeground(0, QtGui.QBrush(QtGui.QColor(C.text_dim)))
        rows = [(label, key, "plane") for label, key in ORIGIN_PLANES]
        rows += list(ORIGIN_REST)
        for label, key, icon in rows:
            child = QtWidgets.QTreeWidgetItem(folder, [i18n.tr(label)])
            child.setIcon(0, icons.icon(icon, 16))
            child.setData(0, ROLE_KIND, "origin_item")
            child.setData(0, ROLE_ID, key)
            child.setData(0, ROLE_OWNER, occurrence.id)
            shown = "%d:%s" % (occurrence.id, key) in self.shown_origins
            if icon != "point":
                child.setData(0, ROLE_FREEDOM, "eye")
                child.setData(0, ROLE_HIDDEN, not shown)
            if not shown:
                child.setForeground(0, QtGui.QBrush(QtGui.QColor(
                    C.text_dim)))
            child.setToolTip(0, "%s of %s\nPoint at it to see it; click it "
                                "while making a constraint to pick it. "
                                "Right-click, Visible, to keep it in the "
                                "view and pick it there"
                             % (i18n.tr(label), occurrence.label))

    def _icon_of(self, occurrence) -> str:
        """A frame and a frame's members have icons of their own, so they
        read apart from the parts and assemblies round them."""
        from ..core import frames
        path = self._doc.component_path(occurrence) if self._doc else None
        if path and path.lower().endswith(".icasm") and frames.is_frame(path):
            return "frame_assembly"
        if path and path.lower().endswith(".icpart") \
                and frames.is_member_part(path):
            return "frame_member"
        return occurrence.icon

    def _add_members(self, item, occurrence) -> None:
        """A frame's members hung under it, to pick for Change Frame and
        the end treatments, as Inventor lists them."""
        from ..core import frames
        path = self._doc.component_path(occurrence)
        if not path or not path.lower().endswith(".icasm"):
            return
        fd = frames.read_frame(path)
        if fd is None:
            return
        for member in fd.members:
            label = os.path.splitext(member.part)[0] if member.part \
                else "Member %d" % member.id
            child = QtWidgets.QTreeWidgetItem(item, [label])
            child.setIcon(0, icons.icon("frame_member", 16))
            child.setData(0, ROLE_ID, member.id)
            child.setData(0, ROLE_KIND, "frame_member")
            child.setData(0, ROLE_OWNER, occurrence.id)
            ends = [t.kind.replace("_", " ") for t in
                    frames.treatments_on(fd, member.id)]
            child.setToolTip(0, "%s %s%s" % (
                member.size, member.family,
                ("\nEnd treatments: " + ", ".join(ends)) if ends else ""))

    def selected_frame_members(self) -> Tuple[int, List[int]]:
        """The frame and the members of it picked in the tree: the first
        frame's, if members of several are picked."""
        owner, ids = 0, []
        fd = getattr(self._doc, "frame", None)
        if fd is not None:
            # the frame itself is open: its members are the parts in it
            by_occurrence = {m.occurrence: m.id for m in fd.members}
            ids = [by_occurrence[oid] for oid in self.selected_occurrence_ids()
                   if oid in by_occurrence]
            if ids:
                return SELF_FRAME, ids
        for item in self.selectedItems():
            if item.data(0, ROLE_KIND) != "frame_member":
                continue
            frame_oid = int(item.data(0, ROLE_OWNER))
            if owner and frame_oid != owner:
                continue
            owner = frame_oid
            mid = int(item.data(0, ROLE_ID))
            if mid not in ids:
                ids.append(mid)
        return owner, ids

    def _frame_menu(self, menu, frame_oid: int, member_ids: List[int]
                    ) -> None:
        """Inventor's Frame Generator commands on the picked members."""
        def ask(what):
            return lambda: self.frame_action_requested.emit(
                what, frame_oid, list(member_ids))
        n = len(member_ids)
        title = menu.addAction("%d frame member%s" % (n, "" if n == 1
                                                     else "s"))
        title.setEnabled(False)
        menu.addAction(icons.icon("frame_change", 16),
                       "Change Frame...").triggered.connect(ask("change"))
        if n == 1 and frame_oid != SELF_FRAME:
            # a member is a part like any other: open it, and drill holes
            menu.addAction(icons.icon("open", 16),
                           "Open Part").triggered.connect(ask("open"))
        menu.addSeparator()
        for what, label in (("miter", "Miter..."),
                            ("corner", "Corner Joint..."),
                            ("trim_face", "Trim - Extend To Face..."),
                            ("notch", "Notch..."),
                            ("lengthen", "Lengthen - Shorten...")):
            menu.addAction(label).triggered.connect(ask(what))
        menu.addSeparator()
        menu.addAction("Remove End Treatments").triggered.connect(
            ask("remove"))

    def _add_features(self, item, occurrence) -> None:
        """The component's own feature tree, hung under it.

        Read from the part's document, which somebody has to hand us: the
        assembly itself only ever loaded the shapes. A component whose
        document will not open simply has nothing under it rather than
        taking the tree down with it.
        """
        doc = self._doc
        if doc is None or self.document_for is None:
            return
        path = doc.component_path(occurrence)
        if not path:
            return
        part = self.document_for(path)
        features = list(getattr(part, "features", ()) or ())
        if not features:
            return

        live = occurrence.id == self.active
        if live:
            # what the part's own tree shows at the top, Solid Bodies and
            # Model States: stepping into a part in an assembly lost both
            self._add_part_folders(item, part, occurrence.id)
            # and its Origin, as in the part's own tree (GitHub #60)
            self._add_part_origin(item, part, occurrence.id)
        rollback = getattr(part, "rollback_index", None) if live else None
        marker = [None]
        index_of = {f.id: i for i, f in enumerate(features)}

        def end_marker():
            if marker[0] is None:
                marker[0] = self._part_end_row(item)
        # a sketch an extrude or the like used sits under it, as the
        # part's own tree has it (GitHub #39), unless it is shared
        from .browser import ModelBrowser
        consumers = ModelBrowser._consumers(part)

        def shared(feature) -> bool:
            if getattr(feature, "shared", False):
                return True
            return sum(1 for f in features if f.type_name != "sketch"
                       and feature.id in f.depends_on()) > 1

        for feature in features:
            if consumers.get(feature.id) is not None and not shared(feature):
                continue                    # under the feature that used it
            past = rollback is not None and index_of[feature.id] >= rollback
            if past:
                end_marker()
            row = self._feature_row(item, feature, occurrence.id, live)
            for child in features:
                if (consumers.get(child.id) == feature.id
                        and not shared(child)):
                    self._feature_row(row, child, occurrence.id, live)
            if past:
                # rolled back past: there, and left out (GitHub #53)
                for r in [row] + [row.child(i)
                                  for i in range(row.childCount())]:
                    r.setForeground(0, QtGui.QBrush(QtGui.QColor(
                        C.tree_hidden)))
        if live:
            # the End of Part, dragged up and down as in the part's own
            # tree, now while it is edited in place too (GitHub #53)
            end_marker()

    def _part_end_row(self, parent):
        row = QtWidgets.QTreeWidgetItem(parent, [i18n.tr("End of Part")])
        row.setIcon(0, icons.icon("rollback", 16))
        row.setData(0, ROLE_KIND, "part_end")
        row.setData(0, ROLE_OWNER, self.active)
        row.setForeground(0, QtGui.QBrush(QtGui.QColor(C.accent)))
        f = row.font(0)
        f.setBold(True)
        row.setFont(0, f)
        row.setToolTip(0, "Drag this marker to roll the part back to any "
                          "point in its tree")
        return row

    def _add_part_origin(self, item, part, owner: int) -> None:
        """The part's own Origin while it is edited in place: its planes to
        sketch on, show and pick, its axes and its centre (GitHub #60)."""
        from .browser import ORIGIN_AXES
        folder = QtWidgets.QTreeWidgetItem(item, [i18n.tr("Origin")])
        folder.setIcon(0, icons.icon("plane", 16))
        folder.setData(0, ROLE_KIND, "part_origin")
        folder.setData(0, ROLE_OWNER, owner)
        folder.setForeground(0, QtGui.QBrush(QtGui.QColor(C.text_dim)))
        for label, key in ORIGIN_PLANES:
            row = QtWidgets.QTreeWidgetItem(folder, [i18n.tr(label)])
            row.setIcon(0, icons.icon("plane", 16))
            row.setData(0, ROLE_KIND, "part_plane")
            row.setData(0, ROLE_ID, key)
            row.setData(0, ROLE_OWNER, owner)
            shown = part.plane_visible(key) \
                if hasattr(part, "plane_visible") else False
            if not shown:
                row.setForeground(0, QtGui.QBrush(QtGui.QColor(
                    C.tree_hidden)))
            row.setToolTip(0, "Double-click to start a sketch on %s\n"
                              "Right-click to show or hide it"
                           % i18n.tr(label))
        for label, key in ORIGIN_AXES:
            row = QtWidgets.QTreeWidgetItem(folder, [i18n.tr(label)])
            row.setIcon(0, icons.icon("axis", 16))
            row.setData(0, ROLE_KIND, "part_axis")
            row.setData(0, ROLE_ID, key)
            row.setData(0, ROLE_OWNER, owner)
        row = QtWidgets.QTreeWidgetItem(folder, [i18n.tr("Center Point")])
        row.setIcon(0, icons.icon("point", 16))
        row.setData(0, ROLE_KIND, "part_origin_point")
        row.setData(0, ROLE_ID, "O")
        row.setData(0, ROLE_OWNER, owner)

    def _drop_part_end(self, target) -> None:
        """The End of Part let go of: after the feature it lands on, the
        thin line above it puts it before, anywhere else the end."""
        if target is not None and target.parent() is not None and \
                target.parent().data(0, ROLE_KIND) == "feature":
            target = target.parent()      # a sketch inside its feature
        if target is None or target.data(0, ROLE_KIND) != "feature" or \
                target.data(0, ROLE_OWNER) != self.active:
            self.part_rollback_requested.emit(-1)
            return
        part = None
        occurrence = self._doc.occurrence(self.active) if self._doc else None
        if occurrence is not None and self.document_for is not None:
            path = self._doc.component_path(occurrence)
            part = self.document_for(path) if path else None
        features = list(getattr(part, "features", ()) or ())
        fid = int(target.data(0, ROLE_ID))
        index = next((i for i, f in enumerate(features) if f.id == fid), -1)
        if index < 0:
            return
        above = self.dropIndicatorPosition() == \
            QtWidgets.QAbstractItemView.AboveItem
        new = index if above else index + 1
        self.part_rollback_requested.emit(-1 if new >= len(features)
                                          else new)

    def _feature_row(self, parent, feature, owner: int, live: bool):
        """One feature of a component's part, as a row of the tree."""
        child = QtWidgets.QTreeWidgetItem(parent, [feature.name])
        sketch = getattr(feature, "sketch", None)
        pinned = (feature.type_name == "sketch" and sketch is not None
                  and getattr(sketch, "solve_message", "")
                  == "fully constrained")
        icon = getattr(feature, "icon", "feature")
        # a fully constrained sketch wears its pin here too (GitHub #39)
        child.setIcon(0, icons.pinned(icon, 16) if pinned
                      else icons.icon(icon, 16))
        child.setData(0, ROLE_ID, feature.id)
        child.setData(0, ROLE_KIND, "feature")
        child.setData(0, ROLE_OWNER, owner)
        child.setData(0, ROLE_TYPE, getattr(feature, "type_name", ""))
        child.setToolTip(0, feature.summary() + (
            "\nFully constrained" if pinned else ""))
        if getattr(feature, "error", None):
            child.setForeground(0, QtGui.QBrush(QtGui.QColor(C.error)))
        if getattr(feature, "suppressed", False):
            f = child.font(0)
            f.setItalic(True)
            child.setFont(0, f)
        if not live:
            # visible, but not yours to change until the part is
            # activated, which is the rule Inventor enforces too
            child.setForeground(0, QtGui.QBrush(QtGui.QColor(C.text_dim)))
        return child

    def _add_part_folders(self, item, part, owner: int) -> None:
        """Solid Bodies and Model States of the part edited in place."""
        bodies = [b for b in getattr(part, "bodies", []) or [] if b.valid]
        if bodies:
            folder = QtWidgets.QTreeWidgetItem(
                item, [i18n.tr("Solid Bodies") + "(%d)" % len(bodies)])
            folder.setIcon(0, icons.icon("box", 16))
            folder.setData(0, ROLE_KIND, "bodies")
            folder.setData(0, ROLE_OWNER, owner)
            folder.setForeground(0, QtGui.QBrush(QtGui.QColor(C.text_dim)))
            for body in bodies:
                label = (part.solid_label(body.name)
                         if hasattr(part, "solid_label") else body.name)
                shown = (part.body_visible(body.name)
                         if hasattr(part, "body_visible") else True)
                child = QtWidgets.QTreeWidgetItem(
                    folder, [label if shown else label + "   (hidden)"])
                child.setIcon(0, icons.icon("box", 16))
                child.setData(0, ROLE_KIND, "body")
                child.setData(0, ROLE_ID, body.name)
                child.setData(0, ROLE_OWNER, owner)
                if not shown:
                    child.setForeground(
                        0, QtGui.QBrush(QtGui.QColor(C.tree_hidden)))
            folder.setExpanded(True)

        states = getattr(part, "model_states", None)
        if states is None:
            return
        folder = QtWidgets.QTreeWidgetItem(
            item, [i18n.tr("Model States") + ": %s" % states.active])
        folder.setIcon(0, icons.icon("params", 16))
        folder.setData(0, ROLE_KIND, "states")
        folder.setData(0, ROLE_OWNER, owner)
        folder.setForeground(0, QtGui.QBrush(QtGui.QColor(C.text_dim)))
        folder.setToolTip(0, "Variations of this part. Double-click one to "
                             "make it the part; right-click for more.")
        for name in states.names():
            child = QtWidgets.QTreeWidgetItem(folder, [name])
            child.setIcon(0, icons.icon("params", 16))
            child.setData(0, ROLE_KIND, "state")
            child.setData(0, ROLE_ID, name)
            child.setData(0, ROLE_OWNER, owner)
            if name == states.active:
                f = child.font(0)
                f.setBold(True)
                child.setFont(0, f)
                child.setText(0, "%s  (active)" % name)
        folder.setExpanded(len(states) > 1)

    def _live_part(self):
        """The document of the component being edited in place."""
        if self._doc is None or self.active is None \
                or self.document_for is None:
            return None
        occurrence = self._doc.occurrence(self.active)
        path = self._doc.component_path(occurrence) if occurrence else None
        return self.document_for(path) if path else None

    def _part_folder_menu(self, menu, item, kind: str) -> bool:
        """The part tree's menus for a solid or a model state."""
        part = self._live_part()
        if part is None:
            return False
        if kind in ("states", "state"):
            states = getattr(part, "model_states", None)
            if states is None:
                return False
            name = str(item.data(0, ROLE_ID) or "")
            emit = self.model_state_requested.emit
            if kind == "state":
                act = menu.addAction("Activate")
                act.setEnabled(name != states.active)
                act.triggered.connect(lambda: emit("activate", name, ""))
                menu.addAction("Copy").triggered.connect(
                    lambda: emit("copy", name, ""))
                self.add_rename_action(
                    menu, lambda: self._rename_state(name, item),
                    enabled=name != "Primary")
                menu.addSeparator()
                delete = menu.addAction(icons.icon("delete", 16), "Delete")
                delete.setEnabled(name != "Primary")
                delete.triggered.connect(lambda: emit("delete", name, ""))
            else:
                menu.addAction("New Model State").triggered.connect(
                    lambda: emit("new", "", ""))
            return True
        if kind == "body":
            name = str(item.data(0, ROLE_ID))
            shown = part.body_visible(name)
            emit = self.body_visibility_requested.emit
            menu.addAction(icons.icon("hide", 16),
                           "Hide" if shown else "Show").triggered.connect(
                lambda: emit("hide" if shown else "show", name))
            others = menu.addAction("Hide Others")
            others.setEnabled(len(part.bodies) > 1)
            others.triggered.connect(lambda: emit("others", name))
            every = menu.addAction("Show All")
            every.setEnabled(bool(part.hidden_bodies))
            every.triggered.connect(lambda: emit("all", name))
            menu.addSeparator()
            self.add_rename_action(
                menu, lambda: self._rename_solid(part, name, item))
            return True
        return False

    def _rename_state(self, name: str,
                      item: Optional[QtWidgets.QTreeWidgetItem] = None) -> None:
        if item is None:
            item = self._find_tree_item(ROLE_KIND, ROLE_ID, "state", name)
        self.begin_inline_rename(
            item, name,
            lambda text: self.model_state_requested.emit("rename", name, text))

    def _rename_solid(self, part, name: str,
                      item: Optional[QtWidgets.QTreeWidgetItem] = None) -> None:
        current = part.solid_label(name)
        if item is None:
            item = self._find_tree_item(ROLE_KIND, ROLE_ID, "body", name)
        self.begin_inline_rename(
            item, current,
            lambda text: self.solid_rename_requested.emit(name, text))

    # -- expansion is remembered so a rebuild does not fold the tree up -----

    def _focus_active(self) -> None:
        """Open the component being edited, and fold the others away.

        A tree with every component's features open at once is a tree
        nobody can read. Only the part you stepped into is unfolded, which
        is where you are working and the only place you can change
        anything anyway.
        """
        if self.active is None:
            return
        target = None
        for item in self._iter_items():
            if item.data(0, ROLE_KIND) != "occurrence":
                continue
            if item.data(0, ROLE_ID) == self.active:
                target = item
                self.expandItem(item)
            else:
                self.collapseItem(item)
        if target is not None:
            self.scrollToItem(target,
                              QtWidgets.QAbstractItemView.PositionAtCenter)

    def _key(self, item: QtWidgets.QTreeWidgetItem) -> str:
        return "%s:%s" % (item.data(0, ROLE_KIND), item.data(0, ROLE_ID))

    def _remember_expansion(self) -> None:
        for item in self._iter_items():
            if item.childCount():
                self._expanded[self._key(item)] = item.isExpanded()

    # folded until opened: every part's own Origin opened at once made the
    # tree of a few parts a long scroll of planes and axes; the parts
    # themselves start folded too, as in Inventor
    FOLDED = ("origin", "occurrence_origin", "reps", "occurrence")

    def _restore_expansion(self) -> None:
        for item in self._iter_items():
            if item.childCount():
                folded = item.data(0, ROLE_KIND) in self.FOLDED
                item.setExpanded(self._expanded.get(self._key(item),
                                                    not folded))

    def _iter_items(self):
        it = QtWidgets.QTreeWidgetItemIterator(self)
        while it.value():
            yield it.value()
            it += 1

    # ------------------------------------------------------------ selection

    def selected_occurrence_ids(self) -> List[int]:
        return self._selected("occurrence")

    def selected_constraint_ids(self) -> List[int]:
        return self._selected("constraint")

    def _selected(self, kind: str) -> List[int]:
        """The ids picked, once each: a relationship is listed under both
        of its components, and picking it in both places is one pick."""
        out: List[int] = []
        for item in self.selectedItems():
            if item.data(0, ROLE_KIND) == kind:
                found = int(item.data(0, ROLE_ID))
                if found not in out:
                    out.append(found)
        return out

    def select_occurrences(self, ids: List[int]) -> None:
        if not ids:
            return
        self.blockSignals(True)
        self.clearSelection()
        for item in self._iter_items():
            if (item.data(0, ROLE_KIND) == "occurrence"
                    and item.data(0, ROLE_ID) in ids):
                item.setSelected(True)
        self.blockSignals(False)

    def _selection_changed(self) -> None:
        occurrences = self.selected_occurrence_ids()
        if occurrences:
            self.occurrence_selected.emit(occurrences[0])
            return
        constraints = self.selected_constraint_ids()
        if constraints:
            self.constraint_selected.emit(constraints[0])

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
        for item in self._all_items():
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

    def _all_items(self):
        stack = [self.topLevelItem(i) for i in range(self.topLevelItemCount())]
        while stack:
            item = stack.pop()
            yield item
            stack.extend(item.child(i) for i in range(item.childCount()))

    FEATURE_ICONS = {"extrude": "extrude", "sketch_holes": "hole",
                     "hole": "hole", "body": "cutout_for",
                     "joint": "finger_joint"}

    def _feature_rows(self, root, doc) -> None:
        cuts = list(getattr(doc, "cuts", None) or [])
        sketches = list(getattr(doc, "sketches", None) or [])
        if not cuts and not sketches:
            return
        end = getattr(doc, "cuts_end", None)
        made_from = {c.sketch for c in cuts
                     if c.kind in ("extrude", "sketch_holes")}

        def sketch_row(parent, held, dim=False):
            row = QtWidgets.QTreeWidgetItem(parent, [held.name])
            row.setIcon(0, icons.icon("sketch", 16))
            row.setData(0, ROLE_KIND, "asm_sketch")
            row.setData(0, ROLE_ID, held.id)
            row.setToolTip(0, "Double-click to edit it")
            if not held.visible or dim:
                row.setText(0, "%s   (hidden)" % held.name
                            if not held.visible else held.name)
                row.setForeground(0, QtGui.QBrush(QtGui.QColor(
                    C.tree_hidden)))
            return row

        def feature_row(index, cut):
            row = QtWidgets.QTreeWidgetItem(root, [cut.name])
            row.setIcon(0, icons.icon(self.FEATURE_ICONS.get(
                cut.kind, "extrude"), 16))
            row.setData(0, ROLE_KIND, "asm_feature")
            row.setData(0, ROLE_ID, cut.id)
            out = end is not None and index >= end
            error = getattr(cut, "error", "")
            if error and not out and not cut.suppressed:
                row.setForeground(0, QtGui.QBrush(QtGui.QColor(C.error)))
                row.setToolTip(0, error)
            elif cut.suppressed or out:
                row.setForeground(0, QtGui.QBrush(QtGui.QColor(
                    C.tree_hidden)))
                row.setToolTip(0, "Suppressed" if cut.suppressed else
                               "Below the End of Features: left out")
            else:
                row.setToolTip(0, "Double-click to edit it"
                               if cut.kind == "extrude" and cut.feature
                               else cut.name)
            if cut.kind in ("extrude", "sketch_holes"):
                held = doc.sketch(cut.sketch)
                if held is not None:
                    sketch_row(row, held, dim=cut.suppressed or out)
            return row

        for index, cut in enumerate(cuts):
            if end is None or index < end:
                feature_row(index, cut)
        for held in sketches:
            if held.id not in made_from:
                sketch_row(root, held)
        marker = QtWidgets.QTreeWidgetItem(root, [i18n.tr("End of Features")])
        marker.setIcon(0, icons.icon("rollback", 16))
        marker.setData(0, ROLE_KIND, "asm_end")
        marker.setToolTip(0, "Drag it up or down: the features below it are "
                             "left out")
        for index, cut in enumerate(cuts):
            if end is not None and index >= end:
                feature_row(index, cut)

    DRAGGED = ("asm_end", "part_end")

    def startDrag(self, actions) -> None:
        """Only the End of Features, and the End of Part of the part edited
        in place, are dragged about in this tree."""
        item = self.currentItem()
        if item is None or item.data(0, ROLE_KIND) not in self.DRAGGED:
            return
        super().startDrag(actions)

    def dragMoveEvent(self, event) -> None:
        item = self.currentItem()
        if item is None or item.data(0, ROLE_KIND) not in self.DRAGGED:
            event.ignore()
            return
        super().dragMoveEvent(event)

    def dropEvent(self, event) -> None:
        """The End of Features let go of: after the feature it lands on,
        before it on the thin line above, at the end anywhere else."""
        source = self.currentItem()
        target = self.itemAt(event.position().toPoint())
        event.setDropAction(QtCore.Qt.IgnoreAction)
        event.accept()
        if source is not None and source.data(0, ROLE_KIND) == "part_end":
            self._drop_part_end(target)
            return
        if source is None or source.data(0, ROLE_KIND) != "asm_end" \
                or self._doc is None:
            return
        cuts = list(getattr(self._doc, "cuts", None) or [])
        while target is not None and target.data(0, ROLE_KIND) == \
                "asm_sketch" and target.parent() is not None:
            target = target.parent()
        if target is None or target.data(0, ROLE_KIND) != "asm_feature":
            self.sketch_action_requested.emit("end", -1)
            return
        index = next((i for i, c in enumerate(cuts)
                      if c.id == int(target.data(0, ROLE_ID))), -1)
        if index < 0:
            return
        above = self.dropIndicatorPosition() == \
            QtWidgets.QAbstractItemView.AboveItem
        new_end = index if above else index + 1
        self.sketch_action_requested.emit(
            "end", -1 if new_end >= len(cuts) else new_end)

    def _clicked(self, item: QtWidgets.QTreeWidgetItem, _col: int) -> None:
        """A feature of the part being edited in place, or an origin plane,
        clicked: passed on as the part's own tree passes it, so Pattern,
        Mirror and the rest can take features and planes from here too."""
        kind = item.data(0, ROLE_KIND)
        if kind == "work":
            self.work_clicked.emit(int(item.data(0, ROLE_ID)))
            return
        if kind in ("part_plane", "part_axis", "part_origin_point"):
            self.item_clicked.emit({"part_plane": "plane",
                                    "part_axis": "axis",
                                    "part_origin_point": "origin_point"}[kind],
                                   str(item.data(0, ROLE_ID)))
            return
        if kind == "feature" and self.active is not None \
                and item.data(0, ROLE_OWNER) == self.active:
            self.item_clicked.emit("feature", str(item.data(0, ROLE_ID)))
        elif kind == "plane":
            self.item_clicked.emit("plane", str(item.data(0, ROLE_ID)))
            if self.active is None:
                # the assembly's own origin plane, into a constraint
                # (GitHub #46)
                self.origin_clicked.emit(0, str(item.data(0, ROLE_ID)))
        elif kind == "origin_item" and not int(
                item.data(0, ROLE_OWNER) or 0) and self.active is None:
            self.origin_clicked.emit(0, str(item.data(0, ROLE_ID)))
        elif kind == "origin_item" and int(item.data(0, ROLE_OWNER) or 0):
            self.origin_clicked.emit(int(item.data(0, ROLE_OWNER)),
                                     str(item.data(0, ROLE_ID)))

    def _entered(self, item: QtWidgets.QTreeWidgetItem, _col: int) -> None:
        self._point_at(item)
        kind = item.data(0, ROLE_KIND) if item is not None else None
        if kind == "occurrence":
            self._set_hovered(("occurrence", int(item.data(0, ROLE_ID)), 0))
        elif kind == "frame_member":
            self._set_hovered(("frame_member", int(item.data(0, ROLE_ID)),
                               int(item.data(0, ROLE_OWNER))))
        elif kind == "feature" and self.active is not None                 and item.data(0, ROLE_OWNER) == self.active:
            # a feature of the part edited in place, lit up in the view as
            # its own tree does (GitHub #39)
            self._set_hovered(("feature", int(item.data(0, ROLE_ID)),
                               int(self.active)))
        elif kind == "work":
            self._set_hovered(("work", int(item.data(0, ROLE_ID)), 0))
        elif kind in ("origin_item", "plane"):
            # an origin's plane, axis or point: the assembly's, or a part's
            self._set_hovered(("origin:%s" % item.data(0, ROLE_ID),
                               int(item.data(0, ROLE_OWNER) or 0), 0))
        else:
            self._set_hovered(("", 0, 0))

    def _set_hovered(self, hovered: Tuple[str, int, int]) -> None:
        if hovered != self._hovered:
            self._hovered = hovered
            self.hovered_changed.emit(*hovered)

    # -- the eye in front of a row, the pencil at its end --------------------

    _over = QtCore.QPersistentModelIndex()
    PENCIL = 20

    def _point_at(self, item) -> None:
        """The row under the pointer, which shows what can be clicked."""
        self._over = QtCore.QPersistentModelIndex(
            self.indexFromItem(item) if item is not None
            else QtCore.QModelIndex())
        self.viewport().update()

    def pencil_rect(self, index) -> QtCore.QRect:
        """Where a component's pencil goes, at the right of what is in
        sight of its row; none on the one being edited already."""
        if index.data(ROLE_KIND) != "occurrence" \
                or index.data(ROLE_ID) == self.active:
            return QtCore.QRect()
        row = self.visualRect(index)
        return QtCore.QRect(self.viewport().width() - self.PENCIL - 2,
                            row.top() + 1, self.PENCIL, row.height() - 2)

    def pencil_at(self, at: QtCore.QPoint):
        item = self.itemAt(at)
        if item is None:
            return None
        return item if self.pencil_rect(
            self.indexFromItem(item)).contains(at) else None

    EYE_TIP = ("Click to hide or show. Without the pointer on it, a filled "
               "dot is a component its constraints hold completely, a hollow "
               "one can still move, and a grounded one has none.")

    def eye_at(self, at: QtCore.QPoint):
        """The row whose eye is at a point of the tree, or None."""
        item = self.itemAt(at)
        if item is None or not item.data(0, ROLE_FREEDOM):
            return None
        rect = self.visualItemRect(item)
        rect.setWidth(DOT + 2)
        return item if rect.contains(at) else None

    def mousePressEvent(self, event) -> None:           # noqa: N802
        at = event.position().toPoint()
        left = event.button() == QtCore.Qt.LeftButton
        item = self.eye_at(at) if left else None
        pencil = self.pencil_at(at) if left and item is None else None
        self._on_eye = item is not None or pencil is not None
        if pencil is not None:
            # once the click is over: the tree is made again by it
            oid = int(pencil.data(0, ROLE_ID))
            QtCore.QTimer.singleShot(
                0, lambda: self.occurrence_activated.emit(oid))
            return
        if item is None:
            super().mousePressEvent(event)
            return
        kind = item.data(0, ROLE_KIND)
        hidden = bool(item.data(0, ROLE_HIDDEN))
        if kind == "origin":
            self.planes_set.emit(hidden)
            return
        if kind == "plane":
            self.plane_visibility_toggled.emit(str(item.data(0, ROLE_ID)))
            return
        if kind == "occurrence_origin":
            self.origin_visibility_toggled.emit(int(item.data(0, ROLE_ID)), "")
            return
        if kind == "origin_item":
            self.origin_visibility_toggled.emit(
                int(item.data(0, ROLE_OWNER)), str(item.data(0, ROLE_ID)))
            return
        # what is picked stays picked; the eye of one of several is for all
        oid = int(item.data(0, ROLE_ID))
        picked = self.selected_occurrence_ids()
        self.visibility_set.emit(picked if oid in picked else [oid],
                                 bool(item.data(0, ROLE_HIDDEN)))

    def mouseMoveEvent(self, event) -> None:            # noqa: N802
        if not getattr(self, "_on_eye", False):
            super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:         # noqa: N802
        if getattr(self, "_on_eye", False):
            self._on_eye = False
            return
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event) -> None:     # noqa: N802
        # two quick clicks on the eye: off and on, and nothing opened
        at = event.position().toPoint()
        if self.eye_at(at) is not None:
            self.mousePressEvent(event)
            return
        if self.pencil_at(at) is not None:
            return
        super().mouseDoubleClickEvent(event)

    def viewportEvent(self, event) -> bool:             # noqa: N802
        if event.type() == QtCore.QEvent.ToolTip:
            item = self.eye_at(event.pos())
            tip = ""
            if item is not None:
                tip = self.EYE_TIP if item.data(0, ROLE_KIND) \
                    == "occurrence" else "Click to hide or show"
            elif self.pencil_at(event.pos()) is not None:
                tip = "Edit in Place"
            if tip:
                QtWidgets.QToolTip.showText(event.globalPos(),
                                            i18n.tr(tip), self)
                return True
        return super().viewportEvent(event)

    def leaveEvent(self, event) -> None:
        self._point_at(None)
        self._set_hovered(("", 0, 0))
        super().leaveEvent(event)

    def _double_clicked(self, item: QtWidgets.QTreeWidgetItem,
                        _col: int) -> None:
        kind = item.data(0, ROLE_KIND)
        if kind == "state" and self.active is not None \
                and item.data(0, ROLE_OWNER) == self.active:
            self.model_state_requested.emit(
                "activate", str(item.data(0, ROLE_ID)), "")
            return
        if kind == "feature":
            if item.data(0, ROLE_OWNER) == self.active:
                self.feature_activated.emit(int(item.data(0, ROLE_ID)))
            else:
                # the part has to be activated first, which is what
                # double-clicking the component itself does
                self.occurrence_activated.emit(
                    int(item.data(0, ROLE_OWNER)))
            return
        if kind == "rep":
            self.representation_requested.emit(
                "activate", str(item.data(0, ROLE_ID)), "")
            return
        if kind in ("work", "work_relation"):
            self.work_action_requested.emit("edit",
                                            int(item.data(0, ROLE_ID)))
            return
        if kind == "asm_sketch":
            self.sketch_action_requested.emit("edit",
                                              int(item.data(0, ROLE_ID)))
            return
        if kind == "part_plane":
            self.part_plane_requested.emit("sketch",
                                           str(item.data(0, ROLE_ID)))
            return
        if kind == "asm_feature":
            self.sketch_action_requested.emit("edit_feature",
                                              int(item.data(0, ROLE_ID)))
            return
        if kind == "occurrence":
            self.occurrence_activated.emit(int(item.data(0, ROLE_ID)))
        elif kind == "frame_member":
            # its part, opened to work on as a part
            self.frame_action_requested.emit(
                "open", int(item.data(0, ROLE_OWNER)),
                [int(item.data(0, ROLE_ID))])
        elif kind == "constraint":
            self.constraint_activated.emit(int(item.data(0, ROLE_ID)))
        elif kind == "plane":
            self.plane_visibility_toggled.emit(str(item.data(0, ROLE_ID)))
        elif kind == "empty":
            self.place_requested.emit()

    # ------------------------------------------------------------- commands

    def _menu(self, pos: QtCore.QPoint) -> None:
        item = self.itemAt(pos)
        if item is None or self._doc is None:
            # on nothing: just the folding
            show_tree_menu(None, self, pos)
            return
        kind = item.data(0, ROLE_KIND)
        menu = QtWidgets.QMenu(self)
        if kind in ("reps", "rep"):
            self._rep_menu(menu, item, kind)
            show_tree_menu(menu, self, pos)
            return

        if kind == "frame_member":
            if not item.isSelected():
                self.clearSelection()
                item.setSelected(True)
            frame_oid, member_ids = self.selected_frame_members()
            self._frame_menu(menu, frame_oid, member_ids)
            show_tree_menu(menu, self, pos)
            return

        if (kind in ("bodies", "body", "states", "state")
                and self.active is not None
                and item.data(0, ROLE_OWNER) == self.active):
            if self._part_folder_menu(menu, item, kind):
                show_tree_menu(menu, self, pos)
            return

        if kind == "asm_sketch" and self._doc is not None:
            sid = int(item.data(0, ROLE_ID))
            held = self._doc.sketch(sid)
            if held is not None:
                menu.addAction(icons.icon("edit", 16), "Edit Sketch"
                               ).triggered.connect(
                    lambda: self.sketch_action_requested.emit("edit", sid))
                shown = menu.addAction("Visible")
                shown.setCheckable(True)
                shown.setChecked(held.visible)
                shown.triggered.connect(
                    lambda: self.sketch_action_requested.emit("visible", sid))
                menu.addSeparator()
                menu.addAction(icons.icon("delete", 16), "Delete"
                               ).triggered.connect(
                    lambda: self.sketch_action_requested.emit("delete", sid))
                show_tree_menu(menu, self, pos)
            return

        if kind == "asm_feature" and self._doc is not None:
            cid = int(item.data(0, ROLE_ID))
            cuts = list(self._doc.cuts)
            cut = next((c for c in cuts if c.id == cid), None)
            if cut is not None:
                if cut.kind == "extrude" and cut.feature:
                    menu.addAction(icons.icon("edit", 16), "Edit Feature"
                                   ).triggered.connect(
                        lambda: self.sketch_action_requested.emit(
                            "edit_feature", cid))
                off = menu.addAction("Suppress Features")
                off.setCheckable(True)
                off.setChecked(cut.suppressed)
                off.triggered.connect(
                    lambda: self.sketch_action_requested.emit("suppress",
                                                              cid))
                index = cuts.index(cut)
                menu.addAction(icons.icon("rollback", 16),
                               "Move End of Features Here"
                               ).triggered.connect(
                    lambda: self.sketch_action_requested.emit(
                        "end", -1 if index + 1 >= len(cuts) else index + 1))
                menu.addSeparator()
                menu.addAction(icons.icon("delete", 16), "Delete"
                               ).triggered.connect(
                    lambda: self.sketch_action_requested.emit("delete_cut",
                                                              cid))
                show_tree_menu(menu, self, pos)
            return

        if kind == "part_plane":
            key = str(item.data(0, ROLE_ID))
            menu.addAction(icons.icon("sketch", 16), "New Sketch"
                           ).triggered.connect(
                lambda: self.part_plane_requested.emit("sketch", key))
            menu.addAction("Visibility").triggered.connect(
                lambda: self.part_plane_requested.emit("visible", key))
            show_tree_menu(menu, self, pos)
            return

        if kind == "part_end":
            menu.addAction(icons.icon("rollback", 16), "Roll to End"
                           ).triggered.connect(
                lambda: self.part_rollback_requested.emit(-1))
            show_tree_menu(menu, self, pos)
            return

        if kind == "asm_end" and self._doc is not None:
            menu.addAction(icons.icon("rollback", 16), "Move to End"
                           ).triggered.connect(
                lambda: self.sketch_action_requested.emit("end", -1))
            show_tree_menu(menu, self, pos)
            return

        if kind in ("work", "work_relation") and self._doc is not None:
            wid = int(item.data(0, ROLE_ID))
            w = self._doc.work_item(wid)
            if w is not None:
                menu.addAction(icons.icon("edit", 16), "Edit..."
                               ).triggered.connect(
                    lambda: self.work_action_requested.emit("edit", wid))
                if asm_work.followed(w):
                    menu.addAction(
                        "Free: Keep It Where It Is").triggered.connect(
                        lambda: self.work_action_requested.emit("free", wid))
                shown = menu.addAction("Visible")
                shown.setCheckable(True)
                shown.setChecked(w.visible)
                shown.triggered.connect(
                    lambda: self.work_action_requested.emit("visible", wid))
                menu.addSeparator()
                menu.addAction(icons.icon("delete", 16), "Delete"
                               ).triggered.connect(
                    lambda: self.work_action_requested.emit("delete", wid))
                show_tree_menu(menu, self, pos)
            return

        if kind == "feature" and item.data(0, ROLE_OWNER) == self.active:
            # a feature of the part edited in place, as its own tree has it
            fid = int(item.data(0, ROLE_ID))
            if self.part_menu is not None:
                part = self.part_menu(fid)
                if part is not None:
                    show_tree_menu(part, self, pos)
                    return
            menu.addAction(icons.icon("edit", 16), "Edit Feature"
                           ).triggered.connect(
                lambda: self.feature_activated.emit(fid))
            if item.data(0, ROLE_TYPE) == "workplane":
                menu.addAction(icons.icon("sketch", 16), "New Sketch"
                               ).triggered.connect(
                    lambda: self.plane_action_requested.emit("sketch", fid))
                menu.addAction("Edit Offset...").triggered.connect(
                    lambda: self.plane_action_requested.emit("offset", fid))
                menu.addAction(icons.icon("redefine", 16), "Redefine"
                               ).triggered.connect(
                    lambda: self.plane_action_requested.emit("redefine",
                                                             fid))
            show_tree_menu(menu, self, pos)
            return

        if kind == "occurrence":
            oid = int(item.data(0, ROLE_ID))
            occurrence = self._doc.occurrence(oid)
            if occurrence is None:
                return

            if getattr(self._doc, "frame", None) is not None:
                # in the frame itself its parts are its members
                if not item.isSelected():
                    self.clearSelection()
                    item.setSelected(True)
                frame_oid, member_ids = self.selected_frame_members()
                if member_ids:
                    self._frame_menu(menu, frame_oid, member_ids)
                    menu.addSeparator()

            here = menu.addAction(icons.icon("edit_in_place", 16),
                                  "Edit in Place")
            here.setToolTip("Edit it here, where it sits in the assembly")
            here.triggered.connect(
                lambda: self.occurrence_activated.emit(oid))
            # GitHub #35: the part on its own, in a tab of its own
            open_tab = menu.addAction(icons.icon("open", 16),
                                      "Open in New Tab")
            open_tab.setToolTip("Open the file this component places in its "
                                "own tab, or go to that tab if it is open")
            open_tab.triggered.connect(lambda: self.open_requested.emit(oid))

            if (occurrence.error or "").startswith("file not found"):
                locate = menu.addAction(icons.icon("open", 16),
                                        "Find Missing File...")
                locate.setToolTip(
                    "Show where this file is now; every other missing file "
                    "from the same folder is found with it")
                locate.triggered.connect(
                    lambda: self.locate_requested.emit(oid))
            replace = menu.addAction(icons.icon("replace", 16), "Replace...")
            replace.setToolTip("Another file in its place, its constraints "
                               "kept where the new part has the same faces "
                               "or ports")
            replace.triggered.connect(
                lambda: self.replace_requested.emit(oid))
            for what, label, tip in (
                    ("fit", "Fit Automatically",
                     "Into the closest free hole or onto the shaft its "
                     "size"),
                    ("place_patterned", "Place Patterned",
                     "Put in one hole by its port: into every other hole "
                     "like it"),
                    ("stack", "Stack...", "Copies back to back")):
                act = menu.addAction(label)
                act.setToolTip(tip)
                act.triggered.connect(
                    lambda _c=False, w=what: self.action_requested.emit(w,
                                                                        oid))
            if str(occurrence.ref.path).lower().endswith(".icasm"):
                flex = menu.addAction("Flexible...")
                flex.setToolTip("Its own positions here: a representation, "
                                "or its constraints' values")
                flex.triggered.connect(
                    lambda: self.action_requested.emit("flexible", oid))
            from ..core import standard_parts
            if standard_parts.spec_of(self._doc.component_path(occurrence)):
                change = menu.addAction(icons.icon("change_size", 16),
                                        "Change Size...")
                change.setToolTip("Its size, and its length, from the "
                                  "library again")
                change.triggered.connect(
                    lambda: self.change_size_requested.emit(oid))

            from ..core import frames
            path = self._doc.component_path(occurrence)
            fd = frames.read_frame(path) if path and \
                path.lower().endswith(".icasm") else None
            if fd is not None and fd.members:
                # the whole frame: every member of it
                menu.addSeparator()
                self._frame_menu(menu.addMenu(icons.icon("frame_assembly", 16),
                                              "Frame Generator"),
                                 oid, [m.id for m in fd.members])

            from .browser import add_file_actions, add_move_action

            class _Placed:
                path = self._doc.component_path(occurrence) or ""

            if not item.isSelected():
                self.clearSelection()
                item.setSelected(True)
            add_file_actions(
                menu, _Placed,
                lambda: self.properties_requested.emit(oid),
                lambda: self.open_location_requested.emit(oid),
                lambda: self.copy_requested.emit(oid))

            menu.addSeparator()
            ground = menu.addAction("Grounded")
            ground.setCheckable(True)
            ground.setChecked(occurrence.grounded)
            ground.setToolTip("A grounded component never moves when the "
                              "constraints are solved")
            ground.triggered.connect(lambda: self.ground_toggled.emit(oid))

            from ..core.adaptive import links_for
            links = [link for link in links_for(self._doc, oid)
                     if link.target == oid]
            if links:
                adaptive = menu.addAction("Adaptive")
                adaptive.setCheckable(True)
                adaptive.setChecked(any(link.adaptive for link in links))
                adaptive.setToolTip(
                    "Its sketches follow the edges they were projected from "
                    "on other components. Off, they stay where they are.")
                adaptive.triggered.connect(
                    lambda: self.adaptive_toggled.emit(oid))

            visible = menu.addAction("Visible")
            visible.setCheckable(True)
            visible.setChecked(occurrence.visible)
            visible.triggered.connect(
                lambda: self.visibility_toggled.emit(oid))

            see_through = menu.addAction("Transparent")
            see_through.setCheckable(True)
            see_through.setChecked(occurrence.transparent)
            see_through.setToolTip(
                "Draw it see-through, to look at what is behind or inside it")
            see_through.triggered.connect(
                lambda: self.transparency_toggled.emit(oid))

            if occurrence.weld:
                size = menu.addAction("Edit Weld Size...")
                size.triggered.connect(
                    lambda: self.weld_size_requested.emit(oid))

            layout_only = menu.addAction("Reference")
            layout_only.setCheckable(True)
            layout_only.setChecked(occurrence.reference)
            layout_only.setToolTip(
                "Here to lay things out by: left out of the parts list, the "
                "weight and the clash check")
            layout_only.triggered.connect(
                lambda: self.reference_toggled.emit(oid))

            from ..core.rigid import group_of
            held = group_of(self._doc, oid)
            together = menu.addAction("Release from Group" if held
                                      else "Fix Together")
            together.setToolTip(
                "Several components moving as one: select them first")
            together.triggered.connect(
                lambda: self.together_requested.emit(oid))

            isolate = menu.addAction("Isolate")
            isolate.setToolTip("Hide everything except this component")
            isolate.triggered.connect(lambda: self.isolate_requested.emit(oid))

            for text, what in (("Animate Component...", "component"),
                               ("Animate Fade...", "fade")):
                animate = menu.addAction(icons.icon("st_" + what, 16), text)
                animate.setToolTip("Put it on Studio's timeline")
                animate.triggered.connect(
                    lambda _c=False, w=what: self.action_requested.emit(
                        "animate_" + w, oid))

            suppress = menu.addAction(
                icons.icon("suppress", 16),
                "Unsuppress" if occurrence.suppressed else "Suppress")
            suppress.triggered.connect(lambda: self.suppress_toggled.emit(oid))

            menu.addSeparator()
            self.add_rename_action(
                menu, lambda: self._rename(oid, occurrence.label, item))
            if not occurrence.weld:
                # right under it: that one names the component in this
                # tree and leaves its file alone, as Inventor's does
                add_move_action(menu, _Placed.path,
                                lambda: self.move_file_requested.emit(oid))
            delete = menu.addAction(icons.icon("delete", 16), "Delete")
            delete.triggered.connect(
                lambda: self._delete_from_menu("occurrence", oid))

        elif kind == "constraint":
            cid = int(item.data(0, ROLE_ID))
            constraint = self._doc.constraint(cid)
            if constraint is None:
                return
            edit = menu.addAction(icons.icon("edit", 16), "Edit")
            edit.triggered.connect(lambda: self.constraint_activated.emit(cid))
            menu.addSeparator()
            suppress = menu.addAction(
                icons.icon("suppress", 16),
                "Unsuppress" if constraint.suppressed else "Suppress")
            suppress.triggered.connect(
                lambda: self.constraint_suppress_toggled.emit(cid))
            limits = menu.addAction("Limits...")
            limits.setToolTip("The least and most it may go to")
            limits.triggered.connect(
                lambda: self.action_requested.emit("limits", cid))
            drive = menu.addAction("Drive...")
            drive.setToolTip("Step its value and watch the assembly move")
            drive.triggered.connect(
                lambda: self.action_requested.emit("drive", cid))
            animate = menu.addAction(icons.icon("st_constraint", 16),
                                     "Animate Constraint...")
            animate.setToolTip("Put it on Studio's timeline")
            animate.triggered.connect(lambda: self.action_requested.emit(
                "animate_constraint", cid))
            delete = menu.addAction(icons.icon("delete", 16), "Delete")
            delete.triggered.connect(
                lambda: self._delete_from_menu("constraint", cid))

        elif kind == "plane":
            key = str(item.data(0, ROLE_ID))
            visible = menu.addAction("Visible")
            visible.setCheckable(True)
            visible.setChecked(key not in self.hidden_planes)
            visible.triggered.connect(
                lambda: self.plane_visibility_toggled.emit(key))

        elif kind == "origin_item" and int(item.data(0, ROLE_OWNER) or 0) \
                and str(item.data(0, ROLE_ID)) != "point":
            # Inventor's: a part's origin plane or axis made visible stays
            # in the view, to be picked there for a constraint (#33)
            oid = int(item.data(0, ROLE_OWNER))
            key = str(item.data(0, ROLE_ID))
            visible = menu.addAction("Visible")
            visible.setCheckable(True)
            visible.setChecked("%d:%s" % (oid, key) in self.shown_origins)
            visible.triggered.connect(
                lambda: self.origin_visibility_toggled.emit(oid, key))

        elif kind == "occurrence_origin":
            oid = int(item.data(0, ROLE_ID))
            mine = [k for k in self.shown_origins
                    if k.startswith("%d:" % oid)]
            visible = menu.addAction("Visible")
            visible.setCheckable(True)
            visible.setChecked(bool(mine))
            visible.setToolTip("Its origin planes and axes in the view, to "
                               "pick for a constraint")
            visible.triggered.connect(
                lambda: self.origin_visibility_toggled.emit(oid, ""))

        else:
            if kind == "root":
                from .browser import add_drawing_actions, add_file_actions

                add_drawing_actions(menu, self._doc,
                                    "Create Drawing from Assembly",
                                    self.create_drawing_requested.emit,
                                    self.open_drawing_requested.emit)
                add_file_actions(
                    menu, self._doc,
                    lambda: self.properties_requested.emit(0),
                    lambda: self.open_location_requested.emit(0),
                    lambda: self.copy_requested.emit(0),
                    lambda: self.move_file_requested.emit(0))
                menu.addSeparator()
            place = menu.addAction(icons.icon("place", 16),
                                   "Place Component...")
            place.triggered.connect(self.place_requested.emit)
            if kind == "root":
                hidden = [o.id for o in self._doc.occurrences
                          if not o.visible]
                every = menu.addAction("Show All Components")
                every.triggered.connect(
                    lambda: self.visibility_set.emit(hidden, True))

        show_tree_menu(menu, self, pos)

    def _rep_menu(self, menu, item, kind) -> None:
        from ..core.asmtools import MASTER
        emit = self.representation_requested.emit
        new = menu.addAction(icons.icon("representations", 16),
                             "New Representation...")

        def ask_new():
            text, ok = QtWidgets.QInputDialog.getText(
                self, "New Representation", "Name (keeps the assembly as "
                "it is now):")
            if ok and text.strip():
                emit("new", text.strip(), "")
        new.triggered.connect(ask_new)
        if kind != "rep":
            return
        name = str(item.data(0, ROLE_ID))
        menu.addSeparator()
        menu.addAction("Activate").triggered.connect(
            lambda: emit("activate", name, ""))
        menu.addAction("Update from Now").triggered.connect(
            lambda: emit("update", name, ""))
        if name != MASTER:
            self.add_rename_action(
                menu, lambda: self.begin_inline_rename(
                    item, name, lambda text: emit("rename", name, text)))
            menu.addAction(icons.icon("delete", 16), "Delete").triggered\
                .connect(lambda: emit("delete", name, ""))

    def _rename(self, occurrence_id: int, current: str,
                item: Optional[QtWidgets.QTreeWidgetItem] = None) -> None:
        if item is None:
            item = self._find_tree_item(ROLE_KIND, ROLE_ID,
                                        "occurrence", occurrence_id)
        self.begin_inline_rename(
            item, current,
            lambda text: self.occurrence_rename_requested.emit(
                occurrence_id, text))

    def _delete_from_menu(self, kind: str, item_id: int) -> None:
        """Delete on a right click: the whole selection when the item is
        part of it, otherwise just the item that was clicked."""
        occurrences = self.selected_occurrence_ids()
        constraints = self.selected_constraint_ids()
        chosen = occurrences if kind == "occurrence" else constraints
        if item_id in chosen:
            self.delete_requested.emit(occurrences, constraints)
        elif kind == "occurrence":
            self.occurrence_delete_requested.emit(item_id)
        else:
            self.constraint_delete_requested.emit(item_id)

    def _selected_part_features(self) -> List[int]:
        """Features of the part edited in place that are selected."""
        if self.active is None:
            return []
        return [int(i.data(0, ROLE_ID)) for i in self.selectedItems()
                if i.data(0, ROLE_KIND) == "feature"
                and i.data(0, ROLE_OWNER) == self.active]

    def keyPressEvent(self, event: QtGui.QKeyEvent) -> None:
        features = self._selected_part_features()
        if features and event.key() == QtCore.Qt.Key_Delete                 and self.part_delete is not None:
            self.part_delete(features[0])
            return
        if features and event.key() == QtCore.Qt.Key_F2                 and self.part_rename is not None:
            self.part_rename(features[0])
            return
        if event.key() == QtCore.Qt.Key_Delete:
            occurrences = self.selected_occurrence_ids()
            constraints = self.selected_constraint_ids()
            if occurrences or constraints:
                self.delete_requested.emit(occurrences, constraints)
                return
            # a work plane, axis or point, or one of the assembly's own
            # sketches or features
            for item in self.selectedItems():
                kind = item.data(0, ROLE_KIND)
                key = item.data(0, ROLE_ID)
                if kind == "work":
                    self.work_action_requested.emit("delete", int(key))
                    return
                if kind == "asm_sketch":
                    self.sketch_action_requested.emit("delete", int(key))
                    return
                if kind == "asm_feature":
                    self.sketch_action_requested.emit("delete_cut", int(key))
                    return
        elif event.key() == QtCore.Qt.Key_F2:
            ids = self.selected_occurrence_ids()
            if ids and self._doc:
                occurrence = self._doc.occurrence(ids[0])
                if occurrence:
                    self._rename(ids[0], occurrence.label)
            return
        super().keyPressEvent(event)


class AssemblyBrowserPanel(QtWidgets.QWidget):
    """The assembly tree, with Inventor's two ways of looking at it.

    Assembly and Modeling are not two trees. They are the same components
    in the same order, and only what a component expands into changes: the
    relationships that hold it, or the features it is made of. That is why
    stepping into a part does not make the rest of the assembly vanish -
    the tree never went anywhere.
    """

    MODES = (("assembly", "Assembly"), ("modeling", "Modeling"))

    def __init__(self, tree, parent=None) -> None:
        super().__init__(parent)
        self.tree = tree
        tree.setParent(self)

        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        bar = QtWidgets.QWidget(self)
        bar.setObjectName("BrowserModeBar")
        bar.setAttribute(QtCore.Qt.WA_StyledBackground, True)
        row = QtWidgets.QHBoxLayout(bar)
        row.setContentsMargins(6, 2, 6, 0)
        row.setSpacing(2)

        self.buttons = {}
        for key, label in self.MODES:
            button = QtWidgets.QToolButton(bar)
            button.setObjectName("BrowserModeTab")
            button.setText(label)
            button.setCheckable(True)
            button.setCursor(QtCore.Qt.PointingHandCursor)
            button.clicked.connect(
                lambda _=False, k=key: self.set_mode(k))
            if self.buttons:
                line = QtWidgets.QFrame(bar)
                line.setObjectName("BrowserModeLine")
                line.setFixedSize(1, 13)
                row.addWidget(line, 0, QtCore.Qt.AlignVCenter)
            row.addWidget(button)
            self.buttons[key] = button
        row.addStretch(1)

        layout.addWidget(bar)
        layout.addWidget(tree, 1)
        self.set_mode(tree.mode)

    def set_mode(self, key: str) -> None:
        for name, button in self.buttons.items():
            button.setChecked(name == key)
        self.tree.set_mode(key)

    def sync(self) -> None:
        """Follow the tree, which the application may have switched."""
        for name, button in self.buttons.items():
            button.setChecked(name == self.tree.mode)
