"""Feature dialogs.

They are non-modal on purpose: the viewport must stay live so edges and faces
can be picked while the dialog is open, exactly as Inventor works.  Each
dialog edits a feature that is *already in the document*, rebuilding on every
keystroke so the preview is the real model, not an approximation.  Cancelling
restores the snapshot taken when the dialog opened.
"""

from __future__ import annotations

import re

import json
import math
import os
from typing import Any, Callable, Dict, List, Optional, Tuple

from PySide6 import QtCore, QtGui, QtWidgets

from ..core import fileformat, kernel, undostep
from ..core import prefs as core_prefs
from ..core import units as unitlib
from ..core.derive import ABOUT, DeriveFeature
from ..core.document import Document
from ..core.features import (
    CUT, INTERSECT, JOIN, NEW_BODY, OPERATION_HINTS, OPERATION_LABELS,
    OPERATIONS, SURFACE, ChamferFeature, ExtrudeFeature, Feature, FilletFeature,
    HoleFeature, ImportFeature, LoftFeature, MirrorFeature, MoveFeature,
    PatternFeature, PrimitiveFeature, RevolveFeature, ShellFeature,
    ShaftFeature, TeardropFeature,
    SketchFeature, SweepFeature, WorkPlaneFeature, CodeFeature,
    AXIS_PREFIX, UCS_AXES, UCS_PLANES, UCSFeature, WorkAxisFeature, CoilFeature, COIL_METHODS,
    SplitFeature, CombineFeature, EmbossFeature, SheetFaceFeature,
    FlangeFeature, DirectEditFeature, DeleteBodyFeature,
    HemFeature, FoldFeature, ContourFlangeFeature, CornerSeamFeature,
    FrameMemberFeature, ThreadFeature,
)
from ..core.naming import RefSet
from ..core.sketch import STANDARD_PLANES
from ..core.printfeatures import (
    BedSplitFeature, BossFeature, CouponFeature, GrillFeature,
    HingeFeature,
    LighteningFeature, LipFeature, SnapFitFeature,
)
from ..core import printjoints as pj
from . import i18n, icons
from .theme import C
from .widgets import ExpressionEdit, FormRows, SegmentedControl, SelectionField

OP_ICONS = {JOIN: "extrude", CUT: "hole", INTERSECT: "intersect",
            NEW_BODY: "box"}

# the order is Inventor's, and it is the order of how often you want each:
# Join nearly always, New Solid only when you mean it
OP_OPTIONS = [(op, OP_ICONS[op],
               "%s - %s" % (OPERATION_LABELS[op], OPERATION_HINTS[op]))
              for op in OPERATIONS]

# feature types that put a solid into the part
SWEEPS = (ExtrudeFeature, RevolveFeature, SweepFeature, LoftFeature,
          CoilFeature)
SOLID_MAKERS = (ExtrudeFeature, RevolveFeature, SweepFeature, LoftFeature,
                CoilFeature,
                PrimitiveFeature, ImportFeature, CodeFeature,
                FrameMemberFeature, DeriveFeature)


def signature(said: str) -> str:
    """A feature's summary as the line over the buttons: without its name,
    its parts apart, one profile and two profiles."""
    said = said.split(": ", 1)[-1]
    said = re.sub(r"\b(\d+) ([\w ]+?)\(s\)", lambda m: "%s %s%s" % (
        m[1], m[2], "" if m[1] == "1" else "s"), said)
    return said.replace(", ", " \u00b7 ")


class FeatureDialog(QtWidgets.QDialog):
    """Base class: snapshot, live rebuild, OK/Cancel."""

    committed = QtCore.Signal(int)
    cancelled = QtCore.Signal()
    # titles that already say what is done
    DOES = ("Draft", "Extrude", "Revolve", "Sweep", "Loft", "Shell", "Combine",
            "Derive",
            "Split", "Mirror", "Emboss", "Fold", "Twist", "Thicken",
            "Press/Pull", "Move Bodies", "Delete Face", "Replace Face")

    def __init__(self, host, feature: Feature, title: str, icon_name: str,
                 is_new: bool, snapshot: Optional[str] = None) -> None:
        super().__init__(host)
        self.host = host
        self.doc: Document = host.document
        self.feature = feature
        self.is_new = is_new
        # Taken before the feature was added for a new feature, so Cancel
        # removes it again rather than leaving an empty one behind.
        self._snapshot = snapshot or self.doc.snapshot()
        # whether there was something to save before; a new feature's is
        # told by what adds it
        self._was_modified = self.doc.modified
        # Undo and Redo as they were before the command that opened this
        # kept its step: Cancel leaves them so
        self._before = undostep.opened(self.doc, self._snapshot)
        self._updating = False
        self._closed = False
        # guards against re-entry: handling a pick clears the viewport
        # selection, which fires selection_changed straight back at us
        self._in_selection = False

        self.setWindowTitle(title)
        self.setWindowIcon(icons.icon(icon_name, 24))
        self.setWindowFlags(QtCore.Qt.Tool | QtCore.Qt.WindowTitleHint
                            | QtCore.Qt.WindowCloseButtonHint)
        self.setModal(False)
        self.setMinimumWidth(340)

        root = QtWidgets.QVBoxLayout(self)
        root.setContentsMargins(12, 10, 12, 10)
        root.setSpacing(9)

        # what it is called in the tree, and Inventor's eye: with Preview
        # off the part is shown without the feature until OK
        from .cadform import option_button
        header = QtWidgets.QHBoxLayout()
        badge = QtWidgets.QLabel()
        badge.setPixmap(icons.pixmap(icon_name, 22, self.devicePixelRatioF()))
        header.addWidget(badge)
        caption = QtWidgets.QLabel(title if is_new else feature.name)
        caption.setObjectName("PanelTitle")
        header.addWidget(caption)
        header.addStretch(1)
        self.help_mark = QtWidgets.QLabel("?")
        self.help_mark.setObjectName("PanelHelp")
        self.help_mark.setAlignment(QtCore.Qt.AlignCenter)
        self.help_mark.setFixedSize(20, 20)
        self.help_mark.hide()
        header.addWidget(self.help_mark)
        self.eye = option_button("pp_eye", "Preview")
        self.eye.setChecked(True)
        self.eye.toggled.connect(self._preview_toggled)
        header.addWidget(self.eye)
        root.addLayout(header)

        self.form = FormRows()
        # Inventor's strip of buttons down the right of a dialog: what kind
        # of thing it works on, which kind of pattern
        body = QtWidgets.QHBoxLayout()
        body.setSpacing(10)
        body.addWidget(self.form, 1)
        self.side = QtWidgets.QVBoxLayout()
        self.side.setSpacing(6)
        body.addLayout(self.side)
        root.addLayout(body)
        self._pick_fields: List[SelectionField] = []

        self.status = QtWidgets.QLabel("")
        self.status.setProperty("hint", True)
        self.status.setWordWrap(True)
        self.status.setMinimumHeight(16)
        root.addWidget(self.status)

        root.addStretch(1)

        buttons = QtWidgets.QHBoxLayout()
        # new, the button says what it does; edited, it is only OK
        self.ok_button = QtWidgets.QPushButton(
            "OK" if not is_new else title if title in self.DOES
            else "Create %s" % title.lower())
        self.ok_button.setProperty("primary", True)
        self.ok_button.setDefault(True)
        self.cancel_button = QtWidgets.QPushButton("Cancel")
        for b in (self.ok_button, self.cancel_button):
            b.setMinimumWidth(80)
        # Inventor's green plus: this one done, and on with the next
        self.again_button = option_button(
            "pp_plus", "Apply, and start another", checkable=False)
        self.again_button.clicked.connect(self.commit_and_again)
        self.again_button.setVisible(
            is_new and hasattr(host, "another_feature"))
        buttons.addWidget(self.again_button)
        buttons.addStretch(1)
        buttons.addWidget(self.cancel_button)
        buttons.addWidget(self.ok_button)
        root.addLayout(buttons)

        self.ok_button.clicked.connect(self.commit)
        self.cancel_button.clicked.connect(self.cancel)

        self.build()
        # the notes among the rows are said by the question mark instead
        # the extras are folded for something new; edited, nothing that may
        # be in use is out of sight
        notes = self.form.arrange(self.arrangement(), fold_rest=is_new,
                                  fold=self.FOLDED if is_new else ())
        if notes:
            self.help_mark.setToolTip(notes)
            self.help_mark.show()
        self._updating = True
        self.load()
        self._updating = False
        self._fold()
        QtCore.QTimer.singleShot(0, self.preview)

    # the rows few people need, by name; those that only matter with
    # another choice made; and headings over nothing else.  Put away at the
    # Simple level behind More Options
    EXTRA: Tuple[str, ...] = ()
    # headings a new one starts with folded, until opened by hand
    FOLDED: Tuple[str, ...] = ()
    IDLE: Tuple[str, ...] = ()
    EXTRA_SECTIONS: Tuple[str, ...] = ()

    def _fold(self) -> None:
        from ..core import levels, prefs
        if prefs.prefs().level != levels.SIMPLE:
            return
        extra = [w for w in (getattr(self, n, None) for n in self.EXTRA
                             + ("solids",)) if isinstance(
                                 w, QtWidgets.QWidget)]
        idle = [w for w in (getattr(self, n, None) for n in self.IDLE)
                if isinstance(w, QtWidgets.QWidget)]
        if not extra and not idle:
            return
        if not self.is_new and self._uses_extra():
            return              # what is in use is never out of sight
        self.form.fold(extra, idle, self.EXTRA_SECTIONS)
        more = QtWidgets.QPushButton("More Options")
        more.setFlat(True)
        more.setAutoDefault(False)
        more.setToolTip("Every option this has")
        self.more_button = more

        def unfold():
            self.form.unfold()
            more.hide()
        more.clicked.connect(unfold)
        self.layout().insertWidget(self.layout().indexOf(self.status), more,
                                   0, QtCore.Qt.AlignLeft)

    def _uses_extra(self) -> bool:
        """Whether the feature has anything but the usual in a row that
        would be put away."""
        try:
            usual = type(self.feature)()
        except TypeError:
            return True


        def said(value):
            return len(value) if hasattr(value, "refs") else value
        return any(said(getattr(self.feature, n)) != said(getattr(usual, n))
                   for n in self.EXTRA + ("solids",)
                   if hasattr(usual, n))

    # -- subclass hooks -----------------------------------------------------

    def build(self) -> None:
        """Add rows to ``self.form``."""

    # The groups Inventor's own panel has, in its order and its words:
    # (heading, ((name, attribute), ...)), a name of None left as the row
    # was made.  What Inventor has no word for keeps ours.
    LAYOUT: Tuple = ()

    def arrangement(self):
        if self.LAYOUT:
            return [(title, [(label, getattr(self, name, None))
                             for label, name in rows])
                    for title, rows in self.LAYOUT]
        # none written down: what it works on, how, and what comes of it
        output = [getattr(self, name, None)
                  for name in ("body_name", "operation", "solids")]
        picks = [w for w in self.form.rows()
                 if isinstance(w, (SelectionField, AxisField, EndField))
                 and w not in output]
        rest = [w for w in self.form.rows()
                if w not in output and w not in picks]
        return [(title, [(None, w) for w in rows if w is not None])
                for title, rows in (("Input Geometry", picks),
                                    ("Behavior", rest), ("Output", output))]

    def waiting(self) -> bool:
        """Whether a new feature has yet to be given what it goes on: it
        has not failed then, it is only not finished."""
        return self.is_new and any(
            f.needed and not f.filled and f.isVisibleTo(self)
            for f in self.form.findChildren(SelectionField))

    def load(self) -> None:
        """Copy feature state into the widgets."""

    def store(self) -> None:
        """Copy widget state into the feature."""

    def wants_selection(self) -> Optional[str]:
        """Viewport selection mode to use while this dialog is open."""
        field = self.armed_picker()
        return getattr(field, "pick_mode", None) if field else None

    # -- pick fields ----------------------------------------------------------
    #
    # Inventor picks what a feature works on in the view or the browser,
    # rather than off a list of everything there is: a field switched on,
    # a click on the thing, and the field counts what it has.  One field is
    # switched on at a time.

    def pick_field(self, label: str, noun: str, mode: str,
                   on_view: Callable, on_tree: Optional[Callable] = None
                   ) -> SelectionField:
        """A pick field: ``on_view(shapes)`` for picks in the view in
        ``mode``, ``on_tree(kind, key)`` for a click in the tree, which says
        whether it was taken."""
        field = SelectionField(label)
        field.pick_mode = mode
        field.noun = noun
        field.on_view = on_view
        field.on_tree = on_tree
        field.pick_toggled.connect(
            lambda on, f=field: self._picker_toggled(f, on))
        self._pick_fields.append(field)
        return field

    def armed_picker(self) -> Optional[SelectionField]:
        return next((f for f in self._pick_fields if f.picking), None)

    def _picker_toggled(self, field: SelectionField, on: bool) -> None:
        if on:
            for other in self._pick_fields:
                if other is not field and other.picking:
                    other.blockSignals(True)
                    other.set_picking(False)
                    other.blockSignals(False)
            profiles = getattr(self, "profiles", None)
            if profiles is not None and profiles.picking:
                profiles.set_picking(False)
            self.host.set_pick_mode(field.pick_mode)
        elif self.armed_picker() is None:
            self.host.set_pick_mode(None)

    def arm(self, field: Optional[SelectionField]) -> None:
        if field is None:
            armed = self.armed_picker()
            if armed is not None:
                armed.set_picking(False)
        else:
            field.set_picking(True)

    def on_selection(self) -> None:
        field = self.armed_picker()
        if field is None or self._in_selection:
            return
        shapes = self.host.viewport.selected_shapes()
        if not shapes and not getattr(field, "takes_misses", False):
            return
        self._in_selection = True
        try:
            field.on_view(shapes)
            self.host.viewport.clear_selection()
        finally:
            self._in_selection = False
        self.preview()

    def on_tree_pick(self, kind: str, key: str) -> bool:
        """A click in the design tree while a pick field is on."""
        field = self.armed_picker()
        if field is None or field.on_tree is None:
            return False
        if not field.on_tree(kind, key):
            return False
        self.preview()
        return True

    def feature_picker(self, kinds, selected: List[int]) -> SelectionField:
        """Features, picked in the tree or by a face they made in the view."""
        self._picked_features = [fid for fid in selected
                                 if self.doc.feature(fid) is not None]
        index = self.doc.index_of(self.feature.id)

        def usable(fid) -> bool:
            f = self.doc.feature(fid)
            return (f is not None and self.doc.index_of(fid) < index
                    and not isinstance(f, SketchFeature)
                    and (not kinds or isinstance(f, kinds)))

        def toggle(fid) -> bool:
            if not usable(fid):
                return False
            if fid in self._picked_features:
                self._picked_features.remove(fid)
            else:
                self._picked_features.append(fid)
            field.set_count(len(self._picked_features), "feature")
            return True

        def from_view(shapes):
            from OCP.TopAbs import TopAbs_FACE
            for shape in shapes:
                if shape.ShapeType() == TopAbs_FACE:
                    fid = self.doc.feature_of_face(shape, self.feature.id)
                    if fid is not None:
                        toggle(fid)

        def from_tree(kind, key):
            return kind == "feature" and toggle(int(key))

        field = self.pick_field("Select features", "feature", "face",
                                from_view, from_tree)
        field.toggle = toggle
        field.cleared.connect(lambda: (self._picked_features.clear(),
                                       field.set_count(0, "feature"),
                                       self.preview()))
        field.setToolTip("Pick the features in the tree, or click a face "
                         "one of them made")
        field.set_count(len(self._picked_features), "feature")
        return field

    def _arm_features(self) -> None:
        """A new Pattern or Mirror of features opens ready to take them,
        from the tree or the view, as Extrude opens ready for profiles:
        the first thing it needs should not take a click to start."""
        field = getattr(self, "parents", None)
        if (field is not None and not field.isHidden()
                and not field.picking and not self.picked_features()):
            field.set_picking(True)

    def picked_features(self, _field=None) -> List[int]:
        return list(getattr(self, "_picked_features", []))

    def solids_picker(self, selected: List[str]) -> SelectionField:
        """Solids, picked by any face of theirs or their row in the tree."""
        self._picked_solids = list(selected)
        names = (self.doc.bodies_before(self.feature.id)
                 if hasattr(self.doc, "bodies_before") else [])

        def toggle(name) -> bool:
            if name not in names and name not in self._picked_solids:
                return False
            if name in self._picked_solids:
                self._picked_solids.remove(name)
            else:
                self._picked_solids.append(name)
            field.set_count(len(self._picked_solids), "solid")
            return True

        def from_view(shapes):
            for shape in shapes:
                name = self.doc.solid_of(shape, self.feature.id)
                if name is not None:
                    toggle(name)

        def from_tree(kind, key):
            return kind == "body" and toggle(str(key))

        # picked in solids, so the cursor lights the whole of the one
        # under it, and the ones picked stay lit
        field = self.pick_field("Select solids", "solid", "body", from_view,
                                from_tree)
        self._solids_field = field
        field.toggle = toggle
        field.names = names
        field.cleared.connect(lambda: (self._picked_solids.clear(),
                                       field.set_count(0, "solid"),
                                       self.preview()))
        field.pick_toggled.connect(lambda _on: self._mark_solids())
        field.setToolTip("Pick a solid by any of its faces, or by its row "
                         "under Solid Bodies in the tree")
        field.set_count(len(self._picked_solids), "solid")
        return field

    # -- plumbing -----------------------------------------------------------

    def bind(self, *widgets) -> None:
        for w in widgets:
            if isinstance(w, ExpressionEdit):
                # typed a key at a time: previewed once the typing pauses,
                # not at every keystroke (45 would build 4 first)
                w.changed.connect(self._preview_soon)
            elif isinstance(w, SegmentedControl):
                w.changed.connect(lambda _=None: self.preview())
            elif isinstance(w, QtWidgets.QComboBox):
                w.currentIndexChanged.connect(lambda _=0: self.preview())
            elif isinstance(w, QtWidgets.QCheckBox):
                w.toggled.connect(lambda _=False: self.preview())
            elif isinstance(w, QtWidgets.QLineEdit):
                w.textChanged.connect(lambda _="": self.preview())
            elif isinstance(w, QtWidgets.QSpinBox):
                w.valueChanged.connect(lambda _=0: self.preview())

    def _preview_soon(self) -> None:
        if self._updating or self._closed:
            return
        timer = getattr(self, "_soon", None)
        if timer is None:
            timer = self._soon = QtCore.QTimer(self)
            timer.setSingleShot(True)
            timer.setInterval(250)
            timer.timeout.connect(
                lambda: None if self._closed else self.preview())
        timer.start()

    def preview(self) -> None:
        timer = getattr(self, "_soon", None)
        if timer is not None:
            timer.stop()
        if self._updating or self._closed:
            return
        frame = getattr(self.host.viewport, "one_frame", None)
        if frame is None:
            return self._preview()
        # the rebuild and the solids lit after it, drawn once
        with frame():
            return self._preview()

    def _preview_toggled(self, on: bool) -> None:
        self.eye.setToolTip("Preview is %s" % ("ON" if on else "OFF"))
        if self._closed:
            return
        if on:
            self.preview()
            return
        # the part as it is without the feature
        self.store()
        held, self.feature.suppressed = self.feature.suppressed, True
        try:
            self.host.rebuild(keep_camera=True)
        finally:
            self.feature.suppressed = held
        self.status.setText("Preview is off.")
        self.status.setStyleSheet("")
        self.ok_button.setEnabled(True)

    def commit_and_again(self) -> None:
        cls = type(self.feature)
        self.commit()
        if self._closed:
            self.host.another_feature(cls)

    def _preview(self) -> None:
        self.store()
        if not self.eye.isChecked():
            return
        report = self.host.rebuild(keep_camera=True)
        error = self.feature.error
        if error:
            plain = self.waiting()
            words = error.split(": ", 1)[-1] if plain else error
            self.status.setText(words[:1].upper() + words[1:])
            self.status.setStyleSheet("color: %s;" % (
                C.text_dim if plain else C.error))
            self.ok_button.setEnabled(False)
        elif report.errors:
            self.status.setText(report.message)
            self.status.setStyleSheet("color: %s;" % C.warn)
            self.ok_button.setEnabled(True)
        else:
            said = self.feature.summary()
            self.status.setText("\u2713  " + signature(said) if said
                                else "")
            self.status.setStyleSheet("color: %s;" % C.ok)
            self.ok_button.setEnabled(True)
        self.again_button.setEnabled(self.ok_button.isEnabled())
        self._mark_solids()

    def _mark_solids(self) -> None:
        """The solids picked, lit in the view while they are being picked."""
        field = getattr(self, "_solids_field", None)
        if field is None:
            return
        shapes = []
        if not self._closed and field.isVisible() and field.picking:
            try:
                shapes = self.doc.solid_shapes(self.picked_solids(),
                                               self.feature.id)
            except Exception:
                shapes = []
        self.host.viewport.mark_solids(shapes)

    def commit(self) -> None:
        self.store()
        # closed before the last rebuild, so it draws the part as it now
        # is, not the preview once more over it, the dialog's OK drawing
        # the model twice; opened again if the feature failed
        self._closed = True
        self.host.rebuild(keep_camera=True)
        if self.feature.error:
            self._closed = False
            QtWidgets.QMessageBox.warning(self, "Feature failed",
                                          self.feature.error)
            self.host.rebuild(keep_camera=True)
            return
        if self.feature.check_wall:
            self.feature.check_wall = False
            self.host.rebuild(keep_camera=True)
        # the part is built and drawn as it is: the window need not again
        self.host._rebuilt_on_commit = True
        self.committed.emit(self.feature.id)
        self.close()

    def cancel(self) -> None:
        self._closed = True
        self.doc.load_dict(json.loads(self._snapshot))
        if not self._was_modified:
            self.doc.modified = False
        self.host.rebuild(keep_camera=True)
        self.cancelled.emit()
        # after everything that builds the part again, which can keep a
        # step of its own
        undostep.back(self.doc, self._before)
        self.close()

    def closeEvent(self, event: QtGui.QCloseEvent) -> None:
        if not self._closed:
            self._gone = False
            self.cancel()
            if not self._gone:
                # closed from outside (another document, the window's
                # cross): Qt passes over a close asked for during a close,
                # so what tidies up after a dialog is run here
                self.closeEvent(event)
            return
        self._gone = True
        if getattr(self, "_solids_field", None) is not None:
            self.host.viewport.mark_solids([])
        self.host.dialog_finished(self)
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

    # -- helpers ------------------------------------------------------------

    def expression(self, value: str, unit: str = "mm",
                   optional: Optional[str] = None) -> ExpressionEdit:
        # every parameter of the part, dimensions and feature values too
        view = (self.doc.parameter_view()
                if hasattr(self.doc, "parameter_view") else self.doc.params)
        w = ExpressionEdit(value, view, unit, optional=optional,
                           compact=True)
        self.bind(w)
        return w

    def profile_field(self) -> SelectionField:
        """The profile field, armed, with a likely profile already in it.

        Clicking regions in the view adds and drops them, any closed region
        of any sketch in sight.  A new feature starts with one already
        chosen, the newest sketch's only region, or a plate with the holes
        in it, which saves a click; with regions side by side, none, so a
        click always takes what it is on.
        """
        self.profiles = SelectionField("Select profiles")
        self.profiles.pick_toggled.connect(self._toggle_profile_pick)
        self.profiles.cleared.connect(self._clear_profiles)
        self.profiles.set_count(len(self.feature.profiles), "profile")
        # armed as soon as the dialog opens: picking profiles is the first
        # thing you do, so it should not need a click to switch on. It stays
        # a toggle because later extent options need the viewport for their
        # own picking.
        QtCore.QTimer.singleShot(0, self._arm_profiles)
        return self.profiles

    def _arm_profiles(self) -> None:
        if self._closed:
            return
        self.profiles.set_picking(True)
        self._propose_profile()

    def _propose_profile(self) -> None:
        """Start a new feature off on the profile it most likely wants."""
        if not self.is_new or len(self.feature.profiles):
            return
        finder = getattr(self.host, "available_regions", None)
        if finder is None:
            return
        try:
            regions = finder()
        except Exception:
            return
        if not regions:
            return
        wanted = getattr(self.feature, "sketch_id", 0)
        own = [r for r in regions if r["sketch_id"] == wanted]
        if not own:
            # otherwise the newest sketch there is a region of
            newest = max(regions,
                         key=lambda r: self.doc.index_of(r["sketch_id"]))
            own = [r for r in regions
                   if r["sketch_id"] == newest["sketch_id"]]
        if core_prefs.prefs().outlines_all:
            self._propose_outlines(own)
            return
        best = max(own, key=lambda r: r.get("area", 0.0))
        if not all(r is best or _in_hole_of(r, best) for r in own):
            # Regions side by side: nothing is taken for you, as in
            # Inventor.  Taking the biggest meant that clicking both halves
            # of a rectangle split by a line dropped the half already taken,
            # and only the other was extruded - whichever half happened to
            # be the bigger, which is why it came and went (GitHub #55).
            # A plate and the holes in it still get the plate.
            return
        self.on_profile_clicked(best["sketch_id"], best["centre"])

    def _propose_outlines(self, own) -> None:
        """Every closed outline, less the holes in it: a setting, off as
        it comes.  Regions side by side, parted by a line: nothing is
        taken for you here either (GitHub #55)."""
        try:
            wanted = kernel.outline_regions(own, own[0]["sketch"])
        except Exception:                               # noqa: BLE001
            return
        profiles = self.feature.profiles
        for region in wanted:
            profiles.add(region["sketch_id"], region["centre"])
        # two so near that the click of one is the click of the other
        if len(profiles) != len(wanted) or any(
                profiles.contains(r["sketch_id"], r["centre"])
                for r in own if not any(r is w for w in wanted)):
            self._clear_profiles()
            return
        if wanted:
            self.profiles.set_count(len(profiles), "profile")
            self.host.refresh_profile_overlay()
            self.preview()
            self._profile_in()

    def _profile_in(self) -> None:
        """A profile was taken, by a click or for you: what comes next."""

    def _toggle_profile_pick(self, on: bool) -> None:
        if on:
            for field in self._pick_fields:
                if field.picking:
                    field.blockSignals(True)
                    field.set_picking(False)
                    field.blockSignals(False)
        self.host.set_profile_pick(self if on else None)

    def _clear_profiles(self) -> None:
        from ..core.features import ProfileSelection

        self.feature.profiles = ProfileSelection()
        self.profiles.set_count(0, "profile")
        self.host.refresh_profile_overlay()
        self.preview()

    def on_profile_clicked(self, sketch_id: int, centre) -> None:
        """One region was clicked in the viewport - toggle it."""
        self.feature.profiles.toggle(sketch_id, centre)
        self.profiles.set_count(len(self.feature.profiles), "profile")
        self.host.refresh_profile_overlay()
        self.preview()

    def showEvent(self, event):
        super().showEvent(event)
        # keep the viewport ready for picks rather than stealing focus
        if getattr(self, "profiles", None) is not None:
            self.host.viewport.setFocus()

    def wants_profiles(self) -> bool:
        return getattr(self, "profiles", None) is not None \
            and self.profiles.picking

    # -- the Output row ----------------------------------------------------

    def makes_first_solid(self) -> bool:
        """True when this feature would put the part's first solid in it."""
        index = self.doc.index_of(self.feature.id)
        for i, other in enumerate(self.doc.features):
            if i >= index or other.suppressed:
                continue
            if isinstance(other, SOLID_MAKERS):
                return False
        # a sheet's face, a contour flange or a plugin's step makes one too:
        # what the last rebuild had just before this step says so
        before = getattr(self.doc, "_state_before", lambda _id: None)(
            self.feature.id)
        return before is None or not before.bodies

    def boolean_row(self) -> None:
        """Inventor's Output row: how this solid meets the ones already there.

        An empty part is not asked, because there is no question to answer -
        nothing to join to, cut from or intersect with.  It gets the body
        name instead, which is the only decision left.
        """
        if self.makes_first_solid():
            self.operation = None
            self.body_name = QtWidgets.QLineEdit(
                self.feature.body_name or "Solid1")
            self.body_name.setToolTip(
                "What to call this solid. A part can hold several.")
            self.bind(self.body_name)
            self.form.add("Body Name", self.body_name)
            self._surface_row()
            return

        self.body_name = None
        self.operation = SegmentedControl(OP_OPTIONS)
        self.bind(self.operation)
        self.form.add("Boolean", self.operation)
        self._surface_row()
        self.solids_row()
        self.operation.changed.connect(lambda _k: self._sync_solids())

    def _surface_row(self) -> None:
        """A sweep can leave its ends open and make a surface."""
        self.surface = None
        if not isinstance(self.feature, SWEEPS):
            return
        self.surface = QtWidgets.QCheckBox("Surface")
        self.surface.setToolTip("Make a surface of its sides, with no ends. "
                                "An open line will do for a profile")
        self.surface.setChecked(self.feature.operation == SURFACE)
        self.surface.toggled.connect(lambda _on: self._surface_shown())
        self.bind(self.surface)
        self.form.add("", self.surface)

    def _surface_shown(self) -> None:
        if self.operation is not None:
            self.operation.setEnabled(not self.surface.isChecked())
        if self.body_name is not None:
            self.body_name.setEnabled(not self.surface.isChecked())

    def _open_sketch(self) -> int:
        """The newest sketch before this step that holds an open line."""
        found = 0
        end = self.doc.index_of(self.feature.id)
        for f in self.doc.sketch_features():
            if f.suppressed or 0 <= end < self.doc.index_of(f.id):
                continue
            try:
                if not kernel.sketch_regions(f.sketch) and \
                        kernel.open_chain_wire(f.sketch) is not None:
                    found = f.id
            except kernel.KernelError:
                continue
        return found

    def solids_row(self) -> None:
        """Which solids it works on, when the part has more than one.

        Nothing ticked means the one its material meets, which is right
        nearly every time; tick the ones meant when it is not, a cut
        through two solids at once, or a join that fuses several.
        """
        names = (self.doc.bodies_before(self.feature.id)
                 if hasattr(self.doc, "bodies_before") else [])
        names += [n for n in self.feature.solids if n not in names]
        self.solids = None
        self._picked_solids = list(self.feature.solids)
        if len(names) < 2:
            return
        self.solids = self.solids_picker(self.feature.solids)
        self.solids.needed = False
        self.solids.words_changed()
        self.solids.setToolTip(
            "The solids this works on, picked by a face or in the tree. "
            "None picked: the one it meets. A join fuses the new material "
            "and every picked solid into one.")
        self.form.add("Solids", self.solids)

    def _sync_solids(self) -> None:
        if getattr(self, "solids", None) is None:
            return
        operation = (self.operation.value()
                     if getattr(self, "operation", None) is not None
                     else NEW_BODY)
        self.form.set_visible(self.solids, operation != NEW_BODY)

    def picked_solids(self) -> List[str]:
        return list(getattr(self, "_picked_solids", self.feature.solids))

    def load_boolean(self) -> None:
        if getattr(self, "surface", None) is not None:
            self.surface.setChecked(self.feature.operation == SURFACE)
            self._surface_shown()
        if getattr(self, "operation", None) is not None:
            self.operation.set_value(
                JOIN if self.feature.operation == SURFACE
                else self.feature.operation)
        elif getattr(self, "body_name", None) is not None:
            self.body_name.setText(self.feature.body_name or "Solid1")
        self._sync_solids()

    def store_boolean(self) -> None:
        if getattr(self, "operation", None) is not None:
            self.feature.operation = self.operation.value()
        elif getattr(self, "body_name", None) is not None:
            self.feature.body_name = self.body_name.text().strip()
        if getattr(self, "surface", None) is not None:
            if self.surface.isChecked():
                self.feature.operation = SURFACE
                self.feature.body_name = ""
                if isinstance(self.feature, (ExtrudeFeature,
                                             RevolveFeature)) \
                        and not self.feature.profiles:
                    self.feature.sketch_id = self._open_sketch()
            elif self.feature.operation == SURFACE:
                self.feature.operation = JOIN
        self.feature.solids = (self.picked_solids() if self.feature.operation
                               not in (NEW_BODY, SURFACE) else [])

    def sketch_combo(self, current: int) -> QtWidgets.QComboBox:
        combo = QtWidgets.QComboBox()
        index = self.doc.index_of(self.feature.id)
        for f in self.doc.sketch_features():
            if self.doc.index_of(f.id) < index:
                combo.addItem(icons.icon("sketch", 15), f.name, f.id)
        pos = combo.findData(current)
        if pos >= 0:
            combo.setCurrentIndex(pos)
        self.bind(combo)
        return combo

    def earlier(self, cls) -> List[Feature]:
        """Features of a kind that come before this one in the tree."""
        index = self.doc.index_of(self.feature.id)
        return [f for f in self.doc.features
                if isinstance(f, cls) and self.doc.index_of(f.id) < index]

    def earlier_axes(self) -> List[str]:
        """Every work axis made before this one, a UCS's own included."""
        return ([a.name for a in self.earlier(WorkAxisFeature)]
                + [u.member(k) for u in self.earlier(UCSFeature)
                   for k, _label in UCS_AXES])

    def earlier_planes(self) -> List[str]:
        return ([p.name for p in self.earlier(WorkPlaneFeature)]
                + [u.member(k) for u in self.earlier(UCSFeature)
                   for k, _label in UCS_PLANES])

    def axis_combo(self) -> QtWidgets.QComboBox:
        """The origin axes, then every work axis made before this feature."""
        combo = QtWidgets.QComboBox()
        for name in ("X", "Y", "Z"):
            combo.addItem(icons.icon("axis", 15), "%s Axis" % name, name)
        for axis in self.earlier_axes():
            combo.addItem(icons.icon("axis", 15), axis, axis)
        return combo

    def plane_combo(self, current: str) -> QtWidgets.QComboBox:
        combo = QtWidgets.QComboBox()
        for name in ("XY", "XZ", "YZ"):
            combo.addItem(icons.icon("plane", 15), "%s Plane" % name, name)
        # and the work planes made before this feature, which it can use
        for plane in self.earlier_planes():
            combo.addItem(icons.icon("plane", 15), plane, plane)
        pos = combo.findData(current)
        if pos >= 0:
            combo.setCurrentIndex(pos)
        self.bind(combo)
        return combo

    @staticmethod
    def checked_features(widget: QtWidgets.QListWidget) -> List[int]:
        out = []
        for i in range(widget.count()):
            item = widget.item(i)
            if item.checkState() == QtCore.Qt.Checked:
                out.append(int(item.data(QtCore.Qt.UserRole)))
        return out


# ==========================================================================


def _length_value(mm: float) -> str:
    """A dragged length as the field stores it: millimetres, to the
    hundredth, without trailing zeros."""
    return ("%.2f" % mm).rstrip("0").rstrip(".")


