"""The Motion environment: let an assembly go and watch what it does.

Works as the other simulations do: in from the Environments tab, motors,
springs and forces put on by clicking faces, Simulate, and out with Finish.
The joints are the assembly's own constraints.  The answer is played by
moving the parts' own pictures; the model itself stays as it is.
"""
from __future__ import annotations

import shutil
import tempfile
import threading
from typing import Any, Dict, List, Optional

import numpy as np
from PySide6 import QtCore, QtGui, QtWidgets

from ..core import constraints3d as c3
from ..core import kernel
from ..simulation import motion as mo
from ..simulation import study as core
from . import i18n, icons
from .cadform import Choice, Summary, heading
from .drawing_forms import bottom_row
from .reportview import ReportView
from .sim_guide import Guide, Step
from .simulation_ui import WAYS, Simulation
from .theme import C
from .widgets import FormRows, SelectionField

DRIVES, SPRINGS, PATH = "#1f7ac2", "#2e8b57", "#e0701a"
ICONS = {mo.MOTOR: "mot_motor", mo.PUSHER: "mot_pusher",
         mo.SPRING: "mot_spring", mo.PUSH: "sim_force"}
WHAT = {mo.MOTOR: "Turns a part on its axle, as fast as you say",
        mo.PUSHER: "Pushes a part along, like a cylinder or a linear motor",
        mo.SPRING: "A spring, with or without a damper, between two places",
        mo.PUSH: "Pushes or pulls on a part, all the time or for a moment"}
PICK = {mo.MOTOR: "Click the round face or rim of the axle",
        mo.PUSHER: "Click a face of the part to push along",
        mo.SPRING: "Click its two ends",
        mo.PUSH: "Click where it pushes"}
CURVES = (("speed", "Speed", "mm/s"), ("height", "Height", "mm"),
          ("turning", "Turning", "rpm"))
TICK = 33                               # ms between pictures


