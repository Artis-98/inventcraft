"""Choosing a material, choosing an appearance, and editing both.

Two pickers live on the top strip where Inventor keeps them, because what
a part is made of is a property of the part and not a command you run. The
browser behind them is the place to make new ones.

The split between the two is the point, and the interface has to keep
saying so: picking a material changes what the part weighs, picking an
appearance changes only what it looks like. So the appearance picker shows
"From the material" as its first entry, and that is what a part uses until
somebody deliberately overrides it.
"""

from __future__ import annotations

import os
from typing import Any, List, Optional

from PySide6 import QtCore, QtGui, QtWidgets

from ..core import materials
from ..core.materials import Appearance, Material
from . import i18n, icons
from .theme import C

SWATCH = 46


def sphere(appearance: Appearance, size: int = 72) -> QtGui.QPixmap:
    """The appearance on a lit ball, as a PBR browser shows one: the body
    shaded from the light, the highlight small and sharp on a smooth
    surface and broad and faint on a rough one, a metal's highlight in its
    own colour and a plastic's white, a horizon band a polished metal
    reflects, and see-through where it is."""
    ratio = 2
    pixmap = QtGui.QPixmap(size * ratio, size * ratio)
    pixmap.setDevicePixelRatio(ratio)
    pixmap.fill(QtCore.Qt.transparent)
    p = QtGui.QPainter(pixmap)
    p.setRenderHint(QtGui.QPainter.Antialiasing, True)
    base = QtGui.QColor(appearance.colour)
    rough = max(0.02, min(1.0, appearance.roughness))
    r = size / 2.0 - 2
    c = QtCore.QPointF(size / 2.0, size / 2.0)
    ball = QtCore.QRectF(c.x() - r, c.y() - r, 2 * r, 2 * r)
    if appearance.opacity < 0.95:
        p.setOpacity(0.3 + appearance.opacity * 0.7)
    # the body: lit from the upper left
    body = QtGui.QRadialGradient(c + QtCore.QPointF(-r * 0.35, -r * 0.4),
                                 r * 1.55)
    if appearance.metallic:
        body.setColorAt(0.0, base.lighter(135))
        body.setColorAt(0.5, base.darker(115))
        body.setColorAt(1.0, base.darker(260))
    else:
        body.setColorAt(0.0, base.lighter(118))
        body.setColorAt(0.6, base)
        body.setColorAt(1.0, base.darker(190))
    p.setPen(QtCore.Qt.NoPen)
    picture = _texture_pixmap(appearance)
    if picture is not None:
        # the texture on the ball, then the light and shade over it
        clip = QtGui.QPainterPath()
        clip.addEllipse(ball)
        p.save()
        p.setClipPath(clip)
        p.drawPixmap(ball, picture, QtCore.QRectF(picture.rect()))
        shade = QtGui.QRadialGradient(c + QtCore.QPointF(-r * 0.35, -r * 0.4),
                                      r * 1.55)
        shade.setColorAt(0.0, QtGui.QColor(255, 255, 255, 60))
        shade.setColorAt(0.55, QtGui.QColor(0, 0, 0, 0))
        shade.setColorAt(1.0, QtGui.QColor(0, 0, 0, 150))
        p.setBrush(QtGui.QBrush(shade))
        p.drawEllipse(ball)
        p.restore()
    else:
        p.setBrush(QtGui.QBrush(body))
        p.drawEllipse(ball)
    # a polished metal mirrors the horizon: a dark band below the middle
    if appearance.metallic and rough < 0.45:
        path = QtGui.QPainterPath()
        path.addEllipse(ball)
        p.save()
        p.setClipPath(path)
        band = QtGui.QLinearGradient(0, c.y(), 0, c.y() + r * 0.5)
        dark = base.darker(300)
        dark.setAlphaF(0.65 * (1.0 - rough / 0.45))
        clear = QtGui.QColor(dark)
        clear.setAlphaF(0.0)
        band.setColorAt(0.0, clear)
        band.setColorAt(0.25, dark)
        band.setColorAt(1.0, clear)
        p.fillRect(QtCore.QRectF(ball.left(), c.y(), ball.width(),
                                 r * 0.5), QtGui.QBrush(band))
        p.restore()
    # the highlight
    spot = QtGui.QColor("#ffffff") if not appearance.metallic \
        else base.lighter(210)
    size_hl = r * (0.18 + rough * 0.9)
    strength = 0.95 * (1.0 - rough) ** 1.3 + 0.08
    hl = QtGui.QRadialGradient(c + QtCore.QPointF(-r * 0.38, -r * 0.42),
                               size_hl)
    a = QtGui.QColor(spot)
    a.setAlphaF(min(1.0, strength))
    b = QtGui.QColor(spot)
    b.setAlphaF(0.0)
    hl.setColorAt(0.0, a)
    hl.setColorAt(1.0, b)
    p.setBrush(QtGui.QBrush(hl))
    p.drawEllipse(ball)
    p.setPen(QtGui.QPen(base.darker(240), 0.8))
    p.setBrush(QtCore.Qt.NoBrush)
    p.drawEllipse(ball)
    p.end()
    return pixmap


