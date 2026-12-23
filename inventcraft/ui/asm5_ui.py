"""The window's side of the assembly tools (core/asmtools.py): Assemble by
Port and Fit Automatically, Place Patterned, Stack, Pattern Component,
Mirror Components, Limits and Drive, Motion joints, Representations,
Flexible sub-assemblies, assembly holes, cutouts, holes from another part,
keep-outs, and the list of all of them.

Each dialog does its work in ``apply()``, so a test or a script can fill
it in and apply it without clicking.
"""
from __future__ import annotations

import csv
import heapq
import os
from typing import Any, Dict, List, Optional, Sequence

from PySide6 import QtCore, QtWidgets

from ..core import asmtools, kernel, ports as portlib
from ..core.constraints3d import Placement
from . import icons

DIRECTIONS = (("-Z", (0, 0, -1)), ("+Z", (0, 0, 1)), ("-X", (-1, 0, 0)),
              ("+X", (1, 0, 0)), ("-Y", (0, -1, 0)), ("+Y", (0, 1, 0)))
AXES = (("X", (1, 0, 0)), ("Y", (0, 1, 0)), ("Z", (0, 0, 1)))


def _num(text: str, fallback: float = 0.0) -> float:
    try:
        return float(str(text).replace(",", "."))
    except ValueError:
        return fallback


class _Form(QtWidgets.QDialog):
    """A small form with OK and Cancel; OK runs apply()."""

    def __init__(self, tools: "AssemblyTools", title: str, icon: str = ""):
        super().__init__(tools.host)
        self.tools = tools
        self.setWindowTitle(title)
        if icon:
            self.setWindowIcon(icons.icon(icon, 24))
        self.layout_ = QtWidgets.QVBoxLayout(self)
        self.form = QtWidgets.QFormLayout()
        self.layout_.addLayout(self.form)
        self.note = QtWidgets.QLabel("")
        self.note.setWordWrap(True)
        self.note.setProperty("hint", True)
        self.layout_.addWidget(self.note)
        self.buttons = QtWidgets.QDialogButtonBox(
            QtWidgets.QDialogButtonBox.Ok | QtWidgets.QDialogButtonBox.Cancel)
        self.buttons.accepted.connect(self._ok)
        self.buttons.rejected.connect(self.reject)
        self.layout_.addWidget(self.buttons)
        self.result_value: Any = None

    @property
    def doc(self):
        return self.tools.doc

    def line(self, label: str, text: str = "", tip: str = ""
             ) -> QtWidgets.QLineEdit:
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


# ------------------------------------------------------------------ ports

