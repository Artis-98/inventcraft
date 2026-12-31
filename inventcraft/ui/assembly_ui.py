"""The assembly workspace: placing components and constraining them.

This is the counterpart to the part modeller's feature dialogs.  The same
rules apply: dialogs are non-modal so the viewport stays live and geometry
can be picked while one is open, every change rebuilds the real assembly
rather than a preview of it, and Cancel restores the snapshot taken when the
dialog opened.
"""

from __future__ import annotations

import copy
import json
import math
import os
import shutil
import weakref
from typing import Any, Dict, List, Optional, Sequence

from PySide6 import QtCore, QtGui, QtWidgets

from OCP.TopAbs import TopAbs_EDGE, TopAbs_FACE
from OCP.TopLoc import TopLoc_Location

from ..core import constraints3d, fileformat, kernel, undostep
from ..core.assembly import (
    AssemblyConstraint, AssemblyDocument, AssemblyReport, Attachment,
    Occurrence,
)
from ..core.constraints3d import (
    ANGLE, FLIP_LABELS, FLUSH, PARALLEL, KIND_HINTS, KIND_LABELS, MATE, OFFSET_LABELS,
    SOLUTION_HINTS, SOLUTIONS, TYPES, type_of,
)
from . import i18n, icons
from .assembly_browser import AssemblyBrowser
from .cadform import group, heading, option_button, row
from .theme import C
from .widgets import (
    DocumentView, ExpressionEdit, FormRows, SegmentedControl, SelectionField,
)

# Assembly relationships get their own glyphs rather than borrowing the
# sketch ones.  They used to borrow them, and somebody on r/AutodeskInventor
# read the result exactly as it was drawn: "Insert looks like concentric
# and Flush looks like parallel."  They were the concentric and parallel
# icons.  These say what happens to two solids instead.
KIND_ICONS = {
    # and Constrain's own, as the type it starts on; the solutions under it
    # have a sign each
    "mate": "c3d_constrain",
    "flush": "c3d_flush",
    "angle": "c3d_angle",
    "tangent": "c3d_tangent",
    "insert": "c3d_insert",
    "parallel": "c3d_parallel",
}

# how far apart newly placed components are set down, as a fraction of what
# is already there - dropping everything on the origin just buries it
PLACE_GAP = 20.0

# first pick, then second.  Two colours rather than one because when the
# arrows end up nose to nose there is otherwise no telling them apart.
# the first pick blue and the second purple, on the part, on its arrow
# and under its button in the dialog, the way Inventor tells them apart
PICK_COLOURS = ("#3d8bff", "#b05cff")
ARROW_COLOURS = PICK_COLOURS


# how see-through a component marked Transparent is drawn
TRANSPARENT = 0.65

class NumberPick(SelectionField):
    """One of the references of a constraint, edged in the colour its pick
    is shown in; the whole of what it holds is its tip."""

    def __init__(self, label: str, number: int, needed: bool = True) -> None:
        self.number, self.tip = number, ""
        super().__init__(label, needed=needed)
        self.button.setAccessibleName(label)
        self.clear_btn.hide()
        self.words_changed()

    def words_changed(self) -> None:
        super().words_changed()
        self.clear_btn.hide()
        held = self.count.text() if self.filled else ""
        self.button.setText(self.button.fontMetrics().elidedText(
            self.button.text(), QtCore.Qt.ElideMiddle, 170))
        self.button.setToolTip("\n".join(
            w for w in (self.prompt + (": " + held if held else ""),
                        getattr(self, "tip", "")) if w))


def _said(signs: QtWidgets.QWidget, words: QtWidgets.QLabel
          ) -> QtWidgets.QWidget:
    """A row of signs with the chosen one's name after it."""
    out = QtWidgets.QWidget()
    line = row(signs, words)
    line.setContentsMargins(0, 0, 0, 0)
    out.setLayout(line)
    return out


def origin_attachment(doc, occurrence_id: int, what: str
                      ) -> Optional[Attachment]:
    """An origin plane (XY, XZ, YZ), axis (X, Y, Z) or point of a placed
    part, or of the assembly itself where ``occurrence_id`` is 0, as
    something picked: the same geometry ``Part:1/origin.XY`` names to the
    assembly tools."""
    if occurrence_id == 0:
        # the assembly's own origin, which never moves (GitHub #46)
        from ..core import asm_work
        key = {"point": "Center"}.get(what, what)
        frame = asm_work.ORIGIN_FRAMES.get(key)
        if frame is None:
            return None
        return Attachment(
            occurrence=asm_work.ASSEMBLY,
            kind="edge" if frame.kind == constraints3d.AXIS else "face",
            ref=None, frame=frame, text="origin.%s" % key)
    if doc.occurrence(occurrence_id) is None:
        return None
    from ..core.sketch import STANDARD_PLANES
    if what in ("XY", "XZ", "YZ"):
        n = STANDARD_PLANES[what].normal
        frame = constraints3d.Frame(
            constraints3d.PLANE, (0.0, 0.0, 0.0),
            tuple(float(c) for c in n), 0.0, "origin %s plane" % what)
        kind = "face"
    elif what in ("X", "Y", "Z"):
        axis = {"X": (1.0, 0.0, 0.0), "Y": (0.0, 1.0, 0.0),
                "Z": (0.0, 0.0, 1.0)}[what]
        frame = constraints3d.Frame(constraints3d.AXIS, (0.0, 0.0, 0.0),
                                    axis, 0.0, "origin %s axis" % what)
        kind = "edge"
    else:
        frame = constraints3d.Frame(
            constraints3d.POINT, (0.0, 0.0, 0.0), (0.0, 0.0, 1.0), 0.0,
            "origin point")
        kind = "face"
    return Attachment(occurrence=occurrence_id, kind=kind, ref=None,
                      frame=frame, text="origin.%s" % what)


class ConstraintDialog(QtWidgets.QDialog):
    """Constrain: a relationship, two references, how they line up."""

    committed = QtCore.Signal(int)
    cancelled = QtCore.Signal()

    def __init__(self, controller: "AssemblyController",
                 constraint: Optional[AssemblyConstraint] = None,
                 kind: str = MATE, assemble: bool = False) -> None:
        # Inventor's Assemble: no type to choose; two picks, the kind
        # worked out from what they are, placed at once, and on to the
        # next pair
        self.assemble = assemble
        super().__init__(controller.host)
        self.controller = controller
        self.host = controller.host
        self.doc: AssemblyDocument = controller.document
        self.is_new = constraint is None
        self._snapshot = self.doc.snapshot()
        self._before = undostep.opened(self.doc, self._snapshot)
        self._closed = False
        # handling a pick clears the viewport selection, which fires the
        # selection signal straight back at us
        self._in_selection = False
        self._live = False              # is the constraint in the document?
        self._loading = False

        self.constraint = constraint or AssemblyConstraint(kind=kind)
        if constraint is not None:
            self._live = True

        self.setWindowTitle("Assemble" if assemble else "Place Constraint"
                            if self.is_new else "Edit Constraint")
        self.setWindowIcon(icons.icon("c_coincident", 24))
        self.setWindowFlags(QtCore.Qt.Tool | QtCore.Qt.WindowTitleHint
                            | QtCore.Qt.WindowCloseButtonHint)
        self.setModal(False)
        self._build()
        self._load()
        QtCore.QTimer.singleShot(0, lambda: self.arm(self.first))

    # ------------------------------------------------------------- building

    def _build(self) -> None:
        """Read from the top down: what holds, between which two, how they
        line up and how far apart; the limits and the rest folded."""
        root = QtWidgets.QVBoxLayout(self)
        root.setContentsMargins(12, 10, 12, 10)
        root.setSpacing(8)
        root.setSizeConstraint(QtWidgets.QLayout.SetFixedSize)
        self.show_it = option_button(
            "pp_eye", "Preview: the components move as soon as both are "
                      "picked")
        self.show_it.setAccessibleName("Preview")
        self.show_it.setChecked(True)
        self.show_it.toggled.connect(lambda _on: self._changed())
        root.addLayout(heading(self.windowTitle(), "c3d_constrain", "",
                               self.show_it))
        self.tabs = QtWidgets.QTabWidget()
        root.addWidget(self.tabs)
        page = QtWidgets.QWidget()
        around = QtWidgets.QVBoxLayout(page)
        around.setContentsMargins(8, 8, 8, 8)
        form = self.form = FormRows()
        form.setMinimumWidth(330)
        around.addWidget(form)
        around.addStretch(1)
        self.tabs.addTab(page, "Assembly")

        self.kind = SegmentedControl(
            [(k, KIND_ICONS[k], "%s - %s" % (
                i18n.tr(KIND_LABELS[k]), i18n.tr(KIND_HINTS[k])))
             for k in TYPES])
        self.kind.changed.connect(self._kind_changed)
        # the signs, and in words the one chosen
        self.kind_said = QtWidgets.QLabel()
        form.add("Type", _said(self.kind, self.kind_said))

        self.first = NumberPick("First reference", 1)
        self.first.set_mark(PICK_COLOURS[0])
        self.first.pick_toggled.connect(
            lambda on: self.arm(self.first if on else None))
        self.second = NumberPick("Second reference", 2)
        self.second.set_mark(PICK_COLOURS[1])
        self.second.pick_toggled.connect(
            lambda on: self.arm(self.second if on else None))
        # an angle measured one way round has an axis to turn about: then
        # 350 is not 10, and it can be driven round and round
        self.axis = NumberPick("Pick an axis", 3, needed=False)
        self.axis.tip = ("An axis, a round face or a flat one square to "
                         "the first pick: the angle is then measured one "
                         "way round, past 180 and 360. Leave it empty and "
                         "the angle is the one between the faces, 0 to 180")
        self.axis.words_changed()
        self.axis.pick_toggled.connect(
            lambda on: self.arm(self.axis if on else None))
        form.add("Between", self.first)
        form.add("And", self.second)
        form.add("Turns about", self.axis)

        # Flush is not a type of its own, it is the other answer to a mate,
        # and putting it here rather than in the row above is what makes the
        # arrows in the viewport mean something
        self.solution_box = QtWidgets.QWidget()
        inside = QtWidgets.QVBoxLayout(self.solution_box)
        inside.setContentsMargins(0, 0, 0, 0)
        self.solution = SegmentedControl(
            [(s, "c3d_" + s, "%s - %s" % (
                i18n.tr(KIND_LABELS[s]), i18n.tr(SOLUTION_HINTS[s])))
             for s in SOLUTIONS], big=True)
        self.solution.changed.connect(self._solution_changed)
        inside.addWidget(self.solution)
        self.flip = QtWidgets.QCheckBox(self)
        self.flip.hide()
        self.flip.toggled.connect(self._flipped)
        self.ways = {}
        for kind, words in FLIP_LABELS.items():
            way = self.ways[kind] = SegmentedControl(
                [(str(k), "way_%s_%s" % (kind, w.lower()), w)
                 for k, w in enumerate(words)], big=True)
            way.changed.connect(lambda k: self.flip.setChecked(k == "1"))
            inside.addWidget(way)
        self.way_said = QtWidgets.QLabel()
        self.alignment = _said(self.solution_box, self.way_said)
        form.add("Solution", self.alignment)

        self.offset = ExpressionEdit("0", DocumentView(self.doc), "mm",
                                     compact=True)
        self.offset.changed.connect(self._changed)
        form.add("Offset", self.offset)
        self.predict = QtWidgets.QCheckBox("Start from where they are now")
        self.predict.setToolTip("The value starts at how far apart the two "
                                "are, so nothing jumps")
        form.add("", self.predict)

        form.add_section("Limits", folded=not (self.constraint.high
                                               or self.constraint.low))
        self.limits = {}
        for key, words in (("high", "Maximum"), ("low", "Minimum")):
            on = QtWidgets.QCheckBox()
            on.setAccessibleName(words)
            value = ExpressionEdit("0", DocumentView(self.doc), "mm",
                                   compact=True)
            value.setEnabled(False)
            on.toggled.connect(value.setEnabled)
            on.toggled.connect(lambda _on: self._changed())
            value.changed.connect(self._changed)
            holder = QtWidgets.QWidget()
            line = QtWidgets.QHBoxLayout(holder)
            line.setContentsMargins(0, 0, 0, 0)
            line.addWidget(on)
            line.addWidget(value, 1)
            form.add(words, holder)
            self.limits[key] = (on, value)
        self.fold = form.add_section("Constraint options", folded=True)
        self.name = QtWidgets.QLineEdit()
        form.add("Name", self.name)
        self.suppress = QtWidgets.QCheckBox("Suppress")
        self.suppress.setToolTip("Kept, but it holds nothing for now")
        self.suppress.toggled.connect(lambda _on: self._changed())
        form.add("", self.suppress)

        # one constraint's value from another's
        self.motion = None
        self.motion_page = QtWidgets.QWidget()
        self.motion_layout = QtWidgets.QVBoxLayout(self.motion_page)
        self.tabs.addTab(self.motion_page, "Motion")
        self.tabs.currentChanged.connect(self._tab_changed)
        if self.assemble or not self.is_new:
            self.tabs.setTabVisible(1, False)
            self.tabs.tabBar().hide()

        self.status = QtWidgets.QLabel("")
        self.status.setProperty("hint", True)
        self.status.setWordWrap(True)
        self.status.setMinimumHeight(30)
        self.status.setFixedWidth(346)
        root.addWidget(self.status)

        self._buttons(root, "Add constraint" if self.is_new else "OK",
                      "Keep this constraint and start another of the same "
                      "kind")

    def _on_motion(self) -> bool:
        """Whether the Motion tab is the one showing."""
        return self.tabs.currentIndex() == 1

    def _buttons(self, root, words: str, again: str) -> None:
        self.ok_button = QtWidgets.QPushButton(words)
        self.ok_button.setProperty("primary", True)
        self.ok_button.setDefault(True)
        self.cancel_button = QtWidgets.QPushButton("Cancel")
        self.apply_button = QtWidgets.QPushButton("Add, then next")
        self.apply_button.setToolTip(again)
        buttons = QtWidgets.QHBoxLayout()
        buttons.addWidget(self.apply_button)
        buttons.addStretch(1)
        for b in (self.cancel_button, self.ok_button):
            buttons.addWidget(b)
        for b in (self.ok_button, self.cancel_button, self.apply_button):
            b.setAutoDefault(b is self.ok_button)
        root.addLayout(buttons)
        # once it is in the window, or it is shown as one of its own
        self.apply_button.setVisible(self.is_new)

        self.apply_button.clicked.connect(self.apply_and_continue)
        self.ok_button.clicked.connect(self.commit)
        self.cancel_button.clicked.connect(self.cancel)

    def _load(self) -> None:
        c = self.constraint
        self._loading = True
        self.kind.set_value(type_of(c.kind))
        self.solution.set_value(c.kind if c.kind in SOLUTIONS else MATE)
        self.offset.set_unit("deg" if c.kind == ANGLE else "mm")
        self.offset.set_text(c.offset or "0")
        self.flip.setChecked(c.flip)
        self.suppress.setChecked(c.suppressed)
        self.name.setText(c.name)
        for key, (on, value) in self.limits.items():
            text = getattr(c, key)
            value.set_unit(self.offset.unit)
            value.set_text(text or "0")
            on.setChecked(bool(text))
        self._loading = False
        self._sync_kind()
        self._sync_fields()
        self._sync_axis()

    def _tab_changed(self, index: int) -> None:
        """Motion: what makes one constraint's value follow another's."""
        from .asm5_ui import MotionDialog
        on = index == 1
        if on:
            self.arm(None)
            self.status.setText("")
            if self._live and self.is_new:
                self.controller.restore(self._snapshot)
                self.constraint = AssemblyConstraint(
                    kind=self.constraint.kind)
                self._live = False
                self._load()
            if self.motion is None:
                if len(self.doc.constraints) < 2:
                    words = QtWidgets.QLabel(
                        "Motion makes one constraint's value follow "
                        "another's: gears, a belt, a screw, a rack or a cam. "
                        "Place the two constraints first.")
                    words.setWordWrap(True)
                    self.motion_layout.addWidget(words)
                    self.motion_layout.addStretch(1)
                else:
                    self.motion = MotionDialog(self.controller.tools)
                    self.motion.setWindowFlags(QtCore.Qt.Widget)
                    self.motion.buttons.hide()
                    self.motion_layout.addWidget(self.motion)
                    self.motion.show()
            self.ok_button.setEnabled(self.motion is not None)
            self.apply_button.setEnabled(self.motion is not None)
        else:
            self.arm(self.first)
            self._changed()

    def _apply_motion(self) -> bool:
        try:
            self.motion.apply()
        except Exception as exc:                        # noqa: BLE001
            self.status.setStyleSheet("color: %s;" % C.error)
            self.status.setText(str(exc)[:1].upper() + str(exc)[1:])
            return False
        self._snapshot = self.doc.snapshot()
        self._before = undostep.opened(self.doc, self._snapshot)
        self.status.setStyleSheet("color: %s;" % C.ok)
        self.status.setText("Placed.")
        return True

    # ---------------------------------------------------------- kind & state

    def _flipped(self, on: bool) -> None:
        for way in self.ways.values():
            way.set_value("1" if on else "0")
        kind = self.constraint.kind
        if kind in FLIP_LABELS:
            self.way_said.setText(FLIP_LABELS[kind][on])
        self._changed()

    def _kind_changed(self, chosen: str) -> None:
        # changing away from Mate and back keeps whichever solution was last
        # picked, the way any other remembered choice behaves
        self.constraint.kind = (self.solution.value() if chosen == MATE
                                else chosen)
        self._sync_kind()
        self._say_next()
        self._changed()

    def _solution_changed(self, solution: str) -> None:
        self.constraint.kind = solution
        self._sync_kind()
        self._say_next()
        self._changed()

    def _sync_kind(self) -> None:
        kind = self.constraint.kind
        self.offset.set_unit("deg" if kind == ANGLE else "mm")
        for _on, value in self.limits.values():
            value.set_unit(self.offset.unit)
        self.offset._validate()
        self.form.set_label(self.offset, OFFSET_LABELS.get(kind, "Offset"))

        self.solution.setVisible(kind in SOLUTIONS)
        # parallel holds a direction and nothing else, so it has no value
        self.form.set_visible(self.offset, kind != PARALLEL)
        self.form.set_visible(self.predict, kind in (MATE, FLUSH, ANGLE))
        self.form.set_visible(self.axis, kind == ANGLE)
        if kind != ANGLE:
            self.constraint.about = None

        for key, way in self.ways.items():
            way.setVisible(key == kind)
            way.set_value("1" if self.flip.isChecked() else "0")
        # an angle has the one solution
        self.form.set_visible(self.alignment, kind != ANGLE)
        self.kind_said.setText(KIND_LABELS[type_of(kind)])
        self.way_said.setText(
            FLIP_LABELS[kind][self.flip.isChecked()] if kind in FLIP_LABELS
            else KIND_LABELS[kind])
        self._show_arrows()

    def _sync_fields(self) -> None:
        for field, attachment in ((self.first, self.constraint.a),
                                  (self.second, self.constraint.b)):
            if attachment and attachment.valid:
                occurrence = self.doc.occurrence(attachment.occurrence)
                field.count.setText("%s  %s" % (
                    occurrence.label if occurrence else
                    "Assembly" if attachment.occurrence == 0 else "?",
                    i18n.tr(attachment.frame.label)))
                field.count.setStyleSheet("color: %s;" % C.ok)
            else:
                field.set_count(0, "pick")
        self._show_arrows()

    def _sync_axis(self) -> None:
        if self.constraint.about:
            self.axis.count.setText("one way round")
            self.axis.count.setStyleSheet("color: %s;" % C.ok)
        else:
            self.axis.set_count(0)

    def _clear_axis(self) -> None:
        self.constraint.about = None
        self._sync_axis()
        self._changed()

    def _take_axis(self, occurrence_id: int, attachment) -> bool:
        """The axis an angle turns about, from whichever part it was on."""
        from ..core import asmtools
        if not self.complete:
            self.status.setStyleSheet("color: %s;" % C.warn)
            self.status.setText("Pick the two faces first, then what the "
                                "angle turns about.")
            return True
        held = self.doc.occurrence(occurrence_id)
        way = tuple(attachment.frame.direction)
        if held is not None:
            way = held.placement.apply_direction(way)
        about = asmtools.turn_axis(self.doc, self.constraint, way)
        if about is None or attachment.frame.kind == constraints3d.POINT:
            self.status.setStyleSheet("color: %s;" % C.warn)
            self.status.setText("That is not square to the first pick, so "
                                "the angle cannot turn about it: pick the "
                                "hinge's own axis.")
            return True
        self.constraint.about = about
        self._sync_axis()
        self.arm(None)
        self._changed()
        return True

    @property
    def complete(self) -> bool:
        return bool(self.constraint.a and self.constraint.a.valid
                    and self.constraint.b and self.constraint.b.valid)

    # ----------------------------------------------------------- picking

    def arm(self, field: Optional[SelectionField]) -> None:
        self._armed = field
        for candidate in (self.first, self.second, self.axis):
            candidate.button.blockSignals(True)
            candidate.set_picking(candidate is field)
            candidate.button.blockSignals(False)
        self.controller.set_picking(field is not None)
        self._say_next()

    def _say_next(self) -> None:
        """What the pressed arrow is waiting for."""
        if getattr(self, "_armed", None) is not None:
            self.status.setStyleSheet("color: %s;" % C.text_dim)
            self.status.setText("Click a face or an edge on a component. %s"
                                % self._hint())

    def _hint(self) -> str:
        """What the current solution will do, said in terms of the arrows."""
        kind = self.constraint.kind
        if kind not in SOLUTIONS:
            return i18n.tr(KIND_HINTS.get(kind, ""))
        if self.constraint.a and self.constraint.a.valid:
            return i18n.tr(
                "The blue arrow is which way the first face looks; "
                "the next face will be turned to meet it."
                if kind == MATE else
                "The blue arrow is which way the first face looks; "
                "the next face will be turned the same way.")
        return i18n.tr(SOLUTION_HINTS[kind])

    def on_selection(self) -> bool:
        """A viewport pick while this dialog is open.  True if we used it."""
        field = getattr(self, "_armed", None)
        if field is None or self._in_selection or self._closed:
            return False
        # a placed part's origin plane or axis, shown and clicked in the
        # view (GitHub #33): taken as the same pick from the tree is
        plane = self.host.viewport.picked_plane()
        if plane and (plane.startswith("work:")
                      or plane in ("XY", "XZ", "YZ")):
            # a work plane of the assembly, or its own origin plane, shown
            # and clicked in the view (GitHub #46)
            self._in_selection = True
            try:
                self.host.viewport.clear_selection()
            finally:
                self._in_selection = False
            if plane.startswith("work:"):
                return self.take_work(int(plane[5:]))
            return self.take_origin(0, plane)
        if plane and plane.startswith("occ:"):
            _tag, oid, what = plane.split(":", 2)
            self._in_selection = True
            try:
                self.host.viewport.clear_selection()
            finally:
                self._in_selection = False
            return self.take_origin(int(oid), what)
        picked = self.host.viewport.selected_component_shapes()
        if not picked:
            return False

        occurrence_id, shape = picked[0]
        occurrence = self.doc.occurrence(occurrence_id)
        if occurrence is None or occurrence.shape is None:
            return False

        kind = ("edge" if shape.ShapeType() == TopAbs_EDGE
                else "face" if shape.ShapeType() == TopAbs_FACE else None)
        if kind is None:
            return False

        # the picked sub-shape is drawn where the component sits; taking
        # the placement off recovers the face exactly as the part stores
        # it, which costs nothing because the placed body shares its
        # geometry
        local = occurrence.unplaced(shape)
        attachment = self.doc.attach(occurrence, kind, local)

        self._in_selection = True
        try:
            self.host.viewport.clear_selection()
        finally:
            self._in_selection = False

        if attachment is None:
            self.status.setStyleSheet("color: %s;" % C.warn)
            self.status.setText(
                "Nothing can be mated to that - pick a flat or round face, a "
                "circular edge or a straight one.")
            return True
        return self._take(field, occurrence_id, attachment)

    def take_origin(self, occurrence_id: int, what: str) -> bool:
        """A placed part's origin plane (XY, XZ, YZ), axis (X, Y, Z) or
        point, clicked in the tree, taken as a pick (GitHub #31): the same
        geometry ``Part:1/origin.XY`` names to the assembly tools."""
        field = getattr(self, "_armed", None)
        if field is None or self._closed:
            return False
        attachment = origin_attachment(self.doc, occurrence_id, what)
        if attachment is None:
            return False
        return self._take(field, occurrence_id, attachment)

    def take_work(self, item_id: int) -> bool:
        """One of the assembly's work planes, axes or points, clicked in the
        tree or the view, taken as a pick (GitHub #46)."""
        field = getattr(self, "_armed", None)
        if field is None or self._closed:
            return False
        from ..core import asm_work
        item = self.doc.work_item(item_id)
        frame = asm_work.world_frame(self.doc, item) if item else None
        if frame is None:
            return False
        attachment = Attachment(
            occurrence=asm_work.ASSEMBLY,
            kind="edge" if frame.kind == constraints3d.AXIS else "face",
            ref=None, frame=frame, text="work:%d" % item_id)
        return self._take(field, 0, attachment)

    def _take(self, field, occurrence_id: int, attachment) -> bool:
        """One pick into the armed field: from the model or the tree."""
        if field is self.axis:
            return self._take_axis(occurrence_id, attachment)
        if self.constraint.about:
            # it was an axis of the picks before
            self.constraint.about = None
            self._sync_axis()
        other = (self.constraint.b if field is self.first
                 else self.constraint.a)
        if (other and other.valid
                and other.occurrence == occurrence_id):
            # A constraint holds two components together, so a pick on the
            # one the other pick is already on is taken as a better choice
            # of face there: it replaces that pick, and the one still
            # wanted stays armed.  Every click counts for something.
            if field is self.first:
                self.constraint.b = attachment
            else:
                self.constraint.a = attachment
            self._sync_fields()
            self.arm(field)
            self.status.setStyleSheet("color: %s;" % C.text_dim)
            self.status.setText(
                "That face replaces the %s pick, on the same component. "
                "Now pick a face on the other component."
                % ("second" if field is self.first else "first"))
            self._changed()
            return True

        if field is self.first:
            self.constraint.a = attachment
        else:
            self.constraint.b = attachment
        self._sync_fields()

        if field is self.first and not (self.constraint.b
                                        and self.constraint.b.valid):
            self.arm(self.second)
        else:
            self.arm(None)
        if self.assemble and self.complete:
            self._infer_kind()
        if self.predict.isChecked() and self.complete and not self._live:
            from ..core import asmtools
            now = asmtools.present_value(self.doc, self.constraint)
            if now is not None:
                self.offset.set_text("%.6g" % now)
        self._changed()
        if (self.assemble and self.complete and self._live
                and not self.constraint.error):
            self.apply_and_continue()
        return True

    def _infer_kind(self) -> None:
        """What two picks most likely mean, as Inventor's Assemble reads
        them: two round edges an insert, otherwise faces mated."""
        from ..core.constraints3d import INSERT, compatible
        a, b = self.constraint.a.frame, self.constraint.b.frame
        for kind in (INSERT, MATE, FLUSH):
            if compatible(a, b, kind):
                if kind in (MATE, FLUSH):
                    self.kind.set_value(MATE)
                    self.solution.set_value(kind)
                else:
                    self.kind.set_value(kind)
                return

    def _clear(self, which: int) -> None:
        if which == 0:
            self.constraint.a = Attachment()
            self.arm(self.first)
        else:
            self.constraint.b = Attachment()
            self.arm(self.second)
        self._sync_fields()
        self._changed()

    # -------------------------------------------------- which way faces look

    def _show_arrows(self) -> None:
        """An arrow out of each picked face, along the way it looks.

        With one face picked this already answers the question the Solution
        buttons ask: mate turns the next face towards this arrow, flush
        turns it the same way.  Both arrows then show what the solver is
        about to do before OK is pressed.
        """
        if self._closed:
            return
        arrows = []
        for index, attachment in enumerate((self.constraint.a,
                                            self.constraint.b)):
            if attachment and attachment.valid:
                arrows.append((attachment, PICK_COLOURS[index]))
        self.controller.show_arrows(arrows)

    # ------------------------------------------------------------- applying

    def _changed(self, final: bool = False) -> None:
        if self._closed or self._loading:
            return
        # the Type row says Mate for both solutions, so the Solution row is
        # what decides which of the two kinds this actually is
        chosen = self.kind.value()
        self.constraint.kind = (self.solution.value() if chosen == MATE
                                else chosen)
        self.constraint.offset = self.offset.text() or "0"
        self.constraint.flip = self.flip.isChecked()
        self.constraint.suppressed = self.suppress.isChecked()
        for key, (on, value) in self.limits.items():
            setattr(self.constraint, key,
                    (value.text() or "0") if on.isChecked() else "")

        if not self.complete:
            self.ok_button.setEnabled(False)
            self.apply_button.setEnabled(False)
            return

        if not constraints3d.compatible(self.constraint.a.frame,
                                        self.constraint.b.frame,
                                        self.constraint.kind):
            self.status.setStyleSheet("color: %s;" % C.error)
            self.status.setText(constraints3d.describe(
                self.constraint.kind, self.constraint.a.frame,
                self.constraint.b.frame))
            self.ok_button.setEnabled(False)
            self.apply_button.setEnabled(False)
            return

        if not self._live:
            if not self.show_it.isChecked() and not final:
                # nothing moves until it is OK or Apply
                self.ok_button.setEnabled(True)
                self.apply_button.setEnabled(True)
                self.status.setStyleSheet("color: %s;" % C.text_dim)
                self.status.setText("Preview is off: nothing moves until it "
                                    "is added.")
                return
            self.doc.add_constraint(self.constraint)
            self._live = True
            if not self.name.text().strip():
                self.name.setPlaceholderText(self.constraint.name)

        report = self.controller.resolve()
        self.ok_button.setEnabled(True)
        self.apply_button.setEnabled(True)
        if self.constraint.error:
            self.status.setStyleSheet("color: %s;" % C.error)
            self.status.setText(self.constraint.error)
        else:
            self.status.setStyleSheet("color: %s;" % C.ok)
            self.status.setText("%s.  %s" % (
                constraints3d.describe(self.constraint.kind,
                                       self.constraint.a.frame,
                                       self.constraint.b.frame).rstrip("."),
                report.solver))

    def apply_and_continue(self) -> None:
        """Keep this one and open a fresh constraint of the same kind."""
        if self._on_motion():
            self._apply_motion()
            return
        if not self.complete:
            return
        self._changed(final=True)
        self._rename()
        committed = self.constraint
        # each constraint placed is a step of its own: Ctrl+Z after three
        # Applies takes them back one at a time, not all three at once
        self.doc.push_undo()
        self._snapshot = self.doc.snapshot()
        self._before = undostep.opened(self.doc, self._snapshot)
        self.constraint = AssemblyConstraint(kind=committed.kind)
        self._live = False
        self.is_new = True
        self.solution.set_value(committed.kind if committed.kind in SOLUTIONS
                                else MATE)
        self._loading = True
        self.offset.set_text("0")
        self.name.clear()
        self.name.setPlaceholderText("")
        for on, _value in self.limits.values():
            on.setChecked(False)
        self._loading = False
        self._sync_fields()
        self.arm(self.first)
        self.controller.browser.refresh()
        self.status.setStyleSheet("color: %s;" % C.ok)
        self.status.setText("%s placed. Pick the next pair."
                            % committed.name)

    def _rename(self) -> None:
        name = self.name.text().strip()
        if name:
            self.constraint.name = name

    def commit(self) -> None:
        if self._on_motion():
            if not self._apply_motion():
                return
        elif self.complete:
            self._changed(final=True)
            self._rename()
        self._closed = True
        self.committed.emit(self.constraint.id)
        self.close()

    def cancel(self) -> None:
        self._closed = True
        self.controller.restore(self._snapshot)
        self.cancelled.emit()
        undostep.back(self.doc, self._before)
        self.close()

    def closeEvent(self, event: QtGui.QCloseEvent) -> None:
        if not self._closed:
            self.cancel()
            return
        self.arm(None)
        self.controller.clear_arrows()
        self.controller.dialog_finished(self)
        super().closeEvent(event)

    def keyPressEvent(self, event: QtGui.QKeyEvent) -> None:
        if event.key() == QtCore.Qt.Key_Escape:
            self.cancel()
            return
        if (event.key() in (QtCore.Qt.Key_Return, QtCore.Qt.Key_Enter)
                and self.ok_button.isEnabled()):
            self.commit()
            return
        super().keyPressEvent(event)


