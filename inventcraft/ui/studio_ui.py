"""Studio: animations of the assembly, on a timeline.

An environment of its own, as Inventor Studio is: a ribbon tab with
Components, Fade, Constraints, Parameters and Camera, the Animation
Timeline along the bottom, and Render Animation.  The document is never
moved: what plays is only where the pictures are (see core/studio.py).

Each dialog does its work in ``apply()``, so a test or a script can fill
it in and apply it without clicking.
"""
from __future__ import annotations

import contextlib
import copy
import os
import tempfile
import time
from typing import Any, Dict, List, Optional, Tuple

from PySide6 import QtCore, QtGui, QtWidgets

from ..core import asmtools, explode, studio
from ..core.studio import (CAMERA, COMPONENT, CONSTANT, CONSTRAINT, EXPLODE,
                           FADE, PARAMETER, SMOOTH, Action, Animation, Player)
from . import icons
from .theme import C

ICONS = {CONSTRAINT: "st_constraint", PARAMETER: "st_parameter",
         COMPONENT: "st_component", FADE: "st_fade", EXPLODE: "st_explode",
         CAMERA: "st_camera"}
AXES = (("X", (1, 0, 0)), ("Y", (0, 1, 0)), ("Z", (0, 0, 1)),
        ("-X", (-1, 0, 0)), ("-Y", (0, -1, 0)), ("-Z", (0, 0, -1)))


def _view(state) -> Optional[Dict[str, Any]]:
    """The viewport's camera as an animation keeps one."""
    if not state:
        return None
    eye, at, up, scale, ortho = state
    return {"eye": list(eye), "at": list(at), "up": list(up),
            "scale": float(scale), "ortho": bool(ortho)}


def _number(text, fallback=None):
    try:
        return float(str(text).strip().replace(",", "."))
    except ValueError:
        return fallback


def _shown(value) -> str:
    return ("%.4f" % float(value)).rstrip("0").rstrip(".") or "0"


# --------------------------------------------------------------- timeline


