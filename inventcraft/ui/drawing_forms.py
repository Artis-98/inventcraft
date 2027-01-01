"""The drawing's windows in Inventor's shape: Edit Dimension, Edit Sheet, the
symbols, the small window beside a view being placed, Break, Parts List and
Revision Table, and the tool that carries a new table to where it goes.

Each fills in from what it edits and writes it back in ``apply()`` or hands
it over in ``values()``, so a test or a script can use it without clicking.
"""
from __future__ import annotations

import json
import os
import re
from types import SimpleNamespace
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from PySide6 import QtCore, QtGui, QtWidgets

from ..core import bom, drawing as dwg, drawunits, hlr, titleblocks, viewsetup
from ..core.drawing import (AUXILIARY, BASE, DETAIL, SECTION, WITH_HIDDEN)
from . import icons
from .cadform import group, heading, row
from .theme import C
from .widgets import FormRows

STYLES = ((WITH_HIDDEN, "view_hidden", "Hidden Line"),
          (dwg.VISIBLE_ONLY, "view_visible", "Hidden Line Removed"),
          (dwg.SHADED, "shaded", "Shaded: visible lines over flat greys"))


# ------------------------------------------------------------ the pieces

class DrawForm(QtWidgets.QDialog):
    """A window of the drawing's: its heading, its rows, and on the right
    under them Cancel and the button that does it."""

    def __init__(self, parent, title: str, help_text: str = "",
                 icon: str = "") -> None:
        super().__init__(parent)
        self.setWindowTitle(title)
        if icon:
            self.setWindowIcon(icons.icon(icon, 24))
        self.root = QtWidgets.QVBoxLayout(self)
        self.root.setContentsMargins(12, 12, 12, 10)
        self.root.setSpacing(9)
        self.root.addLayout(heading(title, icon, help_text))

    def finish(self, *extra: QtWidgets.QWidget, does: str = "") -> None:
        """The bottom row, with any buttons of the window's own first;
        ``does``, what OK is called here."""
        self.buttons = bottom_row(self, self.root, "", *extra)
        self.ok = self.buttons.button(QtWidgets.QDialogButtonBox.Ok)
        if does:
            self.ok.setText(does)


def bottom_row(dialog, root, help_text: str = "",
               *extra) -> QtWidgets.QDialogButtonBox:
    """The question mark, a window's own buttons, then OK and Cancel."""
    foot = QtWidgets.QHBoxLayout()
    foot.setSpacing(8)
    mark = QtWidgets.QLabel("?")
    mark.setObjectName("PanelHelp")
    mark.setAlignment(QtCore.Qt.AlignCenter)
    mark.setFixedSize(18, 18)
    mark.setToolTip(help_text)
    if not help_text:
        mark.hide()
    foot.addWidget(mark)
    for widget in extra:
        foot.addWidget(widget)
    buttons = QtWidgets.QDialogButtonBox(
        QtWidgets.QDialogButtonBox.Ok | QtWidgets.QDialogButtonBox.Cancel)
    buttons.button(QtWidgets.QDialogButtonBox.Ok).setProperty(
        "primary", True)
    buttons.accepted.connect(dialog.accept)
    buttons.rejected.connect(dialog.reject)
    foot.addWidget(buttons, 1)
    root.addLayout(foot)
    return buttons


def picture_button(icon: str, tip: str, size: int = 22,
                   checkable: bool = True) -> QtWidgets.QToolButton:
    b = QtWidgets.QToolButton()
    b.setObjectName("FormButton")
    b.setCheckable(checkable)
    if icon:
        b.setIcon(icons.icon(icon, size))
        b.setIconSize(QtCore.QSize(size, size))
    b.setToolTip(tip)
    b.setAccessibleName(tip.split(":")[0])
    return b


class StyleButtons(QtWidgets.QWidget):
    """Hidden Line, Hidden Line Removed and Shaded, one of them down."""

    changed = QtCore.Signal()

    def __init__(self, key: str = WITH_HIDDEN) -> None:
        super().__init__()
        line = QtWidgets.QHBoxLayout(self)
        line.setContentsMargins(0, 0, 0, 0)
        self._group = QtWidgets.QButtonGroup(self)
        self._by_key = {}
        for name, icon, tip in STYLES:
            b = picture_button(icon, tip)
            self._by_key[name] = b
            self._group.addButton(b)
            line.addWidget(b)
        line.addStretch(1)
        self.set_value(key)
        # untouched, a view goes on taking its style from its base view
        self.touched = False
        self._group.buttonClicked.connect(self._clicked)

    def _clicked(self, _b) -> None:
        self.touched = True
        self.changed.emit()

    def set_value(self, key: str) -> None:
        if key in self._by_key:
            self._by_key[key].setChecked(True)

    def value(self) -> str:
        return next((k for k, b in self._by_key.items() if b.isChecked()),
                    WITH_HIDDEN)

    def click(self, key: str) -> None:
        self._by_key[key].click()


def scale_box(value: float) -> QtWidgets.QComboBox:
    box = QtWidgets.QComboBox()
    box.setEditable(True)
    for v in dwg.SCALES:
        box.addItem(dwg.scale_text(v), v)
    box.setEditText(dwg.scale_text(value))
    return box


def labelled(text: str, widget: QtWidgets.QWidget) -> QtWidgets.QVBoxLayout:
    """A box with its name over it, as Inventor stacks them."""
    out = QtWidgets.QVBoxLayout()
    out.setSpacing(3)
    out.addWidget(QtWidgets.QLabel(text))
    out.addWidget(widget)
    return out


# --------------------------------------------------------- Edit Dimension

class PrecisionBox(QtWidgets.QComboBox):
    """Decimals as Inventor writes them, 2.12 for two; the drawing's own
    when none is picked (-1)."""

    valueChanged = QtCore.Signal(int)
    NAMES = ("By Style", "0", "1.1", "2.12", "3.123", "4.1234", "5.12345",
             "6.123456")

    def __init__(self, value: int = -1) -> None:
        super().__init__()
        self.addItems(self.NAMES)
        self.setValue(value)
        self.currentIndexChanged.connect(
            lambda i: self.valueChanged.emit(i - 1))

    def value(self) -> int:
        return self.currentIndex() - 1

    def setValue(self, value: int) -> None:
        self.setCurrentIndex(max(0, min(self.count() - 1, int(value) + 1)))


def second_box(value: str, own: bool = False) -> QtWidgets.QComboBox:
    """The second unit lengths are given in, in brackets after them: the
    drawing's, or with ``own`` one dimension's."""
    box = QtWidgets.QComboBox()
    box.setToolTip("Every length again in brackets: 25.4 [1.000 in]")
    if own:
        box.addItem("By Style", "")
    box.addItem("None", "none" if own else "")
    for unit, name in (("mm", "Millimetres"), ("in", "Inches"),
                       ("ft", "Feet"),
                       ("cm", "Centimetres"), ("m", "Metres")):
        box.addItem(name, unit)
    box.setCurrentIndex(max(0, box.findData(value)))
    return box


HOLE_FITS = ("H6", "H7", "H8", "H9", "H11", "G7", "F8", "E9", "D10", "JS7",
             "K7", "M7", "N7", "P7", "R7", "S7")
SHAFT_FITS = tuple(f.lower() for f in (
    "H5", "H6", "H7", "H8", "H9", "H11", "G6", "F7", "E8", "D9", "JS6",
    "K6", "M6", "N6", "P6", "R6", "S6"))
MARK = "<<>>"
SYMBOLS = ("\u2300", "\u00b0", "\u00b1", "\u00d7", "\u2334", "\u2335",
           "\u21a7", "\u25a1")


