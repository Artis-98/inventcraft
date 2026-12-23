"""The assembly's windows in Inventor's shape: a small form with its rows and
its buttons along the bottom, and those that take their components, a
direction, an axis or a plane from the view: Pattern Component, Mirror
Components and Drive.

Each does its work in ``apply()``, so a test or a script can fill it in and
apply it without clicking.
"""
from __future__ import annotations

import math
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from PySide6 import QtCore, QtGui, QtWidgets

from ..core import asmtools, constraints3d
from . import icons
from .cadform import PickButton, group, option_button, row, sign
from .theme import C
from .widgets import DocumentView, ExpressionEdit, FormRows

DIRECTIONS = (("-Z", (0, 0, -1)), ("+Z", (0, 0, 1)), ("-X", (-1, 0, 0)),
              ("+X", (1, 0, 0)), ("-Y", (0, -1, 0)), ("+Y", (0, 1, 0)))
AXES = (("X", (1, 0, 0)), ("Y", (0, 1, 0)), ("Z", (0, 0, 1)))
# where the copies will be, over the model before they are made
GHOST = "#3d8bff"
MOST_GHOSTS = 200


def _num(text, fallback: float = 0.0) -> float:
    """What a box comes to: a number, or a value box's own sum."""
    if isinstance(text, ExpressionEdit):
        return text.value(fallback) if text.text().strip() else fallback
    try:
        return float(str(text).replace(",", "."))
    except ValueError:
        return fallback


class Rows(FormRows):
    """The panel's rows, filled the way a form layout is."""

    def addRow(self, label, widget=None) -> None:
        if widget is None:
            label, widget = "", label
        if isinstance(widget, QtWidgets.QLayout):
            holder = QtWidgets.QWidget()
            widget.setContentsMargins(0, 0, 0, 0)
            holder.setLayout(widget)
            widget = holder
        self.add(label, widget)

    def setRowVisible(self, widget, on: bool) -> None:
        self.set_visible(widget, on)


class _Note(QtWidgets.QLabel):
    """A line that takes no room while it says nothing."""

    def setText(self, text: str) -> None:
        super().setText(text)
        self.setVisible(bool(text))


class _Form(QtWidgets.QDialog):
    """A small form with OK and Cancel; OK runs apply()."""

    def __init__(self, tools, title: str, icon: str = ""):
        super().__init__(tools.host)
        self.tools = tools
        self.setWindowTitle(title)
        self.setWindowFlags(QtCore.Qt.Tool | QtCore.Qt.WindowTitleHint
                            | QtCore.Qt.WindowCloseButtonHint)
        if icon:
            self.setWindowIcon(icons.icon(icon, 24))
        self.layout_ = QtWidgets.QVBoxLayout(self)
        self.layout_.setContentsMargins(12, 12, 12, 10)
        self.layout_.setSpacing(9)
        self.form = Rows()
        self.layout_.addWidget(self.form)
        self.note = _Note("")
        self.note.setWordWrap(True)
        self.note.setProperty("hint", True)
        self.layout_.addWidget(self.note)
        self.layout_.addStretch(1)
        # what it is for stands behind the question mark, bottom left
        self.help = QtWidgets.QLabel("?")
        self.help.setObjectName("PanelHelp")
        self.help.setAlignment(QtCore.Qt.AlignCenter)
        self.help.setFixedSize(18, 18)
        self.help.hide()
        self.buttons = QtWidgets.QDialogButtonBox(
            QtWidgets.QDialogButtonBox.Ok | QtWidgets.QDialogButtonBox.Cancel)
        self.buttons.button(QtWidgets.QDialogButtonBox.Ok).setProperty(
            "primary", True)
        self.buttons.accepted.connect(self._ok)
        self.buttons.rejected.connect(self.reject)
        self.footer = QtWidgets.QHBoxLayout()
        self.footer.addWidget(self.help)
        self.footer.addWidget(self.buttons, 1)
        self.layout_.addLayout(self.footer)
        self.result_value: Any = None

    def showEvent(self, event) -> None:
        words = self.note.text()
        if words and not self.help.toolTip():
            self.help.setToolTip(words)
            self.help.show()
            self.note.setText("")
        super().showEvent(event)

    @property
    def doc(self):
        return self.tools.doc

    def value(self, text: str = "", unit: str = "mm", tip: str = "",
              blank: str = "") -> ExpressionEdit:
        """A value box: a number or a sum over the assembly's parameters;
        ``blank`` is what leaving it empty means."""
        w = ExpressionEdit(text, DocumentView(self.doc), unit, compact=True,
                           **({"optional": blank} if blank else {}))
        if tip:
            w.setToolTip(tip)
        return w

    def line(self, label: str, text: str = "", tip: str = "",
             unit: str = "", blank: str = ""):
        """A row to type in; one with a ``unit`` is a value box."""
        if unit:
            w = self.value(text, unit, tip, blank)
        else:
            w = QtWidgets.QLineEdit(text)
            if tip:
                w.setToolTip(tip)
        self.form.addRow(label, w)
        return w

    def spin(self, label: str, value: int, lo: int = 1, hi: int = 500
             ) -> QtWidgets.QSpinBox:
        w = QtWidgets.QSpinBox()
        w.setRange(lo, hi)
        w.setValue(value)
        self.form.addRow(label, w)
        return w

    def combo(self, label: str, items: Sequence) -> QtWidgets.QComboBox:
        w = QtWidgets.QComboBox()
        for text, data in items:
            w.addItem(text, data)
        self.form.addRow(label, w)
        return w

    def components(self, label: str, chosen: int = 0
                   ) -> QtWidgets.QComboBox:
        w = self.combo(label, [(o.label, o.id) for o in self.doc.occurrences
                               if not o.suppressed])
        if chosen:
            w.setCurrentIndex(max(0, w.findData(chosen)))
        return w

    def _ok(self) -> None:
        try:
            self.result_value = self.apply()
        except Exception as exc:                         # noqa: BLE001
            QtWidgets.QMessageBox.warning(self, self.windowTitle(), str(exc))
            return
        self.accept()

    def apply(self) -> Any:                              # pragma: no cover
        raise NotImplementedError

    # what the window asks of any command it has open
    def cancel(self) -> None:
        self.reject()

    def on_selection(self) -> None:
        """Something was selected in the view; only a PickForm cares."""

    def done(self, result) -> None:
        super().done(result)
        host = self.tools.host
        if getattr(host, "_active_dialog", None) is self:
            host._active_dialog = None


