"""The Airflow environment: where the air goes inside an enclosure.

Works as Static Simulation does, beside which it stands: in from the
Environments tab, fans and vents put on by clicking the rims of their
openings, Simulate, and out with Finish.  The answer is drawn inside the
model, which turns to glass: paths the air follows, a slice of its speed
or its age, and the pockets where the same air stays.
"""
from __future__ import annotations

import threading
from typing import Any, Dict, List, Optional

import numpy as np
from PySide6 import QtCore, QtGui, QtWidgets

from ..core import kernel
from ..simulation import airflow as air
from ..simulation import airflow_view as view
from ..simulation import study as core
from . import i18n, icons
from .cadform import Choice, Summary, heading
from .drawing_forms import bottom_row
from .reportview import ReportView
from .sim_guide import Guide, Step
from .simulation_ui import Legend, Simulation
from .theme import C
from .widgets import FormRows, SelectionField

BLOWS, LETS, STAYS = "#1f7ac2", "#2e8b57", "#e0701a"
GLOWS = "#d1401a"
ICONS = {air.BLOWER: "air_fan", air.OPENING: "air_vent",
         air.WARM: "sim_heat"}
WHAT = {air.BLOWER: "Air driven through an opening: a fan, a blower or a "
                    "hose, blowing in or drawing out",
        air.OPENING: "An opening the air goes through by itself, a whole "
                     "grille of them if you like",
        air.WARM: "A part that gives off heat, a chip or a motor: how warm "
                  "it gets in this air is worked out too"}
PATHS, SPEED, AGE, HEAT = "paths", view.SPEED, view.AGE, view.HEAT
STEPS = 16                              # pictures from one head to the next
FINENESS = (("draft", "Draft", 0.3), ("normal", "Normal", 1.0),
            ("fine", "Fine", 3.5))


