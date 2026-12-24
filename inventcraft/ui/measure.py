"""Measure, the Inventor way: two picks, and what lies between them.

Points, edges and faces are all pickable at once, the nearest under the
cursor winning, so a corner gives a point and the middle of a face gives
the face, with no mode to choose first.  So are the sketches on show:
their points, lines, arcs and circles, which a frame's skeleton is made
of, measured as the model's are.  One pick says what it is: where a
point is, how long an edge is and its diameter if round, a face's area and
its diameter if round.  Two picks say how far apart they are, the shortest
way, with that distance split into X, Y and Z, and the angle between them
when both are flat faces or straight edges.  A third pick starts again.
In the view a line runs between the two nearest points, with the distance
on it.

M opens it, as in Inventor.  It works in parts and assemblies, where a pick
on a component is measured where the component sits.

Two picks are also named for what they are (face to face, axis to axis,
point to plane) with the gap between parallel faces, the distance between
axes, and the least and the greatest distance.  The label in the view can
be dragged out of the way; a leader keeps it tied to the measurement.
"""

from __future__ import annotations

import math
from typing import List, Optional, Sequence, Tuple

from PySide6 import QtCore, QtGui, QtWidgets

from ..core import kernel
from ..core import units as unitlib
from . import icons
from .theme import C

PICKS = 2


def closest(a, b) -> Optional[Tuple[float, Tuple[float, ...], Tuple[float, ...]]]:
    """The shortest distance between two shapes, and the two points it is
    between, one on each."""
    from OCP.BRepExtrema import BRepExtrema_DistShapeShape

    try:
        probe = BRepExtrema_DistShapeShape(a, b)
        if not probe.IsDone() or probe.NbSolution() < 1:
            return None
        pa, pb = probe.PointOnShape1(1), probe.PointOnShape2(1)
        return (probe.Value(), (pa.X(), pa.Y(), pa.Z()),
                (pb.X(), pb.Y(), pb.Z()))
    except Exception:                                   # noqa: BLE001
        return None


def describe(shape) -> Tuple[str, List[Tuple[str, float, str]]]:
    """What a pick is, and its own measures: (kind, [(name, value, unit
    kind)]) with unit kind "length", "area" or "point"."""
    from OCP.TopAbs import TopAbs_EDGE, TopAbs_FACE, TopAbs_VERTEX
    from OCP.TopoDS import TopoDS

    from ..core.constraints3d import AXIS, frame_from_shape

    kind = shape.ShapeType()
    frame = frame_from_shape(shape)
    if kind == TopAbs_VERTEX:
        return "Point", [("at", 0.0, "point")]
    if kind == TopAbs_EDGE:
        out = [("Length", kernel.edge_length(TopoDS.Edge_s(shape)),
                "length")]
        if frame is not None and frame.kind == AXIS and frame.radius > 0:
            out.append(("Diameter", 2.0 * frame.radius, "length"))
            return "Circular edge", out
        return "Edge", out
    if kind == TopAbs_FACE:
        out = [("Area", kernel.surface_area(shape), "area")]
        if frame is not None and frame.kind == AXIS and frame.radius > 0:
            out.append(("Diameter", 2.0 * frame.radius, "length"))
            return "Round face", out
        return "Face", out
    return "Shape", []


def _ends(edge) -> Tuple[Tuple[float, ...], Tuple[float, ...]]:
    from OCP.BRepAdaptor import BRepAdaptor_Curve
    curve = BRepAdaptor_Curve(edge)
    a = curve.Value(curve.FirstParameter())
    b = curve.Value(curve.LastParameter())
    return (a.X(), a.Y(), a.Z()), (b.X(), b.Y(), b.Z())


def _shared_edge(fa, fb):
    """The edge two faces meet along, or None."""
    from OCP.TopAbs import TopAbs_EDGE
    for ea in kernel.explore(fa, TopAbs_EDGE):
        for eb in kernel.explore(fb, TopAbs_EDGE):
            if ea.IsSame(eb):
                return ea
    return None