class Timeline(QtWidgets.QWidget):
    """The actions as bars over time, a row for each thing that moves.

    A bar runs from a key to a key: drag the bar to move it, a key to
    change when it starts or ends.  A click on the ruler, or anywhere
    empty, goes to that time."""

    scrubbed = QtCore.Signal(float)
    picked = QtCore.Signal(int)
    changed = QtCore.Signal(int)            # an action moved by the mouse
    grabbed = QtCore.Signal()               # one is about to be
    edit_requested = QtCore.Signal(int)
    menu_requested = QtCore.Signal(int, QtCore.QPoint)
    next_requested = QtCore.Signal(int, float)  # after this one, to a time

    NAMES, RULER, ROW, KEY = 190, 26, 26, 5

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setMouseTracking(True)
        self.setFocusPolicy(QtCore.Qt.StrongFocus)
        self.animation: Optional[Animation] = None
        self.rows: List[Tuple[str, str, List[Action], str]] = []
        self.time = 0.0
        self.selected = 0
        self.scale = 0.0                    # pixels a second; 0 fits
        self.left = 0.0                     # seconds at the left edge
        self._drag: Optional[Tuple] = None
        self.setMinimumHeight(self.RULER + 3 * self.ROW)

    def show_animation(self, animation, rows) -> None:
        self.animation, self.rows = animation, rows
        if animation is None or animation.action(self.selected) is None:
            self.selected = 0
        self.setMinimumHeight(self.RULER + max(3, len(rows)) * self.ROW + 6)
        self.update()

    # -- where things are

    @property
    def per_second(self) -> float:
        length = self.animation.length if self.animation else 10.0
        fit = max(20, self.width() - self.NAMES - 24) / max(0.1, length)
        return max(fit, self.scale)

    def x_of(self, t: float) -> float:
        return self.NAMES + 10 + (t - self.left) * self.per_second

    def t_of(self, x: float) -> float:
        t = self.left + (x - self.NAMES - 10) / self.per_second
        length = self.animation.length if self.animation else 10.0
        return min(length, max(0.0, t))

    def bar(self, row: int, action: Action) -> QtCore.QRectF:
        a, b = self.x_of(action.start), self.x_of(action.end)
        return QtCore.QRectF(a, self.RULER + row * self.ROW + 5,
                             max(2.0, b - a), self.ROW - 10)

    def at(self, pos) -> Tuple[Optional[Action], str]:
        """The action under the mouse and which part of it: start, end or
        middle."""
        if pos.x() < self.NAMES:
            return None, ""
        row = int((pos.y() - self.RULER) // self.ROW)
        if not (pos.y() > self.RULER and 0 <= row < len(self.rows)):
            return None, ""
        found = (None, "")
        for action in self.rows[row][2]:
            r = self.bar(row, action)
            near = self.KEY + 3
            chosen = action.id == self.selected
            if abs(pos.x() - r.right()) <= near and (chosen or not found[0]):
                found = (action, "end")
            elif abs(pos.x() - r.left()) <= near and (
                    chosen or not found[0]):
                found = (action, "start")
            elif r.left() < pos.x() < r.right() and not found[0]:
                found = (action, "middle")
        return found

    def _step(self) -> float:
        """Seconds between marks: about 70 pixels apart, a round number."""
        for step in (0.1, 0.2, 0.5, 1, 2, 5, 10, 15, 30, 60, 120, 300, 600):
            if step * self.per_second >= 60:
                return step
        return 1200.0

    def snapped(self, t: float, but: int = 0, free: bool = False) -> float:
        """A time brought to a key, the marker or a tenth of a second."""
        if free:
            return round(t, 3)
        near = self._mark_near(t, but)
        return round(t, 1) if near is None else near

    def _mark_near(self, t: float, but: int = 0) -> Optional[float]:
        """The key, the marker or the end that a time is as good as on."""
        marks = [0.0, self.time, self.animation.length]
        for a in self.animation.actions:
            if a.id != but:
                marks += [a.start, a.end]
        near = min(marks, key=lambda m: abs(m - t))
        return near if abs(near - t) * self.per_second <= 6 else None

    # -- drawing

    def paintEvent(self, _event) -> None:               # noqa: N802
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.Antialiasing)
        w, h = self.width(), self.height()
        p.fillRect(self.rect(), QtGui.QColor(C.panel))
        lane = QtGui.QColor(C.panel_alt)
        for i in range(len(self.rows)):
            if i % 2 == 0:
                p.fillRect(0, self.RULER + i * self.ROW, w, self.ROW, lane)
        # the ruler
        p.fillRect(0, 0, w, self.RULER, QtGui.QColor(C.ribbon_tab))
        line = QtGui.QPen(QtGui.QColor(C.border))
        p.setClipRect(self.NAMES, 0, w - self.NAMES, h)
        step = self._step()
        length = self.animation.length if self.animation else 10.0
        i = int(self.left / step)
        while i * step <= length + 1e-6:
            x = self.x_of(i * step)
            p.setPen(line)
            p.drawLine(QtCore.QPointF(x, self.RULER - 7),
                       QtCore.QPointF(x, h))
            p.setPen(QtGui.QColor(C.text_dim))
            p.drawText(QtCore.QRectF(x - 30, 2, 60, self.RULER - 9),
                       QtCore.Qt.AlignCenter, _shown(i * step))
            i += 1
        # past the end
        end = self.x_of(length)
        if end < w:
            shade = QtGui.QColor(C.border)
            shade.setAlpha(70)
            p.fillRect(QtCore.QRectF(end, self.RULER, w - end, h), shade)
        for i, (_name, _icon, actions, unit) in enumerate(self.rows):
            for action in actions:
                self._draw_bar(p, i, action, unit)
        # the marker
        x = self.x_of(self.time)
        red = QtGui.QColor(C.error)
        p.setPen(QtGui.QPen(red, 1.4))
        p.drawLine(QtCore.QPointF(x, 8), QtCore.QPointF(x, h))
        p.setPen(QtCore.Qt.NoPen)
        p.setBrush(red)
        p.drawPolygon(QtGui.QPolygonF([
            QtCore.QPointF(x - 6, 4), QtCore.QPointF(x + 6, 4),
            QtCore.QPointF(x + 6, 11), QtCore.QPointF(x, 17),
            QtCore.QPointF(x - 6, 11)]))
        p.setClipping(False)
        # the names
        p.fillRect(0, self.RULER, self.NAMES, h, QtGui.QColor(C.panel))
        for i, (name, icon, actions, _u) in enumerate(self.rows):
            if i % 2 == 0:
                p.fillRect(0, self.RULER + i * self.ROW, self.NAMES,
                           self.ROW, lane)
            box = QtCore.QRect(8, self.RULER + i * self.ROW + 5, 16, 16)
            icons.icon(icon, 16).paint(p, box)
            mine = any(a.id == self.selected for a in actions)
            p.setPen(QtGui.QColor(C.text_bright if mine else C.text))
            room = QtCore.QRect(30, self.RULER + i * self.ROW,
                                self.NAMES - 36, self.ROW)
            p.drawText(room, QtCore.Qt.AlignVCenter | QtCore.Qt.AlignLeft,
                       p.fontMetrics().elidedText(
                           name, QtCore.Qt.ElideMiddle, room.width()))
        p.setPen(line)
        p.drawLine(self.NAMES, 0, self.NAMES, h)
        p.drawLine(0, self.RULER, w, self.RULER)
        if not self.rows:
            p.setPen(QtGui.QColor(C.text_dim))
            p.drawText(QtCore.QRect(self.NAMES, self.RULER, w - self.NAMES,
                                    h - self.RULER),
                       QtCore.Qt.AlignCenter,
                       "Nothing moves yet.  Constraints, Components, Fade or "
                       "Camera on the ribbon add an action.")

    def _draw_bar(self, p, row: int, action: Action, unit: str) -> None:
        r = self.bar(row, action)
        chosen = action.id == self.selected
        colour = QtGui.QColor(C.accent if chosen else C.accent_dark)
        body = QtGui.QColor(colour)
        body.setAlpha(150 if chosen else 90)
        p.setPen(QtCore.Qt.NoPen)
        p.setBrush(body)
        p.drawRoundedRect(r, 3, 3)
        p.setPen(QtGui.QPen(QtGui.QColor(C.panel), 1))
        p.setBrush(colour)
        k, y = self.KEY + (1 if chosen else 0), r.center().y()
        for x in (r.left(), r.right()):
            p.drawPolygon(QtGui.QPolygonF([
                QtCore.QPointF(x, y - k), QtCore.QPointF(x + k, y),
                QtCore.QPointF(x, y + k), QtCore.QPointF(x - k, y)]))
        text = self._says(action, unit)
        p.setPen(QtGui.QColor(C.text))
        room = r.adjusted(k + 3, 0, -k - 3, 0)
        if room.width() > 24:
            p.drawText(room, QtCore.Qt.AlignCenter,
                       p.fontMetrics().elidedText(
                           text, QtCore.Qt.ElideRight, int(room.width())))

    @staticmethod
    def _says(action: Action, unit: str) -> str:
        if action.kind == CAMERA:
            return "%s round" % _shown(action.turns) if action.turns else \
                "to view"
        mark = {"deg": "°", "%": "%", "mm": " mm"}.get(unit, "")
        begin = action.begin + mark + " " if action.begin != "" else ""
        return "%s→ %s%s" % (begin, action.finish, mark)

    # -- the mouse

    def mousePressEvent(self, event) -> None:           # noqa: N802
        if self.animation is None:
            return
        pos = event.position()
        action, part = self.at(pos)
        if pos.x() < self.NAMES:
            row = int((pos.y() - self.RULER) // self.ROW)
            if pos.y() > self.RULER and 0 <= row < len(self.rows):
                action, part = self.rows[row][2][0], ""
        self.selected = action.id if action is not None else 0
        self.picked.emit(self.selected)
        self.update()
        if event.button() != QtCore.Qt.LeftButton:
            return
        if action is None:
            if pos.x() >= self.NAMES:
                self._drag = ("time",)
                self.scrubbed.emit(self.t_of(pos.x()))
        elif part:
            self._drag = (part, action, pos.x(), action.start, action.end,
                          False)

    def mouseMoveEvent(self, event) -> None:            # noqa: N802
        pos = event.position()
        if self._drag is None:
            _a, part = self.at(pos)
            self.setCursor(
                QtCore.Qt.SizeHorCursor if part in ("start", "end") else
                QtCore.Qt.OpenHandCursor if part else QtCore.Qt.ArrowCursor)
            return
        if self._drag[0] == "time":
            self.scrubbed.emit(self.t_of(pos.x()))
            return
        part, action, x0, start, end, moved = self._drag
        if not moved:
            if abs(pos.x() - x0) < 3:
                return
            self.grabbed.emit()
            self._drag = (part, action, x0, start, end, True)
        by = (pos.x() - x0) / self.per_second
        free = bool(event.modifiers() & QtCore.Qt.ControlModifier)
        if part == "start":
            action.start = min(end, max(0.0, self.snapped(
                start + by, action.id, free)))
        elif part == "end":
            action.end = max(start, self.snapped(end + by, action.id, free))
        else:
            # either end catches on a key
            to = max(0.0, self.snapped(start + by, action.id, free))
            over = None if free else self._mark_near(end + by, action.id)
            if over is not None and self._mark_near(
                    start + by, action.id) is None:
                to = max(0.0, over - (end - start))
            action.start, action.end = to, to + (end - start)
        self.update()
        self.changed.emit(action.id)

    def mouseReleaseEvent(self, _event) -> None:        # noqa: N802
        self._drag = None

    def mouseDoubleClickEvent(self, event) -> None:     # noqa: N802
        pos = event.position()
        action, _part = self.at(pos)
        if action is not None:
            self._drag = None
            self.edit_requested.emit(action.id)
            return
        row = int((pos.y() - self.RULER) // self.ROW)
        if pos.x() >= self.NAMES and pos.y() > self.RULER \
                and 0 <= row < len(self.rows):
            # an empty spot on a row: the next move of the same thing,
            # done by then
            self._drag = None
            to = self.snapped(self.t_of(pos.x()))
            track = [a for a in self.rows[row][2] if a.end <= to]
            if track:
                self.next_requested.emit(track[-1].id, to)

    def contextMenuEvent(self, event) -> None:          # noqa: N802
        action, _part = self.at(QtCore.QPointF(event.pos()))
        if action is not None:
            self.menu_requested.emit(action.id, event.globalPos())

    def wheelEvent(self, event) -> None:                # noqa: N802
        if self.animation is None:
            return
        turn = event.angleDelta().y() / 120.0
        if event.modifiers() & QtCore.Qt.ControlModifier:
            x = event.position().x()
            t = self.t_of(x)
            self.scale = min(2000.0, self.per_second * 1.25 ** turn)
            self.left = t - (x - self.NAMES - 10) / self.per_second
        elif event.modifiers() & QtCore.Qt.ShiftModifier or \
                event.angleDelta().x():
            self.left -= (turn or event.angleDelta().x() / 120.0) * 60 \
                / self.per_second
        else:
            event.ignore()
            return
        self._keep_in()
        self.update()
        event.accept()

    def _keep_in(self) -> None:
        room = (self.width() - self.NAMES - 24) / self.per_second
        self.left = max(0.0, min(self.left, self.animation.length - room))

    def fit(self) -> None:
        self.scale, self.left = 0.0, 0.0
        self.update()


class TimelinePanel(QtWidgets.QWidget):
    """The Animation Timeline: its buttons, and the timeline under them."""

    def __init__(self, ui: "Studio") -> None:
        super().__init__()
        self.ui = ui
        box = QtWidgets.QVBoxLayout(self)
        box.setContentsMargins(4, 4, 4, 4)
        box.setSpacing(4)
        row = QtWidgets.QHBoxLayout()
        row.setSpacing(4)
        self.which = QtWidgets.QComboBox()
        self.which.setMinimumWidth(130)
        self.which.setToolTip("The animation shown")
        self.which.activated.connect(
            lambda _i: ui.show(self.which.currentData()))
        row.addWidget(self.which)
        row.addSpacing(8)

        def button(icon, tip, slot, checkable=False):
            b = QtWidgets.QToolButton()
            b.setIcon(icons.icon(icon, 18))
            b.setToolTip(tip)
            b.setAutoRaise(True)
            b.setCheckable(checkable)
            (b.toggled if checkable else b.clicked).connect(slot)
            row.addWidget(b)
            return b
        self.first = button("t_first", "Go to Start (Home)",
                            lambda: ui.go(0.0))
        self.play = button("t_play", "Play Animation (Space)",
                           lambda: ui.toggle())
        self.last = button("t_last", "Go to End (End)",
                           lambda: ui.go(ui.length))
        self.repeat = button("t_repeat", "Repeat", ui.set_repeat, True)
        row.addSpacing(8)
        self.time = QtWidgets.QDoubleSpinBox()
        self.length = QtWidgets.QDoubleSpinBox()
        for w, tip in ((self.time, "Where the animation is"),
                       (self.length, "How long the animation is")):
            w.setDecimals(2)
            w.setSingleStep(0.1)
            w.setRange(0.0, 3600.0)
            w.setSuffix(" s")
            w.setKeyboardTracking(False)
            w.setToolTip(tip)
        self.length.setMinimum(0.1)
        self.time.valueChanged.connect(lambda v: ui.go(v))
        self.length.valueChanged.connect(ui.set_length)
        row.addWidget(self.time)
        row.addWidget(QtWidgets.QLabel("of"))
        row.addWidget(self.length)
        row.addSpacing(8)
        self.fit = button("t_fit", "The whole animation across the window "
                          "(Ctrl and the wheel zoom)",
                          lambda: self.lanes.fit())
        self.note = QtWidgets.QLabel("")
        self.note.setProperty("hint", True)
        row.addWidget(self.note, 1)
        self.film = button("st_film", "Render Animation...",
                           lambda: ui.render_animation())
        box.addLayout(row)
        self.lanes = Timeline()
        self.lanes.scrubbed.connect(ui.go)
        self.lanes.picked.connect(lambda _i: None)
        self.lanes.grabbed.connect(ui.keep_undo)
        self.lanes.changed.connect(lambda _i: ui.edited())
        self.lanes.edit_requested.connect(ui.edit)
        self.lanes.next_requested.connect(ui.next_of)
        self.lanes.menu_requested.connect(self._menu)
        scroll = QtWidgets.QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QtWidgets.QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarAlwaysOff)
        scroll.setWidget(self.lanes)
        box.addWidget(scroll, 1)

    def _menu(self, action_id: int, where) -> None:
        self.menu(action_id).exec(where)

    def menu(self, action_id: int) -> QtWidgets.QMenu:
        menu = QtWidgets.QMenu(self)
        for text, icon, slot in (
                ("Edit...", "edit", self.ui.edit),
                ("Copy", "duplicate", self.ui.duplicate),
                ("Mirror", "mirror", self.ui.mirror),
                ("Delete", "delete", self.ui.delete)):
            act = menu.addAction(icons.icon(icon, 16), text)
            act.triggered.connect(
                lambda _c=False, f=slot: f(action_id))
        return menu

    KEYS = (QtCore.Qt.Key_Space, QtCore.Qt.Key_Home, QtCore.Qt.Key_End,
            QtCore.Qt.Key_Left, QtCore.Qt.Key_Right, QtCore.Qt.Key_Delete)

    def event(self, event) -> bool:
        # Home and Delete are the window's own keys everywhere else
        if event.type() == QtCore.QEvent.ShortcutOverride \
                and event.key() in self.KEYS and not event.modifiers():
            event.accept()
            return True
        return super().event(event)

    def keyPressEvent(self, event) -> None:             # noqa: N802
        key = event.key()
        step = 1.0 / (self.ui.animation.fps if self.ui.animation else 30)
        if key == QtCore.Qt.Key_Space:
            self.ui.toggle()
        elif key == QtCore.Qt.Key_Home:
            self.ui.go(0.0)
        elif key == QtCore.Qt.Key_End:
            self.ui.go(self.ui.length)
        elif key in (QtCore.Qt.Key_Left, QtCore.Qt.Key_Right):
            self.ui.go(self.ui.time + (
                step if key == QtCore.Qt.Key_Right else -step))
        elif key in (QtCore.Qt.Key_Delete, QtCore.Qt.Key_Backspace) \
                and self.lanes.selected:
            self.ui.delete(self.lanes.selected)
        else:
            super().keyPressEvent(event)

    def sync(self) -> None:
        ui = self.ui
        animation = ui.animation
        with QtCore.QSignalBlocker(self.which):
            self.which.clear()
            for a in studio.animations(ui.doc):
                self.which.addItem(a.name, a.name)
            if animation is not None:
                self.which.setCurrentIndex(self.which.findData(
                    animation.name))
        with QtCore.QSignalBlocker(self.length):
            self.length.setValue(ui.length)
        with QtCore.QSignalBlocker(self.repeat):
            self.repeat.setChecked(bool(animation and animation.repeat))
        rows = []
        for _key, track in (animation.tracks() if animation else ()):
            rows.append((studio.label(ui.doc, track[0]),
                         ICONS[track[0].kind], track,
                         studio.unit(ui.doc, track[0])))
        self.lanes.show_animation(animation, rows)
        self.sync_time()
        said = studio.check(ui.doc, animation) if animation else []
        self.note.setText(said[0][:1].upper() + said[0][1:] if said else "")
        self.note.setToolTip("\n".join(said))

    def sync_time(self) -> None:
        with QtCore.QSignalBlocker(self.time):
            self.time.setMaximum(self.ui.length)
            self.time.setValue(self.ui.time)
        self.lanes.time = self.ui.time
        self.lanes.update()
        self.play.setIcon(icons.icon(
            "t_pause" if self.ui.playing else "t_play", 18))


# ---------------------------------------------------------------- dialogs


class ActionDialog(QtWidgets.QDialog):
    """Animate something: Inventor's Animate dialogs, one for each kind.
    What, from and to, when, and how it gathers speed."""

    TITLES = {CONSTRAINT: "Animate Constraints",
              PARAMETER: "Animate Parameters",
              COMPONENT: "Animate Components", FADE: "Animate Fade",
              EXPLODE: "Animate Exploded View", CAMERA: "Animate Camera"}

    def __init__(self, ui: "Studio", kind: str = CONSTRAINT,
                 action: Optional[Action] = None, target: Any = None,
                 ends: Optional[float] = None, fresh: bool = True) -> None:
        super().__init__(ui.host)
        self.ui, self.kind = ui, action.kind if action else kind
        # the one being edited; None makes a new one
        self.editing = action if action is not None and not fresh else None
        self.setWindowTitle(self.TITLES[self.kind])
        self.setWindowIcon(icons.icon(ICONS[self.kind], 24))
        self._ready = False
        layout = QtWidgets.QVBoxLayout(self)
        self.tabs = QtWidgets.QTabWidget()
        layout.addWidget(self.tabs)
        page = QtWidgets.QWidget()
        self.form = QtWidgets.QFormLayout(page)
        self.tabs.addTab(page, "Animate")
        self._what(action, target)
        self._how(action)
        self._when(action, ends)
        speed = QtWidgets.QWidget()
        box = QtWidgets.QVBoxLayout(speed)
        self.smooth = QtWidgets.QRadioButton("Smooth start and stop")
        self.constant = QtWidgets.QRadioButton("Constant speed")
        for w in (self.smooth, self.constant):
            box.addWidget(w)
            w.toggled.connect(self._changed)
        box.addStretch(1)
        (self.constant if action and action.speed == CONSTANT
         else self.smooth).setChecked(True)
        self.tabs.addTab(speed, "Acceleration")
        self.note = QtWidgets.QLabel("")
        self.note.setWordWrap(True)
        self.note.setProperty("hint", True)
        layout.addWidget(self.note)
        B = QtWidgets.QDialogButtonBox
        self.buttons = B(B.Ok | B.Cancel | B.Apply)
        self.buttons.accepted.connect(self._ok)
        self.buttons.rejected.connect(self.reject)
        self.buttons.button(B.Apply).setToolTip("Add it and go on to the "
                                                "next move of the same thing")
        self.buttons.button(B.Apply).clicked.connect(self._again)
        self.buttons.button(B.Apply).setVisible(self.editing is None)
        layout.addWidget(self.buttons)
        self.setMinimumWidth(340)
        self._ready = True
        self._changed()

    @property
    def doc(self):
        return self.ui.doc

    # -- the fields

    def _line(self, label: str, text: str, tip: str = ""):
        w = QtWidgets.QLineEdit(text)
        w.setToolTip(tip)
        w.textChanged.connect(self._changed)
        self.form.addRow(label, w)
        return w

    def _what(self, action, target) -> None:
        self.which = None
        self.components: List[int] = []
        if self.kind in (CONSTRAINT, PARAMETER, EXPLODE):
            self.which = QtWidgets.QComboBox()
            self.which.setSizeAdjustPolicy(
                QtWidgets.QComboBox.AdjustToMinimumContentsLengthWithIcon)
            self.which.setMinimumContentsLength(24)
            for name, key in self.ui.choices(self.kind):
                self.which.addItem(name, key)
            wanted = action.target if action else str(target or "")
            at = self.which.findData(wanted)
            if at < 0 and wanted:
                self.which.addItem(wanted, wanted)
                at = self.which.count() - 1
            self.which.setCurrentIndex(max(0, at))
            self.which.currentIndexChanged.connect(self._changed)
            self.form.addRow({CONSTRAINT: "Constraint",
                              PARAMETER: "Parameter",
                              EXPLODE: "Exploded view"}[self.kind],
                             self.which)
        elif self.kind in (COMPONENT, FADE):
            self.components = list(action.components if action else
                                   target or self.ui.selected())
            self.names = QtWidgets.QLabel("")
            self.names.setToolTip("Pick others in the window or the tree")
            self.form.addRow("Components", self.names)
            self._name_them()
            # what is picked while the dialog is open is what it is about
            self._seen = sorted(self.ui.selected())
            watch = QtCore.QTimer(self)
            watch.setInterval(150)
            watch.timeout.connect(self._watch)
            watch.start()

    def _name_them(self) -> None:
        self.names.setText(studio.label(self.doc, Action(
            kind=FADE, components=self.components)) if self.components
            else "Pick components")

    def _watch(self) -> None:
        now = sorted(self.ui.selected())
        if now != self._seen:
            self._seen = now
            if now:
                self.take(now)

    def take(self, ids) -> None:
        self.components = [int(i) for i in ids]
        self._name_them()
        self._changed()

    def _how(self, action) -> None:
        self.start_value = self.end_value = None
        self.view_to = copy.deepcopy(action.view_to) if action else None
        if self.kind == COMPONENT:
            self.motion = QtWidgets.QComboBox()
            self.motion.addItem("Distance", explode.MOVE)
            self.motion.addItem("Rotation", explode.TURN)
            self.axis = QtWidgets.QComboBox()
            for name, v in AXES:
                self.axis.addItem(name, v)
            self.about = QtWidgets.QComboBox()
            self.about.addItem("Middle of the component", "middle")
            self.about.addItem("Assembly origin", "origin")
            self._origin = None
            if action is not None:
                self.motion.setCurrentIndex(
                    self.motion.findData(action.motion))
                at = next((i for i, (_n, v) in enumerate(AXES) if max(
                    abs(a - b) for a, b in zip(v, action.direction))
                    < 1e-6), -1)
                if at < 0:
                    self.axis.addItem("As it is", tuple(action.direction))
                    at = self.axis.count() - 1
                self.axis.setCurrentIndex(at)
                if any(action.origin):
                    self._origin = list(action.origin)
                    self.about.insertItem(0, "As it is", "kept")
                    self.about.setCurrentIndex(0)
                else:
                    self.about.setCurrentIndex(1)
            for text, w in (("Move", self.motion), ("Along", self.axis),
                            ("About", self.about)):
                self.form.addRow(text, w)
                w.currentIndexChanged.connect(self._changed)
        if self.kind == CAMERA:
            self.to_view = QtWidgets.QRadioButton(
                "To the view as it is now")
            self.round = QtWidgets.QRadioButton("Turntable")
            self.turns = QtWidgets.QDoubleSpinBox()
            self.turns.setRange(-100.0, 100.0)
            self.turns.setDecimals(2)
            self.turns.setValue(action.turns if action and action.turns
                                else 1.0)
            self.turns.setSuffix(" turns")
            self.turns.valueChanged.connect(self._changed)
            if self.view_to is not None:
                self.to_view.setText("To the view kept")
            again = QtWidgets.QPushButton("Take View")
            again.setToolTip("Turn the model as you want it, then take it")
            again.clicked.connect(self.take_view)
            row = QtWidgets.QHBoxLayout()
            row.addWidget(self.to_view, 1)
            row.addWidget(again)
            self.form.addRow(row)
            row = QtWidgets.QHBoxLayout()
            row.addWidget(self.round, 1)
            row.addWidget(self.turns)
            self.form.addRow(row)
            views = QtWidgets.QButtonGroup(self)
            for w in (self.to_view, self.round):
                views.addButton(w)
            (self.round if action and action.turns else
             self.to_view).setChecked(True)
            for w in (self.to_view, self.round):
                w.toggled.connect(self._changed)
            return
        unit = "%" if self.kind in (FADE, EXPLODE) else ""
        self.previous = QtWidgets.QCheckBox("From previous")
        self.previous.setToolTip("Start from where the move before it ended, "
                                 "or from how it stands now")
        self.previous.setChecked(action is None or action.begin == "")
        self.start_value = QtWidgets.QLineEdit(action.begin if action else "")
        row = QtWidgets.QHBoxLayout()
        row.addWidget(self.start_value, 1)
        row.addWidget(self.previous)
        self.form.addRow("Start" + (" (%)" if unit else ""), row)
        self.previous.toggled.connect(self._changed)
        self.start_value.textEdited.connect(self._changed)
        self.end_value = self._line(
            "End" + (" (%)" if unit else ""), action.finish if action else
            {FADE: "0", EXPLODE: "100", COMPONENT: "50"}.get(self.kind, ""),
            "A number, or an expression of the assembly's parameters")

    def _when(self, action, ends) -> None:
        animation = self.ui.animation
        self.from_previous = QtWidgets.QRadioButton("From previous")
        self.specify = QtWidgets.QRadioButton("Specify")
        self.instant = QtWidgets.QRadioButton("Instant")
        row = QtWidgets.QHBoxLayout()
        times = QtWidgets.QButtonGroup(self)
        for w, tip in ((self.from_previous, "Starts when the move before it "
                        "on the same thing ends"),
                       (self.specify, "Starts and ends when you say"),
                       (self.instant, "There at once")):
            w.setToolTip(tip)
            times.addButton(w)
            row.addWidget(w)
        self.form.addRow("Time", row)
        self.start, self.duration, self.end = (
            QtWidgets.QDoubleSpinBox() for _ in range(3))
        for text, w in (("Start time", self.start),
                        ("Duration", self.duration), ("End time", self.end)):
            w.setRange(0.0, 3600.0)
            w.setDecimals(2)
            w.setSingleStep(0.1)
            w.setSuffix(" s")
            self.form.addRow(text, w)
        if self.editing is not None:
            self.specify.setChecked(True)
            begin, end = action.start, action.end
        else:
            self.from_previous.setChecked(True)
            begin = self.ui.time
            end = ends if ends is not None else begin + 3.0
        if self.editing is not None and end <= begin:
            self.instant.setChecked(True)
        self.start.setValue(begin)
        self.end.setValue(max(begin, end))
        self.duration.setValue(max(0.0, end - begin))
        self._ends = ends
        self._animation_length = animation.length if animation else 10.0
        self.start.valueChanged.connect(lambda _v: self._timed("start"))
        self.duration.valueChanged.connect(lambda _v: self._timed("length"))
        self.end.valueChanged.connect(lambda _v: self._timed("end"))
        for w in (self.from_previous, self.specify, self.instant):
            w.toggled.connect(self._changed)
        self._follow()

    def _timed(self, what: str) -> None:
        """One of start, duration and end changed: the others keep up."""
        with QtCore.QSignalBlocker(self.start), \
                QtCore.QSignalBlocker(self.duration), \
                QtCore.QSignalBlocker(self.end):
            if what == "end":
                if self.end.value() < self.start.value():
                    self.end.setValue(self.start.value())
                self.duration.setValue(self.end.value() - self.start.value())
            else:
                self.end.setValue(self.start.value() + self.duration.value())
        self._changed()

    def _follow(self) -> None:
        """From previous: the start is where the one before it ends."""
        if not self.from_previous.isChecked():
            return
        before = self._before()
        start = before.end if before is not None else (
            0.0 if self._ends is not None else self.ui.time)
        with QtCore.QSignalBlocker(self.start), \
                QtCore.QSignalBlocker(self.end), \
                QtCore.QSignalBlocker(self.duration):
            self.start.setValue(start)
            if self._ends is not None and self._ends > start:
                self.duration.setValue(self._ends - start)
            self.end.setValue(start + self.duration.value())

    def _before(self) -> Optional[Action]:
        """The last move already there of what is chosen."""
        animation = self.ui.animation
        if animation is None or not self._ready and self.kind == CAMERA \
                and not hasattr(self, "round"):
            return None
        key = self.action().key
        mine = [a for a in animation.actions if a.key == key
                and a is not self.editing]
        return max(mine, key=lambda a: a.end, default=None)

    # -- what they say

    def _middle(self, of=None) -> List[float]:
        from ..core import kernel
        if of is None:
            of = [self.doc.occurrence(i) for i in self.components]
        boxes = [kernel.bounding_box(o.placed()) for o in of
                 if o is not None and o.visible and o.placed() is not None]
        if not boxes:
            return [0.0, 0.0, 0.0]
        return [(min(b[k] for b in boxes) + max(b[k + 3] for b in boxes)) / 2
                for k in range(3)]

    def action(self) -> Action:
        a = Action(kind=self.kind,
                   start=self.start.value() if hasattr(self, "start") else 0,
                   end=self.end.value() if hasattr(self, "end") else 3.0)
        if getattr(self, "instant", None) and self.instant.isChecked():
            a.end = a.start
        if self.which is not None:
            a.target = str(self.which.currentData() or "")
        a.components = list(self.components)
        if self.start_value is not None:
            a.begin = "" if self.previous.isChecked() else \
                self.start_value.text().strip().replace(",", ".")
            a.finish = self.end_value.text().strip().replace(",", ".")
        if getattr(self, "constant", None) and self.constant.isChecked():
            a.speed = CONSTANT
        if self.kind == COMPONENT:
            a.motion = self.motion.currentData()
            a.direction = [float(v) for v in self.axis.currentData()]
            if a.motion == explode.TURN:
                about = self.about.currentData()
                a.origin = self._origin if about == "kept" else \
                    self._middle() if about == "middle" else [0.0, 0.0, 0.0]
        if self.kind == CAMERA:
            if self.round.isChecked():
                a.turns = self.turns.value()
                a.origin = self._middle(self.doc.active())
                a.direction = [float(v) for v in
                               self.ui.viewport.view_setup().top]
            else:
                a.view_to = self.view_to or _view(
                    self.ui.viewport.camera_state())
        return a

    def _why_not(self, a: Action) -> str:
        if self.which is not None and not a.target:
            return {CONSTRAINT: "This assembly has no constraint with a "
                                "value to animate.",
                    PARAMETER: "This assembly has no parameters of its own.",
                    EXPLODE: "This assembly has no exploded view."}[self.kind]
        if self.kind in (COMPONENT, FADE) and not a.components:
            return "Pick components in the window or the tree."
        if self.start_value is not None:
            for text in ([a.begin] if not self.previous.isChecked() else []
                         ) + [a.finish]:
                try:
                    studio.evaluate(text or "?", self.doc.params.scope())
                except studio.ExpressionError:
                    return "Say where it ends." if text == a.finish \
                        else "Say where it starts."
        return ""

    def _changed(self, *_a) -> None:
        if not self._ready:
            return
        if self.start_value is not None:
            self.start_value.setEnabled(not self.previous.isChecked())
        if self.kind == COMPONENT:
            self.about.setEnabled(self.motion.currentData() == explode.TURN)
        self.start.setEnabled(not self.from_previous.isChecked())
        for w in (self.duration, self.end):
            w.setEnabled(not self.instant.isChecked())
        self._follow()
        a = self.action()
        why = self._why_not(a)
        self.buttons.button(QtWidgets.QDialogButtonBox.Ok).setEnabled(not why)
        self.buttons.button(
            QtWidgets.QDialogButtonBox.Apply).setEnabled(not why)
        says = [why] if why else []
        if self.kind == CONSTRAINT and a.target:
            c = studio.constraint_of(self.doc, a.target)
            if c is not None:
                low, high = studio.limits(self.doc, c)
                unit = studio.unit(self.doc, a)
                says.append("Stands at %s %s%s." % (
                    c.offset or "0", unit,
                    "" if low is None and high is None else
                    ", limits %s to %s" % (
                        "any" if low is None else _shown(low),
                        "any" if high is None else _shown(high))))
        if not why:
            says += [w[:1].upper() + w[1:] + "." for w in studio.check(
                self.doc, Animation(actions=[a]))]
            self.ui.try_out(a, self.editing)
        self.note.setText("  ".join(says))

    # -- done

    def take_view(self) -> None:
        self.view_to = _view(self.ui.viewport.camera_state())
        self.to_view.setText("To the view taken")
        self.to_view.setChecked(True)
        self._changed()

    def apply(self) -> Action:
        a = self.action()
        why = self._why_not(a)
        if why:
            raise ValueError(why)
        return self.ui.put(a, self.editing)

    def _ok(self) -> None:
        try:
            self.apply()
        except ValueError as exc:
            self.note.setText(str(exc))
            return
        self.accept()

    def _again(self) -> None:
        try:
            made = self.apply()
        except ValueError as exc:
            self.note.setText(str(exc))
            return
        self._ends = None
        self.ui.go(made.end)
        self._changed()

    def done(self, result) -> None:                     # noqa: D102
        super().done(result)
        self.ui.try_out(None)


FILM_SIZES = (("1280 x 720", 1280, 720), ("1920 x 1080 (Full HD)", 1920, 1080),
              ("3840 x 2160 (4K)", 3840, 2160),
              ("1080 x 1080 (square)", 1080, 1080),
              ("1080 x 1920 (upright)", 1080, 1920))


class FilmDialog(QtWidgets.QDialog):
    """Render Animation: the timeline written out as a video, or as a
    picture for each frame."""

    def __init__(self, ui: "Studio") -> None:
        super().__init__(ui.host)
        self.ui = ui
        self.setWindowTitle("Render Animation")
        self.setWindowIcon(icons.icon("st_film", 24))
        self.setModal(True)
        self.stopped = False
        self.written = ""
        form = QtWidgets.QFormLayout()
        self.size = QtWidgets.QComboBox()
        for label, w, h in FILM_SIZES:
            self.size.addItem(label, (w, h))
        self.size.setCurrentIndex(1)
        self.fps = QtWidgets.QComboBox()
        for n in (24, 25, 30, 50, 60):
            self.fps.addItem("%d pictures a second" % n, n)
        self.fps.setCurrentIndex(max(0, self.fps.findData(
            ui.animation.fps if ui.animation else 30)))
        self.style_box = QtWidgets.QComboBox()
        self.style_box.addItem("Realistic: shadows, ray traced", "traced")
        self.style_box.addItem("Shaded, as in the window", "shaded")
        from .quick_scene import SCENES
        self.scene = QtWidgets.QComboBox()
        for key in ("current", *SCENES):
            self.scene.addItem(key.title(), key)
        self.scene.setCurrentIndex(1)
        self.floor = QtWidgets.QComboBox()
        for key in ("none", "matte", "polished"):
            self.floor.addItem(key.title(), key)
        self.floor.setCurrentIndex(1)
        self.reflections = QtWidgets.QCheckBox("Reflections")
        self.smooth = QtWidgets.QCheckBox("Smooth edges")
        self.smooth.setChecked(True)
        self.smooth.setToolTip("Drawn twice as large and brought down: "
                               "about three times as long")
        looks = QtWidgets.QHBoxLayout()
        looks.addWidget(self.smooth)
        looks.addWidget(self.reflections)
        looks.addStretch(1)
        self.begin = QtWidgets.QDoubleSpinBox()
        self.end = QtWidgets.QDoubleSpinBox()
        for w in (self.begin, self.end):
            w.setRange(0.0, ui.length)
            w.setSuffix(" s")
        self.end.setValue(ui.length)
        span = QtWidgets.QHBoxLayout()
        span.addWidget(self.begin, 1)
        span.addWidget(QtWidgets.QLabel("to"))
        span.addWidget(self.end, 1)
        self.format = QtWidgets.QComboBox()
        self.format.addItem("MP4 video", "mp4")
        self.format.addItem("PNG pictures, one a frame", "png")
        for text, w in (("Size", self.size), ("Speed", self.fps),
                        ("Style", self.style_box), ("Lighting", self.scene),
                        ("Ground", self.floor), ("", looks),
                        ("Time", span), ("Format", self.format)):
            form.addRow(text, w)
        self.bar = QtWidgets.QProgressBar()
        self.bar.setVisible(False)
        self.note = QtWidgets.QLabel("")
        self.note.setProperty("hint", True)
        self.go = QtWidgets.QPushButton("Render...")
        self.go.setDefault(True)
        self.go.clicked.connect(self._pressed)
        self.close_btn = QtWidgets.QPushButton("Close")
        self.close_btn.clicked.connect(self.reject)
        row = QtWidgets.QHBoxLayout()
        row.addWidget(self.note, 1)
        row.addWidget(self.go)
        row.addWidget(self.close_btn)
        layout = QtWidgets.QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(self.bar)
        layout.addLayout(row)
        self._working = False

    def times(self) -> List[float]:
        fps = int(self.fps.currentData())
        begin, end = self.begin.value(), self.end.value()
        n = max(1, int(round((end - begin) * fps)))
        return [min(end, begin + i / fps) for i in range(n + 1)]

    def _pressed(self) -> None:
        if self._working:
            self.stopped = True
            return
        doc = self.ui.doc
        base = os.path.dirname(getattr(doc, "path", "") or "") \
            or os.path.expanduser("~")
        name = "%s %s" % (os.path.splitext(os.path.basename(
            getattr(doc, "path", "") or "Assembly"))[0],
            self.ui.animation.name)
        kind = self.format.currentData()
        path, _f = QtWidgets.QFileDialog.getSaveFileName(
            self, "Render Animation", os.path.join(base, name + "." + kind),
            "MP4 video (*.mp4)" if kind == "mp4" else "PNG pictures (*.png)")
        if path:
            self.render(path)

    def render(self, path: str) -> int:
        """Write it; how many pictures it is.  0 when it was stopped."""
        w, h = self.size.currentData()
        times = self.times()
        self.stopped, self._working, self.written = False, True, ""
        self.go.setText("Stop")
        self.close_btn.setEnabled(False)
        self.bar.setRange(0, len(times))
        self.bar.setVisible(True)
        started = time.perf_counter()

        def progress(done: int) -> bool:
            self.bar.setValue(done)
            left = (time.perf_counter() - started) / done * (
                len(times) - done)
            self.note.setText("%d of %d, %s left" % (
                done, len(times), "%d s" % (left + 0.5) if left < 90
                else "%.0f min" % (left / 60.0)))
            QtWidgets.QApplication.processEvents()
            return not self.stopped

        try:
            n = self.ui.film(
                path, times, w, h, int(self.fps.currentData()),
                traced=self.style_box.currentData() == "traced",
                scene=self.scene.currentData(),
                floor=self.floor.currentData(),
                reflections=self.reflections.isChecked(),
                smooth=self.smooth.isChecked(), progress=progress)
        except (OSError, ValueError) as exc:
            self.note.setText("Could not write it: %s" % exc)
            n = 0
        else:
            if n:
                self.written = path
                self.note.setText("%s, %d pictures in %.0f s." % (
                    os.path.basename(path), n,
                    time.perf_counter() - started))
            else:
                self.note.setText("Stopped; nothing was kept.")
        finally:
            self._working = False
            self.go.setText("Render...")
            self.close_btn.setEnabled(True)
            self.bar.setVisible(False)
        return n

    def reject(self) -> None:
        if self._working:
            self.stopped = True
            return
        super().reject()


# ------------------------------------------------------------ environment


class Studio(QtCore.QObject):
    """The Studio environment, for the main window."""

    def __init__(self, host) -> None:
        super().__init__(host)
        self.host = host
        self.active = False
        self.time = 0.0
        self.name = ""
        self.playing = False
        self.panel: Optional[TimelinePanel] = None
        self.dock: Optional[QtWidgets.QDockWidget] = None
        self.dialog: Optional[QtWidgets.QDialog] = None
        self._player: Optional[Player] = None
        self._timer = QtCore.QTimer(self)
        self._timer.setInterval(16)
        self._timer.timeout.connect(self._tick)
        self._clock = QtCore.QElapsedTimer()
        self._from = 0.0
        self._home = None                   # the camera before any of it
        self._shapes: Dict[int, Any] = {}
        self._at: Dict[int, Tuple] = {}
        self._trial: Tuple[Optional[Action], Optional[Action]] = (None, None)
        # shown until there is one: kept once something is in it
        self._blank = Animation()
        self._entered = None
        self._syncing = False

    @property
    def controller(self):
        return self.host.assembly_ui

    @property
    def viewport(self):
        return self.host.viewport

    @property
    def doc(self):
        return self.host.assembly

    @property
    def animation(self) -> Optional[Animation]:
        doc = self.doc
        if doc is None:
            return None
        return studio.find(doc, self.name) or next(
            iter(studio.animations(doc)), self._blank)

    @property
    def length(self) -> float:
        return self.animation.length if self.animation else 10.0

    def selected(self) -> List[int]:
        return list(self.controller.selected_occurrences())

    def say(self, text: str) -> None:
        self.host.status_message.setStyleSheet("")
        self.host.status_message.setText(text)

    # -- in and out

    def enter(self) -> bool:
        if self.active:
            return True
        if self.doc is None:
            return False
        from . import main_window as mw
        if self.controller.explode.name:
            # the exploded view is one of the things to animate; the
            # assembly itself is what plays
            self.host.explode_panel.show("")
        self.active, self._entered = True, self.doc
        self.time, self._home, self._blank = 0.0, None, Animation()
        self.host.ribbon.set_tab_visible(mw.TAB_STUDIO, True)
        self.host.ribbon.show_tab(mw.TAB_STUDIO)
        self.show_timeline(True)
        # drawn afresh without the arrows and marks that would stay behind
        self.controller.show_components(keep_camera=True)
        return True

    def leave(self) -> None:
        """Finish Studio: everything where the assembly has it."""
        if not self.active:
            return
        from . import main_window as mw
        self.stop()
        if self.dialog is not None:
            self.dialog.close()
            self.dialog = None
        self.active = False
        if self._player is not None:
            self._player.close()
            self._player = None
        home, self._home = self._home, None
        if self.dock is not None:
            self.dock.hide()
        self.host.ribbon.set_tab_visible(mw.TAB_STUDIO, False)
        if self.doc is not None and self.doc is self._entered:
            self.host.ribbon.show_tab(mw.TAB_ASSEMBLE)
            self.controller.show_components(keep_camera=True)
            if home is not None:
                self.viewport.restore_camera(home)
        self._entered = None

    def show_timeline(self, on: Optional[bool] = None) -> None:
        if self.dock is None:
            self.panel = TimelinePanel(self)
            self.dock = QtWidgets.QDockWidget("Animation Timeline",
                                              self.host)
            self.dock.setObjectName("StudioDock")
            self.dock.setWidget(self.panel)
            self.host.addDockWidget(QtCore.Qt.BottomDockWidgetArea,
                                    self.dock)
            self.host.resizeDocks([self.dock], [210], QtCore.Qt.Vertical)
        self.dock.setVisible(not self.dock.isVisible() if on is None else on)
        if self.dock.isVisible():
            self.panel.setFocus()

    # -- the player

    def player(self) -> Optional[Player]:
        if self._player is None and self.animation is not None:
            animation = self.animation
            trial, instead = self._trial
            if trial is not None:
                animation = copy.copy(animation)
                animation.actions = [a for a in animation.actions
                                     if a is not instead] + [trial]
                animation.length = max(animation.length, trial.end)
            if self._home is None and any(a.kind == CAMERA
                                          for a in animation.actions):
                self._home = self.viewport.camera_state()
            self._player = Player(self.doc, animation, _view(self._home))
        return self._player

    def _forget(self) -> None:
        """What was worked out no longer holds."""
        if self._player is not None:
            # settled before anything else reads the assembly
            self._player.close()
        self._player = None

    # -- showing a moment

    def go(self, t: float) -> None:
        """Show the animation at a time."""
        if self.playing:
            self.stop()
        self._show(t)

    def _show(self, t: float) -> None:
        self.time = min(self.length, max(0.0, float(t)))
        player = self.player()
        if player is not None:
            self.present(player.at(self.time))
        if self.panel is not None:
            self.panel.sync_time()

    def present(self, moment) -> None:
        """The pictures put where a moment has them."""
        drawn = getattr(self.controller, "_drawn", None) or {}
        vp = self.viewport
        for oid, placement in moment.placements.items():
            if oid not in drawn:
                continue
            key = (tuple(placement.position), tuple(placement.rotation))
            if self._at.get(oid) != key:
                self._at[oid] = key
                vp.move_component(oid, placement.trsf().Multiplied(
                    drawn[oid].trsf().Inverted()))
            vp.fade_component(oid, moment.opacity.get(oid, 1.0))
        for oid in list(self._shapes):
            if oid not in moment.shapes:
                own = getattr(self.controller, "_drawn_shapes", {}).get(oid)
                if own is not None:
                    vp.swap_component(oid, own)
                del self._shapes[oid]
        for oid, shape in moment.shapes.items():
            if self._shapes.get(oid) is not shape and oid in drawn:
                vp.swap_component(oid, shape)
                self._shapes[oid] = shape
        if moment.camera is not None:
            c = moment.camera
            vp.finish_animation()
            vp._set_camera(c["eye"], c["at"], c["up"], c["scale"])
            with contextlib.suppress(Exception):
                vp.view.ZFitAll()
            vp.request_frame()

    def play(self) -> None:
        if self.animation is None or not self.active:
            return
        if self.time >= self.length - 1e-6:
            self.time = 0.0
        self.playing = True
        self._from = self.time
        self._clock.restart()
        self._timer.start()
        self.panel.sync_time()

    def stop(self) -> None:
        self._timer.stop()
        if self.playing:
            self.playing = False
            if self.panel is not None:
                self.panel.sync_time()

    def toggle(self) -> None:
        self.stop() if self.playing else self.play()

    def _tick(self) -> None:
        t = self._from + self._clock.elapsed() / 1000.0
        if t >= self.length:
            if self.animation is not None and self.animation.repeat:
                self._from, t = 0.0, 0.0
                self._clock.restart()
            else:
                self._timer.stop()
                self.playing = False
                t = self.length
        self._show(t)

    # -- keeping up

    def redrawn(self) -> None:
        """The components were just drawn afresh, where the assembly has
        them: an undo, a constraint edited."""
        if not self.active or self._syncing:
            return
        self._shapes, self._at = {}, {}
        self.viewport.clear_overlay()
        self.sync()

    def sync(self) -> None:
        self._syncing = True
        try:
            self._forget()
            if self.panel is not None:
                self.panel.sync()
            self._show(self.time)
        finally:
            self._syncing = False

    def edited(self) -> None:
        """An action changed: worked out again, shown where it is."""
        animation = self.animation
        if animation is not None:
            animation.length = max(animation.length, animation.last)
        self.doc.modified = True
        self.sync()
        self.host._update_title()

    def keep_undo(self) -> None:
        self.doc.push_undo()

    # -- animations

    def show(self, name: str) -> None:
        self.stop()
        self.name, self.time = name, 0.0
        self.sync()

    def new(self) -> Animation:
        self.keep_undo()
        made = studio.new_animation(self.doc)
        self.show(made.name)
        return made

    def rename(self, name: str = "") -> bool:
        animation = self.animation
        if animation is None:
            return False
        if not name:
            name, ok = QtWidgets.QInputDialog.getText(
                self.host, "Rename Animation", "Name", text=animation.name)
            if not ok:
                return False
        name = name.strip()
        held = studio.find(self.doc, name)
        if not name or held not in (None, animation):
            self.say("There is already an animation %s." % name if name
                     else "An animation needs a name.")
            return False
        self.keep_undo()
        animation.name = self.name = name
        self.edited()
        return True

    def delete_animation(self) -> None:
        animation = self.animation
        if animation is None:
            return
        if animation is self._blank:
            return
        self.keep_undo()
        self.doc.animations.remove(animation)
        self.doc.modified = True
        self.show("")

    def set_length(self, seconds: float) -> None:
        animation = self.animation
        if animation is None or abs(animation.length - seconds) < 1e-9:
            return
        self.keep_undo()
        # never shorter than what is in it
        animation.length = max(0.1, float(seconds), animation.last)
        self.edited()

    def set_repeat(self, on: bool) -> None:
        if self.animation is not None:
            self.animation.repeat = bool(on)
            self.doc.modified = True

    # -- actions

    def choices(self, kind: str) -> List[Tuple[str, str]]:
        """What can be animated: (name, target) for constraints,
        parameters and exploded views."""
        doc = self.doc
        if kind == PARAMETER:
            return [(p.name, p.name) for p in doc.params]
        if kind == EXPLODE:
            return [(v.name, v.name) for v in explode.views_of(doc)]
        out = []
        driven = {m.driven for m in doc.motions if m.driven}
        for c in doc.constraints:
            if not c.suppressed and c.id not in driven:
                out.append((c.name, str(c.id)))
        # what is there to be moved first: limits, joints, a name given
        out.sort(key=lambda e: self._rank(int(e[1])))
        for o in doc.active():
            path = doc.component_path(o)
            if not path or not path.lower().endswith(".icasm"):
                continue
            sub = doc.library.sub_assembly(path, o.model_state)
            out += [("%s / %s" % (o.label, c.name), "%d/%s" % (o.id, c.name))
                    for c in getattr(sub, "constraints", ())
                    if not c.suppressed]
        return out

    def _rank(self, constraint_id: int) -> int:
        c = self.doc.constraint(constraint_id)
        if c.low or c.high:
            return 0
        if any(m.driver == c.id for m in self.doc.motions):
            return 1
        return 2 if c.name.rstrip("0123456789").lower() not in (
            "mate", "flush", "angle", "tangent", "insert", "parallel",
            "symmetry") else 3

    def animate(self, kind: str, target: Any = None,
                ends: Optional[float] = None) -> Optional[ActionDialog]:
        """Open the dialog to add an action."""
        if not self.enter():
            return None
        self.stop()
        return self._open(ActionDialog(self, kind, target=target, ends=ends))

    def edit(self, action_id: int) -> Optional[ActionDialog]:
        action = self.animation.action(action_id) if self.animation else None
        if action is None:
            return None
        self.stop()
        return self._open(ActionDialog(self, action=action, fresh=False))

    def next_of(self, action_id: int, ends: float):
        """The next move of what an action moves, done by ``ends``."""
        a = self.animation.action(action_id)
        if a is None:
            return None
        like = Action.from_dict(a.to_dict())
        like.begin, like.view_from = "", None
        if a.kind == CAMERA:
            like.view_to = None
        return self._open(ActionDialog(self, action=like, ends=ends))

    def _open(self, dialog):
        if self.dialog is not None:
            self.dialog.close()
        self.dialog = dialog
        dialog.show()
        return dialog

    def try_out(self, action: Optional[Action],
                instead: Optional[Action] = None) -> None:
        """Show how an action being filled in would end, before it is
        added; None goes back to how it is."""
        if not self.active or self.playing:
            return
        self._forget()
        self._trial = (action, instead)
        if action is not None and action.kind == CAMERA and \
                not action.turns:
            return                          # the view is being chosen
        player = self.player()
        if player is not None:
            self.present(player.at(action.end if action else self.time))

    def put(self, action: Action, instead: Optional[Action] = None) -> Action:
        self._trial = (None, None)
        self.keep_undo()
        animation = self.animation
        if animation is self._blank:
            self.doc.animations.append(animation)
            self._blank = Animation()
        if instead in animation.actions:
            action.id = instead.id
            animation.actions[animation.actions.index(instead)] = action
            animation.length = max(animation.length, action.end)
        else:
            animation.add(action)
        if self.panel is not None:
            self.panel.lanes.selected = action.id
        self.edited()
        return action

    def duplicate(self, action_id: int) -> Action:
        """The same again, after everything else on its row."""
        animation = self.animation
        a = animation.action(action_id)
        last = max(x.end for x in animation.actions if x.key == a.key)
        twin = Action.from_dict(a.to_dict())
        twin.start, twin.end = last, last + a.length
        return self.put(twin)

    def mirror(self, action_id: int) -> Action:
        """Back the way it came, straight after it."""
        animation = self.animation
        a = animation.action(action_id)
        player = Player(self.doc, animation, _view(
            self._home or self.viewport.camera_state()))
        try:
            twin = Action.from_dict(a.to_dict())
            twin.start, twin.end = a.end, a.end + a.length
            if a.kind == CAMERA:
                twin.turns = -a.turns
                if not a.turns:
                    twin.view_from, twin.view_to = a.view_to, \
                        a.view_from or player.at(a.start).camera
            else:
                key = a.key
                track = next(t for k, t in player._tracks if k == key)
                twin.begin = ""
                twin.finish = a.begin if a.begin != "" else _shown(
                    player._value(key, track, a.start))
        finally:
            player.close()
        return self.put(twin)

    def delete(self, action_id: int) -> None:
        animation = self.animation
        if animation is None or animation.action(action_id) is None:
            return
        self.keep_undo()
        animation.remove(action_id)
        self.edited()

    # -- pictures

    def render_image(self) -> None:
        self.stop()
        self.host.render_picture()

    def render_animation(self) -> Optional[FilmDialog]:
        self.stop()
        if self.animation is None or not self.animation.actions:
            self.say("Nothing moves yet: add an action first.")
            return None
        return self._open(FilmDialog(self))

    def film(self, path: str, times: List[float], width: int, height: int,
             fps: int = 30, traced: bool = True, scene: str = "studio",
             floor: str = "matte", reflections: bool = False,
             smooth: bool = True, progress=None) -> int:
        """The animation at these times written to a video, or to numbered
        pictures when ``path`` is a PNG; how many, 0 when ``progress`` said
        to stop."""
        from .quick_scene import scene as lit
        from .video import VideoWriter
        vp = self.viewport
        player = self.player()
        width, height = int(width) // 2 * 2, int(height) // 2 * 2
        pictures = path.lower().endswith(".png")
        camera, back = vp.camera_state(), self.time
        writer = None
        count, kept = 0, False
        made: List[str] = []
        vp.select_components([])
        # nothing drawn in the window meanwhile: it would take as long again
        vp._frame_pending = True
        many = 2 if smooth and max(width, height) <= 2200 else 1
        try:
            with tempfile.TemporaryDirectory() as tmp:
                shot = os.path.join(tmp, "frame.bmp")
                self.present(player.at(times[0]))
                with lit(vp, scene, floor, 0, 0), vp.stage(
                        traced, True, reflections,
                        edges=not traced) as shoot:
                    for t in times:
                        self.present(player.at(t))
                        if not shoot(shot, width * many, height * many):
                            raise ValueError("the graphics card could not "
                                             "draw a picture this size")
                        image = QtGui.QImage(shot)
                        if many > 1:
                            image = image.scaled(
                                width, height,
                                QtCore.Qt.IgnoreAspectRatio,
                                QtCore.Qt.SmoothTransformation)
                        if pictures:
                            name = "%s %04d.png" % (
                                os.path.splitext(path)[0], count + 1)
                            if not image.save(name):
                                raise OSError("cannot write %s" % name)
                            made.append(name)
                        else:
                            if writer is None:
                                writer = VideoWriter(path, width, height,
                                                     fps)
                            writer.add(image)
                        count += 1
                        if progress is not None and not progress(count):
                            return 0
            kept = True
            return count
        finally:
            if writer is not None:
                if kept:
                    writer.close()
                else:
                    with contextlib.suppress(ValueError):
                        writer.close()
                    made.append(path)
            if not kept:
                for name in made:
                    with contextlib.suppress(OSError):
                        os.remove(name)
            vp._frame_pending = False
            vp.restore_camera(camera)
            self._show(back)
