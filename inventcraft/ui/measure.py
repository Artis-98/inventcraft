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

The window is Inventor's: the results first, then each pick on its own, in
groups that fold, and how the numbers are written under Advanced Properties.
A number under the cursor has a minus and a plus that take it from, or add
it to, a sum kept below the rest.  Beside what Inventor says it gives a
face's perimeter, what two edges or two faces come to together, and whether
the two are parallel or square, as SolidWorks does.  The distance drawn may
be the least, the greatest or from middle to middle, and its X, Y and Z be
drawn as well.  A click on nothing starts again.
"""

from __future__ import annotations

import math
from typing import Any, List, NamedTuple, Optional, Sequence, Tuple

from PySide6 import QtCore, QtGui, QtWidgets

from ..core import kernel, prefs
from ..core import units as unitlib
from . import i18n, icons
from .cadform import option_button
from .theme import C
from .triad import COLOURS
from .widgets import SectionBand

PICKS = 2
# which of the distances the line in the view and X, Y and Z are of
NEAREST, FARTHEST, CENTRES = "minimum", "maximum", "centres"
KINDS = ((NEAREST, "Minimum Distance"), (FARTHEST, "Maximum Distance"),
         (CENTRES, "Center to Center"))
DECIMALS = 3
ANGLE_DECIMALS = 2
MOST_DECIMALS = 8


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


def perimeter(face) -> float:
    """How long a face's outlines are, its holes' with them.  The seam a
    round face is closed along is not one."""
    from OCP.BRep import BRep_Tool
    from OCP.TopAbs import TopAbs_EDGE
    from OCP.TopoDS import TopoDS
    face = TopoDS.Face_s(face)
    edges = [TopoDS.Edge_s(e) for e in kernel.explore(face, TopAbs_EDGE)]
    return sum(kernel.edge_length(e) for i, e in enumerate(edges)
               if not BRep_Tool.Degenerated_s(e)
               and not BRep_Tool.IsClosed_s(e, face)
               and not any(e.IsSame(other) for other in edges[:i]))


def _circle(edge):
    """(radius, centre, degrees of it there are) of a round edge."""
    from OCP.BRepAdaptor import BRepAdaptor_Curve
    from OCP.GeomAbs import GeomAbs_CurveType
    try:
        curve = BRepAdaptor_Curve(edge)
        if curve.GetType() != GeomAbs_CurveType.GeomAbs_Circle:
            return None
        circle = curve.Circle()
        at = circle.Location()
        return circle.Radius(), (at.X(), at.Y(), at.Z()), math.degrees(
            curve.LastParameter() - curve.FirstParameter())
    except Exception:                                   # noqa: BLE001
        return None


def _middle(shape):
    """The middle of a round edge or face: (a point, the axis' direction
    for a face, which has no one middle along it), or None."""
    from OCP.TopAbs import TopAbs_EDGE, TopAbs_FACE
    from OCP.TopoDS import TopoDS

    from ..core.constraints3d import AXIS, frame_from_shape
    if shape.ShapeType() == TopAbs_EDGE:
        found = _circle(TopoDS.Edge_s(shape))
        return None if found is None else (found[1], None)
    if shape.ShapeType() == TopAbs_FACE:
        frame = frame_from_shape(shape)
        if frame is None or frame.kind != AXIS or frame.radius <= 0:
            return None
        way = frame.direction
        # the axis' point beside the face's own middle
        at = kernel.shape_centre(shape)
        along = sum((at[i] - frame.origin[i]) * way[i] for i in range(3))
        return tuple(frame.origin[i] + along * way[i]
                     for i in range(3)), tuple(way)
    return None


def between_centres(a, b):
    """From one round pick's middle to the other's, as closest() says it:
    (distance, point, point).  A round face goes by its axis."""
    first, second = _middle(a), _middle(b)
    if first is None or second is None:
        return None
    p, q = list(first[0]), list(second[0])
    u, v = first[1], second[1]

    def dot(x, y) -> float:
        return sum(x[i] * y[i] for i in range(3))

    def foot(at, way, point):
        """The point of a line square to another point."""
        along = dot([point[i] - at[i] for i in range(3)], way)
        return [at[i] + along * way[i] for i in range(3)]
    if u and v and 1.0 - dot(u, v) ** 2 > 1e-12:
        # two axes at an angle: where they pass the nearest
        w = [q[i] - p[i] for i in range(3)]
        uv = dot(u, v)
        s = (dot(w, u) - uv * dot(w, v)) / (1.0 - uv * uv)
        p = [p[i] + s * u[i] for i in range(3)]
        q = foot(q, v, p)
    elif v:
        q = foot(q, v, p)
    elif u:
        p = foot(p, u, q)
    return math.dist(p, q), tuple(p), tuple(q)


def describe(shape) -> Tuple[str, List[Tuple[str, Any, str]]]:
    """What a pick is, and its own measures: (kind, [(name, value, unit
    kind)]) with unit kind "length", "area", "angle" or "point"."""
    from OCP.TopAbs import TopAbs_EDGE, TopAbs_FACE, TopAbs_VERTEX
    from OCP.TopoDS import TopoDS

    from ..core.constraints3d import AXIS, frame_from_shape

    kind = shape.ShapeType()
    frame = frame_from_shape(shape)
    if kind == TopAbs_VERTEX:
        return "Point", [("Position", kernel.shape_centre(shape), "point")]
    if kind == TopAbs_EDGE:
        out = [("Length", kernel.edge_length(TopoDS.Edge_s(shape)),
                "length")]
        round_ = _circle(TopoDS.Edge_s(shape))
        if round_ is not None:
            radius, centre, degrees = round_
            out += [("Radius", radius, "length"),
                    ("Diameter", 2.0 * radius, "length")]
            if degrees < 360.0 - 1e-6:
                out.append(("Angle", degrees, "angle"))
            out.append(("Center", centre, "point"))
            return "Circular edge", out
        return "Edge", out
    if kind == TopAbs_FACE:
        out = [("Area", kernel.surface_area(shape), "area"),
               ("Perimeter", perimeter(shape), "length")]
        if frame is not None and frame.kind == AXIS and frame.radius > 0:
            out.append(("Radius", frame.radius, "length"))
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


class Row(NamedTuple):
    """One number: what it is, the number (mm, mm2 or degrees), its sort,
    the group it stands in, and what more there is to say of it."""
    label: str
    value: Any
    sort: str
    group: str = ""
    main: bool = False
    note: str = ""
    colour: str = ""


class _RowWidget(QtWidgets.QFrame):
    """A row of the results; under the cursor, its minus and its plus."""

    def __init__(self, row: Row, text: str, add) -> None:
        super().__init__()
        self.setObjectName("MeasureRow")
        self.setProperty("main", row.main)
        self.setToolTip(row.note)
        line = QtWidgets.QHBoxLayout(self)
        line.setContentsMargins(34 if row.group else 18, 0, 4, 0)
        line.setSpacing(2)
        self.setFixedHeight(26)
        name = QtWidgets.QLabel(i18n.tr(row.label))
        name.setMinimumWidth(130 if row.group else 146)
        line.addWidget(name)
        self.said = QtWidgets.QLabel(text)
        self.said.setTextInteractionFlags(QtCore.Qt.TextSelectableByMouse)
        line.addWidget(self.said, 1)
        if row.colour:
            for label in (name, self.said):
                label.setStyleSheet("color: %s; font-weight: 600;"
                                    % row.colour)
        self.signs = []
        for sign, colour, tip in (
                (-1, C.error, "Take it from the sum"),
                (1, C.ok, "Add it to the sum")) if add else ():
            button = QtWidgets.QToolButton()
            button.setObjectName("MeasureSign")
            button.setText("+" if sign > 0 else "\u2212")
            button.setStyleSheet("color: %s;" % colour)
            button.setFixedSize(24, 22)
            button.setToolTip(tip)
            button.setFocusPolicy(QtCore.Qt.NoFocus)
            button.clicked.connect(lambda _on=False, s=sign: add(row, s))
            keep = button.sizePolicy()
            keep.setRetainSizeWhenHidden(True)
            button.setSizePolicy(keep)
            button.hide()
            line.addWidget(button)
            self.signs.append(button)

    def enterEvent(self, event) -> None:                # noqa: N802
        for button in self.signs:
            button.show()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:                # noqa: N802
        for button in self.signs:
            button.hide()
        super().leaveEvent(event)


class Readout(QtWidgets.QScrollArea):
    """The results in groups that fold, and what follows them."""

    TALLEST = 640
    # what was left folded, by key, for the next pick and the next time
    shut: set = {"advanced"}

    def __init__(self, owner, foot: QtWidgets.QWidget) -> None:
        super().__init__()
        self.owner = owner
        self.setWidgetResizable(True)
        self.setFrameShape(QtWidgets.QFrame.NoFrame)
        self.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarAlwaysOff)
        inside = QtWidgets.QWidget()
        self.setWidget(inside)
        self.column = QtWidgets.QVBoxLayout(inside)
        self.column.setContentsMargins(0, 0, 0, 0)
        self.column.setSpacing(0)
        self.rows: List[_RowWidget] = []
        self._results = None
        band = self.band("advanced", "Advanced Properties", foot)
        self.column.addWidget(band)
        self.column.addWidget(foot)
        self.column.addStretch(1)

    def toPlainText(self) -> str:                       # noqa: N802
        return "\n".join(self.owner.lines())

    def band(self, key: str, title: str, under: QtWidgets.QWidget,
             inner: bool = False) -> SectionBand:
        """A heading that folds what is under it."""
        band = SectionBand(i18n.tr(title))
        if inner:
            band.setStyleSheet("border: none; margin-left: 14px;")
        band.setChecked(key not in self.shut)
        # hidden or left be: shown before it has a parent it would be a
        # window of its own for a moment
        if key in self.shut:
            under.hide()

        def fold(on: bool) -> None:
            (self.shut.discard if on else self.shut.add)(key)
            under.setVisible(on)
            # measured once the rows have closed up
            QtCore.QTimer.singleShot(0, self.fit)
        band.toggled.connect(fold)
        return band

    def show_sections(self, sections, hint: str = "") -> None:
        """``sections`` are (key, title, rows)."""
        if self._results is not None:
            self.column.removeWidget(self._results)
            self._results.hide()
            self._results.deleteLater()
        self._results = whole = QtWidgets.QWidget()
        column = QtWidgets.QVBoxLayout(whole)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(0)
        self.rows = []
        for key, title, rows in sections:
            under = QtWidgets.QWidget()
            inside = QtWidgets.QVBoxLayout(under)
            inside.setContentsMargins(0, 0, 0, 6)
            inside.setSpacing(0)
            column.addWidget(self.band(key, title, under))
            column.addWidget(under)
            group, into = "", inside
            for row in rows:
                if row.group != group:
                    group, into = row.group, inside
                    if group:
                        box = QtWidgets.QWidget()
                        into = QtWidgets.QVBoxLayout(box)
                        into.setContentsMargins(0, 0, 0, 0)
                        into.setSpacing(0)
                        inside.addWidget(self.band(
                            "%s/%s" % (key, group), group, box, True))
                        inside.addWidget(box)
                made = _RowWidget(row, self.owner.text_of(row), None
                                  if row.sort == "words" or key == "sum"
                                  else self.owner.add)
                self.rows.append(made)
                into.addWidget(made)
        if hint:
            words = QtWidgets.QLabel(i18n.tr(hint))
            words.setWordWrap(True)
            words.setProperty("hint", True)
            words.setContentsMargins(4, 6, 4, 8)
            column.addWidget(words)
        self.column.insertWidget(0, whole)
        whole.show()                    # counted in the height at once
        self.fit()

    def fit(self) -> None:
        """The window as tall as what it says, up to a point."""
        self.widget().layout().activate()
        self.setMinimumHeight(min(
            self.TALLEST, self.widget().minimumSizeHint().height() + 2))
        window = self.owner
        if window.layout() is not None:
            window.layout().activate()
            window.resize(window.width(), window.minimumSizeHint().height())


def _same_place(a, b) -> bool:
    """The same face, edge or point, where it was.  Two placements worked
    out apart are never the same to ``IsSame``, however equal."""
    if a.IsSame(b):
        return True
    if not a.IsPartner(b):
        return False
    one, two = (s.Location().Transformation() for s in (a, b))
    return all(abs(one.Value(r, c) - two.Value(r, c)) < 1e-7
               for r in (1, 2, 3) for c in (1, 2, 3, 4))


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
        self.setMinimumWidth(370)
        # the numbers added up: (sort, value), each with its sign
        self.sum: List[Tuple[str, float]] = []

        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(8, 6, 8, 10)
        layout.setSpacing(8)
        foot = QtWidgets.QWidget()
        form = QtWidgets.QFormLayout(foot)
        form.setContentsMargins(18, 4, 4, 4)
        form.setHorizontalSpacing(14)
        said = prefs.prefs().measure
        self.precision = self._decimals(
            said.get("decimals"), DECIMALS, MOST_DECIMALS)
        self.angle_precision = self._decimals(
            said.get("angle"), ANGLE_DECIMALS, MOST_DECIMALS)
        self.dual = QtWidgets.QComboBox()
        self.dual.addItem("None", "")
        for unit in unitlib.LENGTHS:
            self.dual.addItem(unit, unit)
        self.dual.setToolTip("Each length and area in a second unit too")
        self.dual.setCurrentIndex(max(0, self.dual.findData(
            said.get("dual"))))
        self.kind = QtWidgets.QComboBox()
        for key, label in KINDS:
            self.kind.addItem(label, key)
        self.kind.setToolTip(
            "The distance drawn in the view, and that X, Y and Z are of. "
            "Center to center is for circles, arcs and round faces")
        self.kind.setCurrentIndex(max(0, self.kind.findData(
            said.get("kind"))))
        self.delta_lines = QtWidgets.QCheckBox("Delta Lines")
        self.delta_lines.setToolTip(
            "Draw X, Y and Z of the distance in the view, each in its "
            "axis' color, here too")
        self.delta_lines.setChecked(said.get("delta_lines") is True)
        self.delta_lines.toggled.connect(self._written_otherwise)
        form.addRow("Distance", self.kind)
        form.addRow("", self.delta_lines)
        form.addRow("Precision", self.precision)
        form.addRow("Angle Precision", self.angle_precision)
        form.addRow("Dual Units", self.dual)
        for combo in (self.kind, self.precision, self.angle_precision,
                      self.dual):
            combo.currentIndexChanged.connect(self._written_otherwise)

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
            form.addRow("Coordinate System", self.frame)
        else:
            self.frame.setParent(self)
            self.frame.hide()

        self.readout = Readout(self, foot)
        layout.addWidget(self.readout, 1)

        row = QtWidgets.QHBoxLayout()
        restart = option_button("pp_plus", "Measure something else", False)
        restart.clicked.connect(self.restart)
        copy = QtWidgets.QPushButton("Copy")
        copy.setToolTip("Copy what is measured, to paste elsewhere")
        copy.clicked.connect(self.copy)
        # there while there is a sum
        self.clear = QtWidgets.QPushButton("Clear Sum")
        self.clear.clicked.connect(self.clear_sum)
        done = QtWidgets.QPushButton("Done")
        done.setProperty("primary", True)
        done.setMinimumWidth(96)
        done.clicked.connect(self.close)
        for button in (copy, self.clear, done):
            button.setAutoDefault(False)
        row.addWidget(done)
        row.addWidget(copy)
        row.addWidget(self.clear)
        row.addStretch(1)
        row.addWidget(restart)
        layout.addLayout(row)

        viewport = self.host.viewport
        self._previous_mode = viewport.selection_mode
        viewport.set_selection_mode("measure")
        viewport.clear_selection()
        # a click on a sketch is looked at before the model gets it
        viewport.installEventFilter(self)
        viewport.empty_clicked.connect(self.restart)
        self.refresh()

    @staticmethod
    def _decimals(now, usual: int, most: int) -> QtWidgets.QComboBox:
        """How many places after the point, as Inventor lists them: 0,
        1.1, 2.12, 3.123..."""
        out = QtWidgets.QComboBox()
        for n in range(most + 1):
            out.addItem("%d.%s" % (n, "123456789"[:n]) if n else "0", n)
        out.setCurrentIndex(now if isinstance(now, int)
                            and 0 <= now <= most else usual)
        return out

    def _written_otherwise(self, _now=None) -> None:
        """Another precision or second unit: kept for the next time."""
        mine = prefs.prefs()
        mine.measure = {"decimals": self.precision.currentData(),
                        "angle": self.angle_precision.currentData(),
                        "dual": self.dual.currentData(),
                        "kind": self.kind.currentData(),
                        "delta_lines": self.delta_lines.isChecked()}
        try:
            mine.save()
        except OSError:
            pass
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

    def model_changed(self) -> None:
        """The part was built again, or a component moved.  A pick on it
        as it was before would go on giving the old numbers: it is let
        go."""
        if not self.picks:
            return
        assembly = getattr(self.host, "assembly", None)
        if getattr(self.host, "in_part", False):
            document = self.host.document
            whole = [s for s in (document.shape, getattr(
                document, "everything", None)) if s is not None]
        elif assembly is not None:
            whole = [s for s in (o.placed() for o in assembly.occurrences)
                     if s is not None]
        else:
            return
        for shape in self.picks:
            if self._is_endless(shape) or id(shape) in self._names:
                continue
            if not any(_same_place(shape, s) for body in whole
                       for s in kernel.explore(body, shape.ShapeType())):
                self.restart()
                return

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

    def _seen(self, v, place: bool):
        """A place, or a direction, as the coordinate system has it."""
        system = None
        if self.frame.currentData():
            system = self.host.active_document.coordinate_systems().get(
                self.frame.currentData())
        if system is None:
            return v
        if place:
            v = [v[i] - system.origin[i] for i in range(3)]
        return [sum(v[i] * d[i] for i in range(3)) for d in (
            system.xdir, system.ydir, system.normal)]

    def text_of(self, row: Row) -> str:
        """A row's number, written as asked for."""
        if row.sort == "words":
            return i18n.tr(row.value)
        if row.sort == "angle":
            return "%.*f\u00b0" % (self.angle_precision.currentData(),
                                   row.value + 0.0)
        places = self.precision.currentData()
        power = 2 if row.sort == "area" else 1

        def said(unit: str) -> str:
            text = "%.*f" % (places, row.value / unitlib.factor(unit) ** power)
            if not float(text):
                text = text.lstrip("-")
            return "%s %s%s" % (text, unit, "\u00b2" if power == 2 else "")
        own, dual = self._unit(), self.dual.currentData()
        return said(own) + (" [%s]" % said(dual)
                            if dual and dual != own else "")

    def _own(self, shape) -> Tuple[str, List[Tuple[str, Any, str]]]:
        """What a pick is called and its own measures."""
        kind, measures = describe(shape)
        if self._is_endless(shape):
            # a plane's or an axis' size is only how it is drawn
            measures = [m for m in measures if m[0] == "Position"]
        return self._names.get(id(shape), kind), measures

    def sections(self) -> List[Tuple[str, str, List[Row]]]:
        """What the window shows: (key, title, rows)."""
        out = []
        owns = [self._own(shape) for shape in self.picks]
        if len(self.picks) == PICKS:
            out.append(("results", "Measure Results", self._between(owns)))
        for i, (kind, measures) in enumerate(owns):
            rows: List[Row] = []
            for name, value, sort in measures:
                if sort == "point":
                    rows += [Row("%s Position" % axis, c, "length", name)
                             for axis, c in zip("XYZ", self._seen(
                                 value, True))]
                else:
                    rows.append(Row(name, value, sort))
            out.append(("pick%d" % i, "Selection %d (%s)" % (
                i + 1, "Vertex" if kind == "Point" else kind), rows))
        if self.sum:
            totals = {}
            for sort, value in self.sum:
                totals[sort] = totals.get(sort, 0.0) + value
            out.append(("sum", "Sum", [
                Row(label, totals[sort], sort) for sort, label in (
                    ("length", "Length"), ("area", "Area"),
                    ("angle", "Angle")) if sort in totals]))
        return out

    def _distances(self) -> dict:
        """{which of KINDS: (distance, point, point)}, those there are."""
        out = {}
        if len(self.picks) != PICKS:
            return out
        near = closest(*self.picks)
        if near is None:
            return out
        out[NEAREST] = near
        if any(map(self._is_endless, self.picks)):
            return out
        far = (self.named() or {}).get("max")
        if far is not None:
            out[FARTHEST] = far["distance"], far["from"], far["to"]
        centres = between_centres(*self.picks)
        if centres is not None:
            out[CENTRES] = centres
        return out

    def _shown(self, found) -> str:
        """The distance asked for, or the least where there is none such."""
        asked = self.kind.currentData()
        return asked if asked in found else NEAREST

    def _drawn_distance(self):
        found = self._distances()
        return found[self._shown(found)] if found else None

    def _between(self, owns) -> List[Row]:
        """The two picks against each other."""
        found = self._distances()
        if not found:
            return [Row("Minimum Distance",
                        "These two cannot be measured between.", "words")]
        shown = self._shown(found)
        _distance, pa, pb = found[shown]
        rows = [Row(label, found[key][0], "length", main=key == shown)
                for key, label in KINDS if key in found]
        # the one that is drawn first of them
        rows.sort(key=lambda row: not row.main)
        coloured = self.delta_lines.isChecked()
        rows += [Row("%s Position" % axis, abs(c), "length", "Delta",
                     colour=COLOURS[i] if coloured else "")
                 for i, (axis, c) in enumerate(zip("XYZ", self._seen(
                     [pb[i] - pa[i] for i in range(3)], False)))]
        named = self.named() or {}
        angle = angle_detail(*self.picks)
        degrees = angle[0] if angle is not None else named.get("angle")
        if degrees is not None:
            rows.append(Row("Angle", degrees, "angle",
                            note=angle[2] if angle is not None else ""))
        if degrees is not None and abs(degrees - 90.0) < 1e-6:
            rows.append(Row("Relation", "Perpendicular", "words"))
        elif named.get("parallel") or degrees is not None \
                and min(degrees, abs(180.0 - degrees)) < 1e-6:
            rows.append(Row("Relation", "Parallel", "words"))
        if "gap" in named:
            rows.append(Row("Normal Distance", named["gap"], "length"))
        centres = found.get(CENTRES)
        if "axis_distance" in named and (centres is None or abs(
                centres[0] - named["axis_distance"]) > 1e-6):
            straight = all(kind == "Edge" for kind, _m in map(
                describe, self.picks))
            rows.append(Row("Normal Distance" if straight
                            else "Between the Axes",
                            named["axis_distance"], "length"))
        for name, sort in (("Length", "length"), ("Area", "area")):
            both = [value for _kind, measures in owns
                    for said, value, _s in measures if said == name]
            if len(both) == PICKS:
                rows.append(Row("Total %s" % name, sum(both), sort))
        return rows

    def delta_path(self, pa, pb):
        """X, then Y, then Z from one end of the distance to the other:
        (point, point, colour), those with any length."""
        # the axes of the coordinate system asked for, as the world sees
        # them: _seen() of the world's own axes, turned about
        seen = [self._seen(way, False) for way in (
            (1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0))]
        delta = self._seen([pb[i] - pa[i] for i in range(3)], False)
        out, at = [], tuple(pa)
        for k in range(3):
            to = tuple(at[i] + delta[k] * seen[i][k] for i in range(3))
            if abs(delta[k]) > 1e-9:
                out.append((at, to, COLOURS[k]))
            at = to
        return out

    def add(self, row: Row, sign: int) -> None:
        """One number more in the sum, or taken from it."""
        self.sum.append((row.sort, sign * row.value))
        self.refresh()

    def clear_sum(self) -> None:
        self.sum = []
        self.refresh()

    def lines(self) -> List[str]:
        """What Copy gives: the picks and what is between them, line by
        line, with six figures whatever the window rounds to."""
        unit = self._unit()

        def length(v: float) -> str:
            return unitlib.length_text(v, unit, 6)

        seen = self._seen

        def number(v: float) -> str:
            return unitlib.fmt(unitlib.to_unit(v, unit), 6)

        if not self.picks:
            return ["Select geometry in the view: a point, an edge or a "
                    "face, of the model or of a sketch."]
        out = []
        for index, shape in enumerate(self.picks):
            kind, measures = self._own(shape)
            out.append("%s  %s" % ("First " if index == 0 else "Second",
                                   kind))
            for name, value, sort in measures:
                if sort == "point":
                    p = seen(value, True)
                    out.append("    X %s   Y %s   Z %s" % tuple(
                        number(c) for c in p))
                elif sort == "angle":
                    out.append("    %s %s deg" % (name, unitlib.fmt(
                        value, 6)))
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
        hint = ""
        if not self.picks:
            hint = ("Pick a point, an edge or a face, then a second one. A "
                    "third pick starts again. An origin plane or axis is "
                    "picked in the tree.")
        elif len(self.picks) == 1:
            hint = "Pick a second one to measure between them."
        self.clear.setVisible(bool(self.sum))
        self.readout.show_sections(self.sections(), hint)
        self._draw()

    # -- the label, dragged ---------------------------------------------------

    def _anchor(self):
        """Where the distance's label belongs: the middle of its line."""
        if len(self.picks) != PICKS:
            return None
        found = self._drawn_distance()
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
        found = self._drawn_distance()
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
            if self.delta_lines.isChecked():
                for start, end, colour in self.delta_path(pa, pb):
                    viewport.draw_edge(start, end, colour, 3.0)
            middle = [(pa[i] + pb[i]) / 2.0 for i in range(3)]
            at = self.label_at() or middle
            if self.label_offset != (0, 0):
                # a leader back to what it measures
                viewport.draw_edge(middle, at, C.annotation, 1.2)
            viewport.draw_text(self.text_of(Row("", distance, "length")),
                               at, C.annotation, 16.0)
            # the angle where it is, so it is clear which one it is
            found = angle_detail(*self.picks)
            if found is not None and found[1] is not None:
                viewport.draw_text(self.text_of(Row("", found[0], "angle")),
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
        viewport.empty_clicked.disconnect(self.restart)
        viewport.remove_drawn(self._drawn)
        self._drawn = []
        viewport.set_selection_mode(self._previous_mode or "face")
        viewport.clear_selection()
        if getattr(self.host, "measure_dialog", None) is self:
            self.host.measure_dialog = None
        super().closeEvent(event)