def angle_detail(a, b) -> Optional[Tuple[float, Optional[Tuple[float, ...]],
                                         str]]:
    """The angle between two flat faces or two straight edges: (degrees,
    where to show it, what it is), else None.

    Two edges meeting at a point give the corner between them, 0 to 180,
    however each was drawn; two faces meeting along an edge give the
    corner between them, as a protractor laid on the part reads it: 90
    for a box's sides, 135 for a 45 degree chamfer and its face.  Apart,
    two lines give the angle between them, 0 to 90, and two faces the
    angle between their outward sides, 180 for a plate's two faces.
    """
    from OCP.BRepAdaptor import BRepAdaptor_Curve
    from OCP.GeomAbs import GeomAbs_CurveType
    from OCP.TopAbs import TopAbs_EDGE, TopAbs_FACE
    from OCP.TopoDS import TopoDS

    from ..core.constraints3d import PLANE, frame_from_shape

    def deg(u, v) -> float:
        dot = sum(u[i] * v[i] for i in range(3))
        return math.degrees(math.acos(max(-1.0, min(1.0, dot))))

    def unit(v):
        n = math.sqrt(sum(c * c for c in v)) or 1.0
        return tuple(c / n for c in v)

    kinds = (a.ShapeType(), b.ShapeType())
    if kinds == (TopAbs_EDGE, TopAbs_EDGE):
        ea, eb = TopoDS.Edge_s(a), TopoDS.Edge_s(b)
        try:
            for e in (ea, eb):
                if BRepAdaptor_Curve(e).GetType() \
                        != GeomAbs_CurveType.GeomAbs_Line:
                    return None
            pa, pb = _ends(ea), _ends(eb)
        except Exception:                               # noqa: BLE001
            return None
        reach = max(math.dist(*pa), math.dist(*pb))
        for i in range(2):
            for j in range(2):
                if math.dist(pa[i], pb[j]) <= 1e-6 * max(1.0, reach):
                    corner = pa[i]
                    u = unit([pa[1 - i][k] - corner[k] for k in range(3)])
                    v = unit([pb[1 - j][k] - corner[k] for k in range(3)])
                    return deg(u, v), corner, "at the corner they meet"
        u = unit([pa[1][k] - pa[0][k] for k in range(3)])
        v = unit([pb[1][k] - pb[0][k] for k in range(3)])
        angle = deg(u, v)
        return min(angle, 180.0 - angle), None, "between the two lines"
    if kinds == (TopAbs_FACE, TopAbs_FACE):
        fa, fb = frame_from_shape(a), frame_from_shape(b)
        if fa is None or fb is None or fa.kind != PLANE or fb.kind != PLANE:
            return None
        normals = deg(fa.direction, fb.direction)
        edge = _shared_edge(a, b)
        if edge is not None:
            ends = _ends(TopoDS.Edge_s(edge))
            middle = tuple((ends[0][k] + ends[1][k]) / 2.0 for k in range(3))
            return 180.0 - normals, middle, "at the edge they meet"
        return normals, None, "between the two planes"
    return None


def angle_between(a, b) -> Optional[float]:
    """Degrees between two flat faces or two straight edges, else None:
    see angle_detail."""
    found = angle_detail(a, b)
    return found[0] if found is not None else None


