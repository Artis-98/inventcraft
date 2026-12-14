"""Searchable, scrollable font list with a live preview of the user's text.

Used by both SketchTextDialog (part sketches, emboss, title blocks) and
FormatTextDialog (drawing notes) so picking a font shows how the actual
text looks in every installed scalable font.
"""

import re
from typing import List, Optional

from PySide6 import QtCore, QtGui, QtWidgets

DEFAULT_PREVIEW = "Sample AaBbCc 123"
_FOUNDRY_RE = re.compile(r"\s*\[[^\]]*\]$")


def clean_family(name: str) -> str:
    """Strip Qt/fontconfig foundry brackets such as 'Nimbus Sans [urw]'.

    On Linux, QFontDatabase.families() appends a [foundry] tag to many
    families and lists duplicates per foundry.  OpenCASCADE's Font_FontMgr
    does not recognise those brackets, and users expect one clean entry per
    family.
    """
    return _FOUNDRY_RE.sub("", (name or "").strip())


def scalable_families() -> List[str]:
    """Installed scalable font families, deduplicated and sorted."""
    raw = QtGui.QFontDatabase.families()
    seen: dict[str, str] = {}
    for entry in raw:
        if not QtGui.QFontDatabase.isScalable(entry):
            continue
        clean = clean_family(entry)
        if clean and clean.lower() not in seen:
            seen[clean.lower()] = clean
    if not seen:
        # Headless or minimal font configs occasionally report no scalable
        # flag; fall back to every family rather than showing an empty list.
        for entry in raw:
            clean = clean_family(entry)
            if clean and clean.lower() not in seen:
                seen[clean.lower()] = clean
    return sorted(seen.values(), key=str.lower)


class _FontListModel(QtCore.QAbstractListModel):
    """Lightweight filterable list of font family names."""

    def __init__(self, families: List[str], parent=None) -> None:
        super().__init__(parent)
        self._all: List[str] = list(families)
        self._visible: List[str] = list(families)

    def rowCount(self, parent=QtCore.QModelIndex()) -> int:
        if parent.isValid():
            return 0
        return len(self._visible)

    def data(self, index: QtCore.QModelIndex,
             role: int = QtCore.Qt.DisplayRole):
        if not index.isValid():
            return None
        row = index.row()
        if row < 0 or row >= len(self._visible):
            return None
        if role == QtCore.Qt.DisplayRole:
            return self._visible[row]
        return None

    def total_count(self) -> int:
        return len(self._all)

    def set_filter(self, query: str) -> None:
        needle = (query or "").strip().lower()
        self.beginResetModel()
        if not needle:
            self._visible = list(self._all)
        else:
            self._visible = [f for f in self._all if needle in f.lower()]
        self.endResetModel()

    def index_of(self, family: str) -> int:
        target = clean_family(family).lower()
        for i, name in enumerate(self._visible):
            if name.lower() == target:
                return i
        return -1


class _FontPreviewDelegate(QtWidgets.QStyledItemDelegate):
    """Paints each row with the family name and a live preview in that font.

    Virtualized painting avoids constructing hundreds of child widgets, so
    scrolling stays smooth even with hundreds of installed fonts.
    """

    ROW_HEIGHT = 50
    PAD_X = 10
    PAD_Y = 5

    def __init__(self, picker: "FontPicker", parent=None) -> None:
        super().__init__(parent)
        self._picker = picker

    def sizeHint(self, option: QtWidgets.QStyleOptionViewItem,
                 index: QtCore.QModelIndex) -> QtCore.QSize:
        return QtCore.QSize(option.rect.width(), self.ROW_HEIGHT)

    def paint(self, painter: QtGui.QPainter,
              option: QtWidgets.QStyleOptionViewItem,
              index: QtCore.QModelIndex) -> None:
        family = index.data(QtCore.Qt.DisplayRole)
        if not family:
            return

        painter.save()
        opt = QtWidgets.QStyleOptionViewItem(option)
        self.initStyleOption(opt, index)
        opt.text = ""
        style = opt.widget.style() if opt.widget else QtWidgets.QApplication.style()
        style.drawPrimitive(QtWidgets.QStyle.PE_PanelItemViewItem, opt,
                            painter, opt.widget)

        selected = bool(opt.state & QtWidgets.QStyle.State_Selected)
        palette = opt.palette
        rect = opt.rect.adjusted(self.PAD_X, self.PAD_Y,
                                 -self.PAD_X, -self.PAD_Y)

        # Family name on top in the UI font
        label_font = QtGui.QFont(opt.font)
        label_font.setPointSizeF(max(8.0, label_font.pointSizeF() - 1.5))
        label_font.setBold(False)
        label_font.setItalic(False)
        painter.setFont(label_font)
        label_color = (palette.color(QtGui.QPalette.HighlightedText)
                       if selected
                       else palette.color(QtGui.QPalette.PlaceholderText))
        painter.setPen(label_color)
        label_metrics = QtGui.QFontMetrics(label_font)
        label_h = label_metrics.height()
        label_rect = QtCore.QRect(rect.left(), rect.top(),
                                  rect.width(), label_h)
        painter.drawText(
            label_rect,
            QtCore.Qt.AlignLeft | QtCore.Qt.AlignVCenter,
            label_metrics.elidedText(family, QtCore.Qt.ElideRight,
                                     label_rect.width()),
        )

        # Live preview of the user's text in this row's font
        preview_font = QtGui.QFont(family)
        preview_font.setPointSize(13)
        preview_font.setBold(self._picker.preview_bold())
        preview_font.setItalic(self._picker.preview_italic())
        painter.setFont(preview_font)
        text_color = (palette.color(QtGui.QPalette.HighlightedText)
                      if selected
                      else palette.color(QtGui.QPalette.Text))
        painter.setPen(text_color)
        preview_rect = QtCore.QRect(
            rect.left(), label_rect.bottom() + 2,
            rect.width(), max(14, rect.bottom() - label_rect.bottom() - 2),
        )
        preview_metrics = QtGui.QFontMetrics(preview_font)
        painter.drawText(
            preview_rect,
            QtCore.Qt.AlignLeft | QtCore.Qt.AlignVCenter,
            preview_metrics.elidedText(self._picker.preview_text(),
                                       QtCore.Qt.ElideRight,
                                       preview_rect.width()),
        )

        # Subtle row separator
        sep_color = palette.color(QtGui.QPalette.Mid)
        sep_color.setAlpha(60)
        painter.setPen(sep_color)
        painter.drawLine(opt.rect.bottomLeft(), opt.rect.bottomRight())
        painter.restore()


