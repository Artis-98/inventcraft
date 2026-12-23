"""The Sketch tab's Pattern panel (GitHub #63): Rectangular Pattern, Circular
Pattern and Mirror, laid out and worked through as Inventor's are.

Geometry is picked in the sketch, then a line for each direction or a point
for the axis; the numbers take a value, an expression or a dimension clicked
in the sketch.  The copies stay linked to what they copy, unless Associative
is unticked, and Edit Pattern on the right-click menu opens this again.
"""
from __future__ import annotations

from typing import List, Optional

from PySide6 import QtWidgets

from ..core import sketchedit
from ..core.sketchedit import SketchPattern
from .cadform import (SketchForm, dimmed, group, option_button,
                      polylines_shape, row, sign)
from .theme import C

PREVIEWED = 400             # occurrences drawn before OK, the rest implied
INCLUDE = (("whole", "Include what fits whole"),
           ("centre", "Include by the middle"),
           ("base", "Include by a base point"))


class PatternForm(SketchForm):
    KIND = "rect"
    HINTS = {
        "geometry": "Pick the geometry to copy, or drag a box round it.",
        "line1": "Pick a line for the first direction.",
        "line2": "Pick a line for the second direction.",
        "axis": "Pick a point, a circle or an arc to copy round.",
        "boundary": "Pick a closed loop to fill with copies.",
        "base": "Pick the point that has to be inside the boundary.",
        "suppress": "Click copies to leave them out, or to bring them back.",
    }

    def __init__(self, host, pattern: Optional[SketchPattern] = None) -> None:
        self.editing = pattern
        self.pattern = (SketchPattern.from_dict(pattern.to_dict()) if pattern
                        else self.fresh())
        super().__init__(host)
        if pattern:
            self.setWindowTitle("Edit " + self.TITLE)
            self.editor.selected_entities = list(pattern.sources)

    def fresh(self) -> SketchPattern:
        return SketchPattern(kind="rect")

    # -- the parts both share -----------------------------------------------

    def extents(self) -> None:
        box, inside = group("Extents")
        self.boundary_arrow = self.arrow("boundary", "Boundary", "#5b6ee1")
        inside.addLayout(row(self.boundary_arrow, "Boundary"))
        self.include = {}
        kinds = QtWidgets.QButtonGroup(self)
        line = row(stretch=False)
        for kind, tip in INCLUDE:
            b = option_button(kind, tip)
            b.setChecked(self.pattern.include == kind)
            b.toggled.connect(lambda on, k=kind: on and self._include(k))
            kinds.addButton(b)
            self.include[kind] = b
            line.addWidget(b)
        self.boundary_words = [dimmed("Include Geometry"),
                               dimmed("Occurrence Base Point")]
        line.addWidget(self.boundary_words[0])
        line.addStretch(1)
        inside.addLayout(line)
        self.base_arrow = self.arrow("base", "Occurrence Base Point")
        inside.addLayout(row(self.base_arrow, self.boundary_words[1]))
        self.body.addWidget(box)

    def more(self) -> QtWidgets.QWidget:
        out = QtWidgets.QWidget()
        grid = QtWidgets.QGridLayout(out)
        grid.setContentsMargins(0, 4, 0, 0)
        self.suppress_arrow = self.arrow("suppress", "Suppress")
        self.associative = QtWidgets.QCheckBox("Associative")
        self.associative.setChecked(True)
        self.associative.setToolTip(
            "The copies follow the original, and the pattern can be edited")
        self.fitted = QtWidgets.QCheckBox("Fitted")
        self.fitted.setChecked(self.pattern.fitted)
        self.fitted.setToolTip(
            "The distance or angle is that of the whole run, shared out "
            "evenly; unticked, it is the one between two copies")
        self.fitted.toggled.connect(self._fitted)
        grid.addLayout(row(self.suppress_arrow, "Suppress"), 0, 0)
        grid.addWidget(self.associative, 0, 1)
        grid.addWidget(self.fitted, 1, 1)
        return out

    def _fitted(self, on: bool) -> None:
        self.pattern.fitted = on
        self.show_preview()

    def _include(self, kind: str) -> None:
        self.pattern.include = kind
        self.refresh()
        self.show_preview()

    def _flip(self, name: str, on: bool) -> None:
        setattr(self.pattern, name, on)
        self.show_preview()

    # -- picks --------------------------------------------------------------

    def picked(self, role, eid, pid, point) -> bool:
        s, p = self.editor.sketch, self.pattern
        if role in ("line1", "line2"):
            # an end of the line is under the cursor as often as the line
            if eid is None or s.entities[eid].kind != "line":
                eid = next((e.id for e in s.entities.values()
                            if e.kind == "line" and pid in e.points), None)
            if eid is None:
                return False
            setattr(p, role, eid)
            return True
        if role == "axis":
            if pid is None and eid is not None \
                    and s.entities[eid].kind in ("circle", "arc", "ellipse"):
                pid = s.entities[eid].points[0]
            if pid is None:
                return False
            p.axis = pid
            return True
        if role == "boundary":
            if eid is None:
                return False
            if set(p.boundary) & {eid}:
                p.boundary = []
                return True
            if s.entities[eid].kind in ("circle", "ellipse"):
                p.boundary = [eid]
            else:
                chain, closed = s.offset_chain(eid) \
                    if s.entities[eid].kind in ("line", "arc") else ([], False)
                p.boundary = [e for e, _f in chain] if closed \
                    else p.boundary + [eid]
            return True
        if role == "base":
            if pid is None:
                return False
            p.base = pid
            return True
        if role == "suppress":
            return self._suppress(point)
        return False

    def _suppress(self, point) -> bool:
        layout = self._layout()
        if layout is None:
            return False
        s = self.editor.sketch
        from .sketcher import PICK_PIXELS, _dist_point_segment
        reach = PICK_PIXELS * self.editor.viewport.pixel_scale()
        best = None
        for at in layout.all[:PREVIEWED]:
            go = layout.move(at)
            for e in self._sources():
                run = [go(*q) for q in s.entity_polyline(e, 24)]
                for a, b in zip(run, run[1:]):
                    d = _dist_point_segment(point, a, b)
                    if d < reach and (best is None or d < best[0]):
                        best = (d, at)
        if best is None:
            return False
        at = list(best[1])
        if at in self.pattern.suppressed:
            self.pattern.suppressed.remove(at)
        else:
            self.pattern.suppressed.append(at)
        return True

    def _sources(self) -> List[int]:
        return self.geometry_ids()

    # -- the outcome --------------------------------------------------------

    def _read(self) -> SketchPattern:
        self.pattern.sources = self._sources()
        return self.pattern

    def ready(self) -> bool:
        return bool(self._sources())

    def _layout(self) -> Optional[sketchedit.Layout]:
        if not self.ready():
            return None
        try:
            out = sketchedit.Layout(self.editor.sketch, self._read(),
                                    self.values.scope())
        except ValueError as exc:
            self.say(str(exc)[:1].upper() + str(exc)[1:] + ".")
            return None
        self.say()
        return out

    def draw(self, viewport) -> None:
        s, p = self.editor.sketch, self.pattern
        to3d = self.editor._to3d

        def lines(eids, colour, width, dashed=False, move=None):
            runs = [[to3d(move(*q) if move else q)
                     for q in s.entity_polyline(e, 32)]
                    for e in eids if e in s.entities]
            shape = polylines_shape(runs)
            if shape is not None:
                viewport.draw_shape(shape, colour, width, preview=True,
                                    dashed=dashed)
        if p.kind == "rect":
            lines([p.line1, p.line2], C.sketch_hover, 2.6)
        elif p.axis in s.points:
            viewport.draw_point(to3d(s.points[p.axis].as_tuple()),
                                C.sketch_hover, 6.0, preview=True)
        lines(p.boundary, "#5b6ee1", 2.4)
        layout = self._layout()
        self.main_button.setEnabled(layout is not None)
        if layout is None:
            return
        gone = {tuple(a) for a in p.suppressed}
        for places, colour, dashed in (
                (layout.places, C.sketch_hover, False),
                ([a for a in layout.all if a in gone]
                 if self.role == "suppress" else [], C.text_dim, True)):
            runs = []
            for at in places[:PREVIEWED]:
                go = layout.move(at)
                runs += [[to3d(go(*q)) for q in s.entity_polyline(e, 32)]
                         for e in p.sources]
            shape = polylines_shape(runs)
            if shape is not None:
                viewport.draw_shape(shape, colour, 1.6, preview=True,
                                    dashed=dashed)

    def apply(self) -> None:
        if self._layout() is None:
            return
        ed = self.editor
        ed.begin_change()
        pattern = SketchPattern.from_dict(self._read().to_dict())
        try:
            if self.editing is not None:
                pattern.id = self.editing.id
                pattern.copies = self.editing.copies
                ed.sketch.patterns[pattern.id] = pattern
                ed.solve()
                if not self.associative.isChecked():
                    sketchedit.dissolve(ed.sketch, pattern.id)
                made = sum(len(m) for _a, m in pattern.copies)
            else:
                made = len(sketchedit.add_pattern(
                    ed.sketch, pattern, self.values.scope(),
                    self.associative.isChecked()))
        except ValueError as exc:
            ed.discard_change()
            self.say(str(exc))
            return
        ed._touch()
        self.end()
        self.host.status_message.setStyleSheet("")
        self.host.status_message.setText(
            "%s: %d copies." % (self.TITLE, made) if made != 1
            else "%s: 1 copy." % self.TITLE)

    def open_beside(self) -> None:
        super().open_beside()
        # with the geometry picked beforehand, the next arrow is the one
        # wanted
        self.take(self.NEXT if self.geometry_ids() and not self.editing
                  else "geometry")


