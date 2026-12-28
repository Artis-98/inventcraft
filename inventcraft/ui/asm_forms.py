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
from ..core.params import evaluate
from . import icons
from .cadform import (PickButton, group, heading, option_button, row,
                      sign)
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
        whole = QtWidgets.QVBoxLayout(self)
        whole.setContentsMargins(12, 10, 12, 10)
        whole.setSpacing(9)
        self.head = heading(title, icon)
        whole.addLayout(self.head)
        self.layout_ = QtWidgets.QVBoxLayout()
        self.layout_.setSpacing(9)
        whole.addLayout(self.layout_, 1)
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
            host.update_title()     # what its OK changed is there to save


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
        self.layout().setSizeConstraint(QtWidgets.QLayout.SetFixedSize)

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
        self.keep = QtWidgets.QCheckBox("Keep constraints")
        self.keep.setToolTip("The new ones are held as their originals are, "
                             "the other way about: to each other, and to the "
                             "same place on the other side of what stays")
        self.keep.setChecked(True)
        self.ground = QtWidgets.QCheckBox("Ground New Components")
        self.ground.setToolTip("Fixed where they come, whatever holds them")
        self.keep.toggled.connect(lambda on: self.ground.setChecked(not on))
        self.layout_.insertLayout(3, row(self.keep, self.ground))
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
        lost: List[str] = []
        made = asmtools.mirror_components(
            self.doc, ids, origin, normal, self.doc.base_dir or "",
            reuse=[i for i, s in self.states.items() if s == "reuse"],
            grounded=True if self.ground.isChecked() else
            None if self.keep.isChecked() else False,
            keep=self.keep.isChecked(), lost=lost)
        self.tools.rebuilt("Mirrored %d.%s" % (len(made), (
            " %s %s nothing to go to on the other side, so %s left out." % (
                ", ".join(lost[:4]) + (" and %d more" % (len(lost) - 4)
                                       if len(lost) > 4 else ""),
                "has" if len(lost) == 1 else "have",
                "it is" if len(lost) == 1 else "they are"))
            if lost else ""))
        return made


# ------------------------------------------------------------------- copy

