"""The Derive window: the part, what holds it to this one, how big it comes
in and what it does to the solid already here.

A part from a file is held by the assembly's constraints; one picked beside
this one in an assembly stands where it stands there, and has none.  A
constraint is two picks.  Both parts are in view for each: the one to be
clicked solid, the other see-through, since the inserted part most often
comes in inside the block and could not be clicked there.
"""
from __future__ import annotations

from typing import List

from PySide6 import QtCore, QtGui, QtWidgets

from ..core import constraints3d as c3
from ..core import kernel, placing
from ..core.derive import ABOUT
from ..core.features import (
    WorkAxisFeature, WorkPlaneFeature, WorkPointFeature,
)
from . import i18n, icons
from .assembly_ui import KIND_ICONS, PICK_COLOURS
from .browser import ORIGIN_AXES, ORIGIN_PLANES
from .cadform import option_button
from .dialogs import DeriveDialog
from .theme import C
from .widgets import SegmentedControl

FIELDS = placing.MOVES + placing.TURNS
SQUARE = 2.5        # degrees either side of a square turn that make it one


class DerivePartDialog(DeriveDialog):
    LAYOUT = (
        ("Input Geometry", (("Part", "part"), (None, "pick"),
                            ("Solid Bodies", "chosen"))),
        ("Constraints", (
            (None, "held"), ("Type", "kind"), ("Inserted part", "first"),
            ("This part", "second"), ("Solution", "solution"),
            (None, "flip"), ("Offset", "offset"))),
        ("Position", (("Move X", "dx"), ("Move Y", "dy"), ("Move Z", "dz"),
                      ("Rotate X", "rx"), ("Rotate Y", "ry"),
                      ("Rotate Z", "rz"))),
        ("Behavior", (("Scale factor", "scale"), ("Scale about", "about"))),
        ("Output", ((None, "body_name"), ("Boolean", "operation"),
                    ("Solids", "solids"))),
    )

    # the handles in the view say it all; the numbers are there to be typed
    FOLDED = ("Position",)

    def __init__(self, host, feature, is_new, snapshot=None):
        self.now = None                 # the constraint being shown
        self._tints: List[object] = []
        self._triad = None
        self._drag_from = None
        self._pending = False
        super().__init__(host, feature, is_new, snapshot)
        viewport = getattr(host, "viewport", None)
        if viewport is not None:
            from .triad import ALL, Triad
            self._triad = Triad(viewport, self._triad_moved,
                                self._triad_done, turn=ALL, clicks=True)
        if feature.mates:
            self.held_list.setCurrentRow(0)

    # ------------------------------------------------------------- building

    def build(self):
        self.part = QtWidgets.QComboBox()
        self.part.setToolTip("The part whose body is brought in")
        self._fill()
        self.part.activated.connect(self._chosen)
        self.form.add("Part", self.part)
        self.pick = self.neighbour_field()
        self.chosen_row()

        self.held = QtWidgets.QWidget()
        line = QtWidgets.QHBoxLayout(self.held)
        line.setContentsMargins(6, 0, 0, 0)
        line.setSpacing(4)
        self.held_list = QtWidgets.QListWidget()
        self.held_list.setFixedHeight(78)
        self.held_list.setIconSize(QtCore.QSize(16, 16))
        self.held_list.setToolTip("What holds the inserted part in place")
        self.held_list.currentRowChanged.connect(self._row_chosen)
        line.addWidget(self.held_list, 1)
        side = QtWidgets.QVBoxLayout()
        side.setSpacing(4)
        self.add_button = option_button("pp_plus", "Add constraint", False)
        self.add_button.clicked.connect(self.add_constraint)
        self.drop_button = QtWidgets.QToolButton()
        self.drop_button.setObjectName("FormButton")
        self.drop_button.setIcon(icons.icon("cancel", 15))
        self.drop_button.setFixedSize(self.add_button.size())
        self.drop_button.setToolTip("Delete constraint")
        self.drop_button.clicked.connect(self.drop_constraint)
        side.addWidget(self.add_button)
        side.addWidget(self.drop_button)
        side.addStretch(1)
        line.addLayout(side)
        self.form.add("", self.held)

        self.kind = SegmentedControl(
            [(k, KIND_ICONS[k], "%s - %s" % (
                i18n.tr(c3.KIND_LABELS[k]), i18n.tr(c3.KIND_HINTS[k])))
             for k in c3.TYPES])
        self.kind.changed.connect(self._kind_changed)
        self.form.add("Type", self.kind)
        self.first = self._pick_row(
            0, placing.INSERTED, "Pick a face, an edge or a corner of the "
            "inserted part, the solid one in the view")
        self.form.add("Inserted part", self.first)
        self.second = self._pick_row(
            1, placing.HERE, "Pick a face, an edge or a corner of this part, "
            "or a plane or axis in the tree")
        self.form.add("This part", self.second)
        self.solution = SegmentedControl(
            [(s, "c3d_" + s, "%s - %s" % (
                i18n.tr(c3.KIND_LABELS[s]), i18n.tr(c3.SOLUTION_HINTS[s])))
             for s in c3.SOLUTIONS], big=True)
        self.solution.changed.connect(self._edited)
        self.form.add("Solution", self.solution)
        self.flip = QtWidgets.QCheckBox("Flip")
        self.flip.setToolTip("Flip: the other way")
        self.flip.toggled.connect(self._edited)
        self.form.add("", self.flip)
        self.offset = self.expression("0")
        self.form.add("Offset", self.offset)

        for key, label in zip(FIELDS, ("Move X", "Move Y", "Move Z",
                                       "Rotate X", "Rotate Y", "Rotate Z")):
            edit = self.expression(getattr(self.feature, key),
                                   "deg" if key in placing.TURNS else "mm")
            setattr(self, key, edit)
            self.form.add(label, edit)
        self.hint = QtWidgets.QLabel(
            "Drag the arrows in the view to move it, the arcs to turn it. "
            "What the constraints hold stays held.")
        self.hint.setProperty("hint", True)
        self.form.add("", self.hint)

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

    def _pick_row(self, index: int, occurrence: int, tip: str
                  ) -> QtWidgets.QWidget:
        """A pick field with, beside it, the planes and axes by name."""
        field = self.pick_field(
            "Select", "pick", "project",
            lambda shapes: self._end_from_view(occurrence, shapes),
            self._from_tree)
        field.set_mark(PICK_COLOURS[index])
        field.setToolTip(tip)
        # an insert that is being placed is not unfinished for want of one
        field.needed = False
        field.words_changed()
        field.cleared.connect(lambda: self._let_go(occurrence))
        field.pick_toggled.connect(self._picking_changed)
        by_name = QtWidgets.QToolButton()
        by_name.setObjectName("FormButton")
        by_name.setIcon(icons.icon("plane", 16))
        by_name.setFixedHeight(26)
        by_name.setToolTip("Origin and work planes, axes and points")
        by_name.setPopupMode(QtWidgets.QToolButton.InstantPopup)
        menu = QtWidgets.QMenu(by_name)
        menu.aboutToShow.connect(lambda: self._fill_names(menu, occurrence))
        by_name.setMenu(menu)
        out = QtWidgets.QWidget()
        line = QtWidgets.QHBoxLayout(out)
        line.setContentsMargins(0, 0, 0, 0)
        line.setSpacing(3)
        line.addWidget(field, 1)
        line.addWidget(by_name)
        out.pick, out.menu = field, menu
        return out

    def names_of(self, occurrence: int):
        """(words, icon, what an end on it says) for every plane, axis and
        point there is to choose by name."""
        inserted = occurrence == placing.INSERTED
        out = []
        for rows, icon, kind in ((ORIGIN_PLANES, "plane", placing.PLANE),
                                 (ORIGIN_AXES, "axis", placing.AXIS),
                                 ((("Center Point", "O"),), "point",
                                  placing.POINT)):
            out += [(i18n.tr(words), icon,
                     (placing.OWN if inserted else kind) + key)
                    for words, key in rows]
        if not inserted:
            for cls, icon, kind in (
                    (WorkPlaneFeature, "plane", placing.PLANE),
                    (WorkAxisFeature, "axis", placing.AXIS),
                    (WorkPointFeature, "point", placing.POINT)):
                out += [(f.name, icon, kind + f.name)
                        for f in self.earlier(cls)]
        return out

    def _fill_names(self, menu, occurrence: int) -> None:
        menu.clear()
        for words, icon, text in self.names_of(occurrence):
            menu.addAction(icons.icon(icon, 16), words,
                           lambda t=text: self.take_name(occurrence, t))

    # ------------------------------------------------------------- the part

    def _show_part(self) -> None:
        super()._show_part()
        # one that follows the assembly is moved there, not here
        for w in (self.held, self.hint) + tuple(
                getattr(self, key) for key in FIELDS):
            self.form.set_visible(w, self.feature.placed)

    def _take_file(self, path: str) -> bool:
        was, self.feature.placed = self.feature.placed, True
        if super()._take_file(path):
            return True
        self.feature.placed = was
        return False

    def _take_occurrence(self, occurrence: int) -> bool:
        f = self.feature
        was = f.placed, f.mates
        f.placed, f.mates = False, []
        if super()._take_occurrence(occurrence):
            self._fill_list(-1)
            return True
        f.placed, f.mates = was
        return False

    def _taken(self) -> None:
        super()._taken()
        if self.feature.placed and not self.feature.mates \
                and not self.feature.error:
            self.add_constraint()

    # ------------------------------------------------------ the constraints

    def add_constraint(self) -> None:
        """Another one, ready for its first pick."""
        if self.feature.key and (self.now is None
                                 or placing.complete(self.now)):
            self.store()
            made = placing.new_constraint(self.feature)
            self._fill_list(self.feature.mates.index(made))
        if self.now is not None:
            self.arm(self.first.pick if not placing.held(self.now.a)
                     else self.second.pick)

    def drop_constraint(self) -> None:
        if self.now is None:
            return
        self.arm(None)
        where = self.feature.mates.index(self.now)
        self.feature.mates.remove(self.now)
        self.now = None
        self._fill_list(min(where, len(self.feature.mates) - 1))
        self.preview()

    def _fill_list(self, row: int) -> None:
        self.held_list.blockSignals(True)
        self.held_list.clear()
        for c in self.feature.mates:
            self.held_list.addItem(QtWidgets.QListWidgetItem())
        self.held_list.setCurrentRow(row)
        self.held_list.blockSignals(False)
        self.now = self.feature.mates[row] if row >= 0 else None
        self._write_list()
        self._show_now()

    def _write_list(self) -> None:
        """The rows as the constraints are now, one that fails in red."""
        for row, c in enumerate(self.feature.mates):
            item = self.held_list.item(row)
            if item is None:
                continue
            label = c3.KIND_LABELS[c.kind]
            words = "%d  %s" % (row + 1, i18n.tr(label))
            if c.kind != c3.PARALLEL and c.offset.strip() not in ("", "0"):
                words += "  %s %s" % (c.offset, c3.unit_of(c.kind))
            item.setText(words)
            item.setIcon(icons.icon(KIND_ICONS[c.kind], 16))
            # the list's own colour for one that is well, in any theme
            item.setData(QtCore.Qt.ForegroundRole, QtGui.QBrush(QtGui.QColor(
                C.error)) if c.error else None)
            item.setToolTip(i18n.tr(c.error) if c.error else "")

    def _row_chosen(self, row: int) -> None:
        if not 0 <= row < len(self.feature.mates):
            return
        self.store()
        self.arm(None)
        self.now = self.feature.mates[row]
        self._show_now()
        self._draw_ends()

    def _show_now(self) -> None:
        """The constraint chosen, in the rows under the list."""
        c = self.now
        was, self._updating = self._updating, True
        try:
            for w in (self.kind, self.first, self.second):
                self.form.set_visible(w, c is not None)
            self.drop_button.setEnabled(c is not None)
            mated = c is not None and c.kind in c3.SOLUTIONS
            self.form.set_visible(self.solution, mated)
            self.form.set_visible(self.flip, c is not None and not mated)
            self.form.set_visible(self.offset, c is not None
                                  and c.kind != c3.PARALLEL)
            if c is None:
                return
            self.kind.set_value(c3.type_of(c.kind))
            if mated:
                self.solution.set_value(c.kind)
            self.flip.setChecked(c.flip)
            self.offset.set_unit(c3.unit_of(c.kind))
            self.offset.set_text(c.offset or "0")
            self.form.set_label(self.offset, c3.OFFSET_LABELS.get(
                c.kind, "Offset"))
            for row, end in ((self.first, c.a), (self.second, c.b)):
                row.pick.count.setText(self._said(end))
        finally:
            self._updating = was

    def _said(self, end) -> str:
        """What an end is on, in a few words."""
        if not placing.held(end):
            return ""
        if end.text:
            name = end.text.split(":", 1)[1]
            return dict((key, words) for words, key in ORIGIN_PLANES
                        + ORIGIN_AXES + (("Center Point", "O"),)
                        ).get(name, name)
        return end.frame.label

    def _kind_changed(self, chosen: str) -> None:
        if self.now is None:
            return
        self.now.kind = self.solution.value() if chosen == c3.MATE \
            else chosen
        self.now.about, self.now.flip = None, False
        self._seat()
        self._show_now()
        self.preview()

    def _edited(self, *_args) -> None:
        if self.now is not None and not self._updating:
            self.preview()

    def _seat(self) -> None:
        body, base = self._kept(), self.host.pick_shape()
        if placing.complete(self.now) and body is not None \
                and base is not None:
            placing.seat(self.now, body, base)

    # ---------------------------------------------------------- the picks

    def _kept(self):
        """The inserted body as its own file has it."""
        held = self.feature._body
        return held[1] if held else None

    def _body_now(self):
        """And as it stands here."""
        made = self.feature._made
        return made[1] if made else None

    def _end_from_view(self, occurrence: int, shapes) -> None:
        if self.now is None or not shapes:
            return
        sub = shapes[0]
        if occurrence == placing.INSERTED:
            kept, shown = self._kept(), self._body_now()
            sub = _same_place(sub, shown, kept)
            body = kept
        else:
            body = self.host.pick_shape()
        end = placing.picked_end(occurrence, body, sub) \
            if sub is not None and body is not None else None
        if end is None:
            self._say("Nothing can be held to that. Pick a flat or a round "
                      "face, a straight or a round edge, or a corner.",
                      C.warn)
            return
        self._take(occurrence, end)

    def on_selection(self) -> None:
        # a plane or an axis of this part, clicked where it is drawn
        if self.second.pick.picking and not self._in_selection \
                and not self.host.viewport.selected_shapes():
            key = self.host.viewport.picked_plane()
            if key:
                planes = getattr(self.doc, "planes", {})
                self.take_name(placing.HERE, (
                    placing.PLANE if key in planes else placing.AXIS) + key)
                return
        super().on_selection()

    def _from_tree(self, kind: str, key: str) -> bool:
        """The tree is this part's: a plane, an axis or a point of it."""
        if self.now is None:
            return False
        what = {"plane": placing.PLANE, "axis": placing.AXIS,
                "origin_point": placing.POINT}.get(kind)
        if kind == "feature":
            made = self.doc.feature(int(key))
            what = next((w for cls, w in (
                (WorkPlaneFeature, placing.PLANE),
                (WorkAxisFeature, placing.AXIS),
                (WorkPointFeature, placing.POINT))
                if isinstance(made, cls)), None)
            key = getattr(made, "name", "")
        if what is None:
            return False
        self.take_name(placing.HERE, what + str(key))
        return True

    def take_name(self, occurrence: int, text: str) -> None:
        if self.now is None:
            return
        self._take(occurrence, placing.named_end(occurrence, text))
        self.preview()

    def _take(self, occurrence: int, end) -> None:
        c = self.now
        if occurrence == placing.INSERTED:
            c.a = end
        else:
            c.b = end
        c.about = None
        self._seat()
        self._show_now()
        left = next((row.pick for row, e in ((self.first, c.a),
                                             (self.second, c.b))
                     if not placing.held(e)), None)
        self.arm(left)

    def _let_go(self, occurrence: int) -> None:
        from ..core.assembly import Attachment
        if self.now is None:
            return
        if occurrence == placing.INSERTED:
            self.now.a = Attachment(occurrence=occurrence)
        else:
            self.now.b = Attachment(occurrence=occurrence)
        self._show_now()
        self.preview()

    def _picking_changed(self, _on: bool) -> None:
        # one field off and the other on is one change, drawn once
        QtCore.QTimer.singleShot(0, self._picking_drawn)

    def _picking_drawn(self) -> None:
        if not self._closed:
            self.preview()

    # ---------------------------------------------------------- the view

    def own_preview(self):
        """For the first pick, the inserted part solid, to be clicked, and
        this one see-through round it."""
        body = self._body_now()
        if not self.first.pick.picking or body is None:
            return None
        return body, [(s, C.text_dim, 0.8) for s in self._here()]

    def _here(self):
        """The solids this part has without the inserted one."""
        try:
            parts = self.doc.preview_parts(self.feature.id) or {}
        except Exception:                               # noqa: BLE001
            parts = {}
        hidden = getattr(self.doc, "hidden_bodies", set())
        return [s for n, s in parts.get("before", ()) if n not in hidden]

    def preview(self) -> None:
        super().preview()
        if self._closed or self._updating:
            return
        self._write_list()
        self._draw_ends()
        self._place_triad()
        if self.feature.error:
            return              # why it fails, not what to click next
        if self.first.pick.picking:
            self._say("Click a face, an edge or a corner of the inserted "
                      "part.")
        elif self.second.pick.picking:
            self._say("Now what it goes against: a face, an edge or a corner "
                      "of this part, or a plane or an axis.")

    def _say(self, words: str, colour: str = "") -> None:
        self.status.setText(words)
        self.status.setStyleSheet("color: %s;" % (colour or C.text_dim))

    def _draw_ends(self) -> None:
        """The two picks of the constraint chosen, in their own colours."""
        vp = self.host.viewport
        vp.remove_drawn(self._tints)
        self._tints = []
        c = self.now
        if c is not None and self.eye.isChecked() and not self._closed:
            with vp.collecting() as drawn:
                for end, body, colour in (
                        (c.a, self._body_now(), PICK_COLOURS[0]),
                        (c.b, self.host.pick_shape(), PICK_COLOURS[1])):
                    if end.ref is None or body is None or (
                            end is c.b and self.first.pick.picking):
                        continue
                    sub = self._there(end, body)
                    if sub is not None:
                        vp.draw_tint(sub, colour, False)
            self._tints = drawn
        vp.redraw()

    @staticmethod
    def _there(end, body):
        """The face or edge an end holds, on the body as it is shown."""
        pool = placing._pool(body, end.kind)
        if end.occurrence == placing.HERE:
            return end.ref.resolve(body)
        return pool[end.ref.index] if end.ref.index < len(pool) else None

    # ---------------------------------------------------------- the arrows

    def _place_triad(self) -> None:
        if self._triad is None:
            return
        body, stand = self._body_now(), self.feature._stand
        if self._closed or body is None or not self.feature.placed \
                or stand is None or not stand.free or stand.wrong:
            self._triad.place(None)
            return
        x0, y0, z0, x1, y1, z1 = kernel.bounding_box(body)
        self._triad.place(((x0 + x1) / 2, (y0 + y1) / 2, (z0 + z1) / 2))

    def _triad_moved(self, kind, index, amount) -> None:
        if self._closed or kind not in ("move", "turn"):
            return
        if self._drag_from is None:
            self._drag_from = ([_number(w) for w in (self.dx, self.dy,
                                                     self.dz)],
                               self.feature._stand.placement.copy(),
                               self._triad.origin)
        moves, place, middle = self._drag_from
        if kind == "move":
            self._write(FIELDS[index], round(moves[index] + amount, 2))
        else:
            # about its middle, where the arcs are; the numbers turn it
            # about its own origin, so it is moved as well
            square = round(amount / 45.0) * 45.0
            amount = square if abs(amount - square) <= SQUARE \
                else round(amount, 1)
            where, turns = placing.turned_about(place, index, amount, middle)
            for key, value in zip(FIELDS, where + turns):
                self._write(key, value)
        if not self._pending:
            self._pending = True
            QtCore.QTimer.singleShot(0, self._catch_up)

    def _write(self, key: str, value: float) -> None:
        """A number of the dragging's, in its box."""
        if key in placing.TURNS:
            text = "%g" % (round(value, 3) + 0.0)
        else:
            text = ("%.3f" % value).rstrip("0").rstrip(".")
            text = "0" if text == "-0" else text
        widget = getattr(self, key)
        widget.blockSignals(True)
        widget.set_text(text)
        widget.blockSignals(False)

    def _triad_done(self, kind, index, amount) -> None:
        self._triad_moved(kind, index, amount)
        self._drag_from = None

    def _catch_up(self) -> None:
        self._pending = False
        if not self._closed:
            self.preview()

    # ------------------------------------------------------ in and out

    def load(self):
        for key in FIELDS:
            getattr(self, key).set_text(getattr(self.feature, key))
        super().load()
        self._fill_list(-1 if not self.feature.mates else 0)

    def store(self):
        super().store()
        for key in FIELDS:
            setattr(self.feature, key, getattr(self, key).text())
        c = self.now
        if c is None or self._updating:
            return
        c.offset = self.offset.text() or "0"
        if c.kind in c3.SOLUTIONS:
            c.kind = self.solution.value()
        elif c.flip != self.flip.isChecked():
            c.flip = self.flip.isChecked()

    def commit(self) -> None:
        # one begun and left without its picks holds nothing: not kept
        self.arm(None)
        self.store()
        self.now = None
        self.feature.mates = [c for c in self.feature.mates
                              if placing.complete(c)]
        self._fill_list(len(self.feature.mates) - 1)
        super().commit()

    def closeEvent(self, event):
        if self._closed:
            self.host.viewport.remove_drawn(self._tints)
            self._tints = []
            if self._triad is not None:
                self._triad.close()
                self._triad = None
        super().closeEvent(event)


def _number(widget) -> float:
    try:
        return float(widget.value())
    except Exception:                                   # noqa: BLE001
        return 0.0


def _same_place(sub, shown, kept):
    """The face, edge or corner of ``kept`` that ``sub`` is on ``shown``,
    the same body moved and made bigger: they are in the same order."""
    from OCP.TopAbs import TopAbs_EDGE, TopAbs_FACE
    if shown is None or kept is None:
        return None
    kind = {TopAbs_FACE: "face", TopAbs_EDGE: "edge"}.get(
        sub.ShapeType(), "vertex")
    there, here = placing._pool(shown, kind), placing._pool(kept, kind)
    at = next((i for i, s in enumerate(there) if s.IsSame(sub)), None)
    return here[at] if at is not None and at < len(here) else None