class PortDialog(_Form):
    """Assemble by Port: a port of the component to move onto a port of
    another; Fit Automatically finds the pair."""

    def __init__(self, tools, moving: int = 0):
        super().__init__(tools, "Assemble by Port", "by_port")
        self.moving = self.components("Move", moving)
        self.moving_port = self.combo("Its port", [])
        self.target = self.components("Onto", self._other(moving))
        self.target_port = self.combo("Its port", [])
        self.suggestions = self.combo("Suggested pairs", [])
        self.suggestions.activated.connect(self._select_pair)
        self.locator = self.combo("Second hole", [])
        self.locator.addItem("Leave rotation free")
        self.locator.setEnabled(False)
        self.moving_port.currentIndexChanged.connect(self._second_holes)
        self.target_port.currentIndexChanged.connect(self._second_holes)
        self.offset = self.line("Offset", "0", "How far apart the two are "
                                "along the axis; in, for a positive value")
        self.flip = QtWidgets.QCheckBox("The other way round")
        self.form.addRow("", self.flip)
        self.locator.currentIndexChanged.connect(self._lock_offset)
        fit = self.buttons.addButton("Fit Automatically",
                                     QtWidgets.QDialogButtonBox.ActionRole)
        fit.setToolTip("Put it where it fits, the closest free hole or "
                       "shaft its size, without picking")
        fit.clicked.connect(self._fit)
        self.moving.currentIndexChanged.connect(self._fill)
        self.target.currentIndexChanged.connect(self._fill)
        self.note.setText("A port is where a part connects: the end of a "
                          "shaft, the mouth of a hole, a face a library "
                          "part names. Bores and shafts go together; "
                          "a face onto a face. Click them in the view: "
                          "the one to move, then where it goes.")
        self.note.setWordWrap(True)
        self._fill()
        # picked in the view: the moving part's port, then the target's
        from .inspect6_ui import _ViewPick
        kinds = ("bore", "shaft", "face", "connector")
        self.pick_moving = _ViewPick(self, self.moving, self.moving_port,
                                     kinds, self._picked_moving,
                                     "Pick the port to move",
                                     flat_ports=True)
        self.pick_target = _ViewPick(self, self.target, self.target_port,
                                     kinds, None, "Pick where it goes",
                                     flat_ports=True)
        QtCore.QTimer.singleShot(
            0, lambda: self.pick_moving.button.setChecked(True))

    # what _ViewPick asks of the window it sits in
    @property
    def host(self):
        return self.tools.host

    def say(self, lines) -> None:
        self.note.setText(" ".join(lines))

    def ports_of(self, combo, oid, kinds=()) -> None:
        self._ports(combo, oid)

    def _picked_moving(self, _oid, _name) -> None:
        self.pick_target.button.setChecked(True)

    def done(self, result) -> None:
        for pick in (getattr(self, "pick_moving", None),
                     getattr(self, "pick_target", None)):
            if pick is not None:
                pick.close()
        super().done(result)

    def _other(self, oid: int) -> int:
        return next((o.id for o in self.doc.occurrences if o.id != oid), 0)

    def _ports(self, combo, oid) -> None:
        combo.clear()
        occ = self.doc.occurrence(oid)
        for port in asmtools.ports_of(self.doc, occ) if occ else []:
            combo.addItem(port.describe(), port.name)

    def _fill(self) -> None:
        self._ports(self.moving_port, self.moving.currentData())
        self._ports(self.target_port, self.target.currentData())
        self.suggestions.clear()
        moving, target = self.moving.currentData(), self.target.currentData()
        self.suggestions.addItem("Select a pair to fill both ports")
        if not moving or not target or moving == target:
            return
        pairs = asmtools.fit_candidates(self.doc, moving, target, align_bores=True)
        for _, a, _, b, distance, dot in heapq.nsmallest(
                12, pairs, key=lambda row: (row[0], row[5])):
            label = "%s → %s   ·   %.2f mm apart" % (a.name, b.name, distance)
            if a.kind == b.kind == portlib.BORE:
                label += "   ·   align holes"
            self.suggestions.addItem(label, (a.name, b.name))
        if self.suggestions.count() == 1:
            self.suggestions.setItemText(0, "No free round pairs within 1 mm")

    def _lock_offset(self, index):
        self.offset.setEnabled(index <= 0)
        self.flip.setEnabled(index <= 0)

    def _second_holes(self):
        self.suggestions.setCurrentIndex(0)
        self.locator.clear()
        self.locator.addItem("Leave rotation free")
        self.locator.setEnabled(False)
        moving = self.doc.occurrence(self.moving.currentData())
        target = self.doc.occurrence(self.target.currentData())
        if not moving or not target or moving is target or moving.grounded or moving.follows:
            return
        a = portlib.find(asmtools.ports_of(self.doc, moving), self.moving_port.currentData() or "")
        b = portlib.find(asmtools.ports_of(self.doc, target), self.target_port.currentData() or "")
        if not a or not b or abs(a.diameter - b.diameter) > 1:
            return
        used = asmtools.used_ports(self.doc)
        if a.name in used.get(moving.id, ()) or b.name in used.get(target.id, ()):
            return
        matches = asmtools.locating_pairs(self.doc, moving, a, target, b)
        for p, q, pitch, _ in heapq.nlargest(12, matches, key=lambda x: (x[2], x[3])):
            self.locator.addItem("%s → %s   ·   %.2f mm pitch" % (p.name, q.name, pitch),
                                 (p.name, q.name))
        self.locator.setEnabled(self.locator.count() > 1)

    def _select_pair(self, index):
        pair = self.suggestions.itemData(index)
        if pair:
            for combo, name in zip((self.moving_port, self.target_port), pair):
                combo.setCurrentIndex(combo.findData(name))
            self.suggestions.setCurrentIndex(index)

    def apply(self):
        second = self.locator.currentData()
        if second:
            moving = self.doc.occurrence(self.moving.currentData())
            target = self.doc.occurrence(self.target.currentData())
            a = portlib.find(asmtools.ports_of(self.doc, moving), self.moving_port.currentData())
            b = portlib.find(asmtools.ports_of(self.doc, target), self.target_port.currentData())
            pairs = asmtools.locating_pairs(self.doc, moving, a, target, b)
            match = next(((p, q) for p, q, _, _ in pairs if (p.name, q.name) == tuple(second)), None)
            if not match:
                raise ValueError("The pair changed. Select the ports again.")
            self.doc.push_undo()
            first, _ = asmtools.locate(self.doc, moving, a, target, b, *match)
            self.tools.solved("Seated the first hole and aligned the second axis.")
            return first
        self.doc.push_undo()
        c = asmtools.connect(self.doc, self.moving.currentData(),
                             self.moving_port.currentData(),
                             self.target.currentData(),
                             self.target_port.currentData(),
                             self.offset.text() or "0", self.flip.isChecked())
        self.tools.solved("Put %s on %s." % (c.a.text, c.b.text))
        return c

    def _fit(self) -> None:
        self.result_value = self.tools.fit(self.moving.currentData())
        if self.result_value is not None:
            self.accept()


class StackDialog(_Form):
    def __init__(self, tools, source: int):
        super().__init__(tools, "Stack", "stack")
        self.source = source
        self.count = self.spin("How many", 4, 2, 200)
        self.axis = self.combo("Along its", [(t, t) for t, _ in AXES])
        self.axis.setCurrentIndex(2)
        self.gap = self.line("Gap", "0")
        self.note.setText("Copies back to back along one of the part's own "
                          "axes, each mated to the one before: washers, "
                          "shims, plates in a pile.")

    def apply(self):
        self.doc.push_undo()
        made = asmtools.stack(self.doc, self.source, self.count.value(),
                              self.axis.currentData(), self.gap.text() or "0")
        self.tools.rebuilt("Stacked %d." % (len(made) + 1))
        return made


class PatternDialog(_Form):
    def __init__(self, tools, sources: Sequence[int]):
        super().__init__(tools, "Pattern Component", "pattern")
        self.sources = list(sources)
        self.kind = self.combo("Pattern", [("In rows", "rect"),
                                           ("Round an axis", "circ")])
        self.count = self.line("Count", "3", "A number, or an expression of "
                               "the assembly's parameters")
        self.spacing = self.line("Spacing", "20")
        self.direction = self.combo("Along", [(t, d) for t, d in AXES])
        self.count2 = self.line("Rows", "1")
        self.spacing2 = self.line("Row spacing", "20")
        self.direction2 = self.combo("Rows along", [(t, d) for t, d in AXES])
        self.direction2.setCurrentIndex(1)
        self.axis = self.combo("Axis", [(t, d) for t, d in AXES])
        self.axis.setCurrentIndex(2)
        self.centre = self.line("Through", "0, 0, 0",
                                "A point the axis goes through, x, y, z")
        self.angle = self.line("Angle", "360", "What they share out; 360 "
                               "goes all the way round")
        self.kind.currentIndexChanged.connect(self._sync)
        self.note.setText("The copies follow their originals: move or "
                          "change an original and they come too.")
        self._sync()

    def _sync(self) -> None:
        circ = self.kind.currentData() == "circ"
        for w in (self.spacing, self.direction, self.count2, self.spacing2,
                  self.direction2):
            w.setEnabled(not circ)
        for w in (self.axis, self.centre, self.angle):
            w.setEnabled(circ)

    def apply(self):
        if not self.sources:
            raise ValueError("Pick the components to pattern first.")
        self.doc.push_undo()
        values = dict(count=asmtools.count_text(self.count.text() or "1"))
        if self.kind.currentData() == "circ":
            values.update(axis=self.axis.currentData(),
                          origin=tuple(_num(v) for v in
                                       self.centre.text().split(",")[:3]),
                          angle=self.angle.text() or "360")
        else:
            values.update(spacing=self.spacing.text() or "20",
                          direction=self.direction.currentData(),
                          count2=asmtools.count_text(
                              self.count2.text() or "1"),
                          spacing2=self.spacing2.text() or "20",
                          direction2=self.direction2.currentData())
        pattern = asmtools.pattern_components(
            self.doc, self.sources, self.kind.currentData(), **values)
        self.tools.rebuilt("%s: %d places." % (pattern.name,
                                               pattern.places()))
        return pattern


