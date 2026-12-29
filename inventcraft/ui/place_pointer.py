"""Place Component: the part hangs on the pointer until it is clicked down.

As in Inventor, each click places one more, and Esc or the right button
ends it.  What hangs there is a picture only: the assembly is changed by a
click and by nothing else, so ending leaves nothing behind, and each click
is a step of its own to undo.
"""
from __future__ import annotations

from typing import List

from PySide6 import QtCore, QtGui

from . import theme

C = theme.C


class Carried(QtCore.QObject):
    """These files on the pointer, over the open assembly's view."""

    # a press that slides farther than this is no click
    SLIP = 6

    def __init__(self, ui, paths: List[str]) -> None:
        super().__init__(ui.host)
        from ..core.assembly import AssemblyDocument
        self.ui = ui
        self.vp = ui.viewport
        self.paths = list(paths)
        # an assembly of their own, never shown or saved, to read them in
        # and to stand them beside one another
        held = AssemblyDocument()
        for path in self.paths:
            held.place(path)
        held.rebuild()
        self.parts = [o for o in held.occurrences if o.shape is not None]
        for part in self.parts:
            part.grounded = False
        ui._spread(self.parts)
        self._shown: list = []
        self._pressed = None
        self._swallow = QtCore.Qt.NoButton
        self.vp.installEventFilter(self)
        self._say("Click where it goes, as often as you like. Esc or a right "
                  "click ends.")
        here = self.vp.mapFromGlobal(QtGui.QCursor.pos())
        if self.vp.isVisible() and self.vp.rect().contains(here):
            self.move(here.x(), here.y())

    def _say(self, text: str) -> None:
        self.ui.host.status_message.setStyleSheet("")
        self.ui.host.status_message.setText(text)

    def move(self, x: int, y: int) -> None:
        """Under this pixel of the view, along the plane it looks at."""
        self.ui._bring_under(self.parts, (x, y))
        if not self._shown:
            for part in self.parts:
                ais = self.vp.draw_ghost(part.shape, C.highlight, 0.45)
                if ais is None:
                    continue
                # kept through the redraws of a turning view, taken away here
                if ais in self.vp._overlay:
                    self.vp._overlay.remove(ais)
                self._shown.append((ais, part))
        for ais, part in self._shown:
            self.vp.context.SetLocation(ais, part.placement.location())
        self.vp.redraw()

    def _hide(self) -> None:
        for ais, _part in self._shown:
            try:
                self.vp.context.Remove(ais, False)
            except Exception:                           # noqa: BLE001
                pass
        self._shown = []

    def put(self, x: int, y: int) -> None:
        """Clicked: placed as it hangs, and one more hangs there."""
        self.move(x, y)
        self._hide()        # what is placed redraws the view
        if not self.ui._put(self.paths, where=[
                part.placement.copy() for part in self.parts]):
            self.end()
            return
        if self.ui._carried is self:
            self.move(x, y)
            self._say("Placed. Click for one more; Esc or a right click "
                      "ends.")

    def end(self) -> None:
        self.vp.removeEventFilter(self)
        self._hide()
        self.vp.redraw()
        if self.ui._carried is self:
            self.ui._carried = None
        self.deleteLater()

    def eventFilter(self, watched, event) -> bool:
        kind = event.type()
        if kind == QtCore.QEvent.MouseMove:
            at = event.position().toPoint()
            if event.buttons() == QtCore.Qt.NoButton:
                self.move(at.x(), at.y())
                # nothing under it lights up: a click there picks nothing
                return not self._views(at)
            return self._pressed is not None
        if kind in (QtCore.QEvent.MouseButtonPress,
                    QtCore.QEvent.MouseButtonDblClick):
            at = event.position().toPoint()
            if event.button() == QtCore.Qt.RightButton:
                self._swallow = event.button()
                return True
            if event.button() == QtCore.Qt.LeftButton and not self._views(at):
                self._pressed = at
                self.vp.setFocus()
                return True
        if kind == QtCore.QEvent.MouseButtonRelease:
            at = event.position().toPoint()
            if self._swallow == event.button():
                self._swallow = QtCore.Qt.NoButton
                self._say("")
                self.end()
                return True
            if event.button() == QtCore.Qt.LeftButton \
                    and self._pressed is not None:
                slid = (at - self._pressed).manhattanLength()
                self._pressed = None
                if slid <= self.SLIP:
                    self.put(at.x(), at.y())
                return True
        return False

    def _views(self, at) -> bool:
        """Whether a left press there is the view's: a button or the cube
        in its corner, or a tool of the navigation bar in hand."""
        return bool(self.vp.button_at(at.x(), at.y()) is not None
                    or self.vp.nav_mode or self.vp._near_cube(at))