class DimensionDialog(DrawForm):
    """Edit Dimension: how it will read on top, then its value, its
    tolerance and its looks, each on a page."""

    TOLERANCES = (("", "Default"), ("basic", "Basic"),
                  ("reference", "Reference"), ("symmetric", "Symmetric"),
                  ("deviation", "Deviation"), ("limits", "Limits"),
                  ("fit", "Limits/Fits"))

    def __init__(self, parent, doc, sheet, note) -> None:
        super().__init__(parent, "Edit Dimension",
                         "Text: <<>> is the measured value. Write before or "
                         "after it, or tick Override Displayed Value to "
                         "show something else.", "dimension")
        self.doc, self.sheet, self.note = doc, sheet, note
        # tolerances are typed in what the sheet is written in
        self.per = (drawunits.PER_INCH
                    if doc.size_unit == drawunits.INCH else 1.0)
        view = sheet.view(note.view)
        self.scale = doc.view_scale(sheet, view) if view else 1.0
        self.setMinimumWidth(430)
        self.preview = QtWidgets.QLabel()
        self.preview.setObjectName("Preview")
        self.preview.setAlignment(QtCore.Qt.AlignCenter)
        self.preview.setMinimumHeight(58)
        self.root.addWidget(self.preview)
        tabs = self.tabs = QtWidgets.QTabWidget()
        self.root.addWidget(tabs)

        page = QtWidgets.QWidget()
        lay = QtWidgets.QVBoxLayout(page)
        self.words = QtWidgets.QLineEdit(note.prefix + MARK + note.suffix)
        self.words.setToolTip("<<>> is the measured value")
        f = self.words.font()
        f.setPointSizeF(f.pointSizeF() * 1.25)
        self.words.setFont(f)
        self.words.setMinimumHeight(34)
        lay.addWidget(self.words)
        signs = QtWidgets.QHBoxLayout()
        signs.setSpacing(4)
        for sign in SYMBOLS:
            b = QtWidgets.QToolButton()
            b.setObjectName("FormButton")
            b.setText(sign)
            b.setFixedSize(28, 26)
            b.setToolTip("Put %s where the cursor is" % sign)
            b.setFocusPolicy(QtCore.Qt.NoFocus)
            b.clicked.connect(lambda _=False, s=sign: self.words.insert(s))
            signs.addWidget(b)
        signs.addStretch(1)
        lay.addLayout(signs)
        self.height = QtWidgets.QDoubleSpinBox()
        self.height.setRange(0.0, 50.0)
        self.height.setDecimals(2)
        self.height.setSuffix(" mm")
        self.height.setSpecialValueText("By Style")
        self.height.setValue(note.size or 0.0)
        import copy
        bare = copy.copy(note)
        bare.text = bare.prefix = bare.suffix = bare.tolerance = ""
        form = FormRows()
        self.model_value = QtWidgets.QLabel(bare.caption(
            self.scale, doc.styles.get("dimension")))
        form.add("Measured", self.model_value)
        self.instead = QtWidgets.QCheckBox("Show something else instead")
        self.instead.setChecked(bool(note.text))
        form.add("", self.instead)
        self.shown = QtWidgets.QLineEdit(note.text)
        self.shown.setPlaceholderText("shown instead")
        form.add("Shown", self.shown)
        form.set_visible(self.shown, bool(note.text))
        self.instead.toggled.connect(
            lambda on: form.set_visible(self.shown, on))
        lay.addWidget(form)
        lay.addStretch(1)
        tabs.addTab(page, "Value")

        page = QtWidgets.QWidget()
        lay = QtWidgets.QVBoxLayout(page)
        form = self.tolerance_rows = FormRows()
        self.method = QtWidgets.QComboBox()
        for key, words in self.TOLERANCES:
            self.method.addItem(words, key)
        self.method.setCurrentIndex(max(0, self.method.findData(
            note.tolerance)))
        form.add("Method", self.method)
        self.upper = QtWidgets.QDoubleSpinBox()
        self.lower = QtWidgets.QDoubleSpinBox()
        for spin, value, sign, words in (
                (self.upper, note.upper, "+ ", "Upper"),
                (self.lower, note.lower, "\u2212 ", "Lower")):
            spin.setRange(-1000.0, 1000.0)
            spin.setDecimals(4 if self.per == 1.0 else 5)
            spin.setSingleStep(0.01 if self.per == 1.0 else 0.001)
            spin.setPrefix(sign)
            if self.per != 1.0:
                spin.setSuffix(" in")
            spin.setValue(value / self.per)
            form.add(words, spin)
        self.hole, self.shaft = QtWidgets.QComboBox(), QtWidgets.QComboBox()
        for combo, fits, words in ((self.hole, HOLE_FITS, "Hole"),
                                   (self.shaft, SHAFT_FITS, "Shaft")):
            combo.setEditable(True)
            combo.addItem("")
            combo.addItems(fits)
            form.add(words, combo)
        self._set_fit(note.fit)
        self.from_model_btn = QtWidgets.QPushButton("Take it from the model")
        self.from_model_btn.setAutoDefault(False)
        self.from_model_btn.setToolTip(
            "The tolerance the part gave the parameter this size is")
        self.from_model_btn.clicked.connect(self.from_model)
        form.add("", self.from_model_btn)
        self.model_said = QtWidgets.QLabel("")
        self.model_said.setProperty("hint", True)
        self.model_said.setWordWrap(True)
        form.add("", self.model_said)
        lay.addWidget(form)
        lay.addStretch(1)
        tabs.addTab(page, "Tolerance")

        page = QtWidgets.QWidget()
        lay = QtWidgets.QVBoxLayout(page)
        form = FormRows()
        self.precision = PrecisionBox(note.precision)
        form.add("Decimals", self.precision)
        form.add("Text height", self.height)
        self.second = second_box(note.second, True)
        form.add("Second unit", self.second)
        style = QtWidgets.QPushButton("Style of every dimension...")
        style.setAutoDefault(False)
        style.setToolTip("The drawing's dimension style: text height, "
                         "arrows and line, for every dimension on it")
        style.clicked.connect(self._edit_style)
        form.add("", style)
        lay.addWidget(form)
        lay.addStretch(1)
        tabs.addTab(page, "Appearance")

        page = QtWidgets.QWidget()
        lay = QtWidgets.QVBoxLayout(page)
        self.inspected = QtWidgets.QCheckBox(
            "To be checked when the part is made")
        self.inspected.setChecked(bool(note.inspect))
        lay.addWidget(self.inspected)
        form = self.inspect_rows = FormRows()
        label, _bar, rate = (note.inspect or "|100%").partition("|")
        self.inspect_label = QtWidgets.QLineEdit(label)
        self.inspect_label.setPlaceholderText("A, 1 or nothing")
        self.inspect_rate = QtWidgets.QComboBox()
        self.inspect_rate.setEditable(True)
        self.inspect_rate.addItems(["100%", "50%", "10%", "First piece", ""])
        self.inspect_rate.setEditText(rate)
        form.add("Label", self.inspect_label)
        form.add("How many", self.inspect_rate)
        lay.addWidget(form)
        lay.addStretch(1)
        tabs.addTab(page, "Inspection")
        self.finish()
        self.inspected.toggled.connect(lambda _on: self._show())
        self.inspect_label.textChanged.connect(lambda _t: self._show())
        self.inspect_rate.editTextChanged.connect(lambda _t: self._show())
        self.second.currentIndexChanged.connect(lambda _i: self._show())

        for widget in (self.words, self.shown):
            widget.textChanged.connect(lambda _t: self._show())
        for widget in (self.hole, self.shaft):
            widget.editTextChanged.connect(lambda _t: self._show())
        for widget in (self.upper, self.lower, self.height):
            widget.valueChanged.connect(lambda _v: self._show())
        self.instead.toggled.connect(lambda _on: self._show())
        self.precision.valueChanged.connect(lambda _v: self._show())
        self.method.currentIndexChanged.connect(lambda _i: self._show())
        self._show()

    # a fit is a hole's class, a shaft's, or both: H7, h6, H7/g6
    def _set_fit(self, text: str) -> None:
        hole = shaft = ""
        for part in (text or "").split("/"):
            part = part.strip()
            if part[:1].isupper():
                hole = part
            elif part:
                shaft = part
        self.hole.setEditText(hole)
        self.shaft.setEditText(shaft)

    def fit_text(self) -> str:
        return "/".join(t for t in (self.hole.currentText().strip(),
                                    self.shaft.currentText().strip()) if t)

    def _settled(self, note) -> None:
        before, mark, after = self.words.text().partition(MARK)
        note.prefix, note.suffix = (before, after) if mark else ("", "")
        # with no <<>> left in it, what is written is what is shown
        note.text = "" if mark else before.strip()
        if self.instead.isChecked() and self.shown.text().strip():
            note.text = self.shown.text().strip()
        note.size = self.height.value()
        note.tolerance = self.method.currentData() or ""
        note.upper = self._typed_in(self.upper, self.note.upper)
        note.lower = self._typed_in(self.lower, self.note.lower)
        note.fit = self.fit_text()
        note.precision = self.precision.value()
        note.second = self.second.currentData() or ""
        note.inspect = "%s|%s" % (
            self.inspect_label.text().strip().replace("|", "/"),
            self.inspect_rate.currentText().strip().replace("|", "/")) \
            if self.inspected.isChecked() else ""

    def _typed_in(self, spin, was: float) -> float:
        """A tolerance's millimetres; one left alone is what it was."""
        if abs(spin.value() - was / self.per) < 0.51 * 10 ** -spin.decimals():
            return was
        return round(spin.value() * self.per, 6)

    def _show(self) -> None:
        import copy
        method = self.method.currentData() or ""
        # only what the method asks for
        rows = self.tolerance_rows
        rows.set_visible(self.upper, method in ("symmetric", "deviation",
                                                "limits"))
        rows.set_visible(self.lower, method in ("deviation", "limits"))
        for box in (self.hole, self.shaft):
            rows.set_visible(box, method == "fit")
        for box in (self.inspect_label, self.inspect_rate):
            self.inspect_rows.set_visible(box, self.inspected.isChecked())
        trial = copy.copy(self.note)
        self._settled(trial)
        words = trial.caption(self.scale, self.doc.styles.get("dimension"))
        if trial.inspect:
            label, _bar, rate = trial.inspect.partition("|")
            words = "( %s )" % "  |  ".join(t for t in (label, words, rate)
                                            if t)
        self.preview.setText(words)

    def _part(self):
        """The part this dimension's view draws, opened."""
        view = self.sheet.view(self.note.view)
        while view is not None and not getattr(view.ref, "path", ""):
            view = self.sheet.view(getattr(view, "parent", 0))
        if view is None:
            return None
        path = view.ref.resolve(self.doc.base_dir) if self.doc.base_dir \
            else view.ref.path
        if not path or not os.path.exists(path):
            return None
        try:
            from ..core.document import Document
            return Document.load(path)
        except Exception:                               # noqa: BLE001
            return None

    def from_model(self):
        """The model's tolerance for this size, into the boxes."""
        from ..core import tolerance as tollib
        size = self.note.measure() / (self.scale or 1.0)
        part = self._part()
        found = tollib.from_model(part, size) if part is not None else None
        if found is None:
            self.model_said.setText("The model has no tolerance on a "
                                    "%s size." % (
                                        "%.3f" % size if self.per == 1.0 else
                                        "%.4f in" % (size / self.per)))
            return None
        name, text = found
        tol = tollib.parse(text, size)
        if tollib._CLASS.match(text.strip()) or (
                "/" in text and not tollib._DEV.match(text.strip())):
            self.method.setCurrentIndex(self.method.findData("fit"))
            self._set_fit(text.strip())
        elif abs(tol.upper + tol.lower) < 1e-12:
            self.method.setCurrentIndex(self.method.findData("symmetric"))
            self.upper.setValue(tol.upper / self.per)
        else:
            self.method.setCurrentIndex(self.method.findData("deviation"))
            self.upper.setValue(tol.upper / self.per)
            self.lower.setValue(abs(tol.lower) / self.per)
        self.model_said.setText("%s: %s" % (name, text))
        return found

    def apply(self) -> None:
        self._settled(self.note)

    def _edit_style(self) -> None:
        style = self.doc.styles.get("dimension", dwg.Style())
        box = DrawForm(self, "Dimension Style",
                       "For every dimension on the drawing")
        form = QtWidgets.QFormLayout()
        box.root.addLayout(form)
        spins = []
        for label, value, lo, hi, step in (
                ("Text height", style.text_height, 1.0, 20.0, 0.5),
                ("Arrow size", style.arrow_size, 0.5, 10.0, 0.5),
                ("Line width", style.line_width, 0.13, 2.0, 0.05)):
            spin = QtWidgets.QDoubleSpinBox()
            spin.setRange(lo, hi)
            spin.setDecimals(2)
            spin.setSingleStep(step)
            spin.setSuffix(" mm")
            spin.setValue(value)
            form.addRow(label, spin)
            spins.append(spin)
        inch = QtWidgets.QSpinBox()
        inch.setRange(1, 6)
        inch.setValue(style.places)
        inch.setSuffix(" decimals")
        if self.doc.size_unit == drawunits.INCH:
            form.addRow("Inches", inch)
        second = second_box(style.second)
        places = QtWidgets.QSpinBox()
        places.setRange(0, 6)
        places.setValue(style.second_places)
        places.setSuffix(" decimals")
        form.addRow("Second unit", second)
        form.addRow("", places)
        places.setEnabled(bool(style.second))
        second.currentIndexChanged.connect(
            lambda _i: places.setEnabled(bool(second.currentData())))
        box.finish()
        if box.exec() == QtWidgets.QDialog.Accepted:
            self.doc.push_undo()
            (style.text_height, style.arrow_size,
             style.line_width) = (s.value() for s in spins)
            style.second = second.currentData() or ""
            style.second_places = places.value()
            style.places = inch.value()
            self.doc.styles["dimension"] = style
            self.doc.modified = True


# ------------------------------------------------------------- Edit Sheet

GENERAL_TOLERANCES = ("ISO 2768-fH", "ISO 2768-mK", "ISO 2768-cL",
                      "ISO 2768-vL", "ISO 22081", "ISO 13920-BF")


class SheetPicture(QtWidgets.QWidget):
    """The page as it stands, with where its title block is."""

    def __init__(self) -> None:
        super().__init__()
        self.setFixedSize(84, 66)
        self.portrait = False

    def paintEvent(self, _event) -> None:
        p = QtGui.QPainter(self)
        p.setPen(QtGui.QPen(QtGui.QColor(C.text), 1.3))
        w, h = (40.0, 56.0) if self.portrait else (68.0, 48.0)
        r = QtCore.QRectF((self.width() - w) / 2, (self.height() - h) / 2,
                          w, h)
        p.drawRect(r)
        p.drawRect(QtCore.QRectF(r.right() - w * 0.42, r.bottom() - h * 0.2,
                                 w * 0.42, h * 0.2))
        p.end()


def _asked_by(doc, sheet) -> List[str]:
    """The properties a sheet's title block shows that InventCraft has no
    field for: what one brought in from a DWG or DXF calls them."""
    block = doc.title_blocks.get(sheet.title_block)
    if block is None:
        return []
    texts = ["<%s>" % f.text if f.kind == dwg.PROPERTY else f.text
             for f in block.fields]
    texts += [str(t.get("text", "")) for t
              in (block.sketch or {}).get("texts") or []]
    out: List[str] = []
    for text in texts:
        for key in re.findall(r"<Drawing\.([^<>:]+)", text):
            if "Drawing." + key not in dwg.PROPERTY_KEYS \
                    and "Drawing." + key != dwg.SYMBOL_KEY \
                    and key not in out:
                out.append(key)
    return out


