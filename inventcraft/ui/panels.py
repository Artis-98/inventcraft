"""Parameter table, properties readout and other side panels."""

from __future__ import annotations

import os
from typing import Any, Dict, List, Optional, Tuple

from PySide6 import QtCore, QtGui, QtWidgets

from ..core import kernel
from ..core import units as unitlib
from ..core.document import Document
from ..core.params import ExpressionError, decimal_points
from ..core import drawunits
from ..core.titleblocks import NO_COMPANY
from . import icons
from .theme import MONO_STACK, C, shown

COLUMNS = ("Name", "Used by", "Unit", "Expression", "Value", "Comment",
           "Tolerance")
NAME, USED, UNIT, EXPRESSION, VALUE, COMMENT, TOLERANCE = range(len(COLUMNS))

HEADER, MODEL, USER, PART = "header", "model", "user", "part"



class _ExpressionDelegate(QtWidgets.QStyledItemDelegate):
    """The Expression cells' editor, offering the names as they are typed."""

    def __init__(self, dialog) -> None:
        super().__init__(dialog.table)
        self.dialog = dialog

    def createEditor(self, parent, option, index):
        from .widgets import NameCompleter
        edit = QtWidgets.QLineEdit(parent)
        edit._names = NameCompleter(edit, lambda: list(
            self.dialog._scope()))
        return edit