class MirrorDialog(_Form):
    def __init__(self, tools, ids: Sequence[int]):
        super().__init__(tools, "Mirror Components", "mirror")
        self.ids = list(ids)
        self.plane = self.combo("About", [("YZ plane", (1, 0, 0)),
                                          ("XZ plane", (0, 1, 0)),
                                          ("XY plane", (0, 0, 1))])
        self.at = self.line("At", "0", "How far along its normal the "
                            "mirror plane is")
        self.note.setText("A part that is its own mirror image is placed "
                          "again; one that is not gets a mirrored part of "
                          "its own beside the assembly.")

    def apply(self):
        if not self.ids:
            raise ValueError("Pick the components to mirror first.")
        self.doc.push_undo()
        n = self.plane.currentData()
        at = _num(self.at.text())
        made = asmtools.mirror_components(
            self.doc, self.ids, tuple(c * at for c in n), n,
            self.doc.base_dir or "")
        self.tools.rebuilt("Mirrored %d." % len(made))
        return made


# --------------------------------------------------------- limits and drive

class LimitsDialog(_Form):
    def __init__(self, tools, constraint_id: int):
        super().__init__(tools, "Limits", "c3d_mate")
        self.constraint = self.doc.constraint(constraint_id)
        self.low = self.line("Least", self.constraint.low,
                             "Blank for no limit")
        self.high = self.line("Most", self.constraint.high,
                              "Blank for no limit")
        self.note.setText("%s is held between these; Drive and dragging "
                          "stop there." % self.constraint.name)

    def apply(self):
        self.doc.push_undo()
        self.constraint.low = self.low.text().strip()
        self.constraint.high = self.high.text().strip()
        self.doc.modified = True
        self.tools.solved("Limits set.")
        return self.constraint


def _drivable(doc) -> List:
    """Every constraint that can be driven, those inside the placed
    sub-assemblies too."""
    from ..core.assembly import AssemblyDocument
    out = [(c.name, c.id) for c in doc.constraints if not c.suppressed]
    for o in doc.occurrences:
        path = doc.component_path(o)
        if o.suppressed or not path or not path.lower().endswith(".icasm"):
            continue
        try:
            sub = AssemblyDocument.load(path)
        except Exception:                               # noqa: BLE001
            continue                                    # not there to read
        out += [("%s / %s" % (o.label, c.name), "%d/%s" % (o.id, c.name))
                for c in sub.constraints if not c.suppressed
                and c.kind in ("mate", "flush", "angle", "insert",
                               "tangent")]
    return out


def _driven_by(doc, data):
    """What a choice of ``_drivable`` stands for."""
    if not isinstance(data, str):
        return data
    oid, name = data.split("/", 1)
    return asmtools.Inside(doc, doc.occurrence(int(oid)), name)


class DriveDialog(_Form):
    """Drive Constraint: step a constraint's value and watch."""

    def __init__(self, tools, constraint_id: int = 0):
        super().__init__(tools, "Drive", "drive")
        self.which = self.combo("Constraint", _drivable(self.doc))
        if constraint_id:
            self.which.setCurrentIndex(max(0, self.which.findData(
                constraint_id)))
        self.start = self.line("From", "0")
        self.end = self.line("To", "90")
        self.steps = self.spin("Steps", 30, 1, 2000)
        self.collisions = QtWidgets.QCheckBox("Stop at a collision")
        self.form.addRow("", self.collisions)
        self.buttons.button(QtWidgets.QDialogButtonBox.Ok).setText("Play")
        self.steps_done: List[asmtools.DriveStep] = []

    def _round(self, c) -> bool:
        """An angle driven outside 0 to 180 has to be measured one way
        round: about the axis its faces turn about, for this drive."""
        ends = (_num(self.start.text()), _num(self.end.text(), 90.0))
        if isinstance(c, asmtools.Inside) or c is None or c.kind != "angle" \
                or c.about or 0.0 <= min(ends) and max(ends) <= 180.0:
            return False
        c.about = asmtools.turn_axis(self.doc, c)
        if c.about is None:
            raise ValueError("past 180 the angle needs what it turns about: "
                             "edit %s and pick its axis" % c.name)
        return True

    def apply(self):
        cid = _driven_by(self.doc, self.which.currentData())
        c = cid if isinstance(cid, asmtools.Inside) else \
            self.doc.constraint(cid)
        lent = self._round(c)
        try:
            return self._drive(cid)
        finally:
            if lent:
                c.about = None

    def _drive(self, cid):
        steps = asmtools.drive(self.doc, cid, _num(self.start.text()),
                               _num(self.end.text(), 90.0),
                               self.steps.value(),
                               collisions=self.collisions.isChecked(),
                               stop_at_clash=self.collisions.isChecked())
        self.steps_done = steps
        self.tools.play(steps)
        clash = next((st for st in steps if st.clashes), None)
        if clash is not None:
            a, b, v = clash.clashes[0]
            self.tools.say("%s runs into %s at %g (%.1f mm3)."
                           % (a, b, clash.value, v))
        elif any(st.unmet for st in steps):
            st = next(st for st in steps if st.unmet)
            self.tools.say("It cannot get to %g: %s does not hold there."
                           % (st.value, st.unmet[0]))
        else:
            self.tools.say("Driven from %g to %g." % (steps[0].value,
                                                      steps[-1].value))
        return steps