class ExtrudeDialog(FeatureDialog):
    EXTRA = ("extend_face", "next_others", "match_row", "match_shape",
             "thin", "thickness",
             "thin_side", "taper", "taper2", "fit")
    LAYOUT = (
        ("Input Geometry", (("Profiles", "profiles"),
                            ("From", "from_row"))),
        ("Output", (("Boolean", "operation"), ("Body Name", "body_name"),
                    ("Solids", "solids"))),
        ("Behavior", (("Direction", "direction"),
                      ("Distance A", "extent_row"),
                      ("Distance B", "distance2"), (None, "extend_face"),
                      (None, "next_others"))),
        ("Advanced Properties", (("Taper A", "taper"), ("Taper B", "taper2"),
                                 (None, "match_row"), (None, "thin"),
                                 (None, "thickness"), (None, "thin_side"),
                                 (None, "fit"))),
    )

    def __init__(self, host, feature, is_new, snapshot=None):
        self._handle_drawn = []
        self._handle_axis = None        # (centre, direction, factor)
        self._handle_dragging = False
        self._handle_pending = False
        super().__init__(host, feature, "Extrude", "extrude", is_new, snapshot)
        viewport = getattr(host, "viewport", None)
        if viewport is not None:
            viewport.drag_handle = self._handle_hit
            viewport.handle_drag_started.connect(self._handle_started)
            viewport.axis_drag_moved.connect(self._handle_moved)
            viewport.axis_drag_finished.connect(self._handle_finished)
            # the arrow stays the same size on screen, zoomed in or out
            viewport.span_changed.connect(self._draw_handle)

    # -- the arrow in the view ------------------------------------------------
    #
    # Inventor puts an arrow on the end of the extrusion that drags the
    # distance up and down, rather than it always having to be typed.  It
    # stands on the middle of the profile, moved out along the direction by
    # the distance, and a press on it pulls it along that line; the
    # distance follows, written back into the field, and the preview
    # follows that.

    HANDLE_PICK = 12            # how near the arrow a press grabs it, pixels

    def _handle_geometry(self):
        """(centre, direction, factor) for the arrow, or None for none.

        ``factor`` turns a distance along the line into the extrude's
        distance: 1, or 2 for a symmetric one, whose end is half way out.
        """
        if (self.extent.currentData() != "distance"
                or self.direction.value() == "asymmetric"
                or self.from_end.is_set() or self.match.isChecked()):
            return None
        centres, normal = [], None
        for sketch_id, u, v in self.feature.profiles:
            owner = self.doc.feature(sketch_id)
            sketch = getattr(owner, "sketch", None)
            if sketch is None:
                continue
            centres.append(sketch.plane.to_3d(u, v))
            if normal is None:
                normal = sketch.plane.normal
        if not centres or normal is None:
            return None
        centre = tuple(sum(c[i] for c in centres) / len(centres)
                       for i in range(3))
        direction = self.direction.value()
        sign = -1.0 if direction == "flipped" else 1.0
        factor = 2.0 if direction == "symmetric" else 1.0
        return centre, tuple(sign * n for n in normal), factor

    def _handle_tip(self):
        axis = self._handle_geometry()
        if axis is None:
            return None, None
        centre, direction, factor = axis
        reach = self.distance.value() / factor
        return axis, tuple(centre[i] + direction[i] * reach for i in range(3))

    def _draw_handle(self) -> None:
        viewport = getattr(self.host, "viewport", None)
        if viewport is None:
            return
        viewport.remove_drawn(self._handle_drawn)
        self._handle_drawn = []
        if self._closed:
            return
        axis, tip = self._handle_tip()
        self._handle_axis = axis
        if axis is None:
            viewport.redraw()
            return
        with viewport.collecting() as drawn:
            viewport.draw_arrow(tip, axis[1], C.annotation, preview=False,
                                width=2.5)
            label = unitlib.length_text(self.distance.value(),
                                        self.distance.doc_unit)
            length = max(2.0, viewport.view_span() * 0.11)
            beside = tuple(tip[i] + axis[1][i] * length * 1.15
                           for i in range(3))
            viewport.draw_text(label, beside, C.annotation, 16.0)
        viewport.over_all(drawn)
        self._handle_drawn = drawn
        viewport.redraw()

    def _handle_hit(self, x: int, y: int):
        """Whether a press at (x, y) is on the arrow; its axis if so."""
        if self._closed or self._handle_axis is None:
            return None
        viewport = self.host.viewport
        axis, tip = self._handle_tip()
        if axis is None:
            return None
        length = max(2.0, viewport.view_span() * 0.11)
        end = tuple(tip[i] + axis[1][i] * length for i in range(3))
        ax, ay = viewport.project(tip)
        bx, by = viewport.project(end)
        dx, dy = bx - ax, by - ay
        span = dx * dx + dy * dy
        t = 0.0 if span == 0 else max(0.0, min(1.0, (
            (x - ax) * dx + (y - ay) * dy) / span))
        px, py = ax + t * dx, ay + t * dy
        if (x - px) ** 2 + (y - py) ** 2 > self.HANDLE_PICK ** 2:
            return None
        return axis[0], axis[1]

    def _handle_started(self, along: float) -> None:
        if self._closed or self._handle_axis is None:
            return
        # Measured along the line as it was when grabbed, all the way: the
        # arrow keeps the spot it was grabbed by under the cursor, rather
        # than its tip jumping there.
        factor = self._handle_axis[2]
        self._grab_offset = along - self.distance.value() / factor
        self._grab_direction = self.direction.value()
        self._grab_operation = (self.operation.value()
                                if self.operation is not None else None)
        # which way the part is does not change while it is pulled
        self._grab_side = self._material_side() \
            if self._grab_operation in (JOIN, CUT) else 0
        self._handle_dragging = True

    def _operation_for(self, direction: str) -> None:
        """The arrow pulled through the sketch: into the part it cuts, out
        of it it joins, as Inventor does by itself.  Pulled back to the
        side it was grabbed on, it is again what it was there."""
        if not self._grab_side:
            return                  # no part, or part on both sides
        if direction == self._grab_direction:
            wanted = self._grab_operation
        else:
            inward = "default" if self._grab_side > 0 else "flipped"
            wanted = CUT if direction == inward else JOIN
        if self.operation.value() == wanted:
            return
        self.operation.blockSignals(True)
        self.operation.set_value(wanted)
        self.operation.blockSignals(False)
        # the direction is the hand's: nothing is to turn it for the change
        self._aimed_for, self._turned = wanted, None

    def _handle_moved(self, along: float) -> None:
        if not self._handle_dragging or self._closed:
            return
        _centre, _direction, factor = self._handle_axis
        value = (along - self._grab_offset) * factor
        start = self._grab_direction
        if start != "symmetric":
            # pulled back through the sketch it goes the other way, as
            # Inventor's arrow does, and back again if pulled out again
            other = "default" if start == "flipped" else "flipped"
            wanted = start if value >= 0 else other
            if self.direction.value() != wanted:
                self.direction.blockSignals(True)
                self.direction.set_value(wanted)
                self.direction.blockSignals(False)
                self._operation_for(wanted)
                self._sync_enabled()
        value = max(0.01, abs(value))
        # the field shows it at once; the rebuild is batched below
        self.distance.blockSignals(True)
        self.distance.set_text(_length_value(value))
        self.distance.blockSignals(False)
        # one rebuild for however many moves arrive before it can run
        if not self._handle_pending:
            self._handle_pending = True
            QtCore.QTimer.singleShot(0, self._handle_catch_up)

    def _handle_catch_up(self) -> None:
        self._handle_pending = False
        if not self._closed:
            self.preview()

    def _handle_finished(self, along: float) -> None:
        if not self._handle_dragging:
            return
        self._handle_moved(along)
        self._handle_dragging = False

    def _drop_handle(self) -> None:
        viewport = getattr(self.host, "viewport", None)
        if viewport is None:
            return
        viewport.remove_drawn(self._handle_drawn)
        self._handle_drawn = []
        if viewport.drag_handle == self._handle_hit:
            viewport.drag_handle = None
        for signal, slot in ((viewport.handle_drag_started,
                              self._handle_started),
                             (viewport.axis_drag_moved, self._handle_moved),
                             (viewport.axis_drag_finished,
                              self._handle_finished),
                             (viewport.span_changed, self._draw_handle)):
            try:
                signal.disconnect(slot)
            except (RuntimeError, TypeError):
                pass
        viewport.redraw()

    def preview(self) -> None:
        if not (self._updating or self._closed):
            self._aim_at_material()
        super().preview()
        self._draw_handle()

    # -- which way a cut goes -------------------------------------------------

    _aimed_for = None           # the operation the direction was last set for
    _turned = None              # (direction before, direction put on) by a cut
    _opened_cut = False         # a new one that began as a cut, not aimed yet

    def _aim_at_material(self) -> None:
        """Cut or Intersect just chosen: turn it into the part, as Inventor
        does.  A sketch on a face points out of it, so a cut left going the
        way of the join before it removed nothing.  Join again turns it
        back, unless the direction was picked by hand since."""
        operation = (self.operation.value()
                     if self.operation is not None else None)
        was, self._aimed_for = self._aimed_for, operation
        if self._opened_cut and len(self.feature.profiles):
            # opened as a cut: the first profile is when it is known where
            # the material is
            self._opened_cut = False
            was = "join"
        if was is None or operation == was:
            return
        now = self.direction.value()
        if operation in (CUT, INTERSECT):
            if was in (CUT, INTERSECT) or now not in ("default", "flipped"):
                return
            side = self._material_side()
            wanted = {1: "default", -1: "flipped"}.get(side, now)
            if wanted != now:
                self._turned = (now, wanted)
                self.direction.set_value(wanted)
                self._sync_enabled()
        elif self._turned is not None:
            before, put = self._turned
            self._turned = None
            if now == put:
                self.direction.set_value(before)
                self._sync_enabled()

    def _material_side(self) -> int:
        """1 for the part's material ahead of the profiles, along their
        sketch's normal, -1 for behind, 0 for both, neither or unknown."""
        try:
            solids = self.doc.solid_shapes(
                self.picked_solids() or self.doc.bodies_before(
                    self.feature.id), self.feature.id)
        except Exception:
            return 0
        near, far = set(), set()
        for sketch_id, u, v in self.feature.profiles:
            sketch = getattr(self.doc.feature(sketch_id), "sketch", None)
            if sketch is None:
                continue
            at, normal = sketch.plane.to_3d(u, v), sketch.plane.normal
            for solid in solids:
                for sign in (1, -1):
                    if kernel.point_inside(solid, tuple(
                            at[i] + sign * 0.01 * normal[i]
                            for i in range(3))):
                        near.add(sign)
                    if kernel.ray_meets(solid, at, tuple(
                            sign * n for n in normal)):
                        far.add(sign)
        # what the sketch lies on says it; a sketch clear of the part goes
        # by where the part is
        for sides in (near, far):
            if sides:
                return sides.pop() if len(sides) == 1 else 0
        return 0

    def closeEvent(self, event: QtGui.QCloseEvent) -> None:
        if self._closed:
            self._drop_handle()
        super().closeEvent(event)

    # Direction is its own row of buttons, as in Inventor, rather than
    # Symmetric hiding among the extents and a Flip box at the bottom.
    DIRECTIONS = [
        ("default", "dir_default", "Default - away from the sketch, along "
                                   "its normal"),
        ("flipped", "dir_flipped", "Flipped - the other way, into the part"),
        ("symmetric", "dir_symmetric", "Symmetric - half the distance each "
                                       "side of the sketch"),
        ("asymmetric", "dir_asymmetric", "Asymmetric - a distance each way, "
                                         "each its own"),
    ]

    EXTENTS = [
        ("Distance", "distance",
         "A distance from the sketch, or from the face picked in From"),
        ("To Next", "to_next",
         "Up to the next face it meets: a join until it reaches the part, "
         "a cut through the material it starts in"),
        ("To", "to_plane",
         "Up to a face, a plane or a corner of the part. A tilted plane "
         "cuts the end on its slope."),
        ("Between", "from_to",
         "Between two faces or planes: From, and the one it runs to"),
        ("Through All", "through_all",
         "Right through everything, the way Direction points"),
    ]

    def build(self):
        from .cadform import option_button
        if self.doc.wall_dependents(self.feature):
            warning = QtWidgets.QLabel(
                "OK rebuilds this wall or fit. Check the edges and faces picked in later steps.")
            warning.setWordWrap(True)
            self.layout().insertWidget(1, warning)
        # Inventor's order: what to extrude, how, what it does, the rest
        self.form.add_section("Input Geometry")
        self.form.add("Profiles", self.profile_field())
        # From: where it starts, when not on the sketch itself
        self.from_end = EndField(self, self.feature.from_plane,
                                 blank="Sketch plane", curved=False)
        self.from_end.changed.connect(self.preview)
        self.from_end.setToolTip(
            "Where it starts: the sketch, or a flat face or a plane. "
            "Between runs from this to the one it runs to.")
        # Inventor's Between, beside From: from there to another face
        self.between = option_button("pp_between", "Between")
        self.from_row = QtWidgets.QWidget()
        line = QtWidgets.QHBoxLayout(self.from_row)
        line.setContentsMargins(0, 0, 0, 0)
        line.setSpacing(4)
        line.addWidget(self.from_end, 1)
        line.addWidget(self.between)
        self.form.add("From", self.from_row)

        self.form.add_section("Behavior")
        self.direction = SegmentedControl(self.DIRECTIONS)
        self.bind(self.direction)
        self.form.add("Direction", self.direction)

        # the extent is picked beside the distance it qualifies, the way
        # Inventor's Distance A carries its own drop down
        self.extent = QtWidgets.QComboBox()
        for text, key, tip in self.EXTENTS:
            self.extent.addItem(text, key)
            self.extent.setItemData(self.extent.count() - 1, tip,
                                    QtCore.Qt.ToolTipRole)
        self.extent.setToolTip(
            "How far it goes: a distance, to the next face, up to a face, "
            "a plane or a point, between two, or right through everything")
        self.bind(self.extent)

        self.distance = self.expression(self.feature.distance)

        self.to_end = EndField(self, self.feature.to_plane, points=True)
        self.to_end.changed.connect(self.preview)
        # the list of planes, as it always was
        self.to_plane = self.to_end.combo
        self.to_plane.setToolTip(
            "The datum or work plane the extrude runs up to. A tilted one "
            "cuts the end on its slope.")

        extents = QtWidgets.QWidget()
        row = QtWidgets.QHBoxLayout(extents)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(6)
        row.addWidget(self.distance, 1)
        row.addWidget(self.to_end, 1)
        # Inventor's three buttons after the distance: one pressed takes
        # its place, pressed again it is a distance.  The list they work is
        # kept, unseen: it is what the rest of this reads
        self.extent.setParent(self)
        self.extent.hide()
        self.extent_buttons = {}
        for key, sign, tip in (("through_all", "pp_through", "Through All"),
                               ("to_plane", "pp_to", "To"),
                               ("to_next", "pp_next", "To Next")):
            button = option_button(sign, tip)
            button.setToolTip("%s: %s" % (tip, next(
                words for _t, k, words in self.EXTENTS if k == key)))
            button.clicked.connect(lambda on, k=key: self._extent_pressed(
                k if on else "distance"))
            self.extent_buttons[key] = button
            row.addWidget(button)
        self.between.clicked.connect(lambda on: self._extent_pressed(
            "from_to" if on else "distance"))
        self.extent_row = extents
        self.form.add("Distance A", extents)

        self.distance2 = self.expression(self.feature.distance2)
        self.distance2.setToolTip("How far it goes the other way")
        self.form.add("Distance B", self.distance2)

        self.extend_face = QtWidgets.QCheckBox("Extend Face")
        self.extend_face.setToolTip(
            "A picked face that stops short of the profile runs on past its "
            "edges, the whole of its surface")
        self.bind(self.extend_face)
        self.form.add("", self.extend_face)

        # editing in place, To Next may stop at the parts round this one
        # as well as at the part itself (GitHub #49)
        self.next_others = QtWidgets.QCheckBox("Stop at Other Parts")
        self.next_others.setToolTip(
            "To Next stops at whatever it meets first: this part, or a part "
            "around it in the assembly.  It follows those parts when they "
            "move or change.")
        self.bind(self.next_others)
        self.form.add("", self.next_others)

        self.form.add_section("Output")
        self.boolean_row()
        self._open_sketch = self._find_open_sketch()
        self._sketch_id = self.feature.sketch_id
        self._whole_wall = (not self.is_new and self.feature.thin
                            and self._sketch_id and not len(self.feature.profiles))
        self.match = QtWidgets.QCheckBox("Match Shape")
        self.match.setToolTip(
            "The sketch's open profile, its ends run on to the part: a cut "
            "takes everything on its side, a join fills what it closes in")
        self.match_side = QtWidgets.QToolButton()
        self.match_side.setIcon(icons.icon("dir_flipped", 18))
        self.match_side.setCheckable(True)
        self.match_side.setFixedSize(30, 26)
        self.match_side.setToolTip("The other side of the profile")
        match = QtWidgets.QWidget()
        line = QtWidgets.QHBoxLayout(match)
        line.setContentsMargins(0, 0, 0, 0)
        line.setSpacing(6)
        line.addWidget(self.match)
        line.addWidget(self.match_side)
        line.addStretch(1)
        self.match_row = match
        self.form.add("", match)
        self.match.toggled.connect(lambda _on: (self._sync_enabled(),
                                                self.preview()))
        self.match_side.toggled.connect(lambda _on: self.preview())

        # Thin: a wall along the profile instead of the profile filled in;
        # with no region picked, the sketch's open profile gets the wall
        self.thin = QtWidgets.QCheckBox("Thin")
        self.thin.setToolTip(
            "A wall of the given thickness along the profile's edges, "
            "instead of the profile filled in. An open profile works too.")
        self.form.add("", self.thin)
        self.thickness = self.expression(self.feature.thickness)
        self.thickness.setToolTip("How thick the wall is")
        self.form.add("Thickness", self.thickness)
        self.thin_side = QtWidgets.QComboBox()
        self.thin_side.addItem("One side (inside)", "one")
        self.thin_side.addItem("Other side (outside)", "other")
        self.thin_side.addItem("Both sides, half each", "middle")
        self.thin_side.setToolTip(
            "Which side of the profile the wall goes: inside a closed "
            "profile, or outside it, or straddling the line")
        self.form.add("Wall side", self.thin_side)
        self.thin.toggled.connect(lambda _on: (self._sync_enabled(),
                                               self.preview()))
        self.thin_side.currentIndexChanged.connect(
            lambda _i: self.preview())

        self.form.add_section("Advanced")
        self.taper = self.expression(self.feature.taper, "deg")
        self.form.add("Taper", self.taper)
        self.taper2 = self.expression(self.feature.taper2, "deg")
        self.taper2.setToolTip("The other way's own taper")
        self.form.add("Taper B", self.taper2)
        self.fit = self.expression(self.feature.fit)
        self.fit.setToolTip(
            "A fitting clearance: a cut's profile grows by it, a join's "
            "shrinks, so a tab and its slot drawn to the same sketch fit "
            "together. 0.1 to 0.3 for a print, 0 for drawn size")
        self.form.add("Fit", self.fit)

        self.extent.currentIndexChanged.connect(
            lambda _=0: self._sync_enabled())
        self.direction.changed.connect(lambda _k: self._sync_enabled())
        self.direction.changed.connect(
            lambda _k: setattr(self, "_turned", None))

    def _find_open_sketch(self) -> int:
        """The sketch Match Shape would use: the picked profiles' own, if
        it has an open profile, else the newest before this one that has;
        0 for none."""
        index = self.doc.index_of(self.feature.id)
        sketches = [f for f in self.doc.sketch_features()
                    if self.doc.index_of(f.id) < index]
        own = set(self.feature.profiles.sketch_ids())
        if self.feature.match_shape and self.feature.sketch_id:
            own.add(self.feature.sketch_id)
        ordered = ([f for f in sketches if f.id in own]
                   + sorted((f for f in sketches if f.id not in own),
                            key=lambda f: -self.doc.index_of(f.id)))
        for owner in ordered:
            sketch = getattr(owner, "sketch", None)
            try:
                if sketch is not None and kernel.open_chain_wire(sketch):
                    return owner.id
            except Exception:
                continue
        return 0

    def _extent_pressed(self, mode: str) -> None:
        self.extent.setCurrentIndex(self.extent.findData(mode))
        # the face it runs to is what is wanted next
        if mode in ("to_plane", "from_to") and not self.to_end.is_set():
            self.to_end.pick.set_picking(True)

    def _sync_enabled(self):
        mode = self.extent.currentData()
        for key, button in self.extent_buttons.items():
            button.setChecked(key == mode)
        self.between.setChecked(mode == "from_to")
        direction = self.direction.value()
        ending = mode in ("to_plane", "from_to")
        self.distance.setVisible(not ending)
        self.distance.setEnabled(mode == "distance")
        self.to_end.setVisible(ending)
        self.form.set_visible(self.extend_face, ending)
        self.form.set_visible(self.next_others, mode == "to_next" and bool(
            getattr(self.host, "in_place", None)))
        # Distance, To Next and Through All go one way or the other;
        # Distance and Through All can go both, and Distance each its own.
        # A face or a plane decides the way for itself.
        steerable = mode in ("distance", "to_next", "through_all")
        self.direction.setEnabled(steerable)
        ways = {"distance": ("symmetric", "asymmetric"),
                "through_all": ("symmetric",)}.get(mode, ())
        for key in ("symmetric", "asymmetric"):
            self.direction._buttons[key].setEnabled(key in ways)
        if steerable and direction not in ("default", "flipped") + ways:
            self.direction.set_value("default")
            direction = "default"
        self.direction.setToolTip(
            "" if steerable else
            "The face or plane decides which way it runs")
        asymmetric = mode == "distance" and direction == "asymmetric"
        self.form.set_visible(self.distance2, asymmetric)
        self.form.set_visible(self.taper2, asymmetric)
        # From is where a plain distance starts, or the first of the two
        # it runs between
        self.form.set_visible(self.from_row, mode == "from_to" or (
            mode == "distance" and direction in ("default", "flipped")))
        self.form.set_label(self.extent_row, "To" if ending else
                            "Distance A")
        # what runs between two faces has no sketch for a taper to start on
        self.taper.setEnabled(mode != "from_to")
        thin = self.thin.isChecked()
        self.form.set_visible(self.match_row,
                              bool(self._open_sketch) and not thin)
        self.match_side.setEnabled(self.match.isChecked())
        self.form.set_visible(self.thickness, thin)
        self.form.set_visible(self.thin_side, thin)
        if getattr(self, "profiles", None) is not None:
            self.profiles.setEnabled(not self.match.isChecked() or thin)

    def load(self):
        self.load_boolean()
        extent = self.feature.extent
        if extent in ("symmetric", "asymmetric"):
            # files keep these as extents; here they are directions
            self.direction.set_value(extent)
            extent = "distance"
        elif (extent == "through_all" and not self.feature.one_way
              and not self.is_new):
            # from when it always ran both ways
            self.direction.set_value("symmetric")
        else:
            self.direction.set_value(
                "flipped" if self.feature.reversed else "default")
        pos = self.extent.findData(extent)
        self.extent.setCurrentIndex(max(0, pos))
        self.distance.set_text(self.feature.distance)
        self.distance2.set_text(self.feature.distance2)
        # in an older file a taper these did not use may still be there
        flat = not self.feature.tapers and (
            self.feature.extent in ("through_all", "to_next")
            or self.feature.extent == "to_plane" and (
                bool(self.feature.to_plane) or self.feature.extend_face))
        self.taper.set_text("0" if flat else self.feature.taper)
        self._old_taper = (self.feature.taper
                           if not self.feature.tapers
                           and self.feature.extent == "symmetric" else None)
        self.taper2.set_text(self.feature.taper2)
        self.fit.set_text(self.feature.fit)
        self.to_end.set_value(self.feature.to_plane, self.feature.to_ref)
        self.from_end.set_value(self.feature.from_plane,
                                self.feature.from_ref)
        self.extend_face.setChecked(self.feature.extend_face)
        # on by itself for a new extrusion made in place, as one would
        # expect "the next thing" to mean there; an old one keeps its own
        self.next_others.setChecked(self.feature.next_others or (
            self.is_new and bool(getattr(self.host, "in_place", None))))
        self.match.setChecked(self.feature.match_shape
                              and bool(self._open_sketch))
        self.match_side.setChecked(self.feature.match_flip)
        self.thin.setChecked(self.feature.thin)
        self.thickness.set_text(self.feature.thickness)
        self.thin_side.setCurrentIndex(
            max(0, self.thin_side.findData(self.feature.thin_side)))
        self._sync_enabled()
        self._aimed_for = (self.operation.value()
                           if self.operation is not None else None)
        self._opened_cut = (self.is_new
                            and self._aimed_for in (CUT, INTERSECT))

    def store(self):
        self.doc.upgrade_wall(self.feature)
        self.store_boolean()
        mode = self.extent.currentData()
        direction = self.direction.value()
        # Symmetric and Asymmetric are stored as extents and Flipped as
        # reversed, as files always had them
        if mode == "distance" and direction in ("symmetric", "asymmetric"):
            self.feature.extent = direction
            self.feature.reversed = False
        else:
            self.feature.extent = mode
            self.feature.reversed = direction == "flipped"
        self.feature.one_way = (mode == "through_all"
                                and direction != "symmetric")
        self.feature.distance = self.distance.text()
        self.feature.distance2 = self.distance2.text()
        self.feature.to_plane = self.to_end.name
        self.feature.to_ref = self.to_end.ref
        self.feature.from_plane = self.from_end.name
        self.feature.from_ref = self.from_end.ref
        self.feature.extend_face = self.extend_face.isChecked()
        others = (mode == "to_next" and self.next_others.isChecked()
                  and bool(getattr(self.host, "in_place", None)))
        if others and not self.feature.next_others:
            self.feature.next_others = True
            collect = getattr(self.host, "collect_next_obstacles", None)
            if collect is not None:
                collect(self.feature)
        elif not others and self.feature.next_others \
                and getattr(self.host, "in_place", None):
            self.feature.next_others = False
            self.feature.set_next_obstacles(None)
        self.feature.taper = self.taper.text()
        # an older symmetric one leans one way all along: kept so until its
        # taper is touched
        self.feature.tapers = not (
            self._old_taper is not None
            and self.feature.extent == "symmetric"
            and self.feature.taper == self._old_taper)
        self.feature.taper2 = self.taper2.text()
        self.feature.fit = self.fit.text()
        thin = self.thin.isChecked()
        matching = (self.match.isChecked() and bool(self._open_sketch)
                    and not thin)
        self.feature.match_shape = matching
        self.feature.match_flip = self.match_side.isChecked()
        self.feature.thin = thin
        self.feature.thickness = self.thickness.text()
        self.feature.thin_side = self.thin_side.currentData()
        # A saved wall can use a whole closed sketch without region picks.
        # Editing it must not substitute a different, open sketch or zero.
        open_thin = thin and not len(self.feature.profiles) and not self._whole_wall
        self.feature.sketch_id = (self._open_sketch if matching or open_thin
                                  else self._sketch_id)


class RevolveDialog(FeatureDialog):
    LAYOUT = (
        ("Input Geometry", (("Profiles", "profiles"), ("Axis", "axis_pick"),
                            (" ", "axis"))),
        ("Output", (("Boolean", "operation"), ("Body Name", "body_name"),
                    ("Solids", "solids"))),
        ("Behavior", (("Direction", "direction"),
                      ("Angle A", "angle_row"), ("Angle B", "angle2"),
                      (None, "extend_face"))),
    )
    DIRECTIONS = [
        ("default", "dir_default", "Default"),
        ("flipped", "dir_flipped", "Flipped - the other way round")]
    BOTH_WAYS = [
        ("symmetric", "dir_symmetric",
         "Symmetric - half the angle each side of the sketch"),
        ("asymmetric", "dir_asymmetric",
         "Asymmetric - an angle each way, each its own")]

    def __init__(self, host, feature, is_new, snapshot=None):
        super().__init__(host, feature, "Revolve", "revolve", is_new, snapshot)

    def build(self):
        self.form.add("Profiles", self.profile_field())

        self.boolean_row()

        self.form.add_separator()

        self.axis = QtWidgets.QComboBox()
        self.axis.addItem("Sketch X axis", "X")
        self.axis.addItem("Sketch Y axis", "Y")
        # the part's own axes and every work axis made before this feature
        for name in ("X", "Y", "Z"):
            self.axis.addItem(icons.icon("axis", 15), "%s Axis" % name,
                              AXIS_PREFIX + name)
        for axis in self.earlier_axes():
            self.axis.addItem(icons.icon("axis", 15), axis,
                              AXIS_PREFIX + axis)
        self.bind(self.axis)
        self.form.add("Axis", self.axis)
        # or a line of the profile's own sketch, clicked in the view, as
        # Inventor takes it: a centre line drawn for the purpose
        self.axis_pick = SelectionField("Select axis")
        self.axis_pick.setToolTip("Click a line of the profile's sketch to "
                                  "revolve around it")
        self.axis_pick.pick_toggled.connect(self._axis_pick_toggled)
        self.form.add("", self.axis_pick)
        self._axis_eaten = False
        self.host.viewport.installEventFilter(self)

        from .cadform import option_button
        self.angle = self.expression(self.feature.angle, "deg")
        # Inventor's Full, beside the angle: all the way round, and what
        # was typed kept for when it is pressed again
        self.full = option_button("pp_full", "Full: all the way round")
        self.full.toggled.connect(self._full_toggled)
        self.angle_row = QtWidgets.QWidget()
        line = QtWidgets.QHBoxLayout(self.angle_row)
        line.setContentsMargins(0, 0, 0, 0)
        line.setSpacing(4)
        line.addWidget(self.angle, 1)
        line.addWidget(self.full)
        self.end_buttons = {}
        if self.BOTH_WAYS:          # a coil, which has them not, has no ends
            self._build_ends(line, option_button)
        self.form.add("Angle A", self.angle_row)

        self.angle2 = self.expression(self.feature.angle2, "deg")
        self.form.add("Angle B", self.angle2)
        self.direction = SegmentedControl(self.DIRECTIONS + self.BOTH_WAYS)
        self.bind(self.direction)
        self.direction.changed.connect(self._way_changed)
        self.form.add("Direction", self.direction)

    def _build_ends(self, line, option_button) -> None:
        """Inventor's To and To Next, beside Full: one pressed takes the
        angle's place, pressed again it is an angle."""
        self.to_end = EndField(self, self.feature.to_plane, blank="Select")
        self.to_end.changed.connect(self.preview)
        line.insertWidget(1, self.to_end, 1)
        for key, sign, tip in (
                ("to", "pp_to", "To: round to a face or a plane"),
                ("to_next", "pp_next",
                 "To Next: round to the next face it meets")):
            button = option_button(sign, tip)
            button.clicked.connect(lambda on, k=key: self._end_pressed(
                k if on else ""))
            self.end_buttons[key] = button
            line.addWidget(button)
        self.extend_face = QtWidgets.QCheckBox("Extend Face")
        self.extend_face.setToolTip(
            "A picked face that stops short of the profile runs on past its "
            "edges, the whole of its surface")
        self.bind(self.extend_face)
        self.form.add("", self.extend_face)

    def _end(self) -> str:
        return next((k for k, b in self.end_buttons.items()
                     if b.isChecked()), "")

    def _end_pressed(self, end: str) -> None:
        self._show_end(end)
        # the face it runs to is what is wanted next
        if end == "to" and not self.to_end.is_set():
            self.to_end.pick.set_picking(True)
        self.preview()

    def _show_end(self, end: str) -> None:
        """Only what that end needs, as Inventor's panel changes with it."""
        for key, button in self.end_buttons.items():
            button.setChecked(key == end)
        if end and self.full.isChecked():
            self.full.setChecked(False)
        for key, _icon, _tip in self.BOTH_WAYS:
            self.direction._buttons[key].setEnabled(not end)
        if end and self.direction.value() in ("symmetric", "asymmetric"):
            self.direction.set_value("default")
            self.form.set_visible(self.angle2, False)
        self.angle.setVisible(end != "to")
        self.angle.setEnabled(not end and not self.full.isChecked())
        self.full.setEnabled(not end)
        self.to_end.setVisible(end == "to")
        self.form.set_visible(self.extend_face, end == "to")

    def _way_changed(self, way: str) -> None:
        # all the way round there is no other side to go to
        if way in ("symmetric", "asymmetric") and self.full.isChecked():
            self.full.setChecked(False)
        self.form.set_visible(self.angle2, way == "asymmetric")

    def _full_toggled(self, on: bool) -> None:
        self.angle.setEnabled(not on)
        if on:
            if self.direction.value() in ("symmetric", "asymmetric"):
                self.direction.set_value("default")
                self.form.set_visible(self.angle2, False)
            self._angle_kept = self.angle.text()
            self.angle.set_text("360")
        elif not self._updating:
            kept = getattr(self, "_angle_kept", "")
            self.angle.set_text(kept if kept not in ("", "360") else "90")
            self.angle.focus()

    def _name_axis(self) -> None:
        self.axis_pick.count.setText(self.axis.currentText())

    # -- a sketch line as the axis ------------------------------------------

    def _profile_sketch(self):
        ids = self.feature.profiles.sketch_ids() or (
            [self.feature.sketch_id] if self.feature.sketch_id else [])
        if not ids:
            return None, None
        made = self.doc.feature(ids[0])
        return ids[0], getattr(made, "sketch", None)

    def _sync_axis_lines(self) -> None:
        """The profile sketch's lines in the Axis list, construction lines
        first; a new Revolve whose sketch has one centre line takes it."""
        _sid, sketch = self._profile_sketch()
        lines = []
        if sketch is not None:
            lines = sorted((eid for eid, e in sketch.entities.items()
                            if e.kind == "line"),
                           key=lambda eid: (not sketch.entities[eid]
                                            .construction, eid))
        wanted = ["entity:%d" % eid for eid in lines]
        have = [self.axis.itemData(i) for i in range(self.axis.count())
                if str(self.axis.itemData(i)).startswith("entity:")]
        if have == wanted:
            return
        current = self.axis.currentData()
        self.axis.blockSignals(True)
        for i in reversed(range(self.axis.count())):
            if str(self.axis.itemData(i)).startswith("entity:"):
                self.axis.removeItem(i)
        for n, eid in enumerate(lines, start=1):
            construction = sketch.entities[eid].construction
            self.axis.addItem(icons.icon("axis", 15),
                              "Sketch line %d%s" % (n, " (construction)"
                                                    if construction else ""),
                              "entity:%d" % eid)
        pos = self.axis.findData(current)
        if pos < 0 and self.feature.axis == "entity":
            pos = self.axis.findData("entity:%d" % self.feature.axis_entity)
        centre_lines = [eid for eid in lines
                        if sketch.entities[eid].construction]
        if (self.is_new and not getattr(self, "_axis_chosen", False)
                and len(centre_lines) == 1):
            pos = self.axis.findData("entity:%d" % centre_lines[0])
        self.axis.setCurrentIndex(max(0, pos))
        self.axis.blockSignals(False)

    def _axis_pick_toggled(self, on: bool) -> None:
        if on and getattr(self, "profiles", None) is not None \
                and self.profiles.picking:
            self.profiles.set_picking(False)

    def take_axis_line(self, eid: int) -> bool:
        pos = self.axis.findData("entity:%d" % eid)
        if pos < 0:
            return False
        self._axis_chosen = True
        self.axis.setCurrentIndex(pos)
        if self.axis_pick.picking:
            self.axis_pick.set_picking(False)
        self.preview()
        return True

    def _line_at(self, x: int, y: int):
        _sid, sketch = self._profile_sketch()
        if sketch is None:
            return None
        vp = self.host.viewport
        best, gap = None, 10.0
        for eid, e in sketch.entities.items():
            if e.kind != "line":
                continue
            a, b = (sketch.points[p] for p in e.points[:2])
            ax, ay = vp.project(sketch.plane.to_3d(a.x, a.y))
            bx, by = vp.project(sketch.plane.to_3d(b.x, b.y))
            dx, dy = bx - ax, by - ay
            span = dx * dx + dy * dy
            t = 0.0 if span == 0 else max(0.0, min(1.0, (
                (x - ax) * dx + (y - ay) * dy) / span))
            d = math.hypot(ax + t * dx - x, ay + t * dy - y)
            if d < gap:
                best, gap = eid, d
        return best

    def eventFilter(self, watched, event) -> bool:
        kind = event.type()
        if (kind == QtCore.QEvent.MouseButtonPress
                and event.button() == QtCore.Qt.LeftButton
                and not self._closed and self.axis_pick.picking):
            pos = event.position().toPoint()
            eid = self._line_at(pos.x(), pos.y())
            if eid is not None and self.take_axis_line(eid):
                self._axis_eaten = True
                return True
        if kind == QtCore.QEvent.MouseButtonRelease and self._axis_eaten:
            self._axis_eaten = False
            return True
        return False

    def closeEvent(self, event: QtGui.QCloseEvent) -> None:
        if self._closed:
            self.host.viewport.removeEventFilter(self)
        super().closeEvent(event)

    def preview(self):
        self._sync_axis_lines()
        self._name_axis()
        super().preview()

    def load(self):
        self.load_boolean()
        self._sync_axis_lines()
        data = ("entity:%d" % self.feature.axis_entity
                if self.feature.axis == "entity" else self.feature.axis)
        pos = self.axis.findData(data)
        self.axis.setCurrentIndex(max(0, pos))
        self.angle.set_text(self.feature.angle)
        both = self.feature.extent in ("symmetric", "asymmetric")
        self.full.setChecked(self.angle.text().strip() == "360" and not both)
        self.direction.set_value(
            self.feature.extent if both else
            "flipped" if self.feature.reversed else "default")
        self.angle2.set_text(self.feature.angle2)
        self.form.set_visible(self.angle2,
                              self.feature.extent == "asymmetric")
        if self.end_buttons:
            self.to_end.set_value(self.feature.to_plane, self.feature.to_ref)
            self.extend_face.setChecked(self.feature.extend_face)
            self._show_end(self.feature.extent if self.feature.extent in
                           self.end_buttons else "")
        self._name_axis()
        self.axis.activated.connect(
            lambda _i: setattr(self, "_axis_chosen", True))

    def store(self):
        self.store_boolean()
        data = str(self.axis.currentData())
        if data.startswith("entity:"):
            self.feature.axis = "entity"
            self.feature.axis_entity = int(data.split(":", 1)[1])
        else:
            self.feature.axis = data
        self.feature.angle = self.angle.text()
        way = self.direction.value()
        both = way in ("symmetric", "asymmetric")
        if not both:
            self.feature.reversed = way == "flipped"
        self.feature.extent = way if both else "angle"
        self.feature.angle2 = self.angle2.text()
        if self.end_buttons:
            self.feature.extent = self._end() or self.feature.extent
            self.feature.to_plane = self.to_end.name
            self.feature.to_ref = self.to_end.ref
            self.feature.extend_face = self.extend_face.isChecked()


class CoilDialog(RevolveDialog):
    """Inventor's Coil: a profile and an axis, as Revolve takes them, and
    the coil's size: two of pitch, revolutions and height, or a spiral."""

    BOTH_WAYS: list = []

    LAYOUT = (
        RevolveDialog.LAYOUT[0],
        RevolveDialog.LAYOUT[1],
        ("Behavior", (("Method", "method"), ("Pitch", "pitch"),
                      ("Revolution", "turns"), ("Height", "height"),
                      ("Taper", "taper"), ("Rotation", "rotation"),
                      ("Direction", "direction"), (None, "angle_row"))),
    )

    def __init__(self, host, feature, is_new, snapshot=None):
        FeatureDialog.__init__(self, host, feature, "Coil", "coil", is_new,
                               snapshot)

    def build(self):
        super().build()
        # a coil has no angle; Reverse direction runs it the other way
        # along the axis
        self.form.set_visible(self.angle_row, False)
        self.method = QtWidgets.QComboBox()
        for key, label in COIL_METHODS:
            self.method.addItem(label, key)
        self.form.add("Type", self.method)
        self.pitch = self.expression(self.feature.pitch)
        self.pitch.setToolTip("How far it rises each turn; for a spiral, "
                              "how far it moves out each turn")
        self.form.add("Pitch", self.pitch)
        self.turns = self.expression(self.feature.turns, "")
        self.turns.setToolTip("How many times it goes round")
        self.form.add("Revolution", self.turns)
        self.height = self.expression(self.feature.height)
        self.height.setToolTip("How high it rises altogether")
        self.form.add("Height", self.height)
        self.taper = self.expression(self.feature.taper, "deg")
        self.taper.setToolTip("Widening as it rises, a cone instead of a "
                              "cylinder; negative narrows it")
        self.form.add("Taper", self.taper)
        self.rotation = SegmentedControl([
            ("left", "turn_left", "Left Hand"),
            ("right", "turn_right", "Right Hand")])
        self.bind(self.rotation)
        self.form.add("Rotation", self.rotation)
        self.method.currentIndexChanged.connect(
            lambda _i: (self._sync_size(), self.preview()))

    def _sync_size(self) -> None:
        method = self.method.currentData()
        self.form.set_visible(self.pitch, method != "turns_height")
        self.form.set_visible(self.turns, method != "pitch_height")
        self.form.set_visible(self.height,
                              method in ("turns_height", "pitch_height"))
        self.form.set_visible(self.taper, method != "spiral")

    def load(self):
        super().load()
        self.method.setCurrentIndex(
            max(0, self.method.findData(self.feature.method)))
        self.pitch.set_text(self.feature.pitch)
        self.turns.set_text(self.feature.turns)
        self.height.set_text(self.feature.height)
        self.taper.set_text(self.feature.taper)
        self.rotation.set_value("left" if self.feature.left_hand
                                else "right")
        self._sync_size()

    def store(self):
        super().store()
        self.feature.method = self.method.currentData()
        self.feature.pitch = self.pitch.text()
        self.feature.turns = self.turns.text()
        self.feature.height = self.height.text()
        self.feature.taper = self.taper.text()
        self.feature.left_hand = self.rotation.value() == "left"