class ParametersDialog(QtWidgets.QDialog):
    """Every parameter of the document, the way Inventor lays them out.

    Model parameters first: each sketch dimension and each value a feature
    was given, named d1, d2 and so on across the part.  Then the user
    parameters somebody added by name.  Both halves can be renamed and
    rewritten in place, and a change lands where the value lives, on the
    sketch or the feature, so the table and the model never disagree.

    Opened on an assembly, with ``components`` (assembly_params), the
    assembly's own parameters come first and then every part's, each named
    for its part: Box_d2.  Changing one changes the part; writing one in
    terms of another part or of the assembly makes the assembly drive it.
    """

    changed = QtCore.Signal()
    # the part documents a change from an assembly reached
    parts_changed = QtCore.Signal(list)

    def __init__(self, doc, parent=None, components=None) -> None:
        super().__init__(parent)
        self.doc = doc
        self.components = components
        self._loading = False
        # what each table row stands for: (kind, name), and the unit its
        # numbers are shown and typed in, with what sort of number it is
        self._rows: List[Tuple[str, str]] = []
        self._units: List[Tuple[str, Optional[str]]] = []

        self.setWindowTitle("Parameters")
        self.setWindowIcon(icons.icon("params", 24))
        self.resize(820, 480)

        root = QtWidgets.QVBoxLayout(self)
        root.setContentsMargins(12, 12, 12, 12)
        root.setSpacing(9)

        bar = QtWidgets.QHBoxLayout()
        self.add_btn = QtWidgets.QPushButton("Add")
        self.add_btn.setIcon(icons.icon("new", 15))
        self.add_btn.setToolTip("Add a user parameter")
        self.del_btn = QtWidgets.QPushButton("Delete")
        self.del_btn.setIcon(icons.icon("delete", 15))
        self.del_btn.setToolTip("Delete the selected user parameter")
        bar.addWidget(self.add_btn)
        bar.addWidget(self.del_btn)
        self.release_btn = QtWidgets.QPushButton("Release")
        self.release_btn.setToolTip(
            "Stop the assembly driving the selected part parameter; the part "
            "keeps the value it has")
        self.release_btn.setVisible(components is not None)
        bar.addWidget(self.release_btn)
        self.export_btn = QtWidgets.QPushButton("Export CSV...")
        self.export_btn.setToolTip("Every parameter in a spreadsheet file")
        self.import_btn = QtWidgets.QPushButton("Import CSV...")
        self.import_btn.setToolTip("Read a spreadsheet of them back in: "
                                   "what differs changes")
        for b in (self.export_btn, self.import_btn):
            b.setVisible(components is None)
            bar.addWidget(b)
        self.export_btn.clicked.connect(self.export_csv)
        self.import_btn.clicked.connect(self.import_csv)
        self.link_btn = QtWidgets.QPushButton("Link...")
        self.link_btn.setToolTip(
            "Take parameters from another part, an assembly or a CSV file: "
            "they are changed there, and follow here")
        self.link_btn.clicked.connect(lambda: self.link())
        self.unlink_btn = QtWidgets.QPushButton("Unlink")
        self.unlink_btn.setToolTip("Make the selected linked parameter an "
                                   "ordinary one, at the value it has")
        self.unlink_btn.clicked.connect(self._unlink)
        bar.addWidget(self.link_btn)
        bar.addWidget(self.unlink_btn)
        bar.addStretch(1)
        hint = QtWidgets.QLabel(
            "Any parameter can be written in terms of another, "
            "e.g. width / 2 - wall or d3 * 2")
        hint.setProperty("hint", True)
        bar.addWidget(hint)
        root.addLayout(bar)

        self.table = QtWidgets.QTableWidget(0, len(COLUMNS))
        self.table.setHorizontalHeaderLabels(COLUMNS)
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectRows)
        header = self.table.horizontalHeader()
        for col in (NAME, USED, UNIT, VALUE):
            header.setSectionResizeMode(
                col, QtWidgets.QHeaderView.ResizeToContents)
        header.setSectionResizeMode(EXPRESSION, QtWidgets.QHeaderView.Stretch)
        header.setSectionResizeMode(COMMENT, QtWidgets.QHeaderView.Stretch)
        root.addWidget(self.table, 1)

        self.message = QtWidgets.QLabel("")
        self.message.setProperty("hint", True)
        self.message.setWordWrap(True)
        root.addWidget(self.message)

        buttons = QtWidgets.QHBoxLayout()
        buttons.addStretch(1)
        close = QtWidgets.QPushButton("Done")
        close.setProperty("primary", True)
        buttons.addWidget(close)
        root.addLayout(buttons)

        self.add_btn.clicked.connect(self._add)
        self.del_btn.clicked.connect(self._delete)
        self.release_btn.clicked.connect(self._release)
        close.clicked.connect(self.accept)
        self.table.itemChanged.connect(self._item_changed)
        self.table.currentCellChanged.connect(
            lambda *_a: self._sync_buttons())
        self.table.currentCellChanged.connect(
            lambda *_a: self._explain_current())
        self.table.setItemDelegateForColumn(
            EXPRESSION, _ExpressionDelegate(self))

        self.reload()

    # ----------------------------------------------------------------------

    @property
    def _has_model(self) -> bool:
        return hasattr(self.doc, "model_parameters")

    def _model(self) -> List[Any]:
        return self.doc.model_parameters() if self._has_model else []

    def _taken(self) -> set:
        if self._has_model:
            from ..core.modelparams import taken_names
            return taken_names(self.doc)
        return set(self.doc.params.names())

    def _consumers(self, name: str) -> List[str]:
        if not self._has_model:
            return []
        from ..core.modelparams import consumers
        return consumers(self.doc, name)

    @property
    def doc_unit(self) -> str:
        return unitlib.known(getattr(self.doc, "units", "mm") or "mm")

    def _unit_of(self, unit: str, own: bool = False
                 ) -> Tuple[str, Optional[str]]:
        """(the unit to show, the sort of number) for a row's unit.

        A model parameter's "mm" means a length, shown in the document's
        units.  A user parameter's unit is its own (``own``).
        """
        if not unit:
            return "", None
        if unit == "mm" and not own:
            return self.doc_unit, unitlib.LENGTH
        if unit in unitlib.LENGTHS:
            return unit, unitlib.LENGTH
        if unit == "deg":
            return "deg", unitlib.ANGLE
        return unit, None

    def reload(self) -> None:
        self._loading = True
        self.table.setRowCount(0)
        self._rows = []
        self._units = []
        errors = []

        model = self._model()
        if self._has_model:
            self._add_header("Model Parameters", len(model))
            for m in model:
                used = [m.owner] + [f for f in self._consumers(m.name)
                                    if f != m.owner]
                self._add_row(MODEL, m.name, ", ".join(used), m.unit,
                              m.expression, m.value, m.error, m.comment,
                              reference=m.reference, label=m.label)
                if m.error:
                    errors.append("%s: %s" % (m.name, m.error))

        if self.components is not None:
            self.components.refresh_assembly()
        from ..core import paramlink
        paramlink.refresh(self.doc)
        self.doc.params.evaluate_all()
        linked = paramlink.linked(self.doc)
        users = [p for p in self.doc.params if not p.link_file]
        if self._has_model:
            self._add_header("User Parameters", len(users))
        elif self.components is not None:
            self._add_header("Assembly Parameters", len(users))
        for param in users:
            self._add_row(USER, param.name,
                          ", ".join(self._consumers(param.name)), param.unit,
                          param.expression, param.value, param.error,
                          param.comment)
            if param.error:
                errors.append("%s: %s" % (param.name, param.error))

        for file in paramlink.files(self.doc):
            held = [p for p in linked if p.link_file == file]
            self._add_header("Linked from %s" % file, len(held))
            for param in held:
                self._add_linked(param)
                if param.link_error:
                    errors.append("%s: %s" % (param.name, param.link_error))

        if self.components is not None:
            errors += self._add_parts()

        self.message.setText("; ".join(errors))
        self.message.setStyleSheet("color: %s;" % (C.error if errors
                                                   else C.text_dim))
        self._loading = False
        self._sync_buttons()

    def _add_parts(self) -> List[str]:
        """A section for each part the assembly places."""
        errors: List[str] = []
        _scope, driver_errors = self.components.scope()
        by_part: Dict[str, List[Any]] = {}
        order: List[Any] = []
        for row in self.components.rows():
            if row.component.prefix not in by_part:
                by_part[row.component.prefix] = []
                order.append(row.component)
            by_part[row.component.prefix].append(row)
        for component in order:
            rows = by_part[component.prefix]
            self._add_header("%s  (%s)" % (component.prefix,
                                           os.path.basename(component.path)),
                             len(rows))
            for row in rows:
                error = driver_errors.get(row.qualified, "") or row.error
                comment = ("driven by the assembly" if row.driven else "")
                self._add_row(PART, row.qualified, row.owner, row.unit,
                              row.driven or row.expression, row.value, error,
                              comment, reference=row.reference)
                if row.driven:
                    r = self.table.rowCount() - 1
                    for col in range(len(COLUMNS)):
                        item = self.table.item(r, col)
                        if item is not None:
                            item.setForeground(QtGui.QBrush(QtGui.QColor(
                                C.error if error else shown(C.sketch_free))))
                if error:
                    errors.append("%s: %s" % (row.qualified, error))
        return errors

    def _add_linked(self, param) -> None:
        """A row read from another file: renamed and described here, its
        value set there."""
        self._add_row(USER, param.name,
                      ", ".join(self._consumers(param.name)), param.unit,
                      param.expression, param.value, param.error,
                      param.comment)
        row = self.table.rowCount() - 1
        for col in (EXPRESSION, UNIT):
            item = self.table.item(row, col)
            item.setFlags(QtCore.Qt.ItemIsEnabled
                          | QtCore.Qt.ItemIsSelectable)
            font = item.font()
            font.setItalic(True)
            item.setFont(font)
        item = self.table.item(row, EXPRESSION)
        item.setToolTip(param.link_error or "%s in %s: change it there" % (
            param.link_name, param.link_file))
        if param.link_error:
            item.setForeground(QtGui.QBrush(QtGui.QColor(C.error)))

    def link(self, path: str = "", names=None, prefix: str = ""):
        """Link...: a file, then which of its parameters."""
        from ..core import paramlink
        if not path:
            start = os.path.dirname(getattr(self.doc, "path", "") or "")
            path, _ = QtWidgets.QFileDialog.getOpenFileName(
                self, "Link Parameters", start, paramlink.FILTER)
        if not path:
            return []
        try:
            if names is None:
                dialog = LinkParametersDialog(self, path)
                if dialog.exec() != QtWidgets.QDialog.Accepted:
                    return []
                names, prefix = dialog.chosen(), dialog.prefix.text().strip()
            if hasattr(self.doc, "push_undo"):
                self.doc.push_undo()
            made = paramlink.link(self.doc, path, names, prefix)
        except (ValueError, OSError, ExpressionError) as exc:
            QtWidgets.QMessageBox.warning(self, "Link Parameters", str(exc))
            return []
        self.reload()
        self.changed.emit()
        return made

    def _unlink(self) -> None:
        from ..core import paramlink
        kind, name = self._selected()
        if kind == USER and paramlink.unlink(self.doc, [name]):
            self.reload()
            self.changed.emit()

    def _add_header(self, title: str, count: int) -> None:
        row = self.table.rowCount()
        self.table.insertRow(row)
        item = QtWidgets.QTableWidgetItem("%s  (%d)" % (title, count))
        font = item.font()
        font.setBold(True)
        item.setFont(font)
        item.setFlags(QtCore.Qt.ItemIsEnabled)
        item.setForeground(QtGui.QBrush(QtGui.QColor(C.text_dim)))
        self.table.setItem(row, 0, item)
        self.table.setSpan(row, 0, 1, len(COLUMNS))
        self._rows.append((HEADER, title))
        self._units.append(("", None))

    def _add_row(self, kind: str, name: str, used: str, unit: str,
                 expression: str, value: float, error: str, comment: str,
                 reference: bool = False, label: str = "") -> None:
        row = self.table.rowCount()
        self.table.insertRow(row)
        shown_unit, sort = self._unit_of(unit, own=kind == USER)
        if sort == unitlib.LENGTH:
            expression = unitlib.for_display(expression, shown_unit)
            value = unitlib.to_unit(value, shown_unit)
        tol = (getattr(self.doc, "tolerances", {}) or {}).get(name, "")
        items = [QtWidgets.QTableWidgetItem(text) for text in (
            name, used, shown_unit,
            "(measured)" if reference else expression,
            "-" if error else "%.6g" % value, comment, tol)]
        if tol and not error:
            try:
                from ..core import tolerance as tollib
                lo, hi = tollib.limits(value, tol)
                items[TOLERANCE].setToolTip("%.4f to %.4f" % (lo, hi))
            except Exception:                           # noqa: BLE001
                pass
        if kind == PART or not hasattr(self.doc, "set_tolerance"):
            items[TOLERANCE].setFlags(QtCore.Qt.ItemIsEnabled
                                      | QtCore.Qt.ItemIsSelectable)
        locked = QtCore.Qt.ItemIsEnabled | QtCore.Qt.ItemIsSelectable
        # what is worked out is never typed into, and a model parameter's
        # unit is the dimension's own
        for col in (USED, VALUE):
            items[col].setFlags(locked)
        if kind == MODEL:
            items[UNIT].setFlags(locked)
        if kind == PART:
            # a part's parameter is renamed and described in the part
            for col in (NAME, UNIT, COMMENT):
                items[col].setFlags(locked)
            items[USED].setToolTip("%s, %s" % (used.split(", ")[0], label))
        if reference:
            items[EXPRESSION].setFlags(locked)
            items[EXPRESSION].setToolTip(
                "A driven dimension: it measures the sketch, so it is read "
                "here and set nowhere")
            for item in items:
                f = item.font()
                f.setItalic(True)
                item.setFont(f)
        if error:
            for col in (NAME, EXPRESSION, VALUE):
                items[col].setForeground(QtGui.QBrush(QtGui.QColor(C.error)))
            items[EXPRESSION].setToolTip("\n".join(
                self._why(name, expression) or [error]))
        else:
            items[VALUE].setForeground(QtGui.QBrush(QtGui.QColor(C.ok)))
        for col, item in enumerate(items):
            self.table.setItem(row, col, item)
        self._rows.append((kind, name))
        self._units.append((shown_unit, sort))

    def row_of(self, name: str) -> int:
        """The table row a parameter is on, or -1."""
        for row, (kind, held) in enumerate(self._rows):
            if kind != HEADER and held == name:
                return row
        return -1

    def _selected(self) -> Tuple[str, str]:
        row = self.table.currentRow()
        if 0 <= row < len(self._rows):
            return self._rows[row]
        return (HEADER, "")

    def _sync_buttons(self) -> None:
        kind, name = self._selected()
        self.del_btn.setEnabled(kind == USER)
        held = self.doc.params.get(name) if kind == USER else None
        self.unlink_btn.setEnabled(bool(held is not None
                                        and held.link_file))
        self.release_btn.setEnabled(
            kind == PART and self.components is not None
            and name in (getattr(self.doc, "drivers", {}) or {}))

    def _release(self) -> None:
        kind, name = self._selected()
        if kind != PART or self.components is None:
            return
        self.components.release(name)
        self.reload()
        self.changed.emit()

    def _add(self) -> None:
        if self._has_model:
            from ..core.modelparams import fresh_name
            name = fresh_name(self._taken())
        else:
            i = 1
            while "d%d" % i in self.doc.params:
                i += 1
            name = "d%d" % i
        # a new one is ten of whatever the document is in
        self.doc.params.add(name, unitlib.for_storage("10", self.doc_unit),
                            unit=self.doc_unit)
        self.reload()
        self.changed.emit()
        self.table.setCurrentCell(self.row_of(name), NAME)

    def _delete(self) -> None:
        kind, name = self._selected()
        if kind != USER:
            return
        if self._has_model:
            from ..core.modelparams import users_of
            dependents = users_of(self.doc, name) + [
                f for f in self._consumers(name)]
        else:
            dependents = self.doc.params.dependents(name)
        if dependents:
            answer = QtWidgets.QMessageBox.question(
                self, "Delete parameter",
                "%s is used by %s.\n\nDelete it anyway?"
                % (name, ", ".join(dependents)))
            if answer != QtWidgets.QMessageBox.Yes:
                return
        self.doc.params.remove(name)
        self.reload()
        self.changed.emit()

    def _item_changed(self, item: QtWidgets.QTableWidgetItem) -> None:
        if self._loading:
            return
        row, col = item.row(), item.column()
        if not 0 <= row < len(self._rows):
            return
        kind, name = self._rows[row]
        if kind == HEADER:
            return
        text = item.text()
        shown_unit, sort = self._units[row]
        if col == EXPRESSION and sort == unitlib.LENGTH:
            # typed in the unit shown, kept with that unit written in
            text = unitlib.for_storage(text, shown_unit)
        elif col == EXPRESSION:
            text = decimal_points(text)
        if kind == PART:
            self._part_changed(name, col, text)
            return
        try:
            if col == NAME:
                if hasattr(self.doc, "rename_parameter"):
                    self.doc.rename_parameter(name, text.strip())
                else:
                    self.doc.params.rename(name, text.strip())
            elif col == EXPRESSION:
                if kind == USER:
                    self.doc.params.set_expression(name, text)
                else:
                    self.doc.set_parameter(name, text)
            elif col == TOLERANCE:
                self.doc.set_tolerance(name, text)
            elif col == UNIT and kind == USER:
                self.doc.params[name].unit = text.strip() or "mm"
            elif col == COMMENT:
                if kind == USER:
                    self.doc.params[name].comment = text
                else:
                    from ..core.modelparams import find
                    found = find(self.doc, name)
                    if found is not None:
                        found.set_comment(text)
        except (ExpressionError, ValueError) as exc:
            QtWidgets.QMessageBox.warning(self, "Parameter", str(exc))
        if hasattr(self.doc, "modified"):
            self.doc.modified = True
        changed = []
        if self.components is not None:
            # an assembly parameter may be what a driver reads
            try:
                changed = self.components.apply()
            except ExpressionError:
                changed = []
        self.reload()
        if changed:
            self.parts_changed.emit(changed)
        self.changed.emit()

    # -- why an expression is wrong ------------------------------------

    def _scope(self):
        try:
            if hasattr(self.doc, "parameter_scope"):
                return self.doc.parameter_scope()
            return self.doc.params.scope()
        except Exception:                               # noqa: BLE001
            return {}

    def _why(self, name: str, expression: str):
        from ..core.params import explain
        scope = {k: v for k, v in self._scope().items() if k != name}
        try:
            return explain(expression, scope, self.doc.params, name)
        except Exception:                               # noqa: BLE001
            return []

    def _explain_current(self) -> None:
        """A broken row's reasons under the table, when it is picked."""
        row = self.table.currentRow()
        if not 0 <= row < len(self._rows):
            return
        kind, name = self._rows[row]
        item = self.table.item(row, EXPRESSION)
        value = self.table.item(row, VALUE)
        if kind == HEADER or item is None or value is None \
                or value.text() != "-":
            return
        self.message.setText("%s: %s" % (name, "  ".join(
            self._why(name, item.text()))))

    # -- a spreadsheet of them ------------------------------------------

    def export_csv(self, path: str = "") -> int:
        from ..core import paramcsv
        if not path:
            path, _ = QtWidgets.QFileDialog.getSaveFileName(
                self, "Export Parameters", "parameters.csv",
                "CSV (*.csv)")
        if not path:
            return 0
        n = paramcsv.export(self.doc, path)
        self.message.setText("%d parameters written to %s." % (n, path))
        return n

    def import_csv(self, path: str = ""):
        from ..core import paramcsv
        if not path:
            path, _ = QtWidgets.QFileDialog.getOpenFileName(
                self, "Import Parameters", "", "CSV (*.csv *.txt)")
        if not path:
            return None
        if hasattr(self.doc, "push_undo"):
            self.doc.push_undo()
        report = paramcsv.import_file(self.doc, path)
        self.reload()
        self.message.setText("  ".join(report.lines()))
        self.changed.emit()
        return report

    def _part_changed(self, name: str, col: int, text: str) -> None:
        if col != EXPRESSION or self.components is None:
            self.reload()
            return
        try:
            changed = self.components.set(name, text)
        except ExpressionError as exc:
            QtWidgets.QMessageBox.warning(self, "Parameter", str(exc))
            changed = []
        self.reload()
        if changed:
            self.parts_changed.emit(changed)
        self.changed.emit()