class MotionDialog(_Form):
    def __init__(self, tools):
        super().__init__(tools, "Motion", "c3d_angle")
        self.kind = self.combo("Joint", [(asmtools.MOTION_LABELS[k], k)
                                         for k in asmtools.MOTION_KINDS])
        names = [(c.name, c.id) for c in self.doc.constraints]
        self.driver = self.combo("Driving", names)
        self.driven = self.combo("Drives", _drivable(self.doc))
        if len(names) > 1:
            self.driven.setCurrentIndex(1)
        self.ratio = self.line("Ratio", "1", "Gear or belt: turns of the "
                               "driven for one of the driver. Screw: the "
                               "lead. Rack: the pinion's pitch radius. Cam: "
                               "the lift.")
        self.offset = self.line("Plus", "0")
        self.note.setText("One constraint's value set by another's, so a "
                          "drive moves the whole mechanism.")

    def apply(self):
        self.doc.push_undo()
        link = asmtools.add_motion(self.doc, self.kind.currentData(),
                                   self.driver.currentData(),
                                   _driven_by(self.doc,
                                              self.driven.currentData()),
                                   self.ratio.text() or "1",
                                   self.offset.text() or "0")
        self.tools.solved("%s joint added." %
                          asmtools.MOTION_LABELS[link.kind])
        return link


class RepresentationsDialog(QtWidgets.QDialog):
    """Positional representations: the assembly's positions kept by name."""

    def __init__(self, tools):
        super().__init__(tools.host)
        self.tools = tools
        self.setWindowTitle("Representations")
        layout = QtWidgets.QVBoxLayout(self)
        self.list = QtWidgets.QListWidget()
        layout.addWidget(self.list)
        row = QtWidgets.QHBoxLayout()
        for text, slot in (("Activate", self.activate),
                           ("New from Now...", self.new),
                           ("Update", self.update_current),
                           ("Delete", self.delete)):
            b = QtWidgets.QPushButton(text)
            b.clicked.connect(lambda _c=False, f=slot: f())
            row.addWidget(b)
        layout.addLayout(row)
        note = QtWidgets.QLabel(
            "Each keeps the constraints' values and which are on, which "
            "components are in and showing, and where the free ones are: "
            "open and shut, folded and working.")
        note.setWordWrap(True)
        note.setProperty("hint", True)
        layout.addWidget(note)
        self.refresh()

    def refresh(self) -> None:
        doc = self.tools.doc
        self.list.clear()
        names = [asmtools.MASTER] + [n for n in doc.representations
                                     if n != asmtools.MASTER]
        for name in names:
            item = QtWidgets.QListWidgetItem(
                name + ("   (active)" if (doc.representation or
                                          asmtools.MASTER) == name else ""))
            item.setData(QtCore.Qt.UserRole, name)
            self.list.addItem(item)

    def _picked(self) -> str:
        item = self.list.currentItem()
        return item.data(QtCore.Qt.UserRole) if item else ""

    def activate(self, name: str = "") -> None:
        name = name or self._picked()
        doc = self.tools.doc
        if not name:
            return
        if name == asmtools.MASTER and asmtools.MASTER not in \
                doc.representations:
            return
        doc.push_undo()
        asmtools.activate(doc, name)
        self.tools.rebuilt("%s." % name)
        self.refresh()

    def new(self, name: str = "") -> None:
        if not name:
            name, ok = QtWidgets.QInputDialog.getText(
                self, "New Representation", "Name:")
            if not ok or not name.strip():
                return
        self.tools.doc.push_undo()
        asmtools.capture(self.tools.doc, name.strip())
        self.tools.say("%s keeps the assembly as it is now." % name)
        self.refresh()

    def update_current(self) -> None:
        name = self._picked()
        if name:
            asmtools.capture(self.tools.doc, name)
            self.refresh()

    def delete(self) -> None:
        name = self._picked()
        if name and name != asmtools.MASTER:
            asmtools.delete_representation(self.tools.doc, name)
            self.refresh()


class FlexibleDialog(_Form):
    """A sub-assembly placed in a representation of its own, and flexible:
    its constraints' values set here, for this one."""

    def __init__(self, tools, occurrence_id: int):
        super().__init__(tools, "Flexible", "doc_assembly")
        from ..core.assembly import AssemblyDocument

        self.occ = self.doc.occurrence(occurrence_id)
        path = self.doc.component_path(self.occ)
        self.sub = AssemblyDocument.load(path)
        self.rep = self.combo("Representation", [("As saved", "")] + [
            (n, n) for n in self.sub.representations])
        self.rep.setCurrentIndex(max(0, self.rep.findData(
            self.occ.model_state)))
        self.flexible = QtWidgets.QCheckBox("Flexible: values of its own")
        self.flexible.setChecked(self.occ.flexible)
        self.form.addRow("", self.flexible)
        self.values: Dict[str, QtWidgets.QLineEdit] = {}
        for c in self.sub.constraints:
            if c.kind in ("mate", "flush", "angle", "insert", "tangent"):
                self.values[c.name] = self.line(
                    c.name, self.occ.flex.get(c.name, c.offset))
        self.note.setText("Two of the same sub-assembly can sit "
                          "differently: one open, one shut.")

    def apply(self):
        self.doc.push_undo()
        self.occ.model_state = self.rep.currentData() or ""
        self.occ.flexible = self.flexible.isChecked()
        self.occ.flex = {}
        if self.occ.flexible:
            for name, w in self.values.items():
                held = next(c for c in self.sub.constraints
                            if c.name == name)
                if w.text().strip() and w.text().strip() != held.offset:
                    self.occ.flex[name] = w.text().strip()
        self.doc.modified = True
        self.tools.rebuilt("%s updated." % self.occ.label)
        return self.occ