class OpeningDialog(QtWidgets.QDialog):
    """A fan or a vent: which opening, how much, which way."""

    def __init__(self, ui: "Airflow", kind: str,
                 item: Optional[air.Opening] = None) -> None:
        super().__init__(ui.host)
        self.ui, self.editing = ui, item is not None
        self.item = air.Opening.from_dict(item.to_dict()) if item \
            else air.Opening(kind, flow="5" if kind == air.WARM else "2")
        kind = self.item.kind
        self.setWindowTitle(air.LABELS[kind])
        self.setWindowIcon(icons.icon(ICONS[kind], 24))
        self.setWindowFlags(QtCore.Qt.Tool | QtCore.Qt.WindowTitleHint
                            | QtCore.Qt.WindowCloseButtonHint)
        self.setAttribute(QtCore.Qt.WA_DeleteOnClose)
        self.setMinimumWidth(340)
        root = QtWidgets.QVBoxLayout(self)
        root.setContentsMargins(12, 12, 12, 10)
        root.setSpacing(9)
        root.addLayout(heading(
            air.LABELS[kind], ICONS[kind], WHAT[kind] + (
                ".\n\nClick any face of the part." if kind == air.WARM else
                ".\n\nClick an edge "            "of the opening: its whole rim is taken. More openings can "
            "share one %s. A flat face will do too." % air.LABELS[
                kind].lower())))
        form = self.form = FormRows()
        root.addWidget(form)
        self.pick = SelectionField(
            "Click the part that is warm" if kind == air.WARM
            else "Click the rim of the opening")
        self.pick.set_picking(True)
        self.pick.cleared.connect(self.clear)
        form.add("Part" if kind == air.WARM else "Opening", self.pick)
        self.flow = self.unit = self.way = None
        if kind == air.BLOWER:
            self.flow = QtWidgets.QLineEdit(self.item.flow)
            self.flow.setToolTip("A number or an expression, parameters too")
            self.unit = QtWidgets.QComboBox()
            self.unit.addItems(list(air.UNITS))
            self.unit.setCurrentText(self.item.unit)
            held = QtWidgets.QWidget()
            line = QtWidgets.QHBoxLayout(held)
            line.setContentsMargins(0, 0, 0, 0)
            line.addWidget(self.flow, 1)
            line.addWidget(self.unit)
            form.add("Flow", held)
            self.way = Choice((("in", "Blows in"), ("out", "Draws out")))
            self.way.set_value("out" if self.item.out else "in")
            form.add("Direction", self.way)
            self.flow.textChanged.connect(self.changed)
            self.unit.currentIndexChanged.connect(self.changed)
            self.way.changed.connect(self.changed)
        if kind == air.WARM:
            self.flow = QtWidgets.QLineEdit(self.item.flow)
            self.flow.setToolTip("Watts: a number or an expression, "
                                 "parameters too")
            form.add("Heat, W", self.flow)
            self.flow.textChanged.connect(self.changed)
        self.name = QtWidgets.QLineEdit(self.item.name)
        self.name.setPlaceholderText(air.LABELS[kind])
        form.add("Name", self.name)
        self.summary = Summary()
        root.addWidget(self.summary)
        self.said = QtWidgets.QLabel("")
        self.said.setWordWrap(True)
        root.addWidget(self.said)
        self.again = QtWidgets.QPushButton("Add, then next")
        self.again.setAutoDefault(False)
        self.again.clicked.connect(self.apply)
        self.again.setVisible(not self.editing)
        buttons = bottom_row(self, root, "", self.again)
        self.ok = buttons.button(QtWidgets.QDialogButtonBox.Ok)
        self.ok.setText("Save" if self.editing else
                        "Add %s" % air.LABELS[kind].lower())
        self.changed()

    def clear(self) -> None:
        self.item.targets = []
        self.changed()

    def take(self, targets: List[core.Target]) -> None:
        """The rim or the face clicked: on, or off again."""
        held = self.item.targets
        same = [t for t in held if any(t.same_as(n) for n in targets)]
        if same:
            self.item.targets = [t for t in held if t not in same]
        elif held and targets[0].ref.kind != held[0].ref.kind:
            # a near miss of an edge must not cost the rims picked so far
            self.ui.say("That is a%s. Clear the opening first to use it."
                        % (" face" if targets[0].ref.kind == "face"
                           else "n edge"))
            return
        else:
            self.item.targets = held + list(targets)
        self.changed()

    def store(self) -> None:
        self.item.name = self.name.text().strip()
        if self.flow is not None:
            self.item.flow = self.flow.text().strip()
        if self.unit is not None:
            self.item.unit = self.unit.currentText()
            self.item.out = self.way.value() == "out"

    def problem(self) -> str:
        """Why it cannot be kept yet, or nothing; and what it comes to."""
        self.store()
        self.summary.say()
        if not self.item.targets:
            return "Click a face of the part in the model." \
                if self.item.kind == air.WARM \
                else "Click an edge of the opening in the model."
        try:
            if self.item.kind == air.WARM:
                self.summary.say("%.4g W" % air.watts_of(
                    self.ui.doc, self.item), "from all through the part")
                return ""
            some, _out = air.sheets(self.ui.doc, self.item.targets)
            area = sum(air._area(air.triangles(s, 0.05)) for s in some)
            words = ["%d openings" % len(some) if len(some) > 1 else "",
                     "%.4g mm\u00b2" % area]
            if self.flow is not None:
                litres = air.litres_of(self.ui.doc, self.item)
                words += ["%.3g l/s" % litres,
                          "%.2g m/s" % (litres * 1000.0 / area)]
            self.summary.say(*words)
        except core.StudyError as exc:
            return str(exc)[:1].upper() + str(exc)[1:] + "."
        return ""

    def changed(self, *_a) -> None:
        n = len(self.item.targets)
        self.pick.set_count(n, self.item.targets[0].ref.kind if n else "edge")
        why = self.problem()
        self.ok.setEnabled(not why)
        self.again.setEnabled(not why)
        self.said.setText(why)
        self.said.setVisible(bool(why))
        self.said.setStyleSheet("color: %s;" % (C.text_dim if not n
                                                else C.warn))
        self.ui.preview(self.item)

    def apply(self) -> bool:
        if self.problem():
            return False
        self.ui.keep_item(self.item)
        was = self.item
        self.item = air.Opening(was.kind, flow=was.flow, unit=was.unit,
                                out=was.out)
        self.name.setText("")
        self.changed()
        return True

    def accept(self) -> None:
        if self.problem():
            return
        self.ui.keep_item(self.item)
        super().accept()

    def done(self, result: int) -> None:
        self.ui.dialog_closed(self)
        super().done(result)


