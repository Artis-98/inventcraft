"""The Sketch tab's Modify tools that ask for something first, as Inventor's
do: Move, Copy, Rotate, Scale and Stretch, and the small boxes beside Fillet,
Chamfer and Polygon.
"""
from __future__ import annotations

import math
from typing import List, Optional, Tuple

from PySide6 import QtWidgets

from ..core import sketchedit
from ..core.sketch import Sketch
from .cadform import (SketchForm, group, option_button, polylines_shape, row,
                      sign)
from .theme import C

# what the >> page says, for everything opened after
POLICY = {"relax": "prompt", "break": "prompt"}


class MoveForm(SketchForm):
    """Move, and what Copy, Rotate, Scale and Stretch share with it."""

    TITLE = "Move"
    ICON = "sk_move"
    COPY: Optional[bool] = False        # None: there is no such box
    HINTS = {"geometry": "Pick what to work on, or drag a box round it.",
             "base": "Click the base point.",
             "to": "Click where the base point goes."}
    BASE = "Base Point"
    APART = True

    def build(self) -> None:
        self.base: Optional[Tuple[float, float]] = None
        self.top()
        self.middle()
        self.single = QtWidgets.QCheckBox("Optimize for Single Selection")
        self.single.setToolTip("Go on to the base point after one pick")
        self.body.addWidget(self.single)
        self.bottom()

    def top(self) -> None:
        self.body.addLayout(row(self.arrow("geometry", "Select"), "Select",
                                None, self.arrow("base", self.BASE),
                                sign("point"), self.BASE))

    def middle(self) -> None:
        line = row(stretch=False)
        self.copy = QtWidgets.QCheckBox("Copy")
        self.copy.setToolTip("Leave the original where it is")
        if self.COPY is False:
            line.addWidget(self.copy)
            line.addSpacing(24)
        self.precise_box(line)
        self.body.addLayout(line)
        self.body.addWidget(self.precise_row)

    def precise_box(self, line) -> None:
        self.precise = QtWidgets.QCheckBox("Precise Input")
        self.precise.setToolTip("Type how far, across and up")
        line.addWidget(self.precise)
        line.addStretch(1)
        self.precise_row = QtWidgets.QWidget()
        inside = QtWidgets.QHBoxLayout(self.precise_row)
        inside.setContentsMargins(0, 0, 0, 0)
        self.dx, self.dy = self.value("0"), self.value("0")
        inside.addWidget(QtWidgets.QLabel("X"))
        inside.addWidget(self.dx)
        inside.addWidget(QtWidgets.QLabel("Y"))
        inside.addWidget(self.dy)
        self.precise_go = QtWidgets.QPushButton("Apply")
        self.precise_go.setAutoDefault(False)
        self.precise_go.clicked.connect(self.apply)
        inside.addWidget(self.precise_go)
        self.precise_row.hide()

        def swap(on):
            self.precise_row.setVisible(on)
            self.show_preview()
        self.precise.toggled.connect(swap)

    def bottom(self) -> None:
        self.footer(("Done", self.done_, True), more=self.policy_page())

    def policy_page(self) -> QtWidgets.QWidget:
        out = QtWidgets.QWidget()
        layout = QtWidgets.QVBoxLayout(out)
        layout.setContentsMargins(0, 4, 0, 0)
        for key, title, choices in (
                ("relax", "Relax Dimensional Constraints",
                 (("never", "Never"), ("no_equation", "If No Equation"),
                  ("always", "Always"), ("prompt", "Prompt"))),
                ("break", "Break Geometric Constraints",
                 (("never", "Never"), ("always", "Always"),
                  ("prompt", "Prompt")))):
            box, inside = group(title)
            for value, text in choices:
                b = QtWidgets.QRadioButton(text)
                b.setChecked(POLICY[key] == value)
                b.toggled.connect(lambda on, k=key, v=value:
                                  on and POLICY.__setitem__(k, v))
                inside.addWidget(b)
            layout.addWidget(box)
        return out

    # -- picks --------------------------------------------------------------

    def refresh(self) -> None:
        self.arrows["base"].set_filled(self.base is not None)

    def selection_changed(self) -> None:
        super().selection_changed()
        if self.single.isChecked() and self.moving():
            self.take("base")

    def moving(self) -> Tuple[List[int], List[int]]:
        ed = self.editor
        eids = self.geometry_ids()
        pids = [p for p in ed.selected_points if p in ed.sketch.points]
        return (eids, pids) if eids or pids else ()

    def picked(self, role, eid, pid, point) -> bool:
        ed = self.editor
        if pid is not None:
            point = ed.sketch.points[pid].as_tuple()
        if role == "base":
            self.base = tuple(point)
            if self.moving():
                self.take("to")
            else:
                self.take("geometry")
            return True
        if role == "to":
            self.apply(at=tuple(point))
            return False
        return False

    # -- the outcome --------------------------------------------------------

    turned = False

    def change(self, at=None):
        """(move, factor) for where the cursor is, or what is typed; None
        while there is not enough to go on."""
        if self.precise.isChecked():
            d = (self.dx.value(), self.dy.value())
        elif self.base is None:
            return None
        else:
            at = at or self.editor._cursor
            d = (at[0] - self.base[0], at[1] - self.base[1])
        return sketchedit.shift(*d), 1.0

    def draw(self, viewport) -> None:
        ed = self.editor
        if self.base is not None:
            viewport.draw_point(ed._to3d(self.base), "#e0463c", 6.0,
                                preview=True)
        if not self.moving() or (self.role != "to"
                                 and not self._typed_enough()):
            return
        found = self.change()
        if found is None:
            return
        move, _factor = found
        s = ed.sketch
        shape = polylines_shape(
            [[ed._to3d(move(*q)) for q in s.entity_polyline(e, 32)]
             for e in self.moving()[0]])
        if shape is not None:
            viewport.draw_shape(shape, C.sketch_hover, 1.6, preview=True)

    def _typed_enough(self) -> bool:
        return self.precise.isChecked()

    def apply(self, at=None) -> None:
        ed = self.editor
        if not self.moving():
            self.say("Pick what to work on first.")
            return
        found = self.change(at)
        if found is None:
            self.say("Pick the base point first.")
            return
        self.say()
        move, factor = found
        eids, pids = self.moving()
        copying = self.COPY is None or self.copy.isChecked()
        relax, break_ = POLICY["relax"], POLICY["break"]
        scope = ed.params.scope() if ed.params else {}
        if not copying and "prompt" in (relax, break_):
            trial = Sketch.from_dict(ed.sketch.to_dict())
            try:
                sizes, ties = sketchedit.transform(
                    trial, eids, move, scope, pids, factor, "always",
                    "always", self.APART)
            except ValueError as exc:
                self.say(str(exc))
                return
            if relax == "prompt":
                relax = "always" if sizes and self._ask(
                    "This changes %d dimension(s). Give them their new "
                    "values?" % sizes) else "never"
            if break_ == "prompt":
                break_ = "always" if ties and self._ask(
                    "%d constraint(s) are in the way. Remove them?" % ties) \
                    else "never"
        ed.begin_change()
        try:
            if copying:
                made = sketchedit.copy_with_relations(
                    ed.sketch, eids, move, self.turned, factor)
                if not made:
                    raise ValueError("pick lines, arcs or circles to copy")
            else:
                sketchedit.transform(ed.sketch, eids, move, scope, pids,
                                     factor, relax, break_, self.APART)
        except ValueError as exc:
            ed.discard_change()
            self.say(str(exc))
            return
        ed._touch()
        self.applied(copying)

    def applied(self, copying: bool) -> None:
        if copying and self.role == "to" and self.COPY is None:
            return                      # Copy goes on placing copies
        self.base = None
        self.editor.clear_selection()
        self.take("geometry")
        self.after_pick()

    def _ask(self, question: str) -> bool:
        return QtWidgets.QMessageBox.question(
            self, self.TITLE, question) == QtWidgets.QMessageBox.Yes

    def open_beside(self) -> None:
        super().open_beside()
        self.take("base" if self.moving() else "geometry")