# ------------------------------------------------------ assembly features

class HoleDialog(_Form):
    def __init__(self, tools, ids: Sequence[int]):
        super().__init__(tools, "Assembly Hole", "hole")
        self.ids = list(ids)
        centre = tools.centre_top(self.ids)
        self.at = self.line("At", ", ".join("%g" % round(c, 3)
                                            for c in centre),
                            "Where it starts, x, y, z")
        self.direction = self.combo("Into", DIRECTIONS)
        self.diameter = self.line("Diameter", "5")
        self.depth = self.line("Depth", "0", "0 goes through everything")
        self.only = QtWidgets.QCheckBox("Only the picked components")
        self.only.setChecked(bool(self.ids))
        self.only.setEnabled(bool(self.ids))
        self.form.addRow("", self.only)
        self.note.setText("Cut where the parts sit, through all of them at "
                          "once; the parts' own files are not changed.")

    def apply(self):
        self.doc.push_undo()
        cut = asmtools.add_hole(
            self.doc, tuple(_num(v) for v in self.at.text().split(",")[:3]),
            self.direction.currentData(), _num(self.diameter.text(), 5.0),
            _num(self.depth.text()),
            self.ids if self.only.isChecked() else ())
        self.tools.rebuilt("%s cut." % cut.name)
        return cut


class CutoutDialog(_Form):
    def __init__(self, tools, ids: Sequence[int], holes: bool = False):
        super().__init__(tools, "Holes From" if holes else "Cutout For",
                         "holes_from" if holes else "cutout_for")
        self.holes = holes
        first = ids[0] if ids else 0
        self.source = self.components("From" if holes else "The shape of",
                                      first)
        self.target_list = QtWidgets.QListWidget()
        for o in self.doc.occurrences:
            item = QtWidgets.QListWidgetItem(o.label)
            item.setData(QtCore.Qt.UserRole, o.id)
            item.setFlags(item.flags() | QtCore.Qt.ItemIsUserCheckable)
            item.setCheckState(QtCore.Qt.Checked if o.id in ids[1:]
                               else QtCore.Qt.Unchecked)
            self.target_list.addItem(item)
        self.form.addRow("Into" if holes else "Cut out of", self.target_list)
        self.clearance = self.line("Clearance", "0.2" if holes else "0.5")
        if holes:
            self.diameter = self.line("Diameter", "", "Blank: each hole's "
                                      "own size and the clearance")
            self.depth = self.line("Depth", "0", "0 goes through")
            self.note.setText("Holes where the first part's holes are: a "
                              "board's mounting holes in the case under "
                              "it, a motor's in its plate.")
        else:
            self.note.setText("The component's body, and a clearance round "
                              "it, cut out of the others where it sits: a "
                              "connector's opening, a motor's pocket.")

    def targets(self) -> List[int]:
        return [self.target_list.item(i).data(QtCore.Qt.UserRole)
                for i in range(self.target_list.count())
                if self.target_list.item(i).checkState()
                == QtCore.Qt.Checked]

    def apply(self):
        targets = [t for t in self.targets()
                   if t != self.source.currentData()]
        if not targets:
            raise ValueError("Tick what it goes into.")
        self.doc.push_undo()
        if self.holes:
            made = []
            for t in targets:
                made += asmtools.holes_from(
                    self.doc, self.source.currentData(), t,
                    _num(self.diameter.text()),
                    _num(self.clearance.text(), 0.2),
                    _num(self.depth.text()))
            self.tools.rebuilt("%d holes." % len(made))
            return made
        cut = asmtools.cutout_for(self.doc, self.source.currentData(),
                                  targets, _num(self.clearance.text(), 0.5))
        self.tools.rebuilt("%s cut." % cut.name)
        return cut


class JointDialog(_Form):
    """A joint where two parts meet, made where they sit: fingers, tabs
    in slots, dovetails, or a twist lock."""

    def __init__(self, tools, ids: Sequence[int]):
        super().__init__(tools, "Joint Between Parts", "finger_joint")
        found = [("Found where they meet", 0)] + [
            (o.label, o.id) for o in self.doc.occurrences
            if not o.suppressed]
        self.kind = self.combo("Joint", [
            (label, key) for key, label in asmtools.JOINT_LABELS.items()])
        self.a = self.combo("Part A", found)
        self.b = self.combo("Part B", found)
        if len(ids) >= 2:
            self.a.setCurrentIndex(max(0, self.a.findData(ids[0])))
            self.b.setCurrentIndex(max(0, self.b.findData(ids[1])))
        self.a.setToolTip("Gets the slots, or the twist lock's socket")
        self.b.setToolTip("Gets the tabs or tails, or the twist lock's "
                          "post")
        self.count = self.spin("How many", 5, 1, 60)
        self.tab = self.line("Tab width", "10", "Tabs and dovetails")
        self.angle = self.line("Dovetail angle", "10")
        self.clearance = self.line("Clearance", "0.15",
                                   "Each side this much short of the other")
        self.turn = self.line("Twist turn", "30",
                              "A twist lock: how far it turns to lock")
        self.diameter = self.line("Twist post", "0", "0 sizes it to where "
                                  "they meet")
        self.kind.currentIndexChanged.connect(self._kind)
        self._kind()
        self.note.setText("Put the two parts where they touch or run into "
                          "each other. The joint is cut where they sit; the "
                          "parts' own files are not changed.")

    def _kind(self) -> None:
        kind = self.kind.currentData()
        for w, on in ((self.tab, kind in ("tabs", "dovetail")),
                      (self.angle, kind == "dovetail"),
                      (self.turn, kind == "twist"),
                      (self.diameter, kind == "twist")):
            w.setEnabled(on)
        if kind == "twist" and self.count.value() > 4:
            self.count.setValue(3)

    def apply(self):
        a, b = self.a.currentData() or 0, self.b.currentData() or 0
        if bool(a) != bool(b):
            raise ValueError("Pick both parts, or let it find them.")
        self.doc.push_undo()
        try:
            cut = asmtools.add_joint(
                self.doc, a, b, self.kind.currentData(), self.count.value(),
                _num(self.tab.text(), 10.0), _num(self.angle.text(), 10.0),
                _num(self.clearance.text(), 0.15),
                _num(self.turn.text(), 30.0), _num(self.diameter.text()))
        except ValueError:
            self.doc.drop_undo()
            raise
        problems = asmtools.apply_cuts(self.doc)
        mine = [p for p in problems if p.startswith(cut.name)]
        if mine:
            self.doc.cuts.remove(cut)
            self.doc.drop_undo()
            asmtools.apply_cuts(self.doc)
            raise ValueError(mine[0].split(": ", 1)[-1].capitalize() + ".")
        self.tools.rebuilt("%s made." % cut.name)
        return cut