class RectForm(PatternForm):
    TITLE = "Rectangular Pattern"
    ICON = "pattern"
    NEXT = "line1"

    def build(self) -> None:
        p = self.pattern
        self.body.addLayout(row(self.arrow("geometry", "Geometry"),
                                "Geometry"))
        both = QtWidgets.QHBoxLayout()
        both.setSpacing(8)
        self.parts = {}
        for k, count in ((1, "count"), (2, "count_down")):
            box, inside = group("Direction %d" % k)
            flip = option_button("flip", "Flip the direction")
            flip.setChecked(getattr(p, "flip%d" % k))
            flip.toggled.connect(lambda on, n=k: self._flip("flip%d" % n, on))
            middle = option_button("middle",
                                   "Midplane: copies to both sides")
            middle.setChecked(getattr(p, "mid%d" % k))
            middle.toggled.connect(lambda on, n=k: self._flip("mid%d" % n, on))
            inside.addLayout(row(self.arrow("line%d" % k,
                                            "Direction %d" % k),
                                 flip, middle))
            n = self.value(getattr(p, "count%d" % k), "")
            n.changed.connect(lambda w=n, a="count%d" % k:
                              self._typed(a, w))
            gap = self.value(getattr(p, "spacing%d" % k))
            gap.changed.connect(lambda w=gap, a="spacing%d" % k:
                                self._typed(a, w))
            inside.addLayout(row(sign(count, "How many, the original "
                                             "included"), n))
            inside.addLayout(row(sign("spacing", "How far apart"), gap))
            self.parts[k] = (flip, middle, n, gap)
            both.addWidget(box)
        self.body.addLayout(both)
        self.count, self.spacing = self.parts[1][2:]
        self.count2, self.spacing2 = self.parts[2][2:]
        self.extents()
        self.footer(("OK", self.apply, True), ("Cancel", self.reject, False),
                    more=self.more())
        self.refresh()

    def _typed(self, name: str, box) -> None:
        setattr(self.pattern, name, box.text())
        self.show_preview()

    def ready(self) -> bool:
        return bool(self._sources() and self.pattern.line1)

    def refresh(self) -> None:
        p = self.pattern
        filled = bool(p.boundary)
        for k in (1, 2):
            line = getattr(p, "line%d" % k)
            self.arrows["line%d" % k].set_filled(bool(line))
            for w in self.parts[k]:
                w.setEnabled(bool(line))
            self.parts[k][1].setEnabled(bool(line) and not filled)
            self.parts[k][2].setEnabled(bool(line) and not filled)
        self._extents_state()

    def _extents_state(self) -> None:
        p = self.pattern
        on = bool(p.boundary)
        self.boundary_arrow.set_filled(True)    # nothing is wanted here
        for b in self.include.values():
            b.setEnabled(on)
        self.base_arrow.setEnabled(on and p.include == "base")
        self.boundary_words[0].setEnabled(on)
        self.boundary_words[1].setEnabled(self.base_arrow.isEnabled())
        self.base_arrow.set_filled(bool(p.base) or not on)
        self.suppress_arrow.set_filled(True)
        self.fitted.setEnabled(not on)