class SweepDialog(FeatureDialog):
    LAYOUT = (
        ("Input Geometry", (("Profiles", "profiles"), ("Path", "path_pick"),
                            (" ", "path_sketch"))),
        ("Behavior", (("Orientation", "orientation"), ("Taper", "taper"),
                      ("Twist Angle", "twist"))),
        ("Output", (("Body Name", "body_name"), ("Boolean", "operation"),
                    ("Solids", "solids"))),
    )

    def __init__(self, host, feature, is_new, snapshot=None):
        super().__init__(host, feature, "Sweep", "sweep", is_new, snapshot)

    def build(self):
        """Inventor's Sweep: Profile and Path, each picked in the view.
        The path is curves clicked in any sketch in sight, as many
        sketches on as many planes as it runs through, joined end to end."""
        self.form.add("Profile", self.profile_field())
        self.profiles.pick_toggled.connect(
            lambda on: on and self._path_off())

        self.path_pick = SelectionField("Select path")
        self.path_pick.pick_toggled.connect(self._toggle_path)
        self.path_pick.cleared.connect(self._clear_path)
        self.form.add("Path", self.path_pick)
        self.path_sketch = QtWidgets.QComboBox()
        self.path_sketch.setToolTip(
            "Or take every curve of one sketch as the path, without "
            "clicking them")
        self.path_sketch.currentIndexChanged.connect(self._path_from_list)
        self.form.add("Or the sketch", self.path_sketch)

        hint = QtWidgets.QLabel(
            "Click the profile, then the curves of the path, in any order "
            "and from as many sketches as it runs through. They must join "
            "end to end.")
        hint.setProperty("hint", True)
        hint.setWordWrap(True)
        self.form.add("", hint)

        # Inventor's Orientation: only a profile that follows the path can
        # open, close or turn along it
        self.orientation = QtWidgets.QComboBox()
        self.orientation.addItem("Follow Path", "follow")
        self.orientation.addItem("Fixed, parallel to the profile", "parallel")
        self.orientation.setToolTip(
            "Whether the profile turns with the path, or keeps facing the "
            "way it was drawn")
        self.bind(self.orientation)
        self.form.add("Orientation", self.orientation)
        self.taper = self.expression(self.feature.taper, "deg")
        self.taper.setToolTip("How much the sides open along the path; "
                              "below 0 they close")
        self.form.add("Taper", self.taper)
        self.twist = self.expression(self.feature.twist, "deg")
        self.twist.setToolTip("How far the profile turns about the path "
                              "from its start to its end")
        self.form.add("Twist Angle", self.twist)
        self.orientation.currentIndexChanged.connect(self._sync_shaped)
        self.boolean_row()

    def _sync_shaped(self) -> None:
        follows = self.orientation.currentData() == "follow"
        self.form.set_visible(self.taper, follows)
        self.form.set_visible(self.twist, follows)

    def _fill_path_sketches(self) -> None:
        """Every sketch but the profile's, with the one in use picked."""
        self.path_sketch.blockSignals(True)
        self.path_sketch.clear()
        self.path_sketch.addItem("Curves picked", 0)
        used = set(self.feature.profiles.sketch_ids())
        for f in self.doc.sketch_features() + self.doc.curve_features():
            if f.id not in used:
                self.path_sketch.addItem(f.name, f.id)
        at = self.path_sketch.findData(self.feature.path_id or 0)
        self.path_sketch.setCurrentIndex(max(0, at))
        self.path_sketch.blockSignals(False)

    def path_candidates(self):
        """Sketches that could be the path: not the profile's, with an
        open run of curves in them."""
        used = set(self.feature.profiles.sketch_ids())
        out = []
        for f in self.doc.sketch_features():
            if f.id in used:
                continue
            sketch = getattr(f, "sketch", None)
            entities = getattr(sketch, "entities", None) or {}
            if any(not getattr(e, "construction", False)
                   for e in (entities.values()
                             if isinstance(entities, dict) else entities)):
                out.append(f)
        return out + [f for f in self.doc.curve_features() if f.solved]

    def _guess_path(self) -> None:
        """With the profile in and no path yet, the only sketch that could
        be the path is taken as it."""
        if self.feature.path or self.feature.path_id:
            return
        found = self.path_candidates()
        if len(found) == 1:
            self.feature.path_id = found[0].id
            self._fill_path_sketches()
            self._path_text()
            self.preview()

    def _path_from_list(self) -> None:
        sid = self.path_sketch.currentData() or 0
        if sid:
            self.feature.path = []
            self.feature.path_id = int(sid)
            self._path_off()
        else:
            self.feature.path_id = 0
        self._path_text()
        self.host.refresh_curve_overlay()
        self.preview()

    def _path_text(self):
        if self.feature.path:
            self.path_pick.set_count(len(self.feature.path), "curve")
        elif self.feature.path_id:
            sketch = self.doc.feature(self.feature.path_id)
            self.path_pick.set_count(0, "curve")
            self.path_pick.count.setText(
                "all of %s" % (sketch.name if sketch else "a sketch"))
        else:
            self.path_pick.set_count(0, "curve")

    def _path_off(self):
        if self.path_pick.picking:
            self.path_pick.blockSignals(True)
            self.path_pick.set_picking(False)
            self.path_pick.blockSignals(False)
        self.host.set_curve_pick(None)

    def _toggle_path(self, on: bool):
        if on:
            if self.profiles.picking:
                self.profiles.blockSignals(True)
                self.profiles.set_picking(False)
                self.profiles.blockSignals(False)
                self.host.set_profile_pick(None)
            self.host.set_curve_pick(self)
        else:
            self.host.set_curve_pick(None)

    def _clear_path(self):
        self.feature.path = []
        self.feature.path_id = 0
        self._path_text()
        self.host.refresh_curve_overlay()
        self.preview()

    def on_profile_clicked(self, sketch_id: int, centre) -> None:
        super().on_profile_clicked(sketch_id, centre)
        self._profile_in()

    def _profile_in(self) -> None:
        # the profile in, the path is what comes next, as in Inventor;
        # where only one sketch could be it, it is taken
        self._fill_path_sketches()
        self._guess_path()
        if len(self.feature.profiles) and not self.feature.path \
            and not self.feature.path_id:
            QtCore.QTimer.singleShot(
                0, lambda: self.path_pick.set_picking(True))

    def on_curve_clicked(self, sketch_id: int, entity_id: int) -> None:
        key = [int(sketch_id), int(entity_id)]
        if key in self.feature.path:
            self.feature.path.remove(key)
        else:
            self.feature.path.append(key)
        # a path picked replaces one that was a whole sketch
        self.feature.path_id = 0
        self._path_text()
        self.preview()

    def closeEvent(self, event):
        self.host.set_curve_pick(None)
        super().closeEvent(event)

    def load(self):
        self._fill_path_sketches()
        self._path_text()
        self.load_boolean()
        self.orientation.setCurrentIndex(max(0, self.orientation.findData(
            self.feature.orientation)))
        self.taper.set_text(self.feature.taper)
        self.twist.set_text(self.feature.twist)
        self._sync_shaped()

    def store(self):
        self.store_boolean()
        self.feature.orientation = self.orientation.currentData()
        self.feature.taper = self.taper.text()
        self.feature.twist = self.twist.text()


class LoftDialog(FeatureDialog):
    LAYOUT = (
        ("Sections", (("Sections", "profiles"), (None, "order"),
                      (None, "order_buttons"))),
        ("Output", (("Body Name", "body_name"), ("Boolean", "operation"),
                    ("Solids", "solids"))),
        ("Transition", ((None, "ruled"),)),
    )

    def __init__(self, host, feature, is_new, snapshot=None):
        super().__init__(host, feature, "Loft", "loft", is_new, snapshot)

    def build(self):
        """Inventor's Loft: click profile 1, profile 2 and on in the view;
        blended in that order, which the list shows and can change."""
        self.form.add("Sections", self.profile_field())
        self.order = QtWidgets.QListWidget()
        self.order.setMaximumHeight(120)
        self.form.add("", self.order)
        buttons = QtWidgets.QHBoxLayout()
        for text, step in (("Up", -1), ("Down", 1)):
            button = QtWidgets.QPushButton(text)
            button.clicked.connect(lambda _c=False, s=step: self._move(s))
            buttons.addWidget(button)
        drop = QtWidgets.QPushButton("Remove")
        drop.clicked.connect(self._drop)
        buttons.addWidget(drop)
        order = QtWidgets.QPushButton("In Order")
        order.setToolTip("Put the sections in the order they stand in "
                         "space, end to end, so they need not be clicked "
                         "in order")
        order.clicked.connect(self.sort_sections)
        buttons.addWidget(order)
        buttons.addStretch(1)
        row = QtWidgets.QWidget()
        row.setLayout(buttons)
        self.order_buttons = row
        self.form.add("", row)

        hint = QtWidgets.QLabel("Click each section's profile in the view; "
                                "In Order puts them in the order they "
                                "stand. Click one again to drop it.")
        hint.setProperty("hint", True)
        hint.setWordWrap(True)
        self.form.add("", hint)

        self.ruled = QtWidgets.QCheckBox("Ruled (straight between sections)")
        self.bind(self.ruled)
        self.form.add("", self.ruled)

        self.boolean_row()

    def _propose_profile(self) -> None:
        """No section is guessed: the order is the user's to click."""

    def _clear_profiles(self) -> None:
        super()._clear_profiles()
        self._list_order()

    def _list_order(self):
        self.order.clear()
        if not self.feature.profiles and self.feature.sections:
            for number, sid in enumerate(self.feature.sections, 1):
                sketch = self.doc.feature(sid)
                self.order.addItem("%d.  all of %s" % (
                    number, sketch.name if sketch else "a sketch"))
            return
        for number, (sid, _u, _v) in enumerate(self.feature.profiles, 1):
            sketch = self.doc.feature(sid)
            self.order.addItem("%d.  a profile of %s" % (
                number, sketch.name if sketch else "a sketch"))

    def on_profile_clicked(self, sketch_id: int, centre) -> None:
        super().on_profile_clicked(sketch_id, centre)
        # sections picked replace a loft through whole sketches
        if self.feature.profiles:
            self.feature.sections = []
        self._list_order()

    def _section_point(self, item):
        sid, u, v = item
        f = self.doc.feature(sid)
        plane = f.sketch.plane
        o, x, y = plane.origin, plane.xdir, plane.ydir
        return [o[i] + x[i] * u + y[i] * v for i in range(3)]

    def sort_sections(self) -> None:
        """The sections in the order they stand: along the line between
        the two furthest apart, from the end nearest the first picked."""
        import math as _m
        items = self.feature.profiles.items
        if len(items) < 3:
            return
        pts = [self._section_point(it) for it in items]
        a, b = max(((i, j) for i in range(len(pts))
                    for j in range(i + 1, len(pts))),
                   key=lambda ij: _m.dist(pts[ij[0]], pts[ij[1]]))
        if _m.dist(pts[0], pts[b]) < _m.dist(pts[0], pts[a]):
            a, b = b, a
        d = [pts[b][k] - pts[a][k] for k in range(3)]
        keyed = sorted(range(len(items)), key=lambda i: sum(
            (pts[i][k] - pts[a][k]) * d[k] for k in range(3)))
        items[:] = [items[i] for i in keyed]
        self._list_order()
        self.preview()

    def _move(self, step: int):
        row = self.order.currentRow()
        items = self.feature.profiles.items
        other = row + step
        if row < 0 or not (0 <= other < len(items)):
            return
        items[row], items[other] = items[other], items[row]
        self._list_order()
        self.order.setCurrentRow(other)
        self.preview()

    def _drop(self):
        row = self.order.currentRow()
        items = self.feature.profiles.items
        if 0 <= row < len(items):
            del items[row]
            self.profiles.set_count(len(items), "profile")
            self.host.refresh_profile_overlay()
            self._list_order()
            self.preview()

    def load(self):
        self.ruled.setChecked(self.feature.ruled)
        self._list_order()
        self.load_boolean()

    def store(self):
        self.feature.ruled = self.ruled.isChecked()
        self.feature.closed = True
        self.store_boolean()


class HoleDialog(FeatureDialog):
    EXTRA = ("process", "lead_in", "bridge_layer", "thread_depth")
    LAYOUT = (
        ("Input Geometry", (("Positions", "centres_label"),
                            (" ", "sketch"), ("Solids", "solids"))),
        ("Type", (("Hole", "hole_row"), ("Seat", "seat_row"))),
        ("Fastener", (("Size", "size"), ("Fit", "screw_fit"),
                      ("Made by", "process"), ("Bearing", "bearing"),
                      ("Side by side", "bearing_count"),
                      ("Fit", "fit"), ("Lead-in", "lead_in"))),
        ("Behavior", (("Termination", "termination"),
                      ("Direction", "direction"), ("Diameter", "diameter"),
                      ("Depth", "depth"), ("To", "to_end"),
                      (None, "extend_face"), ("Drill Point", "point_row"),
                      ("Point Angle", "tip"),
                      ("Thread Depth", "thread_depth"),
                      ("Seat Diameter", "cb_diameter"),
                      ("Seat Depth", "cb_depth"),
                      ("Seat Angle", "cs_angle"))),
        ("Advanced Properties", ((None, "bridge_layer"),)),
    )
    # the list's holes as Inventor's two rows of buttons: what the hole is,
    # and what its head sits in
    SEATS = ("counterbore", "countersink", "spotface")
    # the point a new hole starts with, Inventor's own
    POINT = "118"

    def __init__(self, host, feature, is_new, snapshot=None):
        super().__init__(host, feature, "Hole", "hole", is_new, snapshot)

    def build(self):
        self.sketch = self.sketch_combo(self.feature.sketch_id)
        self.form.add("Sketch", self.sketch)
        self._chosen = list(self.feature.points)
        self.centres_label = QtWidgets.QLabel("")
        self.centres_label.setProperty("hint", True)
        self.centres_label.setWordWrap(True)
        self.form.add("Centres", self.centres_label)
        self.sketch.currentIndexChanged.connect(self._sketch_changed)
        self._marks = []
        self._eaten = False
        # the sketch made for this Hole on a picked face, replaced when
        # another face is picked (GitHub #76)
        self._own = 0
        # its point went in the middle by itself: the first click moves it
        self._unasked = False
        self._clicks: list = []     # what each click changed, for undo
        if not self.feature.sketch_id:
            self.sketch.blockSignals(True)
            self.sketch.setCurrentIndex(-1)
            self.sketch.blockSignals(False)
        self.host.viewport.installEventFilter(self)
        self.solids_row()

        self.form.add_separator()

        self.kind = QtWidgets.QComboBox()
        self.kind.addItem("Simple", "simple")
        self.kind.addItem("Counterbore", "counterbore")
        self.kind.addItem("Countersink", "countersink")
        self.kind.addItem("Spotface", "spotface")
        self.kind.addItem("Bearing seat", "bearing")
        from ..core import holes
        for key, label in holes.SCREW_TYPES.items():
            self.kind.addItem(label, key)
        self.bind(self.kind)
        self.kind.setParent(self)
        self.kind.hide()
        self.hole_row = SegmentedControl([
            (key, "hole_" + key, label) for key, label in (
                ("simple", "Simple Hole"),
                ("clearance", "Clearance Hole"), ("tapped", "Tapped Hole"),
                ("forming", "Thread forming screw"),
                ("insert", "Heat insert"), ("nut", "Captive nut"),
                ("bearing", "Bearing seat"))])
        self.seat_row = SegmentedControl([
            ("none", "seat_none", "None"),
            ("counterbore", "seat_counterbore", "Counterbore"),
            ("countersink", "seat_countersink", "Countersink"),
            ("spotface", "seat_spotface",
             "Spotface - the depth is measured from its floor")])
        self.hole_row.changed.connect(lambda _k: self._kind_pressed())
        self.seat_row.changed.connect(lambda _k: self._kind_pressed())
        self.form.add("Hole", self.hole_row)
        self.form.add("Seat", self.seat_row)

        self.size = QtWidgets.QComboBox()
        self.size.setEditable(True)
        for name in holes.sizes():
            self.size.addItem(name, name)
        self.bind(self.size)
        self.form.add("Screw", self.size)
        self.screw_fit = QtWidgets.QComboBox()
        for key in holes.FITS:
            self.screw_fit.addItem(key.capitalize(), key)
        self.screw_fit.setToolTip("Clearance by ISO 273: close, normal or "
                                  "loose")
        self.bind(self.screw_fit)
        self.form.add("Fit", self.screw_fit)
        self.process = QtWidgets.QComboBox()
        self.process.addItem("By the material", "auto")
        self.process.addItem("Printed", "print")
        self.process.addItem("Machined", "machine")
        self.process.setToolTip(
            "By the material: drilled in a metal, printed otherwise. "
            "A printed hole comes out smaller than drawn, so printed "
            "clearance holes and nut pockets are drawn %.1f mm larger"
            % holes.PRINT_ALLOWANCE)
        self.bind(self.process)
        self.form.add("Made by", self.process)

        from ..core import bearings
        self.bearing = QtWidgets.QComboBox()
        self.bearing.setEditable(True)
        for name, (d, od, w) in bearings.TABLE.items():
            self.bearing.addItem("%s   %g x %g x %g" % (name, d, od, w), name)
        self.bind(self.bearing)
        self.form.add("Bearing", self.bearing)
        self.bearing_count = QtWidgets.QSpinBox()
        self.bearing_count.setRange(1, 4)
        self.bearing_count.setToolTip("Bearings side by side in the seat")
        self.bind(self.bearing_count)
        self.form.add("Side by side", self.bearing_count)
        self.fit = self.expression(self.feature.fit)
        self.fit.setToolTip("Added to the bearing's outside diameter: 0.1 "
                            "to 0.2 for a printed part, a little under 0 "
                            "for a press fit in metal")
        self.form.add("Fit", self.fit)
        self.lead_in = self.expression(self.feature.lead_in)
        self.lead_in.setToolTip("A chamfer at the seat's mouth, so the "
                                "bearing finds its way in; 0 for none")
        self.form.add("Lead-in", self.lead_in)

        self.diameter = self.expression(self.feature.diameter)
        self.form.add("Diameter", self.diameter)

        self.through = QtWidgets.QCheckBox("Through all")
        self.bind(self.through)
        self.through.setParent(self)
        self.through.hide()
        self.termination = SegmentedControl([
            ("distance", "pp_distance", "Distance"),
            ("through", "pp_through", "Through All"),
            ("to", "pp_to", "To: down to a face or a plane")])
        self._up_to = False
        self.termination.changed.connect(self._end_pressed)
        self.form.add("Termination", self.termination)
        self.to_end = EndField(self, self.feature.to_plane, blank="Select")
        self.to_end.changed.connect(self.preview)
        self.form.add("To", self.to_end)
        self.extend_face = QtWidgets.QCheckBox("Extend Face")
        self.extend_face.setToolTip(
            "A picked face that stops short of the hole runs on past its "
            "edges, the whole of its surface")
        self.bind(self.extend_face)
        self.form.add("", self.extend_face)

        self.depth = self.expression(self.feature.depth)
        self.form.add("Depth", self.depth)
        self.point_row = SegmentedControl([
            ("flat", "point_flat", "Flat floor"),
            ("angle", "point_angle",
             "Angle - a drill's point, below the depth")])
        self.bind(self.point_row)
        self.form.add("Drill Point", self.point_row)
        self.tip = self.expression(self.feature.tip or self.POINT, "deg")
        self.form.add("Point Angle", self.tip)
        self.point_row.changed.connect(lambda _k: self._sync_enabled())
        self.thread_depth = self.expression(self.feature.thread_depth,
                                            optional="Full depth")
        self.thread_depth.setToolTip(
            "How deep the thread goes, less than the hole so the tap has "
            "room. Blank for the whole hole. Drawings call it M8x1.25 "
            "DEPTH 12, and its drill after it")
        self.form.add("Thread depth", self.thread_depth)

        self.form.add_separator()

        self.cb_diameter = self.expression(self.feature.cb_diameter)
        self.form.add("C'bore dia", self.cb_diameter)
        self.cb_depth = self.expression(self.feature.cb_depth)
        self.form.add("C'bore depth", self.cb_depth)
        self.cs_angle = self.expression(self.feature.cs_angle, "deg")
        self.form.add("C'sink angle", self.cs_angle)

        self.bridge_layer = self.expression(self.feature.bridge_layer)
        self.bridge_layer.setToolTip(
            "Printing with the counterbore, insert or nut on the bed: one "
            "layer left across the bore, so the floor above it prints as "
            "a bridge. Drill it through afterwards. 0 for none, a layer "
            "height (0.2) for one")
        self.form.add("Bridge layer", self.bridge_layer)

        self.direction = SegmentedControl([
            ("default", "dir_default", "Default"),
            ("flipped", "dir_flipped", "Flipped - drilled the other way"),
            ("symmetric", "dir_symmetric",
             "Symmetric - right through, both ways from the sketch")])
        self.bind(self.direction)
        self.form.add("Direction", self.direction)

        self.kind.currentIndexChanged.connect(self._sync_enabled)
        self.through.toggled.connect(self._sync_enabled)

    def _end_pressed(self, key: str) -> None:
        self._up_to = key == "to"
        self.through.setChecked(key == "through")
        self._sync_enabled()
        # the face it goes down to is what is wanted next
        if self._up_to and not self.to_end.is_set():
            self.to_end.pick.set_picking(True)
        self.preview()

    def _kind_pressed(self) -> None:
        hole, seat = self.hole_row.value(), self.seat_row.value()
        self.kind.setCurrentIndex(self.kind.findData(
            seat if hole == "simple" and seat != "none" else hole))

    def _sync_enabled(self):
        """Only the rows this hole has, as Inventor's panel changes with
        the type."""
        from ..core import holes
        kind = self.kind.currentData()
        seat = kind == "bearing"
        screw = kind in holes.SCREW_TYPES
        self.hole_row.set_value("simple" if kind in self.SEATS else kind)
        self.seat_row.set_value(kind if kind in self.SEATS else "none")
        through = self.through.isChecked()
        from ..core.features import FLAT_HOLES
        pointed = not through and kind not in FLAT_HOLES
        # a bearing's pocket is as deep as the bearing
        reaching = self._up_to and not through and not seat
        self.termination._buttons["to"].setEnabled(not seat)
        self.termination.set_value("through" if through else
                                   "to" if reaching else "distance")
        # both ways is only for one that goes right through
        self.direction._buttons["symmetric"].setEnabled(through)
        if not through and self.direction.value() == "symmetric":
            self.direction.set_value(
                "flipped" if self.feature.flip else "default")
        for widget, on in (
                (self.seat_row, not seat and not screw),
                (self.bearing, seat), (self.bearing_count, seat),
                (self.fit, seat), (self.lead_in, seat), (self.size, screw),
                (self.thread_depth, kind == "tapped"),
                (self.screw_fit, kind in ("clearance", "insert", "nut")),
                (self.process, screw),
                (self.bridge_layer, kind in ("counterbore", "insert",
                                             "nut")),
                (self.diameter, not seat and not screw),
                (self.depth, not through and not seat and not reaching),
                (self.to_end, reaching), (self.extend_face, reaching),
                (self.cb_diameter, kind in self.SEATS),
                (self.cb_depth, kind in ("counterbore", "spotface")),
                (self.point_row, pointed),
                (self.tip, pointed and self.point_row.value() == "angle"),
                (self.cs_angle, kind == "countersink")):
            widget.setEnabled(on)
            self.form.set_visible(widget, on)

    # -- the centres, seen and clicked in the view -------------------------
    #
    # Every point a hole can go on is drawn: the drilled ones filled, the
    # rest as rings. A click on one turns it on or off. Nothing clicked yet
    # means every circle's centre and every point placed on its own, which
    # is what a sketch made for the holes nearly always wants.

    def _sketch_now(self):
        made = self.doc.feature(int(self.sketch.currentData() or 0))
        return getattr(made, "sketch", None)

    def _offered(self):
        from ..core.features import hole_centres
        sketch = self._sketch_now()
        return (sketch, hole_centres(sketch)) if sketch is not None \
            else (None, {})

    def _drilled(self) -> List[int]:
        sketch, offered = self._offered()
        if self._chosen:
            return [p for p in self._chosen if p in offered]
        return [p for p, kind in offered.items() if kind != "arc"]

    def _sketch_changed(self, _index) -> None:
        self._chosen = []

    def toggle_centre(self, pid: int) -> bool:
        sketch, offered = self._offered()
        if pid not in offered:
            return False
        self._remember()
        drilled = self._drilled()
        if pid in drilled:
            drilled.remove(pid)
        else:
            drilled.append(pid)
        self._chosen = drilled
        if not drilled:
            # all of them off would read as all of them on
            self._chosen = [-1]
        self.preview()
        return True

    def _centre_at(self, x: int, y: int) -> Optional[int]:
        sketch, offered = self._offered()
        best, gap = None, 12.0
        for pid in offered:
            p = sketch.points[pid]
            sx, sy = self.host.viewport.project(sketch.plane.to_3d(p.x, p.y))
            d = math.hypot(sx - x, sy - y)
            if d < gap:
                best, gap = pid, d
        return best

    def waiting(self) -> bool:
        # no face clicked yet: it has not failed, it is not begun
        return self.is_new and not self.feature.sketch_id \
            or super().waiting()

    def placed(self, own: int) -> None:
        """The sketch the window made for this Hole on a face, if any."""
        self._own = own
        self._unasked = bool(own)
        self._draw_centres()

    def _placing(self) -> bool:
        """Whether a picked face places the Hole: it has no sketch yet,
        or only the one made for it on a face."""
        sid = int(self.sketch.currentData() or 0)
        return sid == 0 or (self._own and sid == self._own)

    def _remember(self) -> None:
        """What a click is about to change, for undo to put back."""
        own = self.doc.feature(self._own) if self._own else None
        self._clicks.append((own.to_dict() if own is not None else None,
                             list(self._chosen), self._unasked))

    def undo_click(self) -> bool:
        """Take back the last click that placed a hole or left one out."""
        if not self._clicks:
            return False
        kept, chosen, self._unasked = self._clicks.pop()
        if self._own or kept is not None:
            self.store()
            self._own = self.host.restore_hole(self.feature, self._own, kept)
            self._show_sketch(self._own)
        self._chosen = chosen
        self._refresh()
        return True

    def keyPressEvent(self, event: QtGui.QKeyEvent) -> None:
        if event.matches(QtGui.QKeySequence.Undo):
            self.host.undo()
            return
        super().keyPressEvent(event)

    def _same_face(self, face) -> bool:
        """Whether ``face`` lies in the plane of the Hole's own sketch."""
        from ..core.features import plane_from_face
        own = self._sketch_now() if self._own else None
        plane = plane_from_face(face) if own is not None else None
        return (plane is not None
                and abs(own.plane.distance_to(plane.origin)) < 1e-6
                and abs(sum(a * b for a, b in zip(
                    own.plane.normal, plane.normal))) > 1.0 - 1e-9)

    def place_on(self, face, spot=None) -> bool:
        """Put the Hole on ``face``: a sketch of its own there, with a
        point at ``spot``, or in the middle.  Clicked again, the face it is
        on gets one more hole; another face gets it in place of those."""
        place = getattr(self.host, "place_hole", None)
        if place is None:
            return False
        if self._same_face(face):
            if spot is None:
                # its very edge, where no hole goes: those placed stay
                return True
            self._remember()
            sketch = self._sketch_now()
            u, v = sketch.plane.to_2d(spot)
            if self._unasked:
                point = next(p for p in sketch.points.values()
                             if not p.origin)
                point.x, point.y = u, v
            else:
                drilled = self._drilled()
                pid = sketch.add_point(u, v)
                pid = getattr(pid, "id", pid)
                if self._chosen:
                    self._chosen = drilled + [pid]
            self._unasked = False
            self._refresh()
            return True
        self.store()
        self._remember()
        made = place(self.feature, face, self._own, spot)
        if made is None:
            self._clicks.pop()
            return False
        self._own = made
        self._unasked = spot is None
        self._chosen = []
        self._show_sketch(made)
        self._refresh()
        return True

    def _show_sketch(self, made: int) -> None:
        """The list of sketches filled again, with ``made`` chosen."""
        self._updating = True
        try:
            self.sketch.blockSignals(True)
            self.sketch.clear()
            index = self.doc.index_of(self.feature.id)
            for f in self.doc.sketch_features():
                if self.doc.index_of(f.id) < index:
                    self.sketch.addItem(icons.icon("sketch", 15), f.name, f.id)
            self.sketch.setCurrentIndex(self.sketch.findData(made))
        finally:
            self.sketch.blockSignals(False)
            self._updating = False

    def _refresh(self) -> None:
        if hasattr(self.host, "_refresh_trees"):
            self.host._refresh_trees()
        self.preview()

    def eventFilter(self, watched, event) -> bool:
        kind = event.type()
        if (kind == QtCore.QEvent.MouseButtonPress
                and event.button() == QtCore.Qt.LeftButton
                and not self._closed and self.armed_picker() is None):
            pos = event.position().toPoint()
            pid = self._centre_at(pos.x(), pos.y())
            if pid is not None:
                self.toggle_centre(pid)
                self._eaten = True
                return True
            if self._placing():
                find = getattr(self.host, "hole_face_at", None)
                face = find(pos.x(), pos.y()) if find is not None else None
                spot = getattr(self.host, "hole_spot", None)
                if face is not None and self.place_on(
                        face, spot(face, pos.x(), pos.y())
                        if spot is not None else None):
                    self._eaten = True
                    return True
        if kind == QtCore.QEvent.MouseButtonRelease and self._eaten:
            self._eaten = False
            return True
        return False

    def _draw_centres(self) -> None:
        vp = self.host.viewport
        for ais in self._marks:
            try:
                vp.context.Remove(ais, False)
            except Exception:
                pass
        self._marks = []
        if self._closed or not vp._ready:
            vp.redraw()
            return
        from OCP.Aspect import Aspect_TypeOfMarker
        sketch, offered = self._offered()
        drilled = set(self._drilled())
        for pid in offered:
            p = sketch.points[pid]
            on = pid in drilled
            ais = vp.draw_point(
                sketch.plane.to_3d(p.x, p.y),
                C.highlight if on else C.text_dim, 9.0 if on else 7.0,
                marker=(Aspect_TypeOfMarker.Aspect_TOM_BALL if on
                        else Aspect_TypeOfMarker.Aspect_TOM_RING1))
            if ais in vp._overlay:
                vp._overlay.remove(ais)
            self._marks.append(ais)
        n = len(drilled)
        if sketch is None:
            self.centres_label.setText(
                "Click a flat face in the view to place the hole.")
        elif self._placing():
            self.centres_label.setText(
                "%d hole%s. Click the face for one more, a point to drill it "
                "or not, another face to start there."
                % (n, "" if n == 1 else "s"))
        else:
            self.centres_label.setText(
                "%d hole%s. Click a point in the view to drill it or not."
                % (n, "" if n == 1 else "s"))
        # a longer text takes a line more, and the window grows by it: at the
        # height it had, the text ran into the row below
        label = self.centres_label
        if label.isVisible():
            high = label.heightForWidth(label.width())
            label.setMinimumHeight(high)
            # told to the row itself: put in their groups, the rows go on
            # with the height the text had before
            grid = self.form.grid
            grid.setRowMinimumHeight(
                grid.getItemPosition(grid.indexOf(label))[0], high)
            grid.activate()
            self.layout().activate()
            wanted = self.layout().sizeHint().height()
            if self.height() < wanted:
                self.resize(self.width(), wanted)
        vp.redraw()

    def preview(self):
        # not while the fields are being filled in: one marker drawing,
        # and one redraw, per field as the dialog opened
        if self._updating:
            return
        with self.host.viewport.one_frame():
            super().preview()
            self._draw_centres()

    def closeEvent(self, event: QtGui.QCloseEvent) -> None:
        if self._closed:
            self.host.viewport.removeEventFilter(self)
            self._marks_off()
        super().closeEvent(event)

    def _marks_off(self) -> None:
        vp = self.host.viewport
        for ais in self._marks:
            try:
                vp.context.Remove(ais, False)
            except Exception:
                pass
        self._marks = []
        vp.redraw()

    def load(self):
        pos = self.kind.findData(self.feature.hole_type)
        self.kind.setCurrentIndex(max(0, pos))
        self.diameter.set_text(self.feature.diameter)
        self.depth.set_text(self.feature.depth)
        self.through.setChecked(self.feature.through)
        self._up_to = self.feature.up_to and not self.feature.through
        self.to_end.set_value(self.feature.to_plane, self.feature.to_ref)
        self.extend_face.setChecked(self.feature.extend_face)
        self.cb_diameter.set_text(self.feature.cb_diameter)
        self.cb_depth.set_text(self.feature.cb_depth)
        self.cs_angle.set_text(self.feature.cs_angle)
        self.point_row.set_value(
            "angle" if self.is_new or self.feature.tip.strip() else "flat")
        self.tip.set_text(self.feature.tip.strip() or self.POINT)
        # one from when they all went both ways says so
        self.direction.set_value(
            "symmetric" if self.feature.through and not self.feature.one_way
            and not self.is_new
            else "flipped" if self.feature.flip else "default")
        pos = self.bearing.findData(self.feature.bearing)
        if pos >= 0:
            self.bearing.setCurrentIndex(pos)
        else:
            self.bearing.setEditText(self.feature.bearing)
        self.bearing_count.setValue(max(1, self.feature.bearing_count))
        self.fit.set_text(self.feature.fit)
        self.lead_in.set_text(self.feature.lead_in)
        pos = self.size.findData(self.feature.size)
        if pos >= 0:
            self.size.setCurrentIndex(pos)
        else:
            self.size.setEditText(self.feature.size)
        self.screw_fit.setCurrentIndex(max(0, self.screw_fit.findData(
            self.feature.screw_fit)))
        self.process.setCurrentIndex(max(0, self.process.findData(
            self.feature.process)))
        self.bridge_layer.set_text(self.feature.bridge_layer)
        self.thread_depth.set_text(self.feature.thread_depth)
        self._sync_enabled()

    def _bearing_name(self) -> str:
        text = self.bearing.currentText().strip()
        data = self.bearing.currentData()
        if data and text == self.bearing.itemText(self.bearing.currentIndex()):
            return str(data)
        return text.split()[0] if text else "608"

    def store(self):
        self.feature.sketch_id = int(self.sketch.currentData() or 0)
        self.feature.bearing = self._bearing_name()
        self.feature.bearing_count = self.bearing_count.value()
        self.feature.fit = self.fit.text()
        self.feature.lead_in = self.lead_in.text()
        self.feature.points = list(self._chosen)
        self.feature.solids = self.picked_solids()
        self.feature.hole_type = self.kind.currentData()
        self.feature.diameter = self.diameter.text()
        self.feature.depth = self.depth.text()
        self.feature.through = self.through.isChecked()
        self.feature.up_to = self._up_to and not self.feature.through
        self.feature.to_plane = self.to_end.name
        self.feature.to_ref = self.to_end.ref
        self.feature.extend_face = self.extend_face.isChecked()
        self.feature.cb_diameter = self.cb_diameter.text()
        self.feature.cb_depth = self.cb_depth.text()
        self.feature.cs_angle = self.cs_angle.text()
        self.feature.tip = (self.tip.text().strip()
                            if self.point_row.value() == "angle" else "")
        way = self.direction.value()
        self.feature.one_way = self.feature.through and way != "symmetric"
        if way != "symmetric":
            # both ways, the head still goes on the side it was on
            self.feature.flip = way == "flipped"
        self.feature.size = self.size.currentText().strip() or "M3"
        self.feature.screw_fit = self.screw_fit.currentData() or "normal"
        self.feature.process = self.process.currentData() or "print"
        self.feature.bridge_layer = self.bridge_layer.text()
        self.feature.thread_depth = self.thread_depth.text().strip()