class KeepoutsDialog(QtWidgets.QDialog):
    """The assembly's keep-outs, and what is in any keep-out.  Add Box puts
    one in the middle of the assembly; the one picked in the list is drawn
    see-through with arrows to drag it about and corners to size it."""

    def __init__(self, tools):
        super().__init__(tools.host)
        self.tools = tools
        self.setWindowTitle("Keep-outs")
        self.resize(520, 380)
        layout = QtWidgets.QVBoxLayout(self)
        self.zones = QtWidgets.QListWidget()
        layout.addWidget(QtWidgets.QLabel(
            "The assembly's own (parts carry theirs, a board's cables say). "
            "Pick one to drag it in the view: arrows move it, corners size "
            "it, the ring turns it."))
        layout.itemAt(0).widget().setWordWrap(True)
        layout.addWidget(self.zones)
        row = QtWidgets.QHBoxLayout()
        add = QtWidgets.QPushButton("Add Box")
        add.clicked.connect(lambda: self.add())
        remove = QtWidgets.QPushButton("Remove")
        remove.clicked.connect(self.remove)
        check = QtWidgets.QPushButton("Check")
        check.clicked.connect(self.check)
        row.addWidget(add)
        row.addWidget(remove)
        row.addStretch(1)
        row.addWidget(check)
        layout.addLayout(row)
        self.found = QtWidgets.QListWidget()
        layout.addWidget(QtWidgets.QLabel("In the way:"))
        layout.addWidget(self.found)
        self._ghost = []
        self._from = None
        from .triad import Triad
        self.triad = Triad(tools.host.viewport, self._dragged, self._dropped,
                           scale=True, turn=True)
        self.zones.currentRowChanged.connect(lambda _r: self.show_zone())
        self.refresh()

    def zone(self):
        row = self.zones.currentRow()
        zones = self.tools.doc.keepouts
        return zones[row] if 0 <= row < len(zones) else None

    def refresh(self, keep: int = -1) -> None:
        self.zones.blockSignals(True)
        self.zones.clear()
        for k in self.tools.doc.keepouts:
            size = [k["max"][i] - k["min"][i] for i in range(3)]
            turn = float(k.get("turn", 0.0))
            self.zones.addItem("%s   %s x %s x %s%s" % (
                k["name"], *("%g" % round(v, 1) for v in size),
                ", turned %g°" % round(turn, 1) if abs(turn) > 1e-6
                else ""))
        self.zones.blockSignals(False)
        if keep >= 0:
            self.zones.setCurrentRow(min(keep, self.zones.count() - 1))
        self.show_zone()

    def show_zone(self) -> None:
        vp = self.tools.host.viewport
        if self._ghost:
            vp.remove_drawn(self._ghost)
        self._ghost = []
        zone = self.zone()
        if zone is None:
            self.triad.place(None)
            return
        lo, hi = zone["min"], zone["max"]
        size = [max(0.01, hi[i] - lo[i]) for i in range(3)]
        try:
            shape = kernel.box(size[0], size[1], size[2], tuple(lo))
            turn = float(zone.get("turn", 0.0))
            if abs(turn) > 1e-9:
                shape = kernel.rotate(shape, asmtools.keepout_centre(zone),
                                      (0, 0, 1), turn)
            with vp.collecting() as drawn:
                vp.draw_ghost(shape, "#e5484d", 0.7)
            self._ghost = list(drawn)
        except Exception:                               # noqa: BLE001
            self._ghost = []
        centre = asmtools.keepout_centre(zone)
        self.triad.place(centre, asmtools.keepout_axes(zone),
                         size=[s / 2.0 for s in size])

    def _dragged(self, kind, index, amount) -> None:
        zone = self.zone()
        if zone is None:
            return
        if self._from is None:
            self._from = (list(zone["min"]), list(zone["max"]),
                          float(zone.get("turn", 0.0)))
        lo, hi, turn = self._from
        if kind == "move":
            # along the box's own axis, which turns with it
            d = asmtools.keepout_axes(zone)[index]
            zone["min"] = [lo[i] + d[i] * amount for i in range(3)]
            zone["max"] = [hi[i] + d[i] * amount for i in range(3)]
        elif kind == "turn":
            zone["turn"] = round(turn + amount, 6)
        elif kind == "scale":
            c = [(lo[i] + hi[i]) / 2.0 for i in range(3)]
            zone["min"] = [c[i] - (c[i] - lo[i]) * amount for i in range(3)]
            zone["max"] = [c[i] + (hi[i] - c[i]) * amount for i in range(3)]
        self.tools.doc.modified = True
        self.show_zone()

    def _dropped(self, kind, index, amount) -> None:
        self._dragged(kind, index, amount)
        self._from = None
        self.refresh(self.zones.currentRow())

    def add(self, name: str = "", low=None, high=None) -> None:
        if low is None:
            # a box a quarter the assembly's size, in its middle
            doc = self.tools.doc
            shapes = [o.placed() for o in doc.active()
                      if o.placed() is not None]
            if shapes:
                x0, y0, z0, x1, y1, z1 = kernel.bounding_box(
                    kernel.compound(shapes))
            else:
                x0 = y0 = z0 = -50.0
                x1 = y1 = z1 = 50.0
            c = ((x0 + x1) / 2, (y0 + y1) / 2, (z0 + z1) / 2)
            h = [max(5.0, (x1 - x0) / 8), max(5.0, (y1 - y0) / 8),
                 max(5.0, (z1 - z0) / 8)]
            low = [c[i] - h[i] for i in range(3)]
            high = [c[i] + h[i] for i in range(3)]
            name = name or "Keep-out %d" % (len(doc.keepouts) + 1)
        asmtools.add_keepout(self.tools.doc, name or "keep-out", low, high)
        self.refresh(len(self.tools.doc.keepouts) - 1)

    def remove(self) -> None:
        row = self.zones.currentRow()
        if row >= 0:
            del self.tools.doc.keepouts[row]
            self.tools.doc.modified = True
            self.refresh(row - 1)

    def check(self) -> List:
        found = asmtools.keepout_clashes(self.tools.doc)
        self.found.clear()
        for zone, who, v in found:
            self.found.addItem("%s is in %s (%.1f mm3)" % (who, zone, v))
        if not found:
            self.found.addItem("Nothing is in a keep-out.")
        return found

    def closeEvent(self, event) -> None:
        vp = self.tools.host.viewport
        if self._ghost:
            vp.remove_drawn(self._ghost)
        self._ghost = []
        self.triad.close()
        super().closeEvent(event)


