"""The Sketch tab's Pattern panel (GitHub #63): Rectangular, Circular and
Mirror for the geometry picked in a sketch, as Inventor's sketch has them.

The geometry is what is picked when the dialog opens, or picked again and
taken with Use Selection.  Mirror's line is a line among the picked ones,
a construction line first, or one taken on its own with its button.
The copies are drawn as a preview while the values change; OK keeps them
as one undo step.
"""
from __future__ import annotations

import math
from typing import List, Optional

from PySide6 import QtCore, QtWidgets

from . import icons
from .theme import C


def _num(text: str, fallback: float = 0.0) -> float:
    try:
        return float(str(text).replace(",", "."))
    except ValueError:
        return fallback


class SketchPatternDialog(QtWidgets.QDialog):
    TITLES = {"rect": "Rectangular Pattern", "circ": "Circular Pattern",
              "mirror": "Mirror"}
    ICONS = {"rect": "pattern", "circ": "pattern_circ", "mirror": "mirror"}

    def __init__(self, host, kind: str) -> None:
        super().__init__(host)
        self.host, self.kind = host, kind
        self.editor = host.editor
        self.setWindowTitle(self.TITLES[kind])
        self.setWindowIcon(icons.icon(self.ICONS[kind], 24))
        self.geometry: List[int] = []
        self.line: Optional[int] = None
        self._before = None

        layout = QtWidgets.QVBoxLayout(self)
        form = QtWidgets.QFormLayout()
        layout.addLayout(form)
        self.picked = QtWidgets.QLabel("")
        take = QtWidgets.QPushButton("Use Selection")
        take.setToolTip("Take what is picked in the sketch now")
        take.clicked.connect(self._take_selection)
        row = QtWidgets.QHBoxLayout()
        row.addWidget(self.picked, 1)
        row.addWidget(take)
        form.addRow("Geometry", row)

        def line(text):
            w = QtWidgets.QLineEdit(text)
            w.textChanged.connect(self.preview)
            return w

        if kind == "rect":
            self.angle = line("0")
            self.angle.setToolTip("The first direction, in degrees from the "
                                  "sketch's X axis; the second is square "
                                  "to it")
            form.addRow("Direction", self.angle)
            self.count = QtWidgets.QSpinBox()
            self.count.setRange(1, 500)
            self.count.setValue(3)
            self.count.valueChanged.connect(self.preview)
            form.addRow("Count", self.count)
            self.spacing = line("20")
            form.addRow("Spacing", self.spacing)
            self.second = QtWidgets.QCheckBox("Direction 2")
            self.second.toggled.connect(self._sync)
            form.addRow("", self.second)
            self.count2 = QtWidgets.QSpinBox()
            self.count2.setRange(1, 500)
            self.count2.setValue(2)
            self.count2.valueChanged.connect(self.preview)
            form.addRow("Count 2", self.count2)
            self.spacing2 = line("20")
            form.addRow("Spacing 2", self.spacing2)
            self.form = form
        elif kind == "circ":
            self.cx = line("0")
            self.cy = line("0")
            centre = QtWidgets.QHBoxLayout()
            centre.addWidget(self.cx)
            centre.addWidget(self.cy)
            use = QtWidgets.QPushButton("Picked Point")
            use.setToolTip("The centre at the point picked in the sketch, "
                           "or a circle's centre")
            use.clicked.connect(self._take_centre)
            centre.addWidget(use)
            form.addRow("Centre", centre)
            self.count = QtWidgets.QSpinBox()
            self.count.setRange(2, 500)
            self.count.setValue(6)
            self.count.valueChanged.connect(self.preview)
            form.addRow("Count", self.count)
            self.angle = line("360")
            form.addRow("Angle", self.angle)
        else:
            self.line_label = QtWidgets.QLabel("")
            use = QtWidgets.QPushButton("Selected Line")
            use.setToolTip("The one line picked in the sketch now becomes "
                           "the mirror line")
            use.clicked.connect(self._take_line)
            row = QtWidgets.QHBoxLayout()
            row.addWidget(self.line_label, 1)
            row.addWidget(use)
            form.addRow("Mirror Line", row)

        self.note = QtWidgets.QLabel("")
        self.note.setWordWrap(True)
        layout.addWidget(self.note)
        buttons = QtWidgets.QDialogButtonBox(
            QtWidgets.QDialogButtonBox.Ok | QtWidgets.QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.apply)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self._take_selection()
        self._sync()

    # -- what it works on ---------------------------------------------------

    def _take_selection(self) -> None:
        sketch = self.editor.sketch
        picked = [e for e in self.editor.selected_entities
                  if e in sketch.entities]
        if self.kind == "mirror":
            lines = [e for e in picked if sketch.entities[e].kind == "line"]
            if self.line is None and lines:
                # a construction line among them is the mirror, as one is
                # usually drawn for it; else the last line picked
                cons = [e for e in lines if sketch.entities[e].construction]
                self.line = (cons or [lines[-1]])[0] if len(picked) > 1 \
                    else None
            picked = [e for e in picked if e != self.line]
        self.geometry = picked
        self._sync()

    def _take_line(self) -> None:
        sketch = self.editor.sketch
        lines = [e for e in self.editor.selected_entities
                 if e in sketch.entities and sketch.entities[e].kind == "line"]
        if len(lines) == 1:
            self.line = lines[0]
            self.geometry = [e for e in self.geometry if e != self.line]
        self._sync()

    def _take_centre(self) -> None:
        sketch = self.editor.sketch
        pid = next(iter(self.editor.selected_points), None) \
            if self.editor.selected_points else None
        if pid is None:
            circle = next((e for e in self.editor.selected_entities
                           if e in sketch.entities and sketch.entities[e].kind
                           in ("circle", "arc")), None)
            if circle is not None:
                pid = sketch.entities[circle].points[0]
                self.geometry = [e for e in self.geometry if e != circle] \
                    or self.geometry
        if pid is not None and pid in sketch.points:
            p = sketch.points[pid]
            self.cx.setText("%g" % round(p.x, 6))
            self.cy.setText("%g" % round(p.y, 6))
        self._sync()

    def _sync(self) -> None:
        n = len(self.geometry)
        self.picked.setText("%d picked" % n if n else
                            "Pick geometry in the sketch, then Use Selection")
        if self.kind == "rect":
            on = self.second.isChecked()
            self.form.setRowVisible(self.count2, on)
            self.form.setRowVisible(self.spacing2, on)
        if self.kind == "mirror":
            self.line_label.setText(
                "line %d" % self.line if self.line is not None else
                "Pick a line, then Selected Line")
        self.preview()

    # -- the copies ---------------------------------------------------------

    def _make(self, sketch) -> List[int]:
        if not self.geometry:
            return []
        if self.kind == "rect":
            return sketch.pattern_rect(
                self.geometry, _num(self.angle.text()), self.count.value(),
                _num(self.spacing.text(), 20.0),
                self.count2.value() if self.second.isChecked() else 1,
                _num(self.spacing2.text(), 20.0))
        if self.kind == "circ":
            return sketch.pattern_circ(
                self.geometry, (_num(self.cx.text()), _num(self.cy.text())),
                self.count.value(), _num(self.angle.text(), 360.0))
        if self.line is None:
            return []
        return sketch.mirror(self.geometry, self.line)

    def preview(self) -> None:
        """The copies drawn faintly over the sketch, nothing kept yet."""
        vp = self.editor.viewport
        vp.clear_preview()
        sketch = self.editor.sketch
        if sketch is None:
            return
        from ..core.sketch import Sketch
        trial = Sketch.from_dict(sketch.to_dict())
        try:
            made = self._make(trial)
        except Exception as exc:                            # noqa: BLE001
            self.note.setText(str(exc))
            return
        self.note.setText("")
        from ..core import kernel
        for eid in made:
            try:
                edge = kernel._sketch_edge(trial, eid)
            except Exception:                               # noqa: BLE001
                edge = None
            if edge is not None:
                vp.draw_shape(edge, C.sketch_hover, 1.6, preview=True)
        vp.redraw()

    def apply(self) -> None:
        if not self.geometry:
            self.note.setText("Pick the geometry first.")
            return
        if self.kind == "mirror" and self.line is None:
            self.note.setText("Pick the mirror line first.")
            return
        self.editor.viewport.clear_preview()
        self.editor.begin_change()
        try:
            made = self._make(self.editor.sketch)
        except Exception as exc:                            # noqa: BLE001
            self.note.setText(str(exc))
            return
        self.editor._touch()
        self.host.status_message.setStyleSheet("")
        self.host.status_message.setText(
            "%s: %d new piece(s)." % (self.TITLES[self.kind], len(made)))
        self.accept()

    def reject(self) -> None:
        self.editor.viewport.clear_preview()
        self.editor.viewport.redraw()
        super().reject()


def open_pattern(host, kind: str) -> Optional[SketchPatternDialog]:
    if not host.editor.active:
        return None
    dialog = SketchPatternDialog(host, kind)
    dialog.show()
    host._sketch_pattern_dialog = dialog
    return dialog