class TeardropDialog(FeatureDialog):
    """Teardrop: holes lying on their side get a 45 degree point, so they
    print without a sagging top.  No faces picked: every one there is."""

    UPS = (("+Z", "Z up"), ("-Z", "Z down"), ("+X", "X up"),
           ("-X", "X down"), ("+Y", "Y up"), ("-Y", "Y down"))

    def __init__(self, host, feature, is_new, snapshot=None):
        super().__init__(host, feature, "Teardrop", "hole", is_new,
                         snapshot)

    def build(self):
        self.picker = SelectionField("Select holes", needed=False)
        self.picker.pick_toggled.connect(self._toggle_pick)
        self.picker.cleared.connect(self._clear)
        self.form.add("Holes", self.picker)
        self.up = QtWidgets.QComboBox()
        for key, label in self.UPS:
            self.up.addItem(label, key)
        self.up.setToolTip("Which way of the part points up on the "
                           "printer")
        self.bind(self.up)
        self.form.add("Printed", self.up)
        self.truncate = QtWidgets.QCheckBox("Flat top")
        self.truncate.setToolTip("Stop the point level with the top of the "
                                 "hole: a short bridge instead of a tip")
        self.bind(self.truncate)
        self.form.add("", self.truncate)
        self.smallest = self.expression(self.feature.smallest)
        self.smallest.setToolTip("Holes smaller across than this bridge "
                                 "well enough and are left round")
        self.form.add("Smallest", self.smallest)
        self.solids_row()

    def _toggle_pick(self, on: bool) -> None:
        self.host.set_pick_mode("face" if on else None)

    def wants_selection(self):
        return "face" if self.picker.picking else None

    def _clear(self) -> None:
        from ..core.naming import RefSet
        self.feature.refs = RefSet()
        self.picker.set_count(0, "face")
        self.host.viewport.clear_selection()
        self.preview()

    def on_selection(self) -> None:
        from ..core.naming import RefSet
        if not self.picker.picking or getattr(self, "_in_selection", False):
            return
        picked = self.host.viewport.selected_faces()
        base = self.host.pick_shape()
        if not picked or base is None:
            return
        self._in_selection = True
        try:
            fresh = RefSet()
            fresh.capture_from(base, "face", picked)
            for ref in fresh:
                match = next((e for e in self.feature.refs
                              if e.same_as(ref)), None)
                if match is not None:
                    self.feature.refs.refs.remove(match)
                else:
                    self.feature.refs.add(ref)
            self.picker.set_count(len(self.feature.refs), "face")
            self.host.viewport.clear_selection()
        finally:
            self._in_selection = False
        self.preview()

    def load(self):
        self.up.setCurrentIndex(max(0, self.up.findData(self.feature.up)))
        self.truncate.setChecked(self.feature.truncate)
        self.smallest.set_text(self.feature.smallest)
        self.picker.set_count(len(self.feature.refs), "face")

    def store(self):
        self.feature.up = self.up.currentData() or "+Z"
        self.feature.truncate = self.truncate.isChecked()
        self.feature.smallest = self.smallest.text()
        self.feature.solids = self.picked_solids()


class FieldsDialog(FeatureDialog):
    """A dialog made from a list of fields, for the 3D print features:
    each row (attribute, label, kind, choices, tooltip), kind one of
    "expr", "deg", "int", "bool", "choice", "sketch" or "face" (a picker
    for one flat face)."""

    TITLE = "Feature"
    ICON = "extrude"
    FIELDS: Tuple = ()
    NOTE = ""
    FACE_PROMPT = "Select a flat face"

    def __init__(self, host, feature, is_new, snapshot=None):
        super().__init__(host, feature, self.TITLE, self.ICON, is_new,
                         snapshot)

    def arrangement(self):
        """The same groups Inventor's panels have, from what each field is:
        what it goes on, its sizes, then the ways it can differ."""
        picks, sizes, ways = [], [], []
        for attr, _label, kind, _choices, _tip in self.FIELDS:
            where = (picks if kind in ("sketch", "face", "points", "file")
                     else ways if kind == "bool" else sizes)
            where.append((None, self.widgets[attr][0]))
        return [("Input Geometry", picks), ("Behavior", sizes),
                ("Advanced Properties", ways)]

    def build(self):
        self.widgets = {}
        self.picker = None
        self.points = None              # the sketch points picked in the view
        if self.NOTE:
            note = QtWidgets.QLabel(self.NOTE)
            note.setProperty("hint", True)
            note.setWordWrap(True)
            self.form.add("", note)
        for attr, label, kind, choices, tip in self.FIELDS:
            value = getattr(self.feature, attr)
            if kind in ("expr", "deg"):
                w = self.expression(str(value), "deg" if kind == "deg"
                                    else "mm")
            elif kind == "int":
                w = QtWidgets.QSpinBox()
                w.setRange(*(choices or (0, 99)))
                self.bind(w)
            elif kind == "bool":
                w = QtWidgets.QCheckBox(label)
                self.bind(w)
                label = ""
            elif kind == "choice":
                w = QtWidgets.QComboBox()
                for data, text in choices:
                    w.addItem(text, data)
                self.bind(w)
            elif kind == "file":
                w = QtWidgets.QWidget()
                row = QtWidgets.QHBoxLayout(w)
                row.setContentsMargins(0, 0, 0, 0)
                edit = QtWidgets.QLineEdit(str(value or ""))
                edit.editingFinished.connect(self.preview)
                browse = QtWidgets.QPushButton("Browse...")
                browse.clicked.connect(
                    lambda _c=False, e=edit, f=choices: self._browse(e, f))
                row.addWidget(edit, 1)
                row.addWidget(browse)
                w.edit = edit
            elif kind == "sketch":
                w = self.sketch_combo(int(value or 0))
            elif kind == "face":
                w = SelectionField(self.FACE_PROMPT)
                w.pick_toggled.connect(
                    lambda on: self.host.set_pick_mode("face" if on
                                                       else None))
                w.cleared.connect(self._clear_face)
                self.picker = w
                QtCore.QTimer.singleShot(
                    0, lambda f=w: f.set_picking(True))
            elif kind == "points":
                w = SelectionField("Click sketch points")
                w.setToolTip("Click the sketch's points in the view where "
                             "it goes; none picked: every point")
                from .triad import SketchPointPicker
                self.points = SketchPointPicker(self.host.viewport,
                                                self.doc, self._points_picked)
                w.pick_toggled.connect(self._points_toggled)
                w.cleared.connect(lambda: self._points_picked(
                    self.feature.sketch_id, []))
                QtCore.QTimer.singleShot(
                    0, lambda f=w: f.set_picking(True))
            else:
                raise ValueError(kind)
            if tip:
                w.setToolTip(tip)
            self.widgets[attr] = (w, kind)
            self.form.add(label, w)

    def _points_toggled(self, on) -> None:
        if self.points is None:
            return
        self.points.active = bool(on)
        self.host.set_pick_mode("none" if on else None)
        self.points.draw()

    def _points_picked(self, sketch_id, point_ids) -> None:
        self.feature.point_ids = list(point_ids)
        if sketch_id:
            self.feature.sketch_id = int(sketch_id)
            combo = self.widgets.get("sketch_id")
            if combo is not None:
                combo[0].blockSignals(True)
                combo[0].setCurrentIndex(max(0, combo[0].findData(
                    int(sketch_id))))
                combo[0].blockSignals(False)
        w = self.widgets.get("point_ids")
        if w is not None:
            w[0].set_count(len(point_ids), "point")
        if self.points is not None:
            self.points.set(self.feature.sketch_id, point_ids)
        self.preview()

    def closeEvent(self, event):
        if self._closed and getattr(self, "points", None) is not None:
            self.points.close()
            self.points = None
        super().closeEvent(event)

    def _browse(self, edit, filters) -> None:
        import os
        start = os.path.dirname(edit.text()) or (
            getattr(self.host.document, "base_dir", "") or "")
        path, _ = QtWidgets.QFileDialog.getOpenFileName(
            self, "Pick a picture", start, filters or "All files (*)")
        if path:
            base = getattr(self.host.document, "base_dir", "") or ""
            if base:
                try:
                    rel = os.path.relpath(path, base)
                    if not rel.startswith(".."):
                        path = rel
                except ValueError:
                    pass
            edit.setText(path)
            self.preview()

    def wants_selection(self):
        return "face" if self.picker is not None and self.picker.picking \
            else None

    def _clear_face(self):
        self.feature.refs = RefSet()
        self.picker.set_count(0, "face")
        self.host.viewport.clear_selection()
        self.preview()

    def on_selection(self):
        if self.picker is None or not self.picker.picking \
                or self._in_selection:
            return
        picked = self.host.viewport.selected_faces()
        base = self.host.pick_shape()
        if not picked or base is None:
            return
        self._in_selection = True
        try:
            fresh = RefSet()
            fresh.capture_from(base, "face", picked[-1:])
            self.feature.refs = fresh
            self.picker.set_count(len(fresh), "face")
            self.host.viewport.clear_selection()
        finally:
            self._in_selection = False
        self.preview()

    def load(self):
        for attr, (w, kind) in self.widgets.items():
            value = getattr(self.feature, attr)
            if kind in ("expr", "deg"):
                w.set_text(str(value))
            elif kind == "int":
                w.setValue(int(value))
            elif kind == "bool":
                w.setChecked(bool(value))
            elif kind == "choice":
                w.setCurrentIndex(max(0, w.findData(value)))
            elif kind == "sketch":
                w.setCurrentIndex(max(0, w.findData(int(value or 0))))
            elif kind == "face":
                w.set_count(len(self.feature.refs), "face")
            elif kind == "file":
                w.edit.setText(str(value or ""))
            elif kind == "points":
                w.set_count(len(self.feature.point_ids), "point")
                if self.points is not None:
                    self.points.set(self.feature.sketch_id,
                                    self.feature.point_ids)

    def store(self):
        for attr, (w, kind) in self.widgets.items():
            if kind in ("expr", "deg"):
                setattr(self.feature, attr, w.text())
            elif kind == "int":
                setattr(self.feature, attr, w.value())
            elif kind == "bool":
                setattr(self.feature, attr, w.isChecked())
            elif kind == "choice":
                setattr(self.feature, attr, w.currentData())
            elif kind == "sketch":
                setattr(self.feature, attr, int(w.currentData() or 0))
            elif kind == "file":
                setattr(self.feature, attr, w.edit.text().strip())


_PRINTERS = (("Bambu A1 mini", "Bambu A1 mini"), ("Bambu A1", "Bambu A1"),
             ("Anycubic Kobra 3 Max", "Kobra 3 Max"))
_UPS = (("+Z", "Z up"), ("-Z", "Z down"), ("+X", "X up"), ("-X", "X down"),
        ("+Y", "Y up"), ("-Y", "Y down"))


class BedSplitDialog(FieldsDialog):
    TITLE, ICON = "Split for Bed", "split"
    NOTE = ("Cuts the part into pieces that fit the printer, with holes "
            "for pins at each cut and the pins as bodies to print.")
    FIELDS = (
        ("printer", "Printer", "choice", _PRINTERS, ""),
        ("up", "Printed", "choice", _UPS, "Which way is up on the bed"),
        ("connector", "Join with", "choice",
         (("pins", "Pins"), ("none", "Nothing")), ""),
        ("pin_diameter", "Pin diameter", "expr", None, ""),
        ("pin_depth", "Pin depth", "expr", None, "Into each piece"),
        ("clearance", "Clearance", "expr", None,
         "Added to the pin holes so the printed pins go in"),
    )


class LighteningDialog(FieldsDialog):
    TITLE, ICON = "Lightening", "hole"
    NOTE = ("Windows through a plate, inside a margin round its edge and "
            "every hole; webs under two lines are refused.")
    FIELDS = (
        ("refs", "Face", "face", None, "The face the windows go through"),
        ("pattern", "Pattern", "choice",
         (("square", "Squares"), ("triangle", "Triangles"),
          ("hex", "Honeycomb")),
         "Honeycomb with a depth makes a lattice region"),
        ("cell", "Window", "expr", None, "How big each window is"),
        ("web", "Web", "expr", None, "Material left between windows"),
        ("margin", "Margin", "expr", None,
         "Kept round the edge and every hole"),
        ("corner", "Corner radius", "expr", None, ""),
        ("depth", "Depth", "expr", None, "0 cuts through"),
    )


class FacePatternDialog(FieldsDialog):
    TITLE, ICON = "Face Pattern", "face_pattern"
    FACE_PROMPT = "Select a face, flat or curved"
    NOTE = ("Hexagons, Voronoi and other cells over a face. Round a tube a "
            "whole number of cells goes round, so there is no seam.")

    def __init__(self, host, feature, is_new, snapshot=None):
        from ..core import facepattern as fp
        self.FIELDS = (
            ("refs", "Face", "face", None, "The face the cells go on"),
            ("pattern", "Pattern", "choice", fp.PATTERNS, ""),
            ("mode", "Make", "choice", fp.MODES, ""),
            ("cell", "Cell", "expr", None, "How big a cell is, across its "
             "flats; round a tube a little more or less, to close up"),
            ("web", "Web", "expr", None, "Material between two cells"),
            ("margin", "Margin", "expr", None,
             "Kept clear along the face's edges and holes"),
            ("corner", "Corner radius", "expr", None,
             "Rounded cells take several times longer on a curved face"),
            ("depth", "Depth", "expr", None,
             "How deep, or how high; not used cutting through"),
            ("angle", "Angle", "deg", None, "The pattern turned; not round "
             "a whole tube, where it has to meet itself"),
            ("seed", "Variation", "int", (1, 9999),
             "Voronoi: another number, another layout"),
            ("partial", "Part cells at the edges", "bool", None,
             "Off: only whole cells"),
        )
        super().__init__(host, feature, is_new, snapshot)

    def load(self):
        super().load()
        self._sort_fields()

    def store(self):
        super().store()
        self._sort_fields()

    def _sort_fields(self):
        """Only what the pattern and mode chosen make use of."""
        for attr, used in (("depth", self.feature.mode != "through"),
                           ("seed", self.feature.pattern == "voronoi"),
                           ("corner", self.feature.pattern != "circle")):
            self.widgets[attr][0].setEnabled(used)


class BossDialog(FieldsDialog):
    TITLE, ICON = "Boss", "extrude"
    NOTE = ("A screw post: a round pillar standing up from the part with "
            "a hole down its middle for a screw or a heat insert, and small "
            "triangular ribs round its foot so it does not snap off. Used "
            "where a lid or a board screws onto a printed case. Click the "
            "sketch points where the posts go.")
    FIELDS = (
        ("sketch_id", "Sketch", "sketch", None, ""),
        ("point_ids", "At", "points", None, ""),
        ("outer", "Outside", "expr", None, ""),
        ("hole", "Hole", "expr", None,
         "2.6 takes an M3 forming its own thread; 4.0 an M3 heat insert"),
        ("height", "Height", "expr", None, ""),
        ("hole_depth", "Hole depth", "expr", None, "0: the whole height"),
        ("ribs", "Gussets", "int", (0, 8), ""),
        ("rib_thickness", "Gusset", "expr", None, ""),
        ("rib_length", "Gusset reach", "expr", None, ""),
        ("flip", "Other way", "bool", None, ""),
    )


class SnapFitDialog(FieldsDialog):
    TITLE, ICON = "Snap Fit", "extrude"
    NOTE = "Cantilever hooks at the sketch's points."
    FIELDS = (
        ("sketch_id", "Sketch", "sketch", None, ""),
        ("point_ids", "At", "points", None, ""),
        ("length", "Length", "expr", None, ""),
        ("thickness", "Thickness", "expr", None,
         "1.2 to 2 for PLA or PETG; thicker is stiffer and breaks sooner"),
        ("width", "Width", "expr", None, ""),
        ("style", "Kind", "choice", (("hook", "Hook"),
                                     ("nub", "Tongue with a nub")),
         "A hook catches and holds; a nub clicks into a dimple and lets go "
         "when pulled"),
        ("hook", "Hook", "expr", None, "How far the catch sticks out"),
        ("angle", "Facing", "deg", None, "0 catches toward the sketch's X"),
        ("flip", "Other way", "bool", None, ""),
    )


class GrillDialog(FieldsDialog):
    TITLE, ICON = "Grill", "pattern"
    NOTE = ("Slots through the sketch's region. Staggered slots through "
            "a thin plate make a living hinge.")
    FIELDS = (
        ("sketch_id", "Sketch", "sketch", None, ""),
        ("pattern", "Pattern", "choice",
         (("slots", "Slots"), ("staggered", "Staggered (living hinge)")),
         ""),
        ("slot", "Slot", "expr", None, ""),
        ("web", "Web", "expr", None, ""),
        ("margin", "Margin", "expr", None, ""),
        ("angle", "Angle", "deg", None, ""),
        ("length", "Slot length", "expr", None, "For staggered slots"),
    )


class TabSlotDialog(FieldsDialog):
    TITLE, ICON = "Tab and Slot", "tab_slot"
    NOTE = ("Tabs on one part's edge along the sketch's lines; slots for "
            "them in the other, grown by the clearance."
            " Between two bodies of a part, found by itself: Joint"
            " Between Bodies.")
    FIELDS = (
        ("sketch_id", "Sketch", "sketch", None, ""),
        ("kind", "Make", "choice", (("tab", "Tabs"), ("slot", "Slots")), ""),
        ("count", "How many", "int", (1, 50), "On each line"),
        ("width", "Width", "expr", None, ""),
        ("height", "Height", "expr", None, "The other plate's thickness"),
        ("thickness", "Thickness", "expr", None, "This plate's"),
        ("clearance", "Clearance", "expr", None, "Slots only"),
        ("flip", "Other way", "bool", None, ""),
    )


class PunchDialog(FieldsDialog):
    TITLE, ICON = "Punch", "punch"
    NOTE = ("A punch from the tool library through the sheet at each of "
            "the sketch's points. Your own are added in Punch Library.")

    def __init__(self, host, feature, is_new, snapshot=None):
        from ..core import punches
        self.FIELDS = (
            ("sketch_id", "Sketch", "sketch", None, ""),
            ("point_ids", "At", "points", None, ""),
            ("tool", "Punch", "choice", tuple(
                (p.name, "%s   %s" % (p.name, p.describe()))
                for p in punches.library()), ""),
            ("angle", "Turned", "deg", None, "0 is the sketch's X"),
            ("depth", "Depth", "expr", None, "0 cuts through"),
            ("flip", "Other way", "bool", None, ""),
        )
        super().__init__(host, feature, is_new, snapshot)


def _face_pattern_feature():
    from ..core.facepattern import FacePatternFeature
    return FacePatternFeature


def _punch_feature():
    from ..core.punches import PunchFeature
    return PunchFeature


class DecalDialog(FieldsDialog):
    TITLE, ICON = "Decal", "decal"
    NOTE = ("Click the face, then choose the picture. On a flat face drag "
            "it in the view: the arrows move it, the ring turns it, the "
            "corners size it. It is only seen; the solid is left as it is.")
    FACE_PROMPT = "Select a face"

    def __init__(self, host, feature, is_new, snapshot=None):
        self._triad = None
        self._drag_from = None
        self._pending = False
        super().__init__(host, feature, is_new, snapshot)
        viewport = getattr(host, "viewport", None)
        if viewport is not None:
            from .triad import Triad
            self._triad = Triad(viewport, self._triad_moved,
                                self._triad_done, labels=("", "", ""),
                                scale=True, turn=True)
            self._triad.enabled = [True, True, False]
            QtCore.QTimer.singleShot(0, self._place_triad)

    def on_selection(self):
        had = len(self.feature.refs)
        super().on_selection()
        # the face first, then the picture: asked for at once
        if not had and len(self.feature.refs) and not self.feature.image:
            w = self.widgets.get("image")
            if w is not None:
                QtCore.QTimer.singleShot(
                    0, lambda: self._browse(w[0].edit, self.FIELDS[1][3]))

    def _frame(self):
        """(centre, u, v, n, half width, half height) of the picture on a
        flat face, or None."""
        import numpy as np
        from ..core.printfeatures import _face_frame
        from ..core.printjoints import _image_aspect
        base = self.host.pick_shape()
        if base is None or not len(self.feature.refs) \
                or not self.feature.image_path:
            return None
        try:
            faces, _l = self.feature.refs.resolve_all(base)
            frame = _face_frame(faces[0]) if faces else None
        except Exception:                               # noqa: BLE001
            return None
        if frame is None:
            return None
        o, x, y, n = (np.array(v, dtype=float) for v in frame)
        num = self._number
        a = math.radians(num("angle"))
        u = x * math.cos(a) + y * math.sin(a)
        v = np.cross(n, u)
        w = num("width")
        h = w / max(1e-6, _image_aspect(self.feature.image_path))
        c = o + x * num("x") + y * num("y")
        return c, u, v, n, x, y, w / 2.0, h / 2.0

    def _number(self, attr) -> float:
        w = self.widgets[attr][0]
        try:
            return float(w.value())
        except Exception:                               # noqa: BLE001
            return 0.0

    def _place_triad(self):
        if self._triad is None:
            return
        got = None if self._closed else self._frame()
        if got is None:
            self._triad.place(None)
            return
        c, u, v, n, _x, _y, hw, hh = got
        self._triad.place(tuple(c), [tuple(u), tuple(v), tuple(n)],
                          size=[hw, hh, 0.0])

    def _triad_moved(self, kind, index, amount):
        if self._closed:
            return
        got = self._frame()
        if got is None:
            return
        if self._drag_from is None:
            self._drag_from = {k: self._number(k)
                               for k in ("x", "y", "width", "angle")}
            self._drag_axes = got[1:6]
        start = self._drag_from
        u, v, _n, x, y = self._drag_axes
        out = {}
        if kind == "move":
            along = u if index == 0 else v
            out["x"] = start["x"] + amount * float(along @ x)
            out["y"] = start["y"] + amount * float(along @ y)
        elif kind == "scale":
            out["width"] = max(0.5, start["width"] * amount)
        elif kind == "turn":
            out["angle"] = start["angle"] + amount
        for attr, value in out.items():
            w = self.widgets[attr][0]
            w.blockSignals(True)
            if attr == "angle":
                w.set_text("%g" % round(value, 1))
            else:
                w.set_text(_length_value(value) if abs(value) >= 0.005
                           else "0")
            w.blockSignals(False)
        if not self._pending:
            self._pending = True
            QtCore.QTimer.singleShot(0, self._catch_up)

    def _triad_done(self, kind, index, amount):
        self._triad_moved(kind, index, amount)
        self._drag_from = None

    def _catch_up(self):
        self._pending = False
        if not self._closed:
            self.preview()

    def preview(self):
        super().preview()
        if self._triad is not None and not self._closed:
            self._place_triad()

    def closeEvent(self, event):
        if self._closed and self._triad is not None:
            self._triad.close()
            self._triad = None
        super().closeEvent(event)
    FIELDS = (
        ("refs", "Face", "face", None, "The face it goes on"),
        ("image", "Picture", "file",
         "Pictures (*.png *.jpg *.jpeg);;All files (*)", ""),
        ("width", "Width", "expr", None, "Its height follows the picture"),
        ("x", "Across", "expr", None, "From the face's middle; round a "
         "cylinder, round it"),
        ("y", "Up", "expr", None, "From the face's middle"),
        ("angle", "Turned", "deg", None, "On a flat face"),
    )


class BodyJointDialog(FieldsDialog):
    TITLE, ICON = "Joint Between Bodies", "finger_joint"
    NOTE = ("Model the two plates running into each other at the corner, "
            "or one butting against the other, as two bodies of this "
            "part. Where they meet is found by itself and shared out: "
            "fingers, tabs in slots, dovetails, or a twist lock where a "
            "round body stands on the other, with clearance so they go "
            "together.")

    def __init__(self, host, feature, is_new, snapshot=None):
        names = [("", "Found where they meet")]
        doc = getattr(host, "document", None)
        for b in getattr(doc, "bodies", []) or []:
            label = doc.solid_label(b.name) if hasattr(
                doc, "solid_label") else b.name
            names.append((b.name, label))
        from ..core.printjoints import BodyJointFeature
        self.FIELDS = (
            ("kind", "Joint", "choice", BodyJointFeature.KINDS, ""),
            ("body_a", "Body A", "choice", tuple(names),
             "Gets the slots, and the fingers between B's"),
            ("body_b", "Body B", "choice", tuple(names),
             "Gets the tabs or tails"),
            ("count", "How many", "int", (1, 60),
             "Fingers along the joint, or tabs"),
            ("tab", "Tab width", "expr", None, "Tabs and dovetails"),
            ("angle", "Dovetail angle", "deg", None, "How much a tail "
             "flares"),
            ("clearance", "Clearance", "expr", None,
             "Each side this much short of the other"),
            ("turn", "Twist turn", "deg", None, "A twist lock: how far it "
             "turns to lock"),
            ("diameter", "Twist post", "expr", None, "A twist lock: the "
             "post's diameter, 0 sizes it to where they meet"),
        )
        super().__init__(host, feature, is_new, snapshot)


class KnurlDialog(FieldsDialog):
    TITLE, ICON = "Knurl", "knurl"
    FACE_PROMPT = "Select a round face"
    NOTE = ("Grooves round the outside of a round face, for grip: "
            "straight, or diamond wound both ways, cut into the solid.")
    FIELDS = (
        ("refs", "Face", "face", None, "The round face to knurl"),
        ("pattern", "Pattern", "choice",
         (("diamond", "Diamond"), ("straight", "Straight")), ""),
        ("pitch", "Pitch", "expr", None, "Between grooves, round the face"),
        ("depth", "Depth", "expr", None, "How deep each V goes"),
        ("angle", "Angle", "deg", None, "A diamond's grooves off the axis"),
        ("modelled", "Cut into the solid", "bool", None,
         "On: real grooves, for printing and export (a diamond knurl "
         "takes a while). Off: only drawn on the face, at once, to judge "
         "the look before cutting"),
    )


class TBoltPocketDialog(FieldsDialog):
    TITLE, ICON = "T-Bolt Pocket", "tbolt_pocket"
    NOTE = ("Click the sketch points it goes at: the bolt's hole, and a pocket for "
            "its head or nut below, open to one side to slide it in.")
    FIELDS = (
        ("sketch_id", "Sketch", "sketch", None, ""),
        ("point_ids", "At", "points", None, ""),
        ("bolt", "Bolt", "expr", None, ""),
        ("head", "Head", "expr", None, "Across the head or the nut"),
        ("head_height", "Head height", "expr", None, ""),
        ("depth", "Under the face", "expr", None, "The roof over the head"),
        ("open", "Open for", "expr", None, "How far it runs out sideways"),
        ("angle", "Opens toward", "deg", None, "0 is the sketch's X"),
        ("clearance", "Clearance", "expr", None, ""),
        ("flip", "Other way", "bool", None, ""),
    )


class DovetailDialog(FieldsDialog):
    TITLE, ICON = "Dovetail", "dovetail"
    NOTE = ("Along the sketch's lines: the tongue on one part, the groove "
            "in the other, with clearance."
            " Between two bodies of a part, found by itself: Joint"
            " Between Bodies.")
    FIELDS = (
        ("sketch_id", "Sketch", "sketch", None, ""),
        ("kind", "Make", "choice", (("tongue", "Tongue"),
                                    ("groove", "Groove")), ""),
        ("width", "Width", "expr", None, "At its root"),
        ("height", "Height", "expr", None, ""),
        ("angle", "Angle", "deg", None, "15 holds well and prints"),
        ("clearance", "Clearance", "expr", None, "Grooves only"),
        ("flip", "Other way", "bool", None, ""),
    )


class FingerJointDialog(FieldsDialog):
    TITLE, ICON = "Finger Joint", "finger_joint"
    NOTE = ("Box joint fingers along the sketch's lines: side A on one "
            "plate, side B on the other."
            " Between two bodies of a part, found by itself: Joint"
            " Between Bodies.")
    FIELDS = (
        ("sketch_id", "Sketch", "sketch", None, ""),
        ("side", "Side", "choice", (("a", "A"), ("b", "B")), ""),
        ("count", "Fingers", "int", (2, 60), "Across the line, both sides"),
        ("height", "Height", "expr", None, "The other plate's thickness"),
        ("thickness", "Thickness", "expr", None, "This plate's"),
        ("clearance", "Clearance", "expr", None, ""),
        ("flip", "Other way", "bool", None, ""),
    )


class RibDialog(FieldsDialog):
    TITLE, ICON = "Rib", "rib"
    NOTE = ("A rib along the sketch's lines, down to the next face and out "
            "to the walls.")
    FIELDS = (
        ("sketch_id", "Sketch", "sketch", None, ""),
        ("way", "Type", "choice", (
            ("normal", "Normal to the sketch plane"),
            ("parallel", "Parallel to the sketch plane")),
         "Normal: seen from above, down from the lines. Parallel: seen from "
         "the side, filling what is between the line and the part"),
        ("thickness", "Thickness", "expr", None, "About 0.6 of the wall"),
        ("height", "Height", "expr", None, "0: down to the next face"),
        ("extend", "Out to the walls", "bool", None, ""),
        ("flip", "Other way", "bool", None, ""),
    )


class RestDialog(FieldsDialog):
    TITLE, ICON = "Rest (Pad or Pocket)", "rest"
    NOTE = ("A flat pad shaped like the sketched region: Raised stands it "
            "up off the face (a landing for a switch, a label, a foot), "
            "Recessed sinks it in (a pocket for a magnet, a rubber foot, a "
            "nameplate). Its sides lean in by the draft so it prints and "
            "moulds cleanly.")
    FIELDS = (
        ("sketch_id", "Sketch", "sketch", None, ""),
        ("kind", "Make", "choice", (("raise", "Raised"),
                                    ("recess", "Recessed")), ""),
        ("height", "Height", "expr", None, ""),
        ("draft", "Draft", "deg", None, "Its sides lean in"),
    )


class TwistLockDialog(FieldsDialog):
    TITLE, ICON = "Twist Lock", "twist_lock"
    NOTE = ("A bayonet at the sketch's point: lugs on the spigot, L slots "
            "in the socket they turn into.")
    FIELDS = (
        ("sketch_id", "Sketch", "sketch", None, ""),
        ("point_ids", "At", "points", None, ""),
        ("kind", "Make", "choice", (("spigot", "Spigot"),
                                    ("socket", "Socket")), ""),
        ("diameter", "Diameter", "expr", None, ""),
        ("lugs", "Lugs", "int", (1, 8), ""),
        ("lug_width", "Lug width", "expr", None, ""),
        ("lug_height", "Lug height", "expr", None, "How far it stands out"),
        ("lug_thickness", "Lug thickness", "expr", None, "Along the axis"),
        ("at", "Lug at", "expr", None, "Up from the sketch"),
        ("turn", "Turn", "deg", None, ""),
        ("clearance", "Clearance", "expr", None, ""),
        ("flip", "Other way", "bool", None, ""),
    )


class LipDialog(FieldsDialog):
    TITLE, ICON = "Lip", "shell"
    NOTE = ("Pick the rim of a shelled case: a lip on one half, the "
            "groove on the other.")
    FIELDS = (
        ("refs", "Rim", "face", None, ""),
        ("kind", "Make", "choice", (("lip", "Lip"), ("groove", "Groove")),
         ""),
        ("height", "Height", "expr", None, ""),
        ("clearance", "Clearance", "expr", None, ""),
    )


class HingeDialog(FieldsDialog):
    TITLE, ICON = "Hinge", "revolve"
    NOTE = ("A hinge that prints assembled, along X: two leaves, "
            "the pin free in every other knuckle.")
    FIELDS = (
        ("length", "Length", "expr", None, ""),
        ("knuckles", "Knuckles", "int", (3, 15), "Odd: both ends on one "
         "leaf"),
        ("diameter", "Knuckle", "expr", None, ""),
        ("pin", "Pin", "expr", None, ""),
        ("leaf", "Leaf width", "expr", None, ""),
        ("thickness", "Leaf thickness", "expr", None, ""),
        ("clearance", "Clearance", "expr", None,
         "Round the pin and between the knuckles: 0.3 to 0.5 prints free"),
    )


class CouponDialog(FieldsDialog):
    TITLE, ICON = "Calibration Coupon", "hole"
    NOTE = ("A strip of holes or pegs round a nominal size, each "
            "labelled; print it and the one that fits is your fit.")
    FIELDS = (
        ("kind", "Of", "choice", (("hole", "Holes"), ("peg", "Pegs")), ""),
        ("nominal", "Nominal", "expr", None, ""),
        ("start", "From", "expr", None, "Off nominal, the first one"),
        ("step", "Step", "expr", None, ""),
        ("count", "How many", "int", (2, 20), ""),
        ("thickness", "Thickness", "expr", None, ""),
    )


class EdgeOpDialog(FeatureDialog):
    """Shared base for fillet and chamfer."""

    noun = "edge"
    size_label = "Radius"

    def build(self):
        self.picker = SelectionField("Select edges")
        self.picker.pick_toggled.connect(self._toggle_pick)
        self.picker.cleared.connect(self._clear)
        self.form.add("Edges", self.picker)

        self.all_edges = QtWidgets.QCheckBox("All edges of the body")
        self.bind(self.all_edges)
        self.form.add("", self.all_edges)

        self.size = self.expression(self._size_value())
        self.form.add(self.size_label, self.size)
        # shown when the size asked for will not go on: the one that will
        self.use_largest = QtWidgets.QPushButton()
        self.use_largest.setObjectName("use_largest")
        self.use_largest.clicked.connect(self._take_largest)
        self.use_largest.setAutoDefault(False)
        self.use_largest.hide()
        self.form.add("", self.use_largest)

        self.all_edges.toggled.connect(self._sync_enabled)
        QtCore.QTimer.singleShot(0, lambda: self.picker.set_picking(True))

    def _size_value(self) -> str:
        return "2"

    def _sync_enabled(self):
        on = not self.all_edges.isChecked()
        self.picker.setEnabled(on)
        if not on:
            self.picker.set_picking(False)

    def wants_selection(self):
        return "edge" if self.picker.picking else None

    def _toggle_pick(self, on: bool):
        self.host.set_pick_mode("edge" if on else None)

    def _clear(self):
        self.feature.refs = RefSet()
        # a rule the edges were picked by goes with them
        self.feature.query = None
        self.picker.set_count(0, self.noun)
        self.host.viewport.clear_selection()
        self.preview()

    def on_selection(self):
        """Each pick *adds* to the set, the way Inventor's fillet dialog works.

        Accumulating here rather than reading the viewport's selection is what
        makes multi-edge picking possible at all: the live preview rebuilds the
        body after every pick, which necessarily clears the OCCT selection.
        """
        if not self.picker.picking or self._in_selection:
            return
        picked = self.host.viewport.selected_edges()
        if not picked:
            return
        base = self.host.pick_shape()
        if base is None:
            return

        self._in_selection = True
        try:
            # Picked by hand from here on: a rule the edges were chosen
            # by (an agent's, see edgequery) would otherwise go on
            # overriding the clicks. What it found is kept as the start.
            self.feature.query = None
            fresh = RefSet()
            fresh.capture_from(base, "edge", picked)
            for ref in fresh:
                existing = self._matching_ref(ref)
                if existing is not None:
                    self.feature.refs.refs.remove(existing)  # click again to drop
                else:
                    self.feature.refs.add(ref)

            self.picker.set_count(len(self.feature.refs), self.noun)
            self.host.viewport.clear_selection()
        finally:
            self._in_selection = False
        self.preview()

    def _matching_ref(self, ref):
        import math
        for existing in self.feature.refs:
            if existing.same_as(ref):
                return existing
        return None

    def load(self):
        self.picker.set_count(len(self.feature.refs), self.noun)
        self.all_edges.setChecked(self.feature.all_edges)
        self._sync_enabled()

    # The edges picked stay lit, thick and on top, for as long as the
    # dialog is open: the preview alone shows the rounded result, where
    # which edges were actually taken, or a neighbour clicked by mistake,
    # could only be guessed at.

    def preview(self):
        super().preview()
        self._offer_largest()
        self._mark_edges()

    def _offer_largest(self) -> None:
        fits = getattr(self.feature, "largest", None) \
            if self.feature.error else None
        self.use_largest.setVisible(bool(fits))
        if fits:
            size = unitlib.length_text(fits, self.doc.units)
            if getattr(self.feature, "largest_sure", True):
                self.use_largest.setText("Use %s, the largest that fits"
                                         % size)
                self.use_largest.setToolTip("The largest size that works on "
                                            "these edges")
            else:
                self.use_largest.setText("Use %s, at least this fits" % size)
                self.use_largest.setToolTip(
                    "This size works on these edges; a larger one may too")

    def _take_largest(self) -> None:
        fits = getattr(self.feature, "largest", None)
        if not fits:
            return
        unit = unitlib.known(self.doc.units)
        # rounded down in the document's unit, so it still fits
        step = 10.0 ** (math.floor(math.log10(
            unitlib.to_unit(fits, unit))) - 3)
        shown = math.floor(unitlib.to_unit(fits, unit) / step + 1e-6) * step
        self.size.set_text("%.6g" % shown if unit == "mm"
                           else "%.6g %s" % (shown, unit))
        self.preview()

    def _mark_edges(self) -> None:
        vp = getattr(self.host, "viewport", None)
        if vp is None:
            return
        vp.remove_drawn(getattr(self, "_edge_marks", []))
        self._edge_marks = []
        if self._closed or self.all_edges.isChecked():
            vp.redraw()
            return
        base = self.host.pick_shape()
        if base is None or not len(self.feature.refs):
            vp.redraw()
            return
        try:
            edges, _lost = self.feature.refs.resolve_all(base)
        except Exception:
            edges = []
        with vp.collecting() as drawn:
            for edge in edges:
                vp.draw_shape(edge, C.highlight, 4.0)
        vp.on_top(drawn)
        self._edge_marks = drawn
        vp.redraw()

    def closeEvent(self, event: QtGui.QCloseEvent) -> None:
        if self._closed:
            vp = getattr(self.host, "viewport", None)
            if vp is not None:
                vp.remove_drawn(getattr(self, "_edge_marks", []))
                self._edge_marks = []
                vp.redraw()
        super().closeEvent(event)


