"""The windows of part families (core/families.py).

``FamilyDialog`` picks a size to place, and again to change one: a list
for each column the table is chosen by, which only offers what goes with
the ones above it, a box for each free value with its least and most, and
the part itself beside them.  ``FamilyEditor`` makes a family of the open
part: what varies, the table, and the library folder it is filed in.
"""
from __future__ import annotations

import csv
import math
import os
import re
import shutil
import tempfile
from typing import Any, Dict, List, Optional

import numpy as np
from PySide6 import QtCore, QtGui, QtWidgets

from ..core import families as tables
from ..core import standard_parts as sp
from . import cadform, i18n, icons
from .theme import C, qcolor
from .widgets import FormRows

ORDER = "Stock Number"          # the property an order number is kept in


def words(column: str) -> str:
    """A column's name as a label: rail_length is Rail length."""
    text = column.split(":", 1)[-1].replace("_", " ").strip()
    if column == tables.PROP + ORDER:
        return "Order number"
    return text[:1].upper() + text[1:]


def said(value: Any) -> str:
    return "%.10g" % value if isinstance(value, float) else str(value)


# --------------------------------------------------------------- pictures

def picture(shape, look, width: int, height: int, turn: float = -55.0,
            tilt: float = 28.0) -> QtGui.QImage:
    """A shaded picture of a shape on nothing, seen from ``turn`` round
    and ``tilt`` up, in degrees.  Drawn without the graphics card, by what
    draws the pictures an agent asks for."""
    from ..bridge import shade
    from ..core import kernel
    from ..core.raster import Buffer

    a, b = math.radians(turn), math.radians(tilt)
    towards = np.array((math.cos(b) * math.cos(a), math.cos(b) * math.sin(a),
                        math.sin(b)))
    right = np.array((-math.sin(a), math.cos(a), 0.0))
    cam = np.array((right, np.cross(towards, right), towards))
    box = kernel.bounding_box(shape)
    span = math.dist(box[:3], box[3:])
    got = shade.mesh(shape, max(span * 1.5e-3, 1e-3))
    out = QtGui.QImage(width, height, QtGui.QImage.Format_RGBA8888)
    out.fill(QtCore.Qt.transparent)
    if got is None or width < 8 or height < 8:
        return out
    points, normals, triangles = got
    flat = points.dot(cam.T)
    low, high = flat.min(axis=0), flat.max(axis=0)
    w, h = width * 2, height * 2
    scale = 0.9 * min(w / max(high[0] - low[0], 1e-6),
                      h / max(high[1] - low[1], 1e-6))
    middle = (low + high) / 2.0
    buf = Buffer(w, h)
    buf.draw(np.column_stack((
        (flat[:, 0] - middle[0]) * scale + w / 2.0,
        h / 2.0 - (flat[:, 1] - middle[1]) * scale, flat[:, 2])),
        normals.dot(cam.T), triangles, 0)
    seen = np.nonzero(buf.who >= 0)[0]
    image = np.zeros((w * h, 4))
    looks = np.array([[int(look.colour[i:i + 2], 16) / 255.0
                       for i in (1, 3, 5)]
                      + [look.roughness, float(look.metallic)]])
    image[seen, :3] = shade.light(buf.normal[seen], looks, buf.who[seen],
                                  cam[:, 2])
    image[seen, 3] = 1.0
    line = shade.outlines(buf, 1.0 / scale)
    image[line, :3] *= shade.EDGE
    # colours count by how much of the pixel they cover
    image[:, :3] *= image[:, 3:]
    image = image.reshape(height, 2, width, 2, 4).mean(axis=(1, 3))
    image[..., :3] /= np.maximum(image[..., 3:], 1e-6)
    data = (image * 255.0 + 0.5).clip(0, 255).astype(np.uint8)
    return QtGui.QImage(data.tobytes(), width, height, width * 4,
                        QtGui.QImage.Format_RGBA8888).copy()


def thumbnail(doc, size: int = 256) -> bytes:
    """A part's picture for its file, as PNG."""
    buffer = QtCore.QBuffer()
    buffer.open(QtCore.QIODevice.WriteOnly)
    picture(doc.shape, doc.material_appearance, size, size).save(
        buffer, "PNG")
    return bytes(buffer.data())


