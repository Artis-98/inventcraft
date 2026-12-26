"""Quick Setup: the first start's one window.  A part to turn, slide and
zoom on one side, and what decides how that feels on the other, changed
while you try it.

The settings are Application Options' own fields, borrowed: the same
choices, the same rules (one button cannot both orbit and pan) and one
place that writes them.  Shown once by itself, when there are no
preferences yet, and from the File menu whenever somebody wants it.
"""
from __future__ import annotations

import copy
import dataclasses

from PySide6 import QtCore, QtGui, QtWidgets

from ..core import kernel
from ..core import prefs as core_prefs
from . import cadform
from .prefs_ui import PreferencesDialog
from .theme import C
from .viewport import Viewport


def practice_part():
    """Something with an obvious top, front and side to turn about."""
    base = kernel.box(90, 60, 14)
    back = kernel.box(90, 14, 62, (0, 46, 0))
    boss = kernel.cylinder(15, 26, (30, 23, 0))
    solid = kernel.fuse_all([base, back, boss])
    corners = [e for e in kernel.edges(solid)
               if abs(kernel.edge_middle(e)[0] - 45) > 44
               and abs(kernel.edge_middle(e)[2] - 62) < 1e-6]
    if corners:
        solid = kernel.fillet(solid, corners, 3)
    for tool in (kernel.cylinder(8, 60, (30, 23, -5)),
                 kernel.cylinder(5, 40, (72, 23, -5)),
                 kernel.box(30, 40, 22, (48, 40, 28))):
        solid = kernel.boolean(solid, tool, "cut")
    return solid


class PracticeView(Viewport):
    """The program's own 3D view, saying what was tried in it."""

    tried = QtCore.Signal(str)

    def _begin_navigation(self, kind, pos) -> None:
        super()._begin_navigation(kind, pos)
        if kind in ("orbit", "pan"):
            self.tried.emit(kind)

    def wheelEvent(self, event) -> None:                 # noqa: N802
        super().wheelEvent(event)
        if event.angleDelta().y():
            self.tried.emit("zoom")

    def apply_spacemouse(self, *args, **kwargs) -> None:
        super().apply_spacemouse(*args, **kwargs)
        self.tried.emit("puck")