class SheetDialog(DrawForm):
    """Inventor's Edit Sheet: Format on the left, Orientation on the right,
    then the border and title block and what the block asks for."""

    def __init__(self, parent, doc, sheet) -> None:
        super().__init__(parent, "Edit Sheet",
                         "The page, its border and its title block",
                         "doc_drawing")
        self.doc = doc
        self.sheet = sheet
        top = QtWidgets.QHBoxLayout()
        self.root.addLayout(top)

        box, inner = group("Format")
        self.name = QtWidgets.QLineEdit(sheet.name)
        inner.addLayout(labelled("Name", self.name))
        self.size = QtWidgets.QComboBox()
        self.size.addItems(list(dwg.SHEET_ORDER))
        if sheet.size not in dwg.SHEET_ORDER:
            # a size of its own is kept, not made the first on the list
            self.size.addItem(sheet.size)
        self.size.setCurrentText(sheet.size)
        inner.addLayout(labelled("Size", self.size))
        self.tall, self.wide = QtWidgets.QLineEdit(), QtWidgets.QLineEdit()
        for w in (self.tall, self.wide):
            w.setReadOnly(True)
            w.setEnabled(False)
        pair = QtWidgets.QHBoxLayout()
        pair.addLayout(labelled("Height", self.tall))
        pair.addLayout(labelled("Width", self.wide))
        inner.addLayout(pair)
        top.addWidget(box, 1)

        box, inner = group("Orientation")
        self.picture = SheetPicture()
        self.portrait = QtWidgets.QRadioButton("Portrait")
        self.landscape = QtWidgets.QRadioButton("Landscape")
        (self.portrait if sheet.orientation == dwg.PORTRAIT
         else self.landscape).setChecked(True)
        ways = QtWidgets.QVBoxLayout()
        ways.addStretch(1)
        ways.addWidget(self.portrait)
        ways.addWidget(self.landscape)
        ways.addStretch(1)
        line = QtWidgets.QHBoxLayout()
        line.addWidget(self.picture)
        line.addLayout(ways)
        inner.addLayout(line)
        self.standard = QtWidgets.QComboBox()
        self.standard.addItems(sorted(dwg.STANDARDS))
        self.standard.setCurrentText(doc.standard)
        self.standard.setToolTip(
            "ISO puts projected views on the far side (first angle); "
            "ANSI puts them on the near side (third angle).")
        inner.addLayout(labelled("Projection", self.standard))
        top.addWidget(box, 1)

        box, inner = group("Border and Title Block")
        form = QtWidgets.QFormLayout()
        inner.addLayout(form)
        self.border = QtWidgets.QComboBox()
        self.border.addItem("(none)", "")
        for name in sorted(doc.borders):
            self.border.addItem(name, name)
        self.border.setCurrentIndex(max(0, self.border.findData(
            sheet.border)))
        form.addRow("Border", self.border)
        self.block = QtWidgets.QComboBox()
        self.block.addItem("(none)", "")
        # the drawing's own, and any that came with InventCraft since
        self.shipped = titleblocks.shipped()
        for name in sorted(set(doc.title_blocks) | set(self.shipped)):
            self.block.addItem(name, name)
        self.block.setCurrentIndex(
            max(0, self.block.findData(sheet.title_block)))
        form.addRow("Title Block", self.block)
        self.every = QtWidgets.QCheckBox("On every sheet")
        self.every.setToolTip(
            "This border and title block on every sheet")
        form.addRow("", self.every)
        self.every.setVisible(len(doc.sheets) > 1)
        self.root.addWidget(box)

        # what a title block asks for that no model can answer
        box, inner = group("Properties")
        form = QtWidgets.QFormLayout()
        inner.addLayout(form)
        held = doc.properties
        self.title = QtWidgets.QLineEdit(held.get("Title", ""))
        self.title.setPlaceholderText(doc.title)
        form.addRow("Title", self.title)
        self.revision = QtWidgets.QLineEdit(held.get("Revision", ""))
        # the newest row of a revision table is the revision, and is
        # changed there
        self.revision.setEnabled(not doc.revisions)
        if doc.revisions:
            self.revision.setToolTip("Read from the revision table")
        form.addRow("Revision", self.revision)
        self.checked = QtWidgets.QLineEdit(held.get("CheckedBy", ""))
        form.addRow("Checked By", self.checked)
        self.tolerances = QtWidgets.QComboBox()
        self.tolerances.setEditable(True)
        self.tolerances.addItems([""] + list(GENERAL_TOLERANCES))
        self.tolerances.setEditText(held.get("Tolerances", ""))
        self.tolerances.setToolTip(
            "What holds for every dimension with no tolerance of its own")
        form.addRow("General Tolerances", self.tolerances)
        # and what its own title block asks for by another name
        self.asked = {}
        for name in _asked_by(doc, sheet):
            self.asked[name] = QtWidgets.QLineEdit(held.get(name, ""))
            form.addRow(name, self.asked[name])
        self.root.addWidget(box)
        self.finish()
        self.size.currentIndexChanged.connect(lambda _i: self._measure())
        self.portrait.toggled.connect(lambda _on: self._measure())
        self._measure()

    def _way(self) -> str:
        return dwg.PORTRAIT if self.portrait.isChecked() else dwg.LANDSCAPE

    def _measure(self) -> None:
        import copy
        page = copy.copy(self.sheet)
        page.size, page.orientation = self.size.currentText(), self._way()
        w, h = page.extent()
        self.wide.setText("%g mm" % w)
        self.tall.setText("%g mm" % h)
        self.picture.portrait = h > w
        self.picture.update()

    def apply(self) -> None:
        self.sheet.name = self.name.text().strip() or self.sheet.name
        self.sheet.size = self.size.currentText()
        self.sheet.orientation = self._way()
        self.sheet.border = self.border.currentData() or ""
        self.sheet.title_block = self.block.currentData() or ""
        if self.sheet.title_block \
                and self.sheet.title_block not in self.doc.title_blocks:
            self.doc.title_blocks[self.sheet.title_block] = self.shipped[
                self.sheet.title_block]
        if self.every.isChecked():
            for sheet in self.doc.sheets:
                sheet.border = self.sheet.border
                sheet.title_block = self.sheet.title_block
        said = [("Title", self.title.text()),
                ("CheckedBy", self.checked.text()),
                ("Tolerances", self.tolerances.currentText())]
        said += [(name, edit.text()) for name, edit in self.asked.items()]
        if self.revision.isEnabled() and (
                self.revision.text().strip()
                or "Revision" in self.doc.properties):
            said.append(("Revision", self.revision.text()))
        for key, text in said:
            self.doc.properties[key] = text.strip()
        self.doc.standard = self.standard.currentText()
        self.doc.modified = True


# ------------------------------------------------------------ the symbols

def _ink(w: float = 1.6) -> QtGui.QPen:
    return QtGui.QPen(QtGui.QColor(C.text), w, QtCore.Qt.SolidLine,
                      QtCore.Qt.RoundCap, QtCore.Qt.RoundJoin)


def drawn_icon(draw: Callable, size: int = 30) -> QtGui.QIcon:
    """An icon from strokes on a ``size`` square, in the theme's ink."""
    px = QtGui.QPixmap(size * 2, size * 2)
    px.setDevicePixelRatio(2.0)
    px.fill(QtCore.Qt.transparent)
    p = QtGui.QPainter(px)
    p.setRenderHint(QtGui.QPainter.Antialiasing)
    p.setPen(_ink())
    draw(p)
    p.end()
    return QtGui.QIcon(px)


def _tick(p, shape: str) -> None:
    p.drawPolyline([QtCore.QPointF(*q) for q in ((7, 15), (12, 24),
                                                 (22, 6))])
    if shape == dwg.SURFACE_REMOVAL:
        p.drawLine(QtCore.QPointF(7, 15), QtCore.QPointF(17, 15))
    elif shape == dwg.SURFACE_NO_REMOVAL:
        p.drawEllipse(QtCore.QPointF(12.2, 16), 3.6, 3.6)


def _weld_sketch(p, kind: str, up: bool = False) -> None:
    """A weld's mark, hanging from its line or standing on it."""
    p.save()
    if up:
        p.translate(0, 30)
        p.scale(1, -1)
    p.drawLine(QtCore.QPointF(3, 8), QtCore.QPointF(27, 8))
    for points in dwg.weld_strokes(kind):
        p.drawPolyline([QtCore.QPointF(15 + 12.5 * x, 8 + 12.5 * y)
                        for x, y in points])
    p.restore()


class PictureMenu(QtWidgets.QToolButton):
    """A button that opens a grid of pictures and wears the one picked."""

    changed = QtCore.Signal()

    def __init__(self, choices: Sequence[Tuple[str, str, Any]],
                 columns: int = 5) -> None:
        """``choices`` are (key, name, icon or the sign itself)."""
        super().__init__()
        self.setObjectName("FormButton")
        self.setPopupMode(QtWidgets.QToolButton.InstantPopup)
        self.setIconSize(QtCore.QSize(30, 30))
        self.setFixedSize(52, 36)
        self._choices = list(choices)
        self._key = self._choices[0][0]
        menu = QtWidgets.QMenu(self)
        holder = QtWidgets.QWidget()
        grid = QtWidgets.QGridLayout(holder)
        grid.setContentsMargins(6, 6, 6, 6)
        grid.setSpacing(4)
        for i, (key, name, face) in enumerate(self._choices):
            b = QtWidgets.QToolButton()
            b.setObjectName("FormButton")
            b.setFixedSize(36, 36)
            b.setIconSize(QtCore.QSize(30, 30))
            self._wear(b, face)
            b.setToolTip(name)
            b.setAccessibleName(name)
            b.clicked.connect(lambda _=False, k=key: (
                menu.close(), self.setCurrentData(k)))
            grid.addWidget(b, i // columns, i % columns)
        action = QtWidgets.QWidgetAction(menu)
        action.setDefaultWidget(holder)
        menu.addAction(action)
        self.setMenu(menu)
        self._dress()

    @staticmethod
    def _wear(button, face) -> None:
        if isinstance(face, QtGui.QIcon):
            button.setIcon(face)
        else:
            button.setText(face)
            button.setStyleSheet("font-size: 19px;")

    def _dress(self) -> None:
        _key, name, face = next(c for c in self._choices
                                if c[0] == self._key)
        self.setText("")
        self.setIcon(QtGui.QIcon())
        self._wear(self, face)
        self.setToolTip(name)
        self.setAccessibleName(name)

    def currentData(self) -> str:
        return self._key

    def setCurrentData(self, key: str) -> None:
        if key != self._key and any(c[0] == key for c in self._choices):
            self._key = key
            self._dress()
            self.changed.emit()


class Diagram(QtWidgets.QWidget):
    """A drawing with boxes set into it: Inventor's symbol windows."""

    def __init__(self, width: int, height: int, draw: Callable) -> None:
        super().__init__()
        self.setFixedSize(width, height)
        self._draw = draw

    def put(self, widget: QtWidgets.QWidget, x: int, y: int, w: int,
            h: int = 26, tip: str = "", label: str = ""
            ) -> QtWidgets.QWidget:
        widget.setParent(self)
        widget.setGeometry(x, y, w, h)
        if tip:
            widget.setToolTip(tip)
            widget.setAccessibleName(tip)
        if label:
            name = QtWidgets.QLabel(label, self)
            name.setAlignment(QtCore.Qt.AlignRight | QtCore.Qt.AlignVCenter)
            name.setGeometry(x - 26, y, 20, h)
        return widget

    def paintEvent(self, _event) -> None:
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.Antialiasing)
        p.setPen(_ink(1.8))
        self._draw(p)
        p.end()


class Presets(QtWidgets.QToolButton):
    """Saved ones: what a window says kept under a name, to be put back into
    it later.  Kept on this computer, a list for each kind of symbol."""

    def __init__(self, kind: str, get: Callable, put: Callable) -> None:
        super().__init__()
        self.kind, self._get, self._put = kind, get, put
        self.setText("Saved")
        self.setMinimumWidth(68)
        self.setObjectName("FormButton")
        self.setToolTip("Ones kept under a name, and this one to keep")
        self.setPopupMode(QtWidgets.QToolButton.InstantPopup)
        self.setToolButtonStyle(QtCore.Qt.ToolButtonTextOnly)
        menu = QtWidgets.QMenu(self)
        menu.aboutToShow.connect(self._list)
        self.setMenu(menu)

    @staticmethod
    def _store() -> QtCore.QSettings:
        from .browser import _settings
        return _settings()

    def all(self) -> Dict[str, Dict[str, Any]]:
        try:
            held = json.loads(str(self._store().value(
                "drawing/saved_" + self.kind, "") or "{}"))
            return held if isinstance(held, dict) else {}
        except ValueError:
            return {}

    def _write(self, held) -> None:
        self._store().setValue("drawing/saved_" + self.kind,
                               json.dumps(held))

    def keep(self, name: str) -> None:
        name = " ".join(name.split())
        if name:
            self._write({**self.all(), name: self._get()})

    def drop(self, name: str) -> None:
        self._write({k: v for k, v in self.all().items() if k != name})

    def use(self, name: str) -> None:
        held = self.all().get(name)
        if held is not None:
            self._put(held)

    def _list(self) -> None:
        menu = self.menu()
        menu.clear()
        held = self.all()
        for name in sorted(held, key=str.lower):
            menu.addAction(name, lambda n=name: self.use(n))
        if held:
            menu.addSeparator()
        menu.addAction("Keep this one...", self._ask)
        if held:
            gone = menu.addMenu("Forget")
            for name in sorted(held, key=str.lower):
                gone.addAction(name, lambda n=name: self.drop(n))

    def _ask(self) -> None:
        name, ok = QtWidgets.QInputDialog.getText(
            self.window(), "Keep this one", "What it is called")
        if ok:
            self.keep(name)


class FrameRow:
    """One row of a feature control frame: its characteristic, a round zone
    or not, the tolerance and three datums."""

    def __init__(self, grid, at: int, drop: Optional[Callable],
                 datums=("A", "B", "")) -> None:
        self.characteristic = PictureMenu(
            [(key, label, glyph) for key, label, glyph in dwg.GDT])
        self.characteristic.setCurrentData("position")
        self.diameter = QtWidgets.QToolButton()
        self.diameter.setObjectName("FormButton")
        self.diameter.setCheckable(True)
        self.diameter.setChecked(True)
        self.diameter.setText("\u2300")
        self.diameter.setStyleSheet("font-size: 17px;")
        self.diameter.setFixedSize(30, 30)
        self.diameter.setToolTip("A round zone")
        self.tolerance = QtWidgets.QLineEdit("0.1")
        self.tolerance.setMinimumWidth(110)
        self.tolerance.setAccessibleName("Tolerance")
        self.datums = [QtWidgets.QLineEdit(t) for t in datums]
        self.widgets = [self.characteristic, self.diameter, self.tolerance,
                        *self.datums]
        for name, edit in zip(("Primary", "Secondary", "Tertiary"),
                              self.datums):
            edit.setMaxLength(6)
            edit.setFixedWidth(52)
            edit.setToolTip("%s datum" % name)
            edit.setAccessibleName("%s datum" % name)
        if drop is not None:
            gone = QtWidgets.QToolButton()
            gone.setObjectName("FormButton")
            gone.setText("\u2715")
            gone.setToolTip("Take this row out")
            gone.setAccessibleName("Take this row out")
            gone.clicked.connect(lambda: drop(self))
            self.widgets.append(gone)
        for col, widget in enumerate(self.widgets):
            grid.addWidget(widget, at, col)

    def edits(self) -> List[QtWidgets.QLineEdit]:
        return [self.tolerance] + self.datums

    def cells(self) -> List[str]:
        zone = ("\u00d8" if self.diameter.isChecked() else "") + \
            self.tolerance.text().strip()
        return [self.characteristic.currentData(), zone] + [
            d.text().strip().upper() for d in self.datums
            if d.text().strip()]

    def fill(self, cells: Sequence[str]) -> None:
        cells = list(cells) + [""] * 5
        self.characteristic.setCurrentData(cells[0])
        self.diameter.setChecked(cells[1].startswith(("\u00d8", "\u2300")))
        self.tolerance.setText(cells[1].lstrip("\u00d8\u2300"))
        for edit, value in zip(self.datums, cells[2:]):
            edit.setText(value)


