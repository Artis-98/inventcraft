"""The Bill of Materials of an assembly, as a window, the way Inventor has it.

Two tabs.  Model Data is the assembly as it is put together: what is
placed in it directly, parts and sub-assemblies, each counted.  Parts Only
is what it is made of: every part, however deep, counted right through, a
bolt in a sub-assembly used twice counted twice over.

Every column a part's icProperties hold can be shown, and changed in the
table: what is typed goes back into the part, into the open document if
it is open, into its file if not.  Which columns show is picked from a
list and kept with the assembly, so the table stays as tidy as wanted.
"""

from __future__ import annotations

import csv
import os
from typing import Dict, List, Optional, Sequence, Tuple

from PySide6 import QtCore, QtGui, QtWidgets

from ..core import bom, process, units as unitlib
from . import icons
from .panels import DocumentProperties
from .theme import C

# what each property is called, as the icProperties window calls it
FIELD_LABELS: Dict[str, str] = dict(DocumentProperties.FIELDS)

# columns that are not properties: worked out, not typed
ITEM = "item"
THUMBNAIL = "thumbnail"
QTY = "qty"
MATERIAL = "material"
MASS = "mass"
PROCESS = "process"

COMPUTED = {ITEM: "Item", THUMBNAIL: "Thumbnail", QTY: "QTY",
            MATERIAL: "Material", MASS: "Mass", PROCESS: "Process"}

# the part number is a property too, but it is the row's name: always shown
PART_NUMBER = bom.PROP + "PartNumber"

DEFAULT = [ITEM, THUMBNAIL, PART_NUMBER, QTY, bom.PROP + "Description",
           MATERIAL, PROCESS, MASS]

AUTO = "Auto (guess)"


def material_names() -> List[str]:
    from ..core import materials
    return sorted(materials.library().materials, key=str.lower)


class ProcessDelegate(QtWidgets.QStyledItemDelegate):
    """The Process and Material columns' cells pick from a list.  A
    process can also be typed, for one the list does not have; a material
    has to be one the library knows, since its density comes from there.
    Other cells edit as usual."""

    def _column(self, index) -> str:
        held = index.data(QtCore.Qt.UserRole)
        return held[1] if held else ""

    def createEditor(self, parent, option, index):
        column = self._column(index)
        if column not in (PROCESS, MATERIAL):
            return super().createEditor(parent, option, index)
        box = QtWidgets.QComboBox(parent)
        if column == MATERIAL:
            box.addItems(material_names())
            box.setMaxVisibleItems(20)
        else:
            box.setEditable(True)
            box.addItem(AUTO)
            box.addItems(list(process.CHOICES))
        box.activated.connect(lambda _i, b=box: (
            self.commitData.emit(b), self.closeEditor.emit(b)))
        return box

    def setEditorData(self, editor, index):
        if not isinstance(editor, QtWidgets.QComboBox):
            return super().setEditorData(editor, index)
        guessed = (self._column(index) == PROCESS
                   and bool(index.data(QtCore.Qt.UserRole + 1)))
        text = "" if guessed else str(index.data(QtCore.Qt.DisplayRole) or "")
        at = editor.findText(text) if text else 0
        if at >= 0:
            editor.setCurrentIndex(at)
        else:
            editor.setEditText(text)

    def setModelData(self, editor, model, index):
        if not isinstance(editor, QtWidgets.QComboBox):
            return super().setModelData(editor, model, index)
        text = editor.currentText().strip()
        model.setData(index, "" if text == AUTO else text)

MODEL_DATA = "Model Data"
PARTS_ONLY = "Parts Only"

THUMB = 44


def heading(column: str) -> str:
    if column in COMPUTED:
        return COMPUTED[column]
    name = column[len(bom.PROP):] if column.startswith(bom.PROP) else column
    return FIELD_LABELS.get(name, name)


