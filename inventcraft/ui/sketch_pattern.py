"""The Sketch tab's Pattern panel (GitHub #63): Rectangular Pattern, Circular
Pattern and Mirror, each a panel read from the top down.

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
from .cadform import SketchForm, counted, polylines_shape, row
from .theme import C

PREVIEWED = 400             # occurrences drawn before OK, the rest implied
INCLUDE = (("whole", "That fit whole"),
           ("centre", "With their centre inside"),
           ("base", "With their origin inside"))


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
            self.head.title.setText("Edit " + self.TITLE)
            self.main_button.setText("Update pattern")
            self.editor.selected_entities = list(pattern.sources)

    def fresh(self) -> SketchPattern:
        return SketchPattern(kind="rect")

    # -- the parts both share -----------------------------------------------

    def sides(self, k: int):
        """The two boxes that say which way a direction runs."""
        p = self.pattern
        flip = QtWidgets.QCheckBox("Reverse")
        flip.setChecked(getattr(p, "flip%d" % k))
        flip.toggled.connect(lambda on: self._flip("flip%d" % k, on))
        middle = QtWidgets.QCheckBox("Both sides")
        middle.setToolTip("Copies to both sides of the original")
        middle.setChecked(getattr(p, "mid%d" % k))
        middle.toggled.connect(lambda on: self._flip("mid%d" % k, on))
        holder = QtWidgets.QWidget()
        line = row(flip, middle)
        line.setContentsMargins(0, 0, 0, 0)
        holder.setLayout(line)
        self.form.add("", holder)
        return flip, middle

    def extents(self) -> None:
        p = self.pattern
        self.form.add_section("Boundary options", folded=not p.boundary)
        self.boundary_arrow = self.form.add(
            "Boundary", self.arrow("boundary", "Pick a closed loop"))
        self.boundary_arrow.needed = False
        self.boundary_arrow.words_changed()
        self.include = QtWidgets.QComboBox()
        for kind, words in INCLUDE:
            self.include.addItem(words, kind)
        self.include.setCurrentIndex(self.include.findData(p.include))
        self.include.currentIndexChanged.connect(
            lambda _i: self._include(self.include.currentData()))
        self.form.add("Keep copies", self.include)
        self.base_arrow = self.form.add(
            "Instance origin", self.arrow("base", "Pick point"))

    def more(self) -> None:
        self.form.add_section("Pattern options", folded=True)
        self.suppress_arrow = self.form.add(
            "Leave out", self.arrow("suppress", "Click copies"))
        self.suppress_arrow.needed = False
        self.suppress_arrow.words_changed()
        self.associative = QtWidgets.QCheckBox("Copies follow the original")
        self.associative.setChecked(True)
        self.associative.setToolTip("And the pattern can be edited later")
        self.fitted = QtWidgets.QCheckBox("Size is that of the whole run")
        self.fitted.setChecked(self.pattern.fitted)
        self.fitted.setToolTip(
            "The distance or angle is shared out evenly over all of them; "
            "unticked, it is the one between two copies")
        self.fitted.toggled.connect(self._fitted)
        self.form.add("", self.associative)
        self.form.add("", self.fitted)

    def let_go(self, role: str) -> None:
        super().let_go(role)
        if role in ("line1", "line2", "axis", "boundary", "base"):
            setattr(self.pattern, role,
                    getattr(SketchPattern(kind=self.pattern.kind), role))
        elif role == "suppress":
            self.pattern.suppressed = []

    def sum_up(self, layout) -> None:
        self.summary.say(counted(len(layout.places) + 1, "instance"),
                         self.size())

    def size(self) -> str:
        return ""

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
            self.summary.say()
            return
        self.sum_up(layout)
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
        self.form.add("Geometry", self.arrow("geometry", "Pick objects"))
        self.parts = {}
        for k, side in ((1, "A"), (2, "B")):
            self.form.add_section("Direction " + side)
            self.form.add("Axis", self.arrow("line%d" % k, "Pick a line"))
            n = self.value(getattr(p, "count%d" % k), "")
            n.changed.connect(lambda w=n, a="count%d" % k:
                              self._typed(a, w))
            n.setToolTip("How many, the original included")
            gap = self.value(getattr(p, "spacing%d" % k))
            gap.changed.connect(lambda w=gap, a="spacing%d" % k:
                                self._typed(a, w))
            self.form.add("Instances", n)
            self.form.add("Spacing", gap)
            self.parts[k] = self.sides(k) + (n, gap)
        self.arrows["line2"].needed = False
        self.arrows["line2"].words_changed()
        self.count, self.spacing = self.parts[1][2:]
        self.count2, self.spacing2 = self.parts[2][2:]
        self.extents()
        self.more()
        self.footer(("Cancel", self.reject, False),
                    ("Create pattern", self.apply, True))
        self.refresh()

    def size(self) -> str:
        p, runs = self.pattern, []
        if p.boundary:
            return ""
        for k in (1, 2):
            if getattr(p, "line%d" % k):
                _flip, _mid, n, gap = self.parts[k]
                runs.append(gap.value() * (1 if p.fitted else
                                           max(0, round(n.value()) - 1)))
        return " \u00d7 ".join(self.length(r) for r in runs)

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
            self.arrows["line%d" % k].set_words(self.line_words(line))
            for w in self.parts[k]:
                w.setEnabled(bool(line))
            self.parts[k][1].setEnabled(bool(line) and not filled)
            self.parts[k][2].setEnabled(bool(line) and not filled)
        self._extents_state()

    def _extents_state(self) -> None:
        p = self.pattern
        on = bool(p.boundary)
        self.boundary_arrow.set_words(counted(len(p.boundary), "edge"))
        self.include.setEnabled(on)
        self.base_arrow.setEnabled(on and p.include == "base")
        s = self.editor.sketch
        self.base_arrow.set_words(self.point_words(
            s.points[p.base].as_tuple()) if p.base in s.points else "")
        self.suppress_arrow.set_words(counted(len(p.suppressed), "copy")
                                      .replace("copys", "copies"))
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
        self.form.add("Geometry", self.arrow("geometry", "Pick objects"))
        self.form.add("Axis", self.arrow("axis", "Pick a point or a circle"))
        self.count = self.value(p.count1, "")
        self.count.setToolTip("How many, the original included")
        self.count.changed.connect(lambda: self._typed("count1", self.count))
        self.angle = self.value(p.angle, "deg")
        self.angle.changed.connect(lambda: self._typed("angle", self.angle))
        self.form.add("Instances", self.count)
        self.form.add("Angle", self.angle)
        self.flip, self.middle = self.sides(1)
        self.extents()
        self.more()
        self.footer(("Cancel", self.reject, False),
                    ("Create pattern", self.apply, True))
        self.refresh()

    def size(self) -> str:
        return "%g\u00b0" % self.angle.value() \
            + ("" if self.pattern.fitted else " apart")

    _typed = RectForm._typed
    _extents_state = RectForm._extents_state

    def ready(self) -> bool:
        return bool(self._sources() and self.pattern.axis)

    def refresh(self) -> None:
        p = self.pattern
        s = self.editor.sketch
        self.arrows["axis"].set_words(self.point_words(
            s.points[p.axis].as_tuple()) if p.axis in s.points else "")
        for w in (self.flip, self.middle, self.count, self.angle):
            w.setEnabled(bool(p.axis))
        if p.boundary:
            self.count.setEnabled(False)
            self.middle.setEnabled(False)
        self._extents_state()


class MirrorForm(SketchForm):
    """Mirror, as many times as wanted, then Finish."""

    TITLE = "Mirror"
    ICON = "mirror"
    HINTS = {"geometry": "Pick the geometry to mirror, or drag a box round "
                         "it.",
             "line": "Pick the line to mirror about."}

    def build(self) -> None:
        self.line: Optional[int] = None
        self.form.add("Selection", self.arrow("geometry", "Pick objects"))
        self.form.add("Mirror line", self.arrow("line", "Pick a line"))
        self.footer(("Finish", self.done_, False),
                    ("Mirror", self.apply, True))

    def let_go(self, role: str) -> None:
        super().let_go(role)
        if role == "line":
            self.line = None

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
        self.arrows["line"].set_words(self.line_words(self.line))
        self.main_button.setEnabled(bool(self._sources())
                                    and self.line is not None)

    def _sources(self) -> List[int]:
        return [e for e in self.geometry_ids() if e != self.line]

    def draw(self, viewport) -> None:
        s = self.editor.sketch
        self.summary.say()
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
        self.summary.say(counted(len(made), "new object"))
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