def swatch(appearance: Appearance, size: int = SWATCH,
           radius: int = 6) -> QtGui.QPixmap:
    """A little ball of the appearance, the way a material browser shows one.

    Drawn rather than stored, so a colour change shows up immediately and
    there are no image files to keep in step with the library.
    """
    ratio = 2
    pixmap = QtGui.QPixmap(size * ratio, size * ratio)
    pixmap.setDevicePixelRatio(ratio)
    pixmap.fill(QtCore.Qt.transparent)
    painter = QtGui.QPainter(pixmap)
    painter.setRenderHint(QtGui.QPainter.Antialiasing, True)

    base = QtGui.QColor(appearance.colour)
    rect = QtCore.QRectF(1, 1, size - 2, size - 2)

    # the highlight tightens as the surface gets smoother, which is the
    # one cue that tells brushed from polished at this size
    spread = 0.25 + appearance.roughness * 0.75
    gradient = QtGui.QRadialGradient(
        rect.center() + QtCore.QPointF(-size * 0.17, -size * 0.2),
        size * spread)
    top = base.lighter(190 if not appearance.metallic else 165)
    gradient.setColorAt(0.0, top)
    gradient.setColorAt(0.55, base)
    gradient.setColorAt(1.0, base.darker(165))

    if appearance.opacity < 0.95:
        painter.setOpacity(0.35 + appearance.opacity * 0.6)
    picture = _texture_pixmap(appearance)
    if picture is not None:
        clip = QtGui.QPainterPath()
        clip.addRoundedRect(rect, radius, radius)
        painter.save()
        painter.setClipPath(clip)
        painter.drawPixmap(rect, picture, QtCore.QRectF(picture.rect()))
        painter.restore()
        painter.setBrush(QtCore.Qt.NoBrush)
        if radius * 2 >= size:
            # a whole ball: lit from above over its picture as well
            light = QtGui.QRadialGradient(gradient.center(), size * 0.75)
            light.setColorAt(0.0, QtGui.QColor(255, 255, 255, 150))
            light.setColorAt(0.45, QtGui.QColor(255, 255, 255, 0))
            light.setColorAt(1.0, QtGui.QColor(0, 0, 0, 150))
            painter.setBrush(QtGui.QBrush(light))
    else:
        painter.setBrush(QtGui.QBrush(gradient))
    painter.setPen(QtGui.QPen(base.darker(220), 1))
    painter.drawRoundedRect(rect, radius, radius)
    painter.end()
    return pixmap


_PICTURES: dict = {}


def _texture_pixmap(appearance) -> Optional[QtGui.QPixmap]:
    """A textured appearance's picture, small, read once."""
    path = materials.texture_file(appearance)
    if not path:
        return None
    held = _PICTURES.get(path)
    if held is None:
        # decoded small straight from the file: a JPEG read at an eighth
        # of its size costs a fraction of reading it whole, and hundreds
        # of these fill the appearance list when the window opens
        reader = QtGui.QImageReader(path)
        reader.setScaledSize(QtCore.QSize(96, 96))
        image = reader.read()
        if image.isNull():
            return None
        held = QtGui.QPixmap.fromImage(image)
        _PICTURES[path] = held
    return held


class PickerCombo(QtWidgets.QComboBox):
    """What is chosen, as a ball of it and its name.  The row it sits on is
    the window's title bar, and room there is to drag by: the ball alone,
    with the names in the list, is a setting."""

    WIDTH, NAMED, LIST = 44, 168, 250

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.ball_only = False
        self.set_ball_only(False)
        # drawn in place of the entry's own, for one that has none
        self.ball = QtGui.QPixmap()
        # pinned, so the strip it lives on can be a known height and the
        # text cannot end up half outside it
        self.setFixedHeight(24)
        self.setIconSize(QtCore.QSize(15, 15))
        self.setMaxVisibleItems(24)
        # filled when first opened, when given: a list of hundreds of
        # textured swatches is too slow to build for every window
        self.filler = None

    def set_ball_only(self, on: bool) -> None:
        self.ball_only = on
        # with its name, as wide as that with room for it and narrower in a
        # narrow window: at one width the boxes slid under each other
        self.setMinimumWidth(self.WIDTH if on else 56)
        self.setMaximumWidth(self.WIDTH if on else self.NAMED)
        self.updateGeometry()
        self.update()

    def sizeHint(self) -> QtCore.QSize:                  # noqa: N802
        return QtCore.QSize(self.maximumWidth(), 24)

    def minimumSizeHint(self) -> QtCore.QSize:           # noqa: N802
        return QtCore.QSize(self.minimumWidth(), 24)

    def paintEvent(self, _event) -> None:                # noqa: N802
        painter = QtWidgets.QStylePainter(self)
        option = QtWidgets.QStyleOptionComboBox()
        self.initStyleOption(option)
        ball = self.ball
        if not self.ball_only:
            option.currentIcon = QtGui.QIcon(ball)
            painter.drawComplexControl(QtWidgets.QStyle.CC_ComboBox, option)
            painter.drawControl(QtWidgets.QStyle.CE_ComboBoxLabel, option)
            return
        option.currentText = ""
        option.currentIcon = QtGui.QIcon()
        painter.drawComplexControl(QtWidgets.QStyle.CC_ComboBox, option)
        if ball.isNull():
            return
        if not self.isEnabled():
            painter.setOpacity(0.35)
        tall = ball.height() / ball.devicePixelRatio()
        painter.drawPixmap(QtCore.QPointF(6, (self.height() - tall) / 2),
                           ball)

    def showPopup(self) -> None:
        # the list keeps its width whatever is left of the box
        self.view().setMinimumWidth(self.LIST)
        if self.filler is not None:
            fill, self.filler = self.filler, None
            fill()
        super().showPopup()