class FilletDialog(EdgeOpDialog):
    LAYOUT = (
        ("Selection Sets", (("Edges", "picker"), ("Radius", "size"),
                            (None, "use_largest"), (None, "all_edges"))),
        ("Advanced Properties", (("End Radius", "end_radius"),)),
    )

    EXTRA = ("end_radius", "radius2")
    size_label = "Radius"

    def __init__(self, host, feature, is_new, snapshot=None):
        super().__init__(host, feature, "Fillet", "fillet", is_new, snapshot)

    def _size_value(self):
        return self.feature.radius

    def build(self):
        super().build()
        # Inventor's variable fillet at its simplest: start and end radius
        self.end_radius = self.expression(self.feature.radius2 or "",
                                          optional="same as Radius")
        self.end_radius.setToolTip(
            "Leave empty for the same radius all along. A value makes the "
            "round grow from Radius at each edge's start to this at its end")
        self.form.add("End radius", self.end_radius)

    def load(self):
        super().load()
        self.size.set_text(self.feature.radius)
        self.end_radius.set_text(self.feature.radius2 or "")

    def store(self):
        self.feature.radius = self.size.text()
        self.feature.radius2 = self.end_radius.text().strip()
        self.feature.all_edges = self.all_edges.isChecked()


class ChamferDialog(EdgeOpDialog):
    LAYOUT = (
        ("Input Geometry", (("Edges", "picker"), (None, "all_edges"))),
        ("Behavior", (("Method", "method"), ("Distance", "size"),
                      (None, "use_largest"), ("Distance 2", "second"),
                      (None, "flip"))),
    )
    size_label = "Distance"
    KINDS = (("distance", "Distance"), ("two", "Two distances"),
             ("angle", "Distance and angle"))

    def __init__(self, host, feature, is_new, snapshot=None):
        super().__init__(host, feature, "Chamfer", "chamfer", is_new, snapshot)

    def _size_value(self):
        return self.feature.distance

    def build(self):
        super().build()
        # Inventor's three chamfers
        self.kind = QtWidgets.QComboBox()
        for key, text in self.KINDS:
            self.kind.addItem(text, key)
        self.bind(self.kind)
        # Inventor's three buttons work the list, which is kept unseen
        self.kind.setParent(self)
        self.kind.hide()
        self.method = SegmentedControl([
            ("distance", "sign:chamfer_equal", "Distance"),
            ("angle", "sign:chamfer_angle", "Distance and Angle"),
            ("two", "sign:chamfer_two", "Two Distances")])
        self.method.changed.connect(lambda key: self.kind.setCurrentIndex(
            self.kind.findData(key)))
        self.form.add("Method", self.method)
        self.second = self.expression(self.feature.distance2
                                      or self.feature.angle or "",
                                      optional="same as Distance")
        self.form.add("Second", self.second)
        self.flip = QtWidgets.QCheckBox("Measure from the other face")
        self.bind(self.flip)
        self.form.add("", self.flip)
        self.kind.currentIndexChanged.connect(self._sync_kind)

    def _sync_kind(self, *_args):
        key = self.kind.currentData()
        self.method.set_value(key)
        self.form.set_visible(self.second, key != "distance")
        self.form.set_visible(self.flip, key != "distance")
        self.form.set_label(self.second, "Angle" if key == "angle"
                            else "Distance 2")
        self.form.set_label(self.size, "Distance 1" if key == "two"
                            else "Distance")
        self.second.setToolTip("Angle, degrees from the first face"
                               if key == "angle" else
                               "Distance along the other face")

    def load(self):
        super().load()
        self.size.set_text(self.feature.distance)
        key = ("angle" if str(self.feature.angle).strip() else "two"
               if str(self.feature.distance2).strip() else "distance")
        self.kind.setCurrentIndex(max(0, self.kind.findData(key)))
        self.second.set_text(self.feature.angle or self.feature.distance2
                             or "")
        self.flip.setChecked(bool(self.feature.flip))
        self._sync_kind()

    def store(self):
        self.feature.distance = self.size.text()
        key = self.kind.currentData()
        second = self.second.text().strip()
        self.feature.distance2 = second if key == "two" else ""
        self.feature.angle = second if key == "angle" else ""
        self.feature.flip = self.flip.isChecked() and key != "distance"
        self.feature.all_edges = self.all_edges.isChecked()


class ShellDialog(FeatureDialog):
    LAYOUT = (
        ("Behavior", (("Direction", "direction"), ("Remove", "picker"),
                      ("Thickness", "thickness"))),
        ("Thickness Override Sets", (("Faces", "unique_picker"),
                                     ("Thickness", "unique_thickness"))),
    )
    EXTRA = ("unique_picker", "unique_thickness", "unique_refs")

    def __init__(self, host, feature, is_new, snapshot=None):
        super().__init__(host, feature, "Shell", "shell", is_new, snapshot)

    def build(self):
        self.picker = SelectionField("Select faces")
        self.picker.pick_toggled.connect(
            lambda on: self.host.set_pick_mode("face" if on else None))
        self.picker.cleared.connect(self._clear)
        self.form.add("Open faces", self.picker)

        hint = QtWidgets.QLabel("Faces picked here are removed, leaving the "
                                "body open.")
        hint.setProperty("hint", True)
        hint.setWordWrap(True)
        self.form.add("", hint)

        self.thickness = self.expression(self.feature.thickness)
        self.form.add("Wall", self.thickness)
        self.direction = SegmentedControl([
            ("inside", "dir_flipped", "Inside - the wall goes into the "
                                      "body, which keeps its size"),
            ("outside", "dir_default", "Outside - the wall goes round the "
                                       "body, which becomes the hollow"),
            ("both", "dir_symmetric", "Both - half the wall each way")])
        self.bind(self.direction)
        self.form.add("Direction", self.direction)

        self.form.add_separator()
        self.unique_picker = SelectionField("Select faces", needed=False)
        self.unique_picker.pick_toggled.connect(self._unique_toggled)
        self.unique_picker.cleared.connect(self._clear_unique)
        self.unique_picker.setToolTip(
            "Faces whose wall is its own thickness: a thicker floor, a "
            "thinner rim")
        self.form.add("Unique faces", self.unique_picker)
        self.unique_thickness = self.expression(self.feature.unique_thickness)
        self.form.add("Their wall", self.unique_thickness)
        self.picker.pick_toggled.connect(self._open_toggled)

        QtCore.QTimer.singleShot(0, lambda: self.picker.set_picking(True))

    def _open_toggled(self, on):
        if on and self.unique_picker.picking:
            self.unique_picker.set_picking(False)

    def _unique_toggled(self, on):
        if on and self.picker.picking:
            self.picker.set_picking(False)
        self.host.set_pick_mode("face" if on or self.picker.picking
                                else None)

    def wants_selection(self):
        return "face" if (self.picker.picking
                          or self.unique_picker.picking) else None

    def _clear_unique(self):
        self.feature.unique_refs = RefSet()
        self.unique_picker.set_count(0, "face")
        self.host.viewport.clear_selection()
        self.preview()

    def _clear(self):
        self.feature.refs = RefSet()
        self.picker.set_count(0, "face")
        self.host.viewport.clear_selection()
        self.preview()

    def on_selection(self):
        # additive, for the same reason as the fillet/chamfer picker
        unique = self.unique_picker.picking
        if not (self.picker.picking or unique) or self._in_selection:
            return
        target = self.feature.unique_refs if unique else self.feature.refs
        field_ = self.unique_picker if unique else self.picker
        picked = self.host.viewport.selected_faces()
        if not picked:
            return
        base = self.host.pick_shape()
        if base is None:
            return

        import math
        self._in_selection = True
        try:
            fresh = RefSet()
            fresh.capture_from(base, "face", picked)
            for ref in fresh:
                match = next((e for e in target
                              if e.same_as(ref)), None)
                if match is not None:
                    target.refs.remove(match)
                else:
                    target.add(ref)

            field_.set_count(len(target), "face")
            self.host.viewport.clear_selection()
        finally:
            self._in_selection = False
        self.preview()

    def load(self):
        self.picker.set_count(len(self.feature.refs), "face")
        self.thickness.set_text(self.feature.thickness)
        self.direction.set_value(self.feature.direction)
        self.unique_picker.set_count(len(self.feature.unique_refs), "face")
        self.unique_thickness.set_text(self.feature.unique_thickness)

    def store(self):
        self.feature.thickness = self.thickness.text()
        self.feature.direction = self.direction.value() or "inside"
        self.feature.unique_thickness = self.unique_thickness.text()


class ThreadDialog(FeatureDialog):
    """Inventor's Thread: pick round faces, a shaft or a hole; the size
    is matched to the face (a 16 mm face is M16), and can be changed, or
    made Custom at any diameter for tube that is not a standard size;
    pitch and hand are yours.  Cosmetic: the solid stays as it is."""

    def __init__(self, host, feature, is_new, snapshot=None):
        super().__init__(host, feature, "Thread", "thread", is_new, snapshot)

    LAYOUT = (
        ("Input Geometry", (("Face", "picker"),)),
        ("Threads", (("Type", "standard"), ("Size", "size"),
                     ("Diameter", "diameter"), ("Pitch", "pitch"),
                     ("Direction", "hand"))),
        ("Behavior", ((None, "full"), ("Depth", "length"),
                      ("Offset", "offset"))),
        ("Advanced Properties", ((None, "modelled"), ("Profile", "profile"),
                                 ("Clearance", "clearance"))),
    )

    def _sync_modelled(self) -> None:
        on = self.modelled.isChecked()
        self.profile.setEnabled(on)
        self.clearance.setEnabled(on)

    def build(self):
        from ..core import threads
        self.threads = threads
        self.picker = SelectionField("Select faces")
        self.picker.pick_toggled.connect(
            lambda on: self.host.set_pick_mode("face" if on else None))
        self.picker.cleared.connect(self._clear)
        self.form.add("Faces", self.picker)
        hint = QtWidgets.QLabel("A shaft or a hole. The size follows the "
                                "face; change it if the tube is not "
                                "standard.")
        hint.setProperty("hint", True)
        hint.setWordWrap(True)
        self.form.add("", hint)

        self.standard = QtWidgets.QComboBox()
        for name in (threads.METRIC, threads.PIPE, threads.CUSTOM):
            self.standard.addItem(name)
        self.form.add("Type", self.standard)
        self.size = QtWidgets.QComboBox()
        self.form.add("Size", self.size)
        self.diameter = QtWidgets.QDoubleSpinBox()
        self.diameter.setRange(0.5, 1000.0)
        self.diameter.setDecimals(3)
        self.diameter.setSuffix(" mm")
        self.form.add("Diameter", self.diameter)
        self.pitch = QtWidgets.QDoubleSpinBox()
        self.pitch.setRange(0.05, 20.0)
        self.pitch.setDecimals(3)
        self.pitch.setSingleStep(0.25)
        self.pitch.setSuffix(" mm")
        self.form.add("Pitch", self.pitch)
        self.hand = QtWidgets.QComboBox()
        self.hand.addItem("Right hand", False)
        self.hand.addItem("Left hand", True)
        self.form.add("Direction", self.hand)
        self.full = QtWidgets.QCheckBox("Full length")
        self.form.add("", self.full)
        self.length = self.expression(self.feature.length)
        self.form.add("Length", self.length)
        self.offset = self.expression(self.feature.offset)
        self.form.add("Offset", self.offset)

        self.form.add_separator()
        self.modelled = QtWidgets.QCheckBox("Modelled, to print")
        self.modelled.setToolTip("Cut the thread for real instead of "
                                 "drawing it: a bolt or nut that prints")
        self.bind(self.modelled)
        self.form.add("", self.modelled)
        self.profile = QtWidgets.QComboBox()
        self.profile.addItem("ISO 60 degrees", "iso")
        self.profile.addItem("Printable 90 degrees", "printable")
        self.profile.setToolTip("Printable: flanks at 45 degrees, so the "
                                "thread prints standing up without "
                                "sagging, and a little shallower")
        self.bind(self.profile)
        self.form.add("Profile", self.profile)
        self.clearance = self.expression(self.feature.clearance)
        self.clearance.setToolTip("Opens the thread up so a printed bolt "
                                  "and nut go together: 0.2 to 0.4")
        self.form.add("Clearance", self.clearance)
        self.modelled.toggled.connect(self._sync_modelled)

        self.standard.currentIndexChanged.connect(lambda _i: self._sizes())
        self.size.currentIndexChanged.connect(lambda _i: self._size_chosen())
        self.full.toggled.connect(lambda on: self.length.setEnabled(not on))
        for w in (self.diameter, self.pitch):
            w.valueChanged.connect(lambda _v: self.preview())
        self.hand.currentIndexChanged.connect(lambda _i: self.preview())
        self.full.toggled.connect(lambda _on: self.preview())
        QtCore.QTimer.singleShot(0, lambda: self.picker.set_picking(True))

    # -- sizes -----------------------------------------------------------

    def _sizes(self, keep: str = "") -> None:
        std = self.standard.currentText()
        self.size.blockSignals(True)
        self.size.clear()
        for s in self.threads.sizes(std):
            self.size.addItem(s.designation, s)
        self.size.blockSignals(False)
        custom = std == self.threads.CUSTOM
        self.size.setEnabled(not custom)
        self.diameter.setEnabled(custom)
        if keep:
            i = self.size.findText(keep)
            if i >= 0:
                self.size.setCurrentIndex(i)
        if not custom:
            self._size_chosen()

    def _size_chosen(self) -> None:
        s = self.size.currentData()
        if s is None:
            return
        self.diameter.setValue(s.diameter)
        self.pitch.setValue(s.pitch)
        self.preview()

    def match_face(self, diameter: float) -> None:
        """Set the size to the one a face of this diameter takes."""
        s = self.threads.match(diameter, self.threads.METRIC)
        if s.standard == self.threads.CUSTOM:
            pipe = self.threads.match(diameter, self.threads.PIPE, 0.03)
            if pipe.standard != self.threads.CUSTOM:
                s = pipe
        self.standard.blockSignals(True)
        self.standard.setCurrentText(s.standard)
        self.standard.blockSignals(False)
        self._sizes(keep=s.designation)
        if s.standard == self.threads.CUSTOM:
            self.diameter.setValue(diameter)
            self.pitch.setValue(s.pitch)

    # -- picking ---------------------------------------------------------

    def wants_selection(self):
        return "face" if self.picker.picking else None

    def _clear(self):
        self.feature.refs = RefSet()
        self.picker.set_count(0, "face")
        self.host.viewport.clear_selection()
        self.preview()

    def on_selection(self):
        if not self.picker.picking or self._in_selection:
            return
        picked = self.host.viewport.selected_faces()
        if not picked:
            return
        base = self.host.pick_shape()
        if base is None:
            return
        self._in_selection = True
        try:
            first_pick = not len(self.feature.refs)
            fresh = RefSet()
            fresh.capture_from(base, "face", picked)
            for ref in fresh:
                match = next((e for e in self.feature.refs
                              if e.same_as(ref)), None)
                if match is not None:
                    self.feature.refs.refs.remove(match)
                else:
                    self.feature.refs.add(ref)
            self.picker.set_count(len(self.feature.refs), "face")
            self.host.viewport.clear_selection()
            if first_pick:
                mark = self.threads.mark_for_face(picked[0])
                if mark is not None:
                    self.match_face(2.0 * mark.radius)
        finally:
            self._in_selection = False
        self.preview()

    def load(self):
        self.picker.set_count(len(self.feature.refs), "face")
        f = self.feature
        self.standard.setCurrentText(f.standard or self.threads.METRIC)
        self._sizes(keep=f.designation.split("x")[0] if f.designation
                    else "")
        if f.diameter:
            self.diameter.setValue(f.diameter)
        if f.pitch:
            self.pitch.setValue(f.pitch)
        self.hand.setCurrentIndex(1 if f.left_hand else 0)
        self.full.setChecked(f.full_length)
        self.length.setEnabled(not f.full_length)
        self.length.set_text(f.length)
        self.offset.set_text(f.offset)
        self.modelled.setChecked(f.modelled)
        self.profile.setCurrentIndex(max(0, self.profile.findData(
            f.profile)))
        self.clearance.set_text(f.clearance)
        self._sync_modelled()

    def store(self):
        f = self.feature
        f.standard = self.standard.currentText()
        s = self.size.currentData()
        f.diameter = self.diameter.value()
        f.pitch = self.pitch.value()
        if f.standard == self.threads.CUSTOM or s is None:
            f.designation = "M%gx%g" % (f.diameter, f.pitch)
        else:
            f.designation = self.threads.designation(s, f.pitch)
        f.left_hand = bool(self.hand.currentData())
        f.full_length = self.full.isChecked()
        f.length = self.length.text()
        f.offset = self.offset.text()
        f.modelled = self.modelled.isChecked()
        f.profile = self.profile.currentData() or "iso"
        f.clearance = self.clearance.text()


class AxisField(QtWidgets.QWidget):
    """Inventor's direction pick: quick buttons for the origin's own, or
    something picked in the view or the tree, and a flip.

    For a direction or an axis the buttons are X, Y and Z and a pick is a
    straight edge, a round edge or face, a flat face or a work axis; for a
    mirror plane they are XY, XZ and YZ and a pick is a flat face or a
    work plane.  A pick wins over a name, the way the feature reads it.
    """

    changed = QtCore.Signal()

    def __init__(self, dialog: "FeatureDialog", names, noun: str,
                 tree_kind: str, flip: bool = True) -> None:
        super().__init__()
        self.dialog = dialog
        self.noun = noun
        self.tree_kind = tree_kind
        self.name = names[0]
        self.ref = RefSet()
        self.flipped = False
        row = QtWidgets.QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(3)
        self.buttons: Dict[str, QtWidgets.QToolButton] = {}
        for name in names:
            button = QtWidgets.QToolButton()
            button.setText(name)
            button.setCheckable(True)
            button.setFixedSize(30, 26)
            button.setToolTip("The origin's %s %s" % (name, noun))
            button.clicked.connect(lambda _=False, n=name: self.set_name(n))
            row.addWidget(button)
            self.buttons[name] = button
        mode = "project" if noun != "plane" else "face"
        self.pick = dialog.pick_field("Select", noun, mode, self._from_view,
                                      self._from_tree)
        self.pick.button.setMinimumWidth(72)
        self.pick.cleared.connect(lambda: self.set_name(names[0]))
        self.pick.setToolTip(
            "Pick %s in the view or the tree" % (
                "a flat face or a work plane" if noun == "plane" else
                "a straight edge, a round edge or face, a flat face or a "
                "work axis"))
        row.addWidget(self.pick, 1)
        self.flip_button = None
        if flip:
            self.flip_button = QtWidgets.QToolButton()
            self.flip_button.setIcon(icons.icon("dir_flipped", 18))
            self.flip_button.setCheckable(True)
            self.flip_button.setFixedSize(30, 26)
            self.flip_button.setToolTip("Flip: the other way")
            self.flip_button.toggled.connect(self._flip)
            row.addWidget(self.flip_button)
        self._show()

    def set_name(self, name: str) -> None:
        self.name = name
        self.ref = RefSet()
        self._show()
        self.changed.emit()

    def set_value(self, name: str, ref: RefSet, flipped: bool = False) -> None:
        self.name = name or self.name
        self.ref = ref if ref is not None else RefSet()
        self.flipped = flipped
        if self.flip_button is not None:
            self.flip_button.blockSignals(True)
            self.flip_button.setChecked(flipped)
            self.flip_button.blockSignals(False)
        self._show()

    def _flip(self, on: bool) -> None:
        self.flipped = on
        self.changed.emit()

    def _show(self) -> None:
        picked = bool(len(self.ref))
        for name, button in self.buttons.items():
            button.setChecked(not picked and name == self.name)
        if picked:
            text = "a picked %s" % ("face" if self.noun == "plane"
                                    else "edge or face")
        elif self.name in self.buttons:
            text = "%s %s" % (self.name, self.noun)
        else:
            text = self.name
        self.pick.count.setText(text)

    def _from_view(self, shapes) -> None:
        from ..core.features import axis_from_shape, plane_from_face
        from OCP.TopAbs import TopAbs_FACE
        base = self.dialog.host.pick_shape()
        if base is None:
            return
        for shape in shapes:
            if self.noun == "plane":
                if (shape.ShapeType() != TopAbs_FACE
                        or plane_from_face(shape) is None):
                    continue
                kind = "face"
            else:
                if axis_from_shape(shape) is None:
                    continue
                kind = ("face" if shape.ShapeType() == TopAbs_FACE
                        else "edge")
            ref = RefSet()
            ref.capture_from(base, kind, [shape])
            if len(ref):
                self.ref = ref
                self._show()
                self.pick.set_picking(False)
                self.changed.emit()
                return

    def _from_tree(self, kind: str, key: str) -> bool:
        from ..core.features import WorkAxisFeature, WorkPlaneFeature
        if kind == "feature":
            # a work axis or work plane is a feature row of its own
            try:
                made = self.dialog.doc.feature(int(key))
            except (TypeError, ValueError):
                made = None
            wanted = (WorkPlaneFeature if self.noun == "plane"
                      else WorkAxisFeature)
            if not isinstance(made, wanted):
                return False
            key = made.name
        elif kind != self.tree_kind:
            return False
        self.set_name(str(key))
        self.pick.set_picking(False)
        return True


class EndField(QtWidgets.QWidget):
    """Where an extrusion starts or stops: a plane off the list, or picked
    in the tree, or a face, or a corner of the part, picked in the view.

    A pick wins over the list, which stands aside until it is cleared, the
    way the feature reads it.  ``blank`` is what the list says for nothing
    chosen, the sketch's own plane for From; without it a plane is always
    chosen.
    """

    changed = QtCore.Signal()

    def __init__(self, dialog: "FeatureDialog", current: str,
                 blank: Optional[str] = None, points: bool = False,
                 curved: bool = True) -> None:
        super().__init__()
        self.dialog = dialog
        self.points = points
        self.curved = curved
        self.ref = RefSet()
        row = QtWidgets.QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(6)
        # the list previews by itself when it changes, as every combo does
        self.combo = dialog.plane_combo(current)
        if blank is not None:
            self.combo.blockSignals(True)
            self.combo.insertItem(0, icons.icon("sketch", 15), blank, "")
            if not current:
                self.combo.setCurrentIndex(0)
            self.combo.blockSignals(False)
        row.addWidget(self.combo, 1)
        mode = "face_vertex" if points else "face"
        self.pick = dialog.pick_field("Select", "face", mode, self._from_view,
                                      self._from_tree)
        self.pick.button.setMinimumWidth(72)
        # editing in place, the To end may be a face of the part beside
        # this one, which the view does not offer as a pick (GitHub #49)
        self.outside = blank is None and hasattr(dialog.feature,
                                                 "set_outside_face")
        self.pick.takes_misses = self.outside
        self.pick.needed = False
        self.pick.words_changed()
        self.pick.cleared.connect(self._clear)
        self.pick.setToolTip(
            "Pick %s in the view, or a plane in the tree" % (
                "a face or a corner of the part" if points else
                "a face of the part" if curved else
                "a flat face of the part"))
        row.addWidget(self.pick)
        self._show()

    @property
    def name(self) -> str:
        return "" if len(self.ref) or self._outside_on() \
            else (self.combo.currentData() or "")

    def _outside_on(self) -> bool:
        return self.outside and bool(self.dialog.feature.to_outside)

    def _drop_outside(self) -> None:
        if self._outside_on():
            self.dialog.feature.set_outside_face(None)

    def is_set(self) -> bool:
        return bool(len(self.ref) or self._outside_on()
                    or self.combo.currentData())

    def set_value(self, name: str, ref: Optional[RefSet]) -> None:
        self.ref = ref if ref is not None else RefSet()
        pos = self.combo.findData(name or "")
        if pos >= 0:
            self.combo.blockSignals(True)
            self.combo.setCurrentIndex(pos)
            self.combo.blockSignals(False)
        self._show()

    def _show(self) -> None:
        picked = bool(len(self.ref))
        outside = self._outside_on() and not picked
        self.combo.setEnabled(not picked and not outside)
        if outside:
            self.pick.count.setText(
                "a face of %s" % (self.dialog.feature.to_outside_label
                                  or "another part"))
        elif picked:
            kind = self.ref.refs[0].kind
            self.pick.count.setText("a picked %s" % (
                "point" if kind == "vertex" else kind))
        else:
            self.pick.count.setText("")

    def _clear(self) -> None:
        self.ref = RefSet()
        self._drop_outside()
        self._show()
        self.changed.emit()

    def _from_outside(self) -> bool:
        """A face of a part beside this one, editing in place, under the
        click and nearer than anything of this part."""
        host = self.dialog.host
        pos = getattr(host.viewport, "_press_pos", None)
        finder = getattr(host, "neighbour_face_at", None)
        if not self.outside or pos is None or finder is None:
            return False
        found = finder(pos.x(), pos.y())
        if found is None:
            return False
        face, occurrence = found
        if not host.take_outside_face(self.dialog.feature, face, occurrence):
            return False
        self.ref = RefSet()
        self._show()
        self.pick.set_picking(False)
        self.changed.emit()
        return True

    def _from_view(self, shapes) -> None:
        from ..core.features import plane_from_face
        from OCP.TopAbs import TopAbs_FACE, TopAbs_VERTEX
        if self._from_outside():
            return
        base = self.dialog.host.pick_shape()
        if base is None:
            return
        if shapes:
            self._drop_outside()
        for shape in shapes:
            if shape.ShapeType() == TopAbs_VERTEX and self.points:
                kind = "vertex"
            elif shape.ShapeType() == TopAbs_FACE and (
                    self.curved or plane_from_face(shape) is not None):
                kind = "face"
            else:
                continue
            ref = RefSet()
            ref.capture_from(base, kind, [shape])
            if len(ref):
                self.ref = ref
                self._show()
                self.pick.set_picking(False)
                self.changed.emit()
                return

    def _from_tree(self, kind: str, key: str) -> bool:
        from ..core.features import WorkPlaneFeature
        if kind == "feature":
            try:
                made = self.dialog.doc.feature(int(key))
            except (TypeError, ValueError):
                made = None
            if not isinstance(made, WorkPlaneFeature):
                return False
            key = made.name
        elif kind != "plane":
            return False
        pos = self.combo.findData(str(key))
        if pos < 0:
            return False
        self._drop_outside()
        self.ref = RefSet()
        self.combo.setCurrentIndex(pos)
        self._show()
        self.pick.set_picking(False)
        self.changed.emit()
        return True


class PatternDialog(FeatureDialog):
    """Inventor's Rectangular and Circular Pattern, in one dialog.

    The strip down the right says what is patterned, features or solids,
    and which kind of pattern; the features or solids are picked, and so
    are the directions and the axis, with X, Y and Z a click away.
    """

    KINDS = [("rectangular", "pattern", "Rectangular Pattern"),
             ("circular", "pattern_circ", "Circular Pattern")]
    WHAT = [("features", "features", "Pattern features"),
            ("bodies", "bodies", "Pattern solids")]
    LAYOUT = (
        ("Input Geometry", (("Feature", "parents"), ("Solids", "bodies"))),
        ("Direction A", (("Direction", "dir1"), ("Axis", "axis"),
                         ("Number", "count1"), ("Distance", "spacing1"),
                         (None, "full"), ("Angle", "angle"),
                         (None, "mid1"))),
        ("Direction B", (("Direction", "dir2"), ("Number", "count2"),
                         ("Distance", "spacing2"), (None, "mid2"))),
        ("Output Geometry", (("Copies", "copies"),)),
    )

    def __init__(self, host, feature, is_new, snapshot=None):
        super().__init__(host, feature, "Pattern", "pattern", is_new, snapshot)

    def build(self):
        self.of = SegmentedControl(self.WHAT, vertical=True)
        self.side.addWidget(self.of)
        self.side.addSpacing(10)
        self.kind = SegmentedControl(self.KINDS, vertical=True)
        self.side.addWidget(self.kind)
        self.side.addStretch(1)
        self.of.changed.connect(lambda _k: (self._sync_of(),
                                            self._arm_features(),
                                            self.preview()))
        self.kind.changed.connect(lambda _k: (self._sync_enabled(),
                                              self.preview()))

        self.parents = self.feature_picker(None, self.feature.parents)
        self.form.add("Features", self.parents)
        self.bodies = self.solids_picker(self.feature.bodies)
        self.form.add("Solids", self.bodies)

        self.copies = QtWidgets.QComboBox()
        self.copies.addItem("Join to the solid", JOIN)
        self.copies.addItem("A new solid each", NEW_BODY)
        self.bind(self.copies)
        self.form.add("Copies", self.copies)

        self.dir1 = AxisField(self, ("X", "Y", "Z"), "axis", "axis")
        self.dir1.changed.connect(self.preview)
        self.form.add("Direction", self.dir1)
        self.count1 = self.expression(self.feature.count1, "")
        self.form.add("Count", self.count1)
        self.spacing1 = self.expression(self.feature.spacing1)
        self.form.add("Spacing", self.spacing1)

        self.mid1 = self._midplane()

        self.dir2 = AxisField(self, ("X", "Y", "Z"), "axis", "axis")
        self.dir2.changed.connect(self.preview)
        self.form.add("Direction", self.dir2)
        self.count2 = self.expression(self.feature.count2, "")
        self.form.add("Count", self.count2)
        self.spacing2 = self.expression(self.feature.spacing2)
        self.form.add("Spacing", self.spacing2)
        self.mid2 = self._midplane()

        self.axis = AxisField(self, ("X", "Y", "Z"), "axis", "axis")
        self.axis.changed.connect(self.preview)
        self.form.add("Axis", self.axis)
        self.full = QtWidgets.QCheckBox("Full circle")
        self.bind(self.full)
        self.form.add("", self.full)
        self.angle = self.expression(self.feature.angle, "deg")
        self.form.add("Angle", self.angle)
        self.full.toggled.connect(lambda _on: self._sync_enabled())

    def _midplane(self) -> QtWidgets.QCheckBox:
        box = QtWidgets.QCheckBox("Midplane")
        box.setToolTip("Copies on both sides of the original, which stays "
                       "in the middle")
        self.bind(box)
        self.form.add("", box)
        return box

    def _sync_enabled(self):
        rect = self.kind.value() == "rectangular"
        # right round, both sides are the same as one
        self.form.set_visible(self.mid1, rect or not self.full.isChecked())
        for w in (self.dir1, self.count1, self.spacing1, self.dir2,
                  self.count2, self.spacing2, self.mid2):
            self.form.set_visible(w, rect)
        for w in (self.axis, self.full, self.angle):
            self.form.set_visible(w, not rect)
        # Inventor's one group for a circular pattern is Orientation
        self.form.rename_section("Direction A", "Direction A" if rect
                                 else "Orientation")
        self.form.set_label(self.count1, "Number" if rect else "Count")
        self.angle.setEnabled(not self.full.isChecked())
        # the count of a circular pattern is its only count
        if not rect:
            self.form.set_visible(self.count1, True)

    def _sync_of(self):
        bodies = self.of.value() == "bodies"
        self.form.set_visible(self.parents, not bodies)
        self.form.set_visible(self.bodies, bodies)
        self.form.set_visible(self.copies, bodies)

    def load(self):
        self.kind.set_value(self.feature.mode)
        self.of.set_value(self.feature.of)
        self.copies.setCurrentIndex(
            max(0, self.copies.findData(self.feature.copies)))
        self.count1.set_text(self.feature.count1)
        self.spacing1.set_text(self.feature.spacing1)
        self.count2.set_text(self.feature.count2)
        self.spacing2.set_text(self.feature.spacing2)
        self.angle.set_text(self.feature.angle)
        self.full.setChecked(self.feature.full_circle)
        self.mid1.setChecked(self.feature.mid1)
        self.mid2.setChecked(self.feature.mid2)
        self.dir1.set_value(self.feature.dir1, self.feature.dir1_ref,
                            self.feature.flip1)
        self.dir2.set_value(self.feature.dir2, self.feature.dir2_ref,
                            self.feature.flip2)
        self.axis.set_value(self.feature.axis, self.feature.axis_ref,
                            self.feature.flip1)
        self._sync_of()
        self._sync_enabled()
        self._arm_features()

    def store(self):
        self.feature.mode = self.kind.value()
        self.feature.of = self.of.value() or "features"
        self.feature.copies = self.copies.currentData() or JOIN
        self.feature.bodies = self.picked_solids()
        self.feature.parents = self.picked_features()
        self.feature.count1 = self.count1.text()
        self.feature.spacing1 = self.spacing1.text()
        self.feature.count2 = self.count2.text()
        self.feature.spacing2 = self.spacing2.text()
        self.feature.angle = self.angle.text()
        self.feature.full_circle = self.full.isChecked()
        self.feature.mid1 = self.mid1.isChecked()
        self.feature.mid2 = self.mid2.isChecked()
        rect = self.feature.mode == "rectangular"
        self.feature.dir1, self.feature.dir1_ref = self.dir1.name, self.dir1.ref
        self.feature.dir2, self.feature.dir2_ref = self.dir2.name, self.dir2.ref
        self.feature.axis, self.feature.axis_ref = self.axis.name, self.axis.ref
        self.feature.flip1 = (self.dir1.flipped if rect
                              else self.axis.flipped)
        self.feature.flip2 = self.dir2.flipped


class MirrorDialog(FeatureDialog):
    """Inventor's Mirror: features or solids down the side, both picked,
    and the plane picked or one of the origin's three."""

    WHAT = [("features", "features", "Mirror features"),
            ("body", "bodies", "Mirror solids")]
    LAYOUT = (("Input Geometry", (("Features", "parents"),
                                  ("Solids", "solids"),
                                  ("Mirror Plane", "plane"))),)

    def __init__(self, host, feature, is_new, snapshot=None):
        super().__init__(host, feature, "Mirror", "mirror", is_new, snapshot)

    def build(self):
        self.scope = SegmentedControl(self.WHAT, vertical=True)
        self.side.addWidget(self.scope)
        self.side.addStretch(1)
        self.scope.changed.connect(lambda _k: (self._sync_enabled(),
                                               self._arm_features(),
                                               self.preview()))

        self.parents = self.feature_picker(None, self.feature.parents)
        self.form.add("Features", self.parents)
        self.solids = self.solids_picker(self.feature.solids)
        self.solids.needed = False
        self.solids.words_changed()
        self.solids.setToolTip(
            "The solids to mirror, picked by a face or in the tree. None "
            "picked: the whole part.")
        self.form.add("Solids", self.solids)

        self.plane = AxisField(self, ("XY", "XZ", "YZ"), "plane", "plane",
                               flip=False)
        self.plane.changed.connect(self.preview)
        self.form.add("Mirror Plane", self.plane)

    def _sync_enabled(self):
        features = self.scope.value() == "features"
        self.form.set_visible(self.parents, features)
        self.form.set_visible(self.solids, not features)

    def load(self):
        self.scope.set_value(self.feature.scope)
        self.plane.set_value(self.feature.plane, self.feature.plane_ref)
        self._sync_enabled()
        self._arm_features()

    def store(self):
        self.feature.scope = self.scope.value() or "body"
        self.feature.parents = self.picked_features()
        self.feature.solids = (self.picked_solids()
                               if self.feature.scope == "body" else [])
        self.feature.plane = self.plane.name
        self.feature.plane_ref = self.plane.ref


class CombineDialog(FeatureDialog):
    """Inventor's Combine: a base solid, the solids it is combined with,
    Join, Cut or Intersect, and whether the tool solids are kept."""

    LAYOUT = (
        ("Input Geometry", (("Basebody", "base_pick"),
                            ("Toolbodies", "tools"), (None, "keep"))),
        ("Output", (("Boolean", "operation"),)),
    )

    def __init__(self, host, feature, is_new, snapshot=None):
        super().__init__(host, feature, "Combine", "combine", is_new,
                         snapshot)

    def build(self):
        names = (self.doc.bodies_before(self.feature.id)
                 if hasattr(self.doc, "bodies_before") else [])
        self._names = names

        def base_from_view(shapes):
            for shape in shapes:
                name = self.doc.solid_of(shape, self.feature.id)
                if name is not None:
                    self._take_base(name)
                    return

        def base_from_tree(kind, key):
            return kind == "body" and self._take_base(str(key))

        self.base_pick = self.pick_field("Select base", "solid", "body",
                                         base_from_view, base_from_tree)
        self.base_pick.setToolTip("The solid that takes the result")
        self.base_pick.cleared.connect(lambda: self._take_base(""))
        self.form.add("Base", self.base_pick)

        self.tools = self.solids_picker(self.feature.tools)
        self.tools.setToolTip("The solids combined with the base")
        self.form.add("Toolbodies", self.tools)

        self.operation = SegmentedControl(
            [(op, OP_ICONS[op], "%s - %s" % (OPERATION_LABELS[op],
                                             OPERATION_HINTS[op]))
             for op in (JOIN, CUT, INTERSECT)])
        self.bind(self.operation)
        self.form.add("Operation", self.operation)

        self.keep = QtWidgets.QCheckBox("Keep tool bodies")
        self.keep.setToolTip("Leave the tool solids in the part as they "
                             "were, instead of using them up")
        self.bind(self.keep)
        self.form.add("", self.keep)
        QtCore.QTimer.singleShot(0, self._arm_first)

    def _arm_first(self) -> None:
        if self._closed:
            return
        if not self.feature.base:
            self.base_pick.set_picking(True)
        elif not self.feature.tools:
            self.tools.set_picking(True)

    def _take_base(self, name: str) -> bool:
        if name and name not in self._names:
            return False
        self.feature.base = name
        if name in self._picked_solids:
            self._picked_solids.remove(name)
            self.tools.set_count(len(self._picked_solids), "solid")
        self.base_pick.set_count(1 if name else 0, "solid")
        if name:
            self.base_pick.count.setText(name)
            # the base taken, the tools are what is picked next
            self.tools.set_picking(True)
        self.preview()
        return True

    def picked_solids(self) -> List[str]:
        return [n for n in super().picked_solids() if n != self.feature.base]

    def _mark_solids(self) -> None:
        field = getattr(self, "_solids_field", None)
        if field is None:
            return
        shapes = []
        if not self._closed and (field.picking or self.base_pick.picking):
            names = list(self.picked_solids())
            if self.feature.base:
                names.append(self.feature.base)
            try:
                shapes = self.doc.solid_shapes(names, self.feature.id)
            except Exception:
                shapes = []
        self.host.viewport.mark_solids(shapes)

    def load(self):
        self.operation.set_value(self.feature.operation)
        self.keep.setChecked(self.feature.keep_tools)
        if self.feature.base:
            self.base_pick.set_count(1, "solid")
            self.base_pick.count.setText(self.feature.base)

    def store(self):
        self.feature.tools = self.picked_solids()
        self.feature.operation = self.operation.value()
        self.feature.keep_tools = self.keep.isChecked()