class CopyForm(MoveForm):
    TITLE = "Copy"
    ICON = "sk_copy"
    COPY = None

    def bottom(self) -> None:
        # nothing it copies is moved, so nothing is in the way
        self.footer(("Done", self.done_, True))


class StretchForm(MoveForm):
    """The ends inside the box go; what they belong to follows."""

    TITLE = "Stretch"
    ICON = "sk_stretch"
    COPY = None
    APART = False
    HINTS = dict(MoveForm.HINTS, geometry="Drag a box over the ends to move, "
                                          "or pick them.")

    def moving(self):
        ed, s = self.editor, self.editor.sketch
        inside = getattr(ed, "last_box_points", None)
        pids = [p for p in ed.selected_points if p in s.points]
        eids = self.geometry_ids()
        if inside is not None and eids:
            pids += [p for e in eids for p in s.entities[e].points
                     if p in inside]
            eids = [e for e in eids
                    if set(s.entities[e].points) <= set(inside)]
            pids = list(dict.fromkeys(pids))
        return (eids, pids) if eids or pids else ()

    def draw(self, viewport) -> None:
        # the lines as they would come out, their other ends where they are
        ed, s = self.editor, self.editor.sketch
        if self.base is not None:
            viewport.draw_point(ed._to3d(self.base), "#e0463c", 6.0,
                                preview=True)
        found = self.change() if self.moving() and (
            self.role == "to" or self.precise.isChecked()) else None
        if found is None:
            return
        eids, pids = self.moving()
        going = set(sketchedit.points_of(s, eids, pids))
        trial = Sketch.from_dict(s.to_dict())
        for p in going:
            q = trial.points[p]
            q.x, q.y = found[0](q.x, q.y)
        shape = polylines_shape(
            [[ed._to3d(q) for q in trial.entity_polyline(e.id, 32)]
             for e in trial.entities.values() if going & set(e.points)])
        if shape is not None:
            viewport.draw_shape(shape, C.sketch_hover, 1.6, preview=True)

    def apply(self, at=None) -> None:
        self.COPY = False
        self.copy.setChecked(False)
        try:
            super().apply(at)
        finally:
            self.COPY = None