class MaterialBar(QtWidgets.QWidget):
    """The two pickers, for the strip along the top: the material and how
    it looks, each a ball and a name. The browsers and Adjust are on their
    right click, and in the menu at the end of the quick access row."""

    MATERIAL_TIP = ("What this part is made of: its density, and what it "
                    "would do under load")
    LOOK_TIP = "How it looks. This changes nothing about what it weighs"

    material_changed = QtCore.Signal(str)
    appearance_changed = QtCore.Signal(str)
    browse_requested = QtCore.Signal(bool)      # True for appearances
    adjust_requested = QtCore.Signal()

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        row = QtWidgets.QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(4)

        self.material = PickerCombo(self)
        row.addWidget(self.material)
        self.appearance = PickerCombo(self)
        row.addWidget(self.appearance)
        for picker in (self.material, self.appearance):
            picker.setContextMenuPolicy(QtCore.Qt.CustomContextMenu)
            picker.customContextMenuRequested.connect(
                lambda at, w=picker: self._menu().exec(w.mapToGlobal(at)))

        self._quiet = False
        self.material.currentIndexChanged.connect(self._material_picked)
        self.appearance.currentIndexChanged.connect(self._appearance_picked)
        self.refresh()

    def set_balls(self, on: bool) -> None:
        """A ball each without its name, or with it."""
        for picker in (self.material, self.appearance):
            picker.set_ball_only(on)

    def add_actions(self, menu: QtWidgets.QMenu) -> None:
        """The two browsers and Adjust, for a menu."""
        made = [menu.addAction(icons.icon("material", 15), "Material Browser"),
                menu.addAction(icons.icon("material", 15),
                               "Appearance Browser"),
                menu.addAction("Adjust")]
        made[0].triggered.connect(lambda: self.browse_requested.emit(False))
        made[1].triggered.connect(lambda: self.browse_requested.emit(True))
        made[2].triggered.connect(lambda: self.adjust_requested.emit())
        for action in made:
            action.setEnabled(self.isEnabled())

    def _menu(self) -> QtWidgets.QMenu:
        menu = QtWidgets.QMenu(self)
        menu.setAttribute(QtCore.Qt.WA_DeleteOnClose)
        self.add_actions(menu)
        return menu

    # ---------------------------------------------------------------- fill

    def _show_chosen(self) -> None:
        """The two balls, and what they are of in the tips."""
        library = materials.library()
        name = self.material.currentData() or ""
        item = library.materials.get(name)
        own = library.appearance(item.appearance) if item else None
        look = library.appearances.get(self.appearance.currentData() or "")
        for picker, of, word, said, tip in (
                (self.material, own, "Material", name, self.MATERIAL_TIP),
                (self.appearance, look or own, "Appearance",
                 look.name if look else i18n.tr("From the material"),
                 self.LOOK_TIP)):
            picker.ball = swatch(of, 16, 8) if of else QtGui.QPixmap()
            picker.setToolTip("%s: %s\n%s" % (i18n.tr(word), said,
                                              i18n.tr(tip)))
            picker.setAccessibleName(i18n.tr(word))
            picker.update()

    def refresh(self, material: str = "", appearance: str = "") -> None:
        """Rebuild both lists, keeping what is chosen."""
        library = materials.library()
        self._quiet = True
        try:
            want_m = material or self.material.currentData() or "Generic"
            self.material.clear()
            for item in sorted(library.materials.values(),
                               key=lambda m: (m.category, m.name)):
                look = library.appearance(item.appearance)
                self.material.addItem(
                    QtGui.QIcon(swatch(look, 15, 3)),
                    "%s  %.2f g/cm³" % (item.name, item.density),
                    item.name)
            if want_m and self.material.findData(want_m) < 0:
                # a material the library has never heard of, named by a file
                self.material.addItem(want_m + "  (not in the library)",
                                      want_m)
            index = self.material.findData(want_m)
            self.material.setCurrentIndex(max(0, index))

            want_a = appearance if appearance or material else \
                (self.appearance.currentData() or "")
            # only what is chosen now; the whole list when it is opened
            self.appearance.clear()
            self.appearance.addItem(
                i18n.tr("From the material"), "")
            held = library.appearances.get(want_a) if want_a else None
            if held is not None:
                self.appearance.addItem(QtGui.QIcon(swatch(held, 15, 3)),
                                        held.name, held.name)
            self.appearance.setCurrentIndex(max(0, self.appearance.findData(
                want_a)))
            self.appearance.filler = lambda: self._fill_appearances(want_a)
        finally:
            self._quiet = False
        self._show_chosen()

    def _fill_appearances(self, want: str) -> None:
        """Every appearance in the list, keeping the one chosen."""
        library = materials.library()
        self._quiet = True
        try:
            want = self.appearance.currentData() or want or ""
            self.appearance.clear()
            self.appearance.addItem(
                i18n.tr("From the material"), "")
            for item in sorted(library.appearances.values(),
                               key=lambda a: (a.category, a.name)):
                self.appearance.addItem(QtGui.QIcon(swatch(item, 15, 3)),
                                        item.name, item.name)
            self.appearance.setCurrentIndex(max(0, self.appearance.findData(
                want)))
        finally:
            self._quiet = False

    def set_document(self, document) -> None:
        """Show what this document is made of, or grey out if it has none."""
        has = document is not None and hasattr(document, "material")
        self.setEnabled(bool(has))
        if not has:
            return
        self.refresh(document.material, getattr(document, "appearance", ""))

    # -------------------------------------------------------------- signals

    def _material_picked(self, _index: int) -> None:
        if not self._quiet:
            self._show_chosen()
            self.material_changed.emit(self.material.currentData() or "")

    def _appearance_picked(self, _index: int) -> None:
        if not self._quiet:
            self._show_chosen()
            self.appearance_changed.emit(self.appearance.currentData() or "")