class CopyDialog(PickForm):
    """Copy Components: the picked ones again, with the constraints between
    them, a step away for each copy.

    What holds them to the rest is listed under that, as in SolidWorks' Copy
    with Mates: each goes to another face or hole, picked with its arrow, is
    repeated where it is, or is left out, as they all are to begin with.
    """

    HINTS = {"components": "Click the components to copy; click one again "
                           "to leave it out."}

    def __init__(self, tools, ids: Sequence[int] = ()):
        super().__init__(tools, "Copy Components", "copy_components")
        self.ids: List[int] = []
        self._own_step = False
        self.names = QtWidgets.QLabel()
        self.names.setWordWrap(True)
        self.names.setMinimumWidth(230)
        self.layout_.insertLayout(0, row(
            self.arrow("components", "The components to copy"), self.names))
        self.count = QtWidgets.QSpinBox()
        self.count.setRange(1, 200)
        self.count.valueChanged.connect(lambda _n: self.changed())
        self.form.addRow("How many", self.count)
        self.step = []
        for name in "XYZ":
            box = self.value("0", "mm", "How far along %s each copy stands "
                             "from the one before" % name)
            box.changed.connect(self._stepped)
            self.form.addRow("Along %s" % name, box)
            self.step.append(box)
        self.keep = QtWidgets.QCheckBox("Keep constraints")
        self.keep.setToolTip("What holds the picked components to one "
                             "another holds their copies too")
        self.keep.setChecked(True)
        self.ground = QtWidgets.QCheckBox("Ground New Components")
        self.form.addRow("", row(self.keep, self.ground))
        # what holds them to the rest: constraint -> where the copy goes,
        # None for where the original is; one not in it is left out
        self.places: Dict[int, Any] = {}
        self.flips: set = set()
        self._held = None
        self._listed: Tuple = ()
        self.rest, self.rest_rows = group("Constraints to the rest")
        self.rest.setToolTip(
            "Pick where each copy goes, or repeat the constraint where it "
            "is; one with neither is left out")
        self.layout_.insertWidget(2, self.rest)
        self.lines: Dict[int, Dict[str, Any]] = {}
        self.found = _Note("")
        self.found.setWordWrap(True)
        self.layout_.insertWidget(3, self.found)
        self.next = self.buttons.addButton(
            "Copy Again", QtWidgets.QDialogButtonBox.ActionRole)
        self.next.setToolTip("Make this copy and pick the place of the next")
        self.next.clicked.connect(self.again)
        self.note.setText("The copies are the same parts: change one and "
                          "they all change.")
        for oid in ids:
            if self.doc.occurrence(oid) is not None:
                self.ids.append(oid)
        self._beside()
        self.take("components")
        self.changed()

    def _stepped(self) -> None:
        self._own_step = True
        self.changed()

    def _beside(self) -> None:
        """Clear of the originals, until somebody types a step."""
        from ..core import asmcopy
        if self._own_step or not self.ids:
            return
        for box, v in zip(self.step, asmcopy.beside(self.doc, self.ids)):
            box.blockSignals(True)
            box.setText("%.6g" % v)
            box.blockSignals(False)

    def picked(self, role: str, oid: int, frame) -> None:
        if role.startswith("to:"):
            self._put(int(role[3:]))
            return
        if oid in self.ids:
            self.ids.remove(oid)
        elif oid:
            self.ids.append(oid)
        self._beside()
        self._list_rest()

    # ------------------------------------------------- held to the rest

    def _list_rest(self) -> None:
        """A line for each constraint to what is not copied."""
        from ..core import asmcopy
        held = asmcopy.outside(self.doc, self.ids)
        if tuple(c.id for c in held) == self._listed:
            return
        self._listed = tuple(c.id for c in held)
        while self.rest_rows.count():
            old = self.rest_rows.takeAt(0).widget()
            old.hide()
            old.deleteLater()
        for key in [k for k in self.arrows if k.startswith("to:")]:
            del self.arrows[key]
        self.places = {k: v for k, v in self.places.items()
                       if k in self._listed}
        self.flips &= set(self._listed)
        self.lines = {}
        inside = QtWidgets.QWidget()
        rows = QtWidgets.QVBoxLayout(inside)
        rows.setContentsMargins(0, 0, 0, 0)
        for c in held:
            role = "to:%d" % c.id
            arrow = self.arrow(role, "Pick what the copy is held to instead")
            end = getattr(c, asmcopy.far_end(c, self.ids))
            other = self.doc.occurrence(end.occurrence)
            name = QtWidgets.QLabel("%s  -  %s" % (
                c.name, other.label if other is not None
                else self.doc.title))
            name.setMinimumWidth(150)
            same = QtWidgets.QCheckBox("Repeat")
            same.setToolTip("Held to the same place as the original")
            same.setChecked(c.id in self.places
                            and self.places[c.id] is None)
            same.toggled.connect(
                lambda on, cid=c.id: self._repeat(cid, on))
            flip = option_button("flip", "The other way round")
            flip.setChecked(c.id in self.flips)
            flip.toggled.connect(lambda on, cid=c.id: self._flip(cid, on))
            line = QtWidgets.QWidget()
            line.setLayout(row(arrow, name, stretch=False))
            line.layout().setContentsMargins(0, 0, 0, 0)
            line.layout().setStretch(1, 1)
            line.layout().addWidget(same)
            line.layout().addWidget(flip)
            rows.addWidget(line)
            self.lines[c.id] = {"arrow": arrow, "same": same, "flip": flip}
        if len(held) > 6:
            view = QtWidgets.QScrollArea()
            view.setWidgetResizable(True)
            view.setFrameShape(QtWidgets.QFrame.NoFrame)
            view.setWidget(inside)
            view.setFixedHeight(6 * 36)
            view.setMinimumWidth(inside.sizeHint().width() + 20)
            inside = view
        self.rest_rows.addWidget(inside)

    def _shape(self, oid: int, shape) -> None:
        from OCP.TopAbs import TopAbs_EDGE, TopAbs_FACE
        self._held = None
        occ = self.doc.occurrence(oid)
        kind = {TopAbs_EDGE: "edge", TopAbs_FACE: "face"}.get(
            shape.ShapeType())
        if occ is not None and kind and occ.shape is not None:
            self._held = self.doc.attach(occ, kind, occ.unplaced(shape))
        super()._shape(oid, shape)

    def take_origin(self, oid: int, what: str) -> bool:
        from .assembly_ui import origin_attachment
        self._held = origin_attachment(self.doc, oid, what)
        return super().take_origin(oid, what)

    def take_work(self, item_id: int) -> bool:
        from ..core import asm_work
        from ..core.assembly import Attachment
        item = self.doc.work_item(item_id)
        frame = asm_work.world_frame(self.doc, item) if item else None
        self._held = None if frame is None else Attachment(
            occurrence=asm_work.ASSEMBLY,
            kind="edge" if frame.kind == constraints3d.AXIS else "face",
            ref=None, frame=frame, text="work:%d" % item_id)
        return super().take_work(item_id)

    def _put(self, cid: int) -> None:
        """What was just picked is where this constraint goes."""
        from ..core import asmcopy
        c, held = self.doc.constraint(cid), self._held
        if c is None or held is None or not asmcopy.fits(
                self.doc, c, self.ids, held):
            self.tools.say("%s cannot be held to that: pick the same kind of "
                           "face or edge, on a part that is not copied."
                           % (c.name if c else ""))
            return
        self.places[cid] = held
        self._show_line(cid)
        left = [k for k in self._listed if k not in self.places]
        self.take("to:%d" % left[0] if left else "")

    def _repeat(self, cid: int, on: bool) -> None:
        self.places.pop(cid, None)
        if on:
            self.places[cid] = None
        self._show_line(cid)
        self.changed()

    def _flip(self, cid: int, on: bool) -> None:
        (self.flips.add if on else self.flips.discard)(cid)
        self.changed()

    def _show_line(self, cid: int) -> None:
        line = self.lines[cid]
        line["same"].blockSignals(True)
        line["same"].setChecked(cid in self.places
                                and self.places[cid] is None)
        line["same"].blockSignals(False)
        line["arrow"].set_filled(self.places.get(cid) is not None)

    def _elsewhere(self) -> bool:
        return any(v is not None for v in self.places.values())

    def again(self) -> None:
        """Made, and the window ready for the next place."""
        try:
            self.apply()
        except Exception as exc:                        # noqa: BLE001
            QtWidgets.QMessageBox.warning(self, self.windowTitle(), str(exc))
            return
        self.places = {k: v for k, v in self.places.items() if v is None}
        for cid in self._listed:
            self._show_line(cid)
        left = [k for k in self._listed if k not in self.places]
        self.take("to:%d" % left[0] if left else "components")
        self.changed()

    def ready(self) -> bool:
        self._list_rest()
        self.rest.setVisible(bool(self._listed))
        self.next.setVisible(bool(self._listed))
        self.next.setEnabled(self._elsewhere())
        # where they go is said by the picks then, one copy at a time
        for box in [self.count] + self.step:
            box.setEnabled(not self._elsewhere())
        self.ground.setEnabled(not self.places)
        names = [self.doc.occurrence(i).label for i in self.ids]
        self.names.setText(", ".join(names[:4]) + (
            " and %d more" % (len(names) - 4) if len(names) > 4 else "")
            or "Click the components")
        self.arrows["components"].set_filled(bool(names))
        return bool(names)

    def steps(self) -> List[float]:
        return [_num(box) for box in self.step]

    def ghosts(self) -> List[Any]:
        out: List[Any] = []
        self.found.setText("")
        if self.places:
            return self._held_ghosts()
        if not any(self.steps()):
            return out
        for n in range(1, self.count.value() + 1):
            for oid in self.ids:
                occ = self.doc.occurrence(oid)
                if occ.shape is None or len(out) >= MOST_GHOSTS:
                    continue
                at = occ.placement.translated([n * v for v in self.steps()])
                out.append(occ.shape.Moved(at.location()))
        return out

    def _copies(self) -> int:
        return 1 if self._elsewhere() else self.count.value()

    def _held_ghosts(self) -> List[Any]:
        """Where the constraints would put them, solved apart."""
        from ..core import asmcopy
        other, made = asmcopy.tried(
            self.doc, self.ids, self.places, self.steps(), self.flips,
            self.keep.isChecked())
        lost = [c.name for c in other.constraints if c.error
                and self.doc.constraint(c.id) is None]
        self.found.setText("" if not lost else
                           "It cannot be met: %s. Try the other way round."
                           % ", ".join(lost))
        self.found.setStyleSheet("color: %s;" % C.warn)
        return [occ.shape.Moved(occ.placement.location())
                for occ in map(other.occurrence, made)
                if occ.shape is not None][:MOST_GHOSTS]

    def apply(self):
        from ..core import asmcopy
        if not self.ids:
            raise ValueError("Pick the components to copy first.")
        if self.places:
            self.doc.push_undo()
            made = []
            for n in range(1, self._copies() + 1):
                made += asmcopy.copy_held(
                    self.doc, self.ids, self.places,
                    [n * v for v in self.steps()], self.flips,
                    self.keep.isChecked())
            self.tools.rebuilt("Copied %d." % len(made))
            return made
        if not any(self.steps()):
            raise ValueError("Say how far away the copies go: on top of the "
                             "originals nobody would see them.")
        self.doc.push_undo()
        made = asmcopy.copy_components(
            self.doc, self.ids, self.count.value(), self.steps(),
            self.keep.isChecked(), self.ground.isChecked())
        self.tools.rebuilt("Copied %d." % len(made))
        return made