class RotateForm(MoveForm):
    TITLE = "Rotate"
    ICON = "sk_rotate"
    BASE = "Center Point"
    HINTS = dict(MoveForm.HINTS, base="Click the centre to turn about.",
                 to="Click where to turn to, or type the angle and press "
                    "Apply.")
    turned = True

    def top(self) -> None:
        self.body.addLayout(row(self.arrow("geometry", "Select"), "Select"))
        box, inside = group("Center Point")
        self.centre_line = row(self.arrow("base", "Center Point"), "Select",
                               stretch=False)
        inside.addLayout(self.centre_line)
        self.body.addWidget(box)
        self.centre_box = inside

    def middle(self) -> None:
        self.precise_box(self.centre_line)
        self.precise.setToolTip("Type where the centre is")
        self.precise_go.hide()
        self.centre_box.addWidget(self.precise_row)
        self.amount = self.value("", self.UNIT)
        self.copy = QtWidgets.QCheckBox("Copy")
        self.body.addWidget(QtWidgets.QLabel(self.AMOUNT))
        line = row(self.amount, None)
        if self.COPY is False:
            line.insertWidget(2, self.copy)
        self.body.addLayout(line)

    UNIT, AMOUNT = "deg", "Angle"

    def bottom(self) -> None:
        self.footer(("Apply", self.apply, True), ("Done", self.done_, False),
                    more=self.policy_page())

    def refresh(self) -> None:
        super().refresh()
        self.main_button.setEnabled(bool(self.moving())
                                    and self.centre() is not None)

    def centre(self):
        if self.precise.isChecked():
            return self.dx.value(), self.dy.value()
        return self.base

    def _typed_enough(self) -> bool:
        return self.centre() is not None and bool(self.amount.text())

    def _reach(self) -> Tuple[float, float]:
        """From the centre to the middle of what is picked: where the
        cursor counts from."""
        s = self.editor.sketch
        pts = [q for e in self.moving()[0] for q in s.entity_polyline(e, 12)]
        c = self.centre()
        if not pts or c is None:
            return 1.0, 0.0
        x = (min(p[0] for p in pts) + max(p[0] for p in pts)) / 2 - c[0]
        y = (min(p[1] for p in pts) + max(p[1] for p in pts)) / 2 - c[1]
        return (x, y) if math.hypot(x, y) > 1e-9 else (1.0, 0.0)

    def change(self, at=None):
        c = self.centre()
        if c is None or not self.moving():
            return None
        if self.amount.text():
            return self.typed(c, self.amount.value())
        at = at or self.editor._cursor
        return self.pulled(c, (at[0] - c[0], at[1] - c[1]), self._reach())

    def typed(self, c, value):
        return sketchedit.turn(c, value), 1.0

    def pulled(self, c, to, ref):
        a = math.degrees(math.atan2(to[1], to[0])
                         - math.atan2(ref[1], ref[0]))
        return sketchedit.turn(c, a), 1.0

    def apply(self, at=None) -> None:
        if at is None or isinstance(at, bool):
            at = None
            if not self.amount.text():
                self.say("Type the %s." % self.AMOUNT.lower())
                return
        super().apply(at)


