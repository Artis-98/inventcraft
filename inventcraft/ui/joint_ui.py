"""Joint: how two components move against each other, said in one go.

Six kinds to choose from by picture, two clicks, and the parts come
together; what the joint can do is then free, held at a value, or kept
between limits.  The picking, the arrows and Add, then next are those of
the Constrain window.
"""

from __future__ import annotations

from typing import Any, List, Optional

from PySide6 import QtCore, QtWidgets

from ..core import asmtools, constraints3d, undostep
from ..core.assembly import AssemblyConstraint, Attachment
from ..core.constraints3d import (
    BALL, GAPPED, HINGE, JOINTS, KIND_HINTS, KIND_LABELS, OFFSET_LABELS,
    RIGID, VALUED, unit_of,
)
from . import i18n, icons
from .assembly_ui import (
    PICK_COLOURS, ConstraintDialog, NumberPick, _said,
)
from .cadform import heading, option_button
from .theme import C
from .widgets import DocumentView, ExpressionEdit, FormRows, SegmentedControl

# what to click, by kind
CLICK = {
    HINGE: "Click the round hole or edge it turns in",
    BALL: "Click the ball, or a corner",
}
AND_THEN = {
    HINGE: "Now the hole or pin on the other part",
    BALL: "Now the socket on the other part",
}
SHOW_STEPS = 24


