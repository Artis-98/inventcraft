"""Place Constraint, its types on three tabs: Inventor's own two, then the
few of SolidWorks' that are wanted most.

What is picked comes first and the type after: with two picks made the likely
type is chosen, and those that cannot be made of them are greyed.  What a type
is to the solver is core/positions.py's business.
"""

from __future__ import annotations

from collections import OrderedDict
from typing import Dict, List, Optional

from PySide6 import QtCore, QtWidgets

from ..core import asmtools, constraints3d as c3, positions, linked, undostep
from ..core.assembly import AssemblyConstraint, Attachment
from ..core.constraints3d import FLUSH, MATE
from ..core.positions import (
    ALIGNED, LIMITABLE, LIMITED, LINKS, SPARE, STYLES, TABS,
)
from . import i18n, icons
from .assembly_ui import PICK_COLOURS, ConstraintDialog, NumberPick, _said
from .cadform import heading, option_button
from .theme import C
from .widgets import (
    DocumentView, ExpressionEdit, FormRows, SegmentedControl,
)

# what the rest of the program asks for by the solver's names
KNOWN_AS = {c3.MATE: "coincident", c3.FLUSH: "coincident"}

# the picks each type wants, and what they are called there
PICKS = {
    "width": (("first", "Gap, one side"), ("first2", "Gap, other side"),
              ("second", "Tab, one side"), ("second2", "Tab, other side")),
    "symmetric": (("middle", "Plane of symmetry"),
                  ("first", "First reference"),
                  ("second", "Second reference")),
    "slot": (("first", "The slot"), ("second", "The pin")),
    **{key: (("first", "Driving part"), ("second", "Driven part"))
       for key in LINKS},
}
# Inventor's three angles, in its words
DIRECTED, UNDIRECTED, VECTOR = "directed", "undirected", "vector"
ANGLES = ("angle", "limit_angle")
TURNINGS = OrderedDict((
    (DIRECTED, ("Directed Angle", "Always turned the same way round: 200 is "
                "not 160, and -70 is on the other side")),
    (UNDIRECTED, ("Undirected Angle", "Only how far open the two are, "
                  "whichever way round that is")),
    (VECTOR, ("Explicit Reference Vector", "Turned round an axis you pick, "
              "wherever the parts start from")),
))
USUAL = (("first", "First reference"), ("second", "Second reference"))

VALUE_NAMES = {"coincident": "Offset", "distance": "Distance", "angle": "Angle",
               "tangent": "Clearance", "insert": "Distance",
               "profile": "Distance", "hinge": "Distance",
               "gear": "Ratio", "belt": "Ratio", "linear": "Ratio",
               "rack": "Pinion radius", "screw": "Lead", "cam": "Lift"}