class QuickSetup(QtWidgets.QDialog):

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Quick Setup")
        self.resize(980, 600)
        self.prefs = core_prefs.prefs()
        self._before = copy.deepcopy(self.prefs)
        self._view = None
        # Application Options, never shown: its fields are, in here
        self.options = PreferencesDialog(self)

        root = QtWidgets.QVBoxLayout(self)
        root.setContentsMargins(14, 12, 14, 12)
        root.setSpacing(9)
        root.addLayout(cadform.heading("Quick Setup", "view_visible"))
        note = QtWidgets.QLabel(
            "Try the mouse on this part, and change whatever feels wrong. "
            "Everything here is in Application Options too, any time.")
        note.setWordWrap(True)
        note.setProperty("hint", True)
        root.addWidget(note)

        middle = QtWidgets.QHBoxLayout()
        middle.setSpacing(14)
        root.addLayout(middle, 1)
        left = QtWidgets.QVBoxLayout()
        middle.addLayout(left, 1)
        self.view = PracticeView(self)
        self.view.setMinimumSize(420, 320)
        self.view.tried.connect(self._tried)
        self.view.home_clicked.connect(self._home)
        left.addWidget(self.view, 1)
        steps = QtWidgets.QHBoxLayout()
        self.steps = {}
        for kind in ("orbit", "pan", "zoom", "puck"):
            label = QtWidgets.QLabel()
            label.setWordWrap(True)
            self.steps[kind] = label
            steps.addWidget(label, 1, QtCore.Qt.AlignTop)
        left.addLayout(steps)
        keys = QtWidgets.QLabel(
            "Hold F4 to orbit, F2 to pan or F3 to zoom with the left "
            "button. F6 is the home view, Home fits everything.")
        keys.setWordWrap(True)
        keys.setProperty("hint", True)
        left.addWidget(keys)

        side = QtWidgets.QWidget()
        side.setFixedWidth(350)
        middle.addWidget(side)
        column = QtWidgets.QVBoxLayout(side)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(10)
        o = self.options
        for title, rows in (
                ("Mouse", (("Buttons like", o.scheme_combo),
                           ("Orbit with", o.mouse_orbit_combo),
                           ("Pan with", o.mouse_pan_combo),
                           ("Orbit", o.orbit_combo),
                           ("Turn about", o.about_combo),
                           ("Zoom", o.zoom_reversed_box),
                           ("Wheel zoom speed", o.zoom_speed_spin))),
                ("Window", (("Size of text and buttons", o.scale_combo),
                            ("Colour scheme", o.theme_combo),
                            ("Language", o.language_combo),
                            ("Units", o.units_combo),
                            ("Show tools for", o.level_combo)))):
            box = QtWidgets.QGroupBox(title)
            form = QtWidgets.QFormLayout(box)
            form.setSpacing(8)
            for name, field in rows:
                form.addRow(name, field)
                field.show()
            column.addWidget(box)
        column.addStretch(1)

        bottom = QtWidgets.QHBoxLayout()
        self.restart_note = QtWidgets.QLabel(
            "InventCraft restarts to show the new look.")
        self.restart_note.setStyleSheet("color: %s;" % C.warn)
        bottom.addWidget(self.restart_note, 1)
        skip = QtWidgets.QPushButton("Skip")
        skip.setToolTip("Leave everything as it was")
        skip.clicked.connect(self.reject)
        self.done_button = QtWidgets.QPushButton("Done")
        self.done_button.setDefault(True)
        self.done_button.clicked.connect(self.accept)
        bottom.addStretch(1)
        bottom.addWidget(skip)
        bottom.addWidget(self.done_button)
        root.addLayout(bottom)

        self._done = set()
        for combo in (o.scheme_combo, o.mouse_orbit_combo, o.mouse_pan_combo,
                      o.orbit_combo, o.about_combo, o.scale_combo, o.theme_combo,
                      o.language_combo, o.units_combo, o.level_combo):
            combo.currentIndexChanged.connect(lambda _i: self._changed())
        o.zoom_reversed_box.toggled.connect(lambda _on: self._changed())
        o.zoom_speed_spin.valueChanged.connect(lambda _v: self._changed())
        self._changed()

    # -- trying it ----------------------------------------------------------

    def showEvent(self, event: QtGui.QShowEvent) -> None:   # noqa: N802
        super().showEvent(event)
        if self._view is None:
            self._view = self.view
            QtCore.QTimer.singleShot(0, self._show_part)

    def _show_part(self) -> None:
        self.view.set_shape(practice_part(), keep_camera=False)
        self.view.set_selection_mode("none")
        self._home()

    def _home(self) -> None:
        self.view.set_view("iso")
        self.view.fit_all()

    def _changed(self) -> None:
        """Every choice felt at once: the view asks the preferences what
        each button does."""
        self.options.gather()
        self._words()
        restart = self.needs_restart()
        self.restart_note.setVisible(restart)
        self.done_button.setText("Done and Restart" if restart else "Done")

    def needs_restart(self) -> bool:
        from . import i18n
        from .theme import current_theme, resolve
        o = self.options
        return (resolve(o.theme_combo.currentData()) != current_theme()
                or o.language_combo.currentData() != i18n.current()
                or o.scale_combo.currentData() != o._started_scale())

    def _words(self) -> None:
        o = self.options
        puck = getattr(self.parent(), "spacemouse", None)
        there = bool(puck is not None and puck.is_connected)
        lines = {
            "orbit": ("Turn it", o.mouse_orbit_combo.currentText()),
            "pan": ("Slide it", o.mouse_pan_combo.currentText()),
            "zoom": ("Zoom", "Turn the wheel"),
            "puck": ("CAD mouse", "Push, twist and tilt the cap" if there
                     else "None found"),
        }
        from . import i18n
        for kind, (what, how) in lines.items():
            did = kind in self._done
            self.steps[kind].setText("<b style='color:%s'>%s%s</b><br>%s" % (
                C.accent if did else C.text, "\u2713 " if did else "",
                i18n.tr(what), i18n.tr(how)))
            self.steps[kind].setEnabled(kind != "puck" or there)

    def _tried(self, kind: str) -> None:
        if kind not in self._done:
            self._done.add(kind)
            self._words()

    # -- the end ------------------------------------------------------------

    def _close_view(self) -> None:
        host = self.parent()
        if getattr(host, "practice_view", None) is self.view:
            host.practice_view = None
        self.view.shutdown()

    def accept(self) -> None:
        self.restart = self.needs_restart()
        self.options.apply()
        self._close_view()
        super().accept()

    def reject(self) -> None:
        """Skipped: as it was, and not asked again."""
        for f in dataclasses.fields(self.prefs):
            setattr(self.prefs, f.name, getattr(self._before, f.name))
        try:
            self.prefs.save()
        except OSError:
            pass
        self._close_view()
        super().reject()


def open_setup(host) -> None:
    """Quick Setup over the window, its choices in effect after it."""
    dialog = QuickSetup(host)
    host.practice_view = dialog.view
    dialog.options.display_changed.connect(host._preferences_applied)
    host._quick_setup = dialog
    took = dialog.exec() == QtWidgets.QDialog.Accepted
    host._quick_setup = None
    if took and dialog.restart:
        host.restart_app()
    dialog.deleteLater()