class JointDialog(ConstraintDialog):
    """Place or change a joint."""

    def __init__(self, controller, constraint: Optional[AssemblyConstraint]
                 = None, kind: str = HINGE) -> None:
        self._said_for: Any = None
        self._timer: Optional[QtCore.QTimer] = None
        if constraint is None:
            constraint = AssemblyConstraint(kind=kind, loose=kind in VALUED)
            fresh = True
        else:
            fresh = False
        super().__init__(controller, constraint, kind)
        if fresh:
            self.is_new, self._live = True, False
            self.ok_button.setEnabled(False)
            self.apply_button.setEnabled(False)
        self._worded()
        self._said_for = self._what()

    # ------------------------------------------------------------- building

    def _build(self) -> None:
        self.setWindowIcon(icons.icon("joint_hinge", 24))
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
        root.addLayout(heading("Joint", "joint_hinge", "", self.show_it))
        form = self.form = FormRows()
        form.setMinimumWidth(346)

        self.kind = SegmentedControl(
            [(k, "joint_" + k, "%s: %s" % (
                i18n.tr(KIND_LABELS[k]), i18n.tr(KIND_HINTS[k])))
             for k in JOINTS], big=True)
        self.kind.changed.connect(self._kind_changed)
        root.addWidget(self.kind)
        self.kind_said = QtWidgets.QLabel()
        self.kind_said.setWordWrap(True)
        self.kind_said.setFixedWidth(346)
        self.kind_said.setMinimumHeight(32)
        root.addWidget(self.kind_said)
        root.addWidget(form)

        self.first = NumberPick("First part", 1)
        self.second = NumberPick("Second part", 2)
        for n, field in enumerate((self.first, self.second)):
            field.set_mark(PICK_COLOURS[n])
            field.pick_toggled.connect(
                lambda on, f=field: self.arm(f if on else None))
        form.add("Join", self.first)
        form.add("Other part", self.second)
        # what the picking of a constraint also looks at, not shown here
        self.axis = NumberPick("Pick an axis", 3, needed=False)
        self.axis.setParent(self)
        self.axis.hide()
        self.predict = QtWidgets.QCheckBox(self)
        self.predict.hide()

        self.flip = QtWidgets.QCheckBox(self)
        self.flip.hide()
        self.flip.toggled.connect(self._flipped)
        self.way = SegmentedControl(
            [("0", "way_insert_opposed", "Facing each other"),
             ("1", "way_insert_aligned", "Turned over: facing the same way")],
            big=True)
        self.way.changed.connect(lambda k: self._turn_over(k == "1"))
        self.way_said = QtWidgets.QLabel()
        self.alignment = _said(self.way, self.way_said)
        form.add("Alignment", self.alignment)
        self.gap = ExpressionEdit("0", DocumentView(self.doc), "mm",
                                  compact=True)
        self.gap.setToolTip("How far apart the two are held")
        self.gap.changed.connect(self._changed)
        form.add("Gap", self.gap)

        self.loose = QtWidgets.QCheckBox("Free to move")
        self.loose.setToolTip("Drag the part and it goes the way the joint "
                              "lets it. Untick to hold it at a value")
        self.loose.toggled.connect(self._freed)
        form.add("Motion", self.loose)
        self.offset = ExpressionEdit("0", DocumentView(self.doc), "deg",
                                     compact=True)
        self.offset.changed.connect(self._changed)
        form.add("Angle", self.offset)
        self.try_it = QtWidgets.QPushButton("Show how it moves")
        self.try_it.setIcon(icons.icon("t_play", 16))
        self.try_it.setToolTip("Moves it there and back, and leaves it where "
                               "it was")
        self.try_it.setAutoDefault(False)
        self.try_it.clicked.connect(self.show_motion)
        form.add("", self.try_it)

        form.add_section("Stops", folded=not (self.constraint.high
                                              or self.constraint.low))
        self.limits = {}
        for key, words in (("low", "Stops at least"),
                           ("high", "Stops at most")):
            on = QtWidgets.QCheckBox()
            on.setAccessibleName(words)
            value = ExpressionEdit("0", DocumentView(self.doc), "deg",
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
            form.add("Least" if key == "low" else "Most", holder)
            self.limits[key] = (on, value)
        self.fold = form.add_section("Joint options", folded=True)
        self.name = QtWidgets.QLineEdit()
        form.add("Name", self.name)
        self.suppress = QtWidgets.QCheckBox("Suppress")
        self.suppress.setToolTip("Kept, but it holds nothing for now")
        self.suppress.toggled.connect(lambda _on: self._changed())
        form.add("", self.suppress)

        self.status = QtWidgets.QLabel("")
        self.status.setProperty("hint", True)
        self.status.setWordWrap(True)
        self.status.setMinimumHeight(30)
        self.status.setFixedWidth(346)
        root.addWidget(self.status)
        self._buttons(root, "Add joint", "Keep this joint and start another "
                                         "of the same kind")

    def _worded(self) -> None:
        self.setWindowTitle("Joint" if self.is_new else "Edit Joint")
        self.ok_button.setText("Add joint" if self.is_new else "OK")
        self.apply_button.setVisible(self.is_new)

    def _on_motion(self) -> bool:
        return False

    def _load(self) -> None:
        c = self.constraint
        self._loading = True
        self.kind.set_value(c.kind)
        self.flip.setChecked(c.flip)
        self.gap.set_text(c.gap or "0")
        self.loose.setChecked(c.loose)
        self.suppress.setChecked(c.suppressed)
        self.name.setText(c.name)
        self.offset.set_unit(unit_of(c.kind))
        self.offset.set_text(c.offset or "0")
        for key, (on, value) in self.limits.items():
            text = getattr(c, key)
            value.set_unit(unit_of(c.kind))
            value.set_text(text or "0")
            on.setChecked(bool(text))
        self._loading = False
        self._sync_kind()
        self._sync_fields()

    # ---------------------------------------------------------- kind & state

    def _kind_changed(self, chosen: str) -> None:
        was, self.constraint.kind = self.constraint.kind, chosen
        self._loading = True
        if (was in VALUED) != (chosen in VALUED):
            self.loose.setChecked(chosen in VALUED)
        if unit_of(was) != unit_of(chosen):
            self.offset.set_text("0")
            for on, value in self.limits.values():
                on.setChecked(False)
                value.set_text("0")
        self._loading = False
        self._sync_kind()
        self._say_next()
        self._changed()

    def _sync_kind(self) -> None:
        kind = self.constraint.kind
        unit = unit_of(kind)
        self.kind_said.setText("<b>%s</b>  %s" % (
            i18n.tr(KIND_LABELS[kind]), i18n.tr(KIND_HINTS[kind])))
        self.offset.set_unit(unit)
        for _on, value in self.limits.values():
            value.set_unit(unit)
        self.form.set_label(self.offset, OFFSET_LABELS[kind])
        moves = kind in VALUED
        self.form.set_visible(self.alignment, kind != BALL)
        self.form.set_visible(self.gap, kind in GAPPED)
        self.form.set_visible(self.loose, moves)
        self.form.set_visible(self.try_it, moves)
        self.form.set_visible(self.offset, kind == RIGID or
                              moves and not self.loose.isChecked())
        for _on, value in self.limits.values():
            self.form.set_visible(value.parentWidget(), moves)
        self.way.set_value("1" if self.flip.isChecked() else "0")
        self.way_said.setText("Turned over" if self.flip.isChecked()
                              else "Facing each other")
        self._show_arrows()

    def _turn_over(self, on: bool) -> None:
        self.flip.setChecked(on)

    def _flipped(self, _on: bool) -> None:
        self._sync_kind()
        self._changed()

    def _freed(self, on: bool) -> None:
        if not on and not self._loading and self._live:
            # held where it is: nothing jumps
            now = asmtools.present_value(self.doc, self.constraint)
            if now is not None:
                self._loading = True
                self.offset.set_text("%.6g" % (round(now, 4) + 0.0))
                self._loading = False
        self._sync_kind()
        self._changed()

    def _hint(self) -> str:
        return ""

    def _say_next(self) -> None:
        field = getattr(self, "_armed", None)
        if field is None:
            return
        words = (CLICK if field is self.first else AND_THEN).get(
            self.constraint.kind, "Click a face or a round edge" if
            field is self.first else "Now a face or a round edge on the "
                                     "other part")
        self.status.setStyleSheet("color: %s;" % C.text_dim)
        self.status.setText(words + ("." if field is not self.first else
                                     ". This part goes to the other one."))

    # ----------------------------------------------------------- picking

    def _take(self, field, occurrence_id: int, attachment) -> bool:
        if attachment.frame.kind == constraints3d.POINT and \
                self.constraint.kind != BALL:
            # a ball or a corner has no way to look: only a ball joint
            # takes one, so that is what is meant
            self.kind.set_value(BALL)
            self._kind_changed(BALL)
        return super()._take(field, occurrence_id, attachment)

    def _what(self):
        c = self.constraint

        def of(a):
            return (a.occurrence, a.text, tuple(a.frame.origin),
                    tuple(a.frame.direction)) if a and a.valid else None
        return c.kind, c.flip, of(c.a), of(c.b)

    # ------------------------------------------------------------- applying

    def _changed(self, final: bool = False) -> None:
        if self._closed or self._loading:
            return
        self._stop()
        c = self.constraint
        c.kind = self.kind.value()
        c.offset = self.offset.text() or "0"
        c.gap = (self.gap.text() or "0") if c.kind in GAPPED else "0"
        c.loose = c.kind in VALUED and self.loose.isChecked()
        c.suppressed = self.suppress.isChecked()
        for key, (on, value) in self.limits.items():
            setattr(c, key, (value.text() or "0") if on.isChecked()
                    and c.kind in VALUED else "")
        if not self.complete:
            self.ok_button.setEnabled(False)
            self.apply_button.setEnabled(False)
            return
        c.flip = self.flip.isChecked()
        now = self._what()
        old = self._said_for
        if old is None or old[2:] != now[2:]:
            # two new picks: whichever way round is the lesser turn
            if self.is_new or old is not None:
                c.flip = asmtools.nearer_flip(self.doc, c)
                self._loading = True
                self.flip.setChecked(c.flip)
                self._loading = False
                self._sync_kind()
        if old != self._what():
            c.across = None             # measured again, from how they stand
        self._said_for = self._what()
        if not constraints3d.compatible(c.a.frame, c.b.frame, c.kind):
            self._bad(constraints3d.describe(c.kind, c.a.frame, c.b.frame))
            return
        if not self._live:
            if not self.show_it.isChecked() and not final:
                self.ok_button.setEnabled(True)
                self.apply_button.setEnabled(True)
                self.status.setStyleSheet("color: %s;" % C.text_dim)
                self.status.setText("Preview is off: nothing moves until it "
                                    "is added.")
                return
            self.doc.add_constraint(c)
            self._live = True
            if not self.name.text().strip():
                self.name.setPlaceholderText(c.name)
        report = self.controller.resolve()
        self.ok_button.setEnabled(True)
        self.apply_button.setEnabled(True)
        if c.error:
            self.status.setStyleSheet("color: %s;" % C.error)
            self.status.setText(
                "The two cannot come together like this: the other "
                "constraints on them say otherwise."
                if c.error.startswith("cannot be") else c.error)
            return
        self.status.setStyleSheet("color: %s;" % C.ok)
        self.status.setText(
            "Joined. Drag the part to feel how it moves." if c.loose
            and report.dof else "Joined.")

    def _bad(self, words: str) -> None:
        self.status.setStyleSheet("color: %s;" % C.error)
        self.status.setText(words)
        self.ok_button.setEnabled(False)
        self.apply_button.setEnabled(False)

    def apply_and_continue(self) -> None:
        if not self.complete:
            return
        self._changed(final=True)
        self._stop()
        self._rename()
        placed = self.constraint
        self.doc.push_undo()
        self._snapshot = self.doc.snapshot()
        self._before = undostep.opened(self.doc, self._snapshot)
        self.constraint = AssemblyConstraint(kind=placed.kind,
                                             loose=placed.kind in VALUED)
        self._live, self.is_new, self._said_for = False, True, None
        self._load()
        self._worded()
        self.name.setPlaceholderText("")
        self.arm(self.first)
        self.controller.browser.refresh()
        self.status.setStyleSheet("color: %s;" % C.ok)
        self.status.setText("%s placed. Click the next pair." % placed.name)

    # ------------------------------------------------------ how it moves

    def show_motion(self) -> None:
        """There and back once, as far as its stops let it, or a little."""
        self._stop()
        c = self.constraint
        if not self._live or c.kind not in VALUED or c.error:
            self.status.setStyleSheet("color: %s;" % C.warn)
            self.status.setText("Click the two places to join first.")
            return
        now = asmtools.present_value(self.doc, c) or 0.0
        far = 60.0 if unit_of(c.kind) == "deg" else self._reach()
        ends = [self.limits[k][1].value() if self.limits[k][0].isChecked()
                else None for k in ("low", "high")]
        low = now - far / 2 if ends[0] is None else ends[0]
        high = now + far / 2 if ends[1] is None else ends[1]
        QtWidgets.QApplication.setOverrideCursor(QtCore.Qt.WaitCursor)
        try:
            up = asmtools.drive(self.doc, c.id, now, high, SHOW_STEPS // 3)
            down = asmtools.drive(self.doc, c.id, now, low, SHOW_STEPS // 3)
        except Exception as exc:                        # noqa: BLE001
            self._bad(str(exc))
            return
        finally:
            QtWidgets.QApplication.restoreOverrideCursor()
        way = up + up[::-1] + down + down[::-1]
        self._frames: List[Any] = [s.placements for s in way if not s.unmet]
        self._stood = {o.id: o.placement.copy()
                       for o in self.doc.occurrences}
        self._timer = QtCore.QTimer(self)
        self._timer.setInterval(30)
        self._timer.timeout.connect(self._next)
        self._timer.start()

    def _reach(self) -> float:
        """A distance worth seeing: half of the smaller part."""
        from ..core import kernel
        sizes = []
        for a in (self.constraint.a, self.constraint.b):
            o = self.doc.occurrence(a.occurrence)
            if o is not None and o.shape is not None:
                b = kernel.bounding_box(o.shape)
                sizes.append(max(b[3] - b[0], b[4] - b[1], b[5] - b[2]))
        return max(5.0, 0.5 * min(sizes)) if sizes else 20.0

    def _next(self) -> None:
        if not self._frames:
            self._stop()
            return
        self._put(self._frames.pop(0))

    def _put(self, placements) -> None:
        for o in self.doc.occurrences:
            if o.id in placements:
                o.placement = placements[o.id].copy()
        self.controller.follow()

    def _stop(self) -> None:
        if self._timer is None:
            return
        self._timer.stop()
        self._timer = None
        self._put(self._stood)

    def commit(self) -> None:
        self._stop()
        super().commit()

    def cancel(self) -> None:
        self._stop()
        super().cancel()