class SymbolDialog(DrawForm):
    """What a symbol says, laid out as Inventor lays it: a surface's boxes
    round the tick, a frame's cells in a row, a weld's sizes along its
    line; or a datum's letter."""

    TITLES = {dwg.SURFACE: "Surface Texture",
              dwg.FCF: "Feature Control Frame",
              dwg.DATUM_ID: "Datum Identifier", dwg.WELD: "Welding Symbol",
              dwg.OWN: "Symbol"}

    def __init__(self, parent, kind: str, letter: str = "A",
                 note=None, style=None) -> None:
        # the drawing's dimension style: sizes are typed and shown in what
        # it is written in, and kept in millimetres
        self._style, self._was = style, ""
        super().__init__(parent, self.TITLES.get(kind, "Symbol"),
                         {dwg.SURFACE: "A is the roughness, B how the "
                          "surface is made, C the sampling length, D the "
                          "lay, E the machining allowance.",
                          dwg.FCF: "The characteristic, its tolerance, "
                          "then the datums in order.",
                          dwg.WELD: "Under the line is the arrow side, over "
                          "it the other side. Size before the weld, length "
                          "after it.",
                          dwg.OWN: "How it stands, and its arrow"}.get(kind, "The letter this datum "
                                           "goes by"),
                         {dwg.SURFACE: "an_surface", dwg.FCF: "an_fcf",
                          dwg.WELD: "an_weld",
                          dwg.OWN: "own_symbol"}.get(kind, "an_datum"))
        self.kind = kind
        {dwg.SURFACE: self._surface, dwg.FCF: self._frame,
         dwg.WELD: self._weld, dwg.OWN: self._own}.get(kind, lambda: self._datum(letter))()
        self._standing()
        if note is not None:
            self._fill(note)
        self.saved = Presets(kind, self.values, self._put_back)
        if kind in (dwg.DATUM_ID, dwg.OWN):
            self.saved.hide()
        self.finish(self.saved)
        self.root.setSizeConstraint(QtWidgets.QLayout.SetFixedSize)

    # -- the four of them ----------------------------------------------------
    def _surface(self) -> None:
        box, inner = group("Surface Type")
        line = QtWidgets.QHBoxLayout()
        self.types = QtWidgets.QButtonGroup(self)
        self._types = {}
        for key, tip in ((dwg.SURFACE_ANY, "Basic: made any way"),
                         (dwg.SURFACE_REMOVAL, "Material removal required"),
                         (dwg.SURFACE_NO_REMOVAL,
                          "Material removal prohibited")):
            b = picture_button("", tip)
            b.setIcon(drawn_icon(lambda p, k=key: _tick(p, k)))
            b.setIconSize(QtCore.QSize(30, 30))
            b.setFixedSize(38, 38)
            self.types.addButton(b)
            self._types[key] = b
            line.addWidget(b)
        line.addStretch(1)
        self._types[dwg.SURFACE_REMOVAL].setChecked(True)
        inner.addLayout(line)
        self.root.addWidget(box)

        box, inner = group("Requirements")

        def tick(p):
            p.drawPolyline([QtCore.QPointF(*q) for q in (
                (92, 84), (108, 112), (158, 38), (392, 38))])
        d = Diagram(396, 124, tick)
        self.method = d.put(QtWidgets.QLineEdit(), 180, 4, 212,
                            tip="Production method: ground, milled",
                            label="B")
        self.value = d.put(QtWidgets.QLineEdit("Ra 3.2"), 180, 46, 100,
                           tip="Roughness", label="A")
        self.sampling = d.put(QtWidgets.QLineEdit(), 312, 46, 80,
                              tip="Sampling length", label="C")
        self.lay = d.put(QtWidgets.QComboBox(), 180, 82, 100,
                         tip="Lay: which way the marks run", label="D")
        for sign, words in (("", ""), ("=", "=  Parallel"),
                            ("\u22a5", "\u22a5  Square"),
                            ("X", "X  Crossed"), ("M", "M  Many ways"),
                            ("C", "C  Round"), ("R", "R  Radial"),
                            ("P", "P  Pitted")):
            self.lay.addItem(words, sign)
        self.allowance = d.put(QtWidgets.QLineEdit(), 26, 82, 60,
                               tip="Machining allowance", label="E")
        self.second = d.put(QtWidgets.QLineEdit(), 26, 46, 60,
                            tip="A second roughness, the upper limit when "
                                "there are two", label="A2")
        inner.addWidget(d)
        self.all_round = QtWidgets.QCheckBox(
            "Every surface round the outline")
        inner.addWidget(self.all_round)
        self.root.addWidget(box)

    def _frame(self) -> None:
        grid = self.grid = QtWidgets.QGridLayout()
        grid.setHorizontalSpacing(6)
        for col, name in enumerate(("Sym", "", "Tolerance", "Datum")):
            grid.addWidget(QtWidgets.QLabel(name), 0, col)
        first = FrameRow(grid, 1, None)
        self.rows = [first]
        # the first row's own, by the names they always had
        self.characteristic, self.diameter = (first.characteristic,
                                              first.diameter)
        self.tolerance, self.datums = first.tolerance, first.datums
        self.root.addLayout(grid)
        self.more_rows = QtWidgets.QToolButton()
        self.more_rows.setObjectName("FormButton")
        self.more_rows.setText("Add a row")
        self.more_rows.setToolTip("Rows of one characteristic share its sign")
        self.more_rows.clicked.connect(lambda: self.add_row())
        self.above, self.below = QtWidgets.QLineEdit(), QtWidgets.QLineEdit()
        self.above.setPlaceholderText("4x \u23008")
        self.below.setPlaceholderText("Between A and B")
        self.all_round = QtWidgets.QCheckBox("All round the outline")
        signs = QtWidgets.QHBoxLayout()
        signs.setSpacing(4)
        for sign, tip in (("\u24c2", "Maximum material (M)"),
                          ("\u24c1", "Least material (L)"),
                          ("\u24c5", "Projected zone (P)"),
                          ("\u24bb", "Free state (F)"),
                          ("\u24c9", "Tangent plane (T)")):
            b = QtWidgets.QToolButton()
            b.setObjectName("FormButton")
            b.setText(sign)
            b.setFixedSize(28, 26)
            b.setToolTip(tip + ", where the cursor is")
            b.setFocusPolicy(QtCore.Qt.NoFocus)
            b.clicked.connect(lambda _=False, s=sign: self._sign(s))
            signs.addWidget(b)
        signs.addStretch(1)
        signs.addWidget(self.more_rows)
        self.root.addLayout(signs)
        box, inner = group("Notes")
        words = QtWidgets.QGridLayout()
        for n, (name, edit) in enumerate((("Over it", self.above),
                                          ("Under it", self.below))):
            words.addWidget(QtWidgets.QLabel(name), n, 0)
            words.addWidget(edit, n, 1)
        inner.addLayout(words)
        inner.addWidget(self.all_round)
        self.root.addWidget(box)

    MOST_ROWS = 6

    def add_row(self, cells: Optional[Sequence[str]] = None) -> None:
        """Another row under the last, starting as that one is."""
        if len(self.rows) >= self.MOST_ROWS:
            return
        new = FrameRow(self.grid, self.grid.rowCount(), self._drop_row)
        new.fill(self.rows[-1].cells() if cells is None else cells)
        self.rows.append(new)
        self.more_rows.setEnabled(len(self.rows) < self.MOST_ROWS)

    def _drop_row(self, gone: FrameRow) -> None:
        if gone not in self.rows[1:]:
            return
        self.rows.remove(gone)
        for widget in gone.widgets:
            self.grid.removeWidget(widget)
            widget.hide()
            widget.deleteLater()
        self.more_rows.setEnabled(True)

    def _sign(self, sign: str) -> None:
        at = self.focusWidget()
        (at if any(at in r.edits() for r in self.rows)
         else self.tolerance).insert(sign)

    def _weld(self) -> None:
        def pictures(up: bool, none: bool):
            out = [("", "None", drawn_icon(lambda p: None))] if none else []
            return out + [(key, label, drawn_icon(
                lambda p, k=key: _weld_sketch(p, k, up)))
                for key, label in dwg.WELDS]

        def line(p):
            p.drawPolyline([QtCore.QPointF(*q) for q in (
                (16, 78), (380, 78), (418, 128))])
            p.setBrush(QtGui.QColor(C.text))
            p.drawPolygon([QtCore.QPointF(*q) for q in (
                (418, 128), (406, 120), (415, 113))])
            p.setBrush(QtCore.Qt.NoBrush)
            if self.around.isChecked():
                p.drawEllipse(QtCore.QPointF(380, 78), 7, 7)
            if self.field.isChecked():
                p.drawLine(QtCore.QPointF(380, 78), QtCore.QPointF(380, 34))
                p.setBrush(QtGui.QColor(C.text))
                p.drawPolygon([QtCore.QPointF(*q) for q in (
                    (380, 34), (402, 42), (380, 50))])
        d = self.diagram = Diagram(430, 136, line)
        self.around = QtWidgets.QCheckBox("All Around")
        self.field = QtWidgets.QCheckBox("Field Weld")
        self.weld2 = PictureMenu(pictures(True, True), 4)
        self.weld = PictureMenu(pictures(False, True), 4)
        self.weld.setCurrentData("fillet")
        self.size2, self.size = QtWidgets.QLineEdit(), QtWidgets.QLineEdit(
            "a4")
        self.length2, self.length = (QtWidgets.QLineEdit(),
                                     QtWidgets.QLineEdit())
        for y, side, size, weld, length in (
                (36, "Other side", self.size2, self.weld2, self.length2),
                (84, "Arrow side", self.size, self.weld, self.length)):
            name = QtWidgets.QLabel(side, d)
            name.setGeometry(16, y + 5, 70, 26)
            d.put(size, 96, y + 5, 76, tip="%s: size, a4 or z6" % side)
            weld.setParent(d)
            weld.move(182, y)
            d.put(length, 244, y + 5, 90, tip="%s: length" % side)
            length.setPlaceholderText("all along")
        self.root.addWidget(d)
        box, inner = group("Options")
        self.stagger = QtWidgets.QCheckBox("Staggered")
        self.stagger.setToolTip("Short welds that take turns on the two "
                                "sides")
        inner.addLayout(row(self.around, self.field, self.stagger))
        grid = QtWidgets.QGridLayout()
        grid.setHorizontalSpacing(8)
        for col, name in enumerate(("", "Face", "Groove angle",
                                    "Root gap")):
            grid.addWidget(QtWidgets.QLabel(name), 0, col)
        self.more = {}

        def face(key):
            return drawn_icon(lambda p: [p.drawPolyline(
                [QtCore.QPointF(15 + 20 * x, 18 - 20 * y) for x, y in pts])
                for pts in dwg.contour_strokes(key)])
        for r, (side, mark) in enumerate((("Other side", "2"),
                                          ("Arrow side", "")), 1):
            contour = PictureMenu([(key, label, face(key))
                                   for key, label in dwg.CONTOURS])
            angle, gap = QtWidgets.QLineEdit(), QtWidgets.QLineEdit()
            angle.setPlaceholderText("60\u00b0")
            gap.setPlaceholderText("2")
            grid.addWidget(QtWidgets.QLabel(side), r, 0)
            for col, (key, widget) in enumerate((
                    ("contour", contour), ("angle", angle), ("gap", gap)),
                    1):
                self.more[key + mark] = widget
                if isinstance(widget, QtWidgets.QLineEdit):
                    widget.setMaximumWidth(90)
                    widget.setAccessibleName("%s: %s" % (side, {
                        "angle": "groove angle", "gap": "root gap"}[key]))
                grid.addWidget(widget, r, col)
        self.more["tail"] = QtWidgets.QLineEdit()
        self.more["tail"].setPlaceholderText("Process or a note: 135, "
                                             "ISO 5817-C")
        grid.addWidget(QtWidgets.QLabel("Tail"), 3, 0)
        grid.addWidget(self.more["tail"], 3, 1, 1, 3)
        inner.addLayout(grid)
        self.root.addWidget(box)
        for tick in (self.around, self.field):
            tick.toggled.connect(lambda _on: d.update())
        for weld, size, length in ((self.weld, self.size, self.length),
                                   (self.weld2, self.size2, self.length2)):
            weld.changed.connect(self._sides)
        self._sides()

    def side(self) -> str:
        """Which side of the joint is welded: arrow, other or both."""
        arrow, other = (self.weld.currentData(), self.weld2.currentData())
        return "both" if arrow and other else "other" if other else "arrow"

    def _sides(self) -> None:
        for weld, size, length, first in (
                (self.weld, self.size, self.length, self.size2),
                (self.weld2, self.size2, self.length2, self.size)):
            on = bool(weld.currentData())
            size.setEnabled(on)
            length.setEnabled(on)
            mark = "" if weld is self.weld else "2"
            for key in ("contour", "angle", "gap"):
                self.more[key + mark].setEnabled(on)
            if on and not size.text():
                # a second side starts as the first one's size
                size.setText(first.text())
        if hasattr(self, "ok"):
            self.ok.setEnabled(bool(self.weld.currentData()
                                    or self.weld2.currentData()))

    def _own(self) -> None:
        self.leader = QtWidgets.QCheckBox("With an arrow to what it is about")
        self.root.addWidget(self.leader)

    def _datum(self, letter: str) -> None:
        self.letter = QtWidgets.QLineEdit(letter)
        self.letter.setMaxLength(3)
        self.letter.setFixedWidth(70)
        self.root.addLayout(row("Datum", self.letter))

    def _standing(self) -> None:
        """How it stands: turned, mirrored and how big (#368)."""
        box, inner = group("Placement")
        self.standing = box
        self.turn = QtWidgets.QDoubleSpinBox(box)
        self.turn.setRange(-360.0, 360.0)
        self.turn.setSingleStep(15.0)
        self.turn.setDecimals(1)
        self.turn.setSuffix("\u00b0")
        self.turn.setWrapping(True)
        self.flip = QtWidgets.QCheckBox("Mirrored", box)
        self.grow = QtWidgets.QSpinBox(box)
        self.grow.setRange(25, 400)
        self.grow.setSingleStep(10)
        self.grow.setSuffix(" %")
        self.grow.setValue(100)
        line = QtWidgets.QHBoxLayout()
        line.setSpacing(8)
        line.addWidget(QtWidgets.QLabel("Scale"))
        line.addWidget(self.grow)
        if self.kind in (dwg.SURFACE, dwg.FCF, dwg.OWN):
            line.addWidget(QtWidgets.QLabel("Rotate"))
            line.addWidget(self.turn)
        else:
            self.turn.hide()
        if self.kind != dwg.DATUM_ID:
            line.addWidget(self.flip)
        else:
            self.flip.hide()
        line.addStretch(1)
        inner.addLayout(line)
        self.root.addWidget(box)

    # -- in and out ----------------------------------------------------------
    def _put_back(self, held: Dict[str, Any]) -> None:
        """What was kept under a name, put into the window."""
        self._fill(SimpleNamespace(**{
            "text": "", "shape": "", "turn": 0.0, "flip": False,
            "scale": 1.0, **held}))

    def _fill(self, note) -> None:
        """What a placed symbol says, to be changed."""
        self._was = note.text
        note = SimpleNamespace(
            text=drawunits.symbol(self.kind, note.text, self._style),
            shape=getattr(note, "shape", ""),
            turn=getattr(note, "turn", 0.0), flip=getattr(note, "flip", False),
            scale=getattr(note, "scale", 1.0))
        self.turn.setValue(float(getattr(note, "turn", 0.0) or 0.0))
        self.flip.setChecked(bool(getattr(note, "flip", False)))
        self.grow.setValue(int(round((getattr(note, "scale", 1.0)
                                      or 1.0) * 100)))
        if self.kind == dwg.SURFACE:
            value, method, lay, allowance, sampling = dwg.surface_parts(
                note.text)
            self.value.setText(value)
            self.method.setText(method)
            if lay and self.lay.findData(lay) < 0:
                self.lay.addItem(lay, lay)
            self.lay.setCurrentIndex(max(0, self.lay.findData(lay)))
            self.allowance.setText(allowance)
            self.sampling.setText(sampling)
            second, around = dwg.surface_more(note.text)
            self.second.setText(second)
            self.all_round.setChecked(around)
            if note.shape in self._types:
                self._types[note.shape].setChecked(True)
        elif self.kind == dwg.FCF:
            said = dwg.fcf_sheet(note.text)
            for extra in self.rows[1:]:
                self._drop_row(extra)
            rows = said["rows"] or [["position", ""]]
            self.rows[0].fill(rows[0])
            for cells in rows[1:]:
                self.add_row(cells)
            self.above.setText(said["above"])
            self.below.setText(said["below"])
            self.all_round.setChecked(said["around"])
        elif self.kind == dwg.WELD:
            kind, size, length, flags = dwg.weld_parts(note.text)
            if "other" in flags:
                self.weld.setCurrentData("")
                self.size.clear()
                self.length.clear()
                self.weld2.setCurrentData(kind)
                self.size2.setText(size)
                self.length2.setText(length)
            else:
                self.weld.setCurrentData(kind)
                self.size.setText(size)
                self.length.setText(length)
                if "both" not in flags:
                    self.weld2.setCurrentData("")
                    self.size2.clear()
                    self.length2.clear()
                else:
                    kind2, size2, length2 = dwg.weld_other(note.text)
                    self.weld2.setCurrentData(kind2)
                    self.size2.setText(size2)
                    self.length2.setText(length2)
            self.around.setChecked("all_around" in flags)
            self.field.setChecked("field" in flags)
            self.stagger.setChecked("stagger" in flags)
            more = dwg.weld_more(note.text)
            if "other" in flags:
                # one weld, on the other side: what it says is that one's
                more = {k + "2" if k != "tail" else k: v
                        for k, v in more.items()}
            for key, widget in self.more.items():
                if key.startswith("contour"):
                    widget.setCurrentData(more.get(key, ""))
                else:
                    widget.setText(more.get(key, ""))
        elif self.kind == dwg.OWN:
            self._name = note.text
            self.leader.setChecked(note.shape == dwg.LED)
        else:
            self.letter.setText(note.text)

    def stance(self) -> dict:
        """How it stands: turn, mirror and size."""
        return {"turn": float(self.turn.value()) % 360.0,
                "flip": bool(self.flip.isChecked()),
                "scale": self.grow.value() / 100.0}

    def values(self) -> dict:
        said = self._words()
        said["text"] = drawunits.typed(self.kind, said["text"], self._style,
                                       self._was)
        return dict(said, **self.stance())

    def _words(self) -> dict:
        if self.kind == dwg.SURFACE:
            shape = next(k for k, b in self._types.items() if b.isChecked())
            return {"text": dwg.surface_text(
                self.value.text(), self.method.text(),
                self.lay.currentData() or "", self.allowance.text(),
                self.sampling.text(), self.second.text(),
                self.all_round.isChecked()), "shape": shape}
        if self.kind == dwg.OWN:
            return {"text": getattr(self, "_name", ""),
                    "shape": dwg.LED if self.leader.isChecked() else ""}
        if self.kind == dwg.FCF:
            return {"text": dwg.fcf_text(
                [r.cells() for r in self.rows], self.above.text(),
                self.below.text(), self.all_round.isChecked())}
        if self.kind == dwg.WELD:
            side = self.side()
            flags = [side] if side != "arrow" else []
            flags += [name for name, box in (("all_around", self.around),
                                             ("field", self.field),
                                             ("stagger", self.stagger))
                      if box.isChecked()]
            said = {key: widget.currentData() if key.startswith("contour")
                    else widget.text().strip()
                    for key, widget in self.more.items()}
            more = {"tail": said["tail"]}
            for key in ("contour", "angle", "gap"):
                more[key] = said[key + "2" if side == "other" else key]
                if side == "both":
                    more[key + "2"] = said[key + "2"]
            arrow = (self.weld.currentData() or "fillet",
                     self.size.text().strip(), self.length.text().strip())
            other = (self.weld2.currentData(), self.size2.text().strip(),
                     self.length2.text().strip())
            first = other if side == "other" else arrow
            return {"text": dwg.weld_text(
                *first, flags, other if side == "both" else None, more)}
        return {"text": self.letter.text().strip().upper() or "A"}