class BomDialog(QtWidgets.QDialog):
    """An assembly's Bill of Materials: look, change, pick the columns."""

    def __init__(self, parent, assembly, session=None, library=None) -> None:
        super().__init__(parent)
        self.assembly = assembly
        self.session = session
        self.library = library
        title = os.path.splitext(os.path.basename(
            getattr(assembly, "path", "") or "Assembly"))[0]
        self.setWindowTitle("Bill of Materials: %s" % title)
        self.setWindowIcon(icons.icon("material", 24))
        self.resize(980, 560)
        # path -> {property: value}, what has been typed and not yet kept
        self.changes: Dict[str, Dict[str, str]] = {}
        # path -> material picked and not yet kept
        self.materials: Dict[str, str] = {}
        self._filling = False

        self.columns: List[str] = list(getattr(assembly, "bom_columns", [])
                                       or DEFAULT)
        if PART_NUMBER not in self.columns:
            self.columns.insert(min(2, len(self.columns)), PART_NUMBER)

        layout = QtWidgets.QVBoxLayout(self)
        bar = QtWidgets.QHBoxLayout()
        self.columns_button = QtWidgets.QToolButton()
        self.columns_button.setText("Columns")
        self.columns_button.setIcon(icons.icon("params", 16))
        self.columns_button.setToolButtonStyle(
            QtCore.Qt.ToolButtonTextBesideIcon)
        self.columns_button.setToolTip("Pick which columns the table shows")
        self.columns_button.setPopupMode(QtWidgets.QToolButton.InstantPopup)
        self.columns_menu = QtWidgets.QMenu(self.columns_button)
        self.columns_menu.aboutToShow.connect(self._fill_columns_menu)
        self.columns_button.setMenu(self.columns_menu)
        bar.addWidget(self.columns_button)
        self.export_button = QtWidgets.QPushButton("Export...")
        self.export_button.setToolTip("Save the table shown as a CSV file")
        self.export_button.clicked.connect(self.export)
        bar.addWidget(self.export_button)
        self.buy_button = QtWidgets.QPushButton("Purchase List...")
        self.buy_button.setToolTip(
            "What to buy, by vendor: every part with a Vendor or a Vendor "
            "Part Number, counted, with its link, as a CSV file")
        self.buy_button.clicked.connect(self.export_purchase_list)
        bar.addWidget(self.buy_button)
        bar.addStretch(1)
        self.status = QtWidgets.QLabel("")
        self.status.setProperty("hint", True)
        bar.addWidget(self.status)
        layout.addLayout(bar)

        self.tabs = QtWidgets.QTabWidget()
        self.tables: Dict[str, QtWidgets.QTableWidget] = {}
        self.rows: Dict[str, List[bom.Row]] = {}
        for name in (MODEL_DATA, PARTS_ONLY):
            table = QtWidgets.QTableWidget()
            table.verticalHeader().setVisible(False)
            table.setAlternatingRowColors(True)
            table.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectItems)
            table.setIconSize(QtCore.QSize(THUMB, THUMB))
            table.setItemDelegate(ProcessDelegate(table))
            table.setContextMenuPolicy(QtCore.Qt.CustomContextMenu)
            table.customContextMenuRequested.connect(
                lambda pos, t=table: self._row_menu(t, pos))
            table.horizontalHeader().setStretchLastSection(True)
            table.itemChanged.connect(
                lambda item, tab=name: self._edited(tab, item))
            self.tables[name] = table
            self.tabs.addTab(table, name)
        layout.addWidget(self.tabs, 1)

        buttons = QtWidgets.QDialogButtonBox(
            QtWidgets.QDialogButtonBox.Ok | QtWidgets.QDialogButtonBox.Cancel)
        buttons.button(QtWidgets.QDialogButtonBox.Ok).setText("Done")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

        self._thumbnails: Dict[str, Optional[QtGui.QIcon]] = {}
        self.reload()

    # -- what is in it ------------------------------------------------------

    def reload(self) -> None:
        base = os.path.dirname(os.path.abspath(
            getattr(self.assembly, "path", "") or ".")) \
            if getattr(self.assembly, "path", "") else \
            getattr(self.assembly, "base_dir", "")
        QtWidgets.QApplication.setOverrideCursor(QtCore.Qt.WaitCursor)
        try:
            self.rows[MODEL_DATA] = bom.rows_for(self.assembly, base,
                                                 self.library, recurse=False)
            self.rows[PARTS_ONLY] = bom.rows_for(self.assembly, base,
                                                 self.library, recurse=True)
            self._overlay_open_documents()
            for name in (MODEL_DATA, PARTS_ONLY):
                self._fill(name)
        finally:
            QtWidgets.QApplication.restoreOverrideCursor()
        self.status.setText("%d at the top level, %d parts in all"
                            % (sum(r.quantity for r in self.rows[MODEL_DATA]),
                               sum(r.quantity for r in self.rows[PARTS_ONLY])))

    def _overlay_open_documents(self) -> None:
        """A part open in a tab may say more than its file: it wins."""
        if self.session is None:
            return
        for rows in self.rows.values():
            for row in rows:
                entry = self.session.by_path(row.path) if row.path else None
                document = entry.document if entry is not None else None
                held = getattr(document, "properties", None)
                if isinstance(held, dict):
                    row.extra = {str(k): str(v) for k, v in held.items()
                                 if str(v)}
                    if held.get("PartNumber"):
                        row.part_number = str(held["PartNumber"])
                    if held.get("Description"):
                        row.description = str(held["Description"])
                    material = getattr(document, "material", "")
                    if material and material != "Generic":
                        row.material = str(material)

    def available(self) -> List[str]:
        """Every column there is to show: the worked out ones, every fixed
        icProperties field, and every property any part has of its own."""
        out = [ITEM, THUMBNAIL, QTY, MATERIAL, PROCESS, MASS]
        out += [bom.PROP + key for key, _label in DocumentProperties.FIELDS]
        for rows in self.rows.values():
            for name in bom.property_names(rows):
                column = bom.PROP + name
                if column not in out:
                    out.append(column)
        for column in self.columns:
            if column not in out:
                out.append(column)
        return out

    def value(self, row: bom.Row, column: str) -> str:
        """What a cell says, a change typed in it first."""
        if column.startswith(bom.PROP):
            name = column[len(bom.PROP):]
            pending = self.changes.get(row.path, {})
            if name in pending:
                return pending[name]
            if name == "PartNumber":
                return row.part_number
            if name == "Description":
                return row.extra.get("Description", row.description)
            return row.extra.get(name, "")
        if column == ITEM:
            return str(row.item)
        if column == QTY:
            return str(row.quantity)
        if column == MATERIAL:
            return self.materials.get(row.path, row.material)
        if column == PROCESS:
            return self.process_of(row)[0]
        if column == MASS:
            grams = bom.mass_grams(row.path, self.library)
            if grams is None:
                return ""
            unit = getattr(self.assembly, "units", "mm") or "mm"
            return unitlib.mass_text(grams, unit)
        return ""

    def _row_menu(self, table, pos) -> None:
        item = table.itemAt(pos)
        held = item.data(QtCore.Qt.UserRole) if item is not None else None
        path = held[0] if held else ""
        host = self.parent()
        if not path or host is None or not hasattr(host, "open_path"):
            return
        menu = QtWidgets.QMenu(table)
        menu.addAction(icons.icon("open", 16), "Open").triggered.connect(
            lambda: host.open_path(path))
        if self._is_part(path):
            menu.addAction(icons.icon("toolpath", 16),
                           "3D Milling...").triggered.connect(
                lambda: (host.open_path(path), host.show_milling()))
        menu.exec(table.viewport().mapToGlobal(pos))

    def process_of(self, row: bom.Row) -> Tuple[str, str]:
        """(process, why it was guessed): why is "" when it was chosen."""
        pending = self.changes.get(row.path, {})
        if process.PROPERTY in pending:
            picked = pending[process.PROPERTY]
        else:
            picked = process.chosen(row.extra)
        if picked:
            return picked, ""
        guessed, why = process.guess(row.path, self.library)
        return guessed, why or "nothing to go on"

    def _thumbnail(self, path: str) -> Optional[QtGui.QIcon]:
        if path in self._thumbnails:
            return self._thumbnails[path]
        icon = None
        try:
            from ..core import fileformat
            data = fileformat.thumbnail_of(path) if path else None
            if data:
                pixmap = QtGui.QPixmap()
                if pixmap.loadFromData(data):
                    icon = QtGui.QIcon(pixmap.scaled(
                        THUMB, THUMB, QtCore.Qt.KeepAspectRatio,
                        QtCore.Qt.SmoothTransformation))
        except Exception:
            icon = None
        self._thumbnails[path] = icon
        return icon

    def _fill(self, name: str) -> None:
        table = self.tables[name]
        rows = self.rows.get(name, [])
        self._filling = True
        table.clear()
        table.setColumnCount(len(self.columns))
        table.setHorizontalHeaderLabels([heading(c) for c in self.columns])
        table.setRowCount(len(rows))
        shows_thumbnails = THUMBNAIL in self.columns
        for r, row in enumerate(rows):
            for c, column in enumerate(self.columns):
                if column == THUMBNAIL:
                    item = QtWidgets.QTableWidgetItem()
                    icon = self._thumbnail(row.path)
                    if icon is not None:
                        item.setIcon(icon)
                    item.setFlags(QtCore.Qt.ItemIsEnabled)
                else:
                    item = QtWidgets.QTableWidgetItem(self.value(row, column))
                    if column == MATERIAL and self._is_part(row.path):
                        item.setFlags(QtCore.Qt.ItemIsEnabled
                                      | QtCore.Qt.ItemIsSelectable
                                      | QtCore.Qt.ItemIsEditable)
                        item.setToolTip("Double-click to pick a material")
                        if row.path in self.materials:
                            item.setForeground(QtGui.QBrush(
                                QtGui.QColor(C.accent)))
                    elif column == PROCESS:
                        item.setFlags(QtCore.Qt.ItemIsEnabled
                                      | QtCore.Qt.ItemIsSelectable
                                      | QtCore.Qt.ItemIsEditable)
                        _text, why = self.process_of(row)
                        item.setData(QtCore.Qt.UserRole + 1, bool(why))
                        if why:
                            font = item.font()
                            font.setItalic(True)
                            item.setFont(font)
                            item.setForeground(QtGui.QBrush(
                                QtGui.QColor(C.text_dim)))
                            item.setToolTip("Guessed: %s.  Double-click to "
                                            "pick how it is made." % why)
                        else:
                            if process.PROPERTY in self.changes.get(
                                    row.path, {}):
                                item.setForeground(QtGui.QBrush(
                                    QtGui.QColor(C.accent)))
                            item.setToolTip("Picked for this part; choose "
                                            "%s to go back to the guess"
                                            % AUTO)
                    elif column.startswith(bom.PROP):
                        item.setFlags(QtCore.Qt.ItemIsEnabled
                                      | QtCore.Qt.ItemIsSelectable
                                      | QtCore.Qt.ItemIsEditable)
                        if column[len(bom.PROP):] in self.changes.get(
                                row.path, {}):
                            item.setForeground(QtGui.QBrush(
                                QtGui.QColor(C.accent)))
                    else:
                        item.setFlags(QtCore.Qt.ItemIsEnabled
                                      | QtCore.Qt.ItemIsSelectable)
                        item.setForeground(QtGui.QBrush(
                            QtGui.QColor(C.text_dim)))
                if column in (ITEM, QTY, MASS):
                    item.setTextAlignment(QtCore.Qt.AlignCenter)
                item.setData(QtCore.Qt.UserRole, (row.path, column))
                table.setItem(r, c, item)
            if shows_thumbnails:
                table.setRowHeight(r, THUMB + 6)
        table.resizeColumnsToContents()
        if shows_thumbnails:
            # as wide as the picture, or as its heading if that is wider
            column = self.columns.index(THUMBNAIL)
            table.setColumnWidth(column, max(table.columnWidth(column),
                                             THUMB + 16))
        self._filling = False

    # -- changing it ----------------------------------------------------------

    def _edited(self, tab: str, item: QtWidgets.QTableWidgetItem) -> None:
        if self._filling:
            return
        held = item.data(QtCore.Qt.UserRole)
        if not held:
            return
        path, column = held
        if path and column == MATERIAL:
            self.set_material(path, item.text())
            return
        if path and column == PROCESS:
            self.set_value(path, process.PROPERTY, item.text())
            return
        if not path or not column.startswith(bom.PROP):
            return
        self.set_value(path, column[len(bom.PROP):], item.text())

    @staticmethod
    def _is_part(path: str) -> bool:
        from ..core import fileformat
        ext = os.path.splitext(path or "")[1].lower()
        return fileformat.TYPE_BY_EXTENSION.get(ext) == fileformat.PART

    def set_material(self, path: str, name: str) -> None:
        """Pick a part's material, for every row of it, in both tabs."""
        name = name.strip()
        if not name or not self._is_part(path):
            return
        self.materials[path] = name
        for tab in (MODEL_DATA, PARTS_ONLY):
            self._fill(tab)

    def set_value(self, path: str, name: str, text: str) -> None:
        """Type a property of one part, for every row of it, in both tabs."""
        self.changes.setdefault(path, {})[name] = text.strip()
        for tab in (MODEL_DATA, PARTS_ONLY):
            self._fill(tab)

    def _share_out(self) -> None:
        """A line of equal frame members is several files: what was typed
        on it goes into each."""
        for rows in self.rows.values():
            for row in rows:
                for path in row.also:
                    if row.path in self.changes:
                        self.changes.setdefault(path, {}).update(
                            self.changes[row.path])
                    if row.path in self.materials:
                        self.materials[path] = self.materials[row.path]

    def apply(self) -> List[str]:
        """Keep what was typed: in the open document, or in the file.

        Returns the files written, which are those not open anywhere.
        """
        written = []
        self._share_out()
        for path, changes in self.changes.items():
            entry = self.session.by_path(path) if self.session else None
            document = entry.document if entry is not None else None
            if document is not None and isinstance(
                    getattr(document, "properties", None), dict):
                for name, value in changes.items():
                    if value:
                        document.properties[name] = value
                    else:
                        document.properties.pop(name, None)
                document.modified = True
                continue
            if path and os.path.exists(path):
                bom.write_properties(path, changes)
                written.append(path)
        self.changes = {}
        for path, name in self.materials.items():
            entry = self.session.by_path(path) if self.session else None
            document = entry.document if entry is not None else None
            if document is not None and hasattr(document, "material"):
                if document.material != name:
                    if hasattr(document, "push_undo"):
                        document.push_undo()
                    document.material = name
                    # the density goes with the material
                    if hasattr(document, "_density_override"):
                        document._density_override = None
                    document.modified = True
                continue
            if path and os.path.exists(path):
                bom.write_material(path, name)
                if path not in written:
                    written.append(path)
        self.materials = {}
        return written

    def accept(self) -> None:
        self.apply()
        super().accept()

    # -- columns --------------------------------------------------------------

    def _fill_columns_menu(self) -> None:
        menu = self.columns_menu
        menu.clear()
        for column in self.available():
            action = menu.addAction(heading(column))
            action.setCheckable(True)
            action.setChecked(column in self.columns)
            # the part number names the row, so it stays
            action.setEnabled(column != PART_NUMBER)
            action.toggled.connect(
                lambda on, c=column: self.show_column(c, on))
        menu.addSeparator()
        menu.addAction("Add a property column...").triggered.connect(
            self._add_property_column)
        menu.addAction("Back to the usual columns").triggered.connect(
            self._usual_columns)

    def show_column(self, column: str, visible: bool) -> None:
        if visible and column not in self.columns:
            # on the end: the order the table is in is the user's
            self.columns.append(column)
        elif not visible and column in self.columns and column != PART_NUMBER:
            self.columns.remove(column)
        self._remember_columns()
        for tab in (MODEL_DATA, PARTS_ONLY):
            self._fill(tab)

    def _add_property_column(self) -> None:
        name, ok = QtWidgets.QInputDialog.getText(
            self, "Add a property column",
            "Property name, a new one or one the parts already have:")
        name = (name or "").strip()
        if ok and name:
            self.show_column(bom.PROP + name, True)

    def _usual_columns(self) -> None:
        self.columns = list(DEFAULT)
        self._remember_columns()
        for tab in (MODEL_DATA, PARTS_ONLY):
            self._fill(tab)

    def _remember_columns(self) -> None:
        if hasattr(self.assembly, "bom_columns"):
            if self.assembly.bom_columns != self.columns:
                self.assembly.bom_columns = list(self.columns)
                self.assembly.modified = True

    # -- out ------------------------------------------------------------------

    def export(self) -> None:
        # by the table, not by the words on its tab: those are translated
        tab = next(name for name, table in self.tables.items()
                   if table is self.tabs.currentWidget())
        start = os.path.splitext(getattr(self.assembly, "path", "") or
                                 "Bill of Materials")[0] + " BOM.csv"
        path, _ = QtWidgets.QFileDialog.getSaveFileName(
            self, "Export the Bill of Materials", start, "CSV (*.csv)")
        if path:
            self.write_csv(path, tab)

    def export_purchase_list(self, path: str = "") -> int:
        from .asm5_ui import write_purchase_list

        if not path:
            start = os.path.splitext(getattr(self.assembly, "path", "") or
                                     "Purchase List")[0] + " to buy.csv"
            path, _ = QtWidgets.QFileDialog.getSaveFileName(
                self, "Purchase List", start, "CSV (*.csv)")
            if not path:
                return 0
        count = write_purchase_list(self.rows.get(PARTS_ONLY, []), path)
        self.status.setText("%d bought part%s listed." % (
            count, "" if count == 1 else "s") if count else
            "Nothing has a Vendor or a Vendor Part Number yet.")
        return count

    def write_csv(self, path: str, tab: str = PARTS_ONLY) -> None:
        columns = [c for c in self.columns if c != THUMBNAIL]
        with open(path, "w", newline="", encoding="utf-8-sig") as handle:
            writer = csv.writer(handle)
            writer.writerow([heading(c) for c in columns])
            for row in self.rows.get(tab, []):
                writer.writerow([self.value(row, c) for c in columns])