class PlacementDialog(QtWidgets.QDialog):
    """Type a component's position and rotation in exactly."""

    def __init__(self, controller: "AssemblyController",
                 occurrence: Occurrence) -> None:
        super().__init__(controller.host)
        self.controller = controller
        self.doc = controller.document
        self.occurrence = occurrence
        self._snapshot = self.doc.snapshot()
        self._before = undostep.opened(self.doc, self._snapshot)
        self._closed = False

        self.setWindowTitle("Move Component")
        self.setWindowIcon(icons.icon("move", 24))
        self.setWindowFlags(QtCore.Qt.Tool | QtCore.Qt.WindowTitleHint
                            | QtCore.Qt.WindowCloseButtonHint)
        self.setModal(False)
        self.setMinimumWidth(320)

        root = QtWidgets.QVBoxLayout(self)
        root.setContentsMargins(12, 10, 12, 10)
        root.setSpacing(9)

        caption = QtWidgets.QLabel(occurrence.label)
        caption.setStyleSheet("font-size: 13px; font-weight: 600;")
        root.addWidget(caption)

        form = FormRows()
        root.addWidget(form)

        position = occurrence.placement.position
        # The turns are turns from where it sits now, about the assembly's
        # axes, one after another in the order they are typed.  They used
        # to be the three parts of one stored rotation, so 90 about Z and
        # then 90 about Y made a single 127 degree turn about a slanted
        # axis instead of the two turns asked for (GitHub #50).
        self._orientation = constraints3d.rotation_matrix(
            occurrence.placement.rotation)
        self._turned = [0.0, 0.0, 0.0]
        self.fields: List[ExpressionEdit] = []
        for label, value, unit in (("X", position[0], "mm"),
                                   ("Y", position[1], "mm"),
                                   ("Z", position[2], "mm"),
                                   ("Turn about X", 0.0, "deg"),
                                   ("Turn about Y", 0.0, "deg"),
                                   ("Turn about Z", 0.0, "deg")):
            edit = ExpressionEdit("%.4g" % value, DocumentView(self.doc),
                                  unit, compact=True)
            edit.changed.connect(self._changed)
            form.add(label, edit)
            self.fields.append(edit)
        form.arrange([
            ("Position", [(None, w) for w in self.fields[:3]]),
            ("Rotation", list(zip(("About X", "About Y", "About Z"),
                                  self.fields[3:])))])

        self.note = QtWidgets.QLabel("")
        self.note.setProperty("hint", True)
        self.note.setWordWrap(True)
        root.addWidget(self.note)
        root.addStretch(1)

        buttons = QtWidgets.QHBoxLayout()
        buttons.addStretch(1)
        ok = QtWidgets.QPushButton("OK")
        ok.setProperty("primary", True)
        ok.setDefault(True)
        cancel = QtWidgets.QPushButton("Cancel")
        buttons.addWidget(ok)
        buttons.addWidget(cancel)
        root.addLayout(buttons)
        ok.clicked.connect(self.commit)
        cancel.clicked.connect(self.cancel)

        self.turn_hint = QtWidgets.QLabel(
            "Turns are from where it sits now, about the assembly's axes, "
            "one after another in the order you type them.")
        self.turn_hint.setProperty("hint", True)
        self.turn_hint.setWordWrap(True)
        root.insertWidget(root.indexOf(self.note), self.turn_hint)
        if occurrence.grounded:
            self.note.setText(
                "This component is grounded, so the solver will leave it "
                "exactly where you put it.")

    def _changed(self) -> None:
        if self._closed:
            return
        values = [f.value() for f in self.fields]
        self.occurrence.placement.position = values[0:3]
        # each turn box that changed turns it by the difference, about its
        # own axis of the assembly, on top of the turns before it
        import numpy as np
        axes = np.eye(3)
        for i in range(3):
            delta = values[3 + i] - self._turned[i]
            if abs(delta) > 1e-12:
                turn = constraints3d.rotation_matrix(
                    axes[i] * math.radians(delta))
                self._orientation = turn @ self._orientation
                self._turned[i] = values[3 + i]
        self.occurrence.placement.rotation = list(
            constraints3d.rotation_vector(self._orientation))
        report = self.controller.resolve()
        if not self.occurrence.grounded and report.dof:
            self.note.setText(
                "The solver may move it again - ground it to pin it down.")

    def commit(self) -> None:
        self._changed()
        self._closed = True
        self.close()

    def cancel(self) -> None:
        self._closed = True
        self.controller.restore(self._snapshot)
        undostep.back(self.doc, self._before)
        self.close()

    def closeEvent(self, event: QtGui.QCloseEvent) -> None:
        if not self._closed:
            self.cancel()
            return
        self.controller.dialog_finished(self)
        super().closeEvent(event)

    def keyPressEvent(self, event: QtGui.QKeyEvent) -> None:
        if event.key() == QtCore.Qt.Key_Escape:
            self.cancel()
            return
        super().keyPressEvent(event)


# the clipboard format for components: their files and where they sat
CLIP_MIME = "application/x-inventcraft-components"
_PLACEABLE_EXTS = (".icpart", ".icasm",
                   ".step", ".stp", ".iges", ".igs")


def put_on_clipboard(entries: List[Dict[str, Any]]) -> None:
    """Components on the system clipboard: our own format with their
    placements, and the files themselves, so Explorer can paste them
    too."""
    data = QtCore.QMimeData()
    data.setData(CLIP_MIME, json.dumps(entries).encode("utf-8"))
    seen, urls = set(), []
    for entry in entries:
        key = os.path.normcase(entry["path"])
        if key not in seen:
            seen.add(key)
            urls.append(QtCore.QUrl.fromLocalFile(entry["path"]))
    data.setUrls(urls)
    QtWidgets.QApplication.clipboard().setMimeData(data)


def read_clipboard() -> List[Dict[str, Any]]:
    """What can be pasted into an assembly: copied components, or part,
    assembly and STEP files copied anywhere."""
    data = QtWidgets.QApplication.clipboard().mimeData()
    if data is None:
        return []
    if data.hasFormat(CLIP_MIME):
        try:
            entries = json.loads(bytes(data.data(CLIP_MIME)).decode("utf-8"))
            return [e for e in entries if isinstance(e, dict) and e.get("path")]
        except (ValueError, TypeError):
            return []
    out = []
    for url in data.urls() if data.hasUrls() else []:
        path = url.toLocalFile()
        if path and os.path.splitext(path)[1].lower() in _PLACEABLE_EXTS:
            out.append({"path": os.path.abspath(path)})
    return out


def _any_across(normal) -> tuple:
    """A direction square to ``normal``, the world's X where it can be."""
    import numpy as np
    n = np.asarray(normal, dtype=float)
    n = n / max(np.linalg.norm(n), 1e-12)
    for guess in ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0)):
        g = np.asarray(guess)
        x = g - n * float(g @ n)
        if np.linalg.norm(x) > 1e-6:
            x = x / np.linalg.norm(x)
            return (float(x[0]), float(x[1]), float(x[2]))
    return (1.0, 0.0, 0.0)


class CreateComponentDialog(QtWidgets.QDialog):
    """Inventor's Create In-Place Component: the new part's name and the
    folder it is saved in, beside the assembly unless told otherwise."""

    def __init__(self, parent, doc) -> None:
        super().__init__(parent)
        self.setWindowTitle("Create Component")
        self.setWindowIcon(icons.icon("create_part", 24))
        self.setMinimumWidth(480)
        folder = os.path.dirname(os.path.abspath(doc.path))
        n = 1
        while os.path.exists(os.path.join(folder, "Part%d.icpart" % n)):
            n += 1
        root = QtWidgets.QVBoxLayout(self)
        root.setContentsMargins(12, 12, 12, 10)
        root.setSpacing(6)
        root.addLayout(heading("Create Component", "create_part",
                               "A new part made here, in its place in the "
                               "assembly"))
        root.addWidget(QtWidgets.QLabel("Name"))
        self.name = QtWidgets.QLineEdit("Part%d" % n)
        self.name.selectAll()
        self.name.setMaximumWidth(260)
        root.addWidget(self.name)
        root.addWidget(QtWidgets.QLabel("Saved in"))
        self.folder = QtWidgets.QLineEdit(folder)
        browse = QtWidgets.QToolButton()
        browse.setObjectName("FormButton")
        browse.setIcon(icons.icon("open", 20))
        browse.setFixedSize(30, 28)
        browse.setToolTip("Browse")
        browse.clicked.connect(self._browse)
        root.addLayout(row(self.folder, browse, stretch=False))
        self.constrain = QtWidgets.QCheckBox(
            "Keep it flush to the face it starts on")
        self.constrain.setToolTip("The new part stays flush to the face or "
                                  "plane its first sketch goes on")
        self.constrain.setChecked(True)
        root.addWidget(self.constrain)
        note = QtWidgets.QLabel("Then click that face, or an origin plane.")
        note.setProperty("hint", True)
        root.addWidget(note)
        self.problem = QtWidgets.QLabel("")
        self.problem.setStyleSheet("color: %s;" % C.warn)
        root.addWidget(self.problem)
        buttons = QtWidgets.QDialogButtonBox(
            QtWidgets.QDialogButtonBox.Ok | QtWidgets.QDialogButtonBox.Cancel)
        buttons.button(QtWidgets.QDialogButtonBox.Ok).setProperty(
            "primary", True)
        buttons.button(QtWidgets.QDialogButtonBox.Ok).setText(
            "Create component")
        buttons.accepted.connect(self._ok)
        buttons.rejected.connect(self.reject)
        root.addWidget(buttons)

    def _browse(self) -> None:
        chosen = QtWidgets.QFileDialog.getExistingDirectory(
            self, "New file location", self.folder.text())
        if chosen:
            self.folder.setText(chosen)

    def path(self) -> str:
        name = self.name.text().strip()
        if not name.lower().endswith(".icpart"):
            name += ".icpart"
        return os.path.join(self.folder.text().strip(), name)

    def _ok(self) -> None:
        name = self.name.text().strip()
        if not name or any(c in name for c in '\\/:*?"<>|'):
            self.problem.setText("Give it a name a file can have.")
            return
        if os.path.exists(self.path()):
            self.problem.setText("%s is there already: pick another name."
                                 % os.path.basename(self.path()))
            return
        self.accept()