# -------------------------------------------------- windows that pick

class PickForm(_Form):
    """A form whose arrows take components, directions and planes from the
    view or the tree while it is open."""

    HINTS: Dict[str, str] = {}

    def __init__(self, tools, title: str, icon: str = ""):
        self.arrows: Dict[str, PickButton] = {}
        self.role = ""
        self._busy = False
        super().__init__(tools, title, icon)
        self.layout_.setSizeConstraint(QtWidgets.QLayout.SetFixedSize)

    def arrow(self, role: str, tip: str, under: str = "") -> PickButton:
        out = PickButton(tip, under)
        out.setAccessibleName(tip)
        out.clicked.connect(lambda _=False, r=role: self.take(r))
        self.arrows[role] = out
        return out

    def take(self, role: str) -> None:
        """Put one arrow down: what is clicked next is for it."""
        self.role = role
        for name, button in self.arrows.items():
            button.setChecked(name == role)
        host = self.tools.host
        if role:
            host.view_picker = self.took
            host.viewport.set_selection_mode("assembly")
            self.tools.say(self.HINTS.get(role, ""))
        else:
            self._let_go()

    def _let_go(self) -> None:
        host = self.tools.host
        if getattr(host, "view_picker", None) == self.took:
            host.view_picker = None
        host.viewport.set_selection_mode("assembly")

    def took(self) -> None:
        """The view's selection changed: what was clicked, to its arrow."""
        if self._busy or self.tools.doc is None:
            return
        view = self.tools.host.viewport
        self._busy = True
        try:
            plane = view.picked_plane()
            shapes = [] if plane else list(view.selected_component_shapes())
            view.clear_selection()
            if plane:
                self.take_plane(plane)
            for oid, shape in shapes:
                self._shape(oid, shape)
        finally:
            self._busy = False
        self.changed()

    def _shape(self, oid: int, shape) -> None:
        from OCP.TopAbs import TopAbs_EDGE, TopAbs_FACE
        occ = self.doc.occurrence(oid)
        if occ is None:
            return
        kind = {TopAbs_EDGE: "edge", TopAbs_FACE: "face"}.get(
            shape.ShapeType())
        held = self.doc.attach(occ, kind, occ.unplaced(shape)) \
            if kind and occ.shape is not None else None
        self.picked(self.role, oid,
                    self.doc.world_frame(held) if held else None)

    def take_plane(self, key: str) -> None:
        """An origin or work plane clicked in the view, by its key there."""
        if key.startswith("work:"):
            self.take_work(int(key[5:]))
        elif key.startswith("occ:"):
            _tag, oid, what = key.split(":", 2)
            self.take_origin(int(oid), what)
        elif key in ("XY", "XZ", "YZ"):
            self.take_origin(0, key)

    # the same things clicked in the tree

    def take_component(self, oid: int) -> bool:
        if not self.role or self.role != "components":
            return False
        self.picked(self.role, oid, None)
        self.changed()
        return True

    def take_origin(self, oid: int, what: str) -> bool:
        from .assembly_ui import origin_attachment
        held = origin_attachment(self.doc, oid, what)
        if held is None or not self.role:
            return False
        self.picked(self.role, oid, self.doc.world_frame(held))
        self.changed()
        return True

    def take_work(self, item_id: int) -> bool:
        from ..core import asm_work
        item = self.doc.work_item(item_id)
        frame = asm_work.world_frame(self.doc, item) if item else None
        if frame is None or not self.role:
            return False
        self.picked(self.role, 0, frame)
        self.changed()
        return True

    def picked(self, role: str, oid: int, frame) -> None:
        raise NotImplementedError

    def changed(self) -> None:
        """Something in it changed: show what it would make."""
        ok = self.buttons.button(QtWidgets.QDialogButtonBox.Ok)
        ok.setEnabled(self.ready())
        view = self.tools.host.viewport
        view.clear_preview()
        try:
            for shape in self.ghosts():
                view.draw_tint(shape, GHOST)
        except Exception:                               # noqa: BLE001
            pass                    # nothing to show yet, or not workable
        view.redraw()

    def ready(self) -> bool:
        return True

    def ghosts(self) -> List[Any]:
        return []

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self.changed()

    def done(self, result) -> None:
        self._let_go()
        view = self.tools.host.viewport
        view.clear_preview()
        view.redraw()
        super().done(result)