# ------------------------------------------------------ views, placed

def view_rows(box, form: FormRows, name: str, scale: float, label: bool,
              told: bool, style: str) -> None:
    """The rows every view has: what it is called, its scale, its looks."""
    form.add_section("Identification")
    box.name = form.add("Name", QtWidgets.QLineEdit(name))
    box.show_label = QtWidgets.QCheckBox("Label under it")
    box.show_label.setChecked(label)
    box.show_scale = QtWidgets.QCheckBox("With its scale")
    box.show_scale.setChecked(told)
    shown = QtWidgets.QWidget()
    line = row(box.show_label, box.show_scale)
    line.setContentsMargins(0, 0, 0, 0)
    shown.setLayout(line)
    form.add("Show", shown)
    form.add_section("Appearance")
    box.scale = scale_box(scale)
    held = QtWidgets.QWidget()
    box.scale_line = row(box.scale, stretch=False)
    box.scale_line.setContentsMargins(0, 0, 0, 0)
    box.scale_line.setStretch(0, 1)
    held.setLayout(box.scale_line)
    form.add("Scale", held)
    box.style_keys = StyleButtons(style)
    form.add("Style", box.style_keys)


class CutShows(QtWidgets.QWidget):
    """What a section shows behind its cut: all of it, so far, or nothing
    but the cut itself."""

    ALL, DEEP, SLICE = "all", "depth", "slice"

    def __init__(self, view=None) -> None:
        super().__init__()
        self.kind = QtWidgets.QComboBox()
        for name, key, tip in (
                ("Everything behind the cut", self.ALL, ""),
                ("Only so far behind it", self.DEEP,
                 "What lies deeper than this is left out"),
                ("Only the cut itself", self.SLICE,
                 "A slice: just what the line goes through")):
            self.kind.addItem(name, key)
            self.kind.setItemData(self.kind.count() - 1, tip,
                                  QtCore.Qt.ToolTipRole)
        self.depth = QtWidgets.QDoubleSpinBox()
        self.depth.setRange(0.01, 1e6)
        self.depth.setDecimals(2)
        self.depth.setSuffix(" mm")
        self.depth.setValue(getattr(view, "depth", 0.0) or 10.0)
        self.depth.setToolTip("How far behind the cut, on the part itself")
        self.setLayout(row(self.kind, self.depth, stretch=False))
        self.layout().setContentsMargins(0, 0, 0, 0)
        self.kind.currentIndexChanged.connect(self._show)
        self.set(self.SLICE if getattr(view, "slice", False) else
                 self.DEEP if getattr(view, "depth", 0.0) > 0 else self.ALL)

    def set(self, key: str) -> None:
        self.kind.setCurrentIndex(self.kind.findData(key))
        self._show()

    def _show(self, *_a) -> None:
        self.depth.setVisible(self.kind.currentData() == self.DEEP)

    def given(self) -> Dict[str, Any]:
        key = self.kind.currentData()
        return {"slice": key == self.SLICE,
                "depth": self.depth.value() if key == self.DEEP else 0.0}


class Fence(QtWidgets.QWidget):
    """What a detail is taken with: a circle or a rectangle."""

    changed = QtCore.Signal()

    def __init__(self, tall: float = 0.0) -> None:
        super().__init__()
        self.round = picture_button("fence_round", "Circle")
        self.square = picture_button("fence_rect", "Rectangle")
        both = QtWidgets.QButtonGroup(self)
        for b in (self.round, self.square):
            both.addButton(b)
        (self.square if tall > 0 else self.round).setChecked(True)
        both.buttonClicked.connect(lambda _b: self.changed.emit())
        self.setLayout(row(self.round, self.square))
        self.layout().setContentsMargins(0, 0, 0, 0)

    def rectangle(self) -> bool:
        return self.square.isChecked()


class OverlayDialog(DrawForm):
    """Which other positions of an assembly are drawn over a view of it."""

    def __init__(self, parent, names, chosen) -> None:
        super().__init__(parent, "Overlay", "Positions kept in the assembly "
                         "(Positions in its browser), drawn over the view "
                         "in thin chain lines: a lid open over the lid shut",
                         "dv_overlay")
        note = QtWidgets.QLabel("Show it as well in" if names else
                                "The assembly has only one position. Move "
                                "it, keep that as a position in the "
                                "assembly, and come back.")
        note.setWordWrap(True)
        self.root.addWidget(note)
        self.boxes = []
        for name in names:
            box = QtWidgets.QCheckBox(name)
            box.setChecked(name in chosen)
            self.boxes.append(box)
            self.root.addWidget(box)
        self.setMinimumWidth(300)
        self.finish()

    def chosen(self) -> List[str]:
        return [b.text() for b in self.boxes if b.isChecked()]