class AssemblyController(QtCore.QObject):
    """Everything the main window does while an assembly is open."""

    def __init__(self, host) -> None:
        super().__init__(host)
        self.host = host
        self.browser = AssemblyBrowser(host)
        self.dialog: Optional[QtWidgets.QDialog] = None
        self.tool: Optional[str] = None
        self._carried = None        # what hangs on the pointer to be placed
        # ghosted context from the levels above, while editing in place
        self.ghosts: List[Dict[str, Any]] = []
        self._drag_snapshot: Optional[str] = None
        self._dragging: int = 0
        # the components shown alone, for a look: nothing in the assembly
        # changes, and nothing is solved or read again to do it
        self._isolated: Optional[set] = None
        # (attachment, colour) pairs drawn as normal arrows while a
        # constraint is being placed
        self._arrows: List[Any] = []
        # which exploded view is shown, and which step of it
        from .explode_ui import ExplodeState
        self.explode = ExplodeState()
        self._init_extras()
        self._wire()

    @property
    def document(self) -> Optional[AssemblyDocument]:
        return self.host.assembly

    @property
    def viewport(self):
        return self.host.viewport

    # ------------------------------------------------------------ wiring

    def _init_extras(self) -> None:
        """State for copy, paste and Save and Replace."""
        self._clipboard: List[Any] = []
        self._pending_replace = False
        # Create Component waiting for the face or plane its first sketch
        # goes on: the new part's path (GitHub #32)
        self._pending_create: Optional[str] = None
        self._create_loose = False
        from .asm5_ui import AssemblyTools
        self.tools = AssemblyTools(self)
        from .relations_ui import RelationSigns
        self.relations = RelationSigns(self)

    def _wire(self) -> None:
        b = self.browser
        b.occurrence_selected.connect(self._occurrence_selected)
        b.occurrence_activated.connect(self.host.edit_in_place)
        b.open_requested.connect(self.open_component)
        b.occurrence_delete_requested.connect(self.delete_occurrence)
        b.occurrence_rename_requested.connect(self.rename_occurrence)
        b.ground_toggled.connect(self.toggle_ground)
        b.adaptive_toggled.connect(self.toggle_adaptive)
        b.visibility_toggled.connect(self.toggle_visibility)
        b.visibility_set.connect(self.set_visibility)
        b.component_menu = self._component_menu
        b.planes_set.connect(self.set_planes)
        b.transparency_toggled.connect(self.toggle_transparency)
        b.reference_toggled.connect(self.toggle_reference)
        b.weld_size_requested.connect(self._edit_weld)
        b.together_requested.connect(self.fix_together)
        b.suppress_toggled.connect(self.toggle_suppress)
        b.isolate_requested.connect(self.isolate)
        b.replace_requested.connect(self.replace_component)
        b.locate_requested.connect(self.locate_component)
        b.change_size_requested.connect(self.change_size)
        b.properties_requested.connect(self.component_properties)
        b.action_requested.connect(
            lambda what, item: self.tools.action(what, item))
        b.copy_requested.connect(
            lambda oid: self.copy_selected() if oid
            else self.host.copy_document())
        b.open_location_requested.connect(self.component_location)
        b.create_drawing_requested.connect(self.host.create_drawing)
        b.open_drawing_requested.connect(self.host.open_paired_drawing)
        b.move_file_requested.connect(self.move_component_file)
        b.constraint_activated.connect(self.edit_constraint)
        b.constraint_selected.connect(self._constraint_selected)
        b.constraint_delete_requested.connect(self.delete_constraint)
        b.delete_requested.connect(self.delete_items)
        b.constraint_suppress_toggled.connect(self.toggle_constraint_suppress)
        b.plane_visibility_toggled.connect(self.toggle_plane)
        b.place_requested.connect(self.place_component)
        b.frame_action_requested.connect(
            lambda what, oid, ids: self.host.frame_action(what, oid, ids))
        b.hovered_changed.connect(self.show_hover)
        b.origin_clicked.connect(self.origin_clicked)
        b.work_clicked.connect(self.work_clicked)
        b.work_action_requested.connect(self.work_action)
        b.sketch_action_requested.connect(
            lambda what, i: self.host.asm_sketch.action(what, i))
        b.origin_visibility_toggled.connect(self.toggle_origin)
        b.item_clicked.connect(self._item_clicked)
        b.plane_action_requested.connect(
            lambda what, fid: self.host.plane_action(what, fid))
        # the part edited in place: its solids and model states
        b.body_visibility_requested.connect(
            lambda what, name: self.host.set_body_visibility(what, name))
        b.solid_rename_requested.connect(
            lambda name, label: self.host.rename_solid(name, label))
        b.model_state_requested.connect(
            lambda what, name, new: self.host.model_state_action(
                what, name, new))
        b.representation_requested.connect(self.representation_action)

        v = self.viewport
        v.component_drag_started.connect(self._drag_started)
        v.component_drag_begun.connect(self._drag_begun)
        v.empty_clicked.connect(self._empty_clicked)
        v.component_drag_pointer.connect(self._drag_pointer)
        v.component_drag_moved.connect(self._drag_moved)
        v.component_drag_finished.connect(self._drag_finished)
        # the viewport asks this before letting a drag start with no tool
        v.component_freely_movable = self._free_drag_allowed

    # ------------------------------------------------------------ rebuild

    def rebuild(self, keep_camera: bool = True) -> AssemblyReport:
        doc = self.document
        if doc is None:
            return AssemblyReport()
        report = doc.rebuild()
        self.show_components(keep_camera=keep_camera)
        return self._reported(report)

    def representation_action(self, what: str, name: str,
                              new: str = "") -> None:
        """The tree's Representations folder: switch, keep, rename, drop."""
        from ..core import asmtools
        doc = self.document
        if doc is None:
            return
        try:
            if what == "activate":
                if name == asmtools.MASTER and \
                        asmtools.MASTER not in doc.representations:
                    return
                doc.push_undo()
                asmtools.activate(doc, name)
                self.rebuild()
                said = "%s." % name
            elif what in ("new", "update"):
                doc.push_undo()
                asmtools.capture(doc, name)
                said = "%s keeps the assembly as it is now." % name
            elif what == "rename":
                asmtools.rename_representation(doc, name, new)
                said = "Renamed to %s." % new
            elif what == "delete":
                asmtools.delete_representation(doc, name)
                doc.modified = True
                said = "%s deleted." % name
            else:
                return
        except ValueError as exc:
            said = str(exc).capitalize() + "."
        self.browser.refresh()
        self.host.status_message.setStyleSheet("")
        self.host.status_message.setText(said)

    # what the status line said of the components placed last
    _placed_said = "Placed"

    def resolve(self) -> AssemblyReport:
        """Solve again and move what moved, without reloading or redrawing.

        A rebuild reads every part and draws every component afresh,
        which is right when files changed and far too much when only a
        relationship did: on an assembly of a few hundred parts each offset
        tried took seconds.  This solves with the bodies already loaded and
        shifts only the components whose place changed.  Whenever the
        picture cannot simply be shifted into line - something not drawn
        yet, or drawn that should not be - it does the full rebuild.
        """
        if self.host.status_message.text() == self._placed_said:
            # they are being tied together: that line has had its day
            self.host.status_message.setText("")
        doc = self.document
        if doc is None:
            return AssemblyReport()
        if self.explode.name:
            # pulled apart: the pictures are not where the placements
            # say, so they are drawn again rather than shifted
            report = doc.resolve()
            self.show_components(keep_camera=True)
            return self._reported(report)
        drawn = getattr(self, "_drawn", None)
        if not drawn or set(drawn) != self._showable():
            return self.rebuild()
        report = doc.resolve()
        if set(drawn) != self._showable():
            return self.rebuild()
        applied = self._applied
        for occurrence in doc.occurrences:
            if occurrence.id not in drawn:
                continue
            now = occurrence.placement
            key = (tuple(now.position), tuple(now.rotation))
            if applied.get(occurrence.id) == key:
                continue
            trsf = now.trsf().Multiplied(drawn[occurrence.id].trsf().Inverted())
            if not self.viewport.move_component(occurrence.id, trsf):
                return self.rebuild()
            applied[occurrence.id] = key
        self.host.comments.draw()
        self._draw_arrows()
        if getattr(self.browser, "shown_origins", None):
            # a part's origin shown in the view goes where the part went
            self.show_planes()
        self.relations.draw()
        return self._reported(report, moved=True)

    def follow(self) -> AssemblyReport:
        """Catch the picture up with a rule that moved components.

        An icLogic form's slider runs the rule on every move, and the rule
        usually only places things.  Drawing every component afresh for
        that took most of a second on a few hundred parts; when every body
        is the one already on screen, the pictures are shifted instead, as
        a solve's are.  Anything else, a body that changed or a component
        shown or hidden, gets the full rebuild.
        """
        doc = self.document
        if doc is None:
            return AssemblyReport()
        if self.explode.name:
            self.show_components(keep_camera=True)
            return self._reported(getattr(doc, "last_report", None)
                                  or AssemblyReport())
        drawn = getattr(self, "_drawn", None)
        shapes = getattr(self, "_drawn_shapes", None)
        if not drawn or not shapes or set(drawn) != self._showable() or any(
                doc.occurrence(oid) is None
                or doc.occurrence(oid).shape is not shapes.get(oid)
                for oid in drawn):
            return self.rebuild()
        applied = self._applied
        for occurrence in doc.occurrences:
            if occurrence.id not in drawn:
                continue
            now = occurrence.placement
            key = (tuple(now.position), tuple(now.rotation))
            if applied.get(occurrence.id) == key:
                continue
            trsf = now.trsf().Multiplied(drawn[occurrence.id].trsf().Inverted())
            if not self.viewport.move_component(occurrence.id, trsf):
                return self.rebuild()
            applied[occurrence.id] = key
        self.host.comments.draw()
        self._draw_arrows()
        if getattr(self.browser, "shown_origins", None):
            # a part's origin shown in the view goes where the part went
            self.show_planes()
        return self._reported(getattr(doc, "last_report", None) or AssemblyReport(),
                              moved=True)

    def _showable(self):
        """The components that should be on screen, by id."""
        doc = self.document
        return {o.id for o in doc.occurrences
                if not o.suppressed and o.visible and o.shape is not None}

    def restore(self, snapshot: str) -> AssemblyReport:
        """Put the document back as a dialog found it, keeping the bodies.

        Loading the snapshot makes every component afresh, without its
        body; the bodies are the same files as a moment ago, so they are
        handed back rather than read again.
        """
        doc = self.document
        if doc is None:
            return AssemblyReport()
        bodies = {o.id: (o.ref.path, o.model_state, o.shape, o.error)
                  for o in doc.occurrences}
        doc.load_dict(json.loads(snapshot))
        for occurrence in doc.occurrences:
            kept = bodies.get(occurrence.id)
            if kept and kept[0] == occurrence.ref.path \
                    and kept[1] == occurrence.model_state:
                occurrence.shape, occurrence.error = kept[2], kept[3]
        return self.resolve()

    def _reported(self, report: AssemblyReport,
                  moved: bool = False) -> AssemblyReport:
        """Say what the solve came to, in the tree and the status bar."""
        doc = self.document
        studio = getattr(self.host, "studio", None)
        if studio is not None:
            studio.redrawn()
        if moved:
            self.browser.follow_moves()
        else:
            self.browser.refresh()
        self.host.properties.update_from(doc)
        self.host.update_title()
        self.relations.sync()
        measure = getattr(self.host, "measure_dialog", None)
        if measure is not None:
            measure.model_changed()

        host = self.host
        host.status_build.setText(report.message)
        if report.missing or report.errors:
            host.status_build.setStyleSheet("color: %s;" % C.error)
        elif report.dof:
            host.status_build.setStyleSheet("color: %s;" % C.warn)
        else:
            host.status_build.setStyleSheet("color: %s;" % C.text_dim)
        return report

    def show_components(self, keep_camera: bool = True) -> None:
        with fileformat.one_look(), self.viewport.one_frame():
            self._show_components(keep_camera)

    def _show_components(self, keep_camera: bool) -> None:
        doc = self.document
        if doc is None:
            return
        # anything above this level, while it is being edited in place
        ghosts = list(getattr(self, "ghosts", ()))
        selected = set(self.browser.selected_occurrence_ids())
        items: List[Dict[str, Any]] = []
        from ..core import separate
        apart = separate.mode_of(doc)
        apart = separate.assembly(doc, apart) if apart else {}
        for index, occurrence in enumerate(doc.occurrences):
            if occurrence.suppressed or not occurrence.visible:
                continue
            if self._isolated and occurrence.id not in self._isolated:
                continue
            placed = occurrence.placed()
            if placed is None:
                continue
            # Components used to be tinted from a rotating palette so they
            # read apart.  That meant an assembly showed every part in a
            # colour it is not, and setting a material on a part changed
            # nothing where it actually matters.  Each one wears its own
            # appearance now; telling them apart is what selection
            # highlighting and the tree are for.
            path = None if occurrence.weld \
                else doc.component_path(occurrence)
            look = (doc.library.appearance(path)
                    if path and os.path.exists(path) else None)
            item = {
                "id": occurrence.id,
                "shape": placed,
                "appearance": look,
                "highlight": occurrence.id in selected,
            }
            if occurrence.transparent:
                item["transparency"] = TRANSPARENT
            if path and fileformat.is_assembly(path):
                # a sub-assembly: each of its parts in its own colour
                item["looks"] = doc.library.looks(path)
            elif look is not None:
                # a part whose solids have colours of their own
                item["looks"] = doc.library.body_looks(path)
            own = apart.get(occurrence.id)
            if own is not None:
                item["appearance"] = None
                item["looks"] = own if isinstance(own, list) else None
                item["colour"] = None if isinstance(own, list) \
                    else own.colour
            items.append(item)
        # Anything the part workspace left lying about goes: a part's
        # sketches are drawn as an overlay, and switching to an assembly
        # never cleared them, so one would float in the middle of the
        # assembly belonging to nothing.  The arrows below are put back
        # after, because they live in the same overlay.
        # what was picked has to survive the redraw, because the redraw
        # rebuilds every AIS object and the selection lives on those
        idle = (self.tool is None and self.dialog is None
                and getattr(self.host, "measure_dialog", None) is None)
        # a command that is picking has taken its picks already, and those
        # on another assembly, in view until now, are not this one's
        shown = self.viewport.components_of
        held = self.viewport.component_picks() \
            if idle and shown is not None and shown() is doc else []

        self.viewport.box_select_enabled = True
        if idle:
            # an assembly picks whole components unless something has
            # deliberately asked for faces; it used to rest in face mode
            # until a tool had been used once, which is not the state it
            # opens in
            self.viewport.set_selection_mode("assembly")
        self.viewport.clear_overlay()
        self.viewport.set_shape(None, keep_camera=True)
        from . import explode_ui
        before = {item["id"]: item["shape"] for item in items}
        items = explode_ui.shown_items(self, items)
        self.viewport.set_components(items + ghosts, keep_camera=keep_camera)
        self.viewport.components_of = weakref.ref(doc)
        self._show_decals(items, before)
        # where each was drawn, so a solve can shift the pictures into
        # line rather than draw them all again; see resolve()
        self._drawn = {item["id"]: doc.occurrence(item["id"]).placement.copy()
                       for item in items}
        self._applied = {oid: (tuple(p.position), tuple(p.rotation))
                         for oid, p in self._drawn.items()}
        # and with which body, so a rule that only moved things can be
        # followed by shifting pictures; see follow()
        self._drawn_shapes = {item["id"]: doc.occurrence(item["id"]).shape
                              for item in items}
        if held:
            self.viewport.pick_again(held)
        self.show_planes()
        self.draw_component_sketches()
        # the components were just rebuilt underneath them, so the arrows
        # have to be put back where the faces now are
        self._draw_arrows()
        self.relations.draw()
        self.draw_threads()
        self.host.comments.draw()
        explode_ui.draw_trails(self)
        studio = getattr(self.host, "studio", None)
        if studio is not None:
            studio.redrawn()
        if hasattr(self.host, "sync_explode_bar"):
            self.host.sync_explode_bar()

        draw_cog = getattr(self.host, "draw_cog", None)
        if draw_cog is not None:
            draw_cog()

    def draw_threads(self) -> None:
        """The cosmetic threads of every part placed here, read from the
        part files (their Thread features keep where they go), each moved
        to where its part sits; a frame's or other sub-assembly's parts
        too, one level down."""
        from ..core import threads
        doc = self.document
        if doc is None:
            return
        cache = getattr(self, "_thread_cache", None)
        if cache is None:
            cache = self._thread_cache = {}
        pictures = self.__dict__.setdefault("_thread_pictures", {})

        def marks(path):
            try:
                stamp = os.path.getmtime(path)
            except OSError:
                return []
            held = cache.get(path)
            if held is None or held[0] != stamp:
                held = (stamp, threads.marks_in_file(path))
                cache[path] = held
                pictures[path] = threads.picture(held[1])
            return held[1]

        from OCP.TopLoc import TopLoc_Location
        from ..core import explode
        out: Dict[int, List[Any]] = {}
        drawn = getattr(self, "_drawn", None) or {}
        view = self.explode.view(doc)
        moved = view.transforms(self.explode.step or None) if view else {}
        subs = getattr(self, "_thread_subs", None)
        if subs is None:
            subs = self._thread_subs = {}

        def inside(path):
            """A sub-assembly's threaded parts and where they sit in it,
            read once per change of its file: an icLogic slider redraws
            these on every move, and reading each sub-assembly again every
            time cost a tenth of a second on a machine of eighty of them."""
            try:
                stamp = os.path.getmtime(path)
            except OSError:
                return []
            held = subs.get(path)
            if held is None or held[0] != stamp:
                found = []
                try:
                    from ..core.assembly import AssemblyDocument
                    sub = AssemblyDocument.load(path)
                except Exception:  # noqa: BLE001
                    sub = None
                for inner in (sub.occurrences if sub is not None else ()):
                    if inner.suppressed or not inner.visible:
                        continue
                    ipath = inner.ref.resolve(sub.base_dir) \
                        if sub.base_dir else None
                    if ipath and os.path.exists(ipath) \
                            and not fileformat.is_assembly(ipath) \
                            and marks(ipath):
                        found.append((ipath, inner.placement.trsf()))
                held = (stamp, found)
                subs[path] = held
            return held[1]

        def place(wires, path, trsf):
            if marks(path):
                wires.append(pictures[path].Moved(TopLoc_Location(trsf)))

        for occurrence in doc.occurrences:
            if occurrence.suppressed or not occurrence.visible:
                continue
            path = None if occurrence.weld \
                else doc.component_path(occurrence)
            if not path or not os.path.exists(path):
                continue
            # where its picture was drawn: from there on they move as one
            if occurrence.id not in drawn:
                continue
            trsf = drawn[occurrence.id].trsf()
            if occurrence.id in moved:
                trsf = explode.trsf_of(moved[occurrence.id]).Multiplied(trsf)
            wires = out.setdefault(occurrence.id, [])
            if fileformat.is_assembly(path):
                for ipath, inner in inside(path):
                    place(wires, ipath, trsf.Multiplied(inner))
            else:
                place(wires, path, trsf)
        try:
            self.viewport.set_component_threads(out)
        except Exception:  # noqa: BLE001
            pass

    def _item_clicked(self, kind: str, key: str) -> None:
        """A row of the part edited in place: to its feature window."""
        if getattr(self.host, "in_place", None) and self.host.in_part:
            self.host._tree_item_clicked(kind, key)

    def show_hover(self, kind: str, item_id: int, owner: int = 0) -> None:
        """Light up in the view what the pointer is over in the tree: a
        component, or one member of a frame, so a long list of members
        can be told apart without clicking each."""
        host = self.host
        if getattr(host, "in_place", None) and host.in_part:
            # inside a part edited in place its features are what the rows
            # are, lit up the way the part's own tree lights them (#39)
            host._tree_hovered("feature" if kind == "feature" else "",
                               str(item_id) if kind == "feature" else "")
            if kind == "feature":
                return
        vp = self.viewport
        vp.remove_drawn(getattr(self, "_hover_drawn", []))
        self._hover_drawn = []
        doc = self.document
        shape = None
        if doc is not None and kind == "occurrence":
            occurrence = doc.occurrence(item_id)
            if occurrence is not None and occurrence.visible \
                    and not occurrence.suppressed:
                shape = occurrence.placed()
        elif doc is not None and kind == "frame_member":
            from .frames_ui import member_shapes
            shape = member_shapes(doc, owner).get(item_id)
        elif doc is not None and kind == "work":
            with vp.collecting() as drawn:
                self._draw_work(doc.work_item(item_id), C.highlight)
            self._hover_drawn = drawn
        elif doc is not None and kind.startswith("origin:"):
            # an origin's plane, axis or point, the assembly's or a part's,
            # shown where it is for as long as the pointer is on its row
            with vp.collecting() as drawn:
                self._draw_origin(kind.split(":", 1)[1], item_id)
            self._hover_drawn = drawn
        if shape is not None and not shape.IsNull():
            with vp.collecting() as drawn:
                vp.draw_ghost(shape, C.highlight, 0.45)
            self._hover_drawn = drawn
        vp.redraw()

    def _origin_size(self) -> float:
        """How big an origin plane or axis is drawn: a share of the
        assembly, so it reads at any scale."""
        cached = getattr(self, "_origin_size_cache", None)
        doc = self.document
        key = (id(doc), len(doc.occurrences) if doc is not None else 0)
        if cached is not None and cached[0] == key:
            return cached[1]
        lo, hi = [1e18] * 3, [-1e18] * 3
        for occurrence in (doc.occurrences if doc is not None else []):
            try:
                placed = occurrence.placed()
                if placed is None or placed.IsNull():
                    continue
                box = kernel.bounding_box(placed)
            except Exception:
                continue
            lo = [min(lo[k], box[k]) for k in range(3)]
            hi = [max(hi[k], box[k + 3]) for k in range(3)]
        size = 50.0 if lo[0] > hi[0] else max(
            10.0, 0.35 * math.dist(lo, hi))
        self._origin_size_cache = (key, size)
        return size

    def _draw_origin(self, what: str, occurrence_id: int) -> None:
        """Draw one origin plane, axis or point lit up: the assembly's own
        (occurrence 0) or a placed part's, where the part sits."""
        vp = self.viewport
        doc = self.document
        placement = None
        if occurrence_id:
            occurrence = doc.occurrence(occurrence_id)
            if occurrence is None:
                return
            placement = occurrence.placement

        def at(p):
            return placement.apply_point(p) if placement else tuple(p)

        def way(d):
            return placement.apply_direction(d) if placement else tuple(d)

        size = self._origin_size()
        colour = C.highlight
        planes = {"XY": ((1, 0, 0), (0, 1, 0)), "XZ": ((1, 0, 0), (0, 0, 1)),
                  "YZ": ((0, 1, 0), (0, 0, 1))}
        axes = {"X": (1, 0, 0), "Y": (0, 1, 0), "Z": (0, 0, 1)}
        o = at((0.0, 0.0, 0.0))
        if what in planes:
            u, v = (way(d) for d in planes[what])
            h = size / 2.0
            corners = [tuple(o[k] + su * h * u[k] + sv * h * v[k]
                             for k in range(3))
                       for su, sv in ((-1, -1), (1, -1), (1, 1), (-1, 1))]
            vp.draw_fill(corners, colour, 0.7, preview=False)
            for i in range(4):
                vp.draw_edge(corners[i], corners[(i + 1) % 4], colour, 1.6)
        elif what in axes:
            d = way(axes[what])
            vp.draw_edge(tuple(o[k] - d[k] * size / 2.0 for k in range(3)),
                         tuple(o[k] + d[k] * size / 2.0 for k in range(3)),
                         colour, 2.4)
        elif what == "point":
            vp.draw_point(o, colour, 6.0)

    def view_hovered(self, shape, occurrence: int) -> None:
        """The pointer over a part in the view: its row lit up in the tree
        (GitHub #31)."""
        self.browser.light_row("occurrence" if occurrence and occurrence > 0
                               else "", occurrence)

    def origin_clicked(self, occurrence_id: int, what: str) -> None:
        """A placed part's origin plane, axis or point clicked in the tree:
        into the constraint being made, if one is, as a face picked on the
        model would go (GitHub #31)."""
        for dialog in (getattr(self, "dialog", None),
                       getattr(self.host, "_active_dialog", None)):
            if dialog is not None and hasattr(dialog, "take_origin"):
                dialog.take_origin(occurrence_id, what)
                return
        measure = getattr(self.host, "measure_dialog", None)
        if measure is not None:
            measure.take_origin(occurrence_id, what)

    # ------------------------------------------- the parts' sketches, placed

    def _component_sketches(self):
        """(occurrence, sketch id, sketch) for every sketch that shows in
        a part placed here: what shows in the part shows here too, as it
        does in Inventor, moved to where the part sits."""
        doc = self.document
        if doc is None:
            return
        host = self.host
        for occurrence in doc.occurrences:
            if occurrence.suppressed or not occurrence.visible:
                continue
            path = doc.component_path(occurrence)
            if not path or fileformat.is_assembly(path):
                continue
            part = None
            live = getattr(host, "_live_document", None)
            if live is not None:
                part = live(path)
            if part is None and hasattr(host, "component_document"):
                try:
                    # most parts show none, and need not be opened for it
                    if not fileformat.glance(path)["sketches"]:
                        continue
                except (OSError, ValueError, KeyError,
                        fileformat.FileFormatError):
                    continue
                part = host.component_document(path)
            if part is None or not hasattr(part, "visible_sketches"):
                continue
            sketches = part.all_sketches()
            for feature in part.visible_sketches():
                sketch = sketches.get(feature.id) or feature.sketch
                if sketch is not None:
                    yield occurrence, feature.id, sketch

    def component_sketch_lines(self) -> Dict[Any, Any]:
        """{(occurrence id, sketch id, line id): (start, end)} in the
        assembly's coordinates: the lines a frame can be put on."""
        out: Dict[Any, Any] = {}
        for occurrence, sketch_id, sketch in self._component_sketches():
            plane = sketch.plane
            for eid, entity in sketch.entities.items():
                if entity.kind != "line" or entity.construction:
                    continue
                a = sketch.points[entity.points[0]]
                b = sketch.points[entity.points[1]]
                out[(occurrence.id, sketch_id, eid)] = (
                    occurrence.placement.apply_point(plane.to_3d(a.x, a.y)),
                    occurrence.placement.apply_point(plane.to_3d(b.x, b.y)))
        # and the straight edges of every part placed here: a frame or a
        # pipe can be put along a block's edges, from corner to corner
        from ..core import frames
        for occurrence, part in self._component_parts():
            for sid, (_plane, _name, lines) in frames.model_edges(
                    part).items():
                for lid, (a, b) in lines.items():
                    out[(occurrence.id, sid, lid)] = (
                        occurrence.placement.apply_point(a),
                        occurrence.placement.apply_point(b))
        return out

    def _component_parts(self):
        """(occurrence, part document) for every part shown here that is
        not itself a frame's member or a pipe."""
        from ..core import frames
        doc = self.document
        if doc is None:
            return
        host = self.host
        for occurrence in doc.occurrences:
            if occurrence.suppressed or not occurrence.visible:
                continue
            path = doc.component_path(occurrence)
            if not path or fileformat.is_assembly(path):
                continue
            try:
                if frames.is_member_part(path):
                    continue
            except Exception:
                pass
            part = None
            live = getattr(host, "_live_document", None)
            if live is not None:
                part = live(path)
            if part is None and hasattr(host, "component_document"):
                part = host.component_document(path)
            if part is not None and getattr(part, "shape", None) is not None:
                yield occurrence, part

    def draw_component_sketches(self) -> None:
        """Into the overlay, so it goes with the assembly's pictures when
        the window turns to something else."""
        from OCP.BRep import BRep_Builder
        from OCP.TopoDS import TopoDS_Compound
        from . import explode_ui
        apart = explode_ui.places(self)
        for occurrence, _sid, sketch in self._component_sketches():
            if apart is not None and occurrence.id not in apart:
                continue                # the exploded view leaves it out
            builder = BRep_Builder()
            compound = TopoDS_Compound()
            builder.MakeCompound(compound)
            count = 0
            for eid, entity in sketch.entities.items():
                if entity.kind == "point":
                    continue
                try:
                    edge = kernel._sketch_edge(sketch, eid)
                except Exception:
                    edge = None
                if edge is not None:
                    builder.Add(compound, edge)
                    count += 1
            if count:
                placed = compound.Moved(occurrence.placement.location())
                if apart is not None and apart[occurrence.id] is not None:
                    placed = placed.Moved(apart[occurrence.id])
                self.viewport.draw_component_sketch(
                    occurrence.id, placed, C.sketch_line, 1.6)
        # the assembly's own sketches, where they are (GitHub #56)
        sketching = getattr(self.host, "asm_sketch", None)
        for compound in (sketching.lines() if sketching is not None else []):
            self.viewport.draw_shape(compound, C.sketch_line, 1.6,
                                     fittable=True)
        self.viewport.redraw()

    # ------------------------------------------------- which way a face looks

    def show_arrows(self, items: Sequence[Any]) -> None:
        """Draw a normal arrow on each of ``(attachment, colour)``.

        This is the thing that makes Mate and Flush legible before the
        second pick: an arrow stands out of each chosen face along the way
        it looks, so two arrows pointing at each other are about to mate and
        two pointing the same way are about to go flush.
        """
        self._arrows = list(items)
        self._draw_arrows()

    def clear_arrows(self) -> None:
        self._arrows = []
        self.viewport.clear_preview()
        self.viewport.redraw()

    def _draw_arrows(self) -> None:
        doc = self.document
        self.viewport.clear_preview()
        if doc is None or not self._arrows:
            return
        for attachment, colour in self._arrows:
            # the face or edge itself lit up in its colour, so it is plain
            # which is first and which is second
            shape = doc.world_shape(attachment)
            if shape is not None:
                self.viewport.draw_tint(shape, colour)
            frame = doc.world_frame(attachment)
            if frame is None:
                continue
            self.viewport.draw_arrow(frame.origin, frame.direction, colour)
        self.viewport.redraw()

    def visible_planes(self) -> Dict[str, Any]:
        from ..core.sketch import STANDARD_PLANES

        return {key: plane for key, plane in STANDARD_PLANES.items()
                if key not in self.browser.hidden_planes}

    def _plane_size(self) -> float:
        doc = self.document
        if doc is None or doc.shape is None:
            return 45.0
        xmin, ymin, zmin, xmax, ymax, zmax = kernel.bounding_box(doc.shape)
        return max(25.0, max(xmax - xmin, ymax - ymin, zmax - zmin) * 0.7)

    def set_planes(self, on: bool) -> None:
        """All three of the assembly's origin planes, shown or not."""
        self.browser.hidden_planes = set() if on else {"XY", "XZ", "YZ"}
        self.browser.refresh()
        self.show_planes()

    def toggle_plane(self, key: str) -> None:
        if key in self.browser.hidden_planes:
            self.browser.hidden_planes.discard(key)
        else:
            self.browser.hidden_planes.add(key)
        self.browser.refresh()
        self.show_planes()

    def show_planes(self) -> None:
        """The assembly's own origin planes that are visible, and every
        placed part's origin planes and axes made visible in the tree,
        where each part now sits; all of them pickable (GitHub #33)."""
        from ..core.sketch import STANDARD_PLANES, SketchPlane
        planes = dict(self.visible_planes())
        labels: Dict[str, str] = {}
        axes: Dict[str, Any] = {}
        doc = self.document
        size = self._plane_size()
        shown = getattr(self.browser, "shown_origins", set())
        directions = {"X": (1.0, 0.0, 0.0), "Y": (0.0, 1.0, 0.0),
                      "Z": (0.0, 0.0, 1.0)}
        for entry in sorted(shown):
            oid, _sep, what = entry.partition(":")
            occurrence = doc.occurrence(int(oid)) if doc else None
            if occurrence is None or occurrence.suppressed \
                    or not occurrence.visible:
                continue
            placement = occurrence.placement
            key = "occ:%s:%s" % (oid, what)
            labels[key] = "%s %s" % (occurrence.label, what)
            o = placement.apply_point((0.0, 0.0, 0.0))
            if what in STANDARD_PLANES:
                base = STANDARD_PLANES[what]
                planes[key] = SketchPlane(
                    o, placement.apply_direction(base.normal),
                    placement.apply_direction(base.xdir), key)
            elif what in directions:
                d = placement.apply_direction(directions[what])
                h = size / 2.0
                axes[key] = (tuple(o[k] - d[k] * h for k in range(3)),
                             tuple(o[k] + d[k] * h for k in range(3)))
        from ..core import asm_work
        dots = []
        for w in (getattr(doc, "work", None) or []) if doc else []:
            if not w.visible:
                continue
            frame = asm_work.world_frame(doc, w)
            if frame is None:
                continue
            key = "work:%d" % w.id
            o, d = frame.origin, frame.direction
            if w.kind == asm_work.POINT_KIND:
                # a work point is a small dot, as Inventor's: no axes through
                # it and no name beside it
                dots.append(o)
                continue
            labels[key] = w.name
            if w.kind == asm_work.PLANE_KIND:
                planes[key] = SketchPlane(o, d, _square_to(d), key)
            elif w.kind == asm_work.AXIS_KIND:
                h = size / 2.0
                axes[key] = (tuple(o[k] - d[k] * h for k in range(3)),
                             tuple(o[k] + d[k] * h for k in range(3)))
        self.viewport.show_planes(planes, size, labels, axes)
        self._draw_work_dots(dots)

    def _draw_work_dots(self, dots) -> None:
        vp = self.viewport
        vp.remove_drawn(getattr(self, "_work_dots", []))
        with vp.collecting() as drawn:
            for o in dots:
                vp.draw_point(tuple(o), C.warn, 9.0,
                              marker=_DOT)
        self._work_dots = list(drawn)
        vp.redraw()

    # ------------------------------------- the assembly's work features

    def _draw_work(self, item, colour) -> None:
        """One work plane, axis or point drawn lit up where it is."""
        from ..core import asm_work
        doc = self.document
        frame = asm_work.world_frame(doc, item) if item else None
        if frame is None:
            return
        vp = self.viewport
        size = self._origin_size()
        o, d = frame.origin, frame.direction
        if item.kind == asm_work.PLANE_KIND:
            u = _square_to(d)
            v = (d[1] * u[2] - d[2] * u[1], d[2] * u[0] - d[0] * u[2],
                 d[0] * u[1] - d[1] * u[0])
            h = size / 2.0
            corners = [tuple(o[k] + su * h * u[k] + sv * h * v[k]
                             for k in range(3))
                       for su, sv in ((-1, -1), (1, -1), (1, 1), (-1, 1))]
            vp.draw_fill(corners, colour, 0.7, preview=False)
        elif item.kind == asm_work.AXIS_KIND:
            h = size / 2.0
            vp.draw_edge(tuple(o[k] - d[k] * h for k in range(3)),
                         tuple(o[k] + d[k] * h for k in range(3)),
                         colour, 2.4)
        else:
            # lit up as a slightly bigger dot, not a cross
            vp.draw_point(tuple(o), colour, 12.0, marker=_DOT)

    def work_clicked(self, item_id: int) -> None:
        """A work item clicked in the tree: into the constraint being made,
        if one is."""
        dialog = getattr(self, "dialog", None)
        if dialog is not None and hasattr(dialog, "take_work"):
            dialog.take_work(item_id)

    def new_work(self, kind: str) -> None:
        """Plane, Axis or Point on the Assemble tab (GitHub #46): from the
        assembly's origin, a work item, or the face, edge or corner of a
        component picked first."""
        doc = self.document
        if doc is None:
            return
        on = self._picked_for_work()
        dialog = WorkItemDialog(self.host, doc, kind, on=on)
        if dialog.exec() != QtWidgets.QDialog.Accepted:
            return
        from ..core import asm_work
        doc.push_undo()
        item = asm_work.add(doc, kind, base=dialog.base(), on=dialog.on(),
                            offset=dialog.offset(), name=dialog.name())
        doc.modified = True
        self.rebuild()
        self.show_planes()
        self.host.status_message.setStyleSheet("")
        self.host.status_message.setText(
            "%s made%s." % (item.name, ": " + item.error if item.error
                            else ", and can be picked in a constraint"))

    # ------------------------------------------------ the work feature tool

    WORK_PROMPT = {
        "plane": ("Work plane: drag off a face or plane for an offset, or "
                  "click two edges, three corners, an edge and a corner, or "
                  "an edge and then a face or plane to tilt from. Esc to "
                  "cancel."),
        "axis": ("Work axis: click a straight edge or a round face, two "
                 "planes or faces for where they meet, or two corners. Esc "
                 "to cancel."),
        "point": ("Work point: click a corner, or a round edge for its "
                  "centre. Esc to cancel."),
    }

    def start_work_tool(self, kind: str, mode: str = "") -> None:
        """Plane, Axis or Point on the Assemble tab, worked as the part's
        own are: picks in the view, a drag for an offset, and what is made
        follows the components it was made from."""
        doc = self.document
        if doc is None:
            return
        host = self.host
        if getattr(host, "_plane_tool_active", False):
            host._end_plane_tool()
        self.close_dialogs()
        self._work_kind = kind
        # an option off the button's menu (GitHub #59): the picks it needs,
        # in order; none, and the picks say what is meant
        self._work_mode = mode
        self._work_picks = []
        self._work_drag = None
        host._plane_tool_active = True
        vp = self.viewport
        vp.plane_tool = True
        # corners, edges and faces of every component, whichever is nearest
        vp.set_selection_mode("project")
        vp.clear_selection()
        planes = dict(self.visible_planes())
        for w in doc.work:
            if w.kind != "plane" or not w.visible:
                continue
            frame = asm_work_frame(doc, w)
            if frame is not None:
                planes["work:%d" % w.id] = _sketch_plane(frame, w.name)
        if kind != "point":
            vp.show_plane_picker(planes, self._plane_size())
        host.status_message.setStyleSheet("")
        from ..core import workgeom
        found = workgeom.option(kind, mode) if mode else None
        host.status_message.setText(
            "%s: %s. Esc to cancel." % (found[1], found[3]) if found
            else self.WORK_PROMPT[kind])

    def work_tool_active(self) -> bool:
        return getattr(self, "_work_kind", None) is not None \
            and getattr(self.host, "_plane_tool_active", False)

    def end_work_tool(self) -> None:
        self._work_kind = None
        self._work_picks = []
        self._work_drag = None
        vp = self.viewport
        vp.set_selection_mode("assembly")

    def _ref_of_key(self, key: str):
        """A plane or axis picked off the picker or the sheets on show, as
        a work item keeps it."""
        if key.startswith("work:") and key[5:].isdigit():
            return {"work": int(key[5:])}
        if key.startswith("occ:"):
            _occ, oid, what = key.split(":", 2)
            return {"part_origin": [int(oid), what]}
        if key in ("XY", "XZ", "YZ", "X", "Y", "Z"):
            return {"origin": key}
        return None

    # how near, on screen, a corner or a straight edge has to be to be the
    # pick rather than the face or plane under it, as in a part
    WORK_POINT_PIXELS = 9
    WORK_LINE_PIXELS = 7

    def _snapped_pick(self):
        """A corner of a component within a few pixels of the press, or,
        failing that, a straight edge: (occurrence id, placed sub-shape),
        or None.  A corner beats the edge or face it ends, as in a part."""
        from OCP.BRep import BRep_Tool
        from OCP.BRepAdaptor import BRepAdaptor_Curve
        from OCP.GeomAbs import GeomAbs_Line
        from OCP.TopAbs import TopAbs_VERTEX
        from OCP.TopoDS import TopoDS
        vp = self.viewport
        pos = getattr(vp, "_press_pos", None)
        doc = self.document
        if pos is None or doc is None:
            return None
        x, y = pos.x(), pos.y()
        best, dp = None, self.WORK_POINT_PIXELS
        line, dl = None, self.WORK_LINE_PIXELS
        for occurrence in doc.occurrences:
            if (occurrence.suppressed or not occurrence.visible
                    or occurrence.shape is None):
                continue
            placed = occurrence.placed()
            if placed is None or placed.IsNull():
                continue
            vertices = kernel.explore(placed, TopAbs_VERTEX)
            if len(vertices) > 4000:
                continue
            for v in vertices:
                p = BRep_Tool.Pnt_s(TopoDS.Vertex_s(v))
                sx, sy = vp.project((p.X(), p.Y(), p.Z()))
                d = math.hypot(sx - x, sy - y)
                if d < dp:
                    dp, best = d, (occurrence.id, v)
            if best is not None:
                continue
            for e in kernel.edges(placed):
                curve = BRepAdaptor_Curve(TopoDS.Edge_s(e))
                if curve.GetType() != GeomAbs_Line:
                    continue
                a = curve.Value(curve.FirstParameter())
                b = curve.Value(curve.LastParameter())
                (ax, ay) = vp.project((a.X(), a.Y(), a.Z()))
                (bx, by) = vp.project((b.X(), b.Y(), b.Z()))
                dx, dy = bx - ax, by - ay
                span = dx * dx + dy * dy
                t = 0.0 if span == 0 else max(0.0, min(1.0, (
                    (x - ax) * dx + (y - ay) * dy) / span))
                d = math.hypot(x - (ax + t * dx), y - (ay + t * dy))
                if d < dl:
                    dl, line = d, (occurrence.id, e)
        return best or line

    def _attachment_of(self, occurrence_id: int, shape):
        """A placed corner, edge or face of a component as an attachment
        that finds it again however the part is remodelled."""
        from OCP.TopAbs import TopAbs_EDGE, TopAbs_FACE, TopAbs_VERTEX
        doc = self.document
        occurrence = doc.occurrence(occurrence_id)
        if occurrence is None or occurrence.shape is None:
            return None
        kind = {TopAbs_FACE: "face", TopAbs_EDGE: "edge",
                TopAbs_VERTEX: "vertex"}.get(shape.ShapeType())
        if kind is None:
            return None
        local = occurrence.unplaced(shape)
        if kind == "vertex":
            frame = constraints3d.frame_from_shape(local)
            if frame is None:
                return None
            return Attachment(occurrence=occurrence_id, kind="face", ref=None,
                              frame=frame, text="corner")
        attachment = doc.attach(occurrence, kind, local)
        if attachment is not None and not attachment.text:
            attachment.text = kind
        return attachment

    def _ref_of_pick(self):
        """What the press landed on, as (ref, frame), or (None, None)."""
        from ..core import asm_work
        doc = self.document
        vp = self.viewport
        snapped = self._snapped_pick()
        if snapped is not None:
            attachment = self._attachment_of(*snapped)
            if attachment is not None:
                ref = {"on": attachment.to_dict()}
                frame = asm_work.ref_frame(doc, ref)
                if frame is not None:
                    return ref, frame
        key = vp.picked_plane()
        if key:
            ref = self._ref_of_key(key)
            frame = asm_work.ref_frame(doc, ref) if ref else None
            return (ref, frame) if frame is not None else (None, None)
        attachment = self._picked_for_work()
        if attachment is None:
            return None, None
        ref = {"on": attachment.to_dict()}
        frame = asm_work.ref_frame(doc, ref)
        return (ref, frame) if frame is not None else (None, None)

    def work_tool_pressed(self) -> None:
        """A press in the view while the tool is up: a pick taken, an item
        made once the picks say what it is, or a drag begun off a plane."""
        from ..core import constraints3d as c3d
        host = self.host
        ref, frame = self._ref_of_pick()
        self.viewport.clear_selection()
        if ref is None:
            return
        what = ("plane" if frame.kind == c3d.PLANE else
                "point" if frame.kind == c3d.POINT else "line")
        mode = getattr(self, "_work_mode", "")
        if mode and mode != "offset":
            self._guided_pick(ref, frame, what)
            return
        picks = self._work_picks
        picks.append((what, ref, frame))
        kinds = [p[0] for p in picks]
        refs = [p[1] for p in picks]
        kind = self._work_kind
        if kind == "plane":
            if kinds == ["plane"]:
                self._begin_work_drag(ref, frame)
                return
            if kinds == ["line", "line"]:
                return self._make_work("two_lines", refs)
            if kinds == ["point"] * 3:
                return self._make_work("three_points", refs)
            if sorted(kinds) == ["line", "point"]:
                return self._make_work("line_point", refs)
            if kinds == ["line", "plane"]:
                return self._make_work("line_plane", refs, angle="90")
            if kinds not in (["line"], ["point"], ["point", "point"]):
                del picks[:-1]
                if picks[0][0] == "plane":
                    self._begin_work_drag(ref, frame)
                    return
        elif kind == "axis":
            if kinds == ["line"]:
                return self._make_work("offset", refs)
            if kinds == ["plane", "plane"]:
                return self._make_work("two_planes", refs)
            if kinds == ["point", "point"]:
                return self._make_work("two_points", refs)
            if kinds not in (["plane"], ["point"]):
                del picks[:-1]
                if picks[0][0] == "line":
                    return self._make_work("offset", [picks[0][1]])
        else:
            if what in ("point",) or frame.kind == c3d.CIRCLE:
                return self._make_work("offset", [ref])
            del picks[:]
            host.status_message.setText(
                "A work point goes on a corner, or the centre of a round "
                "edge: click one of those.")
            return
        self._mark_work_picks()
        host.status_message.setStyleSheet("")
        if kinds[-1:] == ["line"] and kind == "plane" and len(picks) == 1:
            host.status_message.setText(
                "Edge picked: now another edge, a corner the plane goes "
                "through square to it, or a face or plane to tilt from.")
        else:
            host.status_message.setText(
                "%s picked: pick %s." % (", ".join(kinds), {
                    "plane": "the rest of what the plane goes through",
                    "axis": "the other one"}.get(kind, "")))

    def _guided_pick(self, ref, frame, what) -> None:
        """A pick for an option chosen off the menu: kept when it is what
        the option needs next, and the item made once it has them all."""
        from ..core import workgeom
        kind, mode = self._work_kind, self._work_mode
        frames = [p[2] for p in self._work_picks] + [frame]
        needs = workgeom.option(kind, mode)[2]
        host = self.host
        host.status_message.setStyleSheet("")
        if not workgeom.fits(kind, mode, frames):
            wanted = needs[len(frames) - 1] if len(frames) <= len(needs) \
                else needs[-1]
            host.status_message.setText(
                "That is not %s: pick %s." % (
                    workgeom.NEEDS_LABEL[wanted],
                    workgeom.NEEDS_LABEL[wanted]))
            return
        self._work_picks.append((what, ref, frame))
        if workgeom.complete(kind, mode, frames):
            refs = [p[1] for p in self._work_picks]
            if mode == "grounded":
                # put down where the corner is, then grounded there: it does
                # not follow the part (Inventor's Grounded Point)
                self._make_work("fixed", [{"frame": workgeom.make(
                    kind, mode, frames).to_dict()}])
                return
            self._make_work(mode, refs,
                            angle="90" if mode == "line_plane" else "0",
                            ask=kind == "plane" and mode not in NO_VALUES)
            return
        self._mark_work_picks()
        host.status_message.setText(
            "Now %s." % workgeom.NEEDS_LABEL[needs[len(frames)]])

    def _mark_work_picks(self) -> None:
        from ..core import constraints3d as c3d
        vp = self.viewport
        vp.clear_preview()
        for what, _ref, frame in self._work_picks:
            if what == "point":
                vp.draw_point(frame.origin, C.warn, 4.0, preview=True)
            elif what == "line":
                h = self._plane_size() * 0.5
                d = frame.direction
                a = tuple(frame.origin[i] - d[i] * h for i in range(3))
                b = tuple(frame.origin[i] + d[i] * h for i in range(3))
                vp.draw_edge(a, b, C.warn, 3.0, preview=True)
            elif frame.kind == c3d.PLANE:
                vp.draw_plane(_sketch_plane(frame, ""), self._plane_size()
                              * 0.6, C.warn, preview=True, transparency=0.8)
        vp.redraw()

    def _begin_work_drag(self, ref, frame) -> None:
        self._work_drag = (ref, frame)
        vp = self.viewport
        vp.hide_plane_picker()
        vp.begin_axis_drag(tuple(frame.origin), tuple(frame.direction))
        self.work_drag_moved(0.0)

    def work_drag_moved(self, distance: float) -> None:
        if self._work_drag is None:
            return
        _ref, frame = self._work_drag
        n = frame.direction
        moved = tuple(frame.origin[i] + n[i] * distance for i in range(3))
        preview = _sketch_plane(type(frame)(frame.kind, moved, n), "")
        size = self._plane_size() * 0.7
        vp = self.viewport
        vp.clear_preview()
        vp.draw_plane(preview, size, C.warn, preview=True, transparency=0.82)
        vp.draw_edge(tuple(frame.origin), moved, C.warn, 1.6, preview=True,
                     dashed=True)
        vp.draw_text("%.2f mm" % distance, preview.to_3d(size * 0.08,
                                                         size * 0.08),
                     C.warn, 16.0, preview=True)
        vp.redraw()
        self.host.status_message.setText(
            "Offset %.2f mm - release to place." % distance)

    def work_drag_finished(self, distance: float) -> None:
        if self._work_drag is None:
            return
        ref, _frame = self._work_drag
        self._work_drag = None
        offset = "%.3g" % (distance if abs(distance) > 0.05 else 10.0)
        self._make_work("offset", [ref], offset=offset, ask=True)

    def _make_work(self, mode: str, refs, angle: str = "0",
                   offset: str = "0", ask: bool = False) -> None:
        from ..core import asm_work
        doc = self.document
        kind = self._work_kind
        self.host._end_plane_tool()
        doc.push_undo()
        item = asm_work.add(doc, kind, mode=mode, refs=refs, angle=angle,
                            offset=offset)
        doc.modified = True
        self.rebuild()
        self.show_planes()
        host = self.host
        if ask and not item.error and not self._ask_values(item):
            return
        if item.error:
            host.status_message.setStyleSheet("color: %s;" % C.warn)
            host.status_message.setText("%s: %s" % (item.name, item.error))
            return
        host.status_message.setStyleSheet("")
        follows = asm_work.followed(item)
        host.status_message.setText(
            "%s made%s. Double-click it to change it." % (
                item.name, ", following %s" % ", ".join(
                    doc.occurrence(o).label for o in follows
                    if doc.occurrence(o) is not None) if follows else ""))

    def _ask_values(self, item) -> bool:
        """The plane just made, its offset (and angle, for one at an angle
        to a plane) typed in, as a part's plane asks.  Cancel takes it back
        out; False then."""
        from ..core import asm_work
        doc = self.document
        dialog = WorkItemDialog(self.host, doc, item.kind, item=item)
        if dialog.exec() != QtWidgets.QDialog.Accepted:
            asm_work.remove(doc, item.id)
            doc.modified = True
            self.rebuild()
            self.show_planes()
            self.browser.refresh()
            self.host.status_message.setText("Cancelled.")
            return False
        item.name = dialog.name() or item.name
        item.offset = dialog.offset()
        item.angle = dialog.angle()
        doc.modified = True
        self.rebuild()
        self.show_planes()
        self.browser.refresh()
        return True

    def _picked_for_work(self):
        """The component face, edge or corner picked in the view, as an
        attachment a work item can be made on; None when nothing is."""
        from OCP.TopAbs import TopAbs_EDGE, TopAbs_FACE, TopAbs_VERTEX
        doc = self.document
        try:
            picked = self.viewport.selected_component_shapes()
        except Exception:
            picked = []
        if not picked:
            return None
        occurrence_id, shape = picked[0]
        occurrence = doc.occurrence(occurrence_id)
        if occurrence is None or occurrence.shape is None:
            return None
        kind = {TopAbs_FACE: "face", TopAbs_EDGE: "edge",
                TopAbs_VERTEX: "vertex"}.get(shape.ShapeType())
        if kind is None:
            return None
        local = occurrence.unplaced(shape)
        if kind == "vertex":
            frame = constraints3d.frame_from_shape(local)
            if frame is None:
                return None
            return Attachment(occurrence=occurrence_id, kind="face", ref=None,
                              frame=frame, text="corner")
        attachment = doc.attach(occurrence, kind, local)
        if attachment is not None and not attachment.text:
            attachment.text = kind
        return attachment

    def work_action(self, action: str, item_id: int) -> None:
        from ..core import asm_work
        doc = self.document
        item = doc.work_item(item_id) if doc is not None else None
        if item is None:
            return
        if action == "visible":
            item.visible = not item.visible
        elif action == "free":
            # kept where it is now, following nothing; undone with Ctrl+Z
            doc.push_undo()
            if asm_work.set_free(doc, item):
                self.host.status_message.setStyleSheet("")
                self.host.status_message.setText(
                    "%s stays where it is and no longer follows the "
                    "components it was made from." % item.name)
        elif action == "delete":
            doc.push_undo()
            took = asm_work.remove(doc, item_id)
            self.host.status_message.setText(
                "Deleted %s%s." % (item.name, (", with " + ", ".join(took))
                                   if took else ""))
            doc.modified = True
            self.rebuild()
        elif action == "edit":
            dialog = WorkItemDialog(self.host, doc, item.kind, item=item)
            if dialog.exec() != QtWidgets.QDialog.Accepted:
                return
            doc.push_undo()
            item.name = dialog.name() or item.name
            if item.mode == "offset" and not item.refs:
                item.base = dialog.base()
            item.offset = dialog.offset()
            item.angle = dialog.angle()
            doc.modified = True
            self.rebuild()
        doc.modified = True
        self.browser.refresh()
        self.show_planes()

    def toggle_origin(self, occurrence_id: int, what: str) -> None:
        """A part's origin plane or axis shown in the view or hidden; with
        no ``what``, all six of them together."""
        shown = self.browser.shown_origins
        every = ("XY", "XZ", "YZ", "X", "Y", "Z")
        keys = ["%d:%s" % (occurrence_id, w) for w in (
            (what,) if what else every)]
        if what:
            on = keys[0] not in shown
        else:
            on = not any(k in shown for k in keys)
        for key in keys:
            (shown.add if on else shown.discard)(key)
        self.browser.refresh()
        self.show_planes()

    # ------------------------------------------------------ placing parts

    def place_component(self, at_origin: bool = False) -> None:
        """Bring one or more files into the assembly. ``at_origin`` is
        Inventor's Place Grounded at Origin: each one sits with its own
        origin on the assembly's, grounded there (GitHub #34)."""
        doc = self.document
        if doc is None:
            return
        self.take_over()
        start = doc.base_dir or self.host.project_folder()
        paths, _ = QtWidgets.QFileDialog.getOpenFileNames(
            self.host, "Place Component", start,
            "Parts and assemblies (%s);;%s;;%s;;All files (*)" % (
                fileformat.patterns(fileformat.PART, fileformat.ASSEMBLY),
                fileformat.type_filter(fileformat.PART),
                fileformat.type_filter(fileformat.ASSEMBLY)))
        doc = self.document         # the file dialog ran its own loop
        if doc is None or not paths:
            return
        first = not doc.occurrences
        if at_origin or first:
            # the first one stands on the origin, grounded, and is placed
            # as ever; several files at once are then all there
            self.place_files(paths, at_origin)
            if at_origin or len(paths) > 1 or not doc.occurrences:
                return
        paths = self._placeable(paths)
        if not paths:
            return
        from .place_pointer import Carried
        self._carried = Carried(self, paths)
        if not self._carried.parts:         # nothing in it to hang there
            self._drop_carried()
            if not first:
                self.place_files(paths)

    def _drop_carried(self) -> bool:
        """End Place Component where a part still hangs on the pointer."""
        carried, self._carried = self._carried, None
        if carried is None:
            return False
        carried.end()
        return True

    def _placeable(self, paths: List[str]) -> List[str]:
        """Those of these files that can be placed; it says why not."""
        doc, out = self.document, []
        target = os.path.normcase(os.path.abspath(doc.path)) if doc.path else ""
        for path in paths:
            if target and os.path.normcase(os.path.abspath(path)) == target:
                QtWidgets.QMessageBox.warning(
                    self.host, "Place Component",
                    "An assembly cannot place itself.")
                continue
            try:
                fileformat.peek(path)
            except fileformat.FileFormatError as exc:
                QtWidgets.QMessageBox.warning(self.host, "Place Component",
                                              str(exc))
                continue
            out.append(path)
        return out

    def place_files(self, paths: List[str], at_origin: bool = False,
                    at=None) -> None:
        """These files into the assembly: chosen in Place Component, or
        dropped on the window, ``at`` the pixel of the view under them."""
        doc = self.document
        if doc is None or not paths:
            return
        self.take_over()
        self._put(paths, at_origin, at)

    def drop_files(self, paths: List[str], at=None) -> None:
        """Files let go of over the window: ours are placed as they are, a
        STEP or IGES file as a part holding its body, and a ZIP is unpacked
        beside the assembly for what is in it."""
        from ..core import dropped, standard_parts

        doc = self.document
        if doc is None:
            return
        foreign = [p for p in paths if not p.lower().endswith(
            standard_parts.NATIVE)]
        folder = self.library_folder()
        if foreign and not folder:
            QtWidgets.QMessageBox.information(
                self.host, "Place Component",
                "Save the assembly first: a STEP file is kept as a part in "
                "a Library folder beside it.")
            paths = [p for p in paths if p not in foreign]
        ready, failed = [], []
        homes = [h for h in (doc.base_dir, self.host.project_folder()) if h]
        QtWidgets.QApplication.setOverrideCursor(QtCore.Qt.WaitCursor)
        try:
            for path in paths:
                name = os.path.basename(path)
                try:
                    if path.lower().endswith(dropped.ZIP):
                        found = dropped.to_place(dropped.unpack(path, folder))
                        if len(found) > dropped.MOST_PLACED:
                            raise dropped.DropError(
                                "There are %d parts in it. They are unpacked "
                                "in %s: drop the ones you need."
                                % (len(found), folder))
                    else:
                        found = [path]
                    for one in found:
                        name = os.path.basename(one)
                        if one.lower().endswith(
                                standard_parts.FOREIGN):
                            one = standard_parts.part_for_file(
                                dropped.keep(one, folder, homes), folder)
                        ready.append(one)
                except Exception as exc:                # noqa: BLE001
                    failed.append((name, exc))
        finally:
            QtWidgets.QApplication.restoreOverrideCursor()
        if ready:
            self.place_files(ready, at=at)
        if failed:
            QtWidgets.QMessageBox.warning(
                self.host, "Place Component", "\n\n".join(
                    "%s was not placed. %s" % (name, i18n.tr(str(exc)))
                    for name, exc in failed))

    def _put(self, paths: List[str], at_origin: bool = False, at=None,
             where=None) -> bool:
        """These files into the assembly, one step to undo: in a row, under
        the pixel ``at``, or ``where`` they hung on the pointer."""
        doc = self.document
        paths = self._placeable(paths) if doc is not None else []
        if not paths:
            return False
        first = not doc.occurrences
        doc.push_undo()
        arrivals: List[Occurrence] = [doc.place(path) for path in paths]
        # the bodies have to be loaded before anything can be set down beside
        # anything else, so this first rebuild is what measures them
        doc.rebuild()
        if at_origin:
            for occurrence in arrivals:
                occurrence.placement = constraints3d.Placement()
                occurrence.grounded = True
        elif where is not None and len(where) == len(arrivals):
            for occurrence, spot in zip(arrivals, where):
                occurrence.placement = spot
        else:
            self._spread(arrivals)
            if at is not None and not first:
                self._bring_under(arrivals, at)
        report = self.rebuild(keep_camera=not first and (
            at is not None or where is not None))

        self.host.status_message.setStyleSheet("")
        if at_origin:
            said = "Placed %d component(s) on the origin, grounded." % len(
                arrivals)
        else:
            said = "Placed %d component(s). %s" % (
                len(arrivals),
                "The first one is grounded; constrain the rest to it."
                if len(doc.occurrences) == len(arrivals)
                else "Use Constrain to tie them together.")
        self.host.status_message.setText(said)
        self._placed_said = said
        if report.missing:
            QtWidgets.QMessageBox.warning(self.host, "Place Component",
                                          report.message)
        return True

    def _clear_group(self, arrivals: List[Occurrence]) -> None:
        """Move pasted components along X together, just far enough not to
        sit inside what is already there; left alone if they do not."""
        doc = self.document

        def box(occurrences):
            out = None
            for occurrence in occurrences:
                placed = occurrence.placed() if occurrence.shape else None
                if placed is None:
                    continue
                try:
                    b = kernel.bounding_box(placed)
                except Exception:
                    continue
                out = list(b) if out is None else [
                    min(out[0], b[0]), min(out[1], b[1]), min(out[2], b[2]),
                    max(out[3], b[3]), max(out[4], b[4]), max(out[5], b[5])]
            return out

        others = [o for o in doc.occurrences if o not in arrivals]
        theirs, ours = box(others), box(arrivals)
        if theirs is None or ours is None:
            return
        if any(ours[i] > theirs[i + 3] or ours[i + 3] < theirs[i]
               for i in range(3)):
            return
        shift = theirs[3] + PLACE_GAP - ours[0]
        for occurrence in arrivals:
            occurrence.placement.position[0] += shift

    def _bring_under(self, arrivals: List[Occurrence], at) -> None:
        """Move new components, as they lie, so that the first of them has
        its middle under a pixel of the view.  They slide along the pair of
        axes the view looks at most squarely, and keep the third."""
        ray = self.viewport.ray_at(*at)
        lead = next((o for o in arrivals if o.shape is not None), None)
        if ray is None or lead is None:
            return
        try:
            b = kernel.bounding_box(lead.placed())
        except Exception:                               # noqa: BLE001
            return
        middle = [(b[i] + b[i + 3]) / 2.0 for i in range(3)]
        eye, way = ray
        # from a corner all three are as square: the ground, then
        across = max((2, 1, 0), key=lambda i: round(abs(way[i]), 3))
        far = (middle[across] - eye[across]) / way[across]
        shift = [0.0 if i == across else eye[i] + way[i] * far - middle[i]
                 for i in range(3)]
        for occurrence in arrivals:
            for i in range(3):
                occurrence.placement.position[i] += shift[i]

    def _spread(self, arrivals: List[Occurrence]) -> None:
        """Set new components down in a row rather than inside each other.

        Where there is no click to say where, the next free spot along X;
        what hangs on the pointer hangs so beside one another.  Anything
        already constrained is left alone - the solver owns its position.
        """
        doc = self.document
        if doc is None:
            return
        edge: Optional[float] = None
        for occurrence in doc.occurrences:
            if occurrence in arrivals or occurrence.shape is None:
                continue
            placed = occurrence.placed()
            if placed is None:
                continue
            try:
                xmax = kernel.bounding_box(placed)[3]
            except Exception:
                continue
            edge = xmax if edge is None else max(edge, xmax)

        for occurrence in arrivals:
            if occurrence.shape is None:
                continue
            try:
                xmin, _ymin, _zmin, xmax, _a, _b = kernel.bounding_box(
                    occurrence.shape)
            except Exception:
                continue
            if edge is None:
                edge = xmax          # the first one stays on the origin
                continue
            shift = edge + PLACE_GAP - xmin
            occurrence.placement.position = [shift, 0.0, 0.0]
            edge = shift + xmax

    # -------------------------------------------------- standard parts

    def library_folder(self) -> str:
        """Where standard parts from the library are written: a Library
        folder beside the assembly, or in the project when it is not
        saved; "" when there is neither."""
        doc = self.document
        base = (doc.base_dir if doc is not None else "") \
            or self.host.project_folder()
        return os.path.join(base, "Library") if base else ""

    def place_standard(self, chosen) -> Optional[Occurrence]:
        """A standard part from the library, written if it is new, placed."""
        from ..core import standard_parts

        doc = self.document
        if doc is None:
            return None
        folder = self.library_folder()
        if not folder:
            QtWidgets.QMessageBox.information(
                self.host, "Place from Library",
                "Save the assembly first: its standard parts are kept in a "
                "Library folder beside it.")
            return None
        self.take_over()
        try:
            path = standard_parts.write_part(chosen, folder)
        except Exception as exc:                        # noqa: BLE001
            QtWidgets.QMessageBox.warning(self.host, "Place from Library",
                                          "It could not be made: %s" % exc)
            return None
        doc.push_undo()
        arrival = doc.place(path)
        doc.rebuild()
        self._spread([arrival])
        self.rebuild(keep_camera=False)
        self.host.status_message.setStyleSheet("")
        self.host.status_message.setText(
            "Placed %s. Right-click it for Change Size."
            % standard_parts.description(chosen))
        return arrival

    def place_library_file(self, path: str) -> Optional[Occurrence]:
        """A file from one of your own library folders: a part or an
        assembly placed as it is, a STEP or IGES file as a part holding
        its body, kept in the Library folder beside the assembly."""
        from ..core import standard_parts

        doc = self.document
        if doc is None:
            return None
        foreign = os.path.splitext(path)[1].lower() in standard_parts.FOREIGN
        folder = self.library_folder()
        if foreign and not folder:
            QtWidgets.QMessageBox.information(
                self.host, "Place from Library",
                "Save the assembly first: a STEP file is kept as a part in "
                "a Library folder beside it.")
            return None
        if doc.path and os.path.normcase(os.path.abspath(path)) \
                == os.path.normcase(os.path.abspath(doc.path)):
            QtWidgets.QMessageBox.warning(self.host, "Place from Library",
                                          "An assembly cannot place itself.")
            return None
        self.take_over()
        try:
            target = standard_parts.part_for_file(path, folder)
        except Exception as exc:                        # noqa: BLE001
            QtWidgets.QMessageBox.warning(
                self.host, "Place from Library",
                "%s could not be brought in: %s" % (os.path.basename(path),
                                                    exc))
            return None
        doc.push_undo()
        arrival = doc.place(target)
        doc.rebuild()
        self._spread([arrival])
        report = self.rebuild(keep_camera=False)
        self.host.status_message.setStyleSheet("")
        self.host.status_message.setText(
            "Placed %s%s." % (os.path.basename(path),
                              ", as a part" if foreign else ""))
        if report.missing:
            QtWidgets.QMessageBox.warning(self.host, "Place from Library",
                                          report.message)
        return arrival

    def change_size(self, occurrence_id: int, chosen=None) -> bool:
        """Inventor's Change Size: the library's size window again, on a
        placed standard part, and the part swapped for the new size."""
        from ..core import standard_parts
        from .families_ui import sizer

        doc = self.document
        occurrence = doc.occurrence(occurrence_id) if doc else None
        if occurrence is None:
            return False
        current = standard_parts.spec_of(doc.component_path(occurrence))
        if not current:
            return False
        if chosen is None:
            standard_parts.part_families(fresh=True)
            try:
                family = standard_parts.family(current["family"])
            except KeyError:
                QtWidgets.QMessageBox.warning(
                    self.host, "Change Size",
                    "Its family is no longer in the library. The part stays "
                    "as it is.")
                return False
            dialog = sizer(self.host, family, current, "OK")
            self._sizer = dialog
            accepted = dialog.exec() == QtWidgets.QDialog.Accepted
            self._sizer = None
            if not accepted or not dialog.chosen:
                return False
            chosen = dialog.chosen
        if standard_parts.same(chosen, current) \
                and not standard_parts.outdated(
                    doc.component_path(occurrence), chosen):
            return False
        folder = self.library_folder() or os.path.dirname(
            doc.component_path(occurrence))
        try:
            path = standard_parts.write_part(chosen, folder)
        except Exception as exc:                        # noqa: BLE001
            QtWidgets.QMessageBox.warning(self.host, "Change Size",
                                          "It could not be made: %s" % exc)
            return False
        doc.push_undo()
        base = doc.base_dir
        occurrence.ref.path = (fileformat.relative_path(path, base) if base
                               else path)
        occurrence.ref.name = os.path.basename(path)
        self.rebuild()
        self.host.status_message.setStyleSheet("")
        self.host.status_message.setText(
            "%s is now %s." % (occurrence.label,
                               standard_parts.description(chosen)))
        return True

    def replace_component(self, occurrence_id: int) -> None:
        doc = self.document
        occurrence = doc.occurrence(occurrence_id) if doc else None
        if occurrence is None:
            return
        path, _ = QtWidgets.QFileDialog.getOpenFileName(
            self.host, "Replace Component",
            doc.base_dir or self.host.project_folder(),
            "Parts and assemblies (%s);;All files (*)" % fileformat.patterns(
                fileformat.PART, fileformat.ASSEMBLY))
        if not path:
            return
        self.replace_with(occurrence_id, path)

    def locate_component(self, occurrence_id: int) -> None:
        """Ask where a missing component's file is now."""
        doc = self.document
        occurrence = doc.occurrence(occurrence_id) if doc else None
        if occurrence is None:
            return
        name = occurrence.ref.name or os.path.basename(occurrence.ref.path)
        path, _ = QtWidgets.QFileDialog.getOpenFileName(
            self.host, "Find %s" % name,
            doc.base_dir or self.host.project_folder(),
            "%s;;Parts and assemblies (%s);;All files (*)" % (
                name, fileformat.patterns(fileformat.PART,
                                          fileformat.ASSEMBLY)))
        if path:
            self.relink(occurrence_id, path)

    def relink(self, occurrence_id: int, path: str) -> int:
        """A missing component's file is at ``path``: point it there, and
        every other missing one from the same old folder after it, which
        is what a moved folder or a drive mounted somewhere else needs
        (GitHub #36).  How many were found."""
        doc = self.document
        occurrence = doc.occurrence(occurrence_id) if doc else None
        if occurrence is None:
            return 0
        doc.push_undo()
        refs = [o.ref for o in doc.occurrences]
        mended = fileformat.relink(refs, doc.base_dir or "",
                                   occurrence.ref, os.path.abspath(path))
        doc.modified = True
        self.rebuild()
        still = sum(1 for o in doc.occurrences
                    if (o.error or "").startswith("file not found"))
        host = self.host
        host.status_message.setStyleSheet("")
        host.status_message.setText(
            "Found %d missing file%s%s. Save the assembly to keep it."
            % (mended, "" if mended == 1 else "s",
               ", %d still missing" % still if still else ""))
        return mended

    def replace_with(self, occurrence_id: int, path: str):
        """Another file in a component's place, its constraints kept where
        the new part has the same face, edge or port (asmtools)."""
        from ..core import asmtools

        doc = self.document
        occurrence = doc.occurrence(occurrence_id) if doc else None
        if occurrence is None:
            return None
        doc.push_undo()
        old = occurrence.label
        kept, lost = asmtools.replace_component(doc, occurrence_id, path)
        report = self.rebuild()
        self.host.status_message.setText(
            "Replaced %s with %s: %d constraint end%s kept%s."
            % (old, os.path.basename(path), kept, "" if kept == 1 else "s",
               ", %d to pick again" % lost if lost else ""))
        return report

    # -------------------------------------------------------- constraints

    def constrain(self, kind: str = MATE) -> None:
        doc = self.document
        if doc is None:
            return
        if len(doc.occurrences) < 2:
            QtWidgets.QMessageBox.information(
                self.host, "Constrain",
                "A constraint holds two components together. Place at least "
                "two first.")
            return
        self.take_over()
        doc.push_undo()
        from .place_ui import PlaceDialog
        self._open(PlaceDialog(self, kind=kind))

    def joint(self, kind: str = "") -> None:
        """Say how two components move against each other."""
        from .joint_ui import JointDialog
        doc = self.document
        if doc is None:
            return
        if len(doc.occurrences) < 2:
            QtWidgets.QMessageBox.information(
                self.host, "Joint",
                "A joint is between two components. Place at least two "
                "first.")
            return
        self.take_over()
        doc.push_undo()
        self._open(JointDialog(self, kind=kind or constraints3d.HINGE))

    def assemble(self) -> None:
        """Inventor's Assemble: pick a face on the part to move, then where
        it goes; the constraint is worked out and placed, and the next
        pair can be picked straight away."""
        doc = self.document
        if doc is None:
            return
        if len(doc.occurrences) < 2:
            QtWidgets.QMessageBox.information(
                self.host, "Assemble",
                "Assemble puts one component against another. Place at "
                "least two first.")
            return
        self.take_over()
        doc.push_undo()
        from .place_ui import PlaceDialog
        self._open(PlaceDialog(self, assemble=True))

    def edit_constraint(self, constraint_id: int) -> None:
        doc = self.document
        constraint = doc.constraint(constraint_id) if doc else None
        if constraint is None:
            return
        self.close_dialogs()
        doc.push_undo()
        if constraint.kind in constraints3d.JOINTS and not constraint.style:
            from .joint_ui import JointDialog
            self._open(JointDialog(self, constraint))
            return
        from .place_ui import PlaceDialog
        self._open(PlaceDialog(self, constraint=constraint))

    def _edit_weld(self, oid: int) -> None:
        from . import weld_ui
        weld_ui.edit_size(self.host, oid)

    def delete_constraint(self, constraint_id: int) -> None:
        self.delete_items([], [constraint_id])

    def delete_items(self, occurrence_ids, constraint_ids) -> None:
        """Delete components and relationships together, as one undo step.

        Whatever is selected goes, not the first of it: several
        relationships picked in the tree and Delete pressed is a request
        to remove all of them.
        """
        doc = self.document
        if doc is None:
            return
        constraints = [doc.constraint(cid) for cid in constraint_ids]
        constraints = [c for c in constraints if c is not None]
        occurrence_ids = [oid for oid in occurrence_ids
                          if doc.occurrence(oid) is not None]
        if not constraints:
            if occurrence_ids:
                self.delete_occurrences(occurrence_ids)
            return
        if occurrence_ids:
            # one step for both: the components' own report covers them,
            # and the relationships go first so it does not count them twice
            doc.push_undo()
            for constraint in constraints:
                doc.remove_constraint(constraint.id)
            self.delete_occurrences(occurrence_ids, undo=False)
            return
        doc.push_undo()
        for constraint in constraints:
            doc.remove_constraint(constraint.id)
        self.resolve()
        self.host.status_message.setStyleSheet("")
        if len(constraints) == 1:
            self.host.status_message.setText(
                "Deleted %s." % constraints[0].name)
        else:
            self.host.status_message.setText(
                "Deleted %d relationships.  Ctrl+Z puts them back."
                % len(constraints))

    def toggle_constraint_suppress(self, constraint_id: int) -> None:
        doc = self.document
        constraint = doc.constraint(constraint_id) if doc else None
        if constraint is None:
            return
        doc.push_undo()
        constraint.suppressed = not constraint.suppressed
        self.rebuild()

    # -------------------------------------------------------- occurrences

    def delete_occurrence(self, occurrence_id: int) -> None:
        """Delete one component, and say what went with it.

        No confirmation.  Deleting a component is a small, obvious, undoable
        act, and a dialog in front of every one of them costs more than the
        mistake it prevents.  What it took with it is reported afterwards
        instead, which is the part worth knowing.
        """
        self.delete_occurrences([occurrence_id])

    def delete_occurrences(self, occurrence_ids, undo: bool = True) -> None:
        doc = self.document
        if doc is None:
            return
        wanted = [oid for oid in occurrence_ids
                  if doc.occurrence(oid) is not None]
        if not wanted:
            return

        labels = [doc.occurrence(oid).label for oid in wanted]
        lost = []
        for oid in wanted:
            for constraint in doc.constraints_on(oid):
                if constraint.name not in lost:
                    lost.append(constraint.name)

        if undo:
            doc.push_undo()
        for oid in wanted:
            doc.remove_occurrence(oid)
        self.rebuild()

        told = "Deleted %s." % (labels[0] if len(labels) == 1
                                else "%d components" % len(labels))
        if lost:
            told += "  %d relationship(s) went with %s: %s" % (
                len(lost), "it" if len(labels) == 1 else "them",
                ", ".join(lost))
        told += "  Ctrl+Z puts it back." if len(labels) == 1 \
            else "  Ctrl+Z puts them back."
        self.host.status_message.setStyleSheet("")
        self.host.status_message.setText(told)

    def rename_occurrence(self, occurrence_id: int, name: str) -> None:
        doc = self.document
        occurrence = doc.occurrence(occurrence_id) if doc else None
        if occurrence is None:
            return
        doc.push_undo()
        occurrence.name = name
        doc.modified = True
        self.browser.refresh()
        self.host.update_title()

    def toggle_ground(self, occurrence_id: int) -> None:
        doc = self.document
        occurrence = doc.occurrence(occurrence_id) if doc else None
        if occurrence is None:
            return
        doc.push_undo()
        occurrence.grounded = not occurrence.grounded
        report = self.resolve()
        self.host.status_message.setStyleSheet("")
        self.host.status_message.setText(
            "%s is %s.  %s" % (occurrence.label,
                               "grounded" if occurrence.grounded
                               else "free to move",
                               report.solver))

    def toggle_adaptive(self, occurrence_id: int) -> None:
        """Inventor's Adaptive: a component's sketches follow what they
        were projected from, or, turned off, stay where they are."""
        from ..core.adaptive import links_for

        doc = self.document
        occurrence = doc.occurrence(occurrence_id) if doc else None
        if occurrence is None:
            return
        links = [link for link in links_for(doc, occurrence_id)
                 if link.target == occurrence_id]
        if not links:
            return
        doc.push_undo()
        on = not any(link.adaptive for link in links)
        for link in links:
            link.adaptive = on
        doc.modified = True
        self.rebuild(keep_camera=True)
        self.host.status_message.setStyleSheet("")
        self.host.status_message.setText(
            "%s is %s." % (occurrence.label,
                           "adaptive again: its sketches follow" if on
                           else "no longer adaptive: its sketches stay put"))

    def toggle_visibility(self, occurrence_id: int) -> None:
        """Show or hide a component: a redraw, not a solve."""
        doc = self.document
        occurrence = doc.occurrence(occurrence_id) if doc else None
        if occurrence is None:
            return
        self.set_visibility([occurrence_id], not occurrence.visible)

    def set_visibility(self, occurrence_ids, on: bool) -> None:
        """Show or hide components, all of them in one redraw."""
        doc = self.document
        for occurrence_id in occurrence_ids:
            occurrence = doc.occurrence(occurrence_id) if doc else None
            if occurrence is not None:
                occurrence.visible = bool(on)
        if doc is None:
            return
        doc.modified = True
        self._isolated = None
        self.show_components()
        self.browser.refresh()
        self.host.update_title()

    def _show_decals(self, items, before) -> None:
        """The parts' decals, on the parts where they are drawn: moved
        with them when the assembly is exploded, gone with them when they
        are hidden."""
        doc = self.document
        out = []
        for item in items:
            occurrence = doc.occurrence(item["id"])
            if occurrence is None:
                continue
            path = None if occurrence.weld \
                else doc.component_path(occurrence)
            if not path or not os.path.exists(path):
                continue
            stickers = doc.library.decals(path)
            if not stickers:
                continue
            where = occurrence.placement.location()
            drawn = item["shape"].Location()
            placed = before.get(item["id"])
            if placed is not None and not drawn.IsEqual(placed.Location()):
                # exploded: the same move the part made
                where = drawn.Multiplied(placed.Location().Inverted())                     .Multiplied(where)
            out.extend((face.Moved(where), image, item["id"])
                       for face, image in stickers)
        self.viewport.set_decals(out)

    def toggle_transparency(self, occurrence_id: int) -> None:
        """Draw a component see-through, or solid again: the ones selected
        when there are several, else the one asked for.  A redraw, saved
        with the assembly."""
        doc = self.document
        occurrence = doc.occurrence(occurrence_id) if doc else None
        if occurrence is None:
            return
        chosen = [doc.occurrence(i) for i in self.selected_occurrences()]
        chosen = [o for o in chosen if o is not None]
        if occurrence not in chosen:
            chosen = [occurrence]
        on = not occurrence.transparent
        for each in chosen:
            each.transparent = on
        doc.modified = True
        self.show_components()
        self.browser.refresh()
        self.host.update_title()

    def toggle_reference(self, occurrence_id: int) -> None:
        """Count a component as a part of the thing, or only as something
        it was laid out by."""
        doc = self.document
        occurrence = doc.occurrence(occurrence_id) if doc else None
        if occurrence is None:
            return
        ids = set(self.selected_occurrences())
        chosen = [doc.occurrence(i) for i in
                  (ids if occurrence_id in ids else {occurrence_id})]
        doc.push_undo()
        on = not occurrence.reference
        for each in chosen:
            if each is not None:
                each.reference = on
        doc.modified = True
        self.browser.refresh()
        self.host.update_title()

    def fix_together(self, occurrence_id: int = 0) -> None:
        """The selected components fixed to each other, or the group one
        is in let go."""
        from ..core import rigid
        doc = self.document
        if doc is None:
            return
        held = rigid.group_of(doc, occurrence_id)
        ids = list(self.selected_occurrences())
        if occurrence_id and occurrence_id not in ids:
            ids.append(occurrence_id)
        before = doc.snapshot()
        try:
            doc.push_undo()
            if held is not None:
                rigid.release(doc, held)
            else:
                rigid.fix_together(doc, ids)
        except ValueError as exc:
            self.restore(before)
            QtWidgets.QMessageBox.information(self.host, "Fix Together",
                                              str(exc))
            return
        self.resolve()
        self.browser.refresh()
        self.host.update_title()

    def isolate(self, occurrence_id: int = 0, ids=None) -> None:
        """Show the picked components alone, or everything again: for a
        look only, so it is instant and nothing is saved by it.  The
        picked components are the ones selected when there are several,
        else the one asked for."""
        doc = self.document
        if doc is None:
            return
        if ids is None:
            chosen = set(self.selected_occurrences())
            if occurrence_id and occurrence_id not in chosen:
                chosen = {occurrence_id}
        else:
            chosen = set(ids)
        restore = not chosen or self._isolated == chosen
        self._isolated = None if restore else chosen
        self.show_components()
        self.host.status_message.setStyleSheet("")
        self.host.status_message.setText(
            "Showing everything." if restore
            else "Isolated %d - Isolate again, or Esc, to show everything."
            % len(chosen))

    def end_isolate(self) -> bool:
        if not self._isolated:
            return False
        self.isolate(ids=())
        return True

    def toggle_suppress(self, occurrence_id: int) -> None:
        doc = self.document
        occurrence = doc.occurrence(occurrence_id) if doc else None
        if occurrence is None:
            return
        doc.push_undo()
        occurrence.suppressed = not occurrence.suppressed
        self.rebuild()

    def _component_file(self, occurrence_id: int) -> str:
        doc = self.document
        occurrence = doc.occurrence(occurrence_id) if doc else None
        if occurrence is None:
            return ""
        return doc.component_path(occurrence) or ""

    def component_properties(self, occurrence_id: int) -> None:
        """icProperties of the assembly (0), or of the file a component places.

        A component's properties belong to its own file, so that file is
        opened in its tab, where they can be edited and saved, with the
        properties window up.
        """
        if not occurrence_id:
            self.host.show_properties()
            return
        path = self._component_file(occurrence_id)
        if path and self.host.open_path(path):
            self.host.show_properties()

    def component_location(self, occurrence_id: int) -> None:
        doc = self.document
        path = (getattr(doc, "path", "") if not occurrence_id
                else self._component_file(occurrence_id))
        self.host.open_file_location(path)

    def move_component_file(self, occurrence_id: int) -> None:
        """Another name or folder for the assembly's own file (0) or a
        component's, everything that uses it following."""
        from . import filemove_ui
        filemove_ui.ask(self.host, self._component_file(occurrence_id)
                        if occurrence_id
                        else getattr(self.document, "path", ""))

    def open_component(self, occurrence_id: int) -> None:
        """Edit the file a component places.

        If it is already open in a tab this goes to that tab rather than
        loading a second copy - which is the whole point of keeping every
        document in one window.  If it is not open, it opens in a new tab.
        """
        doc = self.document
        occurrence = doc.occurrence(occurrence_id) if doc else None
        if occurrence is None:
            return
        path = doc.component_path(occurrence)
        if path is None:
            QtWidgets.QMessageBox.warning(
                self.host, "Open Part",
                "%s cannot be found at %s."
                % (occurrence.label, occurrence.ref.path or "(no path)"))
            return
        already = self.host.session.by_path(path)
        seen = self.host.viewport.camera_state()
        self.host.open_path(path)
        if already is None and seen is not None:
            # a part opened fresh from here is seen from where it was seen
            # in the assembly, carried into its own frame, not from a fit
            # somewhere else; one already open keeps the view it had
            self.host.viewport.restore_camera(self.host.viewport.carried(
                seen, occurrence.placement.location().Inverted()
                .Transformation()))
        if already is None:
            self.host.status_message.setStyleSheet("")
            self.host.status_message.setText(
                "Editing %s. Your changes show in the assembly when you "
                "go back to it." % os.path.basename(path))

    def _occurrence_selected(self, occurrence_id: int) -> None:
        doc = self.document
        occurrence = doc.occurrence(occurrence_id) if doc else None
        if occurrence is None:
            return
        # a component clicked in the tree, for a window that wants some
        take = getattr(getattr(self.host, "_active_dialog", None),
                       "take_component", None)
        if take is not None and take(occurrence_id):
            return
        self.host.status_message.setStyleSheet(
            "color: %s;" % C.error if occurrence.error else "")
        self.host.status_message.setText(occurrence.summary())
        if not self.viewport.mark_components(
                self.browser.selected_occurrence_ids()):
            self.show_components(keep_camera=True)
        # the material pickers aim at whatever component is selected, so
        # they have to be told when that changes
        self._sync_material_bar()

    def _sync_material_bar(self) -> None:
        bar = getattr(self.host, "material_bar", None)
        if bar is not None:
            bar.set_document(self.host._material_target())

    def _constraint_selected(self, constraint_id: int) -> None:
        doc = self.document
        constraint = doc.constraint(constraint_id) if doc else None
        if constraint is None:
            return
        self.host.status_message.setStyleSheet(
            "color: %s;" % C.error if constraint.error else "")
        self.host.status_message.setText("%s  -  %s" % (constraint.name,
                                                        constraint.summary()))

    # -------------------------------------------------- free move / rotate

    def delete_selected(self) -> bool:
        """The Delete key, in the view or in the tree.  True if it did."""
        picked = self.selected_occurrences()
        constraints = self.browser.selected_constraint_ids()
        if not picked and not constraints:
            return False
        self.delete_items(picked, constraints)
        return True

    def begin_tool(self, mode: Optional[str]) -> None:
        """Arm dragging components around by hand."""
        self.close_dialogs()
        self.tool = mode
        self.viewport.begin_component_tool(mode)
        self.viewport.set_selection_mode(
            "solid" if mode and mode != "explode" else "assembly")
        self.host.sync_assembly_tools()
        if mode == "explode":
            return
        if mode is None:
            self.host.status_message.setText("")
            return
        self.host.status_message.setStyleSheet("")
        self.host.status_message.setText(
            "Free %s: drag a component in the view. Grounded components and "
            "constrained ones snap back when the solver runs. Esc to stop."
            % ("rotate" if mode == "rotate" else "move"))

    def _drag_started(self, occurrence_id: int) -> None:
        doc = self.document
        if doc is None:
            return
        self._drag_snapshot = doc.snapshot()
        self._dragging = occurrence_id
        # they come back where the parts have gone, once let go
        self.relations.take_down()
        occurrence = doc.occurrence(occurrence_id)
        # where it was when the drag began, which is where its picture was
        # drawn, and the middle it turns about, worked out once rather than
        # on every move of the mouse
        self._drag_from = (occurrence.placement.copy()
                           if occurrence is not None else None)
        placed = occurrence.placed() if occurrence is not None else None
        self._drag_centre = (kernel.shape_centre(placed)
                             if placed is not None else None)
        self._drag_track = None
        self._drag_pointer_at = None
        if self.tool != "explode":
            # it goes where its constraints let it while it is dragged
            doc.begin_drag(occurrence_id)
            if self.tool != "rotate":
                self._drag_track = self._track_for(occurrence_id)

    def _track_for(self, occurrence_id: int):
        """What a constrained part may move along: ("plane", normal) when
        it slides over a face, ("axis", direction) along an axis, or None
        when it is free or held.  Found by asking its constraints where it
        goes when pushed along each axis, the way it will be dragged."""
        import numpy as np
        doc = self.document
        occurrence = doc.occurrence(occurrence_id)
        if occurrence is None or not getattr(doc, "_drag_held", None):
            return None
        start = occurrence.placement.copy()
        about = self._turn_track(occurrence_id, start)
        if about is not None:
            return about
        moves = []
        for axis in np.eye(3):
            doc.drag_to(occurrence_id, start.translated(tuple(axis * 10.0)),
                        carry=False)
            moves.append(np.array(occurrence.placement.position)
                         - np.array(start.position))
            occurrence.placement = start.copy()
        u, sv, vt = np.linalg.svd(np.array(moves))
        rank = int(sum(sv > 0.5))
        centre = np.array(self._drag_centre if self._drag_centre is not None
                          else start.position, float)
        press = getattr(self.viewport, "_component_press", None)
        if press is None:
            return None
        if rank == 2:
            normal = vt[2]
            hit = self._ray_hit(press, "plane", normal, centre)
            return ("plane", normal, centre, hit, start) if hit is not None \
                else None
        if rank == 1:
            direction = vt[0]
            hit = self._ray_hit(press, "axis", direction, centre)
            return ("axis", direction, centre, hit, start) if hit is not None \
                else None
        return None

    def _turn_track(self, occurrence_id: int, start):
        """("turn", ...) for a part that can only turn: it follows the
        cursor round its axis, wherever it was taken hold of."""
        import numpy as np
        from ..core.linked import struck, turns_about
        doc = self.document
        found = turns_about(doc, occurrence_id, doc._drag_held)
        press = getattr(self.viewport, "_component_press", None)
        if found is None or press is None:
            return None
        point, axis = found
        centre = np.array(self._drag_centre if self._drag_centre is not None
                          else start.position, float)
        ray = self.viewport.ray_at(press.x(), press.y())
        if ray is None:
            return None
        grabbed = struck(doc, occurrence_id, ray)
        if grabbed is not None:
            centre = grabbed
        point = point + axis * float((centre - point) @ axis)
        look = np.array(ray[1], float)
        look = look / max(np.linalg.norm(look), 1e-12)
        self._turned = 0.0
        if abs(float(look @ axis)) > 0.25:
            hit = self._ray_hit(press, "plane", axis, point)
            return ("turn", axis, point, hit, start)
        # looked at from the side: across the view is round the axis, the
        # near side going with the cursor
        across = np.cross(axis, look)
        across = across / np.linalg.norm(across)
        size = kernel.bounding_box(doc.occurrence(occurrence_id).placed())
        reach = max(size[i + 3] - size[i] for i in range(3)) / 2.0
        hit = self._ray_hit(press, "axis", across, point)
        return ("roll", (axis, across, max(reach, 1e-3)), point, hit, start) \
            if hit is not None else None

    def _turned_to(self, pointer):
        """Where the cursor has turned the part to."""
        import numpy as np
        kind, how, point, last, start = self._drag_track
        if kind == "roll":
            axis, across, reach = how
            hit = self._ray_hit(pointer, "axis", across, point)
            if hit is None:
                return None
            by = -float((hit - last) @ across) / reach
        else:
            axis = how
            hit = self._ray_hit(pointer, "plane", axis, point)
            if hit is None or last is None:
                return None
            a, b = last - point, hit - point
            by = float(np.arctan2(np.cross(a, b) @ axis, a @ b))
        self._turned += by
        self._drag_track = (kind, how, point, hit, start)
        return start.rotated(tuple(axis * self._turned), point)

    def _ray_hit(self, pos, kind, vector, centre):
        """Where the cursor's ray meets the plane through ``centre`` square
        to ``vector``, or comes nearest the axis through it along it."""
        import numpy as np
        ray = self.viewport.ray_at(pos.x(), pos.y())
        if ray is None:
            return None
        o = np.array(ray[0], float)
        d = np.array(ray[1], float)
        d = d / max(np.linalg.norm(d), 1e-12)
        n = np.array(vector, float)
        n = n / max(np.linalg.norm(n), 1e-12)
        if kind == "plane":
            along = float(np.dot(d, n))
            if abs(along) < 1e-3:
                return None             # looking edge on at the plane
            s = float(np.dot(centre - o, n)) / along
            return o + d * s
        # nearest point of the axis to the ray
        w = o - centre
        b = float(np.dot(n, d))
        denom = 1.0 - b * b
        if denom < 1e-6:
            return None                 # looking straight down the axis
        s = (float(np.dot(n, w)) - b * float(np.dot(d, w))) / denom
        return centre + n * s

    def _empty_clicked(self) -> None:
        """A click beside everything lets go of what was selected, in the
        tree and in the view; a window open keeps what it has."""
        if self.document is None or not self.host.in_assembly \
                or self.dialog is not None \
                or getattr(self.host, "_active_dialog", None) is not None:
            return
        self.browser.clearSelection()
        self.viewport.mark_components([])
        self.host.status_message.setText("")
        self._sync_material_bar()

    def _drag_begun(self, occurrence_id: int) -> None:
        """What is dragged is what is selected, from the first move on, in
        the view and the tree.  One of several selected leaves them so, and
        a window open keeps what was picked for it."""
        if self.dialog is not None or self.tool == "explode" \
                or getattr(self.host, "_active_dialog", None) is not None \
                or occurrence_id in self.viewport.selected_components():
            return
        self.viewport.select_pressed()
        self.browser.select_occurrences([occurrence_id])
        self._occurrence_selected(occurrence_id)

    def _drag_pointer(self, x: int, y: int) -> None:
        self._drag_pointer_at = QtCore.QPoint(x, y)

    def _free_drag_allowed(self, occurrence_id: int) -> bool:
        """What the viewport asks before dragging with no tool armed.

        Never while Section View is being placed: a press there picks the
        face to cut at, or moves the cut, and must not carry off a part.
        """
        if getattr(self.host, "section_busy", lambda: False)():
            return False
        return self.tool is None and self.freely_movable(occurrence_id)

    def _drag_moved(self, delta) -> None:
        if self.tool == "explode":
            from . import explode_ui
            explode_ui.tweak_moved(self, delta)
            return
        doc = self.document
        occurrence = doc.occurrence(self._dragging) if doc else None
        if occurrence is None:
            return
        if self.tool == "rotate":
            centre = getattr(self, "_drag_centre", None)
            if centre is None:
                placed = occurrence.placed()
                centre = (kernel.shape_centre(placed)
                          if placed is not None else None)
            wanted = occurrence.placement.rotated(delta, centre)
        else:
            wanted = occurrence.placement.translated(delta)
            track = getattr(self, "_drag_track", None)
            pointer = getattr(self, "_drag_pointer_at", None)
            if track is not None and track[0] in ("turn", "roll"):
                wanted = self._turned_to(pointer) \
                    if pointer is not None else None
                if wanted is None:
                    return
            elif track is not None and pointer is not None:
                # under the cursor exactly, on the plane or axis it may
                # move along, whatever angle it is looked at from
                kind, vector, centre, hit0, start = track
                hit = self._ray_hit(pointer, kind, vector, centre)
                if hit is not None:
                    wanted = start.translated(tuple(float(c) for c in
                                                    hit - hit0))
        # as near the cursor as its constraints allow: along the face it is
        # mated to, round the axis it is inserted on (#29)
        before = {o.id: o.placement.copy() for o in doc.occurrences}
        if not doc.drag_to(occurrence.id, wanted):
            return
        doc.modified = True
        if getattr(doc, "_drag_link", None) is not None:
            self._show_linked(before)
            return
        # Move the body only; a full solve on every mouse move would fight
        # the drag, and the constraints are re-solved on release.  Only its
        # picture moves, too: rebuilding every component's on each mouse
        # move is what left a part crawling along behind the cursor in a
        # decent size assembly.
        # from where its picture was drawn, which after a solve has
        # shifted it is no longer where the drag began
        start = (getattr(self, "_drawn", None) or {}).get(occurrence.id) \
            or getattr(self, "_drag_from", None)
        if start is None or not self.viewport.move_component(
                occurrence.id,
                occurrence.placement.trsf().Multiplied(
                    start.trsf().Inverted())):
            self.show_components(keep_camera=True)
        elif getattr(self, "_applied", None) is not None:
            self._applied.pop(occurrence.id, None)

    def _show_linked(self, before) -> None:
        """The pictures of everything a linked drag moved, moved too."""
        drawn = getattr(self, "_drawn", None) or {}
        for o in self.document.active():
            was = before.get(o.id)
            if was is not None and was.to_dict() == o.placement.to_dict():
                continue
            start = drawn.get(o.id)
            if start is None or not self.viewport.move_component(
                    o.id, o.placement.trsf().Multiplied(
                        start.trsf().Inverted())):
                self.show_components(keep_camera=True)
                return
            if getattr(self, "_applied", None) is not None:
                self._applied.pop(o.id, None)

    def _drag_finished(self) -> None:
        if self.tool == "explode":
            from . import explode_ui
            explode_ui.tweak_finished(self)
            return
        doc = self.document
        if doc is None or self._drag_snapshot is None:
            return
        doc.end_drag()
        doc._undo.append(self._drag_snapshot)
        del doc._undo[:-60]
        doc._redo.clear()
        self._drag_snapshot = None
        self._drag_from = None
        self._drag_centre = None
        report = self.resolve()
        self.host.status_message.setText(report.solver or report.message)

    # --------------------------------------------------------- plumbing

    def freely_movable(self, occurrence_id: int) -> bool:
        """Whether this component can be dragged with no tool armed.

        Anything not grounded can: a constrained one goes only where its
        constraints let it, sliding over the face it is mated to or along
        the axis it is on, the way Inventor drags (#29).  One with no
        freedom left does not move at all, so it is not picked up.
        """
        doc = self.document
        occurrence = doc.occurrence(occurrence_id) if doc else None
        if occurrence is None or occurrence.grounded or occurrence.suppressed:
            return False
        held = any(not getattr(c, "suppressed", False)
                   and occurrence_id in (c.a.occurrence, c.b.occurrence)
                   for c in doc.constraints)
        if not held:
            return True
        try:
            if doc.freedom().dof.get(occurrence_id, 6) > 0:
                return True
            from ..core.linked import drag_of
            return drag_of(doc, occurrence_id) is not None
        except Exception:
            return True

    # ------------------------------------------------- copy, paste, replace

    def selected_occurrences(self) -> List[int]:
        """What is picked, from the tree or from the view, either will do."""
        return list(self.browser.selected_occurrence_ids()
                    or self.viewport.selected_components())

    def update_mass(self):
        """Weigh every part in the assembly, each in its own material.

        Parts open in a tab are weighed as they are there, saved or not;
        the rest from their files.  The answer is kept on the assembly
        until its shape changes, and icProperties shows it.
        """
        from ..core import bom
        from ..core.document import measure_everywhere

        doc = self.document
        if doc is None or doc.shape is None:
            return None
        library = getattr(doc, "library", None)
        total, parts, missing = 0.0, 0, 0
        for row in bom.rows_for(doc, doc.base_dir or "", library,
                                recurse=True):
            live = self.host._live_document(row.path) if row.path else None
            each = None
            if live is not None and hasattr(live, "known_volume"):
                each = (live.mass_properties() or {}).get("mass_g")
            elif row.path:
                each = bom.mass_grams(row.path, library)
            parts += row.quantity
            if each is None:
                missing += row.quantity
                continue
            total += each * row.quantity
        measure_everywhere(doc.shape)
        props = kernel.geometry_properties(doc.shape)
        props["mass_g"] = total
        doc._mass_update = (doc.shape, props, parts, missing)
        return props

    def copy_selected(self) -> None:
        """Put what is selected on the clipboard, for pasting here or in
        another assembly."""
        picked = self.selected_occurrences()
        doc = self.document
        if doc is None or not picked:
            return
        entries = []
        for oid in picked:
            occurrence = doc.occurrence(oid)
            path = doc.component_path(occurrence) if occurrence else None
            if not path:
                continue
            entries.append({
                "path": os.path.abspath(path),
                "label": occurrence.ref.label or "",
                "name": occurrence.name,
                "id": oid,
                "position": list(occurrence.placement.position),
                "rotation": list(occurrence.placement.rotation),
            })
        if not entries:
            return
        from ..core import asmcopy
        # what holds them to one another goes with the first
        entries[0]["ties"] = asmcopy.ties(doc, [e["id"] for e in entries])
        put_on_clipboard(entries)
        self._clipboard = entries
        self.host.status_message.setStyleSheet("")
        self.host.status_message.setText(
            "Copied %d component(s)." % len(entries))

    def paste(self) -> None:
        """Place whatever was copied: components from this assembly or
        another, a part copied from its own tab, or files copied in
        Explorer.

        Copied components keep where they were to one another.  The group
        is moved along as one only when it would land inside something
        already here, which is always so when pasting into the assembly
        it came from: two bodies in the same place look like one body.
        """
        doc = self.document
        entries = read_clipboard()
        if doc is None or not entries:
            return
        own = os.path.normcase(os.path.abspath(doc.path)) if doc.path else ""
        entries = [e for e in entries
                   if os.path.normcase(e["path"]) != own
                   and os.path.exists(e["path"])]
        if not entries:
            return
        from ..core import standard_parts
        foreign = [e for e in entries if os.path.splitext(e["path"])[1]
                   .lower() in standard_parts.FOREIGN]
        if foreign:
            # a STEP file becomes a part of its own first, as Place does
            for entry in foreign:
                self.place_library_file(entry["path"])
            entries = [e for e in entries if e not in foreign]
            if not entries:
                return
        self.take_over()
        doc.push_undo()
        was_empty = not doc.occurrences
        arrivals, placed = [], []
        new: Dict[int, int] = {}
        ties = next((e["ties"] for e in entries if e.get("ties")), None)
        for entry in entries:
            occurrence = doc.place(entry["path"], entry.get("label", ""))
            occurrence.grounded = was_empty and not arrivals
            if entry.get("position") is not None:
                occurrence.placement.position = list(entry["position"])
                occurrence.placement.rotation = list(
                    entry.get("rotation") or [0.0, 0.0, 0.0])
                placed.append(occurrence)
                if entry.get("id"):
                    new[int(entry["id"])] = occurrence.id
            arrivals.append(occurrence)
        # the bodies have to be loaded before anything can be set down
        # beside anything else, so this first rebuild is what measures them
        doc.rebuild()
        if placed:
            self._clear_group(placed)
        loose = [o for o in arrivals if o not in placed]
        if loose:
            self._spread(loose)
        if ties and new:
            from ..core import asmcopy
            asmcopy.tie(doc, ties, new)
        doc.modified = True
        self.rebuild()
        self.browser.select_occurrences([o.id for o in arrivals])
        self.host.status_message.setStyleSheet("")
        self.host.status_message.setText(
            "Pasted %d component(s)." % len(arrivals))

    def copy_onto(self, occurrence_ids, at) -> None:
        """More of these components, dragged out of the tree with Ctrl:
        turned as they are, the first with its middle under ``at``, a pixel
        of the view, the others lying to it as they do."""
        doc = self.document
        sources = [doc.occurrence(int(i)) for i in occurrence_ids] \
            if doc else []
        sources = [o for o in sources if o is not None
                   and doc.component_path(o)]
        if not sources:
            return
        self.take_over()
        doc.push_undo()
        arrivals = []
        for source in sources:
            copy = doc.place(os.path.abspath(doc.component_path(source)),
                             source.ref.label or "")
            copy.grounded = False
            copy.placement = source.placement.copy()
            copy.model_state = source.model_state
            copy.flexible, copy.flex = source.flexible, dict(source.flex)
            copy.reference = source.reference
            copy.transparent = source.transparent
            arrivals.append(copy)
        # the bodies have to be loaded to know where their middle is
        doc.rebuild()
        self._bring_under(arrivals, at)
        doc.modified = True
        self.rebuild(keep_camera=True)
        self.browser.select_occurrences([o.id for o in arrivals])
        self._occurrence_selected(arrivals[0].id)
        self.host.status_message.setStyleSheet("")
        self._placed_said = "Placed %d component(s). %s" % (
            len(arrivals), "Use Constrain to tie them together.")
        self.host.status_message.setText(self._placed_said)

    def save_and_replace(self, occurrence_id: Optional[int] = None) -> None:
        """Save a component's file under a new name and point it at that.

        Inventor's own command, and the reason it exists: you paste a
        second copy of a part, then want that copy to become its own part
        rather than another instance of the first.  Editing it otherwise
        changes both.

        Works in either order, like the constraint buttons: with something
        selected it acts on it, and with nothing selected it waits for the
        next pick.
        """
        doc = self.document
        if doc is None:
            return
        if occurrence_id is None:
            picked = self.selected_occurrences()
            if not picked:
                self.take_over()
                self._pending_replace = True
                self.viewport.set_selection_mode("assembly")
                self.host.status_message.setStyleSheet("")
                self.host.status_message.setText(
                    "Save and Replace: click the component to save under a "
                    "new name. Esc to cancel.")
                return
            occurrence_id = picked[0]

        self._pending_replace = False
        occurrence = doc.occurrence(occurrence_id)
        if occurrence is None:
            return
        source = None if occurrence.weld \
                else doc.component_path(occurrence)
        if source is None or not os.path.exists(source):
            self.host.status_message.setStyleSheet("color: %s;" % C.error)
            self.host.status_message.setText(
                "Cannot find %s to copy." % (occurrence.ref.name
                                             or occurrence.ref.path))
            return

        stem, extension = os.path.splitext(os.path.basename(source))
        suggested = os.path.join(os.path.dirname(source),
                                 "%s Copy%s" % (stem, extension))
        target, _ = QtWidgets.QFileDialog.getSaveFileName(
            self.host, "Save and Replace", suggested,
            "Parts and assemblies (%s);;All files (*)" % fileformat.patterns(
                fileformat.PART, fileformat.ASSEMBLY))
        if not target:
            return
        if os.path.normcase(os.path.abspath(target)) == \
                os.path.normcase(os.path.abspath(source)):
            QtWidgets.QMessageBox.information(
                self.host, "Save and Replace",
                "That is the file it already uses. Pick a different name.")
            return

        try:
            shutil.copy2(source, target)
        except OSError as exc:
            QtWidgets.QMessageBox.warning(self.host, "Save and Replace",
                                          str(exc))
            return

        doc.push_undo()
        base = doc.base_dir
        occurrence.ref.path = (fileformat.relative_path(target, base)
                               if base else target)
        occurrence.ref.name = os.path.basename(target)
        occurrence.ref.label = os.path.splitext(os.path.basename(target))[0]
        occurrence.name = doc.unique_name(occurrence.ref.label)
        doc.modified = True
        doc.library.forget(source)
        self.rebuild()
        self.host.status_message.setStyleSheet("")
        self.host.status_message.setText(
            "%s now uses %s." % (occurrence.name, os.path.basename(target)))

    def take_over(self) -> None:
        """Start something new, and stop whatever was already running.

        Free Move and the constraint dialog both want the viewport's
        picking, and each command only ever cancelled the other half.
        Opening Constrain with Free Move still armed left the dialog unable
        to select anything, which reads as the constraint being broken
        rather than as two tools fighting.
        """
        self.close_dialogs()
        if self.tool is not None:
            self.begin_tool(None)

    def set_picking(self, on: bool) -> None:
        # "assembly" is the resting mode with an assembly open, not a mode
        # that only some commands turn on.  Dropping to "solid" made
        # components unpickable, so a right-click could not tell which one
        # it was over and the menu fell back to its generic entries with no
        # Open Part, Suppress or Delete on it.
        self.viewport.set_selection_mode("assembly")
        if not on:
            self.viewport.clear_selection()

    def _open(self, dialog: QtWidgets.QDialog) -> None:
        self.dialog = dialog
        self.host.position_dialog(dialog)
        dialog.show()
        dialog.raise_()

    def dialog_finished(self, dialog: QtWidgets.QDialog) -> None:
        if self.dialog is dialog:
            self.dialog = None
        self.host.update_title()        # what its OK changed is there to save
        # back to picking whole components, which is what an assembly is
        # for, rather than leaving it on faces because a dialog wanted them
        self.viewport.set_selection_mode("assembly")
        self.viewport.clear_selection()

    def close_dialogs(self) -> None:
        self._drop_carried()
        if self.dialog is not None:
            dialog = self.dialog
            self.dialog = None
            dialog.close()

    def on_selection(self) -> bool:
        if self._pending_create and self._create_picked():
            return True
        if self._pending_replace:
            picked = self.viewport.selected_components()
            if picked:
                self._pending_replace = False
                self.save_and_replace(picked[0])
                return True
        if isinstance(self.dialog, ConstraintDialog):
            if self.dialog.on_selection():
                return True
        picked = self.viewport.selected_components()
        if picked:
            self.relations.picked(picked)
            self.browser.select_occurrences(picked[:1])
            self._occurrence_selected(picked[0])
        else:
            self._sync_material_bar()
        return False

    def cancel_pending(self) -> bool:
        """Drop a command that was waiting for a pick.  True if there was one."""
        if self._pending_replace:
            self._pending_replace = False
            self.host.status_message.setText("")
            return True
        if self._pending_create:
            self._pending_create = None
            self.viewport.hide_plane_picker()
            self.host.status_message.setText("Create Component cancelled.")
            return True
        return False

    def on_escape(self) -> bool:
        if self._pending_create:
            return self.cancel_pending()
        if self._drop_carried():
            self.host.status_message.setText("")
            return True
        if self.dialog is not None:
            getattr(self.dialog, "cancel", self.dialog.close)()
            return True
        if self.relations.asking:
            self.relations.stop_asking()
            return True
        if self.tool is not None:
            self.begin_tool(None)
            self.host.status_message.setText("Cancelled.")
            return True
        return self.end_isolate()

    def frame_members_at_menu(self, picked: Sequence[int]):
        """(frame, members) a right click in the view is about: the parts
        picked in a frame open itself, or in an assembly the member of a
        frame under the pointer, with any picked beside it in the tree."""
        from . import frames_ui
        doc = self.document
        if doc is None:
            return 0, []
        if getattr(doc, "frame", None) is not None:
            ids = [frames_ui.member_of_occurrence(doc, oid) for oid in picked]
            ids = [i for i in ids if i]
            return (frames_ui.SELF, ids) if ids else (0, [])
        pos = getattr(self.viewport, "_menu_pos", None)
        if pos is None or not picked \
                or picked[0] not in frames_ui.frame_ids(doc):
            return 0, []
        fid, mid = frames_ui.member_at(self.host, pos.x(), pos.y(), picked[0])
        if not mid:
            return 0, []
        owner, chosen = self.browser.selected_frame_members()
        if owner == fid and mid in chosen:
            return fid, chosen
        return fid, [mid]

    def context_menu(self, menu: QtWidgets.QMenu) -> None:
        """Right-click in the viewport while an assembly is open."""
        picked = self.viewport.selected_components()
        if not picked:
            # selecting the component redrew the assembly, which rebuilt
            # every AIS object and threw the selection away; the cursor is
            # still over the same part, so ask there instead
            under = self.viewport.menu_component()
            if under is not None:
                picked = [under]
        doc = self.document
        frame_oid, member_ids = self.frame_members_at_menu(picked)
        if member_ids:
            # Inventor's: right click a member anywhere it shows, in the
            # frame or the assembly it is placed in, and Change Frame
            self.browser._frame_menu(menu, frame_oid, member_ids)
            menu.addSeparator()
        if picked and doc is not None:
            occurrence = doc.occurrence(picked[0])
            if occurrence is not None:
                title = menu.addAction(icons.icon(occurrence.icon, 16),
                                       occurrence.label)
                title.setEnabled(False)
                menu.addSeparator()
                self._component_menu(menu, occurrence)
                menu.addSeparator()

        place = menu.addAction(icons.icon("place", 16), "Place Component...")
        place.triggered.connect(self.place_component)
        library = menu.addAction(icons.icon("library", 16),
                                 "Place from Library...")
        library.triggered.connect(self.host.place_from_library)
        constrain = menu.addAction(icons.icon("c3d_constrain", 16),
                                   "Constrain...")
        constrain.setEnabled(doc is not None and len(doc.occurrences) >= 2)
        constrain.triggered.connect(lambda: self.constrain(MATE))
        joint = menu.addAction(icons.icon("joint_hinge", 16), "Joint...")
        joint.setEnabled(constrain.isEnabled())
        joint.triggered.connect(lambda: self.joint())
        menu.addSeparator()
        menu.addAction(icons.icon("fit", 16), "Fit All").triggered.connect(
            self.viewport.fit_all)
        menu.addAction(icons.icon("iso", 16), "Home View").triggered.connect(
            lambda: self.viewport.set_view("iso"))

    def _component_menu(self, menu, occurrence, row=None) -> None:
        """What a component can be told, in the order Inventor's menu has
        it: editing, its file, copies, hiding, moving, holding, its marks.
        One list for the view and the tree; ``row`` is its row there, for
        what is only for one or the other."""
        doc, host, oid = self.document, self.host, occurrence.id

        def add(words, does, icon="", tip="", key="", on=None, to=menu):
            act = to.addAction(words)
            if icon:
                act.setIcon(icons.icon(icon, 16))
            if tip:
                act.setToolTip(tip)
            if key:
                act.setShortcut(QtGui.QKeySequence(key))
                act.setShortcutVisibleInContextMenu(True)
            if on is not None:
                act.setCheckable(True)
                act.setChecked(bool(on))
            act.triggered.connect(lambda _on=False: does())
            return act

        path = doc.component_path(occurrence) or ""
        # those selected with it, for what makes sense of several
        several = self.selected_occurrences()
        if oid not in several:
            several = [oid]
        add("Edit in Place", lambda: host.edit_in_place(oid),
            "edit_in_place", "Edit it here, where it sits in the assembly")
        add("Open in New Tab", lambda: self.open_component(oid), "open",
            "Open the file this component places in its own tab, or go to "
            "that tab if it is open")
        from .browser import add_open_drawing
        add_open_drawing(menu, path, lambda: host.open_paired_drawing(path))
        if (occurrence.error or "").startswith("file not found"):
            add("Find Missing File...", lambda: self.locate_component(oid),
                "open", "Show where this file is now; every other missing "
                "file from the same folder is found with it")
        add("Open File Location", lambda: self.component_location(oid),
            "folder_open").setEnabled(bool(path))
        add("Copy File Path", lambda: QtWidgets.QApplication.clipboard()
            .setText(os.path.normpath(os.path.abspath(path)))).setEnabled(
                bool(path))
        menu.addSeparator()

        def copy():
            if oid not in self.selected_occurrences():
                self.browser.select_occurrences([oid])
            self.copy_selected()

        add("Copy", copy, "duplicate", key="Ctrl+C")
        if row is None:
            add("Paste", self.paste, key="Ctrl+V").setEnabled(
                bool(read_clipboard()))
        add("Delete", lambda: self.delete_occurrence(oid)
            if len(several) == 1 else self.delete_items(several, []),
            "delete", key="Del")
        menu.addSeparator()

        add("Isolate", lambda: self.isolate(oid),
            tip="Hide everything except this component")
        add("Undo Isolate", self.end_isolate).setEnabled(
            bool(self._isolated))
        add("Free Move", lambda: host.toggle_component_tool("move"),
            "free_move", key="M")
        add("Free Rotate", lambda: host.toggle_component_tool("rotate"),
            "free_rotate")
        add("Move...", lambda: self.place_dialog(oid), "move")
        menu.addSeparator()

        add("Replace...", lambda: self.replace_component(oid), "replace",
            "Another file in its place, its constraints kept where the new "
            "part has the same faces or ports")
        from ..core import standard_parts
        if standard_parts.spec_of(path):
            add("Change Size...", lambda: self.change_size(oid),
                "change_size", "Its size, and its length, from the library "
                "again")
        more = menu.addMenu("Component")
        for what, label in (("fit", "Fit Automatically"),
                            ("place_patterned", "Place Patterned"),
                            ("stack", "Stack...")):
            add(label, lambda w=what: self.tools.action(w, oid), to=more)
        if path.lower().endswith(".icasm"):
            add("Flexible...", lambda: self.tools.action("flexible", oid),
                to=more)
        from ..core.rigid import group_of
        add("Release from Group" if group_of(doc, oid) else "Fix Together",
            lambda: self.fix_together(oid), to=more,
            tip="Several components moving as one: select them first")
        if row is not None:
            for words, what in (("Animate Component...", "component"),
                                ("Animate Fade...", "fade")):
                add(words, lambda w=what: self.tools.action(
                    "animate_" + w, oid), "st_" + what,
                    "Put it on Studio's timeline", to=more)
            from ..core import frames
            fd = frames.read_frame(path) if path.lower().endswith(".icasm") \
                else None
            if fd is not None and fd.members:
                # the whole frame: every member of it
                self.browser._frame_menu(
                    menu.addMenu(icons.icon("frame_assembly", 16),
                                 "Frame Generator"),
                    oid, [m.id for m in fd.members])
        if occurrence.weld:
            add("Edit Weld Size...", lambda: self._edit_weld(oid))
        menu.addSeparator()

        add("Show Relationships", lambda: self.relations.of([oid]),
            "c3d_constrain").setEnabled(any(
                c.uses(oid) and not c.suppressed for c in doc.constraints))
        add("Measure", host.open_measure, "measure")
        menu.addSeparator()

        add("Visible", lambda: self.set_visibility(
            several, not occurrence.visible), on=occurrence.visible)
        add("Grounded", lambda: self.toggle_ground(oid),
            on=occurrence.grounded)
        from ..core.adaptive import links_for
        links = [link for link in links_for(doc, oid) if link.target == oid]
        if links:
            add("Adaptive", lambda: self.toggle_adaptive(oid),
                on=any(link.adaptive for link in links))
        add("Transparent", lambda: self.toggle_transparency(oid),
            on=occurrence.transparent)
        add("Reference", lambda: self.toggle_reference(oid),
            on=occurrence.reference,
            tip="Here to lay things out by: left out of the parts list, the "
                "weight and the clash check")
        add("Suppressed", lambda: self.toggle_suppress(oid),
            on=occurrence.suppressed)
        menu.addSeparator()

        if row is None:
            add("Find in Browser", lambda: self.find_in_tree(oid))
        else:
            add("Find in Window", lambda: self.viewport.zoom_shapes(
                [occurrence.placed()] if occurrence.shape else []))
            menu.addSeparator()
            tree = self.browser
            tree.add_rename_action(
                menu, lambda: tree._rename(oid, occurrence.label, row))
            if not occurrence.weld:
                # right under it: that one names the component in this
                # tree and leaves its file alone, as Inventor's does
                from .browser import add_move_action
                add_move_action(menu, path,
                                lambda: self.move_component_file(oid))
            menu.addSeparator()
        add("icProperties...", lambda: self.component_properties(oid),
            "properties")

    def find_in_tree(self, occurrence_id: int) -> None:
        """Its row in the tree, selected and scrolled to."""
        self.host.browser_dock.setVisible(True)
        self.browser.show_occurrence(occurrence_id)

    # -------------------------------------------- Create Component (#32)

    def create_component(self) -> None:
        """Inventor's Create Component: a new part, named and saved beside
        the assembly, then a click on a face of a part or an origin plane
        for its first sketch. The part is placed there, flush to that face,
        and opened in place with the sketch started, the rest of the
        assembly round it to sketch against and project from."""
        doc = self.document
        if doc is None:
            return
        if not doc.path:
            QtWidgets.QMessageBox.information(
                self.host, "Create Component",
                "Save the assembly first: the new part is saved in a "
                "folder beside it.")
            return
        dialog = CreateComponentDialog(self.host, doc)
        if dialog.exec() != QtWidgets.QDialog.Accepted:
            return
        self.take_over()
        self.close_dialogs()
        self._pending_create = dialog.path()
        self._create_loose = not dialog.constrain.isChecked()
        self.viewport.clear_selection()
        self.viewport.set_selection_mode("assembly", force=True)
        from ..core.sketch import STANDARD_PLANES
        self.viewport.show_plane_picker(dict(STANDARD_PLANES),
                                        self._plane_size())
        self.host.status_message.setStyleSheet("")
        self.host.status_message.setText(
            "Create Component: click a flat face of a part, or one of the "
            "assembly's origin planes, for %s's first sketch. Esc to cancel."
            % os.path.splitext(os.path.basename(self._pending_create))[0])

    def _create_picked(self) -> bool:
        """The click Create Component was waiting for: a plane or a flat
        face, or not something it can use."""
        doc = self.document
        vp = self.viewport
        from ..core.sketch import STANDARD_PLANES
        key = vp.picked_plane()
        target = None
        if key in STANDARD_PLANES:
            plane = STANDARD_PLANES[key]
            origin, normal, xdir = plane.origin, plane.normal, plane.xdir
        elif key and key.startswith("occ:"):
            _tag, oid, what = key.split(":", 2)
            occurrence = doc.occurrence(int(oid))
            if occurrence is None or what not in STANDARD_PLANES:
                return True
            base = STANDARD_PLANES[what]
            origin = occurrence.placement.apply_point((0.0, 0.0, 0.0))
            normal = occurrence.placement.apply_direction(base.normal)
            xdir = occurrence.placement.apply_direction(base.xdir)
            target = Attachment(
                occurrence=occurrence.id, kind="face", ref=None,
                frame=constraints3d.Frame(
                    constraints3d.PLANE, (0.0, 0.0, 0.0),
                    tuple(float(c) for c in base.normal), 0.0,
                    "origin %s plane" % what),
                text="origin.%s" % what)
        else:
            picked = vp.selected_component_shapes()
            if not picked:
                return False
            oid, shape = picked[0]
            occurrence = doc.occurrence(oid)
            if occurrence is not None and occurrence.shape is not None \
                    and shape.ShapeType() == TopAbs_FACE:
                target = doc.attach(occurrence, "face",
                                    occurrence.unplaced(shape))
            if target is None or target.frame.kind != constraints3d.PLANE:
                vp.clear_selection()
                self.host.status_message.setStyleSheet(
                    "color: %s;" % C.warn)
                self.host.status_message.setText(
                    "That is not a flat face. Click a flat face, or an "
                    "origin plane. Esc to cancel.")
                return True
            frame = target.frame
            normal = occurrence.placement.apply_direction(frame.direction)
            # the sketch's origin in the middle of the face clicked, on its
            # plane, where Inventor's new part starts
            on = occurrence.placement.apply_point(frame.origin)
            middle = kernel.shape_centre(shape)
            lift = sum((middle[k] - on[k]) * normal[k] for k in range(3))
            origin = tuple(middle[k] - lift * normal[k] for k in range(3))
            xdir = _any_across(normal)
        path, self._pending_create = self._pending_create, None
        vp.hide_plane_picker()
        vp.clear_selection()
        self.create_component_at(path, origin, normal, xdir,
                                 None if self._create_loose else target)
        return True

    def create_component_at(self, path: str, origin, normal, xdir,
                            target: Optional[Attachment] = None
                            ) -> Optional[int]:
        """The new part made, saved at ``path``, and placed with its XY
        plane on the plane given; held there by a Flush to ``target`` when
        there is one, grounded when it is the assembly's own plane. Then
        opened in place with a sketch on its XY plane. Its occurrence id."""
        import numpy as np
        from ..core.document import Document
        doc = self.document
        folder = os.path.dirname(path)
        try:
            if folder:
                os.makedirs(folder, exist_ok=True)
            part = Document()
            part.save(path)
        except Exception as exc:
            QtWidgets.QMessageBox.warning(self.host, "Create Component",
                                          "%s could not be saved: %s"
                                          % (os.path.basename(path), exc))
            return None
        n = np.asarray(normal, dtype=float)
        n = n / max(np.linalg.norm(n), 1e-12)
        x = np.asarray(xdir, dtype=float)
        x = x - n * float(x @ n)
        if np.linalg.norm(x) < 1e-9:
            x = np.asarray(_any_across(tuple(n)), dtype=float)
        x = x / np.linalg.norm(x)
        y = np.cross(n, x)
        turn = np.column_stack((x, y, n))
        doc.push_undo()
        stem = os.path.splitext(os.path.basename(path))[0]
        occurrence = doc.place(path, label=stem)
        occurrence.placement = constraints3d.Placement(
            [float(c) for c in origin],
            list(constraints3d.rotation_vector(turn)))
        if target is not None:
            occurrence.grounded = False
            doc.add_constraint(AssemblyConstraint(
                kind=FLUSH, a=target,
                b=Attachment(occurrence=occurrence.id, kind="face", ref=None,
                             frame=constraints3d.Frame(
                                 constraints3d.PLANE, (0.0, 0.0, 0.0),
                                 (0.0, 0.0, 1.0), 0.0, "origin XY plane"),
                             text="origin.XY")))
        else:
            occurrence.grounded = True
        doc.modified = True
        self.rebuild()
        self.browser.refresh()
        self.host.update_title() if hasattr(self.host, "update_title") \
            else None
        # into the part where it sits, sketching on its XY plane: which is
        # the face or plane just clicked
        self.host.edit_in_place(occurrence.id)
        if getattr(self.host, "in_place", None):
            self.host.start_sketch_on_plane("XY")
            self.host.status_message.setStyleSheet("")
            self.host.status_message.setText(
                "Sketching %s's first sketch, in place. Finish Sketch, then "
                "Extrude; Return goes back to the assembly." % stem)
        return occurrence.id

    def place_dialog(self, occurrence_id: int) -> None:
        doc = self.document
        occurrence = doc.occurrence(occurrence_id) if doc else None
        if occurrence is None:
            return
        self.take_over()
        doc.push_undo()
        self._open(PlacementDialog(self, occurrence))

    def move_selected(self) -> None:
        picked = (self.browser.selected_occurrence_ids()
                  or self.viewport.selected_components())
        if picked:
            self.place_dialog(picked[0])
            return
        doc = self.document
        if doc and doc.occurrences:
            QtWidgets.QMessageBox.information(
                self.host, "Move Component",
                "Select a component first, in the browser or the view.")
