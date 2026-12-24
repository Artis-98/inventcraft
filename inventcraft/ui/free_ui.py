"""Free Mode: press one button and the assembly is let go.

Everything that is not grounded falls the way gravity points, held only by
its own constraints, and any part can be taken hold of and pulled about.
Stop puts every part back; the model is only changed by Keep.
"""
from __future__ import annotations

import math
import threading
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
from PySide6 import QtCore, QtGui, QtWidgets

from ..core import asmtools
from ..core import constraints3d as c3
from ..simulation import live as core
from ..simulation import motion as mo
from ..simulation.study import StudyError
from . import icons
from .theme import C

TICK = 16                               # ms between two pictures
AXES = [(1, 0, 0), (-1, 0, 0), (0, 1, 0), (0, -1, 0), (0, 0, 1), (0, 0, -1)]
NAMES = ["+X", "\u2212X", "+Y", "\u2212Y", "+Z", "\u2212Z"]
READY = "Grab any part and pull it. The other mouse buttons turn the view."
SLOW = "Slow motion: there is a lot to work out. " + READY


def nearest_axis(way) -> Tuple[int, int, int]:
    """The model axis that points most the same way."""
    return max(AXES, key=lambda a: float(np.dot(a, way)))


class FreeBar(QtWidgets.QFrame):
    """All there is to press, over the view."""

    def __init__(self, go: "Free") -> None:
        super().__init__()
        self.go = go
        self.setObjectName("FreeBar")
        self.setStyleSheet(
            "#FreeBar { background: %s; border-bottom: 1px solid %s; }"
            "#FreeBar QToolButton { padding: 5px 10px; }"
            "#FreeBar QToolButton:checked { background: %s; color: %s; "
            "font-weight: bold; border: 1px solid %s; border-radius: 4px; }"
            % (C.panel, C.border, C.accent, C.on_accent, C.accent_dark))
        row = QtWidgets.QHBoxLayout(self)
        row.setContentsMargins(10, 6, 10, 6)
        row.setSpacing(6)

        self.stop = QtWidgets.QPushButton("Stop")
        self.stop.setIcon(icons.icon("cancel", 16))
        self.stop.setMinimumSize(90, 32)
        self.stop.setToolTip("End Free Mode and put every part back (Esc)")
        self.stop.clicked.connect(lambda: go.leave())
        row.addWidget(self.stop)
        self.keep = QtWidgets.QPushButton("Keep It Like This")
        self.keep.setMinimumHeight(32)
        self.keep.setToolTip("End Free Mode and leave the parts where they "
                             "are now. Undo takes it back")
        self.keep.clicked.connect(lambda: go.keep())
        row.addWidget(self.keep)
        row.addSpacing(14)

        row.addWidget(QtWidgets.QLabel("Gravity"))
        self.arrows: Dict[str, QtWidgets.QToolButton] = {}
        group = QtWidgets.QButtonGroup(self)
        group.setExclusive(True)
        for key, sign, tip in (
                ("left", "\u2190", "Everything falls to the left"),
                ("up", "\u2191", "Everything falls upwards"),
                ("down", "\u2193", "Everything falls down"),
                ("right", "\u2192", "Everything falls to the right"),
                ("off", "Off", "No gravity: parts float")):
            b = QtWidgets.QToolButton()
            b.setText(sign)
            b.setCheckable(True)
            b.setMinimumSize(34, 32)
            b.setToolTip(tip + ("" if key == "off" else
                                ", as you see it on the screen"))
            b.clicked.connect(lambda _c=False, k=key: go.set_gravity(k))
            group.addButton(b)
            self.arrows[key] = b
            row.addWidget(b)
        row.addSpacing(14)

        self.touch = QtWidgets.QCheckBox("Parts bump into each other")
        self.touch.setToolTip("On: parts stop at each other. Off: they pass "
                              "through each other, which is quicker")
        self.touch.toggled.connect(go.set_touch)
        row.addWidget(self.touch)
        self.floor = QtWidgets.QCheckBox("Floor")
        self.floor.setToolTip("A floor under the assembly, so that loose "
                              "parts do not fall away")
        self.floor.toggled.connect(go.set_floor)
        row.addWidget(self.floor)
        row.addSpacing(14)
        self.said = QtWidgets.QLabel("")
        self.said.setWordWrap(True)
        row.addWidget(self.said, 1)
        self.hide()