class DirectionPick(QtWidgets.QWidget):
    """Which way: an edge, a round face or a flat one clicked, or X, Y or Z
    of the assembly, and a button that turns it round."""

    changed = QtCore.Signal()

    def __init__(self, form: PickForm, role: str, tip: str, name: str,
                 vector: Sequence[float] = (), origin=(0.0, 0.0, 0.0)):
        super().__init__()
        self.arrow = form.arrow(role, tip)
        self.vector = tuple(float(c) for c in
                            (vector or dict(AXES)[name]))
        self.origin = tuple(float(c) for c in origin)
        self.flip = option_button("flip", "Flip")
        self.flip.toggled.connect(lambda _on: self.changed.emit())
        self.axes: Dict[str, QtWidgets.QToolButton] = {}
        items: List[Any] = [self.arrow, self.flip, None]
        for key, vec in AXES:
            b = QtWidgets.QToolButton()
            b.setObjectName("FormButton")
            b.setText(key)
            b.setCheckable(True)
            b.setFixedSize(26, 28)
            b.setToolTip("The assembly's %s axis" % key)
            b.setFocusPolicy(QtCore.Qt.NoFocus)
            b.clicked.connect(lambda _=False, v=vec: self.set(v))
            self.axes[key] = b
            items.append(b)
        line = row(*items)
        line.setContentsMargins(0, 0, 0, 0)
        line.setSpacing(3)
        self.setLayout(line)
        self._show()

    def set(self, vector, origin=(0.0, 0.0, 0.0)) -> None:
        self.vector = tuple(float(c) for c in vector)
        self.origin = tuple(float(c) for c in origin)
        self._show()
        self.changed.emit()

    def _show(self) -> None:
        self.arrow.set_filled(True)
        for key, vec in AXES:
            self.axes[key].setChecked(
                math.dist(self.vector, vec) < 1e-9
                and math.dist(self.origin, (0, 0, 0)) < 1e-9)

    def direction(self) -> Tuple[float, float, float]:
        s = -1.0 if self.flip.isChecked() else 1.0
        return tuple(s * c + 0.0 for c in self.vector)