class ViewDialog(DrawForm):
    """The window for a view that is not a base view: where it is taken
    from, what it is called, its looks, and under them its own."""

    changed = QtCore.Signal()

    def __init__(self, parent, doc, sheet, view, turns: bool = False
                 ) -> None:
        super().__init__(parent, view.label, "A view taken from another "
                         "has that one's scale and style until it is given "
                         "its own", {SECTION: "dv_section",
                                     DETAIL: "dv_detail",
                                     AUXILIARY: "dv_auxiliary"}.get(
                                         view.kind, "dv_base"))
        self.doc = doc
        self.sheet = sheet
        self.view = view
        form = self.form = FormRows()
        form.setMinimumWidth(320)
        self.root.addWidget(form)
        source = sheet.view(view.parent) if view.parent else None
        if source is not None:
            form.add("Taken from", QtWidgets.QLabel(source.label))
        view_rows(self, form, view.letter if view.kind in (SECTION, DETAIL)
                  and view.letter else view.name,
                  doc.view_scale(sheet, view), view.label_visible,
                  view.scale_visible, doc.view_display(sheet, view))
        # A view taken from another has that one's scale, locked, unless
        # it is given one of its own: the box says which
        self.own_scale = QtWidgets.QCheckBox("Its own scale")
        self.own_scale.setToolTip("Off, it is the base view's")
        if view.parent:
            self.own_scale.setChecked(view.scale > 0)
            self.scale.setEnabled(view.scale > 0)
            self.own_scale.toggled.connect(self.scale.setEnabled)
            self.scale_line.addWidget(self.own_scale)
        self.from_base = QtWidgets.QCheckBox("Same as the base view")
        self.from_base.setChecked(bool(view.parent) and not view.display)
        self.style_keys.changed.connect(
            lambda: self.from_base.setChecked(False))
        form.add("", self.from_base)
        form.set_visible(self.from_base, bool(view.parent))

        self.orientation = QtWidgets.QComboBox()
        for key, label in sorted(hlr.ORIENTATION_LABELS.items()):
            self.orientation.addItem(label, key)
        self.orientation.setCurrentIndex(
            max(0, self.orientation.findData(view.orientation)))
        self.flat = None
        if view.kind == BASE:
            form.add_section("Model")
            form.add("Seen from", self.orientation)
            self.flat = QtWidgets.QCheckBox(
                "Flat pattern (sheet metal), with bend lines")
            self.flat.setChecked(view.flat)
            form.add("", self.flat)

        # an isometric, pointed with the cube beside it on the sheet
        self.follows = None
        if turns:
            form.add_section("Orientation")
            self.follows = QtWidgets.QCheckBox("Turns with the base view")
            self.follows.setToolTip(
                "Off, it looks the way the cube on the sheet was turned")
            self.follows.setChecked(not view.direction)
            form.add("", self.follows)
            self.scale.currentTextChanged.connect(
                lambda _text: self.changed.emit())
            self.style_keys.changed.connect(self.changed)
            for box in (self.own_scale, self.from_base, self.follows):
                box.toggled.connect(lambda _on: self.changed.emit())

        # only a section has cut faces, so only a section is asked
        self.hatch = QtWidgets.QCheckBox("Hatch the cut faces")
        self.hatch.setChecked(view.hatch)
        self.pattern = QtWidgets.QComboBox()
        self.pattern.addItem("From the material", "")
        patterns = dwg.hatch_patterns()
        for key in dwg.HATCH_ORDER:
            self.pattern.addItem(patterns[key].name, key)
        self.pattern.setCurrentIndex(
            max(0, self.pattern.findData(view.hatch_pattern)))
        self.hatch.toggled.connect(self.pattern.setEnabled)
        self.pattern.setEnabled(view.hatch)
        if view.kind == SECTION:
            form.add_section("Section")
            form.add("", self.hatch)
            form.add("Pattern", self.pattern)
            self.shows = form.add("Shows", CutShows(view))
        self.fence = self.edge = None
        if view.kind == DETAIL:
            form.add_section("Detail")
            self.fence = form.add("Taken with", Fence(view.tall))
            self.edge = QtWidgets.QCheckBox("Drawn round the detail too")
            self.edge.setChecked(view.bounded)
            form.add("", self.edge)
        self.finish()

    def _setup(self):
        """The Front and Top of the model this view is of."""
        model = self.doc.view_model(self.sheet, self.view)
        if model is None or not model.ref.path:
            return viewsetup.ViewSetup()
        return viewsetup.of_file(model.ref.resolve(self.doc.base_dir) or "")

    def shown_scale(self) -> float:
        """The scale it would have, as the box stands."""
        view = self.view
        if view.parent and not self.own_scale.isChecked():
            source = self.sheet.view(view.parent)
            if source is not None:
                return self.doc.view_scale(self.sheet, source)
        return dwg.parse_scale(self.scale.currentText()) \
            or self.doc.view_scale(self.sheet, view)

    def shown_style(self) -> str:
        source = self.sheet.view(self.view.parent)
        if source is not None and self.from_base.isChecked():
            return self.doc.view_display(self.sheet, source)
        return self.style_keys.value()

    def apply(self) -> None:
        view = self.view
        said = self.name.text().strip()
        if view.kind in (SECTION, DETAIL) and view.letter:
            view.letter = said.upper() or view.letter
        else:
            view.name = said or view.name
        seen_from = self.orientation.currentData() or "front"
        if view.kind == BASE and seen_from != view.orientation:
            view.orientation = seen_from
            view.direction = []
            view.up = []
            setup = self._setup()
            if not setup.is_default():
                # Front is where the model says it is
                look, up = setup.orientation(view.orientation)
                view.direction, view.up = list(look), list(up)
        typed = dwg.parse_scale(self.scale.currentText())
        if view.parent and not self.own_scale.isChecked():
            view.scale = 0.0
        elif typed:
            view.scale = typed
        view.display = "" if view.parent and self.from_base.isChecked() \
            else self.style_keys.value()
        if view.kind == SECTION:
            view.hatch = self.hatch.isChecked()
            view.hatch_pattern = self.pattern.currentData() or ""
            for key, value in self.shows.given().items():
                setattr(view, key, value)
        if self.fence is not None:
            view.bounded = self.edge.isChecked()
            if not self.fence.rectangle():
                view.tall = 0.0
            elif view.tall <= 0:
                view.tall = view.radius
        if self.flat is not None:
            view.flat = self.flat.isChecked()
        view.label_visible = self.show_label.isChecked()
        view.scale_visible = self.show_scale.isChecked()
        self.doc.modified = True


class PlaceViewForm(DrawForm):
    """Beside the sheet while a section, detail or auxiliary view is being
    placed: what it will be called, its scale and its style.  A click on
    the sheet places it, or OK where it would go."""

    NAMES = {SECTION: "Section View", DETAIL: "Detail View",
             AUXILIARY: "Auxiliary View"}

    def __init__(self, tool, kind: str, enlarge: float = 1.0) -> None:
        super().__init__(tool.controller.host, self.NAMES[kind],
                         "Click on the sheet where the view goes, or press "
                         "Place view", {SECTION: "dv_section",
                                        DETAIL: "dv_detail"}.get(
                                            kind, "dv_auxiliary"))
        self.tool, self.kind = tool, kind
        self.setWindowFlags(QtCore.Qt.Tool | QtCore.Qt.WindowTitleHint
                            | QtCore.Qt.WindowCloseButtonHint)
        # the sheet keeps the keys, so Esc still steps the tool back
        self.setAttribute(QtCore.Qt.WA_ShowWithoutActivating)
        doc, sheet, parent = (tool.controller.document, tool.sheet,
                              tool.view)
        self.enlarge = enlarge
        self._was_scale = doc.view_scale(sheet, parent) * enlarge
        self._was_name = doc.next_letter() if kind != AUXILIARY else ""
        form = self.form = FormRows()
        form.setMinimumWidth(320)
        self.root.addWidget(form)
        form.add("Taken from", QtWidgets.QLabel(parent.label))
        view_rows(self, form, self._was_name, self._was_scale,
                  kind != AUXILIARY, kind != AUXILIARY,
                  doc.view_display(sheet, parent))
        if kind == AUXILIARY:
            self.name.setPlaceholderText("Auxiliary")
        self.shows = self.fence = self.edge = None
        if kind == SECTION:
            form.add_section("Section")
            self.shows = form.add("Shows", CutShows())
        elif kind == DETAIL:
            form.add_section("Detail")
            self.fence = form.add("Taken with", Fence())
            self.edge = QtWidgets.QCheckBox("Drawn round the detail too")
            self.edge.setChecked(True)
            form.add("", self.edge)
            self.fence.changed.connect(tool.controller.canvas.update)
        self.finish(does="Place view")
        self.root.setSizeConstraint(QtWidgets.QLayout.SetFixedSize)

    def ready(self) -> None:
        self.ok.setEnabled(self.tool.can_place())

    def scale_value(self) -> float:
        return dwg.parse_scale(self.scale.currentText()) or self._was_scale

    def given(self) -> Dict[str, Any]:
        """Only what was changed: a view left alone goes on following the
        one it is taken from."""
        out: Dict[str, Any] = {
            "label_visible": self.show_label.isChecked(),
            "scale_visible": self.show_scale.isChecked()}
        said = self.name.text().strip()
        if said and said != self._was_name:
            out["name" if self.kind == AUXILIARY else "letter"] = \
                said if self.kind == AUXILIARY else said.upper()
        if abs(self.scale_value() - self._was_scale) > 1e-9:
            out["scale"] = self.scale_value()
        if self.style_keys.touched:
            out["display"] = self.style_keys.value()
        if self.shows is not None:
            out.update(self.shows.given())
        if self.edge is not None and self.edge.isChecked():
            out["bounded"] = True
        return out

    def accept(self) -> None:
        self.tool.place_now()

    def reject(self) -> None:
        # Cancel ends the command, and with it this window
        self.tool.controller.end_placement()


class CentrelinesDialog(DrawForm):
    """Automated Centerlines: which of the sheet's views, and what on them
    is marked."""

    KEPT = {"holes": True, "sides": True, "rings": True, "smallest": 0.0,
            "largest": 0.0, "past": 2.0}

    def __init__(self, parent, views, picked=()) -> None:
        super().__init__(parent, "Automated Centerlines",
                         "Tick the views to do. Run again, the lines follow "
                         "the model", "an_centreline")
        kept = CentrelinesDialog.KEPT
        box, inner = group("Views")
        self.views = QtWidgets.QListWidget()
        self.views.setMinimumSize(250, 120)
        for view in views:
            item = QtWidgets.QListWidgetItem(view.label)
            item.setData(QtCore.Qt.UserRole, view.id)
            item.setFlags(item.flags() | QtCore.Qt.ItemIsUserCheckable)
            item.setCheckState(
                QtCore.Qt.Checked if view.id in picked or len(views) == 1
                else QtCore.Qt.Unchecked)
            self.views.addItem(item)
        inner.addWidget(self.views)
        self.root.addWidget(box)
        box, inner = group("What gets one")
        self.holes = QtWidgets.QCheckBox("Round features seen end on")
        self.sides = QtWidgets.QCheckBox("Round features seen from the side")
        self.rings = QtWidgets.QCheckBox("Rings of three or more holes")
        for name in ("holes", "sides", "rings"):
            getattr(self, name).setChecked(kept[name])
            inner.addWidget(getattr(self, name))
        self.holes.toggled.connect(self.rings.setEnabled)
        self.rings.setEnabled(self.holes.isChecked())
        self.root.addWidget(box)
        box, inner = group("Size")
        self.smallest, self.largest, self.past = (
            QtWidgets.QDoubleSpinBox() for _ in range(3))
        for spin, value, most in ((self.smallest, kept["smallest"], 1e5),
                                  (self.largest, kept["largest"], 1e5),
                                  (self.past, kept["past"], 50.0)):
            spin.setRange(0.0, most)
            spin.setSuffix(" mm")
            spin.setValue(value)
        self.smallest.setSpecialValueText("Any")
        self.largest.setSpecialValueText("Any")
        line = QtWidgets.QHBoxLayout()
        line.addLayout(labelled("From across", self.smallest))
        line.addLayout(labelled("To across", self.largest))
        line.addLayout(labelled("Past the edge", self.past))
        inner.addLayout(line)
        self.root.addWidget(box)
        self.finish()

    def chosen(self) -> List[int]:
        return [self.views.item(i).data(QtCore.Qt.UserRole)
                for i in range(self.views.count())
                if self.views.item(i).checkState() == QtCore.Qt.Checked]

    def options(self) -> Dict[str, Any]:
        out = {"holes": self.holes.isChecked(),
               "sides": self.sides.isChecked(),
               "rings": self.rings.isChecked() and self.holes.isChecked(),
               "smallest": self.smallest.value(),
               "largest": self.largest.value(), "past": self.past.value()}
        CentrelinesDialog.KEPT = dict(out)
        return out


class BreakForm(DrawForm):
    """Inventor's Break: which way it runs and the gap it leaves, there
    while the band is clicked on the view."""

    def __init__(self, tool) -> None:
        super().__init__(tool.controller.host, "Break",
                         "Click the view where the part to leave out "
                         "starts, then where it ends", "dv_break")
        self.tool = tool
        self.setWindowFlags(QtCore.Qt.Tool | QtCore.Qt.WindowTitleHint
                            | QtCore.Qt.WindowCloseButtonHint)
        self.setAttribute(QtCore.Qt.WA_ShowWithoutActivating)
        top = QtWidgets.QHBoxLayout()
        self.root.addLayout(top)
        box, inner = group("Orientation")
        self.across = self._way(0, "Horizontal: shorter across the page")
        self.up = self._way(1, "Vertical: shorter up the page")
        self._both = QtWidgets.QButtonGroup(self)
        self._both.setExclusive(False)
        for b, other in ((self.across, self.up), (self.up, self.across)):
            self._both.addButton(b)
            b.clicked.connect(lambda on, o=other: o.setChecked(False))
        inner.addLayout(row(self.across, self.up))
        top.addWidget(box)
        box, inner = group("Display")
        self.gap = QtWidgets.QDoubleSpinBox()
        self.gap.setRange(1.0, 50.0)
        self.gap.setSuffix(" mm")
        self.gap.setValue(dwg.BREAK_GAP)
        self.symbols = QtWidgets.QSpinBox()
        self.symbols.setRange(1, 3)
        self.symbols.setToolTip("How many zigzags the break line has")
        pair = QtWidgets.QHBoxLayout()
        pair.addLayout(labelled("Gap", self.gap))
        pair.addLayout(labelled("Symbols", self.symbols))
        inner.addLayout(pair)
        top.addWidget(box)
        self.finish()
        # each break is made by its second click: OK is when there are
        # enough of them
        self.root.setSizeConstraint(QtWidgets.QLayout.SetFixedSize)

    @staticmethod
    def _way(axis: int, tip: str) -> QtWidgets.QToolButton:
        def draw(p):
            if axis:
                p.translate(30, 0)
                p.rotate(90)
            for x, w in ((4, 8), (18, 8)):
                p.drawRect(QtCore.QRectF(x, 8, w, 14))
            p.drawPolyline([QtCore.QPointF(*q) for q in (
                (15, 4), (15, 12), (13, 14), (17, 17), (15, 19),
                (15, 27))])
        b = picture_button("", tip)
        b.setIcon(drawn_icon(draw))
        b.setIconSize(QtCore.QSize(30, 30))
        b.setFixedSize(38, 38)
        return b

    def axis(self) -> Optional[int]:
        """The way asked for, or None to go by how the band is drawn."""
        return 0 if self.across.isChecked() else \
            1 if self.up.isChecked() else None

    def accept(self) -> None:
        self.tool.controller.end_placement()

    def reject(self) -> None:
        self.tool.controller.end_placement()