def _square_to(d):
    """A direction square to ``d``: the x of a plane facing that way."""
    a = (1.0, 0.0, 0.0) if abs(d[0]) < 0.9 else (0.0, 1.0, 0.0)
    x = (a[1] * d[2] - a[2] * d[1], a[2] * d[0] - a[0] * d[2],
         a[0] * d[1] - a[1] * d[0])
    n = (x[0] ** 2 + x[1] ** 2 + x[2] ** 2) ** 0.5 or 1.0
    return (x[0] / n, x[1] / n, x[2] / n)


def asm_work_frame(doc, item):
    from ..core import asm_work
    return asm_work.world_frame(doc, item)


# plane options with no value of their own to type: made at once
NO_VALUES = ("midplane", "torus_mid", "three_points")


def _dot_marker():
    from OCP.Aspect import Aspect_TypeOfMarker
    return Aspect_TypeOfMarker.Aspect_TOM_POINT


_DOT = _dot_marker()


def _sketch_plane(frame, name: str):
    """A constraint frame of a plane as a SketchPlane, for drawing it."""
    from ..core.sketch import SketchPlane
    n = frame.direction
    seed = (1.0, 0.0, 0.0) if abs(n[0]) < 0.9 else (0.0, 1.0, 0.0)
    dot = sum(a * b for a, b in zip(seed, n))
    x = tuple(seed[i] - dot * n[i] for i in range(3))
    return SketchPlane(tuple(frame.origin), tuple(n), x, name or "Work Plane")