class LinkParametersDialog(QtWidgets.QDialog):
    """Which of a file's parameters to link: the ones somebody named are
    ticked, its dimensions are there to tick."""

    def __init__(self, parent, path: str) -> None:
        super().__init__(parent)
        from ..core import paramlink
        self.setWindowTitle("Link Parameters")
        self.resize(420, 440)
        layout = QtWidgets.QVBoxLayout(self)
        layout.addWidget(QtWidgets.QLabel("From %s" % os.path.basename(
            path)))
        named = set(paramlink.user_names(path))
        self.list = QtWidgets.QTreeWidget()
        self.list.setHeaderLabels(["Parameter", "Value", "Comment"])
        self.list.setRootIsDecorated(False)
        offered = paramlink.values(path)
        for name in sorted(offered, key=lambda n: n not in named):
            value, unit, comment = offered[name]
            row = QtWidgets.QTreeWidgetItem([
                name, ("%.6g %s" % (value, unit)).strip(), comment])
            row.setFlags(row.flags() | QtCore.Qt.ItemIsUserCheckable)
            row.setCheckState(0, QtCore.Qt.Checked if name in named
                              else QtCore.Qt.Unchecked)
            self.list.addTopLevelItem(row)
        self.list.resizeColumnToContents(0)
        layout.addWidget(self.list, 1)
        form = QtWidgets.QFormLayout()
        self.prefix = QtWidgets.QLineEdit()
        self.prefix.setToolTip("Put in front of every name here, when a "
                               "name is already taken")
        form.addRow("Prefix", self.prefix)
        layout.addLayout(form)
        buttons = QtWidgets.QDialogButtonBox(
            QtWidgets.QDialogButtonBox.Ok | QtWidgets.QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def chosen(self) -> List[str]:
        rows = [self.list.topLevelItem(k)
                for k in range(self.list.topLevelItemCount())]
        return [r.text(0) for r in rows
                if r.checkState(0) == QtCore.Qt.Checked]


# said where the unit of a part can be changed, about a drawing's
DRAWING_UNITS = ("What the sizes on this drawing are written in, millimetres "
                 "or inches. Nothing drawn changes.")


def offer_units(box: QtWidgets.QComboBox, drawing: bool) -> None:
    """A box of units: a drawing is written in two of them only."""
    for i in range(box.count()):
        box.model().item(i).setEnabled(
            not drawing or box.itemData(i) in drawunits.UNITS)


class DocumentProperties(QtWidgets.QWidget):
    """What the document says about itself, and what it is called.

    Inventor calls these iProperties, and they are the other half of the
    Preferences window: your name is set once, in Preferences, and lands
    here on every new document, where it can be changed for this one
    document without changing who you are.  A title block and a parts list
    read these fields, which is the whole reason they exist.

    Below the fixed fields sit the custom ones, icProperties: any name, any
    value, kept in the same file.  A parts list can show one as a column
    and a title block can ask for one as {Model.Name}, so a supplier or a
    stock number typed once turns up everywhere the part does.
    """

    changed = QtCore.Signal()
    # a different unit picked: the window asks how before anything changes
    units_requested = QtCore.Signal(str)

    FIELDS = (
        ("Title", "Title"),
        ("PartNumber", "Part Number"),
        ("Designer", "Designer"),
        ("Company", "Company"),
        ("Revision", "Revision"),
        ("Description", "Description"),
        ("Project", "Project"),
        ("StockNumber", "Stock Number"),
        ("Vendor", "Vendor"),
        ("VendorPartNumber", "Vendor Part Number"),
        ("VendorLink", "Vendor Link"),
        ("EstimatedCost", "Estimated Cost"),
        ("Comments", "Comments"),
    )

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.document = None
        root = QtWidgets.QVBoxLayout(self)
        root.setContentsMargins(10, 8, 10, 4)
        root.setSpacing(6)
        form = QtWidgets.QFormLayout()
        form.setSpacing(6)
        root.addLayout(form)

        # This document's own unit.  Preferences sets the one new documents
        # start in; this is where one part is told otherwise, years later.
        self.units_combo = QtWidgets.QComboBox()
        for key, label in unitlib.LABELS.items():
            self.units_combo.addItem("%s  (%s)" % (label, key), key)
        self.units_combo.activated.connect(self._units_picked)
        form.addRow("Units", self.units_combo)

        self.edits = {}
        for key, label in self.FIELDS:
            edit = QtWidgets.QLineEdit()
            edit.editingFinished.connect(self._write)
            self.edits[key] = edit
            form.addRow(label, edit)

        heading = QtWidgets.QLabel("Custom")
        heading.setProperty("hint", True)
        root.addWidget(heading)
        self.custom = QtWidgets.QTableWidget(0, 2)
        self.custom.setHorizontalHeaderLabels(("Name", "Value"))
        self.custom.verticalHeader().setVisible(False)
        self.custom.horizontalHeader().setStretchLastSection(True)
        self.custom.setMinimumHeight(110)
        self.custom.itemChanged.connect(lambda _item: self._write())
        root.addWidget(self.custom)
        row = QtWidgets.QHBoxLayout()
        self.add_button = QtWidgets.QPushButton("Add")
        self.add_button.clicked.connect(self.add_custom)
        self.remove_button = QtWidgets.QPushButton("Remove")
        self.remove_button.clicked.connect(self.remove_custom)
        row.addWidget(self.add_button)
        row.addWidget(self.remove_button)
        row.addStretch(1)
        root.addLayout(row)

    def update_from(self, doc) -> None:
        self.document = doc if hasattr(doc, "properties") else None
        held = getattr(self.document, "properties", None) or {}
        self.setEnabled(self.document is not None)
        drawing = hasattr(doc, "title_blocks")
        offer_units(self.units_combo, drawing)
        self.units_combo.setToolTip(
            DRAWING_UNITS if drawing else
            "What this document's lengths are in. Changing it asks whether "
            "to convert, so the part keeps its size, or to keep the "
            "numbers, so the part is rescaled.")
        self.show_units(self._unit())
        for key, edit in self.edits.items():
            was = edit.blockSignals(True)
            edit.setText(str(held.get(key, "")))
            if key == "Company":
                # what a drawing's title block reads until there is one
                edit.setPlaceholderText(NO_COMPANY if hasattr(
                    doc, "title_blocks") else "")
            edit.blockSignals(was)
        was = self.custom.blockSignals(True)
        self.custom.setRowCount(0)
        for name, value in held.items():
            if name in self.edits:
                continue
            self._append(name, str(value))
        self.custom.blockSignals(was)

    def _unit(self) -> str:
        return getattr(self.document, "size_unit", "") \
            or getattr(self.document, "units", "mm") or "mm"

    def show_units(self, unit: str) -> None:
        """Point the units box at a unit without asking anything."""
        index = self.units_combo.findData(unitlib.known(unit or "mm"))
        was = self.units_combo.blockSignals(True)
        self.units_combo.setCurrentIndex(max(0, index))
        self.units_combo.blockSignals(was)

    def _units_picked(self, index: int) -> None:
        unit = self.units_combo.itemData(index)
        current = unitlib.known(self._unit())
        if self.document is None or unit == current:
            return
        # put back until the change has really been made: a cancelled
        # question must not leave the box saying something untrue
        self.show_units(current)
        self.units_requested.emit(unit)

    def _append(self, name: str, value: str) -> int:
        row = self.custom.rowCount()
        self.custom.insertRow(row)
        self.custom.setItem(row, 0, QtWidgets.QTableWidgetItem(name))
        self.custom.setItem(row, 1, QtWidgets.QTableWidgetItem(value))
        return row

    def add_custom(self) -> None:
        """A new row, named so it is unique, ready to be renamed."""
        taken = set(self.edits) | set(self._custom_values())
        n = 1
        while "Property%d" % n in taken:
            n += 1
        was = self.custom.blockSignals(True)
        row = self._append("Property%d" % n, "")
        self.custom.blockSignals(was)
        self._write()
        self.custom.setCurrentCell(row, 0)
        self.custom.editItem(self.custom.item(row, 0))

    def remove_custom(self) -> None:
        rows = sorted({i.row() for i in self.custom.selectedIndexes()},
                      reverse=True)
        if not rows and self.custom.currentRow() >= 0:
            rows = [self.custom.currentRow()]
        for row in rows:
            self.custom.removeRow(row)
        self._write()

    def _custom_values(self) -> Dict[str, str]:
        """The custom rows, by name.  A blank name is a row half typed."""
        out: Dict[str, str] = {}
        for row in range(self.custom.rowCount()):
            name_item = self.custom.item(row, 0)
            value_item = self.custom.item(row, 1)
            name = name_item.text().strip() if name_item else ""
            # a custom one may not hide behind a fixed field's name, or
            # typing in the form above would quietly overwrite it
            if not name or name in self.edits:
                continue
            out[name] = value_item.text() if value_item else ""
        return out

    def _write(self) -> None:
        if self.document is None:
            return
        held = {}
        for key, edit in self.edits.items():
            text = edit.text().strip()
            if text:
                held[key] = text
        held.update(self._custom_values())
        if held != self.document.properties:
            self.document.properties = held
            self.document.modified = True
            self.changed.emit()


class PropertiesPanel(QtWidgets.QWidget):
    """Mass properties and bounding box of the current body.

    Inventor's way with physical properties: a small part is measured as
    it is shown, a heavy one and an assembly say N/A until Update is
    pressed, because measuring them is seconds of work nobody may want.
    An assembly's mass is what its parts weigh, each in its own material.
    """

    update_requested = QtCore.Signal()
    # a part with more faces than this waits for Update
    AUTO_FACES = 3000

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(10, 8, 10, 8)
        layout.setSpacing(8)

        # Material used to be picked here, from a short hard-coded list,
        # and update_from wrote it back onto the document every time the
        # panel refreshed.  That fought the real picker on the top strip
        # and quietly reset any material this list had never heard of.
        # It reads the material now, and never writes one.
        self.material_label = QtWidgets.QLabel("")
        self.material_label.setProperty("hint", True)
        layout.addWidget(self.material_label)

        self.table = QtWidgets.QTableWidget(0, 2)
        self.table.horizontalHeader().setVisible(False)
        self.table.verticalHeader().setVisible(False)
        self.table.setShowGrid(False)
        self.table.setEditTriggers(QtWidgets.QAbstractItemView.NoEditTriggers)
        self.table.horizontalHeader().setSectionResizeMode(
            0, QtWidgets.QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(
            1, QtWidgets.QHeaderView.Stretch)
        layout.addWidget(self.table, 1)

        row = QtWidgets.QHBoxLayout()
        self.update_hint = QtWidgets.QLabel("")
        self.update_hint.setProperty("hint", True)
        self.update_hint.setWordWrap(True)
        self.update_btn = QtWidgets.QPushButton("Update")
        self.update_btn.setToolTip("Work out the physical properties now")
        self.update_btn.clicked.connect(self.update_requested.emit)
        row.addWidget(self.update_hint, 1)
        row.addWidget(self.update_btn)
        layout.addLayout(row)

    def _waiting(self, doc) -> bool:
        """True when the numbers are not worked out yet and should wait
        for Update rather than be worked out on the spot."""
        if getattr(doc, "occurrences", None) is not None:
            held = getattr(doc, "_mass_update", None)
            return held is None or doc.shape is None or \
                not kernel.same_shape(held[0], doc.shape)
        known = getattr(doc, "known_volume", None)
        if known is None or getattr(doc, "shape", None) is None:
            return False
        if known() is not None:
            return False
        return kernel.face_count(doc.shape, self.AUTO_FACES) \
            >= self.AUTO_FACES

    def update_from(self, doc: Document) -> None:
        """Show this document's numbers, or remember to when it is seen.

        Every rebuild calls this, and working out volume, area and centre
        of mass is not free on a heavy body: on a 48 part assembly it was
        most of what a rebuild cost, for a panel that is hidden until
        somebody asks for it. So while it is hidden it only notes which
        document it should describe, and does the sums when it is shown.
        """
        self._pending = doc
        if not self.isVisible():
            self._stale = True
            return
        self._stale = False
        self._fill(doc)

    def showEvent(self, event: QtGui.QShowEvent) -> None:
        super().showEvent(event)
        if getattr(self, "_stale", False):
            self._stale = False
            self._fill(getattr(self, "_pending", None))

    def _fill(self, doc) -> None:
        if doc is None:
            self.material_label.setText("")
            self.table.setRowCount(0)
            return
        look = getattr(doc, "appearance", "")
        self.material_label.setText(
            "%s  ·  %.2f g/cm³%s"
            % (getattr(doc, "material", "Generic"),
               getattr(doc, "density", 1.0),
               ("  ·  %s" % look) if look else ""))

        # a document with no solid - a CAM sheet - says what it does have
        # instead of reporting a volume of nothing
        rows = getattr(doc, "property_rows", None)
        if rows is not None:
            self.table.setRowCount(0)
            for label, value in rows():
                self._row(label, value)
            return

        self.update_btn.setVisible(False)
        self.update_hint.setText("")
        self.table.setRowCount(0)
        if getattr(doc, "shape", None) is not None and self._waiting(doc):
            for label in ("Bounding box", "Volume", "Surface area", "Mass",
                          "Centre of mass"):
                self._row(label, "N/A")
            self.update_btn.setVisible(True)
            self.update_hint.setText(
                "Press Update to work out the mass of every part in it."
                if getattr(doc, "occurrences", None) is not None else
                "A heavy body: press Update to measure it.")
            return
        held = getattr(doc, "_mass_update", None)
        props = dict(held[1]) if held is not None and \
            getattr(doc, "occurrences", None) is not None \
            else doc.mass_properties()
        if not props:
            self._row("Body", "none")
            return

        bx, by, bz = props["bbox"]
        # Suppress numerical noise in displayed coordinates only (mm).
        cx, cy, cz = (0.0 if abs(v) < 1e-10 else v for v in props["centre"])
        # in the document's own units; a millimetre part keeps the
        # centimetres a workshop reads volumes and areas in
        unit = unitlib.known(getattr(doc, "units", "mm") or "mm")
        size = lambda v: unitlib.fmt(unitlib.to_unit(v, unit), 5)  # noqa
        if unit == "mm":
            volume = "%.3f cm3" % (props["volume_mm3"] / 1000.0)
            area = "%.2f cm2" % (props["area_mm2"] / 100.0)
        else:
            volume = unitlib.volume_text(props["volume_mm3"], unit, 5)
            area = unitlib.area_text(props["area_mm2"], unit, 5)
        rows = [
            ("Bounding box", "%s x %s x %s %s" % (size(bx), size(by),
                                                  size(bz), unit)),
            ("Volume", volume),
            ("Surface area", area),
            ("Mass", unitlib.mass_text(props["mass_g"], unit, 5)),
            ("Centre of mass", "%s, %s, %s %s" % (size(cx), size(cy),
                                                  size(cz), unit)),
            ("Faces", str(props["faces"])),
            ("Edges", str(props["edges"])),
        ]
        if "contents_g" in props:
            rows.insert(3, ("Empty mass", unitlib.mass_text(
                props["empty_mass_g"], unit, 5)))
            rows.insert(4, (str(props.get("contents") or "Contents"),
                            unitlib.mass_text(props["contents_g"], unit, 5)))
        if held is not None and getattr(doc, "occurrences", None) is not None:
            rows.insert(4, ("Parts weighed", "%d%s" % (
                held[2], ", %d without a mass" % held[3] if held[3] else "")))
            self.update_btn.setVisible(True)
            self.update_btn.setText("Update")
        for label, value in rows:
            self._row(label, value)

    def _row(self, label: str, value: str) -> None:
        row = self.table.rowCount()
        self.table.insertRow(row)
        left = QtWidgets.QTableWidgetItem(label)
        left.setForeground(QtGui.QBrush(QtGui.QColor(C.text_dim)))
        right = QtWidgets.QTableWidgetItem(value)
        self.table.setItem(row, 0, left)
        self.table.setItem(row, 1, right)


class SectionBar(QtWidgets.QFrame):
    """Section View's mini toolbar: Flip, Move or Rotate, the value, OK.

    A small floating strip beside the view, as Inventor's is, so the cut
    can be set while it is looked at.  The plane can also be dragged in
    the view while this is open.
    """

    changed = QtCore.Signal()
    accepted = QtCore.Signal()
    rejected = QtCore.Signal()

    def __init__(self, parent=None) -> None:
        super().__init__(parent, QtCore.Qt.Tool | QtCore.Qt.FramelessWindowHint)
        self.setObjectName("SectionBar")
        self.setFrameShape(QtWidgets.QFrame.StyledPanel)
        self.setStyleSheet("#SectionBar { background: %s; border: 1px solid "
                           "%s; border-radius: 4px; }" % (C.panel, C.border))
        row = QtWidgets.QHBoxLayout(self)
        row.setContentsMargins(6, 4, 6, 4)
        row.setSpacing(4)

        self.flip = QtWidgets.QToolButton()
        self.flip.setText("Flip")
        self.flip.setToolTip("Keep the other side of the cut")
        self.flip.clicked.connect(self._flipped)
        row.addWidget(self.flip)

        self.move_button = QtWidgets.QToolButton()
        self.move_button.setText("Move")
        self.move_button.setCheckable(True)
        self.move_button.setChecked(True)
        self.rotate_button = QtWidgets.QToolButton()
        self.rotate_button.setText("Rotate")
        self.rotate_button.setCheckable(True)
        group = QtWidgets.QButtonGroup(self)
        group.setExclusive(True)
        group.addButton(self.move_button)
        group.addButton(self.rotate_button)
        self.move_button.toggled.connect(lambda _on: self._mode_changed())
        row.addWidget(self.move_button)
        row.addWidget(self.rotate_button)

        self.value = QtWidgets.QDoubleSpinBox()
        self.value.setDecimals(2)
        self.value.setRange(-100000.0, 100000.0)
        self.value.setSingleStep(1.0)
        self.value.setFixedWidth(110)
        self.value.setKeyboardTracking(False)
        self.value.valueChanged.connect(lambda _v: self._value_changed())
        row.addWidget(self.value)

        ok = QtWidgets.QToolButton()
        ok.setIcon(icons.icon("finish", 16))
        ok.setToolTip("OK - keep the section")
        ok.clicked.connect(self.accepted)
        cancel = QtWidgets.QToolButton()
        cancel.setIcon(icons.icon("cancel", 16))
        cancel.setToolTip("Cancel - no section")
        cancel.clicked.connect(self.rejected)
        row.addWidget(ok)
        row.addWidget(cancel)

        self.offset = 0.0
        self.angle = 0.0
        self.flipped = False
        self._mode_changed()

    @property
    def rotating(self) -> bool:
        return self.rotate_button.isChecked()

    def set_offset(self, offset: float) -> None:
        self.offset = offset
        if not self.rotating:
            self.value.blockSignals(True)
            self.value.setValue(offset)
            self.value.blockSignals(False)

    def _mode_changed(self) -> None:
        self.value.blockSignals(True)
        if self.rotating:
            self.value.setSuffix(" deg")
            self.value.setValue(self.angle)
        else:
            self.value.setSuffix(" mm")
            self.value.setValue(self.offset)
        self.value.blockSignals(False)

    def _value_changed(self) -> None:
        if self.rotating:
            self.angle = self.value.value()
        else:
            self.offset = self.value.value()
        self.changed.emit()

    def _flipped(self) -> None:
        self.flipped = not self.flipped
        self.changed.emit()

    def keyPressEvent(self, event: QtGui.QKeyEvent) -> None:
        if event.key() == QtCore.Qt.Key_Escape:
            self.rejected.emit()
            return
        if event.key() in (QtCore.Qt.Key_Return, QtCore.Qt.Key_Enter):
            self.accepted.emit()
            return
        super().keyPressEvent(event)


class SpaceMouseDialog(QtWidgets.QDialog):
    """Tune the 3Dconnexion puck: speeds, deadzone and axis directions."""

    AXIS_LABELS = (
        ("tx", "Slide left / right"),
        ("ty", "Push / pull"),
        ("tz", "Slide up / down"),
        ("rx", "Tilt forward / back"),
        ("ry", "Tilt left / right"),
        ("rz", "Twist"),
    )

    def __init__(self, mouse, parent=None) -> None:
        super().__init__(parent)
        self._save_soon = QtCore.QTimer(self)
        self._save_soon.setSingleShot(True)
        self._save_soon.setInterval(400)
        self._save_soon.timeout.connect(self._save)
        self.mouse = mouse
        # widgets are wired up as they are built, so hold off writing settings
        # back until every one of them exists
        self._ready = False
        self.setWindowTitle("SpaceMouse")
        self.setWindowIcon(icons.icon("spacemouse", 24))
        self.setMinimumWidth(360)

        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(12, 10, 12, 10)
        layout.setSpacing(9)

        self.status = QtWidgets.QLabel()
        self.status.setWordWrap(True)
        layout.addWidget(self.status)

        self.enabled = QtWidgets.QCheckBox("Use the SpaceMouse to navigate")
        self.enabled.setChecked(mouse.settings.enabled)
        self.enabled.toggled.connect(self._apply)
        layout.addWidget(self.enabled)

        form = QtWidgets.QGridLayout()
        form.setHorizontalSpacing(10)
        form.setVerticalSpacing(6)
        self.sliders = {}
        for row, (key, label, lo, hi) in enumerate((
                ("sensitivity", "Overall speed", 10, 900),
                ("pan_speed", "Pan", 10, 300),
                ("zoom_speed", "Zoom", 10, 300),
                ("rotate_speed", "Orbit", 10, 300),
                ("deadzone", "Dead zone", 0, 40))):
            form.addWidget(QtWidgets.QLabel(label), row, 0)
            slider = QtWidgets.QSlider(QtCore.Qt.Horizontal)
            slider.setRange(lo, hi)
            slider.setValue(int(getattr(mouse.settings, key) * 100))
            readout = QtWidgets.QLabel()
            slider.valueChanged.connect(
                lambda v, k=key, r=readout: self._slider_changed(k, v, r))
            self._slider_changed(key, slider.value(), readout)
            form.addWidget(slider, row, 1)
            form.addWidget(readout, row, 2)
            self.sliders[key] = slider
        layout.addLayout(form)

        self.dominant = QtWidgets.QCheckBox(
            "Dominant axis only (one motion at a time)")
        self.dominant.setChecked(mouse.settings.dominant_axis)
        self.dominant.toggled.connect(self._apply)
        layout.addWidget(self.dominant)

        box = QtWidgets.QGroupBox("Reverse an axis")
        grid = QtWidgets.QGridLayout(box)
        grid.setVerticalSpacing(3)
        self.inverts = {}
        for i, (axis, label) in enumerate(self.AXIS_LABELS):
            cb = QtWidgets.QCheckBox(label)
            cb.setChecked(mouse.settings.invert.get(axis, False))
            cb.toggled.connect(self._apply)
            grid.addWidget(cb, i % 3, i // 3)
            self.inverts[axis] = cb
        layout.addWidget(box)

        self.live = QtWidgets.QLabel("Move the puck to see live values.")
        self.live.setProperty("hint", True)
        self.live.setStyleSheet("font-family: %s;" % MONO_STACK)
        layout.addWidget(self.live)

        row = QtWidgets.QHBoxLayout()
        reset = QtWidgets.QPushButton("Reset")
        reset.clicked.connect(self._reset)
        row.addWidget(reset)
        row.addStretch(1)
        close = QtWidgets.QPushButton("Done")
        close.setProperty("primary", True)
        close.clicked.connect(self.accept)
        row.addWidget(close)
        layout.addLayout(row)

        mouse.moved.connect(self._show_motion)
        mouse.connected.connect(lambda _n: self.refresh_status())
        mouse.disconnected.connect(self.refresh_status)

        # "connected" and "actually sending" are different problems, and a
        # wireless receiver can sit in the first state forever, so the status
        # keeps reporting what has arrived rather than only what was opened
        self._tick = QtCore.QTimer(self)
        self._tick.setInterval(500)
        self._tick.timeout.connect(self.refresh_status)
        self._tick.start()
        self.refresh_status()

        self._ready = True

    def _slider_changed(self, key: str, value: int,
                        readout: QtWidgets.QLabel) -> None:
        readout.setText("%.2f" % (value / 100.0))
        readout.setMinimumWidth(34)
        self._apply()

    def _apply(self) -> None:
        if not self._ready:
            return
        s = self.mouse.settings
        s.enabled = self.enabled.isChecked()
        s.dominant_axis = self.dominant.isChecked()
        for key, slider in self.sliders.items():
            setattr(s, key, slider.value() / 100.0)
        for axis, cb in self.inverts.items():
            s.invert[axis] = cb.isChecked()
        # kept with the other preferences, so the next start has them; a
        # slider drag fires dozens of changes, so the file is written once
        # it has stopped moving
        self._save_soon.start()

    def done(self, result: int) -> None:
        # closed straight after a change: write it now rather than in a
        # moment, so quitting at once does not lose it
        if self._save_soon.isActive():
            self._save_soon.stop()
            self._save()
        super().done(result)

    def _save(self) -> None:
        from ..core import prefs as core_prefs

        settings = core_prefs.prefs()
        settings.spacemouse = self.mouse.settings.to_dict()
        try:
            settings.save()
        except OSError:
            pass

    def _reset(self) -> None:
        from .spacemouse import SpaceMouseSettings

        defaults = SpaceMouseSettings()
        for key, slider in self.sliders.items():
            slider.setValue(int(getattr(defaults, key) * 100))
        self.dominant.setChecked(defaults.dominant_axis)
        for axis, cb in self.inverts.items():
            cb.setChecked(False)

    def refresh_status(self) -> None:
        from . import spacemouse

        if not spacemouse.available():
            self.status.setText("The hidapi package is not installed, so the "
                                "SpaceMouse cannot be read.")
            self.status.setStyleSheet("color: %s;" % C.error)
        elif self.mouse.is_connected:
            self.status.setText("Connected: %s\n%s"
                                % (self.mouse.summary(), self.mouse.traffic()))
            self.status.setStyleSheet(
                "color: %s;" % (C.ok if self.mouse.frames else C.warn))
        else:
            self.status.setText("No SpaceMouse found. It will connect on its "
                                "own once plugged in.")
            self.status.setStyleSheet("color: %s;" % C.warn)

    def _show_motion(self, *values) -> None:
        self.live.setText("  ".join(
            "%s %+.2f" % (name, v)
            for name, v in zip(("Tx", "Ty", "Tz", "Rx", "Ry", "Rz"), values)))