class ItemsDialog(QtWidgets.QDialog):
    """Every pattern, joint and cut in the assembly, to suppress or drop."""

    def __init__(self, tools):
        super().__init__(tools.host)
        self.tools = tools
        self.setWindowTitle("Assembly Features")
        self.resize(480, 360)
        layout = QtWidgets.QVBoxLayout(self)
        self.list = QtWidgets.QListWidget()
        layout.addWidget(self.list)
        row = QtWidgets.QHBoxLayout()
        for text, slot in (("Suppress", self.suppress),
                           ("Keep Copies", self.dissolve),
                           ("Delete", self.delete)):
            b = QtWidgets.QPushButton(text)
            b.clicked.connect(lambda _c=False, f=slot: f())
            row.addWidget(b)
        layout.addLayout(row)
        self.refresh()

    def refresh(self) -> None:
        doc = self.tools.doc
        self.list.clear()
        for p in doc.patterns:
            self._add("%s  (%d places)" % (p.name, p.places()), "pattern",
                      p.id)
        for m in doc.motions:
            a, b = doc.constraint(m.driver), doc.constraint(m.driven)
            held = doc.occurrence(m.within) if m.inside else None
            self._add("%s: %s drives %s by %s" % (
                asmtools.MOTION_LABELS[m.kind], a.name if a else "?",
                "%s / %s" % (held.label, m.inside) if held else
                b.name if b else "?", m.ratio), "motion", m.id)
        for c in doc.cuts:
            self._add(c.name + ("  (suppressed)" if c.suppressed else ""),
                      "cut", c.id)

    def _add(self, text, kind, item_id) -> None:
        item = QtWidgets.QListWidgetItem(text)
        item.setData(QtCore.Qt.UserRole, (kind, item_id))
        self.list.addItem(item)

    def _picked(self):
        item = self.list.currentItem()
        return item.data(QtCore.Qt.UserRole) if item else (None, 0)

    def suppress(self) -> None:
        kind, item_id = self._picked()
        if kind == "cut":
            cut = next(c for c in self.tools.doc.cuts if c.id == item_id)
            cut.suppressed = not cut.suppressed
            self.tools.rebuilt("")
            self.refresh()

    def dissolve(self) -> None:
        kind, item_id = self._picked()
        if kind == "pattern":
            asmtools.dissolve_pattern(self.tools.doc, item_id)
            self.tools.rebuilt("The copies are components of their own.")
            self.refresh()

    def delete(self) -> None:
        kind, item_id = self._picked()
        doc = self.tools.doc
        if kind is None:
            return
        doc.push_undo()
        if kind == "pattern":
            pattern = next(p for p in doc.patterns if p.id == item_id)
            for row in pattern.members:
                for oid in row:
                    doc.remove_occurrence(oid)
            if pattern in doc.patterns:
                doc.patterns.remove(pattern)
        elif kind == "motion":
            doc.motions = [m for m in doc.motions if m.id != item_id]
        elif kind == "cut":
            doc.cuts = [c for c in doc.cuts if c.id != item_id]
        doc.modified = True
        self.tools.rebuilt("")
        self.refresh()


# --------------------------------------------------------------- controller