# ---------------------------------------------------------------- browsing


# the bump images that ship, by the names a workshop has for them
BUMPS = (("Orange peel", "orange-peel"), ("Powder coat", "powder-coat"),
         ("Matt paint", "paint-matte"), ("Sand cast", "cast"),
         ("Bead blast", "bead-blast"), ("Brushed", "brushed"),
         ("Polished", "polished"), ("Printed layers", "print-layers"),
         ("Moulded grain", "moulded"), ("Rubber grain", "rubber"),
         ("Carbon weave", "carbon-twill"), ("Sanded board", "sanded"),
         ("Fibreboard", "fibreboard"), ("Frosted", "frosted"))


class MaterialEditor(QtWidgets.QDialog):
    """Make or change one material, or one appearance."""

    # an appearance as the fields have it, a moment after they last changed
    previewed = QtCore.Signal(object)

    def __init__(self, parent, item: Any, appearance: bool,
                 read_only: bool = False) -> None:
        super().__init__(parent)
        self.item = item
        self.is_appearance = appearance
        self.read_only = read_only
        self.setWindowTitle(("Appearance" if appearance else "Material")
                            + ": " + item.name)
        self.setMinimumWidth(420)
        # what the fields do not show is kept, and what they do is the
        # only thing that changes
        self._settling = QtCore.QTimer(self)
        self._settling.setSingleShot(True)
        self._settling.setInterval(120)
        self._settling.timeout.connect(
            lambda: self.previewed.emit(self.harvest_appearance()))

        root = QtWidgets.QVBoxLayout(self)
        root.setContentsMargins(14, 12, 14, 12)
        root.setSpacing(10)

        if read_only:
            note = QtWidgets.QLabel(
                "This one ships with InventCraft, so it cannot be changed. "
                "Duplicate it to make one you can edit.")
            note.setWordWrap(True)
            note.setProperty("hint", True)
            root.addWidget(note)

        form = QtWidgets.QFormLayout()
        self.name = QtWidgets.QLineEdit(item.name)
        form.addRow("Name", self.name)
        self.category = QtWidgets.QComboBox()
        self.category.setEditable(True)
        library = materials.library()
        for category in library.categories(appearance):
            self.category.addItem(category)
        self.category.setCurrentText(item.category)
        form.addRow("Category", self.category)

        if appearance:
            self._build_appearance(form)
        else:
            self._build_material(form, library)
        root.addLayout(form)

        self.preview = QtWidgets.QLabel()
        self.preview.setAlignment(QtCore.Qt.AlignCenter)
        root.addWidget(self.preview)
        self._repaint_preview()

        buttons = QtWidgets.QDialogButtonBox(
            QtWidgets.QDialogButtonBox.Ok | QtWidgets.QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        if appearance and not read_only \
                and library.shipped(item.name) is not None:
            # one that ships: what it is called is how it is found again
            self.name.setEnabled(False)
            self.reset_button = buttons.addButton(
                "Reset", QtWidgets.QDialogButtonBox.ResetRole)
            self.reset_button.setToolTip("As it came with InventCraft")
            self.reset_button.clicked.connect(
                lambda: self._fill(library.shipped(item.name)))
        root.addWidget(buttons)

        if read_only:
            for child in self.findChildren(QtWidgets.QWidget):
                if isinstance(child, (QtWidgets.QLineEdit, QtWidgets.QComboBox,
                                      QtWidgets.QDoubleSpinBox,
                                      QtWidgets.QCheckBox, QtWidgets.QSlider)):
                    child.setEnabled(False)

    # ------------------------------------------------------------ building

    def _build_appearance(self, form) -> None:
        item = self.item
        self.colour = QtWidgets.QPushButton(item.colour)
        self.colour.clicked.connect(self._pick_colour)
        self._set_colour_button(item.colour)
        form.addRow("Colour", self.colour)

        self.roughness = QtWidgets.QDoubleSpinBox()
        self.roughness.setRange(0.0, 1.0)
        self.roughness.setSingleStep(0.05)
        self.roughness.setDecimals(2)
        self.roughness.setValue(item.roughness)
        self.roughness.setToolTip("0 is a mirror, 1 is dead matte")
        self.roughness.valueChanged.connect(self._repaint_preview)
        form.addRow("Roughness", self.roughness)

        self.metallic = QtWidgets.QCheckBox("Metallic")
        self.metallic.setChecked(item.metallic)
        self.metallic.setToolTip(
            "A metal's highlight takes its own colour rather than white")
        self.metallic.toggled.connect(self._repaint_preview)
        form.addRow("", self.metallic)

        self.opacity = QtWidgets.QDoubleSpinBox()
        self.opacity.setRange(0.05, 1.0)
        self.opacity.setSingleStep(0.05)
        self.opacity.setDecimals(2)
        self.opacity.setValue(item.opacity)
        self.opacity.valueChanged.connect(self._repaint_preview)
        form.addRow("Opacity", self.opacity)

        def number(suffix, low, high, value, tip, step=1.0):
            box = QtWidgets.QDoubleSpinBox()
            box.setRange(low, high)
            box.setDecimals(1)
            box.setSingleStep(step)
            box.setSuffix(suffix)
            box.setValue(value)
            box.setToolTip(tip)
            box.valueChanged.connect(self._repaint_preview)
            return box

        def side_by_side(*widgets):
            holder = QtWidgets.QWidget()
            row = QtWidgets.QHBoxLayout(holder)
            row.setContentsMargins(0, 0, 0, 0)
            row.setSpacing(6)
            for widget in widgets:
                row.addWidget(widget, 1 if isinstance(
                    widget, (QtWidgets.QLineEdit, QtWidgets.QDoubleSpinBox,
                             QtWidgets.QSlider)) else 0)
            return holder

        def heading(text):
            label = QtWidgets.QLabel(text)
            label.setProperty("hint", True)
            form.addRow(label)

        # Texture: the picture, then its size, angle and place
        heading("Texture")
        self.texture = QtWidgets.QLineEdit(item.texture)
        self.texture.setPlaceholderText("None")
        self.texture.setClearButtonEnabled(True)
        self.texture.textChanged.connect(self._repaint_preview)
        pick = QtWidgets.QPushButton("...")
        pick.setFixedWidth(34)
        pick.clicked.connect(self._pick_texture)
        form.addRow("Image", side_by_side(self.texture, pick))
        self.texture_scale = number(
            " mm", 0.1, 10000.0, item.texture_scale,
            "How wide one tile of the image is", 10.0)
        form.addRow("Sample size", self.texture_scale)
        self.texture_rotation = number(
            "°", -360.0, 360.0, item.texture_rotation,
            "The image turned, anticlockwise", 15.0)
        form.addRow("Rotation", self.texture_rotation)
        self.texture_x = number(" mm", -10000.0, 10000.0, item.texture_x,
                                "The image moved along the face", 5.0)
        self.texture_y = number(" mm", -10000.0, 10000.0, item.texture_y,
                                "The image moved up the face", 5.0)
        form.addRow("Offset", side_by_side(self.texture_x, self.texture_y))

        # Bump: how deep it feels, from which picture, and that one's own
        # size and angle
        heading("Bump")
        self.bump = QtWidgets.QSlider(QtCore.Qt.Horizontal)
        self.bump.setRange(-200, 200)
        self.bump.setToolTip("How deep the relief looks: 0 is flat, below 0 "
                             "turns it inside out")
        self.bump_amount = QtWidgets.QSpinBox()
        self.bump_amount.setRange(-200, 200)
        self.bump_amount.setSuffix(" %")
        self.bump_amount.setToolTip(self.bump.toolTip())
        self.bump_amount.setFixedWidth(76)
        self.bump.valueChanged.connect(self.bump_amount.setValue)
        self.bump_amount.valueChanged.connect(self.bump.setValue)
        self.bump_amount.valueChanged.connect(self._repaint_preview)
        self.bump_amount.setValue(int(round(item.bump * 100)))
        form.addRow("Amount", side_by_side(self.bump, self.bump_amount))
        self.bump_map = QtWidgets.QLineEdit(item.bump_map)
        self.bump_map.setPlaceholderText("The texture's own")
        self.bump_map.setClearButtonEnabled(True)
        self.bump_map.setToolTip("A picture whose light parts stand proud")
        self.bump_map.textChanged.connect(self._bump_picked)
        choose = QtWidgets.QToolButton()
        choose.setText("...")
        choose.setFixedWidth(34)
        choose.setPopupMode(QtWidgets.QToolButton.InstantPopup)
        menu = QtWidgets.QMenu(choose)
        for title, name in BUMPS:
            menu.addAction(title, lambda n=name: self._ready_bump(n))
        menu.addSeparator()
        menu.addAction("Browse...", self._pick_bump)
        choose.setMenu(menu)
        form.addRow("Image", side_by_side(self.bump_map, choose))
        self.bump_scale = number(
            " mm", 0.0, 10000.0, item.bump_scale,
            "How wide one tile of the bump image is", 1.0)
        self.bump_scale.setSpecialValueText("As the texture")
        form.addRow("Sample size", self.bump_scale)
        self.bump_rotation = number(
            "°", -360.0, 360.0, item.bump_rotation,
            "The bump image turned, anticlockwise from the texture", 15.0)
        form.addRow("Rotation", self.bump_rotation)
        self._bump_picked()

    def _build_material(self, form, library) -> None:
        item = self.item
        self.density = QtWidgets.QDoubleSpinBox()
        self.density.setRange(0.0, 30.0)
        self.density.setDecimals(3)
        self.density.setSingleStep(0.05)
        self.density.setSuffix(" g/cm³")
        self.density.setValue(item.density)
        self.density.setToolTip("This is what turns a volume into a mass")
        form.addRow("Density", self.density)

        self.appearance = QtWidgets.QComboBox()
        for appearance in sorted(library.appearances.values(),
                                 key=lambda a: (a.category, a.name)):
            self.appearance.addItem(QtGui.QIcon(swatch(appearance, 15, 3)),
                                    appearance.name, appearance.name)
        index = self.appearance.findData(item.appearance)
        self.appearance.setCurrentIndex(max(0, index))
        self.appearance.currentIndexChanged.connect(self._repaint_preview)
        form.addRow("Looks like", self.appearance)

        form.addRow(QtWidgets.QLabel(""))
        head = QtWidgets.QLabel("Mechanical")
        head.setProperty("hint", True)
        form.addRow(head)

        def number(label, value, suffix, top=100000.0, decimals=2):
            box = QtWidgets.QDoubleSpinBox()
            box.setRange(0.0, top)
            box.setDecimals(decimals)
            box.setSuffix(suffix)
            box.setValue(value)
            form.addRow(label, box)
            return box

        self.youngs = number("Young's modulus", item.youngs_modulus, " GPa")
        self.poisson = number("Poisson's ratio", item.poisson_ratio, "", 0.5,
                              3)
        self.yield_strength = number("Yield strength", item.yield_strength,
                                     " MPa")
        self.tensile = number("Tensile strength", item.tensile_strength,
                              " MPa")
        self.expansion = number("Thermal expansion", item.thermal_expansion,
                                " µm/m·K")
        self.conductivity = number("Heat conductivity", item.conductivity,
                                   " W/m·K", decimals=3)

        self.notes = QtWidgets.QLineEdit(item.notes)
        form.addRow("Notes", self.notes)

    # ------------------------------------------------------------- helpers

    def _set_colour_button(self, colour: str) -> None:
        readable = "#101010" if QtGui.QColor(colour).lightness() > 140 \
            else "#f0f0f0"
        self.colour.setText(colour)
        self.colour.setStyleSheet(
            "background: %s; color: %s; border: 1px solid %s;"
            % (colour, readable, C.border_light))

    def _pick_colour(self) -> None:
        chosen = QtWidgets.QColorDialog.getColor(
            QtGui.QColor(self.colour.text()), self, "Colour")
        if chosen.isValid():
            self._set_colour_button(chosen.name())
            self._repaint_preview()

    def _pick_texture(self) -> None:
        path, _ = QtWidgets.QFileDialog.getOpenFileName(
            self, "Texture", os.path.dirname(self.texture.text() or ""),
            "Images (*.png *.jpg *.jpeg *.bmp);;All files (*)")
        if path:
            self.texture.setText(path)

    def _bump_picked(self, *_a) -> None:
        """Its own size and angle only mean something for its own image."""
        own = bool(self.bump_map.text().strip())
        self.bump_scale.setEnabled(own)
        self.bump_rotation.setEnabled(own)
        self._repaint_preview()

    def _ready_bump(self, name: str) -> None:
        """One of the finishes that ship, at the size and depth it has."""
        across, deep = materials.finish_of(name)
        self.bump_scale.setValue(across)
        self.bump_map.setText("bumps/%s.png" % name)
        if not self.bump_amount.value():
            self.bump_amount.setValue(int(round(deep * 100)))

    def _pick_bump(self) -> None:
        path, _ = QtWidgets.QFileDialog.getOpenFileName(
            self, "Bump image", os.path.dirname(self.bump_map.text() or ""),
            "Images (*.png *.jpg *.jpeg *.bmp);;All files (*)")
        if path:
            self.bump_map.setText(path)
            if not self.bump_amount.value():
                self.bump_amount.setValue(50)

    def _fill(self, look: Appearance) -> None:
        """The fields set to an appearance."""
        self._set_colour_button(look.colour)
        self.category.setCurrentText(look.category)
        self.metallic.setChecked(look.metallic)
        self.texture.setText(look.texture)
        self.bump_map.setText(look.bump_map)
        self.bump_amount.setValue(int(round(look.bump * 100)))
        for name in ("roughness", "opacity", "texture_scale",
                     "texture_rotation", "texture_x", "texture_y",
                     "bump_scale", "bump_rotation"):
            getattr(self, name).setValue(getattr(look, name))
        self._repaint_preview()

    def _repaint_preview(self, *_a) -> None:
        if not hasattr(self, "preview"):
            return                          # still being built
        if self.is_appearance:
            self._settling.start()
        preview = self.harvest_appearance() if self.is_appearance else \
            materials.library().appearance(self.appearance.currentData() or "")
        self.preview.setPixmap(swatch(preview, 86, 10))

    def harvest_appearance(self) -> Appearance:
        return Appearance(
            name=self.name.text().strip() or self.item.name,
            category=self.category.currentText().strip() or "Misc",
            colour=self.colour.text().strip() or "#d5d6d7",
            roughness=self.roughness.value(),
            metallic=self.metallic.isChecked(),
            opacity=self.opacity.value(),
            texture=self.texture.text().strip(),
            texture_scale=self.texture_scale.value(),
            texture_rotation=self.texture_rotation.value(),
            texture_x=self.texture_x.value(),
            texture_y=self.texture_y.value(),
            bump=self.bump_amount.value() / 100.0,
            bump_map=self.bump_map.text().strip(),
            bump_scale=self.bump_scale.value(),
            bump_rotation=self.bump_rotation.value())

    def result_item(self):
        """The edited thing, built from the fields."""
        if self.is_appearance:
            return self.harvest_appearance()
        return Material(
            name=self.name.text().strip() or self.item.name,
            category=self.category.currentText().strip() or "Misc",
            density=self.density.value(),
            appearance=self.appearance.currentData() or "Default",
            youngs_modulus=self.youngs.value(),
            poisson_ratio=self.poisson.value(),
            yield_strength=self.yield_strength.value(),
            tensile_strength=self.tensile.value(),
            thermal_expansion=self.expansion.value(),
            conductivity=self.conductivity.value(),
            notes=self.notes.text().strip())


class MaterialBrowser(QtWidgets.QDialog):
    """The library, to search through and to edit."""

    chosen = QtCore.Signal(str, bool)       # name, is_appearance

    def __init__(self, parent, appearance: bool = False,
                 current: str = "") -> None:
        super().__init__(parent)
        self.is_appearance = appearance
        self.edited = False                 # something in the library changed
        self.setWindowTitle("Appearance Browser" if appearance
                            else "Material Browser")
        self.resize(620, 560)

        root = QtWidgets.QVBoxLayout(self)
        root.setContentsMargins(12, 12, 12, 12)
        root.setSpacing(9)

        top = QtWidgets.QHBoxLayout()
        self.search = QtWidgets.QLineEdit()
        self.search.setPlaceholderText("Search")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self.refresh)
        top.addWidget(self.search, 1)
        self.category = QtWidgets.QComboBox()
        self.category.setFixedWidth(150)
        self.category.currentIndexChanged.connect(self.refresh)
        top.addWidget(self.category)
        self.grid = QtWidgets.QToolButton()
        self.grid.setText("Grid")
        self.grid.setCheckable(True)
        self.grid.setChecked(appearance)
        self.grid.setToolTip("Lit balls in a grid, or a list with details")
        self.grid.toggled.connect(self._layout)
        top.addWidget(self.grid)
        root.addLayout(top)

        self.list = QtWidgets.QListWidget()
        self.list.setIconSize(QtCore.QSize(SWATCH, SWATCH))
        self.list.setAlternatingRowColors(True)
        self.list.itemDoubleClicked.connect(lambda _i: self.use())
        self.list.currentItemChanged.connect(self._sync_buttons)
        root.addWidget(self.list, 1)
        self.detail = QtWidgets.QLabel("")
        self.detail.setProperty("hint", True)
        root.addWidget(self.detail)
        self.list.currentItemChanged.connect(self._describe)

        buttons = QtWidgets.QHBoxLayout()
        self.new_button = QtWidgets.QPushButton("New...")
        self.new_button.clicked.connect(self.create)
        buttons.addWidget(self.new_button)
        self.duplicate_button = QtWidgets.QPushButton("Duplicate")
        self.duplicate_button.clicked.connect(self.duplicate)
        buttons.addWidget(self.duplicate_button)
        self.edit_button = QtWidgets.QPushButton("Edit...")
        self.edit_button.clicked.connect(self.edit)
        buttons.addWidget(self.edit_button)
        self.delete_button = QtWidgets.QPushButton("Delete")
        self.delete_button.clicked.connect(self.remove)
        buttons.addWidget(self.delete_button)
        buttons.addStretch(1)
        root.addLayout(buttons)

        close = QtWidgets.QDialogButtonBox()
        self.use_button = close.addButton("Use",
                                          QtWidgets.QDialogButtonBox.AcceptRole)
        self.use_button.setProperty("primary", True)
        close.addButton("Close", QtWidgets.QDialogButtonBox.RejectRole)
        close.accepted.connect(self.use)
        close.rejected.connect(self.reject)
        root.addWidget(close)

        self._fill_categories()
        self._layout(self.grid.isChecked())
        if current:
            self.select(current)

    # ---------------------------------------------------------------- fill

    def _layout(self, grid: bool) -> None:
        """A grid of lit balls, or the list with the details."""
        if grid:
            self.list.setViewMode(QtWidgets.QListView.IconMode)
            self.list.setIconSize(QtCore.QSize(64, 64))
            self.list.setGridSize(QtCore.QSize(108, 104))
            self.list.setResizeMode(QtWidgets.QListView.Adjust)
            self.list.setWordWrap(True)
            self.list.setAlternatingRowColors(False)
        else:
            self.list.setViewMode(QtWidgets.QListView.ListMode)
            self.list.setIconSize(QtCore.QSize(SWATCH, SWATCH))
            self.list.setGridSize(QtCore.QSize())
            self.list.setAlternatingRowColors(True)
        self.refresh()

    def _describe(self, *_a) -> None:
        name = self.current_name()
        library = materials.library()
        item = library.appearance(name) if self.is_appearance and name \
            else (library.material(name) if name else None)
        if item is None:
            self.detail.setText("")
            return
        if self.is_appearance:
            self.detail.setText("%s  ·  %s  ·  roughness %.2f%s" % (
                item.name, "metal" if item.metallic else "dielectric",
                item.roughness, "  ·  %.0f%% opaque" % (item.opacity * 100)
                if item.opacity < 0.99 else ""))
        else:
            extra = ""
            if getattr(item, "printed", False):
                extra = ("  ·  printed holes +%.2f mm, shrinks %.1f%%, "
                         "softens at %.0f C" % (item.hole_offset,
                                                item.shrink, item.softens))
            self.detail.setText("%s  ·  %.2f g/cm³%s" % (
                item.name, item.density, extra))

    def _fill_categories(self) -> None:
        self.category.blockSignals(True)
        self.category.clear()
        self.category.addItem("All categories", "")
        for name in materials.library().categories(self.is_appearance):
            self.category.addItem(name, name)
        self.category.blockSignals(False)

    def refresh(self) -> None:
        library = materials.library()
        wanted = self.category.currentData() or ""
        chosen = self.current_name()
        self.list.clear()
        for item in library.search(self.search.text(), self.is_appearance):
            if wanted and item.category != wanted:
                continue
            look = item if self.is_appearance else \
                library.appearance(item.appearance)
            if self.is_appearance:
                detail = "%s %s" % (
                    item.category,
                    "metallic" if item.metallic else "%.0f%% rough"
                    % (item.roughness * 100))
            else:
                detail = "%s %.2f g/cm³ looks like %s" % (
                    item.category, item.density, item.appearance)
            grid = self.list.viewMode() == QtWidgets.QListView.IconMode
            entry = QtWidgets.QListWidgetItem(
                QtGui.QIcon(sphere(look) if grid else swatch(look)),
                item.name if grid else "%s\n%s" % (item.name, detail))
            entry.setToolTip("%s\n%s" % (item.name, detail))
            entry.setData(QtCore.Qt.UserRole, item.name)
            if library.is_builtin(item.name, self.is_appearance):
                entry.setToolTip(
                    "Ships with InventCraft. Edit it to adjust it, and Reset "
                    "to have it back." if self.is_appearance else
                    "Ships with InventCraft. Duplicate it to edit.")
            self.list.addItem(entry)
        if chosen:
            self.select(chosen)
        self._sync_buttons()

    def select(self, name: str) -> None:
        for i in range(self.list.count()):
            if self.list.item(i).data(QtCore.Qt.UserRole) == name:
                self.list.setCurrentRow(i)
                return

    def current_name(self) -> str:
        item = self.list.currentItem()
        return item.data(QtCore.Qt.UserRole) if item else ""

    def _sync_buttons(self, *_a) -> None:
        name = self.current_name()
        library = materials.library()
        built_in = bool(name) and library.is_builtin(name, self.is_appearance)
        self.duplicate_button.setEnabled(bool(name))
        self.edit_button.setEnabled(bool(name))
        self.edit_button.setText("View..." if built_in and
                                 not self.is_appearance else "Edit...")
        self.delete_button.setEnabled(bool(name) and not built_in)
        self.use_button.setEnabled(bool(name))

    # -------------------------------------------------------------- actions

    def _save(self) -> None:
        library = materials.library()
        self.edited = True
        if library.path:
            library.save_user()

    def create(self) -> None:
        library = materials.library()
        blank = Appearance(library.unique_name("New Appearance", True)) \
            if self.is_appearance else Material(
                library.unique_name("New Material"))
        dialog = MaterialEditor(self, blank, self.is_appearance)
        if dialog.exec() != QtWidgets.QDialog.Accepted:
            return
        self._store(dialog.result_item())

    def duplicate(self) -> None:
        name = self.current_name()
        if not name:
            return
        made = materials.library().duplicate(name, self.is_appearance)
        if made is None:
            return
        self._save()
        self.refresh()
        self.select(made.name)
        self.edit()

    def edit(self) -> None:
        name = self.current_name()
        if not name:
            return
        library = materials.library()
        pool = library.appearances if self.is_appearance else library.materials
        item = pool.get(name)
        if item is None:
            return
        # an appearance that ships can be adjusted, and reset; a material
        # that ships is what the numbers on every part rest on
        built_in = not self.is_appearance and library.is_builtin(name)
        dialog = MaterialEditor(self, item, self.is_appearance, built_in)
        if dialog.exec() != QtWidgets.QDialog.Accepted or built_in:
            return
        edited = dialog.result_item()
        if edited.name != name:
            library.remove(name, self.is_appearance)
        self._store(edited)

    def _store(self, item) -> None:
        library = materials.library()
        if self.is_appearance:
            library.put_appearance(item)
        else:
            library.put_material(item)
        self._save()
        self._fill_categories()
        self.refresh()
        self.select(item.name)

    def remove(self) -> None:
        name = self.current_name()
        if not name:
            return
        if QtWidgets.QMessageBox.question(
                self, "Delete",
                "Delete %r? Parts already using it keep the name and the "
                "density they were saved with." % name) \
                != QtWidgets.QMessageBox.Yes:
            return
        materials.library().remove(name, self.is_appearance)
        self._save()
        self.refresh()

    def use(self) -> None:
        name = self.current_name()
        if name:
            self.chosen.emit(name, self.is_appearance)
            self.accept()