class FontPicker(QtWidgets.QWidget):
    """Searchable, scrollable font selector with live text preview."""

    currentFontChanged = QtCore.Signal(QtGui.QFont)

    def __init__(self, initial_font: str = "Arial",
                 preview_text: str = "",
                 bold: bool = False,
                 italic: bool = False,
                 parent=None) -> None:
        super().__init__(parent)
        self._preview_text = self._normalize_preview(preview_text)
        self._bold = bool(bold)
        self._italic = bool(italic)
        self._families = scalable_families()
        self._family = self._families[0] if self._families else clean_family(initial_font) or "Arial"

        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)

        header = QtWidgets.QHBoxLayout()
        header.setContentsMargins(0, 0, 0, 0)
        self.search = QtWidgets.QLineEdit(self)
        self.search.setPlaceholderText("Search fonts...")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self._on_filter)
        header.addWidget(self.search, 1)

        self._count = QtWidgets.QLabel(self)
        self._count.setProperty("hint", True)
        header.addWidget(self._count)
        layout.addLayout(header)

        self._model = _FontListModel(self._families, self)
        self.list = QtWidgets.QListView(self)
        self.list.setModel(self._model)
        self.list.setItemDelegate(_FontPreviewDelegate(self, self.list))
        self.list.setUniformItemSizes(True)
        self.list.setVerticalScrollMode(QtWidgets.QAbstractItemView.ScrollPerPixel)
        self.list.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarAlwaysOff)
        self.list.setSelectionMode(QtWidgets.QAbstractItemView.SingleSelection)
        self.list.setEditTriggers(QtWidgets.QAbstractItemView.NoEditTriggers)
        self.list.setMinimumHeight(180)
        self.list.selectionModel().currentChanged.connect(self._on_current_changed)
        layout.addWidget(self.list, 1)

        self._update_count()
        self.set_family(initial_font)

    @staticmethod
    def _normalize_preview(text: str) -> str:
        for line in (text or "").splitlines():
            stripped = line.strip()
            if stripped:
                return stripped
        return DEFAULT_PREVIEW

    def current_family(self) -> str:
        return self._family

    def currentFont(self) -> QtGui.QFont:
        return QtGui.QFont(self._family)

    def setCurrentFont(self, font: QtGui.QFont) -> None:
        self.set_family(font.family())

    def set_family(self, family: str) -> None:
        cleaned = clean_family(family)
        row = self._model.index_of(cleaned)
        if row < 0 and cleaned:
            # Resolve platform aliases (e.g. "Arial" on Linux -> "Nimbus Sans")
            # so opening a dialog with the default font lands on a real row.
            resolved = clean_family(QtGui.QFontInfo(QtGui.QFont(cleaned)).family())
            row = self._model.index_of(resolved)
        if row >= 0:
            idx = self._model.index(row, 0)
            self._family = self._model.data(idx, QtCore.Qt.DisplayRole)
            self.list.setCurrentIndex(idx)
            self.list.scrollTo(idx, QtWidgets.QAbstractItemView.PositionAtCenter)
        elif cleaned:
            self._family = cleaned

    def preview_text(self) -> str:
        return self._preview_text

    def set_preview_text(self, text: str) -> None:
        normalized = self._normalize_preview(text)
        if normalized != self._preview_text:
            self._preview_text = normalized
            self.list.viewport().update()

    def preview_bold(self) -> bool:
        return self._bold

    def preview_italic(self) -> bool:
        return self._italic

    def set_preview_style(self, bold: bool, italic: bool) -> None:
        bold = bool(bold)
        italic = bool(italic)
        if bold != self._bold or italic != self._italic:
            self._bold = bold
            self._italic = italic
            self.list.viewport().update()

    def _on_filter(self, query: str) -> None:
        self._model.set_filter(query)
        self._update_count()
        row = self._model.index_of(self._family)
        if row >= 0:
            idx = self._model.index(row, 0)
            self.list.selectionModel().blockSignals(True)
            self.list.setCurrentIndex(idx)
            self.list.selectionModel().blockSignals(False)

    def _on_current_changed(self, current: QtCore.QModelIndex,
                            _previous: QtCore.QModelIndex) -> None:
        if not current.isValid():
            return
        family = self._model.data(current, QtCore.Qt.DisplayRole)
        if family and family != self._family:
            self._family = family
            self.currentFontChanged.emit(QtGui.QFont(self._family))

    def _update_count(self) -> None:
        shown = self._model.rowCount()
        total = self._model.total_count()
        if shown == total:
            self._count.setText("%d fonts" % total)
        else:
            self._count.setText("%d / %d fonts" % (shown, total))