class DeriveDialog(FeatureDialog):
    """Inventor's Derive: the part brought in, picked beside this one in
    the assembly or from a file, how much bigger or smaller, and what it
    does to the solid already here."""

    LAYOUT = (
        ("Input Geometry", (("Part", "part"), (None, "pick"),
                            ("Solid Bodies", "chosen"))),
        ("Behavior", (("Scale factor", "scale"), ("Scale about", "about"))),
        ("Output", ((None, "body_name"), ("Boolean", "operation"),
                    ("Solids", "solids"))),
    )
    FILE = "file"
    TITLE, ICON = "Derive", "derive"

    def __init__(self, host, feature, is_new, snapshot=None):
        self._dropped = []              # solids unticked while it is open
        super().__init__(host, feature, self.TITLE, self.ICON, is_new,
                         snapshot)

    def build(self):
        self.part = QtWidgets.QComboBox()
        self.part.setToolTip("The part whose body is brought in")
        self._fill()
        self.part.activated.connect(self._chosen)
        self.form.add("Part", self.part)
        self.pick = self.neighbour_field()
        self.chosen_row()

        self.scale = self.expression(self.feature.scale, "")
        self.scale.setToolTip("1.02 for a part that shrinks 2 percent as it "
                              "cools. A parameter will do")
        self.form.add("Scale factor", self.scale)
        self.about = QtWidgets.QComboBox()
        for key, label in ABOUT:
            self.about.addItem(label, key)
        self.about.setToolTip("The point the scale leaves where it is")
        self.bind(self.about)
        self.form.add("Scale about", self.about)
        self.boolean_row()
        self._show_part()
        QtCore.QTimer.singleShot(0, self._arm_first)

    def neighbour_field(self):
        """The part picked in the view, beside this one."""
        field = self.pick_field("Select", "part", "face", self._from_view)
        # the part is drawn round this one, which the view does not offer
        # as a pick: a click that hits nothing of this part is looked at
        field.takes_misses = True
        field.setToolTip("Click the part in the view, where it stands "
                         "in the assembly")
        field.cleared.connect(self._drop)
        self.form.add("", field)
        return field

    def chosen_row(self) -> None:
        """The solids of a part that has several, those that come in
        ticked."""
        self.chosen = QtWidgets.QListWidget()
        self.chosen.setToolTip(
            "The solids to bring in. One made in that part later stays out "
            "until it is ticked here")
        self.chosen.itemChanged.connect(self._ticked)
        self.form.add("Solid Bodies", self.chosen)

    def _source_solids(self):
        """The solids there are to choose from, or none when that cannot
        be told: the link broken, or the file gone."""
        from ..core import derive
        f = self.feature
        if not f.source:
            return []
        path = f.source_path(os.path.dirname(self.doc.path or ""))
        try:
            return derive.source_solids(path, f.state,
                                        live=self._linked() is not None)
        except Exception:                               # noqa: BLE001
            return []

    def _linked(self):
        """The part beside this one that it follows in the assembly."""
        pending = getattr(self.feature, "_derive_link", False)
        if pending is not False:
            return pending[2] if pending else None
        finder = getattr(self.host, "derived_from_beside", None)
        return finder(self.feature) if finder is not None else None

    def _show_solids(self) -> None:
        from ..core import derive
        solids = self._source_solids()
        picked = [derive.find_entry(e, solids) for e in self.feature.only]
        names = {s.name for s in picked if s is not None}
        self.chosen.blockSignals(True)
        self.chosen.clear()
        for solid in solids:
            item = QtWidgets.QListWidgetItem(icons.icon("box", 16),
                                             solid.label)
            item.setFlags(QtCore.Qt.ItemIsEnabled
                          | QtCore.Qt.ItemIsUserCheckable)
            item.setCheckState(
                QtCore.Qt.Checked if not self.feature.only
                or solid.name in names else QtCore.Qt.Unchecked)
            item.setData(QtCore.Qt.UserRole, solid)
            self.chosen.addItem(item)
        self.chosen.setFixedHeight(
            min(5, max(2, len(solids))) * 24 + 6)
        self.chosen.blockSignals(False)
        self.form.set_visible(self.chosen, len(solids) > 1)

    def _ticked(self, item) -> None:
        from ..core import derive
        rows = [self.chosen.item(i) for i in range(self.chosen.count())]
        solids = [r.data(QtCore.Qt.UserRole) for r in rows]
        ticked = [r.data(QtCore.Qt.UserRole) for r in rows
                  if r.checkState() == QtCore.Qt.Checked]
        if not ticked:
            self.chosen.blockSignals(True)
            item.setCheckState(QtCore.Qt.Checked)
            self.chosen.blockSignals(False)
            self.status.setText("At least one solid has to come in.")
            return
        f = self.feature
        # what each is called here stays with it, ticked again or not
        known = [(derive.find_entry(e, solids), e)
                 for e in f.only + self._dropped]
        only = [next((e for s, e in known if s is one), None) or one.entry()
                for one in ticked]
        self._dropped = [e for _s, e in known
                         if not any(e is kept for kept in only)]
        f.only = only
        beside = self._linked()
        if beside is not None:
            self.host.derive_from(f, beside)
        else:
            f._read_at = None
        self.preview()

    def _beside(self):
        finder = getattr(self.host, "parts_beside", None)
        return finder() if finder is not None else []

    def _fill(self) -> None:
        """The parts round this one, and a file from anywhere."""
        f = self.feature
        self.part.clear()
        if f.source or f.key:
            self.part.addItem(icons.icon("derive", 15), f.source_name, None)
        else:
            self.part.addItem("Pick a part", None)
        for occurrence, label in self._beside():
            self.part.addItem(icons.icon("doc_part", 15), label, occurrence)
        self.part.addItem(icons.icon("open", 15), "From a file...", self.FILE)

    def _show_part(self) -> None:
        f = self.feature
        there = bool(f.source or f.key)
        self.form.set_visible(self.pick, bool(self._beside()))
        self.pick.set_count(1 if there else 0, "part")
        if there:
            self.pick.count.setText(f.source_name)
        self._show_solids()

    def _arm_first(self) -> None:
        if not self._closed and self._beside() and not self.feature.key:
            self.pick.set_picking(True)

    def waiting(self) -> bool:
        return self.is_new and not (self.feature.source or self.feature.key)

    def _chosen(self, index: int) -> None:
        what = self.part.itemData(index)
        if what is None:
            return
        if what == self.FILE:
            path, _ = QtWidgets.QFileDialog.getOpenFileName(
                self, self.TITLE, os.path.dirname(self.doc.path or ""),
                "InventCraft part (*.icpart)")
            done = bool(path) and self._take_file(path)
        else:
            done = self._take_occurrence(int(what))
        if not done:
            self.part.setCurrentIndex(0)

    def _take_file(self, path: str) -> bool:
        from ..core.derive import IDENTITY, comes_from, starting
        if self.doc.path and comes_from(path, self.doc.path):
            QtWidgets.QMessageBox.warning(
                self, self.TITLE, "%s is itself made from this part."
                % os.path.basename(path))
            return False
        from ..core import fileformat
        f = self.feature
        f.source = fileformat.relative_path(
            path, os.path.dirname(os.path.abspath(self.doc.path))) \
            if self.doc.path else os.path.abspath(path)
        f.source_name = os.path.splitext(os.path.basename(path))[0]
        f.state, f.held, f.key = "", False, ""
        f.transform = list(IDENTITY)
        f._derive_link = None
        f.only = []
        f.only = starting(self._source_solids())
        self._dropped = []
        self._taken()
        return True

    def _take_occurrence(self, occurrence: int) -> bool:
        self._dropped = []
        said = self.host.derive_from(self.feature, occurrence)
        if said:
            QtWidgets.QMessageBox.warning(self, "Derive", said)
            return False
        self._taken()
        return True

    def _taken(self) -> None:
        f = self.feature
        if self.is_new:
            f.name = f.source_name
        self._fill()
        self._show_part()
        self.pick.set_picking(False)
        self.preview()

    def _from_view(self, _shapes) -> None:
        at = getattr(self.host.viewport, "_press_pos", None)
        finder = getattr(self.host, "neighbour_face_at", None)
        found = finder(at.x(), at.y()) if at is not None \
            and finder is not None else None
        if found is not None:
            self._take_occurrence(found[1])

    def _drop(self) -> None:
        self.feature.let_go()
        self.feature.key = self.feature.source_name = ""
        self.feature.only = []
        self._fill()
        self._show_part()
        self.preview()

    def load(self):
        self.scale.set_text(self.feature.scale)
        self.about.setCurrentIndex(
            max(0, self.about.findData(self.feature.about)))
        self.load_boolean()

    def store(self):
        self.feature.scale = self.scale.text()
        self.feature.about = self.about.currentData() or "origin"
        self.store_boolean()


class SplitDialog(FeatureDialog):
    """Inventor's Split: the tool, the method, and what it splits."""

    # a surface in the list of planes, told from a plane of the same name
    SURFACE = "surface:"
    METHODS = [
        ("faces", "split_faces",
         "Split Faces - divide faces where the tool crosses them; the solid "
         "stays whole"),
        ("solid", "split_solid",
         "Split Solid - cut a solid in two along the tool, each half a "
         "solid of its own"),
    ]
    LAYOUT = (
        ("Input Geometry", (("Tool", "tool_row"), ("Faces", "faces_pick"),
                            (None, "all_faces"), ("Solids", "solids"))),
        ("Behavior", (("Method", "method"), ("Keep", "keep"))),
    )

    def __init__(self, host, feature, is_new, snapshot=None):
        super().__init__(host, feature, "Split", "split", is_new, snapshot)

    def build(self):
        self.form.add_section("Input Geometry")
        self.plane = self.plane_combo(self.feature.plane)
        self.plane.setToolTip(
            "An origin plane, a work plane or a surface to split along, or "
            "pick one, or a flat face of the part, with the button beside it")
        for name in self.doc.quilts_before(self.feature.id):
            self.plane.addItem(icons.icon("surface_trim", 15), name,
                               self.SURFACE + name)
        self.tool_pick = SelectionField("Select tool")
        self.tool_pick.pick_toggled.connect(
            lambda on: self._arm(self.tool_pick if on else None))
        self.tool_pick.cleared.connect(self._clear_tool)
        tool = QtWidgets.QWidget()
        row = QtWidgets.QHBoxLayout(tool)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(6)
        row.addWidget(self.plane, 1)
        row.addWidget(self.tool_pick)
        self.tool_row = tool
        self.form.add("Tool", tool)

        self.method = SegmentedControl(self.METHODS)
        self.bind(self.method)
        self.form.add("Method", self.method)

        self.faces_pick = SelectionField("Select faces")
        self.faces_pick.pick_toggled.connect(
            lambda on: self._arm(self.faces_pick if on else None))
        self.faces_pick.cleared.connect(self._clear_faces)
        self.form.add("Faces", self.faces_pick)
        self.all_faces = QtWidgets.QCheckBox("All Faces")
        self.all_faces.setToolTip("Split every face the tool crosses")
        self.bind(self.all_faces)
        self.form.add("", self.all_faces)

        self.keep = QtWidgets.QComboBox()
        for key, label in (("both", "Both halves, each a solid"),
                           ("front", "The side the plane faces"),
                           ("back", "The other side")):
            self.keep.addItem(label, key)
        self.keep.setToolTip(
            "What is left of the solid: both halves, or only one, the "
            "other thrown away (Inventor's Trim Solid). The preview shows "
            "which is which; the plane faces the way its arrow points")
        self.bind(self.keep)
        self.form.add("Keep", self.keep)

        self.solids_row()
        self.method.changed.connect(self._method_changed)
        self.all_faces.toggled.connect(lambda _on: self._sync_enabled())

    def _method_changed(self, method) -> None:
        self._sync_enabled()
        # Split Solid on a part of several: which ones is the question, so
        # the Solids pick is ready for it rather than every one going
        if (method == "solid" and getattr(self, "solids", None) is not None
                and not self.picked_solids()):
            self.solids.set_picking(True)

    # -- which field is picking --------------------------------------------

    def _arm(self, field) -> None:
        # the Solids pick too: one field takes the clicks at a time
        for candidate in (self.tool_pick, self.faces_pick,
                          *self._pick_fields):
            if candidate is not field and candidate.picking:
                candidate.blockSignals(True)
                candidate.set_picking(False)
                candidate.blockSignals(False)
        self.host.set_pick_mode("face" if field is not None else None)
        # picking the tool, the planes it can be are offered to click as
        # well as the part's faces: the origin's and the work planes made
        # before it, as Section View offers them
        viewport = self.host.viewport
        if field is self.tool_pick:
            planes = {name: plane for name, plane in self.doc.planes.items()
                      if self.plane.findData(name) >= 0}
            viewport.show_plane_picker(planes, self.host._picker_size())
        else:
            viewport.hide_plane_picker()

    def _take_surface(self, name: str) -> bool:
        return self._take_plane(self.SURFACE + str(name))

    def _take_plane(self, name: str) -> bool:
        """The tool set to an origin or work plane, by name."""
        index = self.plane.findData(name)
        if index < 0:
            return False
        self.plane.setCurrentIndex(index)
        self.feature.tool = RefSet()
        self.tool_pick.set_count(0, "face")
        self.tool_pick.count.setText(self.plane.currentText())
        if self.tool_pick.picking:
            self.tool_pick.set_picking(False)
        self._sync_enabled()
        self.preview()
        return True

    def on_tree_pick(self, kind: str, key: str) -> bool:
        """An origin plane or a work plane clicked in the tree: the tool;
        or, with Solids picking, a solid."""
        if self.armed_picker() is not None:
            return super().on_tree_pick(kind, key)
        if kind == "plane":
            return self._take_plane(str(key))
        if kind == "body":
            return self._take_surface(str(key))
        if kind == "feature":
            try:
                made = self.doc.feature(int(key))
            except (TypeError, ValueError):
                made = None
            if isinstance(made, WorkPlaneFeature):
                return self._take_plane(made.name)
        return False

    def closeEvent(self, event: QtGui.QCloseEvent) -> None:
        self.host.viewport.hide_plane_picker()
        super().closeEvent(event)

    def _picker_toggled(self, field, on: bool) -> None:
        """The Solids pick turned on: the tool's and the faces' go off."""
        if on:
            for own in (self.tool_pick, self.faces_pick):
                if own.picking:
                    own.blockSignals(True)
                    own.set_picking(False)
                    own.blockSignals(False)
            self.host.viewport.hide_plane_picker()
        super()._picker_toggled(field, on)

    def wants_selection(self):
        if self.armed_picker() is not None:
            return super().wants_selection()
        return ("face" if self.tool_pick.picking or self.faces_pick.picking
                else None)

    def on_selection(self):
        if self._in_selection:
            return
        if self.armed_picker() is not None:
            # the Solids pick: the dialogs' own way of taking picks, which
            # this one's tool and faces used to stand in front of, so a
            # solid clicked was never taken and the split went through
            # every solid
            super().on_selection()
            return
        if self.tool_pick.picking:
            datum = self.host.viewport.picked_plane()
            if datum is not None:
                self._take_plane(datum)
                self.host.viewport.clear_selection()
                return
        picked = self.host.viewport.selected_faces()
        if self.tool_pick.picking:
            for face in picked:
                name = self.doc.quilt_of(face, self.feature.id)
                if name and self._take_surface(name):
                    self.host.viewport.clear_selection()
                    return
        base = self.host.pick_shape()
        if not picked or base is None:
            return
        self._in_selection = True
        try:
            if self.tool_pick.picking:
                from ..core.features import plane_from_face
                flat = [f for f in picked if plane_from_face(f) is not None]
                if flat:
                    self.feature.tool = RefSet()
                    self.feature.tool.capture_from(base, "face", flat[:1])
                    self.tool_pick.set_count(1, "face")
                    self.tool_pick.set_picking(False)
                    if (self.method.value() == "faces"
                            and not self.all_faces.isChecked()):
                        self.faces_pick.set_picking(True)
                    else:
                        self._arm(None)
            elif self.faces_pick.picking:
                fresh = RefSet()
                fresh.capture_from(base, "face", picked)
                for ref in fresh:
                    match = next((e for e in self.feature.faces
                                  if e.same_as(ref)), None)
                    if match is not None:
                        self.feature.faces.refs.remove(match)
                    else:
                        self.feature.faces.add(ref)
                self.faces_pick.set_count(len(self.feature.faces), "face")
            self.host.viewport.clear_selection()
        finally:
            self._in_selection = False
        self._sync_enabled()
        self.preview()

    def _clear_tool(self):
        self.feature.tool = RefSet()
        self.tool_pick.set_count(0, "face")
        self._sync_enabled()
        self.preview()

    def _clear_faces(self):
        self.feature.faces = RefSet()
        self.faces_pick.set_count(0, "face")
        self.host.viewport.clear_selection()
        self.preview()

    def _sync_enabled(self):
        faces = self.method.value() == "faces"
        self.form.set_visible(self.faces_pick, faces)
        self.form.set_visible(self.all_faces, faces)
        self.faces_pick.setEnabled(not self.all_faces.isChecked())
        if getattr(self, "solids", None) is not None:
            self.form.set_visible(self.solids, not faces)
        self.form.set_visible(self.keep, not faces)
        # a picked face is the tool; the plane list stands aside for it
        self.plane.setEnabled(not len(self.feature.tool))

    def load(self):
        self.method.set_value(self.feature.mode)
        self.keep.setCurrentIndex(max(0, self.keep.findData(
            self.feature.keep)))
        self.all_faces.setChecked(self.feature.all_faces)
        if self.feature.surface:
            data = self.SURFACE + self.feature.surface
            if self.plane.findData(data) < 0:       # gone since
                self.plane.addItem(self.feature.surface, data)
            self.plane.setCurrentIndex(self.plane.findData(data))
        self.tool_pick.set_count(len(self.feature.tool), "face")
        self.faces_pick.set_count(len(self.feature.faces), "face")
        self._sync_enabled()

    def store(self):
        self.feature.mode = self.method.value()
        tool = str(self.plane.currentData() or "XY")
        surface = tool.startswith(self.SURFACE) and not len(self.feature.tool)
        self.feature.surface = tool[len(self.SURFACE):] if surface else ""
        if not tool.startswith(self.SURFACE):
            self.feature.plane = tool
        self.feature.all_faces = self.all_faces.isChecked()
        self.feature.keep = self.keep.currentData() or "both"
        self.feature.solids = (self.picked_solids()
                               if self.feature.mode == "solid" else [])


class PrimitiveDialog(FeatureDialog):
    LABELS = {
        "box": ("Length X", "Length Y", "Length Z"),
        "cylinder": ("Radius", "Height", None),
        "sphere": ("Radius", None, None),
        "cone": ("Bottom radius", "Top radius", "Height"),
        "torus": ("Ring radius", "Tube radius", None),
    }

    def __init__(self, host, feature, is_new, snapshot=None):
        super().__init__(host, feature, "Primitive", "box", is_new, snapshot)

    def build(self):
        self.kind = QtWidgets.QComboBox()
        for key, label, icon in (("box", "Box", "box"),
                                 ("cylinder", "Cylinder", "cylinder"),
                                 ("sphere", "Sphere", "sphere"),
                                 ("cone", "Cone", "cylinder"),
                                 ("torus", "Torus", "sphere")):
            self.kind.addItem(icons.icon(icon, 15), label, key)
        self.bind(self.kind)
        self.form.add("Shape", self.kind)

        self.boolean_row()

        self.form.add_separator()

        self.a = self.expression(self.feature.a)
        self.form.add("A", self.a)
        self.b = self.expression(self.feature.b)
        self.form.add("B", self.b)
        self.c = self.expression(self.feature.c)
        self.form.add("C", self.c)

        self.form.add_separator()
        self.ox = self.expression(self.feature.origin[0])
        self.form.add("Origin X", self.ox)
        self.oy = self.expression(self.feature.origin[1])
        self.form.add("Origin Y", self.oy)
        self.oz = self.expression(self.feature.origin[2])
        self.form.add("Origin Z", self.oz)

        self.centred = QtWidgets.QCheckBox("Centre on the origin")
        self.bind(self.centred)
        self.form.add("", self.centred)

        self.kind.currentIndexChanged.connect(self._sync_labels)

    def _sync_labels(self):
        labels = self.LABELS.get(self.kind.currentData(),
                                 ("A", "B", "C"))
        for widget, text in zip((self.a, self.b, self.c), labels):
            widget.setEnabled(text is not None)
        # relabel the rows in place
        row_of = {id(self.a): None, id(self.b): None, id(self.c): None}
        grid = self.form.grid
        for row in range(grid.rowCount()):
            item = grid.itemAtPosition(row, 1)
            if item is None:
                continue
            w = item.widget()
            if id(w) in row_of:
                label_item = grid.itemAtPosition(row, 0)
                if label_item and label_item.widget():
                    idx = [self.a, self.b, self.c].index(w)
                    label_item.widget().setText(labels[idx] or "-")

    def load(self):
        pos = self.kind.findData(self.feature.kind)
        self.kind.setCurrentIndex(max(0, pos))
        self.load_boolean()
        self.a.set_text(self.feature.a)
        self.b.set_text(self.feature.b)
        self.c.set_text(self.feature.c)
        self.ox.set_text(self.feature.origin[0])
        self.oy.set_text(self.feature.origin[1])
        self.oz.set_text(self.feature.origin[2])
        self.centred.setChecked(self.feature.centred)
        self._sync_labels()

    def store(self):
        self.feature.kind = self.kind.currentData()
        self.store_boolean()
        self.feature.a = self.a.text()
        self.feature.b = self.b.text()
        self.feature.c = self.c.text()
        self.feature.origin = (self.ox.text(), self.oy.text(), self.oz.text())
        self.feature.centred = self.centred.isChecked()
        self.feature.name = self.feature.name


class ShaftDialog(FeatureDialog):
    """A turned shaft as a table of steps: a bearing's name fills in its
    bore and width, or a diameter and length typed by hand."""

    COLUMNS = (("bearing", "Bearing"), ("d", "Diameter"),
               ("length", "Length"), ("flat", "Flat"),
               ("keyway", "Keyway"), ("groove", "Groove"))

    def __init__(self, host, feature, is_new, snapshot=None):
        super().__init__(host, feature, "Shaft", "revolve", is_new, snapshot)

    def build(self):
        self.start = SelectionField("Select a face")
        self.start.setToolTip("The flat face the shaft starts on; it runs "
                              "out of it")
        self.start.pick_toggled.connect(lambda on: self._picking(on, "start"))
        self.start.cleared.connect(lambda: self._clear("start_face"))
        self.form.add("Start face", self.start)
        self.centre = SelectionField("Select a hole or axis")
        self.centre.setToolTip("A hole, a round face or an edge: the "
                               "shaft's middle is on its axis")
        self.centre.pick_toggled.connect(
            lambda on: self._picking(on, "centre"))
        self.centre.cleared.connect(lambda: self._clear("centre_on"))
        self.form.add("Centred on", self.centre)
        self.flip = QtWidgets.QCheckBox("Other way")
        self.bind(self.flip)
        self.form.add("", self.flip)
        # with nothing picked, along an origin axis from the origin
        self.axis = QtWidgets.QComboBox()
        for key in ("X", "Y", "Z"):
            self.axis.addItem(key + " axis", key)
        self.bind(self.axis)
        self.form.add("Along", self.axis)
        QtCore.QTimer.singleShot(0, self._first_pick)

        self.boolean_row()
        self.form.add_separator()

        self.table = QtWidgets.QTableWidget(0, len(self.COLUMNS))
        self.table.setHorizontalHeaderLabels([c[1] for c in self.COLUMNS])
        # headers whole, not cut to "Diam..." in a narrow dialog
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(QtWidgets.QHeaderView.ResizeToContents)
        header.setStretchLastSection(True)
        self.table.setMinimumWidth(430)
        self.table.verticalHeader().setVisible(False)
        self.table.setMinimumHeight(150)
        self.table.setToolTip(
            "One row a step, from the start of the shaft. A bearing's name "
            "(608, 6805, LM8UU) gives its bore and width; leave the length "
            "empty to take the bearing's own.\nFlat: its depth. Keyway: "
            "width x depth. Groove (circlip): width x depth, or width x "
            "depth x where from the step's start.")
        self.table.itemChanged.connect(lambda _=None: self._preview_soon())
        self.form.add("Steps", self.table)

        buttons = QtWidgets.QHBoxLayout()
        add = QtWidgets.QPushButton("Add Step")
        add.clicked.connect(self._add_row)
        remove = QtWidgets.QPushButton("Remove Step")
        remove.clicked.connect(self._remove_row)
        buttons.addWidget(add)
        buttons.addWidget(remove)
        holder = QtWidgets.QWidget()
        holder.setLayout(buttons)
        buttons.setContentsMargins(0, 0, 0, 0)
        self.form.add("", holder)

        self.form.add_separator()
        self.chamfer = self.expression(self.feature.chamfer)
        self.form.add("End chamfer", self.chamfer)
        self.bore = self.expression(self.feature.bore)
        self.bore.setToolTip("A hole through the middle, 0 for none")
        self.form.add("Bore", self.bore)

    # -- placed by picking -----------------------------------------------------

    def _first_pick(self):
        if self._closed:
            return
        if getattr(self.doc, "shape", None) is not None \
                and not len(self.feature.start_face) \
                and not len(self.feature.centre_on):
            self.start.set_picking(True)

    def _picking(self, on, which):
        if on:
            other = self.centre if which == "start" else self.start
            if other.picking:
                other.set_picking(False)
        mode = None
        if self.start.picking:
            mode = "face"
        elif self.centre.picking:
            mode = "assembly"           # a round face or an edge
        self.host.set_pick_mode(mode)

    def wants_selection(self):
        if self.start.picking:
            return "face"
        if self.centre.picking:
            return "assembly"
        return None

    def _clear(self, attr):
        setattr(self.feature, attr, RefSet())
        self._sync_picks()
        self.host.viewport.clear_selection()
        self.preview()

    def _sync_picks(self):
        self.start.set_count(len(self.feature.start_face), "face")
        n = len(self.feature.centre_on)
        self.centre.set_count(n, "axis")
        placed = bool(len(self.feature.start_face) or n)
        self.form.set_visible(self.axis, not placed)
        self.form.set_visible(self.flip, placed)

    def on_selection(self):
        if self._in_selection:
            return
        start = self.start.picking
        if not start and not self.centre.picking:
            return
        base = self.host.pick_shape()
        picked = (self.host.viewport.selected_faces() if start else
                  self.host.viewport.selected_shapes())
        if not picked or base is None:
            return
        self._in_selection = True
        try:
            refs = RefSet()
            kind = "face" if start or picked[-1].ShapeType() == \
                kernel.TopAbs_FACE else "edge"
            refs.capture_from(base, kind, picked[-1:])
            if start:
                self.feature.start_face = refs
                self.start.set_picking(False)
                # then the hole or axis it is centred on
                if not len(self.feature.centre_on):
                    self.centre.set_picking(True)
            else:
                self.feature.centre_on = refs
                self.centre.set_picking(False)
            self._sync_picks()
            self.host.viewport.clear_selection()
        finally:
            self._in_selection = False
        self.preview()

    def _add_row(self, section=None):
        section = section or {"d": "10", "length": "10"}
        row = self.table.rowCount()
        self.table.blockSignals(True)
        self.table.insertRow(row)
        for col, (key, _label) in enumerate(self.COLUMNS):
            value = section.get(key, "") or ""
            if isinstance(value, (list, tuple)):
                value = " x ".join(str(v) for v in value)
            self.table.setItem(row, col, QtWidgets.QTableWidgetItem(
                str(value)))
        self.table.blockSignals(False)
        if section is not None:
            self._preview_soon()

    def _remove_row(self):
        row = self.table.currentRow()
        if row < 0:
            row = self.table.rowCount() - 1
        if row >= 0 and self.table.rowCount() > 1:
            self.table.removeRow(row)
            self.preview()

    def sections(self):
        out = []
        for row in range(self.table.rowCount()):
            cell = [(self.table.item(row, c).text().strip()
                     if self.table.item(row, c) else "")
                    for c in range(len(self.COLUMNS))]
            if cell[0]:
                sec = {"bearing": cell[0]}
                if cell[2]:
                    sec["length"] = cell[2]
            else:
                sec = {"d": cell[1] or "10", "length": cell[2] or "10"}
            if cell[3] and cell[3] != "0":
                sec["flat"] = cell[3]
            for col, key in ((4, "keyway"), (5, "groove")):
                parts = [p.strip() for p in cell[col].lower().replace(
                    "*", "x").split("x") if p.strip()]
                if len(parts) >= 2:
                    sec[key] = parts[:3 if key == "groove" else 2]
            out.append(sec)
        return out

    def load(self):
        self.axis.setCurrentIndex(max(0, self.axis.findData(
            str(self.feature.axis).upper())))
        self.load_boolean()
        self.table.blockSignals(True)
        self.table.setRowCount(0)
        self.table.blockSignals(False)
        for section in self.feature.sections:
            self._add_row(dict(section))
        self.chamfer.set_text(self.feature.chamfer)
        self.bore.set_text(self.feature.bore)
        self.flip.setChecked(bool(self.feature.flip))
        self._sync_picks()

    def store(self):
        self.feature.axis = self.axis.currentData()
        self.store_boolean()
        self.feature.sections = self.sections()
        self.feature.chamfer = self.chamfer.text()
        self.feature.bore = self.bore.text()
        self.feature.flip = self.flip.isChecked()


class WorkPlaneDialog(FeatureDialog):
    HANDLE_PICK = 12            # how near the arrow a press grabs it, pixels

    def __init__(self, host, feature, is_new, snapshot=None):
        self._handle_drawn = []
        self._handle_preview_drawn = []
        self._handle_axis = None
        self._handle_dragging = False
        self._handle_hovered = False
        self._handle_connected = False
        self._handle_color = C.annotation
        self._handle_pending = False
        self._grab_offset = 0.0
        self._grab_flip = False
        self._grab_origin = None
        self._grab_normal = None
        self._grab_xdir = None
        super().__init__(host, feature, "Work Plane", "plane", is_new, snapshot)
        viewport = getattr(host, "viewport", None)
        if viewport is not None:
            viewport.drag_handle = self._handle_hit
            viewport.handle_drag_started.connect(self._handle_started)
            viewport.handle_hover_changed.connect(self._handle_hover_changed)
            viewport.axis_drag_moved.connect(self._handle_moved)
            viewport.axis_drag_finished.connect(self._handle_finished)
            viewport.span_changed.connect(self._draw_handle)
            self._handle_connected = True
            self._draw_handle()

    def _base_plane_frame(self):
        """(base_origin, base_normal, base_xdir) for the plane, or None."""
        if self.feature.mode == "placed":
            return None
        if self._grab_origin is not None and self._grab_normal is not None:
            return self._grab_origin, self._grab_normal, self._grab_xdir
        sign = -1.0 if self.flip.isChecked() else 1.0
        if self.feature.face_ref is None and self.feature.mode == "offset":
            base_name = self.base.currentData() or self.feature.base
            base_plane = (self.doc.planes.get(base_name)
                          or STANDARD_PLANES.get(base_name))
            if base_plane is None:
                return None
            return base_plane.origin, base_plane.normal, base_plane.xdir
        plane = self.doc.planes.get(self.feature.name)
        if plane is None:
            return None
        reach = self.offset.value()
        normal = plane.normal
        origin = tuple(plane.origin[i] - sign * reach * normal[i]
                       for i in range(3))
        return origin, normal, plane.xdir

    def _handle_geometry(self):
        """(base_origin, direction) for the offset arrow, or None."""
        frame = self._base_plane_frame()
        if frame is None:
            return None
        origin, normal, _xdir = frame
        sign = -1.0 if self.flip.isChecked() else 1.0
        return origin, tuple(sign * n for n in normal)

    def _handle_tip(self):
        axis = self._handle_geometry()
        if axis is None:
            return None, None
        origin, direction = axis
        reach = self.offset.value()
        return axis, tuple(origin[i] + direction[i] * reach for i in range(3))

    def _handle_style(self):
        """(colour, width) reflecting idle, hovered, and active drag states."""
        if self._handle_dragging:
            return C.sketch_picked, 3.8
        if self._handle_hovered:
            return C.sketch_hover, 3.2
        return C.annotation, 2.5

    def _clear_drag_preview(self) -> None:
        viewport = getattr(self.host, "viewport", None)
        if viewport is not None and self._handle_preview_drawn:
            viewport.remove_drawn(self._handle_preview_drawn)
        self._handle_preview_drawn = []

    def _draw_drag_preview(self) -> None:
        """Draw a lightweight plane ghost while dragging (no full rebuild)."""
        viewport = getattr(self.host, "viewport", None)
        if viewport is None:
            return
        self._clear_drag_preview()
        if self._closed or not self._handle_dragging:
            return
        frame = self._base_plane_frame()
        axis, tip = self._handle_tip()
        if frame is None or axis is None or tip is None:
            return
        from ..core.sketch import SketchPlane
        _origin, normal, xdir = frame
        preview_plane = SketchPlane(tip, normal, xdir, self.feature.name)
        size = (self.host._picker_size() * 0.7
                if hasattr(self.host, "_picker_size")
                else max(20.0, viewport.view_span() * 0.35))
        with viewport.collecting() as drawn:
            viewport.draw_plane(preview_plane, size, C.sketch_picked,
                                preview=False, transparency=0.82)
            viewport.draw_edge(axis[0], tip, C.sketch_picked, 1.5,
                               preview=False, dashed=True)
        self._handle_preview_drawn = drawn

    def _draw_handle(self) -> None:
        viewport = getattr(self.host, "viewport", None)
        if viewport is None:
            return
        viewport.remove_drawn(self._handle_drawn)
        self._handle_drawn = []
        if self._closed:
            return
        axis, tip = self._handle_tip()
        self._handle_axis = axis
        if axis is None:
            viewport.redraw()
            return
        colour, width = self._handle_style()
        self._handle_color = colour
        with viewport.collecting() as drawn:
            viewport.draw_arrow(tip, axis[1], colour, preview=False,
                                width=width)
            label = unitlib.length_text(self.offset.value(),
                                        self.offset.doc_unit)
            length = max(2.0, viewport.view_span() * 0.11)
            beside = tuple(tip[i] + axis[1][i] * length * 1.15
                           for i in range(3))
            viewport.draw_text(label, beside, colour, 16.0)
        viewport.over_all(drawn)
        self._handle_drawn = drawn
        viewport.redraw()

    def _handle_hit(self, x: int, y: int):
        """Whether a press at (x, y) is on the offset arrow; its axis if so."""
        if self._closed or self._handle_axis is None:
            return None
        viewport = self.host.viewport
        axis, tip = self._handle_tip()
        if axis is None:
            return None
        length = max(2.0, viewport.view_span() * 0.11)
        end = tuple(tip[i] + axis[1][i] * length for i in range(3))
        ax, ay = viewport.project(tip)
        bx, by = viewport.project(end)
        dx, dy = bx - ax, by - ay
        span = dx * dx + dy * dy
        t = 0.0 if span == 0 else max(0.0, min(1.0, (
            (x - ax) * dx + (y - ay) * dy) / span))
        px, py = ax + t * dx, ay + t * dy
        if (x - px) ** 2 + (y - py) ** 2 > self.HANDLE_PICK ** 2:
            return None
        return axis[0], axis[1]

    def _handle_hover_changed(self, hovered: bool) -> None:
        if self._closed or self._handle_dragging:
            return
        hovered = bool(hovered)
        if hovered != self._handle_hovered:
            self._handle_hovered = hovered
            self._draw_handle()

    def _handle_started(self, along: float) -> None:
        if self._closed or self._handle_axis is None:
            return
        frame = self._base_plane_frame()
        if frame is not None:
            self._grab_origin, self._grab_normal, self._grab_xdir = frame
        self._grab_offset = along - self.offset.value()
        self._grab_flip = self.flip.isChecked()
        self._handle_dragging = True
        self._draw_drag_preview()
        self._draw_handle()

    def _apply_drag_along(self, along: float) -> None:
        value = along - self._grab_offset
        wanted_flip = self._grab_flip if value >= 0 else not self._grab_flip
        if self.flip.isChecked() != wanted_flip:
            self.flip.blockSignals(True)
            self.flip.setChecked(wanted_flip)
            self.flip.blockSignals(False)
        self.offset.blockSignals(True)
        self.offset.set_text(_length_value(abs(value)))
        self.offset.blockSignals(False)

    def _handle_moved(self, along: float) -> None:
        if not self._handle_dragging or self._closed:
            return
        self._apply_drag_along(along)
        if not self._handle_pending:
            self._handle_pending = True
            QtCore.QTimer.singleShot(0, self._handle_catch_up)

    def _handle_catch_up(self) -> None:
        self._handle_pending = False
        if self._closed or not self._handle_dragging:
            return
        self._draw_drag_preview()
        self._draw_handle()

    def _handle_finished(self, along: float) -> None:
        if not self._handle_dragging:
            return
        self._apply_drag_along(along)
        self._handle_dragging = False
        self._handle_pending = False
        self._grab_origin = None
        self._grab_normal = None
        self._grab_xdir = None
        self._clear_drag_preview()
        if not self._closed:
            self.preview()

    def _drop_handle(self) -> None:
        viewport = getattr(self.host, "viewport", None)
        if viewport is None:
            return
        self._handle_dragging = False
        self._handle_hovered = False
        self._handle_pending = False
        self._grab_origin = None
        self._grab_normal = None
        self._grab_xdir = None
        self._clear_drag_preview()
        viewport.remove_drawn(self._handle_drawn)
        self._handle_drawn = []
        if viewport.drag_handle == self._handle_hit:
            viewport.drag_handle = None
            if viewport.axis_dragging:
                viewport.end_axis_drag()
            viewport._set_handle_hover(False)
        if self._handle_connected:
            self._handle_connected = False
            for signal, slot in ((viewport.handle_drag_started,
                                  self._handle_started),
                                 (viewport.handle_hover_changed,
                                  self._handle_hover_changed),
                                 (viewport.axis_drag_moved,
                                  self._handle_moved),
                                 (viewport.axis_drag_finished,
                                  self._handle_finished),
                                 (viewport.span_changed, self._draw_handle)):
                try:
                    signal.disconnect(slot)
                except (RuntimeError, TypeError):
                    pass
        viewport.redraw()

    def preview(self) -> None:
        super().preview()
        self._draw_handle()

    def done(self, result: int) -> None:
        self._drop_handle()
        super().done(result)

    def closeEvent(self, event: QtGui.QCloseEvent) -> None:
        if self._closed:
            self._drop_handle()
        super().closeEvent(event)

    def build(self):
        row = QtWidgets.QWidget()
        line = QtWidgets.QHBoxLayout(row)
        line.setContentsMargins(0, 0, 0, 0)
        line.setSpacing(6)
        self.base_label = QtWidgets.QLabel()
        line.addWidget(self.base_label, 1)
        repick = QtWidgets.QPushButton("Pick again")
        repick.setIcon(icons.icon("select", 15))
        repick.clicked.connect(self._repick)
        line.addWidget(repick)
        self.form.add("Base", row)

        # a datum plane can still be chosen from the list, for face-free models
        self.base = self.plane_combo(self.feature.base)
        self.form.add("Datum", self.base)

        self.form.add_separator()

        self.offset = self.expression(self.feature.offset)
        self.form.add("Offset", self.offset)
        self.angle = self.expression(self.feature.angle, "deg")
        self.form.add("Tilt", self.angle)

        self.flip = QtWidgets.QCheckBox("Offset the other way")
        self.bind(self.flip)
        self.form.add("", self.flip)

    def _repick(self):
        """Drop this plane and restart the pick-and-drag gesture."""
        self.cancel()
        QtCore.QTimer.singleShot(0, self.host.start_work_plane)

    def _sync_base(self):
        picked = self.feature.mode != "offset"
        on_face = self.feature.face_ref is not None
        if picked:
            # made from picks: what from, and the angle only where there is
            # one to set
            self.base_label.setText("From %s" % self.feature.made_from)
        else:
            self.base_label.setText("Model face" if on_face
                                    else "%s Plane" % self.feature.base)
        self.base_label.setStyleSheet("color: %s;" % (
            C.ok if on_face or picked else C.text))
        self.base.setEnabled(not on_face and not picked)
        self.angle.setEnabled(not picked
                              or self.feature.mode == "line_plane")
        self.offset.setEnabled(self.feature.mode != "placed")

    def load(self):
        self.offset.set_text(self.feature.offset)
        self.angle.set_text(self.feature.angle)
        self.flip.setChecked(self.feature.flip)
        self._sync_base()

    def store(self):
        if self.feature.face_ref is None and self.feature.mode == "offset":
            self.feature.base = self.base.currentData()
        self.feature.offset = self.offset.text()
        self.feature.angle = self.angle.text()
        self.feature.flip = self.flip.isChecked()


