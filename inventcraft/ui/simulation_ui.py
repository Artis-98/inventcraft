"""The Simulation environment: a static study of the part or assembly.

In from the Environments tab and out with Finish, as Studio is.  The model
stays as it was in the same view: supports and loads go on by clicking
its faces, edges and corners, and are drawn there.  Simulate puts the
stress colours on it, bent as it bends, with the worst place marked.  The
mesh is nobody's business until then.

The panel at the side lists what the study has and, below, what came out.
Everything is kept with the document, so an agent sees the same study.
"""
from __future__ import annotations

import math
import shutil
import tempfile
import threading
from typing import Any, List, Optional

import numpy as np
from PySide6 import QtCore, QtGui, QtWidgets

from ..core import kernel
from ..simulation import study as core
from . import icons
from .annotate3d import card
from .theme import C
from .widgets import SelectionField

HELD, PUSHED = "#2e8b57", "#d2691e"
WARMTH = {core.TEMPERATURE: "#8e44ad", core.HEATING: "#d1401a",
          core.COOLING: "#2f7fd1"}
ICONS = {core.TEMPERATURE: "sim_temperature", core.HEATING: "sim_heat",
         core.COOLING: "sim_cooling",core.FIXED: "sim_fixed", core.PIN: "sim_pin",
         core.FRICTIONLESS: "sim_frictionless", core.FORCE: "sim_force",
         core.PRESSURE: "sim_pressure", core.MOMENT: "sim_moment",
         core.BEARING: "sim_bearing", core.WIND: "sim_wind",
         core.WATER: "sim_water"}
WHAT = {core.TEMPERATURE: "Keeps a face at a temperature, whatever heat "
                          "that takes",
        core.HEATING: "So many watts go in through a face, or come from all "
                      "through the part, as in a chip",
        core.COOLING: "Air or water takes heat from a face: about 10 in "
                      "still air, 25 to 100 in front of a fan, 500 and more "
                      "in water",
        core.FIXED: "Holds a face, an edge or a corner still",
        core.PIN: "Holds a round face like a pin in its hole: no way out "
                  "to the side, nor along it, but free to turn",
        core.FRICTIONLESS: "A face may slide along itself but not lift off "
                           "or sink in",
        core.FORCE: "A push or a pull shared over faces, edges or corners",
        core.PRESSURE: "The same push on every square millimetre, square "
                       "to the face",
        core.MOMENT: "Turns a face about an axis",
        core.BEARING: "A shaft pressing on one side of its hole",
        core.WIND: "Wind on the whole model: it pushes on what it meets and "
                   "pulls on what is behind",
        core.WATER: "Water or another liquid against the faces it wets: the "
                    "deeper, the more it pushes"}
WAYS = (("Square to the face", None), ("+X", (1, 0, 0)), ("-X", (-1, 0, 0)),
        ("+Y", (0, 1, 0)), ("-Y", (0, -1, 0)), ("+Z", (0, 0, 1)),
        ("-Z", (0, 0, -1)), ("Vector", "vector"))
SCALES = (("Undeformed", 0.0), ("Actual", -1.0), ("Adjusted x0.5", 0.5),
          ("Adjusted x1", 1.0), ("Adjusted x2", 2.0), ("Adjusted x5", 5.0))


def _hex(c) -> str:
    return "#%02x%02x%02x" % tuple(int(round(v * 255)) for v in c)


# pictures from one end of a swing to the other
FRAMES = 13