class CircForm(PatternForm):
    TITLE = "Circular Pattern"
    ICON = "pattern_circ"
    NEXT = "axis"

    def fresh(self) -> SketchPattern:
        return SketchPattern(kind="circ", count1="6", angle="360",
                             fitted=True)

    def build(self) -> None:
        p = self.pattern
        self.flip = option_button("flip", "Flip the direction")
        self.flip.setChecked(p.flip1)
        self.flip.toggled.connect(lambda on: self._flip("flip1", on))
        self.middle = option_button("middle",
                                    "Midplane: copies to both sides")
        self.middle.setChecked(p.mid1)
        self.middle.toggled.connect(lambda on: self._flip("mid1", on))
        self.body.addLayout(row(
            self.arrow("geometry", "Geometry"), "Geometry", None,
            self.arrow("axis", "Axis"), "Axis", None, self.flip,
            self.middle))
        self.count = self.value(p.count1, "")
        self.count.changed.connect(lambda: self._typed("count1", self.count))
        self.angle = self.value(p.angle, "deg")
        self.angle.changed.connect(lambda: self._typed("angle", self.angle))
        self.body.addLayout(row(
            sign("count_round", "How many, the original included"),
            self.count, sign("angle", "Over what angle"), self.angle))
        self.extents()
        self.footer(("OK", self.apply, True), ("Cancel", self.reject, False),
                    more=self.more())
        self.refresh()

    _typed = RectForm._typed
    _extents_state = RectForm._extents_state

    def ready(self) -> bool:
        return bool(self._sources() and self.pattern.axis)

    def refresh(self) -> None:
        p = self.pattern
        self.arrows["axis"].set_filled(bool(p.axis))
        for w in (self.flip, self.middle, self.count, self.angle):
            w.setEnabled(bool(p.axis))
        if p.boundary:
            self.count.setEnabled(False)
            self.middle.setEnabled(False)
        self._extents_state()