class FamilyPreview(QtWidgets.QWidget):
    """The part itself, turned by dragging."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setMinimumSize(300, 260)
        self.setSizePolicy(QtWidgets.QSizePolicy.Expanding,
                           QtWidgets.QSizePolicy.Expanding)
        self.setToolTip("Drag to turn it")
        self.shape, self.look = None, None
        self.turn, self.tilt = -55.0, 28.0
        self._drawn: Optional[QtGui.QImage] = None
        self._from: Optional[QtCore.QPointF] = None

    def show_part(self, shape, look) -> None:
        self.shape, self.look, self._drawn = shape, look, None
        self.update()

    def clear(self) -> None:
        self.show_part(None, None)

    def resizeEvent(self, event) -> None:
        self._drawn = None
        super().resizeEvent(event)

    def mousePressEvent(self, event) -> None:
        self._from = event.position()

    def mouseMoveEvent(self, event) -> None:
        if self._from is None or self.shape is None:
            return
        by = event.position() - self._from
        self._from = event.position()
        self.turn -= by.x() * 0.6
        self.tilt = max(-89.0, min(89.0, self.tilt + by.y() * 0.6))
        self._drawn = None
        self.update()

    def mouseReleaseEvent(self, _event) -> None:
        self._from = None

    def paintEvent(self, _event) -> None:
        p = QtGui.QPainter(self)
        p.fillRect(self.rect(), qcolor(C.bg_bottom))
        if self.shape is not None and self._drawn is None:
            try:
                self._drawn = picture(self.shape, self.look, self.width(),
                                      self.height(), self.turn, self.tilt)
            except Exception:                           # noqa: BLE001
                self.shape = None
        if self._drawn is not None and self.shape is not None:
            p.drawImage(0, 0, self._drawn)
        p.end()


_icons: Dict[Any, Optional[QtGui.QIcon]] = {}


def family_icon(fam: tables.PartFamily) -> Optional[QtGui.QIcon]:
    """The picture in the backbone's file, when it has one."""
    from ..core import fileformat

    try:
        key = (fam.backbone, os.path.getmtime(fam.backbone))
        if key not in _icons:
            data, made = fileformat.thumbnail_of(fam.backbone), None
            pixmap = QtGui.QPixmap()
            if data and pixmap.loadFromData(data):
                made = QtGui.QIcon(pixmap)
            _icons[key] = made
        return _icons[key]
    except Exception:                                   # noqa: BLE001
        return None


# ---------------------------------------------------------------- picking