# ------------------------------------------------------------------ drive

class DriveDialog(_Form):
    """Drive: a constraint's value run from Start to End along a timeline,
    and what follows it watched."""

    def __init__(self, tools, constraint_id: int = 0):
        from .asm5_ui import _drivable
        super().__init__(tools, "Drive", "drive")
        self.which = QtWidgets.QComboBox()
        for text, data in _drivable(self.doc):
            self.which.addItem(text, data)
        self.which.setToolTip("The constraint to drive")
        if constraint_id:
            self.which.setCurrentIndex(max(0, self.which.findData(
                constraint_id)))
        self.form.setMinimumWidth(350)
        self.form.add("Constraint", self.which)
        self.position = QtWidgets.QLabel()
        self.position.setObjectName("BigValue")
        self.position.setAlignment(QtCore.Qt.AlignCenter)
        self.form.add("", self.position)
        # the way from Start to End, in thousandths: dragged, it goes there
        self.slider = QtWidgets.QSlider(QtCore.Qt.Horizontal)
        self.slider.setRange(0, 1000)
        self.slider.setAccessibleName("Position")
        self.slider.setToolTip("Drag to any step of the way")
        self.slider.valueChanged.connect(self._slid)
        self.form.add("", self.slider)
        # where everything stood, for Cancel; and where a drive left it
        self._stood = self._where()
        self._left: Dict[int, Any] = {}
        self.at: Optional[float] = None
        self._ways: Dict[Tuple, List[asmtools.DriveStep]] = {}
        self.start = self.value("0", "mm")
        self.end = self.value("10", "mm")
        self.delay = self.value("0", "", "Seconds each step is held")
        ends = row("Start", self.start, "End", self.end, stretch=False)
        ends.setStretch(1, 1)
        ends.setStretch(3, 1)
        self.form.addRow(ends)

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
        self.play_button = transport("t_play", "Play", self.play)
        self.play_back = transport("t_back", "Play backwards",
                                   lambda: self.play(True))
        self.stop_button = transport("t_stop", "Stop", tools.stop)
        self.to_start = transport("t_first", "To the start",
                                  lambda: self.step(-1, True))
        self.step_back = transport("t_stepback", "One step back",
                                   lambda: self.step(-1))
        self.step_on = transport("t_step", "One step on",
                                 lambda: self.step(1))
        self.to_end = transport("t_last", "To the end",
                                lambda: self.step(1, True))
        keys = QtWidgets.QHBoxLayout()
        keys.setSpacing(6)
        keys.addStretch(1)
        for b in (self.to_start, self.step_back, self.play_back,
                  self.stop_button, self.play_button, self.step_on,
                  self.to_end):
            keys.addWidget(b)
        keys.addStretch(1)
        self.form.addRow(keys)
        self.times = QtWidgets.QSpinBox()
        self.times.setRange(1, 100)
        self.times.setSuffix(" \u00d7")
        self.back = QtWidgets.QCheckBox("And back again")
        self.form.addRow("Repeat", row(self.times, self.back))

        self.more = self.form
        self.fold = self.form.add_section("Drive options", folded=True)
        self.by_total = QtWidgets.QRadioButton("Number of steps")
        self.by_amount = QtWidgets.QRadioButton("Size of a step")
        self.by_total.setChecked(True)
        self.form.addRow("Go by", row(self.by_total, self.by_amount))
        self.steps = QtWidgets.QSpinBox()
        self.steps.setRange(1, 2000)
        self.steps.setValue(30)
        self.amount = self.value("1", "mm")
        self.form.add("Steps", self.steps)
        self.form.add("Step size", self.amount)
        self.form.set_visible(self.amount, False)

        def counted(on: bool) -> None:
            self.form.set_visible(self.amount, on)
            self.form.set_visible(self.steps, not on)
        self.by_amount.toggled.connect(counted)
        self.form.add("Pause (s)", self.delay)
        self.collisions = QtWidgets.QCheckBox("Stop at a collision")
        self.collisions.setToolTip("Stop where parts run into each other")
        self.form.add("", self.collisions)
        ok = self.buttons.button(QtWidgets.QDialogButtonBox.Ok)
        ok.setEnabled(False)
        ok.setToolTip("Leave it where the drive stopped")
        ok.setText("Keep position")
        self.buttons.button(QtWidgets.QDialogButtonBox.Cancel).setText(
            "Put it back")
        self._ok_button = ok
        self.layout().setSizeConstraint(QtWidgets.QLayout.SetFixedSize)
        self.steps_done: List[asmtools.DriveStep] = []
        self.which.currentIndexChanged.connect(lambda _i: self._kind())
        self._kind()

    def _held(self):
        from .asm5_ui import _driven_by
        data = self.which.currentData()
        if data is None:
            return None, None
        cid = _driven_by(self.doc, data)
        return cid, cid if isinstance(cid, asmtools.Inside) else \
            self.doc.constraint(cid)

    def _kind(self) -> None:
        """Another constraint: from what it is now, and ten further."""
        self._put_back()
        try:
            c = self._held()[1]
        except ValueError:
            c = None
        unit = constraints3d.unit_of(c.kind) if c is not None else "mm"
        for box in (self.start, self.end, self.amount):
            box.set_unit(unit)
        try:
            now = evaluate(c.offset or "0", {
                p.name: p.value for p in self.doc.params}) \
                if c is not None else 0.0
        except Exception:                                # noqa: BLE001
            now = 0.0
        if getattr(c, "loose", False):
            # a joint that is free: from where it stands
            stands = asmtools.present_value(self.doc, c)
            now = now if stands is None else round(stands, 4) + 0.0
        self.start.setText("%.6g" % now)
        self.end.setText("%.6g" % (now + 10.0))
        self._say_position(now)

    def _say_position(self, value: float) -> None:
        self.position.setText("%.3f %s" % (value, self.start.unit))
        a, b = _num(self.start), _num(self.end, 90.0)
        way = (value - a) / (b - a) if abs(b - a) > 1e-9 else 0.0
        self.slider.blockSignals(True)
        self.slider.setValue(round(1000 * max(0.0, min(1.0, way))))
        self.slider.blockSignals(False)

    def _slid(self, at: int) -> None:
        """The timeline dragged: to the step nearest there."""
        a, b = _num(self.start), _num(self.end, 90.0)
        self.step(0, value=a + (b - a) * at / 1000.0)

    # ------------------------------------------------ where things stand
    def _where(self) -> Dict[int, Any]:
        return {o.id: o.placement.copy() for o in self.doc.occurrences}

    @staticmethod
    def _same(a, b) -> bool:
        def told(d):
            return {k: (tuple(p.position), tuple(p.rotation))
                    for k, p in d.items()}
        return told(a) == told(b)

    def _put_back(self) -> bool:
        """Everything where it stood before the drive, unless something
        was placed or moved since: that is where things are now."""
        self.tools.stop()
        if self.at is None:
            self._stood = self._where()
            return False
        mine = self._same(self._where(), self._left)
        if mine:
            for o in self.doc.occurrences:
                if o.id in self._stood:
                    o.placement = self._stood[o.id].copy()
            self.tools.controller.show_components()
        else:
            self._stood = self._where()
        self.at = None
        self._ok_button.setEnabled(False)
        return mine

    def _shown(self, step) -> None:
        self.at = step.value
        self._left = self._where()
        self._say_position(step.value)
        self._ok_button.setEnabled(True)

    def step(self, way: int, to_end: bool = False,
             value: Optional[float] = None) -> None:
        """One increment on or back, all the way to an end, or to the step
        nearest a value."""
        try:
            at = self.at if value is None else value
            steps = self._steps(False)
            if at is None:
                k = 0
            else:
                k = min(range(len(steps)),
                        key=lambda i: abs(steps[i].value - at))
            k = (len(steps) - 1 if way > 0 else 0) if to_end else \
                max(0, min(len(steps) - 1, k + way))
            self.steps_done = [steps[k]]
            step = steps[k]
            for o in self.doc.occurrences:
                if o.id in step.placements:
                    o.placement = step.placements[o.id].copy()
            self.tools.controller.show_components()
            self._shown(step)
            self._report([step])
        except Exception as exc:                         # noqa: BLE001
            self.note.setText(str(exc)[:1].upper() + str(exc)[1:])

    def _round(self, c, *ends) -> bool:
        """An angle driven outside 0 to 180 has to be measured one way
        round: about the axis its faces turn about, for this drive."""
        ends = ends or (_num(self.start), _num(self.end, 90.0))
        if isinstance(c, asmtools.Inside) or c is None or c.kind != "angle" \
                or c.about or 0.0 <= min(ends) and max(ends) <= 180.0:
            return False
        c.about = asmtools.turn_axis(self.doc, c)
        if c.about is None:
            raise ValueError("past 180 the angle needs what it turns about: "
                             "edit %s and pick its axis" % c.name)
        return True

    def _ok(self) -> None:
        """Keep it where the drive stopped: the constraint's new value."""
        value = self.at
        if value is None or not self._put_back():
            self.accept()
            return
        try:
            self.doc.push_undo()
            c = self._held()[1]
            self._round(c, value)
            c.offset = "%.6g" % value
            self.doc.modified = True
            # a joint that is free goes there and stays free
            with asmtools.Pinned(c):
                self.tools.solved("%s set to %g." % (c.name, value))
        except Exception as exc:                         # noqa: BLE001
            self.note.setText(str(exc)[:1].upper() + str(exc)[1:])
            return
        self.accept()

    def done(self, result) -> None:
        self._put_back()
        super().done(result)

    def play(self, reverse: bool = False) -> None:
        try:
            self.result_value = self.apply(reverse)
        except Exception as exc:                         # noqa: BLE001
            self.note.setText(str(exc)[:1].upper() + str(exc)[1:])

    def count(self) -> int:
        """How many steps the increment makes of the way."""
        if not self.by_amount.isChecked():
            return self.steps.value()
        amount = abs(_num(self.amount, 1.0))
        if amount < 1e-9:
            raise ValueError("The increment has to be more than nothing.")
        way = abs(_num(self.end, 90.0) - _num(self.start))
        return max(1, min(2000, int(math.ceil(way / amount - 1e-9))))

    def _steps(self, reverse: bool) -> List[asmtools.DriveStep]:
        """The drive one way, worked out once from where things stood."""
        self.note.setText("")
        self._put_back()
        cid, c = self._held()
        if c is None:
            raise ValueError("Pick the constraint to drive.")
        a, b = _num(self.start), _num(self.end, 90.0)
        if reverse:
            a, b = b, a
        clash = self.collisions.isChecked()
        key = (self.which.currentData(), a, b, self.count(), clash,
               c.offset, tuple((k, tuple(p.position), tuple(p.rotation))
                               for k, p in self._stood.items()))
        if key not in self._ways:
            lent = self._round(c)
            try:
                self._ways = {key: asmtools.drive(
                    self.doc, cid, a, b, key[3], collisions=clash,
                    stop_at_clash=clash)}
            finally:
                if lent:
                    c.about = None
        return self._ways[key]

    def apply(self, reverse: bool = False):
        steps = self.steps_done = self._steps(reverse)
        shown = list(steps)
        if self.back.isChecked():
            shown += list(reversed(steps))[1:]
        self.tools.play(shown * self.times.value(),
                        40 + int(1000 * max(_num(self.delay), 0.0)),
                        stay=True, shown=self._shown)
        self._report(steps)
        return steps

    def _report(self, steps) -> None:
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
        # Position says where it is; the line is for what went wrong
        self.note.setText("" if said.startswith("Driven") else said)