class GridDialog(QtWidgets.QDialog):
    """How fine the air is divided."""

    def __init__(self, ui: "Airflow") -> None:
        super().__init__(ui.host)
        self.setWindowTitle("Fineness")
        root = QtWidgets.QVBoxLayout(self)
        root.setContentsMargins(12, 12, 12, 10)
        root.setSpacing(9)
        root.addLayout(heading("Fineness", "sim_mesh", "The space is "
                               "divided into cubes. Solved on a rougher "
                               "grid first, and it says when the two do "
                               "not agree."))
        form = FormRows()
        root.addWidget(form)
        self.fine = Choice([(key, words) for key, words, _v in FINENESS])
        self.fine.set_value(min(FINENESS, key=lambda f: abs(
            f[2] - ui.study.fineness))[0])
        form.add("Grid", self.fine)
        self.summary = Summary()
        root.addWidget(self.summary)
        self.air = QtWidgets.QLineEdit(ui.study.air)
        self.air.setToolTip("How warm the air is that comes in, and that is "
                            "outside: for the heat sources")
        form.add("Air outside, \u00b0C", self.air)
        bottom_row(self, root)
        shape = ui.whole_shape()

        def show_size(*_a):
            if shape is None:
                return
            box = np.array(kernel.bounding_box(shape))
            size = air.cube(air.Model([], [], box[:3], box[3:]), self.value())
            self.summary.say("Cubes of %.2g mm" % size,
                             "walls and slots thinner than that are rough")
        self.fine.changed.connect(show_size)
        show_size()

    def value(self) -> float:
        return next(v for key, _w, v in FINENESS if key == self.fine.value())