class AssemblyTools:
    """What the ribbon and the menus call; holds nothing of its own."""

    def __init__(self, controller) -> None:
        self.controller = controller
        self.host = controller.host
        self._playing: Optional[QtCore.QTimer] = None

    @property
    def doc(self):
        return self.controller.document

    def selected(self) -> List[int]:
        return list(self.controller.selected_occurrences())

    def say(self, text: str) -> None:
        self.host.status_message.setStyleSheet("")
        self.host.status_message.setText(text)

    def solved(self, text: str) -> None:
        self.controller.rebuild()
        self.say(text)

    def rebuilt(self, text: str) -> None:
        self.controller.rebuild()
        if text:
            self.say(text)

    def centre_top(self, ids: Sequence[int]):
        from ..core import kernel
        boxes = []
        for o in self.doc.active():
            if ids and o.id not in ids:
                continue
            placed = o.placed()
            if placed is not None:
                boxes.append(kernel.bounding_box(placed))
        if not boxes:
            return (0.0, 0.0, 0.0)
        lo = [min(b[k] for b in boxes) for k in range(3)]
        hi = [max(b[k + 3] for b in boxes) for k in range(3)]
        return ((lo[0] + hi[0]) / 2, (lo[1] + hi[1]) / 2, hi[2])

    def _need(self, n: int, what: str) -> Optional[List[int]]:
        if self.doc is None:
            return None
        ids = self.selected()
        if len(ids) < n:
            QtWidgets.QMessageBox.information(self.host, what,
                                              "Pick %s first." % (
                                                  "a component" if n == 1
                                                  else "%d components" % n))
            return None
        return ids

    def _open(self, dialog):
        self.host._active_dialog = dialog
        dialog.show()
        return dialog

    # -- the commands -------------------------------------------------------

    def by_port(self):
        if self.doc is None or len(self.doc.occurrences) < 2:
            return None
        ids = self.selected()
        return self._open(PortDialog(self, ids[0] if ids else 0))

    def fit(self, moving: int = 0):
        doc = self.doc
        if doc is None:
            return None
        moving = moving or (self.selected() or [0])[0]
        if not moving:
            self.say("Pick the component to fit first.")
            return None
        doc.push_undo()
        c = asmtools.intent(doc, moving)
        if c is None:
            doc.drop_undo()
            self.say("Nothing free it fits into.")
            return None
        self.solved("Fitted %s into %s." % (c.a.text, c.b.text))
        return c

    def place_patterned(self, oid: int = 0):
        oid = oid or (self.selected() or [0])[0]
        if not oid:
            self.say("Pick a component put in one hole by its port.")
            return []
        self.doc.push_undo()
        try:
            made = asmtools.place_patterned(self.doc, oid)
        except ValueError as exc:
            self.doc.drop_undo()
            self.say(str(exc).capitalize() + ".")
            return []
        self.rebuilt("Placed %d more." % len(made))
        return made

    def stack(self, oid: int = 0):
        oid = oid or (self.selected() or [0])[0]
        if not oid:
            self.say("Pick the component to stack first.")
            return None
        return self._open(StackDialog(self, oid))

    def pattern(self):
        ids = self._need(1, "Pattern Component")
        return None if ids is None else self._open(PatternDialog(self, ids))

    def mirror(self):
        ids = self._need(1, "Mirror Components")
        return None if ids is None else self._open(MirrorDialog(self, ids))

    def limits(self, constraint_id: int):
        return self._open(LimitsDialog(self, constraint_id))

    def drive(self, constraint_id: int = 0):
        if self.doc is None or not self.doc.constraints:
            self.say("Drive needs a constraint to drive.")
            return None
        return self._open(DriveDialog(self, constraint_id))

    def motion(self):
        if self.doc is None or len(self.doc.constraints) < 2:
            self.say("A joint needs two constraints, one to drive the "
                     "other.")
            return None
        return self._open(MotionDialog(self))

    def representations(self):
        return None if self.doc is None else self._open(
            RepresentationsDialog(self))

    def flexible(self, oid: int):
        occ = self.doc.occurrence(oid) if self.doc else None
        path = self.doc.component_path(occ) if occ else None
        if not path or not path.lower().endswith(".icasm"):
            self.say("Only a sub-assembly can be flexible.")
            return None
        return self._open(FlexibleDialog(self, oid))

    def hole(self):
        return None if self.doc is None else self._open(
            HoleDialog(self, self.selected()))

    def cutout(self):
        ids = self._need(1, "Cutout For")
        return None if ids is None else self._open(CutoutDialog(self, ids))

    def holes_from(self):
        ids = self._need(1, "Holes From")
        return None if ids is None else self._open(
            CutoutDialog(self, ids, holes=True))

    def joint(self):
        return None if self.doc is None else self._open(
            JointDialog(self, self.selected()))

    def keepouts(self):
        return None if self.doc is None else self._open(KeepoutsDialog(self))

    def items(self):
        return None if self.doc is None else self._open(ItemsDialog(self))

    def play(self, steps: Sequence[asmtools.DriveStep]) -> None:
        """Show a drive's steps one after another, then put it back.

        One at a time: another drive started puts the first one's back
        before it begins.  And something placed or moved meanwhile ends
        it: that is where things are now, and nothing is put back over it.
        """
        if self._playing is not None:
            self._stop_playing()
        doc = self.doc
        held = {o.id: o.placement.copy() for o in doc.occurrences}
        queue = list(steps)
        timer = QtCore.QTimer(self.host)
        timer.setInterval(40)

        def where():
            return {o.id: (tuple(o.placement.position),
                           tuple(o.placement.rotation))
                    for o in doc.occurrences}
        left = [where()]

        def stop():
            timer.stop()
            self._playing = None
            if where() != left[0]:
                return
            for o in doc.occurrences:
                if o.id in held:
                    o.placement = held[o.id]
            self.controller.show_components()
        self._stop_playing = stop

        def tick():
            if not queue or where() != left[0]:
                stop()
                return
            step = queue.pop(0)
            for oid, placement in step.placements.items():
                occ = doc.occurrence(oid)
                if occ is not None:
                    occ.placement = Placement(list(placement.position),
                                              list(placement.rotation))
            left[0] = where()
            self.controller.show_components()

        timer.timeout.connect(tick)
        self._playing = timer
        timer.start()

    def action(self, what: str, item_id: int) -> None:
        """A menu's request by name, from the tree or the view."""
        if what.startswith("animate_"):
            self.host.studio.animate(
                what[8:], [item_id] if what in (
                    "animate_component", "animate_fade") else item_id)
            return
        {"limits": self.limits, "drive": self.drive,
         "flexible": self.flexible, "place_patterned": self.place_patterned,
         "stack": self.stack, "fit": self.fit}[what](item_id)


def write_purchase_list(rows, path: str) -> int:
    """The parts list's bought parts as a CSV, by vendor."""
    from ..core import bom

    table = bom.purchase_list(rows)
    with open(path, "w", newline="", encoding="utf-8") as fh:
        csv.writer(fh).writerows(table)
    return len(table) - 1