class MotionItemDialog(QtWidgets.QDialog):
    """A motor, a pusher, a spring or a force."""

    def __init__(self, ui: "Motion", kind: str,
                 item: Optional[mo.Item] = None) -> None:
        super().__init__(ui.host)
        self.ui, self.editing = ui, item is not None
        self.item = mo.Item.from_dict(item.to_dict()) if item \
            else mo.Item(kind)
        kind = self.item.kind
        self.setWindowTitle(mo.LABELS[kind])
        self.setWindowIcon(icons.icon(ICONS[kind], 24))
        self.setWindowFlags(QtCore.Qt.Tool | QtCore.Qt.WindowTitleHint
                            | QtCore.Qt.WindowCloseButtonHint)
        self.setAttribute(QtCore.Qt.WA_DeleteOnClose)
        self.setMinimumWidth(340)
        root = QtWidgets.QVBoxLayout(self)
        root.setContentsMargins(12, 12, 12, 10)
        root.setSpacing(9)
        root.addLayout(heading(mo.LABELS[kind], ICONS[kind], WHAT[kind]
                               + ".\n\n" + PICK[kind] + "."))
        form = self.form = FormRows()
        root.addWidget(form)
        self.pick = SelectionField(PICK[kind])
        self.pick.set_picking(True)
        self.pick.cleared.connect(self.clear)
        form.add("Ends" if kind == mo.SPRING else "On", self.pick)
        self.fields: Dict[str, QtWidgets.QLineEdit] = {}
        for key, words, hint in {
                mo.MOTOR: (("value", "Speed, rpm", ""),
                           ("most", "Torque, N m", "as much as it needs")),
                mo.PUSHER: (("value", "Speed, mm/s", ""),
                            ("most", "Force, N", "as much as it needs")),
                mo.SPRING: (("value", "Stiffness, N/mm", ""),
                            ("rest", "Length, mm", "as it stands now"),
                            ("damp", "Damper, N s/mm", "none")),
                mo.PUSH: (("value", "Force, N", ""),
                          ("until", "For, seconds", "all the time"))}[kind]:
            w = self.fields[key] = QtWidgets.QLineEdit(
                getattr(self.item, key))
            w.setPlaceholderText(hint)
            w.setToolTip("A number or an expression, parameters too" + (
                ". Leave it empty for: %s" % hint if hint else ""))
            w.textChanged.connect(self.changed)
            form.add(words, w)
        self.way = self.flip = None
        if kind == mo.PUSH:
            self.way = QtWidgets.QComboBox()
            for text, data in WAYS[:-1]:
                self.way.addItem(text, data)
            if self.item.direction:
                self.way.setCurrentIndex(max(0, next((
                    i for i in range(self.way.count())
                    if self.way.itemData(i) == tuple(self.item.direction)),
                    0)))
            self.way.currentIndexChanged.connect(self.changed)
            form.add("Direction", self.way)
        if kind != mo.SPRING:
            self.flip = Choice((("one", "This way"), ("other", "Other way")))
            self.flip.set_value("other" if self.item.flip else "one")
            self.flip.changed.connect(self.changed)
            form.add("Turn" if kind == mo.MOTOR else "Way", self.flip)
        self.name = QtWidgets.QLineEdit(self.item.name)
        self.name.setPlaceholderText(mo.LABELS[kind])
        form.add("Name", self.name)
        self.summary = Summary()
        root.addWidget(self.summary)
        self.said = QtWidgets.QLabel("")
        self.said.setWordWrap(True)
        root.addWidget(self.said)
        buttons = bottom_row(self, root)
        self.ok = buttons.button(QtWidgets.QDialogButtonBox.Ok)
        self.ok.setText("Save" if self.editing else
                        "Add %s" % mo.LABELS[kind].lower())
        self.changed()

    def clear(self) -> None:
        self.item.targets = []
        self.changed()

    def take(self, target: core.Target) -> None:
        """A click: a new place, or the same one off again."""
        held = self.item.targets
        same = next((t for t in held if t.same_as(target)), None)
        if same is not None:
            held.remove(same)
        else:
            if self.item.kind == mo.MOTOR:
                shape = core.placed(self.ui.doc, target)
                frame = c3.frame_from_shape(shape) if shape is not None \
                    else None
                if frame is None or frame.kind not in c3.AXIAL:
                    self.problem_said("That is not round. Click the round "
                                      "face of the axle, or a rim of it.")
                    return
            self.item.targets = (held + [target])[-self.item.wants:]
        self.changed()

    def store(self) -> None:
        self.item.name = self.name.text().strip()
        for key, w in self.fields.items():
            setattr(self.item, key, w.text().strip())
        if self.way is not None:
            self.item.direction = self.way.currentData()
        if self.flip is not None:
            self.item.flip = self.flip.value() == "other"

    def problem(self) -> str:
        self.store()
        item, doc = self.item, self.ui.doc
        self.summary.say()
        n = len(item.targets)
        if n < item.wants:
            return PICK[item.kind] + "." if not n \
                else "Now click its other end."
        try:
            shapes = [core.placed(doc, t) for t in item.targets]
            if None in shapes:
                return "What it was on is gone. Click it again."
            if not item.value:
                return "Say how %s." % ("stiff it is" if item.kind
                                        == mo.SPRING else "hard it pushes"
                                        if item.kind == mo.PUSH
                                        else "fast it goes")
            for key, w in self.fields.items():
                if w.text().strip():
                    core.number_of(doc, w.text(), "This")
            if item.kind == mo.SPRING:
                a, b = (np.array(core.a_point_on(s)) for s in shapes)
                if item.targets[0].occurrence == item.targets[1].occurrence:
                    return "Both ends are on one part. Click another part."
                self.summary.say("%.4g mm from end to end now"
                                 % np.linalg.norm(b - a))
            elif item.kind == mo.PUSH and not item.direction and (
                    shapes[0].ShapeType() != kernel.TopAbs_FACE
                    or core.outward(shapes[0]) is None):
                return "Choose which way it pushes."
            else:
                o = doc.occurrence(item.targets[0].occurrence)
                self.summary.say("on %s" % (o.label if o else "it"))
        except core.StudyError as exc:
            return str(exc)[:1].upper() + str(exc)[1:] + "."
        return ""

    def problem_said(self, why: str) -> None:
        self.said.setText(why)
        self.said.setVisible(bool(why))
        self.said.setStyleSheet("color: %s;" % C.warn)

    def changed(self, *_a) -> None:
        n = len(self.item.targets)
        self.pick.set_count(n, "place")
        why = self.problem()
        self.ok.setEnabled(not why)
        self.problem_said(why)
        if n < self.item.wants:
            self.said.setStyleSheet("color: %s;" % C.text_dim)
        self.ui.preview(self.item)

    def accept(self) -> None:
        if self.problem():
            return
        self.ui.keep_item(self.item)
        super().accept()

    def done(self, result: int) -> None:
        self.ui.dialog_closed(self)
        super().done(result)