class AirPanel(QtWidgets.QWidget):
    """What the study has, what is shown of the answer, and its numbers."""

    def __init__(self, ui: "Airflow") -> None:
        super().__init__()
        self.ui = ui
        self.setMinimumWidth(300)
        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(6, 6, 6, 6)
        self.name = QtWidgets.QComboBox()
        self.name.setToolTip("Every layout you want to compare is a study")
        self.name.activated.connect(
            lambda _i: ui.open(self.name.currentText()))
        layout.addWidget(self.name)
        self.guide = Guide(ui.simulate)
        layout.addWidget(self.guide)
        self.tree = QtWidgets.QTreeWidget()
        self.tree.setHeaderHidden(True)
        self.tree.setMinimumHeight(100)
        self.tree.itemDoubleClicked.connect(
            lambda row, _c: ui.edit(row.data(0, QtCore.Qt.UserRole)))
        self.tree.setContextMenuPolicy(QtCore.Qt.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self._menu)
        layout.addWidget(self.tree, 1)
        self.results = QtWidgets.QWidget()
        inner = QtWidgets.QVBoxLayout(self.results)
        inner.setContentsMargins(0, 0, 0, 0)
        self.what = Choice((
            (PATHS, "Paths", "The ways the air goes, coloured by its speed"),
            (SPEED, "Speed", "A slice through the space, by speed"),
            (AGE, "Age", "A slice, by how long the air has been inside: 1 "
                         "is one change of air"),
            (HEAT, "Heat", "How warm the parts and the air are")))
        inner.addWidget(self.what)
        # how the paths are coloured, and whether the air is seen going
        self.trail = QtWidgets.QWidget()
        line = QtWidgets.QHBoxLayout(self.trail)
        line.setContentsMargins(0, 0, 0, 0)
        self.by = Choice(((SPEED, "By speed"),
                          (HEAT, "By heat", "How warm the air is on "
                                                   "its way")))
        self.play = QtWidgets.QPushButton("Play")
        self.play.setCheckable(True)
        self.play.setToolTip("See the air go: slow where it is slow")
        self.play.toggled.connect(ui.play)
        line.addWidget(self.by, 1)
        line.addWidget(self.play)
        inner.addWidget(self.trail)
        self.cut = QtWidgets.QWidget()
        line = QtWidgets.QHBoxLayout(self.cut)
        line.setContentsMargins(0, 0, 0, 0)
        self.axis = Choice((("0", "X"), ("1", "Y"), ("2", "Z")))
        self.axis.set_value("1")
        self.axis.setMaximumWidth(110)
        self.slider = QtWidgets.QSlider(QtCore.Qt.Horizontal)
        self.slider.setRange(0, 100)
        self.slider.setValue(50)
        self.slider.setToolTip("Moves the slice through the model")
        self.where = QtWidgets.QLabel("")
        self.where.setMinimumWidth(56)
        line.addWidget(self.axis)
        line.addWidget(self.slider, 1)
        line.addWidget(self.where)
        inner.addWidget(self.cut)
        self.stale = QtWidgets.QCheckBox("Show stale air")
        self.stale.setChecked(True)
        self.stale.setToolTip("Orange: air more than %g changes old. Fresh "
                              "air hardly gets there" % air.STALE)
        inner.addWidget(self.stale)
        self.legend = Legend()
        inner.addWidget(self.legend)
        layout.addWidget(self.results)
        # a slider dragged asks once it rests a moment
        self.later = QtCore.QTimer(self)
        self.later.setSingleShot(True)
        self.later.setInterval(40)
        self.later.timeout.connect(ui.show_result)
        for signal in (self.what.changed, self.by.changed, self.axis.changed,
                       self.slider.valueChanged, self.stale.toggled):
            signal.connect(lambda *_a: self.later.start())
        self.step = QtWidgets.QLabel("")
        self.step.setWordWrap(True)
        self.stop = QtWidgets.QPushButton("Stop")
        self.stop.clicked.connect(ui.stop)
        row = QtWidgets.QHBoxLayout()
        row.addWidget(self.step, 1)
        row.addWidget(self.stop)
        layout.addLayout(row)
        self.out = ReportView("", self)
        self.out.setMinimumHeight(140)
        layout.addWidget(self.out, 2)

    def sync(self) -> None:
        ui, s = self.ui, self.ui.study
        self.name.clear()
        names = [k.name for k in ui._studies()] or [s.name]
        if s.name not in names:
            names.append(s.name)
        self.name.addItems(names)
        self.name.setCurrentText(s.name)
        self.tree.clear()
        for title, kind in (("Fans", air.BLOWER), ("Vents", air.OPENING),
                            ("Heat", air.WARM)):
            head = QtWidgets.QTreeWidgetItem(self.tree, [title])
            for o in s.openings:
                if o.kind != kind:
                    continue
                text = o.name
                if kind == air.BLOWER:
                    text += "  (%s %s %s)" % (o.flow, o.unit,
                                              i18n.tr(
                        "blowing out" if o.out else "blowing in"))
                if kind == air.WARM:
                    text += "  (%s W)" % o.flow
                row = QtWidgets.QTreeWidgetItem(head, [text])
                row.setIcon(0, icons.icon(ICONS[kind], 16))
                row.setData(0, QtCore.Qt.UserRole, o.id)
                if o.suppressed:
                    row.setForeground(0, QtGui.QColor(C.text_dim))
            head.setExpanded(True)
        fine = min(FINENESS, key=lambda f: abs(f[2] - s.fineness))[1]
        row = QtWidgets.QTreeWidgetItem(self.tree, [
            "Grid  (%s)" % i18n.tr(fine).lower()])
        row.setData(0, QtCore.Qt.UserRole, -2)
        if any(o.kind == air.WARM for o in s.openings):
            row = QtWidgets.QTreeWidgetItem(self.tree, [
                "Air outside  (%s \u00b0C)" % s.air])
            row.setData(0, QtCore.Qt.UserRole, -2)
        i18n.rows(self.tree)
        self.sync_run()

    def sync_run(self) -> None:
        ui = self.ui
        self.stop.setVisible(ui.running)
        self.results.setVisible(ui.result is not None)
        self.out.setVisible(ui.result is not None)
        self.guide.show_steps(ui.steps(), ui.running)
        warm = ui.result is not None and ui.result.t is not None
        self.what.buttons[HEAT].setVisible(warm)
        self.by.setVisible(warm)
        if not warm:
            self.by.set_value(SPEED)
        if not warm and self.what.value() == HEAT:
            self.what.set_value(PATHS)
        if ui.result is not None and not ui.running:
            self.step.setText("The model or the study has changed since: "
                              "Simulate again." if ui.stale else "")
            self.step.setStyleSheet("color: %s;" % C.warn)

    def _menu(self, pos) -> None:
        row = self.tree.itemAt(pos)
        key = row.data(0, QtCore.Qt.UserRole) if row is not None else None
        if key is not None:
            self.menu(key).exec(self.tree.viewport().mapToGlobal(pos))

    def menu(self, key: int) -> QtWidgets.QMenu:
        menu = QtWidgets.QMenu(self)
        menu.addAction("Edit...", lambda: self.ui.edit(key))
        if key > 0:
            o = self.ui.study.item(key)
            menu.addAction("Unsuppress" if o.suppressed else "Suppress",
                           lambda: self.ui.suppress(key))
            menu.addAction("Delete", lambda: self.ui.delete_item(key))
        return menu