class Legend(QtWidgets.QWidget):
    """The colours and what they stand for."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.bands: Optional[core.Bands] = None
        self.title = ""
        self.setMinimumHeight(0)

    def show_bands(self, bands, title: str) -> None:
        self.bands, self.title = bands, title
        self.setFixedHeight(0 if bands is None else
                            30 + 16 * len(bands.legend))
        self.update()

    def paintEvent(self, _event) -> None:               # noqa: N802
        if self.bands is None:
            return
        p = QtGui.QPainter(self)
        p.setPen(QtGui.QColor(C.text))
        p.drawText(QtCore.QRectF(4, 0, self.width(), 18),
                   QtCore.Qt.AlignVCenter, self.title)
        y = 24
        rows = list(reversed(self.bands.legend))
        for i, (low, high, colour) in enumerate(rows):
            p.fillRect(QtCore.QRectF(6, y, 26, 16), QtGui.QColor(
                _hex(colour)))
            if i == 0:
                p.drawText(QtCore.QPointF(40, y + 5), "%.4g" % high)
            p.drawText(QtCore.QPointF(40, y + 21), "%.4g" % low)
            y += 16
        p.end()


class ItemDialog(QtWidgets.QDialog):
    """One support or load: what it is on, how much, which way."""

    def __init__(self, ui: "Simulation", kind: str,
                 item: Optional[core.Item] = None) -> None:
        super().__init__(ui.host)
        self.ui = ui
        self.editing = item is not None
        self.item = core.Item.from_dict(item.to_dict()) if item else \
            core.Item(kind=kind, value={
                core.PRESSURE: "1", core.MOMENT: "10",
                core.TEMPERATURE: "60", core.HEATING: "5",
                core.COOLING: "50", core.WIND: "30",
                core.WATER: "500"}.get(kind, "100"))
        self.setWindowTitle(core.LABELS[self.item.kind])
        self.setWindowIcon(icons.icon(ICONS[self.item.kind], 24))
        self.setWindowFlags(QtCore.Qt.Tool | QtCore.Qt.WindowTitleHint
                            | QtCore.Qt.WindowCloseButtonHint)
        self.setAttribute(QtCore.Qt.WA_DeleteOnClose)
        self.setMinimumWidth(330)
        layout = QtWidgets.QVBoxLayout(self)
        form = self.form = QtWidgets.QFormLayout()
        layout.addLayout(form)
        kind = self.item.kind
        self.pick = SelectionField("Faces" if kind in core.HEATS + (
            core.FRICTIONLESS, core.PRESSURE, core.MOMENT, core.PIN,
            core.BEARING, core.WATER) else "Location")
        self.pick.set_picking(True)
        self.pick.cleared.connect(self.clear)
        self.pick.setToolTip(WHAT[kind] + ". Click one again to take it "
                             "off.")
        form.addRow(self.pick)
        # the wind takes the whole model
        form.setRowVisible(self.pick, kind != core.WIND)
        self.value = self.way = self.vector = None
        if self.item.sized:
            self.value = QtWidgets.QLineEdit(self.item.value)
            self.value.setToolTip("A number or an expression, parameters "
                                  "too")
            row = QtWidgets.QHBoxLayout()
            row.addWidget(self.value, 1)
            row.addWidget(QtWidgets.QLabel(core.UNITS[kind]))
            form.addRow({core.WIND: "Speed", core.WATER: "Depth"}.get(
                kind, "Magnitude"), row)
            if kind == core.WATER:
                self.value.setToolTip("From the surface down to the lowest "
                                      "point of the faces picked")
            self.value.textChanged.connect(self.changed)
        self.preset = self.number = None
        if kind in (core.WIND, core.WATER):
            wind = kind == core.WIND
            held = self.item.factor if wind else self.item.density
            self.preset = QtWidgets.QComboBox()
            for text, data in core.SHAPES if wind else core.LIQUIDS:
                self.preset.addItem(text, data)
            self.preset.addItem("Other", None)
            at = self.preset.findData(held)
            self.preset.setCurrentIndex(
                at if at >= 0 else self.preset.count() - 1)
            self.number = QtWidgets.QLineEdit(held)
            self.number.setToolTip(
                "How much of the wind's push it takes: 2 for a long flat "
                "bar, 1.3 for a box, 0.4 for a ball" if wind else
                "Its weight, kg in a cubic metre")
            form.addRow("Shape" if wind else "Liquid", self.preset)
            form.addRow("Factor" if wind else "kg/m\u00b3", self.number)
            self.preset.currentIndexChanged.connect(self.changed)
            self.number.textChanged.connect(self.changed)
        if self.item.is_load and kind not in (core.PRESSURE, core.WATER):
            self.way = QtWidgets.QComboBox()
            for text, data in WAYS[kind == core.WIND:]:
                self.way.addItem({core.MOMENT: "About the face's axis",
                                  core.BEARING: "Across the hole"}.get(
                                      kind, text) if data is None else text,
                                 data)
            self.vector = QtWidgets.QLineEdit("0, 0, -1")
            self.vector.setToolTip("X, Y, Z")
            if self.item.direction:
                at = next((i for i in range(self.way.count())
                           if self.way.itemData(i) == tuple(
                               self.item.direction)), self.way.count() - 1)
                self.way.setCurrentIndex(at)
                self.vector.setText("%g, %g, %g" % self.item.direction)
            form.addRow("Direction", self.way)
            form.addRow("Vector", self.vector)
            self.way.currentIndexChanged.connect(self.changed)
            self.vector.textChanged.connect(self.changed)
        self.air = self.whole = None
        if kind == core.COOLING:
            self.air = QtWidgets.QLineEdit(self.item.air)
            self.air.setPlaceholderText("%s, as around it" % ui.study.air)
            row = QtWidgets.QHBoxLayout()
            row.addWidget(self.air, 1)
            row.addWidget(QtWidgets.QLabel("\u00b0C"))
            form.addRow("Air or water at", row)
            self.air.textChanged.connect(self.changed)
        if kind == core.HEATING:
            self.whole = QtWidgets.QCheckBox("The whole part gives it off")
            self.whole.setToolTip("Click any face of the part: the heat "
                                  "comes from all through it, as in a chip "
                                  "or a motor")
            self.whole.setChecked(self.item.whole)
            self.whole.toggled.connect(self.changed)
            form.addRow("", self.whole)
        self.flip = None
        if self.item.is_load and self.preset is None:
            self.flip = QtWidgets.QCheckBox("Flip direction")
            self.flip.setChecked(self.item.flip)
            self.flip.toggled.connect(self.changed)
            form.addRow("", self.flip)
        self.holds = {}
        if kind == core.PIN:
            for name, text in (("radial", "Fix radial direction"),
                               ("axial", "Fix axial direction"),
                               ("tangential", "Fix tangential direction")):
                w = self.holds[name] = QtWidgets.QCheckBox(text)
                w.setChecked(getattr(self.item, name))
                w.toggled.connect(self.changed)
                form.addRow("", w)
        self.name = QtWidgets.QLineEdit(self.item.name)
        self.name.setPlaceholderText(core.LABELS[kind])
        form.addRow("Name", self.name)
        self.said = QtWidgets.QLabel("")
        self.said.setWordWrap(True)
        layout.addWidget(self.said)
        row = QtWidgets.QHBoxLayout()
        row.addStretch(1)
        self.ok = QtWidgets.QPushButton("OK")
        self.ok.setDefault(True)
        self.again = QtWidgets.QPushButton("Apply")
        cancel = QtWidgets.QPushButton("Cancel")
        for b, slot in ((self.ok, self.accept), (cancel, self.reject),
                        (self.again, self.apply)):
            b.clicked.connect(slot)
            row.addWidget(b)
        self.again.setVisible(not self.editing)
        layout.addLayout(row)
        self.changed()

    def clear(self) -> None:
        self.item.targets = []
        self.changed()

    def take(self, target: core.Target) -> None:
        """A face, edge or corner clicked: on, or off again."""
        same = next((t for t in self.item.targets if t.same_as(target)),
                    None)
        if same is not None:
            self.item.targets.remove(same)
        else:
            self.item.targets.append(target)
        self.changed()

    def store(self) -> None:
        item = self.item
        item.name = self.name.text().strip()
        if self.value is not None:
            item.value = self.value.text().strip()
        if self.preset is not None:
            setattr(item, "factor" if item.kind == core.WIND else "density",
                    self.preset.currentData() or self.number.text().strip())
        if self.air is not None:
            item.air = self.air.text().strip()
        if self.whole is not None:
            item.whole = self.whole.isChecked()
        if self.flip is not None:
            item.flip = self.flip.isChecked()
        if self.way is not None:
            data = self.way.currentData()
            if data == "vector":
                try:
                    some = [float(v) for v in self.vector.text().replace(
                        ";", ",").split(",")]
                    if len(some) != 3 or not any(some):
                        raise ValueError
                    data = tuple(some)
                except ValueError:
                    raise core.StudyError(
                        "The vector is three numbers: 0, 0, -1")
            item.direction = data
        for name, w in self.holds.items():
            setattr(item, name, w.isChecked())

    def problem(self) -> str:
        """Why it cannot be kept yet, or nothing."""
        try:
            self.store()
            doc = self.ui.doc
            if self.item.kind == core.WIND:
                core.weather_of(doc, self.ui.study, self.item)
                return ""
            if not self.item.targets:
                return "Click what it goes on."
            shapes = [core.placed(doc, t) for t in self.item.targets]
            if None in shapes:
                return "Something it was on is not there any more."
            core.check(self.item, shapes)
            if self.item.is_heat:
                core.heat_of(doc, self.ui.study, self.item)
            if self.item.kind == core.WATER:
                core.weather_of(doc, self.ui.study, self.item)
            elif self.item.is_load:
                core.value_of(doc, self.item)
                if self.item.kind != core.PRESSURE:
                    core.vector_of(doc, self.item, shapes)
        except core.StudyError as exc:
            return str(exc)
        return ""

    def changed(self, *_a) -> None:
        if self.way is not None:
            free = self.way.currentData() == "vector"
            self.form.setRowVisible(self.vector, free)
        if self.preset is not None:
            self.form.setRowVisible(self.number,
                                    self.preset.currentData() is None)
        n = len(self.item.targets)
        self.pick.set_count(n, {"face": "face", "edge": "edge",
                                "vertex": "corner"}.get(
            self.item.targets[0].ref.kind if n else "face", "pick"))
        why = self.problem()
        self.ok.setEnabled(not why)
        self.again.setEnabled(not why)
        self.said.setText(why or self.worth())
        self.said.setStyleSheet("color: %s;" % (
            C.text_dim if not n or not why else C.warn))
        self.ui.preview(self.item)

    def worth(self) -> str:
        """What the wind or the water comes to."""
        if self.item.kind == core.WIND:
            got = core.weather_of(self.ui.doc, self.ui.study, self.item)
            return "%.4g km/h, %.3g N on a square metre" % (
                core.value_of(self.ui.doc, self.item) * 3.6,
                got["push"] * got["factor"] * 1e6)
        if self.item.kind == core.WATER:
            got = core.weather_of(self.ui.doc, self.ui.study, self.item)
            return "%.3g MPa at the bottom" % (got["per"] * got["depth"])
        return ""

    def apply(self) -> bool:
        if self.problem():
            return False
        self.ui.keep_item(self.item)
        kind, value = self.item.kind, self.item.value
        self.item = core.Item(kind=kind, value=value)
        self.name.setText("")
        self.changed()
        return True

    def accept(self) -> None:
        if self.problem():
            return
        self.ui.keep_item(self.item)
        super().accept()

    def done(self, result: int) -> None:
        self.ui.dialog_closed(self)
        super().done(result)


class SettingsDialog(QtWidgets.QDialog):
    """Mesh Settings: how fine, and whether to go on until it settles."""

    def __init__(self, ui: "Simulation") -> None:
        super().__init__(ui.host)
        self.setWindowTitle("Mesh Settings")
        form = QtWidgets.QFormLayout(self)
        s = ui.study
        self.fine = QtWidgets.QDoubleSpinBox()
        self.fine.setRange(0.2, 10.0)
        self.fine.setSingleStep(0.25)
        self.fine.setValue(s.fineness)
        self.fine.setToolTip("1 suits the model; 2 is elements half the "
                             "size, about eight times as many")
        form.addRow("Fineness", self.fine)
        self.turns = QtWidgets.QSpinBox()
        self.turns.setRange(0, 4)
        self.turns.setValue(s.refine)
        self.turns.setToolTip("Solved again on finer meshes, this many "
                              "times at most, until the highest stress "
                              "changes by less than 5%")
        form.addRow("Refine until it settles, at most", self.turns)
        self.shapes = QtWidgets.QSpinBox()
        self.shapes.setRange(1, 20)
        self.shapes.setValue(s.modes)
        self.shapes.setToolTip("How many shapes to look for, the lowest "
                               "first")
        form.addRow("Shapes", self.shapes)
        self.speed = QtWidgets.QLineEdit(s.speed)
        self.speed.setPlaceholderText("none")
        self.speed.setToolTip("The speed of a motor or a fan on it, turns a "
                              "minute: you are told if it comes too close "
                              "to one of the shapes")
        form.addRow("Motor speed, rpm", self.speed)
        self.air = QtWidgets.QLineEdit(s.air)
        form.addRow("Air around it, \u00b0C", self.air)
        self.still = QtWidgets.QDoubleSpinBox()
        self.still.setRange(0.0, 10000.0)
        self.still.setValue(s.still)
        self.still.setSuffix(" W/m\u00b2K")
        self.still.setToolTip(
            "What the air takes from every outside face you said nothing "
            "about: about 10 when it is still, with what the face radiates; "
            "0 for none")
        form.addRow("It takes", self.still)
        for w in (self.air, self.still):
            form.setRowVisible(w, s.kind == core.HEAT)
        self.keep = QtWidgets.QDoubleSpinBox()
        self.keep.setRange(5.0, 95.0)
        self.keep.setDecimals(0)
        self.keep.setValue(s.keep)
        self.keep.setSuffix(" %")
        self.keep.setToolTip("How much of the material is to be left")
        form.addRow("Keep", self.keep)
        self.thin = QtWidgets.QLineEdit(s.thin)
        self.thin.setPlaceholderText("as the mesh allows")
        self.thin.setToolTip("Ribs and struts no thinner than this, mm: "
                             "what your printer or cutter can make")
        form.addRow("No thinner than, mm", self.thin)
        for w in (self.keep, self.thin):
            form.setRowVisible(w, s.kind == core.SHAPE)
        form.setRowVisible(self.turns, s.kind == core.STRESS)
        form.setRowVisible(self.shapes, s.kind in (core.VIBRATION,
                                                   core.BUCKLING))
        form.setRowVisible(self.speed, s.kind == core.VIBRATION)
        self.size = QtWidgets.QLabel("")
        form.addRow("Element size", self.size)
        form.setRowVisible(self.size, s.kind != core.SHAPE)
        buttons = QtWidgets.QDialogButtonBox(
            QtWidgets.QDialogButtonBox.Ok | QtWidgets.QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)

        def show_size(*_a):
            shape = ui.whole_shape()
            self.size.setText("-" if shape is None else "%.3g mm" %
                              core.mesh_size(shape, self.fine.value()))
        self.fine.valueChanged.connect(show_size)
        show_size()


class StudyPanel(QtWidgets.QWidget):
    """What the study has, and what came out of it."""

    def __init__(self, ui: "Simulation") -> None:
        super().__init__()
        self.ui = ui
        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(6, 6, 6, 6)
        self.name = QtWidgets.QComboBox()
        self.name.activated.connect(
            lambda _i: ui.open(self.name.currentText()))
        layout.addWidget(self.name)
        self.kind = QtWidgets.QComboBox()
        for key, text in core.KINDS.items():
            self.kind.addItem(text, key)
        self.kind.setToolTip(
            "Stress: how it bends and what it takes.\nVibration: the "
            "speeds it rings at, and the shapes it rings in.\nBuckling: "
            "how much of the load it takes before it gives way sideways.\n"
            "Heat: how warm it gets, and where the heat goes.\n"
            "Lighter Shape: takes away the material that does little")
        self.kind.activated.connect(
            lambda _i: ui.set_kind(self.kind.currentData()))
        layout.addWidget(self.kind)
        self.tree = QtWidgets.QTreeWidget()
        self.tree.setHeaderHidden(True)
        self.tree.setMinimumHeight(170)
        self.tree.itemDoubleClicked.connect(self._double)
        self.tree.setContextMenuPolicy(QtCore.Qt.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self._menu)
        layout.addWidget(self.tree, 2)
        row = QtWidgets.QHBoxLayout()
        self.what = QtWidgets.QComboBox()
        for key, text, _unit in core.Result.FIELDS:
            self.what.addItem(text, key)
        self.scale = QtWidgets.QComboBox()
        for text, value in SCALES:
            self.scale.addItem(text, value)
        self.scale.setCurrentIndex(3)
        self.play = QtWidgets.QPushButton("Play")
        self.play.setCheckable(True)
        self.play.setToolTip("See it move, far more than it really does")
        self.play.toggled.connect(ui.play)
        for w in (self.what, self.scale):
            w.currentIndexChanged.connect(lambda _i: ui.show_result())
            row.addWidget(w, 1)
        row.addWidget(self.play)
        self.save = QtWidgets.QPushButton("Save as STL...")
        self.save.setToolTip("The shape that is left, to print it or to "
                             "draw a part after it")
        self.save.clicked.connect(lambda: ui.save_shape())
        self.save.hide()
        row.addWidget(self.save)
        self.results = QtWidgets.QWidget()
        inner = QtWidgets.QVBoxLayout(self.results)
        inner.setContentsMargins(0, 0, 0, 0)
        inner.addLayout(row)
        self.legend = Legend()
        inner.addWidget(self.legend)
        layout.addWidget(self.results)
        self.step = QtWidgets.QLabel("")
        self.step.setWordWrap(True)
        self.stop = QtWidgets.QPushButton("Stop")
        self.stop.clicked.connect(ui.stop)
        row = QtWidgets.QHBoxLayout()
        row.addWidget(self.step, 1)
        row.addWidget(self.stop)
        layout.addLayout(row)
        from .reportview import ReportView
        self.out = ReportView("", self)
        self.out.setMinimumHeight(120)
        layout.addWidget(self.out, 2)

    def sync(self) -> None:
        ui, s = self.ui, self.ui.study
        self.name.clear()
        names = [k.name for k in ui._studies()] or [s.name]
        if s.name not in names:
            names.append(s.name)
        self.name.addItems(names)
        self.name.setCurrentText(s.name)
        self.kind.setCurrentIndex(self.kind.findData(s.kind))
        self.tree.clear()
        for title, kinds in ((("Heat", core.HEATS),) if s.kind == core.HEAT
                             else (("Constraints", core.CONSTRAINTS),
                                   ("Loads", core.LOADS))):
            idle = title == "Loads" and s.kind == core.VIBRATION
            head = QtWidgets.QTreeWidgetItem(self.tree, [
                title + ("  (no part in this)" if idle else "")])
            for item in s.items:
                if item.kind not in kinds:
                    continue
                text = item.name
                if item.sized:
                    text += "  (%s %s)" % (item.value,
                                           core.UNITS[item.kind])
                row = QtWidgets.QTreeWidgetItem(head, [text])
                row.setIcon(0, icons.icon(ICONS[item.kind], 16))
                row.setData(0, QtCore.Qt.UserRole, item.id)
                if item.suppressed or idle:
                    row.setForeground(0, QtGui.QColor(C.text_dim))
            if title == "Loads" and s.gravity:
                row = QtWidgets.QTreeWidgetItem(head, ["Gravity"])
                row.setIcon(0, icons.icon("sim_gravity", 16))
                row.setData(0, QtCore.Qt.UserRole, -1)
            head.setExpanded(True)
        mesh = QtWidgets.QTreeWidgetItem(self.tree, [
            "Mesh  (fineness %g%s)" % (
                s.fineness, "" if not s.refine or s.kind != core.STRESS
                else ", up to %d finer" % s.refine)])
        mesh.setData(0, QtCore.Qt.UserRole, -2)
        if s.kind == core.HEAT:
            row = QtWidgets.QTreeWidgetItem(self.tree, [
                "Air around it  (%s \u00b0C, %s)" % (
                    s.air, "%g W/m\u00b2K" % s.still if s.still
                    else "takes nothing")])
            row.setData(0, QtCore.Qt.UserRole, -2)
        if s.kind == core.SHAPE:
            row = QtWidgets.QTreeWidgetItem(self.tree, [
                "Keep  (%.0f%%%s)" % (s.keep, ", no thinner than %s mm"
                                      % s.thin if s.thin.strip() else "")])
            row.setData(0, QtCore.Qt.UserRole, -2)
        if s.kind in (core.VIBRATION, core.BUCKLING):
            row = QtWidgets.QTreeWidgetItem(self.tree, [
                "Shapes  (%d)" % s.modes])
            row.setData(0, QtCore.Qt.UserRole, -2)
        if s.kind == core.VIBRATION:
            row = QtWidgets.QTreeWidgetItem(self.tree, [
                "Motor speed  (%s)" % (s.speed.strip() + " rpm"
                                       if s.speed.strip() else "none")])
            row.setData(0, QtCore.Qt.UserRole, -2)
        self.sync_run()

    def sync_run(self) -> None:
        ui = self.ui
        self.stop.setVisible(ui.running)
        self.results.setVisible(ui.result is not None)
        if ui.result is not None and not ui.running:
            self.step.setText("The model or the study has changed since: "
                              "Simulate again." if ui.stale else "")
            self.step.setStyleSheet("color: %s;" % C.warn)

    def offer(self, result) -> None:
        """What there is to look at in it: stresses, or one shape of
        several."""
        shapes = isinstance(result, core.ModesResult)
        some = [(result.title(i), i) for i in range(len(result.shapes))] \
            if shapes else [(text, key) for key, text, _u in result.FIELDS]
        was = self.what.currentData()
        self.what.blockSignals(True)
        self.what.clear()
        for text, key in some:
            self.what.addItem(text, key)
        self.what.setCurrentIndex(max(0, self.what.findData(was)))
        self.what.blockSignals(False)
        self.scale.setVisible(isinstance(result, core.Result))
        self.play.setVisible(shapes)
        left = isinstance(result, core.ShapeResult)
        self.what.setVisible(not left)
        self.save.setVisible(left)

    def _double(self, row, _column=0) -> None:
        self.ui.edit(row.data(0, QtCore.Qt.UserRole))

    def _menu(self, pos) -> None:
        row = self.tree.itemAt(pos)
        key = row.data(0, QtCore.Qt.UserRole) if row is not None else None
        if key is None:
            return
        menu = self.menu(key)
        menu.exec(self.tree.viewport().mapToGlobal(pos))

    def menu(self, key: int) -> QtWidgets.QMenu:
        menu = QtWidgets.QMenu(self)
        menu.addAction("Edit...", lambda: self.ui.edit(key))
        if key == -1:
            menu.addAction("Delete", lambda: self.ui.gravity(False))
        elif key and key > 0:
            item = self.ui.study.item(key)
            menu.addAction("Unsuppress" if item.suppressed else "Suppress",
                           lambda: self.ui.suppress(key))
            menu.addAction("Delete", lambda: self.ui.delete_item(key))
        return menu


class Simulation(QtCore.QObject):
    """The environment, for the main window."""

    stepped = QtCore.Signal(str)
    finished = QtCore.Signal(object)
    TITLE = "Simulation"
    HELLO = ("Say what holds it and what pushes on it, then Simulate.")

    def __init__(self, host) -> None:
        super().__init__(host)
        self.host = host
        self.active = False
        self.study = core.Study()
        # the ribbon's panels that go with some kinds of study only
        self.groups: List[Any] = []
        self.result: Optional[core.Result] = None
        self.stale = False
        self.running = False
        self.failed = ""
        self.panel: Optional[StudyPanel] = None
        self.dock: Optional[QtWidgets.QDockWidget] = None
        self.dialog: Optional[ItemDialog] = None
        self._entered = None
        self._solving: Optional[core.Solving] = None
        self._folder = ""
        self._marks: List[Any] = []
        self._map: List[Any] = []
        self._preview: Optional[core.Item] = None
        self._taking = False
        # the same picture further and further along, one shown at a time
        self._frames: List[List[Any]] = []
        self._at = 0
        self._clock = QtCore.QTimer(self)
        self._clock.setInterval(45)
        self._clock.timeout.connect(self._tick)
        self.stepped.connect(self._on_step)
        self.finished.connect(self._on_finished)

    # what another kind of study has of its own

    def _tab(self) -> str:
        from . import main_window as mw
        return mw.TAB_SIMULATION

    def _studies(self) -> List[Any]:
        return core.studies_of(self.doc)

    def _blank(self, fresh: bool = False):
        return core.Study(core.fresh_name(self.doc)) if fresh \
            else core.Study()

    def _make_panel(self) -> QtWidgets.QWidget:
        return StudyPanel(self)

    @property
    def viewport(self):
        return self.host.viewport

    @property
    def doc(self):
        return self._entered if self._entered is not None \
            else self.host.active_document

    @property
    def in_assembly(self) -> bool:
        return hasattr(self.doc, "occurrences")

    def say(self, text: str) -> None:
        self.host.status_message.setStyleSheet("")
        self.host.status_message.setText(text)

    # -- in and out

    def enter(self) -> bool:
        if self.active:
            return True
        doc = self.host.active_document
        if doc is None or not (hasattr(doc, "occurrences")
                               or hasattr(doc, "features")):
            return False
        for other in self.host.simulations:
            other.leave()
        self.active, self._entered = True, doc
        self.result, self.stale, self.failed = None, False, ""
        some = self._studies()
        self.study = some[0] if some else self._blank()
        if self.dock is None:
            self.panel = self._make_panel()
            self.dock = QtWidgets.QDockWidget(self.TITLE, self.host)
            self.dock.setObjectName(self.TITLE + "Dock")
            self.dock.setWidget(self.panel)
            self.host.addDockWidget(QtCore.Qt.RightDockWidgetArea, self.dock)
            self.host.resizeDocks([self.dock], [330], QtCore.Qt.Horizontal)
        self.dock.show()
        self.host.ribbon.set_tab_visible(self._tab(), True)
        self.host.ribbon.show_tab(self._tab())
        self.host.view_picker = self.on_selection
        self._mode = self.viewport.selection_mode
        self.viewport.set_selection_mode("annotate")
        self.panel.out.setPlainText("")
        self.panel.step.setText(self.HELLO)
        self.sync()
        return True

    def leave(self) -> None:
        if not self.active:
            return
        from . import main_window as mw
        self.stop()
        if self.dialog is not None:
            self.dialog.close()
        self.clear_map()
        self._clear_marks()
        self.active = False
        if getattr(self.host, "view_picker", None) == self.on_selection:
            self.host.view_picker = None
        self.dock.hide()
        self.host.ribbon.set_tab_visible(self._tab(), False)
        same = self.host.active_document is self._entered
        self._entered = None
        self.result = None
        if same:
            self.viewport.set_selection_mode(self._mode)
            self.host.ribbon.show_tab(
                mw.TAB_ASSEMBLE if self.host.in_assembly else mw.TAB_MODEL)
        self.viewport.redraw()

    def sync(self) -> None:
        self.panel.sync()
        for group in self.groups:
            group.setVisible((group.title == "Heat")
                             == (self.study.kind == core.HEAT))
        self._draw_marks()

    # -- studies

    def _keep(self) -> None:
        core.keep(self.doc, self.study)
        self.doc.modified = True
        self.host._update_title()
        self._outdated()
        if self.result is None:
            # what was said about it before may not be so any more
            self.panel.step.setText("")
        self.sync()

    def _outdated(self) -> None:
        if self.result is not None:
            self.stale = True

    def new(self) -> None:
        self.doc.push_undo()
        self.study = self._blank(True)
        self.drop_result()
        self._keep()

    def open(self, name: str) -> None:
        for s in self._studies():
            if s.name == name and name != self.study.name:
                self.study = s
                self.drop_result()
                self.sync()

    def set_kind(self, kind: str) -> None:
        """Another question about the same supports and loads."""
        if kind == self.study.kind:
            return
        self.doc.push_undo()
        self.study.kind = kind
        self.drop_result()
        self._keep()

    def rename(self, name: str = "") -> None:
        if not name:
            name, ok = QtWidgets.QInputDialog.getText(
                self.host, "Rename Study", "Name", text=self.study.name)
            if not ok:
                return
        name = name.strip()
        if not name or name == self.study.name:
            return
        if name in [s.name for s in self._studies()]:
            self.say("There is a study called %s already." % name)
            return
        self.doc.push_undo()
        was, self.study.name = self.study.name, name
        core.keep(self.doc, self.study, was)
        self.host._update_title()
        self.sync()

    def delete_study(self) -> None:
        self.doc.push_undo()
        core.drop(self.doc, self.study.name)
        some = self._studies()
        self.study = some[0] if some else self._blank()
        self.drop_result()
        self.host._update_title()
        self.sync()

    # -- supports and loads

    def add(self, kind: str) -> ItemDialog:
        return self._open_dialog(ItemDialog(self, kind))

    def edit(self, key: Optional[int]):
        if key == -2:
            return self.settings()
        if key == -1:
            return self.gravity()
        item = self.study.item(key) if key else None
        if item is not None:
            return self._open_dialog(ItemDialog(self, item.kind, item))
        return None

    def _open_dialog(self, dialog: ItemDialog) -> ItemDialog:
        if self.dialog is not None:
            self.dialog.close()
        self.show_model()
        self.dialog = dialog
        self.viewport.set_selection_mode("annotate")
        self.viewport.clear_selection()
        corner = self.viewport.mapToGlobal(QtCore.QPoint(24, 24))
        dialog.move(corner)
        dialog.show()
        self.preview(dialog.item)
        self.say("%s: click what it goes on." % dialog.windowTitle())
        return dialog

    def dialog_closed(self, dialog) -> None:
        if self.dialog is dialog:
            self.dialog = None
            self._preview = None
            if self.active:
                self._draw_marks()
                self.say("")

    def keep_item(self, item: core.Item) -> None:
        self.doc.push_undo()
        old = self.study.item(item.id) if item.id else None
        if old is not None:
            self.study.items[self.study.items.index(old)] = item
            item.name = item.name or old.name
        else:
            self.study.add(item)
        self._keep()

    def suppress(self, key: int) -> None:
        self.doc.push_undo()
        item = self.study.item(key)
        item.suppressed = not item.suppressed
        self._keep()

    def delete_item(self, key: int) -> None:
        self.doc.push_undo()
        self.study.items = [i for i in self.study.items if i.id != key]
        self._keep()

    def gravity(self, on: Optional[bool] = None) -> None:
        """Gravity on, off, or asked which way."""
        if on is None:
            ways = [t for t, d in WAYS if d and d != "vector"]
            now = next((t for t, d in WAYS if d == tuple(self.study.down)),
                       "-Z")
            text, ok = QtWidgets.QInputDialog.getItem(
                self.host, "Gravity", "Down is", ways, ways.index(now),
                False)
            if not ok:
                return
            self.doc.push_undo()
            self.study.down = tuple(float(v) for v in dict(WAYS)[text])
            self.study.gravity = True
        else:
            self.doc.push_undo()
            self.study.gravity = on
        self._keep()

    def settings(self) -> None:
        dialog = SettingsDialog(self)
        if dialog.exec() == QtWidgets.QDialog.Accepted:
            self.doc.push_undo()
            self.study.fineness = dialog.fine.value()
            self.study.refine = dialog.turns.value()
            self.study.modes = dialog.shapes.value()
            self.study.speed = dialog.speed.text().strip()
            self.study.air = dialog.air.text().strip() or "22"
            self.study.still = dialog.still.value()
            self.study.keep = dialog.keep.value()
            self.study.thin = dialog.thin.text().strip()
            self._keep()

    def whole_shape(self):
        some = [b.shape for b in core.bodies_of(self.doc, self.study)]
        return kernel.compound(some) if some else None

    # -- picking

    def on_selection(self) -> None:
        """A click on the model: into the dialog that is open."""
        if self._taking or self.dialog is None:
            return
        targets = self.picked()
        self._taking = True
        try:
            self.viewport.clear_selection()
        finally:
            self._taking = False
        for target in targets:
            self.dialog.take(target)

    def picked(self) -> List[core.Target]:
        out = []
        if self.in_assembly:
            for oid, shape in self.viewport.selected_component_shapes():
                occurrence = self.doc.occurrence(oid)
                if occurrence is not None:
                    out.append(core.capture(
                        self.doc, occurrence.unplaced(shape), oid))
        else:
            for shape in self.viewport.selected_shapes():
                out.append(core.capture(self.doc, shape))
        return [t for t in out if t is not None]

    # -- what is drawn

    def _clear_marks(self) -> None:
        self.viewport.remove_drawn(self._marks)
        self._marks = []

    def preview(self, item: core.Item) -> None:
        self._preview = item
        self._draw_marks()

    def _draw_marks(self) -> None:
        """Every support and load, where it is and which way it pushes."""
        self._clear_marks()
        if not self.active:
            return
        items = [i for i in self.study.items if not i.suppressed
                 and i.is_heat == (self.study.kind == core.HEAT)]
        if self._preview is not None:
            items = [i for i in items if i.id != self._preview.id]
            items.append(self._preview)
        try:
            box = kernel.bounding_box(self.whole_shape())
            size = max(box[3] - box[0], box[4] - box[1], box[5] - box[2])
        except Exception:                               # noqa: BLE001
            return
        coloured = bool(self._map)
        tops = []
        with self.viewport.collecting() as drawn:
            for item in items:
                shapes = [s for s in (core.placed(self.doc, t)
                                      for t in item.targets)
                          if s is not None]
                colour = WARMTH.get(item.kind) or (
                    PUSHED if item.is_load else HELD)
                for shape in shapes:
                    if not coloured:
                        self.viewport.draw_tint(shape, colour, False)
                if item.is_load and shapes:
                    tops += self._arrows(item, shapes, colour, size * 0.12)
                elif item.kind == core.WIND:
                    tops += self._gusts(item, box, colour, size * 0.2)
            if self.study.gravity and self.study.kind != core.HEAT:
                middle = [(box[i] + box[i + 3]) / 2 for i in range(3)]
                tops += self.viewport.draw_arrow(
                    middle, self.study.down, "#6a5acd", size * 0.15,
                    preview=False) or []
        self._marks = drawn
        self.viewport.on_top([d for d in tops if d is not None])
        self.viewport.redraw()

    def _gusts(self, item, box, colour: str, length: float) -> List[Any]:
        """The wind: arrows before the model, on their way to it."""
        way = np.array(item.direction or (1, 0, 0), float)
        way /= np.linalg.norm(way)
        low, high = np.array(box[:3]), np.array(box[3:])
        middle, half = (low + high) / 2, (high - low) / 2
        across = np.cross(way, np.eye(3)[int(np.abs(way).argmin())])
        across /= np.linalg.norm(across)
        up = np.cross(way, across)
        start = middle - way * (np.abs(way) @ half + length * 1.3)
        out: List[Any] = []
        for i in (-0.6, 0.6):
            for j in (-0.6, 0.6):
                at = start + across * (np.abs(across) @ half) * i \
                    + up * (np.abs(up) @ half) * j
                out += self.viewport.draw_arrow(
                    tuple(at), tuple(way), colour, length,
                    preview=False) or []
        return out

    def _arrows(self, item, shapes, colour: str, length: float) -> List[Any]:
        out: List[Any] = []
        for shape in shapes:
            try:
                if item.kind in (core.PRESSURE, core.WATER):
                    way = core.outward(shape)
                    if way is None:
                        continue
                    way = way if item.flip else -way
                else:
                    way = core.vector_of(self.doc, item, shapes)
            except core.StudyError:
                continue
            at = np.array(core.a_point_on(shape))
            # it ends on the face when it pushes, starts there when it pulls
            face = core.outward(shape) if shape.ShapeType() == \
                kernel.TopAbs_FACE else None
            pulls = face is not None and float(np.dot(face, way)) > 0.2
            start = at if pulls else at - way * length
            out += self.viewport.draw_arrow(
                tuple(start), tuple(way), colour, length,
                preview=False) or []
        return out

    # -- solving

    def simulate(self, wait: bool = False) -> bool:
        """Start; the answer comes to ``finished``.  ``wait`` runs it here,
        for a test."""
        if self.running or not self.active:
            return False
        if self.dialog is not None:
            self.dialog.close()
        self.failed = ""
        missing = core.available()
        if missing:
            self._on_finished(core.StudyError(missing))
            return False
        self._folder = tempfile.mkdtemp(prefix="ic_study_")
        QtWidgets.QApplication.setOverrideCursor(QtCore.Qt.WaitCursor)
        try:
            job = core.prepare(self.doc, self.study, self._folder)
        except Exception as exc:                        # noqa: BLE001
            self._on_finished(exc)
            return False
        finally:
            QtWidgets.QApplication.restoreOverrideCursor()
        self.running = True
        self.stale = False
        self.panel.step.setStyleSheet("")
        self._on_step("Meshing")
        self.panel.sync_run()
        study = core.Study.from_dict(self.study.to_dict())

        def work() -> None:
            try:
                got = core.solve(job, study, self.stepped.emit,
                                 self._started)
            except Exception as exc:                    # noqa: BLE001
                got = exc
            self.finished.emit(got)
        if wait:
            work()
        else:
            threading.Thread(target=work, daemon=True).start()
        return True

    def _started(self, solving: core.Solving) -> None:
        self._solving = solving
        if not self.running:
            solving.stop()

    def stop(self) -> None:
        if self.running and self._solving is not None:
            self._solving.stop()

    def _on_step(self, text: str) -> None:
        if self.panel is not None:
            self.panel.step.setText(text + "...")

    def _on_finished(self, got) -> None:
        self.running = False
        self._solving = None
        folder, self._folder = self._folder, ""
        if folder:
            shutil.rmtree(folder, ignore_errors=True)
        if not self.active:
            return
        if isinstance(got, Exception):
            self.failed = str(got) or type(got).__name__
            self.panel.step.setStyleSheet("color: %s;" % C.warn)
            self.panel.stop.hide()
            self.panel.step.setText(
                "Stopped." if self.failed == "stopped" else
                self.failed[:1].upper() + self.failed[1:] + ".")
            return
        self.result = got
        self._done(got)

    def _done(self, got) -> None:
        self.panel.out.setPlainText("\n".join(got.lines()))
        self.panel.offer(got)
        self.panel.sync_run()
        self.show_result()
        if not isinstance(got, core.Result):
            self.say(got.lines()[0])
            return
        self.say("Highest stress %.4g MPa, moves %.4g mm" % (
            got.summary["max_stress"], got.summary["max_displacement"]))

    # -- results

    def scale(self) -> float:
        if isinstance(self.result, core.ModesResult):
            return self.result.scale
        if isinstance(self.result, core.HeatResult):
            return 0.0
        data = self.panel.scale.currentData()
        if data == -1.0:
            return 1.0
        return data * core.natural_scale(self.result) if data else 0.0

    def show_result(self) -> None:
        if self.result is None or not self.active:
            return
        self.clear_map(False)
        if isinstance(self.result, core.ShapeResult):
            return self._show_shape()
        what = self.panel.what.currentData()
        if isinstance(self.result, core.ModesResult):
            self.result.pick, what = int(what), "displacement"
        _key, title, unit = next(f for f in self.result.FIELDS
                                 if f[0] == what)
        scale = self.scale()
        shown = core.bands(self.result, what, scale)
        self.panel.legend.show_bands(
            shown, title + (", %s" % unit if unit else ""))
        values = self.result.values(what)
        # the worst place: the least of a safety factor, or of a squeeze
        at = int(values.argmin() if what in ("safety", "third")
                 else np.abs(values).argmax())
        where = self.result.x[at] + scale * self.result.u[at]
        self.viewport.set_bodies_shown(False)
        with self.viewport.collecting() as drawn:
            solid = len(self.viewport.draw_colour_mesh(
                shown.points, shown.triangles, shown.colours))
            self.viewport.draw_point([float(v) for v in where], C.text, 3.0)
            # in a box of its own, or it is lost against the colours
            words = self.result.title(self.result.pick).split(": ")[1] \
                if isinstance(self.result, core.ModesResult) \
                else "%s %.4g %s" % ("Min" if what in ("safety", "third")
                                     else "Max", values[at], unit)
            data, size = card([words], C.text, C.panel,
                self.viewport.pixel_ratio())
            up = self.viewport.view_span() * 0.03
            self.viewport.draw_card(data, size, [
                float(where[i]) + (up if i == 2 else 0.0) for i in range(3)])
        self._map = drawn
        self.viewport.on_top(drawn[solid:])
        self._draw_marks()
        if self.panel.play.isChecked() and isinstance(
                self.result, core.ModesResult):
            self.play(True)

    def _show_shape(self) -> None:
        """What is left, inside the block it came from."""
        got = self.result
        self.panel.legend.show_bands(None, "")
        self.viewport.set_bodies_shown(False)
        with self.viewport.collecting() as drawn:
            self.viewport.draw_colour_mesh(got.x, got.tris, np.tile(
                (0.80, 0.55, 0.16), (len(got.x), 1)))
            self.viewport.draw_ghost(self.whole_shape(), "#4a6072", 0.93)
        self._map = drawn
        self._draw_marks()

    def save_shape(self, path: str = "") -> str:
        if not isinstance(self.result, core.ShapeResult):
            return ""
        if not path:
            path, _kind = QtWidgets.QFileDialog.getSaveFileName(
                self.host, "Save as STL", "%s lighter.stl" % self.doc.title,
                "STL (*.stl)")
        if not path:
            return ""
        try:
            self.result.save(path)
        except OSError as exc:
            self.say("It could not be saved: %s" % exc)
            return ""
        self.say("Saved %s" % path)
        return path

    def play(self, on: bool) -> None:
        """Move it to and fro in the shape shown, or let it rest."""
        self._rest()
        if not on:
            if self._map:
                self.viewport.show_drawn(self._map, True)
                self.viewport.redraw()
            return
        if not isinstance(self.result, core.ModesResult):
            return
        if not self._map:
            return self.show_result()
        QtWidgets.QApplication.setOverrideCursor(QtCore.Qt.WaitCursor)
        try:
            for i in range(FRAMES):
                shown = core.bands(
                    self.result, "displacement", self.result.scale
                    * math.sin(math.pi * (i / (FRAMES - 1) - 0.5)))
                with self.viewport.collecting() as drawn:
                    self.viewport.draw_colour_mesh(
                        shown.points, shown.triangles, shown.colours)
                self.viewport.show_drawn(drawn, False)
                self._frames.append(drawn)
        finally:
            QtWidgets.QApplication.restoreOverrideCursor()
        self.viewport.show_drawn(self._map, False)
        self._at = 0
        self._tick()
        self._clock.start()

    def _tick(self) -> None:
        if not self._frames:
            return self._clock.stop()
        there = 2 * (FRAMES - 1)

        def frame(n):
            return self._frames[min(n % there, there - n % there)]
        was, now = frame(self._at), frame(self._at + 1)
        self._at += 1
        self.viewport.show_drawn(now, True)
        self.viewport.show_drawn(was, False)
        self.viewport.redraw()

    def _rest(self) -> None:
        self._clock.stop()
        for drawn in self._frames:
            self.viewport.remove_drawn(drawn)
        self._frames = []

    def clear_map(self, redraw: bool = True) -> None:
        self._rest()
        if self._map:
            self.viewport.remove_drawn(self._map)
            self._map = []
            self.viewport.set_bodies_shown(True)
            if redraw:
                self.viewport.redraw()

    def show_model(self) -> None:
        """The model itself again, without its colours."""
        self.clear_map()
        self._draw_marks()

    def toggle_result(self) -> None:
        if self._map:
            self.show_model()
        else:
            self.show_result()

    def drop_result(self) -> None:
        self.result, self.stale = None, False
        self.clear_map()
        if self.panel is not None:
            self.panel.legend.show_bands(None, "")
            self.panel.out.setPlainText("")
            self.panel.step.setText("")

    def model_changed(self) -> None:
        """After a rebuild or an undo: what is drawn is of the old model."""
        if not self.active or self.doc is not self.host.active_document:
            return
        some = {s.name: s for s in self._studies()}
        self.study = some.get(self.study.name) or next(
            iter(some.values()), self._blank())
        self._outdated()
        self.clear_map()
        self.viewport.set_selection_mode("annotate")
        self.sync()

    def report(self) -> str:
        """What the study is and what came out, as text."""
        s = self.study
        out = ["%s: %s" % (self.doc.title, s.name), ""]
        for item in s.items:
            if not item.suppressed:
                out.append("%s%s" % (item.name, "" if not item.sized else
                                     ", %s %s" % (item.value,
                                                  core.UNITS[item.kind])))
        if s.gravity:
            out.append("Gravity")
        return "\n".join(out + [""] + (self.result.lines()
                                       if self.result else []))