class WorldDialog(QtWidgets.QDialog):
    """Gravity, the floor, and how things rub and bounce."""

    def __init__(self, ui: "Motion") -> None:
        super().__init__(ui.host)
        s = ui.study
        self.setWindowTitle("Surroundings")
        root = QtWidgets.QVBoxLayout(self)
        root.setContentsMargins(12, 12, 12, 10)
        root.setSpacing(9)
        root.addLayout(heading("Surroundings", "mot_world", "How the parts "
                               "rub and bounce, and which way is down"))
        form = FormRows()
        root.addWidget(form)
        self.down = QtWidgets.QComboBox()
        for text, data in WAYS[1:-1]:
            self.down.addItem(text, data)
        self.down.setCurrentIndex(max(0, next((
            i for i in range(self.down.count()) if np.allclose(
                self.down.itemData(i), s.down)), 0)))
        form.add("Down is", self.down)

        def pick(label, choices, now, tip):
            w = Choice([(key, words) for key, words, _v in choices])
            w.set_value(now)
            w.setToolTip(tip)
            return form.add(label, w)
        self.joints = pick("Joints rub", mo.JOINTS, s.joints,
                           "Friction in axles and slides")
        self.surface = pick("Surfaces", mo.SURFACES, s.surface,
                            "How parts that touch slide on each other")
        self.bounce = pick("Bounce", mo.BOUNCES, s.bounce,
                           "How much of its speed a part keeps when it hits "
                           "something")
        self.drop = QtWidgets.QLineEdit(s.drop)
        self.drop.setToolTip("From the lowest point of the model down to the "
                             "floor")
        form.add("Floor below, mm", self.drop)
        bottom_row(self, root)


class Graph(QtWidgets.QWidget):
    """One value over the time, with a line at the moment shown; click or
    drag to go to another."""

    moved = QtCore.Signal(float)

    def __init__(self) -> None:
        super().__init__()
        self.setMinimumHeight(96)
        self.setCursor(QtCore.Qt.PointingHandCursor)
        self.t = self.y = np.zeros(0)
        self.unit, self.now = "", 0.0

    def show_curve(self, t, y, unit: str) -> None:
        self.t, self.y, self.unit = np.asarray(t), np.asarray(y), unit
        self.update()

    def set_now(self, when: float) -> None:
        self.now = when
        self.update()

    def _box(self) -> QtCore.QRectF:
        return QtCore.QRectF(52, 8, max(10, self.width() - 62),
                             max(10, self.height() - 28))

    def paintEvent(self, _event) -> None:
        if len(self.t) < 2:
            return
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.Antialiasing)
        box = self._box()
        low, high = float(min(self.y.min(), 0)), float(max(self.y.max(), 0))
        if high - low < 1e-9:
            high = low + 1.0
        x = box.left() + box.width() * self.t / self.t[-1]
        y = box.bottom() - box.height() * (self.y - low) / (high - low)
        dim = QtGui.QColor(C.text_dim)
        font = p.font()
        font.setPointSizeF(max(6.5, font.pointSizeF() - 1.5))
        p.setFont(font)
        line = QtGui.QColor(C.border)
        for v in {low, 0.0, high}:
            at = box.bottom() - box.height() * (v - low) / (high - low)
            p.setPen(QtGui.QPen(line, 1))
            p.drawLine(QtCore.QPointF(box.left(), at),
                       QtCore.QPointF(box.right(), at))
            p.setPen(dim)
            p.drawText(QtCore.QRectF(0, at - 8, 48, 16), QtCore.Qt.AlignRight
                       | QtCore.Qt.AlignVCenter, "%.4g" % v)
        under = QtCore.QRectF(box.left(), box.bottom() + 3, box.width(), 16)
        p.drawText(under, QtCore.Qt.AlignLeft, "0 s")
        p.drawText(under, QtCore.Qt.AlignRight, "%.3g s" % self.t[-1])
        at = float(np.interp(self.now, self.t, self.y))
        p.drawText(under, QtCore.Qt.AlignHCenter, "%.4g %s at %.2f s" % (
            at, self.unit, self.now))
        p.setPen(QtGui.QPen(QtGui.QColor(DRIVES), 2))
        p.drawPolyline(QtGui.QPolygonF([QtCore.QPointF(a, b)
                                        for a, b in zip(x, y)]))
        k = box.left() + box.width() * self.now / self.t[-1]
        p.setPen(QtGui.QPen(QtGui.QColor(PATH), 1))
        p.drawLine(QtCore.QPointF(k, box.top()),
                   QtCore.QPointF(k, box.bottom()))
        p.setBrush(QtGui.QColor(PATH))
        p.drawEllipse(QtCore.QPointF(k, box.bottom() - box.height() * (
            at - low) / (high - low)), 3.5, 3.5)
        p.end()

    def _go(self, event) -> None:
        if len(self.t) > 1:
            box = self._box()
            part = (event.position().x() - box.left()) / box.width()
            self.moved.emit(float(self.t[-1]) * min(1.0, max(0.0, part)))

    mousePressEvent = mouseMoveEvent = _go