class ScaleForm(RotateForm):
    TITLE = "Scale"
    ICON = "sk_scale"
    COPY = "none"
    BASE = "Base Point"
    HINTS = dict(MoveForm.HINTS, to="Click how big, or type the factor and "
                                    "press Apply.")
    turned = False
    UNIT, AMOUNT = "", "Scale Factor"

    def top(self) -> None:
        MoveForm.top(self)
        self.centre_line = row(stretch=False)
        self.centre_box = self.body

    def middle(self) -> None:
        super().middle()
        line = self.body.itemAt(self.body.count() - 1).layout()
        line.insertLayout(line.count() - 1, self.centre_line)

    def typed(self, c, value):
        if value <= 0:
            return None
        return sketchedit.grow(c, value), value

    def pulled(self, c, to, ref):
        k = math.hypot(*to) / max(math.hypot(*ref), 1e-9)
        return (sketchedit.grow(c, k), k) if k > 1e-6 else None


# ------------------------------------------- the boxes beside corner tools


class CornerForm(SketchForm):
    """Fillet and Chamfer: click two lines, or the corner they share, and
    again for the next one."""

    SELECTS = ()
    HINTS = {"corner": "Click two lines, or the corner where they meet."}

    def __init__(self, host) -> None:
        self.first: Optional[Tuple[int, Tuple[float, float]]] = None
        self.made_before: Optional[int] = None
        super().__init__(host)

    def refresh(self) -> None:
        pass

    def picked(self, role, eid, pid, point) -> bool:
        s = self.editor.sketch
        lines = [e.id for e in s.entities.values() if e.kind == "line"]
        if pid is not None and self.first is None:
            here = s.points[pid].as_tuple()
            ends = [e for e in lines
                    if any(math.dist(s.points[p].as_tuple(), here) < 1e-6
                           for p in s.entities[e].points)]
            if len(ends) == 2:
                self._corner(ends[0], ends[1], None)
                return True
        if eid not in lines:
            self.say("Click a line.")
            return False
        self.say()
        if self.first is None or self.first[0] == eid:
            self.first = (eid, tuple(point))
            self.editor.selected_entities = [eid]
            self.editor.render()
            return True
        one, at = self.first
        self._corner(one, eid, (at, tuple(point)))
        return True

    def _corner(self, a: int, b: int, near) -> None:
        ed = self.editor
        self.first = None
        ed.selected_entities = []
        ed.begin_change()
        try:
            self.cut(a, b, near)
        except ValueError as exc:
            ed.discard_change()
            ed.render()
            self.say(str(exc)[:1].upper() + str(exc)[1:] + ".")
            return
        self.say()
        ed._touch()

    def draw(self, viewport) -> None:
        """The corner under the cursor, cut as a click would cut it."""
        ed, s = self.editor, self.editor.sketch
        eid, pid = ed.pick(*ed._cursor)
        pair, near = None, None
        if self.first is None and pid is not None:
            here = s.points[pid].as_tuple()
            ends = [e.id for e in s.entities.values() if e.kind == "line"
                    and any(math.dist(s.points[p].as_tuple(), here) < 1e-6
                            for p in e.points)]
            pair = ends if len(ends) == 2 else None
        elif self.first is not None and eid is not None \
                and eid != self.first[0] \
                and s.entities[eid].kind == "line":
            pair, near = (self.first[0], eid), (self.first[1], ed._cursor)
        if pair is None:
            return
        trial = Sketch.from_dict(s.to_dict())
        try:
            new = self.shape(trial, pair[0], pair[1], near)
        except ValueError:
            return
        shape = polylines_shape([[ed._to3d(q) for q in
                                  trial.entity_polyline(new, 24)]])
        if shape is not None:
            viewport.draw_shape(shape, C.sketch_hover, 2.4, preview=True)

    def open_beside(self) -> None:
        self.editor.clear_selection()
        super().open_beside()
        self.take("corner")