class TypeTabs(QtWidgets.QTabWidget):
    """Every type by its sign and its name, one chosen on all the tabs."""

    chosen = QtCore.Signal(str)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.group = QtWidgets.QButtonGroup(self)
        self.buttons: Dict[str, QtWidgets.QToolButton] = {}
        for tab in TABS:
            page = QtWidgets.QWidget()
            grid = QtWidgets.QGridLayout(page)
            grid.setContentsMargins(6, 8, 6, 6)
            grid.setSpacing(3)
            mine = [k for k, s in STYLES.items() if s.tab == tab]
            offered = sum(k not in SPARE for k in mine)
            rows = (offered + 1) // 2
            for i, key in enumerate(mine):
                style = STYLES[key]
                b = QtWidgets.QToolButton()
                b.setObjectName("FormButton")
                b.setToolButtonStyle(QtCore.Qt.ToolButtonTextBesideIcon)
                b.setIcon(icons.icon(style.icon, 24))
                b.setIconSize(QtCore.QSize(24, 24))
                b.setText("  " + i18n.tr(style.label))
                b.setToolTip(i18n.tr(style.hint))
                b.setAccessibleName(i18n.tr(style.label))
                b.setCheckable(True)
                b.setFixedHeight(32)
                b.setSizePolicy(QtWidgets.QSizePolicy.Expanding,
                                QtWidgets.QSizePolicy.Fixed)
                b.setCursor(QtCore.Qt.PointingHandCursor)
                b.clicked.connect(lambda _=False, k=key: self.chosen.emit(k))
                self.group.addButton(b)
                self.buttons[key] = b
                if key in SPARE:                # below, for when it is shown
                    grid.addWidget(b, rows + i - offered, 0)
                else:
                    grid.addWidget(b, i % rows, i // rows)
                # in its place first: a button shown before it has one is a
                # window of its own, flashed up on the screen
                b.setHidden(key in SPARE)
            grid.setRowStretch(rows + len(mine) - offered, 1)
            grid.setColumnStretch(0, 1)
            grid.setColumnStretch(1, 1)
            self.addTab(page, tab)

    def value(self) -> str:
        return next((k for k, b in self.buttons.items() if b.isChecked()),
                    "coincident")

    def set_value(self, key: str) -> None:
        key = KNOWN_AS.get(key, key)
        for spare in SPARE:
            self.buttons[spare].setHidden(spare != key)
        self.buttons[key].setChecked(True)
        self.setCurrentIndex(TABS.index(STYLES[key].tab))

    def offer(self, a, b) -> None:
        """Grey those two picks cannot be made into; None greys nothing."""
        for key, button in self.buttons.items():
            button.setEnabled(a is None or b is None
                              or positions.fits(key, a, b)
                              or button.isChecked())


class PlaceDialog(ConstraintDialog):
    """Constrain: what is held, how, and how far apart."""

    def _build(self) -> None:
        c = self.constraint
        self.style = positions.style_of(c) if not self.is_new or c.style \
            else KNOWN_AS.get(c.kind, c.kind)
        # a type asked for by name is kept; otherwise the picks say which
        self.asked = not self.is_new or c.kind != MATE
        self.turned = not self.is_new or c.kind == FLUSH
        self.typed = not self.is_new
        # limits put on it by an older window, that hold its value: kept
        # for as long as it stays the type it is
        self.kept = (self.style, c.low, c.high, c.loose)
        self.raw: Dict[str, Optional[Attachment]] = {}
        self._where: Dict[int, object] = {}
        self._stand()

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

        picks = self.picks_form = FormRows()
        self.fields: Dict[str, NumberPick] = {}
        for key, words, colour in (
                ("middle", "Plane of symmetry", None),
                ("first", "First reference", 0),
                ("first2", "Gap, other side", 0),
                ("second", "Second reference", 1),
                ("second2", "Tab, other side", 1)):
            field = NumberPick(words, 1)
            if colour is not None:
                field.set_mark(PICK_COLOURS[colour])
            field.pick_toggled.connect(
                lambda on, f=field: self.arm(f if on else None))
            field.key = key
            self.fields[key] = field
            picks.add(words, field)
        self.axis = NumberPick("Reference vector", 3)
        self.axis.tip = ("An axis, a round face or a flat one square to the "
                         "first pick: the angle turns round it")
        self.axis.words_changed()
        self.axis.pick_toggled.connect(
            lambda on: self.arm(self.axis if on else None))
        picks.add("Reference vector", self.axis)
        self.first, self.second = self.fields["first"], self.fields["second"]
        root.addWidget(picks)

        self.kind = TypeTabs()
        self.kind.chosen.connect(self._kind_changed)
        self.tabs = self.kind
        root.addWidget(self.kind)

        form = self.form = FormRows()
        form.setMinimumWidth(360)
        root.addWidget(form)

        self.offset = ExpressionEdit("0", DocumentView(self.doc), "mm",
                                     compact=True)
        self.offset.changed.connect(self._typed)
        self.other_side = QtWidgets.QToolButton()
        self.other_side.setObjectName("FormButton")
        self.other_side.setIcon(icons.icon("way_other_side", 20))
        self.other_side.setIconSize(QtCore.QSize(20, 20))
        self.other_side.setFixedSize(30, 26)
        self.other_side.setToolTip("The other way: to the other side of "
                                   "the first pick")
        self.other_side.setAccessibleName("The other way")
        self.other_side.clicked.connect(self._other_way)
        self.value_row = QtWidgets.QWidget()
        line = QtWidgets.QHBoxLayout(self.value_row)
        line.setContentsMargins(0, 0, 0, 0)
        line.addWidget(self.offset, 1)
        line.addWidget(self.other_side)
        form.add("Distance", self.value_row)

        self.solution = SegmentedControl(
            [(FLUSH, "c3d_flush", "Aligned"), (MATE, "c3d_mate", "Opposed")],
            big=True)
        self.solution.changed.connect(self._solution_changed)
        self.way = SegmentedControl(
            [("0", "way_tangent_outside", "Outside"),
             ("1", "way_tangent_inside", "Inside")], big=True)
        self.way.changed.connect(lambda _k: self._changed())
        self.turning = SegmentedControl(
            [(key, "way_angle_" + key, "%s - %s" % words)
             for key, words in TURNINGS.items()], big=True)
        self.turning.changed.connect(self._turning_changed)
        self.solution_box = QtWidgets.QWidget()
        inside = QtWidgets.QVBoxLayout(self.solution_box)
        inside.setContentsMargins(0, 0, 0, 0)
        inside.addWidget(self.solution)
        inside.addWidget(self.way)
        inside.addWidget(self.turning)
        self.way_said = QtWidgets.QLabel()
        self.way_said.setWordWrap(True)
        self.way_said.setMinimumWidth(80)
        self.alignment = _said(self.solution_box, self.way_said)
        form.add("Faces look", self.alignment)

        self.free_turn = QtWidgets.QCheckBox("Lock rotation")
        self.free_turn.setToolTip("Off: the two stay centred and one can "
                                  "turn on the other")
        self.free_turn.toggled.connect(lambda _on: self._changed())
        form.add("", self.free_turn)
        self.centred = QtWidgets.QCheckBox("Hold in the middle of the slot")
        self.centred.toggled.connect(lambda _on: self._changed())
        form.add("", self.centred)

        form.add_section("Limits", folded=not (c.low or c.high))
        self.limits = {}
        for key, words in (("high", "Maximum"), ("low", "Minimum")):
            on = QtWidgets.QCheckBox()
            on.setAccessibleName(words)
            value = ExpressionEdit("0", DocumentView(self.doc), "mm",
                                   compact=True)
            value.setEnabled(False)
            on.toggled.connect(value.setEnabled)
            on.toggled.connect(
                lambda is_on, v=value: self._limit_toggled(is_on, v))
            value.changed.connect(self._typed)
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

        self.status = QtWidgets.QLabel("")
        self.status.setProperty("hint", True)
        self.status.setWordWrap(True)
        self.status.setMinimumHeight(44)
        self.status.setAlignment(QtCore.Qt.AlignTop)
        self.status.setFixedWidth(372)
        root.addWidget(self.status)
        self._buttons(root, "Add constraint" if self.is_new else "OK",
                      "Keep this constraint and start another of the same "
                      "kind")

    def _load(self) -> None:
        c = self.constraint
        self._loading = True
        self.raw = self._picks_of(c)
        self.kind.set_value(self.style)
        self.solution.set_value(self._way_of(c))
        self.way.set_value("1" if c.flip else "0")
        # one from before these were told apart had an axis or it had not
        self.turning.set_value(
            DIRECTED if self.is_new else c.solution if c.solution in TURNINGS
            else UNDIRECTED if not c.about
            else DIRECTED if c.style in ANGLES else VECTOR)
        self.own_axis = self._turns() == DIRECTED
        gapped = self.style in ("profile", "hinge")
        said = c3.opening_said(c.offset) if self.style in ANGLES else None
        self.opens = said is not None
        self.offset.set_text(said if self.opens else
                             (c.gap if gapped else c.offset) or "0")
        self.free_turn.setChecked(c.kind != c3.HINGE)
        self.centred.setChecked(c.kind == c3.SLOT and c.flip)
        self.suppress.setChecked(c.suppressed)
        self.name.setText(c.name)
        for key, (on, value) in self.limits.items():
            text = getattr(c, key)
            if self.opens:
                # the furthest open is the least between the ways they look
                text = getattr(c, "low" if key == "high" else "high")
                inner = c3.opening(text)
                text = inner if inner is not None \
                    else text and c3.from_opening(text)
            value.set_text(text or "0")
            on.setChecked(bool(text))
        self._loading = False
        self._sync_kind()
        self._sync_fields()
        self._sync_axis()
        self._allow(not self.is_new)

    def _picks_of(self, c) -> Dict[str, Optional[Attachment]]:
        """The picks a constraint was made of."""
        out: Dict[str, Optional[Attachment]] = {}
        for key, end in (("first", c.a), ("second", c.b)):
            if end is None or not end.valid:
                continue
            if end.faces and self.style == "width":
                out[key], out[key + "2"] = end.faces
            else:
                out[key] = end
        if c.middle is not None:
            out["middle"] = c.middle
        return out

    def _way_of(self, c) -> str:
        """Aligned or opposed, whichever way its kind keeps that."""
        if c.kind in (MATE, FLUSH):
            return c.kind
        return FLUSH if c.flip != (c.kind == c3.PARALLEL
                                   or self._backwards()) else MATE

    def _seats(self) -> float:
        """For an Insert, whether the frames of its two edges look out of
        their faces alike (1.0) or not (-1.0); 0.0 when nothing says."""
        one, two = self.raw.get("first"), self.raw.get("second")
        if self.style != "insert" or not (one and two):
            return 0.0
        return positions.outward(self.doc, one) \
            * positions.outward(self.doc, two)

    def _backwards(self) -> bool:
        """Opposed is said of the faces, which an edge's frame may be the
        other way round from."""
        return self._seats() < 0.0

    # -------------------------------------------------------- where they were

    def _stand(self) -> None:
        """Remember where everything is before this one moves it."""
        self._where = {o.id: o.placement.copy()
                       for o in self.doc.occurrences}

    def _put_back(self) -> None:
        """Every type is tried from where the parts were, not from where the
        last one tried had left them."""
        for o in self.doc.occurrences:
            if o.id in self._where:
                o.placement = self._where[o.id].copy()

    # ----------------------------------------------------------- kind & state

    @property
    def wanted(self) -> List[str]:
        """The picks this type needs, in the order they are made."""
        keys = [k for k, _w in PICKS.get(self.style, USUAL)]
        one = self.raw.get("second")
        if self.style == "width" and one is not None and one.frame.axial:
            keys.remove("second2")          # a pin has its own middle
        return keys

    @property
    def complete(self) -> bool:
        return all(self.raw.get(k) is not None and self.raw[k].valid
                   for k in self.wanted)

    def _kind_changed(self, chosen: str) -> None:
        chosen = KNOWN_AS.get(chosen, chosen)
        self.asked = True
        if chosen == self.style:
            return
        self.style = chosen
        self.typed = False
        self.kind.set_value(chosen)
        self._sync_kind()
        self._sync_fields()
        self.arm(self._next_field())
        self._remade()

    def _solution_changed(self, _solution: str) -> None:
        self.turned = True
        self._sync_way()
        if self.style in ("profile", "hinge") and self.complete:
            self.constraint.across = None
        self._changed()

    def _turns(self) -> str:
        """Which of the three angles it is; "" for another type."""
        return self.turning.value() if self.style in ANGLES else ""

    def _turning_changed(self, _key: str) -> None:
        self._sync_kind()
        self.typed = self.typed and self.is_new
        self._remade()
        if not self.complete:
            self.arm(self._next_field())

    def _typed(self) -> None:
        if self._loading:
            return
        self.typed = True
        self._sync_limits()
        self._changed()

    def _other_way(self) -> None:
        """The same distance or angle, to the other side."""
        if self._turns() == DIRECTED and self.constraint.about:
            self.constraint.about = [-v for v in self.constraint.about]
            self.typed = True
            self._changed()
            return
        text = self.offset.text().strip() or "0"
        try:
            text = "%.6g" % (-float(text) + 0.0)
        except ValueError:
            text = text[2:-1] if text.startswith("-(") \
                and text.endswith(")") else "-(%s)" % text
        self.offset.set_text(text)

    def _sync_kind(self) -> None:
        # the fields take new units and names: nobody typed anything
        before, self._loading = self._loading, True
        try:
            self._rows_of_type()
        finally:
            self._loading = before

    def _rows_of_type(self) -> None:
        style = self.style
        unit = "deg" if style in ("angle", "limit_angle") else \
            "" if style in ("gear", "belt", "linear") else "mm"
        self.offset.set_unit(unit)
        self.offset._validate()
        for _on, value in self.limits.values():
            value.set_unit("deg" if style == "hinge" else unit or "mm")
        self.form.set_label(self.value_row,
                            VALUE_NAMES.get(style, "Distance"))
        self.form.set_visible(self.value_row, style in VALUE_NAMES
                              and (style != "coincident" or self._spaces()))
        self.form.set_label(self.alignment, "Solution"
                            if positions.STYLES[style].tab
                            == positions.INVENTOR else "Faces look")
        turns = self._turns()
        # an angle that only says how far open has no other side
        self.other_side.setVisible(turns != UNDIRECTED and style in (
            "distance", "angle", "gear", "belt", "linear"))
        limits = style in LIMITABLE and (style != "coincident"
                                         or self._spaces())
        for on, _value in self.limits.values():
            self.form.set_visible(on.parentWidget(), limits)
        self.form.set_section_visible("Limits", limits)
        self._sync_limits()
        self.solution.setVisible(self._aligns())
        self.way.setVisible(style == "tangent")
        self.turning.setVisible(bool(turns))
        self.form.set_visible(self.alignment, self._aligns()
                              or bool(turns) or style == "tangent")
        self.form.set_visible(self.free_turn, style == "profile")
        self.form.set_visible(self.centred, style == "slot")
        self.picks_form.set_visible(self.axis, turns == VECTOR)
        self._sync_way()
        said = dict(PICKS.get(style, USUAL))
        for key, field in self.fields.items():
            shown = key in said
            self.picks_form.set_visible(field, shown)
            if shown:
                self.picks_form.set_label(field, said[key])
                field.prompt = said[key]
                field.words_changed()
        self._show_arrows()

    def _limit_toggled(self, on: bool, value) -> None:
        """A limit starts from where the parts are, so nothing moves until
        one is typed."""
        if on and not self._loading and value.text() in ("", "0"):
            self._loading = True
            value.set_text(self.offset.text() or "0")
            self._loading = False
        self._typed()

    def _limited(self) -> bool:
        return any(on.isChecked() for on, _value in self.limits.values())

    def _sync_limits(self) -> None:
        """Free between its limits, it is held at no value of its own."""
        held = self.style not in ("coincident", "distance", "angle") \
            or not self._limited() or self._kept_so()
        self.offset.setEnabled(held)
        self.other_side.setEnabled(held)

    def _kept_so(self) -> bool:
        """Whether it still has the limits an older window gave it."""
        return not self.is_new and not self.kept[3] and self.kept[:3] == (
            self.style, *((value.text() or "0") if on.isChecked() else ""
                          for on, value in (self.limits["low"],
                                            self.limits["high"])))

    def _spaces(self) -> bool:
        """Whether a Mate can hold these apart: off a flat face it can."""
        one, two = self.raw.get("first"), self.raw.get("second")
        return not (one and two) or c3.PLANE in (one.frame.kind,
                                                 two.frame.kind)

    def _aligns(self) -> bool:
        """Whether this one can be turned over: two flat faces can, an edge
        or a point has no front."""
        if self.style not in ALIGNED:
            return False
        one, two = self.raw.get("first"), self.raw.get("second")
        return self.style in ("insert", "profile", "hinge") or not (
            one and two) or one.frame.kind == two.frame.kind == c3.PLANE

    def _sync_way(self) -> None:
        self.way_said.setText(
            TURNINGS[self._turns()][0] if self._turns() else
            ("Inside" if self.way.value() == "1" else "Outside")
            if self.style == "tangent" else
            ("Flush" if self.solution.value() == FLUSH else "Mate")
            if self.style == "coincident" else
            "Aligned" if self.solution.value() == FLUSH else "Opposed")

    def _sync_fields(self) -> None:
        for key, field in self.fields.items():
            held = self.raw.get(key)
            if held is not None and held.valid:
                occurrence = self.doc.occurrence(held.occurrence)
                field.count.setText("%s  %s" % (
                    occurrence.label if occurrence else "Assembly",
                    i18n.tr(held.frame.label)))
                field.count.setStyleSheet("color: %s;" % C.ok)
            else:
                field.set_count(0, "pick")
        one, two = self.raw.get("first"), self.raw.get("second")
        self.kind.offer(one.frame if one else None,
                        two.frame if two else None)
        self._show_arrows()

    # ---------------------------------------------------------------- picking

    def arm(self, field) -> None:
        self._armed = field
        for candidate in list(self.fields.values()) + [self.axis]:
            candidate.button.blockSignals(True)
            candidate.set_picking(candidate is field)
            candidate.button.blockSignals(False)
        self.controller.set_picking(field is not None)
        self._say_next()

    def _next_field(self):
        return next((self.fields[k] for k in self.wanted
                     if self.raw.get(k) is None), None)

    def _say_next(self) -> None:
        field = getattr(self, "_armed", None)
        if field is None:
            return
        self._say("%s %s" % (
            i18n.tr("Click a face or an edge on a component."),
            i18n.tr(STYLES[self.style].hint)), C.text_dim)

    def _hint(self) -> str:
        return i18n.tr(STYLES[self.style].hint)

    def _say(self, words: str, colour: str) -> None:
        self.status.setStyleSheet("color: %s;" % colour)
        self.status.setText(words)

    def _take(self, field, occurrence_id: int, attachment) -> bool:
        if field is self.axis:
            return self._take_axis(occurrence_id, attachment)
        key = field.key
        side = {"first": "first", "first2": "first", "second": "second",
                "second2": "second"}.get(key)
        if side is not None:
            for other, held in list(self.raw.items()):
                if held is None or other in ("middle", key):
                    continue
                same = held.occurrence == attachment.occurrence
                if other.startswith(side) and not same:
                    # its two faces are on one component: begin again there
                    self.raw[other] = None
                elif not other.startswith(side) and same:
                    # A constraint holds two components together, so a pick
                    # on the one the other pick is on is taken as a better
                    # choice of face there, and the one wanted stays armed.
                    self.raw[other] = attachment
                    self._sync_fields()
                    self.arm(field)
                    self._remade()
                    self._say("That face replaces the %s pick, on the same "
                              "component. Now pick a face on the other "
                              "component." % (
                                  "second" if side == "first" else "first"),
                              C.text_dim)
                    return True
        self.raw[key] = attachment
        one, two = self.raw.get("first"), self.raw.get("second")
        if one and two and not self.asked:
            self.style = positions.likely(one.frame, two.frame)
            if self.assemble and one.frame.kind == two.frame.kind \
                    == c3.CIRCLE:
                self.style = "insert"       # a bolt and its hole
            self.kind.set_value(self.style)
        self._sync_kind()
        self._sync_fields()
        self.arm(self._next_field())
        self._remade()
        if (self.assemble and self.complete and self._live
                and not self.constraint.error):
            self.apply_and_continue()
        return True

    def _take_axis(self, occurrence_id: int, attachment) -> bool:
        """The way the pick itself looks is the way round it turns, so the
        same picks give the same answer wherever the parts start from."""
        c = self.constraint
        c.kind = c3.ANGLE
        held = self.doc.occurrence(occurrence_id)
        way = tuple(attachment.frame.direction)
        if held is not None:
            way = held.placement.apply_direction(way)
        about = None
        if self.complete and attachment.frame.kind != c3.POINT:
            about = asmtools.turn_axis(self.doc, c, way)
        if about is None:
            return super()._take_axis(occurrence_id, attachment)
        first = self.doc.occurrence(c.a.occurrence)
        seen = about if first is None else \
            first.placement.apply_direction(tuple(about))
        if sum(p * q for p, q in zip(seen, way)) < 0.0:
            about = [-v for v in about]
        c.about = about
        if not self.typed:
            self._loading = True
            self.offset.set_text("%.6g" % (
                round(self._angle_now() or 0.0, 3) + 0.0))
            self._loading = False
        self._sync_axis()
        self.arm(None)
        self._changed()
        return True

    def _angle_now(self) -> Optional[float]:
        """The angle the parts are at, the way round its axis says."""
        c = self.constraint
        now = asmtools.present_value(self.doc, c)
        if not now or not c.about:
            return now
        a, b = self.doc.world_frame(c.a), self.doc.world_frame(c.b)
        first = self.doc.occurrence(c.a.occurrence)
        about = tuple(c.about) if first is None else \
            first.placement.apply_direction(tuple(c.about))
        u, v = a.direction, b.direction
        turn = (u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2],
                u[0] * v[1] - u[1] * v[0])
        return -now if sum(p * q for p, q in zip(turn, about)) < 0.0 else now

    def _sync_axis(self) -> None:
        super()._sync_axis()
        if self.constraint.about:
            self.axis.count.setText("picked")

    def _show_arrows(self) -> None:
        if self._closed:
            return
        shown = dict(PICKS.get(self.style, USUAL))
        self.controller.show_arrows([
            (held, PICK_COLOURS[0 if key.startswith("first") else 1])
            for key, held in self.raw.items()
            if held is not None and held.valid and key in shown
            and key != "middle"])

    # --------------------------------------------------------- what it makes

    def _remade(self) -> None:
        """The picks or the type changed: work the constraint out again,
        from where the parts were to begin with."""
        if self._closed or self._loading:
            return
        c = self.constraint
        if self._live:
            self._put_back()
        else:
            self._stand()               # they may have been dragged since
        c.a = self.raw.get("first") or Attachment()
        c.b = self.raw.get("second") or Attachment()
        c.middle = None
        c.across, c.about, c._fresh = None, None, False
        self.trouble = ""
        if self.complete:
            self.trouble = self._made_of_picks()
        elif self._live:
            self.controller.resolve()
        if self.complete and self._turns() == VECTOR and not c.about:
            self.arm(self.axis)
        self._changed()

    def _made_of_picks(self) -> str:
        """Fill the constraint in; what is wrong with the picks, or ""."""
        c, style, raw = self.constraint, self.style, self.raw
        one, two = raw["first"], raw["second"]
        self.constraint.solution = ""
        for held in raw.values():
            # a skeleton, or a part with nothing in it yet
            part = self.doc.occurrence(held.occurrence) if held else None
            if part is not None and part.shape is None:
                return i18n.tr("%s has no body") % part.label
        if style in LINKS:
            self._find_ends()
            return self.missing
        if not positions.fits(style, one.frame, two.frame):
            return "%s does not apply to a %s and a %s." % tuple(
                i18n.tr(w) for w in (STYLES[style].label, one.frame.label,
                                     two.frame.label))
        c.a, c.b, c.kind, c.style = one, two, STYLES[style].kind, style
        if style == "lock":
            c.a, c.b = positions.locked(self.doc, one, two)
            c.flip = False
        elif style == "width":
            c.a = positions.middle_attachment(one, raw["first2"])
            c.b = two if two.frame.axial else positions.middle_attachment(
                two, raw["second2"])
            if c.a is None or c.b is None:
                return "The two sides have to be flat faces, one each side."
        elif style == "symmetric":
            c.middle = raw["middle"]
            _frame, why = positions.middle_of(self.doc, c)
            if why:
                return i18n.tr(why[0].upper() + why[1:] + ".")
            c.flip = not positions.faces_alike(self.doc, c)
        elif style == "slot":
            c.a = positions.slot_of(self.doc, one)
            if c.a is None or not two.frame.axial:
                # the pin first will do as well
                other = positions.slot_of(self.doc, two)
                if other is not None and one.frame.axial:
                    c.a, c.b = other, one
            if c.a is None:
                c.a = one
                return ("That is not a slot: pick a flat side or a round "
                        "end of one.")
            positions.measure_slot(self.doc, c)
        elif style == "universal":
            positions.cross_arms(self.doc, c)
        if style in ALIGNED and not self.turned:
            # whichever is nearer to how they stand, as they turn the least
            a, b = self.doc.world_frame(c.a), self.doc.world_frame(c.b)
            along = sum(p * q for p, q in zip(a.direction, b.direction))
            if self._seats():
                along = -1.0            # a head sits on the face, not in it
            self.solution.set_value(FLUSH if along > 1e-6 else MATE)
            self._sync_way()
        self._start_from_now()
        return ""

    # an angle finds its own axis from when its type is chosen, until the
    # axis is cleared; one made before keeps having none
    own_axis = False

    # two flat faces that look at each other: the fields say how far open
    # they are, 25 and not the 155 between the ways they look, where
    # Preferences has it so
    opens = False

    def _angle_shown(self) -> float:
        """What the angle field says of how the parts stand."""
        now = self._angle_now() or 0.0
        if self.opens:
            now = 180.0 - now
            if now > 180.0:
                now -= 360.0
        return now

    def _clear_axis(self) -> None:
        self.own_axis = False
        super()._clear_axis()

    def _start_from_now(self) -> None:
        """A distance or an angle begins at what it is, so nothing jumps:
        it is changed from there."""
        c, style = self.constraint, self.style
        self._loading = True
        if style in ANGLES:
            self.own_axis = self._turns() == DIRECTED
            c.about = asmtools.turn_axis(self.doc, c) if self.own_axis \
                else None
            faces = [self.doc.world_frame(t) for t in (c.a, c.b)]
            from ..core import prefs
            self.opens = prefs.prefs().angle_as_opening \
                and self._turns() != VECTOR and all(
                f is not None and f.kind == c3.PLANE for f in faces) \
                and (self._angle_now() or 0.0) > 90.0 + 1e-6
            now = self._angle_shown()
            self._sync_axis()
        elif style in ("distance", "limit_distance"):
            now = positions.present_distance(self.doc, c)
        else:
            now = 0.0
        now = round(now or 0.0, 3) + 0.0
        if not self.typed:
            self.offset.set_text("%.6g" % now)
            if style in LIMITED:
                for key, value in (("high", max(now, 0.0)),
                                   ("low", min(now, 0.0))):
                    self.limits[key][1].set_text("%.6g" % value)
                    self.limits[key][0].setChecked(True)
        self._loading = False

    def _find_ends(self) -> None:
        """The two constraints a gear or a rack ties, from its two parts."""
        self.ends, self.missing = None, ""
        picks = [self.raw["first"], self.raw["second"]]
        needs = LINKS[self.style]

        if self.style == "screw":
            # a screw and what it goes into: it is the screw that turns,
            # and the screw that travels
            loose = [p for p in picks if not getattr(
                self.doc.occurrence(p.occurrence), "grounded", True)]
            if len(loose) == 1:
                picks = loose * 2

        def found(order):
            out = []
            for p, what in zip(order, needs):
                out.append(linked.turn_of(self.doc, p) if what == "turn"
                           else linked.slide_of(
                               self.doc, p, self._ahead(order, out)))
            if None not in out and not out[0].id and not out[1].id                     and out[0].name == out[1].name:
                word, _colon, n = out[1].name.rpartition(":")
                out[1].name = "%s:%d" % (word, int(n) + 1)
            return out
        ends = found(picks)
        if None in ends and None not in found(picks[::-1]):
            picks.reverse()                 # picked the other way about
            ends = found(picks)
        if None in ends:
            i = ends.index(None)
            held = self.doc.occurrence(picks[i].occurrence)
            self.missing = i18n.tr(
                "%s is on no axis to turn about yet: put it on one with a "
                "Mate first." if needs[i] == "turn" else
                "Nothing says which way %s slides: pick an edge of it along "
                "that way, or leave it only one way to go."
                ) % (held.label if held else "Assembly")
            return
        if ends[0] is ends[1]:
            self.missing = i18n.tr(
                "Both picks move by the same constraint: pick parts that "
                "each have their own.")
            return
        self.ends = ends
        if not self.typed:
            self._loading = True
            self.offset.set_text("%.6g" % positions.ratio_of(
                self.doc, self.style, picks, ends))
            self._loading = False

    def _ahead(self, order, ends):
        """Which way the travel of a screw counts: the way a right-hand
        thread goes when it turns."""
        if self.style != "screw" or not ends or ends[0] is None:
            return None
        return positions.spin(self.doc, ends[0], order[0].occurrence)

    def _fill(self) -> None:
        """What the fields say, on the constraint."""
        c, style = self.constraint, self.style
        c.style, c.kind = style, STYLES[style].kind
        opposed = self.solution.value() == MATE
        text = self.offset.text() or "0"
        c.offset, c.gap, c.low, c.high, c.loose = "0", "0", "", "", False
        c.solution = self._turns()
        c.suppressed = self.suppress.isChecked()
        if c.kind == MATE and not opposed and self._aligns():
            c.kind = FLUSH
        elif c.kind == c3.PARALLEL:
            c.flip = opposed
        elif style in ("insert", "profile", "hinge"):
            c.flip = opposed == self._backwards()
        elif style == "tangent":
            c.flip = self.way.value() == "1"
        elif style == "slot":
            c.flip = self.centred.isChecked()
        if style in ("distance", "angle", "tangent", "insert") \
                or style == "coincident" and self._spaces():
            c.offset = c3.from_opening(text) \
                if style == "angle" and self.opens else text
        elif style in ("profile", "hinge"):
            c.gap = text
        if style == "profile":
            if not self.free_turn.isChecked():
                c.kind, c.loose = c3.HINGE, True
            if not c.across:
                positions.line_up(self.doc, c)
        if style == "hinge":
            c.loose = True
        if style in LIMITABLE and (style != "coincident" or self._spaces()):
            for key, (on, value) in self.limits.items():
                text = (value.text() or "0") if on.isChecked() else ""
                if style in ANGLES and self.opens:
                    key = "low" if key == "high" else "high"
                    text = text and c3.from_opening(text)
                setattr(c, key, text)
        elif style == self.kept[0] and not self.is_new:
            c.low, c.high = self.kept[1:3]
        if style in LIMITED or style in ("coincident", "distance", "angle") \
                and self._limited() and not self._kept_so():
            c.loose = bool(c.low or c.high)
            # its value is where it stands: what Drive begins at, and what
            # an InventCraft without this type holds it at
            now = self._angle_shown() if style in ANGLES \
                else positions.present_distance(self.doc, c)
            c.offset = "%.6g" % (now or 0.0)
            if style in ANGLES and self.opens:
                c.offset = c3.from_opening(c.offset)

    def _allow(self, on: bool) -> None:
        self.ok_button.setEnabled(on)
        self.apply_button.setEnabled(on)

    def _drop(self) -> None:
        """Take what was tried out of the assembly again."""
        if self._live and self.is_new:
            self.doc.remove_constraint(self.constraint.id)
            self.constraint.id, self.constraint.name = 0, ""
            self._live = False
            self._put_back()
            self.controller.resolve()

    def _changed(self, final: bool = False) -> None:
        if self._closed or self._loading:
            return
        if not self.complete:
            self._allow(False)
            self._drop()
            return
        trouble = getattr(self, "trouble", "")
        if trouble:
            self._allow(False)
            self._drop()
            self._say(trouble, C.error)
            return
        if self._turns() == VECTOR and not self.constraint.about:
            self._allow(False)
            self._drop()
            self._say(i18n.tr("Now pick what the angle turns round: an axis, "
                              "a round face, or a flat one square to the "
                              "first."), C.text_dim)
            return
        if self.style in LINKS:
            self._drop()
            self._allow(True)
            self._say("%s  %s, %s" % (
                self._hint(), self.ends[0].name, self.ends[1].name), C.ok)
            return
        self._fill()
        c = self.constraint
        if not self._live:
            if not self.show_it.isChecked() and not final:
                self._allow(True)
                self._say("Preview is off: nothing moves until it is added.",
                          C.text_dim)
                return
            if not c.name:
                # numbered among its own type, as the tree lists it
                taken = {k.name for k in self.doc.constraints}
                n = 1
                while "%s:%d" % (STYLES[self.style].label, n) in taken:
                    n += 1
                c.name = "%s:%d" % (STYLES[self.style].label, n)
            self.doc.add_constraint(c)
            self._live = True
            if not self.name.text().strip():
                self.name.setPlaceholderText(c.name)
        report = self.controller.resolve()
        if self.own_axis and self.style == "angle" and not c.about \
                and not c.error:
            # they were flat on each other: now there is an axis to say
            c.about = asmtools.turn_axis(self.doc, c)
            self._sync_axis()
        self._allow(True)
        if c.error:
            self._say(c.error, C.error)
        else:
            self._say("%s  %s" % (self._hint(), i18n.tr(report.solver)), C.ok)

    # -------------------------------------------------------------- finishing

    def _place_link(self) -> bool:
        # what each part's turn or slide is measured by, where it had none
        made = [c for c in self.ends if not c.id]
        for c in made:
            self.doc.add_constraint(c)
        try:
            positions.link(self.doc, self.style, self.ends[0], self.ends[1],
                           self.offset.text() or "1")
        except Exception as exc:                        # noqa: BLE001
            for c in made:
                self.doc.remove_constraint(c.id)
                c.id = 0
            self._say(str(exc)[:1].upper() + str(exc)[1:], C.error)
            return False
        self.controller.resolve()
        return True

    def apply_and_continue(self) -> None:
        if not self.complete or not self.ok_button.isEnabled():
            return
        self._changed(final=True)
        if self.style in LINKS:
            if not self._place_link():
                return
            placed = i18n.tr(STYLES[self.style].label)
        else:
            self._rename()
            placed = self.constraint.name
        # each one placed is a step of its own for Ctrl+Z
        self.doc.push_undo()
        self._snapshot = self.doc.snapshot()
        self._before = undostep.opened(self.doc, self._snapshot)
        self.constraint = AssemblyConstraint()
        self._live, self.is_new = False, True
        self.raw, self.typed, self.turned = {}, False, False
        self._stand()
        self._loading = True
        self.offset.set_text("0")
        self.name.clear()
        self.name.setPlaceholderText("")
        for on, _value in self.limits.values():
            on.setChecked(False)
        self._loading = False
        self._sync_fields()
        self._sync_axis()
        self.arm(self._next_field())
        self._allow(False)
        self.controller.browser.refresh()
        self._say("%s placed. Pick the next pair." % placed, C.ok)

    def commit(self) -> None:
        if self.complete and self.ok_button.isEnabled():
            self._changed(final=True)
            if self.style in LINKS:
                if not self._place_link():
                    return
            else:
                self._rename()
        self._closed = True
        self.committed.emit(self.constraint.id)
        self.close()