class MirrorForm(SketchForm):
    """Inventor's sketch Mirror: apply as many times as wanted, then Done."""

    TITLE = "Mirror"
    ICON = "mirror"
    HINTS = {"geometry": "Pick the geometry to mirror, or drag a box round "
                         "it.",
             "line": "Pick the line to mirror about."}

    def build(self) -> None:
        self.line: Optional[int] = None
        self.body.addLayout(row(self.arrow("geometry", "Select"), "Select",
                                None, self.arrow("line", "Mirror line"),
                                "Mirror line"))
        self.footer(("Apply", self.apply, True), ("Done", self.done_, False))

    def picked(self, role, eid, pid, point) -> bool:
        s = self.editor.sketch
        if role != "line" or eid is None or s.entities[eid].kind != "line":
            return False
        self.line = eid
        if eid in self.editor.selected_entities:
            self.editor.selected_entities.remove(eid)
            self.editor.render()
        return True

    def refresh(self) -> None:
        self.arrows["line"].set_filled(self.line is not None)
        self.main_button.setEnabled(bool(self._sources())
                                    and self.line is not None)

    def _sources(self) -> List[int]:
        return [e for e in self.geometry_ids() if e != self.line]

    def draw(self, viewport) -> None:
        s = self.editor.sketch
        if self.line not in s.entities:
            self.line = None
            return
        from ..core.sketch import Sketch
        to3d = self.editor._to3d
        shape = polylines_shape([[to3d(q) for q in
                                  s.entity_polyline(self.line)]])
        if shape is not None:
            viewport.draw_shape(shape, C.sketch_hover, 2.6, preview=True)
        if not self._sources():
            return
        trial = Sketch.from_dict(s.to_dict())
        try:
            made = trial.mirror(self._sources(), self.line)
        except ValueError as exc:
            self.say(str(exc))
            return
        self.say()
        shape = polylines_shape([[to3d(q) for q in
                                  trial.entity_polyline(e, 32)]
                                 for e in made])
        if shape is not None:
            viewport.draw_shape(shape, C.sketch_hover, 1.6, preview=True)

    def apply(self) -> None:
        ed = self.editor
        if not self._sources() or self.line is None:
            return
        ed.begin_change()
        try:
            made = ed.sketch.mirror(self._sources(), self.line)
        except ValueError as exc:
            ed.discard_change()
            self.say(str(exc))
            return
        ed.selected_entities = []
        ed._touch()
        self.take("geometry")
        self.after_pick()
        self.host.status_message.setStyleSheet("")
        self.host.status_message.setText("Mirror: %d new piece(s)."
                                         % len(made))

    def open_beside(self) -> None:
        s = self.editor.sketch
        picked = self.geometry_ids()
        guides = [e for e in picked if s.entities[e].kind == "line"
                  and s.entities[e].construction]
        if guides and len(picked) > 1:
            # a construction line among them is there to mirror about
            self.line = guides[0]
            self.editor.selected_entities.remove(self.line)
        super().open_beside()
        self.take("line" if self.geometry_ids() and self.line is None
                  else "geometry")


FORMS = {"rect": RectForm, "circ": CircForm, "mirror": MirrorForm}


def open_pattern(host, kind: str, pattern: Optional[SketchPattern] = None
                 ) -> Optional[SketchForm]:
    if not host.editor.active:
        return None
    form = FORMS[kind](host, pattern) if pattern is not None \
        else FORMS[kind](host)
    form.open_beside()
    return form