class FilletForm(CornerForm):
    TITLE = "2D Fillet"
    ICON = "fillet2d"
    last = "3"

    def build(self) -> None:
        self.radius = self.value(FilletForm.last)
        self.equal = option_button("equal", "Equal: the ones after the "
                                            "first are held equal to it")
        self.equal.setChecked(True)
        self.radius.changed.connect(self._changed)
        self.body.addLayout(row(self.radius, self.equal))
        self.body.addWidget(self.note)

    def _changed(self) -> None:
        # another radius is another run of equal ones
        self.made_before = None
        FilletForm.last = self.radius.edit.text()

    def shape(self, sketch, a, b, near) -> int:
        return sketchedit.fillet(sketch, a, b, self.radius.value(), near)

    def cut(self, a, b, near) -> None:
        ed = self.editor
        s = ed.sketch
        arc = self.shape(s, a, b, near)
        if self.equal.isChecked() and self.made_before in s.entities:
            s.add_constraint("equal", entities=[self.made_before, arc])
            return
        value, expression = ed._typed("radius", self.radius.text())
        cid = s.add_constraint("radius", entities=[arc], value=value,
                               expression=expression)
        s.constraints[cid].label_offset = ed._radial_offset(
            s.constraints[cid])
        self.made_before = arc


class ChamferForm(CornerForm):
    TITLE = "2D Chamfer"
    ICON = "chamfer2d"
    last = ["2", "2", "45"]

    def build(self) -> None:
        line = QtWidgets.QHBoxLayout()
        line.setSpacing(8)
        box, inside = group("")
        self.dims = option_button("dims", "Apply Dimensions")
        self.dims.setChecked(True)
        self.equal = option_button("equal", "Equal: the ones after the "
                                            "first take its sizes")
        self.equal.setChecked(True)
        inside.addWidget(self.dims)
        inside.addWidget(self.equal)
        inside.addStretch(1)
        line.addWidget(box)
        box, inside = group("")
        self.kinds = QtWidgets.QButtonGroup(self)
        self.kind_buttons = {}
        for kind, tip in (("chamfer_equal", "Equal Distance"),
                          ("chamfer_two", "Two Distances"),
                          ("chamfer_angle", "Distance and Angle")):
            b = option_button(kind, tip)
            b.toggled.connect(lambda on, k=kind: on and self._kind(k))
            self.kinds.addButton(b)
            self.kind_buttons[kind] = b
            inside.addWidget(b)
        line.addWidget(box)
        box, inside = group("")
        self.captions = [QtWidgets.QLabel("Distance"),
                         QtWidgets.QLabel("Distance 2")]
        self.one = self.value(self.last[0])
        self.two = self.value(self.last[1])
        self.turn = self.value(self.last[2], "deg")
        for w in (self.captions[0], self.one, self.captions[1], self.two,
                  self.turn):
            inside.addWidget(w)
        inside.addStretch(1)
        for k, w in enumerate((self.one, self.two, self.turn)):
            w.changed.connect(lambda n=k, b=w: self._changed(n, b))
        line.addWidget(box)
        self.body.addLayout(line)
        self.kind = ""
        self.kind_buttons["chamfer_equal"].setChecked(True)
        self.footer(("OK", self.done_, True))

    def _kind(self, kind: str) -> None:
        self.kind = kind
        self.made_before = None
        two = kind != "chamfer_equal"
        self.captions[0].setText("Distance" if kind != "chamfer_two"
                                 else "Distance 1")
        self.captions[1].setText("Angle" if kind == "chamfer_angle"
                                 else "Distance 2")
        self.captions[1].setVisible(two)
        self.two.setVisible(kind == "chamfer_two")
        self.turn.setVisible(kind == "chamfer_angle")
        self.show_preview()

    def _changed(self, k: int, box) -> None:
        self.last[k] = box.edit.text()
        self.made_before = None

    def shape(self, sketch, a, b, near) -> int:
        return self._make(sketch, a, b, near)[0]

    def _make(self, sketch, a, b, near):
        return sketchedit.chamfer(
            sketch, a, b, self.one.value(),
            self.two.value() if self.kind == "chamfer_two" else None,
            self.turn.value() if self.kind == "chamfer_angle" else None,
            near)

    def cut(self, a, b, near) -> None:
        ed = self.editor
        s = ed.sketch
        new, corner = self._make(s, a, b, near)
        if not self.dims.isChecked():
            return
        # measured from where the corner was, a point held on both lines
        pid = s.add_point(*corner)
        for e in (a, b):
            s.add_constraint("point_on", points=[pid], entities=[e])
        ends = s.entities[new].points
        texts = [self.one.text(), self.one.text()
                 if self.kind == "chamfer_equal" else self.two.text()]
        names = []
        for k in (0, 1):
            if k and self.kind == "chamfer_angle":
                break
            value, expression = ed._typed("distance", texts[k])
            if k and self.kind == "chamfer_equal":
                expression = names[0]
            if self.equal.isChecked() and self.made_before:
                expression = self.made_before[k]
            cid = s.add_constraint("distance", points=[pid, ends[k]],
                                   value=value, expression=expression)
            c = s.constraints[cid]
            p, q = s.points[pid], s.points[ends[k]]
            dx, dy = q.x - p.x, q.y - p.y
            n = math.hypot(dx, dy) or 1.0
            other = s.points[ends[1 - k]]
            side = -1.0 if (other.x - p.x) * -dy + (other.y - p.y) * dx > 0 \
                else 1.0
            c.label_offset = (-dy / n * side * n * 0.8,
                              dx / n * side * n * 0.8)
            names.append(c.name)
        if self.kind == "chamfer_angle":
            value, expression = ed._typed("angle", self.turn.text())
            cid = s.add_constraint("angle", entities=[a, new], value=0.0)
            c = s.constraints[cid]
            # the angle as the sketch reads it, which way round it may be
            now = s.measure(c)
            c.value = now
            c.driving = True
            names.append(c.name)
        if self.made_before is None:
            self.made_before = names