class MotionPanel(QtWidgets.QWidget):
    """The steps, what the study has, the player and the numbers."""

    def __init__(self, ui: "Motion") -> None:
        super().__init__()
        self.ui = ui
        self.setMinimumWidth(310)
        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(6, 6, 6, 6)
        self.name = QtWidgets.QComboBox()
        self.name.setToolTip("Every way you want to try it is a study")
        self.name.activated.connect(
            lambda _i: ui.open(self.name.currentText()))
        layout.addWidget(self.name)
        self.guide = Guide(ui.simulate)
        layout.addWidget(self.guide)
        line = QtWidgets.QHBoxLayout()
        self.gravity = QtWidgets.QCheckBox("Gravity")
        self.gravity.setToolTip("Parts have weight")
        self.floor = QtWidgets.QCheckBox("Floor")
        self.floor.setToolTip("Something to land on, under the lowest part")
        self.touching = QtWidgets.QCheckBox("Bump")
        self.touching.setToolTip("Parts bump into each other instead of "
                                 "going through")
        self.length = QtWidgets.QDoubleSpinBox()
        self.length.setRange(0.1, 120.0)
        self.length.setDecimals(1)
        self.length.setSuffix(" s")
        self.length.setToolTip("How long to watch it")
        for w, key in ((self.gravity, "gravity"), (self.floor, "floor"),
                       (self.touching, "touching")):
            w.toggled.connect(lambda on, k=key: ui.set(k, on))
            line.addWidget(w)
        line.addStretch(1)
        self.length.editingFinished.connect(
            lambda: ui.set("length", self.length.value()))
        line.addWidget(self.length)
        layout.addLayout(line)
        self.tree = QtWidgets.QTreeWidget()
        self.tree.setHeaderHidden(True)
        self.tree.setRootIsDecorated(False)
        self.tree.setMinimumHeight(70)
        self.tree.itemDoubleClicked.connect(
            lambda row, _c: ui.edit(row.data(0, QtCore.Qt.UserRole)))
        self.tree.setContextMenuPolicy(QtCore.Qt.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self._menu)
        layout.addWidget(self.tree, 1)
        self.results = QtWidgets.QWidget()
        inner = QtWidgets.QVBoxLayout(self.results)
        inner.setContentsMargins(0, 0, 0, 0)
        line = QtWidgets.QHBoxLayout()
        self.play = QtWidgets.QPushButton("Play")
        self.play.setCheckable(True)
        self.play.toggled.connect(ui.play)
        self.slider = QtWidgets.QSlider(QtCore.Qt.Horizontal)
        self.slider.setRange(0, 1000)
        self.slider.valueChanged.connect(ui.slid)
        self.pace = QtWidgets.QComboBox()
        for text, v in (("As it is", 1.0), ("Half speed", 0.5),
                        ("Slow", 0.2), ("Very slow", 0.05)):
            self.pace.addItem(text, v)
        line.addWidget(self.play)
        line.addWidget(self.slider, 1)
        line.addWidget(self.pace)
        inner.addLayout(line)
        line = QtWidgets.QHBoxLayout()
        self.part = QtWidgets.QComboBox()
        self.curve = QtWidgets.QComboBox()
        for key, text, _unit in CURVES:
            self.curve.addItem(text, key)
        self.path = QtWidgets.QCheckBox("Path")
        self.path.setToolTip("Draws the way the middle of this part goes")
        self.path.setChecked(True)
        line.addWidget(self.part, 1)
        line.addWidget(self.curve)
        line.addWidget(self.path)
        inner.addLayout(line)
        self.graph = Graph()
        self.graph.moved.connect(ui.go_to)
        inner.addWidget(self.graph)
        for signal in (self.part.currentIndexChanged,
                       self.curve.currentIndexChanged, self.path.toggled):
            signal.connect(lambda *_a: ui.chosen())
        layout.addWidget(self.results)
        self.step = QtWidgets.QLabel("")
        self.step.setWordWrap(True)
        self.stop = QtWidgets.QPushButton("Stop")
        self.stop.clicked.connect(ui.stop)
        row = QtWidgets.QHBoxLayout()
        row.addWidget(self.step, 1)
        row.addWidget(self.stop)
        layout.addLayout(row)
        self.out = ReportView("", self)
        self.out.setMinimumHeight(110)
        layout.addWidget(self.out, 2)

    def sync(self) -> None:
        ui, s = self.ui, self.ui.study
        self.name.clear()
        names = [k.name for k in ui._studies()] or [s.name]
        if s.name not in names:
            names.append(s.name)
        self.name.addItems(names)
        self.name.setCurrentText(s.name)
        for w, value in ((self.gravity, s.gravity), (self.floor, s.floor),
                         (self.touching, s.touching)):
            w.blockSignals(True)
            w.setChecked(value)
            w.blockSignals(False)
        self.length.blockSignals(True)
        self.length.setValue(s.length)
        self.length.blockSignals(False)
        self.tree.clear()

        def add(text, icon, key, dim=False):
            row = QtWidgets.QTreeWidgetItem(self.tree, [text])
            row.setIcon(0, icons.icon(icon, 16))
            row.setData(0, QtCore.Qt.UserRole, key)
            if dim:
                row.setForeground(0, QtGui.QColor(C.text_dim))
        for item in s.items:
            add("%s  (%s %s)" % (item.name, item.value, mo.UNITS[item.kind]),
                ICONS[item.kind], item.id, item.suppressed)
        for cid in s.let_go:
            if ui.doc.constraint(cid) is not None:
                add("%s  (let go at the start)" % mo._name(ui.doc, cid),
                    "mot_let_go", -1000 - cid)
        add("Surroundings", "mot_world", -2)
        i18n.rows(self.tree)
        self.sync_run()

    def sync_run(self) -> None:
        ui = self.ui
        self.stop.setVisible(ui.running)
        self.results.setVisible(ui.result is not None)
        self.out.setVisible(ui.result is not None)
        self.guide.show_steps(ui.steps(), ui.running)
        if ui.result is not None and not ui.running:
            self.step.setText("The model or the study has changed since: "
                              "Simulate again." if ui.stale else "")
            self.step.setStyleSheet("color: %s;" % C.warn)

    def _menu(self, pos) -> None:
        row = self.tree.itemAt(pos)
        if row is not None:
            self.menu(row.data(0, QtCore.Qt.UserRole)).exec(
                self.tree.viewport().mapToGlobal(pos))

    def menu(self, key: int) -> QtWidgets.QMenu:
        menu, ui = QtWidgets.QMenu(self), self.ui
        if key <= -1000:
            menu.addAction("Hold it again", lambda: ui.hold(-1000 - key))
            return menu
        menu.addAction("Edit...", lambda: ui.edit(key))
        if key > 0:
            item = ui.study.item(key)
            menu.addAction("Unsuppress" if item.suppressed else "Suppress",
                           lambda: ui.suppress(key))
            menu.addAction("Delete", lambda: ui.delete_item(key))
        return menu