# ---------------------------------------------------------------- tables

class PartsListDialog(DrawForm):
    """Inventor's Parts List: the view it lists, how deep it counts and how
    it wraps; and for one already there its columns and its look."""

    def __init__(self, parent, table, views: Sequence = (),
                 placing: bool = False) -> None:
        super().__init__(parent, "Parts List",
                         "OK, then click where the list goes" if placing
                         else "What the list counts, shows and looks like",
                         "parts_list")
        self.table = table
        self.placing = placing
        self.setMinimumWidth(350)
        self.source = QtWidgets.QComboBox()
        for v in views:
            self.source.addItem(v.label, v.id)
        self.source.setCurrentIndex(max(0, self.source.findData(table.view)))
        # what it counts on the left, how it looks on the right
        halves = QtWidgets.QHBoxLayout()
        halves.setSpacing(16)
        left, right = QtWidgets.QVBoxLayout(), QtWidgets.QVBoxLayout()
        halves.addLayout(left, 1)
        halves.addLayout(right, 0 if placing else 1)
        self.root.addLayout(halves)
        if views:
            box, inner = group("Source")
            inner.addLayout(labelled("View", self.source))
            left.addWidget(box)

        box, inner = group("What it lists")
        self.recurse = QtWidgets.QComboBox()
        self.recurse.addItem("Structured", False)
        self.recurse.addItem("Parts Only", True)
        self.recurse.setToolTip(
            "Structured, a sub-assembly is one line; Parts Only, its parts "
            "are listed instead of it")
        self.recurse.setCurrentIndex(1 if table.recurse else 0)
        inner.addLayout(labelled("Parts", self.recurse))
        left.addWidget(box)

        box, inner = group("Wrapping")
        self.wrap = QtWidgets.QCheckBox("Wrap a long list into columns")
        self.wrap_rows = QtWidgets.QSpinBox()
        self.wrap_rows.setRange(2, 200)
        self.wrap.setChecked(table.wrap_rows > 0)
        self.wrap_rows.setValue(table.wrap_rows or 10)
        self.wrap_rows.setEnabled(table.wrap_rows > 0)
        self.wrap.toggled.connect(self.wrap_rows.setEnabled)
        inner.addWidget(self.wrap)
        inner.addLayout(row("Rows in a column", self.wrap_rows))
        left.addWidget(box)

        look, inner = group("Appearance")
        form = QtWidgets.QFormLayout()
        self.corner = QtWidgets.QComboBox()
        for key, label in (("bottom-right", "Bottom right"),
                           ("bottom-left", "Bottom left"),
                           ("top-right", "Top right"),
                           ("top-left", "Top left")):
            self.corner.addItem(label, key)
        self.corner.setCurrentIndex(max(0, self.corner.findData(
            table.corner)))
        form.addRow("Placed by its", self.corner)
        self.title = QtWidgets.QLineEdit(table.title)
        self.title.setPlaceholderText("None")
        form.addRow("Title", self.title)
        self.row_height = QtWidgets.QDoubleSpinBox()
        self.row_height.setRange(4.0, 25.0)
        self.row_height.setSuffix(" mm")
        self.row_height.setValue(table.row_height)
        form.addRow("Row height", self.row_height)
        self.text_height = QtWidgets.QDoubleSpinBox()
        self.text_height.setRange(1.5, 10.0)
        self.text_height.setSuffix(" mm")
        self.text_height.setValue(table.text_height)
        form.addRow("Text height", self.text_height)
        inner.addLayout(form)
        self.heading = QtWidgets.QCheckBox("Show the column headings")
        self.heading.setChecked(table.heading)
        self.below = QtWidgets.QCheckBox("Under the rows")
        self.below.setChecked(table.heading_below)
        self.below.setEnabled(table.heading)
        self.heading.toggled.connect(self.below.setEnabled)
        inner.addLayout(row(self.heading, self.below))
        self.auto_width = QtWidgets.QCheckBox(
            "Columns as wide as what is in them")
        self.auto_width.setChecked(table.auto_width)
        inner.addWidget(self.auto_width)
        right.addWidget(look)

        cols, inner = group("Columns")
        self.columns = QtWidgets.QListWidget()
        self.columns.setMinimumHeight(140)
        self.columns.setDragDropMode(
            QtWidgets.QAbstractItemView.InternalMove)
        self.columns.setToolTip("Tick what it shows; drag to put them in "
                                "order")
        # then every custom property the listed parts carry, so a Vendor
        # typed into a part's Properties can become a column here
        choices = list(bom.COLUMNS.items())
        names = bom.property_names(table.rows)
        names += [c[len(bom.PROP):] for c in table.columns
                  if c.startswith(bom.PROP)
                  and c[len(bom.PROP):] not in names]
        for name in names:
            key = bom.PROP + name
            if any(key == k for k, _ in choices):
                continue
            # the fixed ones already have a column of their own
            if name in ("PartNumber", "Description", "Part Number"):
                continue
            choices.append((key, bom.heading(key)))
        # the ones it shows first, in the order it shows them
        at = {c: n for n, c in enumerate(table.columns)}
        choices.sort(key=lambda c: at.get(c[0], len(at)))
        self.titles = dict(table.titles)
        self.widths = dict(table.widths)
        for key, label in choices:
            item = QtWidgets.QListWidgetItem(self.titles.get(key) or label)
            item.setData(QtCore.Qt.UserRole, key)
            item.setFlags(item.flags() | QtCore.Qt.ItemIsUserCheckable)
            item.setCheckState(QtCore.Qt.Checked if key in table.columns
                               else QtCore.Qt.Unchecked)
            self.columns.addItem(item)
        inner.addWidget(self.columns)
        self.called, self.wide = QtWidgets.QLineEdit(), \
            QtWidgets.QDoubleSpinBox()
        self.called.setAccessibleName("What the column is called")
        self.wide.setRange(0.0, 300.0)
        self.wide.setSuffix(" mm")
        self.wide.setSpecialValueText("As needed")
        self.wide.setAccessibleName("How wide the column is")
        one = QtWidgets.QHBoxLayout()
        one.addLayout(labelled("Called", self.called), 1)
        one.addLayout(labelled("Width", self.wide))
        inner.addLayout(one)
        self.columns.currentItemChanged.connect(self._column)
        self.called.textEdited.connect(self._rename)
        self.wide.valueChanged.connect(self._widen)
        self.columns.setCurrentRow(0)
        left.addWidget(cols, 1)
        order, inner = group("Order")
        self.sort = QtWidgets.QComboBox()
        self.sort.addItem("As the assembly has them", "")
        for key, label in choices:
            self.sort.addItem(label, key)
        self.sort.setCurrentIndex(max(0, self.sort.findData(table.sort)))
        self.descending = QtWidgets.QCheckBox("Last first")
        self.descending.setChecked(table.descending)
        self.renumber = QtWidgets.QCheckBox("Number the items afresh")
        self.renumber.setChecked(table.renumber)
        self.renumber.setToolTip("The balloons follow")
        inner.addWidget(self.sort)
        inner.addLayout(row(self.descending, self.renumber))
        for box in (self.descending, self.renumber):
            box.setEnabled(bool(table.sort))
            self.sort.currentIndexChanged.connect(
                lambda _i, b=box: b.setEnabled(bool(self.sort.currentData())))
        right.addWidget(order)
        right.addStretch(1)
        left.addStretch(0)
        order.setVisible(not placing)
        # its columns and its look are asked of a list that is there
        look.setVisible(not placing)
        cols.setVisible(not placing)
        self.finish(does="Place list" if placing else "")

    def _column(self, item, _was=None) -> None:
        key = item.data(QtCore.Qt.UserRole) if item is not None else ""
        self.called.setText(item.text() if item is not None else "")
        self.wide.blockSignals(True)
        self.wide.setValue(float(self.widths.get(key, 0.0)))
        self.wide.blockSignals(False)

    def _rename(self, text: str) -> None:
        item = self.columns.currentItem()
        if item is None:
            return
        key, text = item.data(QtCore.Qt.UserRole), text.strip()
        self.titles.pop(key, None)
        if text and text != bom.heading(key):
            self.titles[key] = text
        item.setText(text or bom.heading(key))

    def _widen(self, wide: float) -> None:
        item = self.columns.currentItem()
        if item is not None:
            self.widths.pop(item.data(QtCore.Qt.UserRole), None)
            if wide > 0:
                self.widths[item.data(QtCore.Qt.UserRole)] = wide

    def apply(self) -> None:
        table = self.table
        table.title = self.title.text().strip()
        table.titles, table.widths = dict(self.titles), dict(self.widths)
        table.heading_below = self.below.isChecked()
        table.sort = self.sort.currentData() or ""
        table.descending = self.descending.isChecked()
        table.renumber = self.renumber.isChecked()
        if self.source.count():
            table.view = self.source.currentData()
        table.corner = self.corner.currentData() or table.corner
        table.row_height = self.row_height.value()
        table.text_height = self.text_height.value()
        table.heading = self.heading.isChecked()
        table.recurse = bool(self.recurse.currentData())
        table.auto_width = self.auto_width.isChecked()
        table.wrap_rows = self.wrap_rows.value() if self.wrap.isChecked() \
            else 0
        chosen = []
        for i in range(self.columns.count()):
            item = self.columns.item(i)
            if item.checkState() == QtCore.Qt.Checked:
                chosen.append(item.data(QtCore.Qt.UserRole))
        # a table with no columns is a rectangle, which helps nobody
        table.columns = chosen or list(bom.DEFAULT_COLUMNS)