class FamilyDialog(QtWidgets.QDialog):
    """A size of a part family: what a family opens in to be placed, and
    Change Size on a placed one.  ``chosen`` is what was picked."""

    def __init__(self, parent, family: sp.Family,
                 current: Optional[Dict[str, Any]] = None,
                 verb: str = "Place") -> None:
        super().__init__(parent)
        self.family, self.table = family, family.table
        self.chosen: Optional[Dict[str, Any]] = None
        fam = self.table
        self.setWindowTitle(fam.name)
        self.setWindowIcon(icons.icon("library", 24))
        self.resize(760, 460)
        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 10)
        layout.setSpacing(9)
        layout.addLayout(cadform.heading(
            i18n.tr(fam.name) if not fam.standard or fam.standard in fam.name
            else "%s, %s" % (i18n.tr(fam.name), fam.standard), "library",
            "Each list offers only what goes with the ones above it."))
        middle = QtWidgets.QHBoxLayout()
        middle.setSpacing(12)
        layout.addLayout(middle, 1)

        side = QtWidgets.QVBoxLayout()
        middle.addLayout(side)
        self.form = FormRows()
        self.form.setMinimumWidth(300)
        side.addWidget(self.form)
        self.columns = fam.choices()
        self.lists: Dict[str, QtWidgets.QComboBox] = {}
        for column in self.columns:
            box = QtWidgets.QComboBox()
            box.setAccessibleName(fam.label(column))
            box.currentIndexChanged.connect(
                lambda _i, c=column: self._chose(c))
            self.lists[column] = self.form.add(fam.label(column), box)
        self.frees: Dict[str, QtWidgets.QDoubleSpinBox] = {}
        self.limits: Dict[str, QtWidgets.QLabel] = {}
        for free in fam.free:
            box = QtWidgets.QDoubleSpinBox()
            box.setKeyboardTracking(False)
            box.setAccessibleName(fam.label(free.name))
            box.setDecimals(self._decimals(free.step))
            box.setSingleStep(free.step or 1.0)
            box.editingFinished.connect(
                lambda f=free: self._to_step(f))
            box.valueChanged.connect(lambda _v: self._later())
            self.frees[free.name] = self.form.add(fam.label(free.name), box)
            note = QtWidgets.QLabel("")
            note.setProperty("hint", True)
            self.limits[free.name] = self.form.add(" ", note)
        self.order = None
        if fam.order_column():
            self.order = QtWidgets.QLabel("")
            self.order.setTextInteractionFlags(
                QtCore.Qt.TextSelectableByMouse)
            self.order.setStyleSheet("font-weight: 600;")
            self.form.add("Order number", self.order)
        shown = fam.dimensions()
        self.sizes = QtWidgets.QTableWidget(len(shown), 2)
        self.sizes.setHorizontalHeaderLabels(
            [i18n.tr("Dimension"), i18n.tr("mm or deg")])
        self.sizes.verticalHeader().setVisible(False)
        self.sizes.horizontalHeader().setStretchLastSection(True)
        self.sizes.setEditTriggers(QtWidgets.QAbstractItemView.NoEditTriggers)
        self.sizes.setSelectionMode(QtWidgets.QAbstractItemView.NoSelection)
        self.sizes.setFocusPolicy(QtCore.Qt.NoFocus)
        self._shown = shown
        for r, column in enumerate(shown):
            self.sizes.setItem(r, 0, QtWidgets.QTableWidgetItem(
                i18n.tr(fam.label(column))))
            self.sizes.setItem(r, 1, QtWidgets.QTableWidgetItem(""))
        self.sizes.resizeColumnToContents(0)
        side.addWidget(self.sizes, 1)
        self.sizes.setVisible(bool(shown))
        if not shown:
            side.addStretch(1)
        if fam.source:
            # where the numbers are from, short; all of it on hovering
            short = re.split(r"[,:]?\s*https?:", fam.source)[0]
            note = QtWidgets.QLabel("Source: %s" % (
                short if len(short) <= 60
                else short[:60].rsplit(" ", 1)[0].rstrip(",:") + "..."))
            note.setStyleSheet("color: %s;" % C.text_dim)
            note.setWordWrap(True)
            note.setToolTip("%s\n%s" % (fam.source, fam.licence))
            side.addWidget(note)
        self.preview = FamilyPreview()
        middle.addWidget(self.preview, 1)

        self.note = QtWidgets.QLabel("")
        self.note.setProperty("error", True)
        self.note.setWordWrap(True)
        self.note.hide()
        layout.addWidget(self.note)
        self.summary = cadform.Summary()
        layout.addWidget(self.summary)
        line = QtWidgets.QHBoxLayout()
        line.addStretch(1)
        cancel = QtWidgets.QPushButton("Cancel")
        cancel.setAutoDefault(False)
        cancel.clicked.connect(self.reject)
        self.ok = QtWidgets.QPushButton(verb)
        self.ok.setProperty("primary", True)
        self.ok.setDefault(True)
        self.ok.clicked.connect(self._ok)
        for b in (cancel, self.ok):
            b.setMinimumWidth(75)
            line.addWidget(b)
        layout.addLayout(line)

        self._timer = QtCore.QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(120)
        self._timer.timeout.connect(self.show_part)
        self._start(current)

    @staticmethod
    def _decimals(step: float) -> int:
        text = ("%.6f" % step).rstrip("0") if step else "0.00"
        return len(text.partition(".")[2])

    # -- the lists ----------------------------------------------------------

    def _start(self, current: Optional[Dict[str, Any]]) -> None:
        fam = self.table
        row = fam.rows[0]
        if current:
            row = next((r for r in fam.rows
                        if r["size"] == current.get("size")), row)
        self._fill(0, {c: row.get(c) for c in self.columns})
        for name, value in ((current or {}).get("values") or {}).items():
            if name in self.frees:
                self.frees[name].setValue(float(value))
        self.show_part()

    def _fill(self, first: int, wanted: Dict[str, Any]) -> None:
        """The lists from one on, each with the values that go with those
        above it, on the one wanted where there is one."""
        held = {c: self.lists[c].currentData() for c in self.columns[:first]}
        for column in self.columns[first:]:
            values: List[Any] = []
            for row in self.table.matching(held):
                if row.get(column) not in values:
                    values.append(row.get(column))
            box = self.lists[column]
            box.blockSignals(True)
            box.clear()
            for value in values:
                box.addItem(said(value), value)
            want = wanted.get(column)
            if want not in values:
                numbers = [v for v in values if isinstance(v, float)]
                want = min(numbers, key=lambda v: abs(v - want)) \
                    if numbers and isinstance(want, float) else values[0]
            box.setCurrentIndex(values.index(want))
            box.setEnabled(len(values) > 1)
            box.blockSignals(False)
            held[column] = want
        self._size_changed()

    def _chose(self, column: str) -> None:
        self._fill(self.columns.index(column) + 1,
                   {c: self.lists[c].currentData() for c in self.columns})

    def row(self) -> Dict[str, Any]:
        return self.table.matching({c: self.lists[c].currentData()
                                    for c in self.columns})[0]

    def _size_changed(self) -> None:
        row = self.row()
        for free in self.table.free:
            least, most = free.limits(row)
            box = self.frees[free.name]
            box.blockSignals(True)
            box.setRange(least, most)
            box.blockSignals(False)
            self._to_step(free)
            self.limits[free.name].setText(
                "%g to %g%s" % (least, most, ", in steps of %g" % free.step
                                if free.step else ""))
        if self.order is not None:
            self.order.setText(self.table.order_number(row["size"]) or "none")
        for r, column in enumerate(self._shown):
            self.sizes.item(r, 1).setText(said(row[column]))
        self._later()

    def _to_step(self, free: tables.Free) -> None:
        """A value typed between two steps goes to the nearest."""
        if not free.step:
            return
        box = self.frees[free.name]
        least = box.minimum()
        at = least + round((box.value() - least) / free.step) * free.step
        while at > box.maximum() + 1e-9:
            at -= free.step
        if abs(at - box.value()) > 1e-9:
            box.setValue(at)

    # -- the part -----------------------------------------------------------

    def _later(self) -> None:
        if hasattr(self, "_timer"):
            self._timer.start()

    def spec(self) -> Dict[str, Any]:
        return sp.spec(self.family.id, self.row()["size"],
                       values={n: b.value() for n, b in self.frees.items()})

    def show_part(self) -> None:
        self._timer.stop()
        try:
            spec = self.spec()
            doc = sp.build_size(spec, keep=True)
            self.preview.show_part(doc.shape, doc.material_appearance)
            self.note.hide()
            self.ok.setEnabled(True)
            self.summary.say(sp.description(spec))
        except Exception as exc:                        # noqa: BLE001
            self.preview.clear()
            self.summary.say()
            self.note.setText("It could not be made: %s" % exc)
            self.note.show()
            self.ok.setEnabled(False)

    def _ok(self) -> None:
        for free in self.table.free:
            self.frees[free.name].interpretText()
            self._to_step(free)
        try:
            self.chosen = self.spec()
        except (KeyError, ValueError) as exc:
            self.note.setText(str(exc))
            self.note.show()
            return
        self.accept()


