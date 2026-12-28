"""Preferences: the window for the things that belong to the person.

Inventor calls this Application Options, and the distinction it draws is
the one that matters: a document holds what is true about the design, and
this holds what is true about whoever is looking at it.  Your name belongs
in the first kind, because a part that says who drew it is stating a fact
about the part.  The colour of the background belongs in the second, and
has no business travelling inside a file somebody else will open.
"""

from __future__ import annotations

import os
import sys

from typing import Dict

from PySide6 import QtCore, QtGui, QtWidgets

from ..core import prefs as core_prefs
from . import icons
from .theme import C, apply_colours, as_hex, current_theme, shipped


class ColourButton(QtWidgets.QPushButton):
    """A swatch that opens the colour picker."""

    picked = QtCore.Signal(str)

    def __init__(self, colour: str, parent=None) -> None:
        super().__init__(parent)
        self.setFixedSize(52, 22)
        self.setCursor(QtCore.Qt.PointingHandCursor)
        self._colour = colour
        self._paint()
        self.clicked.connect(self._choose)

    def colour(self) -> str:
        return self._colour

    def set_colour(self, colour: str) -> None:
        self._colour = colour
        self._paint()

    def _paint(self) -> None:
        pixmap = QtGui.QPixmap(38, 14)
        pixmap.fill(QtGui.QColor(self._colour))
        painter = QtGui.QPainter(pixmap)
        painter.setPen(QtGui.QColor(C.border_light))
        painter.drawRect(0, 0, 37, 13)
        painter.end()
        self.setIcon(QtGui.QIcon(pixmap))
        self.setIconSize(pixmap.size())

    def _choose(self) -> None:
        chosen = QtWidgets.QColorDialog.getColor(
            QtGui.QColor(self._colour), self, "Choose colour")
        if chosen.isValid():
            self.set_colour(chosen.name())
            self.picked.emit(self._colour)


