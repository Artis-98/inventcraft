"""Interactive sketch editing inside the 3D view.

The editor turns cursor positions on the sketch plane into geometry, keeps the
constraint solver fed, and re-renders the sketch as OCCT overlay objects.  It
owns no widgets of its own - the ribbon drives it through :meth:`set_tool` and
the constraint/dimension commands.
"""

from __future__ import annotations

import contextlib
import json
import math
import os
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from PySide6 import QtCore, QtGui, QtWidgets

from OCP.Aspect import Aspect_TypeOfMarker
from OCP.BRep import BRep_Builder
from OCP.TopoDS import TopoDS_Compound
from OCP.BRepBuilderAPI import (BRepBuilderAPI_MakeEdge,
                                BRepBuilderAPI_MakePolygon)

from ..core import settle as settling
from ..core import kernel
from ..core import prefs as core_prefs
from ..core import units as unitlib
from ..core.params import ExpressionError, ParameterTable, evaluate
from ..core.sketch import Constraint, Entity, Sketch, SketchPoint
from . import dimlines
from .sketchinput import LiveDimensionBar, ValuePopup
from .theme import C

# tools that offer heads-up dimension entry while the shape is dragged out
LIVE_FIELDS = {
    "rect": ("W", "H"),
    "circle": ("ø",),
    "line": ("L", "∠"),
    "offset": ("D",),
    # a polygon's sides first, the way Inventor asks for them, then its
    # size across the corners
    "polygon": ("N", "⌀"),
}

# the heads-up fields that are counts, whole numbers in no unit at all
LIVE_COUNTS = {
    "polygon": (0,),
}

# how many sides a polygon may be given
POLYGON_SIDES = (3, 64)

# the heads-up fields that are angles, in degrees from the sketch's
# horizontal, rather than lengths in the part's units
LIVE_ANGLES = {
    "line": (1,),
}

# The tools that take more than one click ask, at each click, for what
# that click sets: keyed by how many clicks are already down.
LIVE_STAGES = {
    "rect_centre": {1: ("W", "H")},
    "rect3": {1: ("L",), 2: ("W",)},
    "rect3_centre": {1: ("L",), 2: ("W",)},
    "slot": {1: ("L",), 2: ("W",)},
    "slot_overall": {1: ("L",), 2: ("W",)},
    "slot_centre": {1: ("L",), 2: ("W",)},
    "arc": {1: ("R",), 2: ("∠",)},
}
# and which of those are angles, by tool and stage
LIVE_STAGE_ANGLES = {("arc", 2): (0,)}

# What each constraint shows as when its geometry is selected.  Short and
# unmistakable beats pretty: these are read at a glance beside a line, often
# several in a row, and they have to survive any font.
CONSTRAINT_BADGES = {
    "coincident": "o",
    "concentric": "@",
    "horizontal": "H",
    "vertical": "V",
    "parallel": "//",
    "collinear": "--",
    "perpendicular": "L",
    "tangent": "T",
    "equal": "=",
    "midpoint": "M",
    "point_on": "P",
    "symmetric": "S",
    "offset": "Of",
    "fix": "X",
    "ground": "X",
}

# a line glyph for each constraint, drawn on the sketch in place of its
# letters, as Inventor shows them (GitHub #62); assets/icons/g_*.svg
CONSTRAINT_ICONS = {
    kind: "g_" + kind for kind in (
        "coincident", "concentric", "horizontal", "vertical", "parallel",
        "collinear", "perpendicular", "tangent", "equal", "midpoint",
        "point_on", "symmetric", "fix")}
CONSTRAINT_ICONS["ground"] = "g_fix"

BADGE_PIXELS = 20.0          # how far apart the glyphs sit, on screen
BADGE_PICK_PIXELS = 11.0     # how near the cursor has to be to grab one

SNAP_PIXELS = 10.0
PICK_PIXELS = 8.0
PATTERN_KEEPS = ("A pattern uses that, so it stays. To delete the pattern, "
                 "right-click one of its copies.")
AXIS_SNAP_DEG = 2.5

# other sketches left visible: drawn faintly, and their dimensions with them
REFERENCE_PICK_PIXELS = 14.0

# Inventor folds the rectangle, slot and polygon variants into one
# drop-down.  Each variant is its own tool here, dispatched by name.
RECT_TOOLS = ("rect", "rect3", "rect_centre", "rect3_centre")
SLOT_TOOLS = ("slot", "slot_overall", "slot_centre", "slot_arc3",
              "slot_arc_centre")

# the variants whose rubber band is worked out by _preview_variant
VARIANT_PREVIEWS = ("rect3", "rect_centre", "rect3_centre", "slot_overall",
                    "slot_centre", "slot_arc3", "slot_arc_centre")

# Inventor's other circles and arcs (suggestion #454)
CIRCLE_TOOLS = ("circle", "circle_3pt", "circle_2pt", "circle_tangent",
                "circle_ttr")
ARC_TOOLS = ("arc", "arc_3pt", "arc_tangent")

TOOLS = (("select", "line", "ellipse", "spline", "point",
          "trim", "extend", "split", "offset", "dimension", "polygon",
          "project", "text")
         + CIRCLE_TOOLS + ARC_TOOLS + RECT_TOOLS + SLOT_TOOLS)

TOOL_HINTS = {
    "text": "Text: click where the text starts, bottom left. Extrude or "
            "Emboss picks the whole text in one click.",
    "select": "Select: click geometry, drag points. Ctrl+click to add to the selection.",
    "line": "Line: click the start point, then each following point. Esc ends the chain.",
    "rect": "Rectangle: click two opposite corners.",
    "rect3": "Rectangle, three point: click two corners of one side, then "
             "a third point setting the width.",
    "rect_centre": "Rectangle, two point centre: click the centre, then a "
                   "corner.",
    "rect3_centre": "Rectangle, three point centre: click the centre, then "
                    "the middle of one side, then a point setting the width.",
    "circle": "Circle: click the centre, then a point on the circumference.",
    "ellipse": "Ellipse: click the centre, then the end of one axis, then a "
               "point setting the other.",
    "arc": "Arc: click the centre, then the start point, then the end point.",
    "circle_3pt": "Circle, three point: click three points on the circle.",
    "circle_2pt": "Circle, two point: click both ends of a diameter.",
    "circle_tangent": "Tangent Circle: click three lines; the circle "
                      "touches all three.",
    "circle_ttr": "Circle, tangent tangent radius: click two lines, then "
                  "type the radius.",
    "arc_3pt": "Arc, three point: click the start, the end, then a point "
               "on the arc.",
    "arc_tangent": "Tangent Arc: click the end of a line or arc, then the "
                   "arc's end; it leaves the line smoothly.",
    "polygon": "Polygon: click the centre, then a corner. Type the "
               "number of sides in the box (Tab for the size).",
    "slot": "Slot, centre to centre: click both centres, then a point "
            "setting the width.",
    "slot_overall": "Slot, overall: click both ends of the whole slot, then "
                    "a point setting the width.",
    "slot_centre": "Slot, centre point: click the middle of the slot, then "
                   "one end centre, then a point setting the width.",
    "slot_arc3": "Slot, three point arc: click the start, the end, then a "
                 "point on the arc, then a point setting the width.",
    "slot_arc_centre": "Slot, centre point arc: click the arc centre, the "
                       "start, the end, then a point setting the width.",
    "spline": "Spline: click each point. Enter or double-click finishes.",
    "point": "Point: click to place a sketch point.",
    "fillet2d": "Fillet: click two lines that meet.",
    "trim": "Trim: click the piece of geometry to remove.",
    "extend": "Extend: click near the end to run on to the next curve.",
    "split": "Split: click a curve near where another crosses it.",
    "offset": "Offset: click a line, arc or circle and its whole loop "
              "follows the cursor. Click to place it, or type the distance "
              "and press Enter. Right click: Both Sides.",
    "project": "Project Geometry: click the model edges you want on this "
               "sketch. Esc when you are done.",
    "dimension": "Dimension: click one thing for its own size, or two for "
                 "the distance or angle between them. Click clear of them "
                 "to place the label.",
}


def _same_shape_index(pool, wanted):
    """Which entry of ``pool`` is the same piece of geometry as ``wanted``."""
    for index, candidate in enumerate(pool):
        try:
            if candidate.IsSame(wanted):
                return index
        except Exception:
            continue
    return None


def _circle_through(a, b, c):
    """Centre and radius of the circle through three points, or None.

    Three points in a line have no circle through them, and saying so beats
    dividing by a determinant that is nearly zero and drawing something
    enormous.
    """
    ax, ay = a
    bx, by = b
    cx, cy = c
    d = 2.0 * (ax * (by - cy) + bx * (cy - ay) + cx * (ay - by))
    if abs(d) < 1e-9:
        return None
    a2 = ax * ax + ay * ay
    b2 = bx * bx + by * by
    c2 = cx * cx + cy * cy
    ux = (a2 * (by - cy) + b2 * (cy - ay) + c2 * (ay - by)) / d
    uy = (a2 * (cx - bx) + b2 * (ax - cx) + c2 * (bx - ax)) / d
    return ((ux, uy), math.dist((ux, uy), a))


def _heading(a, b) -> float:
    """The direction from a to b in degrees, 0 to 360, from the horizontal."""
    return math.degrees(math.atan2(b[1] - a[1], b[0] - a[0])) % 360.0


def _towards(a, b) -> Tuple[float, float]:
    """The unit way from a to b; along X where they are the same place, as
    the pointer still on the centre just clicked."""
    dx, dy = b[0] - a[0], b[1] - a[1]
    length = math.hypot(dx, dy)
    return (dx / length, dy / length) if length > 1e-12 else (1.0, 0.0)


def _xyz(point) -> Tuple[float, float, float]:
    return (point.X(), point.Y(), point.Z())


def _dist_point_segment(p, a, b) -> float:
    ax, ay = a
    bx, by = b
    px, py = p
    dx, dy = bx - ax, by - ay
    denom = dx * dx + dy * dy
    if denom < 1e-18:
        return math.hypot(px - ax, py - ay)
    t = max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / denom))
    return math.hypot(px - (ax + t * dx), py - (ay + t * dy))


def _side_of(a, b, p) -> float:
    """How far a point is off the line through a and b, signed by side."""
    dx, dy = b[0] - a[0], b[1] - a[1]
    length = math.hypot(dx, dy)
    if length < 1e-12:
        return 0.0
    return ((p[1] - a[1]) * dx - (p[0] - a[0]) * dy) / length



def _auto_hv() -> bool:
    """Whether drawing a line near level or plumb makes it so."""
    from ..core import prefs as user_prefs
    return user_prefs.prefs().auto("hv")

def sketch_corners(sketch) -> List[Tuple[float, float, float]]:
    """The corners of everything drawn on a sketch, in space."""
    if sketch is None or not sketch.entities:
        return []
    umin, vmin, umax, vmax = sketch.bounds()
    return [sketch.plane.to_3d(u, v) for u in (umin, umax)
            for v in (vmin, vmax)]


def dimension_cursor() -> QtGui.QCursor:
    """The pointer with a small dimension beside it, so it is plain that
    the next click measures, as it is in Inventor."""
    app = QtWidgets.QApplication.instance()
    screen = app.primaryScreen() if app is not None else None
    ratio = max(1.0, screen.devicePixelRatio() if screen else 1.0)
    picture = QtGui.QPixmap(int(32 * ratio), int(32 * ratio))
    picture.setDevicePixelRatio(ratio)
    picture.fill(QtCore.Qt.transparent)
    painter = QtGui.QPainter(picture)
    painter.setRenderHint(QtGui.QPainter.Antialiasing)

    def run(*points):
        path = QtGui.QPainterPath(QtCore.QPointF(*points[0]))
        for p in points[1:]:
            path.lineTo(*p)
        return path

    arrow = run((1.0, 1.0), (1.0, 17.0), (4.8, 13.4), (7.4, 19.4),
                (9.9, 18.3), (7.3, 12.5), (12.4, 12.2))
    arrow.closeSubpath()
    painter.setPen(QtGui.QPen(QtGui.QColor("#202020"), 1.0))
    painter.setBrush(QtGui.QColor("#ffffff"))
    painter.drawPath(arrow)

    sign = QtGui.QPainterPath()
    for part in (run((13.5, 18.5), (13.5, 27.5)),
                 run((29.5, 18.5), (29.5, 27.5)),
                 run((14.5, 23.0), (28.5, 23.0)),
                 run((18.0, 20.5), (14.5, 23.0), (18.0, 25.5)),
                 run((25.0, 20.5), (28.5, 23.0), (25.0, 25.5))):
        sign.addPath(part)
    # dark on a light edge, to be seen on any background
    painter.setBrush(QtCore.Qt.NoBrush)
    for colour, width in (("#ffffff", 3.2), ("#202020", 1.2)):
        painter.setPen(QtGui.QPen(QtGui.QColor(colour), width,
                                  QtCore.Qt.SolidLine, QtCore.Qt.RoundCap,
                                  QtCore.Qt.RoundJoin))
        painter.drawPath(sign)
    painter.end()
    return QtGui.QCursor(picture, 1, 1)


# what draws, as against what picks something already drawn
PICKERS = ("select", "trim", "extend", "split", "offset", "dimension",
           "project")
# these begin on a line already there, so where the pointer is says nothing
FROM_LINES = ("arc_tangent", "circle_tangent", "circle_ttr")


# the point a drawing tool carries: by itself, and on what it will be tied to
POINT_LOOSE, POINT_TIED = "#ffe600", "#3ecf4a"


def drawing_cursor(carrying: bool = True) -> QtGui.QCursor:
    """The pointer of a tool that draws: a small cross with the point it
    puts down in its middle, right where the click goes.  Part of the
    pointer itself, so it never trails behind.  Not ``carrying``, the cross
    alone: the point has jumped onto what it snaps to, and is drawn there."""
    app = QtWidgets.QApplication.instance()
    screen = app.primaryScreen() if app is not None else None
    ratio = max(1.0, screen.devicePixelRatio() if screen else 1.0)
    picture = QtGui.QPixmap(int(32 * ratio), int(32 * ratio))
    picture.setDevicePixelRatio(ratio)
    picture.fill(QtCore.Qt.transparent)
    painter = QtGui.QPainter(picture)
    painter.setRenderHint(QtGui.QPainter.Antialiasing)
    # the middle of the very pixel a click counts from
    middle = 16.0 + 0.5 / ratio
    painter.translate(middle, middle)
    # dark on a light edge, to be seen on any background
    for colour, width in (("#ffffff", 3.4), ("#202020", 1.2)):
        painter.setPen(QtGui.QPen(QtGui.QColor(colour), width))
        for x, y in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            painter.drawLine(QtCore.QPointF(4.5 * x, 4.5 * y),
                             QtCore.QPointF(10.5 * x, 10.5 * y))
    if carrying:
        painter.setPen(QtGui.QPen(QtGui.QColor("#202020"), 1.0))
        painter.setBrush(QtGui.QColor(POINT_LOOSE))
        painter.drawEllipse(QtCore.QPointF(0.0, 0.0), 3.2, 3.2)
    painter.end()
    return QtGui.QCursor(picture, 16, 16)