class WorkAxisDialog(FeatureDialog):
    """Where a work axis comes from: an origin axis, two planes, or a pick.

    A straight edge or a round face selected before pressing Axis is taken
    straight away; the planes and origin choices need nothing picked.
    """

    MODES = (("planes", "Where two planes meet"),
             ("origin", "Origin axis"),
             ("edge", "Straight edge or round face"))

    def __init__(self, host, feature, is_new, snapshot=None):
        super().__init__(host, feature, "Work Axis", "axis", is_new, snapshot)

    def build(self):
        self.mode = QtWidgets.QComboBox()
        for key, label in self.MODES:
            self.mode.addItem(label, key)
        self.bind(self.mode)
        self.form.add("Axis", self.mode)

        self.origin_axis = QtWidgets.QComboBox()
        for name in ("X", "Y", "Z"):
            self.origin_axis.addItem(icons.icon("axis", 15),
                                     "%s Axis" % name, name)
        self.bind(self.origin_axis)
        self.form.add("Origin", self.origin_axis)

        self.plane_a = self.plane_combo(self.feature.plane_a)
        self.form.add("First plane", self.plane_a)
        self.plane_b = self.plane_combo(self.feature.plane_b)
        self.form.add("Second plane", self.plane_b)

        self.picked = QtWidgets.QLabel()
        self.picked.setWordWrap(True)
        self.form.add("Picked", self.picked)

        self.flip = QtWidgets.QCheckBox("Reverse direction")
        self.flip.setToolTip("Which way a pattern along this axis runs")
        self.bind(self.flip)
        self.form.add("", self.flip)

        self.mode.currentIndexChanged.connect(lambda _i: self._sync())

    def _sync(self):
        mode = self.mode.currentData()
        self.form.set_visible(self.origin_axis, mode == "origin")
        self.form.set_visible(self.plane_a, mode == "planes")
        self.form.set_visible(self.plane_b, mode == "planes")
        self.form.set_visible(self.picked, mode == "edge")
        if self.feature.ref is not None:
            self.picked.setText("Model %s" % self.feature.ref.kind)
            self.picked.setStyleSheet("color: %s;" % C.ok)
        else:
            self.picked.setText("Select a straight edge or a round face "
                                "first, then press Axis.")
            self.picked.setStyleSheet("color: %s;" % C.warn)

    def load(self):
        self.mode.setCurrentIndex(max(0, self.mode.findData(self.feature.mode)))
        self.origin_axis.setCurrentIndex(
            max(0, self.origin_axis.findData(self.feature.origin_axis)))
        self.flip.setChecked(self.feature.flip)
        self._sync()

    def store(self):
        self.feature.mode = self.mode.currentData()
        self.feature.origin_axis = self.origin_axis.currentData()
        self.feature.plane_a = self.plane_a.currentData()
        self.feature.plane_b = self.plane_b.currentData()
        self.feature.flip = self.flip.isChecked()


class UCSDialog(FeatureDialog):
    """A UCS by numbers: moved and turned from where its picks put it, or
    from the part's origin when it was not picked."""

    def __init__(self, host, feature, is_new, snapshot=None):
        super().__init__(host, feature, "UCS", "ucs", is_new, snapshot)

    def build(self):
        self.picked = QtWidgets.QLabel()
        self.picked.setWordWrap(True)
        self.form.add("From", self.picked)
        self.form.add_separator()
        self.at = [self.expression(v) for v in self.feature.origin]
        for axis, field in zip("XYZ", self.at):
            self.form.add("Move %s" % axis, field)
        self.form.add_separator()
        self.turns = [self.expression(v, "deg") for v in (
            self.feature.rx, self.feature.ry, self.feature.rz)]
        for axis, field in zip("XYZ", self.turns):
            self.form.add("Rotate %s" % axis, field)

    def load(self):
        for field, text in zip(self.at, self.feature.origin):
            field.set_text(text)
        for field, key in zip(self.turns, ("rx", "ry", "rz")):
            field.set_text(getattr(self.feature, key))
        self.picked.setText("What was picked" if self.feature.refs
                            else "The part's origin")

    def store(self):
        self.feature.origin = tuple(f.text() for f in self.at)
        self.feature.rx, self.feature.ry, self.feature.rz = (
            f.text() for f in self.turns)


class MoveDialog(FeatureDialog):
    """Move Body.  Arrows at the body's middle drag it along X, Y and Z
    and a ring turns it about Z; the fields follow, and can still be
    typed.  Origin can be a point picked on the part."""

    def __init__(self, host, feature, is_new, snapshot=None):
        self._triad = None
        self._drag_from = None
        self._pending = False
        super().__init__(host, feature, "Move Body", "move", is_new, snapshot)
        viewport = getattr(host, "viewport", None)
        if viewport is not None:
            from .triad import Triad
            self._triad = Triad(viewport, self._triad_moved,
                                self._triad_done, turn=True)
            QtCore.QTimer.singleShot(0, self._place_triad)

    def build(self):
        self.origin = QtWidgets.QComboBox()
        for data, text in MoveFeature.ORIGINS:
            self.origin.addItem(text, data)
        self.origin.setToolTip(
            "Reset Origin: the body moved first so this point of it sits "
            "on the origin; the moves and turns below count from there")
        self.bind(self.origin)
        self.form.add("Origin", self.origin)
        self.point = SelectionField("Select a point")
        self.point.setToolTip("Click a corner, a face (its middle) or an "
                              "edge (its midpoint) to be the origin")
        self.point.pick_toggled.connect(
            lambda on: self.host.set_pick_mode("project" if on else None))
        self.point.cleared.connect(self._clear_point)
        self.form.add("Point", self.point)
        self.system = QtWidgets.QComboBox()
        for ucs in self.earlier(UCSFeature):
            self.system.addItem(icons.icon("ucs", 15), ucs.name, ucs.name)
        self.bind(self.system)
        self.form.add("UCS", self.system)
        if not self.system.count():
            # nothing to choose from until the part has one
            self.origin.removeItem(self.origin.findData("ucs"))
        self.origin.currentIndexChanged.connect(lambda _i: self._sync())
        self.form.add_separator()
        self.dx = self.expression(self.feature.dx)
        self.form.add("Move X", self.dx)
        self.dy = self.expression(self.feature.dy)
        self.form.add("Move Y", self.dy)
        self.dz = self.expression(self.feature.dz)
        self.form.add("Move Z", self.dz)
        self.form.add_separator()
        self.rx = self.expression(self.feature.rx, "deg")
        self.form.add("Rotate X", self.rx)
        self.ry = self.expression(self.feature.ry, "deg")
        self.form.add("Rotate Y", self.ry)
        self.rz = self.expression(self.feature.rz, "deg")
        self.form.add("Rotate Z", self.rz)
        hint = QtWidgets.QLabel("Drag the arrows in the view to move it, "
                                "the ring to turn it.")
        hint.setProperty("hint", True)
        hint.setWordWrap(True)
        self.form.add("", hint)

    def _sync(self):
        on = self.origin.currentData() == "point"
        self.form.set_visible(self.point, on)
        self.form.set_visible(self.system,
                              self.origin.currentData() == "ucs")
        if on and not self.feature.origin_at:
            QtCore.QTimer.singleShot(0, lambda: self.point.set_picking(True))
        elif not on and self.point.picking:
            self.point.set_picking(False)

    def _clear_point(self):
        self.feature.origin_at = ""
        self.point.set_count(0, "point")
        self.preview()

    def wants_selection(self):
        return "project" if self.point.picking else None

    def on_selection(self):
        if not self.point.picking:
            return
        shapes = self.host.viewport.selected_shapes()
        if not shapes:
            return
        from .triad import point_of
        at = point_of(shapes[0])
        if at is None:
            return
        self.feature.origin_at = "%s, %s, %s" % tuple(
            _length_value(c) if abs(c) >= 0.005 else "0" for c in at)
        self.point.set_count(1, "point")
        self.point.set_picking(False)
        self.host.viewport.clear_selection()
        self.preview()

    # -- the arrows ----------------------------------------------------------

    @staticmethod
    def _number(widget) -> float:
        try:
            return float(widget.value())
        except Exception:                               # noqa: BLE001
            return 0.0

    def _place_triad(self):
        if self._triad is None:
            return
        shape = getattr(self.doc, "shape", None)
        if self._closed or shape is None or shape.IsNull():
            self._triad.place(None)
            return
        x0, y0, z0, x1, y1, z1 = kernel.bounding_box(shape)
        self._triad.place(((x0 + x1) / 2, (y0 + y1) / 2, (z0 + z1) / 2))

    def _triad_moved(self, kind, index, amount):
        if self._closed:
            return
        if self._drag_from is None:
            self._drag_from = [self._number(w) for w in
                               (self.dx, self.dy, self.dz, self.rz)]
        start = self._drag_from
        if kind == "move":
            widget, value = (self.dx, self.dy, self.dz)[index], \
                start[index] + amount
            text = _length_value(value) if abs(value) >= 0.005 else "0"
        elif kind == "turn":
            widget, value = self.rz, start[3] + amount
            text = "%g" % round(value, 1)
        else:
            return
        widget.blockSignals(True)
        widget.set_text(text)
        widget.blockSignals(False)
        if not self._pending:
            self._pending = True
            QtCore.QTimer.singleShot(0, self._catch_up)

    def _triad_done(self, kind, index, amount):
        self._triad_moved(kind, index, amount)
        self._drag_from = None

    def _catch_up(self):
        self._pending = False
        if not self._closed:
            self.preview()

    def preview(self):
        super().preview()
        if self._triad is not None and not self._closed:
            self._place_triad()

    def closeEvent(self, event):
        if self._closed and self._triad is not None:
            self._triad.close()
            self._triad = None
        super().closeEvent(event)

    def load(self):
        for widget, name in ((self.dx, "dx"), (self.dy, "dy"), (self.dz, "dz"),
                             (self.rx, "rx"), (self.ry, "ry"), (self.rz, "rz")):
            widget.set_text(getattr(self.feature, name))
        self.origin.setCurrentIndex(max(0, self.origin.findData(
            self.feature.origin)))
        self.point.set_count(1 if self.feature.origin_at else 0, "point")
        self.system.setCurrentIndex(max(0, self.system.findData(
            self.feature.origin_at)))
        self._sync()

    def store(self):
        for widget, name in ((self.dx, "dx"), (self.dy, "dy"), (self.dz, "dz"),
                             (self.rx, "rx"), (self.ry, "ry"), (self.rz, "rz")):
            setattr(self.feature, name, widget.text())
        self.feature.origin = self.origin.currentData() or ""
        if self.feature.origin == "ucs":
            self.feature.origin_at = self.system.currentData() or ""
        elif self.feature.origin != "point":
            self.feature.origin_at = ""


class DirectEditDialog(FeatureDialog):
    LAYOUT = (("Input Geometry", (("Edit", "mode"), ("Faces", "picker"))),
              ("Behavior", (("Move X", "dx"), ("Move Y", "dy"),
                            ("Move Z", "dz"), ("Axis", "axis"),
                            ("Angle", "angle"), ("Distance", "distance"),
                            (None, "hint"))))

    """Inventor's Direct: pick faces, then move, rotate, size or delete
    them, on any solid, an imported one included."""

    MODES = [
        ("move", "free_move", "Move - a hole, pocket or boss moved, or a "
         "face moved along its normal"),
        ("rotate", "free_rotate", "Rotate - a hole, pocket or boss turned "
         "about an axis through its middle"),
        ("size", "offset", "Size - the faces pushed out of the solid, a "
         "wall made thicker, or in, a hole made bigger"),
        ("delete", "delete", "Delete - the faces taken away and the gap "
         "closed by the faces round them"),
    ]

    def __init__(self, host, feature, is_new, snapshot=None):
        self._triad = None
        self._centre = None             # the picked faces' middle, as picked
        self._drag_from = None          # the move fields when a drag began
        self._pending = False
        super().__init__(host, feature, "Direct Edit", "free_move", is_new,
                         snapshot)
        viewport = getattr(host, "viewport", None)
        if viewport is not None:
            from .triad import Triad
            self._triad = Triad(viewport, self._triad_moved,
                                self._triad_done, turn=False)
            QtCore.QTimer.singleShot(0, self._place_triad)

    # -- arrows on the picked faces ------------------------------------------
    #
    # Click a face and X, Y and Z arrows stand on it; pull one and the face
    # goes with it, the Move fields following.  In Rotate the ring turns it
    # about the axis chosen; in Size one arrow along the face pushes it out.

    def _faces_centre(self):
        base = self.host.pick_shape()
        if base is None or not len(self.feature.refs):
            return None
        try:
            faces, _lost = self.feature.refs.resolve_all(base)
        except Exception:                               # noqa: BLE001
            return None
        if not faces:
            return None
        return kernel.shape_centre(kernel.compound(faces))

    @staticmethod
    def _number(widget) -> float:
        try:
            return float(widget.value())
        except Exception:                               # noqa: BLE001
            try:
                return float(widget.text())
            except Exception:                           # noqa: BLE001
                return 0.0

    def _place_triad(self):
        if self._triad is None:
            return
        mode = self.mode.value()
        if self._closed or not len(self.feature.refs) or mode == "delete":
            self._triad.place(None)
            return
        if self._centre is None:
            self._centre = self._faces_centre()
        if self._centre is None:
            self._triad.place(None)
            return
        from .triad import AXES
        if mode == "move":
            at = tuple(self._centre[i] + self._number(w) for i, w in
                       enumerate((self.dx, self.dy, self.dz)))
            self._triad.turn = False
            self._triad.enabled = [True, True, True]
            self._triad.labels = ["X", "Y", "Z"]
            self._triad.place(at, AXES)
        elif mode == "rotate":
            axis = {"X": 0, "Y": 1}.get(self.axis.currentData(), 2)
            others = [AXES[k] for k in range(3) if k != axis]
            self._triad.turn = True
            self._triad.enabled = [False, False, False]
            self._triad.place(self._centre, others + [AXES[axis]])
        else:
            # size: one arrow out of the solid, from the faces' middle
            normal = (0.0, 0.0, 1.0)
            base = self.host.pick_shape()
            try:
                faces, _l = self.feature.refs.resolve_all(base)
                normal = kernel.face_normal(faces[0]) or normal
            except Exception:                           # noqa: BLE001
                pass
            from .triad import _cross, _unit
            n = _unit(normal)
            helper = (0.0, 0.0, 1.0) if abs(n[2]) < 0.9 else (1.0, 0.0, 0.0)
            u = _unit(_cross(helper, n))
            v = _unit(_cross(n, u))
            self._triad.turn = False
            self._triad.enabled = [False, False, True]
            self._triad.labels = ["", "", "Size"]
            at = tuple(self._centre[i] + n[i] * self._number(self.distance)
                       for i in range(3))
            self._triad.place(at, [u, v, n])

    def _triad_moved(self, kind, index, amount):
        if self._closed:
            return
        if self._drag_from is None:
            self._drag_from = {
                "move": [self._number(w) for w in
                         (self.dx, self.dy, self.dz)],
                "turn": self._number(self.angle),
                "size": self._number(self.distance)}
        start = self._drag_from
        mode = self.mode.value()
        if kind == "move" and mode == "move":
            widget = (self.dx, self.dy, self.dz)[index]
            widget.blockSignals(True)
            widget.set_text(_length_value(start["move"][index] + amount)
                            if abs(start["move"][index] + amount) >= 0.005
                            else "0")
            widget.blockSignals(False)
        elif kind == "move" and mode == "size":
            self.distance.blockSignals(True)
            self.distance.set_text(_length_value(start["size"] + amount)
                                   if abs(start["size"] + amount) >= 0.005
                                   else "0")
            self.distance.blockSignals(False)
        elif kind == "turn":
            self.angle.blockSignals(True)
            self.angle.set_text("%g" % round(start["turn"] + amount, 1))
            self.angle.blockSignals(False)
        if not self._pending:
            self._pending = True
            QtCore.QTimer.singleShot(0, self._catch_up)

    def _triad_done(self, kind, index, amount):
        self._triad_moved(kind, index, amount)
        self._drag_from = None

    def _catch_up(self):
        self._pending = False
        if not self._closed:
            self.preview()

    def preview(self):
        super().preview()
        if self._triad is not None and not self._closed:
            self._place_triad()

    def closeEvent(self, event):
        if self._closed and self._triad is not None:
            self._triad.close()
            self._triad = None
        super().closeEvent(event)

    def build(self):
        self.mode = SegmentedControl(self.MODES)
        self.bind(self.mode)
        self.form.add("Edit", self.mode)

        self.picker = SelectionField("Select faces")
        self.picker.pick_toggled.connect(
            lambda on: self.host.set_pick_mode("face" if on else None))
        self.picker.cleared.connect(self._clear)
        self.form.add("Faces", self.picker)

        self.dx = self.expression(self.feature.dx)
        self.form.add("Move X", self.dx)
        self.dy = self.expression(self.feature.dy)
        self.form.add("Move Y", self.dy)
        self.dz = self.expression(self.feature.dz)
        self.form.add("Move Z", self.dz)

        self.axis = QtWidgets.QComboBox()
        for name in ("X", "Y", "Z"):
            self.axis.addItem("Parallel to %s" % name, name)
        self.bind(self.axis)
        self.form.add("Axis", self.axis)
        self.angle = self.expression(self.feature.angle, "deg")
        self.form.add("Angle", self.angle)

        self.distance = self.expression(self.feature.distance)
        self.form.add("Distance", self.distance)

        self.hint = QtWidgets.QLabel()
        self.hint.setProperty("hint", True)
        self.hint.setWordWrap(True)
        self.form.add("", self.hint)

        self.mode.changed.connect(lambda _m: (self._sync(),
                                              self._place_triad()))
        self.axis.currentIndexChanged.connect(
            lambda _i: self._place_triad())
        QtCore.QTimer.singleShot(0, lambda: self.picker.set_picking(True))

    def _sync(self):
        mode = self.mode.value()
        for widget in (self.dx, self.dy, self.dz):
            self.form.set_visible(widget, mode == "move")
        self.form.set_visible(self.axis, mode == "rotate")
        self.form.set_visible(self.angle, mode == "rotate")
        self.form.set_visible(self.distance, mode == "size")
        self.hint.setText({
            "move": "Pick every face of the hole, pocket or boss to move. "
                    "A single flat face of the part moves along its normal.",
            "rotate": "Pick every face of the hole, pocket or boss; it turns "
                      "about an axis through its middle.",
            "size": "Positive pushes the faces out of the solid: a wall "
                    "thickens, a hole closes in. Negative pulls them in, "
                    "and a hole grows.",
            "delete": "The faces go, and the faces round them close the "
                      "gap, as if what made them was never there.",
        }.get(mode, ""))

    def wants_selection(self):
        return "face" if self.picker.picking else None

    def _clear(self):
        self._centre = None
        self.feature.refs = RefSet()
        self.picker.set_count(0, "face")
        self.host.viewport.clear_selection()
        self.preview()

    def on_selection(self):
        if not self.picker.picking or self._in_selection:
            return
        picked = self.host.viewport.selected_faces()
        base = self.host.pick_shape()
        if not picked or base is None:
            return
        self._in_selection = True
        try:
            fresh = RefSet()
            fresh.capture_from(base, "face", picked)
            for ref in fresh:
                match = next((e for e in self.feature.refs
                              if e.same_as(ref)), None)
                if match is not None:
                    self.feature.refs.refs.remove(match)
                else:
                    self.feature.refs.add(ref)
            self.picker.set_count(len(self.feature.refs), "face")
            self._centre = None
            self.host.viewport.clear_selection()
        finally:
            self._in_selection = False
        self.preview()

    def load(self):
        self.mode.set_value(self.feature.mode)
        self.picker.set_count(len(self.feature.refs), "face")
        for widget, name in ((self.dx, "dx"), (self.dy, "dy"),
                             (self.dz, "dz"), (self.angle, "angle"),
                             (self.distance, "distance")):
            widget.set_text(getattr(self.feature, name))
        self.axis.setCurrentIndex(max(0, self.axis.findData(
            self.feature.axis)))
        self._sync()

    def store(self):
        self.feature.mode = self.mode.value()
        for widget, name in ((self.dx, "dx"), (self.dy, "dy"),
                             (self.dz, "dz"), (self.angle, "angle"),
                             (self.distance, "distance")):
            setattr(self.feature, name, widget.text())
        self.feature.axis = self.axis.currentData() or "Z"


class DeleteBodyDialog(FeatureDialog):
    """Inventor's Delete Solid Body: the solids to take out."""

    def __init__(self, host, feature, is_new, snapshot=None):
        super().__init__(host, feature, "Delete Body", "delete", is_new,
                         snapshot)

    def build(self):
        self.solids = self.solids_picker(self.feature.solids)
        self.solids.setToolTip("The solids to take out, picked by any face "
                               "of theirs or their row in the tree")
        self.form.add("Solids", self.solids)
        hint = QtWidgets.QLabel("They come back if this step is deleted or "
                                "suppressed.")
        hint.setProperty("hint", True)
        hint.setWordWrap(True)
        self.form.add("", hint)
        QtCore.QTimer.singleShot(0, lambda: self.solids.set_picking(True))

    def load(self):
        pass

    def store(self):
        self.feature.solids = self.picked_solids()


class EmbossDialog(FeatureDialog):
    LAYOUT = (
        ("Input Geometry", (("Profiles", "profiles"), ("Face", "face"))),
        ("Behavior", (("Type", "mode"), ("Depth", "depth"), (None, "flip"),
                      (None, "wrap"))),
    )

    """Inventor's Emboss: the profile, raised or engraved, how deep, on
    which face, and whether it wraps round it."""

    MODES = [
        ("emboss", "emboss",
         "Emboss from Face - raise the profile out of the face"),
        ("engrave", "engrave",
         "Engrave from Face - cut the profile into the face"),
    ]

    def __init__(self, host, feature, is_new, snapshot=None):
        super().__init__(host, feature, "Emboss", "emboss", is_new, snapshot)

    def build(self):
        self.form.add("Profile", self.profile_field())
        self.mode = SegmentedControl(self.MODES)
        self.bind(self.mode)
        self.form.add("Type", self.mode)
        self.depth = self.expression(self.feature.depth)
        self.form.add("Depth", self.depth)

        self.face = self.pick_field("Select face", "face", "face",
                                    self._face_from_view)
        self.face.cleared.connect(self._clear_face)
        self.face.setToolTip("The face to emboss on; left empty, the first "
                             "one the profile meets")
        self.form.add("Face", self.face)
        self.flip = QtWidgets.QCheckBox("Reverse direction")
        self.flip.setToolTip("Look for the face the other way from the "
                             "sketch")
        self.bind(self.flip)
        self.form.add("", self.flip)
        self.wrap = QtWidgets.QCheckBox("Wrap to Face")
        self.wrap.setToolTip("Wrap the profile round a cylindrical face, "
                             "as a label goes round a bottle, instead of "
                             "casting it straight onto it")
        self.bind(self.wrap)
        self.form.add("", self.wrap)

    def _show_face(self) -> None:
        if len(self.feature.face):
            self.face.set_count(1, "face")
        else:
            self.face.set_count(0, "face")

    def _face_from_view(self, shapes) -> None:
        from OCP.TopAbs import TopAbs_FACE
        base = self.host.pick_shape()
        if base is None:
            return
        picked = [s for s in shapes if s.ShapeType() == TopAbs_FACE]
        if not picked:
            return
        ref = RefSet()
        ref.capture_from(base, "face", picked[:1])
        if len(ref):
            self.feature.face = ref
            self._show_face()
            self.face.set_picking(False)
            self.preview()

    def _clear_face(self) -> None:
        self.feature.face = RefSet()
        self._show_face()
        self.preview()

    def load(self):
        self.mode.set_value(self.feature.mode)
        self.depth.set_text(self.feature.depth)
        self.flip.setChecked(self.feature.reversed)
        self.wrap.setChecked(self.feature.wrap)
        self._show_face()

    def store(self):
        self.feature.mode = self.mode.value()
        self.feature.depth = self.depth.text()
        self.feature.reversed = self.flip.isChecked()
        self.feature.wrap = self.wrap.isChecked()


class SheetFaceDialog(FeatureDialog):
    """Sheet metal's Face: the profile, given the sheet's thickness."""

    def __init__(self, host, feature, is_new, snapshot=None):
        super().__init__(host, feature, "Face", "sm_face", is_new, snapshot)

    def build(self):
        self.form.add("Profile", self.profile_field())
        self.thickness = self.expression(self.feature.thickness)
        self.thickness.setToolTip("Thickness, from Sheet Metal Defaults, "
                                  "unless something else is typed")
        self.form.add("Thickness", self.thickness)
        self.flip = QtWidgets.QCheckBox("Flip direction")
        self.flip.setToolTip("Into the sketch's other side")
        self.bind(self.flip)
        self.form.add("", self.flip)

    def load(self):
        self.thickness.set_text(self.feature.thickness)
        self.flip.setChecked(self.feature.reversed)

    def store(self):
        self.feature.thickness = self.thickness.text()
        self.feature.reversed = self.flip.isChecked()


class FlangeDialog(FeatureDialog):
    """Inventor's Flange: the edges, how high, at what angle, round what
    radius, which way, and where the bend sits.  An arrow on the first
    edge's wall drags the height, as Extrude's drags its distance."""

    POSITIONS = [
        ("inside", "sm_inside",
         "Inside of base face extents - the wall's outside lines up with "
         "the edge"),
        ("adjacent", "sm_adjacent",
         "Bend from the adjacent face - the bend starts at the edge"),
    ]
    HANDLE_PICK = 12

    def __init__(self, host, feature, is_new, snapshot=None):
        self._handle_drawn = []
        self._handle_axis = None
        self._handle_dragging = False
        self._handle_pending = False
        super().__init__(host, feature, "Flange", "sm_flange", is_new,
                         snapshot)
        viewport = getattr(host, "viewport", None)
        if viewport is not None:
            viewport.drag_handle = self._handle_hit
            viewport.handle_drag_started.connect(self._handle_started)
            viewport.axis_drag_moved.connect(self._handle_moved)
            viewport.axis_drag_finished.connect(self._handle_finished)
            # the arrow stays the same size on screen, zoomed in or out
            viewport.span_changed.connect(self._draw_handle)

    def build(self):
        self.edges = self.pick_field("Select edges", "edge", "edge",
                                     self._edges_from_view)
        self.edges.cleared.connect(self._clear_edges)
        self.edges.setToolTip("The edges of the sheet to bend a wall up "
                              "from; pick one again to drop it")
        self.form.add("Edges", self.edges)
        self.height = self.expression(self.feature.height)
        self.form.add("Distance", self.height)
        self.angle = self.expression(self.feature.angle, "deg")
        self.form.add("Flange Angle", self.angle)
        self.radius = self.expression(self.feature.bend_radius)
        self.form.add("Bend Radius", self.radius)
        self.flip = QtWidgets.QCheckBox("Flip direction")
        self.flip.setToolTip("Bend the wall the other way, from the "
                             "sheet's other face")
        self.bind(self.flip)
        self.form.add("", self.flip)
        self.position = SegmentedControl(self.POSITIONS)
        self.bind(self.position)
        self.form.add("Bend Position", self.position)
        # Inventor's Corner Defaults, for edges picked together
        self.automiter = QtWidgets.QCheckBox("Auto-Mitering (Symmetric Gap)")
        self.automiter.setToolTip(
            "Edges picked together meet at their shared corners, at any "
            "angle, parted by the miter gap")
        self.bind(self.automiter)
        self.form.add("Corners", self.automiter)
        self.miter_gap = self.expression(self.feature.miter_gap
                                         or self._own_gap())
        self.miter_gap.setToolTip("The gap between two walls at a corner, "
                                  "the sheet's thickness to start with, as "
                                  "Inventor's; a formula like "
                                  "Thickness / 2 works too")
        self.form.add("Miter Gap", self.miter_gap)
        from ..core.sheetmetal import RELIEFS
        self.relief = QtWidgets.QComboBox()
        for key, label in RELIEFS:
            self.relief.addItem(label, key)
        self.relief.setToolTip(
            "2-Bend Relief: what is cut where two bends meet at a corner. "
            "Trim to Bend ends each bend at the other's bend line; Round "
            "cuts a round hole that ends where the bends end; Tear carries "
            "the gap between the walls down through the bends to the "
            "sheet")
        self.bind(self.relief)
        self.form.add("Corner Relief", self.relief)
        QtCore.QTimer.singleShot(0, lambda: self.edges.set_picking(True))

    def _show_edges(self) -> None:
        self.edges.set_count(len(self.feature.edges), "edge")

    def _edges_from_view(self, shapes) -> None:
        from OCP.TopAbs import TopAbs_EDGE
        base = self.host.pick_shape()
        if base is None:
            return
        picked = [s for s in shapes if s.ShapeType() == TopAbs_EDGE]
        if not picked:
            return
        fresh = RefSet()
        fresh.capture_from(base, "edge", picked)
        for ref in fresh:
            match = next((e for e in self.feature.edges if e.same_as(ref)),
                         None)
            if match is not None:
                self.feature.edges.refs.remove(match)
            else:
                self.feature.edges.add(ref)
        self._show_edges()

    def _clear_edges(self) -> None:
        self.feature.edges = RefSet()
        self._show_edges()
        self.preview()

    def load(self):
        self.height.set_text(self.feature.height)
        self.angle.set_text(self.feature.angle)
        self.radius.set_text(self.feature.bend_radius)
        self.flip.setChecked(self.feature.flipped)
        self.position.set_value(self.feature.position)
        self.automiter.setChecked(self.feature.automiter)
        self.miter_gap.set_text(self.feature.miter_gap or self._own_gap())
        # Square is no longer offered: a part that has it is made Round
        self.relief.setCurrentIndex(max(0, self.relief.findData(
            "round" if self.feature.relief == "square"
            else self.feature.relief)))
        self._show_edges()

    def store(self):
        self.feature.height = self.height.text()
        self.feature.angle = self.angle.text()
        self.feature.bend_radius = self.radius.text()
        self.feature.flipped = self.flip.isChecked()
        self.feature.position = self.position.value()
        self.feature.automiter = self.automiter.isChecked()
        # left as the rules have it, it goes on following them
        gap = self.miter_gap.text().strip()
        self.feature.miter_gap = "" if gap == self._own_gap() else gap
        self.feature.relief = self.relief.currentData() or "trim"

    def _own_gap(self) -> str:
        """The corner gap of the part's Sheet Metal Defaults."""
        sheet = getattr(self.host.document, "sheet_metal", None)
        return (sheet.gap if sheet is not None else "") or "Thickness"

    # -- the arrow that drags the height ----------------------------------

    def _handle_geometry(self):
        """(base, direction) of the first edge's wall, or None."""
        from ..core import sheetmetal
        from ..core.params import evaluate
        if not len(self.feature.edges):
            return None
        base_shape = self.host.pick_shape()
        if base_shape is None:
            return None
        try:
            found = self.feature.edges.resolve_all(base_shape)[0]
            if not found:
                return None
            scope = self.doc.parameter_scope()
            t = float(evaluate(self.feature.thickness, scope))
            r = float(evaluate(self.radius.text(), scope))
            a = float(evaluate(self.angle.text(), scope))
            return sheetmetal.flange_wall_tip(
                base_shape, found[0], t, r, a, self.flip.isChecked(),
                self.position.value())
        except Exception:
            return None

    def _handle_tip(self):
        axis = self._handle_geometry()
        if axis is None:
            return None, None
        base, direction = axis
        reach = self.height.value()
        return axis, tuple(base[i] + direction[i] * reach for i in range(3))

    def _draw_handle(self) -> None:
        viewport = getattr(self.host, "viewport", None)
        if viewport is None:
            return
        viewport.remove_drawn(self._handle_drawn)
        self._handle_drawn = []
        if self._closed:
            return
        axis, tip = self._handle_tip()
        self._handle_axis = axis
        if axis is None:
            viewport.redraw()
            return
        with viewport.collecting() as drawn:
            viewport.draw_arrow(tip, axis[1], C.annotation, preview=False,
                                width=2.5)
            label = unitlib.length_text(self.height.value(),
                                        self.height.doc_unit)
            length = max(2.0, viewport.view_span() * 0.11)
            beside = tuple(tip[i] + axis[1][i] * length * 1.15
                           for i in range(3))
            viewport.draw_text(label, beside, C.annotation, 16.0)
        viewport.over_all(drawn)
        self._handle_drawn = drawn
        viewport.redraw()

    def _handle_hit(self, x: int, y: int):
        if self._closed or self._handle_axis is None:
            return None
        viewport = self.host.viewport
        axis, tip = self._handle_tip()
        if axis is None:
            return None
        length = max(2.0, viewport.view_span() * 0.11)
        end = tuple(tip[i] + axis[1][i] * length for i in range(3))
        ax, ay = viewport.project(tip)
        bx, by = viewport.project(end)
        dx, dy = bx - ax, by - ay
        span = dx * dx + dy * dy
        t = 0.0 if span == 0 else max(0.0, min(1.0, (
            (x - ax) * dx + (y - ay) * dy) / span))
        px, py = ax + t * dx, ay + t * dy
        if (x - px) ** 2 + (y - py) ** 2 > self.HANDLE_PICK ** 2:
            return None
        return axis[0], axis[1]

    def _handle_started(self, along: float) -> None:
        if self._closed or self._handle_axis is None:
            return
        self._grab_offset = along - self.height.value()
        self._handle_dragging = True

    def _handle_moved(self, along: float) -> None:
        if not self._handle_dragging or self._closed:
            return
        value = max(0.01, along - self._grab_offset)
        self.height.blockSignals(True)
        self.height.set_text(_length_value(value))
        self.height.blockSignals(False)
        if not self._handle_pending:
            self._handle_pending = True
            QtCore.QTimer.singleShot(0, self._handle_catch_up)

    def _handle_catch_up(self) -> None:
        self._handle_pending = False
        if not self._closed:
            self.preview()

    def _handle_finished(self, along: float) -> None:
        if not self._handle_dragging:
            return
        self._handle_moved(along)
        self._handle_dragging = False

    def _drop_handle(self) -> None:
        viewport = getattr(self.host, "viewport", None)
        if viewport is None:
            return
        viewport.remove_drawn(self._handle_drawn)
        self._handle_drawn = []
        if viewport.drag_handle == self._handle_hit:
            viewport.drag_handle = None
        for signal, slot in ((viewport.handle_drag_started,
                              self._handle_started),
                             (viewport.axis_drag_moved, self._handle_moved),
                             (viewport.axis_drag_finished,
                              self._handle_finished),
                             (viewport.span_changed, self._draw_handle)):
            try:
                signal.disconnect(slot)
            except (RuntimeError, TypeError):
                pass
        viewport.redraw()

    def preview(self) -> None:
        super().preview()
        self._draw_handle()

    def closeEvent(self, event: QtGui.QCloseEvent) -> None:
        if self._closed:
            self._drop_handle()
        super().closeEvent(event)