class MeasureDialog(QtWidgets.QDialog):
    """Two picks, measured: see the module's note."""

    def __init__(self, host, parent=None) -> None:
        super().__init__(parent or host)
        self.host = host
        self.picks: List = []
        # what each pick is called, when it says more than its shape does:
        # a sketch's point or line
        self._names: dict = {}
        # the picks that are planes and axes with no size of their own
        self._endless: List = []
        self._drawn: List = []
        self._eaten = False
        # the label, moved by dragging: pixels from where it would sit
        self.label_offset = (0, 0)
        self._dragging = False
        self._named = None
        self.setWindowTitle("Measure")
        self.setWindowIcon(icons.icon("measure", 24))
        self.setWindowFlags(QtCore.Qt.Tool | QtCore.Qt.WindowTitleHint
                            | QtCore.Qt.WindowCloseButtonHint)
        self.setMinimumWidth(320)

        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(12, 10, 12, 10)
        layout.setSpacing(8)

        hint = QtWidgets.QLabel(
            "Pick a point, an edge or a face, then a second one. A third "
            "pick starts again. An origin plane or axis is picked in the "
            "tree.")
        hint.setWordWrap(True)
        hint.setProperty("hint", True)
        layout.addWidget(hint)

        # a point's place, and dX dY dZ, read from here
        self.frame = QtWidgets.QComboBox()
        self.frame.addItem("The part's origin", "")
        document = getattr(host, "active_document", None)
        systems = getattr(document, "coordinate_systems", None)
        for name in (systems() if systems is not None else ()):
            self.frame.addItem(icons.icon("ucs", 15), name, name)
        self.frame.setToolTip("Which coordinate system X, Y and Z are in")
        self.frame.currentIndexChanged.connect(lambda _i: self.refresh())
        if self.frame.count() > 1:
            layout.addWidget(self.frame)
        else:
            self.frame.setParent(self)
            self.frame.hide()

        self.readout = QtWidgets.QPlainTextEdit()
        self.readout.setReadOnly(True)
        self.readout.setMinimumHeight(170)
        mono = QtGui.QFontDatabase.systemFont(QtGui.QFontDatabase.FixedFont)
        self.readout.setFont(mono)
        layout.addWidget(self.readout, 1)

        row = QtWidgets.QHBoxLayout()
        restart = QtWidgets.QPushButton("Restart")
        restart.setToolTip("Forget both picks")
        restart.clicked.connect(self.restart)
        copy = QtWidgets.QPushButton("Copy")
        copy.setToolTip("Copy what is measured, to paste elsewhere")
        copy.clicked.connect(self.copy)
        close = QtWidgets.QPushButton("Close")
        close.clicked.connect(self.close)
        row.addWidget(restart)
        row.addWidget(copy)
        row.addStretch(1)
        row.addWidget(close)
        layout.addLayout(row)

        viewport = self.host.viewport
        self._previous_mode = viewport.selection_mode
        viewport.set_selection_mode("measure")
        viewport.clear_selection()
        # a click on a sketch is looked at before the model gets it
        viewport.installEventFilter(self)
        self.refresh()

    def eventFilter(self, watched, event) -> bool:
        """A click on a sketch's point, line or curve is a pick; anything
        else goes on to the view, to pick the model."""
        kind = event.type()
        pos_of = (lambda e: e.position().toPoint() if hasattr(e, "position")
                  else e.pos())
        if self._dragging:
            if kind == QtCore.QEvent.MouseMove:
                self.move_label(pos_of(event))
                return True
            if kind == QtCore.QEvent.MouseButtonRelease:
                self._dragging = False
                return True
        if kind == QtCore.QEvent.MouseButtonPress \
                and event.button() == QtCore.Qt.LeftButton \
                and event.modifiers() == QtCore.Qt.NoModifier \
                and self.near_label(pos_of(event)):
            self._dragging = True
            return True
        if kind == QtCore.QEvent.MouseButtonPress \
                and event.button() == QtCore.Qt.LeftButton \
                and event.modifiers() == QtCore.Qt.NoModifier:
            finder = getattr(self.host, "sketch_geometry_at", None)
            pos = event.position().toPoint() if hasattr(event, "position") \
                else event.pos()
            found = finder(pos.x(), pos.y()) if finder else None
            if found is not None:
                self.take(found[0], found[1])
                self._eaten = True
                return True
        if kind == QtCore.QEvent.MouseButtonRelease and self._eaten:
            self._eaten = False
            return True
        return False

    def take(self, shape, name: str = "") -> None:
        """One more pick: the next of the two, or a fresh start."""
        if len(self.picks) >= PICKS:
            self.picks = []
            self._names = {}
            self.label_offset = (0, 0)
        if not any(shape.IsSame(p) for p in self.picks):
            self.picks.append(shape)
            if name:
                self._names[id(shape)] = name
        self.refresh()

    # -- picking --------------------------------------------------------------

    def on_selection(self) -> None:
        """A pick in the view: the next of the two, or a fresh start."""
        shapes = self.host.viewport.selected_shapes()
        if not shapes:
            return
        self.take(shapes[-1])

    def take_datum(self, datum) -> None:
        """An origin plane, axis or point, or a work one, clicked in the
        tree: measured to as if it went on for ever."""
        from ..core import datums
        document = getattr(self.host, "active_document", None)
        whole = getattr(document, "shape", None)
        box = kernel.bounding_box(whole) if whole is not None \
            and not whole.IsNull() else None
        shape = datums.shape(datum, box)
        if len(self.picks) >= PICKS:
            self.picks = []
        self._endless.append(shape)
        self.take(shape, datum.name)

    def on_tree_pick(self, kind: str, key: str) -> bool:
        """A row of the part's tree."""
        from ..core import datums
        document = getattr(self.host, "document", None)
        if kind == "feature":
            feature = document.feature(int(key))
            key = getattr(feature, "name", "")
        elif kind == "origin_point":
            key = "point"
        elif kind not in ("plane", "axis", "ucs_point"):
            return False
        found = datums.of_part(document, key)
        if found is None:
            return False
        self.take_datum(found)
        return True

    def take_origin(self, occurrence_id: int, what: str) -> bool:
        """An origin's plane, axis or point in an assembly's tree."""
        from ..core import datums
        document = self.host.active_document
        found = datums.origin(what)
        if found is None:
            return False
        if occurrence_id:
            o = document.occurrence(occurrence_id)
            if o is None:
                return False
            turn = o.placement.matrix()
            found = found._replace(
                origin=o.placement.apply_point(found.origin),
                direction=tuple(float(c) for c in turn @ found.direction),
                name="%s, %s" % (o.name, found.name))
        self.take_datum(found)
        return True

    def _is_endless(self, shape) -> bool:
        return any(shape is e for e in self._endless)

    def restart(self) -> None:
        self.picks = []
        self._names = {}
        self.host.viewport.clear_selection()
        self.refresh()

    # -- what is shown --------------------------------------------------------

    def _unit(self) -> str:
        document = getattr(self.host, "active_document", None)
        return unitlib.known(getattr(document, "units", "mm") or "mm")

    def lines(self) -> List[str]:
        """The readout, line by line."""
        unit = self._unit()

        def length(v: float) -> str:
            return unitlib.length_text(v, unit, 6)

        system = None
        if self.frame.currentData():
            system = self.host.active_document.coordinate_systems().get(
                self.frame.currentData())

        def seen(v, place: bool):
            """A place, or a direction, as the coordinate system has it."""
            if system is None:
                return v
            if place:
                v = [v[i] - system.origin[i] for i in range(3)]
            return [sum(v[i] * d[i] for i in range(3)) for d in (
                system.xdir, system.ydir, system.normal)]

        def number(v: float) -> str:
            return unitlib.fmt(unitlib.to_unit(v, unit), 6)

        if not self.picks:
            return ["Select geometry in the view: a point, an edge or a "
                    "face, of the model or of a sketch."]
        out = []
        for index, shape in enumerate(self.picks):
            kind, measures = describe(shape)
            if self._is_endless(shape):
                measures = [m for m in measures if m[2] == "point"]
            kind = self._names.get(id(shape), kind)
            out.append("%s  %s" % ("First " if index == 0 else "Second",
                                   kind))
            for name, value, sort in measures:
                if sort == "point":
                    p = seen(kernel.shape_centre(shape), True)
                    out.append("    X %s   Y %s   Z %s" % tuple(
                        number(c) for c in p))
                elif sort == "area":
                    out.append("    %s %s" % (name, unitlib.area_text(
                        value, unit, 6)))
                else:
                    out.append("    %s %s" % (name, length(value)))
        if len(self.picks) == PICKS:
            found = closest(*self.picks)
            out.append("")
            if found is None:
                out.append("These two cannot be measured between.")
            else:
                distance, pa, pb = found
                delta = seen([pb[i] - pa[i] for i in range(3)], False)
                out.append("Distance  %s" % length(distance))
                out.append("    dX %s   dY %s   dZ %s" % tuple(
                    number(abs(c)) for c in delta))
                found = angle_detail(*self.picks)
                if found is not None:
                    out.append("Angle     %s deg, %s" % (
                        unitlib.fmt(found[0], 4), found[2]))
                named = None if any(map(self._is_endless, self.picks)) \
                    else self.named()
                if named is not None:
                    from ..core.inspection import named_lines
                    out.append("")
                    out += named_lines(named, unit)
        elif len(self.picks) == 1:
            out.append("")
            out.append("Pick a second one to measure between them.")
        return out

    def named(self):
        """The two picks named, with the least and the greatest distance:
        worked out once for a pair."""
        if len(self.picks) != PICKS:
            self._named = None
            return None
        key = tuple(id(p) for p in self.picks)
        if self._named is None or self._named[0] != key:
            from ..core.inspection import named
            try:
                self._named = (key, named(*self.picks))
            except Exception:                           # noqa: BLE001
                self._named = (key, None)
        return self._named[1]

    def refresh(self) -> None:
        self.readout.setPlainText("\n".join(self.lines()))
        self._draw()

    # -- the label, dragged ---------------------------------------------------

    def _anchor(self):
        """Where the distance's label belongs: the middle of its line."""
        if len(self.picks) != PICKS:
            return None
        found = closest(*self.picks)
        if found is None:
            return None
        _d, pa, pb = found
        return tuple((pa[i] + pb[i]) / 2.0 for i in range(3))

    def label_at(self):
        """The label's place in the world, moved by its offset."""
        anchor = self._anchor()
        if anchor is None:
            return None
        if self.label_offset == (0, 0):
            return anchor
        viewport = self.host.viewport
        x, y = viewport.project(anchor)
        return viewport.unproject(x + self.label_offset[0],
                                  y + self.label_offset[1])

    def near_label(self, pos) -> bool:
        at = self.label_at()
        if at is None:
            return False
        x, y = self.host.viewport.project(at)
        return abs(pos.x() - x) < 40 and abs(pos.y() - y) < 14

    def move_label(self, pos) -> None:
        anchor = self._anchor()
        if anchor is None:
            return
        x, y = self.host.viewport.project(anchor)
        self.label_offset = (pos.x() - x, pos.y() - y)
        self._draw()

    def copy(self) -> None:
        QtWidgets.QApplication.clipboard().setText(
            self.readout.toPlainText())

    def _draw(self) -> None:
        """The line between the two nearest points, with the distance on it."""
        viewport = self.host.viewport
        viewport.remove_drawn(self._drawn)
        self._drawn = []
        with viewport.collecting() as drawn:
            # a sketch's pick, picked out: the view's own selection only
            # ever shows the model's
            for shape in self.picks:
                if id(shape) in self._names:
                    viewport.draw_shape(shape, C.annotation, 3.2)
        self._drawn = drawn
        if len(self.picks) != PICKS:
            viewport.on_top(drawn)
            viewport.redraw()
            return
        found = closest(*self.picks)
        if found is None:
            viewport.on_top(drawn)
            viewport.redraw()
            return
        distance, pa, pb = found
        with viewport.collecting() as drawn:
            viewport.draw_point(pa, C.annotation, 4.0)
            viewport.draw_point(pb, C.annotation, 4.0)
            if distance > 1e-9:
                viewport.draw_edge(pa, pb, C.annotation, 2.4, dashed=True)
            middle = [(pa[i] + pb[i]) / 2.0 for i in range(3)]
            at = self.label_at() or middle
            if self.label_offset != (0, 0):
                # a leader back to what it measures
                viewport.draw_edge(middle, at, C.annotation, 1.2)
            viewport.draw_text(unitlib.length_text(distance, self._unit(), 6),
                               at, C.annotation, 16.0)
            # the angle where it is, so it is clear which one it is
            found = angle_detail(*self.picks)
            if found is not None and found[1] is not None:
                viewport.draw_text("%s\u00b0" % unitlib.fmt(found[0], 4),
                                   found[1], C.annotation, 16.0)
        # over the model, as Inventor draws it: a line from corner to
        # corner of a box runs through the box
        self._drawn += drawn
        viewport.on_top(self._drawn)
        viewport.redraw()

    # -- going ------------------------------------------------------------------

    def keyPressEvent(self, event: QtGui.QKeyEvent) -> None:
        if event.key() == QtCore.Qt.Key_Escape:
            self.close()
            return
        super().keyPressEvent(event)

    def closeEvent(self, event: QtGui.QCloseEvent) -> None:
        viewport = self.host.viewport
        viewport.removeEventFilter(self)
        viewport.remove_drawn(self._drawn)
        self._drawn = []
        viewport.set_selection_mode(self._previous_mode or "face")
        viewport.clear_selection()
        if getattr(self.host, "measure_dialog", None) is self:
            self.host.measure_dialog = None
        super().closeEvent(event)