class TableDialog(DrawForm):
    """A table of anything: cells to type into, or to paste into from a
    spreadsheet, the first line of them its headings."""

    def __init__(self, parent, table=None) -> None:
        super().__init__(parent, "Table",
                         "Type into it, paste cells from a spreadsheet, or "
                         "open a CSV file" + (
                             "" if table is not None else
                             ". OK, then click where it goes"),
                         "general_table")
        self.setMinimumWidth(560)
        self.title = QtWidgets.QLineEdit(table.title if table else "")
        self.title.setPlaceholderText("None")
        self.root.addLayout(labelled("Title", self.title))
        self.grid = QtWidgets.QTableWidget(0, 0)
        self.grid.setMinimumHeight(230)
        self.grid.horizontalHeader().hide()
        self.grid.installEventFilter(self)
        self.root.addWidget(self.grid, 1)
        line = QtWidgets.QHBoxLayout()
        for name, does in (("Add row", self.add_row),
                           ("Add column", self.add_column),
                           ("Take row out", self.drop_row),
                           ("Take column out", self.drop_column)):
            b = QtWidgets.QPushButton(name)
            b.setAutoDefault(False)
            b.clicked.connect(lambda _=False, d=does: d())
            line.addWidget(b)
        line.addStretch(1)
        b = QtWidgets.QPushButton("Open CSV...")
        b.setAutoDefault(False)
        b.clicked.connect(lambda _=False: self.open_csv())
        line.addWidget(b)
        self.root.addLayout(line)
        self.row_height = QtWidgets.QDoubleSpinBox()
        self.row_height.setRange(4.0, 25.0)
        self.row_height.setSuffix(" mm")
        self.row_height.setValue(table.row_height if table else 7.0)
        self.text_height = QtWidgets.QDoubleSpinBox()
        self.text_height.setRange(1.5, 10.0)
        self.text_height.setSuffix(" mm")
        self.text_height.setValue(table.text_height if table else 3.0)
        pair = QtWidgets.QHBoxLayout()
        pair.addLayout(labelled("Row height", self.row_height))
        pair.addLayout(labelled("Text height", self.text_height))
        pair.addStretch(1)
        self.root.addLayout(pair)
        if table is None:
            self.set_cells([[""] * 3 for _ in range(4)])
        else:
            cells = table.cells()
            self.set_cells(cells if table.heading
                           else [[""] * len(table.columns)] + cells)
        self.finish()

    MOST = 400

    def set_cells(self, cells: Sequence[Sequence[str]]) -> None:
        """Everything in it, the headings first."""
        cells = [list(r) for r in cells][:self.MOST + 1] or [[""]]
        wide = min(60, max(1, max(len(r) for r in cells)))
        self.grid.setRowCount(max(2, len(cells)))
        self.grid.setColumnCount(wide)
        self.grid.clearContents()
        for r, line in enumerate(cells):
            for c, text in enumerate(line[:wide]):
                self._set(r, c, text)
        self._name_rows()

    def _set(self, r: int, c: int, text) -> None:
        item = QtWidgets.QTableWidgetItem(" ".join(str(text).split()))
        if r == 0:
            font = item.font()
            font.setBold(True)
            item.setFont(font)
        self.grid.setItem(r, c, item)

    def _name_rows(self) -> None:
        self.grid.setVerticalHeaderLabels(["Headings"] + [
            str(n) for n in range(1, self.grid.rowCount())])

    def cells(self) -> List[List[str]]:
        def said(r, c):
            item = self.grid.item(r, c)
            return " ".join(item.text().split()) if item else ""
        return [[said(r, c) for c in range(self.grid.columnCount())]
                for r in range(self.grid.rowCount())]

    def add_row(self) -> None:
        if self.grid.rowCount() <= self.MOST:
            self.grid.insertRow(max(1, self.grid.currentRow() + 1)
                                if self.grid.currentRow() >= 0
                                else self.grid.rowCount())
            self._name_rows()

    def add_column(self) -> None:
        if self.grid.columnCount() < 60:
            self.grid.insertColumn(
                self.grid.currentColumn() + 1
                if self.grid.currentColumn() >= 0
                else self.grid.columnCount())

    def drop_row(self) -> None:
        at = self.grid.currentRow()
        if self.grid.rowCount() > 2:
            # the headings' own line stays
            self.grid.removeRow(at if at > 0 else self.grid.rowCount() - 1)
            self._name_rows()

    def drop_column(self) -> None:
        at = self.grid.currentColumn()
        if self.grid.columnCount() > 1:
            self.grid.removeColumn(at if at >= 0
                                   else self.grid.columnCount() - 1)

    def paste(self, text: str) -> None:
        """Cells from a spreadsheet, put in from where the cursor is."""
        lines = [r.split("\t") for r in
                 text.replace("\r\n", "\n").rstrip("\n").split("\n")]
        r0 = max(0, self.grid.currentRow())
        c0 = max(0, self.grid.currentColumn())
        self.grid.setRowCount(min(self.MOST + 1, max(
            self.grid.rowCount(), r0 + len(lines))))
        self.grid.setColumnCount(min(60, max(
            self.grid.columnCount(), c0 + max(len(r) for r in lines))))
        for r, line in enumerate(lines):
            for c, cell in enumerate(line):
                if r0 + r < self.grid.rowCount() \
                        and c0 + c < self.grid.columnCount():
                    self._set(r0 + r, c0 + c, cell)
        self._name_rows()

    def eventFilter(self, target, event) -> bool:
        if target is self.grid and event.type() == QtCore.QEvent.KeyPress:
            if event.matches(QtGui.QKeySequence.Paste):
                text = QtWidgets.QApplication.clipboard().text()
                if text:
                    self.paste(text)
                return True
            if event.key() == QtCore.Qt.Key_Delete:
                for item in self.grid.selectedItems():
                    item.setText("")
                return True
        return super().eventFilter(target, event)

    def open_csv(self, path: str = "") -> None:
        if not path:
            path, _kind = QtWidgets.QFileDialog.getOpenFileName(
                self, "Open CSV", "", "Tables (*.csv *.tsv *.txt)")
        if path:
            try:
                self.set_cells(read_cells(path))
            except (OSError, ValueError) as exc:
                QtWidgets.QMessageBox.warning(
                    self, "Open CSV", "It could not be read: %s" % exc)

    def made(self):
        """The table it says, nowhere yet; empty lines at the end and
        columns with nothing in them left out."""
        cells = self.cells()
        while len(cells) > 1 and not any(cells[-1]):
            cells.pop()
        keep = [c for c in range(len(cells[0])) if any(r[c] for r in cells)]
        cells = [[r[c] for c in keep] for r in cells]
        return dwg.PartsList.of_cells(
            cells[0], cells[1:], title=self.title.text().strip(),
            row_height=self.row_height.value(),
            text_height=self.text_height.value())

    def apply(self, table) -> None:
        """What it says, put into a table that is there."""
        new = self.made()
        for name in ("title", "titles", "columns", "rows", "heading",
                     "row_height", "text_height"):
            setattr(table, name, getattr(new, name))


def read_cells(path: str) -> List[List[str]]:
    """A CSV or tab separated file's cells, whatever it is written with."""
    import csv
    with open(path, "rb") as fh:
        raw = fh.read(4_000_000)
    for coding in ("utf-8-sig", "utf-16" if raw[:2] in (
            b"\xff\xfe", b"\xfe\xff") else "utf-8", "cp1252", "latin-1"):
        try:
            text = raw.decode(coding)
            break
        except UnicodeDecodeError:
            continue
    first = text.partition("\n")[0]
    split = max((";", "\t", ","), key=first.count)
    return [r for r in csv.reader(text.splitlines(), delimiter=split)]


class SymbolsDialog(DrawForm):
    """Symbols of one's own: the ones kept, to stamp on the sheet, and a
    sketch on the sheet to make another of."""

    def __init__(self, parent, sketches=(), used=None) -> None:
        super().__init__(parent, "My Symbols",
                         "Pick one, then click where it goes. To make one, "
                         "draw it with Start Sketch and keep it here",
                         "own_symbol")
        self.sketches = list(sketches)
        # the drawing's own, for one this computer has not kept
        self.used = dict(used or {})
        self.list = QtWidgets.QListWidget()
        self.list.setViewMode(QtWidgets.QListView.IconMode)
        self.list.setIconSize(QtCore.QSize(72, 72))
        self.list.setGridSize(QtCore.QSize(108, 104))
        self.list.setResizeMode(QtWidgets.QListView.Adjust)
        self.list.setMovement(QtWidgets.QListView.Static)
        self.list.setMinimumSize(460, 230)
        self.list.itemDoubleClicked.connect(lambda _i: self.accept())
        self.root.addWidget(self.list, 1)
        self.none = QtWidgets.QLabel("None kept yet.")
        self.none.setProperty("hint", True)
        self.root.addWidget(self.none)
        line = QtWidgets.QHBoxLayout()
        self.leader = QtWidgets.QCheckBox("With an arrow to what it is about")
        self.grow = QtWidgets.QSpinBox()
        self.grow.setRange(10, 1000)
        self.grow.setSingleStep(10)
        self.grow.setValue(100)
        self.grow.setSuffix(" %")
        line.addWidget(self.leader)
        line.addStretch(1)
        line.addWidget(QtWidgets.QLabel("Size"))
        line.addWidget(self.grow)
        self.root.addLayout(line)
        box, inner = group("Keep a sketch as a symbol")
        self.source = QtWidgets.QComboBox()
        for item in self.sketches:
            self.source.addItem(item.name, item.id)
        self.name = QtWidgets.QLineEdit()
        self.name.setPlaceholderText("What it is called")
        self.keep_btn = QtWidgets.QPushButton("Keep")
        self.keep_btn.setAutoDefault(False)
        self.keep_btn.clicked.connect(lambda _=False: self.keep())
        self.forget_btn = QtWidgets.QPushButton("Forget the one picked")
        self.forget_btn.setAutoDefault(False)
        self.forget_btn.clicked.connect(lambda _=False: self.forget())
        line = QtWidgets.QHBoxLayout()
        line.addWidget(self.source)
        line.addWidget(self.name, 1)
        line.addWidget(self.keep_btn)
        line.addWidget(self.forget_btn)
        inner.addLayout(line)
        self.said = QtWidgets.QLabel(
            "" if self.sketches else "This sheet has no sketch yet.")
        self.said.setProperty("hint", True)
        self.said.setWordWrap(True)
        inner.addWidget(self.said)
        for widget in (self.source, self.name, self.keep_btn):
            widget.setEnabled(bool(self.sketches))
        self.root.addWidget(box)
        self.finish(does="Place it")
        self.list.currentItemChanged.connect(lambda _a, _b: self._ready())
        self.fill()

    def all(self) -> Dict[str, Dict[str, Any]]:
        from ..core import symbols
        return {**self.used, **symbols.kept()}

    def fill(self, pick: str = "") -> None:
        self.list.clear()
        held = self.all()
        for name in sorted(held, key=str.lower):
            item = QtWidgets.QListWidgetItem(symbol_icon(held[name]), name)
            item.setToolTip(name)
            self.list.addItem(item)
            if name == pick:
                self.list.setCurrentItem(item)
        if self.list.count() and self.list.currentItem() is None:
            self.list.setCurrentRow(0)
        self.none.setVisible(not held)
        self._ready()

    def _ready(self) -> None:
        from ..core import symbols
        name = self.chosen()
        self.ok.setEnabled(bool(name))
        self.forget_btn.setEnabled(name in symbols.kept())

    def chosen(self) -> str:
        item = self.list.currentItem()
        return item.text() if item is not None else ""

    def keep(self) -> None:
        from ..core import symbols
        source = next((s for s in self.sketches
                       if s.id == self.source.currentData()), None)
        name = " ".join(self.name.text().split())
        if source is None or not name:
            self.said.setText("Give it a name first.")
            self.name.setFocus()
            return
        try:
            name = symbols.keep(name, symbols.of_drawn(*source.drawn()))
        except (ValueError, OSError) as exc:
            self.said.setText("It was not kept: %s." % exc)
            return
        self.said.setText("Kept." + (
            " Its pictures are left out: a symbol is lines and text."
            if source.pictures() else ""))
        self.name.clear()
        self.fill(name)

    def forget(self) -> None:
        from ..core import symbols
        name = self.chosen()
        try:
            symbols.forget(name)
        except OSError as exc:
            self.said.setText("It could not be forgotten: %s." % exc)
            return
        self.said.setText("Forgotten. Drawings that have it keep theirs.")
        self.fill()


def symbol_icon(symbol: Dict[str, Any], side: int = 72) -> QtGui.QIcon:
    """What a symbol looks like, to fit a square."""
    from . import sheetpaint
    px = QtGui.QPixmap(side * 2, side * 2)
    px.setDevicePixelRatio(2.0)
    px.fill(QtGui.QColor("#ffffff"))
    painter = QtGui.QPainter(px)
    painter.setRenderHint(QtGui.QPainter.Antialiasing)
    most = max(max(symbol["size"]), 1.0) * 1.2
    sheetpaint.paint_symbol(painter, sheetpaint.exact(most, side / most),
                            symbol, most / 2.0, most / 2.0,
                            dwg.Style("Symbol", most / side * 1.4))
    painter.end()
    return QtGui.QIcon(px)


class RevisionTableDialog(DrawForm):
    """Inventor's Revision Table: letters or numbers, and the first one.
    The rows are the drawing's, so every sheet's table shows the same."""

    def __init__(self, parent, current: str = "") -> None:
        super().__init__(parent, "Revision Table",
                         "OK, then click where the table goes. Double-click "
                         "it later to add revisions.", "revision_table")
        box, inner = group("Revision Index")
        self.alpha = QtWidgets.QRadioButton("Alpha")
        self.numeric = QtWidgets.QRadioButton("Numeric")
        self.start = QtWidgets.QLineEdit(current or "A")
        self.start.setMaximumWidth(70)
        (self.numeric if (current or "").strip().isdigit()
         else self.alpha).setChecked(True)
        ways = QtWidgets.QVBoxLayout()
        ways.addWidget(self.alpha)
        ways.addWidget(self.numeric)
        line = QtWidgets.QHBoxLayout()
        line.addLayout(ways)
        line.addSpacing(20)
        line.addLayout(labelled("Start Value", self.start))
        line.addStretch(1)
        inner.addLayout(line)
        self.root.addWidget(box)
        self.finish()
        self.alpha.toggled.connect(self._kind)

    def _kind(self, alpha: bool) -> None:
        if self.start.text().strip().isdigit() == alpha:
            self.start.setText("A" if alpha else "1")

    def first(self) -> str:
        return self.start.text().strip() or (
            "A" if self.alpha.isChecked() else "1")


class TablePlacer:
    """A table just made, carried by the cursor until a click puts it down.
    It sticks to the border, the title block and the other tables on the
    way; Esc takes it off again."""

    def __init__(self, controller, sheet, table, said: str) -> None:
        self.controller, self.sheet, self.table = controller, sheet, table
        self._said = said
        self._guides: List = []
        self._down = False
        host = controller.host
        host.status_message.setStyleSheet("")
        host.status_message.setText("Click where the table goes. Esc leaves "
                                    "it out.")

    def move(self, point, device, held: bool) -> None:
        self.table.x, self.table.y = float(point[0]), float(point[1])
        canvas = self.controller.canvas
        self._guides = canvas._snap_table(self.sheet, self.table)
        canvas.keep_on_sheet(self.sheet, self.table)
        canvas.update()

    def press(self, point, device) -> None:
        self.move(point, device, False)
        self._down = True
        self.controller.document.modified = True
        self.controller.host.status_message.setText(self._said)
        self.controller.end_placement()
        self.controller.host.update_title()

    def release(self, point, device) -> None:
        pass

    def right_click(self, point, device) -> bool:
        return self.escape()

    def escape(self) -> bool:
        if not self._down:
            self._down = True
            self.controller.end_placement()
            self.controller.host.undo()
        return True

    def cursor_shape(self, point, device):
        return QtCore.Qt.CrossCursor

    def paint(self, painter, layout) -> None:
        painter.save()
        painter.setPen(QtGui.QPen(QtGui.QColor("#e08a1e"), 1.0,
                                  QtCore.Qt.DashLine))
        for a, b in self._guides or []:
            painter.drawLine(QtCore.QPointF(*layout.to_device(*a)),
                             QtCore.QPointF(*layout.to_device(*b)))
        painter.restore()

    def close(self) -> None:
        pass