class Free(QtCore.QObject):
    """Kept with the simulations, and left as they are when the document
    or the model changes."""

    came = QtCore.Signal(object)

    def __init__(self, host) -> None:
        super().__init__(host)
        self.host = host
        self.active = False
        self.dialog = None
        self.live: Optional[core.Live] = None
        self.bar: Optional[FreeBar] = None
        self.down = np.array((0.0, 0.0, -1.0))
        self.let_go: List[int] = []
        self.held: Optional[int] = None     # the body in the hand
        self._doc = None
        self._at: Dict[int, Any] = {}       # where the parts are shown
        self._pose = None
        self._note = ""
        self._run = 0
        self._clock = QtCore.QTimer(self)
        self._clock.setInterval(TICK)
        self._clock.setTimerType(QtCore.Qt.PreciseTimer)
        self._clock.timeout.connect(self._tick)
        self.came.connect(self._came)

    @property
    def viewport(self):
        return self.host.viewport

    # -- in and out

    def toggle(self) -> None:
        if self.active:
            self.leave()
        else:
            self.enter()

    def _sorry(self, text: str) -> bool:
        QtWidgets.QMessageBox.information(self.host, "Free Mode", text)
        self._sync()
        return False

    def enter(self) -> bool:
        if self.active:
            return True
        doc = self.host.active_document
        if doc is None or not hasattr(doc, "occurrences"):
            return self._sorry("Free Mode is for assemblies: it lets the "
                               "parts go and they fall. Put this part in an "
                               "assembly first.")
        for other in self.host.simulations:
            if other is not self:
                other.leave()
        self.host.toggle_component_tool(None)
        QtWidgets.QApplication.setOverrideCursor(QtCore.Qt.WaitCursor)
        try:
            self.down = np.array(self._screen("down"), float)
            study = mo.MotionStudy(down=tuple(self.down))
            some, holding = mo.can_move(doc, study)
            self.let_go = []
            if not some:
                # an angle is what holds a mechanism that could turn
                self.let_go = [i for i in holding if getattr(
                    doc.constraint(i), "kind", "") in (
                        c3.ANGLE,) + c3.VALUED]
                if not self.let_go:
                    return self._stuck(doc, holding)
            loose = self._loose(doc)
            self.live = core.start(doc, self.let_go, self.down, False, loose)
        except StudyError as exc:
            return self._sorry(str(exc)[:1].upper() + str(exc)[1:] + ".")
        except Exception as exc:                        # noqa: BLE001
            return self._sorry("Free Mode could not start: %s" % exc)
        finally:
            QtWidgets.QApplication.restoreOverrideCursor()
        self.active, self._doc = True, doc
        self._at, self._pose, self.held = {}, None, None
        self._note = ""
        if self.let_go:
            self._note = "Let go of %s so that it can move. " % ", ".join(
                doc.constraint(i).name for i in self.let_go)
        bar = self._make_bar()
        for box, on in ((bar.touch, False), (bar.floor, loose)):
            box.blockSignals(True)
            box.setChecked(on)
            box.blockSignals(False)
        bar.arrows["down"].setChecked(True)
        bar.said.setText("Getting ready\u2026")
        bar.show()
        self.viewport.installEventFilter(self)
        self.viewport.setCursor(QtCore.Qt.OpenHandCursor)
        self._run += 1
        run, live = self._run, self.live

        def work() -> None:
            try:
                live.connect()
                self.came.emit((run, None))
            except Exception as exc:                    # noqa: BLE001
                self.came.emit((run, exc))
        threading.Thread(target=work, daemon=True).start()
        self._sync()
        return True

    def _stuck(self, doc, holding: List[int]) -> bool:
        if not any(not o.grounded for o in doc.active()):
            return self._sorry("Every part is grounded, so nothing can "
                               "fall. Right-click a part and take Grounded "
                               "off.")
        names = [doc.constraint(i).name for i in holding[:3]
                 if doc.constraint(i) is not None]
        return self._sorry(
            "The constraints hold every part still, so nothing can fall."
            + ("\n\nSuppress %s and try again." % " or ".join(names)
               if names else ""))

    def _loose(self, doc) -> bool:
        """Whether some part has nothing at all to hang on: it would fall
        out of sight, so there is a floor."""
        head = mo._together(doc)
        tied: Dict[int, set] = {}
        for c in doc.constraints:
            if c.suppressed:
                continue
            a, b = (head.get(r.occurrence, 0) for r in (c.a, c.b))
            tied.setdefault(a, set()).add(b)
            tied.setdefault(b, set()).add(a)
        seen = {0} | {head[o.id] for o in doc.active()
                      if o.grounded and o.id in head}
        todo = list(seen)
        while todo:
            for n in tied.get(todo.pop(), ()):
                if n not in seen:
                    seen.add(n)
                    todo.append(n)
        return any(h not in seen for h in head.values())

    def _make_bar(self) -> FreeBar:
        if self.bar is not None:
            self.bar.deleteLater()
        self.bar = FreeBar(self)
        layout = self.host.stack.parentWidget().layout()
        layout.insertWidget(layout.indexOf(self.host.stack), self.bar, 0)
        return self.bar

    def _came(self, got) -> None:
        run, exc = got
        if run != self._run or not self.active:
            return
        if exc is not None:
            self.leave()
            self._sorry("Free Mode could not start: %s" % exc)
            return
        self.bar.said.setText(self._note + READY)
        self._clock.start()

    def leave(self) -> None:
        """Stop, and every part back where the model has it."""
        if not self.active:
            return
        self._end()
        self._show({o.id: o.placement for o in self._doc.active()
                    if o.shape is not None})
        self.viewport.redraw()

    def _end(self) -> None:
        self.active = False
        self._run += 1
        self._clock.stop()
        self.viewport.removeEventFilter(self)
        self.viewport.unsetCursor()
        self.held = None
        live, self.live = self.live, None
        if live is not None:
            threading.Thread(target=live.close, daemon=True).start()
        if self.bar is not None:
            self.bar.hide()
        self._sync()

    def model_changed(self) -> None:
        """Something was edited meanwhile: what falls is no longer it."""
        if self.active:
            self._end()

    def _sync(self) -> None:
        for b in getattr(self, "buttons", ()):
            b.setChecked(self.active)

    # -- what the bar does

    def _screen(self, key: str) -> Tuple[int, int, int]:
        right, up, _forward = (np.array(v) for v in
                               self.viewport.screen_basis())
        return nearest_axis({"left": -right, "right": right, "up": up,
                             "down": -up}[key])

    def set_gravity(self, key: str) -> None:
        if self.live is None:
            return
        if key == "off":
            self.live.say("gravity", [0.0, 0.0, 0.0])
            self.bar.said.setText("No gravity: parts float. " + READY)
            return
        way = self._screen(key)
        self.down = np.array(way, float)
        self.live.say("gravity", (self.down * core.G).tolist())
        self.bar.said.setText("Everything falls towards %s. %s" % (
            NAMES[AXES.index(tuple(way))], READY))

    def set_touch(self, on: bool) -> None:
        if self.live is not None:
            self.live.say("touch", bool(on))

    def set_floor(self, on: bool) -> None:
        if self.live is not None:
            self.live.say("floor", bool(on))

    # -- moving

    def _tick(self) -> None:
        live = self.live
        if live is None:
            return self._clock.stop()
        if not live.listen():
            self.leave()
            self._sorry("Free Mode stopped by itself. The parts are back "
                        "where they were.")
            return
        got = live.now()
        if got is None:
            return
        self._pose = got
        self._at = live.places(*got)
        self._show(self._at)
        # said only in place of the usual words, never over an answer; and
        # not to and fro when it is just at the edge
        said = self.bar.said.text()
        if live.pace < 0.7 and said == READY:
            self.bar.said.setText(SLOW)
        elif live.pace > 0.9 and said == SLOW:
            self.bar.said.setText(READY)

    def _show(self, places: Dict[int, Any]) -> None:
        drawn = getattr(self.host.assembly_ui, "_drawn", None) or {}
        for oid, place in places.items():
            if oid in drawn:
                self.viewport.move_component(oid, place.trsf().Multiplied(
                    drawn[oid].trsf().Inverted()))

    # -- the hand

    def grab(self, x: int, y: int) -> bool:
        """Take hold of what is under the cursor; whether there was
        something."""
        vp = self.viewport
        oid = vp.component_under(x, y)
        hit = vp.picked_point() if oid is not None else None
        # what lights up under the cursor would stay behind when it moves
        vp.context.ClearDetected(False)
        if oid is None or hit is None or self._pose is None:
            return False
        body = next((b for b, some in enumerate(self.live.job.members)
                     if oid in some), 0)
        if not body:
            o = self._doc.occurrence(oid)
            self.bar.said.setText("%s stands still: it is grounded, or its "
                                  "constraints hold it. Pull another part."
                                  % (o.label if o is not None else "That"))
            return True
        self.held = body
        self._hit = np.array(hit, float)
        pos, turn = self._pose
        on = turn[body].T @ (self._hit - pos[body])
        self.live.say("grab", body, on.tolist(), self._hit.tolist())
        vp.setCursor(QtCore.Qt.ClosedHandCursor)
        return True

    def drag(self, x: int, y: int) -> None:
        """The hand follows the cursor, as deep in the view as it took
        hold."""
        ray = self.viewport.ray_at(x, y)
        if ray is None or self.held is None:
            return
        origin, way = (np.array(v, float) for v in ray)
        ahead = np.array(self.viewport.screen_basis()[2], float)
        slope = float(way @ ahead)
        if abs(slope) < 1e-6:
            return
        to = origin + way * (float((self._hit - origin) @ ahead) / slope)
        self.live.say("to", to.tolist())

    def drop(self) -> None:
        if self.held is not None:
            self.held = None
            self.live.say("let")
            self.viewport.setCursor(QtCore.Qt.OpenHandCursor)

    def eventFilter(self, watched, event) -> bool:      # noqa: N802
        if not self.active or self.live is None:
            return False
        kind = event.type()
        left = QtCore.Qt.LeftButton
        if kind in (QtCore.QEvent.MouseButtonPress,
                    QtCore.QEvent.MouseButtonDblClick) \
                and event.button() == left:
            at = event.position().toPoint()
            self._swallow = self.grab(at.x(), at.y())
            return self._swallow
        if kind == QtCore.QEvent.MouseMove and not event.buttons():
            return True
        if not getattr(self, "_swallow", False):
            return False
        if kind == QtCore.QEvent.MouseMove and event.buttons() & left:
            at = event.position().toPoint()
            self.drag(at.x(), at.y())
            return True
        if kind == QtCore.QEvent.MouseButtonRelease \
                and event.button() == left:
            self._swallow = False
            self.drop()
            return True
        return False

    # -- keeping it

    def keep(self) -> None:
        """The parts stay where they fell, as one step to undo."""
        if not self.active:
            return
        got = self.live.exact() if self.live is not None else None
        if got is None:
            return self.leave()
        at = self._at = self.live.places(*got)
        doc, let_go = self._doc, list(self.let_go)
        self._end()
        doc.push_undo()
        for oid, place in at.items():
            o = doc.occurrence(oid)
            if o is not None:
                o.placement = place.copy()
        places = {o.id: o.placement for o in doc.active()}
        places.setdefault(0, c3.Placement())
        for c in mo._resolved(doc):
            if c.id in let_go:
                held = doc.constraint(c.id)
                if held.kind in c3.JOINTS:
                    now = asmtools.present_value(doc, held)
                    held.offset = held.offset if now is None \
                        else "%.4f" % now
                    continue
                held.offset = "%.4f" % angle_now(c, places)
        self.host.assembly_ui.rebuild()
        self.host.status_message.setText(
            "The parts stay where they fell. Undo puts them back")


def angle_now(c: c3.ResolvedConstraint, places: Dict[int, Any]) -> float:
    """What an angle constraint would read, in degrees."""
    ra, rb = places[c.occ_a].matrix(), places[c.occ_b].matrix()
    da = ra @ np.array(c.frame_a.direction, float)
    db = rb @ np.array(c.frame_b.direction, float)
    cross, along = np.cross(da, db), float(da @ db)
    if c.about is not None:
        return math.degrees(math.atan2(float(
            cross @ (ra @ np.array(c.about, float))), along)) % 360.0
    return math.degrees(math.atan2(float(np.linalg.norm(cross)), along))
