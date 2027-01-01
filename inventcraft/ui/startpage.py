"""The start page: what InventCraft shows before a document is open.

Modelled on Inventor's home screen - a New/Open rail on the left, a list of
recent documents on the right, each with the thumbnail stored inside its own
archive.
"""

from __future__ import annotations

import os
from typing import Optional

from PySide6 import QtCore, QtGui, QtWidgets

from .. import APP_NAME, __version__
from ..core import fileformat
from . import icons
from . import projects as projects_ui
from .theme import C, WORDMARK_STACK

class NewDocumentButton(QtWidgets.QToolButton):
    """One of the three big New tiles."""

    def __init__(self, icon_name: str, title: str, subtitle: str,
                 enabled: bool = True, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("StartTile")
        self.setCursor(QtCore.Qt.PointingHandCursor)
        self.setFixedSize(168, 132)
        self.setEnabled(enabled)

        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(10, 14, 10, 10)
        layout.setSpacing(4)

        badge = QtWidgets.QLabel()
        badge.setPixmap(icons.pixmap(icon_name, 46, self.devicePixelRatioF()))
        badge.setAlignment(QtCore.Qt.AlignCenter)
        layout.addWidget(badge)

        caption = QtWidgets.QLabel(title)
        caption.setAlignment(QtCore.Qt.AlignCenter)
        caption.setStyleSheet("font-size: 13px; font-weight: 600; color: %s;"
                              % (C.text if enabled else C.text_dim))
        layout.addWidget(caption)

        note = QtWidgets.QLabel(subtitle)
        note.setAlignment(QtCore.Qt.AlignCenter)
        note.setWordWrap(True)
        note.setStyleSheet("font-size: 10px; color: %s;" % C.text_dim)
        layout.addWidget(note)


class StartPage(QtWidgets.QWidget):
    """Shown in place of the model view until a document is open."""

    new_requested = QtCore.Signal(str)      # document type
    open_requested = QtCore.Signal()
    open_path_requested = QtCore.Signal(str)
    project_changed = QtCore.Signal()
    workspace_picked = QtCore.Signal(str)
    level_picked = QtCore.Signal(str)
    describe_requested = QtCore.Signal(str)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("StartPage")
        # the recent list belongs to the project, so switching project
        # switches which files the home page offers
        self.projects = projects_ui.manager()

        root = QtWidgets.QHBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        root.addWidget(self._build_rail())
        root.addWidget(self._build_body(), 1)

        self.setStyleSheet("""
            #StartPage { background: %s; }
            #StartRail { background: %s; border-right: 1px solid %s; }
            /* every QWidget is given the window colour, and a label takes
               it literally - which paints a box behind the text a shade off
               whatever it is sitting on.  Labels have no business having a
               background of their own. */
            #StartRail QLabel, #StartTile QLabel { background: transparent; }
            #StartTile {
                background: %s;
                border: 1px solid %s;
                border-radius: 4px;
            }
            #StartTile:hover { border-color: %s; background: %s; }
            #StartTile:disabled { background: %s; }
        """ % (C.window, C.panel, C.border, C.panel_alt, C.border,
               C.accent, C.border, C.panel))

        self.refresh()

    # ------------------------------------------------------------ building

    def _build_rail(self) -> QtWidgets.QWidget:
        rail = QtWidgets.QWidget()
        rail.setObjectName("StartRail")
        rail.setFixedWidth(228)

        layout = QtWidgets.QVBoxLayout(rail)
        layout.setContentsMargins(22, 28, 22, 22)
        layout.setSpacing(10)

        # the mark and the wordmark sit together, the way they do on the
        # application icon, so the two read as one thing
        lockup = QtWidgets.QHBoxLayout()
        lockup.setSpacing(10)
        lockup.setContentsMargins(0, 0, 0, 0)

        # No tile behind it here.  The icon needs one to sit on a taskbar; a
        # lockup on a panel does not, and the tile is the darker square that
        # shows up round the mark.  The wordmark takes the mark's own colour
        # so the two never drift apart.
        mark = QtWidgets.QLabel()
        mark.setPixmap(icons.brand_pixmap(44, self.devicePixelRatioF()))
        mark.setFixedSize(44, 44)
        lockup.addWidget(mark)

        title = QtWidgets.QLabel(APP_NAME)
        title.setStyleSheet(
            "font-family: %s; font-size: 20px; font-weight: 800;"
            " letter-spacing: 1px; color: %s;"
            % (WORDMARK_STACK, C.wordmark))
        lockup.addWidget(title)
        lockup.addStretch(1)
        layout.addLayout(lockup)

        # which project the work goes into, right under the name, because
        # it decides where every save lands
        project_row = QtWidgets.QHBoxLayout()
        project_row.setSpacing(6)
        caption = QtWidgets.QLabel("Project")
        caption.setProperty("hint", True)
        project_row.addWidget(caption)
        self.project_button = QtWidgets.QToolButton()
        self.project_button.setCursor(QtCore.Qt.PointingHandCursor)
        self.project_button.setStyleSheet(
            "QToolButton { border: none; background: transparent; padding: 0;"
            " color: %s; font-size: 12px; font-weight: 600;"
            " text-decoration: underline; }"
            "QToolButton:hover { color: %s; }" % (C.accent, C.ok))
        self.project_button.clicked.connect(self.choose_project)
        project_row.addWidget(self.project_button)
        project_row.addStretch(1)

        version = QtWidgets.QLabel("Version %s" % __version__)
        version.setStyleSheet("color: %s; font-size: 11px;" % C.text_dim)
        layout.addWidget(version)
        layout.addLayout(project_row)

        layout.addSpacing(26)

        open_button = QtWidgets.QPushButton("Open...")
        open_button.setMinimumHeight(34)
        open_button.clicked.connect(self.open_requested.emit)
        layout.addWidget(open_button)

        new_button = QtWidgets.QPushButton("New Part")
        new_button.setProperty("primary", True)
        new_button.setMinimumHeight(34)
        new_button.clicked.connect(
            lambda: self.new_requested.emit(fileformat.PART))
        layout.addWidget(new_button)

        assembly_button = QtWidgets.QPushButton("New Assembly")
        assembly_button.setMinimumHeight(34)
        assembly_button.clicked.connect(
            lambda: self.new_requested.emit(fileformat.ASSEMBLY))
        layout.addWidget(assembly_button)

        drawing_button = QtWidgets.QPushButton("New Drawing")
        drawing_button.setMinimumHeight(34)
        drawing_button.clicked.connect(
            lambda: self.new_requested.emit(fileformat.DRAWING))
        layout.addWidget(drawing_button)

        cam_button = QtWidgets.QPushButton("New CAM Sheet")
        cam_button.setMinimumHeight(34)
        cam_button.clicked.connect(
            lambda: self.new_requested.emit(fileformat.CAM))
        layout.addWidget(cam_button)

        layout.addStretch(1)

        note = QtWidgets.QLabel(
            "Parts, assemblies, CAM sheets and drawings are all "
            "editable in this build.")
        note.setWordWrap(True)
        note.setStyleSheet("color: %s; font-size: 10px;" % C.text_dim)
        layout.addWidget(note)

        return rail

    def _build_body(self) -> QtWidgets.QWidget:
        body = QtWidgets.QWidget()
        layout = QtWidgets.QVBoxLayout(body)
        layout.setContentsMargins(34, 30, 34, 26)
        layout.setSpacing(14)

        # when Documents could not be used: where the work goes instead
        self.elsewhere = projects_ui.ElsewhereNote(self.projects)
        self.elsewhere.changed.connect(self._folder_changed)
        layout.addWidget(self.elsewhere)

        heading = QtWidgets.QLabel("New")
        heading.setStyleSheet("font-size: 19px; font-weight: 600;")
        layout.addWidget(heading)

        tiles = QtWidgets.QHBoxLayout()
        tiles.setSpacing(14)

        self.part_tile = NewDocumentButton(
            "doc_part", "Part", "A single solid body  .icpart")
        self.part_tile.clicked.connect(
            lambda: self.new_requested.emit(fileformat.PART))
        tiles.addWidget(self.part_tile)

        self.assembly_tile = NewDocumentButton(
            "doc_assembly", "Assembly",
            "Components placed together  .icasm")
        self.assembly_tile.setToolTip(
            "Place parts and constrain them to each other")
        self.assembly_tile.clicked.connect(
            lambda: self.new_requested.emit(fileformat.ASSEMBLY))
        tiles.addWidget(self.assembly_tile)

        self.cam_tile = NewDocumentButton(
            "doc_cam", "CAM Sheet", "Flat parts nested to cut  .iccam")
        self.cam_tile.setToolTip(
            "Lay flat parts on stock, offset for the cutter, export DXF")
        self.cam_tile.clicked.connect(
            lambda: self.new_requested.emit(fileformat.CAM))

        self.drawing_tile = NewDocumentButton(
            "doc_drawing", "Drawing", "Sheets of views  .icdraw")
        self.drawing_tile.setToolTip(
            "Views generated from a part or an assembly, on a sheet")
        self.drawing_tile.clicked.connect(
            lambda: self.new_requested.emit(fileformat.DRAWING))
        tiles.addWidget(self.drawing_tile)
        # the cutting sheet last: it is the step after the rest
        tiles.addWidget(self.cam_tile)

        tiles.addStretch(1)
        layout.addLayout(tiles)

        # or say it in words, and the AI Chat builds it
        said = QtWidgets.QHBoxLayout()
        said.setSpacing(8)
        self.describe = QtWidgets.QLineEdit()
        self.describe.setMinimumHeight(34)
        self.describe.setMaximumWidth(620)
        self.describe.setClearButtonEnabled(True)
        self.describe.setPlaceholderText(
            "Or describe it: a wall bracket for a 40 mm pipe with four "
            "screw holes")
        self.describe.setToolTip(
            "The AI Chat makes it in front of you, as features you can "
            "edit. It runs on Claude with an Anthropic key of your own.")
        self.describe.returnPressed.connect(self._describe)
        said.addWidget(self.describe, 1)
        self.build_button = QtWidgets.QPushButton("Build It")
        self.build_button.setMinimumHeight(34)
        self.build_button.setEnabled(False)
        self.build_button.clicked.connect(self._describe)
        self.describe.textChanged.connect(
            lambda t: self.build_button.setEnabled(bool(t.strip())))
        said.addWidget(self.build_button)
        said.addStretch(1)
        layout.addLayout(said)

        # asked once: which trade's tools to show
        from ..core import workspaces
        self.trade = QtWidgets.QWidget()
        row = QtWidgets.QHBoxLayout(self.trade)
        row.setContentsMargins(0, 4, 0, 0)
        row.setSpacing(8)
        row.addWidget(QtWidgets.QLabel("Show the tools for"))
        for name in workspaces.names():
            button = QtWidgets.QPushButton(name)
            button.setToolTip(
                workspaces.describe(name) + ".  Every tool stays in the "
                "program; change this any time at the bottom right of the "
                "window.")
            button.clicked.connect(
                lambda _c=False, n=name: self.workspace_picked.emit(n))
            row.addWidget(button)
        from ..core import levels
        row.addSpacing(12)
        row.addWidget(QtWidgets.QLabel("and how much of it"))
        self.level = QtWidgets.QComboBox()
        for name, tip in levels.LEVELS.items():
            # with data, so the list is put into the window's language
            self.level.addItem(name, name)
            self.level.setItemData(self.level.count() - 1, tip,
                                   QtCore.Qt.ToolTipRole)
        self.level.setToolTip(
            "Simple shows the basics only, good for a first time and for "
            "kids; Expert shows every tool. Change it any time at the "
            "bottom right of the window.")
        self.level.activated.connect(lambda i: self.level_picked.emit(
            list(levels.LEVELS)[i]))
        row.addWidget(self.level)
        row.addStretch(1)
        layout.addWidget(self.trade)

        layout.addSpacing(12)

        header = QtWidgets.QHBoxLayout()
        recent_label = QtWidgets.QLabel("Recent")
        recent_label.setStyleSheet("font-size: 19px; font-weight: 600;")
        header.addWidget(recent_label)
        header.addStretch(1)
        self.clear_button = QtWidgets.QPushButton("Clear")
        self.clear_button.clicked.connect(self._clear_recent)
        header.addWidget(self.clear_button)
        layout.addLayout(header)

        # cards, each file's own picture big with its name under it, as
        # the documents' pictures are worth looking at now they are cut
        # round the model; the folder is in the tooltip
        self.recent_list = QtWidgets.QListWidget()
        self.recent_list.setViewMode(QtWidgets.QListView.IconMode)
        self.recent_list.setIconSize(QtCore.QSize(self.CARD, self.CARD))
        self.recent_list.setResizeMode(QtWidgets.QListView.Adjust)
        self.recent_list.setMovement(QtWidgets.QListView.Static)
        self.recent_list.setWordWrap(True)
        self.recent_list.setTextElideMode(QtCore.Qt.ElideMiddle)
        self.recent_list.setStyleSheet(
            "QListWidget { background: transparent; border: none; }"
            "QListWidget::item { border: 1px solid %s; border-radius: 8px;"
            " margin: 4px; background: %s; color: %s; }"
            "QListWidget::item:hover { border: 1px solid %s; }"
            "QListWidget::item:selected { border: 2px solid %s;"
            " background: %s; color: %s; }"
            % (C.border, C.panel, C.text, C.accent, C.accent,
               C.accent_soft, C.text))
        self.recent_list.itemActivated.connect(self._activate)
        self.recent_list.itemClicked.connect(self._activate)
        # one or a few taken off the list, rather than Clear for all of them
        self.recent_list.setSelectionMode(
            QtWidgets.QAbstractItemView.ExtendedSelection)
        self.recent_list.setContextMenuPolicy(QtCore.Qt.CustomContextMenu)
        self.recent_list.customContextMenuRequested.connect(
            self._recent_menu)
        remove = QtGui.QShortcut(QtGui.QKeySequence.Delete, self.recent_list)
        remove.setContext(QtCore.Qt.WidgetShortcut)
        remove.activated.connect(self._remove_selected)
        layout.addWidget(self.recent_list, 1)

        self.empty_note = QtWidgets.QLabel(
            "Nothing opened yet. Start a new part, or open an existing one.")
        self.empty_note.setStyleSheet("color: %s;" % C.text_dim)
        layout.addWidget(self.empty_note)

        return body

    # ----------------------------------------------------------- behaviour

    def _describe(self) -> None:
        text = self.describe.text().strip()
        if text:
            self.describe.clear()
            self.describe_requested.emit(text)

    def refresh(self) -> None:
        from ..core import prefs
        self.trade.setVisible(not prefs.prefs().workspace)
        from ..core import levels
        self.level.setCurrentIndex(
            list(levels.LEVELS).index(levels.read(prefs.prefs().level)))
        self.recent_list.clear()
        # room for the picture and two lines of the words it is really
        # shown in, a name and (missing), whatever the font and the scaling
        self.recent_list.ensurePolished()
        words = self.recent_list.fontMetrics()
        tall = self.CARD + 2 * words.lineSpacing() + 26
        self.recent_list.setGridSize(QtCore.QSize(self.CARD + 26, tall + 8))
        project = self.projects.active()
        self.project_button.setText(project.name)
        self.project_button.setToolTip(
            "Project: %s\nDocuments go in %s\n\nClick to switch project."
            % (project.name, project.folder))
        self.elsewhere.refresh()
        entries = list(project.recent)

        for entry in entries:
            path = entry["path"]
            exists = os.path.exists(path)
            item = QtWidgets.QListWidgetItem()
            item.setData(QtCore.Qt.UserRole, path)

            name = os.path.basename(path)
            folder = os.path.dirname(path)
            # the name with its ending, so a part and an assembly of the
            # same name are told apart at a glance
            # one line, cut in the middle when it is long, so the ending
            # still shows: Bucket wrap pl...rolled.icpart
            shown = words.elidedText(name, QtCore.Qt.ElideMiddle,
                                     self.CARD - 8)
            item.setText(shown if exists else "%s\n(missing)" % shown)
            item.setToolTip("%s\n%s" % (name, folder))
            item.setTextAlignment(QtCore.Qt.AlignHCenter | QtCore.Qt.AlignTop)
            item.setSizeHint(QtCore.QSize(self.CARD + 18, tall))
            item.setIcon(self._icon_for(path, entry.get("type")))
            if not exists:
                item.setForeground(QtGui.QBrush(QtGui.QColor(C.text_dim)))
            self.recent_list.addItem(item)

        self.recent_list.setVisible(bool(entries))
        self.empty_note.setVisible(not entries)
        self.clear_button.setVisible(bool(entries))

    CARD = 140          # a card's picture, in pixels

    def _icon_for(self, path: str, doc_type: Optional[str]) -> QtGui.QIcon:
        """The preview stored in the archive, as a card's picture; a file
        without one gets its kind's icon in the middle of a blank card."""
        # always the whole square, so every name starts at the same height
        card = QtGui.QPixmap(self.CARD, self.CARD)
        card.fill(QtCore.Qt.transparent)
        data = fileformat.thumbnail_of(path) if os.path.exists(path) else None
        if data:
            pixmap = QtGui.QPixmap()
            if pixmap.loadFromData(data):
                pixmap = pixmap.scaled(
                    self.CARD, self.CARD, QtCore.Qt.KeepAspectRatio,
                    QtCore.Qt.SmoothTransformation)
                p = QtGui.QPainter(card)
                p.drawPixmap((self.CARD - pixmap.width()) // 2,
                             (self.CARD - pixmap.height()) // 2, pixmap)
                p.end()
                return QtGui.QIcon(card)
        fallback = {fileformat.ASSEMBLY: "doc_assembly",
                    fileformat.CAM: "doc_cam",
                    fileformat.DRAWING: "doc_drawing"}.get(doc_type or "",
                                                           "doc_part")
        p = QtGui.QPainter(card)
        mark = icons.icon(fallback, 56).pixmap(56, 56)
        p.drawPixmap((self.CARD - 56) // 2, (self.CARD - 56) // 2, mark)
        p.end()
        return QtGui.QIcon(card)

    def _activate(self, item: QtWidgets.QListWidgetItem) -> None:
        # a click with Ctrl or Shift is choosing rows, not opening one
        if QtWidgets.QApplication.keyboardModifiers() & (
                QtCore.Qt.ControlModifier | QtCore.Qt.ShiftModifier):
            return
        path = item.data(QtCore.Qt.UserRole)
        if path:
            self.open_path_requested.emit(path)

    def _recent_menu(self, pos: QtCore.QPoint) -> None:
        item = self.recent_list.itemAt(pos)
        if item is None:
            return
        if not item.isSelected():
            self.recent_list.clearSelection()
            item.setSelected(True)
        chosen = self.recent_list.selectedItems()
        menu = QtWidgets.QMenu(self)
        menu.addAction("Open", lambda: self._activate(item))
        menu.addAction("Open Containing Folder",
                       lambda: self._show_folder(item))
        path = item.data(QtCore.Qt.UserRole) or ""
        if path and not os.path.exists(path):
            menu.addAction("Find Missing File...",
                           lambda: self._locate(path))
        menu.addSeparator()
        menu.addAction("Remove from Recent" if len(chosen) == 1 else
                       "Remove %d from Recent" % len(chosen),
                       self._remove_selected)
        menu.exec(self.recent_list.viewport().mapToGlobal(pos))

    def _locate(self, path: str) -> None:
        """Where a missing document is now; the others missing from the
        same folder are found with it (GitHub #36)."""
        name = os.path.basename(path)
        found, _ = QtWidgets.QFileDialog.getOpenFileName(
            self, "Find %s" % name, self.projects.active().folder,
            "%s;;All files (*)" % name)
        if found:
            self.projects.active().relink(path, found)
            self.refresh()

    def _show_folder(self, item: QtWidgets.QListWidgetItem) -> None:
        path = item.data(QtCore.Qt.UserRole) or ""
        folder = os.path.dirname(path)
        if os.path.isdir(folder):
            from .desktop import open_path
            open_path(folder)

    def _remove_selected(self) -> None:
        """The chosen documents off the list; the files stay where they
        are."""
        paths = [i.data(QtCore.Qt.UserRole)
                 for i in self.recent_list.selectedItems()]
        paths = [p for p in paths if p]
        if paths:
            self.projects.active().forget_paths(paths)
            self.refresh()

    def _clear_recent(self) -> None:
        self.projects.active().clear_recent()
        self.refresh()

    def remember(self, path: str, doc_type: str = fileformat.PART) -> None:
        self.projects.active().remember(path, doc_type)
        self.refresh()

    def _folder_changed(self) -> None:
        self.refresh()
        self.project_changed.emit()

    def choose_project(self) -> None:
        dialog = projects_ui.ProjectsDialog(self.projects, self)
        dialog.activated.connect(lambda _p: self.refresh())
        dialog.exec()
        self.refresh()
        self.project_changed.emit()