class PreferencesDialog(QtWidgets.QDialog):
    """Who you are, and how you want it to look."""

    # display changes are live, so the window behind can repaint itself
    display_changed = QtCore.Signal()

    COLOURS = (
        ("bg_top", "Background, top"),
        ("bg_bottom", "Background, bottom"),
        ("sketch_line", "Sketch: fully constrained"),
        ("sketch_free", "Sketch: still free to move"),
        ("sketch_construction", "Sketch: construction"),
        ("sketch_projected", "Sketch: projected from the model"),
    )

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.prefs = core_prefs.prefs()
        self.setWindowTitle("Application Options")
        self.setWindowIcon(icons.icon("edit", 24))
        self.setMinimumWidth(520)

        root = QtWidgets.QVBoxLayout(self)
        root.setContentsMargins(14, 12, 14, 12)
        root.setSpacing(9)

        # FreeCAD #13538: find an option by any word on it
        self.search = QtWidgets.QLineEdit()
        self.search.setPlaceholderText("Search options")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self._search)
        root.addWidget(self.search)

        tabs = QtWidgets.QTabWidget()
        self.tabs = tabs
        # Inventor's Application Options: yours, on this computer, never in
        # a file.  A document's own settings are Document Settings.
        tabs.addTab(self._general_page(), "General")
        tabs.addTab(self._file_page(), "File")
        tabs.addTab(self._colours_page(), "Colours")
        tabs.addTab(self._display_page(), "Display")
        tabs.addTab(self._sketch_page(), "Sketch")
        tabs.addTab(self._shortcuts_page(), "Shortcuts")
        tabs.addTab(self._ai_page(), "AI")
        root.addWidget(tabs, 1)

        where = QtWidgets.QLabel("Kept in %s" % core_prefs.config_path())
        where.setProperty("hint", True)
        where.setWordWrap(True)
        # a copy of them anywhere, and one read back: for a second computer,
        # or a backup before trying things (GitHub #58)
        kept = QtWidgets.QHBoxLayout()
        kept.addWidget(where, 1)
        save_copy = QtWidgets.QPushButton("Save a Copy...")
        save_copy.setToolTip("Write these preferences to a file of your "
                             "choice, to keep or to take to another "
                             "computer")
        save_copy.clicked.connect(self.save_copy)
        load = QtWidgets.QPushButton("Load...")
        load.setToolTip("Take preferences from a copy saved before")
        load.clicked.connect(self.load_copy)
        kept.addWidget(save_copy)
        kept.addWidget(load)
        root.addLayout(kept)

        buttons = QtWidgets.QDialogButtonBox(
            QtWidgets.QDialogButtonBox.Ok | QtWidgets.QDialogButtonBox.Cancel
            | QtWidgets.QDialogButtonBox.Apply)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        buttons.button(QtWidgets.QDialogButtonBox.Apply).clicked.connect(
            self.apply)
        root.addWidget(buttons)

    # -- search -------------------------------------------------------------

    @staticmethod
    def _words(widget: QtWidgets.QWidget) -> str:
        """Everything a person might search a widget by."""
        parts = [widget.toolTip()]
        if isinstance(widget, (QtWidgets.QLabel, QtWidgets.QAbstractButton)):
            parts.append(widget.text())
        if isinstance(widget, QtWidgets.QGroupBox):
            parts.append(widget.title())
        if isinstance(widget, QtWidgets.QComboBox):
            parts += [widget.itemText(i) for i in range(widget.count())]
        return " ".join(p for p in parts if p).lower()

    # what people type, and the words the options are written in: a search
    # for "theme" found nothing, the setting being the colour scheme
    SEARCH_ALSO = {
        "theme": ("scheme", "dark", "light"),
        "themes": ("scheme",),
        "dark": ("scheme",), "light": ("scheme",),
        "dark mode": ("scheme",), "mode": ("scheme",),
        "color": ("colour",), "colors": ("colour",),
        "colour": ("scheme",),
        "hotkey": ("shortcut",), "hotkeys": ("shortcut",),
        "keyboard": ("shortcut",), "keys": ("shortcut",),
        "mouse": ("zoom", "orbit", "pan", "navigation"),
        "ai": ("agent", "assistant"), "claude": ("agent",),
        "backup": ("old version", "autosave", "unsaved"),
        "autosave": ("save",), "crash": ("unsaved",),
        "recovery": ("unsaved",), "recover": ("unsaved",), "language": ("language",),
        "metric": ("unit", "mm"), "imperial": ("unit", "inch"),
        "inch": ("unit",), "inches": ("unit",),
        "name": ("designer", "initials"), "company": ("company",),
    }

    def _terms(self, wanted: str):
        if not wanted:
            return []
        terms = [wanted] + list(self.SEARCH_ALSO.get(wanted, ()))
        # "colors" finds "colour" too, and so on: the British spelling
        terms += [t.replace("color", "colour") for t in terms
                  if "color" in t]
        return terms

    def _search(self, text: str) -> None:
        """Mark the options that match on every page, count them on the
        tabs, show the first page with any, and narrow tables to the rows
        that match."""
        wanted = text.strip().lower()
        first = -1
        for index in range(self.tabs.count()):
            page = self.tabs.widget(index)
            if not hasattr(self, "_tab_titles"):
                self._tab_titles = {}
            title = self._tab_titles.setdefault(index,
                                                self.tabs.tabText(index))
            hits = 0
            terms = self._terms(wanted)
            # the page itself asked for ("hotkey" is the Shortcuts page):
            # counted, and its tables left whole
            whole = any(t in title.lower() for t in terms)
            hits += whole
            for widget in page.findChildren(QtWidgets.QWidget):
                if isinstance(widget, QtWidgets.QTableWidget):
                    for row in range(widget.rowCount()):
                        cells = [widget.item(row, c)
                                 for c in range(widget.columnCount())]
                        line = " ".join(c.text() for c in cells if c).lower()
                        match = not wanted or whole or any(
                            t in line for t in terms)
                        widget.setRowHidden(row, not match)
                        hits += bool(wanted and match and not whole)
                    continue
                if not isinstance(widget, (QtWidgets.QLabel,
                                           QtWidgets.QAbstractButton,
                                           QtWidgets.QGroupBox,
                                           QtWidgets.QComboBox)):
                    continue
                words = self._words(widget)
                match = any(t in words for t in self._terms(wanted))
                # its own style kept: a colour button paints its colour
                # with one, and a search must not wipe that
                own = widget.property("own_style")
                if own is None:
                    own = widget.styleSheet()
                    widget.setProperty("own_style", own)
                widget.setStyleSheet(
                    own + " background: %s; border-radius: 3px;"
                    % C.accent_soft if match and not isinstance(
                        widget, ColourButton) else own)
                hits += match
            self.tabs.setTabText(index, "%s (%d)" % (title, hits)
                                 if wanted and hits else title)
            if hits and first < 0:
                first = index
        if wanted and first >= 0:
            self.tabs.setCurrentIndex(first)

    # -- pages --------------------------------------------------------------

    def _general_page(self) -> QtWidgets.QWidget:
        page = QtWidgets.QWidget()
        form = QtWidgets.QFormLayout(page)
        form.setContentsMargins(12, 12, 12, 12)
        form.setSpacing(8)

        note = QtWidgets.QLabel(
            "Stamped onto every new part, assembly and drawing, where a "
            "title block and a parts list can ask for it. Documents that "
            "already say who drew them are left alone.")
        note.setWordWrap(True)
        note.setProperty("hint", True)
        form.addRow(note)

        self.name_edit = QtWidgets.QLineEdit(self.prefs.name)
        self.name_edit.setPlaceholderText("the name that appears as Designer")
        form.addRow("Name", self.name_edit)

        self.initials_edit = QtWidgets.QLineEdit(self.prefs.initials)
        self.initials_edit.setMaxLength(6)
        self.initials_edit.setPlaceholderText("for revision tables")
        form.addRow("Initials", self.initials_edit)

        self.company_edit = QtWidgets.QLineEdit(self.prefs.company)
        self.company_edit.setPlaceholderText("appears in the title block")
        form.addRow("Company", self.company_edit)

        from ..core import levels
        self.level_combo = QtWidgets.QComboBox()
        for name, tip in levels.LEVELS.items():
            self.level_combo.addItem(name, name)
            self.level_combo.setItemData(self.level_combo.count() - 1, tip,
                                         QtCore.Qt.ToolTipRole)
        self.level_combo.setCurrentIndex(
            max(0, self.level_combo.findData(self.prefs.level)))
        self.level_combo.setToolTip(
            "How much of InventCraft shows. Simple: the basics only, good "
            "for a first time and for kids. Advanced: everything but what "
            "only a specialist opens. Expert: every tool. Nothing is lost: "
            "files open the same, and Search commands finds everything.")
        form.addRow("Show tools for", self.level_combo)

        self.scale_combo = QtWidgets.QComboBox()
        for percent in self._scales_that_fit():
            self.scale_combo.addItem("%d%%" % percent, percent)
        self.scale_combo.setCurrentIndex(
            max(0, self.scale_combo.findData(self.prefs.ui_scale)))
        self.scale_combo.setToolTip(
            "Makes everything in the window bigger, for eyes that would "
            "rather not squint. Sizes too big for this screen are not "
            "offered.")
        form.addRow("Size of text and buttons", self.scale_combo)
        self.scale_note = self._restart_note(
            "The new size shows once InventCraft restarts.")
        form.addRow("", self.scale_note)
        self.scale_combo.currentIndexChanged.connect(
            lambda _i: self._show_restart_notes())

        from . import i18n
        self.language_combo = QtWidgets.QComboBox()
        for code, name in i18n.languages().items():
            self.language_combo.addItem(name, code)
        self.language_combo.setCurrentIndex(
            max(0, self.language_combo.findData(self.prefs.language)))
        self.language_combo.setToolTip(
            "The language of the window. It changes when InventCraft is "
            "started again; anything not yet translated stays in English.")
        form.addRow("Language", self.language_combo)
        self.language_note = self._restart_note(
            "The new language shows once InventCraft restarts.")
        form.addRow("", self.language_note)
        self.language_combo.currentIndexChanged.connect(
            lambda _i: self._show_restart_notes())
        self._show_restart_notes()
        return page

    def _file_page(self) -> QtWidgets.QWidget:
        page = QtWidgets.QWidget()
        form = QtWidgets.QFormLayout(page)
        form.setContentsMargins(12, 12, 12, 12)
        form.setSpacing(8)

        from ..core import units as unitlib
        self.units_combo = QtWidgets.QComboBox()
        for key, label in unitlib.LABELS.items():
            self.units_combo.addItem("%s  (%s)" % (label, key), key)
        self.units_combo.setCurrentIndex(
            max(0, self.units_combo.findData(self.prefs.units)))
        self.units_combo.setToolTip(
            "What a new part or assembly is drawn in when it starts from "
            "no template. A template's own units win; a document's are "
            "changed in Document Settings.")
        form.addRow("Units without a template", self.units_combo)

        self.versions_spin = QtWidgets.QSpinBox()
        self.versions_spin.setRange(-1, 999)
        self.versions_spin.setSpecialValueText("All")
        self.versions_spin.setValue(self.prefs.old_versions)
        self.versions_spin.setToolTip(
            "Every save first copies the file it replaces into an "
            "OldVersions folder beside it, numbered, so an older copy can "
            "be opened if something goes wrong. This many are kept; 0 "
            "keeps none.")
        form.addRow("Old versions kept on save", self.versions_spin)

        self.recovery_spin = QtWidgets.QSpinBox()
        self.recovery_spin.setRange(0, 60)
        self.recovery_spin.setSpecialValueText("Off")
        self.recovery_spin.setSuffix(" min")
        self.recovery_spin.setValue(self.prefs.recovery_minutes)
        self.recovery_spin.setToolTip(
            "Work that is not saved is copied this often, and offered at "
            "the next start if InventCraft or the computer goes down. Your "
            "own files are not touched.")
        form.addRow("Copy unsaved work every", self.recovery_spin)

        # Inventor's Templates folder: where New Part, New Assembly and
        # New Drawing look for templates, a shared drive for a company
        folder_row = QtWidgets.QHBoxLayout()
        self.templates_edit = QtWidgets.QLineEdit(self.prefs.templates_folder)
        from ..core import templates as core_templates
        self.templates_edit.setPlaceholderText(
            core_templates.default_folder())
        self.templates_edit.setToolTip(
            "Part, assembly and drawing templates are offered from here, "
            "as Inventor's Templates folder is. Point it at a shared drive "
            "and every computer starts from the same title blocks.")
        browse = QtWidgets.QPushButton("Browse...")

        def pick():
            chosen = QtWidgets.QFileDialog.getExistingDirectory(
                self, "Templates folder", self.templates_edit.text())
            if chosen:
                self.templates_edit.setText(chosen)
        browse.clicked.connect(pick)
        folder_row.addWidget(self.templates_edit, 1)
        folder_row.addWidget(browse)
        form.addRow("Templates folder", folder_row)
        return page

    def _colours_page(self) -> QtWidgets.QWidget:
        page = QtWidgets.QWidget()
        outer = QtWidgets.QVBoxLayout(page)
        outer.setContentsMargins(12, 12, 12, 12)
        outer.setSpacing(8)

        note = QtWidgets.QLabel(
            "Yours, not the document's: these travel with the application "
            "and never inside a file.")
        note.setWordWrap(True)
        note.setProperty("hint", True)
        outer.addWidget(note)

        form = QtWidgets.QFormLayout()
        form.setSpacing(8)
        self.theme_combo = QtWidgets.QComboBox()
        from .theme import THEME_NAMES
        for key in core_prefs.THEMES:
            self.theme_combo.addItem(THEME_NAMES.get(key, key), key)
        self.theme_combo.setCurrentIndex(
            max(0, self.theme_combo.findData(self.prefs.theme)))
        self.theme_combo.setToolTip(
            "Takes effect the next time InventCraft starts. The colours "
            "below belong to the scheme in use now, and each scheme keeps "
            "its own.")
        form.addRow("Colour scheme", self.theme_combo)
        self.theme_note = self._restart_note(
            "The new colour scheme shows once InventCraft restarts.")
        form.addRow("", self.theme_note)
        self.theme_combo.currentIndexChanged.connect(
            lambda _i: self._show_restart_notes())
        self._show_restart_notes()
        self.colour_buttons: Dict[str, ColourButton] = {}
        for key, label in self.COLOURS:
            button = ColourButton(as_hex(getattr(C, key)))
            button.picked.connect(lambda _c: self.apply())
            self.colour_buttons[key] = button
            form.addRow(label, button)
        outer.addLayout(form)
        outer.addStretch(1)
        row = QtWidgets.QHBoxLayout()
        row.addStretch(1)
        reset = QtWidgets.QPushButton("Reset to defaults")
        reset.clicked.connect(self.reset_colours)
        row.addWidget(reset)
        outer.addLayout(row)
        return page

    def _display_page(self) -> QtWidgets.QWidget:
        page = QtWidgets.QWidget()
        outer = QtWidgets.QVBoxLayout(page)
        outer.setContentsMargins(12, 12, 12, 12)
        outer.setSpacing(8)
        form = QtWidgets.QFormLayout()
        form.setSpacing(8)
        self.orbit_combo = QtWidgets.QComboBox()
        self.orbit_combo.addItem("Free", core_prefs.ORBIT_FREE)
        self.orbit_combo.addItem("Turntable, Z always up",
                                 core_prefs.ORBIT_TURNTABLE)
        self.orbit_combo.setToolTip(
            "Free turns about any axis. Turntable spins about Z and tilts, "
            "and never lays the model on its side.")
        self.orbit_combo.setCurrentIndex(
            max(0, self.orbit_combo.findData(self.prefs.orbit)))
        form.addRow("Orbit", self.orbit_combo)
        self.about_combo = QtWidgets.QComboBox()
        self.about_combo.addItem("The middle of the model",
                                 core_prefs.ABOUT_MODEL)
        self.about_combo.addItem("The point under the cursor",
                                 core_prefs.ABOUT_CURSOR)
        self.about_combo.setToolTip(
            "What stays in place while the mouse turns the view. Away from "
            "the model it is always its middle.")
        self.about_combo.setCurrentIndex(
            max(0, self.about_combo.findData(self.prefs.orbit_about)))
        form.addRow("Turn about", self.about_combo)
        self.cube_spin = QtWidgets.QSpinBox()
        self.cube_spin.setRange(*core_prefs.CUBE_PERCENT)
        self.cube_spin.setSingleStep(5)
        self.cube_spin.setSuffix(" %")
        self.cube_spin.setValue(self.prefs.cube_percent)
        self.cube_auto_box = QtWidgets.QCheckBox("Automatic")
        self.cube_auto_box.setToolTip(
            "Automatic makes the view cube bigger in a big view and smaller "
            "in a small one.")
        self.cube_auto_box.toggled.connect(self.cube_spin.setDisabled)
        self.cube_auto_box.setChecked(self.prefs.cube_automatic)
        cube = QtWidgets.QHBoxLayout()
        cube.addWidget(self.cube_spin)
        cube.addWidget(self.cube_auto_box)
        cube.addStretch(1)
        form.addRow("View cube scale", cube)
        self.tools_below_box = QtWidgets.QCheckBox(
            "Buttons in a row under it")
        self.tools_below_box.setToolTip(
            "Leaves the title bar free to move the window by. The buttons, "
            "the material and the search get a row of their own.")
        self.tools_below_box.setChecked(self.prefs.tools_below)
        form.addRow("Title bar", self.tools_below_box)
        # elsewhere the system's own title bar is there, and they are
        # under it already
        form.setRowVisible(self.tools_below_box, sys.platform == "win32")
        self.balls_box = QtWidgets.QCheckBox("As balls, without names")
        self.balls_box.setToolTip(
            "Leaves more of the title bar free to move the window by. The "
            "names are in the lists and in the tips.")
        self.balls_box.setChecked(self.prefs.balls_only)
        form.addRow("Material and appearance", self.balls_box)
        self.marks_box = QtWidgets.QCheckBox("Marks its feature in the tree")
        self.marks_box.setToolTip(
            "With no command running, the feature that made the face is "
            "marked in the tree.")
        self.marks_box.setChecked(self.prefs.click_marks_feature)
        form.addRow("A click on a face", self.marks_box)
        self.opening_box = QtWidgets.QCheckBox(
            "An angle between two faces says how far open they are")
        self.opening_box.setToolTip(
            "Two faces that look at each other, 25 degrees open, read 25. "
            "Off: 155, the angle between the ways they look, as in Inventor.")
        self.opening_box.setChecked(self.prefs.angle_as_opening)
        form.addRow("Assembly", self.opening_box)
        outer.addLayout(form)

        mouse = QtWidgets.QGroupBox("Mouse")
        mform = QtWidgets.QFormLayout(mouse)
        mform.setSpacing(8)
        self.scheme_combo = QtWidgets.QComboBox()
        for name, orbit, pan in core_prefs.MOUSE_SCHEMES:
            self.scheme_combo.addItem(name, (orbit, pan))
        self.scheme_combo.addItem("Your own", None)
        self.scheme_combo.setToolTip(
            "A ready-made set. Change either button below and it becomes "
            "your own.")
        mform.addRow("Buttons like", self.scheme_combo)

        labels = {
            core_prefs.MOUSE_RIGHT: "Right button",
            core_prefs.MOUSE_SHIFT_MIDDLE: "Wheel button with Shift",
            core_prefs.MOUSE_CTRL_MIDDLE: "Wheel button with Ctrl",
            core_prefs.MOUSE_MIDDLE: "Wheel button",
            core_prefs.MOUSE_LEFT: "Left button",
        }
        self.mouse_orbit_combo = QtWidgets.QComboBox()
        for key in core_prefs.ORBIT_BUTTONS:
            self.mouse_orbit_combo.addItem(labels[key], key)
        self.mouse_pan_combo = QtWidgets.QComboBox()
        for key in core_prefs.PAN_BUTTONS:
            self.mouse_pan_combo.addItem(labels[key], key)
        for combo in (self.mouse_orbit_combo, self.mouse_pan_combo):
            combo.setToolTip(
                "On the left button a drag moves the view and a click still "
                "selects; the selection box is then Shift and the left "
                "button.")
        mform.addRow("Orbit with", self.mouse_orbit_combo)
        mform.addRow("Pan with", self.mouse_pan_combo)
        self.zoom_reversed_box = QtWidgets.QCheckBox(
            "Reverse the wheel's zoom")
        self.zoom_reversed_box.setChecked(self.prefs.zoom_reversed)
        mform.addRow("Zoom", self.zoom_reversed_box)
        self.zoom_speed_spin = QtWidgets.QSpinBox()
        self.zoom_speed_spin.setRange(*core_prefs.ZOOM_SPEED)
        self.zoom_speed_spin.setSingleStep(10)
        self.zoom_speed_spin.setSuffix(" %")
        self.zoom_speed_spin.setValue(self.prefs.zoom_speed)
        self.zoom_speed_spin.setToolTip(
            "How far one notch of the wheel zooms. Smaller is slower.")
        mform.addRow("Wheel zoom speed", self.zoom_speed_spin)
        outer.addWidget(mouse)

        self._set_mouse(self.prefs.mouse_orbit, self.prefs.mouse_pan)
        self.scheme_combo.currentIndexChanged.connect(self._scheme_picked)
        self.mouse_orbit_combo.currentIndexChanged.connect(
            lambda _i: self._mouse_changed(self.mouse_orbit_combo))
        self.mouse_pan_combo.currentIndexChanged.connect(
            lambda _i: self._mouse_changed(self.mouse_pan_combo))

        outer.addStretch(1)
        return page

    # -- AI -----------------------------------------------------------------

    def _sketch_page(self) -> QtWidgets.QWidget:
        """Inventor's Sketch tab: what drawing constrains by itself, and
        what editing a sketch does to the view."""
        page = QtWidgets.QWidget()
        outer = QtWidgets.QVBoxLayout(page)
        group = QtWidgets.QGroupBox("Constraints added while drawing")
        box = QtWidgets.QVBoxLayout(group)
        self.auto_boxes = {}
        for kind, text, tip in (
                ("hv", "Horizontal and vertical",
                 "A line drawn near level or plumb is made so"),
                ("coincident", "Coincident",
                 "A point dropped on another point is joined to it"),
                ("midpoint", "Midpoint",
                 "A point dropped on a line's middle stays at its middle"),
                ("on_curve", "Point on curve",
                 "A point dropped on a line or curve stays on it")):
            check = QtWidgets.QCheckBox(text)
            check.setToolTip(tip)
            check.setChecked(self.prefs.auto(kind))
            self.auto_boxes[kind] = check
            box.addWidget(check)
        outer.addWidget(group)
        self.look_at_box = QtWidgets.QCheckBox(
            "Look at the sketch plane when a sketch is made or edited")
        self.look_at_box.setToolTip(
            "Off: the view stays where it is, and the sketch is edited "
            "at whatever angle you are looking from")
        self.look_at_box.setChecked(self.prefs.sketch_look_at)
        self.autoproject_box = QtWidgets.QCheckBox(
            "Autoproject edges for sketch creation")
        self.autoproject_box.setToolTip(
            "A new sketch on a face starts with that face's outline and "
            "holes projected onto it. They follow the model.")
        self.autoproject_box.setChecked(self.prefs.sketch_autoproject)
        outer.addWidget(self.autoproject_box)
        outer.addWidget(self.look_at_box)
        self.edge_dims_box = QtWidgets.QCheckBox(
            "Dimension to edges of the part without projecting them")
        self.edge_dims_box.setToolTip(
            "The Dimension tool takes an edge of the part, and nothing is "
            "drawn in the sketch for it. Off: project the edge first.")
        self.edge_dims_box.setChecked(self.prefs.dimension_to_edges)
        outer.addWidget(self.edge_dims_box)
        self.last_variant_box = QtWidgets.QCheckBox(
            "Keys start the kind of line, circle, arc or rectangle last used")
        self.last_variant_box.setToolTip(
            "Off: always the plain one. The buttons remember the kind last "
            "used either way.")
        self.last_variant_box.setChecked(self.prefs.keys_last_variant)
        outer.addWidget(self.last_variant_box)
        self.outlines_box = QtWidgets.QCheckBox(
            "Take every closed outline for a new feature")
        self.outlines_box.setToolTip(
            "Off: the sketch's one outline is taken, with its holes left "
            "out. With several side by side none is, and you pick.")
        self.outlines_box.setChecked(self.prefs.outlines_all)
        outer.addWidget(self.outlines_box)
        self.ask_leaving_box = QtWidgets.QCheckBox(
            "Ask before finishing a sketch to save or close")
        self.ask_leaving_box.setToolTip(
            "Off: the sketch is finished without asking, and the document "
            "is saved or closed")
        self.ask_leaving_box.setChecked(self.prefs.ask_leaving_sketch)
        outer.addWidget(self.ask_leaving_box)
        self.look_behavior = QtWidgets.QComboBox()
        self.look_behavior.addItems(["Perform Minimum Rotation", "Align with Local Coordinate System"])
        self.look_behavior.setCurrentIndex(0 if self.prefs.sketch_minimum_rotation else 1)
        self.look_behavior.setEnabled(self.look_at_box.isChecked())
        self.look_at_box.toggled.connect(self.look_behavior.setEnabled)
        outer.addWidget(QtWidgets.QLabel("Look At Behavior"))
        outer.addWidget(self.look_behavior)
        outer.addStretch(1)
        return page

    def _ai_page(self) -> QtWidgets.QWidget:
        """Whether an AI agent may drive the documents open in this window."""
        from ..bridge import pairing

        page = QtWidgets.QWidget()
        outer = QtWidgets.QVBoxLayout(page)
        outer.setContentsMargins(12, 12, 12, 12)
        outer.setSpacing(8)
        note = QtWidgets.QLabel(
            "An AI agent (Claude Code, or any MCP client, through the "
            "InventCraft MCP server) can edit the documents open in this "
            "window while you watch. Every change is one undo step, a copy "
            "of the document is saved first, and you can press Stop in the "
            "status bar at any time. Code the agent writes never runs "
            "unless you read it and allow it.")
        note.setWordWrap(True)
        note.setProperty("hint", True)
        outer.addWidget(note)
        self.agents_box = QtWidgets.QCheckBox("Allow agents")
        self.agents_box.setChecked(self.prefs.allow_agents)
        self.agents_box.setToolTip(
            "Off by default. Turning it on makes a new secret each time, "
            "in the file below; only programs that can read it can pair.")
        outer.addWidget(self.agents_box)
        clients = QtWidgets.QComboBox()
        for label, key in [("OpenCode 2", "opencode"), ("Claude Code", "claude"),
                           ("Codex", "codex"), ("Cursor", "cursor"),
                           ("OpenCode (legacy)", "opencode-legacy")]:
            clients.addItem(label, key)
        live = QtWidgets.QCheckBox("Work in this window (requires Allow agents)")
        connect = QtWidgets.QPushButton("Choose project and connect…")
        result = QtWidgets.QLabel("Background modelling works with Allow agents off.")
        result.setWordWrap(True)
        result.setTextFormat(QtCore.Qt.PlainText)
        result.setTextInteractionFlags(QtCore.Qt.TextSelectableByMouse)
        row = QtWidgets.QHBoxLayout()
        row.addWidget(clients)
        row.addWidget(connect)
        outer.addLayout(row)
        outer.addWidget(live)
        outer.addWidget(result)

        def start():
            from concurrent.futures import ThreadPoolExecutor
            from ..mcp.setup import CLIENTS, configure

            folder = QtWidgets.QFileDialog.getExistingDirectory(page, "Choose CAD project")
            if not folder:
                return
            client = clients.currentData()
            mode = "live desktop" if live.isChecked() else "background"
            answer = QtWidgets.QMessageBox.question(
                page, "Connect " + clients.currentText(),
                f"Test CAD and add a {mode} server with all tool groups to\n"
                f"{os.path.join(folder, CLIENTS[client])}?\n\n"
                "This grants access to the project. Only use a trusted folder.",
                QtWidgets.QMessageBox.Yes | QtWidgets.QMessageBox.No,
                QtWidgets.QMessageBox.No)
            if answer != QtWidgets.QMessageBox.Yes:
                return
            for widget in (clients, live, connect):
                widget.setEnabled(False)
            result.setText("Testing a sample part in the background…")
            pool = ThreadPoolExecutor(max_workers=1)
            future = pool.submit(configure, client, folder, live.isChecked())
            pool.shutdown(wait=False)
            timer = QtCore.QTimer(page)

            def done():
                if not future.done():
                    return
                timer.stop()
                timer.deleteLater()
                for widget in (clients, live, connect):
                    widget.setEnabled(True)
                try:
                    result.setText(future.result())
                except Exception as exc:
                    result.setText(f"Setup failed. {exc}")

            timer.timeout.connect(done)
            timer.start(200)

        connect.clicked.connect(start)

        elsewhere = QtWidgets.QPushButton("Agents on Other Computers...")
        elsewhere.setToolTip("Let an agent on another computer in your "
                             "network work here, with a key of its own")

        def others():
            from .agents_elsewhere import AgentsElsewhereDialog
            window = self.parent()
            while window is not None and not hasattr(window, "agent_bridge"):
                window = window.parent()
            AgentsElsewhereDialog(window or self, self).exec()

        elsewhere.clicked.connect(others)
        outer.addWidget(elsewhere, 0, QtCore.Qt.AlignLeft)
        self.elsewhere_btn = elsewhere

        where = QtWidgets.QLabel(
            "Pairing secret, readable only by you, removed when this is "
            "turned off or the program closes:\n%s" % pairing.pairing_path())
        where.setWordWrap(True)
        where.setProperty("hint", True)
        where.setTextInteractionFlags(QtCore.Qt.TextSelectableByMouse)
        outer.addWidget(where)
        outer.addStretch(1)
        return page

    # -- shortcuts ----------------------------------------------------------

    def _shortcuts_page(self) -> QtWidgets.QWidget:
        """Every command and its keys: click one, press the new keys."""
        from . import shortcuts

        page = QtWidgets.QWidget()
        outer = QtWidgets.QVBoxLayout(page)
        outer.setContentsMargins(12, 12, 12, 12)
        outer.setSpacing(8)
        note = QtWidgets.QLabel(
            "Click a command's keys and press the ones you want. Keys "
            "another command had are taken from it, so no two share one. "
            "Backspace clears a command's keys.")
        note.setWordWrap(True)
        note.setProperty("hint", True)
        outer.addWidget(note)

        self.shortcut_table = QtWidgets.QTableWidget(len(shortcuts.COMMANDS),
                                                     2)
        self.shortcut_table.setHorizontalHeaderLabels(["Command", "Keys"])
        self.shortcut_table.verticalHeader().setVisible(False)
        self.shortcut_table.horizontalHeader().setStretchLastSection(True)
        self.shortcut_table.setSelectionMode(
            QtWidgets.QAbstractItemView.NoSelection)
        self.shortcut_edits: Dict[str, QtWidgets.QKeySequenceEdit] = {}
        keys = shortcuts.effective(self.prefs.shortcuts)
        for row, (command, what, _default) in enumerate(shortcuts.COMMANDS):
            label = QtWidgets.QTableWidgetItem(what)
            label.setFlags(QtCore.Qt.ItemIsEnabled)
            self.shortcut_table.setItem(row, 0, label)
            edit = QtWidgets.QKeySequenceEdit(
                QtGui.QKeySequence(keys.get(command, "")))
            try:
                edit.setMaximumSequenceLength(1)
                edit.setClearButtonEnabled(True)
            except AttributeError:
                pass
            edit.editingFinished.connect(
                lambda c=command: self._shortcut_set(c))
            self.shortcut_table.setCellWidget(row, 1, edit)
            self.shortcut_edits[command] = edit
        self.shortcut_table.resizeColumnToContents(0)
        outer.addWidget(self.shortcut_table, 1)

        self.shortcut_note = QtWidgets.QLabel("")
        self.shortcut_note.setProperty("hint", True)
        outer.addWidget(self.shortcut_note)

        row = QtWidgets.QHBoxLayout()
        row.addStretch(1)
        reset = QtWidgets.QPushButton("Reset to defaults")
        reset.clicked.connect(self.reset_shortcuts)
        row.addWidget(reset)
        outer.addLayout(row)
        return page

    def shortcut_keys(self) -> Dict[str, str]:
        from . import shortcuts
        return {command: shortcuts.normal(edit.keySequence().toString(
                    QtGui.QKeySequence.PortableText))
                for command, edit in self.shortcut_edits.items()}

    def _shortcut_set(self, command: str) -> None:
        """New keys for one command: whoever had them gives them up."""
        from . import shortcuts

        keys = self.shortcut_keys()
        mine = keys.get(command, "")
        taken = [other for other, value in keys.items()
                 if other != command and mine and value == mine]
        for other in taken:
            self.shortcut_edits[other].clear()
        self.shortcut_note.setText(
            "%s was taken from %s." % (
                mine, ", ".join(shortcuts.LABELS[t] for t in taken))
            if taken else "")

    def reset_shortcuts(self) -> None:
        from . import shortcuts
        for command, edit in self.shortcut_edits.items():
            edit.setKeySequence(QtGui.QKeySequence(
                shortcuts.DEFAULTS[command]))
        self.shortcut_note.setText("")

    # -- the mouse ----------------------------------------------------------

    def _set_mouse(self, orbit: str, pan: str) -> None:
        """Show these two buttons, and the ready-made set they are, if any."""
        for combo in (self.scheme_combo, self.mouse_orbit_combo,
                      self.mouse_pan_combo):
            combo.blockSignals(True)
        self.mouse_orbit_combo.setCurrentIndex(
            max(0, self.mouse_orbit_combo.findData(orbit)))
        self.mouse_pan_combo.setCurrentIndex(
            max(0, self.mouse_pan_combo.findData(pan)))
        # not findData: Qt does not find a pair again
        scheme = next((i for i, (_name, o, p) in enumerate(
            core_prefs.MOUSE_SCHEMES) if (o, p) == (orbit, pan)), -1)
        self.scheme_combo.setCurrentIndex(
            scheme if scheme >= 0 else self.scheme_combo.count() - 1)
        for combo in (self.scheme_combo, self.mouse_orbit_combo,
                      self.mouse_pan_combo):
            combo.blockSignals(False)

    def _scheme_picked(self, _index: int) -> None:
        pair = self.scheme_combo.currentData()
        if pair:
            self._set_mouse(pair[0], pair[1])

    def _mouse_changed(self, changed: QtWidgets.QComboBox) -> None:
        """One button cannot do both: the other moves out of its way."""
        orbit = self.mouse_orbit_combo.currentData()
        pan = self.mouse_pan_combo.currentData()
        if orbit == pan:
            if changed is self.mouse_orbit_combo:
                pan = next(k for k in core_prefs.PAN_BUTTONS if k != orbit)
            else:
                orbit = next(k for k in core_prefs.ORBIT_BUTTONS
                             if k != pan)
        self._set_mouse(orbit, pan)

    # -- what needs a restart ------------------------------------------------

    def _restart_note(self, text: str) -> QtWidgets.QWidget:
        """A line saying a choice shows only after a restart, and a button
        that restarts now: hidden until the choice differs from what the
        window was started with."""
        holder = QtWidgets.QWidget()
        row = QtWidgets.QHBoxLayout(holder)
        row.setContentsMargins(0, 0, 0, 0)
        label = QtWidgets.QLabel(text)
        label.setWordWrap(True)
        label.setStyleSheet("color: %s;" % C.warn)
        button = QtWidgets.QPushButton("Restart Now")
        button.setToolTip("Save these preferences and start InventCraft "
                          "again; it asks about unsaved work first")
        button.clicked.connect(self._restart_now)
        row.addWidget(label, 1)
        row.addWidget(button)
        holder.setVisible(False)
        return holder

    @staticmethod
    def _started_scale() -> int:
        """The size the window was started at, in percent."""
        app = QtWidgets.QApplication.instance()
        return int(app.property("ui_scale") or 100)

    # the least room, in points, the window and its dialogs still work in
    LEAST_ROOM = (1000, 600)

    def _scales_that_fit(self) -> List[int]:
        """The sizes this screen has room for: with one too big, the button
        to choose another could be off the screen."""
        now = self._started_scale()
        room = QtWidgets.QApplication.primaryScreen().availableGeometry()
        most = now * min(room.width() / self.LEAST_ROOM[0],
                         room.height() / self.LEAST_ROOM[1])
        return [s for s in core_prefs.UI_SCALES
                if s <= max(100, now, most) or s == self.prefs.ui_scale]

    def _show_restart_notes(self) -> None:
        from . import i18n
        scale_note = getattr(self, "scale_note", None)
        if scale_note is not None:
            scale_note.setVisible(
                self.scale_combo.currentData() != self._started_scale())
        theme_note = getattr(self, "theme_note", None)
        if theme_note is not None:
            theme_note.setVisible(
                (self.theme_combo.currentData() or "") != current_theme())
        language_note = getattr(self, "language_note", None)
        if language_note is not None:
            language_note.setVisible(
                (self.language_combo.currentData() or "en") != i18n.current())

    def _restart_now(self) -> None:
        self.apply()
        host = self.parent()
        while host is not None and not hasattr(host, "restart_app"):
            host = host.parent()
        if host is None:
            return
        self.accept()
        host.restart_app()

    # -- a copy of them -----------------------------------------------------

    def save_copy(self, path: str = "") -> str:
        """These preferences, as set in the window now, written to a file
        of the person's choosing; its path, or "" when cancelled."""
        if not path:
            start = os.path.join(QtCore.QStandardPaths.writableLocation(
                QtCore.QStandardPaths.DocumentsLocation),
                "InventCraft preferences.json")
            path, _ = QtWidgets.QFileDialog.getSaveFileName(
                self, "Save a Copy of the Preferences", start,
                "Preferences (*.json)")
        if not path:
            return ""
        if not path.lower().endswith(".json"):
            path += ".json"
        self.apply()
        try:
            self.prefs.save(path)
        except OSError as exc:
            QtWidgets.QMessageBox.warning(
                self, "Save a Copy", "Could not write %s: %s" % (path, exc))
            return ""
        return path

    def load_copy(self, path: str = "") -> bool:
        """Preferences taken from a copy saved before: in use at once,
        the colour scheme and language from the next start."""
        import json
        if not path:
            path, _ = QtWidgets.QFileDialog.getOpenFileName(
                self, "Load Preferences", QtCore.QStandardPaths
                .writableLocation(QtCore.QStandardPaths.DocumentsLocation),
                "Preferences (*.json)")
        if not path:
            return False
        try:
            with open(path, encoding="utf-8") as handle:
                data = json.load(handle)
        except (OSError, ValueError) as exc:
            QtWidgets.QMessageBox.warning(
                self, "Load Preferences", "Could not read %s: %s"
                % (os.path.basename(path), exc))
            return False
        if not isinstance(data, dict) or not (
                {"theme", "units", "shortcuts", "language"} & set(data)):
            QtWidgets.QMessageBox.warning(
                self, "Load Preferences",
                "%s is not a copy of InventCraft's preferences."
                % os.path.basename(path))
            return False
        loaded = core_prefs.Preferences.from_dict(data)
        loaded.save()
        core_prefs.reset()
        self.prefs = core_prefs.prefs()
        apply_colours(self.prefs.colours_for(current_theme()))
        self.display_changed.emit()
        # the window's fields hold the old values: closed without saving
        # them over what was just loaded
        self.reject()
        return True

    # -- saving -------------------------------------------------------------

    def reset_colours(self) -> None:
        for key, button in self.colour_buttons.items():
            button.set_colour(as_hex(shipped(key)))
        self.apply()

    def gather(self) -> None:
        self.prefs.name = self.name_edit.text().strip()
        self.prefs.initials = self.initials_edit.text().strip()
        self.prefs.company = self.company_edit.text().strip()
        self.prefs.units = self.units_combo.currentData() or "mm"
        self.prefs.orbit = (self.orbit_combo.currentData()
                            or core_prefs.ORBIT_FREE)
        self.prefs.orbit_about = (self.about_combo.currentData()
                                  or core_prefs.ABOUT_MODEL)
        self.prefs.cube_percent = self.cube_spin.value()
        self.prefs.cube_automatic = self.cube_auto_box.isChecked()
        self.prefs.tools_below = self.tools_below_box.isChecked()
        self.prefs.balls_only = self.balls_box.isChecked()
        self.prefs.click_marks_feature = self.marks_box.isChecked()
        self.prefs.mouse_orbit = (self.mouse_orbit_combo.currentData()
                                  or core_prefs.MOUSE_RIGHT)
        self.prefs.mouse_pan = (self.mouse_pan_combo.currentData()
                                or core_prefs.MOUSE_MIDDLE)
        self.prefs.zoom_reversed = self.zoom_reversed_box.isChecked()
        self.prefs.zoom_speed = self.zoom_speed_spin.value()
        self.prefs.old_versions = self.versions_spin.value()
        self.prefs.recovery_minutes = self.recovery_spin.value()
        self.prefs.ui_scale = self.scale_combo.currentData() or 100
        self.prefs.templates_folder = self.templates_edit.text().strip()
        self.prefs.language = self.language_combo.currentData() or "en"
        self.prefs.level = self.level_combo.currentData()
        self.prefs.allow_agents = self.agents_box.isChecked()
        self.prefs.sketch_auto = {kind: box.isChecked()
                                  for kind, box in self.auto_boxes.items()}
        self.prefs.sketch_look_at = self.look_at_box.isChecked()
        self.prefs.ask_leaving_sketch = self.ask_leaving_box.isChecked()
        self.prefs.sketch_autoproject = self.autoproject_box.isChecked()
        self.prefs.dimension_to_edges = self.edge_dims_box.isChecked()
        self.prefs.angle_as_opening = self.opening_box.isChecked()
        self.prefs.keys_last_variant = self.last_variant_box.isChecked()
        self.prefs.outlines_all = self.outlines_box.isChecked()
        self.prefs.sketch_minimum_rotation = self.look_behavior.currentIndex() == 0
        from . import shortcuts
        self.prefs.shortcuts = shortcuts.changes(self.shortcut_keys())
        # only what differs from the shipped palette is written, so a
        # retuned default reaches everybody who never touched it
        self.prefs.set_colours_for(current_theme(), {
            key: button.colour() for key, button in self.colour_buttons.items()
            if button.colour().lower() != as_hex(shipped(key)).lower()})
        self.prefs.theme = (self.theme_combo.currentData()
                            or core_prefs.DEFAULT_THEME)

    def apply(self) -> None:
        self.gather()
        self.prefs.save()
        apply_colours(self.prefs.colours_for(current_theme()))
        self.display_changed.emit()

    def accept(self) -> None:
        self.apply()
        super().accept()


def open_dialog(parent, on_display_change=None) -> None:
    """Show Preferences, applying anything it changes as it is changed."""
    dialog = PreferencesDialog(parent)
    if on_display_change is not None:
        dialog.display_changed.connect(on_display_change)
    dialog.exec()