def newest_sketch(combo: QtWidgets.QComboBox, current: int) -> None:
    """A new feature starts on the sketch made last, the one just drawn
    for it; one being edited stays on its own."""
    if combo.findData(current) < 0 and combo.count():
        combo.blockSignals(True)
        combo.setCurrentIndex(combo.count() - 1)
        combo.blockSignals(False)


class _EdgesDialog(FeatureDialog):
    """A sheet metal feature picked by edges: they add and drop with
    each click, as Inventor's do."""

    def edges_field(self, tip: str) -> SelectionField:
        field = self.pick_field("Select edges", "edge", "edge",
                                self._edges_from_view)
        field.cleared.connect(self._clear_edges)
        field.setToolTip(tip)
        self.edges = field
        QtCore.QTimer.singleShot(0, lambda: field.set_picking(True))
        return field

    def _show_edges(self) -> None:
        self.edges.set_count(len(self.feature.edges), "edge")

    def _edges_from_view(self, shapes) -> None:
        from OCP.TopAbs import TopAbs_EDGE
        base = self.host.pick_shape()
        if base is None:
            return
        picked = [s for s in shapes if s.ShapeType() == TopAbs_EDGE]
        if not picked:
            return
        fresh = RefSet()
        fresh.capture_from(base, "edge", picked)
        for ref in fresh:
            match = next((e for e in self.feature.edges if e.same_as(ref)),
                         None)
            if match is not None:
                self.feature.edges.refs.remove(match)
            else:
                self.feature.edges.add(ref)
        self._show_edges()

    def _clear_edges(self) -> None:
        self.feature.edges = RefSet()
        self._show_edges()
        self.preview()


class HemDialog(_EdgesDialog):
    """Inventor's Hem: the edges, the kind, and its two values."""

    KINDS = [
        ("single", "sm_hem", "Single - folded back flat, a gap under it"),
        ("teardrop", "sm_hem_teardrop",
         "Teardrop - curled past a half turn"),
        ("rolled", "sm_hem_rolled", "Rolled - curled round a radius"),
        ("double", "sm_hem_double", "Double - folded back twice"),
    ]

    def __init__(self, host, feature, is_new, snapshot=None):
        super().__init__(host, feature, "Hem", "sm_hem", is_new, snapshot)

    def build(self):
        self.form.add("Edges", self.edges_field(
            "The edges of the sheet to fold back"))
        self.kind = SegmentedControl(self.KINDS)
        self.form.add("Type", self.kind)
        self.first = self.expression(self.feature.first)
        self.second = self.expression(self.feature.second)
        self.form.add("Gap", self.first)
        self.form.add("Length", self.second)
        self.flip = QtWidgets.QCheckBox("Flip direction")
        self.flip.setToolTip("Fold it over the sheet's other face")
        self.bind(self.flip)
        self.form.add("", self.flip)
        self.kind.changed.connect(self._kind_changed)
        self.bind(self.kind)

    def _labels(self) -> None:
        from ..core.features import HemFeature
        probe = HemFeature()
        probe.kind = self.kind.value()
        a, b = probe.labels()
        self.form.set_label(self.first, a.title())
        self.form.set_label(self.second, b.title())
        self.second.set_unit("deg" if b == "angle" else "mm")

    def _kind_changed(self, kind) -> None:
        from ..core import sheetmetal
        # a value left at the last kind's default takes the new kind's
        old = getattr(self, "_shown_kind", self.feature.kind)
        before = sheetmetal.hem_defaults(old)
        after = sheetmetal.hem_defaults(self.kind.value())
        if self.first.text() == before[0]:
            self.first.set_text(after[0])
        if self.second.text() == before[1]:
            self.second.set_text(after[1])
        self._shown_kind = self.kind.value()
        self._labels()

    def load(self):
        self.kind.set_value(self.feature.kind)
        self._shown_kind = self.feature.kind
        self.first.set_text(self.feature.first)
        self.second.set_text(self.feature.second)
        self.flip.setChecked(self.feature.flipped)
        self._labels()
        self._show_edges()

    def store(self):
        self.feature.kind = self.kind.value()
        self.feature.first = self.first.text()
        self.feature.second = self.second.text()
        self.feature.flipped = self.flip.isChecked()


class CornerSeamDialog(_EdgesDialog):
    """Inventor's Corner Seam: the two wall edges facing each other across
    an open corner, and the gap to leave."""

    def __init__(self, host, feature, is_new, snapshot=None):
        super().__init__(host, feature, "Corner Seam", "sm_corner", is_new,
                         snapshot)

    def build(self):
        self.form.add("Edges", self.edges_field(
            "The two edges, one on each wall, facing each other across "
            "the corner"))
        self.gap = self.expression(self.feature.gap)
        self.form.add("Gap", self.gap)
        from ..core.sheetmetal import RELIEFS
        self.relief = QtWidgets.QComboBox()
        for key, label in RELIEFS:
            self.relief.addItem(label, key)
        self.relief.setToolTip(
            "2-Bend Relief: what is cut where the two bends meet. Round "
            "cuts a round hole that ends where the bends end; Tear "
            "carries the bends on so the gap runs down to the sheet")
        self.bind(self.relief)
        self.form.add("Corner Relief", self.relief)

    def load(self):
        self.gap.set_text(self.feature.gap)
        # Square is no longer offered: a part that has it is made Round
        self.relief.setCurrentIndex(max(0, self.relief.findData(
            "round" if self.feature.relief == "square"
            else self.feature.relief)))
        self._show_edges()

    def store(self):
        self.feature.gap = self.gap.text()
        self.feature.relief = self.relief.currentData() or "trim"


class FoldDialog(FeatureDialog):
    """Inventor's Fold: a line sketched on the sheet, the angle, the
    radius, and which side turns which way."""

    def __init__(self, host, feature, is_new, snapshot=None):
        super().__init__(host, feature, "Fold", "sm_fold", is_new, snapshot)

    def build(self):
        self.sketch = self.sketch_combo(self.feature.sketch_id)
        self.form.add("Sketch", self.sketch)
        self.line = QtWidgets.QComboBox()
        self.bind(self.line)
        self.form.add("Bend Line", self.line)
        self.angle = self.expression(self.feature.angle, "deg")
        self.form.add("Fold Angle", self.angle)
        self.radius = self.expression(self.feature.bend_radius)
        self.form.add("Bend Radius", self.radius)
        self.flip_side = QtWidgets.QCheckBox("Flip side")
        self.flip_side.setToolTip("Fold the sheet on the line's other side")
        self.bind(self.flip_side)
        self.form.add("", self.flip_side)
        self.flip_direction = QtWidgets.QCheckBox("Flip direction")
        self.flip_direction.setToolTip("Fold it the other way, down")
        self.bind(self.flip_direction)
        self.form.add("", self.flip_direction)
        self.sketch.currentIndexChanged.connect(lambda _i: self._lines())

    def _lines(self) -> None:
        self.line.blockSignals(True)
        self.line.clear()
        owner = self.doc.feature(int(self.sketch.currentData() or 0))
        sketch = getattr(owner, "sketch", None)
        if sketch is not None:
            for eid, entity in sketch.entities.items():
                if entity.kind == "line" and not entity.construction:
                    a = sketch.points[entity.points[0]]
                    b = sketch.points[entity.points[1]]
                    self.line.addItem("Line %d, %.4g long" % (
                        eid, math.hypot(b.x - a.x, b.y - a.y)), eid)
        pos = self.line.findData(self.feature.line)
        self.line.setCurrentIndex(max(0, pos))
        self.line.blockSignals(False)

    def load(self):
        newest_sketch(self.sketch, self.feature.sketch_id)
        self._lines()
        self.angle.set_text(self.feature.angle)
        self.radius.set_text(self.feature.bend_radius)
        self.flip_side.setChecked(self.feature.flip_side)
        self.flip_direction.setChecked(self.feature.flip_direction)

    def store(self):
        self.feature.sketch_id = int(self.sketch.currentData() or 0)
        self.feature.line = int(self.line.currentData() or 0)
        self.feature.angle = self.angle.text()
        self.feature.bend_radius = self.radius.text()
        self.feature.flip_side = self.flip_side.isChecked()
        self.feature.flip_direction = self.flip_direction.isChecked()


class BendPartDialog(FoldDialog):
    """Inventor's Bend Part: the line, which two sizes make the bend, the
    side of the line and which way it goes."""

    def __init__(self, host, feature, is_new, snapshot=None):
        FeatureDialog.__init__(self, host, feature, "Bend Part", "bend_part",
                               is_new, snapshot)

    def build(self):
        from ..core.bendpart import KINDS, SIDES
        self.sketch = self.sketch_combo(self.feature.sketch_id)
        self.form.add("Sketch", self.sketch)
        self.line = QtWidgets.QComboBox()
        self.bind(self.line)
        self.form.add("Bend Line", self.line)
        self.solids_row()
        self.kind = QtWidgets.QComboBox()
        for key, label in KINDS:
            self.kind.addItem(label, key)
        self.kind.setToolTip("Which two sizes make the bend; the third "
                             "follows from them")
        self.bind(self.kind)
        self.form.add("Type", self.kind)
        self.radius = self.expression(self.feature.radius)
        self.radius.setToolTip("To the plane of the sketch, which keeps its "
                               "length")
        self.form.add("Radius", self.radius)
        self.angle = self.expression(self.feature.angle, "deg")
        self.form.add("Angle", self.angle)
        self.arc = self.expression(self.feature.arc)
        self.form.add("Arc Length", self.arc)
        self.side = QtWidgets.QComboBox()
        for key, label in SIDES:
            self.side.addItem(label, key)
        self.side.setToolTip("Which side of the line bends; the other stays "
                             "where it is")
        self.bind(self.side)
        self.form.add("Side", self.side)
        self.reverse = QtWidgets.QCheckBox("Reverse direction")
        self.reverse.setToolTip("Bend it the other way, down")
        self.bind(self.reverse)
        self.form.add("", self.reverse)
        self.sketch.currentIndexChanged.connect(lambda _i: self._lines())
        self.kind.currentIndexChanged.connect(lambda _i: self._sizes())

    def _sizes(self) -> None:
        kind = self.kind.currentData()
        self.form.set_visible(self.radius, kind != "arc_angle")
        self.form.set_visible(self.angle, kind != "radius_arc")
        self.form.set_visible(self.arc, kind != "radius_angle")

    def load(self):
        newest_sketch(self.sketch, self.feature.sketch_id)
        self._lines()
        f = self.feature
        self.kind.setCurrentIndex(max(0, self.kind.findData(f.kind)))
        self.side.setCurrentIndex(max(0, self.side.findData(f.side)))
        for key in ("radius", "angle", "arc"):
            getattr(self, key).set_text(getattr(f, key))
        self.reverse.setChecked(f.reverse)
        self._sizes()

    def store(self):
        f = self.feature
        f.sketch_id = int(self.sketch.currentData() or 0)
        f.line = int(self.line.currentData() or 0)
        f.kind = self.kind.currentData()
        f.side = self.side.currentData()
        for key in ("radius", "angle", "arc"):
            setattr(f, key, getattr(self, key).text())
        f.reverse = self.reverse.isChecked()
        f.solids = self.picked_solids()


class TwistDialog(FeatureDialog):
    """The axis, the angle, and all of the solid or a length of it."""

    def __init__(self, host, feature, is_new, snapshot=None):
        super().__init__(host, feature, "Twist", "twist", is_new, snapshot)

    def build(self):
        self.axis = AxisField(self, ("X", "Y", "Z"), "axis", "axis")
        self.axis.changed.connect(self.preview)
        self.form.add("Axis", self.axis)
        self.solids_row()
        self.angle = self.expression(self.feature.angle, "deg")
        self.angle.setToolTip("How far the far end has turned; more than "
                              "360 goes round again")
        self.form.add("Angle", self.angle)
        self.whole = QtWidgets.QCheckBox("The whole length")
        self.bind(self.whole)
        self.whole.toggled.connect(lambda _on: self._over())
        self.form.add("", self.whole)
        self.start = self.expression(self.feature.start)
        self.start.setToolTip("Where the twist begins, from the near end")
        self.form.add("Start", self.start)
        self.length = self.expression(self.feature.length)
        self.length.setToolTip("How much of it twists; the rest is carried "
                               "round as it is")
        self.form.add("Length", self.length)

    def _over(self) -> None:
        part = not self.whole.isChecked()
        self.form.set_visible(self.start, part)
        self.form.set_visible(self.length, part)

    def load(self):
        f = self.feature
        self.axis.set_value(f.axis, f.axis_ref, f.flip)
        self.whole.setChecked(f.whole)
        for key in ("angle", "start", "length"):
            getattr(self, key).set_text(getattr(f, key))
        self._over()

    def store(self):
        f = self.feature
        f.axis, f.axis_ref = self.axis.name, self.axis.ref
        f.flip = self.axis.flipped
        f.whole = self.whole.isChecked()
        for key in ("angle", "start", "length"):
            setattr(f, key, getattr(self, key).text())
        f.solids = self.picked_solids()


class ContourFlangeDialog(FeatureDialog):
    """Inventor's Contour Flange: an open path in a sketch, how wide, which
    way, and which side the thickness goes."""

    DIRECTIONS = [
        ("positive", "dir_default", "Along the sketch's normal"),
        ("negative", "dir_flipped", "The other way"),
        ("symmetric", "dir_symmetric", "Half each way"),
    ]

    def __init__(self, host, feature, is_new, snapshot=None):
        super().__init__(host, feature, "Contour Flange", "sm_contour",
                         is_new, snapshot)

    def build(self):
        self.sketch = self.sketch_combo(self.feature.sketch_id)
        self.sketch.setToolTip("A sketch with an open path of lines: the "
                               "inside of the sheet")
        self.form.add("Profile", self.sketch)
        self.width = self.expression(self.feature.width)
        self.form.add("Distance", self.width)
        self.direction = SegmentedControl(self.DIRECTIONS)
        self.bind(self.direction)
        self.form.add("Direction", self.direction)
        self.radius = self.expression(self.feature.bend_radius)
        self.form.add("Bend Radius", self.radius)
        self.flip = QtWidgets.QCheckBox("Flip side")
        self.flip.setToolTip("The thickness on the path's other side")
        self.bind(self.flip)
        self.form.add("", self.flip)

    def load(self):
        newest_sketch(self.sketch, self.feature.sketch_id)
        self.width.set_text(self.feature.width)
        self.direction.set_value(self.feature.direction)
        self.radius.set_text(self.feature.bend_radius)
        self.flip.setChecked(self.feature.flipped)

    def store(self):
        self.feature.sketch_id = int(self.sketch.currentData() or 0)
        self.feature.width = self.width.text()
        self.feature.direction = self.direction.value()
        self.feature.bend_radius = self.radius.text()
        self.feature.flipped = self.flip.isChecked()


def _bend_dialogs():
    from ..core.bendpart import BendPartFeature, TwistFeature
    return {BendPartFeature: BendPartDialog, TwistFeature: TwistDialog}


def _surface_dialogs():
    from ..core.surfacefeatures import SURFACE_FEATURES

    def made(*args):
        from .surface_ui import SurfaceDialog
        return SurfaceDialog(*args)
    return {cls: made for cls in SURFACE_FEATURES}


def _space_dialogs():
    from ..core.sketch3d import Sketch3DFeature

    def made(*args):
        from .sketch3d_ui import Sketch3DDialog
        return Sketch3DDialog(*args)
    return {Sketch3DFeature: made}


def _mold_dialogs():
    from ..core.mold import CoreCavityFeature

    def made(*args):
        from .mold_ui import CoreCavityDialog
        return CoreCavityDialog(*args)
    return {CoreCavityFeature: made}


def _draft_dialogs():
    from ..core.facedraft import FaceDraftFeature

    def made(*args):
        from .facedraft_ui import FaceDraftDialog
        return FaceDraftDialog(*args)
    return {FaceDraftFeature: made}


def _convert_dialogs():
    from ..core.meshconvert import ConvertMeshFeature

    def made(*args):
        from .meshconvert_ui import ConvertMeshDialog
        return ConvertMeshDialog(*args)
    return {ConvertMeshFeature: made}


DIALOGS = {
    ExtrudeFeature: ExtrudeDialog,
    RevolveFeature: RevolveDialog,
    CoilFeature: CoilDialog,
    SweepFeature: SweepDialog,
    LoftFeature: LoftDialog,
    HoleFeature: HoleDialog,
    FilletFeature: FilletDialog,
    ChamferFeature: ChamferDialog,
    ShellFeature: ShellDialog,
    ThreadFeature: ThreadDialog,
    PatternFeature: PatternDialog,
    MirrorFeature: MirrorDialog,
    PrimitiveFeature: PrimitiveDialog,
    ShaftFeature: ShaftDialog,
    TeardropFeature: TeardropDialog,
    BedSplitFeature: BedSplitDialog,
    LighteningFeature: LighteningDialog,
    _face_pattern_feature(): FacePatternDialog,
    BossFeature: BossDialog,
    SnapFitFeature: SnapFitDialog,
    GrillFeature: GrillDialog,
    LipFeature: LipDialog,
    pj.TabSlotFeature: TabSlotDialog,
    pj.KnurlFeature: KnurlDialog,
    pj.BodyJointFeature: BodyJointDialog,
    pj.DecalFeature: DecalDialog,
    _punch_feature(): PunchDialog,
    pj.TBoltPocketFeature: TBoltPocketDialog,
    pj.DovetailFeature: DovetailDialog,
    pj.FingerJointFeature: FingerJointDialog,
    pj.RibFeature: RibDialog,
    pj.RestFeature: RestDialog,
    pj.TwistLockFeature: TwistLockDialog,
    HingeFeature: HingeDialog,
    CouponFeature: CouponDialog,
    WorkPlaneFeature: WorkPlaneDialog,
    WorkAxisFeature: WorkAxisDialog,
    UCSFeature: UCSDialog,
    MoveFeature: MoveDialog,
    DirectEditFeature: DirectEditDialog,
    DeleteBodyFeature: DeleteBodyDialog,
    SplitFeature: SplitDialog,
    CombineFeature: CombineDialog,
    DeriveFeature: DeriveDialog,
    EmbossFeature: EmbossDialog,
    SheetFaceFeature: SheetFaceDialog,
    FlangeFeature: FlangeDialog,
    HemFeature: HemDialog,
    FoldFeature: FoldDialog,
    ContourFlangeFeature: ContourFlangeDialog,
    CornerSeamFeature: CornerSeamDialog,
    **_bend_dialogs(),
    **_surface_dialogs(),
    **_draft_dialogs(),
    **_convert_dialogs(),
    **_mold_dialogs(),
    **_space_dialogs(),
}


def dialog_for(host, feature: Feature, is_new: bool,
               snapshot: Optional[str] = None) -> Optional[FeatureDialog]:
    cls = DIALOGS.get(type(feature))
    if cls is DeriveDialog:
        # with the constraints in it, which need the assembly's window
        from .derive_ui import DerivePartDialog as cls
    return cls(host, feature, is_new, snapshot) if cls else None



class NewDocumentDialog(QtWidgets.QDialog):
    """Inventor's Create New File: the Templates folder, by kind.  Or,
    with Basic, a card each for a part, an assembly and a drawing, as
    SolidWorks asks.  That and the units stay as they were left.

    The template picked is what the new document starts as, its units, its
    look and, for a drawing, its sheet and title block."""

    KINDS = (
        (fileformat.PART, "doc_part", "Part",
         "Create 2D and 3D objects"),
        (fileformat.ASSEMBLY, "doc_assembly", "Assembly",
         "Assemble 2D and 3D components"),
        (fileformat.DRAWING, "doc_drawing", "Drawing",
         "Create an annotated document"),
        (fileformat.CAM, "doc_cam", "CAM Sheet",
         "Nest flat parts and cut them"),
    )

    def __init__(self, parent=None, project_dir: str = "") -> None:
        super().__init__(parent)
        from ..core import prefs, templates
        from .newfile_ui import Cards, Either
        self.setWindowTitle("Create New File")
        self.setWindowIcon(icons.icon("new", 24))
        self.prefs = prefs.prefs()
        units = parent._project_units() if hasattr(
            parent, "_project_units") else self.prefs.units
        self.chosen: Optional[Tuple[str, Any]] = None
        self.project_dir = project_dir

        whole = QtWidgets.QVBoxLayout(self)
        whole.setContentsMargins(12, 10, 12, 10)
        whole.setSpacing(10)
        self.pages = QtWidgets.QStackedWidget()
        whole.addWidget(self.pages, 1)
        self.basic = Cards()
        self.basic.opened.connect(self.accept)
        self.basic.choosing.connect(self._choose_template)
        self.pages.addWidget(self.basic)
        listed = QtWidgets.QWidget()
        self.pages.addWidget(listed)
        layout = QtWidgets.QVBoxLayout(listed)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)

        where = QtWidgets.QHBoxLayout()
        self.folder = QtWidgets.QLabel(templates.shared_folder())
        self.folder.setProperty("hint", True)
        self.folder.setTextInteractionFlags(QtCore.Qt.TextSelectableByMouse)
        where.addWidget(QtWidgets.QLabel("Templates:"))
        where.addWidget(self.folder, 1)
        opener = QtWidgets.QPushButton("Open Folder")
        opener.setToolTip("Show the Templates folder, to add your own: any "
                          "part, assembly or drawing saved there is offered "
                          "here")
        opener.clicked.connect(self._open_folder)
        where.addWidget(opener)
        layout.addLayout(where)

        scroll = QtWidgets.QScrollArea()
        scroll.setWidgetResizable(True)
        inner = QtWidgets.QWidget()
        sections = QtWidgets.QVBoxLayout(inner)
        sections.setSpacing(6)
        self.lists: List[QtWidgets.QListWidget] = []
        for kind, icon_name, title, hint in self.KINDS:
            heading = QtWidgets.QLabel("<b>%s</b> \u2013 %s" % (
                i18n.tr(title), i18n.tr(hint)))
            sections.addWidget(heading)
            grid = QtWidgets.QListWidget()
            grid.setViewMode(QtWidgets.QListView.IconMode)
            grid.setIconSize(QtCore.QSize(40, 40))
            grid.setGridSize(QtCore.QSize(110, 84))
            grid.setResizeMode(QtWidgets.QListView.Adjust)
            grid.setMovement(QtWidgets.QListView.Static)
            grid.setWordWrap(True)
            grid.setFixedHeight(100)
            grid.itemClicked.connect(
                lambda _i, g=grid: self._only(g))
            grid.itemActivated.connect(lambda _i: self.accept())
            sections.addWidget(grid)
            self.lists.append(grid)
        self._fill_lists()
        sections.addStretch(1)
        scroll.setWidget(inner)
        layout.addWidget(scroll, 1)

        buttons = QtWidgets.QDialogButtonBox(
            QtWidgets.QDialogButtonBox.Ok | QtWidgets.QDialogButtonBox.Cancel)
        buttons.button(QtWidgets.QDialogButtonBox.Ok).setText("Create")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        bottom = QtWidgets.QHBoxLayout()
        bottom.setSpacing(10)
        self.units = Either((("mm", "MM", "Millimetres"),
                             ("in", "IN", "Inches")),
                            "in" if units in ("in", "ft") else "mm")
        self.units.chosen.connect(self._units_chosen)
        self.side = Either((
            ("basic", "Basic", "A part, an assembly or a drawing"),
            ("advanced", "Advanced", "Every template in the Templates "
             "folder, your own among them")),
            "basic" if self.prefs.new_basic else "advanced")
        self.side.chosen.connect(self._side_chosen)
        bottom.addWidget(self.units)
        bottom.addWidget(self.side)
        bottom.addWidget(buttons, 1)
        whole.addLayout(bottom)
        self._show_defaults()
        self._show_side()

    def _fill_lists(self) -> None:
        from ..core import templates
        self.found = templates.by_kind(self.project_dir)
        for (kind, icon_name, _t, _h), grid in zip(self.KINDS, self.lists):
            grid.clear()
            items = self.found.get(kind) or []
            if not items:
                blank = QtWidgets.QListWidgetItem(
                    icons.icon(icon_name, 40), "Standard")
                blank.setData(QtCore.Qt.UserRole, (kind, None))
                grid.addItem(blank)
            for template in items:
                item = QtWidgets.QListWidgetItem(
                    icons.icon(icon_name, 40), template.name)
                item.setToolTip(template.path)
                item.setData(QtCore.Qt.UserRole, (kind, template))
                grid.addItem(item)

    def _default(self, kind: str):
        from ..core import templates
        return templates.default_for(kind, self.units.value(),
                                     self.project_dir)

    def _show_defaults(self) -> None:
        """What each card starts from, and the part ready in the lists."""
        for card in self.basic.cards:
            held = self._default(card.kind)
            card.show_template(held.name if held else "Standard")
        self._pick_first(self._default(fileformat.PART))

    def template_menu(self, card) -> QtWidgets.QMenu:
        """The templates a card can start from, the one it does ticked, and
        another from anywhere."""
        menu = QtWidgets.QMenu(self)
        now = self._default(card.kind)
        for template in self.found.get(card.kind) or []:
            # a name with an & in it keeps it
            act = menu.addAction(template.name.replace("&", "&&"))
            act.setCheckable(True)
            act.setChecked(now is not None and template.path == now.path)
            act.triggered.connect(
                lambda _=False, n=template.name: self._use(card.kind, n))
        menu.addSeparator()
        menu.addAction(icons.icon("open", 16), "Load Template...",
                       lambda: self._load_template(card.kind))
        return menu

    def _choose_template(self, card) -> None:
        menu = self.template_menu(card)
        menu.setMinimumWidth(card.width())
        menu.exec(card.foot.mapToGlobal(QtCore.QPoint(0, card.foot.height())))
        menu.deleteLater()

    def _use(self, kind: str, name: str) -> None:
        from ..core import templates
        templates.choose_default(kind, self.units.value(), name)
        self._keep()
        self._show_defaults()

    def _load_template(self, kind: str) -> None:
        from ..core import templates
        path, _ = QtWidgets.QFileDialog.getOpenFileName(
            self, "Load Template", self.project_dir,
            "%s (*%s%s)" % (i18n.tr(fileformat.TYPE_LABELS.get(kind, kind)),
                            fileformat.EXTENSIONS[kind],
                            # an .idw so it can be said what to do with it
                            " *.dwg *.dxf *.idw"
                            if kind == fileformat.DRAWING else ""))
        if not path:
            return
        QtWidgets.QApplication.setOverrideCursor(QtCore.Qt.WaitCursor)
        try:
            made = templates.bring_in(path, kind)
        except Exception as exc:                        # noqa: BLE001
            QtWidgets.QApplication.restoreOverrideCursor()
            QtWidgets.QMessageBox.warning(
                self, "Load Template", "Could not open the template %s: %s"
                % (os.path.basename(path), exc))
            return
        QtWidgets.QApplication.restoreOverrideCursor()
        self._fill_lists()
        self._use(kind, made.name)
        if made.said:
            QtWidgets.QMessageBox.information(
                self, "Load Template", made.name + "\n\n"
                + i18n.lines(made.said.split("\n")))

    def _pick_first(self, template) -> None:
        """The standard part, in the units wanted."""
        grid = self.lists[0]
        for i in range(grid.count()):
            held = grid.item(i).data(QtCore.Qt.UserRole)[1]
            if held is not None and template is not None \
                    and held.path == template.path:
                grid.setCurrentRow(i)
                self._only(grid)
                return
        grid.setCurrentRow(0)

    def _show_side(self) -> None:
        basic = self.side.value() == "basic"
        self.pages.setCurrentIndex(0 if basic else 1)
        self.resize(760, 400 if basic else 620)

    def _side_chosen(self, side: str) -> None:
        self.prefs.new_basic = side == "basic"
        self._keep()
        self._show_side()

    # millimetres or inches, once one was pressed here
    units_picked = ""

    def _units_chosen(self, units: str) -> None:
        self.units_picked = units
        self._show_defaults()

    def _keep(self) -> None:
        try:
            self.prefs.save()
        except OSError:
            pass                        # it holds until the program closes

    def _only(self, keep) -> None:
        """One template picked across every kind."""
        for grid in self.lists:
            if grid is not keep:
                grid.clearSelection()
                grid.setCurrentRow(-1)

    def _open_folder(self) -> None:
        from .desktop import open_path
        open_path(self.folder.text())

    def accept(self) -> None:
        # Cancel leaves the program's units alone, and so does Create for
        # who works in feet or centimetres and did not touch them
        if self.units_picked:
            self.prefs.units = self.units_picked
            self._keep()
        if self.side.value() == "basic":
            kind = self.basic.kind()
            self.chosen = (kind, self._default(kind))
            super().accept()
            return
        for grid in self.lists:
            item = grid.currentItem()
            if item is not None and item.isSelected():
                self.chosen = item.data(QtCore.Qt.UserRole)
                break
        if self.chosen is None:
            return
        super().accept()

    @classmethod
    def ask(cls, parent=None, project_dir: str = ""):
        """(kind, template or None for blank), or None when cancelled."""
        dialog = cls(parent, project_dir)
        if dialog.exec() != QtWidgets.QDialog.Accepted:
            return None
        return dialog.chosen


class SketchTextDialog(QtWidgets.QDialog):
    """The text of a sketch Text, and how it looks."""

    changed = QtCore.Signal(dict)

    def __init__(self, current: Optional[Dict[str, Any]] = None,
                 units: str = "mm", parent=None,
                 properties: bool = False) -> None:
        super().__init__(parent)
        from .font_picker import FontPicker
        current = dict(current or {})
        self.setWindowTitle("Edit Text" if current else "Text")
        layout = QtWidgets.QVBoxLayout(self)

        row = QtWidgets.QHBoxLayout()
        self.size = QtWidgets.QDoubleSpinBox(self)
        self.size.setRange(0.01, 100000.0)
        self.size.setDecimals(3)
        self.size.setSuffix(" " + units)
        self.size.setValue(float(current.get("size", 5.0)))
        row.addWidget(self.size)
        self.caps = QtWidgets.QComboBox(self)
        self.caps.addItem("Font size", False)
        self.caps.addItem("Capital letter height", True)
        self.caps.setCurrentIndex(1 if current.get("caps") else 0)
        self.caps.setToolTip("What the number is: the size of the font, or "
                             "how tall an H comes out")
        self.caps.activated.connect(self._caps_changed)
        row.addWidget(self.caps)
        self.bold = QtWidgets.QToolButton(self)
        self.bold.setText("B")
        self.bold.setCheckable(True)
        self.bold.setChecked(bool(current.get("bold", False)))
        self.bold.setStyleSheet("font-weight: bold;")
        row.addWidget(self.bold)
        self.italic = QtWidgets.QToolButton(self)
        self.italic.setText("I")
        self.italic.setCheckable(True)
        self.italic.setChecked(bool(current.get("italic", False)))
        self.italic.setStyleSheet("font-style: italic;")
        row.addWidget(self.italic)
        self.angle = QtWidgets.QDoubleSpinBox(self)
        self.angle.setRange(-360.0, 360.0)
        self.angle.setDecimals(2)
        self.angle.setSuffix(" deg")
        self.angle.setValue(float(current.get("angle", 0.0)))
        self.angle.setToolTip("Turned anticlockwise from the sketch's X")
        row.addWidget(self.angle)
        row.addStretch(1)
        layout.addLayout(row)

        self.text = QtWidgets.QPlainTextEdit(self)
        self.text.setPlainText(current.get("text", ""))
        self.text.setMinimumSize(420, 90)
        self.text.setToolTip(
            "Parameters in braces are filled in and follow changes: "
            "\"W {width} mm\", \"{width*2}\". Write {{ for a brace.")
        if properties:
            # a title block's text, as Inventor's Format Text there: Type,
            # Property, and Add puts it where the cursor is
            from .titleblock_ui import PROPERTY_GROUPS
            groups = PROPERTY_GROUPS
            if properties == "model":
                # a part's own text: what the part knows about itself,
                # the mass of an engraved plate say, kept up to date
                groups = [g for g in PROPERTY_GROUPS if "Model" in g[0]]
            props = QtWidgets.QHBoxLayout()
            group = QtWidgets.QComboBox(self)
            prop = QtWidgets.QComboBox(self)
            places = QtWidgets.QComboBox(self)
            places.addItem("As it is", "")
            for n in range(0, 5):
                places.addItem("%d decimals" % n, str(n))
            places.setToolTip("How many decimals a number such as the mass "
                              "is written with")

            def fill(index):
                prop.clear()
                for label, key in groups[max(0, index)][1]:
                    prop.addItem(label, key)
            for title, _items in groups:
                group.addItem(title)
            group.currentIndexChanged.connect(fill)
            fill(0)
            add = QtWidgets.QPushButton("Add", self)

            def insert():
                digits = places.currentData() or ""
                self.text.insertPlainText("<%s%s>" % (
                    prop.currentData(), (":" + digits) if digits else ""))
                self.text.setFocus()
            add.clicked.connect(insert)
            props.addWidget(QtWidgets.QLabel("Type"))
            props.addWidget(group)
            props.addWidget(QtWidgets.QLabel("Property"))
            props.addWidget(prop, 1)
            props.addWidget(QtWidgets.QLabel("Precision"))
            props.addWidget(places)
            props.addWidget(add)
            layout.addLayout(props)
        layout.addWidget(self.text)

        self.font = FontPicker(
            initial_font=current.get("font", "Arial"),
            preview_text=current.get("text", ""),
            bold=self.bold.isChecked(),
            italic=self.italic.isChecked(),
            parent=self,
        )
        layout.addWidget(self.font, 1)

        self.text.textChanged.connect(self._text_changed)
        self.font.currentFontChanged.connect(self._font_changed)
        self.size.valueChanged.connect(lambda _v: self._emit_changed())
        self.angle.valueChanged.connect(lambda _v: self._emit_changed())
        self.bold.toggled.connect(lambda _b: self._style_changed())
        self.italic.toggled.connect(lambda _i: self._style_changed())
        self._was_caps = bool(self.caps.currentData())
        self._look()

        buttons = QtWidgets.QDialogButtonBox(
            QtWidgets.QDialogButtonBox.Ok | QtWidgets.QDialogButtonBox.Cancel,
            self)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.resize(520, 480)
        self.text.setFocus()

    def _emit_changed(self) -> None:
        self.changed.emit(self.values())

    def _caps_changed(self, _index: int = 0) -> None:
        """The other way of saying it, for letters of the same size."""
        caps = bool(self.caps.currentData())
        if caps != self._was_caps:
            from ..core import kernel
            ratio = kernel.capital_ratio(self.font.current_family(),
                                         self.bold.isChecked(),
                                         self.italic.isChecked())
            self._was_caps = caps
            self.size.setValue(self.size.value() * ratio if caps
                               else self.size.value() / ratio)
        self._emit_changed()

    def _text_changed(self) -> None:
        self.font.set_preview_text(self.text.toPlainText())
        self._emit_changed()

    def _font_changed(self, _font: QtGui.QFont) -> None:
        self._look()
        self._emit_changed()

    def _style_changed(self) -> None:
        self.font.set_preview_style(self.bold.isChecked(),
                                    self.italic.isChecked())
        self._look()
        self._emit_changed()

    def _look(self) -> None:
        font = QtGui.QFont(self.font.currentFont())
        font.setPointSize(11)
        font.setBold(self.bold.isChecked())
        font.setItalic(self.italic.isChecked())
        self.text.setFont(font)

    def values(self) -> Dict[str, Any]:
        return {"text": self.text.toPlainText(),
                "font": self.font.current_family(),
                "size": float(self.size.value()),
                "caps": bool(self.caps.currentData()),
                "angle": float(self.angle.value()),
                "bold": self.bold.isChecked(),
                "italic": self.italic.isChecked()}


def _in_hole_of(region, plate) -> bool:
    """Whether a sketch region sits in a hole of another: inside its
    outline but not part of it, as a circle drawn in a rectangle is."""
    try:
        from ..core import kernel
        sketch = plate["sketch"]
        box = kernel.bounding_box(plate["face"])
        corners = [sketch.plane.to_2d((x, y, z))
                   for x in (box[0], box[3]) for y in (box[1], box[4])
                   for z in (box[2], box[5])]
        us = [c[0] for c in corners]
        vs = [c[1] for c in corners]
        u, v = region["centre"]
        return min(us) < u < max(us) and min(vs) < v < max(vs) \
            and region.get("area", 0.0) < plate.get("area", 0.0)
    except Exception:                                    # noqa: BLE001
        return False