class PatternDialog(PickForm):
    """Inventor's Pattern Component: the components, then one tab for a
    pattern the hole they sit in belongs to, one for rows and columns and
    one round an axis."""

    HINTS = {
        "components": "Click the components to pattern; click one again to "
                      "leave it out.",
        "direction": "Click an edge or a face for which way the columns go.",
        "direction2": "Click an edge or a face for which way the rows go.",
        "axis": "Click a round face, a round edge or an axis to go round."}
    KINDS = ("associative", "rect", "circ")

    def __init__(self, tools, sources: Sequence[int] = (), pattern=None):
        super().__init__(tools, "Pattern Component", "pattern_component")
        p = self.pattern = pattern
        self.sources = list(p.sources if p else sources)
        pick = self.arrow("components", "The components to pattern")
        self.held = QtWidgets.QLabel("Component")
        self.layout_.insertLayout(0, row(pick, self.held))
        self.tabs = QtWidgets.QTabWidget()
        self.tabs.setIconSize(QtCore.QSize(20, 20))
        self.layout_.insertWidget(1, self.tabs)
        now = p or asmtools.ComponentPattern(count=3)

        # Associative
        page, holes = group("Feature Pattern Select")
        self.found = QtWidgets.QLabel("")
        self.found.setWordWrap(True)
        self.found.setFixedWidth(230)
        holes.addWidget(self.found)
        holes.addStretch(1)
        self._tab(page, "place_patterned", "Associative: one in every hole "
                  "of the pattern the component's own hole belongs to")

        # Rectangular
        self.direction = DirectionPick(self, "direction", "Column direction",
                                       "X", now.direction)
        self.count = self.value(str(now.count), "", "How many")
        self.spacing = self.value(now.spacing, "mm", "How far apart")
        self.direction2 = DirectionPick(self, "direction2", "Row direction",
                                        "Y", now.direction2)
        self.count2 = self.value(str(now.count2), "", "How many")
        self.spacing2 = self.value(now.spacing2, "mm", "How far apart")
        page = QtWidgets.QWidget()
        both = QtWidgets.QHBoxLayout(page)
        for title, way, count, gap, dots in (
                ("Column", self.direction, self.count, self.spacing, "count"),
                ("Row", self.direction2, self.count2, self.spacing2,
                 "count_down")):
            box, inside = group(title)
            inside.addWidget(way)
            inside.addLayout(row(sign(dots, "Count"), count, stretch=False))
            inside.addLayout(row(sign("spacing", "Spacing"), gap,
                                 stretch=False))
            both.addWidget(box)
        self._tab(page, "pattern_component", "Rectangular")

        # Circular
        self.axis = DirectionPick(self, "axis", "Axis Direction", "Z",
                                  now.axis, now.origin)
        self.count_round = self.value(str(p.count) if p and p.kind == "circ"
                                      else "6", "", "How many")
        self.angle = self.value(now.angle, "deg", "What they share out: 360 "
                                "goes all the way round")
        page = QtWidgets.QWidget()
        inside = QtWidgets.QVBoxLayout(page)
        box, axis = group("Axis Direction")
        axis.addWidget(self.axis)
        inside.addWidget(box)
        box, place = group("Circular")
        place.addLayout(row(sign("count_round", "Count"), self.count_round,
                            stretch=False))
        place.addLayout(row(sign("angle", "Angle"), self.angle,
                            stretch=False))
        inside.addWidget(box)
        self._tab(page, "pattern_circ", "Circular")

        self.set_kind(now.kind)
        for box in (self.count, self.spacing, self.count2, self.spacing2,
                    self.count_round, self.angle):
            box.changed.connect(self.changed)
        for way in (self.direction, self.direction2, self.axis):
            way.changed.connect(self.changed)
        self.tabs.currentChanged.connect(lambda _i: self._tab_changed())
        self.note.setText("The copies follow their originals: move or "
                          "change an original and they come too.")
        self.take("direction" if self.sources and self.kind() == "rect"
                  else "components")

    def _tab(self, page, icon: str, tip: str) -> None:
        i = self.tabs.addTab(page, icons.icon(icon, 20), "")
        self.tabs.setTabToolTip(i, tip)

    def kind(self) -> str:
        return self.KINDS[self.tabs.currentIndex()]

    def set_kind(self, kind: str) -> None:
        self.tabs.setCurrentIndex(self.KINDS.index(kind))

    def _tab_changed(self) -> None:
        if not self.sources:
            self.take("components")
        else:
            self.take({"rect": "direction", "circ": "axis"}.get(
                self.kind(), "components"))
        self.changed()

    def picked(self, role: str, oid: int, frame) -> None:
        if role == "components":
            if oid and self.pattern is None:
                occ = self.doc.occurrence(oid)
                if occ is not None and occ.pattern:
                    self.tools.say("That is a copy a pattern made; pick its "
                                   "original.")
                elif oid in self.sources:
                    self.sources.remove(oid)
                else:
                    self.sources.append(oid)
            return
        way = {"direction": self.direction, "direction2": self.direction2,
               "axis": self.axis}[role]
        if frame is None or frame.kind == constraints3d.POINT:
            self.tools.say("That has no direction: click a straight or a "
                           "round edge, a flat face or a round one.")
            return
        way.set(frame.direction, frame.origin if role == "axis"
                else (0.0, 0.0, 0.0))
        if role == "direction":
            self.take("direction2")

    def values(self) -> Dict[str, Any]:
        if self.kind() == "circ":
            return dict(count=asmtools.count_text(
                            self.count_round.text() or "1"),
                        axis=self.axis.direction(), origin=self.axis.origin,
                        angle=self.angle.text() or "360")
        return dict(count=asmtools.count_text(self.count.text() or "1"),
                    spacing=self.spacing.text() or "20",
                    direction=self.direction.direction(),
                    count2=asmtools.count_text(self.count2.text() or "1"),
                    spacing2=self.spacing2.text() or "20",
                    direction2=self.direction2.direction())

    def ready(self) -> bool:
        self.sources = [s for s in self.sources
                        if self.doc.occurrence(s) is not None]
        n = len(self.sources)
        self.arrows["components"].set_filled(bool(n))
        self.held.setText("Component" if not n else
                          self.doc.occurrence(self.sources[0]).label
                          if n == 1 else "%d components" % n)
        self.found.setText(
            "Pick a component that was put in one hole by its port." if not n
            else "One in every other hole like the one it is in.")
        return bool(n)

    def ghosts(self) -> List[Any]:
        if self.kind() == "associative":
            return []
        doc = self.doc
        held = asmtools.ComponentPattern(kind=self.kind(),
                                         sources=self.sources,
                                         **self.values())
        out = []
        for R, t in asmtools._transforms(doc, held)[
                :max(1, MOST_GHOSTS // max(len(self.sources), 1))]:
            for sid in self.sources:
                occ = doc.occurrence(sid)
                if occ is None or occ.shape is None:
                    continue
                at = asmtools.moved(occ.placement, R, t)
                out.append(occ.shape.Moved(at.location()))
        return out

    def apply(self):
        if not self.sources:
            raise ValueError("Pick the components to pattern first.")
        doc = self.doc
        kind = self.kind()
        if kind == "associative":
            made: List[int] = []
            for sid in list(self.sources):
                made += self.tools.place_patterned(sid)
            if not made:
                raise ValueError("Nothing to follow: put the component in "
                                 "one hole by its port first (By Port).")
            return made
        values = self.values()
        for key in ("spacing", "spacing2", "angle", "count", "count2"):
            if key in values:
                asmtools.must_work_out(doc, values[key], key)
        doc.push_undo()
        if self.pattern is not None:
            pattern = next(p for p in doc.patterns
                           if p.id == self.pattern.id)
            pattern.kind = kind
            for key, value in values.items():
                setattr(pattern, key, value)
            asmtools.update_pattern(doc, pattern)
        else:
            pattern = asmtools.pattern_components(doc, self.sources, kind,
                                                  **values)
        self.tools.rebuilt("%s: %d places." % (pattern.name,
                                               pattern.places()))
        return pattern


def _dot(colour: str, sign_: str) -> QtGui.QIcon:
    from .cadform import _drawn

    def paint(p):
        p.setPen(QtCore.Qt.NoPen)
        p.setBrush(QtGui.QColor(colour))
        p.drawEllipse(QtCore.QRectF(2, 2, 16, 16))
        p.setPen(QtGui.QPen(QtGui.QColor("#ffffff"), 1.9, QtCore.Qt.SolidLine,
                            QtCore.Qt.RoundCap))
        if sign_ == "mirror":
            p.drawLine(QtCore.QPointF(6, 8), QtCore.QPointF(14, 8))
            p.drawLine(QtCore.QPointF(6, 12), QtCore.QPointF(14, 12))
        elif sign_ == "reuse":
            p.drawLine(QtCore.QPointF(6, 10), QtCore.QPointF(14, 10))
            p.drawLine(QtCore.QPointF(10, 6), QtCore.QPointF(10, 14))
        else:
            p.drawLine(QtCore.QPointF(6.5, 6.5), QtCore.QPointF(13.5, 13.5))
    return _drawn(paint)


class MirrorDialog(PickForm):
    """Inventor's Mirror Components: the components and the plane, and for
    each whether it is mirrored, used again as it is, or left out."""

    HINTS = {"components": "Click the components to mirror; click one again "
                           "to leave it out.",
             "plane": "Click a flat face or a work plane to mirror about."}
    STATES = (("mirror", "#4c9a2a", "Mirrored: a mirrored part of its own, "
               "where the part is not its own mirror image"),
              ("reuse", "#d9a514", "Reused: the same part again, turned to "
               "where the mirror puts it"),
              ("none", "#8a939c", "Excluded"))
    PLANES = (("YZ", (1.0, 0.0, 0.0)), ("XZ", (0.0, 1.0, 0.0)),
              ("XY", (0.0, 0.0, 1.0)))

    def __init__(self, tools, ids: Sequence[int] = ()):
        super().__init__(tools, "Mirror Components", "mirror")
        self.states: Dict[int, str] = {}
        self.normal, self.origin = (1.0, 0.0, 0.0), (0.0, 0.0, 0.0)
        self.plane_words = "YZ Plane"
        top = QtWidgets.QHBoxLayout()
        parts = self.arrow("components", "The components to mirror")
        plane = self.arrow("plane", "The plane to mirror about")
        self.plane_label = QtWidgets.QLabel("Mirror Plane")
        self.plane_label.setMinimumWidth(90)
        top.addLayout(row(parts, "Components", None, plane, self.plane_label))
        side = QtWidgets.QVBoxLayout()
        side.setSpacing(3)
        self.planes: Dict[str, QtWidgets.QToolButton] = {}
        for key, n in self.PLANES:
            b = QtWidgets.QToolButton()
            b.setObjectName("FormButton")
            b.setCheckable(True)
            b.setText("%s Plane" % key)
            b.setFixedSize(76, 24)
            b.setFocusPolicy(QtCore.Qt.NoFocus)
            b.clicked.connect(lambda _=False, v=n, k=key: self.set_plane(
                (0.0, 0.0, 0.0), v, "%s Plane" % k))
            self.planes[key] = b
            side.addWidget(b)
        top.addLayout(side)
        self.layout_.insertLayout(0, top)

        self.marks = {k: _dot(c, k) for k, c, _t in self.STATES}
        bar: List[Any] = ["Status"]
        for key, _c, tip in self.STATES:
            b = QtWidgets.QToolButton()
            b.setAutoRaise(True)
            b.setIcon(self.marks[key])
            b.setIconSize(QtCore.QSize(20, 20))
            b.setToolTip(tip)
            b.setAccessibleName(tip.split(":")[0])
            b.clicked.connect(lambda _=False, k=key: self.mark(k))
            bar.append(b)
        self.layout_.insertLayout(1, row(*bar))
        self.list = QtWidgets.QTreeWidget()
        self.list.setHeaderHidden(True)
        self.list.setRootIsDecorated(False)
        self.list.setIconSize(QtCore.QSize(18, 18))
        self.list.setSelectionMode(QtWidgets.QTreeWidget.ExtendedSelection)
        self.list.setMinimumSize(330, 150)
        self.list.setToolTip("Click a component's sign to change what is "
                             "done with it")
        self.list.itemClicked.connect(self._row_clicked)
        self.layout_.insertWidget(2, self.list)
        self.ground = QtWidgets.QCheckBox("Ground New Components")
        self.ground.setChecked(True)
        self.layout_.insertWidget(3, self.ground)
        self.at = self.value("0", "mm", "How far along its normal from the "
                             "plane picked the mirror stands")
        self.at.changed.connect(self.changed)
        self.form.addRow("Offset", self.at)
        self.note.setText("A part that is its own mirror image is placed "
                          "again; one that is not gets a mirrored part of "
                          "its own beside the assembly.")
        for oid in ids:
            self._add(oid)
        self._show_plane()
        self.take("plane" if ids else "components")

    @property
    def ids(self) -> List[int]:
        return list(self.states)

    def _add(self, oid: int) -> None:
        occ = self.doc.occurrence(oid)
        if occ is None:
            return
        self.states[oid] = "mirror"
        item = QtWidgets.QTreeWidgetItem([occ.label])
        item.setData(0, QtCore.Qt.UserRole, oid)
        item.setIcon(0, self.marks["mirror"])
        self.list.addTopLevelItem(item)

    def _items(self):
        return [self.list.topLevelItem(i)
                for i in range(self.list.topLevelItemCount())]

    def set_state(self, oid: int, state: str) -> None:
        self.states[oid] = state
        for item in self._items():
            if item.data(0, QtCore.Qt.UserRole) == oid:
                item.setIcon(0, self.marks[state])

    def mark(self, state: str) -> None:
        """One state for the rows picked in the list, or for all of them."""
        for item in self.list.selectedItems() or self._items():
            self.set_state(item.data(0, QtCore.Qt.UserRole), state)
        self.changed()

    def _row_clicked(self, item, _column) -> None:
        at = self.list.viewport().mapFromGlobal(QtGui.QCursor.pos())
        if at.x() - self.list.visualItemRect(item).left() > 24:
            return                      # its name: that only picks the row
        keys = [k for k, _c, _t in self.STATES]
        oid = item.data(0, QtCore.Qt.UserRole)
        self.set_state(oid, keys[(keys.index(self.states[oid]) + 1)
                                 % len(keys)])
        self.changed()

    def set_plane(self, origin, normal, words: str) -> None:
        self.origin, self.normal = tuple(origin), tuple(normal)
        self.plane_words = words
        self._show_plane()
        self.changed()

    def _show_plane(self) -> None:
        self.arrows["plane"].set_filled(True)
        self.plane_label.setText(self.plane_words)
        for key, b in self.planes.items():
            b.setChecked(self.plane_words == "%s Plane" % key)

    def picked(self, role: str, oid: int, frame) -> None:
        if role == "components":
            if oid in self.states:
                del self.states[oid]
                for i, item in enumerate(self._items()):
                    if item.data(0, QtCore.Qt.UserRole) == oid:
                        self.list.takeTopLevelItem(i)
                        break
            elif oid:
                self._add(oid)
            return
        if frame is None or frame.kind != constraints3d.PLANE:
            self.tools.say("That is not flat: click a flat face or a plane.")
            return
        self.set_plane(frame.origin, frame.direction, "Picked face")

    def about(self):
        at = _num(self.at)
        return (tuple(o + at * n for o, n in zip(self.origin, self.normal)),
                self.normal)

    def ready(self) -> bool:
        used = [i for i, s in self.states.items() if s != "none"]
        self.arrows["components"].set_filled(bool(self.states))
        return bool(used)

    def ghosts(self) -> List[Any]:
        from OCP.BRepBuilderAPI import BRepBuilderAPI_Transform
        from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt, gp_Trsf
        origin, normal = self.about()
        turn = gp_Trsf()
        turn.SetMirror(gp_Ax2(gp_Pnt(*origin), gp_Dir(*normal)))
        out = []
        for oid, state in list(self.states.items())[:MOST_GHOSTS]:
            occ = self.doc.occurrence(oid)
            placed = occ.placed() if occ is not None else None
            if state != "none" and placed is not None:
                out.append(BRepBuilderAPI_Transform(placed, turn,
                                                    False).Shape())
        return out

    def apply(self):
        ids = [i for i, s in self.states.items() if s != "none"]
        if not ids:
            raise ValueError("Pick the components to mirror first.")
        self.doc.push_undo()
        origin, normal = self.about()
        made = asmtools.mirror_components(
            self.doc, ids, origin, normal, self.doc.base_dir or "",
            reuse=[i for i, s in self.states.items() if s == "reuse"],
            grounded=self.ground.isChecked())
        self.tools.rebuilt("Mirrored %d." % len(made))
        return made


# ------------------------------------------------------------------ drive

class DriveDialog(_Form):
    """Inventor's Drive: a constraint's value stepped from Start to End,
    and what follows it watched."""

    def __init__(self, tools, constraint_id: int = 0):
        from .asm5_ui import _drivable
        super().__init__(tools, "Drive", "drive")
        self.which = self.combo("Constraint", _drivable(self.doc))
        if constraint_id:
            self.which.setCurrentIndex(max(0, self.which.findData(
                constraint_id)))
        self.start = self.value("0", "mm")
        self.end = self.value("90", "mm")
        self.delay = self.value("0", "", "Seconds each step is held")
        heads = QtWidgets.QGridLayout()
        heads.setHorizontalSpacing(10)
        for k, (words, box) in enumerate((("Start", self.start),
                                          ("End", self.end),
                                          ("Pause Delay (s)", self.delay))):
            box.edit.setMinimumWidth(70)
            heads.addWidget(QtWidgets.QLabel(words), 0, k)
            heads.addWidget(box, 1, k)
        self.layout_.insertLayout(1, heads)

        def transport(icon, tip, slot):
            b = QtWidgets.QToolButton()
            b.setObjectName("FormButton")
            b.setIcon(icons.icon(icon, 20))
            b.setIconSize(QtCore.QSize(20, 20))
            b.setFixedSize(34, 28)
            b.setToolTip(tip)
            b.setAccessibleName(tip)
            b.clicked.connect(lambda _=False: slot())
            return b
        self.play_back = transport("t_back", "Reverse",
                                   lambda: self.play(True))
        self.stop_button = transport("t_pause", "Stop", tools.stop)
        self.play_button = transport("t_play", "Forward", self.play)
        self.layout_.insertLayout(2, row(
            self.play_back, self.stop_button, self.play_button))

        self.more = QtWidgets.QWidget()
        inside = QtWidgets.QVBoxLayout(self.more)
        inside.setContentsMargins(0, 0, 0, 0)
        self.collisions = QtWidgets.QCheckBox("Collision Detection")
        self.collisions.setToolTip("Stop where parts run into each other")
        inside.addWidget(self.collisions)
        box, inner = group("Increment")
        self.steps = QtWidgets.QSpinBox()
        self.steps.setRange(1, 2000)
        self.steps.setValue(30)
        inner.addLayout(row("Total # of steps", self.steps))
        inside.addWidget(box)
        box, inner = group("Repetitions")
        self.there = QtWidgets.QRadioButton("Start/End")
        self.back = QtWidgets.QRadioButton("Start/End/Start")
        self.there.setChecked(True)
        self.times = QtWidgets.QSpinBox()
        self.times.setRange(1, 100)
        inner.addLayout(row(self.there, self.back, self.times))
        inside.addWidget(box)
        self.layout_.insertWidget(5, self.more)
        self.more.hide()
        ok = self.buttons.button(QtWidgets.QDialogButtonBox.Ok)
        ok.setText("Play")
        self.buttons.button(QtWidgets.QDialogButtonBox.Cancel).setText(
            "Close")
        self.fold = QtWidgets.QPushButton(">>")
        self.fold.setProperty("slim", True)
        self.fold.setAutoDefault(False)
        self.fold.setToolTip("More")
        self.fold.clicked.connect(self._fold)
        self.footer.addWidget(self.fold)
        self.layout_.setSizeConstraint(QtWidgets.QLayout.SetFixedSize)
        self.which.currentIndexChanged.connect(lambda _i: self._kind())
        self._kind()
        self.steps_done: List[asmtools.DriveStep] = []

    def _fold(self) -> None:
        self.more.setVisible(self.more.isHidden())
        self.fold.setText(">>" if self.more.isHidden() else "<<")

    def _held(self):
        from .asm5_ui import _driven_by
        data = self.which.currentData()
        if data is None:
            return None, None
        cid = _driven_by(self.doc, data)
        return cid, cid if isinstance(cid, asmtools.Inside) else \
            self.doc.constraint(cid)

    def _kind(self) -> None:
        try:
            c = self._held()[1]
        except ValueError:
            c = None
        unit = "deg" if c is not None and c.kind == "angle" else "mm"
        self.start.set_unit(unit)
        self.end.set_unit(unit)

    def _round(self, c) -> bool:
        """An angle driven outside 0 to 180 has to be measured one way
        round: about the axis its faces turn about, for this drive."""
        ends = (_num(self.start), _num(self.end, 90.0))
        if isinstance(c, asmtools.Inside) or c is None or c.kind != "angle" \
                or c.about or 0.0 <= min(ends) and max(ends) <= 180.0:
            return False
        c.about = asmtools.turn_axis(self.doc, c)
        if c.about is None:
            raise ValueError("past 180 the angle needs what it turns about: "
                             "edit %s and pick its axis" % c.name)
        return True

    def _ok(self) -> None:
        """Play, and stay open for the next."""
        self.play()

    def play(self, reverse: bool = False) -> None:
        try:
            self.result_value = self.apply(reverse)
        except Exception as exc:                         # noqa: BLE001
            self.note.setText(str(exc)[:1].upper() + str(exc)[1:])

    def apply(self, reverse: bool = False):
        self.note.setText("")
        cid, c = self._held()
        if c is None:
            raise ValueError("Pick the constraint to drive.")
        lent = self._round(c)
        try:
            return self._drive(cid, reverse)
        finally:
            if lent:
                c.about = None

    def _drive(self, cid, reverse: bool):
        a, b = _num(self.start), _num(self.end, 90.0)
        if reverse:
            a, b = b, a
        steps = asmtools.drive(self.doc, cid, a, b, self.steps.value(),
                               collisions=self.collisions.isChecked(),
                               stop_at_clash=self.collisions.isChecked())
        self.steps_done = steps
        shown = list(steps)
        if self.back.isChecked():
            shown += list(reversed(steps))[1:]
        self.tools.play(shown * self.times.value(),
                        40 + int(1000 * max(_num(self.delay), 0.0)))
        clash = next((st for st in steps if st.clashes), None)
        if clash is not None:
            one, two, v = clash.clashes[0]
            said = "%s runs into %s at %g (%.1f mm3)." % (
                one, two, clash.value, v)
        elif any(st.unmet for st in steps):
            st = next(st for st in steps if st.unmet)
            said = "It cannot get to %g: %s does not hold there." % (
                st.value, st.unmet[0])
        else:
            said = "Driven from %g to %g." % (steps[0].value,
                                              steps[-1].value)
        self.tools.say(said)
        self.note.setText(said)
        return steps