class Motion(Simulation):
    """The environment, for the main window."""

    TITLE = "Motion"
    HELLO = ""

    def __init__(self, host) -> None:
        super().__init__(host)
        self.study = mo.MotionStudy()
        self._clock.setInterval(TICK)
        self._time = QtCore.QElapsedTimer()
        self.when = 0.0
        self._ways: List[Any] = []
        self._moving: Optional[tuple] = None    # what can move, once known

    def _tab(self) -> str:
        from . import main_window as mw
        return mw.TAB_MOTION

    def _studies(self) -> List[mo.MotionStudy]:
        return mo.studies_of(self.doc)

    def _blank(self, fresh: bool = False) -> mo.MotionStudy:
        if not fresh:
            return mo.MotionStudy()
        out = mo.MotionStudy.from_dict(self.study.to_dict())
        out.name = mo.fresh_name(self.doc)
        return out

    def _make_panel(self) -> MotionPanel:
        return MotionPanel(self)

    def whole_shape(self):
        some = [o.shape.Moved(o.placement.location())
                for o in self.doc.active() if o.shape is not None]
        return kernel.compound(some) if some else None

    def enter(self) -> bool:
        doc = self.host.active_document
        if doc is None or not hasattr(doc, "occurrences"):
            QtWidgets.QMessageBox.information(
                self.host, "Motion", "Motion is for assemblies: parts that "
                "can move against each other. Put this part in an assembly "
                "first, and constrain it to the others.")
            return False
        self._moving = None
        return super().enter()

    # -- the steps

    def moving(self) -> tuple:
        """(how many parts can move, their names, what holds them, why
        not)."""
        if self._moving is None:
            try:
                some, holding = mo.can_move(self.doc, self.study)
                names = []
                for i in some:
                    o = self.doc.occurrence(i)
                    names.append(o.label if o is not None else "?")
                self._moving = sorted(names), holding, ""
            except core.StudyError as exc:
                self._moving = [], [], str(exc)
        return self._moving

    def steps(self) -> List[Step]:
        names, holding, why = self.moving()
        doc = self.doc
        first = Step(
            "Something can move", bool(names),
            said="%s%s" % (", ".join(names[:3]), " and %d more" % (
                len(names) - 3) if len(names) > 3 else ""))
        if not names:
            first.title = "Nothing can move yet"
            if why:
                first.help = why[:1].upper() + why[1:] + "."
            elif holding:
                first.help = ("Your constraints hold every part still. Let "
                              "go of one, for this only: the model keeps "
                              "it.")
                first.buttons = [(
                    "mot_let_go", "Let go of %s" % mo._name(doc, i),
                    "It says where the part starts, and then lets go",
                    lambda c=i: self.let_go(c)) for i in holding[:4]]
            else:
                first.help = ("Every part is grounded or held in more than "
                              "one way. Take the ground off the part that "
                              "is to move (right click it in the browser), "
                              "or suppress a constraint.")
        s = self.study
        some = [i.name for i in s.items if not i.suppressed]
        said = (["Gravity"] if s.gravity else []) + some
        second = Step(
            "Something makes it move", bool(said), said=", ".join(said[:4]),
            help="Add one of these, or turn Gravity on.",
            buttons=[(ICONS[k], mo.LABELS[k], WHAT[k],
                      lambda kind=k: self.add(kind)) for k in mo.KINDS])
        return [first, second]

    def let_go(self, cid: int) -> None:
        self.doc.push_undo()
        if cid not in self.study.let_go:
            self.study.let_go.append(cid)
        self._keep()

    def hold(self, cid: int) -> None:
        self.doc.push_undo()
        self.study.let_go = [i for i in self.study.let_go if i != cid]
        self._keep()

    def set(self, key: str, value) -> None:
        if getattr(self.study, key) != value:
            self.doc.push_undo()
            setattr(self.study, key, value)
            self._keep()

    def _keep(self) -> None:
        self._moving = None
        super()._keep()

    def open(self, name: str) -> None:
        self._moving = None
        super().open(name)

    def model_changed(self) -> None:
        self._moving = None
        super().model_changed()

    def _outdated(self) -> None:
        super()._outdated()
        if self.result is not None:
            self.show_model()

    # -- motors and the like

    def add(self, kind: str) -> MotionItemDialog:
        return self._open_dialog(MotionItemDialog(self, kind))

    def edit(self, key: Optional[int]):
        if key == -2:
            return self.settings()
        item = self.study.item(key) if key and key > 0 else None
        if item is not None:
            return self._open_dialog(MotionItemDialog(self, item.kind, item))
        return None

    def settings(self) -> None:
        dialog = WorldDialog(self)
        if dialog.exec() == QtWidgets.QDialog.Accepted:
            self.doc.push_undo()
            s = self.study
            s.down = tuple(float(v) for v in dialog.down.currentData())
            s.joints, s.surface = dialog.joints.value(), \
                dialog.surface.value()
            s.bounce = dialog.bounce.value()
            s.drop = dialog.drop.text().strip() or "0"
            self._keep()

    def _draw_marks(self) -> None:
        """What makes it move, drawn where it is; nothing while it goes,
        but the springs, which go along."""
        self._clear_marks()
        if not self.active:
            return
        shape = self.whole_shape()
        if shape is None:
            return
        box = np.array(kernel.bounding_box(shape))
        size = float((box[3:] - box[:3]).max())
        items = [i for i in self.study.items if not i.suppressed]
        if self._preview is not None:
            items = [i for i in items if i.id != self._preview.id] \
                + [self._preview]
        running = self._shown()
        tops: List[Any] = []
        vp = self.viewport
        with vp.collecting() as drawn:
            for item in items:
                shapes = [core.placed(self.doc, t) for t in item.targets]
                shapes = [s for s in shapes if s is not None]
                if item.kind == mo.SPRING:
                    if len(shapes) == 2 and not running:
                        ends = [np.array(core.a_point_on(s)) for s in shapes]
                        coil = _coil(*ends, size * 0.025)
                        if coil is not None:
                            vp.draw_tint(coil, SPRINGS, False)
                    elif shapes and not running:
                        vp.draw_tint(shapes[0], SPRINGS, False)
                    continue
                if not shapes or running:
                    continue
                vp.draw_tint(shapes[0], DRIVES, False)
                tops += self._arrow_of(item, shapes[0], size)
            if self.study.gravity and not running:
                middle = (box[:3] + box[3:]) / 2
                tops += vp.draw_arrow(tuple(middle), self.study.down,
                                      "#6a5acd", size * 0.15,
                                      preview=False) or []
            if self.study.floor:
                self._draw_floor(box, size)
            if running:
                self._draw_springs(size)
        self._marks = drawn
        vp.on_top([d for d in tops if d is not None])
        vp.redraw()

    def _arrow_of(self, item, shape, size: float) -> List[Any]:
        vp = self.viewport
        if item.kind == mo.PUSH:
            way = item.direction
            if way is None:
                out = core.outward(shape) if shape.ShapeType() == \
                    kernel.TopAbs_FACE else None
                if out is None:
                    return []
                way = -out
            way = np.array(way, float) * (-1 if item.flip else 1)
            at = np.array(core.a_point_on(shape))
            face = core.outward(shape) if shape.ShapeType() == \
                kernel.TopAbs_FACE else None
            pulls = face is not None and float(face @ way) > 0.2
            return vp.draw_arrow(
                tuple(at if pulls else at - way * size * 0.12), tuple(way),
                DRIVES, size * 0.12, preview=False) or []
        frame = c3.frame_from_shape(shape)
        if frame is None or not any(frame.direction):
            return []
        way = np.array(frame.direction, float)
        way /= np.linalg.norm(way)
        way = way * (-1 if item.flip else 1)
        at = np.array(kernel.shape_centre(shape))
        if item.kind == mo.PUSHER:
            return vp.draw_arrow(tuple(at), tuple(way), DRIVES, size * 0.15,
                                 preview=False) or []
        # round the axle, the way it turns
        at = np.array(frame.origin) + way * float(
            (at - np.array(frame.origin)) @ way)
        r = max(frame.radius * 1.5, size * 0.05)
        u = np.cross(way, np.eye(3)[int(np.abs(way).argmin())])
        u /= np.linalg.norm(u)
        v = np.cross(way, u)
        turn = np.linspace(0, 1.5 * np.pi, 40)
        ring = at + r * (np.cos(turn)[:, None] * u
                         + np.sin(turn)[:, None] * v)
        vp.draw_tint(_line(ring), DRIVES, False)
        return vp.draw_arrow(tuple(ring[-1]), tuple(ring[-1] - ring[-2]),
                             DRIVES, size * 0.05, preview=False) or []

    def _draw_floor(self, box, size: float) -> None:
        down = np.array(self.study.down, float)
        down /= np.linalg.norm(down)
        corners = np.array([[box[[0, 3][i]], box[[1, 4][j]], box[[2, 5][k]]]
                            for i in (0, 1) for j in (0, 1) for k in (0, 1)])
        try:
            low = max(0.0, core.number_of(self.doc, self.study.drop or "0",
                                          "Floor"))
        except core.StudyError:
            low = 0.0
        middle = corners.mean(0)
        middle = middle + down * (float((corners @ down).max()) + low
                                  - float(middle @ down))
        u = np.cross(down, np.eye(3)[int(np.abs(down).argmin())])
        u /= np.linalg.norm(u)
        v = np.cross(down, u)
        half = size * 0.9
        self.viewport.draw_tint(_sheet([
            middle + half * (a * u + b * v) for a, b in (
                (-1, -1), (1, -1), (1, 1), (-1, 1))]), "#8a9299", False)

    def _draw_springs(self, size: float) -> None:
        got = self.result
        for s in got.job.data["springs"]:
            ends = []
            for end in "ab":
                b = s[end]
                x, R = self._body(b)
                start = np.array(got.job.data["bodies"][b]["centre"])
                ends.append(x + R @ (np.array(s["o" + end]) - start)
                            if b else np.array(s["o" + end]))
            coil = _coil(*ends, size * 0.025)
            if coil is not None:
                self.viewport.draw_tint(coil, SPRINGS, False)

    def _body(self, b: int):
        got = self.result
        k = int(round(self.when / got.length * (len(got.t) - 1)))
        return got.x[k, b].astype(float), got.R[k, b].astype(float)

    # -- solving

    def simulate(self, wait: bool = False) -> bool:
        if self.running or not self.active:
            return False
        if self.dialog is not None:
            self.dialog.close()
        self.failed = ""
        self.show_model()
        self._folder = tempfile.mkdtemp(prefix="ic_motion_")
        QtWidgets.QApplication.setOverrideCursor(QtCore.Qt.WaitCursor)
        try:
            study = mo.MotionStudy.from_dict(self.study.to_dict())
            job = mo.prepare(self.doc, study, self._folder)
        except Exception as exc:                        # noqa: BLE001
            self._on_finished(exc)
            return False
        finally:
            QtWidgets.QApplication.restoreOverrideCursor()
        self.running, self.stale = True, False
        self.panel.step.setStyleSheet("")
        self._on_step("Getting ready")
        self.panel.sync_run()

        def work() -> None:
            try:
                got = mo.work(job, study, self.stepped.emit, self._started)
            except Exception as exc:                    # noqa: BLE001
                got = exc
            self.finished.emit(got)
        if wait:
            work()
        else:
            threading.Thread(target=work, daemon=True).start()
        return True

    def _on_finished(self, got) -> None:
        super()._on_finished(got)
        if self.active and isinstance(got, Exception):
            self.panel.sync_run()

    def _done(self, got: mo.MotionResult) -> None:
        p = self.panel
        p.out.setPlainText(i18n.lines(got.lines()))
        was = p.part.currentText()
        for w in (p.part, p.path):
            w.blockSignals(True)
        p.part.clear()
        fast = [got.curve(b, "speed").max()
                for b in range(1, len(got.job.names))]
        for b, name in enumerate(got.job.names[1:], 1):
            p.part.addItem(name, b)
        at = p.part.findText(was)
        p.part.setCurrentIndex(at if at >= 0 else int(np.argmax(fast)))
        for w in (p.part, p.path):
            w.blockSignals(False)
        p.sync_run()
        self.when = 0.0
        self.show_result()
        self.say(got.lines()[0])
        p.play.setChecked(True)

    # -- results

    def _shown(self) -> bool:
        return bool(self._map)

    def show_result(self) -> None:
        if self.result is None or not self.active:
            return
        # a mark of its own: the parts are the map here
        self._map = self._map or [None]
        self.chosen()
        self.go_to(self.when)

    def chosen(self) -> None:
        """Another part or another curve: its graph and its path."""
        got, p = self.result, self.panel
        if got is None:
            return
        body, key = p.part.currentData() or 1, p.curve.currentData()
        p.graph.show_curve(got.t, got.curve(body, key), next(
            u for k, _t, u in CURVES if k == key))
        self.viewport.remove_drawn(self._ways)
        self._ways = []
        if p.path.isChecked() and self._shown():
            some = got.path(body).astype(float)
            keep = [0]
            size = float(got.job.data["size"])
            for i in range(1, len(some)):
                if np.linalg.norm(some[i] - some[keep[-1]]) > size * 0.004:
                    keep.append(i)
            if len(keep) > 1:
                with self.viewport.collecting() as drawn:
                    self.viewport.draw_tint(_line(some[keep]), PATH, False)
                self._ways = drawn
                self.viewport.on_top(drawn)
        self.viewport.redraw()

    def go_to(self, when: float) -> None:
        got, p = self.result, self.panel
        if got is None or not self.active:
            return
        self._map = self._map or [None]
        self.when = min(max(0.0, when), got.length)
        self._put(got.at(self.when))
        p.graph.set_now(self.when)
        p.slider.blockSignals(True)
        p.slider.setValue(int(round(1000 * self.when / got.length)))
        p.slider.blockSignals(False)
        if self._marks or got.job.data["springs"]:
            self._draw_marks()
        self.viewport.redraw()

    def slid(self, value: int) -> None:
        if self.result is not None:
            self.panel.play.setChecked(False)
            self.go_to(self.result.length * value / 1000.0)

    def _put(self, places: Dict[int, Any]) -> None:
        drawn = getattr(self.host.assembly_ui, "_drawn", None) or {}
        for oid, place in places.items():
            if oid in drawn:
                self.viewport.move_component(oid, place.trsf().Multiplied(
                    drawn[oid].trsf().Inverted()))

    def play(self, on: bool) -> None:
        self._clock.stop()
        self.panel.play.setText("Pause" if on else "Play")
        if on and self.result is not None and self.active:
            if self.when >= self.result.length - 1e-6:
                self.when = 0.0
            self._map = self._map or [None]
            self.chosen()
            self._time.start()
            self._clock.start()

    def _tick(self) -> None:
        if self.result is None or not self.active:
            return self._clock.stop()
        step = self._time.restart() / 1000.0 * self.panel.pace.currentData()
        when = self.when + min(step, 0.25)
        self.go_to(0.0 if when > self.result.length else when)

    def _rest(self) -> None:
        super()._rest()
        if self.panel is not None and self.panel.play.isChecked():
            self.panel.play.setChecked(False)

    def clear_map(self, redraw: bool = True) -> None:
        """The parts back where the model has them."""
        self._rest()
        if self._ways:
            self.viewport.remove_drawn(self._ways)
            self._ways = []
        if self._map:
            self._map = []
            self._put({o.id: o.placement for o in self._entered.active()
                       if o.shape is not None})
            if redraw:
                self.viewport.redraw()

    def drop_result(self) -> None:
        self.result, self.stale = None, False
        self.clear_map()
        if self.panel is not None:
            self.panel.out.setPlainText("")
            self.panel.step.setText("")

    def report(self) -> str:
        out = ["%s: %s" % (self.doc.title, self.study.name), ""]
        return "\n".join(out + (self.result.lines() if self.result else []))


def _line(points):
    """A line through points, as an edge or a wire."""
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakePolygon
    from OCP.gp import gp_Pnt
    made = BRepBuilderAPI_MakePolygon()
    for p in points:
        made.Add(gp_Pnt(*(float(v) for v in p)))
    return made.Wire()


def _sheet(points):
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace
    return BRepBuilderAPI_MakeFace(_line(list(points) + [points[0]])).Face()


def _coil(a: np.ndarray, b: np.ndarray, r: float, turns: int = 9):
    """A spring from one point to another."""
    far = float(np.linalg.norm(b - a))
    if far < 1e-6:
        return None
    d = (b - a) / far
    u = np.cross(d, np.eye(3)[int(np.abs(d).argmin())])
    u /= np.linalg.norm(u)
    v = np.cross(d, u)
    t = np.linspace(0, 1, turns * 14 + 1)
    wide = r * np.clip(np.minimum(t, 1 - t) * 14, 0, 1)
    turn = 2 * np.pi * turns * t
    return _line(a + (d * far) * t[:, None] + wide[:, None] * (
        np.cos(turn)[:, None] * u + np.sin(turn)[:, None] * v))