class WorkItemDialog(QtWidgets.QDialog):
    """A work plane, axis or point of the assembly: what it is made from,
    and how far off it stands (GitHub #46)."""

    ORIGIN = {"plane": (("XY", "XY plane"), ("XZ", "XZ plane"),
                        ("YZ", "YZ plane")),
              "axis": (("X", "X axis"), ("Y", "Y axis"), ("Z", "Z axis")),
              "point": (("Center", "Center point"),)}

    def __init__(self, parent, doc, kind: str, on=None, item=None) -> None:
        super().__init__(parent)
        from ..core import asm_work
        self.doc, self.kind, self._on = doc, kind, (item.on if item else on)
        title = {"plane": "Work Plane", "axis": "Work Axis",
                 "point": "Work Point"}[kind]
        self.setWindowTitle(("Edit %s" if item else "New %s") % title)
        form = QtWidgets.QFormLayout(self)
        self.name_edit = QtWidgets.QLineEdit(
            item.name if item else asm_work.next_name(doc, kind))
        form.addRow("Name", self.name_edit)
        self.base_box = QtWidgets.QComboBox()
        self.angle_edit = QtWidgets.QLineEdit(item.angle if item else "0")
        picked = item is not None and (item.mode != asm_work.OFFSET
                                       or bool(item.refs))
        if picked:
            # made in the view from picks: what they were, said, and the
            # numbers it has to change
            made = QtWidgets.QLabel(
                "%s: %s" % ((asm_work.made_from(item.kind, item.mode) if item.mode != "offset" else "an offset"),
                            ", ".join(asm_work.ref_label(doc, r)
                                      for r in item.refs
                                      if "frame" not in r) or "-"))
            made.setWordWrap(True)
            form.addRow("Made from", made)
            if item.mode == "line_plane":
                self.angle_edit.setToolTip(
                    "Degrees from the plane it was tilted from")
                form.addRow("Angle", self.angle_edit)
        elif self._on is not None:
            self.base_box.addItem("The picked %s" % (
                self._on.text or self._on.kind), "")
            self.base_box.setEnabled(False)
        else:
            for key, label in self.ORIGIN[kind]:
                self.base_box.addItem("Assembly %s" % label, key)
            for other in doc.work:
                if item is not None and other.id == item.id:
                    continue
                if other.kind == kind or kind == "point":
                    self.base_box.addItem(other.name, "work:%d" % other.id)
            if item is not None:
                at = self.base_box.findData(item.base)
                if at >= 0:
                    self.base_box.setCurrentIndex(at)
        if not picked:
            form.addRow("From", self.base_box)
        self.offset_edit = QtWidgets.QLineEdit(item.offset if item else "0")
        self.offset_edit.setToolTip("How far along its normal it stands; a "
                                    "number or a parameter")
        if kind != "axis":
            form.addRow("Offset", self.offset_edit)
        note = QtWidgets.QLabel(
            "It follows the components it was made from wherever they go."
            if picked or self._on is not None else
            "To make it on a component, pick a face, edge or corner in the "
            "view first, then the button.")
        note.setWordWrap(True)
        note.setStyleSheet("color: %s;" % C.text_dim)
        form.addRow(note)
        buttons = QtWidgets.QDialogButtonBox(
            QtWidgets.QDialogButtonBox.Ok | QtWidgets.QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)

    def name(self) -> str:
        return self.name_edit.text().strip()

    def base(self) -> str:
        return self.base_box.currentData() or "XY"

    def on(self):
        return self._on

    def offset(self) -> str:
        return self.offset_edit.text().strip() or "0"

    def angle(self) -> str:
        return self.angle_edit.text().strip() or "0"