class Airflow(Simulation):
    """The environment, for the main window."""

    TITLE = "Airflow"

    def __init__(self, host) -> None:
        super().__init__(host)
        self.study = air.AirStudy()
        # what came out of each study, and which of those are out of date
        self.kept: Dict[str, air.AirResult] = {}
        self.old: set = set()
        self._glass: List[Any] = []

    def _tab(self) -> str:
        from . import main_window as mw
        return mw.TAB_AIRFLOW

    def _studies(self) -> List[air.AirStudy]:
        return air.studies_of(self.doc)

    def _blank(self, fresh: bool = False) -> air.AirStudy:
        """A new study starts as a copy of this one: the point of a second
        is to move one vent and compare."""
        if not fresh:
            return air.AirStudy()
        out = air.AirStudy.from_dict(self.study.to_dict())
        out.name = air.fresh_name(self.doc)
        return out

    def _make_panel(self) -> AirPanel:
        return AirPanel(self)

    def steps(self) -> List[Step]:
        def some(kind):
            return [o.name for o in self.study.openings
                    if o.kind == kind and not o.suppressed]

        def offer(kind, name):
            return [(ICONS[kind], name, WHAT[kind],
                     lambda: self.add(kind))]
        fans, vents, warm = (some(k) for k in (
            air.BLOWER, air.OPENING, air.WARM))
        return [
            Step("What blows the air", bool(fans), said=", ".join(fans[:4]),
                 help="Click the edge of the hole the fan sits in, and say "
                      "how much it blows.",
                 buttons=offer(air.BLOWER, "Fan")),
            Step("Where the air gets out, or in", bool(vents),
                 said=", ".join(vents[:4]),
                 help="Click the edges of the holes, a whole grille at once "
                      "if you like.",
                 buttons=offer(air.OPENING, "Vent")),
            Step("What gets warm", True, said=", ".join(warm[:4])
                 or "Only if you want to know how hot it gets",
                 buttons=offer(air.WARM, "Heat Source"))]

    # -- studies

    def enter(self) -> bool:
        if not self.active:
            self.kept, self.old = {}, set()
        return super().enter()

    def open(self, name: str) -> None:
        previous = self.study
        super().open(name)
        if self.study is previous:
            return
        if name == previous.name:
            # A replacement with the same name invalidates the cached run.
            self.kept.pop(name, None)
            self.old.discard(name)
        else:
            self._bring_back()

    def new(self) -> None:
        super().new()
        self._bring_back()

    def rename(self, name: str = "") -> None:
        was = self.study.name
        super().rename(name)
        if self.study.name != was and was in self.kept:
            self.kept[self.study.name] = self.kept.pop(was)

    def delete_study(self) -> None:
        self.kept.pop(self.study.name, None)
        super().delete_study()
        self._bring_back()

    def _bring_back(self) -> None:
        self.result = self.kept.get(self.study.name)
        self.stale = self.study.name in self.old
        self.panel.sync_run()
        if self.result is not None:
            self._tell()
            self.show_result()

    def _outdated(self) -> None:
        if self.study.name in self.kept:
            self.old.add(self.study.name)
        super()._outdated()

    def model_changed(self) -> None:
        if self.active and self.doc is self.host.active_document:
            self.old |= set(self.kept)
        super().model_changed()

    # -- openings

    def add(self, kind: str) -> OpeningDialog:
        return self._open_dialog(OpeningDialog(self, kind))

    def edit(self, key: Optional[int]):
        if key == -2:
            return self.settings()
        item = self.study.item(key) if key else None
        if item is not None:
            return self._open_dialog(OpeningDialog(self, item.kind, item))
        return None

    def settings(self) -> None:
        dialog = GridDialog(self)
        if dialog.exec() == QtWidgets.QDialog.Accepted:
            self.doc.push_undo()
            self.study.fineness = dialog.value()
            self.study.air = dialog.air.text().strip() or "22"
            self._keep()

    def on_selection(self) -> None:
        if self._taking or self.dialog is None:
            return
        rims = self.rims()
        self._taking = True
        try:
            self.viewport.clear_selection()
        finally:
            self._taking = False
        for rim in rims:
            self.dialog.take(rim)

    def rims(self) -> List[List[core.Target]]:
        """What is picked, an edge standing for the whole of its rim."""
        some = []
        if self.in_assembly:
            for oid, shape in self.viewport.selected_component_shapes():
                occurrence = self.doc.occurrence(oid)
                if occurrence is not None:
                    some.append((occurrence.unplaced(shape), oid))
        else:
            some = [(s, 0) for s in self.viewport.selected_shapes()]
        out = []
        for shape, oid in some:
            if shape.ShapeType() == kernel.TopAbs_VERTEX:
                continue
            if self.dialog is not None and self.dialog.item.kind == air.WARM:
                if shape.ShapeType() == kernel.TopAbs_FACE:
                    out.append([core.capture(self.doc, shape, oid)])
                continue
            rim = [core.capture(self.doc, s, oid)
                   for s in air.rim_of(self.doc, shape, oid)]
            if rim and None not in rim:
                out.append(rim)
        return out

    def _draw_marks(self) -> None:
        """Every opening closed with a coloured sheet, and which way a fan
        blows."""
        self._clear_marks()
        if not self.active:
            return
        items = [o for o in self.study.openings if not o.suppressed]
        if self._preview is not None:
            items = [o for o in items if o.id != self._preview.id] \
                + [self._preview]
        try:
            box = np.array(kernel.bounding_box(self.whole_shape()))
        except Exception:                               # noqa: BLE001
            return
        size, middle = float((box[3:] - box[:3]).max()), \
            (box[:3] + box[3:]) / 2
        tops = []
        with self.viewport.collecting() as drawn:
            for o in items:
                if not o.targets:
                    continue
                if o.kind == air.WARM:
                    for target in o.targets if not self._map else ():
                        shape = core.placed(self.doc, target)
                        if shape is not None:
                            self.viewport.draw_tint(shape, GLOWS, False)
                    continue
                try:
                    some, out = air.sheets(self.doc, o.targets)
                except core.StudyError:
                    continue
                colour = BLOWS if o.kind == air.BLOWER else LETS
                for sheet in some:
                    self.viewport.draw_tint(sheet, colour, False)
                if o.kind != air.BLOWER:
                    continue
                tris = air.triangles(some[0], 0.05)
                at = tris.mean((0, 1))
                way = out if out is not None else air._way(tris)
                if out is None and way @ (middle - at) < 0:
                    way = -way
                length = size * 0.14
                start = at if o.out else at - way * length
                tops += self.viewport.draw_arrow(
                    tuple(start), tuple(-way if o.out else way), colour,
                    length, preview=False) or []
        self._marks = drawn
        self.viewport.on_top([d for d in tops if d is not None])
        self.viewport.redraw()

    # -- solving

    def simulate(self, wait: bool = False) -> bool:
        if self.running or not self.active:
            return False
        if self.dialog is not None:
            self.dialog.close()
        self.failed = ""
        study = air.AirStudy.from_dict(self.study.to_dict())
        QtWidgets.QApplication.setOverrideCursor(QtCore.Qt.WaitCursor)
        try:
            model = air.model_of(self.doc, study)
        except Exception as exc:                        # noqa: BLE001
            self._on_finished(exc)
            return False
        finally:
            QtWidgets.QApplication.restoreOverrideCursor()
        self.running, self.stale = True, False
        self._runs = study.name
        self.old.discard(study.name)
        self.panel.step.setStyleSheet("")
        self._on_step("Finding the space inside")
        self.panel.sync_run()

        def work() -> None:
            try:
                got = air.work(model, study, self.stepped.emit,
                               self._started)
            except Exception as exc:                    # noqa: BLE001
                got = exc
            self.finished.emit(got)
        if wait:
            work()
        else:
            threading.Thread(target=work, daemon=True).start()
        return True

    def _done(self, got: air.AirResult) -> None:
        self.kept[self._runs] = got
        if self._runs != self.study.name:
            self.result = self.kept.get(self.study.name)
            self.panel.sync_run()
            self.panel.step.setText("%s is done." % self._runs)
            return
        self._tell()
        self.panel.sync_run()
        self.show_result()
        self.say("%.1f%% of the air is stale, changed every %.2g s" % (
            got.summary["stale"], got.summary["change"])
            if got.t is None else "%s gets to %.0f \u00b0C" % (
                lambda b: (b["name"], b["high"]))(max(
                    got.summary["warm"]["bodies"], key=lambda b: b["high"])))

    def _tell(self) -> None:
        """The numbers, and beside them those of the other studies."""
        lines = self.result.lines()
        others = [(n, r) for n, r in self.kept.items()
                  if n != self.study.name]
        if others:
            lines += ["", "Compared"]
            for name, r in [(self.study.name, self.result)] + others:
                lines.append("%s: %.1f%% stale, %.2f changes old%s%s" % (
                    name, r.summary["stale"], r.summary["age"],
                    "" if r.t is None else ", up to %.0f \u00b0C"
                    % r.summary["warm"]["high"],
                    ", out of date" if name in self.old else ""))
        self.panel.out.setPlainText("\n".join(
            s[:1].upper() + s[1:] for s in map(i18n.tr, lines)))

    # -- results

    def show_result(self) -> None:
        if self.result is None or not self.active:
            return
        self._rest()
        if self._map:
            self.viewport.remove_drawn(self._map)
            self._map = []
        got, p, vp = self.result, self.panel, self.viewport
        what = p.what.value()
        p.cut.setVisible(what != PATHS)
        p.trail.setVisible(what == PATHS)
        if not self._glass:
            vp.set_bodies_shown(False)
            with vp.collecting() as drawn:
                vp.draw_ghost(self.whole_shape(), "#4a6072", 0.955)
            self._glass = drawn
        with vp.collecting() as drawn:
            if what == PATHS:
                shown = view.paths(got, what=p.by.value())
            else:
                shown, where = view.slice_at(
                    got, int(p.axis.value()), p.slider.value() / 100.0, what)
                p.where.setText("%.4g mm" % where)
            vp.draw_colour_mesh(shown.points, shown.triangles,
                                shown.colours)
            if HEAT in (what, p.by.value() if what == PATHS else ""):
                skins = view.parts_inside(
                    got, shown.high - shown.low)
                if len(skins.triangles):
                    vp.draw_colour_mesh(skins.points, skins.triangles,
                                        skins.colours)
            p.stale.setVisible(what != HEAT)
            if what != HEAT and p.stale.isChecked():
                points, tris = view.pockets(got)
                if len(tris):
                    colour = QtGui.QColor(STAYS)
                    for ais in vp.draw_colour_mesh(points, tris, np.tile(
                            [colour.redF(), colour.greenF(), colour.blueF()],
                            (len(points), 1))):
                        vp.context.SetTransparency(ais, 0.45, False)
        self._map = drawn
        p.legend.show_bands(shown, i18n.tr(view.TITLES[
            p.by.value() if what == PATHS else what])
            + i18n.tr(", and over" if what == PATHS and p.by.value() == HEAT
               else ""))
        self._draw_marks()
        if what == PATHS and p.play.isChecked():
            self.play(True)

    def play(self, on: bool) -> None:
        """Heads that go along the paths with the air, round and round."""
        self._rest()
        p = self.panel
        if on and self.result is not None and self._map \
                and p.what.value() == PATHS:
            for shown in view.moving(self.result, STEPS, p.by.value()):
                with self.viewport.collecting() as drawn:
                    self.viewport.draw_colour_mesh(
                        shown.points, shown.triangles, shown.colours)
                self.viewport.show_drawn(drawn, False)
                self._frames.append(drawn)
            self._at = 0
            self._tick()
            self._clock.start()
        self.viewport.redraw()

    def _tick(self) -> None:
        if not self._frames:
            return self._clock.stop()
        was, self._at = self._at, (self._at + 1) % len(self._frames)
        self.viewport.show_drawn(self._frames[self._at], True)
        self.viewport.show_drawn(self._frames[was], False)
        self.viewport.redraw()

    def clear_map(self, redraw: bool = True) -> None:
        if self._glass:
            self.viewport.remove_drawn(self._glass)
            self._glass = []
            if not self._map:
                self.viewport.set_bodies_shown(True)
        super().clear_map(redraw)

    def report(self) -> str:
        out = ["%s: %s" % (self.doc.title, self.study.name), ""]
        return "\n".join(out + (self.result.lines() if self.result else []))