def sizer(parent, family: sp.Family, current: Optional[Dict[str, Any]] = None,
          verb: str = "Place") -> QtWidgets.QDialog:
    """The window a family's size is picked in, whichever kind it is."""
    from .library_dialog import StandardPartDialog

    if family.table is not None:
        return FamilyDialog(parent, family, current, verb)
    current = current or {}
    return StandardPartDialog(parent, family, current.get("size", ""),
                              current.get("length", 0.0), verb)


# ------------------------------------------------------ the user's own

SAME, TABLE, TYPED = "same", "table", "typed"
HOW = ((SAME, "Does not vary"), (TABLE, "In the table"),
       (TYPED, "Typed when placing"))


def a_copy(doc, path: str) -> str:
    """The part as it stands, saved elsewhere to be tried, its own file
    and whether it is saved left as they are."""
    from ..core.document import Document

    out = Document()
    out.load_dict(doc.to_dict())
    out.images, out.stored = dict(doc.images), dict(doc.stored)
    out.path = doc.path
    out.save(path, mirror=False)
    return path


class FamilyEditor(QtWidgets.QDialog):
    """A part family of the open part.  On the left what may vary, on the
    right a row for each size; filed in a library folder it is there in
    Place from Library.  ``filed`` is the family once it is."""

    def __init__(self, host, document) -> None:
        super().__init__(host)
        from ..core import modelparams, prefs

        self.host, self.document = host, document
        self.filed: Optional[tables.PartFamily] = None
        self._filling = False
        self._id = ""
        self.setWindowTitle("Part Family")
        self.setWindowIcon(icons.icon("library", 24))
        self.resize(1020, 620)
        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 10)
        layout.setSpacing(9)
        layout.addLayout(cadform.heading(
            "Part Family", "library",
            "One part and a table of the sizes it comes in. Choose what "
            "varies, fill in a row for each size, and file it in your "
            "library."))
        split = QtWidgets.QSplitter(QtCore.Qt.Horizontal)
        layout.addWidget(split, 1)

        # what it is called, and what varies
        left = QtWidgets.QWidget()
        side = QtWidgets.QVBoxLayout(left)
        side.setContentsMargins(0, 0, 6, 0)
        self.form = FormRows()
        side.addWidget(self.form)
        stem = os.path.splitext(os.path.basename(document.path or ""))[0]

        def line(label: str, text: str = "", hint: str = ""):
            box = QtWidgets.QLineEdit(text)
            box.setPlaceholderText(hint)
            box.setAccessibleName(label)
            box.textChanged.connect(lambda _t: self.look())
            return self.form.add(label, box)

        self.name = line("Name", stem)
        self.standard = line("Standard", "", "none")
        self.category = line("Category", "My Parts",
                             "folders parted by /")
        self.keywords = line("Search words", "", "more words to find it by")
        self.folder = QtWidgets.QComboBox()
        self.folder.setAccessibleName("Library folder")
        for path in prefs.prefs().library_folders:
            self.folder.addItem(os.path.basename(os.path.normpath(path))
                                or path, path)
            self.folder.setItemData(self.folder.count() - 1, path,
                                    QtCore.Qt.ToolTipRole)
        browse = QtWidgets.QToolButton()
        browse.setText("...")
        browse.setToolTip("Another folder for your library")
        browse.clicked.connect(self._browse)
        where = QtWidgets.QWidget()
        across = QtWidgets.QHBoxLayout(where)
        across.setContentsMargins(0, 0, 0, 0)
        across.addWidget(self.folder, 1)
        across.addWidget(browse)
        self.form.add("Library", where)

        self.varies = QtWidgets.QTreeWidget()
        self.varies.setHeaderLabels(["What varies", "Now", "How"])
        self.varies.setRootIsDecorated(False)
        self.varies.setIndentation(12)
        side.addWidget(self.varies, 1)
        self.how: Dict[str, QtWidgets.QComboBox] = {}
        self.ticks: Dict[str, QtWidgets.QTreeWidgetItem] = {}
        self.now: Dict[str, float] = {}

        def heading(text: str) -> QtWidgets.QTreeWidgetItem:
            item = QtWidgets.QTreeWidgetItem([text])
            item.setFlags(QtCore.Qt.ItemIsEnabled)
            font = item.font(0)
            font.setBold(True)
            item.setFont(0, font)
            self.varies.addTopLevelItem(item)
            item.setExpanded(True)
            return item

        document.params.evaluate_all()
        scope = document.parameter_scope()
        dims = {m.name: m for m in modelparams.collect(document)}
        group = heading("Parameters")
        for name in tables.parameter_names(document):
            self.now[name] = float(scope.get(name, 0.0))
            m = dims.get(name)
            item = QtWidgets.QTreeWidgetItem(
                [name, "%.6g" % self.now[name]])
            if m is not None:
                item.setToolTip(0, "%s, %s" % (m.owner, m.label))
            group.addChild(item)
            box = QtWidgets.QComboBox()
            for key, text in HOW:
                box.addItem(text, key)
            box.setAccessibleName("%s: how it varies" % name)
            box.currentIndexChanged.connect(
                lambda _i, n=name: self._how_changed(n))
            self.varies.setItemWidget(item, 2, box)
            self.how[name] = box
        group = heading("Features there in some sizes only")
        for f in document.features:
            column = tables.ON + f.name
            if column in self.ticks:
                continue
            self._tick(group, f.name, column, "" if f.suppressed else "on")
        group = heading("Properties")
        for name in (ORDER, "Description", "Part Number", "Vendor"):
            self._tick(group, words(tables.PROP + name), tables.PROP + name,
                       str(document.properties.get(name, "")))
        self.varies.itemChanged.connect(self._ticked)
        for column in range(2):
            self.varies.resizeColumnToContents(column)

        # the table
        right = QtWidgets.QWidget()
        side = QtWidgets.QVBoxLayout(right)
        side.setContentsMargins(6, 0, 0, 0)
        bar = QtWidgets.QHBoxLayout()

        def button(text: str, tip: str, slot):
            b = QtWidgets.QPushButton(text)
            b.setAutoDefault(False)
            b.setToolTip(tip)
            b.clicked.connect(lambda _=False: slot())
            bar.addWidget(b)
            return b

        button("Add Size", "Another row, a copy of the one picked",
               self.add_size)
        button("Remove Size", "Take the rows picked out of the table",
               self.remove_size)
        button("Add Column...", "A column only to choose by, such as "
               "Mounting: foot, flange", self._ask_column)
        bar.addStretch(1)
        button("Read CSV...", "Take the table from a CSV file, which a "
               "spreadsheet can write", self._ask_read)
        button("Write CSV...", "Save the table to work on in a spreadsheet",
               self._ask_write)
        side.addLayout(bar)
        self.grid = QtWidgets.QTableWidget(0, 1)
        self.grid.setAccessibleName("Sizes")
        self.grid.verticalHeader().setDefaultSectionSize(26)
        self.grid.itemChanged.connect(lambda _i: self.look())
        paste = QtGui.QShortcut(QtGui.QKeySequence.Paste, self.grid)
        paste.setContext(QtCore.Qt.WidgetShortcut)
        paste.activated.connect(lambda: self.paste(
            QtWidgets.QApplication.clipboard().text()))
        side.addWidget(self.grid, 1)
        chooser = QtWidgets.QHBoxLayout()
        chooser.addWidget(QtWidgets.QLabel("Pick by"))
        from .standards_filter import _StayOpen
        self.pick = QtWidgets.QToolButton()
        self.pick.setPopupMode(QtWidgets.QToolButton.InstantPopup)
        self.pick.setToolButtonStyle(QtCore.Qt.ToolButtonTextOnly)
        self.pick.setToolTip("The columns that are lists when the part is "
                             "placed, in the order they are ticked")
        self.pick_menu = _StayOpen(self.pick)
        self.pick.setMenu(self.pick_menu)
        chooser.addWidget(self.pick)
        chooser.addStretch(1)
        side.addLayout(chooser)
        self.free_box, inside = cadform.group("Typed when placing")
        self.free = QtWidgets.QTableWidget(0, 4)
        self.free.setHorizontalHeaderLabels(["Value", "Least", "Most",
                                             "Step"])
        self.free.verticalHeader().setVisible(False)
        self.free.horizontalHeader().setStretchLastSection(True)
        self.free.setToolTip("Least and most are numbers, or the names of "
                             "columns that hold them for each size")
        self.free.setMaximumHeight(110)
        self.free.itemChanged.connect(lambda _i: self.look())
        inside.addWidget(self.free)
        side.addWidget(self.free_box)
        split.addWidget(left)
        split.addWidget(right)
        split.setStretchFactor(1, 1)
        split.setSizes([400, 620])

        self.note = QtWidgets.QLabel("")
        self.note.setProperty("error", True)
        self.note.setWordWrap(True)
        self.note.hide()
        layout.addWidget(self.note)
        self.summary = cadform.Summary()
        layout.addWidget(self.summary)
        foot = QtWidgets.QHBoxLayout()
        self.try_btn = QtWidgets.QPushButton("Try Every Size")
        self.try_btn.setToolTip("Build each size once, and say which do not")
        self.try_btn.clicked.connect(lambda: self.check())
        foot.addWidget(self.try_btn)
        foot.addStretch(1)
        cancel = QtWidgets.QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        self.ok = QtWidgets.QPushButton("Add to Library")
        self.ok.setProperty("primary", True)
        self.ok.clicked.connect(lambda: self.file())
        for b in (self.try_btn, cancel, self.ok):
            b.setAutoDefault(False)
            b.setMinimumWidth(75)
        foot.addWidget(cancel)
        foot.addWidget(self.ok)
        layout.addLayout(foot)

        self.columns: List[str] = []
        self.choose: List[str] = ["size"]
        held = tables.beside(document.path)
        if held is not None:
            self.show_family(held)
        else:
            self.show_family(tables.PartFamily(
                "", stem, category="My Parts", choose=["size"],
                rows=[{"size": stem or "1"}]))

    def _tick(self, group, text: str, column: str, now: str) -> None:
        item = QtWidgets.QTreeWidgetItem([text, now])
        item.setFlags(QtCore.Qt.ItemIsEnabled | QtCore.Qt.ItemIsUserCheckable)
        item.setCheckState(0, QtCore.Qt.Unchecked)
        item.setData(0, QtCore.Qt.UserRole, column)
        group.addChild(item)
        self.ticks[column] = item

    # -- the table ----------------------------------------------------------

    def show_family(self, fam: tables.PartFamily) -> None:
        """A family's table in the window, the ticks to go with it."""
        self._filling = True
        self._id = fam.id or self._id
        for box, text in ((self.name, fam.name),
                          (self.standard, fam.standard),
                          (self.category, fam.category),
                          (self.keywords, fam.keywords)):
            box.setText(text)
        self._source, self._licence = fam.source, fam.licence
        self._labels = dict(fam.labels)
        self.columns = list(fam.columns)
        self.choose = list(fam.choose) or ["size"]
        typed = {f.name for f in fam.free}
        for name, box in self.how.items():
            box.setCurrentIndex(box.findData(
                TYPED if name in typed else
                TABLE if name in self.columns else SAME))
        for column, item in self.ticks.items():
            item.setCheckState(0, QtCore.Qt.Checked if column in self.columns
                               else QtCore.Qt.Unchecked)
        self.free.setRowCount(0)
        for free in fam.free:
            self._free_row(free.name, said(free.least), said(free.most),
                           said(float(free.step)) if free.step else "")
        self._fill_grid(fam.rows)
        self._filling = False
        self.look()

    def _fill_grid(self, rows: List[Dict[str, Any]]) -> None:
        self._filling, before = True, self._filling
        self.grid.clear()
        self.grid.setColumnCount(1 + len(self.columns))
        self.grid.setRowCount(len(rows))
        for c, column in enumerate(["size"] + self.columns):
            head = QtWidgets.QTableWidgetItem(
                "Size" if column == "size" else
                words(column) if column.startswith((tables.ON, tables.PROP))
                else column)
            head.setToolTip(column)
            self.grid.setHorizontalHeaderItem(c, head)
            for r, row in enumerate(rows):
                self._put(r, c, row.get(column, ""))
        self.grid.resizeColumnsToContents()
        self._fill_pick()
        self._filling = before

    def _put(self, r: int, c: int, value: Any) -> None:
        item = QtWidgets.QTableWidgetItem()
        if c and self.columns[c - 1].startswith(tables.ON):
            item.setFlags(QtCore.Qt.ItemIsEnabled
                          | QtCore.Qt.ItemIsSelectable
                          | QtCore.Qt.ItemIsUserCheckable)
            item.setCheckState(QtCore.Qt.Checked if tables._on(value)
                               else QtCore.Qt.Unchecked)
        else:
            item.setText(said(value))
        self.grid.setItem(r, c, item)

    def rows(self) -> List[Dict[str, Any]]:
        out = []
        for r in range(self.grid.rowCount()):
            row = {}
            for c, column in enumerate(["size"] + self.columns):
                item = self.grid.item(r, c)
                if column.startswith(tables.ON):
                    row[column] = float(
                        item is not None
                        and item.checkState() == QtCore.Qt.Checked)
                else:
                    row[column] = tables._cell(
                        column, item.text() if item is not None else "")
            out.append(row)
        return out

    def family(self) -> tables.PartFamily:
        """What the window says, as a family."""
        frees = []
        for r in range(self.free.rowCount()):
            text = [self.free.item(r, c).text().strip()
                    if self.free.item(r, c) else "" for c in range(4)]
            step = tables._value(text[3] or "0")
            frees.append(tables.Free(
                text[0], tables._value(text[1]), tables._value(text[2]),
                step if isinstance(step, float) else 0.0))
        return tables.PartFamily(
            self._id, self.name.text().strip(), self.standard.text().strip(),
            self.category.text().strip(), self._source, self._licence,
            [c for c in self.choose if c == "size" or c in self.columns]
            or ["size"], frees, list(self.columns), self.rows(),
            keywords=self.keywords.text().strip(),
            labels=dict(self._labels))

    def add_size(self) -> None:
        rows = self.rows()
        at = self.grid.currentRow()
        row = dict(rows[at] if 0 <= at < len(rows) else
                   rows[-1] if rows else {c: self._now(c)
                                          for c in self.columns})
        taken = {r["size"] for r in rows}
        n = len(rows) + 1
        while str(n) in taken:
            n += 1
        row["size"] = str(n)
        if tables.PROP + ORDER in row:
            row[tables.PROP + ORDER] = ""      # no two are alike
        self._fill_grid(rows + [row])
        self.grid.setCurrentCell(len(rows), 0)
        self.look()

    def remove_size(self) -> None:
        gone = {i.row() for i in self.grid.selectedIndexes()} \
            or {self.grid.currentRow()}
        self._fill_grid([r for n, r in enumerate(self.rows())
                         if n not in gone])
        self.look()

    def add_column(self, name: str) -> None:
        name = name.strip()
        if not name or name == "size" or name in self.columns:
            return
        rows = self.rows()
        self.columns.append(name)
        for row in rows:
            row[name] = self._now(name)
        if not name.startswith((tables.ON, tables.PROP)) \
                and name not in self.how:
            self.choose.append(name)    # that is all it is for
        self._fill_grid(rows)
        self.look()

    def drop_column(self, name: str) -> None:
        if name in self.columns:
            rows = self.rows()
            self.columns.remove(name)
            self.choose = [c for c in self.choose if c != name] or ["size"]
            self._fill_grid(rows)
            self.look()

    def _now(self, column: str) -> Any:
        """What the part has now, to start a new column from."""
        if column.startswith(tables.ON):
            f = next((f for f in self.document.features
                      if f.name == column[len(tables.ON):]), None)
            return float(f is not None and not f.suppressed)
        if column == tables.PROP + ORDER:
            return ""
        if column.startswith(tables.PROP):
            return str(self.document.properties.get(
                column[len(tables.PROP):], ""))
        return self.now.get(column, "")

    def paste(self, text: str) -> None:
        """Cells copied from a spreadsheet, from the one picked on, rows
        added where they run past the end."""
        lines = [t.split("\t") for t in text.replace("\r", "").rstrip(
            "\n").split("\n")] if text.strip() else []
        if not lines:
            return
        top, start = max(self.grid.currentRow(), 0), max(
            self.grid.currentColumn(), 0)
        self._filling = True
        for r, cells in enumerate(lines, top):
            if r >= self.grid.rowCount():
                self.grid.insertRow(r)
                for c in range(self.grid.columnCount()):
                    self._put(r, c, "")
            for c, cell in enumerate(cells, start):
                if c < self.grid.columnCount():
                    self._put(r, c, cell.strip())
        self._filling = False
        self.look()

    # -- what varies --------------------------------------------------------

    def _how_changed(self, name: str) -> None:
        if self._filling:
            return
        how = self.how[name].currentData()
        for r in reversed(range(self.free.rowCount())):
            if how != TYPED and self.free.item(r, 0).text() == name:
                self.free.removeRow(r)
        if how == TABLE:
            self.add_column(name)
        else:
            self.drop_column(name)
        if how == TYPED:
            now = self.now.get(name, 0.0)
            self._free_row(name, "%.6g" % now, "%.6g" % (now * 10), "1")
        self.look()

    def _free_row(self, name: str, *values: str) -> None:
        self._filling, before = True, self._filling
        r = self.free.rowCount()
        self.free.insertRow(r)
        item = QtWidgets.QTableWidgetItem(name)
        item.setFlags(QtCore.Qt.ItemIsEnabled)
        self.free.setItem(r, 0, item)
        for c, value in enumerate(values, 1):
            self.free.setItem(r, c, QtWidgets.QTableWidgetItem(value))
        self._filling = before

    def _ticked(self, item, _column: int) -> None:
        column = item.data(0, QtCore.Qt.UserRole)
        if self._filling or not column:
            return
        if item.checkState(0) == QtCore.Qt.Checked:
            self.add_column(column)
        else:
            self.drop_column(column)

    def _fill_pick(self) -> None:
        self.pick_menu.clear()
        for column in ["size"] + self.columns:
            action = self.pick_menu.addAction(words(column))
            action.setCheckable(True)
            action.setChecked(column in self.choose)
            action.toggled.connect(
                lambda on, c=column: self._pick_changed(c, on))

    def _pick_changed(self, column: str, on: bool) -> None:
        self.choose = [c for c in self.choose if c != column] \
            + ([column] if on else [])
        self.look()

    # -- what is wrong with it ----------------------------------------------

    def look(self) -> None:
        """Say what is wrong as it stands, without building anything."""
        if self._filling or not hasattr(self, "free_box"):
            return
        fam = self.family()
        self.free_box.setVisible(bool(fam.free))
        self.pick.setText(", ".join(words(c) for c in fam.choose) + "  ")
        wrong = self.wrong(fam)
        self.say(wrong)
        self.ok.setEnabled(not wrong)
        self.try_btn.setEnabled(not wrong)

    def wrong(self, fam: tables.PartFamily) -> List[str]:
        out = []
        if not fam.name:
            out.append("The family needs a name.")
        if not fam.rows:
            out.append("It has no sizes.")
        for r in range(self.free.rowCount()):
            step = self.free.item(r, 3)
            text = step.text().strip() if step else ""
            if text and not isinstance(tables._value(text), float):
                out.append("The step of %s has to be a number."
                           % self.free.item(r, 0).text())
        return out + tables.problems(
            fam, tables.parameter_names(self.document),
            [f.name for f in self.document.features])

    def say(self, wrong: List[str], good: str = "") -> None:
        text = "\n".join(wrong[:4])
        if len(wrong) > 4:
            text += "\nand %d more" % (len(wrong) - 4)
        self.note.setText(text)
        self.note.setToolTip("\n".join(wrong))
        self.note.setVisible(bool(wrong))
        if wrong:
            self.summary.say()
        else:
            n = self.grid.rowCount()
            self.summary.say(cadform.counted(n, "size"), good)

    def check(self) -> bool:
        """Every size built once, on a copy of the part as it stands."""
        fam = self.family()
        wrong = self.wrong(fam)
        if not wrong:
            progress = QtWidgets.QProgressDialog(
                "Building every size...", "Stop", 0, len(fam.rows), self)
            progress.setWindowModality(QtCore.Qt.WindowModal)
            progress.setMinimumDuration(600)
            stopped = []

            def step(n: int) -> bool:
                progress.setValue(n)
                QtWidgets.QApplication.processEvents()
                if progress.wasCanceled():
                    stopped.append(n)
                return bool(stopped)

            work = tempfile.mkdtemp(prefix="ic_family_")
            try:
                fam.path = os.path.join(work, "part.csv")
                a_copy(self.document, fam.backbone)
                wrong = tables.check(fam, step=step)
            except Exception as exc:                    # noqa: BLE001
                wrong = ["It could not be tried: %s" % exc]
            finally:
                progress.reset()
                shutil.rmtree(work, ignore_errors=True)
            if stopped and not wrong:
                self.say([], "stopped after %d" % stopped[0])
                return False
        self.say(wrong, "every one builds")
        return not wrong

    # -- files --------------------------------------------------------------

    def read_csv(self, path: str) -> bool:
        """The table out of a file.  Notes on its top, the name and what
        to choose by, count where it has them."""
        try:
            fam = tables.read(path)
        except (OSError, ValueError, UnicodeDecodeError, csv.Error) as exc:
            self.say(["It could not be read: %s" % exc])
            return False
        now = self.family()
        if fam.name == os.path.splitext(os.path.basename(path))[0]:
            fam.name = now.name or fam.name
        fam.id = self._id               # another table, the same family
        for key in ("standard", "category", "keywords", "source", "licence",
                    "labels"):
            if not getattr(fam, key):
                setattr(fam, key, getattr(now, key))
        self.show_family(fam)
        return True

    def write_csv(self, path: str) -> None:
        tables.write(self.family(), path)

    def _ask_read(self) -> None:
        path, _ = QtWidgets.QFileDialog.getOpenFileName(
            self, "Read CSV", os.path.dirname(self.document.path or ""),
            "Tables (*.csv);;All files (*)")
        if path:
            self.read_csv(path)

    def _ask_write(self) -> None:
        path, _ = QtWidgets.QFileDialog.getSaveFileName(
            self, "Write CSV", (self.name.text().strip() or "sizes")
            + ".csv", "Tables (*.csv)")
        if path:
            try:
                self.write_csv(path)
            except OSError as exc:
                self.say(["It could not be written: %s" % exc])

    def _ask_column(self) -> None:
        name, ok = QtWidgets.QInputDialog.getText(
            self, "Add Column", "Name of the column:")
        if ok:
            self.add_column(name)

    def _browse(self) -> None:
        path = QtWidgets.QFileDialog.getExistingDirectory(
            self, "A folder for your library")
        if path:
            self.use_folder(path)

    def use_folder(self, path: str) -> None:
        path = os.path.normpath(path)
        at = next((i for i in range(self.folder.count()) if os.path.normcase(
            os.path.normpath(self.folder.itemData(i)))
            == os.path.normcase(path)), -1)
        if at < 0:
            self.folder.addItem(os.path.basename(path) or path, path)
            at = self.folder.count() - 1
        self.folder.setCurrentIndex(at)

    def file(self) -> bool:
        """Built, saved, and put in the library folder."""
        from ..core import prefs

        folder = self.folder.currentData() or ""
        if not folder:
            self._browse()
            folder = self.folder.currentData() or ""
            if not folder:
                return False
        if not self.check():
            return False
        if self.document.modified and not self.host.save_document():
            return False
        settings = prefs.prefs()
        if not any(os.path.normcase(os.path.normpath(p))
                   == os.path.normcase(os.path.normpath(folder))
                   for p in settings.library_folders):
            settings.library_folders.append(folder)
            settings.save()
        try:
            self.filed = tables.file(self.family(), self.document.path,
                                     folder)
        except (OSError, ValueError) as exc:
            self.say([str(exc)])
            return False
        self.accept()
        return True