class PolygonForm(SketchForm):
    TITLE = "Polygon"
    ICON = "polygon"
    TOOL = "polygon"
    SELECTS = ()

    def build(self) -> None:
        ed = self.editor
        self.inside = option_button("inscribed", "Inscribed: the click sets "
                                                 "a corner")
        self.outside = option_button("circumscribed", "Circumscribed: the "
                                     "click sets the middle of a side")
        kinds = QtWidgets.QButtonGroup(self)
        for b, on in ((self.inside, not ed.polygon_flats),
                      (self.outside, ed.polygon_flats)):
            kinds.addButton(b)
            b.setChecked(on)
        self.outside.toggled.connect(self._flats)
        self.sides = self.value(str(ed.polygon_sides), "", 54)
        self.sides.changed.connect(self._sides)
        self.body.addLayout(row(self.inside, self.outside, self.sides))
        self.footer(("Done", self.done_, True))

    def _flats(self, on: bool) -> None:
        self.editor.polygon_flats = on
        self.show_preview()

    def _sides(self) -> None:
        if self.sides.valid:
            self.editor.polygon_sides = max(3, min(64, int(round(
                self.sides.value(6)))))
            self.show_preview()

    def clicked(self, point, eid, pid) -> bool:
        return False                    # the tool draws; this only asks

    def end(self) -> None:
        running = self.editor.active and self.editor.tool == "polygon"
        super().end()
        if running:
            self.editor.set_tool("select")
            self.editor.tool_finished.emit()


def running(host) -> str:
    """The name of the tool whose dialog is open on the sketch."""
    form = host.editor.form
    return next((k for k, cls in FORMS.items() if type(form) is cls), "")


FORMS = {"move": MoveForm, "copy": CopyForm, "rotate": RotateForm,
         "scale": ScaleForm, "stretch": StretchForm, "fillet2d": FilletForm,
         "chamfer2d": ChamferForm, "polygon": PolygonForm}


def open_tool(host, name: str) -> Optional[SketchForm]:
    if not host.editor.active:
        return None
    form = FORMS[name](host)
    form.open_beside()
    return form