class SketchEditor(QtCore.QObject):
    """Drives sketch creation and editing in the viewport."""

    changed = QtCore.Signal()
    hint_changed = QtCore.Signal(str)
    status_changed = QtCore.Signal(str)
    # any change of tool, Escape back to Select included, so the ribbon's
    # buttons always show the one that is up (GitHub #61)
    tool_changed = QtCore.Signal(str)
    tool_finished = QtCore.Signal()
    constraint_armed = QtCore.Signal(str)
    construction_mode_changed = QtCore.Signal(bool)

    def __init__(self, viewport, parent=None) -> None:
        super().__init__(parent)
        self.viewport = viewport
        self.sketch: Optional[Sketch] = None
        self.params: Optional[ParameterTable] = None

        self.tool = "select"
        self.polygon_sides = 6
        # Circumscribed: the click is the middle of a side, not a corner
        self.polygon_flats = False
        # the dialog working on this sketch, which its clicks go to first;
        # see cadform.SketchForm
        self.form = None
        # the points inside the last box dragged, for Stretch
        self.last_box_points: Optional[set] = None
        self.snap_grid = True
        self.show_grid = False
        self.construction = False

        # heads-up input, shown over the viewport at the cursor
        self.live = LiveDimensionBar(viewport)
        self.value_popup = ValuePopup(viewport)
        self.value_popup.accepted.connect(self._value_entered)
        self.value_popup.cancelled.connect(self._value_cancelled)
        self._value_apply: Optional[Callable[[str], None]] = None
        # which dimension the value box is editing, so it cannot be
        # written in terms of itself
        self._editing_dimension: Optional[int] = None

        # dimension placement
        self._dim_target: Optional[Dict[str, Any]] = None
        # the picks that produced _dim_target, kept so a further pick can
        # reconsider what is being measured instead of placing the label
        self._dim_picks: List[Tuple[str, int]] = []
        # a dimension put down and waiting for its value: (target, offset),
        # kept on screen while the value box is open
        self._dim_placed: Optional[Tuple[Dict[str, Any],
                                         Tuple[float, float],
                                         float]] = None
        self._dim_offset: Tuple[float, float] = (0.0, 0.0)
        # and how far along its line the value is from the middle
        self._dim_along = 0.0
        # whether a first dimension may scale the sketch, which the window
        # allows while there is no body yet
        self.autoscale = True
        # Offset's Both Sides: a copy as far to the other side as well
        self.offset_both = False
        # the loop the offset tool picked, and what it last made
        self._offset_chain = None
        self._offset_made = None

        # a constraint waiting for the user to pick its geometry
        self._pending_constraint: Optional[str] = None
        self.auto_constrain = True
        self._start_target: Optional[Tuple[str, int, Tuple[float, float]]] = None

        # sketch-local undo, so Ctrl+Z steps through sketch edits instead of
        # dropping the whole sketch off the document stack
        self._undo_stack: List[str] = []
        self._redo_stack: List[str] = []

        self._pending: List[Tuple[float, float]] = []
        self._cursor: Tuple[float, float] = (0.0, 0.0)
        self._snap_suspended = False
        self._snap_info = ""
        self._chain_from: Optional[int] = None

        self.selected_entities: List[int] = []
        self.selected_points: List[int] = []
        # lines picked by their middle rather than anywhere along them, so
        # Coincident can tell "attach to this line" from "attach to the
        # middle of this line" the way Inventor's midpoint snap does
        self._midpoint_picks: set = set()
        self._drag_point: Optional[int] = None
        # rubber-band selection: where it started, and where it is now
        self._box_start: Optional[Tuple[float, float]] = None
        self._box_end: Optional[Tuple[float, float]] = None
        # the point under the cursor, and the one a dragged point has
        # magnetised onto and is about to be mated with
        self._hover_point: Optional[int] = None
        self._hover_entity: Optional[int] = None
        # the constraint glyphs currently on screen, and which one is picked
        self._badges: List[Tuple[int, Tuple[float, float], str]] = []
        self._hover_badge: Optional[int] = None
        # one constraint glyph can be picked at a time; dimensions any
        # number, with Ctrl or a box, the way lines are
        self._picked_badge: Optional[int] = None
        # the shape just drawn: what holds it is shown without asking
        self._just_made: List[int] = []
        self.selected_dimensions: List[int] = []
        self._magnet: Optional[int] = None
        self._drag_dimension: Optional[int] = None

        # the part's other visible sketches, drawn faintly behind this one,
        # and where their dimension labels landed, so one can be clicked
        self.references: List[Sketch] = []
        # their sketch features' ids, in the same order: what a projection
        # of one of their lines is tied to
        self.reference_ids: List[int] = []
        self._reference_labels: List[Tuple[str, Tuple[float, float, float],
                                           str]] = []
        # the unit a reference sketch is drawn in from outside a sketch
        self._units_override: Optional[str] = None

        viewport.plane_point_clicked.connect(self._on_click)
        viewport.plane_point_moved.connect(self._on_move)
        viewport.plane_drag_started.connect(self._on_drag_start)
        viewport.plane_press_hits = self._press_hits
        viewport.plane_drag_moved.connect(self._on_drag_move)
        viewport.plane_drag_finished.connect(self._on_drag_end)
        viewport.escape_pressed.connect(self.escape)
        viewport.delete_pressed.connect(self.delete_selected)
        viewport.plane_double_clicked.connect(self._on_double_click)
        viewport.plane_key_pressed.connect(self._on_key)
        if isinstance(viewport, QtCore.QObject):
            viewport.installEventFilter(self)
        # a dimension's arrows and the break round its value are the same
        # size on screen at any zoom, so a zoom draws them again; once it
        # has settled, a wheel turns many steps in a row
        self._dims_shown: List[tuple] = []
        self._rescale = QtCore.QTimer(self)
        self._rescale.setSingleShot(True)
        self._rescale.setInterval(40)
        self._rescale.timeout.connect(self._redraw_dimensions)
        if hasattr(viewport, "span_changed"):
            viewport.span_changed.connect(self._rescale.start)

    # ------------------------------------------------------------- lifecycle

    def begin(self, sketch: Sketch, params) -> None:
        """Start editing a sketch.

        ``params`` is what the part offers by way of parameters: anything
        with a ``scope()``, and, for a part, the names already taken, so a
        new dimension here is not a second d1.
        """
        self.sketch = sketch
        self.params = params
        if self.construction:
            self.set_construction_mode(False)
        self._model_snaps = None       # worked out again for this sketch
        sketch.name_pool = getattr(params, "taken", None)
        self._undo_stack = []
        self._redo_stack = []
        # every sketch is anchored to its plane origin, however it was made
        sketch.ensure_origin_point()
        self._just_made = []
        self._shown_constraints = frozenset()
        self.selected_entities = []
        self.selected_points = []
        self.selected_texts = []
        self.selected_images = []
        self._drag_image = None
        self._drag_offset = (0.0, 0.0)
        self._box_start = self._box_end = None
        self._hover_point = None
        self._hover_entity = None
        self._hover_badge = None
        self.selected_constraint = None
        self._badges = []
        self._magnet = None
        self._pending = []
        self._chain_from = None
        self._dim_target = None
        self._dim_picks = []
        self._dim_placed = None
        self.set_tool("select")
        self.viewport.grid_unit = self.units
        self.viewport.enter_plane_mode(sketch.plane, self.grid_step,
                                       self.show_grid)
        # a fit takes in the sketch, which OCCT does not count as scenery
        self.viewport.fit_extra = self._fit_points
        self.solve()
        self.render()

    def _fit_points(self) -> List[Tuple[float, float, float]]:
        """The corners of everything drawn on the sketch, in space, and
        where the values of its dimensions stand."""
        s = self.sketch
        if s is None or not s.entities:
            return []
        umin, vmin, umax, vmax = s.bounds()
        spots = [(u, v) for u in (umin, umax) for v in (vmin, vmax)]
        for c in s.constraints.values():
            anchor = self._dimension_anchor(c) if c.is_dimension else None
            if anchor is not None:
                off = self._value_step(c)
                spots.append((anchor[0] + off[0], anchor[1] + off[1]))
        return [s.plane.to_3d(u, v) for u, v in spots]

    def end(self) -> None:
        if self.form is not None:
            self.form.end()
        if self.sketch is not None:
            self._dim_target = self._dim_placed = None
            self._dim_picks, self._pending = [], []
            self._sweep_edges()
            self._light_model_edge(None)
            self.sketch.name_pool = None
        try:
            self.viewport.show_images("editor", [])
        except Exception:
            pass
        self.selected_images = []
        self._drag_image = None
        self.viewport.fit_extra = None
        self.sketch = None
        self.references = []
        self.reference_ids = []
        self._reference_labels = []
        self._pending = []
        self._dim_target = None
        self._dim_picks = []
        self._dim_placed = None
        self.live.dismiss()
        self.value_popup.hide()
        self.viewport.leave_plane_mode()

    # how a dimension reads: its value, its name, its expression, or its
    # name and value together, as Inventor's switch offers
    DIM_DISPLAYS = ("value", "name", "expression", "both")

    def set_dimension_display(self, mode: str) -> None:
        if mode in self.DIM_DISPLAYS:
            self.dim_display = mode
            if self.active:
                self.render()

    def set_show_all_constraints(self, on: bool) -> None:
        """Every constraint's glyph on show, not just the selection's."""
        self.show_all_constraints = bool(on)
        if self.active:
            self.render()

    # the constraints put on by hand in this sketch: their glyphs stay up
    # until they are hidden, so what was just done is seen to be there
    _shown_constraints: frozenset = frozenset()

    def hide_constraints(self) -> None:
        """Every glyph put away, as Inventor's F9; what is picked next
        shows its own again."""
        self._shown_constraints = frozenset()
        self._just_made = []
        self.selected_constraint = None
        self.show_all_constraints = False
        if self.active:
            self.clear_selection()
            self.render()

    def set_show_grid(self, visible: bool) -> None:
        self.show_grid = visible
        if self.active:
            self.viewport.set_grid(visible, self.sketch.plane, self.grid_step)

    @property
    def grid_step(self) -> float:
        """The grid spacing snapped to, in millimetres.

        The viewport's own, which follows the zoom and the part's units, so
        the grid drawn and the grid snapped to can never disagree.
        """
        return getattr(self.viewport, "grid_step", 0.0) or 5.0

    def units_changed(self) -> None:
        """The part's units changed while the sketch is open: re-space."""
        if self.active:
            self.viewport.grid_unit = self.units
            self.viewport.refresh_grid()
            self.render()

    @property
    def active(self) -> bool:
        return self.sketch is not None

    # ----------------------------------------------------------------- tools

    def set_tool(self, tool: str) -> None:
        if tool not in TOOLS:
            return
        if self.form is not None and not self._forming:
            # another tool: what the open dialog was doing is dropped
            self.form.end()
        self.tool = tool
        if tool != "select":
            self._just_made = []
            if self._pending_constraint is not None:
                # a constraint waiting for its picks gives way
                self._pending_constraint = None
                self.constraint_armed.emit("")
        # only the select tool drags anything - points, dimension labels, a
        # selection box.  With a drawing tool up, a press that travels is
        # still a click, so the viewport is told not to look for drags.
        self.viewport.plane_drag_allowed = (tool == "select")
        # Project Geometry is the one tool that picks the model rather than
        # the sketch, so the viewport hands model edges back for as long as
        # it runs.  Hanging it off set_tool means every existing way out -
        # Escape, another tool, finishing the sketch - already ends it.
        self.viewport.set_edge_picking(tool == "project")
        if hasattr(self.viewport, "set_tool_cursor"):
            self._point_on = False
            self.viewport.set_tool_cursor(
                dimension_cursor() if tool == "dimension"
                else None if tool in PICKERS else drawing_cursor())
        self._pending = []
        self._chain_from = None
        self._offset_chain = None
        self._dim_target = None
        self._dim_picks = []
        self._dim_placed = None
        self._sweep_edges()
        self._light_model_edge(None)
        self.live.dismiss()
        self.viewport.clear_preview()
        if tool == "offset" and self.sketch is not None and self.selected_entities:
            picked = [
                eid for eid in self.selected_entities
                if eid in self.sketch.entities
                and self.sketch.entities[eid].kind in ("line", "arc", "circle")
            ]
            if picked:
                chain, closed = self.sketch.offset_chain(
                    picked[0], allowed=set(picked))
                if chain and len(chain) == len(picked):
                    self._offset_chain = (chain, closed)
                    self._pending = [self._cursor]
                    self.selected_entities = []
                    self._update_live()
        self.hint_changed.emit(TOOL_HINTS.get(tool, ""))
        self.tool_changed.emit(tool)
        self.render()
        if self._offset_chain is not None:
            self._render_preview()

    _forming = False

    def take_form(self, form, tool: str = "select") -> None:
        """Give this sketch's clicks to a dialog, closing the one before
        it."""
        if self.form is not None and self.form is not form:
            self.form.end()
        self.form = form
        self._forming = True
        picked = (list(self.selected_entities), list(self.selected_points))
        try:
            if self.tool != tool:
                self.set_tool(tool)
                if tool == "select":
                    self.tool_finished.emit()
        finally:
            self._forming = False
        self.selected_entities, self.selected_points = picked
        self.last_box_points = None

    @property
    def busy(self) -> bool:
        """True when a tool is running, so there is something to finish."""
        return self.active and self.tool != "select"

    def ok(self) -> None:
        """Finish whatever is running and go back to selecting.

        Escape peels back one layer at a time, which is what you want when
        undoing a misstep.  OK is the other half: you are done drawing, keep
        what is there and stop - one click instead of Escape, Escape.
        """
        if not self.active:
            return
        # a spline is the one tool holding work worth keeping when it stops
        if self.tool == "spline" and len(self._pending) >= 2:
            self.finish_spline()

        if self.form is not None and self.tool == "select":
            self.form.end()
        self._pending = []
        self._chain_from = None
        self._start_target = None
        self._pending_constraint = None
        self._dim_target = None
        self._dim_picks = []
        self._dim_placed = None
        self._sweep_edges()
        self.live.dismiss()
        self.viewport.clear_preview()
        self.constraint_armed.emit("")
        if self.tool != "select":
            self.set_tool("select")
        self.tool_finished.emit()
        self.hint_changed.emit("")
        self.status_changed.emit(self._status_text())
        self.render()

    def escape(self) -> None:
        """Back out of the innermost thing, never out of the sketch itself."""
        if not self.active:
            return
        if self.form is not None and not self._pending:
            self.form.end()
            return
        if self._pending_constraint is not None:
            self._pending_constraint = None
            self.clear_selection()
            self.hint_changed.emit(TOOL_HINTS.get(self.tool, ""))
            self.constraint_armed.emit("")
            return
        if self._dim_target is not None:
            self._dim_target = None
            self._dim_picks = []
            self._sweep_edges()
            self.viewport.clear_preview()
            self.render()
            return
        if self._pending:
            self._pending = []
            self._chain_from = None
            self._offset_chain = None
            self.live.dismiss()
            self.viewport.clear_preview()
            self.render()
            return
        if self.tool != "select":
            self.set_tool("select")
            self.tool_finished.emit()
            return
        if self.selected_entities or self.selected_points:
            self.clear_selection()

    # ------------------------------------------------------------- snapping

    def _degree(self, point_id: int) -> int:
        """How much geometry already meets at a point.

        Used to bias snapping: a junction several entities share is almost
        always what the user is aiming at, so it wins over a bare point.
        """
        if self.sketch is None:
            return 0
        count = sum(1 for e in self.sketch.entities.values()
                    if point_id in e.points)
        count += sum(1 for c in self.sketch.constraints.values()
                     if c.kind == "coincident" and point_id in c.points)
        if self.sketch.points.get(point_id) is not None:
            if self.sketch.points[point_id].origin:
                count += 3          # the grounded origin is the strongest
            elif self.sketch.points[point_id].fixed:
                count += 1
        return count

    # past this many corners the model's are not offered as snaps; looking
    # through them on every move of the mouse would be felt
    MODEL_SNAP_LIMIT = 20000

    def set_model_shape(self, shape) -> None:
        """The part as it stands under the sketch, to snap to."""
        self.model_shape = shape
        self._model_snaps = None
        self._edges = None
        self.edge_dimensions = False

    # may a dimension run to the model's edges: in a part, whose rebuild
    # keeps the sketch up with them
    edge_dimensions = False
    _edges = None
    # the edges the dimension in hand runs to: entity id -> edge
    _dim_edges: Dict[int, Any] = {}
    _edge_lit = None
    _pointer: Optional[Tuple[float, float]] = None

    def _model_edge_at(self, u: float, v: float):
        """The edge of the part under the pointer, for a dimension, where
        Application Options says that one may run to it."""
        shape = getattr(self, "model_shape", None)
        if not self.edge_dimensions \
                or not core_prefs.prefs().dimension_to_edges \
                or shape is None or shape.IsNull() \
                or self.sketch is None:
            return None
        if self._edges is None:
            from .model_edges import ModelEdges
            self._edges = ModelEdges(shape)
        try:
            sight = self.viewport.view.Proj()
        except Exception:                               # noqa: BLE001
            sight = None
        return self._edges.at(self.sketch.plane, u, v,
                              PICK_PIXELS * self.viewport.pixel_scale(),
                              sight)

    def _light_model_edge(self, edge) -> None:
        if edge is self._edge_lit or not hasattr(self.viewport,
                                                 "show_hover"):
            return
        self._edge_lit = edge
        self.viewport.show_hover(edge, C.sketch_hover)

    def _pick_to_measure(self, point) -> Optional[Tuple[str, int]]:
        """What a click with Dimension takes: the sketch's own points and
        lines first, and then an edge of the part, which nothing is drawn
        for, as in SolidWorks."""
        eid, pid = self.pick(*point)
        if pid is not None:
            return ("point", pid)
        if eid is not None:
            return ("entity", eid)
        if len(self._dim_picks) >= 2:
            return None
        edge = self._model_edge_at(*(self._pointer or point))
        if edge is None or any(edge.IsSame(e)
                               for e in self._dim_edges.values()):
            return None
        source = self._reference_for(edge, self.model_shape)
        if source is None:
            return None
        from ..core.features import cast_unseen
        made = cast_unseen(self.sketch, edge, source)
        if made is None:
            self.hint_changed.emit("That edge is not a line or a circle seen "
                                   "from this sketch. Pick another.")
            return None
        self._dim_edges = {**self._dim_edges, made: edge}
        return ("entity", made)

    def _sweep_edges(self) -> None:
        """Edges taken for a dimension that was not made are let go of."""
        if self.sketch is None:
            return
        keep = [i for _k, i in self._dim_picks]
        keep += [p[1] for p in self._pending
                 if isinstance(p, tuple) and len(p) == 2
                 and p[0] in ("point", "entity")]
        for target in (self._dim_target,
                       self._dim_placed[0] if self._dim_placed else None):
            if target:
                keep += list(target.get("points") or ())
                keep += list(target.get("entities") or ())
        self.sketch.sweep_unseen(keep)
        self._dim_edges = {e: edge for e, edge in self._dim_edges.items()
                           if e in keep}

    def _model_snap_points(self) -> list:
        """The model's corners and edge midpoints, and the end points,
        middles and centres of the other sketches on show, flattened onto
        the sketch.

        (kind, (u, v), edge, 3D point, source): a corner with an edge that
        runs from it, a straight edge's middle, or a circle's centre;
        source is None for the model, or the other sketch's line or curve.
        Nothing is projected for these until one is taken; they are only
        places the cursor can latch onto.
        """
        if self._model_snaps is not None:
            return self._model_snaps
        self._model_snaps = []
        if self.sketch is None:
            return self._model_snaps
        self._reference_snap_points()
        shape = getattr(self, "model_shape", None)
        if shape is None or shape.IsNull():
            return self._model_snaps
        from OCP.BRep import BRep_Tool
        from OCP.BRepAdaptor import BRepAdaptor_Curve
        from OCP.GeomAbs import GeomAbs_CurveType
        from OCP.TopAbs import TopAbs_EDGE, TopAbs_VERTEX
        from OCP.TopExp import TopExp
        from OCP.TopoDS import TopoDS
        from OCP.TopTools import TopTools_IndexedDataMapOfShapeListOfShape

        plane = self.sketch.plane
        ancestors = TopTools_IndexedDataMapOfShapeListOfShape()
        TopExp.MapShapesAndAncestors_s(shape, TopAbs_VERTEX, TopAbs_EDGE,
                                       ancestors)
        if ancestors.Extent() > self.MODEL_SNAP_LIMIT:
            return self._model_snaps

        def flat_length(edge) -> float:
            try:
                curve = BRepAdaptor_Curve(TopoDS.Edge_s(edge))
                a = plane.to_2d(_xyz(curve.Value(curve.FirstParameter())))
                b = plane.to_2d(_xyz(curve.Value(curve.LastParameter())))
                m = plane.to_2d(_xyz(curve.Value(
                    0.5 * (curve.FirstParameter() + curve.LastParameter()))))
                return max(math.dist(a, b), math.dist(a, m))
            except Exception:
                return 0.0

        for i in range(1, ancestors.Extent() + 1):
            vertex = TopoDS.Vertex_s(ancestors.FindKey(i))
            edges = [e for e in ancestors.FindFromIndex(i)
                     if not kernel.is_seam(e)]
            # an edge seen end on flattens to nothing, and projecting it
            # would give nothing to tie the corner to
            edges = [e for e in edges if flat_length(e) > 1e-6]
            if not edges:
                continue
            p = BRep_Tool.Pnt_s(vertex)
            self._model_snaps.append(
                ("corner", plane.to_2d(_xyz(p)), edges[0], _xyz(p), None))
        for edge in kernel.explore(shape, TopAbs_EDGE):
            try:
                curve = BRepAdaptor_Curve(TopoDS.Edge_s(edge))
            except Exception:
                continue
            if curve.GetType() != GeomAbs_CurveType.GeomAbs_Line:
                continue
            if flat_length(edge) <= 1e-6:
                continue
            p = curve.Value(0.5 * (curve.FirstParameter()
                                   + curve.LastParameter()))
            self._model_snaps.append(
                ("mid", plane.to_2d(_xyz(p)), edge, _xyz(p), None))
        return self._model_snaps

    @staticmethod
    def _polyline_midpoint(
        poly: Sequence[Tuple[float, float]]
    ) -> Optional[Tuple[float, float]]:
        """Arc-length midpoint of an open 2D polyline, or None if closed/empty."""
        if len(poly) < 2:
            return None
        if math.hypot(poly[-1][0] - poly[0][0],
                      poly[-1][1] - poly[0][1]) <= 1e-6:
            return None
        segs = [math.hypot(poly[i + 1][0] - poly[i][0],
                           poly[i + 1][1] - poly[i][1])
                for i in range(len(poly) - 1)]
        total = sum(segs)
        if total <= 1e-9:
            return None
        half = total * 0.5
        acc = 0.0
        for i, seg in enumerate(segs):
            if acc + seg >= half and seg > 1e-12:
                t = (half - acc) / seg
                return (poly[i][0] + t * (poly[i + 1][0] - poly[i][0]),
                        poly[i][1] + t * (poly[i + 1][1] - poly[i][1]))
            acc += seg
        return poly[len(poly) // 2]

    @classmethod
    def _entity_midpoint(cls, sketch: Sketch, eid: int
                         ) -> Optional[Tuple[float, float]]:
        """Geometric midpoint of a line, arc, spline, conic, or polyline."""
        ent = sketch.entities.get(eid)
        if ent is None:
            return None
        if ent.kind == "line" and len(ent.points) >= 2:
            a = sketch.points[ent.points[0]]
            b = sketch.points[ent.points[1]]
            return ((a.x + b.x) / 2.0, (a.y + b.y) / 2.0)
        if ent.kind in ("arc", "spline", "conic", "polyline"):
            return cls._polyline_midpoint(sketch.entity_polyline(eid, 64))
        return None

    def _reference_snap_points(self) -> None:
        """The other sketches on show, as places to snap to: each line's
        ends and middle, each arc's ends, middle and centre, each circle's
        centre, and each open spline/conic/polyline's ends and middle.
        Taking one projects its line or curve, as construction tied to it,
        as Inventor projects what a sketch is drawn onto."""
        plane = self.sketch.plane
        for fid, other in zip(self.reference_ids, self.references):
            if not fid or other is self.sketch:
                continue
            for eid, entity in other.entities.items():
                if entity.kind not in ("line", "arc", "circle",
                                       "spline", "conic", "polyline"):
                    continue
                try:
                    edge = kernel._sketch_edge(other, eid)
                except Exception:
                    edge = None
                source = {"sketch": fid, "entity": eid}
                pts = [other.points[p] for p in entity.points
                       if p in other.points]
                spots = []
                if entity.kind in ("line", "arc", "circle"):
                    if edge is None:
                        continue
                    cast = kernel.project_to_plane(edge, plane)
                    if len(cast) != 1 or cast[0][0] not in ("line", "arc",
                                                            "circle"):
                        continue          # seen end on, or bent out of shape
                    if entity.kind == "line":
                        a, b = pts[0], pts[1]
                        spots = [("corner", (a.x, a.y)), ("corner", (b.x, b.y)),
                                 ("mid", ((a.x + b.x) / 2, (a.y + b.y) / 2))]
                    else:
                        spots = [("centre", (pts[0].x, pts[0].y))]
                        if entity.kind == "arc":
                            spots += [("corner", (p.x, p.y)) for p in pts[1:3]]
                            mid = self._entity_midpoint(other, eid)
                            if mid is not None:
                                spots.append(("mid", mid))
                else:
                    if len(pts) >= 2:
                        spots = [("corner", (pts[0].x, pts[0].y)),
                                 ("corner", (pts[-1].x, pts[-1].y))]
                    mid = self._entity_midpoint(other, eid)
                    if mid is not None:
                        spots.append(("mid", mid))
                for kind, uv in spots:
                    p3 = other.plane.to_3d(uv[0], uv[1])
                    self._model_snaps.append(
                        (kind, plane.to_2d(p3), edge, p3, source))

    def _take_model_snap(self, index: int):
        """A model corner or midpoint was picked: project its edge, tie to it.

        The edge comes into the sketch as projected geometry, as Project
        Geometry would bring it, and what is handed back is the spot to
        constrain to: the projected corner, or the projected line's middle.
        A corner already in the sketch is used as it is.
        """
        snaps = self._model_snap_points()
        if not (0 <= index < len(snaps)) or self.sketch is None:
            return None
        kind, uv, edge, _p, source = snaps[index]
        s = self.sketch
        if kind in ("corner", "centre"):
            for point in s.points.values():
                if math.hypot(point.x - uv[0], point.y - uv[1]) < 1e-7:
                    return ("point", point.id, (point.x, point.y))
        if edge is None:
            return None
        before = set(s.entities)
        if source is None:
            # the model's edge, kept tied to the body
            source = self._reference_for(edge,
                                         getattr(self, "model_shape", None))
            self._project_geometry(edge, False, source)
        else:
            # another sketch's line, as construction: it ties the point
            # down without making a profile of its own
            self._project_geometry(edge, True, source)
        made = [e for e in s.entities if e not in before]
        for eid in made:
            entity = s.entities[eid]
            if kind == "centre" and entity.kind in ("circle", "arc"):
                c = entity.points[0]
                return ("point", c, (s.points[c].x, s.points[c].y))
            if kind == "corner":
                for pid in entity.points:
                    q = s.points[pid]
                    if math.hypot(q.x - uv[0], q.y - uv[1]) < 1e-6:
                        return ("point", pid, (q.x, q.y))
            elif entity.kind == "line":
                a, b = (s.points[q] for q in entity.points)
                if math.hypot((a.x + b.x) / 2 - uv[0],
                              (a.y + b.y) / 2 - uv[1]) < 1e-6:
                    return ("midpoint", eid, uv)
        return None

    def _snap_candidate(self, u: float, v: float, tol: float
                        ) -> Optional[Tuple[str, int, Tuple[float, float]]]:
        """The one thing a cursor at (u, v) latches onto, or None.

        (kind, id, position): a point, a curve's midpoint, a circle's centre,
        a spot on a curve, or the origin.  Discrete snaps (points, midpoints,
        centres, model snaps) always outrank a generic ``on curve`` snap so
        sliding along a line or spline magnetically latches onto its midpoint
        or endpoints instead of ``on curve`` stealing the hit with dd == 0.
        """
        best: Optional[Tuple[str, int, Tuple[float, float]]] = None
        # Discrete snaps score in (-inf, tol); generic on-curve snaps score
        # in [tol, 2 * tol] so they only win when no discrete snap is in range.
        best_score = tol * 2.0

        # Existing points beat anything else, and a point several pieces of
        # geometry already meet at beats a lone one - so a line drawn across
        # a circle latches onto the endpoint that is already joined to it
        # rather than to some arbitrary spot on the circumference.
        unseen, their_points = self.sketch.unseen()
        for p in self.sketch.points.values():
            d = math.hypot(p.x - u, p.y - v)
            if d > tol or p.id in their_points:
                continue
            score = d * 0.55 - min(0.35 * tol, 0.12 * tol * self._degree(p.id))
            if score < best_score:
                best, best_score = ("point", p.id, (p.x, p.y)), score

        for eid, ent in self.sketch.entities.items():
            if eid in unseen:
                continue
            if ent.kind == "line":
                a = self.sketch.points[ent.points[0]]
                b = self.sketch.points[ent.points[1]]
                mid = ((a.x + b.x) / 2.0, (a.y + b.y) / 2.0)
                d = math.hypot(mid[0] - u, mid[1] - v)
                if d <= tol and d * 0.8 < best_score:
                    best, best_score = ("midpoint", eid, mid), d * 0.8
                # anywhere along the line, as along a circle (GitHub #64)
                dx, dy = b.x - a.x, b.y - a.y
                span = dx * dx + dy * dy
                if span > 1e-18:
                    t = max(0.0, min(1.0, ((u - a.x) * dx + (v - a.y) * dy)
                                     / span))
                    cand = (a.x + t * dx, a.y + t * dy)
                    dd = math.hypot(cand[0] - u, cand[1] - v)
                    if dd <= tol and tol + dd < best_score:
                        best, best_score = ("on curve", eid, cand), tol + dd
            elif ent.kind in ("ellipse", "spline", "conic", "polyline"):
                poly = self.sketch.entity_polyline(eid, 64)
                if ent.kind in ("spline", "conic", "polyline"):
                    mid = self._polyline_midpoint(poly)
                    if mid is not None:
                        d = math.hypot(mid[0] - u, mid[1] - v)
                        if d <= tol and d * 0.8 < best_score:
                            best, best_score = ("midpoint", eid, mid), d * 0.8
                for i in range(len(poly) - 1):
                    (ax, ay), (bx, by) = poly[i], poly[i + 1]
                    dx, dy = bx - ax, by - ay
                    span = dx * dx + dy * dy
                    if span <= 1e-18:
                        continue
                    t = max(0.0, min(1.0, ((u - ax) * dx + (v - ay) * dy)
                                     / span))
                    cand = (ax + t * dx, ay + t * dy)
                    dd = math.hypot(cand[0] - u, cand[1] - v)
                    if dd <= tol and tol + dd < best_score:
                        best, best_score = ("on curve", eid, cand), tol + dd
            elif ent.kind in ("circle", "arc"):
                c = self.sketch.points[ent.points[0]]
                d = math.hypot(c.x - u, c.y - v)
                if d <= tol and d * 0.7 < best_score:
                    best, best_score = ("centre", c.id, (c.x, c.y)), d * 0.7
                if ent.kind == "arc":
                    mid = self._entity_midpoint(self.sketch, eid)
                    if mid is not None:
                        dm = math.hypot(mid[0] - u, mid[1] - v)
                        if dm <= tol and dm * 0.8 < best_score:
                            best, best_score = ("midpoint", eid, mid), dm * 0.8
                # Keep the midpoint glyph when it is also a quadrant.
                r = ent.radius
                for i, (dx, dy) in enumerate(((r, 0), (0, r), (-r, 0), (0, -r))):
                    q = (c.x + dx, c.y + dy)
                    dq = math.hypot(q[0] - u, q[1] - v)
                    if dq > tol or dq * 0.8 >= best_score:
                        continue
                    if ent.kind == "arc":
                        if mid is not None and math.dist(q, mid) < 1e-9:
                            continue
                        if not self.sketch.arc_contains_angle(eid, i * math.pi / 2):
                            continue
                    best, best_score = ("quadrant", eid, q), dq * 0.8
                on = math.hypot(u - c.x, v - c.y)
                if on > 1e-9:
                    k = ent.radius / on
                    cand = (c.x + (u - c.x) * k, c.y + (v - c.y) * k)
                    dd = math.hypot(cand[0] - u, cand[1] - v)
                    # on-curve is the weakest kind of snap: it is a whole
                    # curve's worth of candidates, so it must not outrank a
                    # real point or midpoint within snap range
                    if dd <= tol and tol + dd < best_score:
                        if ent.kind == "arc" and not self.sketch.arc_contains_angle(
                                eid, math.atan2(v - c.y, u - c.x)):
                            continue
                        best, best_score = ("on curve", eid, cand), tol + dd

        # the model's corners and edge midpoints, a touch behind the
        # sketch's own points so drawn geometry wins a tie
        for index, (kind, uv, _edge, _p, _source) in enumerate(
                self._model_snap_points()):
            d = math.hypot(uv[0] - u, uv[1] - v)
            weight = 0.85 if kind == "mid" else 0.7
            if d <= tol and d * weight < best_score:
                best, best_score = ("model " + kind, index, uv), d * weight

        # origin gets its own, slightly stickier, snap
        if math.hypot(u, v) < tol * 1.2:
            origin = next((p.id for p in self.sketch.points.values()
                           if p.origin), -1)
            best = ("origin", origin, (0.0, 0.0))
        return best

    def _snap_target(self, u: float, v: float
                     ) -> Optional[Tuple[str, int, Tuple[float, float]]]:
        """What the last snap latched onto, so it can be constrained to.

        Snapping and constraining are the same intent: if the cursor locked
        to a point, the middle of a line or an edge, the geometry drawn
        there should stay attached to it rather than merely starting at the
        same coordinates.
        """
        if self.sketch is None or self._snap_suspended:
            return None
        tol = SNAP_PIXELS * self.viewport.pixel_scale()

        hit = self._snap_candidate(u, v, tol)
        if hit is not None:
            kind, oid, position = hit
            if kind.startswith("model "):
                return self._take_model_snap(oid)
            if kind in ("point", "centre", "origin"):
                return ("point", oid, position) if oid in self.sketch.points \
                    else None
            if kind in ("midpoint", "quadrant"):
                return (kind, oid, position)
            return ("entity", oid, position)

        best = None
        best_score = tol
        for eid in self.sketch.entities:
            polyline = self.sketch.entity_polyline(eid, 48)
            for i in range(len(polyline) - 1):
                distance = _dist_point_segment((u, v), polyline[i],
                                               polyline[i + 1])
                if distance <= tol and distance * 1.6 < best_score:
                    best = ("entity", eid, (u, v))
                    best_score = distance * 1.6
        return best

    def _attach(self, point_id: Optional[int],
                target: Optional[Tuple[str, int, Tuple[float, float]]]) -> None:
        """Tie a freshly created point to whatever it was snapped to."""
        if not self.auto_constrain or point_id is None or target is None:
            return
        kind, oid, _position = target
        s = self.sketch
        from ..core import prefs as user_prefs
        wanted = {"point": "coincident", "midpoint": "midpoint",
                  "entity": "on_curve", "quadrant": "on_curve"}.get(kind)
        if wanted and not user_prefs.prefs().auto(wanted):
            return
        if kind == "point":
            if oid == point_id or oid not in s.points:
                return
            s.add_constraint("coincident", points=[point_id, oid])
        elif kind in ("midpoint", "quadrant") and oid in s.entities:
            ent = s.entities[oid]
            if point_id in ent.points:
                return
            if ent.kind == "line":
                s.add_constraint("midpoint", points=[point_id], entities=[oid])
            elif ent.kind in ("arc", "circle"):
                s.add_constraint("point_on", points=[point_id], entities=[oid])
                # An arc midpoint can coincide with a quadrant too.
                centre = s.points[ent.points[0]]
                x, y = _position
                if _auto_hv() and min(abs(x-centre.x), abs(y-centre.y)) < 1e-9:
                    axis = "horizontal" if abs(y-centre.y) < 1e-9 else "vertical"
                    cid = s.add_constraint(axis,
                                           points=[point_id, centre.id])
                    # a plumb line drawn to the centre has said so already
                    if s.says_nothing_new(cid):
                        s.remove_constraint(cid)
        elif kind == "entity" and oid in s.entities:
            ent = s.entities[oid]
            if point_id in ent.points:
                return
            if ent.kind in ("line", "circle", "arc", "ellipse"):
                s.add_constraint("point_on", points=[point_id], entities=[oid])

    def _endpoint_of(self, entity_id: int, position: Tuple[float, float]
                     ) -> Optional[int]:
        """The point of a just-created entity nearest ``position``."""
        entity = self.sketch.entities.get(entity_id)
        if entity is None:
            return None
        best, best_distance = None, 1e-4
        for pid in entity.points:
            point = self.sketch.points[pid]
            distance = math.hypot(point.x - position[0], point.y - position[1])
            if distance <= best_distance:
                best, best_distance = pid, distance
        return best

    def _snap(self, u: float, v: float,
              modifiers=QtCore.Qt.NoModifier) -> Tuple[float, float]:
        """Snap the raw cursor position to nearby geometry, then the grid."""
        if self.sketch is None:
            return (u, v)
        scale = self.viewport.pixel_scale()
        tol = SNAP_PIXELS * scale
        self._snap_info = ""

        self._snap_suspended = bool(modifiers & QtCore.Qt.AltModifier)
        if self._snap_suspended:
            self._snap_hit = None
            return (u, v)   # Alt suspends every snap

        hit = self._snap_candidate(u, v, tol)
        self._snap_hit = hit
        if hit is not None:
            self._snap_info = hit[0]
            return hit[2]

        # axis alignment against the chain start.  Only a point lines up:
        # the Dimension tool keeps what was picked, ("point", id) and the
        # like, and reading that as a point raised on every mouse move
        last = self._pending[-1] if self._pending else None
        if isinstance(last, (tuple, list)) and len(last) == 2 \
                and all(isinstance(c, (int, float)) for c in last):
            ax, ay = last
            if abs(v - ay) < tol * 0.8:
                self._snap_info = "horizontal"
                v = ay
            elif abs(u - ax) < tol * 0.8:
                self._snap_info = "vertical"
                u = ax

        if self.snap_grid and not (modifiers & QtCore.Qt.ControlModifier):
            # the grid on screen and the grid snapped to are the same one,
            # in the part's own units, so 0.1 in reads 0.1 and not 0.0984
            step = self.grid_step
            gu = round(u / step) * step
            gv = round(v / step) * step
            if math.hypot(gu - u, gv - v) < tol * 0.7:
                self._snap_info = self._snap_info or "grid"
                return (gu, gv)
        return (u, v)

    # ----------------------------------------------------------- 2D picking

    def pick(self, u: float, v: float) -> Tuple[Optional[int], Optional[int]]:
        """Return (entity id, point id) nearest the cursor, either may be None."""
        if self.sketch is None:
            return (None, None)
        tol = PICK_PIXELS * self.viewport.pixel_scale()

        unseen, their_points = self.sketch.unseen()
        point_id, point_d = None, tol
        for p in self.sketch.points.values():
            if p.id in their_points:
                continue
            d = math.hypot(p.x - u, p.y - v)
            if d < point_d:
                point_id, point_d = p.id, d

        entity_id, entity_d = None, tol
        for eid in self.sketch.entities:
            if eid in unseen:
                continue
            poly = self.sketch.entity_polyline(eid, 48)
            for i in range(len(poly) - 1):
                d = _dist_point_segment((u, v), poly[i], poly[i + 1])
                if d < entity_d:
                    entity_id, entity_d = eid, d
        return (entity_id, point_id)

    def _candidates(self, u: float, v: float) -> List[Tuple[str, int]]:
        """Everything within reach of the cursor, nearest first: points
        before curves, as pick() prefers them."""
        tol = PICK_PIXELS * self.viewport.pixel_scale()
        unseen, their_points = self.sketch.unseen()
        points = sorted((math.hypot(p.x - u, p.y - v), p.id)
                        for p in self.sketch.points.values()
                        if p.id not in their_points and math.hypot(p.x - u, p.y - v) < tol)
        curves = []
        for eid in self.sketch.entities:
            if eid in unseen:
                continue
            poly = self.sketch.entity_polyline(eid, 48)
            d = min((_dist_point_segment((u, v), poly[i], poly[i + 1])
                     for i in range(len(poly) - 1)), default=tol)
            if d < tol:
                curves.append((d, eid))
        return ([("point", pid) for _d, pid in points]
                + [("entity", eid) for _d, eid in sorted(curves)])

    def _pick_cycling(self, u: float, v: float
                      ) -> Tuple[Optional[int], Optional[int]]:
        """Inventor's Select Other: a second click on the same spot takes
        the next thing under the cursor, so a line hidden under another,
        or a point under a line, can be picked (FreeCAD #5648)."""
        if self.sketch is None:
            return (None, None)
        found = self._candidates(u, v)
        if len(found) < 2:
            self._cycle = None
            return self.pick(u, v)
        tol = PICK_PIXELS * self.viewport.pixel_scale()
        last = getattr(self, "_cycle", None)
        index = 0
        if (last is not None and last[2] == found
                and math.hypot(last[0] - u, last[1] - v) < tol):
            index = (last[3] + 1) % len(found)
        self._cycle = (u, v, found, index)
        if index == 0:
            return self.pick(u, v)
        kind, oid = found[index]
        self.status_changed.emit(
            "%d of %d under the cursor - click again for the next"
            % (index + 1, len(found)))
        return (oid, None) if kind == "entity" else (None, oid)

    def pick_dimension(self, u: float, v: float) -> Optional[int]:
        if self.sketch is None:
            return None
        tol = 12.0 * self.viewport.pixel_scale()
        hit = self._dimension_label_hit(u, v)
        if hit is not None:
            return hit
        for c in self.sketch.constraints.values():
            if not c.is_dimension:
                continue
            anchor = self._dimension_anchor(c)
            if anchor is None:
                continue
            off = self._value_step(c)
            pos = (anchor[0] + off[0], anchor[1] + off[1])
            if math.hypot(pos[0] - u, pos[1] - v) < tol:
                return c.id
        return None

    # the label's text as drawn: 15 px high, its characters about this
    # wide each, starting at its point and running right and up from it
    LABEL_HEIGHT = 15.0
    LABEL_CHAR = 0.62
    LABEL_PAD = 5.0
    # how far out a linear dimension nobody has placed is drawn
    LABEL_CLEARANCE = 30.0

    def _dimension_label_hit(self, u: float, v: float) -> Optional[int]:
        """The dimension whose written value is under (u, v), anywhere on
        it.  The text is drawn starting at its point, so a circle round that
        point took only the first digits (GitHub #42)."""
        labels = self.__dict__.get("_dim_labels") or {}
        if not labels:
            return None
        vp = self.viewport
        try:
            x, y = vp.project(self._to3d((u, v)))
        except Exception:
            return None
        h, pad = self.LABEL_HEIGHT, self.LABEL_PAD
        best, best_d = None, None
        for cid, (text, at) in labels.items():
            c = self.sketch.constraints.get(cid)
            if c is None or not c.is_dimension:
                continue
            try:
                lx, ly = vp.project(self._to3d(at))
            except Exception:
                continue
            w = max(1, len(text)) * h * self.LABEL_CHAR
            if (lx - pad <= x <= lx + w + pad
                    and ly - h - pad <= y <= ly + pad):
                d = abs(x - (lx + w / 2.0)) + abs(y - (ly - h / 2.0))
                if best_d is None or d < best_d:
                    best, best_d = cid, d
        return best

    def _picked_midpoint(self, eid: int, u: float, v: float) -> bool:
        """Whether this click landed on a line's middle rather than its run.

        Held to the same reach as the drawing snap, so the spot that shows
        a midpoint marker while drawing is the spot that means the midpoint
        while constraining.
        """
        entity = self.sketch.entities.get(eid)
        if entity is None or entity.kind != "line":
            return False
        a = self.sketch.points[entity.points[0]]
        b = self.sketch.points[entity.points[1]]
        mid = ((a.x + b.x) / 2.0, (a.y + b.y) / 2.0)
        tol = SNAP_PIXELS * self.viewport.pixel_scale()
        return math.hypot(mid[0] - u, mid[1] - v) <= tol

    @property
    def selected_constraint(self) -> Optional[int]:
        """The one picked constraint or dimension, when just one is."""
        if self._picked_badge is not None:
            return self._picked_badge
        if len(self.selected_dimensions) == 1:
            return self.selected_dimensions[0]
        return None

    @selected_constraint.setter
    def selected_constraint(self, cid: Optional[int]) -> None:
        self._picked_badge = None
        self.selected_dimensions = []
        if cid is None:
            return
        sketch = getattr(self, "sketch", None)
        c = sketch.constraints.get(cid) if sketch is not None else None
        if c is not None and c.is_dimension:
            self.selected_dimensions = [cid]
        else:
            self._picked_badge = cid

    def _dimension_label_at(self, c) -> Optional[Tuple[float, float]]:
        """Where a dimension's label sits on the sketch."""
        rendered = (self.__dict__.get("_dim_labels") or {}).get(c.id)
        if rendered is not None:
            return rendered[1]
        anchor = self._dimension_anchor(c)
        if anchor is None:
            return None
        off = self._value_step(c)
        return (anchor[0] + off[0], anchor[1] + off[1])

    def _dimension_text_box(self, text: str) -> dimlines.Text:
        """The room a dimension's value takes, however the sketch is turned
        on the screen."""
        vp = self.viewport
        px = max(vp.pixel_scale(), 1e-12)
        half = (max(1, len(text)) * self.LABEL_HEIGHT * self.LABEL_CHAR / 2.0,
                self.LABEL_HEIGHT / 2.0)
        u, v = (1.0 / px, 0.0), (0.0, 1.0 / px)
        if hasattr(vp, "screen_basis"):
            right, up = vp.screen_basis()[:2]
            o = self._to3d((0.0, 0.0))
            u, v = (tuple(sum((e - s) * w for e, s, w in zip(end, o, way))
                          / px for way in (right, up))
                    for end in (self._to3d((1.0, 0.0)),
                                self._to3d((0.0, 1.0))))
        return dimlines.Text(half[0], half[1], u, v)

    def delete_dimensions(self, cids) -> int:
        """Drop several dimensions in one step, leaving the geometry."""
        if self.sketch is None:
            return 0
        cids = [c for c in cids if c in self.sketch.constraints]
        if not cids:
            return 0
        if len(cids) == 1:
            return 1 if self.delete_constraint(cids[0]) else 0
        self.begin_change()
        for cid in cids:
            self.sketch.remove_constraint(cid)
        self.selected_dimensions = [c for c in self.selected_dimensions
                                    if c not in cids]
        self._hover_badge = None
        self._touch()
        self.status_changed.emit("Removed %d dimensions." % len(cids))
        return len(cids)

    def clear_selection(self) -> None:
        self.selected_entities = []
        self.selected_points = []
        self.selected_texts = []
        self.selected_images = []
        self._midpoint_picks = set()
        self._box_start = self._box_end = None
        self._hover_point = None
        self._hover_entity = None
        self._hover_badge = None
        self.selected_constraint = None
        self._badges = []
        self._magnet = None
        self.render()

    # ------------------------------------------------------------ solving

    @property
    def units(self) -> str:
        """The part's length unit: what dimensions read in and are typed in."""
        return unitlib.known(self._units_override
                             or getattr(self.params, "units", "mm") or "mm")

    def _shown(self, c_kind: str, value: float) -> str:
        """A dimension's value as the part's units write it, no unit."""
        if c_kind == "angle":
            return unitlib.fmt(value)
        return unitlib.fmt(unitlib.to_unit(value, self.units))

    def _typed(self, kind: str, text: str) -> Tuple[float, str]:
        """(value in mm, expression) for what was typed into a dimension.

        A plain number is the dimension's value, in the part's units; an
        expression is kept with its lengths' units written in, so it
        means the same if the part's units change.  Raises ExpressionError.
        """
        unit_kind = unitlib.ANGLE if kind == "angle" else unitlib.LENGTH
        plain = unitlib.plain_value(text, self.units, unit_kind)
        if plain is not None:
            return plain, ""
        stored = unitlib.for_storage(text, self.units, unit_kind)
        return evaluate(stored, self.scope()), stored

    def scope(self) -> Dict[str, float]:
        """Named parameters, plus this sketch's own dimensions by name.

        Everything that reads a typed value goes through here, so d2 means
        the same thing in a new dimension's box as it does in one being
        edited and as it does to the solver.
        """
        base = self.params.scope() if self.params else {}
        return self.sketch.dimension_scope(base) if self.sketch else base

    def solve(self) -> None:
        if self.sketch is None:
            return
        scope = self.params.scope() if self.params else {}
        self.sketch.solve(scope)
        self.status_changed.emit(self._status_text())

    def settle(self, cid: int) -> None:
        """Solve with one constraint new, or its value: what it was put on
        first stays, and the rest comes to it."""
        self.sketch.settle(cid, self.params.scope() if self.params else {})
        self.status_changed.emit(self._status_text())

    def _status_text(self) -> str:
        if self.sketch is None:
            return ""
        msg = self.sketch.solve_message
        if self.sketch.conflicting:
            return "Sketch: %s - %d conflicting constraint(s)" % (
                msg, len(self.sketch.conflicting))
        if msg == "fully constrained":
            return "\u2713 Fully constrained"
        dof = getattr(self.sketch, "dof", 0)
        if msg.endswith("DOF") and dof:
            return ("%d degree of freedom left" if dof == 1
                    else "%d degrees of freedom left") % dof
        return "Sketch: %s" % msg

    def status_state(self) -> str:
        """"full", "free" or "conflict": which colour the readout takes."""
        if self.sketch is None:
            return ""
        if self.sketch.conflicting or \
                self.sketch.solve_message.startswith("over"):
            return "conflict"
        if self.sketch.solve_message == "fully constrained":
            return "full"
        return "free"

    # -- undo inside the sketch --------------------------------------------

    def begin_change(self) -> None:
        """Record the sketch before an edit, so Ctrl+Z can step back one."""
        if self.sketch is None:
            return
        self._undo_stack.append(json.dumps(self.sketch.to_dict(),
                                           separators=(",", ":")))
        if len(self._undo_stack) > 200:
            self._undo_stack.pop(0)
        # The redo history goes only once the sketch really changes.  A
        # click that turns out to change nothing, picking a line or the
        # empty space beside it, used to wipe it on the spot, so undoing
        # and then clicking anywhere left Redo with nothing to do.
        self._change_open = True

    def _commit_change(self) -> None:
        """The sketch did change: what was undone cannot be redone now."""
        if getattr(self, "_change_open", False):
            self._redo_stack.clear()
            self._change_open = False

    def discard_change(self) -> None:
        """Drop the last recorded state - the edit turned out to be a no-op."""
        if self._undo_stack:
            self._undo_stack.pop()
        self._change_open = False

    @property
    def can_undo(self) -> bool:
        return bool(self._undo_stack)

    @property
    def can_redo(self) -> bool:
        return bool(self._redo_stack)

    def undo(self) -> bool:
        """Step back one sketch edit, staying inside the sketch."""
        if not self.active or not self._undo_stack:
            return False
        self._change_open = False
        self._redo_stack.append(json.dumps(self.sketch.to_dict(),
                                           separators=(",", ":")))
        self._restore(self._undo_stack.pop())
        return True

    def redo(self) -> bool:
        if not self.active or not self._redo_stack:
            return False
        self._change_open = False
        self._undo_stack.append(json.dumps(self.sketch.to_dict(),
                                           separators=(",", ":")))
        self._restore(self._redo_stack.pop())
        return True

    def _restore(self, blob: str) -> None:
        restored = Sketch.from_dict(json.loads(blob))
        target = self.sketch
        target.points = restored.points
        target.entities = restored.entities
        target.constraints = restored.constraints
        target.texts = restored.texts
        target.images = restored.images
        # what is projected goes back with its geometry, or an edge a
        # dimension runs to came back as a line to be seen
        target.projections = restored.projections
        target._next_id = restored._next_id
        self._pending = []
        self._dim_target = None
        self._dim_picks = []
        self._dim_placed = None
        # and one taken for the dimension undone goes with it
        self._sweep_edges()
        self.clear_selection()
        self.solve()
        self.render()
        self.changed.emit()

    def _touch(self) -> None:
        self._sweep_edges()
        self._as_construction()
        self._commit_change()
        self.solve()
        self.render()
        self.changed.emit()

    # ------------------------------------------------------------- events

    def _on_move(self, u: float, v: float, modifiers) -> None:
        if not self.active:
            return
        self._pointer = (u, v)
        self._cursor = self._snap(u, v, modifiers)
        self._colour_point()

        if self._dim_target is not None:
            self._retarget(self._dim_target, self._cursor)
            if self._dim_target.get("kind") == "angle":
                self._retarget_angle(self._dim_target, self._cursor)
            self._place_value(self._dim_target, self._cursor)
        else:
            self._update_live()
        self._track_hover(u, v)
        self._render_preview()

    # tools where the next click picks something, so it is worth showing
    # what that something would be
    PICKING_TOOLS = ("select", "dimension", "trim", "extend", "split",
                     "offset")

    def _picking(self) -> bool:
        return (self.tool in self.PICKING_TOOLS
                or self._pending_constraint is not None)

    def _track_hover(self, u: float, v: float) -> None:
        """Light up whatever the next click would take.

        Sketch points are not drawn at all until something is going on with
        them - a sketch full of dots at every line end is noise.  One comes
        up green when the cursor is near enough to grab it, which is also
        the only way to know it is there.  Lines do the same, so there is no
        need for a marker riding along on the cursor to say where it is.
        """
        if self.sketch is None or self._drag_point is not None:
            return
        badge = self.pick_badge(u, v) if self._picking() else None
        eid, pid = self.pick(u, v)
        if badge is not None:
            pid = eid = None
        # and with Dimension an edge of the part, where it would be taken
        self._light_model_edge(
            self._model_edge_at(u, v)
            if self.tool == "dimension" and eid is None and pid is None
            and len(self._dim_picks) < 2 else None)
        # a point is the more specific pick, so it wins over the line it
        # sits on - the same rule the click itself follows
        entity = eid if (pid is None and self._picking()) else None
        # Trim lights up only the piece the click would take, as Inventor
        # does, not the whole line it belongs to
        piece = None
        if self.tool == "trim" and entity is not None:
            from ..core import trim
            try:
                piece = trim.piece(self.sketch, entity, (u, v))
            except Exception:
                piece = None
        elif self.tool == "extend" and entity is not None:
            # and Extend what it would add
            from ..core import sketchedit
            found = sketchedit.extension(self.sketch, entity, (u, v))
            piece = found["path"] if found else None
        moved = piece != getattr(self, "_trim_piece", None)
        self._trim_piece = piece
        if (pid != self._hover_point or entity != self._hover_entity
                or badge != self._hover_badge or moved):
            self._hover_point = pid
            self._hover_entity = entity
            self._hover_badge = badge
            self.render()

    # whether the point has left the pointer for what it snaps to
    _point_on = False

    def _colour_point(self) -> None:
        """The point leaves the pointer for the spot a click would take."""
        if self.tool in PICKERS or not hasattr(self.viewport,
                                               "set_tool_cursor"):
            return
        on = bool(self._snap_info)
        if on != self._point_on:
            self._point_on = on
            self.viewport.set_tool_cursor(drawing_cursor(not on))

    # where the pointer is, shown until the first click and typed instead
    # of it, as Inventor's
    POINTER_FIELDS = ("X", "Y")

    def _before_first_click(self) -> bool:
        return (self.active and not self._pending and self.form is None
                and self.tool not in PICKERS and self.tool not in FROM_LINES)

    def _pointer_shown(self) -> bool:
        return (self._before_first_click() and self.live.isVisible()
                and tuple(label.text() for label in self.live.labels)
                == self.POINTER_FIELDS)

    def _update_pointer(self) -> None:
        if not self._pointer_shown():
            self.live.configure(self.POINTER_FIELDS, width=92)
        self.live.track([unitlib.to_unit(c, self.units)
                         for c in self._cursor], QtGui.QCursor.pos(),
                        self.units)

    def _typed_point(self, point) -> Tuple[float, float]:
        """The point, by whichever of X and Y were typed."""
        out = list(point)
        for i, text in enumerate(self.live.locked_values()):
            if text:
                try:
                    out[i] = float(evaluate(unitlib.for_storage(
                        text, self.units, unitlib.LENGTH), self.scope()))
                except (ExpressionError, TypeError, ValueError):
                    pass
        return (out[0], out[1])

    def eventFilter(self, watched, event) -> bool:       # noqa: N802
        # gone from the view: what says where the pointer is goes too
        if event.type() == QtCore.QEvent.Leave and self._pointer_shown():
            self.live.dismiss()
        return False

    def _live_captions(self) -> Optional[Sequence[str]]:
        """The heads-up fields this tool asks for at the click it is on."""
        stages = LIVE_STAGES.get(self.tool)
        if stages is not None:
            return stages.get(len(self._pending))
        return LIVE_FIELDS.get(self.tool)

    def _update_live(self) -> None:
        """Show or refresh the heads-up dimension fields for the active tool."""
        captions = self._live_captions()
        if self._before_first_click() and not self.value_popup.isVisible():
            self._update_pointer()
            return
        if captions is None or not self._pending:
            if self.live.isVisible():
                self.live.dismiss()
            return
        shown = [label.text() for label in getattr(self.live, "labels", [])]
        if not self.live.isVisible() or shown != list(captions):
            self.live.configure(captions)
        values = self._live_values(self._resolved_cursor(self._cursor))
        if values:
            # lengths show in the part's units, angles in degrees
            angles = (LIVE_STAGE_ANGLES.get((self.tool, len(self._pending)))
                      or LIVE_ANGLES.get(self.tool, ()))
            counts = LIVE_COUNTS.get(self.tool, ())
            self.live.track([int(v) if i in counts else
                             v if i in angles else unitlib.to_unit(v, self.units)
                             for i, v in enumerate(values)],
                            QtGui.QCursor.pos())

    def _on_click(self, u: float, v: float, modifiers) -> None:
        self._pointer = (u, v)
        if not self.active:
            return

        # While a value is being typed, a click on another dimension writes
        # its name into the box instead of doing whatever the current tool
        # would have done.  That is how one dimension comes to be expressed
        # in terms of another without anybody having to remember that the
        # one over there is called d4.
        if self.value_popup.isVisible():
            cid = self.pick_dimension(u, v)
            if cid is not None and self._insert_dimension_name(cid):
                return
            # or on one of another visible sketch's, so a new sketch can
            # take a size from an old one
            if self._insert_reference_name(u, v):
                return
        # the same while something is being drawn to a typed size, or a
        # dialog has a value box: the dimension clicked is the size
        elif self._dimension_into_box(u, v):
            return

        point = self._snap(u, v, modifiers)
        if self._pointer_shown() and self.live.any_locked():
            point = self._typed_point(point)
            self.live.dismiss()
        self._cursor = point
        if self.form is not None:
            eid, pid = self.pick(u, v)
            if self.form.clicked(point, eid, pid):
                return

        # a typed heads-up value wins over wherever the cursor happens to be
        if (self.live.isVisible() and self.live.any_locked()
                and self._pending and self._live_captions() is not None):
            self._commit_live()
            return

        handler = getattr(self, "_tool_" + self.tool, None)
        if handler is not None:
            before = self._change_signature()
            first = self._pending[0] if self._pending else None
            entities_before = set(self.sketch.entities)
            self.begin_change()
            handler(point, modifiers)
            self._made_since(entities_before)
            if self._change_signature() == before:
                self.discard_change()     # the click did not alter anything
            elif self.tool in LIVE_STAGES and first is not None:
                created = [e for e in self.sketch.entities
                           if e not in entities_before]
                if created:
                    self._dimension_created(self.tool, created, first,
                                            point, [])
                    self._touch()
            self._update_live()
            if self.form is not None and self.tool == "select":
                self.last_box_points = None
                self.form.selection_changed()

    def _dimension_into_box(self, u: float, v: float) -> bool:
        """Put a clicked dimension's name in the box waiting for a value."""
        drawing = self.live.isVisible() and bool(self._pending)
        if not drawing and self.form is None:
            return False
        cid = self.pick_dimension(u, v)
        c = self.sketch.constraints.get(cid) if cid is not None else None
        if c is not None:
            name, text = c.name, self._dimension_text(c)
            angle = c.kind == "angle"
        else:
            angle = False
            found = self._reference_at(u, v)
            if found is None:
                return False
            name, text = found
        if not name:
            return False
        if drawing:
            self.live.insert(name)
            self._render_preview()
        elif not self.form.clicked_dimension(name, angle):
            return False
        self.hint_changed.emit("%s is %s." % (name, text))
        return True

    def _change_signature(self):
        """Cheap fingerprint used to tell whether an action changed the sketch."""
        if self.sketch is None:
            return None
        return (len(self.sketch.points), len(self.sketch.entities),
                len(self.sketch.constraints), self.sketch._next_id,
                tuple(sorted((t.id, t.text, t.font, t.size, t.angle,
                              t.bold, t.italic)
                             for t in self.sketch.texts.values())),
                tuple(sorted(tuple(sorted(i.to_dict().items()))
                             for i in getattr(self.sketch, "images",
                                              {}).values())))

    def _press_hits(self, u: float, v: float) -> bool:
        """Whether a press here would grab something to drag."""
        if not self.active or self.sketch is None:
            return False
        if self.pick_dimension(u, v) is not None:
            return True
        eid, pid = self.pick(u, v)
        return (eid is not None or pid is not None
                or self.text_at(u, v) is not None
                or self.image_grip_at(u, v) is not None
                or self.image_at(u, v) is not None)

    def _on_drag_start(self, u: float, v: float) -> None:
        if not self.active or self.tool != "select":
            return
        # a picked picture's grips first: they sit on its corners, over
        # whatever is drawn there
        grip = self.image_grip_at(u, v)
        if grip is not None:
            self._start_image_drag(grip[0], grip[1], u, v)
            return
        dim = self.pick_dimension(u, v)
        if dim is not None:
            self._drag_before = self._drag_snapshot()
            self.begin_change()
            self._drag_dimension = dim
            return
        eid, pid = self.pick(u, v)
        self._drag_point = pid
        self._drag_offset = (0.0, 0.0)
        if pid is not None:
            self._drag_before = self._drag_snapshot()
            self.begin_change()
            return
        tid = self.text_at(u, v) if pid is None and eid is None else None
        if tid is not None:
            # a text drags by its anchor, keeping where it was taken hold of
            anchor = self.sketch.points[self.sketch.texts[tid].point]
            self._drag_before = self._drag_snapshot()
            self.begin_change()
            self._drag_point = anchor.id
            self._drag_offset = (u - anchor.x, v - anchor.y)
            return
        if pid is None and eid is None:
            # a picture is under the geometry, so it moves only when
            # nothing drawn on the sketch is where the drag began
            iid = self.image_at(u, v)
            if iid is not None:
                if iid not in self.selected_images:
                    self.selected_images = [iid]
                self._drag_point = None
                self._start_image_drag(iid, "move", u, v)
                return
            # nothing under the cursor, so the drag is a selection box
            self._box_start = (u, v)
            self._box_end = (u, v)

    def _on_drag_move(self, u: float, v: float) -> None:
        if not self.active:
            return
        if self._drag_image is not None:
            self._move_image_drag(u, v)
            return
        if self._box_start is not None:
            self._box_end = (u, v)
            self.status_changed.emit(
                "Crossing: everything the box touches"
                if self._box_crossing()
                else "Window: only what is completely inside")
            self._render_preview()
            return
        if self._drag_dimension is not None:
            c = self.sketch.constraints.get(self._drag_dimension)
            if c is not None:
                # the line slides square to what it measures, and the
                # value along the line, out past its ends too
                target = {"kind": c.kind, "points": list(c.points),
                          "entities": list(c.entities), "current": c.value}
                c.label_offset = self._dimension_offset(target, (u, v))
                c.label_along = self._dimension_along(target, (u, v))
                self.render()
            return
        if self._drag_point is not None and self.sketch is not None:
            scope = self.params.scope() if self.params else {}
            target = self._magnet_target(self._drag_point, (u, v))
            self._magnet = target[0] if target else None
            ox, oy = self._drag_offset
            anchor = target[1] if target else (u - ox, v - oy)
            self.sketch.solve(scope, anchors={self._drag_point: anchor})
            if self._magnet is not None:
                self.status_changed.emit(
                    "Release to make these two points coincident.")
            else:
                self.status_changed.emit(self._status_text())
            self.render()

    def _magnet_target(self, pid: int, cursor: Tuple[float, float]):
        """The point a dragged one has come close enough to snap onto.

        Returning its exact position rather than the cursor's is what makes
        the pull feel magnetic: the point stops following the mouse and sits
        on its target, so what you see before you let go is what you get.
        """
        s = self.sketch
        if s is None or not self.auto_constrain:
            return None
        point = s.points.get(pid)
        if point is None or point.origin:
            return None

        own = {pid} | s.unseen()[1]
        for entity in s.entities.values():
            if pid in entity.points:
                own.update(entity.points)

        tol = SNAP_PIXELS * self.viewport.pixel_scale()
        best, best_d = None, tol
        for other in s.points.values():
            if other.id in own:
                continue
            d = math.hypot(other.x - cursor[0], other.y - cursor[1])
            if d < best_d:
                best, best_d = other, d
        if best is None:
            # a model corner or edge middle, projected when it is let go
            for index, (kind, uv, _edge, _p, _source) in enumerate(
                    self._model_snap_points()):
                d = math.hypot(uv[0] - cursor[0], uv[1] - cursor[1])
                if d < best_d:
                    best, best_d = ("model", index), d
            if isinstance(best, tuple):
                return (best, self._model_snap_points()[best[1]][1])
            return None
        return (best.id, (best.x, best.y))

    # -- rubber-band selection ---------------------------------------------

    def _box_crossing(self) -> bool:
        """True for a right-to-left drag, which takes whatever it touches.

        Every CAD package agrees on this: drag left to right and you get a
        window that only takes what is wholly inside; drag right to left and
        you get a crossing box that takes anything it so much as clips.
        """
        if self._box_start is None or self._box_end is None:
            return False
        return self._box_end[0] < self._box_start[0]

    def _box_rect(self) -> Optional[Tuple[float, float, float, float]]:
        if self._box_start is None or self._box_end is None:
            return None
        x0, x1 = sorted((self._box_start[0], self._box_end[0]))
        y0, y1 = sorted((self._box_start[1], self._box_end[1]))
        return (x0, y0, x1, y1)

    @staticmethod
    def _inside(point, rect) -> bool:
        return (rect[0] <= point[0] <= rect[2]
                and rect[1] <= point[1] <= rect[3])

    @classmethod
    def _segment_hits(cls, a, b, rect) -> bool:
        """Does a segment touch an axis-aligned box? Liang-Barsky clipping.

        Testing only the sample points would miss a line that crosses the
        box with both ends outside it - which is exactly the line a crossing
        selection is usually after.
        """
        if cls._inside(a, rect) or cls._inside(b, rect):
            return True
        dx, dy = b[0] - a[0], b[1] - a[1]
        t0, t1 = 0.0, 1.0
        for delta, distance in ((-dx, a[0] - rect[0]), (dx, rect[2] - a[0]),
                                (-dy, a[1] - rect[1]), (dy, rect[3] - a[1])):
            if abs(delta) < 1e-12:
                if distance < 0:
                    return False
                continue
            t = distance / delta
            if delta < 0:
                if t > t1:
                    return False
                t0 = max(t0, t)
            else:
                if t < t0:
                    return False
                t1 = min(t1, t)
        return t0 <= t1

    def _entity_in_box(self, eid: int, rect, crossing: bool) -> bool:
        try:
            samples = self.sketch.entity_polyline(eid, 48)
        except (KeyError, IndexError):
            return False
        if len(samples) < 2:
            return bool(samples) and self._inside(samples[0], rect)
        if not crossing:
            return all(self._inside(s, rect) for s in samples)
        return any(self._segment_hits(samples[i], samples[i + 1], rect)
                   for i in range(len(samples) - 1))

    def _apply_box(self) -> None:
        """Turn the box that was just dragged out into a selection."""
        rect = self._box_rect()
        crossing = self._box_crossing()
        self._box_start = self._box_end = None
        self._hover_point = None
        self._hover_entity = None
        self._hover_badge = None
        self.selected_constraint = None
        self._badges = []
        self._magnet = None
        if rect is None or self.sketch is None:
            self._render_preview()
            return

        unseen, their_points = self.sketch.unseen()
        entities = [eid for eid in self.sketch.entities
                    if eid not in unseen
                    and self._entity_in_box(eid, rect, crossing)]
        taken = set()
        for eid in entities:
            taken.update(self.sketch.entities[eid].points)

        # A point that belongs to an entity already selected is part of that
        # entity, not a separate pick - otherwise a window over one whole
        # line would offer its own two ends to a coincident constraint.
        points = [pid for pid, point in self.sketch.points.items()
                  if pid not in taken and not point.origin
                  and pid not in their_points
                  and self._inside((point.x, point.y), rect)]

        # and the dimensions whose labels it takes in, so a box can pick
        # dimensions for Delete as it picks lines
        dims = []
        for c in self.sketch.constraints.values():
            if not c.is_dimension:
                continue
            where = self._dimension_label_at(c)
            if where is not None and self._inside(where, rect):
                dims.append(c.id)

        if self.form is not None:
            # a dialog's arrow gathers: a second box adds to the first
            inside = {pid for pid, p in self.sketch.points.items()
                      if pid not in their_points
                      and self._inside((p.x, p.y), rect)}
            before = self.last_box_points
            entities = list(dict.fromkeys(self.selected_entities + entities))
            points = list(dict.fromkeys(self.selected_points + points))
            dims = []
            self.last_box_points = inside | (before or set())
        self.selected_entities = entities
        self.selected_points = points
        self.selected_dimensions = dims
        self.render()
        if self.form is not None:
            self.form.selection_changed()
        self._check_pending_constraint()
        # after the render, which posts the degrees-of-freedom line and would
        # otherwise wipe this the instant it appeared
        found = []
        if entities:
            found.append("%d entit%s" % (len(entities),
                                         "y" if len(entities) == 1 else "ies"))
        if points:
            found.append("%d point(s)" % len(points))
        if dims:
            found.append("%d dimension%s" % (len(dims),
                                             "" if len(dims) == 1 else "s"))
        self.status_changed.emit(
            "%s selected." % ", ".join(found) if found
            else "Nothing in the box.")

    def _on_double_click(self, u: float, v: float) -> None:
        """Double-clicking a dimension reopens it for editing, and a text
        its text."""
        if not self.active:
            return
        cid = self.pick_dimension(u, v)
        if cid is None:
            tid = self.text_at(u, v)
            if tid is not None:
                self.edit_text(tid)
                return
            eid, pid = self.pick(u, v)
            iid = self.image_at(u, v) if eid is None and pid is None \
                else None
            if iid is not None:
                self.edit_image(iid)
            return
        c = self.sketch.constraints[cid]
        current = (unitlib.for_display(
            c.expression, self.units,
            unitlib.ANGLE if c.kind == "angle" else unitlib.LENGTH)
            if c.expression else self._shown(c.kind,
                                             self._dimension_value(c)))
        self._editing_dimension = cid
        self._ask_value(current,
                        lambda text, k=cid: self._edit_dimension(k, text),
                        caption="Edit %s" % (c.name or ""))

    def _edit_dimension(self, cid: int, text: str) -> None:
        c = self.sketch.constraints.get(cid)
        if c is None:
            return
        self.begin_change()
        before = (c.value, c.expression)
        text = text.strip()
        try:
            c.value, c.expression = self._typed(c.kind, text)
        except ExpressionError as exc:
            self._complain("That is not a valid value: %s" % exc)
            return
        self.settle(cid)
        if self.sketch.solve_message.startswith("over"):
            c.value, c.expression = before
            self.solve()
            self._complain("The sketch cannot satisfy that value.")
        self._touch()

    def _on_key(self, key: int, text: str) -> None:
        """Keystrokes during a drag go to the heads-up dimension fields."""
        if not self.active:
            return

        if key in (QtCore.Qt.Key_Return, QtCore.Qt.Key_Enter):
            if self._pointer_shown():
                if self.live.any_locked():
                    self._on_click(*self._cursor, QtCore.Qt.NoModifier)
            elif self.live.isVisible():
                self._commit_live()
            elif self.tool == "spline":
                self.finish_spline()
            return

        if not self.live.isVisible() and self.form is None \
                and self.tool in PICKERS and text.lower() in self.KEYS:
            self.start_constraint(self.KEYS[text.lower()])
            return

        if self._pointer_shown() and key not in (
                QtCore.Qt.Key_Tab, QtCore.Qt.Key_Backspace) \
                and not self.live.starts_a_value(text):
            return
        if self.live.isVisible() and self.live.type_key(key, text):
            self._render_preview()

    def _live_values(self, cursor) -> Optional[List[float]]:
        """Current dimensions of the shape being dragged out."""
        if not self._pending:
            return None
        start = self._pending[0]
        if self.tool == "rect":
            return [abs(cursor[0] - start[0]), abs(cursor[1] - start[1])]
        if self.tool == "circle":
            return [2.0 * math.dist(start, cursor)]
        if self.tool == "line":
            anchor = self._pending[-1]
            return [math.dist(anchor, cursor), _heading(anchor, cursor)]
        if self.tool == "polygon":
            return [self._polygon_sides(), 2.0 * math.dist(start, cursor)]
        if self.tool in LIVE_STAGES:
            return self._staged_values(cursor)
        if self.tool == "offset" and getattr(self, "_offset_chain", None):
            return [abs(self.sketch.offset_distance(self._offset_chain[0],
                                                    cursor))]
        return None

    def _staged_values(self, cursor) -> Optional[List[float]]:
        """What the click being made would set, for the heads-up fields."""
        p = self._pending
        stage = len(p)
        tool = self.tool
        if tool == "rect_centre" and stage == 1:
            return [2.0 * abs(cursor[0] - p[0][0]),
                    2.0 * abs(cursor[1] - p[0][1])]
        if stage == 1:
            reach = math.dist(p[0], cursor)
            if tool in ("rect3_centre", "slot_centre"):
                return [2.0 * reach]
            return [reach]                    # rect3, slots, arc radius
        if stage == 2:
            if tool == "arc":
                a0 = math.atan2(p[1][1] - p[0][1], p[1][0] - p[0][0])
                a1 = math.atan2(cursor[1] - p[0][1], cursor[0] - p[0][0])
                return [math.degrees(a1 - a0) % 360.0]
            if tool == "slot_centre":
                other = (2.0 * p[0][0] - p[1][0], 2.0 * p[0][1] - p[1][1])
                return [2.0 * _dist_point_segment(cursor, other, p[1])]
            if tool in ("slot", "slot_overall"):
                return [2.0 * _dist_point_segment(cursor, p[0], p[1])]
            across = abs(_side_of(p[0], p[1], cursor))
            return [2.0 * across if tool == "rect3_centre" else across]
        return None

    def _staged_point(self, cursor, locked, number) -> Optional[Tuple[float, float]]:
        """Where the click being made lands, once its size is typed."""
        p = self._pending
        stage = len(p)
        tool = self.tool
        if not locked or not any(locked):
            return None
        if tool == "rect_centre" and stage == 1:
            x, y = cursor
            c = p[0]
            if locked[0]:
                half = number(locked[0], 2.0 * abs(cursor[0] - c[0])) / 2.0
                x = c[0] + math.copysign(half, cursor[0] - c[0] or 1.0)
            if len(locked) > 1 and locked[1]:
                half = number(locked[1], 2.0 * abs(cursor[1] - c[1])) / 2.0
                y = c[1] + math.copysign(half, cursor[1] - c[1] or 1.0)
            return (x, y)
        if stage == 1 and locked[0]:
            reach = number(locked[0], math.dist(p[0], cursor))
            if tool in ("rect3_centre", "slot_centre"):
                reach /= 2.0
            ux, uy = _towards(p[0], cursor)
            return (p[0][0] + ux * reach, p[0][1] + uy * reach)
        if stage == 2 and locked[0]:
            if tool == "arc":
                radius = math.dist(p[0], p[1])
                a0 = math.atan2(p[1][1] - p[0][1], p[1][0] - p[0][0])
                sweep = math.radians(number(locked[0], 90.0, unitlib.ANGLE))
                return (p[0][0] + radius * math.cos(a0 + sweep),
                        p[0][1] + radius * math.sin(a0 + sweep))
            size = number(locked[0], 0.0)
            if tool == "slot_centre":
                a = (2.0 * p[0][0] - p[1][0], 2.0 * p[0][1] - p[1][1])
                b = p[1]
                reach = size / 2.0
            elif tool in ("slot", "slot_overall"):
                a, b = p[0], p[1]
                reach = size / 2.0
            elif tool == "rect3_centre":
                a, b = p[0], p[1]
                reach = size / 2.0
            else:
                a, b = p[0], p[1]
                reach = size
            dx, dy = b[0] - a[0], b[1] - a[1]
            length = math.hypot(dx, dy) or 1.0
            nx, ny = -dy / length, dx / length
            side = 1.0 if _side_of(a, b, cursor) >= 0 else -1.0
            mid = ((a[0] + b[0]) / 2.0, (a[1] + b[1]) / 2.0)
            if tool == "rect3_centre":
                mid = p[0]
            return (mid[0] + nx * reach * side, mid[1] + ny * reach * side)
        return None

    def _resolved_cursor(self, cursor) -> Tuple[float, float]:
        """Where the shape actually ends, once typed values take over."""
        if not self._pending or not self.live.any_locked():
            return cursor
        scope = self.scope()

        def number(text, fallback, kind=unitlib.LENGTH):
            try:
                return evaluate(unitlib.for_storage(text, self.units, kind),
                                scope)
            except (ExpressionError, TypeError):
                return fallback

        start = self._pending[0]
        locked = self.live.locked_values()
        if self.tool in LIVE_STAGES:
            return self._staged_point(cursor, locked, number) or cursor
        if self.tool == "rect":
            x, y = cursor
            if locked[0]:
                width = number(locked[0], abs(cursor[0] - start[0]))
                x = start[0] + math.copysign(width, cursor[0] - start[0] or 1.0)
            if len(locked) > 1 and locked[1]:
                height = number(locked[1], abs(cursor[1] - start[1]))
                y = start[1] + math.copysign(height, cursor[1] - start[1] or 1.0)
            return (x, y)
        if self.tool == "polygon" and len(locked) > 1 and locked[1]:
            # the size typed is across the corners; the cursor only says
            # which way the first corner points
            radius = number(locked[1], 2.0 * math.dist(start, cursor)) / 2.0
            ux, uy = _towards(start, cursor)
            return (start[0] + ux * radius, start[1] + uy * radius)
        if self.tool == "circle" and locked[0]:
            radius = number(locked[0], 2.0 * math.dist(start, cursor)) / 2.0
            ux, uy = _towards(start, cursor)
            return (start[0] + ux * radius, start[1] + uy * radius)
        typed_angle = locked[1] if len(locked) > 1 else None
        if self.tool == "line" and (locked[0] or typed_angle):
            # a typed angle fixes the direction and the line runs along it
            # as far as the cursor reaches; a typed length fixes how far
            anchor = self._pending[-1]
            dx, dy = cursor[0] - anchor[0], cursor[1] - anchor[1]
            reach = math.hypot(dx, dy)
            if typed_angle:
                angle = math.radians(number(typed_angle,
                                            _heading(anchor, cursor),
                                            unitlib.ANGLE))
                ux, uy = math.cos(angle), math.sin(angle)
                reach = max(0.0, dx * ux + dy * uy)
            else:
                ux, uy = (dx / reach, dy / reach) if reach > 1e-12 else (1.0, 0.0)
            if locked[0]:
                reach = number(locked[0], reach)
            return (anchor[0] + ux * reach, anchor[1] + uy * reach)
        return cursor

    def _commit_live(self) -> None:
        """Enter with heads-up values typed: build the shape and dimension it."""
        if not self._pending:
            return
        point = self._resolved_cursor(self._cursor)
        locked = self.live.locked_values()
        tool = self.tool
        start = self._pending[0]

        handler = getattr(self, "_tool_" + tool, None)
        if handler is None:
            return
        if tool in LIVE_STAGES:
            # what is typed at each click is kept until the shape is made,
            # when all of it becomes its dimensions
            stage = len(self._pending)
            typed = getattr(self, "_typed_stages", {})
            if stage == 1 or typed.get("start") != start:
                typed = {"start": start}
            typed[stage] = locked
            self._typed_stages = typed
        before_entities = set(self.sketch.entities)
        self.begin_change()
        handler(point, QtCore.Qt.NoModifier)
        created = [e for e in self.sketch.entities if e not in before_entities]
        if not created:
            self.discard_change()
            # one click of several: the next one gets its own fields
            self.live.dismiss()
            self._cursor = point
            self._update_live()
            self.render()
            return

        self._made_since(before_entities)
        self._dimension_created(tool, created, start, point, locked)
        self.live.dismiss()
        self._touch()
        self._bring_into_view(created)

    def _bring_into_view(self, created: List[int]) -> None:
        """The whole sketch fitted when what was made to a typed size runs
        out of the window; drawn by the pointer it never does."""
        s, view = self.sketch, self.viewport
        spots = [p for e in created if e in s.entities
                 for p in s.entity_polyline(e, 16)]
        if any(not (0 <= x <= view.width() and 0 <= y <= view.height())
               for x, y in (view.project(s.plane.to_3d(u, v))
                            for u, v in spots)):
            view.fit_all(animate=True)

    def _ordered_axis_points(self, a: int, b: int, axis: str) -> List[int]:
        """Order two points low-to-high along ``axis`` ('x' or 'y').

        ``distance_x`` and ``distance_y`` are signed (``p1 - p0 = value``),
        so positive typed widths/heights must point from the lesser coordinate
        to the greater one to keep the shape on the side the cursor chose.
        """
        pa, pb = self.sketch.points[a], self.sketch.points[b]
        if (pb.x < pa.x) if axis == "x" else (pb.y < pa.y):
            return [b, a]
        return [a, b]

    def _dimension_created(self, tool: str, created: List[int],
                           start, end, locked: List[Optional[str]]) -> None:
        """Turn typed heads-up values into real driving dimensions."""
        s = self.sketch
        if tool == "rect" and len(created) >= 4:
            bottom = s.entities[created[0]].points
            left = s.entities[created[3]].points
            if locked and locked[0]:
                self._add_dimension(
                    "distance_x",
                    self._ordered_axis_points(bottom[0], bottom[1], "x"), [],
                    abs(end[0] - start[0]), locked[0])
            if len(locked) > 1 and locked[1]:
                self._add_dimension(
                    "distance_y",
                    self._ordered_axis_points(left[1], left[0], "y"), [],
                    abs(end[1] - start[1]), locked[1])
        elif tool == "circle" and created:
            if locked and locked[0]:
                self._add_dimension("diameter", [], [created[0]],
                                    2.0 * math.dist(start, end), locked[0])
        elif tool in LIVE_STAGES and created:
            self._dimension_staged(tool, created, start, locked)
        elif tool == "polygon" and created and len(locked) > 1 and locked[1]:
            # the size typed is across the corners, which is the diameter
            # of the construction circle they sit on
            ring = next((e for e in created
                         if s.entities[e].kind == "circle"), None)
            if ring is not None:
                self._add_dimension("diameter", [], [ring],
                                    2.0 * math.dist(start, end), locked[1])
        elif tool == "offset" and created and locked and locked[0]:
            self._dimension_offset_made(locked[0])
        elif tool == "line" and created:
            pts = s.entities[created[0]].points
            if locked and locked[0]:
                self._add_dimension("distance", [pts[0], pts[1]], [],
                                    math.dist(start, end), locked[0])
            if len(locked) > 1 and locked[1]:
                self._dimension_line_angle(created[0], locked[1])

    def _dimension_staged(self, tool: str, created: List[int], start,
                          locked: List[Optional[str]]) -> None:
        """Dimension a shape made over several clicks, from what was typed."""
        s = self.sketch
        typed = dict(getattr(self, "_typed_stages", {}))
        self._typed_stages = {}
        if typed.get("start") != start:
            typed = {}           # left over from a shape that was abandoned
        if locked:
            final = max([k for k in typed if isinstance(k, int)] or [0])
            stages = LIVE_STAGES.get(tool, {})
            # the click that made it is the last stage the tool has
            typed[max(stages) if stages else final + 1] = locked

        def value(stage: int, index: int = 0) -> Optional[str]:
            got = typed.get(stage) or []
            return got[index] if len(got) > index and got[index] else None

        lines = [e for e in created if s.entities[e].kind == "line"
                 and not s.entities[e].construction]
        if tool == "rect_centre" and len(lines) >= 4:
            bottom = s.entities[lines[0]].points
            left = s.entities[lines[3]].points
            if value(1, 0):
                self._add_dimension(
                    "distance_x",
                    self._ordered_axis_points(bottom[0], bottom[1], "x"), [],
                    0.0, value(1, 0))
            if value(1, 1):
                self._add_dimension(
                    "distance_y",
                    self._ordered_axis_points(left[1], left[0], "y"), [],
                    0.0, value(1, 1))
        elif tool in ("rect3", "rect3_centre") and len(lines) >= 4:
            first = s.entities[lines[0]].points
            second = s.entities[lines[1]].points
            if value(1):
                self._add_dimension("distance", [first[0], first[1]], [],
                                    0.0, value(1))
            if value(2):
                self._add_dimension("distance", [second[0], second[1]], [],
                                    0.0, value(2))
        elif tool in ("slot", "slot_overall", "slot_centre"):
            caps = [e for e in created if s.entities[e].kind == "arc"]
            axis = next((e for e in created if s.entities[e].kind == "line"
                         and s.entities[e].construction), None)
            if value(2) and caps:
                self._add_dimension("diameter", [], [caps[0]], 0.0, value(2))
            if value(1) and axis is not None:
                ends = s.entities[axis].points
                text = value(1)
                if tool == "slot_overall":
                    # typed end to end; what holds it is the centres
                    a, b = s.points[ends[0]], s.points[ends[1]]
                    text = unitlib.fmt(unitlib.to_unit(
                        math.hypot(b.x - a.x, b.y - a.y), self.units))
                self._add_dimension("distance", [ends[0], ends[1]], [], 0.0,
                                    text)
        elif tool == "arc" and created and value(1):
            self._add_dimension("radius", [], [created[0]], 0.0, value(1))

    def _dimension_offset_made(self, text: str) -> None:
        """Put the typed gap on the first curve of an offset just made."""
        made = getattr(self, "_offset_made", None)
        if not made or self.sketch is None:
            return
        s = self.sketch
        source, copy = made["pairs"][0]
        d = made["d"]
        if s.entities[source].kind == "line":
            a, b = s.entities[source].points
            # held on the side it was made on: the measured side follows
            # the order the line's ends are given in
            ends = [a, b] if made["signs"][0] * d > 0 else [b, a]
            self._add_dimension("distance_pl",
                                [s.entities[copy].points[0]] + ends, [],
                                abs(d), text)
        else:
            inner, outer = ((source, copy)
                            if s.entities[copy].radius > s.entities[source].radius
                            else (copy, source))
            self._add_dimension("radial_gap", [], [inner, outer], abs(d), text)

    def _dimension_line_angle(self, eid: int, text: str) -> None:
        """Hold a just-drawn line at the angle typed for it.

        Measured from the sketch's horizontal.  A plain 0, 90, 180 or 270
        is already held by the horizontal or vertical constraint drawing it
        gave the line, so that is left to do the job.  Anything else drops
        that constraint, which drawing may have guessed from a line only a
        degree or two off square, before the angle goes on.
        """
        s = self.sketch
        unit_kind = unitlib.ANGLE
        plain = unitlib.plain_value(text, self.units, unit_kind)
        if plain is not None and abs((plain + 45.0) % 90.0 - 45.0) < 1e-9:
            return
        for cid, c in list(s.constraints.items()):
            if c.kind in ("horizontal", "vertical") and c.entities == [eid]:
                s.remove_constraint(cid)
        cid = self._add_dimension("angle", [], [eid],
                                  plain if plain is not None else 0.0, text)
        if cid is None:
            return
        # the label sits inside the angle, a little way out from the corner
        a, b = (s.points[pid] for pid in s.entities[eid].points)
        reach = 0.45 * math.hypot(b.x - a.x, b.y - a.y)
        half = math.radians(_heading((a.x, a.y), (b.x, b.y))) / 2.0
        s.constraints[cid].label_offset = (reach * math.cos(half),
                                           reach * math.sin(half))

    def _drag_snapshot(self):
        if self.sketch is None:
            return None
        return (
            {pid: (p.x, p.y) for pid, p in self.sketch.points.items()},
            {cid: (*c.label_offset, c.label_along)
             for cid, c in self.sketch.constraints.items()},
        )

    def _drag_moved(self, before) -> bool:
        if before is None or self.sketch is None:
            return True
        old_pts, old_dims = before
        if len(old_pts) != len(self.sketch.points) or len(old_dims) != len(self.sketch.constraints):
            return True
        for pid, (ox, oy) in old_pts.items():
            p = self.sketch.points.get(pid)
            if p is None or abs(p.x - ox) > 1e-6 or abs(p.y - oy) > 1e-6:
                return True
        for cid, (lx, ly, along) in old_dims.items():
            c = self.sketch.constraints.get(cid)
            if (c is None or abs(c.label_offset[0] - lx) > 1e-6
                    or abs(c.label_offset[1] - ly) > 1e-6
                    or abs(c.label_along - along) > 1e-6):
                return True
        return False

    def _on_drag_end(self) -> None:
        if self._drag_image is not None:
            self._drag_image = None
            self._touch()
            return
        if self._box_start is not None:
            self._apply_box()
            return
        if self._drag_point is not None:
            self._weld_dragged_point(self._drag_point)
        self._magnet = None
        if self._drag_point is not None or self._drag_dimension is not None:
            self._drag_point = None
            self._drag_dimension = None
            before = getattr(self, "_drag_before", None)
            self._drag_before = None
            if (getattr(self, "_change_open", False)
                    and not self._drag_moved(before)):
                self.discard_change()
                self.render()
            else:
                self._touch()

    def _weld_dragged_point(self, pid: int) -> None:
        """Dropping a point onto another point or edge attaches it there."""
        if not self.auto_constrain or self.sketch is None:
            return
        point = self.sketch.points.get(pid)
        if point is None or point.origin:
            return

        # a model corner or middle: its edge comes in now, and the point
        # is tied to it
        if isinstance(self._magnet, tuple) and self._magnet[0] == "model":
            target = self._take_model_snap(self._magnet[1])
            if target is not None:
                kind, oid, _where = target
                if kind == "point" and oid != pid:
                    self.sketch.add_constraint("coincident",
                                               points=[pid, oid])
                elif kind == "midpoint":
                    self.sketch.add_constraint("midpoint", points=[pid],
                                               entities=[oid])
            return

        # if it magnetised onto something while being dragged, that is the
        # one to mate it with - not whatever else happens to be near now
        if self._magnet is not None and self._magnet in self.sketch.points:
            self.sketch.add_constraint("coincident",
                                       points=[pid, self._magnet])
            return

        tol = SNAP_PIXELS * self.viewport.pixel_scale()

        unseen, their_points = self.sketch.unseen()
        own = {pid} | their_points
        for entity in self.sketch.entities.values():
            if pid in entity.points:
                own.update(entity.points)

        for other in self.sketch.points.values():
            if other.id in own:
                continue
            if math.hypot(other.x - point.x, other.y - point.y) < tol:
                self.sketch.add_constraint("coincident",
                                           points=[pid, other.id])
                return

        for eid, entity in self.sketch.entities.items():
            if pid in entity.points or eid in unseen:
                continue
            polyline = self.sketch.entity_polyline(eid, 48)
            for i in range(len(polyline) - 1):
                if _dist_point_segment((point.x, point.y), polyline[i],
                                       polyline[i + 1]) < tol:
                    self.sketch.add_constraint("point_on", points=[pid],
                                               entities=[eid])
                    return

    # ------------------------------------------------------------- tools

    # -- constraint glyphs ---------------------------------------------------

    def _made_since(self, before) -> None:
        """Remember the shape a click finished, to show what holds it.

        It stays shown until the next shape, another tool, or a click with
        the select tool anywhere but on one of its glyphs."""
        made = [e for e in self.sketch.entities if e not in before]
        if self.tool in ("trim", "extend", "split", "project"):
            made = []                   # pieces of what was there already
        clicked_away = self.tool == "select" and self._picked_badge is None \
            and self.selected_constraint is None
        if (made or clicked_away) and made != self._just_made:
            self._just_made = made
            self.render()

    def _badge_layout(self) -> List[Tuple[int, Tuple[float, float], str]]:
        """Where to draw a glyph for every constraint on the selection.

        Selecting a line and being told nothing about why it will not move is
        the single most confusing thing a sketcher can do.  These say what is
        holding it, and clicking one lets it go - without having to delete the
        line to be rid of a constraint that was never meant to be there.
        """
        s = self.sketch
        if s is None:
            return []
        scale = self.viewport.pixel_scale()
        step = BADGE_PIXELS * scale
        lift = BADGE_PIXELS * scale

        anchors: List[Tuple[Tuple[float, float], Tuple[float, float],
                            List[int]]] = []
        placed: set = set()

        def constraints_touching(entities=(), points=()) -> List[int]:
            out = []
            for cid, c in s.constraints.items():
                if c.is_dimension or cid in placed:
                    continue
                if (any(e in c.entities for e in entities)
                        or any(pt in c.points for pt in points)):
                    out.append(cid)
                    placed.add(cid)
            return out

        everything = getattr(self, "show_all_constraints", False)
        # a shape just drawn shows its own, as Inventor does, so a parallel
        # or a tangent it picked up on the way is seen and not found later.
        # Its corners say for themselves that they are joined.
        made = [e for e in self._just_made
                if e in s.entities and e not in self.selected_entities]
        if made and not everything:
            joined = {cid for cid, c in s.constraints.items()
                      if c.kind == "coincident"}
        else:
            joined = set()
        for eid in (list(s.entities) if everything
                    else list(self.selected_entities) + made):
            ent = s.entities.get(eid)
            if ent is None:
                continue
            # what holds a line includes what holds its ends: a coincident
            # at a corner is as much a reason the line will not move as the
            # horizontal on the line itself
            found = constraints_touching(entities=[eid], points=ent.points)
            if eid in made:
                found = [cid for cid in found if cid not in joined]
            if not found:
                continue
            mid, direction, normal = self._entity_frame(eid)
            anchors.append(((mid[0] + normal[0] * lift,
                             mid[1] + normal[1] * lift), direction, found))

        for pid in (list(s.points) if everything
                    else self.selected_points):
            point = s.points.get(pid)
            if point is None:
                continue
            found = constraints_touching(points=[pid])
            if not found:
                continue
            anchors.append(((point.x + lift * 0.7, point.y + lift * 0.7),
                            (1.0, 0.0), found))

        # those put on by hand, beside each thing they hold
        beside: Dict[Tuple[str, int], List[int]] = {}
        for cid in sorted(self._shown_constraints - placed):
            c = s.constraints.get(cid)
            if c is None:
                continue
            for eid in c.entities:
                if eid in s.entities:
                    beside.setdefault(("entity", eid), []).append(cid)
            if not c.entities:
                for pid in c.points[:1]:
                    if pid in s.points:
                        beside.setdefault(("point", pid), []).append(cid)
        for (what, i), found in beside.items():
            if what == "entity":
                mid, direction, normal = self._entity_frame(i)
                start = (mid[0] + normal[0] * lift, mid[1] + normal[1] * lift)
            else:
                direction = (1.0, 0.0)
                start = (s.points[i].x + lift * 0.7,
                         s.points[i].y + lift * 0.7)
            anchors.append((start, direction, found))

        out: List[Tuple[int, Tuple[float, float], str]] = []
        for start, direction, found in anchors:
            for i, cid in enumerate(found):
                kind = s.constraints[cid].kind
                out.append((cid,
                            (start[0] + direction[0] * step * i,
                             start[1] + direction[1] * step * i),
                            CONSTRAINT_BADGES.get(kind, "?")))
        return out

    def _entity_frame(self, eid: int):
        """An entity's middle, the way it runs, and the way out of it."""
        s = self.sketch
        ent = s.entities[eid]
        if ent.kind in ("circle", "arc"):
            centre = s.points[ent.points[0]]
            return ((centre.x, centre.y + ent.radius), (1.0, 0.0), (0.0, 1.0))
        try:
            polyline = s.entity_polyline(eid, 16)
        except (KeyError, IndexError):
            polyline = []
        if len(polyline) < 2:
            point = s.points[ent.points[0]]
            return ((point.x, point.y), (1.0, 0.0), (0.0, 1.0))
        a, b = polyline[0], polyline[-1]
        # a straight line tessellates to exactly two points, and the middle
        # index of those is the far end - which put the glyphs at the tip of
        # the line instead of halfway along it
        mid = (polyline[len(polyline) // 2] if len(polyline) > 2
               else ((a[0] + b[0]) / 2.0, (a[1] + b[1]) / 2.0))
        dx, dy = b[0] - a[0], b[1] - a[1]
        length = math.hypot(dx, dy) or 1.0
        direction = (dx / length, dy / length)
        return (mid, direction, (-direction[1], direction[0]))

    def pick_badge(self, u: float, v: float) -> Optional[int]:
        """The constraint glyph under the cursor, if any."""
        tol = BADGE_PICK_PIXELS * self.viewport.pixel_scale()
        best, best_d = None, tol
        for cid, position, _symbol in self._badges:
            d = math.hypot(position[0] - u, position[1] - v)
            if d < best_d:
                best, best_d = cid, d
        return best

    def select_constraint(self, cid: Optional[int]) -> None:
        """Pick one constraint or dimension, as a click on it would."""
        if self.sketch is None or (cid is not None
                                   and cid not in self.sketch.constraints):
            return
        self.selected_constraint = cid
        self.render()

    def set_linear_diameter(self, cids, on: bool) -> None:
        """Point to centre line dimensions read as diameters, or back to
        distances. The geometry stays put: the value doubles or halves
        with the meaning, so nothing moves."""
        s = self.sketch
        if s is None:
            return
        changed = [s.constraints[c] for c in cids
                   if c in s.constraints and s.constraints[c].kind
                   == "distance_pl" and s.constraints[c].linear_diameter
                   != on]
        if not changed:
            return
        self.begin_change()
        for c in changed:
            c.linear_diameter = on
            if not c.expression:
                c.value = c.value * 2.0 if on else c.value / 2.0
            else:
                c.expression = ("(%s) * 2" % c.expression if on
                                else "(%s) / 2" % c.expression)
        self._touch()
        self.status_changed.emit(
            "%d dimension%s read as %s." % (
                len(changed), "" if len(changed) == 1 else "s",
                "diameters about the centre line" if on else "distances"))

    def set_driven(self, cid: int, driven: bool) -> bool:
        """Make a dimension driven, reading the sketch, or driving again.

        A driven dimension holds nothing: the geometry moves freely and the
        value in brackets follows it.  Made driving again it holds what it
        measures at that moment, or its own expression if it has one, so
        nothing jumps; if that would over-constrain the sketch it stays
        driven and says why.
        """
        s = self.sketch
        c = s.constraints.get(cid) if s is not None else None
        if c is None or not c.is_dimension or (not c.driving) == driven:
            return False
        self.begin_change()
        if driven:
            c.driving = False
            self._touch()
            self.status_changed.emit(
                "%s is driven now: it follows the sketch."
                % (c.name or "The dimension"))
            return True
        if not c.expression:
            c.value = self._dimension_value(c)
        c.driving = True
        self.solve()
        if self.sketch.solve_message.startswith("over"):
            c.driving = False
            self.solve()
            self.discard_change()
            self._complain("That dimension would over-constrain the sketch, "
                           "so it stays driven.")
            return False
        self._touch()
        return True

    def conflict_fix(self):
        """What one click would do about a conflict: ``(cid, "driven")``
        for the newest conflicting dimension, else ``(cid, "delete")`` for
        the newest conflicting constraint; None with nothing in conflict.
        The newest, since that is nearly always the one just added."""
        s = self.sketch
        if s is None or not s.conflicting:
            return None
        found = [cid for cid in s.conflicting if cid in s.constraints]
        if not found:
            return None
        dims = [cid for cid in found if s.constraints[cid].is_dimension
                and s.constraints[cid].driving]
        if dims:
            return max(dims), "driven"
        return max(found), "delete"

    def conflict_fix_text(self) -> str:
        fix = self.conflict_fix()
        if fix is None:
            return ""
        c = self.sketch.constraints[fix[0]]
        if fix[1] == "driven":
            return "Make %s driven" % (c.name or "the dimension")
        return "Remove the %s constraint" % c.kind.replace("_", " ")

    def fix_conflict(self) -> bool:
        """Do the one-click fix; True when the sketch no longer conflicts."""
        fix = self.conflict_fix()
        if fix is None:
            return False
        cid, how = fix
        if how == "driven":
            self.set_driven(cid, True)
        else:
            self.delete_constraint(cid)
        self.solve()
        return not self.sketch.conflicting

    def adjacent_spline_pair(self) -> Optional[Tuple[int, int]]:
        """When exactly 2 adjacent vertices of a spline are selected, return
        ``(spline_eid, first_index)`` so a new vertex can be inserted halfway
        between them."""
        if self.sketch is None or len(self.selected_points) != 2:
            return None
        pair = set(self.selected_points)
        for eid, ent in self.sketch.entities.items():
            if ent.kind != "spline" or len(ent.points) < 2:
                continue
            for i in range(len(ent.points) - 1):
                if {ent.points[i], ent.points[i + 1]} == pair:
                    return (eid, i)
        return None

    def insert_spline_vertex(
        self, eid: int, uv: Optional[Tuple[float, float]] = None,
        after_index: Optional[int] = None,
    ) -> Optional[int]:
        """Insert a fit vertex on spline ``eid`` with full undo/redo support."""
        if not self.active or self.sketch is None:
            return None
        self.begin_change()
        pid = self.sketch.insert_spline_vertex(
            eid, position=uv, after_index=after_index)
        if pid is None:
            self.discard_change()
            return None
        self.selected_entities = []
        self.selected_points = [pid]
        self._touch()
        return pid

    def delete_spline_vertex(self, eid: int, pid: int) -> bool:
        """Delete one fit vertex from spline ``eid`` with undo/redo support."""
        if not self.active or self.sketch is None:
            return False
        if not self.sketch.can_remove_spline_vertex(eid, pid):
            return False
        self.begin_change()
        if not self.sketch.remove_spline_vertex(eid, pid):
            self.discard_change()
            return False
        self.selected_points = [p for p in self.selected_points if p != pid]
        self._touch()
        return True

    def delete_constraint(self, cid: int) -> bool:
        """Drop one constraint, leaving the geometry it held alone."""
        if self.sketch is None or cid not in self.sketch.constraints:
            return False
        kind = self.sketch.constraints[cid].kind
        self.begin_change()
        self.sketch.remove_constraint(cid)
        if cid in self.selected_dimensions:
            self.selected_dimensions.remove(cid)
        if self._picked_badge == cid:
            self._picked_badge = None
        self._hover_badge = None
        self._touch()
        self.status_changed.emit("Removed the %s constraint." % kind)
        return True

    def _tool_select(self, point, modifiers) -> None:
        u, v = point
        if self.pick_badge(u, v) is None and self.pick_dimension(u, v) is None \
                and self.pick(u, v) == (None, None):
            tid = self.text_at(u, v)
            if tid is not None:
                ctrl = bool(modifiers & QtCore.Qt.ControlModifier)
                if ctrl:
                    if tid in self.selected_texts:
                        self.selected_texts.remove(tid)
                    else:
                        self.selected_texts.append(tid)
                else:
                    self.selected_texts = ([] if self.selected_texts == [tid]
                                           else [tid])
                    self.selected_entities = []
                    self.selected_points = []
                    self.selected_dimensions = []
                self.render()
                if self.selected_texts:
                    self.status_changed.emit(
                        "Text selected - double-click to edit it, Delete to "
                        "remove it.")
                return
            iid = self.image_at(u, v)
            if iid is not None:
                if bool(modifiers & QtCore.Qt.ControlModifier):
                    if iid in self.selected_images:
                        self.selected_images.remove(iid)
                    else:
                        self.selected_images.append(iid)
                else:
                    self.selected_images = ([] if self.selected_images == [iid]
                                            else [iid])
                self.render()
                if self.selected_images:
                    self.status_changed.emit(self.IMAGE_HINT)
                return
        # a glyph sits on top of the geometry it belongs to, so it gets the
        # click first - otherwise it could never be hit
        badge = self.pick_badge(u, v)
        if badge is not None:
            self.selected_constraint = (None if self.selected_constraint == badge
                                        else badge)
            self.render()
            if self.selected_constraint is not None:
                self.status_changed.emit(
                    "%s constraint selected - press Delete to remove it."
                    % self.sketch.constraints[badge].kind.replace(
                        "_", " ").title())
            return

        # a dimension is a constraint too, and its label is the only part of
        # it there is to click
        ctrl = bool(modifiers & (QtCore.Qt.ControlModifier
                                 | QtCore.Qt.ShiftModifier))
        dim = self.pick_dimension(u, v)
        if dim is not None:
            self._picked_badge = None
            if ctrl:
                # Ctrl builds up a pick of several, as it does with lines
                if dim in self.selected_dimensions:
                    self.selected_dimensions.remove(dim)
                else:
                    self.selected_dimensions.append(dim)
            else:
                # a plain click is a fresh pick, the dimension alone, so
                # Delete is plainly about it and not the lines picked before
                self.selected_dimensions = (
                    [] if self.selected_dimensions == [dim] else [dim])
                self.selected_entities = []
                self.selected_points = []
                self._midpoint_picks = set()
            self.render()
            picked = len(self.selected_dimensions)
            if picked == 1:
                c = self.sketch.constraints[self.selected_dimensions[0]]
                self.status_changed.emit(
                    "%s selected - press Delete to remove it."
                    % (c.name or self.DIMENSION_CAPTIONS.get(c.kind,
                                                             "Dimension")))
            elif picked:
                self.status_changed.emit(
                    "%d dimensions selected - press Delete to remove them."
                    % picked)
            return
        if not ctrl:
            self.selected_constraint = None

        eid, pid = self._pick_cycling(u, v)
        # while a constraint is waiting for its geometry, each click adds -
        # holding Ctrl to build up a selection would be busywork
        additive = (ctrl or self._pending_constraint is not None
                    or self.form is not None)
        if not additive:
            self.selected_entities = []
            self.selected_points = []
            self._midpoint_picks = set()
        elif self._pending_constraint is not None \
                and pid is None and eid is None:
            # beside everything: the next pick starts another set
            self.clear_selection()
            return
        if pid is not None:
            if pid in self.selected_points:
                self.selected_points.remove(pid)
            else:
                self.selected_points.append(pid)
        elif eid is not None:
            if eid in self.selected_entities:
                self.selected_entities.remove(eid)
                self._midpoint_picks.discard(eid)
            else:
                self.selected_entities.append(eid)
                if self._picked_midpoint(eid, u, v):
                    self._midpoint_picks.add(eid)
        self.render()
        self._check_pending_constraint()

    def _tool_line(self, point, modifiers) -> None:
        if not self._pending:
            self._pending = [point]
            self._start_target = self._snap_target(*point)
            return
        start = self._pending[-1]
        if math.dist(start, point) < 1e-7:
            return
        end_target = self._snap_target(*point)
        eid = self.sketch.add_line(start, point)
        if _auto_hv():
            self.sketch.auto_constrain_new([eid], AXIS_SNAP_DEG)
        ends = [(self._endpoint_of(eid, start), self._start_target),
                (self._endpoint_of(eid, point), end_target)]
        # the top of a circle last: what the other end is tied to may
        # already hold it plumb with the centre
        ends.sort(key=lambda end: bool(end[1]) and end[1][0] == "quadrant")
        for pid, target in ends:
            self._attach(pid, target)
        self._pending = [point]
        self._start_target = end_target
        self._touch()

    def _tool_rect(self, point, modifiers) -> None:
        if not self._pending:
            self._pending = [point]
            self._start_target = self._snap_target(*point)
            return
        p1 = self._pending[0]
        if abs(p1[0] - point[0]) < 1e-7 or abs(p1[1] - point[1]) < 1e-7:
            return
        end_target = self._snap_target(*point)
        ids = self.sketch.add_rectangle(p1, point)
        if ids:
            self._attach(self._endpoint_of(ids[0], p1), self._start_target)
            self._attach(self._endpoint_of(ids[1], point), end_target)
        self._pending = []
        self._start_target = None
        self._touch()

    def _tool_circle(self, point, modifiers) -> None:
        if not self._pending:
            self._pending = [point]
            self._start_target = self._snap_target(*point)
            return
        centre = self._pending[0]
        radius = math.dist(centre, point)
        if radius < 1e-7:
            return
        eid = self.sketch.add_circle(centre, radius)
        self._attach(self.sketch.entities[eid].points[0], self._start_target)
        self._pending = []
        self._start_target = None
        self._touch()

    def _tool_ellipse(self, point, modifiers) -> None:
        """Inventor's: the centre, the end of one axis, then how far the
        other reaches, read off the third click square to the first."""
        self._pending.append(point)
        if len(self._pending) < 3:
            if len(self._pending) == 1:
                self._start_target = self._snap_target(*point)
            return
        centre, end, third = self._pending[:3]
        minor = self._ellipse_minor(centre, end, third)
        self._pending = []
        if math.dist(centre, end) < 1e-7 or minor < 1e-7:
            return
        eid = self.sketch.add_ellipse(centre, end, minor)
        self._attach(self.sketch.entities[eid].points[0], self._start_target)
        self._start_target = None
        self._touch()

    @staticmethod
    def _ellipse_minor(centre, end, point) -> float:
        a = math.dist(centre, end)
        if a < 1e-12:
            return 0.0
        ux, uy = (end[0] - centre[0]) / a, (end[1] - centre[1]) / a
        return abs(-(point[0] - centre[0]) * uy + (point[1] - centre[1]) * ux)

    def _preview_ellipse(self, centre, end, minor, colour) -> None:
        a = math.dist(centre, end)
        if a < 1e-9:
            return
        turn = math.atan2(end[1] - centre[1], end[0] - centre[0])
        ct, st = math.cos(turn), math.sin(turn)
        pts = []
        for i in range(73):
            w = 2 * math.pi * i / 72
            u, v = a * math.cos(w), minor * math.sin(w)
            pts.append((centre[0] + u * ct - v * st,
                        centre[1] + u * st + v * ct))
        for p, q in zip(pts, pts[1:]):
            self.viewport.draw_edge(self._to3d(p), self._to3d(q), colour,
                                    1.6, preview=True)

    def _tool_arc(self, point, modifiers) -> None:
        self._pending.append(point)
        if len(self._pending) < 3:
            return
        centre, start, end = self._pending[:3]
        radius = math.dist(centre, start)
        if radius < 1e-7:
            self._pending = []
            return
        a0 = math.atan2(start[1] - centre[1], start[0] - centre[0])
        a1 = math.atan2(end[1] - centre[1], end[0] - centre[0])
        self.sketch.add_arc(centre, radius, a0, a1)
        self._pending = []
        self._touch()

    # -- Inventor's other circles and arcs (#454) ---------------------------

    def _tool_circle_3pt(self, point, modifiers) -> None:
        self._pending.append(point)
        if len(self._pending) < 3:
            return
        a, b, c = self._pending[:3]
        self._pending = []
        found = _circle_through(a, b, c)
        if found is None:
            self.status_changed.emit("Circle: those three points are in a "
                                     "straight line.")
            return
        self.sketch.add_circle(found[0], found[1])
        self._touch()

    def _tool_circle_2pt(self, point, modifiers) -> None:
        self._pending.append(point)
        if len(self._pending) < 2:
            return
        a, b = self._pending[:2]
        self._pending = []
        if math.dist(a, b) < 1e-7:
            return
        self.sketch.add_circle(((a[0] + b[0]) / 2.0, (a[1] + b[1]) / 2.0),
                               math.dist(a, b) / 2.0)
        self._touch()

    def _picked_line(self, point) -> Optional[int]:
        eid, _pid = self.pick(*point)
        if eid is None or self.sketch.entities[eid].kind != "line":
            self.status_changed.emit("Click a line.")
            return None
        return eid

    def _line_form(self, eid: int):
        """A line as a unit normal and offset, n . x = d, and its ends."""
        a, b = (self.sketch.points[p] for p in self.sketch.entities[eid].points)
        dx, dy = b.x - a.x, b.y - a.y
        length = math.hypot(dx, dy) or 1.0
        n = (-dy / length, dx / length)
        return n, n[0] * a.x + n[1] * a.y, (a.x, a.y), (b.x, b.y)

    def _tool_circle_tangent(self, point, modifiers) -> None:
        eid = self._picked_line(point)
        if eid is None or any(e == eid for e, _p in self._pending):
            return
        self._pending.append((eid, point))
        if len(self._pending) < 3:
            return
        picks = self._pending[:3]
        self._pending = []
        forms = [self._line_form(e) for e, _p in picks]
        best = None
        import numpy as np
        for s2 in (1.0, -1.0):
            for s3 in (1.0, -1.0):
                signs = (1.0, s2, s3)
                m = np.array([[sg * f[0][0], sg * f[0][1], -1.0]
                              for sg, f in zip(signs, forms)])
                rhs = np.array([sg * f[1] for sg, f in zip(signs, forms)])
                try:
                    cx, cy, r = np.linalg.solve(m, rhs)
                except np.linalg.LinAlgError:
                    continue
                r = abs(r)
                if r < 1e-7:
                    continue
                # the circle whose touching points lie nearest the clicks
                score = 0.0
                for (n, d, _a, _b), (_e, click) in zip(forms, picks):
                    off = n[0] * cx + n[1] * cy - d
                    foot = (cx - n[0] * off, cy - n[1] * off)
                    score += math.dist(foot, click)
                if best is None or score < best[0]:
                    best = (score, (cx, cy), r)
        if best is None:
            self.status_changed.emit("Tangent Circle: no circle touches "
                                     "those three lines.")
            return
        cid = self.sketch.add_circle(best[1], best[2])
        for e, _p in picks:
            self.sketch.add_constraint("tangent", entities=[cid, e])
        self._touch()

    def _tool_circle_ttr(self, point, modifiers) -> None:
        eid = self._picked_line(point)
        if eid is None or any(e == eid for e, _p in self._pending):
            return
        self._pending.append((eid, point))
        if len(self._pending) < 2:
            return
        (e1, p1), (e2, p2) = self._pending[:2]
        self._pending = []
        radius, ok = QtWidgets.QInputDialog.getDouble(
            self.viewport, "Circle, tangent tangent radius", "Radius:",
            5.0, 0.001, 1e6, 3)
        if not ok:
            return
        (n1, d1, _a1, _b1), (n2, d2, _a2, _b2) = (self._line_form(e1),
                                                  self._line_form(e2))
        # the centre is the radius off each line, on the side of each that
        # faces where the other line was clicked
        s1 = 1.0 if n1[0] * p2[0] + n1[1] * p2[1] - d1 >= 0 else -1.0
        s2 = 1.0 if n2[0] * p1[0] + n2[1] * p1[1] - d2 >= 0 else -1.0
        det = n1[0] * n2[1] - n1[1] * n2[0]
        if abs(det) < 1e-9:
            self.status_changed.emit("Circle: those lines are parallel.")
            return
        r1, r2 = d1 + s1 * radius, d2 + s2 * radius
        cx = (r1 * n2[1] - r2 * n1[1]) / det
        cy = (n1[0] * r2 - n2[0] * r1) / det
        cid = self.sketch.add_circle((cx, cy), radius)
        for e in (e1, e2):
            self.sketch.add_constraint("tangent", entities=[cid, e])
        self.sketch.add_constraint("radius", entities=[cid], value=radius)
        self._touch()

    def _tool_arc_3pt(self, point, modifiers) -> None:
        self._pending.append(point)
        if len(self._pending) < 3:
            return
        start, end, through = self._pending[:3]
        self._pending = []
        found = _circle_through(start, through, end)
        if found is None:
            self.status_changed.emit("Arc: those three points are in a "
                                     "straight line.")
            return
        centre, radius = found
        a0 = math.atan2(start[1] - centre[1], start[0] - centre[0])
        a1 = math.atan2(end[1] - centre[1], end[0] - centre[0])
        at = math.atan2(through[1] - centre[1], through[0] - centre[0])
        # anticlockwise from a0 to a1 must pass the third point; else the
        # arc runs the other way round
        if (at - a0) % (2 * math.pi) > (a1 - a0) % (2 * math.pi):
            a0, a1 = a1, a0
        self.sketch.add_arc(centre, radius, a0, a1)
        self._touch()

    def _tangent_start(self, point):
        """The end of a line or arc clicked, and the way it runs out of
        it there: (point id, (x, y), unit direction)."""
        tol = PICK_PIXELS * self.viewport.pixel_scale()
        s = self.sketch
        for eid, ent in s.entities.items():
            if ent.kind not in ("line", "arc"):
                continue
            ends = ent.points[:2] if ent.kind == "line" else ent.points[1:3]
            for pid in ends:
                q = s.points[pid]
                if math.hypot(q.x - point[0], q.y - point[1]) > tol:
                    continue
                if ent.kind == "line":
                    other = s.points[ent.points[1] if pid == ent.points[0]
                                     else ent.points[0]]
                    d = (q.x - other.x, q.y - other.y)
                else:
                    c = s.points[ent.points[0]]
                    rx, ry = q.x - c.x, q.y - c.y
                    # an arc runs anticlockwise from its start to its end
                    d = (-ry, rx) if pid == ent.points[2] else (ry, -rx)
                n = math.hypot(*d) or 1.0
                return pid, eid, (q.x, q.y), (d[0] / n, d[1] / n)
        return None

    def _tool_arc_tangent(self, point, modifiers) -> None:
        if not self._pending:
            found = self._tangent_start(point)
            if found is None:
                self.status_changed.emit("Tangent Arc: click the end of a "
                                         "line or an arc.")
                return
            self._pending = [found]
            return
        pid, eid, start, t = self._pending[0]
        self._pending = []
        arc = self._tangent_arc(start, t, point)
        if arc is None:
            return
        centre, radius, a0, a1, from_start = arc
        aid = self.sketch.add_arc(centre, radius, a0, a1)
        ends = self.sketch.entities[aid].points
        joint = ends[1] if from_start else ends[2]
        self.sketch.add_constraint("coincident", points=[joint, pid])
        self.sketch.add_constraint("tangent", entities=[aid, eid])
        self._touch()

    @staticmethod
    def _tangent_arc(start, t, end):
        """The arc leaving ``start`` along ``t`` and ending at ``end``:
        (centre, radius, start angle, end angle, whether it starts at
        ``start``), or None for an end straight ahead."""
        ex, ey = end[0] - start[0], end[1] - start[1]
        n = (-t[1], t[0])
        along = n[0] * ex + n[1] * ey
        if abs(along) < 1e-9:
            return None
        r = (ex * ex + ey * ey) / (2.0 * along)
        centre = (start[0] + n[0] * r, start[1] + n[1] * r)
        a_s = math.atan2(start[1] - centre[1], start[0] - centre[0])
        a_e = math.atan2(end[1] - centre[1], end[0] - centre[0])
        # turning left (centre on the left) runs anticlockwise from start
        if r > 0:
            return centre, abs(r), a_s, a_e, True
        return centre, abs(r), a_e, a_s, False

    def _tool_polygon(self, point, modifiers) -> None:
        if not self._pending:
            self._pending = [point]
            return
        centre = self._pending[0]
        radius = math.dist(centre, point)
        if radius < 1e-7:
            return
        rotation = math.atan2(point[1] - centre[1], point[0] - centre[0])
        sides = self._polygon_sides()
        # the next polygon starts from the count this one was given
        self.polygon_sides = sides
        radius, rotation = self._polygon_corner(radius, rotation, sides)
        self.sketch.add_polygon(centre, radius, sides, rotation)
        self._pending = []
        self._touch()

    def _polygon_corner(self, reach: float, turn: float, sides: int):
        """(corner radius, turn) of a polygon whose click was a corner, or
        the middle of a side when it is Circumscribed."""
        if not self.polygon_flats:
            return reach, turn
        half = math.pi / sides
        return reach / math.cos(half), turn + half

    def _polygon_sides(self) -> int:
        """The sides typed into the heads-up box, or the last count used."""
        lo, hi = POLYGON_SIDES
        locked = (self.live.locked_values()
                  if self.tool == "polygon" and self.live.isVisible() else [])
        if locked and locked[0]:
            try:
                return max(lo, min(hi, int(round(evaluate(
                    locked[0], self.scope())))))
            except (ExpressionError, TypeError, ValueError):
                pass
        return max(lo, min(hi, int(self.polygon_sides)))

    def _tool_slot(self, point, modifiers) -> None:
        self._pending.append(point)
        if len(self._pending) < 3:
            return
        p1, p2, edge = self._pending[:3]
        width = 2.0 * _dist_point_segment(edge, p1, p2)
        if width < 1e-6:
            self._pending = []
            return
        self._made_slot(self.sketch.add_slot(p1, p2, width))
        self._pending = []
        self._touch()

    def _made_slot(self, ids, target=None) -> None:
        """Finish a straight slot the way Inventor does.

        Drawn nearly level or upright it is held so, through its centre
        line, as a line drawn that way is; and a slot drawn from its middle
        has that middle tied to whatever was clicked, the origin say, so a
        length and a width are all it needs.
        """
        if not ids:
            return
        s = self.sketch
        axis = [e for e in ids if e in s.entities and s.entities[e].construction]
        if _auto_hv():
            s.auto_constrain_new(axis, AXIS_SNAP_DEG)
        if target is not None:
            self._attach(s.slot_middle(ids), target)

    # -- rectangle variants ------------------------------------------------

    @staticmethod
    def _rect_corners(a, b, through) -> list:
        """Four corners from one edge and a point setting the width."""
        dx, dy = b[0] - a[0], b[1] - a[1]
        length = math.hypot(dx, dy)
        if length < 1e-7:
            return []
        ux, uy = dx / length, dy / length
        nx, ny = -uy, ux
        width = (through[0] - a[0]) * nx + (through[1] - a[1]) * ny
        if abs(width) < 1e-7:
            return []
        return [a, b, (b[0] + nx * width, b[1] + ny * width),
                (a[0] + nx * width, a[1] + ny * width)]

    def _tool_rect3(self, point, modifiers) -> None:
        self._pending.append(point)
        if len(self._pending) < 3:
            return
        corners = self._rect_corners(*self._pending[:3])
        self._pending = []
        if corners:
            self.sketch.add_quad(corners)
            self._touch()

    def _tool_rect_centre(self, point, modifiers) -> None:
        if not self._pending:
            self._pending = [point]
            self._start_target = self._snap_target(*point)
            return
        centre = self._pending[0]
        half = (point[0] - centre[0], point[1] - centre[1])
        target = self._start_target
        self._pending = []
        self._start_target = None
        if abs(half[0]) < 1e-7 or abs(half[1]) < 1e-7:
            return
        ids = self.sketch.add_rectangle(
            (centre[0] - half[0], centre[1] - half[1]),
            (centre[0] + half[0], centre[1] + half[1]))
        # held at its centre, which is tied to whatever was clicked there
        self._attach(self.sketch.add_centre_mark(ids), target)
        self._touch()

    def _tool_rect3_centre(self, point, modifiers) -> None:
        self._pending.append(point)
        if len(self._pending) == 1:
            self._start_target = self._snap_target(*point)
        if len(self._pending) < 3:
            return
        centre, edge, through = self._pending[:3]
        target = self._start_target
        self._start_target = None
        self._pending = []
        dx, dy = edge[0] - centre[0], edge[1] - centre[1]
        half = math.hypot(dx, dy)
        if half < 1e-7:
            return
        ux, uy = dx / half, dy / half
        nx, ny = -uy, ux
        wide = abs((through[0] - centre[0]) * nx + (through[1] - centre[1]) * ny)
        if wide < 1e-7:
            return
        corners = [
            (centre[0] - ux * half - nx * wide, centre[1] - uy * half - ny * wide),
            (centre[0] + ux * half - nx * wide, centre[1] + uy * half - ny * wide),
            (centre[0] + ux * half + nx * wide, centre[1] + uy * half + ny * wide),
            (centre[0] - ux * half + nx * wide, centre[1] - uy * half + ny * wide),
        ]
        ids = self.sketch.add_quad(corners)
        self._attach(self.sketch.add_centre_mark(ids), target)
        self._touch()

    # -- slot variants -------------------------------------------------------

    def _tool_slot_overall(self, point, modifiers) -> None:
        """Both clicks are the outer ends, so the width shortens the centres."""
        self._pending.append(point)
        if len(self._pending) < 3:
            return
        p1, p2, edge = self._pending[:3]
        self._pending = []
        width = 2.0 * _dist_point_segment(edge, p1, p2)
        length = math.dist(p1, p2)
        if width < 1e-6 or length <= width:
            self.status_changed.emit(
                "Slot: the overall length has to be longer than the width.")
            return
        r = width / 2.0
        ux, uy = (p2[0] - p1[0]) / length, (p2[1] - p1[1]) / length
        self._made_slot(self.sketch.add_slot(
            (p1[0] + ux * r, p1[1] + uy * r),
            (p2[0] - ux * r, p2[1] - uy * r), width))
        self._touch()

    def _tool_slot_centre(self, point, modifiers) -> None:
        """First click is the middle of the slot, second is one end centre."""
        self._pending.append(point)
        if len(self._pending) == 1:
            self._start_target = self._snap_target(*point)
        if len(self._pending) < 3:
            return
        centre, end, edge = self._pending[:3]
        target = self._start_target
        self._start_target = None
        self._pending = []
        other = (2.0 * centre[0] - end[0], 2.0 * centre[1] - end[1])
        width = 2.0 * _dist_point_segment(edge, other, end)
        if width < 1e-6 or math.dist(other, end) < 1e-6:
            return
        self._made_slot(self.sketch.add_slot(other, end, width), target)
        self._touch()

    def _tool_slot_arc3(self, point, modifiers) -> None:
        self._pending.append(point)
        if len(self._pending) < 4:
            return
        start, end, through, edge = self._pending[:4]
        self._pending = []
        self._build_arc_slot(_circle_through(start, through, end), start, end,
                             edge)

    def _tool_slot_arc_centre(self, point, modifiers) -> None:
        self._pending.append(point)
        if len(self._pending) < 4:
            return
        centre, start, end, edge = self._pending[:4]
        self._pending = []
        radius = math.dist(centre, start)
        if radius < 1e-7:
            return
        self._build_arc_slot((centre, radius), start, end, edge)

    def _build_arc_slot(self, circle, start, end, edge) -> None:
        if circle is None:
            self.status_changed.emit(
                "Slot: those three points are in a straight line, so there "
                "is no arc through them.")
            return
        centre, radius = circle
        width = 2.0 * abs(math.dist(centre, edge) - radius)
        if width < 1e-6 or radius <= width / 2.0:
            self.status_changed.emit(
                "Slot: that width does not fit on an arc of this radius.")
            return
        a0, a1 = self._slot_angles(centre, start, end)
        if self.sketch.add_arc_slot(centre, radius, a0, a1, width):
            self._touch()

    @staticmethod
    def _slot_angles(centre, start, end) -> Tuple[float, float]:
        """The start and end angle of an arc slot, the short way round."""
        a0 = math.atan2(start[1] - centre[1], start[0] - centre[0])
        a1 = math.atan2(end[1] - centre[1], end[0] - centre[0])
        if a1 < a0:
            a1 += 2.0 * math.pi
        if a1 - a0 > math.pi:
            a0, a1 = a1 - 2.0 * math.pi, a0
        return a0, a1

    def _tool_spline(self, point, modifiers) -> None:
        self._pending.append(point)
        self._render_preview()

    def finish_spline(self) -> None:
        if self.active and self.tool == "spline" and len(self._pending) >= 2:
            self.sketch.add_spline(self._pending)
            self._pending = []
            self._touch()

    def _tool_point(self, point, modifiers) -> None:
        self.sketch.add_point(point[0], point[1])
        self._touch()

    def _tool_trim(self, point, modifiers) -> None:
        eid, _pid = self.pick(*point)
        if eid is None:
            return
        self._trim_entity(eid, point)
        self._touch()

    def _tool_extend(self, point, modifiers) -> None:
        from ..core import sketchedit
        eid, _pid = self._curve_at(point)
        if eid is None:
            return
        try:
            reached = sketchedit.extend(self.sketch, eid, point)
        except ValueError as exc:
            self._complain(str(exc))
            return
        if not reached:
            self._complain("There is nothing for that end to reach.")
            return
        self._trim_piece = None
        self._touch()

    def _tool_split(self, point, modifiers) -> None:
        from ..core import sketchedit
        eid, _pid = self._curve_at(point)
        if eid is None:
            return
        if not sketchedit.split(self.sketch, eid, point):
            self._complain("Nothing crosses that, so there is nowhere to "
                           "split it.")
            return
        self._touch()

    def _curve_at(self, point):
        """The curve under a click; one of its ends counts as it."""
        eid, pid = self.pick(*point)
        if eid is None and pid is not None:
            eid = next((e.id for e in self.sketch.entities.values()
                        if pid in e.points), None)
        return eid, pid

    def _tool_offset(self, point, modifiers) -> None:
        """Pick a curve, then place its loop's copy where the cursor is.

        The first click takes the line, arc or circle and everything joined
        to it end to end, the way Inventor's offset takes the loop.  From
        then on the copy rides along under the cursor on whichever side it
        is pulled to, so how it will look is seen before it is made.  A
        click puts it there; a distance typed in the box beside the cursor
        fixes the gap and Enter puts it there with that dimension on it.
        """
        if not self._pending:
            eid, _ = self.pick(*point)
            if eid is None:
                return
            if self.sketch.entities[eid].kind not in ("line", "arc", "circle"):
                self._complain("Offset works on lines, arcs and circles.")
                return
            chain, closed = self.sketch.offset_chain(eid)
            if not chain:
                return
            self._offset_chain = (chain, closed)
            self._pending = [point]
            return
        held = getattr(self, "_offset_chain", None)
        if held is None:
            self._pending = []
            return
        chain, closed = held
        d = self._offset_gap(point)
        if abs(d) < 1e-9:
            return
        made = self.sketch.add_offset(chain, closed, d, self.offset_both)
        if made is None:
            self._complain("That is too far in for a copy of the same shape.")
            return
        self._offset_made = made
        self._pending = []
        self._offset_chain = None
        self._touch()

    def set_offset_both(self, on: bool) -> None:
        self.offset_both = bool(on)
        self._render_preview()

    def _offset_gap(self, cursor) -> float:
        """The offset the cursor asks for, or the one typed, on its side."""
        held = getattr(self, "_offset_chain", None)
        if held is None or self.sketch is None:
            return 0.0
        d = self.sketch.offset_distance(held[0], cursor)
        locked = self.live.locked_values() if self.live.isVisible() else []
        if locked and locked[0]:
            try:
                typed = evaluate(unitlib.for_storage(locked[0], self.units,
                                                     unitlib.LENGTH),
                                 self.scope())
            except (ExpressionError, TypeError):
                return d
            return math.copysign(abs(typed), d or 1.0)
        return d

    def _preview_offset(self, colour) -> None:
        """The copy as it would be made, riding on the cursor."""
        held = getattr(self, "_offset_chain", None)
        if held is None or self.sketch is None:
            return
        chain, closed = held
        s = self.sketch
        # the loop being copied, so it is plain what was picked
        for eid, _ in chain:
            pts = s.entity_polyline(eid)
            for a, b in zip(pts, pts[1:]):
                self.viewport.draw_edge(self._to3d(a), self._to3d(b),
                                        C.sketch_hover, 2.2, preview=True)
        d = self._offset_gap(self._cursor)
        if abs(d) < 1e-9:
            return
        layouts = [s.offset_layout(chain, closed, way) for way in
                   ((d, -d) if self.offset_both else (d,))]
        if None not in layouts:
            for layout in layouts:
                self._preview_offset_copy(chain, closed, layout, colour)

    def _preview_offset_copy(self, chain, closed, layout, colour) -> None:
        s = self.sketch
        joints, radii = layout["joints"], layout["radii"]
        chain = layout["chain"]
        if not joints:
            centre = s.points[s.entities[chain[0][0]].points[0]].as_tuple()
            self._preview_circle(centre, radii[0], colour)
            return
        for k, (eid, forward) in enumerate(chain):
            a = joints[k]
            b = joints[(k + 1) % len(joints)] if closed else joints[k + 1]
            entity = s.entities[eid]
            if entity.kind == "line":
                self.viewport.draw_edge(self._to3d(a), self._to3d(b), colour,
                                        1.8, preview=True)
            else:
                centre = s.points[entity.points[0]].as_tuple()
                start, end = (a, b) if forward else (b, a)
                self._preview_arc(centre, radii[k], start, end, colour)

    def _tool_dimension(self, point, modifiers) -> None:
        """Pick what to measure, then place the label, then type the value."""
        if self._dim_target is not None:
            # A line on its own is a length, so one pick is already something
            # measurable and the tool arms immediately.  That made everything
            # needing two picks unreachable: a line and a point, or two lines,
            # could never be asked for, because the second pick was read as
            # placing the label.  So a pick that lands on geometry the current
            # target does not already cover means they are still choosing what
            # to measure, and only a click clear of it places the label.
            more = self._extra_dimension_pick(point)
            if more is not None:
                self._pending = self._dim_picks + [more]
                target = self._dimension_target()
                if target is not None:
                    self._dim_picks = list(self._pending)
                    self._pending = []
                    self._dim_target = target
                    self._retarget(target, point)
                    self._place_value(target, point)
                    self.hint_changed.emit(self._dimension_hint(target))
                else:
                    self._pending = []
                    self._sweep_edges()
                    self.hint_changed.emit(
                        "Those two cannot be dimensioned together. Pick two "
                        "points, two lines, or a line and a point.")
                return

            # a click clear of the geometry: put the label there
            self._place_value(self._dim_target, point)
            target = self._dim_target
            if self._only_the_model(target):
                self._measure_the_model(target)
                return
            self._dim_placed = (target, self._dim_offset, self._dim_along)
            self._ask_value(
                self._shown(target["kind"], target["current"]),
                lambda text, t=target, off=self._dim_offset,
                along=self._dim_along:
                    self._apply_new_dimension(t, off, text, along),
                caption=self.DIMENSION_CAPTIONS.get(target["kind"],
                                                    "Distance"))
            self._dim_target = None
            self._dim_picks = []
            return

        pick = self._pick_to_measure(point)
        if pick is None:
            return
        self._pending.append(pick)

        target = self._dimension_target()
        if target is None and len(self._pending) >= 2:
            self._pending = []
            self._sweep_edges()
            self.hint_changed.emit(
                "Those two cannot be dimensioned together. Pick two points, "
                "two parallel lines, a line and a point, or one line, arc or "
                "circle.")
            return

        if target is not None:
            self._dim_picks = list(self._pending)
            self._pending = []
            self._dim_target = target
            self._retarget(target, point)
            self._place_value(target, point)
            self.hint_changed.emit(self._dimension_hint(target))

    def _extra_dimension_pick(self, point):
        """A pick that adds to what is being measured, or None to place.

        Only geometry the armed target does not already account for counts.
        Clicking the very line whose length is being dimensioned is somebody
        putting the label on it, not asking to measure it against itself.
        """
        if not self._dim_picks:
            return None
        pick = self._pick_to_measure(point)
        if pick is None:
            return None
        eid = pick[1] if pick[0] == "entity" else None
        pid = pick[1] if pick[0] == "point" else None

        seen_entities = {i for k, i in self._dim_picks if k == "entity"}
        seen_points = {i for k, i in self._dim_picks if k == "point"}
        # the ends of a line already picked are part of that line, so
        # clicking one of them is not a new thing to measure against
        for e in seen_entities:
            entity = self.sketch.entities.get(e)
            if entity is not None:
                seen_points.update(entity.points)

        if pid is not None and pid not in seen_points:
            return ("point", pid)
        if pid is None and eid is not None and eid not in seen_entities:
            return ("entity", eid)
        return None

    def _only_the_model(self, target) -> bool:
        """Is it a size of the part, that no dimension here can change?"""
        unseen, their_points = self.sketch.unseen()
        ids = (set(target.get("entities") or ()) - unseen
               | set(target.get("points") or ()) - their_points)
        return bool(unseen) and not ids

    def _measure_the_model(self, target) -> None:
        """A driven dimension: it reads the part and holds nothing."""
        offset, along = self._dim_offset, self._dim_along
        self.begin_change()
        cid = self.sketch.add_constraint(
            target["kind"], points=list(target["points"] or ()),
            entities=list(target["entities"] or ()),
            value=float(target["current"]))
        c = self.sketch.constraints[cid]
        c.driving = False
        c.flip = bool(target.get("flip"))
        c.label_offset, c.label_along = offset, along
        self._dim_target = None
        self._dim_picks = []
        self.viewport.clear_preview()
        self._touch()

    # -- what the current selection can be dimensioned as --------------------

    def _dimension_target(self) -> Optional[Dict[str, Any]]:
        """Work out what the picks so far describe, or None if not yet."""
        s = self.sketch
        kinds = [k for k, _ in self._pending]

        if kinds == ["entity"]:
            ent = s.entities[self._pending[0][1]]
            if ent.kind == "arc":
                # a fillet is known by its radius
                return {"kind": "radius", "points": [],
                        "entities": [ent.id], "axial": False,
                        "current": ent.radius}
            if ent.kind == "circle":
                return {"kind": "diameter", "points": [],
                        "entities": [ent.id], "axial": False,
                        "current": ent.radius * 2.0}
            if ent.kind == "line":
                # a single line is its own two ends, so it switches between
                # aligned, horizontal and vertical like any pair of points
                return self._point_pair(ent.points[0], ent.points[1])
            return None

        if len(self._pending) < 2:
            return None

        if kinds == ["point", "point"]:
            return self._point_pair(self._pending[0][1], self._pending[1][1])

        if kinds in (["entity", "point"], ["point", "entity"]):
            first_is_entity = kinds[0] == "entity"
            eid = self._pending[0][1] if first_is_entity else self._pending[1][1]
            pid = self._pending[1][1] if first_is_entity else self._pending[0][1]
            if s.entities[eid].kind != "line":
                return None
            return self._point_to_line(pid, eid)

        if kinds == ["entity", "entity"]:
            first, second = self._pending[0][1], self._pending[1][1]
            if first == second:
                return None
            round_kinds = ("circle", "arc")
            kind_a, kind_b = s.entities[first].kind, s.entities[second].kind
            if kind_a in round_kinds and kind_b in round_kinds:
                return self._between_circles(first, second)
            if "line" in (kind_a, kind_b) and (kind_a in round_kinds
                                               or kind_b in round_kinds):
                # a circle and a line: its centre square onto the line
                line, circle = ((first, second) if kind_a == "line"
                                else (second, first))
                return self._point_to_line(s.entities[circle].points[0], line)
            if kind_a != "line" or kind_b != "line":
                return None
            if self._parallel(first, second):
                # two parallel lines measure across the gap, from one line's
                # end square onto the other
                return self._point_to_line(s.entities[second].points[0], first)
            # ordered so the angle reads between 0 and 180: the same
            # arrangement either way round, but the number shown is the one
            # people expect to see
            angle = self._angle_between(first, second)
            if angle > 180.0:
                first, second = second, first
                angle = self._angle_between(first, second)
            return {"kind": "angle", "points": [],
                    "entities": [first, second], "axial": False,
                    "current": angle, "flip": False,
                    "pair": (first, second)}

        return None

    def _between_circles(self, first: int, second: int) -> Dict[str, Any]:
        """Two circles or arcs: across the ring if they share a centre.

        Concentric circles measure the gap between them, outer radius less
        inner, the way two parallel lines measure across theirs; the inner
        one goes first, so the value typed is the value seen and neither
        circle jumps through the other to make it. Two that do not share a
        centre measure from centre to centre.
        """
        s = self.sketch
        a, b = s.entities[first], s.entities[second]
        ca, cb = s.points[a.points[0]], s.points[b.points[0]]
        size = max(a.radius, b.radius, 1.0)
        if a.points[0] == b.points[0] or \
                math.hypot(ca.x - cb.x, ca.y - cb.y) <= 1e-6 * size:
            inner, outer = ((first, second) if a.radius <= b.radius
                            else (second, first))
            gap = s.entities[outer].radius - s.entities[inner].radius
            return {"kind": "radial_gap", "points": [],
                    "entities": [inner, outer], "axial": False,
                    "current": gap}
        return self._point_pair(a.points[0], b.points[0])

    def _point_pair(self, first: int, second: int) -> Dict[str, Any]:
        a, b = self.sketch.points[first], self.sketch.points[second]
        return {"kind": "distance", "points": [first, second], "entities": [],
                "axial": True,
                "current": math.hypot(b.x - a.x, b.y - a.y)}

    def _point_to_line(self, pid: int, eid: int) -> Dict[str, Any]:
        """Measure a point square onto a line.

        The line goes in as its two ends, ordered so the point comes out on
        the positive side.  That way the value the user types is the value
        they see, and the point is held where they put it rather than
        jumping through the line to the same distance on the far side.
        """
        ends = list(self.sketch.entities[eid].points)
        if self._perpendicular(pid, ends[0], ends[1]) < 0:
            ends.reverse()
        return {"kind": "distance_pl", "points": [pid, ends[0], ends[1]],
                "entities": [], "axial": False,
                "current": self._perpendicular(pid, ends[0], ends[1])}

    def _perpendicular(self, pid: int, first: int, second: int) -> float:
        """Signed distance from a point to the line through two others."""
        s = self.sketch
        p = s.points[pid]
        a, b = s.points[first], s.points[second]
        dx, dy = b.x - a.x, b.y - a.y
        length = math.hypot(dx, dy)
        if length < 1e-9:
            return 0.0
        return ((p.x - a.x) * dy - (p.y - a.y) * dx) / length

    def _line_direction(self, eid: int) -> Tuple[float, float]:
        s = self.sketch
        ent = s.entities[eid]
        a, b = s.points[ent.points[0]], s.points[ent.points[1]]
        dx, dy = b.x - a.x, b.y - a.y
        length = math.hypot(dx, dy) or 1.0
        return (dx / length, dy / length)

    def _parallel(self, first: int, second: int,
                  tolerance_deg: float = 1.0) -> bool:
        ux, uy = self._line_direction(first)
        vx, vy = self._line_direction(second)
        return abs(ux * vy - uy * vx) <= math.sin(math.radians(tolerance_deg))

    def _angle_between(self, first: int, second: int,
                       flip: bool = False) -> float:
        """The directed angle from the first line to the second, 0 to 360;
        to the second turned end for end when ``flip``.

        Directed, because that is what the constraint holds: folding it to
        the acute angle for display would mean typing the number shown and
        watching the geometry swing round to some other arrangement that
        also measures it.
        """
        ux, uy = self._line_direction(first)
        vx, vy = self._line_direction(second)
        if flip:
            vx, vy = -vx, -vy
        return math.degrees(math.atan2(ux * vy - uy * vx,
                                       ux * vx + uy * vy)) % 360.0

    def _retarget_angle(self, target: Dict[str, Any],
                        cursor: Tuple[float, float]) -> None:
        """Which of the angles where two lines cross is dimensioned: the
        one between the arms on the cursor's side, as Inventor does, so a
        corner of 89 degrees reads 89 and not the 91 beside it.  Which way
        each line was drawn no longer matters."""
        pair = target.get("pair")
        if not pair or len(pair) != 2:
            return
        s = self.sketch
        try:
            a, b = (s.points[i] for i in s.entities[pair[0]].points)
            c, d = (s.points[i] for i in s.entities[pair[1]].points)
        except (KeyError, IndexError):
            return
        ux, uy = self._line_direction(pair[0])
        vx, vy = self._line_direction(pair[1])
        cross = ux * vy - uy * vx
        if abs(cross) < 1e-9:
            return
        # where the two lines, run on, cross
        t = ((c.x - a.x) * vy - (c.y - a.y) * vx) / cross
        x, y = a.x + ux * t, a.y + uy * t
        wx, wy = cursor[0] - x, cursor[1] - y
        # the cursor as so much of each line's direction: their signs say
        # which arms it sits between
        alpha = (wx * vy - wy * vx) / cross
        beta = (ux * wy - uy * wx) / cross
        flip = alpha * beta < 0
        first, second = pair
        angle = self._angle_between(first, second, flip)
        if angle > 180.0:
            first, second = second, first
            angle = self._angle_between(first, second, flip)
        target["entities"] = [first, second]
        target["flip"] = flip
        target["current"] = angle

    # -- which linear dimension the placement is asking for ------------------

    def _retarget(self, target: Dict[str, Any],
                  cursor: Tuple[float, float]) -> None:
        """Switch between aligned, horizontal and vertical as you place it.

        Inventor decides from where the label is going, not from a mode set
        beforehand: drag out above or below the two points and you get the
        horizontal distance, out to one side and you get the vertical, and
        anywhere else the direct one between them.  The span checks stop it
        offering a measurement that is flat zero.
        """
        if not target.get("axial"):
            return
        s = self.sketch
        a, b = s.points[target["points"][0]], s.points[target["points"][1]]
        x0, x1 = sorted((a.x, b.x))
        y0, y1 = sorted((a.y, b.y))
        span_x, span_y = x1 - x0, y1 - y0
        inside_x = x0 <= cursor[0] <= x1
        inside_y = y0 <= cursor[1] <= y1

        kind = "distance"
        if inside_x and not inside_y and span_x > 1e-6:
            kind = "distance_x"
        elif inside_y and not inside_x and span_y > 1e-6:
            kind = "distance_y"

        # A horizontal or vertical dimension measures b minus a, which is
        # signed, so the pair has to be ordered to match the number being
        # shown.  Pick the two points right to left and the label still reads
        # a positive 10, but the constraint asks for b - a = +10 and drags
        # the geometry through to the other side to get it - the jump that
        # only a typed -10 used to undo.
        first, second = target["points"]
        if kind == "distance_x" and b.x < a.x:
            first, second = second, first
        elif kind == "distance_y" and b.y < a.y:
            first, second = second, first
        target["points"] = [first, second]

        target["kind"] = kind
        if kind == "distance_x":
            target["current"] = span_x
        elif kind == "distance_y":
            target["current"] = span_y
        else:
            target["current"] = math.hypot(b.x - a.x, b.y - a.y)

    DIMENSION_CAPTIONS = {
        "diameter": "Diameter",
        "radius": "Radius",
        "angle": "Angle",
        "distance_x": "Horizontal",
        "distance_y": "Vertical",
        "distance_pl": "Perpendicular",
        "radial_gap": "Distance",
        "distance": "Distance",
    }

    def _dimension_hint(self, target: Dict[str, Any]) -> str:
        if target.get("axial"):
            return ("Move to place the dimension - above or below for the "
                    "horizontal, out to the side for the vertical, anywhere "
                    "else for the direct one. Click to set it.")
        if target["kind"] == "distance_pl":
            return "Perpendicular distance. Move to place it, then click."
        if target["kind"] == "angle":
            return "Angle between the two lines. Move to place it, then click."
        if target["kind"] == "radial_gap":
            return ("Distance between the two circles. Move to place it, "
                    "then click.")
        return "Move to place the dimension, then click to set it."

    def _place_value(self, target: Dict[str, Any],
                     cursor: Tuple[float, float]) -> None:
        """The dimension being placed follows the cursor."""
        self._dim_offset = self._dimension_offset(target, cursor)
        self._dim_along = self._dimension_along(target, cursor)

    def _measured_ends(self, kind: str, points):
        """The two ends a linear dimension's line runs between, on what it
        measures; None for the other kinds."""
        s = self.sketch
        if kind == "distance_pl":
            return self._perpendicular_ends(points)
        if kind not in ("distance", "distance_x", "distance_y"):
            return None
        a, b = (s.points[p] for p in points[:2])
        if kind == "distance_x":
            return (a.x, 0.0), (b.x, 0.0)
        if kind == "distance_y":
            return (0.0, a.y), (0.0, b.y)
        return (a.x, a.y), (b.x, b.y)

    def _dimension_along(self, target: Dict[str, Any],
                         cursor: Tuple[float, float]) -> float:
        """How far along its line the value goes from the middle, to stand
        by the cursor.  Past an end it is drawn outside, as in Inventor."""
        try:
            ends = self._measured_ends(target["kind"], target["points"])
        except (KeyError, IndexError):
            return 0.0
        if ends is None:
            return 0.0
        a, b = ends
        way, length = dimlines._between(a, b)
        if length < 1e-9:
            return 0.0
        return ((cursor[0] - (a[0] + b[0]) / 2.0) * way[0]
                + (cursor[1] - (a[1] + b[1]) / 2.0) * way[1])

    def _value_step(self, c: Constraint) -> Tuple[float, float]:
        """From a dimension's anchor to its value: out to its line, and
        along that."""
        off = self._square_offset(c)
        if not c.label_along:
            return off
        try:
            ends = self._measured_ends(c.kind, c.points)
        except (KeyError, IndexError):
            return off
        if ends is None:
            return off
        way = dimlines._between(*ends)[0]
        return (off[0] + way[0] * c.label_along,
                off[1] + way[1] * c.label_along)

    def _dimension_offset(self, target: Dict[str, Any],
                          cursor: Tuple[float, float]) -> Tuple[float, float]:
        """Where the label goes, constrained to the sketch plane.

        A linear dimension's line only slides perpendicular to what it
        measures, which is what keeps the witness lines square (its value
        goes along the line too: ``_dimension_along``); a diameter follows
        the cursor radially out from the centre.
        """
        s = self.sketch
        try:
            if target["kind"] in ("diameter", "radius"):
                ent = s.entities[target["entities"][0]]
                centre = s.points[ent.points[0]]
                dx, dy = cursor[0] - centre.x, cursor[1] - centre.y
                length = math.hypot(dx, dy)
                if length < 1e-9:
                    return (ent.radius, 0.0)
                reach = max(length, ent.radius * 0.6)
                return (dx / length * reach, dy / length * reach)

            if target["kind"] == "angle":
                ent = s.entities[target["entities"][0]]
                a = s.points[ent.points[0]]
                return (cursor[0] - a.x, cursor[1] - a.y)

            if target["kind"] == "radial_gap":
                outer = s.entities[target["entities"][1]]
                centre = s.points[outer.points[0]]
                dx, dy = cursor[0] - centre.x, cursor[1] - centre.y
                length = math.hypot(dx, dy)
                if length < 1e-9:
                    return (outer.radius * 1.15, 0.0)
                reach = max(length, outer.radius * 1.15)
                return (dx / length * reach, dy / length * reach)

            if target["kind"] == "distance_pl":
                # the label slides along the line it measures from, keeping
                # the witness lines square to it
                points = target["points"]
                ux, uy = self._points_direction(points[1], points[2])
                mid = self._perpendicular_mid(points)
                reach = (cursor[0] - mid[0]) * ux + (cursor[1] - mid[1]) * uy
                return (ux * reach, uy * reach)

            a = s.points[target["points"][0]]
            b = s.points[target["points"][1]]
            mid = ((a.x + b.x) / 2.0, (a.y + b.y) / 2.0)

            # a horizontal dimension is drawn above or below what it
            # measures, so it slides vertically; a vertical one the reverse
            if target["kind"] == "distance_x":
                return (0.0, cursor[1] - mid[1])
            if target["kind"] == "distance_y":
                return (cursor[0] - mid[0], 0.0)

            dx, dy = b.x - a.x, b.y - a.y
            length = math.hypot(dx, dy)
            if length < 1e-9:
                return (0.0, 6.0)
            nx, ny = -dy / length, dx / length
            reach = (cursor[0] - mid[0]) * nx + (cursor[1] - mid[1]) * ny
            return (nx * reach, ny * reach)
        except (KeyError, IndexError):
            return (0.0, 6.0)

    def _perpendicular_ends(self, points):
        """The point being measured, and its foot on the line."""
        s = self.sketch
        p = s.points[points[0]]
        a, b = s.points[points[1]], s.points[points[2]]
        dx, dy = b.x - a.x, b.y - a.y
        length = math.hypot(dx, dy)
        if length < 1e-9:
            return ((p.x, p.y), (a.x, a.y))
        t = ((p.x - a.x) * dx + (p.y - a.y) * dy) / (length * length)
        return ((p.x, p.y), (a.x + dx * t, a.y + dy * t))

    def _perpendicular_mid(self, points):
        ends = self._perpendicular_ends(points)
        return ((ends[0][0] + ends[1][0]) / 2.0,
                (ends[0][1] + ends[1][1]) / 2.0)

    def _points_direction(self, first: int, second: int):
        s = self.sketch
        a, b = s.points[first], s.points[second]
        dx, dy = b.x - a.x, b.y - a.y
        length = math.hypot(dx, dy) or 1.0
        return (dx / length, dy / length)

    def _apply_new_dimension(self, target: Dict[str, Any],
                             offset: Tuple[float, float], text: str,
                             along: float = 0.0) -> None:
        factor = self._autoscale_factor(target, text)
        if factor is not None:
            self._apply_scaled_dimension(target, offset, text, factor, along)
            return
        cid = self._add_dimension(target["kind"], target["points"],
                                  target["entities"], target["current"], text,
                                  flip=bool(target.get("flip")))
        if cid is not None:
            self.sketch.constraints[cid].label_offset = offset
            self.sketch.constraints[cid].label_along = along
            self._touch()

    # dimensions that are a length, the kind a first one can size a sketch by
    AUTOSCALE_KINDS = ("distance", "distance_x", "distance_y", "distance_pl",
                       "radius", "diameter", "radial_gap")

    def _autoscale_factor(self, target: Dict[str, Any],
                          text: str) -> Optional[float]:
        """How much the first dimension of a fresh sketch scales it by.

        Inventor's way: a first sketch is drawn at whatever size the screen
        happened to show, so the first length typed into it says what size
        it was meant to be, and the whole sketch grows or shrinks to that,
        keeping its shape.  A 10 m wall typed onto a 40 mm square then
        comes out a 10 m square, framed on the screen, instead of one line
        stretched out of sight.  Only the first dimension, only while there
        is no body yet to keep in proportion with, and never a sketch with
        anything held in place.
        """
        s = self.sketch
        if (s is None or not self.autoscale
                or target.get("kind") not in self.AUTOSCALE_KINDS):
            return None
        current = float(target.get("current") or 0.0)
        if current <= 1e-9:
            return None
        if any(c.is_dimension for c in s.constraints.values()):
            return None
        if s.projected_entities() or s.projections:
            return None
        if any(p.fixed and not p.origin for p in s.points.values()):
            return None
        try:
            value, _ = self._typed(target["kind"], (text or "").strip())
        except (ExpressionError, TypeError, ValueError):
            return None
        if value <= 1e-9:
            return None
        factor = value / current
        return None if abs(factor - 1.0) < 1e-6 else factor

    def _scale_sketch(self, factor: float) -> None:
        """Grow or shrink the whole sketch about its origin."""
        s = self.sketch
        for point in s.points.values():
            if not point.origin:
                point.x *= factor
                point.y *= factor
        for entity in s.entities.values():
            if entity.kind in ("circle", "arc"):
                entity.radius *= factor
        for c in s.constraints.values():
            c.label_offset = (c.label_offset[0] * factor,
                              c.label_offset[1] * factor)
            c.label_along *= factor

    def _apply_scaled_dimension(self, target: Dict[str, Any],
                                offset: Tuple[float, float], text: str,
                                factor: float, along: float = 0.0) -> None:
        """Scale the sketch to its first dimension, then put that on."""
        self.begin_change()              # one undo takes both back
        self._scale_sketch(factor)
        cid = self._add_dimension(target["kind"], target["points"],
                                  target["entities"],
                                  target["current"] * factor, text)
        if cid is None:
            self._scale_sketch(1.0 / factor)
            self.discard_change()
            self.render()
            return
        self.discard_change()            # the dimension's own step
        self.sketch.constraints[cid].label_offset = (offset[0] * factor,
                                                     offset[1] * factor)
        self.sketch.constraints[cid].label_along = along * factor
        self._touch()
        self.viewport.fit_all()
        self.viewport.refresh_grid()
        self.render()

    def _add_dimension(self, kind: str, points, entities, current: float,
                       text: str, flip: bool = False) -> Optional[int]:
        """Create a driving dimension, backing out if it over-constrains."""
        text = (text or "").strip()
        if not text:
            return None
        self.begin_change()
        try:
            value, expression = self._typed(kind, text)
        except ExpressionError as exc:
            self._complain("That is not a valid value: %s" % exc)
            return None

        if settling.repeated(self.sketch, kind, points, entities):
            self.discard_change()
            self._complain("The sketch already has that dimension.")
            return None
        cid = self.sketch.add_constraint(kind, points=list(points or []),
                                         entities=list(entities or []),
                                         value=value, expression=expression)
        self.sketch.constraints[cid].flip = flip
        self.settle(cid)
        if self.sketch.solve_message.startswith("over"):
            self.sketch.remove_constraint(cid)
            self.solve()
            self.discard_change()
            self._complain("That dimension conflicts with the constraints "
                           "already on the sketch, so it was not added.")
            return None
        c = self.sketch.constraints[cid]
        if kind in ("radius", "diameter") and \
                math.hypot(*c.label_offset) < 1e-9:
            # typed while drawing, it has no place yet: put it where a
            # drag would, out past the rim (at the size it now has),
            # rather than on the centre
            c.label_offset = self._radial_offset(c)
        return cid

    def _radial_offset(self, c: Constraint) -> Tuple[float, float]:
        """Where a radius or diameter's value goes when nobody has placed
        it: up and to the right, a little way out past the rim, as
        Inventor puts it."""
        try:
            r = self.sketch.entities[c.entities[0]].radius
        except (KeyError, IndexError):
            return (0.0, 0.0)
        reach = max(r, 1e-6) * 1.35
        return (reach * math.cos(math.pi / 4), reach * math.sin(math.pi / 4))

    # -- the value popup ----------------------------------------------------

    def _insert_dimension_name(self, cid: int) -> bool:
        """Put a dimension's name into the value box at the cursor."""
        c = self.sketch.constraints.get(cid) if self.sketch else None
        if c is None or not c.name:
            return False
        if c.id == getattr(self, "_editing_dimension", None):
            self.hint_changed.emit(
                "A dimension cannot be written in terms of itself.")
            return True
        self.value_popup.insert(c.name)
        self.hint_changed.emit(
            "%s is %s. Finish the expression and press Enter."
            % (c.name, self._dimension_text(c)))
        return True

    def _dimension_text(self, c) -> str:
        value = self._dimension_value(c)
        if c.kind == "angle":
            return "%s deg" % unitlib.fmt(value)
        return unitlib.length_text(value, self.units)

    def _ask_value(self, initial: str, apply: Callable[[str], None],
                   caption: str = "") -> None:
        self._value_apply = apply
        self.value_popup.ask(initial, QtGui.QCursor.pos(), caption)

    def _value_entered(self, text: str) -> None:
        apply = self._value_apply
        self._value_apply = None
        self._editing_dimension = None
        self._drop_placed()
        if apply is not None:
            apply(text)
        self.viewport.setFocus()

    def _drop_placed(self) -> None:
        """Take away the dimension that was waiting for its value."""
        if self._dim_placed is not None:
            self._dim_placed = None
            self.viewport.clear_preview()

    def _value_cancelled(self) -> None:
        self._value_apply = None
        self._editing_dimension = None
        self._dim_target = None
        self._dim_picks = []
        self._dim_placed = None
        self.viewport.clear_preview()
        self.viewport.setFocus()
        self.render()

    # ------------------------------------------------- geometry operations

    def _trim_entity(self, eid: int, point) -> None:
        """The piece under the click goes, up to the nearest geometry either
        side: crossing it, touching it or ending on it (core/trim.py)."""
        from ..core import trim
        from ..core import sketchedit
        sketchedit.release(self.sketch, eid)
        try:
            trim.trim(self.sketch, eid, point,
                      self.params.scope() if self.params else {})
        except ValueError as exc:
            self._complain(str(exc))
        self._trim_piece = None

    # ------------------------------------------------------- constraints

    # -- constraint requirements, so a tool can wait for the right picks ----

    NEEDS = {
        "horizontal": ("a line, or two points", 1, 0),
        "vertical": ("a line, or two points", 1, 0),
        "parallel": ("two lines", 2, 0),
        "collinear": ("two lines", 2, 0),
        "perpendicular": ("two lines", 2, 0),
        "equal": ("two edges", 2, 0),
        "tangent": ("a line and a circle, or two circles", 2, 0),
        "concentric": ("two circles or arcs", 2, 0),
        "coincident": ("two points, or a point and a line", 0, 2),
        "midpoint": ("a point and a line", 1, 1),
        "point_on": ("a point and an edge", 1, 1),
        "symmetric": ("two points, or two lines or circles, and then the "
                      "mirror line", 1, 2),
        "ground": ("geometry to ground", 0, 0),
    }

    # Inventor's keys for them, with nothing being drawn or typed
    KEYS = {"=": "equal", "-": "horizontal", "i": "vertical"}

    def start_constraint(self, kind: str) -> None:
        """Run a constraint, either on what is selected or on what comes next.

        Both orders work: pick the geometry then the constraint, or the
        constraint then the geometry. The second is what a tool palette
        normally implies, and it is what people reach for without thinking.
        """
        if not self.active or kind not in self.NEEDS:
            return
        if self.tool == "select" and self._selection_satisfies(kind):
            # picked beforehand: done, with nothing left running
            self.apply_constraint(kind)
            self.clear_selection()
            self._pending_constraint = None
            self.constraint_armed.emit("")
            return

        # it stays armed for the next pair and the one after, until Esc,
        # because a sketch wants the same constraint a dozen times over
        self._pending_constraint = kind
        self.set_tool("select")
        self._pending_constraint = kind      # set_tool clears it, so re-arm
        self._constraint_hint(kind)
        self.constraint_armed.emit(kind)

    def _constraint_hint(self, kind: str) -> None:
        description, _e, _p = self.NEEDS[kind]
        self.hint_changed.emit("%s: select %s. It stays on for the next; "
                               "Esc when done."
                               % (kind.replace("_", " ").title(), description))

    def _selection_satisfies(self, kind: str) -> bool:
        need_entities, need_points = self.NEEDS[kind][1], self.NEEDS[kind][2]
        entities, points = len(self.selected_entities), len(self.selected_points)
        if kind == "ground":
            return bool(entities or points)
        if kind in ("horizontal", "vertical"):
            # a line, or two points to level with each other.  Lines picked
            # alongside points win: a line is what it would mean in Inventor
            return (any(self.sketch.entities[e].kind == "line"
                        for e in self.selected_entities
                        if e in self.sketch.entities)
                    or points >= 2)
        if kind == "coincident":
            # Inventor's Coincident does two jobs, and people reach for it
            # expecting both: two points merge, and a point against a curve
            # lands on it.  Taking only the first left the tool armed and
            # silent for half of what it was asked to do.
            return points >= 2 or (points >= 1 and entities >= 1)
        if kind == "symmetric" and not points:
            return entities >= 3
        if need_points and need_entities:
            return entities >= need_entities and points >= need_points
        if need_points:
            return points >= need_points
        return entities >= need_entities

    def _check_pending_constraint(self) -> None:
        """After a pick, fire the armed constraint once it has enough."""
        kind = self._pending_constraint
        if kind is None:
            return
        if self._selection_satisfies(kind):
            self.apply_constraint(kind)
            self.clear_selection()
            # still armed: the next pick starts the next pair
            self._pending_constraint = kind
            self._constraint_hint(kind)

    def apply_constraint(self, kind: str) -> None:
        """Apply a constraint to the current sketch selection."""
        if not self.active:
            return
        self.begin_change()
        s = self.sketch
        ents = list(self.selected_entities)
        pts = list(self.selected_points)
        before = s.to_dict()
        had, was = set(s.constraints), settling.sizes(s)
        again = 0

        def put(what, points=(), entities=()) -> None:
            nonlocal again
            if settling.repeated(s, what, points, entities):
                again += 1
            else:
                s.add_constraint(what, points=list(points),
                                 entities=list(entities))

        try:
            if kind in ("horizontal", "vertical"):
                lines = [e for e in ents if s.entities[e].kind == "line"]
                if lines:
                    for e in lines:
                        put(kind, entities=[e])
                elif len(pts) >= 2:
                    # every point levelled with the first one picked
                    for p in pts[1:]:
                        put(kind, points=[pts[0], p])
                else:
                    self._complain("Select a line, or two points.")
                    return
            elif kind in ("parallel", "collinear", "perpendicular", "equal",
                          "tangent", "concentric"):
                if len(ents) < 2:
                    self._complain("Select two pieces of geometry first.")
                    return
                for e in ents[1:]:
                    put(kind, entities=[ents[0], e])
            elif kind == "coincident":
                if len(pts) >= 2:
                    for p in pts[1:]:
                        put("coincident", points=[pts[0], p])
                elif len(pts) == 1 and ents:
                    # A point against a curve is point_on, which is the same
                    # thing Inventor calls Coincident when one side is an
                    # edge.  Picked on the line's middle it means the middle,
                    # which is a different constraint and the one people
                    # reach for when centring a rib or a hole on a face.
                    for e in ents:
                        if e in self._midpoint_picks:
                            put("midpoint", points=[pts[0]], entities=[e])
                        else:
                            put("point_on", points=[pts[0]], entities=[e])
                else:
                    self._complain(
                        "Select two points, or a point and a line.")
                    return
            elif kind == "midpoint":
                if len(pts) != 1 or len(ents) != 1:
                    self._complain("Select one point and one line.")
                    return
                put("midpoint", points=pts, entities=ents)
            elif kind == "point_on":
                if len(pts) != 1 or len(ents) != 1:
                    self._complain("Select one point and one edge.")
                    return
                put("point_on", points=pts, entities=ents)
            elif kind == "symmetric":
                shapes = [s.entities[e].kind for e in ents]
                alike = len(shapes) == 3 and not pts and (
                    shapes[0] == shapes[1] == "line"
                    or set(shapes[:2]) <= {"circle", "arc"})
                if not (alike or len(pts) == 2 and len(ents) == 1) \
                        or shapes[-1] != "line":
                    self._complain("Select two points, two lines or two "
                                   "circles, and then the mirror line.")
                    return
                put("symmetric", points=pts, entities=ents)
            elif kind in ("fix", "ground"):
                targets = pts or [p for e in ents for p in s.entities[e].points]
                if not targets:
                    self._complain("Select geometry to ground.")
                    return
                for p in targets:
                    point = s.points[p]
                    if point.origin:
                        continue        # the sketch origin is always grounded
                    point.fixed = not point.fixed
            else:
                return
        except ValueError as exc:
            self._complain(str(exc))
            return

        made = [c for c in s.constraints if c not in had]
        if again and not made:
            # it is there already: said, and its glyph shown
            self.discard_change()
            self._complain("The sketch already has that constraint.")
            self._shown_constraints = self._shown_constraints | {
                c.id for c in s.constraints.values() if c.kind == kind
                and set(c.entities) <= set(ents)
                and set(c.points) <= set(pts)}
            self.render()
            return
        self._shown_constraints = self._shown_constraints | set(made)
        for cid in made:
            self.settle(cid)
        if not made:
            self.solve()
        if self.sketch.solve_message.startswith("over") \
                or settling.crushed(s, was):
            restored = Sketch.from_dict(before)
            self.sketch.points = restored.points
            self.sketch.entities = restored.entities
            self.sketch.constraints = restored.constraints
            self.solve()
            self._complain("That constraint conflicts with the existing ones.")
        self.render()
        self.changed.emit()

    def _complain(self, message: str) -> None:
        QtWidgets.QMessageBox.information(self.viewport, "Constraint", message)

    # -------------------------------------------------------------- text

    # Asked for the text and how it looks.  Tests and scripts set this to
    # answer without a dialog: it is handed the current values, or None for
    # a new text, and gives back the values to use, or None to cancel.
    text_prompt: Optional[Callable[[Optional[Dict[str, Any]]],
                                   Optional[Dict[str, Any]]]] = None

    def _ask_text(self, current: Optional[Dict[str, Any]],
                  on_change: Optional[Callable[[Dict[str, Any]], None]] = None):
        if self.text_prompt is not None:
            return self.text_prompt(current)
        if current is None and getattr(self, "property_fields", False):
            # a title block's new text: the drawing's lettering, 3.5 tall
            from . import sheetpaint
            lettering = sheetpaint.drawing_font()
            current = {"font": lettering,
                       "size": round(3.5 / sheetpaint.cap_ratio(lettering),
                                     2)}
        from .dialogs import SketchTextDialog
        dialog = SketchTextDialog(current, self.units,
                                  self.viewport.window(),
                                  properties=getattr(self, "property_fields",
                                                     False) or "model")
        if on_change is not None:
            dialog.changed.connect(on_change)
        if dialog.exec() != QtWidgets.QDialog.Accepted:
            return None
        return dialog.values()

    def _tool_text(self, point, modifiers) -> None:
        values = self._ask_text(None)
        if not values or not str(values.get("text", "")).strip():
            return
        tid = self.sketch.add_text(point[0], point[1], **values)
        self.selected_texts = [tid]
        self._touch()

    def edit_text(self, tid: int) -> bool:
        record = self.sketch.texts.get(tid) if self.sketch else None
        if record is None:
            return False
        original = {k: v for k, v in record.to_dict().items()
                    if k not in ("id", "point")}

        def preview(vals: Dict[str, Any]) -> None:
            if not str(vals.get("text", "")).strip():
                return
            for key, value in vals.items():
                setattr(record, key, value)
            self.render()

        values = self._ask_text(original, on_change=preview)
        if not values or not str(values.get("text", "")).strip():
            for key, value in original.items():
                setattr(record, key, value)
            self.render()
            return False
        # Restore the pre-edit state before begin_change() so Undo captures
        # what the text looked like before the live preview mutated it.
        for key, value in original.items():
            setattr(record, key, value)
        self.begin_change()
        for key, value in values.items():
            setattr(record, key, value)
        self._touch()
        return True

    # -- pictures to trace over -------------------------------------------

    IMAGE_HINT = ("Picture selected - drag it to move, a corner to scale, "
                  "the round grip to turn it; double-click for exact values, "
                  "Delete to remove it.")
    # where pictures' bytes are kept, by hash: the part's own store, set by
    # the window when a sketch is opened
    image_store: Dict[str, bytes] = {}
    image_adder = None

    def insert_image(self, path: str) -> Optional[int]:
        """A picture from a file put on the sketch, its longer side 100
        mm (in the sketch's units), its middle on the sketch origin, and
        picked so it can be moved and sized straight away."""
        if not self.active or self.sketch is None:
            return None
        picture = QtGui.QImage(path)
        if picture.isNull():
            self._complain("That file could not be read as a picture.")
            return None
        # big photos are kept at a size that traces as well and saves small
        most = 2400
        if max(picture.width(), picture.height()) > most:
            picture = picture.scaled(most, most, QtCore.Qt.KeepAspectRatio,
                                     QtCore.Qt.SmoothTransformation)
        buffer = QtCore.QBuffer()
        buffer.open(QtCore.QIODevice.WriteOnly)
        picture.save(buffer, "PNG")
        data = bytes(buffer.data())
        if self.image_adder is not None:
            key = self.image_adder(data)
        else:
            import hashlib
            key = hashlib.sha1(data).hexdigest()
        self.image_store[key] = data
        long_side = 100.0          # the sketch keeps millimetres
        w, h = picture.width(), picture.height()
        width = long_side if w >= h else long_side * w / h
        height = long_side if h >= w else long_side * h / w
        # on a drawing the picture is printed, a logo or a photo, so it
        # goes in solid; on a part's sketch it is to trace over
        solid = bool(getattr(self.viewport, "solid_pictures", False))
        if solid:
            # a drawing measures true millimetres: a picture starts the
            # size of a logo, and in the middle of what is on screen
            long_side = 40.0
            width = long_side if w >= h else long_side * w / h
            height = long_side if h >= w else long_side * h / w
        at = self._image_spot() if solid else (0.0, 0.0)
        self.begin_change()
        iid = self.sketch.add_image(key, width, height, at[0], at[1],
                                    name=os.path.basename(path),
                                    transparency=0.0 if solid else 0.3)
        self.clear_selection()
        self.selected_images = [iid]
        self._touch()
        self.status_changed.emit(self.IMAGE_HINT)
        return iid

    def _image_spot(self) -> Tuple[float, float]:
        """Where a picture goes in: the middle of what the viewport shows,
        when it can say, else the sketch's origin."""
        spot = getattr(self.viewport, "visible_middle", None)
        try:
            return tuple(spot()) if spot is not None else (0.0, 0.0)
        except Exception:
            return (0.0, 0.0)

    def image_at(self, u: float, v: float) -> Optional[int]:
        """The picture under this point, the one on top where several
        overlap."""
        if self.sketch is None:
            return None
        for iid in reversed(list(getattr(self.sketch, "images", {}))):
            if self.sketch.images[iid].contains(u, v):
                return iid
        return None

    def _image_grips(self, picture) -> List[Tuple[str, Tuple[float, float]]]:
        """A picked picture's grips: its four corners to scale it, and a
        round one above its top edge to turn it."""
        grips = [("corner%d" % k, c) for k, c in
                 enumerate(picture.corners())]
        lift = picture.height / 2.0 + 14.0 * self.viewport.pixel_scale()
        a = math.radians(picture.angle)
        grips.append(("rotate", (picture.x - lift * math.sin(a),
                                 picture.y + lift * math.cos(a))))
        return grips

    def image_grip_at(self, u: float, v: float):
        """(picture id, grip) under this point, of a picked picture."""
        if self.sketch is None:
            return None
        tol = PICK_PIXELS * self.viewport.pixel_scale()
        for iid in getattr(self, "selected_images", []):
            picture = self.sketch.images.get(iid)
            if picture is None:
                continue
            for name, at in self._image_grips(picture):
                if math.hypot(at[0] - u, at[1] - v) <= tol:
                    return iid, name
        return None

    def _start_image_drag(self, iid: int, mode: str, u: float,
                          v: float) -> None:
        picture = self.sketch.images.get(iid)
        if picture is None:
            return
        self.begin_change()
        self._drag_image = (iid, mode, (u, v), dict(picture.to_dict()))
        self._box_start = self._box_end = None

    def _move_image_drag(self, u: float, v: float) -> None:
        iid, mode, start, was = self._drag_image
        picture = self.sketch.images.get(iid)
        if picture is None:
            return
        if mode == "move":
            picture.x = was["x"] + (u - start[0])
            picture.y = was["y"] + (v - start[1])
        elif mode == "rotate":
            a0 = math.atan2(start[1] - was["y"], start[0] - was["x"])
            a1 = math.atan2(v - was["y"], u - was["x"])
            turn = math.degrees(a1 - a0)
            # it clicks to whole 15 degrees when near one
            angle = (was["angle"] + turn) % 360.0
            near = round(angle / 15.0) * 15.0
            if abs(angle - near) < 2.0:
                angle = near
            picture.angle = angle % 360.0
        else:
            # a corner: the opposite corner stays, the picture keeps its
            # shape, and the corner follows the pointer
            k = int(mode[-1])
            from ..core.sketch import SketchImage
            ghost = SketchImage.from_dict(was)
            fixed = ghost.corners()[(k + 2) % 4]
            a, b = ghost.local(u, v)
            fa, fb = ghost.local(*fixed)
            scale = max(abs(a - fa) / max(ghost.width, 1e-9),
                        abs(b - fb) / max(ghost.height, 1e-9), 0.01)
            picture.width = ghost.width * scale
            picture.height = ghost.height * scale
            c, s = math.cos(math.radians(ghost.angle)), \
                math.sin(math.radians(ghost.angle))
            # the middle moves so the fixed corner stays where it was
            corner = ghost.corners()[k]
            du = (corner[0] - fixed[0]) * scale / 2.0
            dv = (corner[1] - fixed[1]) * scale / 2.0
            picture.x = fixed[0] + du
            picture.y = fixed[1] + dv
        self.status_changed.emit(
            "%s: %.1f x %.1f, at %.1f, %.1f, turned %.1f\u00b0"
            % (picture.name or "Picture", picture.width, picture.height,
               picture.x, picture.y, picture.angle))
        self.render()

    def edit_image(self, iid: int) -> bool:
        """Exact values for a picture: where its middle is, how wide, how
        far turned and how see-through."""
        picture = self.sketch.images.get(iid) if self.sketch else None
        if picture is None:
            return False
        dialog = QtWidgets.QDialog(self.viewport)
        dialog.setWindowTitle("Image Properties")
        form = QtWidgets.QFormLayout(dialog)

        def number(value, low, high, decimals=2, suffix=""):
            box = QtWidgets.QDoubleSpinBox(dialog)
            box.setRange(low, high)
            box.setDecimals(decimals)
            box.setValue(value)
            if suffix:
                box.setSuffix(suffix)
            return box
        x = number(picture.x, -1e6, 1e6)
        y = number(picture.y, -1e6, 1e6)
        width = number(picture.width, 0.01, 1e6)
        height = number(picture.height, 0.01, 1e6)
        keep = QtWidgets.QCheckBox("Keep its proportions", dialog)
        keep.setChecked(True)
        aspect = picture.height / max(picture.width, 1e-9)
        width.valueChanged.connect(
            lambda w: keep.isChecked() and height.setValue(w * aspect))
        height.valueChanged.connect(
            lambda h: keep.isChecked() and width.blockSignals(True)
            or width.setValue(h / aspect) or width.blockSignals(False))
        angle = number(picture.angle, -360.0, 360.0, 1, "\u00b0")
        see = QtWidgets.QSpinBox(dialog)
        see.setRange(0, 90)
        see.setSuffix(" %")
        see.setValue(int(round(picture.transparency * 100)))
        form.addRow("Middle X", x)
        form.addRow("Middle Y", y)
        form.addRow("Width", width)
        form.addRow("Height", height)
        form.addRow("", keep)
        form.addRow("Rotation", angle)
        form.addRow("Transparency", see)
        buttons = QtWidgets.QDialogButtonBox(
            QtWidgets.QDialogButtonBox.Ok | QtWidgets.QDialogButtonBox.Cancel,
            parent=dialog)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        form.addRow(buttons)
        if dialog.exec() != QtWidgets.QDialog.Accepted:
            return False
        self.begin_change()
        picture.x, picture.y = x.value(), y.value()
        picture.width, picture.height = width.value(), height.value()
        picture.angle = angle.value() % 360.0
        picture.transparency = see.value() / 100.0
        self._touch()
        return True

    def _image_items(self, sketch: Sketch, owner_key: str = "") -> list:
        """What the viewport needs to show a sketch's pictures."""
        items = []
        for picture in getattr(sketch, "images", {}).values():
            data = self.image_store.get(picture.image)
            if not data:
                continue
            corners = [sketch.plane.to_3d(*c) for c in picture.corners()]
            key = "%s|%s|%s" % (owner_key, picture.image, ",".join(
                "%.6f" % c for corner in corners for c in corner)
                + ",%.3f" % picture.transparency)
            items.append((key, corners, data, picture.transparency))
        return items

    def _render_images(self) -> None:
        s = self.sketch
        # a drawing sheet's sketch is drawn on the sheet, which shows no
        # pictures
        if s is None or not hasattr(self.viewport, "show_images"):
            return
        self.viewport.show_images("editor", self._image_items(s))
        for iid in getattr(self, "selected_images", []):
            picture = s.images.get(iid)
            if picture is None:
                continue
            outline = BRepBuilderAPI_MakePolygon()
            for corner in picture.corners():
                outline.Add(kernel.pnt(self._to3d(corner)))
            outline.Close()
            self.viewport.draw_shape(outline.Wire(), C.sketch_picked, 1.6,
                                     dashed=True)
            for name, at in self._image_grips(picture):
                self.viewport.draw_point(
                    self._to3d(at), C.sketch_picked,
                    5.5 if name == "rotate" else 4.5,
                    marker=(Aspect_TypeOfMarker.Aspect_TOM_O_POINT
                            if name == "rotate"
                            else Aspect_TypeOfMarker.Aspect_TOM_O))

    def text_at(self, u: float, v: float) -> Optional[int]:
        """The text whose box is under this point, if any."""
        if self.sketch is None:
            return None
        from ..core.sketch import point_in_polygon
        for tid in reversed(list(self.sketch.texts)):
            box = kernel.text_box(self.sketch, tid)
            if box and point_in_polygon((u, v), box):
                return tid
        return None

    # Inventor's Degrees of Freedom display: on each loose point an arrow
    # for every way it can still go, a curved one on each line that can
    # still turn, and one across each circle whose size is still free

    show_freedom = False

    def set_show_freedom(self, on: bool) -> None:
        self.show_freedom = bool(on)
        self.render()

    def freedom_marks(self) -> List[Tuple[str, Any]]:
        """What the display draws, worked out from the last solve:
        ("move", point id, direction), ("turn", line id) and ("size",
        circle id).  Read by the drawing and by tests alike."""
        s = self.sketch
        if s is None:
            return []
        marks: List[Tuple[str, Any]] = []
        for pid, ways in getattr(s, "free_motion", {}).items():
            if pid in s.points:
                for way in ways:
                    marks.append(("move", pid, way))
        for eid in sorted(getattr(s, "free_turn", ())):
            marks.append(("turn", eid, None))
        for eid in sorted(getattr(s, "free_radii", ())):
            if eid in s.entities:
                marks.append(("size", eid, None))
        return marks

    def _render_freedom(self) -> None:
        s, vp = self.sketch, self.viewport
        size = 20.0 * vp.pixel_scale()
        head = size * 0.35

        def polyline(points, closed=False):
            maker = BRepBuilderAPI_MakePolygon()
            for u, v in points:
                maker.Add(kernel.pnt(self._to3d((u, v))))
            if closed:
                maker.Close()
            return maker.Wire()

        def arrow_head(tip, way):
            ux, uy = way
            px, py = -uy, ux
            base = (tip[0] - ux * head, tip[1] - uy * head)
            return polyline([tip, (base[0] + px * head * 0.6,
                                   base[1] + py * head * 0.6),
                             (base[0] - px * head * 0.6,
                              base[1] - py * head * 0.6)], closed=True)

        shapes = []
        for kind, oid, way in self.freedom_marks():
            if kind == "move":
                p = s.points[oid]
                a = (p.x - way[0] * size, p.y - way[1] * size)
                b = (p.x + way[0] * size, p.y + way[1] * size)
                shapes.append(polyline([a, b]))
                shapes.append(arrow_head(b, way))
                shapes.append(arrow_head(a, (-way[0], -way[1])))
            elif kind == "turn":
                ent = s.entities[oid]
                a, b = (s.points[q] for q in ent.points[:2])
                mx, my = (a.x + b.x) / 2.0, (a.y + b.y) / 2.0
                along = math.atan2(b.y - a.y, b.x - a.x)
                arc = [(mx + size * math.cos(along + math.radians(t)),
                        my + size * math.sin(along + math.radians(t)))
                       for t in range(40, 141, 10)]
                shapes.append(polyline(arc))
                for end, back in ((arc[-1], arc[-2]), (arc[0], arc[1])):
                    dx, dy = end[0] - back[0], end[1] - back[1]
                    n = math.hypot(dx, dy) or 1.0
                    shapes.append(arrow_head(end, (dx / n, dy / n)))
            elif kind == "size":
                ent = s.entities[oid]
                c = s.points.get(ent.points[0]) if ent.points else None
                if c is None:
                    continue
                way = (math.sqrt(0.5), math.sqrt(0.5))
                r = ent.radius
                a = (c.x + way[0] * (r - size), c.y + way[1] * (r - size))
                b = (c.x + way[0] * (r + size), c.y + way[1] * (r + size))
                shapes.append(polyline([a, b]))
                shapes.append(arrow_head(b, way))
                shapes.append(arrow_head(a, (-way[0], -way[1])))
        if shapes:
            vp.draw_shape(kernel.compound(shapes), C.sketch_free, 1.6)

    def _render_texts(self) -> None:
        from OCP.TopAbs import TopAbs_EDGE
        s, vp = self.sketch, self.viewport
        plain = hasattr(vp, "draw_sketch_text")
        for tid, record in s.texts.items():
            picked = tid in self.selected_texts
            if picked:
                colour = C.sketch_picked
            elif s.point_constrained(record.point):
                colour = C.sketch_line
            else:
                colour = C.sketch_free
            if plain:
                # on a drawing sheet the text is shown as text: building
                # every field's letters as outlines made editing a title
                # block crawl
                anchor = s.points.get(record.point)
                if anchor is not None:
                    vp.draw_sketch_text(record, (anchor.x, anchor.y), colour)
                if picked:
                    box = kernel.text_box(s, tid)
                    if box:
                        outline = BRepBuilderAPI_MakePolygon()
                        for corner in box:
                            outline.Add(kernel.pnt(self._to3d(corner)))
                        outline.Close()
                        vp.draw_shape(outline.Wire(), colour, 1.0,
                                      dashed=True)
                continue
            letters = kernel.text_faces(s, tid)
            if letters:
                edges = kernel.explore(kernel.compound(letters), TopAbs_EDGE)
                vp.draw_shape(kernel.compound(edges), colour,
                              2.0 if picked else 1.4)
            box = kernel.text_box(s, tid)
            if box and (picked or not letters):
                outline = BRepBuilderAPI_MakePolygon()
                for corner in box:
                    outline.Add(kernel.pnt(self._to3d(corner)))
                outline.Close()
                vp.draw_shape(outline.Wire(), colour, 1.0, dashed=True)

    def delete_selected(self) -> None:
        if not self.active:
            return
        # a picked constraint goes on its own, leaving the geometry intact -
        # which is the whole point of being able to see them
        if self._picked_badge is not None:
            self.delete_constraint(self._picked_badge)
            return
        dims = [c for c in self.selected_dimensions
                if c in self.sketch.constraints]
        pictures = [i for i in getattr(self, "selected_images", [])
                    if i in getattr(self.sketch, "images", {})]
        if pictures:
            self.begin_change()
            for iid in pictures:
                self.sketch.remove_image(iid)
            self.selected_images = []
            if not self.selected_entities and not self.selected_points \
                    and not dims and not self.selected_texts:
                self._touch()
                return
        texts = [t for t in getattr(self, "selected_texts", [])
                 if t in self.sketch.texts]
        if texts:
            self.begin_change()
            for tid in texts:
                self.sketch.remove_text(tid)
            self.selected_texts = []
            if not self.selected_entities and not self.selected_points \
                    and not dims:
                self.clear_selection()
                self._touch()
                return
        if not self.selected_entities and not self.selected_points:
            if dims:
                self.delete_dimensions(dims)
            return
        from ..core import sketchedit
        picked = set(self.selected_points)
        going = [e.id for e in self.sketch.entities.values()
                 if e.id in self.selected_entities
                 or picked.intersection(e.points)]
        held = sketchedit.held_by_patterns(self.sketch, going)
        if held and not dims and held == set(going):
            self._complain(PATTERN_KEEPS)
            return
        self.begin_change()
        for cid in dims:
            self.sketch.remove_constraint(cid)
        for eid in going:
            if eid not in held:
                self.sketch.remove_entity(eid)
        self.clear_selection()
        self._touch()
        if held:
            self._complain(PATTERN_KEEPS)

    def project_one(self, sub_shape, construction: bool = False,
                    body=None, source=None) -> int:
        """Project a single picked edge or face onto the sketch.

        The same flattening the whole-body version does, handed one piece
        of geometry instead of all of it, which is what makes Project
        Geometry a thing you point at rather than a thing that happens to
        everything at once.
        """
        if not self.active or sub_shape is None:
            return 0
        from OCP.TopAbs import TopAbs_VERTEX
        if sub_shape.ShapeType() == TopAbs_VERTEX:
            # a corner comes in as a point of its own, not the lines
            # meeting at it
            return self._project_vertex(sub_shape)
        self.begin_change()
        # where it came from: given for a line of another sketch, found on
        # the body for a model edge
        if source is None:
            source = self._reference_for(sub_shape, body)
        made = self._project_geometry(sub_shape, construction, source)
        if made:
            self._touch()
        else:
            self.discard_change()
        return made

    def _project_vertex(self, vertex) -> int:
        """A model corner onto the sketch: one pinned point where it falls,
        nothing when a point is there already."""
        from OCP.BRep import BRep_Tool
        from OCP.TopoDS import TopoDS
        p = BRep_Tool.Pnt_s(TopoDS.Vertex_s(vertex))
        x, y = self.sketch.plane.to_2d((p.X(), p.Y(), p.Z()))
        if any(math.hypot(q.x - x, q.y - y) < 1e-9
               for q in self.sketch.points.values()):
            return 0
        self.begin_change()
        pid = self.sketch.add_point(x, y)
        self.sketch.points[pid].fixed = True
        self._touch()
        return 1

    def project_datum(self, kind: str, geometry, size: float) -> int:
        """Project an origin or work axis, plane or point onto the sketch.

        Inventor projects the origin's planes, axes and centre point the
        same way as model edges, and those are what a sketch is most often
        lined up on.  An axis lands as a line through the sketch, or as a
        point when it is seen end on; a plane as the line where it cuts the
        sketch, or as its outline when it lies flat to it; the centre point
        as a point.  They come in as construction, so a line right across
        the sketch never splits a profile, and pinned, as projections are.
        Returns how many pieces it made.
        """
        if not self.active or geometry is None:
            return 0
        s = self.sketch
        here = s.plane
        pieces: List[Tuple[str, Any]] = []

        def unit(v):
            length = math.sqrt(sum(c * c for c in v)) or 1.0
            return tuple(c / length for c in v)

        if kind == "point":
            pieces.append(("point", here.to_2d(geometry)))
        elif kind == "axis":
            o, d = geometry.origin, unit(geometry.direction)
            a = here.to_2d(tuple(o[i] - d[i] * size for i in range(3)))
            b = here.to_2d(tuple(o[i] + d[i] * size for i in range(3)))
            if math.dist(a, b) < 1e-6:
                pieces.append(("point", here.to_2d(o)))
            else:
                pieces.append(("line", (a, b)))
        elif kind == "plane":
            n1, n2 = unit(here.normal), unit(geometry.normal)
            d = (n1[1] * n2[2] - n1[2] * n2[1],
                 n1[2] * n2[0] - n1[0] * n2[2],
                 n1[0] * n2[1] - n1[1] * n2[0])
            if math.sqrt(sum(c * c for c in d)) < 1e-9:
                # flat to the sketch: its outline, seen from above
                corners = [geometry.to_3d(x * size, y * size)
                           for x, y in ((-1, -1), (1, -1), (1, 1), (-1, 1))]
                flat = [here.to_2d(c) for c in corners]
                for i in range(4):
                    pieces.append(("line", (flat[i], flat[(i + 1) % 4])))
            else:
                import numpy as np
                d = unit(d)
                o1, o2 = here.origin, geometry.origin
                rows = np.array([n1, n2, d], dtype=float)
                rhs = np.array([sum(n1[i] * o1[i] for i in range(3)),
                                sum(n2[i] * o2[i] for i in range(3)),
                                sum(d[i] * o2[i] for i in range(3))])
                p = np.linalg.solve(rows, rhs)
                a = here.to_2d(tuple(p[i] - d[i] * size for i in range(3)))
                b = here.to_2d(tuple(p[i] + d[i] * size for i in range(3)))
                pieces.append(("line", (a, b)))
        if not pieces:
            return 0

        self.begin_change()
        lines: List[int] = []
        made = 0
        for what, data in pieces:
            if what == "line":
                eid = s.add_line(data[0], data[1], construction=True,
                                 weld=False)
                for pid in s.entities[eid].points:
                    s.points[pid].fixed = True
                lines.append(eid)
                made += 1
            else:
                # the origin is already in every sketch; nothing to add
                if any(math.hypot(q.x - data[0], q.y - data[1]) < 1e-9
                       for q in s.points.values()):
                    continue
                pid = s.add_point(data[0], data[1])
                s.points[pid].fixed = True
                made += 1
        if lines:
            s.add_projection({}, lines, True)
        if made:
            self._touch()
        else:
            self.discard_change()
        return made

    def _reference_for(self, sub_shape, body):
        """A ShapeRef dict naming this edge on the body it belongs to.

        Without it the projection is a one-off copy; with it the sketch can
        find the same edge again after the model has moved and re-cast the
        shadow onto its new position.
        """
        if body is None or sub_shape is None:
            return None
        try:
            from OCP.TopAbs import TopAbs_EDGE, TopAbs_FACE
            from ..core.naming import ShapeRef

            kind = "edge"
            pool = kernel.explore(body, TopAbs_EDGE)
            index = _same_shape_index(pool, sub_shape)
            if index is None:
                kind = "face"
                pool = kernel.explore(body, TopAbs_FACE)
                index = _same_shape_index(pool, sub_shape)
            if index is None:
                return None
            return ShapeRef.capture(pool[index], kind, index,
                                    within=body).to_dict()
        except Exception:
            return None

    def project_geometry(self, shape, construction: bool = False) -> int:  # noqa: D401
        self.begin_change()
        return self._project_geometry(shape, construction)

    def _project_geometry(self, shape, construction: bool = False,
                          source=None) -> int:
        """Bring model edges onto the sketch plane as real sketch geometry.

        Everything is flattened along the plane normal, so an edge sitting at
        an angle projects to its shadow on the sketch - the same thing you
        would get by looking straight down at the model.
        """
        if not self.active or shape is None:
            return 0

        # pinned, because projected geometry is reference geometry, and
        # recorded with where it was cast from, so every later rebuild can
        # cast it again; recorded even with no source, since the record is
        # also what tells the solver its circles keep their radius
        from ..core.features import cast_onto
        record = cast_onto(self.sketch, shape, construction, source)
        if record is None:
            return 0
        self.last_projection = record
        self._touch()
        return len(record.entities)

    def toggle_construction(self) -> None:
        """Inventor's Construction: what is picked turns to construction
        and back; with nothing picked it is a mode, and what is drawn while
        it is on is construction, which never makes a profile."""
        if not self.active:
            return
        if not self.selected_entities:
            self.set_construction_mode(not self.construction)
            return
        self.begin_change()
        for eid in self.selected_entities:
            ent = self.sketch.entities[eid]
            ent.construction = not ent.construction
        self._touch()

    def set_construction_mode(self, on: bool) -> None:
        self.construction = bool(on)
        self._construction_from = (self.sketch._next_id
                                   if self.sketch is not None else 0)
        self._construction_sketch = id(self.sketch)
        self.construction_mode_changed.emit(self.construction)

    def _as_construction(self) -> None:
        """What was drawn since Construction went on, made construction."""
        if (not self.construction or self.sketch is None
                or getattr(self, "_construction_sketch", None)
                != id(self.sketch) or self.tool == "project"):
            return
        start = getattr(self, "_construction_from", 0)
        for eid, ent in self.sketch.entities.items():
            if eid >= start:
                ent.construction = True

    # -------------------------------------------------------------- render

    def _to3d(self, uv) -> Tuple[float, float, float]:
        return self.sketch.plane.to_3d(uv[0], uv[1])

    def render(self) -> None:
        """Draw the sketch again, in one frame.  It is taken down before it
        is drawn, and a picture put up half way asked for a frame of its
        own: an empty one, so the sketch blinked while anything in it was
        dragged."""
        frame = getattr(self.viewport, "one_frame", contextlib.nullcontext)
        with frame():
            self._render()

    def _render(self) -> None:
        # drawn at the scale the view has now: none owed for a zoom before
        self._rescale.stop()
        vp = self.viewport
        vp.clear_overlay()
        self._dim_labels = {}
        if self.sketch is None:
            vp.redraw()
            return

        self._render_references()
        self._render_images()
        s = self.sketch
        conflicting = set()
        for cid in s.conflicting:
            c = s.constraints.get(cid)
            if c:
                conflicting.update(c.entities)

        projected = s.projected_entities()
        unseen, their_points = s.unseen()
        # the glyph under the pointer lights up what it holds together
        about = s.constraints.get(self._hover_badge)
        pointed = set(about.entities) if about is not None else set()
        pointed_points = set(about.points) if about is not None else set()
        for eid, ent in s.entities.items():
            if eid in unseen:
                continue
            # white once the geometry is pinned down, purple while it can
            # still move - the same convention Inventor uses; and what came
            # from the model in its own colour, as Inventor's yellow
            if ent.construction:
                colour, width = C.sketch_construction, 1.4
            elif eid in projected:
                colour, width = C.sketch_projected, 2.4
            elif s.entity_constrained(eid):
                colour, width = C.sketch_line, 2.0
            else:
                colour, width = C.sketch_free, 2.0
            if eid in pointed:
                colour, width = C.sketch_hover, 3.4
            elif eid in self.selected_entities:
                colour, width = C.sketch_picked, 2.8
            elif eid in conflicting:
                colour, width = C.error, 2.4
            elif (eid == self._hover_entity
                  and not getattr(self, "_trim_piece", None)):
                colour, width = C.sketch_hover, 2.6
            edge = kernel._sketch_edge(s, eid)
            if edge is not None:
                vp.draw_shape(edge, colour, width, dashed=ent.construction,
                              on_top=True)

        piece = getattr(self, "_trim_piece", None)
        if piece and self.tool in ("trim", "extend"):
            shade = C.error if self.tool == "trim" else C.sketch_hover
            for a, b in zip(piece, piece[1:]):
                vp.draw_edge(self._to3d(a), self._to3d(b), shade, 3.0)

        # Points are drawn only when they matter: under the cursor, picked,
        # being dragged, or grounded.  Inventor shows a bare sketch as lines
        # alone, and a dot at every end is the difference between reading a
        # sketch and squinting at it.  Two kinds always matter, as they do
        # in Inventor: the centre of a circle or an arc, drawn as a cross,
        # and a point placed on its own, which is nothing but its dot.
        centres = {ent.points[0] for ent in s.entities.values()
                   if ent.kind in ("circle", "arc", "ellipse") and ent.points
                   and ent.id not in unseen}
        spline_verts = {pid for ent in s.entities.values()
                        if ent.kind in ("spline", "conic")
                        for pid in ent.points}
        used = {pid for ent in s.entities.values() for pid in ent.points}
        for pid, p in s.points.items():
            if pid in their_points:
                continue
            colour, size = None, 3.2
            marker = (Aspect_TypeOfMarker.Aspect_TOM_O_PLUS if p.origin
                      else Aspect_TypeOfMarker.Aspect_TOM_O)
            if pid in pointed_points:
                colour, size = C.sketch_hover, 6.0
            elif pid == self._drag_point:
                magnetised = self._magnet is not None
                colour = C.sketch_magnet if magnetised else C.sketch_drag
                size = 6.5 if magnetised else 5.5
            elif pid in self.selected_points:
                colour, size = C.sketch_picked, 5.0
            elif pid == self._hover_point:
                colour, size = C.sketch_hover, 4.5
            elif p.origin:
                colour, size = C.sketch_ground, 6.0
            elif p.fixed:
                colour, size = C.sketch_fixed, 4.5
            elif pid in centres:
                colour = (C.sketch_line if s.point_constrained(pid)
                          else C.sketch_free)
                size, marker = 3.5, Aspect_TypeOfMarker.Aspect_TOM_PLUS
            elif pid in spline_verts:
                # Smooth splines/conics have no visual corners at their fit
                # vertices, so show a minimalistic handle in sketch edit mode
                # that can be spotted and dragged directly.
                owners = [eid for eid, ent in s.entities.items()
                          if ent.kind in ("spline", "conic")
                          and pid in ent.points]
                if owners and all(s.entities[e].construction for e in owners):
                    colour = C.sketch_construction
                elif owners and all(e in projected for e in owners):
                    colour = C.sketch_projected
                elif s.point_constrained(pid):
                    colour = C.sketch_line
                else:
                    colour = C.sketch_free
                size, marker = 2.8, Aspect_TypeOfMarker.Aspect_TOM_O_POINT
            elif pid not in used:
                colour = (C.sketch_line if s.point_constrained(pid)
                          else C.sketch_free)
                size, marker = 5.0, Aspect_TypeOfMarker.Aspect_TOM_POINT
            if colour is None:
                continue
            vp.draw_point(self._to3d((p.x, p.y)), colour, size, marker=marker)

        # a ring round the point being mated to, so it is obvious which one
        if self._magnet is not None and self._magnet in s.points:
            target = s.points[self._magnet]
            self._draw_magnet_ring((target.x, target.y))

        for c in s.constraints.values():
            if c.is_dimension:
                # a picked dimension shows it is picked, the way a picked
                # constraint glyph does, so Delete is plainly about it
                self._render_dimension(
                    c, colour=(C.sketch_picked
                               if c.id in self.selected_dimensions else None))

        if s.texts:
            self._render_texts()
        if getattr(self, "show_freedom", False):
            self._render_freedom()

        self._badges = self._badge_layout()
        for cid, position, symbol in self._badges:
            if cid == self.selected_constraint:
                colour = C.sketch_picked
            elif cid == self._hover_badge:
                colour = C.sketch_hover
            else:
                # as light on dark, or dark on light, as words are: they
                # are to be read at a glance, and a dimension is not one
                colour = C.text
            kind = self.sketch.constraints[cid].kind \
                if cid in self.sketch.constraints else ""
            drawn = None
            if kind in CONSTRAINT_ICONS and hasattr(vp, "draw_icon"):
                # a line glyph in one colour, as Inventor's, the same
                # colours the letters had: dim, hovered or picked
                drawn = vp.draw_icon(CONSTRAINT_ICONS[kind],
                                     self._to3d(position), colour, 24.0)
            if drawn is None:
                vp.draw_text(symbol, self._to3d(position), colour, 14.0)

        vp.redraw()

    def _draw_magnet_ring(self, centre: Tuple[float, float]) -> None:
        """A ring round the point about to be mated, drawn at a fixed size."""
        radius = 7.0 * self.viewport.pixel_scale()
        steps = 20
        previous = None
        for i in range(steps + 1):
            angle = 2.0 * math.pi * i / steps
            here = (centre[0] + radius * math.cos(angle),
                    centre[1] + radius * math.sin(angle))
            if previous is not None:
                self.viewport.draw_edge(self._to3d(previous), self._to3d(here),
                                        C.sketch_magnet, 1.6)
            previous = here

    def _dimension_anchor(self, c: Constraint) -> Optional[Tuple[float, float]]:
        s = self.sketch
        if s is None:
            return None
        try:
            if c.kind in ("radius", "diameter", "radial_gap"):
                ent = s.entities[c.entities[0]]
                centre = s.points[ent.points[0]]
                return (centre.x, centre.y)
            if c.kind == "distance_pl":
                return self._perpendicular_mid(c.points)
            if c.kind == "angle":
                ent = s.entities[c.entities[0]]
                a = s.points[ent.points[0]]
                return (a.x, a.y)
            a = s.points[c.points[0]]
            b = s.points[c.points[1]]
            return ((a.x + b.x) / 2.0, (a.y + b.y) / 2.0)
        except (KeyError, IndexError):
            return None

    def _square_offset(self, c: Constraint) -> Tuple[float, float]:
        """A dimension's label offset, turned with what it measures.

        The offset is kept as a plain step on the sketch, square to the
        line when it was placed.  Drag the line round and that step no
        longer was, so the witness lines leaned until the label itself was
        dragged.  It is turned to stay square, the same distance out on the
        same side, and kept that way so it saves as it is drawn.
        """
        off = c.label_offset
        s = self.sketch
        try:
            if c.kind == "distance":
                ux, uy = self._points_direction(c.points[0], c.points[1])
                ax, ay = -uy, ux                     # square to the line
            elif c.kind == "distance_pl":
                ax, ay = self._points_direction(c.points[1], c.points[2])
            else:
                return off
        except (KeyError, IndexError):
            return off
        reach = math.hypot(off[0], off[1])
        if reach < 1e-12:
            return off
        along = off[0] * ax + off[1] * ay
        if s is not None and abs(abs(along) - reach) < 1e-9:
            return off                               # already square
        reach = math.copysign(reach, along or 1.0)
        squared = (ax * reach, ay * reach)
        c.label_offset = squared
        return squared

    def _dimension_value(self, c: Constraint) -> float:
        if self.sketch is not None and hasattr(self.sketch, "measure"):
            return self.sketch.measure(c)
        s = self.sketch
        try:
            if c.kind in ("radius", "diameter"):
                ent = s.entities[c.entities[0]]
                return ent.radius * (2.0 if c.kind == "diameter" else 1.0)
            if c.kind == "radial_gap":
                return abs(s.entities[c.entities[1]].radius
                           - s.entities[c.entities[0]].radius)
            if c.kind == "distance_pl":
                return abs(self._perpendicular(c.points[0], c.points[1],
                                               c.points[2]))
            if c.kind == "angle":
                if len(c.entities) == 1:
                    ux, uy = self._line_direction(c.entities[0])
                    return math.degrees(math.atan2(uy, ux)) % 360.0
                return self._angle_between(c.entities[0], c.entities[1],
                                           getattr(c, "flip", False))
            a = s.points[c.points[0]]
            b = s.points[c.points[1]]
            if c.kind == "distance_x":
                return abs(b.x - a.x)
            if c.kind == "distance_y":
                return abs(b.y - a.y)
            return math.hypot(b.x - a.x, b.y - a.y)
        except (KeyError, IndexError):
            return c.value

    def _dimension_label(self, c: Constraint) -> str:
        """What a dimension says, by how the sketch is set to show them."""
        value = self._dimension_value(c)
        # it says only its size, as in Inventor: how it is drawn says it is
        # a radius, a diameter or an angle.  Only the diameter about an
        # axis, drawn as any distance is, is marked as one
        prefix = "ø" if getattr(c, "linear_diameter", False) else ""
        shown = prefix + self._shown(c.kind, value)
        written = (unitlib.for_display(
            c.expression, self.units,
            unitlib.ANGLE if c.kind == "angle" else unitlib.LENGTH)
            if c.expression else "")
        mode = getattr(self, "dim_display", "value")
        if mode == "name" and c.name:
            text = c.name
        elif mode == "expression":
            text = written or shown
        elif mode == "both" and c.name:
            text = "%s = %s" % (c.name, shown)
        elif written and c.driving:
            text = "%s  (%s)" % (shown, written)
        else:
            text = shown
        if not c.driving:
            # driven: it reads the geometry rather than holding it, and
            # says so the way Inventor does, in brackets
            text = "(%s)" % text
        return text

    def _lay_out_dimension(self, c: Constraint, offset,
                           text: str) -> Optional[dimlines.Layout]:
        """The lines of a dimension, its arrows, and where its value goes."""
        s = self.sketch
        anchor = self._dimension_anchor(c)
        if anchor is None:
            return None
        off = offset if offset is not None else self._square_offset(c)
        wanted = (anchor[0] + off[0], anchor[1] + off[1])
        px = max(self.viewport.pixel_scale(), 1e-12)
        box = self._dimension_text_box(text)

        def at(pid):
            return (s.points[pid].x, s.points[pid].y)

        if c.kind in ("radius", "diameter"):
            if math.hypot(off[0], off[1]) < 1e-9:
                # never placed (a part saved before they were): out past
                # the rim, not on the centre
                off = self._radial_offset(c)
            return dimlines.radial(anchor, s.entities[c.entities[0]].radius,
                                   off, box, px, c.kind == "diameter")
        if c.kind == "radial_gap":
            # measured along one ray from the shared centre, from the inner
            # circle out to the outer
            inner, outer = (s.entities[e].radius for e in c.entities[:2])
            return dimlines.ring(anchor, inner, outer, off, box, px)
        if c.kind == "angle":
            sides = [tuple(at(p) for p in s.entities[e].points[:2])
                     for e in c.entities]
            if len(sides) == 1:
                # a lone line, from the horizontal through its start
                return dimlines.angle(
                    sides[0][0], 0.0,
                    math.radians(self._dimension_value(c)),
                    (None, sides[0]), wanted, box, px)
            corner = dimlines.crossing(*sides)
            sweep = math.radians(self._dimension_value(c))
            if corner is None:
                # parallel: no corner to put an arc on, so by its lines
                corner = sides[0][0]
            ux, uy = self._line_direction(c.entities[0])
            return dimlines.angle(corner, math.atan2(uy, ux), sweep, sides,
                                  wanted, box, px)

        if c.kind == "distance_pl":
            a, b = self._perpendicular_ends(c.points)
            if c.linear_diameter:
                # right across, to as far the other side of the axis
                b = (2.0 * b[0] - a[0], 2.0 * b[1] - a[1])
        else:
            a, b = at(c.points[0]), at(c.points[1])
        if math.hypot(off[0], off[1]) < 1e-9:
            # never placed: a little way out, not on what it measures
            ux, uy = {"distance_x": (1.0, 0.0), "distance_y": (0.0, 1.0)}.get(
                c.kind) or dimlines._between(a, b)[0]
            out = (-uy, ux) if box.forward((-uy, ux)) else (uy, -ux)
            reach = self.LABEL_CLEARANCE * px
            off = (out[0] * reach, out[1] * reach)
            wanted = (anchor[0] + off[0], anchor[1] + off[1])
        if c.label_along:
            way = dimlines._between(*self._measured_ends(c.kind, c.points))[0]
            wanted = (wanted[0] + way[0] * c.label_along,
                      wanted[1] + way[1] * c.label_along)
        # A horizontal or vertical dimension is not drawn along the line
        # between the two points - it is drawn along the axis it
        # measures, with the witness lines running out to meet it.
        if c.kind == "distance_x":
            first, second = (a[0], wanted[1]), (b[0], wanted[1])
        elif c.kind == "distance_y":
            first, second = (wanted[0], a[1]), (wanted[0], b[1])
        else:
            first = (a[0] + off[0], a[1] + off[1])
            second = (b[0] + off[0], b[1] + off[1])
        return dimlines.linear(a, b, first, second, wanted, box, px)

    def _lost_edge(self, c: Constraint) -> bool:
        """Does a dimension run to an edge the part no longer has?"""
        s = self.sketch
        for record in s.projections if s is not None else ():
            if record.unseen and record.stale:
                for e in record.entities:
                    if e in c.entities or e in s.entities and set(
                            s.entities[e].points) & set(c.points):
                        return True
        return False

    def _render_dimension(self, c: Constraint, offset=None,
                          preview: bool = False,
                          colour: Optional[str] = None):
        """Draw one dimension; returns where its label went, in 3D."""
        vp = self.viewport
        if colour is None and not preview and self._lost_edge(c):
            colour = C.warn         # the edge it ran to is gone
        colour = colour or (C.sketch_preview if preview else C.sketch_dim)
        text = self._dimension_label(c)
        try:
            laid = self._lay_out_dimension(c, offset, text)
        except (KeyError, IndexError):
            return None
        if laid is None:
            return None
        # one shape for the lot: a sketch full of them is a few hundred
        # lines otherwise, each a thing of its own to the viewer
        drawn = TopoDS_Compound()
        builder = BRep_Builder()
        builder.MakeCompound(drawn)
        for stroke in laid.strokes:
            for a, b in zip(stroke, stroke[1:]):
                p, q = self._to3d(a), self._to3d(b)
                if math.dist(p, q) > 1e-7:
                    builder.Add(drawn, BRepBuilderAPI_MakeEdge(
                        kernel.pnt(p), kernel.pnt(q)).Edge())
        vp.draw_shape(drawn, colour, 1.2, preview=preview)
        vp.draw_text(text, self._to3d(laid.text), colour, self.LABEL_HEIGHT,
                     preview=preview, centred=True)
        corner = self._dimension_text_box(text).corner(laid.text)
        if not preview:
            # what was written and where, so the whole label can be clicked
            # and not only the spot it starts at (GitHub #42)
            self.__dict__.setdefault("_dim_labels", {})[c.id] = (
                text, tuple(corner))
        return self._to3d(corner)

    def _redraw_dimensions(self) -> None:
        """The zoom changed: every dimension on show at its size again."""
        if self.active:
            self.render()
            if self._dim_target is not None:
                self._render_preview()
            return
        overlay = getattr(self.viewport, "_overlay", None)
        shown, self._dims_shown = self._dims_shown, []
        if not shown or overlay is None:
            return
        there = {id(ais) for ais in overlay}
        for sketch, units, colour, drawn in shown:
            # an overlay cleared since took them with it, for good reason
            if not drawn or any(id(ais) not in there for ais in drawn):
                continue
            gone = {id(ais) for ais in drawn}
            self.viewport.remove_drawn(drawn)
            overlay[:] = [ais for ais in overlay if id(ais) not in gone]
            self._draw_reference_dimensions(sketch, units, colour)
        self.viewport.redraw()

    # -- other sketches, shown for reference -------------------------------

    def draw_reference(self, sketch: Sketch, units: Optional[str] = None,
                       colour: Optional[str] = None,
                       construction_only: bool = False
                       ) -> List[Tuple[str, Tuple[float, float, float], str]]:
        """Draw another sketch faintly, dimensions and all.

        A sketch left visible keeps its dimensions on show, as in Inventor,
        so a size can be read straight off it, or clicked while typing a
        value in the sketch being edited to reuse it.  Drawn with the
        editor's own dimension code, on the other sketch's own plane, by
        lending it that sketch for the length of the call.

        Returns (name, label position in 3D, value as text) for each
        dimension drawn, which is what clicking one needs.
        """
        vp = self.viewport
        lift = (vp.reference_lift(sketch.plane)
                if hasattr(vp, "reference_lift") else None)
        unseen = sketch.unseen()[0]
        for eid, ent in sketch.entities.items():
            if eid in unseen or construction_only and not ent.construction:
                continue
            edge = kernel._sketch_edge(sketch, eid)
            if edge is not None:
                vp.draw_shape(edge.Moved(lift) if lift else edge, colour or (
                    C.sketch_construction if ent.construction
                    else C.sketch_reference), 1.2,
                    dashed=ent.construction)

        if construction_only:
            return []
        return self._draw_reference_dimensions(sketch, units, colour)

    def _draw_reference_dimensions(self, sketch: Sketch, units, colour
                                   ) -> List[Tuple[str, Tuple[float, float,
                                                              float], str]]:
        labels = []
        own, own_units = self.sketch, self._units_override
        overlay = getattr(self.viewport, "_overlay", None)
        before = len(overlay) if overlay is not None else 0
        self.sketch = sketch
        if units:
            self._units_override = units
        try:
            for c in sketch.constraints.values():
                if not c.is_dimension:
                    continue
                try:
                    where = self._render_dimension(
                        c, colour=colour or C.sketch_reference_dim)
                    text = self._dimension_text(c)
                except (KeyError, IndexError):
                    continue
                if where is not None and c.name:
                    labels.append((c.name, where, text))
        finally:
            self.sketch = own
            self._units_override = own_units
        if own is None and overlay is not None and len(overlay) > before:
            there = {id(ais) for ais in overlay}
            self._dims_shown = [
                one for one in self._dims_shown
                if one[3] and id(one[3][0]) in there]
            self._dims_shown.append((sketch, units, colour,
                                     list(overlay[before:])))
        return labels

    def _render_references(self) -> None:
        self._reference_labels = []
        for sketch in self.references:
            if sketch is not self.sketch:
                self._reference_labels += self.draw_reference(sketch)

    def _reference_at(self, u: float, v: float):
        """(name, value) of another sketch's dimension under a click."""
        vp = self.viewport
        x, y = vp.project(self._to3d((u, v)))
        for name, where, text in self._reference_labels:
            lx, ly = vp.project(where)
            if math.hypot(lx - x, ly - y) <= REFERENCE_PICK_PIXELS:
                return name, text
        return None

    def _insert_reference_name(self, u: float, v: float) -> bool:
        """Put the name of another sketch's dimension, clicked, in the box."""
        if not self._reference_labels:
            return False
        vp = self.viewport
        x, y = vp.project(self._to3d((u, v)))
        for name, where, text in self._reference_labels:
            lx, ly = vp.project(where)
            if math.hypot(lx - x, ly - y) <= REFERENCE_PICK_PIXELS:
                self.value_popup.insert(name)
                self.hint_changed.emit(
                    "%s is %s. Finish the expression and press Enter."
                    % (name, text))
                return True
        return False

    def _render_preview(self) -> None:
        vp = self.viewport
        vp.clear_preview()
        if self.sketch is None:
            vp.redraw()
            return

        if self.form is not None:
            self.form.draw(vp)

        if self._dim_target is not None:
            self._preview_dimension()
            vp.draw_point(self._to3d(self._cursor), C.sketch_preview, 5.0,
                          preview=True)
            vp.redraw()
            return

        if self._dim_placed is not None and self.value_popup.isVisible():
            # put down, its value being typed: it stays where it was put
            self._preview_dimension(*self._dim_placed)

        if self._box_start is not None and self._box_end is not None:
            self._preview_box()
            vp.redraw()
            return

        cur = self._resolved_cursor(self._cursor)
        colour = C.sketch_preview

        # every rubber-band edge below must be preview=True, or it lands in
        # the persistent overlay and leaves a ghost behind on the next move
        if self.tool == "line" and self._pending:
            vp.draw_edge(self._to3d(self._pending[-1]), self._to3d(cur),
                         colour, 1.8, preview=True)
        elif self.tool == "rect" and self._pending:
            a = self._pending[0]
            corners = [a, (cur[0], a[1]), cur, (a[0], cur[1])]
            for i in range(4):
                vp.draw_edge(self._to3d(corners[i]),
                             self._to3d(corners[(i + 1) % 4]), colour, 1.6,
                             preview=True)
        elif self.tool == "circle" and self._pending:
            self._preview_circle(self._pending[0], math.dist(self._pending[0], cur),
                                 colour)
        elif self.tool == "ellipse" and self._pending:
            centre = self._pending[0]
            if len(self._pending) == 1:
                vp.draw_edge(self._to3d(centre), self._to3d(cur), colour, 1.4,
                             preview=True)
                self._preview_ellipse(centre, cur,
                                      math.dist(centre, cur) * 0.5, colour)
            else:
                end = self._pending[1]
                vp.draw_edge(self._to3d(centre), self._to3d(end), colour, 1.2,
                             preview=True)
                self._preview_ellipse(centre, end,
                                      self._ellipse_minor(centre, end, cur),
                                      colour)
        elif self.tool == "polygon" and self._pending:
            centre = self._pending[0]
            r = math.dist(centre, cur)
            rot = math.atan2(cur[1] - centre[1], cur[0] - centre[0])
            sides = self._polygon_sides()
            r, rot = self._polygon_corner(r, rot, sides)
            pts = [(centre[0] + r * math.cos(rot + 2 * math.pi * i / sides),
                    centre[1] + r * math.sin(rot + 2 * math.pi * i / sides))
                   for i in range(sides)]
            for i in range(sides):
                vp.draw_edge(self._to3d(pts[i]),
                             self._to3d(pts[(i + 1) % sides]),
                             colour, 1.6, preview=True)
        elif self.tool == "arc" and self._pending:
            if len(self._pending) == 1:
                vp.draw_edge(self._to3d(self._pending[0]), self._to3d(cur),
                             colour, 1.4, preview=True)
            else:
                centre, start = self._pending[0], self._pending[1]
                self._preview_arc(centre, math.dist(centre, start), start, cur,
                                  colour)
        elif self.tool == "circle_2pt" and self._pending:
            a = self._pending[0]
            self._preview_circle(((a[0] + cur[0]) / 2.0, (a[1] + cur[1]) / 2.0),
                                 math.dist(a, cur) / 2.0, colour)
        elif self.tool in ("circle_3pt", "arc_3pt") and self._pending:
            if len(self._pending) == 1:
                vp.draw_edge(self._to3d(self._pending[0]), self._to3d(cur),
                             colour, 1.4, preview=True)
            else:
                a, b = self._pending[0], self._pending[1]
                found = _circle_through(a, cur, b) if self.tool == "arc_3pt" \
                    else _circle_through(a, b, cur)
                if found is not None and self.tool == "circle_3pt":
                    self._preview_circle(found[0], found[1], colour)
                elif found is not None:
                    self._preview_arc_through(found[0], found[1], a, cur, b,
                                              colour)
        elif self.tool == "arc_tangent" and self._pending:
            _pid, _eid, start, t = self._pending[0]
            arc = self._tangent_arc(start, t, cur)
            if arc is not None:
                centre, radius, a0, a1, _f = arc
                self._preview_arc(centre, radius,
                                  (centre[0] + radius * math.cos(a0),
                                   centre[1] + radius * math.sin(a0)),
                                  (centre[0] + radius * math.cos(a1),
                                   centre[1] + radius * math.sin(a1)), colour)
        elif self.tool == "slot" and self._pending:
            if len(self._pending) == 1:
                vp.draw_edge(self._to3d(self._pending[0]), self._to3d(cur),
                             colour, 1.6, preview=True)
            else:
                p1, p2 = self._pending[0], self._pending[1]
                width = 2.0 * _dist_point_segment(cur, p1, p2)
                self._preview_slot(p1, p2, width, colour)
        elif self.tool in VARIANT_PREVIEWS and self._pending:
            self._preview_variant(cur, colour)
        elif self.tool == "offset" and self._pending:
            self._preview_offset(colour)
        elif self.tool == "spline" and self._pending:
            pts = self._pending + [cur]
            for i in range(len(pts) - 1):
                vp.draw_edge(self._to3d(pts[i]), self._to3d(pts[i + 1]),
                             colour, 1.4, preview=True, dashed=True)

        self._preview_clicked()

        # A snap is shown by a small cross on the exact spot it took, which
        # matters most for what is not geometry you can see - a midpoint, a
        # point on a curve, a grid point.  Small, because a ring the size of
        # a fingertip hides the very spot it is pointing at.
        if self._snap_info:
            hit = getattr(self, "_snap_hit", None)
            model = (hit is not None and hit[0].startswith("model ")
                     and hit[1] < len(self._model_snap_points()))
            if model:
                # the model edge it would bring in, picked out, and a marker
                # on the corner or the middle it is latched to
                edge = self._model_snap_points()[hit[1]][2]
                if edge is not None:
                    vp.draw_shape(edge, C.sketch_hover, 2.4, preview=True)
            is_mid = self._snap_info in ("midpoint", "model mid")
            if is_mid:
                # Distinct CAD midpoint glyph: equilateral triangle + dot + 'M'
                scale = vp.pixel_scale() or 0.25
                r = 7.0 * scale
                tri = [
                    (cur[0], cur[1] + r),
                    (cur[0] - r * 0.866, cur[1] - r * 0.5),
                    (cur[0] + r * 0.866, cur[1] - r * 0.5),
                ]
                for i in range(3):
                    vp.draw_edge(self._to3d(tri[i]),
                                 self._to3d(tri[(i + 1) % 3]),
                                 C.sketch_hover, 2.0, preview=True)
                if self._point_on:
                    self._draw_carried(cur)
                else:
                    vp.draw_point(self._to3d(cur), C.sketch_hover, 3.6,
                                  preview=True,
                                  marker=Aspect_TypeOfMarker.Aspect_TOM_BALL)
                vp.draw_text("M", self._to3d((cur[0] + 10.0 * scale,
                                              cur[1] + 7.0 * scale)),
                             C.sketch_hover, 13.0, preview=True)
            elif self._point_on:
                self._draw_carried(cur)
            else:
                discrete = (model or self._snap_info
                            in ("point", "centre", "origin", "quadrant"))
                vp.draw_point(self._to3d(cur), C.sketch_hover,
                              3.2 if discrete else 2.6, preview=True,
                              marker=(Aspect_TypeOfMarker.Aspect_TOM_O
                                      if discrete
                                      else Aspect_TypeOfMarker.Aspect_TOM_X))
        vp.redraw()

    def _preview_clicked(self) -> None:
        """A point where each click so far went, the pointer's own yellow:
        what the shape being drawn hangs from."""
        if self.tool in PICKERS or self.tool in FROM_LINES:
            return
        for spot in self._pending:
            if not (len(spot) == 2 and all(
                    isinstance(c, (int, float)) for c in spot)):
                continue
            self._draw_dot(spot, POINT_LOOSE)

    def _draw_carried(self, spot) -> None:
        """The pointer's point, on what it has jumped to: green on
        something it will be tied to, and as it was on the grid or in line
        with the last point, which tie it to nothing."""
        loose = self._snap_info in ("grid", "horizontal", "vertical")
        self._draw_dot(spot, POINT_LOOSE if loose else POINT_TIED)

    def _draw_dot(self, spot, colour) -> None:
        ball = Aspect_TypeOfMarker.Aspect_TOM_BALL
        at = self._to3d(spot)
        # dark round it, to be seen on any background
        self.viewport.draw_point(at, "#202020", 3.9, preview=True,
                                 marker=ball)
        dot = self.viewport.draw_point(at, colour, 3.0, preview=True,
                                       marker=ball)
        # and over the axes, which cross the origin
        self.viewport.on_top([dot])

    def _preview_diagonals(self, corners, colour) -> None:
        """Corner to corner through the middle: the lines a rectangle made
        from its centre is given to hold it there."""
        for a, b in ((0, 2), (1, 3)):
            self.viewport.draw_edge(self._to3d(corners[a]),
                                    self._to3d(corners[b]), colour, 1.2,
                                    preview=True, dashed=True)

    def _preview_box(self) -> None:
        """Draw the rubber band: filled, red for a window, green crossing.

        The same colours as the box in a part or an assembly, so the two
        directions mean the same thing everywhere.
        """
        rect = self._box_rect()
        if rect is None:
            return
        crossing = self._box_crossing()
        vp = self.viewport
        colour = vp.BOX_CROSSING if crossing else vp.BOX_WINDOW
        x0, y0, x1, y1 = rect
        corners = [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
        if x1 - x0 > 1e-9 and y1 - y0 > 1e-9:
            vp.draw_fill([self._to3d(c) for c in corners], colour,
                         vp.BOX_FILL)
        for i in range(4):
            edge = vp.draw_edge(
                self._to3d(corners[i]), self._to3d(corners[(i + 1) % 4]),
                colour, 1.3, preview=True, dashed=crossing)
            if edge is not None:
                edge.SetZLayer(vp.TOPMOST_LAYER)

    def _preview_dimension(self, target=None, offset=None,
                           along=None) -> None:
        """Show the dimension following the cursor before it is placed, or
        the one given, put down at ``offset``."""
        if target is None:
            target, offset = self._dim_target, self._dim_offset
        if target is None:
            return
        ghost = Constraint(id=-1, kind=target["kind"],
                           points=list(target["points"]),
                           entities=list(target["entities"]),
                           value=target["current"],
                           flip=bool(target.get("flip")),
                           label_along=self._dim_along if along is None
                           else along)
        self._render_dimension(ghost, offset, preview=True)

    def _preview_circle(self, centre, radius, colour) -> None:
        if radius < 1e-7:
            return
        segments = 48
        prev = None
        for i in range(segments + 1):
            a = 2 * math.pi * i / segments
            p = (centre[0] + radius * math.cos(a), centre[1] + radius * math.sin(a))
            if prev is not None:
                self.viewport.draw_edge(self._to3d(prev), self._to3d(p),
                                        colour, 1.6, preview=True)
            prev = p

    def _preview_arc(self, centre, radius, start, end, colour) -> None:
        if radius < 1e-7:
            return
        a0 = math.atan2(start[1] - centre[1], start[0] - centre[0])
        a1 = math.atan2(end[1] - centre[1], end[0] - centre[0])
        while a1 <= a0:
            a1 += 2 * math.pi
        segments = 40
        prev = None
        for i in range(segments + 1):
            a = a0 + (a1 - a0) * i / segments
            p = (centre[0] + radius * math.cos(a), centre[1] + radius * math.sin(a))
            if prev is not None:
                self.viewport.draw_edge(self._to3d(prev), self._to3d(p),
                                        colour, 1.6, preview=True)
            prev = p

    def _preview_polygon(self, corners, colour) -> None:
        for i in range(len(corners)):
            self.viewport.draw_edge(self._to3d(corners[i]),
                                    self._to3d(corners[(i + 1) % len(corners)]),
                                    colour, 1.6, preview=True)

    def _preview_guide(self, a, b, colour) -> None:
        """A thin line for a click still to come: a centre line, a radius."""
        if math.dist(a, b) > 1e-9:
            self.viewport.draw_edge(self._to3d(a), self._to3d(b), colour, 1.2,
                                    preview=True, dashed=True)

    def _preview_arc_angles(self, centre, radius, a0, a1, colour) -> None:
        if radius < 1e-7:
            return
        segments = 40
        prev = None
        for i in range(segments + 1):
            a = a0 + (a1 - a0) * i / segments
            p = (centre[0] + radius * math.cos(a),
                 centre[1] + radius * math.sin(a))
            if prev is not None:
                self.viewport.draw_edge(self._to3d(prev), self._to3d(p),
                                        colour, 1.6, preview=True)
            prev = p

    def _preview_arc_through(self, centre, radius, start, through, end,
                             colour) -> None:
        """The arc from start to end that passes the middle point."""
        a0 = math.atan2(start[1] - centre[1], start[0] - centre[0])
        am = math.atan2(through[1] - centre[1], through[0] - centre[0])
        a1 = math.atan2(end[1] - centre[1], end[0] - centre[0])
        turn = 2.0 * math.pi
        to_middle, to_end = (am - a0) % turn, (a1 - a0) % turn
        if to_middle <= to_end:
            self._preview_arc_angles(centre, radius, a0, a0 + to_end, colour)
        else:
            self._preview_arc_angles(centre, radius, a0, a0 - (turn - to_end),
                                     colour)

    def _preview_arc_slot(self, centre, radius, start, end, edge,
                          colour) -> None:
        """The slot _build_arc_slot would make, or its centre arc so far."""
        a0, a1 = self._slot_angles(centre, start, end)
        r = abs(math.dist(centre, edge) - radius)
        if r < 1e-7 or radius <= r:
            self._preview_arc_angles(centre, radius, a0, a1, colour)
            return
        self._preview_arc_angles(centre, radius + r, a0, a1, colour)
        self._preview_arc_angles(centre, radius - r, a0, a1, colour)
        for angle, outward in ((a0, False), (a1, True)):
            cap = (centre[0] + radius * math.cos(angle),
                   centre[1] + radius * math.sin(angle))
            if outward:
                self._preview_arc_angles(cap, r, angle, angle + math.pi,
                                         colour)
            else:
                self._preview_arc_angles(cap, r, angle + math.pi,
                                         angle + 2.0 * math.pi, colour)

    def _preview_variant(self, cur, colour) -> None:
        """Live shape for the rectangle and slot variants.

        Each one draws what the next click would make, worked out the same
        way its tool works it out, so nothing is ever clicked blind.
        """
        tool, pending = self.tool, self._pending
        if tool == "rect3":
            if len(pending) == 1:
                self.viewport.draw_edge(self._to3d(pending[0]),
                                        self._to3d(cur), colour, 1.6,
                                        preview=True)
                return
            corners = self._rect_corners(pending[0], pending[1], cur)
            if corners:
                self._preview_polygon(corners, colour)
        elif tool == "rect_centre":
            c = pending[0]
            half = (cur[0] - c[0], cur[1] - c[1])
            corners = [(c[0] - half[0], c[1] - half[1]),
                       (c[0] + half[0], c[1] - half[1]),
                       (c[0] + half[0], c[1] + half[1]),
                       (c[0] - half[0], c[1] + half[1])]
            self._preview_polygon(corners, colour)
            self._preview_diagonals(corners, colour)
        elif tool == "rect3_centre":
            centre = pending[0]
            edge = pending[1] if len(pending) > 1 else cur
            mirror = (2.0 * centre[0] - edge[0], 2.0 * centre[1] - edge[1])
            if len(pending) == 1:
                self._preview_guide(mirror, cur, colour)
                return
            dx, dy = edge[0] - centre[0], edge[1] - centre[1]
            half = math.hypot(dx, dy)
            if half < 1e-7:
                return
            ux, uy = dx / half, dy / half
            nx, ny = -uy, ux
            wide = abs((cur[0] - centre[0]) * nx + (cur[1] - centre[1]) * ny)
            if wide < 1e-7:
                self._preview_guide(mirror, edge, colour)
                return
            corners = [
                (centre[0] - ux * half - nx * wide,
                 centre[1] - uy * half - ny * wide),
                (centre[0] + ux * half - nx * wide,
                 centre[1] + uy * half - ny * wide),
                (centre[0] + ux * half + nx * wide,
                 centre[1] + uy * half + ny * wide),
                (centre[0] - ux * half + nx * wide,
                 centre[1] - uy * half + ny * wide)]
            self._preview_polygon(corners, colour)
            self._preview_diagonals(corners, colour)
        elif tool == "slot_overall":
            if len(pending) == 1:
                self._preview_guide(pending[0], cur, colour)
                return
            p1, p2 = pending[0], pending[1]
            width = 2.0 * _dist_point_segment(cur, p1, p2)
            length = math.dist(p1, p2)
            if width < 1e-6 or length <= width:
                self._preview_guide(p1, p2, colour)
                return
            r = width / 2.0
            ux, uy = (p2[0] - p1[0]) / length, (p2[1] - p1[1]) / length
            self._preview_slot((p1[0] + ux * r, p1[1] + uy * r),
                               (p2[0] - ux * r, p2[1] - uy * r), width,
                               colour)
        elif tool == "slot_centre":
            centre = pending[0]
            end = pending[1] if len(pending) > 1 else cur
            other = (2.0 * centre[0] - end[0], 2.0 * centre[1] - end[1])
            if len(pending) == 1:
                self._preview_guide(other, cur, colour)
                return
            width = 2.0 * _dist_point_segment(cur, other, end)
            if width < 1e-6:
                self._preview_guide(other, end, colour)
                return
            self._preview_slot(other, end, width, colour)
        elif tool == "slot_arc3":
            if len(pending) == 1:
                self._preview_guide(pending[0], cur, colour)
                return
            start, end = pending[0], pending[1]
            through = pending[2] if len(pending) > 2 else cur
            circle = _circle_through(start, through, end)
            if circle is None:
                self._preview_guide(start, end, colour)
                return
            centre, radius = circle
            if len(pending) == 2:
                self._preview_arc_through(centre, radius, start, through,
                                          end, colour)
            else:
                self._preview_arc_slot(centre, radius, start, end, cur,
                                       colour)
        elif tool == "slot_arc_centre":
            centre = pending[0]
            if len(pending) == 1:
                self._preview_guide(centre, cur, colour)
                return
            start = pending[1]
            radius = math.dist(centre, start)
            if radius < 1e-7:
                return
            if len(pending) == 2:
                # the end is only a direction: it lands on the arc
                self._preview_guide(centre, cur, colour)
                a0, a1 = self._slot_angles(centre, start, cur)
                self._preview_arc_angles(centre, radius, a0, a1, colour)
                return
            self._preview_arc_slot(centre, radius, start, pending[2], cur,
                                   colour)

    def _preview_slot(self, p1, p2, width, colour) -> None:
        r = width / 2.0
        dx, dy = p2[0] - p1[0], p2[1] - p1[1]
        length = math.hypot(dx, dy)
        if length < 1e-7 or r < 1e-7:
            return
        nx, ny = -dy / length * r, dx / length * r
        self.viewport.draw_edge(self._to3d((p1[0] + nx, p1[1] + ny)),
                                self._to3d((p2[0] + nx, p2[1] + ny)),
                                colour, 1.6, preview=True)
        self.viewport.draw_edge(self._to3d((p1[0] - nx, p1[1] - ny)),
                                self._to3d((p2[0] - nx, p2[1] - ny)),
                                colour, 1.6, preview=True)
        # each round end bulges away from the slot: counter-clockwise from
        # one rail to the other, starting on the side that puts it outside
        self._preview_arc(p2, r, (p2[0] - nx, p2[1] - ny),
                          (p2[0] + nx, p2[1] + ny), colour)
        self._preview_arc(p1, r, (p1[0] + nx, p1[1] + ny),
                          (p1[0] - nx, p1[1] - ny), colour)
