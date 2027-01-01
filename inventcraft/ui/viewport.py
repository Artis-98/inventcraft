"""The 3D viewport: an OpenCASCADE V3d view hosted in a native Qt widget.

Everything drawn on screen - the solid, sketch geometry, dimensions, origin
planes - is an AIS object in this view.  The widget is a native window with
``WA_PaintOnScreen`` set, so Qt cannot paint over it; overlays are built from
OCCT presentations on the top Z-layers instead.
"""

from __future__ import annotations

import contextlib
import ctypes
import dataclasses
from collections import OrderedDict
import gc
import math
import os
import re
import sys
import time
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from PySide6 import QtCore, QtGui, QtWidgets

from OCP.Graphic3d import Graphic3d_CLight
from OCP.AIS import (
    AIS_DisplayMode, AIS_InteractiveContext, AIS_InteractiveObject, AIS_Line,
    AIS_ColoredShape, AIS_Plane, AIS_Point, AIS_SelectionScheme, AIS_Shape,
    AIS_TextLabel,
    AIS_ViewCube, AIS_ViewCubeOwner,
)
from OCP.Aspect import (
    Aspect_GradientFillMethod, Aspect_GridDrawMode, Aspect_GridType,
    Aspect_TypeOfLine, Aspect_TypeOfMarker, Aspect_TypeOfTriedronPosition,
)
from OCP.Aspect import Aspect_DisplayConnection
from OCP.BRepBuilderAPI import (
    BRepBuilderAPI_MakeEdge, BRepBuilderAPI_MakeFace,
    BRepBuilderAPI_MakePolygon, BRepBuilderAPI_MakeVertex,
)
from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox, BRepPrimAPI_MakeCone
from OCP.Geom import Geom_CartesianPoint, Geom_Line, Geom_Plane
from OCP.Graphic3d import (
    Graphic3d_Camera, Graphic3d_ClipPlane, Graphic3d_MaterialAspect,
    Graphic3d_NameOfMaterial, Graphic3d_RenderingParams,
    Graphic3d_TypeOfShadingModel, Graphic3d_Vec2i,
    Graphic3d_ZLayerId_Default,
    Graphic3d_ZLayerId_Top, Graphic3d_ZLayerId_Topmost,
    Graphic3d_ZLayerId_TopOSD,
)
from OCP.Graphic3d import (
    Graphic3d_HorizontalTextAlignment, Graphic3d_VerticalTextAlignment,
)
from OCP.OpenGl import OpenGl_GraphicDriver
from OCP.GeomAbs import GeomAbs_Shape
from OCP.Prs3d import (
    Prs3d_Drawer, Prs3d_LineAspect,
    Prs3d_PointAspect, Prs3d_TextAspect,
    Prs3d_TypeOfHighlight,
)
from OCP.Quantity import Quantity_Color, Quantity_NOC_BLACK, Quantity_TOC_RGB
from OCP.TCollection import (
    TCollection_AsciiString, TCollection_ExtendedString,
)
from OCP.TopAbs import (TopAbs_COMPOUND, TopAbs_EDGE, TopAbs_FACE,
                        TopAbs_SHAPE, TopAbs_VERTEX)
from OCP.TopLoc import TopLoc_Location
from OCP.TopoDS import TopoDS, TopoDS_Shape
from OCP.V3d import (
    V3d_AmbientLight, V3d_DirectionalLight, V3d_TypeOfAxe,
    V3d_TypeOfOrientation, V3d_View,
    V3d_Viewer,
)
# the window OpenCASCADE draws into is a different class on each system
if sys.platform == "win32":
    from OCP.WNT import WNT_Window as _NativeWindow
elif sys.platform == "darwin":
    from OCP.Cocoa import Cocoa_Window as _NativeWindow
else:
    from OCP.Xw import Xw_Window as _NativeWindow

from OCP.gp import (
    gp_Ax2, gp_Ax3, gp_Dir, gp_Lin, gp_Pln, gp_Pnt, gp_Trsf, gp_Vec,
)

from . import texturing
from ..core import mesh
from ..core import kernel
from ..core.sketch import Sketch, SketchPlane
from .theme import C, view_font

# OCCT selection mode indices for AIS_Shape
SEL_SHAPE, SEL_VERTEX, SEL_EDGE, SEL_WIRE, SEL_FACE, SEL_SHELL, SEL_SOLID = range(7)

# how far from an edge or a corner, in screen pixels, a click still takes
# it: OCCT's own 2 pixels meant pointing exactly at a line to chamfer it
EDGE_PICK_PIXELS = 8

# how much one notch of the mouse wheel zooms
WHEEL_ZOOM = 1.6

# the ViewCube's side in screen pixels, and how far in from an edge a click
# still takes it, for the view between two faces, or three at a corner
# (GitHub #45: 4.5 made them a sliver to hit)
CUBE_SIDE = 66.0
CUBE_EDGE = 13.0
# what an automatic size goes by: this much of the view's shorter side, in
# steps, and never out of these bounds; and the most of it that one made
# bigger by hand may take
CUBE_MOST = 0.25
CUBE_SHARE, CUBE_STEP, CUBE_BOUNDS = 0.09, 3.0, (45.0, 96.0)

SELECTION_MODES = {
    "none": (),
    "solid": (SEL_SHAPE,),
    # one solid of a part of several, lit whole under the cursor
    "body": (SEL_SOLID,),
    "face": (SEL_FACE,),
    "edge": (SEL_EDGE,),
    "vertex": (SEL_VERTEX,),
    # Assembly constraints are picked off faces *and* edges without the user
    # first saying which; OCCT happily has both modes live at once and
    # resolves it by what is nearest the cursor.
    "assembly": (SEL_FACE, SEL_EDGE),
    # Project Geometry takes a corner as a point, an edge, or a whole
    # face's outline: whichever is nearest the cursor, a corner first
    "project": (SEL_VERTEX, SEL_EDGE, SEL_FACE),
    # a model dimension: corners, edges or faces, whichever is nearest
    "annotate": (SEL_VERTEX, SEL_EDGE, SEL_FACE),
    # Measure takes a point, an edge or a face, whichever is nearest
    "measure": (SEL_VERTEX, SEL_EDGE, SEL_FACE),
    # where an extrude stops: a face, or a corner of the part
    "face_vertex": (SEL_VERTEX, SEL_FACE),
}

VIEW_DIRECTIONS = {
    "iso": V3d_TypeOfOrientation.V3d_XposYnegZpos,
    "front": V3d_TypeOfOrientation.V3d_Yneg,
    "back": V3d_TypeOfOrientation.V3d_Ypos,
    "left": V3d_TypeOfOrientation.V3d_Xneg,
    "right": V3d_TypeOfOrientation.V3d_Xpos,
    "top": V3d_TypeOfOrientation.V3d_Zpos,
    "bottom": V3d_TypeOfOrientation.V3d_Zneg,
}

_PyCapsule_New = ctypes.pythonapi.PyCapsule_New
_PyCapsule_New.restype = ctypes.py_object
_PyCapsule_New.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_void_p]


def _capsule(handle) -> Any:
    """Wrap a Win32 HWND from Qt into the PyCapsule that OCCT expects."""
    return _PyCapsule_New(ctypes.c_void_p(int(handle)), None, None)


def _waits_for_screen() -> bool:
    """Whether each frame waits for the screen's next refresh.

    Not on Windows.  Its desktop puts every window on the screen whole, so
    nothing tears without the wait, and with it the graphics built into a
    processor took 41 ms for each move of the mouse in a sketch and 120 ms
    for a click, where drawing them took 10 and 30.  INVENTCRAFT_VSYNC,
    1 or 0, sets it outright.
    """
    forced = os.environ.get("INVENTCRAFT_VSYNC", "").strip()
    if forced:
        return forced != "0"
    return sys.platform != "win32"


def light_graphics(renderer: str) -> bool:
    """Graphics built into the processor, by the name the driver gives:
    they share the computer's memory, and eight samples a pixel is most
    of what such a one draws."""
    name = renderer.lower()
    if "nvidia" in name or "geforce" in name or " arc" in name:
        return False
    if "intel" in name:
        return True
    # AMD names a card by its number, RX 6600, and one built in either
    # not at all or by a short one with an M, 780M
    return "radeon" in name and not re.search(
        r"\b(rx|pro|r[579]|hd|vii)\b", name)


def _msaa_samples() -> int:
    """How many samples to smooth the edges with: 8, or none on software GL.

    A software OpenGL, Mesa's llvmpipe or swrast on a virtual machine or a
    desktop with no driver, is slow at multisampling at best, and swrast
    crashed copying OpenCASCADE's multisampled picture to the window. So
    off Windows the renderer is asked first, and a software one draws
    without. INVENTCRAFT_MSAA sets it outright.
    """
    forced = os.environ.get("INVENTCRAFT_MSAA", "").strip()
    if forced.isdigit():
        return int(forced)
    if sys.platform == "win32":
        return 8
    try:
        from PySide6.QtGui import QOffscreenSurface, QOpenGLContext
        surface = QOffscreenSurface()
        surface.create()
        context = QOpenGLContext()
        if not context.create() or not context.makeCurrent(surface):
            return 8
        renderer = str(context.functions().glGetString(0x1F01) or "")
        context.doneCurrent()
    except Exception:
        return 8
    software = ("llvmpipe", "softpipe", "swrast", "software")
    return 0 if any(word in renderer.lower() for word in software) else 8


def _vec3(point) -> Tuple[float, float, float]:
    return (point.X(), point.Y(), point.Z())


def _lerp3(a, b, t: float) -> Tuple[float, float, float]:
    return (a[0] + (b[0] - a[0]) * t,
            a[1] + (b[1] - a[1]) * t,
            a[2] + (b[2] - a[2]) * t)


def _unit3(v) -> Tuple[float, float, float]:
    length = math.sqrt(v[0] * v[0] + v[1] * v[1] + v[2] * v[2]) or 1.0
    return (v[0] / length, v[1] / length, v[2] / length)


def _cross3(a, b) -> Tuple[float, float, float]:
    return (a[1] * b[2] - a[2] * b[1],
            a[2] * b[0] - a[0] * b[2],
            a[0] * b[1] - a[1] * b[0])


def _rotate_about(point, pivot, axis, angle: float
                  ) -> Tuple[float, float, float]:
    """A point turned by ``angle`` radians about an axis through a pivot."""
    k = _unit3(axis)
    v = [point[i] - pivot[i] for i in range(3)]
    c, s = math.cos(angle), math.sin(angle)
    kv = _cross3(k, v)
    dot = k[0] * v[0] + k[1] * v[1] + k[2] * v[2]
    return tuple(pivot[i] + v[i] * c + kv[i] * s + k[i] * dot * (1.0 - c)
                 for i in range(3))


def _linux_gl_advice(exc: Exception) -> str:
    """What to tell someone whose Linux desktop would not give a GL window."""
    return (
        "The 3D view could not get an OpenGL window from the desktop "
        "(%s).\n\n"
        "Qt is running on '%s' and the session is '%s'. InventCraft needs X11 "
        "or XWayland with working OpenGL: 'glxinfo -B' should name your "
        "graphics card. Please report what it prints, and your graphics "
        "card, at https://github.com/Artis-98/inventcraft/issues."
        % (str(exc).strip() or type(exc).__name__,
           os.environ.get("QT_QPA_PLATFORM", "?"),
           os.environ.get("XDG_SESSION_TYPE", "?")))


# the outline round a model's faces, in pixels: 1.4 read heavy, thicker
# than the eye expects of a crisp drawing
EDGE_WIDTH = 1.1

_MESH_ONLY: Dict[int, bool] = {}


def _is_mesh_only(ais) -> bool:
    """Whether what an AIS object draws holds a face with no surface: a
    mesh imported as a mesh only (meshimport.to_mesh_shape)."""
    try:
        shape = ais.Shape()
    except Exception:                                   # noqa: BLE001
        return False
    if shape is None or shape.IsNull():
        return False
    key = hash(shape)
    held = _MESH_ONLY.get(key)
    if held is not None:
        return held
    from OCP.BRep import BRep_Tool
    from OCP.TopAbs import TopAbs_FACE
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopoDS import TopoDS
    found = False
    explorer = TopExp_Explorer(shape, TopAbs_FACE)
    while explorer.More():
        if BRep_Tool.Surface_s(TopoDS.Face_s(explorer.Current())) is None:
            found = True
            break
        explorer.Next()
    if len(_MESH_ONLY) > 4096:
        _MESH_ONLY.clear()
    _MESH_ONLY[key] = found
    return found


def _hide_seams(drawer) -> None:
    """Draw the edges a person would call edges, and not a cylinder's seam.

    OCCT draws every face boundary, the line where a wrapped face meets
    itself included.  Anything smoother than a tangent join is left out,
    which is exactly the seams; a fillet's edges still show.
    """
    try:
        drawer.SetFaceBoundaryUpperContinuity(GeomAbs_Shape.GeomAbs_C2)
    except Exception:
        pass


def _col(value) -> Quantity_Color:
    if isinstance(value, str):
        c = QtGui.QColor(value)
        return Quantity_Color(c.redF(), c.greenF(), c.blueF(), Quantity_TOC_RGB)
    return Quantity_Color(value[0], value[1], value[2], Quantity_TOC_RGB)


class Viewport(QtWidgets.QWidget):
    """Interactive 3D view."""

    selection_changed = QtCore.Signal()
    # a plain click with nothing under it
    empty_clicked = QtCore.Signal()
    # what the pointer has lit up on the model: (the sub-shape or None, the
    # occurrence it is on or -1), so the tree can light up its row too
    hover_changed = QtCore.Signal(object, int)
    plane_point_clicked = QtCore.Signal(float, float, object)   # u, v, modifiers
    plane_point_moved = QtCore.Signal(float, float, object)
    plane_double_clicked = QtCore.Signal(float, float)
    # double-click a component: edit that part here, in the assembly
    component_activated = QtCore.Signal(int)
    plane_key_pressed = QtCore.Signal(int, str)
    plane_drag_started = QtCore.Signal(float, float)
    plane_drag_moved = QtCore.Signal(float, float)
    plane_drag_finished = QtCore.Signal()
    escape_pressed = QtCore.Signal()
    enter_pressed = QtCore.Signal()
    delete_pressed = QtCore.Signal()
    ready = QtCore.Signal()
    plane_tool_pressed = QtCore.Signal()
    # a model edge picked while a sketch is open, for Project Geometry
    model_edge_picked = QtCore.Signal()
    plane_picker_dismissed = QtCore.Signal()
    axis_drag_moved = QtCore.Signal(float)
    axis_drag_finished = QtCore.Signal(float)
    # dragging a component about in an assembly
    component_drag_started = QtCore.Signal(int)             # occurrence id
    # the same one, once the mouse has really moved: a drag and no click
    component_drag_begun = QtCore.Signal(int)
    component_drag_moved = QtCore.Signal(object)            # 3 world floats
    # where the cursor is during a drag, for a constrained part to follow
    # it exactly on the plane or axis it may move along (#29)
    component_drag_pointer = QtCore.Signal(int, int)
    component_drag_finished = QtCore.Signal()
    # the width on screen changed: a zoom, a fit; what is sized to the
    # screen, a drag arrow, draws itself again to stay that size
    span_changed = QtCore.Signal()

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setAttribute(QtCore.Qt.WA_PaintOnScreen, True)
        self.setAttribute(QtCore.Qt.WA_NoSystemBackground, True)
        self.setAttribute(QtCore.Qt.WA_NativeWindow, True)
        self.setAttribute(QtCore.Qt.WA_OpaquePaintEvent, True)
        self.setFocusPolicy(QtCore.Qt.StrongFocus)
        self.setMouseTracking(True)
        self.setMinimumSize(320, 240)

        self._ready = False
        self.viewer: Optional[V3d_Viewer] = None
        self.context: Optional[AIS_InteractiveContext] = None
        self.view: Optional[V3d_View] = None
        self._window = None
        self._cube: Optional[AIS_ViewCube] = None
        self._cube_box: Optional[AIS_Shape] = None
        self._cube_areas: List[Tuple[AIS_Shape, Any]] = []

        self._model_ais: Optional[AIS_Shape] = None
        # or, for a body of many pieces, one per piece
        self._model_chunks: List[AIS_Shape] = []
        # bodies on screen still to be made pickable; see ARM_NOW
        self._arming: Tuple[List[AIS_Shape], Tuple[int, ...]] = ([], ())
        self._seen_span = 0.0
        self._span_timer = QtCore.QTimer(self)
        self._span_timer.setInterval(60)
        self._span_timer.timeout.connect(self._watch_span)
        self._span_timer.start()
        self._arm_timer = QtCore.QTimer(self)
        self._arm_timer.setSingleShot(True)
        self._arm_timer.setInterval(0)
        self._arm_timer.timeout.connect(self._arm_some)
        # textures still to be laid on, and the one being laid
        self._texture_waiting: List[Any] = []
        self._texture_doing = None
        self._texture_timer = QtCore.QTimer(self)
        self._texture_timer.setSingleShot(True)
        self._texture_timer.timeout.connect(self._lay_some)
        # set while a rebuild runs in a worker: the view still pans,
        # orbits and zooms, but a click does not select or open a menu
        self.busy = False
        # what the model on screen was drawn from, so a rebuild that
        # changed nothing about the solid can leave it there
        self._model_shape: Optional[TopoDS_Shape] = None
        self._reference_lifts = {}
        self._model_look = None
        # assembly occurrences and CAM parts, each its own selectable body
        self._component_ais: Dict[int, AIS_Shape] = {}
        # how see-through each body is of its own accord, glass or a ghost
        # round a part edited in place, so a change of display mode puts
        # that back rather than making everything solid
        self._own_alpha: Dict[int, Tuple[Any, float]] = {}
        # the ones that are outlines rather than solids, so the display mode
        # does not shade them into invisibility
        self._component_wires: set = set()
        self._component_looks: Dict[int, Any] = {}
        # components shown partly gone: see fade_component
        self._faded: Dict[int, Tuple] = {}
        # components drawn as context only: seen, never picked
        self._component_locked: set = set()
        # the picked ones, their edges in the accent colour
        self._component_marked: set = set()
        self._origin_ais: List[AIS_InteractiveObject] = []
        self._sketch_axes: List[AIS_InteractiveObject] = []
        self._overlay: List[AIS_InteractiveObject] = []
        self._preview: List[AIS_InteractiveObject] = []
        self._plane_picker: Dict[str, AIS_Shape] = {}
        self._plane_picker_planes: Dict[str, SketchPlane] = {}
        self._plane_labels: List[AIS_InteractiveObject] = []
        # [text, plane, half its side, the way it reads now], see _name_plane
        self._plane_names: List[list] = []
        self._plane_display: Dict[str, AIS_Shape] = {}
        self._plane_display_labels: List[AIS_InteractiveObject] = []
        # axes shown beside the planes, picked the same way: a placed
        # part's origin axes, to constrain to (GitHub #33)
        self._axis_display: Dict[str, AIS_Shape] = {}
        self._profile_display: List[Tuple[int, AIS_Shape]] = []
        # sketch curves offered to click, for a sweep's path
        self._curve_display: List[Tuple[int, AIS_Shape]] = []
        self._clip: Optional[Graphic3d_ClipPlane] = None
        # the second plane of a quarter section, by the cut's name
        self._more_clips: Dict[str, list] = {}

        self.display_mode = "shaded_edges"
        self.lighting = "default"
        self.object_shadows = True
        self._scene_lights = []
        self._wheel_stamp = 0.0
        # faces by default, so hovering the model highlights the individual
        # flat faces you can start a sketch on rather than the whole body
        self.selection_mode = "face"
        self.show_origin = True
        self.grid_visible = False
        # the sketch grid's spacing in millimetres, and the unit it is made
        # a round number in: 0.1 in for a part in inches, not 2.54 mm
        self.grid_step = 5.0
        self.grid_unit = "mm"

        # sketch interaction
        self.sketch_plane: Optional[SketchPlane] = None
        self.plane_mode = False
        # While a sketch is open the left button belongs to the sketch, so
        # model geometry is not selectable.  Project Geometry needs it back
        # for as long as it is running, and only for as long as that.
        self.edge_picking = False

        self._last_pos = QtCore.QPoint()
        self._press_pos = QtCore.QPoint()
        self._button = QtCore.Qt.NoButton
        self._navigating = False
        self._dragging_plane = False
        self._drag_armed = False
        # Whether a press-and-move in the sketch means anything.  Only the
        # select tool drags things - a drawing tool wants every press to be
        # a click, however much the hand is moving at the time.
        self.plane_drag_allowed = True
        # while a section view is being placed, a left drag moves it
        self.section_drag = False
        # asked by a sketch whether a press lands on its geometry, so a left
        # button that navigates does not pan away from a point being dragged
        self.plane_press_hits: Optional[Callable[[float, float], bool]] = None
        self._left_nav: Optional[str] = None
        self._left_navigated = False
        self._nav_kind = "pan"
        # a press the orientation gizmo consumed (see cube_click): the
        # release belongs to it as well, and must not select, box, drag
        # or - while sketching - drop a point on the plane
        self._cube_pressed = False
        # the house and the menu arrow beside the cube, and what says which
        # way the document's Front is
        self._cube_buttons: Dict[str, Any] = {}
        self._nav_panel: List[Any] = []
        self._button_hot: Optional[str] = None
        self._button_pressed: Optional[str] = None
        # whether the view is square to a face of the cube, which is when
        # the turning arrows round it are shown
        self._square = False
        # the navigation bar's tool that the left button is running, as in
        # Inventor: "pan", "zoom", "orbit" or "look_at", until Esc
        self.nav_mode: Optional[str] = None
        self.view_setup_of: Optional[Callable[[], Any]] = None

        # pulling a work plane off a face
        self.plane_tool = False
        self._axis_active = False
        self._axis_is_handle = False
        self._handle_hovered = False
        self._axis_origin = (0.0, 0.0, 0.0)
        self._axis_dir = (0.0, 0.0, 1.0)

        # shoving a component around an assembly: "move" slides it in the
        # plane of the screen, "rotate" spins it about the screen axes
        self.component_tool: Optional[str] = None
        self._component_drag: Optional[int] = None
        self._component_pulled: Optional[int] = None
        # where the last right-click landed, so the menu can ask what is
        # there after the selection has been rebuilt out from under it
        self._menu_pos: Optional[QtCore.QPoint] = None
        # dragging a box over empty space to select several components, the
        # same two directions a sketch uses
        # only an assembly wants this; a part has one body and
        # nothing to rubber-band over
        self.box_select_enabled = False
        self._sel_box_from: Optional[QtCore.QPoint] = None
        self._sel_band = None
        # Set by the assembly controller: given an occurrence id, says
        # whether that component is free to be pushed around with no tool
        # armed.  The viewport has no idea what is constrained, and the
        # controller has no idea what is under the cursor, so one asks the
        # other.
        self.component_freely_movable = None
        # Something drawn in the view that a press can grab and pull along
        # an axis, such as an extrude's arrow: called with the cursor, it
        # gives back (origin, direction) when the cursor is on it.
        self.drag_handle = None
        # something on screen that can be picked up and dragged freely, a
        # model annotation's text: called with a press's pixel, it hands
        # back an object with move(x, y) and finish(), or None
        self.grabber = None
        self._grabbed = None
        # told where the cursor is while sketching, for lighting up what a
        # click there would take; and what it has lit up
        self.hover_probe = None
        self._hover_ais = None
        self._free_drag = False
        self._component_basis: Tuple[Tuple[float, float, float], ...] = ()

        self._animation: Optional[QtCore.QTimer] = None
        self._animation_step = 0
        self._animation_end: Optional[Tuple] = None

    # ------------------------------------------------------------------ Qt

    def paintEngine(self):
        return None

    def showEvent(self, event: QtGui.QShowEvent) -> None:
        super().showEvent(event)
        if not self._ready:
            self._init_viewer()
        # The OCCT window is sized from the widget at creation time, but the
        # layout is often still settling then - which left the view drawn
        # small in the corner with black margins until the first manual
        # resize. Re-sync once the event loop has caught up.
        for delay in (0, 30, 150):
            QtCore.QTimer.singleShot(delay, self.sync_size)

    def sync_size(self) -> None:
        """Make the OCCT view match the widget exactly."""
        if not self._ready or self.view is None:
            return
        try:
            self.view.MustBeResized()
            self.view.Invalidate()
        except Exception:
            pass
        self.sync_cube_size()
        self._sync_cube_offset()
        self.redraw()

    def _cube_persistence(self, dpr: float):
        """Where the orientation gizmo sits: CUBE_CENTRE from the top right.

        The size of the gizmo is counted the way OCCT counts mouse
        positions (see _occt_ratio), but its corner offset is counted in
        raw device pixels even where the size is not: on a Retina display
        an offset in points draws half as far from the corner while
        picking still expects it at the whole, so clicks land down-left of what
        is drawn.  Scaling the offset by the backing-store ratio puts the
        drawing where the picking is.  Elsewhere the two ratios agree, so
        this changes nothing there.
        """
        from OCP.Graphic3d import (
            Graphic3d_TransformPers, Graphic3d_TransModeFlags,
            Graphic3d_Vec2i,
        )
        return Graphic3d_TransformPers(
            Graphic3d_TransModeFlags.Graphic3d_TMF_TriedronPers,
            Aspect_TypeOfTriedronPosition.Aspect_TOTP_RIGHT_UPPER,
            Graphic3d_Vec2i(*(int(c * dpr) for c in self.CUBE_CENTRE)))

    def _sync_cube_offset(self) -> None:
        """Re-seat the gizmo after a display-scale change.

        The offset is baked at creation for the display the window opened
        on; dragged to one with another backing-store ratio, the drawing
        drifts off the picking again until the offset is remade.
        """
        if self._cube is None or self.context is None:
            return
        try:
            dpr = self.devicePixelRatioF() or 1.0
        except Exception:
            return
        if dpr == getattr(self, "_cube_dpr", None):
            return
        try:
            self._cube_dpr = dpr
            for part in self._cube_parts():
                part.SetTransformPersistence(self._cube_persistence(dpr))
                self.context.Redisplay(part, False)
        except Exception:
            pass
        self._make_cube_buttons()

    def graphics(self) -> str:
        """The graphics card or chip that draws this view, by name."""
        try:
            from OCP.Graphic3d import Graphic3d_DiagnosticInfo as Info
            from OCP.TColStd import TColStd_IndexedDataMapOfStringString
            told = TColStd_IndexedDataMapOfStringString()
            self.view.DiagnosticInformation(
                told, Info.Graphic3d_DiagnosticInfo_Device)
            return " ".join(told.FindFromIndex(i).ToCString()
                            for i in range(1, told.Extent() + 1))
        except Exception:                               # noqa: BLE001
            return ""

    def _ease_light_graphics(self) -> None:
        """Four samples a pixel in place of eight on built in graphics."""
        if os.environ.get("INVENTCRAFT_MSAA") or not light_graphics(
                self.graphics()):
            return
        params = self.view.ChangeRenderingParams()
        params.NbMsaaSamples = min(4, params.NbMsaaSamples)

    def paintEvent(self, event: QtGui.QPaintEvent) -> None:
        if self._ready and self.view is not None:
            self.view.Redraw()

    def resizeEvent(self, event: QtGui.QResizeEvent) -> None:
        super().resizeEvent(event)
        self.sync_size()

    # ------------------------------------------------------------- set-up

    def _init_viewer(self) -> None:
        self._display_connection = Aspect_DisplayConnection()
        texturing.use_shaders()
        self._driver = OpenGl_GraphicDriver(self._display_connection)
        if not _waits_for_screen():
            self._driver.ChangeOptions().swapInterval = 0

        self.viewer = V3d_Viewer(self._driver)
        self._setup_lights()

        self.context = AIS_InteractiveContext(self.viewer)
        self.context.SetAutoActivateSelection(True)
        self.context.SetDisplayMode(1, False)

        self._style_highlights()

        self.view = self.viewer.CreateView()
        if sys.platform.startswith("linux"):
            # an X11 window is the display it lives on and its number, not
            # a handle in a capsule as on Windows and macOS
            try:
                self._window = _NativeWindow(self._display_connection,
                                             int(self.winId()))
                self.view.SetWindow(self._window)
            except Exception as exc:
                raise RuntimeError(_linux_gl_advice(exc)) from exc
        else:
            self._window = _NativeWindow(_capsule(self.winId()))
            self.view.SetWindow(self._window)
        if not self._window.IsMapped():
            self._window.Map()

        from PySide6.QtWidgets import QApplication
        QApplication.instance().aboutToQuit.connect(self.shutdown)

        self.apply_background()
        self.view.SetShadingModel(
            Graphic3d_TypeOfShadingModel.Graphic3d_TypeOfShadingModel_Phong)

        try:
            params = self.view.ChangeRenderingParams()
            params.NbMsaaSamples = _msaa_samples()
            params.IsAntialiasingEnabled = True
        except Exception:
            pass

        self._ease_light_graphics()

        self._show_triad()

        self._make_view_cube()
        self.set_projection(orthographic=True)
        self.set_view("iso")

        self.viewer.SetRectangularGridValues(0.0, 0.0, 10.0, 10.0, 0.0)
        self.viewer.SetRectangularGridGraphicValues(150.0, 150.0, 0.0)

        self._ready = True
        self.build_origin_geometry()
        self.view.MustBeResized()
        self.ready.emit()

    def _setup_lights(self) -> None:
        """A three-point rig instead of OCCT's single headlight.

        The default headlight points straight down the view axis, so any
        face square-on to the camera washes out to white - which is exactly
        what a front or top view is.  Two angled keys plus a fill keep every
        orientation readable.
        """
        try:
            ambient, key, fill = {
                "default": (0.34, 0.62, 0.32),
                "soft": (0.54, 0.43, 0.29),
                "contrast": (0.17, 0.91, 0.16),
            }[self.lighting]
            for index, light in enumerate((
                V3d_AmbientLight(_col((ambient, ambient + 0.01, ambient + 0.04))),
                V3d_DirectionalLight(gp_Dir(-0.35, -0.55, -0.75),
                                     _col((key, key + 0.01, key + 0.04)), True),
                V3d_DirectionalLight(gp_Dir(0.7, -0.3, -0.4),
                                     _col((fill, fill + 0.01, fill + 0.04)), True),
                V3d_DirectionalLight(gp_Dir(0.1, 0.8, 0.35),
                                     _col((0.22, 0.23, 0.26)), True),
            )):
                if index < len(self._scene_lights):
                    active = self._scene_lights[index]
                    active.SetColor(light.Color())
                    active.SetIntensity(light.Intensity())
                    if index:
                        Graphic3d_CLight.SetDirection(active, light.Direction())
                else:
                    self.viewer.AddLight(light)
                    self._scene_lights.append(light)
                    self.viewer.SetLightOn(light)
        except Exception:
            self.viewer.SetDefaultLights()
            self.viewer.SetLightOn()

    def set_lighting(self, lighting):
        if lighting != self.lighting:
            self.lighting = lighting
            if self._ready:
                self._setup_lights()
                self.redraw()

    def set_object_shadows(self, enabled):
        self.object_shadows = bool(enabled)
        if self._ready and self.display_mode == "realistic":
            params = self.view.ChangeRenderingParams()
            params.IsShadowEnabled = self.object_shadows
            params.IsTransparentShadowEnabled = self.object_shadows
            self.redraw()

    def _style_highlights(self) -> None:
        """Recolour OCCT's built-in highlight styles rather than replacing them.

        Building a fresh Prs3d_Drawer here would drop the aspects OCCT relies
        on, so the existing style objects are edited in place.
        """
        ctx = self.context
        assert ctx is not None

        wanted = {
            Prs3d_TypeOfHighlight.Prs3d_TypeOfHighlight_Selected: C.highlight,
            Prs3d_TypeOfHighlight.Prs3d_TypeOfHighlight_LocalSelected: C.highlight,
            Prs3d_TypeOfHighlight.Prs3d_TypeOfHighlight_Dynamic: C.preselect,
            Prs3d_TypeOfHighlight.Prs3d_TypeOfHighlight_LocalDynamic: C.preselect,
        }
        for kind, colour in wanted.items():
            try:
                style = ctx.HighlightStyle(kind)
                style.SetColor(_col(colour))
                style.SetDisplayMode(1)
                style.SetZLayer(Graphic3d_ZLayerId_Top)
                # a corner lit as a solid ball, big enough to see that it
                # is the corner and not the edge (FreeCAD #14445)
                style.SetPointAspect(Prs3d_PointAspect(
                    Aspect_TypeOfMarker.Aspect_TOM_BALL, _col(colour),
                    4.0 * self._occt_ratio()))
            except Exception:
                pass

    def _show_triad(self) -> None:
        """The world's axes, bottom left, lettered in the window's font."""
        self.view.TriedronDisplay(
            Aspect_TypeOfTriedronPosition.Aspect_TOTP_LEFT_LOWER,
            _col(C.axis_label), 0.09)
        try:
            triad = self.view.Trihedron(True)
            for axis in (V3d_TypeOfAxe.V3d_X, V3d_TypeOfAxe.V3d_Y,
                         V3d_TypeOfAxe.V3d_Z):
                triad.LabelAspect(axis).SetFont(view_font())
        except Exception:
            pass

    def _make_view_cube(self) -> None:
        try:
            cube = AIS_ViewCube()
            # in real pixels, so the same size on a scaled display as the
            # rest of the window around it (on macOS OCCT already counts
            # in points, so _occt_ratio is 1 there - see _occt_ratio)
            ratio = self._occt_ratio()
            # only its lettering is seen: the box is drawn by _make_cube_box
            # and the clicks are taken by _make_cube_areas, since its own
            # edges and corners are flat strips laid across, not Inventor's
            # areas folded over the faces they join
            self._lay_out_cube(self._wanted_cube_side())
            cube.SetSize(self._cube_side_now * ratio)
            cube.SetBoxFacetExtension(0.0)
            cube.SetBoxEdgeGap(0.0)
            cube.SetTextColor(_col(C.cube_text))
            cube.SetFont(TCollection_AsciiString(view_font(heavier=True)))
            cube.SetFontHeight(self._name_cube_faces(
                cube, self._cube_side_now) * ratio)
            for style in (cube.BoxSideStyle(), cube.BoxEdgeStyle(),
                          cube.BoxCornerStyle()):
                style.SetTransparency(1.0)
            # no axes of its own: the cube turns with the part's Front and
            # Top (Set Current View as Front), where world axes would only
            # mislead; the triad bottom left says where the world's are
            cube.SetDrawAxes(False)
            cube.SetZLayer(Graphic3d_ZLayerId_Topmost)
            try:
                dpr = self.devicePixelRatioF() or 1.0
                self._cube_dpr = dpr
                cube.SetTransformPersistence(self._cube_persistence(dpr))
            except Exception:
                pass
            self._cube = cube
            self._make_cube_box(ratio)
            self._make_cube_areas(ratio)
            # last, for the lettering's soft edges to blend with the box
            # and not with what is behind it
            self.context.Display(cube, False)
            self.context.Deactivate(cube)
        except Exception:
            self._cube = self._cube_box = None
            self._cube_areas = []
        self._make_cube_buttons()
        self.orient_cube()

    # -- its size -----------------------------------------------------------

    _cube_side_now = CUBE_SIDE

    def _wanted_cube_side(self) -> float:
        """The side Preferences asks for, in points."""
        return self.cube_side_for(min(self.width(), self.height()))

    @staticmethod
    def cube_side_for(shorter: float) -> float:
        """The side Preferences asks for, in points, in a view whose shorter
        side is this; the cube on a drawing's sheet goes by it as well."""
        from ..core import prefs
        mine = prefs.prefs()
        if mine.cube_automatic:
            low, high = CUBE_BOUNDS
            return min(high, max(low, CUBE_STEP * round(
                CUBE_SHARE * shorter / CUBE_STEP)))
        side = CUBE_SIDE * mine.cube_percent / 100.0
        if side > CUBE_SIDE:
            side = max(CUBE_SIDE, min(side, CUBE_STEP * round(
                CUBE_MOST * shorter / CUBE_STEP)))
        return side

    def _lay_out_cube(self, side: float) -> None:
        """Put the cube and all that stands round it where they go for a
        cube this big.  The places are given for the usual size; each says
        how far it moves for a cube fifteen points smaller."""
        self._cube_side_now = side
        self.CUBE_CENTRE, self.ARROWS_NEAR, self.CUBE_BUTTONS = \
            type(self).cube_layout(side)

    @classmethod
    def cube_layout(cls, side: float):
        """For a cube this big: its middle, how near it the arrows come up,
        and the buttons, as CUBE_CENTRE, ARROWS_NEAR and CUBE_BUTTONS."""
        t = (CUBE_SIDE - side) / 15.0

        def moved(at, by):
            return (int(round(at[0] - t * by[0])),
                    int(round(at[1] - t * by[1])))

        centre = moved(cls.CUBE_CENTRE, (10, 8))
        buttons = dict(cls.CUBE_BUTTONS)
        for name, by in cls.CUBE_MOVES.items():
            at, strokes = buttons[name]
            buttons[name] = (moved(at, by), strokes)
        for name, (start, end) in cls.ROLL_ARROWS.items():
            buttons[name] = cls._roll_arrow(
                start, end, centre, cls.ROLL_RADIUS - t * 10.0)
        return centre, cls.ARROWS_NEAR * side / CUBE_SIDE, buttons

    def sync_cube_size(self) -> None:
        """Make the cube again if it should be another size: Preferences
        changed, or the view did and the size is automatic."""
        if self._cube is None or self.context is None \
                or self._wanted_cube_side() == self._cube_side_now:
            return
        for part in self._cube_parts():
            self.context.Remove(part, False)
        self._cube = self._cube_box = None
        self._cube_areas = []
        self._make_view_cube()

    @staticmethod
    def _name_cube_faces(cube: AIS_ViewCube, side: float = CUBE_SIDE
                         ) -> float:
        """Put the faces' names on it, and say how high they are."""
        names, height = Viewport.cube_names(side)
        for face, shown in names.items():
            cube.SetBoxSideLabel(getattr(V3d_TypeOfOrientation, face),
                                 TCollection_AsciiString(shown))
        return height

    @staticmethod
    def cube_names(side: float = CUBE_SIDE) -> Tuple[Dict[str, str], float]:
        """The faces' names in the window's language, and the height that
        has the longest of them fit: one for all six, as on Inventor's."""
        from . import i18n
        # "Back" alone is also the button that goes back, so the two that
        # the window has no other use for have entries of their own
        names = {"V3d_Yneg": "Front", "V3d_Ypos": "BACK",
                 "V3d_Zpos": "Top", "V3d_Zneg": "BOTTOM",
                 "V3d_Xneg": "Left", "V3d_Xpos": "Right"}
        font = QtGui.QFont(view_font(heavier=True))
        font.setPixelSize(100)
        metrics = QtGui.QFontMetricsF(font)
        widest = 0.0
        for face, name in names.items():
            names[face] = shown = i18n.tr(name).upper()
            widest = max(widest, metrics.horizontalAdvance(shown) / 100.0)
        return names, min(15.0 * side / CUBE_SIDE, 0.84 * side / max(widest, 1.0))

    @staticmethod
    def _cube_material(value: str) -> Graphic3d_MaterialAspect:
        """Most of a face's light is its own, so the sides away from the
        lamp stay light too and only a shade tells them apart.  It is
        multiplied by the shape's own colour, which has to be white."""
        colour = _col(value)

        def part(t: float) -> Quantity_Color:
            return Quantity_Color(colour.Red() * t, colour.Green() * t,
                                  colour.Blue() * t, Quantity_TOC_RGB)

        look = Graphic3d_MaterialAspect(
            Graphic3d_NameOfMaterial.Graphic3d_NOM_PLASTER)
        look.SetEmissiveColor(part(0.62))
        look.SetAmbientColor(part(0.0))
        look.SetDiffuseColor(part(0.38))
        look.SetSpecularColor(part(0.0))
        return look

    def _make_cube_box(self, ratio: float) -> None:
        """The box that is seen, as Inventor draws it: light in every
        scheme, square, with a thin line along each edge."""
        # a hair inside the cube's own sides, for the lettering to be on it
        side = self._cube_side_now * ratio * 0.990
        half = side / 2.0
        box = AIS_Shape(BRepPrimAPI_MakeBox(
            gp_Pnt(-half, -half, -half), side, side, side).Shape())
        box.SetMaterial(self._cube_material(C.cube_box))
        box.SetColor(_col("#ffffff"))
        drawer = box.Attributes()
        drawer.SetFaceBoundaryDraw(True)
        drawer.SetFaceBoundaryAspect(Prs3d_LineAspect(
            _col(C.cube_line), Aspect_TypeOfLine.Aspect_TOL_SOLID,
            1.0 * ratio))
        box.SetDisplayMode(1)
        box.SetTransformPersistence(self._cube.TransformPersistence())
        box.SetZLayer(Graphic3d_ZLayerId_Topmost)
        # not infinite, as OpenCASCADE then draws its lines alone; being on
        # the screen's corner already keeps it out of a fit
        self.context.Display(box, False)
        self.context.Deactivate(box)
        self._cube_box = box

    @staticmethod
    def cube_edge(side: float) -> float:
        """How far in from an edge a click still takes it."""
        return CUBE_EDGE - (CUBE_SIDE - side) * 2.0 / 15.0

    def _make_cube_areas(self, ratio: float) -> None:
        """The 26 places to click, clear until the pointer is on one: the
        middle of each face, a strip along each edge folded over its two
        faces, and at each corner a small cube's three sides."""
        from OCP.BRep import BRep_Builder
        from OCP.Aspect import Aspect_InteriorStyle
        from OCP.Graphic3d import Graphic3d_AspectFillArea3d
        from OCP.TopoDS import TopoDS_Compound
        from OCP.V3d import V3d
        # between the box and the lettering, so a name stays readable
        half = self._cube_side_now * ratio * 0.995 / 2.0
        inner = half - self.cube_edge(self._cube_side_now) * ratio
        spans = {-1: (-half, -inner), 0: (-inner, inner), 1: (inner, half)}
        sides = {}
        for name in dir(V3d_TypeOfOrientation):
            if name.startswith(("V3d_X", "V3d_Y", "V3d_Z")):
                side = getattr(V3d_TypeOfOrientation, name)
                way = V3d.GetProjAxis_s(side)
                sides[tuple((v > 0.1) - (v < -0.1) for v in
                            (way.X(), way.Y(), way.Z()))] = side
        self._cube_areas = []
        for way, side in sides.items():
            builder, shape = BRep_Builder(), TopoDS_Compound()
            builder.MakeCompound(shape)
            for axis in range(3):
                if not way[axis]:
                    continue
                # counter-clockwise seen from outside
                u, v = (axis + 1) % 3, (axis + 2) % 3
                (u0, u1), (v0, v1) = spans[way[u]], spans[way[v]]
                ring = [(u0, v0), (u1, v0), (u1, v1), (u0, v1)]
                if way[axis] < 0:
                    ring.reverse()
                outline = BRepBuilderAPI_MakePolygon()
                for a, b in ring:
                    at = [0.0, 0.0, 0.0]
                    at[axis], at[u], at[v] = way[axis] * half, a, b
                    outline.Add(gp_Pnt(*at))
                outline.Close()
                builder.Add(shape, BRepBuilderAPI_MakeFace(
                    outline.Wire()).Face())
            area = AIS_Shape(shape)
            area.SetTransparency(1.0)
            area.SetDisplayMode(1)
            # Inventor's light blue
            lit = Prs3d_Drawer()
            lit.SetLink(area.Attributes())
            lit.SetColor(_col(C.cube_hover))
            lit.SetDisplayMode(1)
            # given whole: a highlight takes only the colour of the rest,
            # and the sides away from the lamp came out nearly navy
            fill = Graphic3d_AspectFillArea3d()
            fill.SetInteriorStyle(Aspect_InteriorStyle.Aspect_IS_SOLID)
            fill.SetInteriorColor(_col("#ffffff"))
            fill.SetFrontMaterial(self._cube_material(C.cube_hover))
            fill.SetBackMaterial(self._cube_material(C.cube_hover))
            lit.SetBasicFillAreaAspect(fill)
            lit.SetZLayer(Graphic3d_ZLayerId_Topmost)
            area.SetDynamicHilightAttributes(lit)
            area.SetTransformPersistence(self._cube.TransformPersistence())
            area.SetZLayer(Graphic3d_ZLayerId_Topmost)
            self.context.Display(area, False)
            # exactly what is under the pointer: seen square on, the sides
            # that are edge-on were taken along the whole outline
            self.context.SetSelectionSensitivity(area, SEL_SHAPE, 0)
            self._cube_areas.append((area, side))

    def _cube_parts(self) -> list:
        """Everything the cube is made of, the parts only drawn first."""
        parts = [self._cube, self._cube_box]
        parts += [area for area, _side in self._cube_areas]
        return [part for part in parts if part is not None]

    def _cube_side(self):
        """The side, edge or corner of the cube that is lit up, or None."""
        found = self.context.DetectedInteractive()
        for area, side in self._cube_areas:
            if found is area or found == area:
                return side
        return None

    # --------------------------------------------------------- model display

    def apply_appearance(self, ais, appearance=None,
                         restyle: bool = False) -> None:
        """Dress a body in an appearance.

        Roughness and metallic are the two knobs worth having.  OCCT's
        fixed-function shading does not take them directly, so they are
        turned into the ambient, specular and shininess it does take: a
        metal keeps a tight bright highlight and picks up its own colour in
        the ambient, while a matte plastic spreads the highlight out until
        it disappears.  Without that, every material looks like the same
        grey plastic in a different colour.
        """
        material, base, transparency = self._look_material(appearance)
        self._own_alpha[id(ais)] = (ais, transparency)

        if restyle and self.context is not None:
            # already on screen: change how it looks through the context,
            # which swaps the colours on the presentation it has rather
            # than building a new one from fifteen thousand faces
            ctx = self.context
            ctx.SetMaterial(ais, material, False)
            ctx.SetColor(ais, base, False)
            ctx.SetTransparency(ais, transparency, False)
            return
        ais.SetMaterial(material)
        ais.SetColor(base)
        ais.SetTransparency(transparency)

    @staticmethod
    def _look_material(appearance):
        """An appearance as OpenCASCADE has it: (material, colour, how far
        seen through)."""
        if appearance is None:
            colour, rough, metallic, opacity = C.material, 0.45, False, 1.0
        else:
            colour = appearance.colour
            rough = appearance.roughness
            metallic = appearance.metallic
            opacity = appearance.opacity

        base = _col(colour)
        material = Graphic3d_MaterialAspect(
            Graphic3d_NameOfMaterial.Graphic3d_NOM_PLASTER)

        # shininess runs the other way from roughness, and the useful range
        # is the bottom half: past about 0.6 everything reads as a mirror
        shine = max(0.02, min(0.9, (1.0 - rough) ** 2 * 0.85))
        if metallic:
            # a metal's highlight is its own colour, not white, which is
            # what stops steel looking like painted plastic
            specular = QtGui.QColor(colour).darker(140)
            material.SetSpecularColor(_col(specular.name()))
            material.SetAmbientColor(_col(QtGui.QColor(colour)
                                          .darker(320).name()))
        else:
            material.SetSpecularColor(_col((0.09, 0.10, 0.12)))
            material.SetAmbientColor(_col((0.26, 0.28, 0.31)))
        material.SetDiffuseColor(base)
        material.SetShininess(shine)
        return material, base, 1.0 - opacity if opacity < 0.999 else 0.0

    # A body of at least this many separate pieces, an import of three
    # hundred solids say, is drawn one piece at a time, so a change to a
    # few of them redraws those few and not the rest.
    CHUNK_MIN = 8

    # a flat pattern's bend lines, gone as soon as another body is shown
    bend_lines: Sequence[Any] = ()

    def set_shape(self, shape: Optional[TopoDS_Shape],
                  keep_camera: bool = True, appearance=None) -> None:
        """Show the document body, preserving selection-free camera state,
        with its appearance's texture laid over it when it has one."""
        self.remove_drawn(self.bend_lines)
        self.bend_lines = ()
        self._reference_lifts.clear()
        self._set_shape_body(shape, keep_camera, appearance)
        if not self._ready or self.context is None:
            return
        wanted = []
        if shape is not None and not shape.IsNull() and appearance is not None \
                and not getattr(self, "_paint", None):
            wanted.append((shape, appearance))
        elif getattr(self, "_paint", None):
            # each solid's own texture, where it has an appearance of its
            # own (a part saved from an assembly)
            source = getattr(self, "body_texture_source", None)
            if source is not None:
                wanted = list(source() or [])
        self._set_textures("model", wanted)
        if shape is not None:
            self._set_textures("components", [])

    def _set_shape_body(self, shape: Optional[TopoDS_Shape],
                        keep_camera: bool = True, appearance=None) -> None:
        if not self._ready:
            return
        ctx = self.context
        assert ctx is not None

        look = self._look_key(appearance)
        # solids with a colour of their own (a multi-material part): asked
        # of whoever owns the document, as (solid, "#rrggbb") pairs
        source = getattr(self, "body_colour_source", None)
        self._paint = list(source() or []) if source is not None else []
        if self._paint:
            look = (look, tuple((b, c) for b, c in self._paint))
        if (self.has_model and shape is not None
                and kernel.same_shape(shape, self._model_shape)
                and (not self._paint and not getattr(
                    self, "_model_painted", False))):
            # Most commands do not touch the solid: a sketch, a plane, a
            # rename, a parameter nothing uses. Drawing it again anyway
            # cost seconds on a big import for a picture that had not
            # changed, so the one on screen stays, recoloured if the
            # material is what changed.
            if look != self._model_look:
                for ais in self._model_pieces():
                    self.apply_appearance(ais, appearance, restyle=True)
                self._model_look = look
            if not keep_camera:
                self.fit_all()
            self.redraw()
            return

        kernel.mark_seams(shape)
        pieces = self._pieces_of(shape)
        if (pieces is not None and self._model_chunks
                and look == self._model_look):
            # The same body with a few pieces changed, which is what a hole
            # through a big import is: those few are drawn, the rest stay.
            self._update_chunks(shape, pieces, appearance)
            if not keep_camera:
                self.fit_all()
            self.redraw()
            return

        self._clear_model()
        self._model_painted = bool(self._paint)
        if shape is not None and not shape.IsNull():
            meshed = mesh.mesh(shape)
            if pieces is not None:
                for piece in pieces:
                    ais = self._model_piece(piece, appearance, meshed)
                    self._show(ais)
                    self._model_chunks.append(ais)
            else:
                ais = self._model_piece(shape, appearance, meshed)
                self._show(ais)
                self._model_ais = ais
            self._model_shape = shape
            self._model_look = look
            self._apply_display_mode()
            self._apply_selection_mode()

        if not keep_camera:
            self.fit_all()
        self.redraw()

    def _paint_in(self, shape) -> list:
        """The coloured solids that are part of ``shape``."""
        paint = getattr(self, "_paint", None)
        if not paint:
            return []
        from OCP.TopAbs import TopAbs_SOLID
        from OCP.TopExp import TopExp
        from OCP.TopTools import TopTools_IndexedMapOfShape
        from OCP.TopAbs import TopAbs_SHELL
        held = TopTools_IndexedMapOfShape()
        TopExp.MapShapes_s(shape, TopAbs_SOLID, held)
        shells = TopTools_IndexedMapOfShape()
        TopExp.MapShapes_s(shape, TopAbs_SHELL, shells)
        from OCP.TopAbs import TopAbs_FACE
        faces = None
        out = []
        for b, c in paint:
            if b is None or b.IsNull():
                continue
            if b.ShapeType() == TopAbs_FACE:
                if faces is None:
                    faces = TopTools_IndexedMapOfShape()
                    TopExp.MapShapes_s(shape, TopAbs_FACE, faces)
                if faces.Contains(b):
                    out.append((b, c))
                continue
            if held.Contains(b):
                out.append((b, c))
                continue
            # a body that is a compound of solids, or of open shells (a
            # part saved from an assembly keeps each part's body as it
            # was): each of them in its colour, or it was left grey
            mine = TopTools_IndexedMapOfShape()
            TopExp.MapShapes_s(b, TopAbs_SOLID, mine)
            pool = held
            if mine.Extent() == 0:
                TopExp.MapShapes_s(b, TopAbs_SHELL, mine)
                pool = shells
            for k in range(1, mine.Extent() + 1):
                sub = mine.FindKey(k)
                if pool.Contains(sub):
                    out.append((sub, c))
        return out

    def _show(self, ais, mode: Optional[int] = None) -> None:
        """Put a body on screen, drawn as it will be seen, nothing selectable.

        Left to the context, a body is drawn shaded and made pickable as a
        whole, and then drawn again and made pickable again once the right
        display and selection modes are applied. Working out what can be
        picked is most of the cost of showing an assembly, so it is done
        once, by whatever applies the selection mode afterwards.
        """
        if mode is None:
            mode = 0 if self.display_mode == "wireframe" else 1
        # known to the selector first, or making it pickable later finds
        # nothing to make pickable
        self.context.Load(ais, -1)
        self.context.Display(ais, mode, -1, False)

    def _model_piece(self, shape: TopoDS_Shape, appearance,
                     meshed: bool) -> AIS_Shape:
        """The model, or one piece of it, dressed to be drawn."""
        paint = self._paint_in(shape)
        ais = AIS_ColoredShape(shape) if paint else AIS_Shape(shape)
        self.apply_appearance(ais, appearance)
        for solid, colour in paint:
            if isinstance(colour, str):
                self._paint_piece(ais, solid, colour)
            else:
                self._paint_piece(ais, solid, colour.colour, colour)
        drawer = ais.Attributes()
        drawer.SetFaceBoundaryDraw(True)
        _hide_seams(drawer)
        boundary = Prs3d_LineAspect(_col(C.material_edge),
                                    Aspect_TypeOfLine.Aspect_TOL_SOLID,
                                    EDGE_WIDTH)
        drawer.SetFaceBoundaryAspect(boundary)
        drawer.SetLineAspect(boundary)
        drawer.SetWireAspect(boundary)
        drawer.SetIsoOnTriangulation(False)
        drawer.SetDeviationCoefficient(mesh.DEVIATION)
        drawer.SetDeviationAngle(mesh.ANGLE)
        if meshed:
            # the body was meshed as a whole, so every piece of it has its
            # triangles already, made to the whole body's tolerance
            drawer.SetAutoTriangulation(False)
        return ais

    def _pieces_of(self, shape: Optional[TopoDS_Shape]):
        """A body's separate pieces, when there are enough to draw apart."""
        found = kernel.pieces(shape)
        return found if len(found) >= self.CHUNK_MIN else None

    def _update_chunks(self, shape: TopoDS_Shape, pieces, appearance) -> None:
        ctx = self.context
        held: Dict[int, List[AIS_Shape]] = {}
        for ais in self._model_chunks:
            held.setdefault(hash(ais.Shape()), []).append(ais)
        fresh: List[TopoDS_Shape] = []
        order: List[Any] = []
        for piece in pieces:
            bucket = held.get(hash(piece)) or []
            match = next((a for a in bucket if a.Shape().IsEqual(piece)), None)
            if match is not None:
                bucket.remove(match)
                order.append(match)
            else:
                order.append(piece)
                fresh.append(piece)
        for bucket in held.values():
            self._forget_arming(bucket)
            for gone in bucket:
                ctx.Remove(gone, False)
        # only the new pieces need triangles, made to the whole body's
        # tolerance so they match the pieces around them
        meshed = True
        if fresh:
            meshed = mesh.mesh(kernel.compound(fresh), mesh.deflection(shape))
        chunks: List[AIS_Shape] = []
        for entry in order:
            if isinstance(entry, AIS_Shape):
                chunks.append(entry)
                continue
            ais = self._model_piece(entry, appearance, meshed)
            self._show(ais)
            chunks.append(ais)
        self._model_chunks = chunks
        self._model_shape = shape
        if fresh:
            self._apply_display_mode()
            self._apply_selection_mode()

    def _clear_model(self) -> None:
        ctx = self.context
        self._forget_arming(self._model_pieces())
        if self._model_ais is not None:
            ctx.Remove(self._model_ais, False)
            self._model_ais = None
        for ais in self._model_chunks:
            ctx.Remove(ais, False)
        self._model_chunks = []
        self._model_shape = None
        self._model_look = None

    def _model_pieces(self) -> List[Any]:
        return ([self._model_ais] if self._model_ais is not None
                else list(self._model_chunks))

    @property
    def has_model(self) -> bool:
        return self._model_ais is not None or bool(self._model_chunks)

    @property
    def model_ais(self) -> Optional[AIS_Shape]:
        """The part on screen, or its first piece when drawn in pieces."""
        if self._model_ais is not None:
            return self._model_ais
        return self._model_chunks[0] if self._model_chunks else None

    @staticmethod
    def _look_key(appearance):
        """What an appearance looks like, as something to compare."""
        if appearance is None:
            return None
        return (getattr(appearance, "colour", None),
                getattr(appearance, "roughness", None),
                getattr(appearance, "metallic", None),
                getattr(appearance, "opacity", None))

    # -- assembly components -----------------------------------------------

    # Components are shown one AIS object per occurrence rather than as a
    # single compound, because an assembly needs to know *which* part was
    # clicked - for selecting it, for dragging it, and for working out which
    # body a picked face belongs to.

    COMPONENT_COLOURS = (
        (0.612, 0.667, 0.729),      # the part material, for the first one
        (0.733, 0.639, 0.514),
        (0.549, 0.678, 0.639),
        (0.694, 0.584, 0.647),
        (0.588, 0.639, 0.745),
        (0.749, 0.702, 0.541),
        (0.573, 0.710, 0.573),
    )

    @classmethod
    def component_colour(cls, index: int):
        """A stable tint per occurrence, so parts read apart in the view."""
        return cls.COMPONENT_COLOURS[index % len(cls.COMPONENT_COLOURS)]

    def set_components(self, items: Sequence[Dict[str, Any]],
                       keep_camera: bool = True) -> None:
        """Show a whole assembly.

        ``items`` are dicts of ``id``, ``shape`` and optionally ``colour``,
        ``transparency`` and ``highlight``.
        """
        self.clear_components()
        if not self._ready:
            return
        ctx = self.context
        # Every part meshed once, however many times it is placed, and the
        # small ones together so they share the cores. Left to itself the
        # viewport meshes each copy on one core, wiping the copy before.
        mesh.mesh_all(item.get("shape") for item in items
                      if not item.get("wire"))
        # each body looked over once, however many times it is placed
        bodies: Dict[int, List[Tuple[TopoDS_Shape, bool]]] = {}

        for item in items:
            shape = item.get("shape")
            if shape is None or shape.IsNull():
                continue
            looks = item.get("looks")
            meshed = False
            if not item.get("wire"):
                body = shape.Located(TopLoc_Location())
                alike = bodies.setdefault(hash(body), [])
                known = next((m for b, m in alike if b.IsSame(body)), None)
                if known is None:
                    kernel.mark_seams(shape)
                    known = mesh.is_meshed(shape)
                    alike.append((body, known))
                meshed = known
            ais = AIS_ColoredShape(shape) if looks else AIS_Shape(shape)
            colour = item.get("colour") or C.material

            if item.get("wire"):
                # a CAM sheet's parts are outlines, not solids: shading a
                # wire draws nothing, so these stay in wireframe and get
                # their weight from the line aspect instead
                tint = _col(C.accent if item.get("highlight") else colour)
                ais.SetColor(tint)
                ais.SetWidth(2.4 if item.get("highlight") else 1.6)
                drawer = ais.Attributes()
                aspect = Prs3d_LineAspect(
                    tint, Aspect_TypeOfLine.Aspect_TOL_SOLID,
                    2.4 if item.get("highlight") else 1.6)
                drawer.SetLineAspect(aspect)
                drawer.SetWireAspect(aspect)
                drawer.SetSeenLineAspect(aspect)
                self._show(ais, 0)
                self._component_ais[int(item["id"])] = ais
                self._component_wires.add(int(item["id"]))
                continue

            # the same dressing a single part gets, so a component looks
            # the same in the assembly as it does on its own
            self.apply_appearance(ais, item.get("appearance"))
            if item.get("appearance") is None and item.get("colour"):
                ais.SetColor(_col(colour))
            if looks:
                self._paint_parts(ais, shape, looks)
            transparency = float(item.get("transparency", 0.0))

            drawer = ais.Attributes()
            drawer.SetFaceBoundaryDraw(
                self.display_mode not in self.EDGELESS_MODES)
            _hide_seams(drawer)
            edge_colour = _col(C.accent if item.get("highlight")
                               else C.material_edge)
            boundary = Prs3d_LineAspect(
                edge_colour, Aspect_TypeOfLine.Aspect_TOL_SOLID,
                2.4 if item.get("highlight") else EDGE_WIDTH)
            drawer.SetFaceBoundaryAspect(boundary)
            drawer.SetLineAspect(boundary)
            drawer.SetWireAspect(boundary)
            drawer.SetIsoOnTriangulation(False)
            drawer.SetDeviationCoefficient(mesh.DEVIATION)
            drawer.SetDeviationAngle(mesh.ANGLE)
            if meshed:
                drawer.SetAutoTriangulation(False)

            self._show(ais)
            if transparency:
                # through the context and after the object is displayed:
                # set on the shape beforehand it is quietly dropped when
                # the presentation is computed, which is how a ghosted
                # assembly came out solid
                ctx.SetTransparency(ais, transparency, False)
                self._own_alpha[id(ais)] = (ais, transparency)
            if not item.get("pickable", True):
                # context around a part being edited in place: there to be
                # seen, never to catch a click meant for the part itself.
                # Recorded rather than deactivated on the spot, because the
                # selection mode is applied after this loop and would arm
                # it straight back up.
                self._component_locked.add(int(item["id"]))
            self._component_ais[int(item["id"])] = ais
            if item.get("highlight"):
                self._component_marked.add(int(item["id"]))
            if looks:
                self._component_looks[int(item["id"])] = looks

        # textured parts: each part of a sub-assembly in its own, and none
        # on a see-through one
        wanted = []
        for item in items:
            if item.get("wire") or item.get("transparency"):
                continue
            oid = int(item["id"])
            if item.get("looks"):
                wanted += [(piece, look, oid) for piece, look
                           in self._look_pieces(item["shape"], item["looks"])]
            elif item.get("appearance") is not None:
                wanted.append((item["shape"], item["appearance"], oid))
        self._set_textures("components", wanted, patient=getattr(
            self, "_section_def", None) is None)
        self._apply_selection_mode()
        if getattr(self, "_section_def", None) is not None:
            # shown again while a section is on: cut again, part by part
            self._cut_parts()
            held = self._clips.get("section")
            if held is not None:
                # one cut on the whole view only when there are no parts
                # to cut one by one; never both
                self._uncut_view("section")
                if not self._solid_components():
                    self._cut_view("section")
        if not keep_camera:
            self.fit_all()
        self.redraw()

    @staticmethod
    def _paint_piece(ais, piece, colour: str, look=None) -> None:
        """One piece in a colour, or in a whole look: a part is as shiny
        and as dark inside a sub-assembly as placed on its own.  Its edges
        would take the colour too, and go pale: they stay as every other
        part's are."""
        ais.SetCustomColor(piece, _col(colour))
        if look is not None:
            material, base, clear = Viewport._look_material(look)
            shading = ais.CustomAspects(piece).ShadingAspect()
            shading.SetMaterial(material)
            shading.SetColor(base)
            if clear:
                ais.SetCustomTransparency(piece, clear)
        ais.CustomAspects(piece).SetFaceBoundaryAspect(Prs3d_LineAspect(
            _col(C.material_edge), Aspect_TypeOfLine.Aspect_TOL_SOLID,
            EDGE_WIDTH))

    @staticmethod
    def _paint_parts(ais, shape, looks) -> None:
        """Colour each part of a sub-assembly as the part itself is coloured."""
        for piece, look in Viewport._look_pieces(shape, looks):
            # a colour per part (Separate Colours) is a colour and no more
            Viewport._paint_piece(ais, piece, look.colour,
                                  look if hasattr(look, "roughness") else None)

    @staticmethod
    def _look_pieces(shape, looks):
        """Each part of a sub-assembly that has a look, with its look.

        The sub-assembly arrives as one compound, a body per part in the
        order its looks are listed, sub-assemblies of its own nested the
        same way. Walking the two together finds each part's piece of the
        compound.
        """
        from OCP.TopoDS import TopoDS_Iterator
        from ..core.parts import BodyLooks
        from ..core import facepaint

        if isinstance(looks, BodyLooks) and not looks.fit(shape):
            yield from facepaint.pieces(shape, looks.whole)
            return
        children = TopoDS_Iterator(shape)
        for look in looks:
            if not children.More():
                break
            child = children.Value()
            if isinstance(look, list):
                yield from Viewport._look_pieces(child, look)
            elif look is not None:
                yield from facepaint.pieces(child, look)
            children.Next()

    def clear_components(self) -> None:
        if not self._ready:
            return
        self._forget_arming(self._component_ais.values())
        for ais in self._component_ais.values():
            self.context.Remove(ais, False)
        self._component_ais = {}
        self.components_of = None
        self._component_looks = {}
        self._faded = {}
        self._part_cuts = {}
        self._component_wires = set()
        self._component_locked = set()
        self._component_marked = set()

    def mark_components(self, occurrence_ids) -> bool:
        """The picked components' edges in the accent colour, the others'
        back in their own, and nothing drawn anew.  Picking a part used to
        show the whole assembly again for this: a second and a half on a
        machine of seventy.  False with no components on screen."""
        if not self._ready or not self._component_ais:
            return False
        wanted = {int(i) for i in occurrence_ids} & set(self._component_ais)
        for oid in wanted ^ self._component_marked:
            ais = self._component_ais.get(oid)
            if ais is None or oid in self._component_wires:
                continue
            on = oid in wanted
            aspect = ais.Attributes().FaceBoundaryAspect()
            aspect.SetColor(_col(C.accent if on else C.material_edge))
            aspect.SetWidth(2.4 if on else EDGE_WIDTH)
            ais.SynchronizeAspects()
        self._component_marked = wanted
        self.request_frame()
        return True

    @property
    def has_components(self) -> bool:
        return bool(self._component_ais)

    def _occurrence_of(self, obj) -> Optional[int]:
        for occurrence_id, ais in self._component_ais.items():
            if obj is ais:
                return occurrence_id
            try:
                if obj.IsEqual(ais):
                    return occurrence_id
            except Exception:
                continue
        return None

    def selected_components(self) -> List[int]:
        """Which occurrences the user has selected, in click order."""
        if not self._ready or not self._component_ais:
            return []
        ctx = self.context
        found: List[int] = []
        ctx.InitSelected()
        while ctx.MoreSelected():
            try:
                occurrence_id = self._occurrence_of(ctx.SelectedInteractive())
            except Exception:
                occurrence_id = None
            if occurrence_id is not None and occurrence_id not in found:
                found.append(occurrence_id)
            ctx.NextSelected()
        return found

    def select_components(self, occurrence_ids) -> None:
        """Select these components, each of them whole, and nothing else."""
        if self._ready:
            self.context.ClearSelected(False)
            self.pick_again((int(i), None, 0) for i in occurrence_ids)

    # the assembly whose components these are, a weak reference to it: the
    # next one shown numbers its own from one too
    components_of = None

    def component_picks(self) -> List[Tuple[int, Any, int]]:
        """What is picked on the components, said so that it can be found
        again once they are drawn anew: (component, the face or edge, which
        of them it is), or (component, None, 0) for one picked whole."""
        if not self._ready or not self._component_ais:
            return []
        ctx, picks, maps = self.context, [], {}
        ctx.InitSelected()
        while ctx.MoreSelected():
            try:
                ais = ctx.SelectedInteractive()
                oid = self._occurrence_of(ais)
                shape = ctx.SelectedOwner().Shape()
                if oid is not None and shape.IsSame(ais.Shape()):
                    picks.append((oid, None, 0))
                elif oid is not None \
                        and shape.ShapeType() in (TopAbs_FACE, TopAbs_EDGE):
                    at = self._pieces(maps, oid, ais,
                                      shape.ShapeType()).FindIndex(shape)
                    if at:
                        picks.append((oid, shape, at))
            except Exception:
                pass
            ctx.NextSelected()
        return picks

    @staticmethod
    def _pieces(maps, oid, ais, kind):
        """The faces, or the edges, of one component's picture, by number."""
        if (oid, kind) not in maps:
            from OCP.TopExp import TopExp
            from OCP.TopTools import TopTools_IndexedMapOfShape
            maps[oid, kind] = TopTools_IndexedMapOfShape()
            TopExp.MapShapes_s(ais.Shape(), kind, maps[oid, kind])
        return maps[oid, kind]

    def pick_again(self, picks) -> None:
        """Select what component_picks() told of, on the components as they
        are drawn now.

        Showing an assembly makes every picture anew, and the selection is
        kept on those.  A component as such cannot be handed to OpenCASCADE
        to select: only its faces and edges are there to be picked, and it
        passes over the rest without a word.  A face or an edge comes back
        only where it is the very same one, moved perhaps: a part changed
        since has others, and one of those was never picked.
        """
        from OCP.StdSelect import StdSelect_BRepOwner
        if not self._ready:
            return
        maps = {}
        for oid, piece, at in picks:
            ais = self._component_ais.get(oid)
            if ais is None or oid in self._component_wires:
                continue
            shape = ais.Shape()
            if piece is not None:
                pieces = self._pieces(maps, oid, ais, piece.ShapeType())
                if at > pieces.Extent():
                    continue
                shape = pieces.FindKey(at)
                if not shape.IsPartner(piece):
                    continue
            self.context.AddOrRemoveSelected(
                StdSelect_BRepOwner(shape, ais, 0), False)
        self.request_frame()

    def select_pressed(self) -> None:
        """What the button went down on, selected as a click there selects
        it, with no word of it: for a component picked up to be dragged."""
        if self._ready:
            self._detect(self._press_pos.x(), self._press_pos.y())
            self.context.SelectDetected()
            self.request_frame()

    def selected_component_shapes(self) -> List[Tuple[int, TopoDS_Shape]]:
        """(occurrence, picked sub-shape) for everything currently selected.

        The sub-shape comes back located where it is drawn, which is what
        makes it possible to strip the placement off and recover the face as
        the part itself stores it.
        """
        if not self._ready or not self._component_ais:
            return []
        ctx = self.context
        out: List[Tuple[int, TopoDS_Shape]] = []
        ctx.InitSelected()
        while ctx.MoreSelected():
            try:
                occurrence_id = self._occurrence_of(ctx.SelectedInteractive())
                shape = ctx.SelectedShape()
            except Exception:
                occurrence_id, shape = None, None
            if (occurrence_id is not None and shape is not None
                    and not shape.IsNull()):
                out.append((occurrence_id, shape))
            ctx.NextSelected()
        return out

    # -- box selection ------------------------------------------------------

    # Dragged left to right, the box takes only what is completely inside
    # it; dragged right to left, it takes anything it touches.  That is the
    # convention every CAD package shares, and the two colours are what
    # tell you which one you are doing before you let go.
    # Filled and see-through, so it is plain what is inside.
    BOX_WINDOW = "#e05a5a"      # left to right: fully enclosed
    BOX_CROSSING = "#4ee08a"    # right to left: anything touched
    BOX_FILL = 0.85             # how see-through the fill is
    TOPMOST_LAYER = Graphic3d_ZLayerId_Topmost

    def _draw_selection_box(self, start: QtCore.QPoint,
                            now: QtCore.QPoint) -> None:
        from OCP.AIS import AIS_RubberBand
        from OCP.Graphic3d import Graphic3d_Vec2i
        from OCP.Quantity import Quantity_Color, Quantity_TOC_RGB

        crossing = now.x() < start.x()
        colour = QtGui.QColor(self.BOX_CROSSING if crossing
                              else self.BOX_WINDOW)
        line = Quantity_Color(colour.redF(), colour.greenF(), colour.blueF(),
                              Quantity_TOC_RGB)

        fresh = self._sel_band is None
        if fresh:
            band = AIS_RubberBand(line, Aspect_TypeOfLine.Aspect_TOL_SOLID,
                                  line, self.BOX_FILL, 1.6)
            band.SetZLayer(Graphic3d_ZLayerId_TopOSD)
            # Left with the rubber band's own 2D persistence, so its corners
            # are screen pixels and it sits flat on the glass whichever way
            # the view is turned.  Switched off, they were read as model
            # coordinates and the box hung on some plane in the scene.
            self._sel_band = band
        else:
            self._sel_band.SetLineColor(line)
            self._sel_band.SetFillColor(line)

        # in device pixels, counted from the bottom; the mouse gives
        # logical ones from the top
        x0, y0 = self._px(min(start.x(), now.x()), min(start.y(), now.y()))
        x1, y1 = self._px(max(start.x(), now.x()), max(start.y(), now.y()))
        height = self._px(0, self.height())[1]
        self._sel_band.SetRectangle(x0, height - y1, x1, height - y0)
        # filled only once it has corners: a fill with none to go round
        # stops OCCT dead
        self._sel_band.SetFilling(True)
        if fresh:
            self.context.Display(self._sel_band, False)
        else:
            self.context.Redisplay(self._sel_band, False)
        self.view.RedrawImmediate()

    def draw_fill(self, corners, colour: str,
                  transparency: float = 0.85,
                  preview: bool = True,
                  layer=Graphic3d_ZLayerId_Topmost) -> Optional[AIS_Shape]:
        """A flat see-through polygon through 3D corners, such as a box."""
        if not self._ready or len(corners) < 3:
            return None
        from OCP.BRepBuilderAPI import (BRepBuilderAPI_MakeFace,  # noqa
                                        BRepBuilderAPI_MakePolygon)
        try:
            ring = BRepBuilderAPI_MakePolygon()
            for c in corners:
                ring.Add(gp_Pnt(*c))
            ring.Close()
            face = BRepBuilderAPI_MakeFace(ring.Wire(), True).Face()
        except Exception:
            return None
        ais = AIS_Shape(face)
        ais.SetColor(_col(colour))
        ais.SetDisplayMode(1)
        ais.Attributes().SetFaceBoundaryDraw(False)
        # over everything, as a selection box always is
        self._add(ais, preview, layer)
        # finite, or OCCT draws it as an outline only
        ais.SetInfiniteState(False)
        if self.context is not None:
            self.context.SetTransparency(ais, transparency, False)
            self.context.Redisplay(ais, False)
        return ais

    def _clear_selection_box(self) -> None:
        if self._sel_band is not None:
            try:
                self.context.Remove(self._sel_band, False)
            except Exception:
                pass
            self._sel_band = None
            self.view.Redraw()

    def select_in_box(self, start: QtCore.QPoint, end: QtCore.QPoint) -> None:
        """Select everything the dragged box asks for."""
        from OCP.Graphic3d import Graphic3d_Vec2i

        self._finish_arming()
        crossing = end.x() < start.x()
        selector = self.context.MainSelector()
        try:
            selector.AllowOverlapDetection(bool(crossing))
        except Exception:
            pass
        # a box drawn over the cube is after the model behind it
        for area, _side in self._cube_areas:
            self.context.Deactivate(area)
        try:
            self.context.SelectRectangle(
                Graphic3d_Vec2i(*self._px(min(start.x(), end.x()),
                                          min(start.y(), end.y()))),
                Graphic3d_Vec2i(*self._px(max(start.x(), end.x()),
                                          max(start.y(), end.y()))),
                self.view)
        finally:
            try:
                selector.AllowOverlapDetection(False)
            except Exception:
                pass
            for area, _side in self._cube_areas:
                self.context.Activate(area, SEL_SHAPE)
        self.view.Redraw()
        self.selection_changed.emit()

    def menu_component(self) -> Optional[int]:
        """The component the last right-click was over.

        Asked for by position rather than read from the selection, because
        right-clicking a component selects it, and selecting one makes the
        assembly redraw, and redrawing rebuilds every AIS object and so
        throws the selection away.  By the time the menu is built there is
        nothing selected to ask about.  The cursor has not moved, though.
        """
        if self._menu_pos is None:
            return None
        return self.component_under(self._menu_pos.x(), self._menu_pos.y())

    def component_under(self, x: int, y: int) -> Optional[int]:
        """Which occurrence is under a screen point, without selecting it."""
        if not self._ready or not self._component_ais:
            return None
        self._finish_arming()
        self._detect(x, y)
        if not self.context.HasDetected():
            return None
        try:
            return self._occurrence_of(self.context.DetectedInteractive())
        except Exception:
            return None

    def screen_basis(self) -> Tuple[Tuple[float, float, float], ...]:
        """The camera's right and up vectors, in world coordinates."""
        if not self._ready:
            return ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0))
        camera = self.view.Camera()
        up = camera.Up()
        direction = camera.Direction()
        forward = (direction.X(), direction.Y(), direction.Z())
        upv = (up.X(), up.Y(), up.Z())
        right = (forward[1] * upv[2] - forward[2] * upv[1],
                 forward[2] * upv[0] - forward[0] * upv[2],
                 forward[0] * upv[1] - forward[1] * upv[0])
        length = math.sqrt(sum(c * c for c in right)) or 1.0
        right = tuple(c / length for c in right)
        return (right, upv, forward)

    def _apply_display_mode(self) -> None:
        ctx = self.context
        mode = 0 if self.display_mode == "wireframe" else 1
        for held in list(self._faded.values()):
            ctx.Display(held[0], False)
        self._faded.clear()
        solids = self._solids()
        # forget the bodies no longer on screen
        alive = {id(ais) for ais in solids}
        self._own_alpha = {key: held for key, held in self._own_alpha.items()
                           if key in alive and held[0] is not None}
        edges = self.display_mode not in self.EDGELESS_MODES
        for ais in solids:
            ctx.SetDisplayMode(ais, mode, False)
            drawer = ais.Attributes()
            if drawer.FaceBoundaryDraw() != edges:
                # The edges are part of the body's picture, made when it
                # was shown: changing the setting alone left the picture
                # as it was, so Shaded and Shaded with Edges only took
                # when something else happened to redraw the body.
                drawer.SetFaceBoundaryDraw(edges)
                ctx.Redisplay(ais, False)
            # Each body keeps its own see-through: the ghosts round a part
            # edited in place went solid the moment anything redrew the
            # part, and stayed solid, because this used to set every body
            # to nothing at all.
            held = self._own_alpha.get(id(ais))
            own = held[1] if held is not None and held[0] is ais else 0.0
            wanted = max(own, 0.55) if self.display_mode == "xray" else own
            ctx.SetTransparency(ais, wanted, False)

    def _bodies(self) -> List[AIS_Shape]:
        """Everything pickable on screen - the part, or the components."""
        return self._model_pieces() + list(self._component_ais.values())

    def _solids(self) -> List[AIS_Shape]:
        """Just the ones a shaded display mode means anything for."""
        return self._model_pieces() + [
            ais for key, ais in self._component_ais.items()
            if key not in self._component_wires]

    # the looks drawn without the face edges outlined
    EDGELESS_MODES = ("shaded", "realistic")
    # how long the view rests before Realistic traces it again
    REALISTIC_REST_MS = 350

    def set_display_mode(self, mode: str) -> None:
        self.display_mode = mode
        self._apply_display_mode()
        self._realistic(mode == "realistic" and not getattr(
            self, "_moving", False))
        # textures belong to the shaded looks: off in wireframe and back
        self._lay_textures()
        self.redraw()

    def _first_trace(self) -> None:
        """Get the first ray traced picture of the session over with.  The
        engine keeps no triangles until then, and draws every body afresh
        to have them, the faces with relief on them as bare ones."""
        try:
            kept = self._driver.Options().keepArrayData
        except Exception:                               # noqa: BLE001
            kept = getattr(self, "_traced_once", False)
        self._traced_once = True
        if not kept:
            self.view.Redraw()
            # laid anew, not kept: what was laid is the bare face now, in
            # the very place of the body's own, and which of the two a ray
            # met changed from one frame to the next
            self._texture_laid = {}
            self._lay_textures()

    def _lay_textures(self) -> None:
        """The textures laid on again, as every change of look needs."""
        for owner, wanted in list(getattr(self, "_texture_wanted",
                                          {}).items()):
            self._set_textures(owner, wanted)

    # ------------------------------------------------------------ selection

    def set_selection_mode(self, mode: str, force: bool = False) -> None:
        # Asking for the mode already in use changes nothing, and is not
        # free: re-arming means taking every body's picking down and
        # putting it back, which on an assembly of a few hundred parts is
        # seconds, paid on every pick of a Place Constraint.
        if mode == self.selection_mode and not force:
            return
        self.selection_mode = mode
        self._apply_selection_mode()

    # Making a body pickable works out every face and edge it could be
    # picked by, which for an assembly of a hundred and more parts is a
    # good part of a second before anything is on screen. Past this many
    # bodies it is done once the model is drawn, a few at a time between
    # events, and anything that picks finishes it first.
    ARM_NOW = 24
    # and past this many faces, however few the bodies: a machine placed as
    # one body takes the better part of a second
    ARM_NOW_FACES = 6000

    def _apply_selection_mode(self) -> None:
        if not self._ready:
            return
        ctx = self.context
        modes = SELECTION_MODES.get(self.selection_mode, ())
        # by identity: an AIS handle is not something to put in a set
        locked = {id(self._component_ais[oid])
                  for oid in self._component_locked
                  if oid in self._component_ais}
        pending = []
        for ais in self._bodies():
            ctx.Deactivate(ais)
            if id(ais) not in locked and modes:
                pending.append(ais)
        self._arming = (pending, tuple(modes))
        self._highlight_layer(modes)
        if len(pending) <= self.ARM_NOW and sum(
                kernel.face_count(ais.Shape(), self.ARM_NOW_FACES + 1)
                for ais in pending if hasattr(ais, "Shape")
                ) <= self.ARM_NOW_FACES:
            self._finish_arming()
        else:
            self._arm_timer.start()

    def _highlight_layer(self, modes) -> None:
        """Where the highlight is drawn.  When only edges and corners can
        be picked, one behind the part can be picked too, so its highlight
        goes on top of everything and shows through the part; with faces
        in play it stays in the scene, so a face does not shine through
        whatever is in front of it."""
        through = bool(modes) and set(modes) <= {SEL_EDGE, SEL_VERTEX}
        layer = Graphic3d_ZLayerId_Topmost if through \
            else Graphic3d_ZLayerId_Top
        for kind in (Prs3d_TypeOfHighlight.Prs3d_TypeOfHighlight_Selected,
                     Prs3d_TypeOfHighlight.Prs3d_TypeOfHighlight_LocalSelected,
                     Prs3d_TypeOfHighlight.Prs3d_TypeOfHighlight_Dynamic,
                     Prs3d_TypeOfHighlight.Prs3d_TypeOfHighlight_LocalDynamic):
            try:
                self.context.HighlightStyle(kind).SetZLayer(layer)
            except Exception:
                pass

    def _arm_some(self) -> None:
        """Make a few more bodies pickable, for as long as a frame lasts."""
        pending, modes = self._arming
        if not self._ready:
            return
        deadline = time.perf_counter() + 0.03
        while pending and time.perf_counter() < deadline:
            ais = pending.pop(0)
            for index in modes:
                self._activate(ais, index)
        if pending:
            self._arm_timer.start()

    def _finish_arming(self) -> None:
        """Everything pickable now, before anything is picked."""
        self._arm_timer.stop()
        pending, modes = self._arming
        self._arming = ([], ())
        if not self._ready:
            return
        for ais in pending:
            for index in modes:
                self._activate(ais, index)

    def _activate(self, ais, index: int) -> None:
        """One body pickable in one mode; edges and corners from a few
        pixels off, so a thin line need not be hit exactly."""
        if _is_mesh_only(ais):
            # A mesh brought in as a mesh only is a face of triangles with
            # no surface under it, and OpenCASCADE's picking of faces and
            # edges reads the surface: the pointer passing over it took
            # the whole program down.  It is seen, not picked.
            return
        self.context.Activate(ais, index, True)
        if index in (SEL_EDGE, SEL_VERTEX):
            try:
                # OCCT's sensitivity is the width of the box round the
                # cursor, so twice the reach either side
                reach = int(round(2 * EDGE_PICK_PIXELS * self._occt_ratio()))
                self.context.SetSelectionSensitivity(ais, index, reach)
            except Exception:
                pass

    def _forget_arming(self, gone) -> None:
        """Bodies taken off screen are not waiting to be made pickable."""
        pending, modes = self._arming
        if pending:
            ids = {id(a) for a in gone}
            self._arming = ([a for a in pending if id(a) not in ids], modes)

    def clear_selection(self) -> None:
        if self._ready:
            self.context.ClearSelected(True)
            self.selection_changed.emit()

    def selected_shapes(self) -> List[TopoDS_Shape]:
        """Model geometry the user has selected - never our own overlays."""
        if not self._ready:
            return []
        ctx = self.context
        out: List[TopoDS_Shape] = []
        ctx.InitSelected()
        while ctx.MoreSelected():
            try:
                if not self._is_helper(ctx.SelectedInteractive()):
                    out.append(ctx.SelectedShape())
            except Exception:
                pass
            ctx.NextSelected()
        return out

    def selected_faces(self) -> List[Any]:
        return [TopoDS.Face_s(s) for s in self.selected_shapes()
                if s.ShapeType() == TopAbs_FACE]

    def select_edge_loop(self, x: int, y: int) -> bool:
        """Double click on an edge: the whole smooth run it is part of, or
        when it runs on its own, the closed loop round its face, added to
        what is picked (FreeCAD #12316, as Fusion does)."""
        from OCP.StdSelect import StdSelect_BRepOwner
        from ..core import kernel

        if self._model_ais is None:
            return False
        self._finish_arming()
        self._detect(x, y)
        if not self.context.HasDetected():
            return False
        try:
            if not self.context.HasDetectedShape():
                return False
            picked = self.context.DetectedShape()
        except Exception:
            return False
        if picked is None or picked.IsNull()                 or picked.ShapeType() != TopAbs_EDGE:
            return False
        model = self._model_ais.Shape()
        edges = kernel.edge_loop(model, picked)
        if len(edges) < 2:
            return False
        ctx = self.context
        chosen = self.selected_edges()
        for edge in edges:
            if any(edge.IsSame(c) for c in chosen):
                continue
            loop_owner = StdSelect_BRepOwner(edge, self._model_ais, 0)
            ctx.AddOrRemoveSelected(loop_owner, False)
        self.view.Redraw()
        self.selection_changed.emit()
        return True

    def selected_edges(self) -> List[Any]:
        return [TopoDS.Edge_s(s) for s in self.selected_shapes()
                if s.ShapeType() == TopAbs_EDGE]

    # ---------------------------------------------------------- camera work

    def zoom_selected(self):
        return self.zoom_shapes(self.selected_shapes())

    def zoom_shapes(self, shapes) -> bool:
        """These brought to the middle of the view, near."""
        from OCP.Bnd import Bnd_Box
        if not shapes:
            return False
        box = Bnd_Box()
        for shape in shapes:
            if shape is not None and not shape.IsNull():
                box.Update(*kernel.bounding_box(shape))
        if box.IsVoid():
            return False
        self.finish_animation()
        self.before_navigation.emit()
        box.Enlarge(0.1)
        self.view.FitAll(box, 0.08, False)
        self.view.ZFitAll()
        self.refresh_grid()
        self.redraw()
        return True

    def set_view(self, name: str) -> None:
        if not self._ready:
            return
        self.before_navigation.emit()
        setup = self.view_setup()
        if not setup.is_default() and name in VIEW_DIRECTIONS:
            # a document with a Front of its own: Front is where it says
            look, up = setup.orientation(name)
            self.aim(look, up)
            return
        orient = VIEW_DIRECTIONS.get(name)
        if orient is None:
            return
        # an explicit view command wins over a move already under way
        self.finish_animation()
        self.view.SetProj(orient)
        try:
            self.view.SetTwist(0.0)
        except Exception:
            pass
        self.fit_all()

    def aim(self, look: Sequence[float], up: Sequence[float],
            fit: bool = True, animate: bool = False) -> None:
        """Look along ``look`` with ``up`` up the screen, fitted to
        everything unless ``fit`` is off."""
        if not self._ready:
            return

        def place() -> None:
            self.view.SetProj(-look[0], -look[1], -look[2])
            self.view.SetUp(up[0], up[1], up[2])
            if fit:
                self._fit_camera()

        if animate and self.isVisible():
            self.animate_to(place, duration_ms=self.FIT_GLIDE_MS)
            return
        self.finish_animation()
        place()
        self.redraw()

    def view_setup(self):
        """Which face is Front, and where Home is, for what is on screen."""
        from ..core.viewsetup import ViewSetup
        setup = self.view_setup_of() if self.view_setup_of else None
        return setup if setup is not None else ViewSetup()

    def orient_cube(self) -> None:
        """Turn the cube to the document's Front and Top: its FRONT faces
        the way the document's Front does, at whatever angle that is."""
        if self._cube is None or self.context is None:
            return
        setup = self.view_setup()
        r, f, t = setup.right(), setup.front, setup.top
        turn = gp_Trsf()
        # columns: where the stock X, Y and Z (right, back, top) go
        turn.SetValues(r[0], -f[0], t[0], 0.0,
                       r[1], -f[1], t[1], 0.0,
                       r[2], -f[2], t[2], 0.0)
        try:
            for part in self._cube_parts():
                self.context.SetLocation(part, TopLoc_Location(turn))
            self.redraw()
        except Exception:
            pass

    def cube_facing(self, stock: Sequence[float]) -> Tuple[float, float, float]:
        """Which way a face of the cube faces now, by the way it faces on
        the stock cube: (0, -1, 0) is the one that says FRONT."""
        d = gp_Dir(*stock)
        if self._cube is not None:
            d = d.Transformed(self._cube.LocalTransformation())
        return (d.X(), d.Y(), d.Z())

    # -- the house and the arrows -----------------------------------------------
    #
    # Inventor's Home, top left of the view cube, and the little arrow,
    # bottom right of it, that holds the cube's menu.  Looking square at a
    # face, four triangles round the cube turn to the next face and two
    # curved arrows top right roll the view a quarter turn (GitHub #14).
    # Drawn by OCCT in screen space as the cube is, since nothing Qt paints
    # shows over this window, and found by where they were put rather than
    # by picking.

    # low enough for the document's own buttons over it (docbuttons)
    CUBE_CENTRE = (76, 90)     # in points from the top right, as the cube
    ROLL_RADIUS = 66.0

    @staticmethod
    def _roll_arrow(start: float, end: float, centre=None, r: float = 0.0):
        """A broad curved arrow round the cube from ``start`` to ``end``
        degrees, its head past ``end``: where its middle goes, and its
        outline."""
        cx, cy = centre or Viewport.CUBE_CENTRE
        r = r or Viewport.ROLL_RADIUS
        mid = math.radians((start + end) / 2.0)
        at = (int(round(cx - r * math.cos(mid))),
              int(round(cy - r * math.sin(mid))))
        ox, oy = r * math.cos(mid), r * math.sin(mid)
        turn = 1.0 if end > start else -1.0

        def spot(degrees: float, radius: float):
            a = math.radians(degrees)
            return radius * math.cos(a) - ox, radius * math.sin(a) - oy

        # out along one side, a little wider as it goes, round the head and
        # back along the other
        way = [(start + (end - start) * i / 8.0, 2.5 + 1.0 * i / 8.0)
               for i in range(9)]
        outer = [spot(a, r + half) for a, half in way]
        inner = [spot(a, r - half) for a, half in reversed(way)]
        head = [spot(end, r + 6.5), spot(end + turn * 7.5, r - 0.5),
                spot(end, r - 6.5)]
        return at, ((tuple(outer + head + inner), True),)

    # name: (middle, in points from the top right; strokes, each a list of
    # points about the middle and whether it closes)
    CUBE_BUTTONS = {
        # with its chimney and its door
        "home": ((131, 40), ((((0.0, 9.0), (3.5, 5.7), (3.5, 8.0),
                               (6.0, 8.0), (6.0, 3.3), (9.5, 0.0),
                               (7.0, 0.0), (7.0, -8.0), (2.2, -8.0),
                               (2.2, -2.5), (-2.2, -2.5), (-2.2, -8.0),
                               (-7.0, -8.0), (-7.0, 0.0), (-9.5, 0.0)),
                              True),)),
        "menu": ((24, 144), ((((-5.5, 1.0), (5.5, 1.0), (0.0, -4.5)),
                              True),
                             (((-5.5, 4.5), (5.5, 4.5), (5.5, 3.0),
                               (-5.5, 3.0)), True))),
        "face_up": ((76, 43), ((((-7.0, 3.5), (7.0, 3.5), (0.0, -3.5)),
                                True),)),
        "face_down": ((76, 137), ((((-7.0, -3.5), (7.0, -3.5), (0.0, 3.5)),
                                   True),)),
        "face_left": ((123, 90), ((((-3.5, 7.0), (-3.5, -7.0), (3.5, 0.0)),
                                   True),)),
        "face_right": ((29, 90), ((((3.5, 7.0), (3.5, -7.0), (-3.5, 0.0)),
                                   True),)),
    }
    # how much nearer the corner each is with a cube fifteen points smaller
    CUBE_MOVES = {
        "home": (17, 2), "menu": (0, 18), "face_up": (10, 1),
        "face_down": (10, 15), "face_left": (17, 8), "face_right": (3, 8),
        "nav_pan": (0, 18), "nav_zoom": (0, 18), "nav_orbit": (0, 18),
        "nav_orbit_more": (0, 18), "nav_look": (0, 18), "nav_fit": (0, 18),
    }
    ROLL_ARROWS = {"roll_ccw": (54.0, 75.0), "roll_cw": (36.0, 15.0)}
    # the navigation bar under the cube (GitHub #14): Pan, Zoom, Orbit, Look
    # At and Zoom All, each a tool for the left button until Esc, as the
    # bar under Inventor's cube is
    NAV_BUTTONS = ("nav_pan", "nav_zoom", "nav_orbit", "nav_orbit_more",
                   "nav_look", "nav_fit")
    # only while the view is square to a face of the cube, as in Inventor
    SQUARE_ONLY = ("face_up", "face_down", "face_left", "face_right",
                   "roll_ccw", "roll_cw")
    BUTTON_REACH = 12          # how near one a click counts
    BUTTON_TIPS = {
        "home": "Home view (F6)\nRight-click for the view cube's menu",
        "menu": "View cube: set the current view as Home, Front or Top",
        "face_up": "Turn to the face above",
        "face_down": "Turn to the face below",
        "face_left": "Turn to the face on the left",
        "face_right": "Turn to the face on the right",
        "roll_ccw": "Turn the view a quarter turn anticlockwise",
        "roll_cw": "Turn the view a quarter turn clockwise",
        "nav_pan": "Pan: drag with the left button (Esc ends it)",
        "nav_zoom": "Zoom: drag up to zoom in, down to zoom out "
                    "(Esc ends it)",
        "nav_orbit": "Orbit: drag with the left button (Esc ends it)",
        "nav_orbit_more": "The ways to orbit",
        "nav_look": "Look At: click a face to look straight at it",
        "nav_fit": "Zoom All: everything in view",
    }

    def _make_cube_buttons(self) -> None:
        if self.context is None:
            return
        from OCP.Graphic3d import (Graphic3d_TransformPers,
                                   Graphic3d_TransModeFlags)
        for drawn in self._cube_buttons.values():
            try:
                self.context.Remove(drawn, False)
            except Exception:
                pass
        self._cube_buttons = {}
        try:
            dpr = self.devicePixelRatioF() or 1.0
        except Exception:
            dpr = 1.0
        from OCP.BRep import BRep_Builder
        from OCP.TopoDS import TopoDS_Compound
        size = self._occt_ratio()
        self._make_nav_panel(size, dpr)
        for name, (at, strokes) in self.CUBE_BUTTONS.items():
            try:
                builder = BRep_Builder()
                shape = TopoDS_Compound()
                builder.MakeCompound(shape)
                for points, closed in strokes:
                    outline = BRepBuilderAPI_MakePolygon()
                    for x, y in points:
                        outline.Add(gp_Pnt(x * size, y * size, 0.0))
                    if closed:
                        outline.Close()
                    builder.Add(shape, outline.Wire()
                                if name in self.NAV_BUTTONS
                                and closed != "filled" else
                                BRepBuilderAPI_MakeFace(
                                    outline.Wire(), True).Face())
                drawn = AIS_Shape(shape)
                # filled in its own colour, whatever the lights are
                look = drawn.Attributes()
                look.SetupOwnShadingAspect()
                look.ShadingAspect().Aspect().SetShadingModel(
                    Graphic3d_TypeOfShadingModel.
                    Graphic3d_TypeOfShadingModel_Unlit)
                if name in self.NAV_BUTTONS:
                    drawn.SetWidth(1.2 * size)
                else:
                    # with a thin line round it
                    look.SetFaceBoundaryDraw(True)
                    look.SetFaceBoundaryAspect(Prs3d_LineAspect(
                        self._button_qcolour(name, line=True),
                        Aspect_TypeOfLine.Aspect_TOL_SOLID, 1.0 * size))
                drawn.SetDisplayMode(1)
                self._colour_button(name, drawn)
                drawn.SetTransformPersistence(Graphic3d_TransformPers(
                    Graphic3d_TransModeFlags.Graphic3d_TMF_2d,
                    Aspect_TypeOfTriedronPosition.Aspect_TOTP_RIGHT_UPPER,
                    Graphic3d_Vec2i(int(at[0] * dpr), int(at[1] * dpr))))
                drawn.SetZLayer(Graphic3d_ZLayerId_TopOSD)
                # OCCT draws what is infinite as lines whatever it is asked
                drawn.SetInfiniteState(False)
                self.context.Display(drawn, False)
                self.context.Deactivate(drawn)
                if name in self.SQUARE_ONLY and self._arrow_fade <= 0.0:
                    self.context.Erase(drawn, False)
                self._cube_buttons[name] = drawn
            except Exception:
                continue

    # half as wide as the navigation bar's panel, how far it goes past the
    # middles of the first button and the last, and how round its corners are
    NAV_HALF = 15.0
    NAV_END = 17.0
    NAV_ROUND = 5.0

    def _nav_panel_box(self) -> Tuple[float, float, float, float]:
        """Left, top, right and bottom of the navigation bar's panel, in
        points from the top right of the view."""
        middles = [self.CUBE_BUTTONS[n][0] for n in self.NAV_BUTTONS]
        x = middles[0][0]
        return (x + self.NAV_HALF, middles[0][1] - self.NAV_END,
                x - self.NAV_HALF, middles[-1][1] + self.NAV_END)

    def _make_nav_panel(self, size: float, dpr: float) -> None:
        """The panel behind the navigation bar: see-through, with a thin
        edge, so the buttons are held together and not left floating over
        the model, as Inventor's are."""
        from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace
        from OCP.Graphic3d import (Graphic3d_TransformPers,
                                   Graphic3d_TransModeFlags,
                                   Graphic3d_TypeOfShadingModel)
        for ais in self._nav_panel:
            try:
                self.context.Remove(ais, False)
            except Exception:
                pass
        self._nav_panel = []
        # see-through things are drawn last of all, after the layers above
        # them, until a layer clears the depth: without that the panel came
        # out over its own buttons
        viewer = self.context.CurrentViewer()
        layer = viewer.ZLayerSettings(Graphic3d_ZLayerId_TopOSD)
        layer.SetClearDepth(True)
        viewer.SetZLayerSettings(Graphic3d_ZLayerId_TopOSD, layer)
        left, top, right, bottom = self._nav_panel_box()
        middle = ((left + right) / 2.0, (top + bottom) / 2.0)
        # on whole pixels, or the thin edge is a blur two pixels wide
        w, h = round((left - right) / 2.0 * size), round(
            (bottom - top) / 2.0 * size)
        r = self.NAV_ROUND * size
        ring = BRepBuilderAPI_MakePolygon()
        for cx, cy, start in ((w - r, h - r, 0), (r - w, h - r, 90),
                              (r - w, r - h, 180), (w - r, r - h, 270)):
            for step in range(0, 91, 15):
                a = math.radians(start + step)
                ring.Add(gp_Pnt(cx + r * math.cos(a), cy + r * math.sin(a),
                                0.0))
        ring.Close()
        where = Graphic3d_TransformPers(
            Graphic3d_TransModeFlags.Graphic3d_TMF_2d,
            Aspect_TypeOfTriedronPosition.Aspect_TOTP_RIGHT_UPPER,
            Graphic3d_Vec2i(int(middle[0] * dpr), int(middle[1] * dpr)))
        light = sum(C.bg_top) / 3.0 > 0.4         # the view behind it
        try:
            fill = AIS_Shape(BRepBuilderAPI_MakeFace(ring.Wire(), True).Face())
            fill.SetColor(_col("#ffffff"))
            fill.Attributes().ShadingAspect().Aspect().SetShadingModel(
                Graphic3d_TypeOfShadingModel.Graphic3d_TypeOfShadingModel_Unlit)
            fill.SetTransparency(0.45 if light else 0.88)
            fill.SetDisplayMode(1)
            edge = AIS_Shape(ring.Wire())
            edge.SetColor(_col(C.border_light))
            edge.SetWidth(1.0)
            for ais in (fill, edge):
                ais.SetTransformPersistence(where)
                # under the buttons, which are on the layer above, and over
                # the model; the edge with the buttons, clear of the fill
                ais.SetZLayer(Graphic3d_ZLayerId_Topmost if ais is fill
                              else Graphic3d_ZLayerId_TopOSD)
                self.context.Display(ais, False)
                self.context.Deactivate(ais)
                self._nav_panel.append(ais)
        except Exception:
            pass

    # the turning arrows fade in when the pointer comes near the cube with
    # the view square to it, and out when it goes; this near its middle
    ARROWS_NEAR = 86
    ARROW_FADE_STEP = 0.16          # of the way in or out, every 16 ms

    _arrow_fade = 0.0
    _arrows_near = False
    _arrows_shown = False
    _fade_timer = None

    def _colour_button(self, name: str, drawn) -> None:
        """Give a button the colour it has now, and the line round it."""
        drawn.SetColor(self._button_qcolour(name))
        if name not in self.NAV_BUTTONS:
            drawn.Attributes().FaceBoundaryAspect().SetColor(
                self._button_qcolour(name, line=True))

    def _button_qcolour(self, name: str, line: bool = False
                        ) -> Quantity_Color:
        """A button's colour as drawn, or its outline's: a turning arrow's
        part way between the background and its own while it fades."""
        colour = _col(self._button_colour(name, line))
        if name not in self.SQUARE_ONLY or self._arrow_fade >= 1.0:
            return colour
        back = _col(C.bg_top)
        t = max(0.0, self._arrow_fade)
        return Quantity_Color(
            back.Red() + (colour.Red() - back.Red()) * t,
            back.Green() + (colour.Green() - back.Green()) * t,
            back.Blue() + (colour.Blue() - back.Blue()) * t,
            Quantity_TOC_RGB)

    def _near_cube(self, pos: QtCore.QPoint) -> bool:
        cx, cy = self.width() - self.CUBE_CENTRE[0], self.CUBE_CENTRE[1]
        return (abs(pos.x() - cx) <= self.ARROWS_NEAR
                and abs(pos.y() - cy) <= self.ARROWS_NEAR)

    def _update_arrows(self) -> None:
        """Fade the turning arrows towards shown, square to a face with the
        pointer near, or hidden otherwise."""
        target = 1.0 if (self._square and self._arrows_near) else 0.0
        if self._arrow_fade == target:
            return
        if self._fade_timer is None:
            self._fade_timer = QtCore.QTimer(self)
            self._fade_timer.setInterval(16)
            self._fade_timer.timeout.connect(self._fade_step)
        if not self._fade_timer.isActive():
            self._fade_clock = QtCore.QElapsedTimer()
            self._fade_clock.start()
            self._fade_timer.start()

    def _fade_step(self) -> None:
        target = 1.0 if (self._square and self._arrows_near) else 0.0
        # by the time gone, not the frames drawn: a slow frame takes as
        # much of the fade as it took time, so it ends on time
        clock = getattr(self, "_fade_clock", None)
        gone = clock.restart() if clock is not None else 16
        step = self.ARROW_FADE_STEP * max(gone, 1) / 16.0
        if self._arrow_fade < target:
            self._arrow_fade = min(target, self._arrow_fade + step)
        else:
            self._arrow_fade = max(target, self._arrow_fade - step)
        if self._arrow_fade == target and self._fade_timer is not None:
            self._fade_timer.stop()
        self._apply_arrow_fade()

    def _apply_arrow_fade(self) -> None:
        """Draw the turning arrows as far faded in as they are now.  Each
        is redisplayed: shown again after being hidden, an arrow was not
        drawn until something else happened to repaint it, which is why
        they used to turn up only when the cube's menu was hovered."""
        if self.context is None:
            return
        shown = self._arrow_fade > 0.0
        for name in self.SQUARE_ONLY:
            drawn = self._cube_buttons.get(name)
            if drawn is None:
                continue
            try:
                if not shown:
                    self.context.Erase(drawn, False)
                    continue
                if not self._arrows_shown:
                    self.context.Display(drawn, False)
                    self.context.Deactivate(drawn)
                self._colour_button(name, drawn)
                self.context.Redisplay(drawn, False)
            except Exception:
                pass
        self._arrows_shown = shown
        try:
            self.view.Redraw()
        except Exception:
            pass

    def _button_colour(self, name: str, line: bool = False) -> str:
        if name == self._button_hot:
            return C.accent
        if self.nav_mode and name == "nav_" + {
                "look_at": "look"}.get(self.nav_mode, self.nav_mode):
            return C.accent
        if name not in self.NAV_BUTTONS:
            return C.cube_icon_line if line else C.cube_icon
        return C.cube_button

    def set_nav_mode(self, mode: Optional[str]) -> None:
        """Start or end one of the navigation bar's tools."""
        if mode == self.nav_mode:
            mode = None                 # its button again ends it
        self.nav_mode = mode
        cursor = {"pan": QtCore.Qt.OpenHandCursor,
                  "zoom": QtCore.Qt.SizeVerCursor,
                  "orbit": QtCore.Qt.ClosedHandCursor,
                  "look_at": QtCore.Qt.PointingHandCursor}.get(mode)
        if cursor is None:
            self.unsetCursor()
        else:
            self.setCursor(cursor)
        for name in self.NAV_BUTTONS:
            drawn = self._cube_buttons.get(name)
            if drawn is not None:
                drawn.SetColor(_col(self._button_colour(name)))
                self.context.Redisplay(drawn, False)
        self.redraw()

    def nav_button(self, name: str) -> None:
        """A click on the navigation bar."""
        if name == "nav_fit":
            self.set_nav_mode(None)
            self.fit_all(animate=True)
            return
        self.set_nav_mode({"nav_pan": "pan", "nav_zoom": "zoom",
                           "nav_orbit": "orbit",
                           "nav_look": "look_at"}.get(name))

    def look_at_point(self, x: int, y: int) -> bool:
        """Look At: straight at the face under (x, y), keeping the zoom."""
        from OCP.TopAbs import TopAbs_FACE
        from ..core.features import plane_from_face
        self._detect(x, y)
        if not self.context.HasDetected():
            return False
        try:
            shape = self.context.DetectedShape()
        except Exception:
            return False
        if shape is None or shape.IsNull() \
                or shape.ShapeType() != TopAbs_FACE:
            return False
        plane = plane_from_face(shape)
        if plane is None:
            # a curved face: square to it where it was clicked
            point = self.pick_point(x, y) if hasattr(self, "pick_point") \
                else None
            from ..core import sheetmetal
            at = point or kernel.shape_centre(shape)
            normal = sheetmetal.face_normal(shape, at)
            plane = SketchPlane(tuple(at), tuple(normal))
        self.look_normal_to(plane)
        return True

    def _shown_buttons(self) -> List[str]:
        # the turning arrows answer only once they have faded mostly in
        return [name for name in self._cube_buttons
                if name not in self.SQUARE_ONLY
                or (self._square and self._arrow_fade >= 0.5)]

    def is_square(self) -> bool:
        """Is the view looking straight at a face of the cube, the right
        way up or turned a quarter?  While it is on its way somewhere, will
        it be?"""
        if not self._ready:
            return False
        end = self._animation_end if self._animation is not None else None
        if end is not None:
            eye, centre, up = end[:3]
            forward = _unit3(tuple(centre[i] - eye[i] for i in range(3)))
            up = _unit3(up)
        else:
            _right, up, forward = self.screen_basis()
        axes = self._cube_axes()

        def on_axis(v) -> bool:
            return max(abs(sum(a * b for a, b in zip(v, axis)))
                       for axis in axes) > 0.9995

        return on_axis(forward) and on_axis(up)

    def _cube_axes(self):
        setup = self.view_setup()
        return (tuple(setup.right()), tuple(setup.front), tuple(setup.top))

    def _snap_to_cube(self, v) -> Tuple[float, float, float]:
        """The axis of the cube nearest ``v``, with its sign."""
        best, sign, most = None, 1.0, -1.0
        for axis in self._cube_axes():
            dot = sum(a * b for a, b in zip(v, axis))
            if abs(dot) > most:
                best, sign, most = axis, (1.0 if dot >= 0 else -1.0), abs(dot)
        return tuple(sign * c for c in best)

    def _sync_square(self) -> None:
        """Show the turning arrows when square to a face, hide them when
        not.  Cheap enough to ask on every frame, and only changes what is
        drawn when the answer changes."""
        # swinging from one face to the next is square all the way, so the
        # arrows do not fade out and in on every click of one; to a corner
        # it is not, and they go before the cube turns under them
        square = self.is_square()
        if square == self._square:
            return
        self._square = square
        self._update_arrows()

    def cube_step(self, name: str, animate: bool = True) -> bool:
        """What a turning arrow does: to the face above, below, left or
        right, or a quarter turn either way, ending square to the cube."""
        right, up, forward = self.screen_basis()
        neg = lambda v: tuple(-c for c in v)       # noqa: E731
        steps = {
            "face_up": (neg(up), forward),
            "face_down": (up, neg(forward)),
            "face_left": (right, up),
            "face_right": (neg(right), up),
            "roll_ccw": (forward, right),
            "roll_cw": (forward, neg(right)),
        }
        if name not in steps:
            return False
        look, new_up = steps[name]
        self.aim(self._snap_to_cube(look), self._snap_to_cube(new_up),
                 fit=False, animate=animate)
        return True

    def button_at(self, x: int, y: int) -> Optional[str]:
        """The house or an arrow under this point, by name, or None."""
        for name in self._shown_buttons():
            at = self.CUBE_BUTTONS[name][0]
            cx, cy = self.width() - at[0], at[1]
            wide = high = self.BUTTON_REACH
            if name in self.NAV_BUTTONS:
                # side by side on their panel: no gap between two of them
                # for a click to go through to the model
                wide = self.NAV_HALF
                high = (_NAV_MORE if name == "nav_orbit_more"
                        else _NAV_STEP) / 2.0
            if abs(x - cx) <= wide and abs(y - cy) <= high:
                return name
        return None

    def over_home(self, x: int, y: int) -> bool:
        """Is the house under this point?"""
        return self.button_at(x, y) == "home"

    def _hover_buttons(self, pos: QtCore.QPoint) -> None:
        near = self._near_cube(pos)
        if near != self._arrows_near:
            self._arrows_near = near
            self._update_arrows()
        hot = self.button_at(pos.x(), pos.y())
        if hot == self._button_hot:
            return
        self._button_hot = hot
        for name in self._shown_buttons():
            drawn = self._cube_buttons[name]
            self._colour_button(name, drawn)
            self.context.Redisplay(drawn, False)
        self.redraw()
        if hot:
            # moving from one button to the next only changes the words of
            # the tip already up, which nothing else translates
            from . import i18n
            QtWidgets.QToolTip.showText(self.mapToGlobal(pos),
                                        i18n.tr(self.BUTTON_TIPS[hot]), self)
        else:
            QtWidgets.QToolTip.hideText()

    def set_fov(self, degrees):
        if self._ready:
            camera = self.view.Camera()
            scale = camera.Scale()
            camera.SetFOVy(degrees)
            camera.SetScale(scale)
            self.view.ZFitAll()
            self.redraw()

    def set_projection(self, orthographic: bool) -> None:
        if not self._ready:
            return
        cam = self.view.Camera()
        cam.SetProjectionType(
            Graphic3d_Camera.Projection_Orthographic if orthographic
            else Graphic3d_Camera.Projection_Perspective)
        self.redraw()

    def is_orthographic(self) -> bool:
        if not self._ready:
            return True
        return (self.view.Camera().ProjectionType()
                == Graphic3d_Camera.Projection_Orthographic)

    # anything else a fit should take in besides the scene: the sketch
    # being drawn, which is overlay rather than scenery to OCCT
    fit_extra: Optional[Callable[[], Sequence[Tuple[float, float, float]]]] = None

    # the corners of the finished sketches on show, which are overlay too;
    # they go when the overlay does (see clear_overlay)
    fit_shown: Sequence[Tuple[float, float, float]] = ()

    # how long a fit asked for by hand takes to glide into place
    FIT_GLIDE_MS = 700

    def fit_all(self, animate: bool = False) -> None:
        """Bring everything into view.

        Asked for by hand (the wheel clicked twice, the Fit button, Home) it
        glides there over most of a second, so it is plain where the view
        went; anything the program fits for itself jumps straight there.
        """
        if not self._ready:
            return
        if animate and self.isVisible():
            self.animate_to(self._fit_camera, duration_ms=self.FIT_GLIDE_MS)
            return
        self.finish_animation()
        self._fit_camera()
        self.redraw()

    def _fit_camera(self) -> None:
        """Put the camera where a fit wants it, drawing nothing."""
        extra = self._fit_points()
        if extra and self._fit_with(extra):
            pass
        else:
            self.view.FitAll(0.06, False)
        try:
            self.view.ZFitAll()
        except Exception:
            pass

    def _fit_points(self) -> List[Tuple[float, float, float]]:
        """What a fit takes in besides the scene: the sketch being drawn,
        or with none open the finished ones on show."""
        if self.fit_extra is None:
            return list(self.fit_shown)
        try:
            return list(self.fit_extra())
        except Exception:
            return []

    def _fit_with(self, points) -> bool:
        """Fit the scene and some points besides it."""
        from OCP.Bnd import Bnd_Box
        try:
            box = self.view.View().MinMaxValues(False)
        except Exception:
            box = Bnd_Box()
        try:
            if box.IsVoid() and self._model_shape is not None:
                xmin, ymin, zmin, xmax, ymax, zmax = kernel.bounding_box(
                    self._model_shape)
                box.Update(xmin, ymin, zmin, xmax, ymax, zmax)
            for p in points:
                box.Add(gp_Pnt(float(p[0]), float(p[1]), float(p[2])))
            # never a single point: give it a little body to frame
            box.Enlarge(1e-3)
            self.view.FitAll(box, 0.06, False)
        except Exception:
            return False
        return True

    def view_direction(self):
        """The unit vector from what is looked at towards the camera."""
        camera = self.view.Camera()
        eye, centre = camera.Eye(), camera.Center()
        d = (eye.X() - centre.X(), eye.Y() - centre.Y(), eye.Z() - centre.Z())
        n = math.sqrt(sum(c * c for c in d)) or 1.0
        return tuple(c / n for c in d)

    def eye_side(self, plane: SketchPlane) -> float:
        """1.0 when the camera sees a plane from the side its normal points
        to, -1.0 when it sees it from behind."""
        if not self._ready:
            return 1.0
        try:
            camera = self.view.Camera()
            eye, centre = camera.Eye(), camera.Center()
            toward = (eye.X() - centre.X(), eye.Y() - centre.Y(),
                      eye.Z() - centre.Z())
        except Exception:
            return 1.0
        dot = sum(a * b for a, b in zip(toward, plane.normal))
        return -1.0 if dot < -1e-9 else 1.0

    def _square_on(self, plane: SketchPlane) -> None:
        """Look straight at a plane from the side the camera is on already.

        Not from the side its normal happens to point to: an origin plane
        looked at from below, or a face whose axis points into the part,
        used to swing the view round to the far side of the model.
        """
        side = self.eye_side(plane)
        n = plane.normal
        self.view.SetProj(n[0] * side, n[1] * side, n[2] * side)

    def look_at_plane(self, plane: SketchPlane, fit: bool = True,
                      default_span: float = 180.0,
                      animate: bool = False,
                      around: Optional[Sequence[float]] = None) -> None:
        """Orient the camera square-on to a sketch plane.  With no model to
        fit, ``around`` is the middle of what there is to see (the plane's
        origin if not given) and ``default_span`` how much of it."""
        if not self._ready:
            return

        from ..core import prefs, viewsetup
        current = self.camera_state()
        if not current:
            return
        n, y = viewsetup.sketch_orientation(
            plane, self.view_direction(), current[2], prefs.prefs().sketch_minimum_rotation)

        def apply() -> None:
            self.view.SetProj(*n)
            try:
                self.view.SetUp(y[0], y[1], y[2])
            except Exception:
                pass
            if fit and self.has_model:
                self.fit_all()
            else:
                # nothing to fit to yet, so frame a sensible working area
                # on the plane itself, wherever it is
                self.set_span(default_span, around if around is not None
                              else plane.origin)
            self.redraw()

        if animate:
            self.animate_to(apply)
        else:
            apply()

    def look_normal_to(self, plane: SketchPlane, animate: bool = True,
                       up: Optional[Sequence[float]] = None) -> None:
        """Face the camera straight at a plane, keeping the current zoom;
        ``up`` up the screen, or the plane's own Y."""
        if not self._ready:
            return

        def apply() -> None:
            self._square_on(plane)
            y = up if up is not None else plane.ydir
            try:
                self.view.SetUp(y[0], y[1], y[2])
            except Exception:
                pass
            self.redraw()

        if animate:
            self.animate_to(apply)
        else:
            apply()

    # -- camera animation ---------------------------------------------------

    def animate_to(self, apply: Callable[[], None],
                   duration_ms: int = 320) -> None:
        """Ease the camera from where it is to wherever ``apply`` puts it.

        The eye, target and scale are interpolated directly rather than going
        through OCCT's animation classes, which keeps this independent of the
        camera's internal state machine.
        """
        self._realistic_hold()
        camera = self.view.Camera()
        try:
            start = (_vec3(camera.Eye()), _vec3(camera.Center()),
                     _vec3(camera.Up()), float(camera.Scale()))
        except Exception:
            apply()
            return

        # Gone to and back from without a frame drawn: OCCT draws after each
        # camera call, and the view flashed where it was going before it set
        # off from where it was.
        with self.one_frame():
            apply()

            try:
                end = (_vec3(camera.Eye()), _vec3(camera.Center()),
                       _vec3(camera.Up()), float(camera.Scale()))
            except Exception:
                return

            if all(abs(a - b) < 1e-9
                   for pair in zip(start[:3], end[:3])
                   for a, b in zip(pair[0], pair[1])) \
                    and abs(start[3] - end[3]) < 1e-9:
                return                   # nothing actually moved

            self.finish_animation()

            if not self.isVisible() or duration_ms <= 0:
                return                   # nothing to animate against

            self._set_camera(*start)
            try:
                self.view.ZFitAll()      # and nothing clipped there
            except Exception:
                pass

        # by the clock, not by frames: on a slow machine (or a busy one)
        # each frame takes longer, and twenty frames of a 0.3 s turn took
        # 3 s; this way it skips frames and still ends on time
        clock = QtCore.QElapsedTimer()
        clock.start()
        self._animation_step = 0
        self._animation_end = end

        # A move that only pans and zooms, which is what a fit is, slides
        # the model straight to where it ends up.  Easing the centre and
        # the zoom each on their own made it swing round in an arc on the
        # way, because a point's place on screen is its offset over the
        # zoom and the two did not keep step.
        def facing(cam):
            return _unit3(tuple(cam[1][i] - cam[0][i] for i in range(3)))

        straight = (start[3] > 0 and end[3] > 0
                    and sum(a * b for a, b in zip(facing(start), facing(end)))
                    > 1.0 - 1e-9
                    and sum(a * b for a, b in zip(_unit3(start[2]),
                                                  _unit3(end[2])))
                    > 1.0 - 1e-9)

        if not straight:
            from OCP.gp import gp_Mat, gp_Quaternion, gp_QuaternionSLerp

            def rotation(cam):
                back = tuple(-v for v in facing(cam))
                right = _unit3(_cross3(cam[2], back))
                up = _cross3(back, right)
                return gp_Quaternion(gp_Mat(*right, *up, *back))

            turn = gp_QuaternionSLerp(rotation(start), rotation(end))

        def tick() -> None:
            self._animation_step += 1
            t = clock.elapsed() / float(duration_ms)
            if t >= 1.0:
                self.finish_animation()
                return
            # smoothstep, so the move settles instead of stopping dead
            e = t * t * (3.0 - 2.0 * t)
            # the zoom by ratio rather than by difference, so a big zoom
            # out does not rush at the start and crawl at the end
            if start[3] > 0 and end[3] > 0:
                scale = start[3] * (end[3] / start[3]) ** e
            else:
                scale = start[3] + (end[3] - start[3]) * e
            if straight:
                # the centre placed so the point the view ends on crosses
                # the screen in a straight line at an even pace
                k = (scale / start[3]) * (1.0 - e)
                centre = tuple(end[1][i] - k * (end[1][i] - start[1][i])
                               for i in range(3))
                back = _lerp3(tuple(start[0][i] - start[1][i]
                                    for i in range(3)),
                              tuple(end[0][i] - end[1][i] for i in range(3)),
                              e)
                eye = tuple(centre[i] + back[i] for i in range(3))
                self._set_camera(eye, centre, end[2], scale)
            else:
                # Interpolate a rotation, never two opposing up vectors or
                # eye points through the centre of the model.
                q = gp_Quaternion()
                turn.Interpolate(e, q)
                frame = q.GetMatrix()
                up = tuple(frame.Value(2, j) for j in (1, 2, 3))
                centre = _lerp3(start[1], end[1], e)
                radius = (math.dist(start[0], start[1]) * (1 - e)
                          + math.dist(end[0], end[1]) * e)
                eye = tuple(centre[j] + radius * frame.Value(3, j + 1) for j in range(3))
                self._set_camera(eye, centre, up, scale)
            with self.one_frame():
                try:
                    self.view.ZFitAll()  # nothing clipped on the way
                except Exception:
                    pass
                self.redraw()

        self._animation = QtCore.QTimer(self)
        self._animation.setInterval(16)
        self._animation.timeout.connect(tick)
        self._animation.start()

    def finish_animation(self) -> None:
        """Stop any camera move, leaving the camera where it was heading."""
        if self._animation is None:
            return
        self._animation.stop()
        self._animation = None
        if self._animation_end is not None:
            self._set_camera(*self._animation_end)
            self._animation_end = None
            self.refresh_grid()
            self.redraw()

    def _set_camera(self, eye, centre, up, scale: float) -> None:
        try:
            camera = self.view.Camera()
            camera.SetUp(gp_Dir(*up))
            camera.SetEyeAndCenter(gp_Pnt(*eye), gp_Pnt(*centre))
            camera.SetScale(scale)
        except Exception:
            pass

    def camera_state(self) -> Optional[Tuple]:
        """Everything needed to put this view back exactly as it is.

        Each open document keeps its own, so switching tabs returns you to
        the view you left rather than resetting to the home orientation.
        """
        if not self._ready:
            return None
        try:
            camera = self.view.Camera()
            eye, centre, up = camera.Eye(), camera.Center(), camera.Up()
            return ((eye.X(), eye.Y(), eye.Z()),
                    (centre.X(), centre.Y(), centre.Z()),
                    (up.X(), up.Y(), up.Z()),
                    camera.Scale(), self.is_orthographic())
        except Exception:
            return None

    @staticmethod
    def carried(state: Optional[Tuple], trsf) -> Optional[Tuple]:
        """A camera state moved by a transform, eye, target and up alike.

        Whatever is on screen moved by the same transform looks exactly as
        it did: stepping into a part puts the rest of the machine in the
        part's frame, and the view goes with it so nothing jumps.
        """
        if not state:
            return state
        eye, centre, up, scale, orthographic = state
        e = gp_Pnt(*eye).Transformed(trsf)
        c = gp_Pnt(*centre).Transformed(trsf)
        u = gp_Dir(*up).Transformed(trsf)
        return ((e.X(), e.Y(), e.Z()), (c.X(), c.Y(), c.Z()),
                (u.X(), u.Y(), u.Z()), scale, orthographic)

    def restore_camera(self, state: Optional[Tuple]) -> bool:
        if not self._ready or not state:
            return False
        self.finish_animation()
        eye, centre, up, scale, orthographic = state
        self.set_projection(bool(orthographic))
        self._set_camera(eye, centre, up, scale)
        try:
            self.view.ZFitAll()
        except Exception:
            pass
        self.refresh_grid()
        self.redraw()
        return True

    def set_span(self, millimetres: float,
                 centre: Sequence[float] = (0.0, 0.0, 0.0)) -> None:
        """Frame roughly ``millimetres`` across the viewport, about
        ``centre``, looking the way the camera already looks.

        The eye moves with the centre.  Moving the centre alone turned the
        view: a sketch started on a plane away from the origin, in a part
        with no solid yet, was looked at askew, from where the eye had
        been towards the origin."""
        if not self._ready:
            return
        try:
            cam = self.view.Camera()
            d = cam.Direction()
            far = cam.Distance()
            c = gp_Pnt(*[float(v) for v in centre])
            eye = gp_Pnt(c.X() - d.X() * far, c.Y() - d.Y() * far,
                         c.Z() - d.Z() * far)
            cam.SetEyeAndCenter(eye, c)
            self.view.SetSize(float(millimetres))
        except Exception:
            pass

    @contextlib.contextmanager
    def collecting(self):
        """Hand back what gets drawn in here, kept out of the overlay.

        For pictures with a life of their own, like the hidden item the
        tree has picked: an overlay is cleared whenever a sketch redraws,
        and these come and go with the tree's selection instead.
        """
        start = len(self._overlay)
        got: List[Any] = []
        try:
            yield got
        finally:
            got.extend(self._overlay[start:])
            del self._overlay[start:]

    def on_top(self, drawn) -> None:
        """Draw these over the model, never hidden by it: a measurement's
        line through a solid, an arrow inside a see-through preview."""
        if not self._ready:
            return
        for ais in drawn:
            try:
                self.context.SetZLayer(ais, Graphic3d_ZLayerId_Topmost)
            except Exception:
                pass

    def over_all(self, drawn) -> None:
        """Draw these over everything, a see-through preview too, which
        would otherwise wash a drag arrow inside it out to a ghost."""
        if not self._ready:
            return
        from OCP.Graphic3d import Graphic3d_ZLayerId_TopOSD
        for ais in drawn:
            try:
                self.context.SetZLayer(ais, Graphic3d_ZLayerId_TopOSD)
            except Exception:
                pass

    def show_drawn(self, drawn, shown: bool) -> None:
        """Put away what collecting() handed out, or bring it back, without
        making it again: the frames of a thing that moves."""
        if not self._ready:
            return
        for ais in drawn:
            if shown:
                self.context.Display(ais, False)
            else:
                self.context.Erase(ais, False)

    def remove_drawn(self, drawn) -> None:
        """Take away what collecting() handed out."""
        if not self._ready:
            return
        for ais in drawn:
            try:
                self.context.Remove(ais, False)
            except Exception:
                pass

    # the sketches drawn with each component, which go where it goes
    _sketches_by_id: Dict[int, list] = {}

    def draw_component_sketch(self, occurrence_id: int, shape, colour: str,
                              width: float) -> None:
        ais = self.draw_shape(shape, colour, width, fittable=True)
        self.__dict__.setdefault("_sketches_by_id", {}).setdefault(
            int(occurrence_id), []).append(ais)

    def move_component(self, occurrence_id: int, trsf) -> bool:
        """Shift one component's picture, without rebuilding anything.

        ``trsf`` takes it from where it was drawn to where it is now.  The
        frame is drawn once the mouse has stopped sending moves for this
        turn of the event loop, so a burst of them costs one redraw.
        """
        ais = self._component_ais.get(int(occurrence_id))
        if not self._ready or ais is None:
            return False
        from OCP.TopLoc import TopLoc_Location
        self.context.SetLocation(ais, TopLoc_Location(trsf))
        self._place_textures(int(occurrence_id))
        thread = getattr(self, "_threads_by_id", {}).get(int(occurrence_id))
        if thread is not None:
            self.context.SetLocation(thread, TopLoc_Location(trsf))
        for decal in getattr(self, "_decals_by_id", {}).get(
                int(occurrence_id), ()):
            self.context.SetLocation(decal, TopLoc_Location(trsf))
        for sketch in self._sketches_by_id.get(int(occurrence_id), ()):
            self.context.SetLocation(sketch, TopLoc_Location(trsf))
        self.request_frame()
        return True

    def fade_component(self, occurrence_id: int, opacity: float) -> None:
        """Show one component this solid, 0 gone to 1 as it is, until it
        is next drawn afresh."""
        oid = int(occurrence_id)
        ais = self._component_ais.get(oid)
        if not self._ready or ais is None:
            return
        faded = self._faded
        opacity = min(1.0, max(0.0, float(opacity)))
        held = faded.get(id(ais))
        if (held[1] if held else 1.0) == opacity:
            return
        if held is None:
            own = self._own_alpha.get(id(ais))
            held = (ais, 1.0, float(own[1]) if own else
                    float(ais.Transparency()))
        ctx = self.context
        if opacity <= 0.004:
            ctx.Erase(ais, False)
        else:
            if not ctx.IsDisplayed(ais):
                ctx.Display(ais, False)
            ctx.SetTransparency(ais, 1.0 - (1.0 - held[2]) * opacity, False)
        # a picture laid over a body, and the lines of its threads, do not
        # fade: they are there or not
        thread = getattr(self, "_threads_by_id", {}).get(oid)
        for face in list(getattr(self, "_texture_by_id", {}).get(
                oid, ())) + ([thread] if thread is not None else []) + list(
                    getattr(self, "_decals_by_id", {}).get(oid, ())):
            if opacity >= 1.0:
                ctx.Display(face, False)
                ctx.Deactivate(face)
            else:
                ctx.Erase(face, False)
        if opacity >= 1.0:
            faded.pop(id(ais), None)
        else:
            faded[id(ais)] = (ais, opacity, held[2])
        self.request_frame()

    def swap_component(self, occurrence_id: int, shape) -> bool:
        """Another body for one component, everything else about it kept:
        a sub-assembly with something moved inside it."""
        ais = self._component_ais.get(int(occurrence_id))
        self._finish_textures()
        if not self._ready or ais is None or shape is None:
            return False
        mesh.mesh_all([shape])
        kernel.mark_seams(shape)
        looks = self._component_looks.get(int(occurrence_id))
        if looks:
            ais.ClearCustomAspects()
        ais.Set(shape)
        if looks:
            self._paint_parts(ais, shape, looks)
            pieces = [p for p, _l in self._look_pieces(shape, looks)]
        else:
            pieces = [shape]
        self.context.Redisplay(ais, False)
        # the pictures laid over its parts go where the parts have gone
        oid = int(occurrence_id)
        remembered = getattr(self, "_texture_wanted", {}).get("components")
        if remembered:
            fresh = iter(pieces)
            for i, entry in enumerate(remembered):
                if len(entry) > 2 and entry[2] == oid:
                    piece = next(fresh, None)
                    if piece is not None:
                        remembered[i] = (piece,) + tuple(entry[1:])
        for part in getattr(self, "_texture_parts", {}).get(oid, ()):
            if part[0] < len(pieces):
                part[2] = pieces[part[0]].Location()
        self._place_textures(oid)
        self.request_frame()
        return True

    def _place_textures(self, oid: int) -> None:
        """The pictures over a component put where its parts are: moved as
        the component is, and within it as each part has been."""
        ais = self._component_ais.get(oid)
        if ais is None:
            return
        whole = ais.LocalTransformation()
        from OCP.TopLoc import TopLoc_Location
        for _index, laid, now, drawn in getattr(
                self, "_texture_parts", {}).get(oid, ()):
            at = TopLoc_Location(whole).Multiplied(
                now.Multiplied(laid.Inverted()))
            for face in drawn:
                self.context.SetLocation(face, at)

    def request_frame(self) -> None:
        """Redraw soon, once, however many times this is asked for."""
        if not self._ready or getattr(self, "_frame_pending", False):
            return
        self._frame_pending = True

        def draw() -> None:
            self._frame_pending = False
            self.redraw()

        QtCore.QTimer.singleShot(0, draw)

    # frame times are kept for the readout, the last this many
    FRAME_SAMPLES = 30
    # Antialiasing while the view is being moved; None leaves it alone.
    # Measured on the excavator: with one frame per turn the view keeps up
    # with a 1000 Hz mouse at the usual eight samples, and switching to
    # none for the drag made it worse, the switch costing more than the
    # samples saved.  Kept as a setting for weaker graphics.
    MOVING_MSAA = None

    frame_timed = QtCore.Signal(float)        # ms, averaged, when asked for
    section_drag_pressed = QtCore.Signal()
    # a press on whatever drag_handle says it is: an axis drag has begun,
    # and this is how far along the axis the press was
    handle_drag_started = QtCore.Signal(float)
    handle_hover_changed = QtCore.Signal(bool)

    def redraw(self) -> None:
        if not self._ready or self.view is None:
            return
        # closing the program's window takes this one with it, and a drawing
        # still owed, a dimension's after a zoom, would crash
        if not self.internalWinId():
            return
        # a full frame may change what is lit up: the next hover draws
        self._lit_owner = None
        if getattr(self, "_frame_depth", 0):
            # inside one_frame: drawn once, when it is done
            self._frame_dirty = True
            return
        if self._plane_names:
            try:
                self._turn_plane_names()
            except Exception:
                pass
        if self._cube_buttons:
            try:
                self._sync_square()
            except Exception:
                pass
        if not getattr(self, "show_frame_time", False):
            self.view.Redraw()
            return
        started = time.perf_counter()
        self.view.Redraw()
        took = (time.perf_counter() - started) * 1000.0
        samples = getattr(self, "_frame_samples", [])
        samples.append(took)
        del samples[:-self.FRAME_SAMPLES]
        self._frame_samples = samples
        self.frame_timed.emit(sum(samples) / len(samples))

    def set_frame_time(self, on: bool) -> None:
        """Report how long each frame takes, for finding what is slow."""
        self.show_frame_time = bool(on)
        self._frame_samples = []
        if not on:
            self.frame_timed.emit(-1.0)

    @contextlib.contextmanager
    def camera_only(self):
        """Move the camera without drawing; one frame is asked for after.

        A mouse sends hundreds of moves a second, and each one used to draw
        the whole model.  The frames queued up behind each other, so the
        view stuttered and lagged behind the hand.  Now each move only
        moves the camera, and however many arrive before the next frame
        can be drawn, that frame shows where they all ended up.
        """
        with self.one_frame(defer=True):
            yield

    def _realistic(self, traced: bool) -> None:
        """Realistic: the view ray traced, shadows and real glass, while
        it rests; drawn the quick way while it moves, a moment after which
        it is traced again (OpenCASCADE's ray tracer on the graphics card:
        a frame of a big assembly takes a tenth of a second, too slow to
        turn but fine to look at)."""
        if not self._ready:
            return
        from OCP.Graphic3d import Graphic3d_RenderingMode
        try:
            params = self.view.ChangeRenderingParams()
            want = (Graphic3d_RenderingMode.Graphic3d_RM_RAYTRACING if traced
                    else Graphic3d_RenderingMode.Graphic3d_RM_RASTERIZATION)
            if params.Method != want:
                params.Method = want
                if traced:
                    params.RaytracingDepth = 2
                    params.IsShadowEnabled = self.object_shadows
                    params.IsTransparentShadowEnabled = self.object_shadows
                    params.IsReflectionEnabled = False
                    params.IsAntialiasingEnabled = True
                    self._first_trace()
                self.view.Redraw()
        except Exception:                               # noqa: BLE001
            pass

    def _realistic_hold(self) -> None:
        """The view is being moved in Realistic: quick until it rests."""
        if self.display_mode != "realistic":
            return
        self._realistic(False)
        timer = getattr(self, "_realistic_timer", None)
        if timer is None:
            timer = self._realistic_timer = QtCore.QTimer(self)
            timer.setSingleShot(True)
            timer.timeout.connect(self._realistic_rest)
        timer.start(self.REALISTIC_REST_MS)

    def _realistic_rest(self) -> None:
        if self.display_mode == "realistic" and not getattr(
                self, "_moving", False):
            self._realistic(True)

    def begin_moving(self) -> None:
        """The view starts moving: drawing gets lighter until it stops."""
        if getattr(self, "_moving", False) or not self._ready:
            return
        self._realistic_hold()
        self._moving = True
        # a collection in the middle of a drag is a frame dropped for
        # nothing; it can wait until the hand stops
        self._gc_was = gc.isenabled()
        gc.disable()
        self._msaa_before = None
        if self.MOVING_MSAA is not None:
            try:
                params = self.view.ChangeRenderingParams()
                if params.NbMsaaSamples != self.MOVING_MSAA:
                    self._msaa_before = params.NbMsaaSamples
                    params.NbMsaaSamples = self.MOVING_MSAA
            except Exception:
                self._msaa_before = None

    def end_moving(self) -> None:
        """The view has stopped: full quality again, drawn at once."""
        if not getattr(self, "_moving", False):
            return
        self._moving = False
        self._pivot = None
        self._drop_pivot_mark()
        if self._msaa_before is not None:
            try:
                self.view.ChangeRenderingParams().NbMsaaSamples = \
                    self._msaa_before
            except Exception:
                pass
            self._msaa_before = None
        if getattr(self, "_gc_was", True):
            gc.enable()
        self.refresh_grid()
        self.redraw()
        self._realistic_hold()

    @contextlib.contextmanager
    def one_frame(self, defer: bool = False):
        """Make several camera moves and draw the outcome once.

        OCCT redraws after every camera call while immediate update is on,
        so a SpaceMouse frame that panned, zoomed and turned drew the whole
        model three or four times, and the grid once more; the more axes
        pushed, the more frames behind the view fell.  Inside this, the
        moves only move the camera, and the one redraw comes at the end.
        """
        if not self._ready or self.view is None:
            yield
            return
        depth = getattr(self, "_frame_depth", 0)
        if depth == 0:
            self._frame_dirty = False
            try:
                self._frame_immediate = self.view.SetImmediateUpdate(False)
            except Exception:
                self._frame_immediate = None
        self._frame_depth = depth + 1
        try:
            yield
        finally:
            self._frame_depth -= 1
            if self._frame_depth == 0:
                if self._frame_immediate is not None:
                    try:
                        self.view.SetImmediateUpdate(self._frame_immediate)
                    except Exception:
                        pass
                if self._frame_dirty or defer:
                    self._frame_dirty = False
                    if defer:
                        self.request_frame()
                    else:
                        self.redraw()

    # ------------------------------------------------------------- overlays

    def build_origin_geometry(self) -> None:
        """Origin point, three axes and three planes, like Inventor's Origin."""
        if not self._ready:
            return
        ctx = self.context
        for obj in self._origin_ais:
            ctx.Remove(obj, False)
        self._origin_ais = []

        if not self.show_origin:
            self.redraw()
            return

        # The axes keep one size on screen whatever the model is: a
        # fixed length in millimetres dwarfed a small part and vanished
        # next to a big one.  Zoom persistence about the origin counts
        # the length in screen pixels instead.
        from OCP.Graphic3d import (Graphic3d_TransformPers,
                                   Graphic3d_TransModeFlags)
        size = self.ORIGIN_AXIS_PIXELS
        pers = Graphic3d_TransformPers(
            Graphic3d_TransModeFlags.Graphic3d_TMF_ZoomPers,
            gp_Pnt(0, 0, 0))
        axes = (
            ((1, 0, 0), "#d1544f"),
            ((0, 1, 0), "#6fbf5f"),
            ((0, 0, 1), "#4f8fd1"),
        )
        for vector, colour in axes:
            edge = BRepBuilderAPI_MakeEdge(
                gp_Pnt(-vector[0] * size, -vector[1] * size, -vector[2] * size),
                gp_Pnt(vector[0] * size, vector[1] * size, vector[2] * size),
            ).Edge()
            ais = AIS_Shape(edge)
            ais.SetColor(_col(colour))
            ais.SetWidth(1.3)
            ais.SetInfiniteState(True)
            ais.SetTransformPersistence(pers)
            ctx.Display(ais, False)
            ctx.Deactivate(ais)
            self._origin_ais.append(ais)

        origin = AIS_Point(Geom_CartesianPoint(gp_Pnt(0, 0, 0)))
        origin.SetColor(_col(C.origin_mark))
        origin.Attributes().SetPointAspect(Prs3d_PointAspect(
            Aspect_TypeOfMarker.Aspect_TOM_O_PLUS, _col(C.origin_mark),
            1.4))
        origin.SetInfiniteState(True)
        ctx.Display(origin, False)
        ctx.Deactivate(origin)
        self._origin_ais.append(origin)

        self.redraw()

    def set_show_origin(self, visible: bool) -> None:
        self.show_origin = visible
        self.build_origin_geometry()

    # -- origin plane picker ------------------------------------------------

    @staticmethod
    def plane_face(plane: SketchPlane, size: float,
                   centre: Tuple[float, float] = (0.0, 0.0)):
        """A square patch of ``plane``, used for previews and picking.

        ``centre`` is in sketch coordinates: a plane derived from a model face
        has its origin wherever the underlying surface is anchored, which is
        rarely the middle of the face, so the drawn square would otherwise sit
        off to one side.
        """
        cu, cv = centre
        corners = [plane.to_3d(cu - size, cv - size),
                   plane.to_3d(cu + size, cv - size),
                   plane.to_3d(cu + size, cv + size),
                   plane.to_3d(cu - size, cv + size)]
        builder = BRepBuilderAPI_MakePolygon()
        for c in corners:
            builder.Add(gp_Pnt(*c))
        builder.Close()
        if not builder.IsDone():
            return None
        maker = BRepBuilderAPI_MakeFace(builder.Wire())
        return maker.Face() if maker.IsDone() else None

    # How see-through a plane's sheet is, and its highlight when the
    # cursor is on it: faint enough that the model shows through both.
    PLANE_FILL = 0.92
    PLANE_HIGHLIGHT = 0.78

    def draw_plane(self, plane: SketchPlane, size: float, colour: str,
                   preview: bool = False, transparency: float = PLANE_FILL,
                   centre: Tuple[float, float] = (0.0, 0.0),
                   layer=Graphic3d_ZLayerId_Top,
                   edge_width: float = 2.2) -> Optional[AIS_Shape]:
        face = self.plane_face(plane, size, centre)
        if face is None:
            return None
        ais = AIS_Shape(face)
        tint = _col(colour)
        ais.SetColor(tint)
        ais.SetDisplayMode(1)
        drawer = ais.Attributes()
        drawer.SetFaceBoundaryDraw(True)
        drawer.SetFaceBoundaryAspect(Prs3d_LineAspect(
            tint, Aspect_TypeOfLine.Aspect_TOL_SOLID, edge_width))
        self._add(ais, preview, layer)
        # Every overlay is marked infinite so Fit All leaves it out, and
        # OCCT draws an infinite shape as wireframe whatever its display
        # mode: that is what left the plane picker, the Plane tool and a
        # plane being dragged off a face as bare outlines.  A sheet is
        # finite, so it gets its fill.
        ais.SetInfiniteState(False)
        self._see_through_highlight(ais)
        # through the context once it is shown: set on the shape before,
        # the fill was dropped and a plane was only ever its outline
        if self.context is not None:
            self.context.SetTransparency(ais, transparency, False)
            # and drawn again: without it the sheet keeps the presentation
            # it was first given, which has no fill at all
            self.context.Redisplay(ais, False)
        return ais

    def _see_through_highlight(self, ais: AIS_Shape) -> None:
        """Hover or pick a plane without it hiding what is behind it.

        The context's own highlight is solid, which suits a face but turned
        a plane under the cursor into a wall across the model.  The plane
        gets the same colours, see-through.
        """
        ctx = self.context
        if ctx is None:
            return
        for kind, setter in (
                (Prs3d_TypeOfHighlight.Prs3d_TypeOfHighlight_Dynamic,
                 ais.SetDynamicHilightAttributes),
                (Prs3d_TypeOfHighlight.Prs3d_TypeOfHighlight_Selected,
                 ais.SetHilightAttributes)):
            try:
                style = ctx.HighlightStyle(kind)
                drawer = Prs3d_Drawer()
                drawer.SetLink(style)
                drawer.SetColor(style.Color())
                drawer.SetMethod(style.Method())
                drawer.SetDisplayMode(1)
                drawer.SetZLayer(style.ZLayer())
                drawer.SetTransparency(self.PLANE_HIGHLIGHT)
                setter(drawer)
            except Exception:
                pass

    # -- planes shown on the model all the time -----------------------------

    PLANE_COLOURS = {"XY": "#4f8fd1", "XZ": "#6fbf5f", "YZ": "#d1544f"}

    def show_planes(self, planes: Dict[str, SketchPlane],
                    size: float = 45.0,
                    labels: Optional[Dict[str, str]] = None,
                    axes: Optional[Dict[str, Tuple[Sequence[float],
                                                   Sequence[float]]]] = None
                    ) -> None:
        """Display datum and work planes as translucent, pickable sheets.

        They behave like faces: hovering highlights them and right-clicking
        one offers to sketch on it.  Feature dialogs filter them back out, so
        a plane can never be mistaken for model geometry.
        """
        self.hide_planes()
        if not self._ready:
            return

        for key, plane in planes.items():
            colour = self.PLANE_COLOURS.get(key, "#c8a24f")
            # a faint fill at the plane's true depth, so the part hides
            # what is behind it and where the plane passes through the
            # part can be seen, without the sheet getting in the way
            ais = self.draw_plane(plane, size, colour,
                                  layer=Graphic3d_ZLayerId_Default,
                                  edge_width=1.6)
            if ais is None:
                continue
            if ais in self._overlay:
                self._overlay.remove(ais)
            self.context.Activate(ais, SEL_SHAPE, True)
            self._plane_display[key] = ais

            suffix = " Plane" if key in self.PLANE_COLOURS else ""
            words = (labels or {}).get(key) or "%s%s" % (key, suffix)
            self._plane_display_labels.append(
                self._name_plane(plane, size, words, colour, 13.0))

        for key, (a, b) in (axes or {}).items():
            try:
                edge = BRepBuilderAPI_MakeEdge(kernel.pnt(a),
                                               kernel.pnt(b)).Edge()
            except Exception:
                continue
            colour = "#c8a24f"
            ais = AIS_Shape(edge)
            ais.SetColor(_col(colour))
            ais.SetWidth(2.4)
            self.context.Display(ais, False)
            ais.SetInfiniteState(False)
            self.context.Activate(ais, SEL_SHAPE, True)
            self._axis_display[key] = ais
            words = (labels or {}).get(key) or key
            text = self.draw_text(words, tuple(b), colour, 13.0)
            if text in self._overlay:
                self._overlay.remove(text)
            self._plane_display_labels.append(text)

        self.redraw()

    def hide_planes(self) -> None:
        if not self._ready:
            return
        for ais in self._plane_display.values():
            self.context.Remove(ais, False)
        for ais in self._axis_display.values():
            self.context.Remove(ais, False)
        for label in self._plane_display_labels:
            self.context.Remove(label, False)
        self._plane_names = [n for n in self._plane_names if not any(
            n[0] is label for label in self._plane_display_labels)]
        self._plane_display = {}
        self._axis_display = {}
        self._plane_display_labels = []

    # -- a plane's name, in its corner ---------------------------------------

    def _name_plane(self, plane: SketchPlane, size: float, words: str,
                    colour: str, height: float) -> AIS_InteractiveObject:
        """A plane's name lying in it, in the corner that is top left as
        the view has it, as Inventor writes it."""
        from . import i18n
        text = self.draw_text(i18n.tr(words), plane.to_3d(-size, size),
                              colour, height)
        if text in self._overlay:
            self._overlay.remove(text)
        text.SetHJustification(
            Graphic3d_HorizontalTextAlignment.Graphic3d_HTA_LEFT)
        text.SetVJustification(
            Graphic3d_VerticalTextAlignment.Graphic3d_VTA_TOP)
        self._plane_names.append([text, plane, size, None])
        self._turn_plane_names()
        return text

    @staticmethod
    def _reading_way(plane: SketchPlane, right: Sequence[float],
                     up: Sequence[float], now=None):
        """The two directions in the plane a text in it runs along and
        stands up in, never mirrored nor upside down as the view is.

        ``now`` is the pair in use: kept until another is clearly better,
        or a name would hop between corners halfway from one to the next.
        """
        def dot(a, b):
            return sum(p * q for p, q in zip(a, b))

        x, y = plane.xdir, plane.ydir
        toward = 1.0 if dot(plane.normal, _cross3(right, up)) >= 0 else -1.0
        best, most = None, -9.0
        for along in (x, y, tuple(-c for c in x), tuple(-c for c in y)):
            stands = tuple(toward * c for c in _cross3(plane.normal, along))
            score = dot(along, right) + dot(stands, up)
            if now is not None and all(
                    dot(a, b) > 0.99 for a, b in zip((along, stands), now)):
                score += 0.15
            if score > most + 1e-6:
                best, most = (along, stands), score
        return best

    def _turn_plane_names(self) -> None:
        """Put each plane's name in the corner this view wants it in."""
        right, up, _forward = self.screen_basis()
        for name in self._plane_names:
            text, plane, size, now = name
            way = self._reading_way(plane, right, up, now)
            if way == now:
                continue
            name[3] = way
            along, stands = way
            inset = size * 0.96
            middle = plane.to_3d(0.0, 0.0)
            text.SetOrientation3D(gp_Ax2(
                gp_Pnt(*(m + inset * (s - a) for m, a, s
                         in zip(middle, along, stands))),
                gp_Dir(*_cross3(along, stands)), gp_Dir(*along)))
            self.context.Redisplay(text, False)

    def show_plane_picker(self, planes: Dict[str, SketchPlane],
                          size: float = 45.0) -> None:
        """Put translucent origin planes on screen so one can be clicked.

        This is what an empty part offers when you ask for a new sketch -
        there is no model face to pick yet, so the datum planes stand in.
        """
        self.hide_plane_picker()
        if not self._ready:
            return

        # the picker replaces the always-on sheets while it is up, so the two
        # sets cannot overlap and fight for the same clicks
        self._display_before_picker = dict(self._plane_display)
        self.hide_planes()

        colours = self.PLANE_COLOURS
        for key, plane in planes.items():
            colour = colours.get(key, "#c8a24f")
            # the same faint sheets as the planes always on show, at their
            # true depth, so picking one looks like the planes you know
            ais = self.draw_plane(plane, size, colour,
                                  layer=Graphic3d_ZLayerId_Default,
                                  edge_width=1.6)
            if ais is None:
                continue
            # picker planes are clickable, unlike ordinary overlay geometry
            if ais in self._overlay:
                self._overlay.remove(ais)
            self.context.Activate(ais, SEL_SHAPE, True)
            self._plane_picker[key] = ais
            self._plane_picker_planes[key] = plane

            suffix = " Plane" if key in colours else ""
            self._plane_labels.append(self._name_plane(
                plane, size, "%s%s" % (key, suffix), colour, 15.0))

        self.redraw()

    def hide_plane_picker(self) -> None:
        if not self._ready:
            return
        for ais in self._plane_picker.values():
            self.context.Remove(ais, False)
        for label in self._plane_labels:
            self.context.Remove(label, False)
        self._plane_names = [n for n in self._plane_names if not any(
            n[0] is label for label in self._plane_labels)]
        self._plane_picker = {}
        self._plane_picker_planes = {}
        self._plane_labels = []
        self.plane_picker_dismissed.emit()
        self.redraw()

    @property
    def plane_picker_active(self) -> bool:
        return bool(self._plane_picker)

    def picked_plane(self) -> Optional[str]:
        """Which plane, if any, the user just clicked.

        Looks at the modal picker first and then the always-on sheets, so the
        same call works whether a plane was being asked for or simply clicked.
        """
        if not self._ready:
            return None
        pools = (self._plane_picker, self._plane_display,
                 getattr(self, "_axis_display", {}))
        ctx = self.context
        ctx.InitSelected()
        while ctx.MoreSelected():
            shape = None
            try:
                shape = ctx.SelectedShape()
            except Exception:
                shape = None
            if shape is not None and not shape.IsNull():
                # Matching is done on the underlying face, not on the AIS
                # object: OCCT hands back a fresh Python wrapper for the same
                # C++ handle every call, so comparing wrappers finds nothing
                # and every plane looks unselectable.
                for pool in pools:
                    for key, ais in pool.items():
                        try:
                            if ais.Shape().IsSame(shape):
                                return key
                        except Exception:
                            continue
                centre = kernel.shape_centre(shape)
                for pool in pools:
                    for key, ais in pool.items():
                        try:
                            if math.dist(centre,
                                         kernel.shape_centre(ais.Shape())) < 1e-6:
                                return key
                        except Exception:
                            continue
            ctx.NextSelected()
        return None

    def _is_helper(self, obj) -> bool:
        """True for our own overlay objects rather than model geometry."""
        helpers = list(self._plane_picker.values())
        helpers += list(self._plane_display.values())
        helpers += list(getattr(self, "_axis_display", {}).values())
        helpers += [ais for _i, ais in self._profile_display]
        helpers += [ais for _i, ais in self._curve_display]
        helpers += self._cube_parts()
        for ais in helpers:
            if obj is ais:
                return True
            try:
                if obj.IsEqual(ais):
                    return True
            except Exception:
                continue
        return False

    # -- profile picking ----------------------------------------------------

    def show_profiles(self, regions: List[Dict[str, Any]],
                      chosen: Optional[List[int]] = None) -> None:
        """Put every closed sketch region on screen as a clickable patch."""
        self.hide_profiles()
        if not self._ready:
            return

        chosen = set(chosen or [])
        for index, region in enumerate(regions):
            face = region.get("face")
            if face is None:
                continue
            # green for chosen, blue for available - deliberately not the
            # highlight yellow, which OCCT already uses for "under the cursor"
            picked = index in chosen
            ais = AIS_Shape(face)
            colour = _col(C.ok if picked else C.sketch_preview)
            ais.SetColor(colour)
            ais.SetTransparency(0.3 if picked else 0.72)
            ais.SetDisplayMode(1)
            drawer = ais.Attributes()
            drawer.SetFaceBoundaryDraw(True)
            drawer.SetFaceBoundaryAspect(Prs3d_LineAspect(
                colour, Aspect_TypeOfLine.Aspect_TOL_SOLID,
                2.6 if picked else 1.8))
            ais.SetZLayer(Graphic3d_ZLayerId_Top)
            self.context.Display(ais, False)
            self.context.Activate(ais, SEL_SHAPE, True)
            self._profile_display.append((index, ais))
        self.redraw()

    def hide_profiles(self) -> None:
        if not self._ready:
            return
        for _index, ais in self._profile_display:
            self.context.Remove(ais, False)
        self._profile_display = []

    def show_curves(self, curves: List[Dict[str, Any]],
                    chosen: Optional[List[int]] = None) -> None:
        """Sketch curves on screen to click, for a path: blue on offer,
        green taken, each with its order along the path."""
        self.hide_curves()
        if not self._ready:
            return
        chosen = list(chosen or [])
        for index, curve in enumerate(curves):
            edge = curve.get("edge")
            if edge is None:
                continue
            picked = index in chosen
            ais = AIS_Shape(edge)
            colour = _col(C.ok if picked else C.sketch_preview)
            ais.SetColor(colour)
            ais.SetWidth(4.0 if picked else 2.6)
            ais.SetZLayer(Graphic3d_ZLayerId_Top)
            self.context.Display(ais, False)
            self.context.Activate(ais, SEL_SHAPE, True)
            self._curve_display.append((index, ais))
        self.redraw()

    def hide_curves(self) -> None:
        if not self._ready:
            return
        for _index, ais in self._curve_display:
            self.context.Remove(ais, False)
        self._curve_display = []

    def picked_curves(self) -> List[int]:
        """Indices of the curves clicked."""
        if not self._ready or not self._curve_display:
            return []
        ctx = self.context
        found: List[int] = []
        ctx.InitSelected()
        while ctx.MoreSelected():
            try:
                shape = ctx.SelectedShape()
            except Exception:
                shape = None
            if shape is not None and not shape.IsNull():
                for index, ais in self._curve_display:
                    try:
                        if index not in found and ais.Shape().IsSame(shape):
                            found.append(index)
                            break
                    except Exception:
                        continue
            ctx.NextSelected()
        return found

    @property
    def profile_picking(self) -> bool:
        return bool(self._profile_display)

    def picked_profiles(self) -> List[int]:
        """Indices of every region currently selected.

        Matching is done on the underlying face, not on the AIS object:
        OCCT hands back a fresh Python wrapper for the same C++ handle each
        time, so identity comparison between wrappers cannot be relied on.
        """
        if not self._ready or not self._profile_display:
            return []

        ctx = self.context
        found: List[int] = []
        ctx.InitSelected()
        while ctx.MoreSelected():
            shape = None
            try:
                shape = ctx.SelectedShape()
            except Exception:
                shape = None
            if shape is not None and not shape.IsNull():
                for index, ais in self._profile_display:
                    if index in found:
                        continue
                    try:
                        if ais.Shape().IsSame(shape):
                            found.append(index)
                            break
                    except Exception:
                        continue
                else:
                    # geometry fallback, for when the picked shape has been
                    # copied rather than shared
                    centre = kernel.shape_centre(shape)
                    for index, ais in self._profile_display:
                        if index in found:
                            continue
                        try:
                            if math.dist(centre,
                                         kernel.shape_centre(ais.Shape())) < 1e-6:
                                found.append(index)
                                break
                        except Exception:
                            continue
            ctx.NextSelected()
        return found

    def picked_profile(self) -> Optional[int]:
        picked = self.picked_profiles()
        return picked[0] if picked else None

    def erase(self, objects) -> None:
        """Take some of the overlay away again."""
        if not self._ready:
            return
        gone = {id(o) for o in objects}
        for obj in self._overlay:
            if id(obj) in gone:
                self.context.Remove(obj, False)
        self._overlay = [o for o in self._overlay if id(o) not in gone]

    def picked_point(self) -> Optional[Tuple[float, float, float]]:
        """Where on the model the last click landed."""
        if not self._ready:
            return None
        try:
            selector = self.context.MainSelector()
            if selector.NbPicked() < 1:
                return None
            p = selector.PickedPoint(1)
            return (p.X(), p.Y(), p.Z())
        except Exception:                               # noqa: BLE001
            return None

    def centre_on(self, point: Sequence[float]) -> None:
        """A point brought to the middle, the view turned no way."""
        if not self._ready:
            return
        from OCP.gp import gp_Vec
        camera = self.view.Camera()
        middle = gp_Pnt(*point)
        shift = gp_Vec(camera.Center(), middle)
        camera.SetEyeAndCenter(camera.Eye().Translated(shift), middle)
        self.view.Redraw()

    def clear_overlay(self) -> None:
        if not self._ready:
            return
        for obj in self._overlay:
            self.context.Remove(obj, False)
        self._overlay = []
        self._sketches_by_id = {}
        self.fit_shown = ()

    def show_images(self, owner: str, items) -> None:
        """Pictures on sketch planes, for ``owner`` (the sketch being
        edited, or the visible sketches): each item is (key, four corners
        in 3D, the PNG's bytes, transparency).  A picture already shown
        under the same key stays; the owner's others go.  Kept apart from
        the overlay, so the sketch's every redraw does not reload them."""
        if not self._ready or self.context is None:
            return
        from OCP.AIS import AIS_TexturedShape
        from OCP.BRepBuilderAPI import (BRepBuilderAPI_MakeFace,  # noqa
                                        BRepBuilderAPI_MakePolygon)
        from OCP.TCollection import TCollection_AsciiString
        shown = self.__dict__.setdefault("_images", {})
        mine = shown.setdefault(owner, {})
        wanted = {}
        for key, corners, data, transparency in items:
            wanted[key] = (corners, data, transparency)
        for key in [k for k in mine if k not in wanted]:
            self.context.Remove(mine.pop(key), False)
        for key, (corners, data, transparency) in wanted.items():
            if key in mine:
                continue
            path = _image_file(data)
            if path is None:
                continue
            try:
                # the face in the picture's own frame, from its first
                # corner along its bottom edge, so the texture, which is
                # laid out along the face's own directions, turns and
                # stretches with it
                o, a, _c, d = [gp_Pnt(*c) for c in corners]
                along, up = gp_Vec(o, a), gp_Vec(o, d)
                width, height = along.Magnitude(), up.Magnitude()
                if width < 1e-9 or height < 1e-9:
                    continue
                frame = gp_Ax3(o, gp_Dir(along.Crossed(up)), gp_Dir(along))
                face = BRepBuilderAPI_MakeFace(
                    gp_Pln(frame), 0.0, width, 0.0, height).Face()
                ais = AIS_TexturedShape(face)
                ais.SetTextureFileName(TCollection_AsciiString(path))
                ais.SetTextureMapOn()
                ais.SetTextureRepeat(False, 1.0, 1.0)
                ais.SetTextureScale(True, 1.0, 1.0)
                ais.SetTextureOrigin(True, 0.0, 0.0)
                ais.DisableTextureModulate()
                ais.SetDisplayMode(3)
                if transparency > 0:
                    ais.SetTransparency(min(0.95, float(transparency)))
                # not marked infinite, as the overlay is: OpenCASCADE then
                # draws no texture on it.  Fit All takes the picture in.
                self.context.Display(ais, False)
                self.context.Deactivate(ais)
            except Exception:
                continue
            mine[key] = ais
        # through redraw, so a rebuild drawing many things draws once
        self.redraw()

    def set_cosmetic(self, shapes, colour: str = "#1f252c",
                     width: float = 1.4) -> None:
        """What is drawn on the model but is not part of it: cosmetic
        threads.  In the model's own depth, so the solid hides the far
        side of a thread as it would, never picked, and kept apart from
        the overlay, so a sketch's redraw does not take them away."""
        if not self._ready or self.context is None:
            return
        for obj in getattr(self, "_cosmetic", []):
            self.context.Remove(obj, False)
        self._cosmetic = []
        self._threads_by_id = {}
        for shape in shapes or ():
            ais = AIS_Shape(shape)
            ais.SetColor(_col(colour))
            ais.SetWidth(width)
            ais.SetZLayer(Graphic3d_ZLayerId_Default)
            ais.SetInfiniteState(True)
            self.context.Display(ais, False)
            self.context.Deactivate(ais)
            self._cosmetic.append(ais)
        self.redraw()

    def set_component_threads(self, threads) -> None:
        """The cosmetic threads of an assembly, by component: a list of
        wires each, where the component is drawn.  Each goes where its
        component is moved to, and hides with it."""
        self.set_cosmetic(())
        if not self._ready or self.context is None:
            return
        from OCP.BRep import BRep_Builder
        from OCP.TopoDS import TopoDS_Compound
        shapes, ids = [], []
        for oid, wires in threads.items():
            if not wires or int(oid) not in self._component_ais:
                continue
            compound, builder = TopoDS_Compound(), BRep_Builder()
            builder.MakeCompound(compound)
            for wire in wires:
                builder.Add(compound, wire)
            shapes.append(compound)
            ids.append(int(oid))
        self.set_cosmetic(shapes)
        by_id = self._threads_by_id
        for oid, ais in zip(ids, self._cosmetic):
            by_id[oid] = ais
            self.context.SetLocation(
                ais, self.context.Location(self._component_ais[oid]))

    # A textured appearance on a body of more faces than this is drawn in
    # its colour only: every face is an object of its own on screen.
    TEXTURE_MAX_FACES = 4000
    # and over a whole assembly at most this many textured faces: past
    # it the rest keep their colour, which is the picture's own average
    TEXTURE_BUDGET = 8000
    # how see-through a texture is drawn never matters: it is skipped on
    # a see-through body, where its colour already says what it is
    TEXTURE_MODES = ("shaded", "shaded_edges", "realistic")

    # how long an assembly may keep its first picture waiting for textures,
    # and how much of a frame laying the rest takes after that
    TEXTURES_NOW = 0.6
    TEXTURES_SLICE = 0.03

    def _lay_some(self) -> None:
        """A few more textures, for as long as a frame lasts."""
        if not self._ready or not (self._texture_waiting
                                   or self._texture_doing):
            return
        if getattr(self, "_moving", False):
            self._texture_timer.start(120)      # not while it is turned
            return
        end = time.perf_counter() + self.TEXTURES_SLICE
        while time.perf_counter() < end:
            if self._texture_doing is None:
                if not self._texture_waiting:
                    break
                self._texture_doing = self._texture_waiting.pop(0)
            try:
                next(self._texture_doing)
            except StopIteration:
                self._texture_doing = None
        more = bool(self._texture_waiting or self._texture_doing)
        now = time.perf_counter()
        if not more or now - getattr(self, "_texture_drawn", 0.0) > 0.5:
            self._texture_drawn = now
            self.request_frame()
        if more:
            self._texture_timer.start(0)

    def _finish_textures(self) -> None:
        """All of them on now, for a picture that has to be complete."""
        self._texture_timer.stop()
        doing, waiting = self._texture_doing, self._texture_waiting
        self._texture_doing, self._texture_waiting = None, []
        for steps in ([doing] if doing is not None else []) + waiting:
            texturing.whole(steps)

    def _set_textures(self, owner: str, wanted,
                      patient: bool = False) -> None:
        """Lay the textures of these (shape, appearance) pairs over them,
        replacing what ``owner`` ("model" or "components") had before.

        Each face gets the picture at its real size: as many tiles across
        as the face is wide over the appearance's tile size.  On an upright
        face the picture is stood the right way up, so bricks lie in
        courses whichever way the face was modelled.

        ``patient``: what takes long is laid on after the picture is up,
        a little at a time.
        """
        if self._texture_doing is not None or self._texture_waiting:
            if owner == "components":
                # asked for afresh: what was still to come is stale
                self._texture_timer.stop()
                self._texture_doing, self._texture_waiting = None, []
            else:
                self._finish_textures()
        upto = time.perf_counter() + self.TEXTURES_NOW
        from OCP.TopLoc import TopLoc_Location
        from ..core import materials
        held = getattr(self, "_textures", None)
        if held is None:
            held = self._textures = {}
        remembered = getattr(self, "_texture_wanted", None)
        if remembered is None:
            remembered = self._texture_wanted = {}
        remembered[owner] = list(wanted)
        old = held.pop(owner, [])
        # what is laid already on a part that has not changed stays: every
        # edit of an assembly comes through here, and laying them all again
        # took most of its redraw
        kept = getattr(self, "_texture_laid", None)
        if kept is None:
            kept = self._texture_laid = {}
        laid = kept.pop(owner, [])
        if self.display_mode not in self.TEXTURE_MODES:
            for ais in old:
                self.context.Remove(ais, False)
            self.redraw()
            return
        out = []
        now_laid = []
        by_id = getattr(self, "_texture_by_id", None)
        if by_id is None:
            by_id = self._texture_by_id = {}
        parts = getattr(self, "_texture_parts", None)
        if parts is None:
            # by component: [which of its parts, where that was when its
            # picture was laid, where it is now, what was drawn]
            parts = self._texture_parts = {}
        if owner == "components":
            by_id.clear()
            parts.clear()
        order, seen = {}, {}
        for i, entry in enumerate(wanted):
            if len(entry) > 2:
                order[i] = seen.get(entry[2], 0)
                seen[entry[2]] = order[i] + 1
        base = getattr(self, "texture_base", "") or ""
        budget = self.TEXTURE_BUDGET
        # pictures first: a plain finish is the first to go without
        for i, entry in sorted(enumerate(wanted),
                               key=lambda e: not e[1][1].texture):
            shape, appearance = entry[0], entry[1]
            oid = entry[2] if len(entry) > 2 else None
            if not appearance.pictured or appearance.opacity < 0.999:
                continue
            # A raised texture on the parent would cover its painted faces.
            # Keep the original location so the texture moves with a component.
            painted = getattr(appearance, "faces", None)
            if painted:
                local = shape.Located(TopLoc_Location())
                plain_faces = [f for n, f in enumerate(kernel.faces(local))
                               if n not in painted]
                if not plain_faces:
                    continue
                shape = kernel.compound(plain_faces).Located(shape.Location())
            override = getattr(self, "_bump_override", None)
            if override is not None:
                appearance = dataclasses.replace(appearance, **override)
            plain = texturing.is_plain(appearance)
            path = materials.texture_file(appearance, base)
            pair = None
            if not plain:
                try:
                    pair = texturing.tiles(appearance, base)
                except (OSError, ValueError):
                    pair = None             # a picture that cannot be read
            if not path and pair is None:
                continue
            faces = kernel.faces(shape)
            if len(faces) > min(self.TEXTURE_MAX_FACES, budget):
                continue
            budget -= len(faces)
            scale = max(0.1, float(getattr(appearance, "texture_scale",
                                           50.0) or 50.0))
            what = (dataclasses.astuple(appearance), path, scale,
                    tuple(pair) if pair else None)
            again = next((n for n, (s, w, _d) in enumerate(laid)
                          if w == what and _same_body(s, shape)), None)
            if again is not None:
                drawn = laid.pop(again)[2]
                for ais in drawn:
                    if not self.context.IsDisplayed(ais):
                        self.context.Display(ais, False)
                        self.context.Deactivate(ais)
            else:
                drawn = None

            def lay(shape=shape, faces=faces, look=appearance, pair=pair,
                    path=path, scale=scale, what=what, oid=oid, nth=order.get(
                        i), drawn=drawn, late=False):
                if drawn is None and pair:
                    drawn = [(yield from self._relief_steps(
                        shape, faces, look, pair))]
                elif drawn is None:
                    drawn = []
                    for f in faces:
                        drawn.append(self._textured_face(f, path, scale))
                        yield
                drawn = [ais for ais in drawn if ais is not None]
                out.extend(drawn)
                now_laid.append((shape, what, drawn))
                if oid is None or not drawn:
                    return
                by_id.setdefault(oid, []).extend(drawn)
                where = shape.Location()
                # relief is made where the part was drawn, and moved
                laid_at = TopLoc_Location() if pair and _movable(where) \
                    else where
                parts.setdefault(oid, []).append(
                    [nth, laid_at, where, drawn])
                if late:
                    # gone along with its component meanwhile, or faded
                    self._place_textures(oid)
                    if id(self._component_ais.get(oid)) in getattr(
                            self, "_faded", {}):
                        for ais in drawn:
                            self.context.Erase(ais, False)
            if patient and drawn is None and time.perf_counter() > upto:
                self._texture_waiting.append(lay(late=True))
            else:
                texturing.whole(lay())
        staying = {id(ais) for ais in out}
        for ais in old:
            if id(ais) not in staying:
                self.context.Remove(ais, False)
        held[owner] = out
        kept[owner] = now_laid
        if owner == "components":
            for oid in parts:
                self._place_textures(oid)
        if self._texture_waiting:
            self._texture_timer.start(0)
        self.redraw()

    def preview_appearance(self, name: str, look) -> None:
        """Whatever wears the named appearance shown with ``look`` instead,
        until it is next drawn properly."""
        if not self._ready:
            return
        wanted = getattr(self, "_texture_wanted", {})
        for owner, entries in list(wanted.items()):
            fresh = []
            hit = False
            for entry in entries:
                if entry[1].name != name:
                    fresh.append(entry)
                    continue
                hit = True
                fresh.append((entry[0], look) + tuple(entry[2:]))
                if len(entry) > 2 and entry[2] in self._component_looks:
                    # one part of a sub-assembly, not all of it
                    whole = self._component_ais.get(entry[2])
                    if whole is not None:
                        self._paint_piece(whole, entry[0], look.colour, look)
                        self.context.Redisplay(whole, False)
                    bodies = []
                elif len(entry) > 2:
                    bodies = [self._component_ais.get(entry[2])]
                elif getattr(self, "_paint", None):
                    bodies = []         # solids with colours of their own
                else:
                    bodies = self._model_pieces()
                for ais in bodies:
                    if ais is not None:
                        self.apply_appearance(ais, look, restyle=True)
            if hit:
                # what is under its other name is still found by the first
                for entry in fresh:
                    if entry[1] is look and look.name != name:
                        entry[1].name = name
                self._model_look = None
                self._set_textures(owner, fresh)
        self.redraw()

    def _relief_steps(self, shape, faces, look, pair):
        """A body with its picture turned or its relief on it."""
        try:
            images = getattr(self, "_texture_images", None)
            if images is None or len(images) > 64:
                images = self._texture_images = {}
            # the triangles are kept: laying them on again, which every
            # change of display mode does, then costs next to nothing
            from OCP.TopLoc import TopLoc_Location
            meshes = getattr(self, "_relief_meshes", None)
            if meshes is None:
                meshes = self._relief_meshes = OrderedDict()
            # made once where the part was drawn, however often it is
            # placed: six of one machine had each bolt worked out six times
            where = shape.Location()
            own = shape
            if _movable(where):
                own = shape.Located(TopLoc_Location())
            extents = [_face_extent(f) for f in faces]
            key = (hash(own), pair[2], bool(look.texture),
                   look.texture_rotation, look.texture_x, look.texture_y,
                   look.bump_rotation,
                   # which way is up depends on how it stands
                   tuple(e and e[1] for e in extents))
            kept = next((m for s, m in meshes.get(key, ())
                         if s.IsEqual(own)), None)
            if kept is None:
                kept = yield from texturing.mesh_steps(
                    kernel.faces(own), look, pair[2], extents)
                if kept is None:
                    return None
                meshes.setdefault(key, []).append((own, kept))
                while len(meshes) > self.RELIEF_KEPT:
                    meshes.popitem(last=False)
            held = kept
            if look.texture:
                material, colour = _picture_material(look), _col(
                    (1.0, 1.0, 1.0))
            else:
                material, colour, _a = self._look_material(look)
            ais = texturing.lay(self.context, own, held, pair, material,
                                colour, images)
            if own is not shape:
                self.context.SetLocation(ais, where)
            return ais
        except Exception:                               # noqa: BLE001
            return None

    # bodies whose relief is kept ready to lay on again
    RELIEF_KEPT = 200

    def _textured_face(self, face, path: str, scale: float):
        from OCP.AIS import AIS_TexturedShape
        from OCP.Aspect import Aspect_PolygonOffsetMode
        from OCP.TCollection import TCollection_AsciiString
        try:
            size = _face_extent(face)
            if size is None:
                return None
            (lu, lv), upright_u = size
            image = path
            ru, rv = lu / scale, lv / scale
            if upright_u:
                # the face's first direction runs up: stand the picture
                # on its side, so its own up is up
                image = _turned_texture(path)
            ais = AIS_TexturedShape(texturing.lifted(
                face, max(lu, lv) * 1e-4))
            ais.Attributes().SetAutoTriangulation(False)
            ais.SetTextureFileName(TCollection_AsciiString(image))
            ais.SetTextureMapOn()
            ais.SetTextureRepeat(True, max(ru, 0.01), max(rv, 0.01))
            ais.EnableTextureModulate()
            white = _picture_material()
            drawer = ais.Attributes()
            drawer.SetupOwnShadingAspect()
            # the picture's own colours, lit: a white surface under it
            ais.SetMaterial(white)
            ais.SetColor(_col((1.0, 1.0, 1.0)))
            # drawn just in front of the body's own face, never through it
            drawer.ShadingAspect().Aspect().SetPolygonOffsets(
                Aspect_PolygonOffsetMode.Aspect_POM_Fill, -1.0, -4.0)
            ais.SetDisplayMode(3)
            self.context.Display(ais, False)
            self.context.Deactivate(ais)
            return ais
        except Exception:                               # noqa: BLE001
            return None

    def set_decals(self, decals) -> None:
        """Pictures drawn on faces: (face, image file) pairs, each a face
        built a hair off the part's, the picture stretched over its
        parameters.  Seen and never picked, like the cosmetic threads.
        In an assembly each also says whose it is, and goes along when
        that component is moved."""
        if not self._ready or self.context is None:
            return
        from ..core.printjoints import decal_texture
        from OCP.AIS import AIS_TexturedShape
        from OCP.TCollection import TCollection_AsciiString
        for obj in getattr(self, "_decals", []):
            self.context.Remove(obj, False)
        self._decals = []
        self._decals_by_id = {}
        for face, image, *whose in decals or ():
            try:
                ais = AIS_TexturedShape(face)
                ais.SetTextureFileName(TCollection_AsciiString(
                    decal_texture(image)))
                ais.SetTextureMapOn()
                ais.SetTextureRepeat(False, 1.0, 1.0)
                ais.SetTextureScale(True, 1.0, 1.0)
                ais.DisableTextureModulate()
                ais.SetDisplayMode(3)
                # a PNG's see-through parts stay see-through, rather than
                # coming out black round a logo
                try:
                    from OCP.Graphic3d import Graphic3d_AlphaMode_MaskBlend
                    drawer = ais.Attributes()
                    drawer.SetupOwnShadingAspect()
                    # white under the picture: the ray tracer always tints
                    # it with the material, and a plain one is brass
                    from OCP.Graphic3d import (
                        Graphic3d_MaterialAspect,
                        Graphic3d_NameOfMaterial as Named)
                    from OCP.Quantity import Quantity_Color, Quantity_TOC_RGB
                    paper = Graphic3d_MaterialAspect(
                        Named.Graphic3d_NameOfMaterial_Plastered)
                    clean = Quantity_Color(1.0, 1.0, 1.0, Quantity_TOC_RGB)
                    paper.SetColor(clean)
                    # how our ray tracing shader knows a decal: ink on a
                    # face, right on it (ui/assets/shaders)
                    paper.SetShininess(0.0123)
                    drawer.ShadingAspect().SetMaterial(paper)
                    drawer.ShadingAspect().SetColor(clean)
                    drawer.ShadingAspect().Aspect().SetAlphaMode(
                        Graphic3d_AlphaMode_MaskBlend, 0.05)
                except Exception:                       # noqa: BLE001
                    pass
                self.context.Display(ais, False)
                self.context.Deactivate(ais)
                self._decals.append(ais)
                if whose:
                    self._decals_by_id.setdefault(int(whose[0]),
                                                  []).append(ais)
            except Exception:                           # noqa: BLE001
                continue
        self.redraw()

    def clear_preview(self) -> None:
        if not self._ready:
            return
        for obj in self._preview:
            self.context.Remove(obj, False)
        self._preview = []

    def _add(self, ais: AIS_InteractiveObject, preview: bool,
             layer=Graphic3d_ZLayerId_Top,
             fittable: bool = False) -> AIS_InteractiveObject:
        if self.context is None:
            # The viewer is only built when the widget is first shown, and
            # something can ask to draw before that - a sketch reopened on a
            # tab that is not in front yet.  There is nothing to draw on and
            # the next render will put it there, so say so rather than dying.
            return ais
        ais.SetZLayer(layer)
        # Overlay geometry is normally marked infinite so Fit All ignores it -
        # dimension text and grid lines should not decide the zoom.  A CAM
        # sheet's stock outline is the exception: it is the thing you want in
        # view, so it asks to be counted.
        ais.SetInfiniteState(not fittable)
        self.context.Display(ais, False)
        self.context.Deactivate(ais)
        (self._preview if preview else self._overlay).append(ais)
        return ais

    def draw_edge(self, p1: Sequence[float], p2: Sequence[float],
                  colour: str, width: float = 1.8, preview: bool = False,
                  dashed: bool = False) -> Optional[AIS_InteractiveObject]:
        if math.dist(p1, p2) < 1e-9:
            return None
        try:
            edge = BRepBuilderAPI_MakeEdge(gp_Pnt(*p1), gp_Pnt(*p2)).Edge()
        except Exception:
            return None
        ais = AIS_Shape(edge)
        ais.SetColor(_col(colour))
        ais.SetWidth(width)
        if dashed:
            ais.Attributes().SetLineAspect(Prs3d_LineAspect(
                _col(colour), Aspect_TypeOfLine.Aspect_TOL_DASH, width))
            ais.Attributes().SetWireAspect(Prs3d_LineAspect(
                _col(colour), Aspect_TypeOfLine.Aspect_TOL_DASH, width))
        return self._add(ais, preview)

    def draw_arrow(self, origin: Sequence[float], direction: Sequence[float],
                   colour: str, length: float = 0.0, preview: bool = True,
                   width: float = 3.0) -> List[AIS_InteractiveObject]:
        """A shaft and a solid head, pointing out of a face.

        The default length is a fraction of what is on screen rather than a
        fixed number of millimetres, because the same arrow has to read on a
        12 mm panel and a 3 m frame.
        """
        norm = math.sqrt(sum(float(c) * float(c) for c in direction))
        if norm < 1e-9:
            return []
        unit = [float(c) / norm for c in direction]
        if length <= 0.0:
            length = max(2.0, self.view_span() * 0.11)

        head = length * 0.26
        radius = head * 0.3
        tip = [origin[i] + unit[i] * length for i in range(3)]
        neck = [origin[i] + unit[i] * (length - head) for i in range(3)]

        out: List[AIS_InteractiveObject] = []
        shaft = self.draw_edge(origin, neck, colour, width, preview)
        if shaft is not None:
            out.append(shaft)
        try:
            cone = BRepPrimAPI_MakeCone(
                gp_Ax2(gp_Pnt(*neck), gp_Dir(*unit)), radius, 0.0, head)
            cone.Build()
            ais = AIS_Shape(cone.Shape())
            ais.SetColor(_col(colour))
            ais.SetWidth(1.0)
            # solid, or the head reads as a wireframe cone rather than as
            # the point of an arrow
            ais.SetDisplayMode(int(AIS_DisplayMode.AIS_Shaded))
            # flat, in the arrow's own colour: lit, it washed out to a pale
            # cone that looked see-through and was hard to find to grab
            try:
                from OCP.Graphic3d import Graphic3d_TypeOfShadingModel
                drawer = ais.Attributes()
                drawer.SetupOwnShadingAspect()
                aspect = drawer.ShadingAspect().Aspect()
                aspect.SetShadingModel(
                    Graphic3d_TypeOfShadingModel.Graphic3d_TypeOfShadingModel_Unlit)
                aspect.SetInteriorColor(_col(colour))
                drawer.SetFaceBoundaryDraw(False)
            except Exception:
                pass
            out.append(self._add(ais, preview))
            # finite, or OCCT draws the head as an outline only, the pale
            # see-through cone it used to be
            ais.SetInfiniteState(False)
            self.context.Redisplay(ais, False)
        except Exception:
            # without a head it is still a line pointing the right way, which
            # is most of the information
            pass
        # a dot at the tail so the face the arrow belongs to is unambiguous
        out.append(self.draw_point(origin, colour, 5.0, preview))
        return out

    def reference_lift(self, plane: SketchPlane) -> Optional[TopLoc_Location]:
        """Place finished strokes just outside the face's texture, still
        depth tested. An appearance change need not redraw the sketch, so
        allow for the texture even while the face is plain.
        """
        from OCP.TopAbs import TopAbs_REVERSED
        from ..core.features import plane_from_face

        shape = self._model_shape
        if shape is None or shape.IsNull():
            return None
        # Reuse the result while the editor redraws the same references.
        key = (plane.origin, plane.normal)
        if key in self._reference_lifts:
            return self._reference_lifts[key]

        normal = gp_Dir(*plane.normal)
        surface = gp_Pln(gp_Pnt(*plane.origin), normal)
        lift = None
        largest = 0.
        for face in kernel.faces(shape):
            other = plane_from_face(face)
            if other is None or not surface.Contains(gp_Pnt(*other.origin), 1e-6) \
                    or not gp_Dir(*other.normal).IsParallel(normal, 1e-7):
                continue
            try:
                size = _face_extent(face)
            except Exception:  # no usable texture extent on this face
                continue
            if size is None or max(size[0]) <= largest:
                continue
            largest = max(size[0])
            outward = gp_Vec(*other.normal)
            if face.Orientation() == TopAbs_REVERSED:
                outward.Reverse()
            # Both texture paths lift by 1e-4 of the longer side.
            move = gp_Trsf()
            move.SetTranslation(outward.Multiplied(largest * 1.1e-4))
            lift = TopLoc_Location(move)
        self._reference_lifts[key] = lift
        return lift

    def draw_shape(self, shape: TopoDS_Shape, colour: str, width: float = 1.8,
                   preview: bool = False, dashed: bool = False,
                   fittable: bool = False,
                   on_top: bool = False) -> AIS_InteractiveObject:
        ais = AIS_Shape(shape)
        ais.SetColor(_col(colour))
        ais.SetWidth(width)
        if dashed:
            aspect = Prs3d_LineAspect(_col(colour),
                                      Aspect_TypeOfLine.Aspect_TOL_DASH, width)
            ais.Attributes().SetLineAspect(aspect)
            ais.Attributes().SetWireAspect(aspect)
        # Top still tests model depth. A texture lifted just above a face
        # can otherwise hide sketch strokes lying exactly on that face.
        layer = Graphic3d_ZLayerId_Topmost if on_top else Graphic3d_ZLayerId_Top
        return self._add(ais, preview, layer, fittable=fittable)

    def draw_ghost(self, shape: TopoDS_Shape, colour: str,
                   transparency: float = 0.55) -> Optional[AIS_Shape]:
        """A solid drawn see-through over everything, for a preview.

        Over everything, so the whole of it shows: a cut runs through the
        part, and what is wanted is to see how far it reaches.
        """
        if not self._ready or shape is None or shape.IsNull():
            return None
        ais = AIS_Shape(shape)
        tint = _col(colour)
        ais.SetColor(tint)
        ais.SetDisplayMode(1)
        drawer = ais.Attributes()
        drawer.SetFaceBoundaryDraw(True)
        drawer.SetFaceBoundaryAspect(Prs3d_LineAspect(
            tint, Aspect_TypeOfLine.Aspect_TOL_SOLID, 1.2))
        _hide_seams(drawer)
        self._add(ais, False, Graphic3d_ZLayerId_Topmost)
        # finite, or OCCT draws it as an outline only
        ais.SetInfiniteState(False)
        self.context.SetTransparency(ais, transparency, False)
        self.context.Redisplay(ais, False)
        return ais

    def mark_solids(self, shapes: Sequence[TopoDS_Shape]) -> None:
        """Solids a dialog has picked, washed over in the pick colour for
        as long as they are picked: what the Solids field counts, seen."""
        if not self._ready:
            return
        for ais in getattr(self, "_solid_marks", []):
            self.context.Remove(ais, False)
        self._solid_marks = []
        for shape in shapes:
            if shape is None or shape.IsNull():
                continue
            ais = self.draw_ghost(shape, C.highlight, 0.6)
            if ais is not None:
                # its own, not the overlay a rebuild clears
                if ais in self._overlay:
                    self._overlay.remove(ais)
                self._solid_marks.append(ais)
        self.redraw()

    def draw_tint(self, shape: TopoDS_Shape, colour: str,
                  preview: bool = True) -> AIS_InteractiveObject:
        """A face washed over in a colour, or an edge drawn thick in it.

        Pulled a little towards the eye, so it sits on the face it covers
        instead of flickering in and out of it.
        """
        from OCP.Aspect import Aspect_PolygonOffsetMode
        ais = AIS_Shape(shape)
        ais.SetColor(_col(colour))
        ais.SetWidth(4.0)
        drawer = ais.Attributes()
        drawer.SetFaceBoundaryDraw(False)
        filled = shape.ShapeType() == TopAbs_FACE or (
            shape.ShapeType() == TopAbs_COMPOUND and bool(kernel.faces(shape))
            and not kernel.solids(shape))
        if filled:
            ais.SetDisplayMode(1)
            ais.SetTransparency(0.25)
            try:
                drawer.SetupOwnShadingAspect()
                drawer.ShadingAspect().Aspect().SetPolygonOffsets(
                    Aspect_PolygonOffsetMode.Aspect_POM_Fill, -2.0, -2.0)
            except Exception:
                pass
        # what is marked infinite is drawn as its outline only, so a face
        # is not: it lies on the model, and changes nothing for Fit All
        return self._add(ais, preview, Graphic3d_ZLayerId_Top,
                         fittable=filled)

    def draw_point(self, p: Sequence[float], colour: str, size: float = 3.0,
                   preview: bool = False,
                   marker=Aspect_TypeOfMarker.Aspect_TOM_O) -> AIS_InteractiveObject:
        ais = AIS_Point(Geom_CartesianPoint(gp_Pnt(*p)))
        ais.SetColor(_col(colour))
        ais.Attributes().SetPointAspect(Prs3d_PointAspect(marker, _col(colour),
                                                          size))
        return self._add(ais, preview)

    _ICON_MARKERS: Dict[Tuple[str, str, int], Any] = {}

    def _icon_marker(self, name: str, colour: str, size: int):
        """An icon as a point marker's picture, in its own colours or, with
        ``colour``, all in that one: a bare line glyph, as Inventor draws
        its constraints, nothing behind it.  Kept, since a sketch shows the same few over and over."""
        key = (name, colour, size)
        held = self._ICON_MARKERS.get(key)
        if held is not None:
            return held
        from . import icons

        glyph = icons.pixmap(name, size, 1.0).toImage().convertToFormat(
            QtGui.QImage.Format_ARGB32)
        canvas = QtGui.QImage(size + 4, size + 4,
                              QtGui.QImage.Format_ARGB32)
        canvas.fill(QtCore.Qt.transparent)
        painter = QtGui.QPainter(canvas)
        painter.setRenderHint(QtGui.QPainter.Antialiasing)
        if colour:
            # the glyph's own shape, in the colour asked for: hovered or
            # picked
            tinted = QtGui.QImage(glyph.size(), QtGui.QImage.Format_ARGB32)
            tinted.fill(QtGui.QColor(colour))
            mask = QtGui.QPainter(tinted)
            mask.setCompositionMode(
                QtGui.QPainter.CompositionMode_DestinationIn)
            mask.drawImage(0, 0, glyph)
            mask.end()
            glyph = tinted
        painter.drawImage(2, 2, glyph)
        painter.end()
        aspect = self._marker_of(canvas)
        self._ICON_MARKERS[key] = aspect
        return aspect

    @staticmethod
    def _marker_of(canvas: QtGui.QImage):
        """A picture as what a point is drawn with."""
        from OCP.Graphic3d import Graphic3d_AspectMarker3d
        from OCP.Image import Image_Format_RGBA, Image_PixMap
        from OCP.Quantity import Quantity_ColorRGBA
        w, h = canvas.width(), canvas.height()
        pix = Image_PixMap()
        pix.InitZero(Image_Format_RGBA, w, h)
        # row for row as Qt has it: OCCT's own order comes out the right
        # way up on screen
        for y in range(h):
            row = y
            for x in range(w):
                c = QtGui.QColor.fromRgba(canvas.pixel(x, y))
                pix.SetPixelColor(x, row, Quantity_ColorRGBA(
                    c.redF(), c.greenF(), c.blueF(), c.alphaF()))
        return Graphic3d_AspectMarker3d(pix)

    def draw_signs(self, signs: Sequence[Tuple[str, str]],
                   position: Sequence[float],
                   size: float = 20.0) -> Optional[AIS_InteractiveObject]:
        """Icons in a row on one plate at a point, facing the screen: each
        is (name, the colour of its frame or "").  One picture, so they
        stay side by side however near or far it is looked at from."""
        from . import icons
        s = int(round(size * self.pixel_ratio()))
        gap = max(2, s // 6)
        key = (tuple(signs), C.panel, s)
        aspect = self._ICON_MARKERS.get(key)
        try:
            if aspect is None:
                step = s + 2 * gap
                # square, whatever the row: a point's picture is
                # stretched to one otherwise
                side = step * len(signs) + 2
                top = (side - step - 2) // 2
                canvas = QtGui.QImage(side, side,
                                      QtGui.QImage.Format_ARGB32)
                canvas.fill(QtCore.Qt.transparent)
                painter = QtGui.QPainter(canvas)
                painter.setRenderHint(QtGui.QPainter.Antialiasing)
                for i, (name, colour) in enumerate(signs):
                    painter.setPen(QtGui.QPen(QtGui.QColor(
                        colour or C.border_light), 2.0 if colour else 1.0))
                    painter.setBrush(QtGui.QColor(C.panel))
                    painter.drawRoundedRect(QtCore.QRectF(
                        i * step + 1.5, top + 1.5, step - 1.0, step - 1.0), 3, 3)
                    painter.drawImage(i * step + 1 + gap, top + 1 + gap,
                                      icons.pixmap(name, s, 1.0).toImage())
                painter.end()
                aspect = self._ICON_MARKERS[key] = self._marker_of(canvas)
            ais = AIS_Point(Geom_CartesianPoint(gp_Pnt(*position)))
            ais.Attributes().SetPointAspect(Prs3d_PointAspect(aspect))
        except Exception:                                   # noqa: BLE001
            return None
        return self._add(ais, False, Graphic3d_ZLayerId_TopOSD)

    def draw_icon(self, name: str, position: Sequence[float], colour: str,
                  size: float = 15.0,
                  preview: bool = False) -> Optional[AIS_InteractiveObject]:
        """An icon at a point, always facing the screen and the same size
        on it: a sketch constraint's glyph (GitHub #62)."""
        try:
            ratio = self._occt_ratio()
        except Exception:
            ratio = 1.0
        try:
            aspect = self._icon_marker(name, colour,
                                       int(round(size * ratio)))
        except Exception:                                   # noqa: BLE001
            return None
        ais = AIS_Point(Geom_CartesianPoint(gp_Pnt(*position)))
        ais.Attributes().SetPointAspect(Prs3d_PointAspect(aspect))
        return self._add(ais, preview, Graphic3d_ZLayerId_TopOSD)

    def pixel_ratio(self) -> float:
        """Real pixels to a logical one, as drawn text counts them."""
        try:
            return float(self._occt_ratio())
        except Exception:
            return 1.0

    def draw_card(self, data: bytes, size: Sequence[float],
                  position: Sequence[float],
                  preview: bool = False) -> Optional[AIS_InteractiveObject]:
        """A picture (PNG bytes) with its middle on a point of the model,
        always facing the screen and always ``size`` logical pixels: a
        tolerance frame, whose boxes and signs are no plain text."""
        from OCP.AIS import AIS_TexturedShape
        from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace
        from OCP.Graphic3d import (Graphic3d_TransformPers,
                                   Graphic3d_TransModeFlags)
        from OCP.TCollection import TCollection_AsciiString

        path = _image_file(data)
        if path is None:
            return None
        ratio = self.pixel_ratio()
        w, h = size[0] * ratio / 2.0, size[1] * ratio / 2.0
        try:
            face = BRepBuilderAPI_MakeFace(
                gp_Pln(gp_Pnt(0, 0, 0), gp_Dir(0, 0, 1)),
                -w, w, -h, h).Face()
            ais = AIS_TexturedShape(face)
            ais.SetTextureFileName(TCollection_AsciiString(path))
            ais.SetTextureMapOn()
            ais.SetTextureRepeat(False, 1.0, 1.0)
            ais.SetTextureScale(True, 1.0, 1.0)
            ais.SetTextureOrigin(True, 0.0, 0.0)
            ais.DisableTextureModulate()
            ais.SetDisplayMode(3)
            ais.SetTransformPersistence(Graphic3d_TransformPers(
                Graphic3d_TransModeFlags.Graphic3d_TMF_ZoomRotatePers,
                gp_Pnt(*[float(c) for c in position])))
        except Exception:
            return None
        # not infinite, as OpenCASCADE then draws no texture on it
        return self._add(ais, preview, Graphic3d_ZLayerId_TopOSD,
                         fittable=True)

    def draw_text(self, text: str, position: Sequence[float], colour: str,
                  height: float = 14.0, preview: bool = False,
                  centred: bool = False) -> AIS_InteractiveObject:
        """Words that face the screen, from ``position`` on or, when
        ``centred``, round it."""
        label = AIS_TextLabel()
        if centred:
            from OCP.Graphic3d import (Graphic3d_HTA_CENTER,
                                       Graphic3d_VTA_TOPFIRSTLINE)
            label.SetHJustification(Graphic3d_HTA_CENTER)
            # by its figures and not the font's line, which has room over
            # and under them that differs from font to font: placed on its
            # baseline, half a figure's height below the middle
            label.SetVJustification(Graphic3d_VTA_TOPFIRSTLINE)
            drop = 0.35 * height * self.pixel_scale()
            up = self.screen_basis()[1]
            position = [p - u * drop for p, u in zip(position, up)]
        # isMultiByte=True so the UTF-8 bytes of characters like "ø" survive
        label.SetText(TCollection_ExtendedString(str(text), True))
        label.SetFont(view_font())
        label.SetPosition(gp_Pnt(*position))
        label.SetColor(_col(colour))
        # ``height`` is in the window's logical pixels, as Qt's fonts are;
        # OCCT draws in real ones, so on a scaled display (a 4K screen at
        # 150 or 200 percent) the text would come out that much smaller
        # than everything round it (GitHub issue #20)
        try:
            ratio = self._occt_ratio()
        except Exception:
            ratio = 1.0
        label.SetHeight(height * ratio)
        try:
            label.SetZoomable(False)
        except Exception:
            pass
        return self._add(label, preview, Graphic3d_ZLayerId_TopOSD)

    # --------------------------------------------------------- sketch plane

    def _cube_probe(self, x: float, y: float) -> Tuple[float, float]:
        """Where to point the picker for a click on the drawn gizmo.

        The gizmo's corner offset is counted in raw device pixels where
        its picking is counted in points (see _cube_persistence), so on a
        Retina display what is drawn sits up-right of where it is picked:
        CUBE_CENTRE away at a backing ratio of 2.  Shifting the probe
        down-left by that gap lands the pick on the face being looked at.
        Elsewhere the two units agree and the click is used as it is.
        """
        if sys.platform == "darwin":
            try:
                dpr = self.devicePixelRatioF() or 1.0
            except Exception:
                dpr = 1.0
            gap = self.CUBE_CENTRE[0] * (dpr - 1.0)
            if gap > 0.5:
                return (x - gap, y + gap)
        return (x, y)

    def over_cube(self, x: int, y: int) -> bool:
        """Is the ViewCube under this point?

        Sketching takes the mouse over completely - every press is a point on
        the plane - so the cube has to be asked about explicitly or it goes
        dead exactly when you most want to spin the model round.
        """
        if not self._ready or self._cube is None:
            return False
        try:
            # the offset is baked for the backing ratio at creation; a
            # display move (or a ratio that settles after first show) leaves
            # it stale with no resize to refresh it, so re-seat lazily here
            # where a wrong V would be picked against
            self._sync_cube_offset()
            # the gizmo lives within ~165 points of the top-right corner;
            # anything further off never reaches it, and skipping the pick
            # keeps ordinary clicks to a single one
            if x < self.width() - 220 or y > 220:
                return False
            px, py = self._cube_probe(x, y)
            self._detect(px, py)
            if not self.context.HasDetected():
                return False
            return self._cube_side() is not None
        except Exception:
            return False

    def cube_click(self, x: int, y: int) -> bool:
        """Give the ViewCube a click, and say whether it took it."""
        if not self.over_cube(x, y):
            return False
        try:
            side = self._cube_side()
            if side is not None:
                owner = AIS_ViewCubeOwner(self._cube, side)
                if self._turned_cube_click(owner):
                    return True
        except Exception:
            pass
        # Never leave the gizmo selected: a click on a corner or an axis
        # still must not stick a highlight on it (or, while sketching,
        # drop a point on the plane behind it).
        try:
            self.context.SelectDetected()
            self.context.ClearSelected(False)
            self.view.Redraw()
        except Exception:
            return False
        return True

    def _turned_cube_click(self, owner) -> bool:
        """A click on the cube.  A face is that named view, the right way
        up; an edge or a corner looks from there with the document's Top
        up, as Inventor's does.

        OCCT's own answer is not used: it keeps whatever roll the view had,
        so a corner clicked from the top view left the part on its side, it
        knows nothing of the document's Front, and it moves the camera
        behind our back, with the arrows for the last view still up."""
        setup = self.view_setup()
        from OCP.V3d import V3d
        try:
            toward = V3d.GetProjAxis_s(owner.MainOrientation())
        except Exception:
            return False
        stock = (toward.X(), toward.Y(), toward.Z())
        try:
            self.context.ClearSelected(False)
        except Exception:
            pass
        name = setup.face_at(setup.turn(stock))
        self.before_navigation.emit()
        if sum(abs(c) > 1e-9 for c in stock) == 1 and name is not None:
            look, up = setup.orientation(name)
            if name == "bottom":
                # as its name reads on the cube, and as turning down from
                # Front comes to it
                up = setup.front
            self.aim(look, up, animate=True)
            return True
        eye = setup.turn(stock)
        look = (-eye[0], -eye[1], -eye[2])
        top = setup.top
        along = sum(top[i] * look[i] for i in range(3))
        up = [top[i] - along * look[i] for i in range(3)]
        if sum(c * c for c in up) < 1e-12:
            up = list(setup.front)
        self.aim(look, up, animate=True)
        return True

    def apply_background(self) -> None:
        """Paint the backdrop from the palette, which Preferences can change."""
        self.view.SetBgGradientColors(_col(C.bg_top), _col(C.bg_bottom),
                                      Aspect_GradientFillMethod.
                                      Aspect_GradientFillMethod_Vertical, True)

    def set_edge_picking(self, on: bool) -> None:
        """Let model edges be picked even though a sketch is open."""
        self.edge_picking = bool(on)
        self.set_selection_mode("project" if on else "none")
        if not on:
            self.clear_selection()
        self.setCursor(QtCore.Qt.CrossCursor if on else QtCore.Qt.ArrowCursor)

    def enter_plane_mode(self, plane: SketchPlane, grid_step: float = 5.0,
                         show_grid: bool = False) -> None:
        self.sketch_plane = plane
        self.plane_mode = True
        self._show_sketch_axes(plane)
        self._cube_pressed = False
        # the grid is off by default - snapping does not need it drawn
        self.set_grid(show_grid, plane, grid_step)
        self.set_selection_mode("none")

    _tool_cursor: Optional[QtGui.QCursor] = None

    def set_tool_cursor(self, cursor: Optional[QtGui.QCursor]) -> None:
        """The pointer while a sketch tool runs, None for the plain one.
        A hand or a cross put on for a drag gives way to it again."""
        was, self._tool_cursor = self._tool_cursor, cursor
        if self.nav_mode is None and (cursor is not None or was is not None):
            self.unsetCursor()

    def unsetCursor(self) -> None:                       # noqa: N802
        if self._tool_cursor is not None:
            self.setCursor(self._tool_cursor)
        else:
            super().unsetCursor()

    def leave_plane_mode(self) -> None:
        self.set_tool_cursor(None)
        self.plane_mode = False
        self.edge_picking = False
        self.sketch_plane = None
        self._show_sketch_axes(None)
        self.plane_drag_allowed = True
        self._cube_pressed = False
        self.set_grid(False)
        self.clear_overlay()
        self.clear_preview()
        # back to face picking, the resting mode - not the whole body
        self.set_selection_mode("face")
        self.redraw()

    def _show_sketch_axes(self, plane: Optional[SketchPlane]) -> None:
        """The sketch's X and Y through its origin, from edge to edge of
        the view, as Inventor draws them; None takes them away.

        They say where zero is with the grid off, which is how a sketch
        opens.  Their length is counted in pixels, so no zoom shows an end
        to them, and being infinite they are nothing to fit the view to.
        """
        if not self._ready:
            return
        for obj in self._sketch_axes:
            self.context.Remove(obj, False)
        self._sketch_axes = []
        if plane is None:
            return
        from OCP.Graphic3d import (Graphic3d_TransformPers,
                                   Graphic3d_TransModeFlags)
        pers = Graphic3d_TransformPers(
            Graphic3d_TransModeFlags.Graphic3d_TMF_ZoomPers,
            gp_Pnt(*plane.origin))
        reach = self.SKETCH_AXIS_PIXELS
        for way in (plane.xdir, plane.ydir):
            ais = AIS_Shape(BRepBuilderAPI_MakeEdge(
                gp_Pnt(*(-reach * c for c in way)),
                gp_Pnt(*(reach * c for c in way))).Edge())
            ais.SetColor(_col(C.sketch_axis))
            ais.SetWidth(1.0)
            ais.SetInfiniteState(True)
            ais.SetTransformPersistence(pers)
            self.context.Display(ais, False)
            self.context.Deactivate(ais)
            self._sketch_axes.append(ais)

    def set_grid(self, visible: bool, plane: Optional[SketchPlane] = None,
                 step: float = 5.0) -> None:
        if not self._ready:
            return
        self.grid_visible = visible
        # worked out whether the grid is drawn or not: the points snapped to
        # are the grid's points, so switching it on shows where they were
        step = self.update_grid_step()
        if visible:
            plane = plane or self.sketch_plane
            if plane is not None:
                ax = gp_Ax3(gp_Pnt(*plane.origin), gp_Dir(*plane.normal),
                            gp_Dir(*plane.xdir))
                self.viewer.SetPrivilegedPlane(ax)
            span = max(20.0, self.view_span())
            # Rebuilt only when it would come out different: the step has
            # changed, or the view has grown or shrunk past what the grid
            # covers.  Every camera move asked for it, and building it each
            # frame was half of what made the SpaceMouse lag in a sketch.
            key = (id(plane), plane.origin if plane else None,
                   plane.normal if plane else None, step,
                   round(math.log(span * 1.5) * 4.0))
            if key == getattr(self, "_grid_key", None):
                return
            self._grid_key = key
            self.viewer.SetRectangularGridValues(0.0, 0.0, step, step, 0.0)
            self.viewer.SetRectangularGridGraphicValues(span * 1.5, span * 1.5,
                                                        0.0)
            self.viewer.ActivateGrid(Aspect_GridType.Aspect_GT_Rectangular,
                                     Aspect_GridDrawMode.Aspect_GDM_Lines)
        else:
            self._grid_key = None
            self.viewer.DeactivateGrid()
        self.redraw()

    def update_grid_step(self) -> float:
        """The grid spacing for the view as it is now, in millimetres.

        Roughly 30 divisions across the view, rounded to a 1, 2 or 5 step
        in the part's own unit so the numbers stay familiar: 5 mm, or 0.1
        in for a part in inches, never the 0.197 in that 5 mm comes to.
        """
        from ..core import units as unitlib

        unit = unitlib.known(self.grid_unit)
        span = unitlib.to_unit(max(20.0, self.view_span()), unit)
        raw = span / 30.0
        magnitude = 10.0 ** math.floor(math.log10(raw))
        step = 10.0 * magnitude
        for nice in (1.0, 2.0, 5.0):
            if raw <= nice * magnitude:
                step = nice * magnitude
                break
        self.grid_step = unitlib.to_mm(step, unit)
        return self.grid_step

    def refresh_grid(self) -> None:
        """Re-space the grid after the zoom level or the units changed."""
        if self.grid_visible:
            self.set_grid(True, self.sketch_plane)
        elif self.plane_mode:
            self.update_grid_step()

    # -- dragging along an axis (work planes pulled off a face) -------------

    def begin_axis_drag(self, origin: Sequence[float],
                        direction: Sequence[float]) -> None:
        """Start reporting how far the cursor is along a 3D axis."""
        self._axis_origin = tuple(float(c) for c in origin)
        length = math.sqrt(sum(c * c for c in direction)) or 1.0
        self._axis_dir = tuple(float(c) / length for c in direction)
        self._axis_active = True
        self._axis_is_handle = False

    def end_axis_drag(self) -> None:
        was_handle = self._axis_is_handle
        self._axis_active = False
        self._axis_is_handle = False
        if was_handle:
            self.unsetCursor()

    def _handle_at(self, x: int, y: int):
        if self.drag_handle is None:
            return None
        try:
            return self.drag_handle(x, y)
        except Exception:                               # noqa: BLE001
            return None

    def show_hover(self, shape, colour: str = "", width: float = 3.4
                   ) -> None:
        """Light up one shape the way a pre-highlight does, or put out the
        one lit; kept apart from the overlay and the preview, which the
        sketcher clears as it draws."""
        if not self._ready or self.context is None:
            return
        if self._hover_ais is not None:
            self.context.Remove(self._hover_ais, False)
            self._hover_ais = None
        if shape is not None:
            ais = AIS_Shape(shape)
            ais.SetColor(_col(colour or C.accent))
            ais.SetWidth(width)
            ais.SetZLayer(Graphic3d_ZLayerId_Top)
            ais.SetInfiniteState(True)
            self.context.Display(ais, False)
            self.context.Deactivate(ais)
            self._hover_ais = ais
        self.view.Redraw()

    def _grab_free(self, x: int, y: int) -> bool:
        """A press on something the grabber says can be dragged."""
        if self.grabber is None:
            return False
        try:
            self._grabbed = self.grabber(x, y)
        except Exception:                               # noqa: BLE001
            self._grabbed = None
        return self._grabbed is not None

    def plane_hit(self, x: int, y: int, point: Sequence[float],
                  normal: Sequence[float]):
        """Where the cursor ray meets the plane through a point, in 3D."""
        ray = self.ray_at(x, y)
        if ray is None:
            return None
        origin, direction = ray
        denom = sum(direction[i] * normal[i] for i in range(3))
        if abs(denom) < 1e-12:
            return None
        t = sum((point[i] - origin[i]) * normal[i]
                for i in range(3)) / denom
        return tuple(origin[i] + direction[i] * t for i in range(3))

    def _set_handle_hover(self, hovered: bool) -> None:
        hovered = bool(hovered)
        if hovered == self._handle_hovered:
            return
        self._handle_hovered = hovered
        if not self._axis_is_handle:
            if hovered:
                self.setCursor(QtCore.Qt.OpenHandCursor)
            else:
                self.unsetCursor()
        self.handle_hover_changed.emit(hovered)

    def _grab_handle(self, x: int, y: int) -> bool:
        """A press on the drag handle: start pulling it along its axis."""
        axis = self._handle_at(x, y)
        if axis is None:
            return False
        self.begin_axis_drag(axis[0], axis[1])
        self._axis_is_handle = True
        self.setCursor(QtCore.Qt.ClosedHandCursor)
        self.handle_drag_started.emit(self.axis_distance(x, y) or 0.0)
        return True

    @property
    def axis_dragging(self) -> bool:
        return self._axis_active

    def axis_distance(self, x: int, y: int) -> Optional[float]:
        """Where the cursor ray comes closest to the drag axis, as a distance.

        This is the classic closest-approach between two skew lines; the
        parameter along the axis is what the user is really choosing when
        they pull a plane off a face.
        """
        if not self._axis_active:
            return None
        ray = self.ray_at(x, y)
        if ray is None:
            return None
        eye, view_dir = ray

        d = self._axis_dir
        w0 = tuple(self._axis_origin[i] - eye[i] for i in range(3))
        a = sum(c * c for c in d)
        b = sum(d[i] * view_dir[i] for i in range(3))
        c_ = sum(c * c for c in view_dir)
        dd = sum(d[i] * w0[i] for i in range(3))
        ee = sum(view_dir[i] * w0[i] for i in range(3))

        denominator = a * c_ - b * b
        if abs(denominator) < 1e-12:
            return None                     # looking straight down the axis
        return (b * ee - c_ * dd) / denominator

    # -- dragging a component around an assembly ----------------------------

    def begin_component_tool(self, mode: Optional[str]) -> None:
        """Arm free move or free rotate; ``None`` disarms both."""
        self.component_tool = mode
        self._component_drag = None
        self.setCursor(QtCore.Qt.SizeAllCursor if mode
                       else QtCore.Qt.ArrowCursor)

    @property
    def component_dragging(self) -> Optional[int]:
        return self._component_drag

    def _drag_component(self, dx: int, dy: int) -> None:
        """Turn a mouse movement into a world-space move or turn.

        Both work in the plane of the screen, which is the only thing that
        makes free dragging feel predictable: the part follows the cursor,
        whatever angle the model happens to be at.
        """
        if not self._component_basis:
            return
        right, up, forward = self._component_basis

        if self.component_tool == "rotate":
            # sideways drag spins about the screen's up axis, vertical drag
            # about the screen's right axis - the same mapping as an orbit
            speed = 0.006
            turn = tuple(up[i] * (dx * speed) + right[i] * (dy * speed)
                         for i in range(3))
            self.component_drag_moved.emit(turn)
            return

        scale = self.pixel_scale()
        delta = tuple(right[i] * (dx * scale) - up[i] * (dy * scale)
                      for i in range(3))
        pos = getattr(self, "_last_pointer", None)
        if pos is not None:
            self.component_drag_pointer.emit(pos.x(), pos.y())
        self.component_drag_moved.emit(delta)

    # -- geometry from screen coordinates -----------------------------------

    def _occt_ratio(self) -> float:
        """Qt logical pixels to the units OCCT counts mouse positions in.

        Everywhere else Qt gives logical pixels and OCCT draws into real
        (device) ones, so mouse positions are scaled by devicePixelRatioF.
        On macOS the Cocoa window instead works in points: with no display
        scaling Window().Size() reports the widget's logical size
        (1799x1061 at DPR 2.0) and View.Convert(world) returns logical
        coordinates, so scaling by 2 sends every click twice as far from
        the top-left corner.  Under QT_SCALE_FACTOR=1.5 the same window
        reports 1.5x the widget size, so neither 1.0 nor the device ratio
        (3.0) is right there either.  The window itself is asked whenever
        it exists; the platform rules below are only the fallback.

        Only on macOS.  Elsewhere the device ratio is exactly right, and
        the window is not a safe thing to ask: while the view is being
        set up it has not taken its final size yet, and on Windows the
        view cube was measured then and drawn at 45 pixels instead of 64.
        """
        if sys.platform != "darwin":
            try:
                return self.devicePixelRatioF() or 1.0
            except Exception:
                return 1.0
        try:
            view = getattr(self, "view", None)
            if view is not None and self.width() > 0:
                win = view.Window()
                if win is not None:
                    size = win.Size()
                    sx = float(size[0])
                    ratio = sx / float(self.width())
                    if 0.5 <= ratio <= 4.0:
                        return ratio
        except Exception:
            pass
        return 1.0

    def _px(self, x: float, y: float) -> Tuple[int, int]:
        """A widget position as OCCT counts pixels.

        Qt gives positions in logical pixels, scaled by the display setting,
        while OCCT draws into the window's real ones.  At 100 percent the two
        agree and nothing shows; at 150 percent every click landed a third
        of the way back towards the top left corner.  On macOS OCCT already
        counts in logical points (see _occt_ratio), so no scaling applies.
        """
        ratio = self._occt_ratio()
        return int(round(x * ratio)), int(round(y * ratio))

    def _detect(self, x: float, y: float, redraw: bool = False) -> None:
        """Hover the scene at a widget position, seams passed over.

        A seam down a cylinder is not drawn, so it must not be found under
        the cursor either: the face behind it, or nothing, is what a click
        there gets.
        """
        ctx = self.context
        self._detect_at = (x, y)
        ctx.MoveTo(*self._px(x, y), self.view, False)
        try:
            for _ in range(16):
                if (not ctx.HasDetected() or not ctx.HasDetectedShape()):
                    break
                found = ctx.DetectedShape()
                if (found.ShapeType() != TopAbs_EDGE
                        or not kernel.is_seam(found)):
                    break
                if not ctx.HasNextDetected():
                    ctx.ClearDetected(False)
                    break
                ctx.HilightNextDetected(self.view, False)
            else:
                ctx.ClearDetected(False)
        except Exception:
            pass
        if redraw:
            # only when what is lit up changed: moving across one face
            # redrew the whole model at the screen's rate for nothing,
            # holding the window up on every frame and the card busy
            try:
                now = ctx.DetectedOwner() if ctx.HasDetected() else None
            except Exception:
                now = object()
            if now is None or now is not getattr(self, "_lit_owner", None):
                if now is not None or getattr(self, "_lit_owner",
                                              None) is not None:
                    self.view.RedrawImmediate()
                    self._tell_hover(now)
            self._lit_owner = now

    def _face_under(self, body) -> Optional[TopoDS_Shape]:
        """The face of ``body`` under the pointer, by a ray through it."""
        at = getattr(self, "_detect_at", None)
        ray = self.ray_at(*at) if at is not None else None
        if ray is None:
            return None
        origin, way = ray
        try:
            box = kernel.bounding_box(body)
            middle = [(box[k] + box[k + 3]) / 2.0 for k in range(3)]
            if sum((middle[k] - origin[k]) * way[k] for k in range(3)) < 0:
                way = tuple(-c for c in way)
            reach = 4.0 * math.dist(box[:3], box[3:]) + 1.0
            start = tuple(origin[k] - way[k] * reach for k in range(3))
            hit = kernel.first_hit(body, start, way)
        except Exception:
            return None
        return hit[0] if hit is not None else None

    def _tell_hover(self, owner) -> None:
        """Say what is lit up now (see hover_changed)."""
        shape, occurrence = None, -1
        if owner is not None:
            try:
                ctx = self.context
                if ctx.HasDetectedShape():
                    shape = ctx.DetectedShape()
                found = self._occurrence_of(ctx.DetectedInteractive()) \
                    if self._component_ais else None
                if found is not None:
                    occurrence = int(found)
            except Exception:
                shape, occurrence = None, -1
            if (shape is not None and occurrence < 0
                    and shape.ShapeType() not in (TopAbs_FACE, TopAbs_EDGE,
                                                  TopAbs_VERTEX)):
                # a whole body lit up, picking solids: the face under the
                # pointer is still what the tree wants to know
                shape = self._face_under(shape) or shape
        try:
            self.hover_changed.emit(shape, occurrence)
        except Exception:
            pass

    def ray_at(self, x: int, y: int) -> Optional[Tuple[Tuple[float, float, float],
                                                       Tuple[float, float, float]]]:
        if not self._ready:
            return None
        px, py, pz, vx, vy, vz = self.view.ConvertWithProj(*self._px(x, y))
        return (px, py, pz), (vx, vy, vz)

    def plane_point(self, x: int, y: int,
                    plane: Optional[SketchPlane] = None
                    ) -> Optional[Tuple[float, float]]:
        """Where the cursor ray meets a sketch plane, in sketch coordinates."""
        plane = plane or self.sketch_plane
        if plane is None:
            return None
        ray = self.ray_at(x, y)
        if ray is None:
            return None
        origin, direction = ray
        n = plane.normal
        denom = sum(direction[i] * n[i] for i in range(3))
        if abs(denom) < 1e-12:
            return None
        diff = tuple(plane.origin[i] - origin[i] for i in range(3))
        t = sum(diff[i] * n[i] for i in range(3)) / denom
        hit = tuple(origin[i] + direction[i] * t for i in range(3))
        return plane.to_2d(hit)

    def unproject(self, x: float, y: float) -> Tuple[float, float, float]:
        """Widget pixel to the world point under it on the view's plane:
        the other way from project()."""
        if not self._ready:
            return (0.0, 0.0, 0.0)
        ratio = self._occt_ratio()
        got = self.view.ConvertWithProj(int(round(x * ratio)),
                                        int(round(y * ratio)))
        return (float(got[0]), float(got[1]), float(got[2]))

    def draw_colour_mesh(self, points, triangles, colours,
                         preview: bool = False) -> List[Any]:
        """A mesh painted a colour per node, over the model's faces: an
        analysis map (draft, zebra, curvature, wall thickness).

        Each triangle takes its corners' colour, and triangles of one
        colour are drawn as one mesh of that colour: per-node colours do
        not draw in this OCCT build, a plain coloured mesh does."""
        if not self._ready or len(points) == 0 or len(triangles) == 0:
            return []
        import numpy as np
        from OCP.AIS import AIS_Triangulation
        from OCP.Aspect import Aspect_PolygonOffsetMode
        from OCP.Poly import Poly_Triangle, Poly_Triangulation
        pts = np.asarray(points, dtype=float)
        tris = np.asarray(triangles, dtype=np.int64)
        cols = np.asarray(colours, dtype=float)[:, :3]
        each = np.clip(np.round(cols[tris].mean(axis=1) * 24.0), 0, 24)
        keys = (each[:, 0] * 625 + each[:, 1] * 25 + each[:, 2]).astype(int)
        made = []
        for key in np.unique(keys):
            mine = tris[keys == key]
            used, local = np.unique(mine.ravel(), return_inverse=True)
            net = Poly_Triangulation(len(used), len(mine), False)
            for i, n in enumerate(used, 1):
                p = pts[n]
                net.SetNode(i, gp_Pnt(float(p[0]), float(p[1]), float(p[2])))
            local = local.reshape(-1, 3) + 1
            for i, t in enumerate(local, 1):
                net.SetTriangle(i, Poly_Triangle(int(t[0]), int(t[1]),
                                                 int(t[2])))
            ais = AIS_Triangulation(net)
            # its only mode; the viewer's default (shaded, 1) draws nothing
            ais.SetDisplayMode(0)
            rgb = ((key // 625) / 24.0, ((key // 25) % 25) / 24.0,
                   (key % 25) / 24.0)
            ais.SetColor(_col(rgb))
            try:
                drawer = ais.Attributes()
                drawer.SetupOwnShadingAspect()
                drawer.ShadingAspect().SetColor(_col(rgb))
                drawer.ShadingAspect().Aspect().SetPolygonOffsets(
                    Aspect_PolygonOffsetMode.Aspect_POM_Fill, -1.0, -1.0)
            except Exception:
                pass
            from OCP.Graphic3d import Graphic3d_ZLayerId_Default
            made.append(self._add(ais, preview, Graphic3d_ZLayerId_Default))
        return made

    def set_model_shown(self, shown: bool) -> None:
        """Take the part's own picture away while an analysis map stands
        in for it, and put it back: the two lie on the same faces, and
        the part's shading would win."""
        if not self._ready:
            return
        self._show_textures(shown)
        for ais in self._model_pieces():
            try:
                if shown:
                    self.context.Display(ais, False)
                else:
                    self.context.Erase(ais, False)
            except Exception:
                pass
        if shown:
            # what was taken away could no longer be picked from
            self._apply_selection_mode()
        self.redraw()

    def _show_textures(self, shown: bool) -> None:
        """The finishes laid over the faces, away with what they are on."""
        self._finish_textures()
        for some in (getattr(self, "_textures", None) or {}).values():
            for ais in some:
                try:
                    if shown:
                        self.context.Display(ais, False)
                    else:
                        self.context.Erase(ais, False)
                except Exception:
                    pass

    def set_bodies_shown(self, shown: bool) -> None:
        """The same for whatever is open, a part or an assembly: only the
        components that were on screen come back."""
        if not self._ready:
            return
        if not self._component_ais:
            self.set_model_shown(shown)
            return
        away = getattr(self, "_put_away", None) or []
        self._show_textures(shown)
        try:
            if shown:
                for ais in away:
                    if any(ais is a for a in self._component_ais.values()):
                        self.context.Display(ais, False)
                self._put_away = []
                self._apply_selection_mode()
            elif not away:
                self._put_away = [a for a in self._component_ais.values()
                                  if self.context.IsDisplayed(a)]
                for ais in self._put_away:
                    self.context.Erase(ais, False)
        except Exception:
            pass
        self.redraw()

    def project(self, p: Sequence[float]) -> Tuple[int, int]:
        """World point to widget pixel, the kind a mouse event gives."""
        if not self._ready:
            return (0, 0)
        try:
            x, y = self.view.Convert(float(p[0]), float(p[1]), float(p[2]))
        except Exception:
            return (0, 0)
        ratio = self._occt_ratio()
        return int(round(x / ratio)), int(round(y / ratio))

    def _watch_span(self) -> None:
        if not self._ready:
            return
        span = self.view_span()
        if span <= 0:
            return
        if abs(span - self._seen_span) > self._seen_span * 0.01:
            self._seen_span = span
            self.span_changed.emit()

    def view_span(self) -> float:
        """Width of the visible area in model units."""
        if not self._ready:
            return 100.0
        try:
            return abs(float(self.view.Camera().ViewDimensions().X()))
        except Exception:
            return max(1.0, self.pixel_scale() * max(1, self.width()))

    def pixel_scale(self) -> float:
        """Model units per screen pixel - used to size handles and snap radii."""
        if not self._ready:
            return 1.0
        try:
            a = self.view.Convert(0, 0)
            b = self.view.Convert(100, 0)
            # per screen pixel as the mouse counts them, not as OCCT does
            ratio = self._occt_ratio()
            return abs(b[0] - a[0]) / 100.0 * ratio or 1.0
        except Exception:
            return 1.0

    # ---------------------------------------------------------- 6DOF input

    # the puck's frame, as it is read (spacemouse.POLL_MS); a gap longer
    # than SPACEMOUSE_GAP is a new push, and a slow frame catches up at
    # most SPACEMOUSE_CATCH_UP frames' worth, so a stall never lurches
    SPACEMOUSE_FRAME = 0.016
    SPACEMOUSE_GAP = 0.25
    SPACEMOUSE_CATCH_UP = 4.0

    def apply_spacemouse(self, tx: float, ty: float, tz: float,
                         rx: float, ry: float, rz: float,
                         pan_speed: float = 1.0, zoom_speed: float = 1.0,
                         rotate_speed: float = 1.0) -> None:
        """Drive the camera from one frame of SpaceMouse motion.

        Axes follow the 3Dconnexion object-mode convention: slide the puck to
        pan, pull or push it to zoom, tilt or twist it to orbit.  Everything
        is scaled by the current view size so the response feels the same on a
        5 mm part and a 500 mm one.
        """
        if not self._ready:
            return
        # Each frame moves the view by the time that passed since the last,
        # not by a fixed step.  The puck is read sixty times a second, but
        # a frame that pans, zooms and orbits at once on a big model takes
        # longer than that to draw, fewer frames came, and the model crept
        # along exactly when the puck was pushed hardest.
        import time as _time
        now = _time.perf_counter()
        last = getattr(self, "_spacemouse_last", 0.0)
        self._spacemouse_last = now
        dt = now - last
        if dt <= 0.0 or dt > self.SPACEMOUSE_GAP:
            step = 1.0              # a new push: one frame's worth
        else:
            step = max(0.5, min(self.SPACEMOUSE_CATCH_UP,
                                dt / self.SPACEMOUSE_FRAME))
        self._realistic_hold()
        with self.one_frame():
            self._spacemouse_frame(tx * step, ty * step, tz * step,
                                   rx * step, ry * step, rz * step,
                                   pan_speed, zoom_speed, rotate_speed)

    def _spacemouse_frame(self, tx, ty, tz, rx, ry, rz, pan_speed,
                          zoom_speed, rotate_speed) -> None:
        span = self.view_span() or 100.0
        moved = False
        zoomed = False

        # pan - the puck's X/Z slide
        pan_x = tx * pan_speed
        pan_y = tz * pan_speed
        if abs(pan_x) > 1e-6 or abs(pan_y) > 1e-6:
            self.view.Panning(-pan_x * span * 0.035, -pan_y * span * 0.035,
                              1.0, True)
            moved = True

        # zoom - push/pull
        if abs(ty) > 1e-6:
            factor = 1.0 - ty * zoom_speed * 0.06
            if factor > 0.05:
                self.view.SetZoom(factor, True)
                moved = True
                zoomed = True

        # orbit - tilt, twist and roll, about the middle of the model.  Free
        # whatever the mouse does: the turntable is there because a mouse
        # rolls the model without being asked, and a puck is asked
        if max(abs(rx), abs(ry), abs(rz)) > 1e-6:
            centre = self._orbit_centre()
            self.view.Rotate(
                -rx * rotate_speed * 0.055,
                -rz * rotate_speed * 0.055,
                -ry * rotate_speed * 0.055,
                centre[0], centre[1], centre[2], True,
            )
            moved = True

        if moved:
            try:
                self.view.ZFitAll()
            except Exception:
                pass
            # only a zoom changes the grid's spacing
            if zoomed:
                self.refresh_grid()
            self.redraw()

    # ------------------------------------------------------------ turntable

    # degrees of turn per pixel of mouse travel, close to what the free
    # orbit gives on a window this size
    TURNTABLE_RATE = 0.4

    @staticmethod
    def turntable_wanted() -> bool:
        """Whether the user has asked for the turntable orbit."""
        from ..core import prefs
        return prefs.prefs().orbit == prefs.ORBIT_TURNTABLE

    def level_camera(self) -> None:
        """Stand the view up straight: Z points up the screen.

        A turntable spins about Z, which only reads as a turntable if Z is
        drawn upright.  Looking straight down or straight up there is no
        upright to find, so the view is left as it is.
        """
        state = self.camera_state()
        if state is None:
            return
        eye, centre, up, scale, _ortho = state
        d = _unit3([centre[i] - eye[i] for i in range(3)])
        along = d[2]
        if abs(along) > 0.999:
            return
        level = _unit3([-along * d[0], -along * d[1], 1.0 - along * d[2]])
        if sum(a * b for a, b in zip(_unit3(up), level)) > 1.0 - 1e-9:
            return                      # it stands straight already
        self._set_camera(eye, centre, level, scale)
        self.redraw()

    def turntable(self, dx: float, dy: float) -> None:
        """Spin about the vertical, tilt about the screen's horizontal.

        Z stays up whatever the mouse does, and the tilt stops at looking
        straight down or straight up rather than going over the top, which
        is where the free orbit leaves a model on its side.
        """
        state = self.camera_state()
        if state is None:
            return
        eye, centre, up, scale, _ortho = state
        pivot = self._pivot or self._orbit_centre()
        rate = math.radians(self.TURNTABLE_RATE)

        # spin about Z through the pivot
        yaw = -dx * rate
        eye = _rotate_about(eye, pivot, (0.0, 0.0, 1.0), yaw)
        centre = _rotate_about(centre, pivot, (0.0, 0.0, 1.0), yaw)
        up = _rotate_about(up, (0.0, 0.0, 0.0), (0.0, 0.0, 1.0), yaw)

        # tilt about the camera's own right-hand axis, clamped at the poles
        d = _unit3([centre[i] - eye[i] for i in range(3)])
        right = _unit3(_cross3(d, up))
        elevation = math.asin(max(-1.0, min(1.0, -d[2])))
        wanted = max(-math.pi / 2.0, min(math.pi / 2.0,
                                         elevation + dy * rate))
        pitch = wanted - elevation
        if abs(pitch) > 1e-12 and any(abs(c) > 1e-9 for c in right):
            eye = _rotate_about(eye, pivot, right, -pitch)
            centre = _rotate_about(centre, pivot, right, -pitch)
            up = _rotate_about(up, (0.0, 0.0, 0.0), right, -pitch)
        self._set_camera(eye, centre, up, scale)

    def turn_view(self, way: str, degrees: float) -> None:
        """The model turned on the screen by an exact amount, about its
        middle: "up", "down", "left", "right", "roll_ccw" or "roll_cw"."""
        state = self.camera_state()
        if state is None:
            return
        eye, centre, up, scale, _ortho = state
        forward = _unit3([centre[i] - eye[i] for i in range(3)])
        right = _unit3(_cross3(forward, up))
        axis, turn = {"up": (right, -1.0), "down": (right, 1.0),
                      "left": (up, -1.0), "right": (up, 1.0),
                      "roll_ccw": (forward, -1.0),
                      "roll_cw": (forward, 1.0)}[way]
        # the camera goes the other way from what it looks at
        angle = -turn * math.radians(degrees)
        pivot = self._orbit_centre()
        eye = _rotate_about(eye, pivot, axis, angle)
        centre = _rotate_about(centre, pivot, axis, angle)
        up = _rotate_about(up, (0.0, 0.0, 0.0), axis, angle)
        self._set_camera(eye, centre, up, scale)
        self.redraw()

    _turntable_drag = False

    @staticmethod
    def navigation_for(button, modifiers) -> Optional[str]:
        """"orbit", "pan" or None: what this button, held, does to the view.

        From the preferences, so a person who pans with the left button or
        orbits the way Inventor does gets that.  The wheel held with Shift
        still orbits when nothing else is on it, and the wheel alone still
        pans, because neither has anything better to do.
        """
        from ..core import prefs as core_prefs
        p = core_prefs.prefs()
        shift = bool(modifiers & QtCore.Qt.ShiftModifier)
        if button == QtCore.Qt.LeftButton:
            # Shift and the left button draw a selection box instead
            key = None if shift else core_prefs.MOUSE_LEFT
        elif button == QtCore.Qt.MiddleButton:
            key = (core_prefs.MOUSE_SHIFT_MIDDLE if shift
                   else core_prefs.MOUSE_MIDDLE)
            if (modifiers & QtCore.Qt.ControlModifier
                    and p.mouse_pan == core_prefs.MOUSE_CTRL_MIDDLE):
                return "pan"
        elif button == QtCore.Qt.RightButton:
            key = core_prefs.MOUSE_RIGHT
        else:
            return None
        if key is None:
            return None
        if p.mouse_orbit == key:
            return "orbit"
        if p.mouse_pan == key:
            return "pan"
        if key == core_prefs.MOUSE_SHIFT_MIDDLE:
            return "orbit"
        if key == core_prefs.MOUSE_MIDDLE:
            return "pan"
        return None

    def _begin_navigation(self, kind: str, pos: QtCore.QPoint) -> None:
        self._navigating = True
        self._nav_kind = kind
        self.begin_moving()
        if kind == "orbit":
            self._pivot = self._point_to_turn_about(pos)
            self._start_orbit(pos)
            if self._pivot is not None:
                self._show_pivot(self._pivot)

    def _start_orbit(self, pos: QtCore.QPoint) -> None:
        """Begin a mouse orbit, free or turntable as the user prefers."""
        self._turntable_drag = self.turntable_wanted()
        if self._turntable_drag:
            self.level_camera()
        else:
            # the view and the point it turns about, both as they are now:
            # the whole drag is one turn from here
            self._free_from = (pos, self.camera_state(),
                               self._pivot or self._gravity_point())

    def _gravity_point(self) -> Tuple[float, float, float]:
        """The middle of what is shown, which the free orbit turns about."""
        try:
            point = self.view.GravityPoint()
            return (point.X(), point.Y(), point.Z())
        except Exception:
            return self._orbit_centre()

    def free_orbit(self, pos: QtCore.QPoint) -> None:
        """Turn the view with the drag, about any axis.

        One turn, about the line on the screen square to the drag, so the
        same drag back undoes it whatever way it went.  Taken as a turn
        across and then one up, as OCCT does, going back runs the two in
        the wrong order, and a slanting drag there and back ends up leaning.
        """
        start, state, pivot = self._free_from or (None, None, None)
        now = self.camera_state()
        if state is None or now is None:
            return
        # a drag right across the window is half a turn
        across = (pos.x() - start.x()) * math.pi / max(1, self.width())
        down = (pos.y() - start.y()) * math.pi / max(1, self.height())
        angle = math.hypot(across, down)
        eye, centre, up = state[:3]
        if angle > 1e-12:
            forward = _unit3([centre[i] - eye[i] for i in range(3)])
            right = _unit3(_cross3(forward, up))
            top = _cross3(right, forward)
            axis = _unit3([top[i] * across + right[i] * down
                           for i in range(3)])
            eye = _rotate_about(eye, pivot, axis, -angle)
            centre = _rotate_about(centre, pivot, axis, -angle)
            up = _rotate_about(up, (0.0, 0.0, 0.0), axis, -angle)
        # the wheel may have zoomed since the drag began
        self._set_camera(eye, centre, up, now[3])

    _free_from: Optional[Tuple] = None

    # -- turning about the point under the cursor ----------------------------

    _pivot: Optional[Tuple[float, float, float]] = None
    _pivot_mark = None

    def _point_to_turn_about(self, pos: QtCore.QPoint):
        """The point of the model under the cursor, when the preferences
        ask for it; None for the middle of the model."""
        from ..core import prefs
        if prefs.prefs().orbit_about != prefs.ABOUT_CURSOR:
            return None
        x, y = self._px(pos.x(), pos.y())
        try:
            selector = self.context.MainSelector()
            selector.Pick(x, y, self.view)
            if selector.NbPicked() > 0:
                p = selector.PickedPoint(1)
                return (p.X(), p.Y(), p.Z())
        except Exception:                               # noqa: BLE001
            pass
        # nothing to be picked just now, in a sketch say: the model itself
        if self._model_shape is None:
            return None
        try:
            from OCP.gp import gp_Lin
            from OCP.IntCurvesFace import IntCurvesFace_ShapeIntersector
            at = self.view.ConvertWithProj(x, y)
            probe = IntCurvesFace_ShapeIntersector()
            probe.Load(self._model_shape, 1e-6)
            probe.PerformNearest(gp_Lin(gp_Pnt(*at[:3]), gp_Dir(*at[3:])),
                                 -1e9, 1e9)
            if probe.NbPnt() > 0:
                p = probe.Pnt(1)
                return (p.X(), p.Y(), p.Z())
        except Exception:                               # noqa: BLE001
            pass
        return None

    def _show_pivot(self, point) -> None:
        self._drop_pivot_mark()
        mark = AIS_Point(Geom_CartesianPoint(gp_Pnt(*point)))
        mark.Attributes().SetPointAspect(Prs3d_PointAspect(
            Aspect_TypeOfMarker.Aspect_TOM_O_POINT, _col(C.accent), 4.0))
        self.context.Display(mark, 0, -1, False)
        self.context.SetZLayer(mark, Graphic3d_ZLayerId_Topmost)
        self._pivot_mark = mark
        self.request_frame()

    def _drop_pivot_mark(self) -> None:
        if self._pivot_mark is not None:
            self.context.Remove(self._pivot_mark, False)
            self._pivot_mark = None

    def _orbit_centre(self) -> Tuple[float, float, float]:
        """Rotate about the model, falling back to the view target.

        Kept for the model it was worked out for: the SpaceMouse asks for
        it sixty times a second, and measuring a big model's box every
        time was most of each frame."""
        shape = self._model_shape
        if shape is not None:
            held = getattr(self, "_orbit_held", None)
            if held is not None and held[0] is shape:
                return held[1]
            try:
                xmin, ymin, zmin, xmax, ymax, zmax = kernel.bounding_box(
                    shape)
                centre = ((xmin + xmax) / 2.0, (ymin + ymax) / 2.0,
                          (zmin + zmax) / 2.0)
                self._orbit_held = (shape, centre)
                return centre
            except Exception:
                pass
        try:
            return self.view.At()
        except Exception:
            return (0.0, 0.0, 0.0)

    # ------------------------------------------------------------- sections

    def set_section(self, enabled: bool, plane: Optional[SketchPlane] = None,
                    offset: float = 0.0) -> None:
        if not enabled:
            self.set_clip("section", None)
            return
        plane = plane or SketchPlane((0, 0, 0), (0, 1, 0), (1, 0, 0))
        origin = tuple(plane.origin[i] + plane.normal[i] * offset
                       for i in range(3))
        self.set_clip("section", (origin, plane.normal))

    def set_clip(self, name: str, plane, capping: bool = True,
                 second=None, corner: bool = False) -> None:
        """Cut the view away on one side of a plane, or stop cutting.

        ``plane`` is (origin, normal); what is kept is the side the normal
        points to.  Named, so a section view and a sketch's slice are two
        cuts that come and go apart.  ``second`` is another plane as well:
        only the corner both keep is left, or with ``corner`` only the
        corner neither keeps is taken away.  Capped, so a solid cut open shows a
        face where it was cut rather than its empty inside.

        In an assembly the section cuts each part with a plane of its own,
        hatched its own way, so a shaft in its bushing reads as two parts.
        """
        if not self._ready:
            return
        clips = getattr(self, "_clips", {})
        self._clips = clips
        self._uncut_view(name)
        clips.pop(name, None)
        self._more_clips.pop(name, None)
        if name == "section":
            self._clip = None
            self._section_def = None
            self._drop_part_cuts()
        if plane is not None:
            held = (plane, capping, second, corner)
            model = self._model_pieces() if capping else ()
            made = self._make_clips(held, colour=self._ais_colour(model[0])
                                    if model else "")
            clips[name] = made[0]
            self._more_clips[name] = made[1:]
            if name == "section":
                self._clip = made[0]
                self._section_def = held
            if name == "section" and self._solid_components():
                self._cut_parts()
            else:
                self._cut_view(name)
        self.redraw()

    def _cut_view(self, name: str) -> None:
        """A named cut's planes put on the whole view."""
        for clip in [self._clips[name]] + self._more_clips.get(name, []):
            self.view.AddClipPlane(clip)

    def _uncut_view(self, name: str) -> None:
        held = self._clips.get(name)
        for clip in ([held] if held is not None else []) \
                + self._more_clips.get(name, []):
            try:
                self.view.RemoveClipPlane(clip)
            except Exception:
                pass

    def _make_clips(self, held, variant=None, colour: str = "") -> list:
        """The planes to add for a cut: one, two that each cut, or two
        chained, which cut only what both would take."""
        plane, capping, second, corner = held
        made = []
        for origin, normal in (plane,) + ((second,) if second else ()):
            clip = self._make_clip(origin, normal, capping)
            if capping:
                self._hatch_cut(clip, variant=variant, colour=colour)
            made.append(clip)
        if corner and len(made) > 1:
            made[0].SetChainNextPlane(made[1])
            made.pop()
        return made

    @staticmethod
    def _make_clip(origin, normal, capping):
        clip = Graphic3d_ClipPlane(gp_Pln(gp_Pnt(*origin), gp_Dir(*normal)))
        clip.SetCapping(capping)
        clip.SetCappingColor(_col("#8fa0b4"))
        clip.SetUseObjectMaterial(False)
        return clip

    def _solid_components(self):
        wires = getattr(self, "_component_wires", set())
        return [(oid, ais) for oid, ais in sorted(self._component_ais.items())
                if oid not in wires]

    def _cut_parts(self) -> None:
        """The section on each part apart: the same plane, but the hatch
        turned the other way on every other part and its spacing varied,
        as Inventor tells the parts of an assembly section apart."""
        self._finish_textures()
        self._drop_part_cuts()
        held = getattr(self, "_section_def", None)
        if held is None:
            return
        cuts, more = {}, []
        try:
            picked = set(self.selected_components())
        except Exception:
            picked = set()
        for i, (oid, ais) in enumerate(self._solid_components()):
            made = self._make_clips(held, variant=i, colour=(
                "#e8a020" if oid in picked else self._ais_colour(ais)))
            try:
                for clip in made:
                    ais.AddClipPlane(clip)
            except Exception:
                continue
            cuts[oid] = (ais, made[0])
            more += [(ais, clip) for clip in made[1:]]
        self._part_cuts = cuts
        self._part_cuts_more = more

    @staticmethod
    def _ais_colour(ais) -> str:
        """A drawn part's colour, as #rrggbb, or "" when it has none."""
        try:
            from OCP.Quantity import Quantity_Color
            c = Quantity_Color()
            ais.Color(c)
            return "#%02x%02x%02x" % tuple(
                int(max(0.0, min(1.0, v)) * 255)
                for v in (c.Red(), c.Green(), c.Blue()))
        except Exception:
            return ""

    def recut_for_selection(self) -> None:
        """A section on: the picked parts' cuts lit, the rest their own
        colour again."""
        if getattr(self, "_section_def", None) is not None \
                and getattr(self, "_part_cuts", None):
            self._cut_parts()
            self.redraw()

    def _drop_part_cuts(self) -> None:
        for ais, clip in (list(getattr(self, "_part_cuts", {}).values())
                          + getattr(self, "_part_cuts_more", [])):
            try:
                ais.RemoveClipPlane(clip)
            except Exception:
                pass
        self._part_cuts = {}
        self._part_cuts_more = []

    # half length of each origin axis, in screen pixels
    ORIGIN_AXIS_PIXELS = 45.0
    # and of each sketch axis: past the side of any view of the sketch
    SKETCH_AXIS_PIXELS = 1.0e6

    # the cut face's stripes: one dark line across a light tile, at 45
    # degrees, repeated; about this many across the model's biggest size
    HATCH_LINES = 28
    # the parts of an assembly: the angle flips on every other part, and
    # the spacing steps through these
    HATCH_SPACING = (1.0, 0.6, 1.6)

    @staticmethod
    def _hatch_tile(flip: bool = False, colour: str = "") -> str:
        """The stripe tile as a PNG, made once and kept in the cache: in a
        part's own colour (its ground lighter, the stripes darker), so in
        an assembly section every part's cut is its own colour (#443)."""
        folder = os.path.join(QtCore.QStandardPaths.writableLocation(
            QtCore.QStandardPaths.CacheLocation) or os.path.expanduser("~"),
            "textures")
        tint = (colour or "").lstrip("#").lower()
        path = os.path.join(folder, "section_hatch_v1%s%s.png"
                            % ("_flip" if flip else "",
                               ("_" + tint) if tint else ""))
        if not os.path.isfile(path):
            os.makedirs(folder, exist_ok=True)
            n = 64
            img = QtGui.QImage(n, n, QtGui.QImage.Format_RGB32)
            base = QtGui.QColor("#" + tint) if tint else None
            img.fill(base.lighter(135) if base is not None
                     else QtGui.QColor("#b4c0cc"))
            p = QtGui.QPainter(img)
            p.setRenderHint(QtGui.QPainter.Antialiasing)
            pen = QtGui.QPen(base.darker(190) if base is not None
                             else QtGui.QColor("#56606c"))
            pen.setWidthF(7.0)
            p.setPen(pen)
            for k in (-n, 0, n):
                if flip:
                    p.drawLine(QtCore.QPointF(k, 0), QtCore.QPointF(k + n, n))
                else:
                    p.drawLine(QtCore.QPointF(k, n), QtCore.QPointF(k + n, 0))
            p.end()
            img.save(path)
        return path

    def _hatch_cut(self, clip, variant: Optional[int] = None,
                   colour: str = "") -> None:
        """Stripes on the cut face, as a drawing's section hatch, so a part
        cut open reads as solid metal cut through and not as an empty
        shell.  Sized to the model: the stripe spacing is a share of the
        biggest size on screen, so a 10 mm pin and a 2 m frame look alike.
        ``variant`` is a part's place in an assembly, which picks its angle
        and spacing."""
        try:
            from OCP.Graphic3d import Graphic3d_Texture2D
            from OCP.TCollection import TCollection_AsciiString
            from OCP.gp import gp_Vec2f
            size = 100.0
            try:
                box = self.view.View().MinMaxValues(False)
                if not box.IsVoid():
                    x0, y0, z0, x1, y1, z1 = box.Get()
                    size = max(x1 - x0, y1 - y0, z1 - z0, 1e-3)
            except Exception:
                pass
            flip, spacing = False, 1.0
            if variant is not None:
                flip = variant % 2 == 1
                spacing = self.HATCH_SPACING[(variant // 2)
                                             % len(self.HATCH_SPACING)]
            tex = Graphic3d_Texture2D(
                TCollection_AsciiString(self._hatch_tile(flip, colour)))
            tex.EnableRepeat()
            tex.DisableModulate()
            # one tile is one stripe, and a scale of s makes a tile 0.6 / s
            # model units wide (measured): so this many across the model
            s = 0.6 * self.HATCH_LINES / (size * spacing)
            tex.GetParams().SetScale(gp_Vec2f(s, s))
            clip.SetCappingTexture(tex)
            clip.SetCappingColor(_col("#ffffff"))
        except Exception:
            # a plain cap is still a cap
            pass

    def clip_plane(self, name: str):
        """The cut a name holds now, or None."""
        return getattr(self, "_clips", {}).get(name)

    def looking(self) -> Tuple[float, float, float]:
        """The way the camera looks, from the eye into the scene."""
        try:
            camera = self.view.Camera()
            d = camera.Direction()
            return (d.X(), d.Y(), d.Z())
        except Exception:
            return (0.0, 0.0, -1.0)

    # ---------------------------------------------------------------- input

    def mousePressEvent(self, event: QtGui.QMouseEvent) -> None:
        if not self._ready:
            return
        if event.button() == QtCore.Qt.LeftButton:
            self._finish_arming()
        self.setFocus()
        self.finish_animation()      # touching the mouse takes over the camera
        self.before_navigation.emit()
        if getattr(self, "_moving", False) and not self._navigating:
            self.end_moving()        # a release that never arrived
        pos = event.position().toPoint()
        self._last_pos = pos
        self._press_pos = pos
        self._button = event.button()
        mods = event.modifiers()
        # a left button that navigates only does so once it is dragged, and
        # only off anything a drag would otherwise move; a click is a click
        self._left_nav = None
        self._left_navigated = False

        if event.button() == QtCore.Qt.LeftButton:
            self._button_pressed = self.button_at(pos.x(), pos.y())
            if self._button_pressed is not None:
                return
            if self.nav_mode == "look_at":
                if self.look_at_point(pos.x(), pos.y()):
                    self.set_nav_mode(None)
                self._button = QtCore.Qt.NoButton
                return
            if self.nav_mode in ("pan", "zoom", "orbit"):
                # the bar's tool: the left button drags the view, whatever
                # is under it
                self._left_nav = self.nav_mode
                self._left_navigated = True
                self._begin_navigation(self.nav_mode, pos)
                return
        if event.button() in (QtCore.Qt.MiddleButton, QtCore.Qt.RightButton):
            kind = self.navigation_for(event.button(), mods)
            if kind is not None:
                self._begin_navigation(kind, pos)
        elif (event.button() == QtCore.Qt.LeftButton
              and self.section_drag and not self.plane_mode):
            # the section being placed: a drag slides it along its normal
            self.section_drag_pressed.emit()
        elif (event.button() == QtCore.Qt.LeftButton and not self.plane_mode
              and self._grab_free(pos.x(), pos.y())):
            pass                # something picked up to drag about
        elif (event.button() == QtCore.Qt.LeftButton and not self.plane_mode
              and self._grab_handle(pos.x(), pos.y())):
            pass                # an axis drag of the handle has begun
        elif event.button() == QtCore.Qt.LeftButton:
            left_nav = self.navigation_for(event.button(), mods)
            # whatever the last press was, this one starts afresh: a release
            # that never arrived must not swallow the next click's
            self._cube_pressed = False
            if self.plane_mode:
                if self.cube_click(pos.x(), pos.y()):
                    self._cube_pressed = True
                    return
                if self.edge_picking:
                    # Project Geometry is running: this click is choosing a
                    # model edge, not drawing on the plane
                    self._detect(pos.x(), pos.y())
                    self.context.SelectDetected()
                    self.view.Redraw()
                    self.model_edge_picked.emit()
                    return
                self._drag_armed = True
                if left_nav is not None:
                    uv = self.plane_point(pos.x(), pos.y())
                    hits = self.plane_press_hits
                    if (not self.plane_drag_allowed or uv is None
                            or hits is None or not hits(uv[0], uv[1])):
                        self._left_nav = left_nav
            elif self.component_tool:
                # find out what was grabbed before anything moves, so the
                # drag knows which component it is pushing around
                occurrence = self.component_under(pos.x(), pos.y())
                if occurrence is not None:
                    self._free_drag = False
                    self._component_drag = occurrence
                    self._component_basis = self.screen_basis()
                    self._component_press = QtCore.QPoint(pos)
                    self.component_drag_started.emit(occurrence)
                else:
                    self._left_nav = left_nav
            elif self.plane_tool:
                # resolve what is under the cursor straight away, so the drag
                # that follows can start from the picked face
                self._detect(pos.x(), pos.y())
                self.context.SelectDetected()
                self.view.Redraw()
                self.plane_tool_pressed.emit()
            else:
                # No tool armed.  A component that nothing is holding can
                # still be dragged straight off the screen, because having
                # to arm a tool to shove a loose part out of the way is a
                # step that earns nothing.  Anything constrained or grounded
                # is left alone here and needs Free Move, which says out
                # loud that the constraints are being ignored.
                grabbed = None
                if self.component_freely_movable is not None:
                    candidate = self.component_under(pos.x(), pos.y())
                    if (candidate is not None
                            and self.component_freely_movable(candidate)):
                        grabbed = candidate
                if grabbed is not None:
                    self._free_drag = True
                    self._component_drag = grabbed
                    self._component_basis = self.screen_basis()
                    self._component_press = QtCore.QPoint(pos)
                    self.component_drag_started.emit(grabbed)
                elif left_nav is not None:
                    # the left button navigates: a drag moves the view, and
                    # a click still selects, on release
                    self._left_nav = left_nav
                elif self.box_select_enabled and self.component_under(
                        pos.x(), pos.y()) is None:
                    # nothing under the cursor, so this drag is a box
                    self._sel_box_from = QtCore.QPoint(pos)
                else:
                    self._detect(pos.x(), pos.y())

    def leaveEvent(self, event) -> None:
        # the pointer gone from the view: the turning arrows go with it
        if self._arrows_near:
            self._arrows_near = False
            self._update_arrows()
        self._set_handle_hover(False)
        super().leaveEvent(event)

    def mouseMoveEvent(self, event: QtGui.QMouseEvent) -> None:
        if not self._ready:
            return
        pos = event.position().toPoint()
        dx = pos.x() - self._last_pos.x()
        dy = pos.y() - self._last_pos.y()
        mods = event.modifiers()
        if self._button == QtCore.Qt.NoButton:
            self._hover_buttons(pos)
            if not self.plane_mode and not self._axis_active:
                self._set_handle_hover(
                    self.drag_handle is not None
                    and self._handle_at(pos.x(), pos.y()) is not None)

        if (self._left_nav is not None and not self._navigating
                and self._moved_enough(pos)):
            self._drag_armed = False
            self._left_navigated = True
            self._begin_navigation(self._left_nav, self._press_pos)
            self._last_pos = self._press_pos
            dx = pos.x() - self._last_pos.x()
            dy = pos.y() - self._last_pos.y()

        if self._navigating:
            with self.camera_only():
                if getattr(self, "_nav_kind", "pan") == "orbit":
                    if self._turntable_drag:
                        self.turntable(dx, dy)
                    else:
                        self.free_orbit(pos)
                elif self._nav_kind == "zoom":
                    # up zooms in, down zooms out, about the view's middle
                    if dy:
                        self.view.SetZoom(math.exp(-dy * 0.01), True)
                else:
                    # from the two positions, so the rounding never adds
                    # up and the model stays under the cursor
                    was = self._px(self._last_pos.x(), self._last_pos.y())
                    now = self._px(pos.x(), pos.y())
                    self.view.Pan(now[0] - was[0], was[1] - now[1])
            self._last_pos = pos
            return

        if self._sel_box_from is not None:
            self._draw_selection_box(self._sel_box_from, pos)
            self._last_pos = pos
            return

        if self._grabbed is not None:
            try:
                self._grabbed.move(pos.x(), pos.y())
            except Exception:                           # noqa: BLE001
                pass
            self._last_pos = pos
            return

        if self._component_drag is not None:
            if not self._moved_enough(pos):
                # a click that has not really moved is still a click, so
                # selecting a loose part does not nudge it
                return
            if self._component_pulled != self._component_drag:
                self._component_pulled = self._component_drag
                self.component_drag_begun.emit(self._component_drag)
            # the hover highlight is drawn where the part was, and would
            # stay hanging there while the part itself follows the cursor
            if self.context.HasDetected():
                self.context.ClearDetected(False)
            self._lit_owner = None
            self._last_pointer = pos
            self._drag_component(dx, dy)
            self._last_pos = pos
            return

        if self._axis_active:
            if (self._axis_is_handle
                    and not (event.buttons() & QtCore.Qt.LeftButton)):
                # The left button was released outside the viewport or while
                # a dialog held focus; finish the drag instead of sticking.
                distance = self.axis_distance(pos.x(), pos.y()) or 0.0
                self._axis_active = False
                self._axis_is_handle = False
                self._button = QtCore.Qt.NoButton
                if self._handle_hovered:
                    self.setCursor(QtCore.Qt.OpenHandCursor)
                else:
                    self.unsetCursor()
                self.axis_drag_finished.emit(distance)
                self._last_pos = pos
                return
            distance = self.axis_distance(pos.x(), pos.y())
            if distance is not None:
                self.axis_drag_moved.emit(distance)
            self._last_pos = pos
            return

        if self.plane_mode:
            if not self._dragging_plane and not self._drag_armed:
                # selection is off while sketching, so the only thing this
                # can pre-highlight is the cube
                self._hover_soon(pos)
                if self.hover_probe is not None:
                    try:
                        self.hover_probe(pos.x(), pos.y())
                    except Exception:                   # noqa: BLE001
                        pass
            uv = self.plane_point(pos.x(), pos.y())
            if uv is not None:
                if (self._drag_armed and not self._dragging_plane
                        and self.plane_drag_allowed):
                    if self._moved_enough(pos):
                        self._dragging_plane = True
                        start = self.plane_point(self._press_pos.x(),
                                                 self._press_pos.y())
                        if start is not None:
                            self.plane_drag_started.emit(start[0], start[1])
                if self._dragging_plane:
                    self.plane_drag_moved.emit(uv[0], uv[1])
                else:
                    self.plane_point_moved.emit(uv[0], uv[1], mods)
            self._last_pos = pos
            return

        self._hover_soon(pos)
        self._last_pos = pos

    def _hover_soon(self, pos: QtCore.QPoint) -> None:
        """Pre-highlight under the cursor, once per turn of the event loop.

        Finding what is under the cursor means a pick through the whole
        model, and a mouse asks hundreds of times a second; only where it
        has got to by the time there is a moment to look matters.
        """
        self._hover_at = QtCore.QPoint(pos)
        if getattr(self, "_hover_pending", False):
            return
        self._hover_pending = True

        def look() -> None:
            self._hover_pending = False
            at = self._hover_at
            if (self._ready and at is not None and not self._navigating
                    and self._component_drag is None):
                if self.over_cube(at.x(), at.y()):
                    # the gizmo, which is picked through its probe (see
                    # _cube_probe): over_cube already ran the pick, so this
                    # only puts the highlight on screen
                    self.view.RedrawImmediate()
                else:
                    self._detect(at.x(), at.y(), redraw=True)

        QtCore.QTimer.singleShot(0, look)

    def _moved_enough(self, pos: QtCore.QPoint) -> bool:
        """Whether a press has travelled far enough to count as a drag.

        Three pixels is not far enough to be sure of anything: a hand that
        is already moving covers that between the press and the release of
        an ordinary click, and the click is then thrown away as a drag.  The
        platform's own drag distance is the number every other application
        uses, so it is what people's hands are already calibrated to.
        """
        slack = max(4, QtWidgets.QApplication.startDragDistance())
        return (abs(pos.x() - self._press_pos.x()) > slack
                or abs(pos.y() - self._press_pos.y()) > slack)

    def mouseReleaseEvent(self, event: QtGui.QMouseEvent) -> None:
        if not self._ready:
            return
        if event.button() == QtCore.Qt.LeftButton:
            self._finish_arming()
        pos = event.position().toPoint()
        moved = self._moved_enough(pos)

        if (event.button() == QtCore.Qt.LeftButton
                and self._button_pressed is not None):
            pressed, self._button_pressed = self._button_pressed, None
            self._button = QtCore.Qt.NoButton
            if self.button_at(pos.x(), pos.y()) == pressed:
                if pressed == "home":
                    self.home_clicked.emit()
                elif pressed == "menu":
                    self.cube_menu_requested.emit(self.mapToGlobal(pos))
                elif pressed == "nav_orbit_more":
                    self.orbit_menu_requested.emit(self.mapToGlobal(pos))
                elif pressed in self.NAV_BUTTONS:
                    self.nav_button(pressed)
                else:
                    self.cube_step(pressed)
            return

        if event.button() == QtCore.Qt.LeftButton and self._left_navigated:
            # that drag moved the view; it was not a click on anything
            self._left_navigated = False
            self._left_nav = None
            self._navigating = False
            self._drag_armed = False
            self._dragging_plane = False
            self._button = QtCore.Qt.NoButton
            self.end_moving()
            return
        if event.button() == QtCore.Qt.LeftButton:
            self._left_nav = None

        if (event.button() == QtCore.Qt.LeftButton
                and not self.plane_mode and not moved
                and self.cube_click(pos.x(), pos.y())):
            # a clean click on the orientation gizmo: the view has snapped
            # to the picked face, there is nothing to select, and the press
            # never started a box or a drag.  This comes before the box
            # branch below, or a click on the gizmo would select with it.
            self._sel_box_from = None
            self._button = QtCore.Qt.NoButton
            return

        if event.button() in (QtCore.Qt.MiddleButton, QtCore.Qt.RightButton):
            self._navigating = False
            self.end_moving()
            if event.button() == QtCore.Qt.RightButton and not moved \
                    and self.button_at(pos.x(), pos.y()) is not None:
                self.cube_menu_requested.emit(self.mapToGlobal(pos))
            elif event.button() == QtCore.Qt.RightButton and not moved \
                    and self.over_cube(pos.x(), pos.y()):
                try:
                    self.context.ClearSelected(False)
                except Exception:
                    pass
                self.cube_menu_requested.emit(self.mapToGlobal(pos))
            elif event.button() == QtCore.Qt.RightButton and not moved \
                    and not self.busy:
                # select whatever is under the cursor first, so the menu can
                # offer actions for that face rather than generic ones
                self._menu_pos = QtCore.QPoint(pos)
                if not self.plane_mode:
                    self._detect(pos.x(), pos.y())
                    self._select_menu_target()
                    self.view.Redraw()
                    self.selection_changed.emit()
                self._context_menu(pos)
            self._button = QtCore.Qt.NoButton
            return

        if (event.button() == QtCore.Qt.LeftButton
                and self._sel_box_from is not None):
            start = self._sel_box_from
            self._sel_box_from = None
            self._clear_selection_box()
            if abs(pos.x() - start.x()) > 3 or abs(pos.y() - start.y()) > 3:
                self.select_in_box(start, pos)
            else:
                # a click, not a drag: treat it as one
                self._detect(pos.x(), pos.y())
                empty = not self.context.HasDetected()
                self.context.SelectDetected()
                self.view.Redraw()
                self.selection_changed.emit()
                if empty and event.modifiers() == QtCore.Qt.NoModifier:
                    self.empty_clicked.emit()
            self._button = QtCore.Qt.NoButton
            return

        if (event.button() == QtCore.Qt.LeftButton
                and self._component_drag is not None):
            self._component_drag = None
            self._component_pulled = None
            if self._free_drag and not moved:
                # it never actually moved, so treat it as the selection
                # click it was
                self._free_drag = False
                self._detect(pos.x(), pos.y())
                self.context.SelectDetected()
                self.view.Redraw()
                self.selection_changed.emit()
                self._button = QtCore.Qt.NoButton
                return
            self._free_drag = False
            self.component_drag_finished.emit()
            self._button = QtCore.Qt.NoButton
            return

        if event.button() == QtCore.Qt.LeftButton \
                and self._grabbed is not None:
            grabbed, self._grabbed = self._grabbed, None
            try:
                grabbed.finish()
            except Exception:                           # noqa: BLE001
                pass
            if moved or not getattr(grabbed, "click_through", False):
                self._button = QtCore.Qt.NoButton
                return
            # a click on a handle over what there is to pick: on that, then

        if event.button() == QtCore.Qt.LeftButton and self._axis_active:
            distance = self.axis_distance(pos.x(), pos.y()) or 0.0
            was_handle = self._axis_is_handle
            self._axis_active = False
            self._axis_is_handle = False
            self._button = QtCore.Qt.NoButton
            if was_handle:
                still_over = (self.drag_handle is not None
                              and self._handle_at(pos.x(), pos.y()) is not None)
                self._handle_hovered = still_over
                if still_over:
                    self.setCursor(QtCore.Qt.OpenHandCursor)
                else:
                    self.unsetCursor()
            self.axis_drag_finished.emit(distance)
            return

        if event.button() == QtCore.Qt.LeftButton:
            if self.plane_mode:
                if self._cube_pressed:
                    # the press went to the orientation gizmo, which has
                    # already snapped the view: no drag to finish and, above
                    # all, no sketch point to drop for the release
                    self._cube_pressed = False
                    self._drag_armed = False
                    self._dragging_plane = False
                elif self._dragging_plane:
                    self.plane_drag_finished.emit()
                elif not moved or not self.plane_drag_allowed:
                    # a drawing tool has no drag to have been doing instead,
                    # so the press was a click whatever distance it covered
                    uv = self.plane_point(pos.x(), pos.y())
                    if uv is not None:
                        self.plane_point_clicked.emit(uv[0], uv[1],
                                                      event.modifiers())
                self._dragging_plane = False
                self._drag_armed = False
            elif not moved:
                scheme = (AIS_SelectionScheme.AIS_SelectionScheme_XOR
                          if event.modifiers() & QtCore.Qt.ControlModifier
                          else AIS_SelectionScheme.AIS_SelectionScheme_Replace)
                self._detect(pos.x(), pos.y())
                empty = not self.context.HasDetected()
                self.context.SelectDetected(scheme)
                self.view.Redraw()
                self.selection_changed.emit()
                if empty and event.modifiers() == QtCore.Qt.NoModifier:
                    self.empty_clicked.emit()
        self._button = QtCore.Qt.NoButton

    _wheel_left = 0.0           # turned, but too little to zoom yet

    def wheelEvent(self, event: QtGui.QWheelEvent) -> None:
        if not self._ready:
            return
        delta = event.angleDelta().y()
        if not delta:
            return
        from ..core import prefs as core_prefs
        import time
        now = time.monotonic()
        if now - self._wheel_stamp > 0.35:
            self.before_navigation.emit()
            self._wheel_left = 0.0
        self._wheel_stamp = now
        if core_prefs.prefs().zoom_reversed:
            delta = -delta
        # a smooth or free spinning wheel sends many small turns where an
        # ordinary one sends a notch of 120, and each counts for its size
        turn = delta / 120.0 * core_prefs.prefs().zoom_speed / 100.0
        if turn * self._wheel_left < 0.0:
            self._wheel_left = 0.0          # turned back: at once
        turn += self._wheel_left
        way = 1 if turn > 0 else -1
        # OCCT takes whole steps, a step of 60 zooming 1.6 times: what is
        # too little for one waits for the next turn
        step = int((WHEEL_ZOOM ** abs(turn) - 1.0) * 100.0 + 1e-6)
        self._wheel_left = way * (
            abs(turn) - math.log(1.0 + step / 100.0, WHEEL_ZOOM))
        if not step:
            return
        pos = event.position().toPoint()
        self._realistic_hold()
        with self.camera_only():
            self.view.StartZoomAtPoint(*self._px(pos.x(), pos.y()))
            self.view.ZoomAtPoint(0, 0, way * step, 0)
            try:
                self.view.ZFitAll()
            except Exception:
                pass
            self.refresh_grid()

    def mouseDoubleClickEvent(self, event: QtGui.QMouseEvent) -> None:
        if event.button() == QtCore.Qt.MiddleButton and self._ready:
            # Inventor's habit: a double click on the wheel brings the whole
            # thing back into view, however far it has wandered off
            self._navigating = False
            self._button = QtCore.Qt.NoButton
            self.fit_all(animate=True)
            return
        if event.button() == QtCore.Qt.LeftButton:
            pos = event.position().toPoint()
            if (not self.plane_mode and not self._component_ais
                    and SEL_EDGE in SELECTION_MODES.get(
                        self.selection_mode, ())
                    and self.select_edge_loop(pos.x(), pos.y())):
                return
            if self.plane_mode:
                uv = self.plane_point(pos.x(), pos.y())
                if uv is not None:
                    self.plane_double_clicked.emit(uv[0], uv[1])
                    return
            elif self._component_ais:
                under = self.component_under(pos.x(), pos.y())
                if under is not None:
                    self.component_activated.emit(under)
                    return
        super().mouseDoubleClickEvent(event)

    def event(self, event: QtCore.QEvent) -> bool:
        """Intercept Tab before Qt spends it on focus navigation.

        Tab moves between the heads-up dimension fields while sketching, so
        the widget has to claim it at the event level - keyPressEvent never
        sees Tab otherwise.
        """
        if (event.type() == QtCore.QEvent.KeyPress and self.plane_mode
                and event.key() in (QtCore.Qt.Key_Tab, QtCore.Qt.Key_Backtab)):
            self.plane_key_pressed.emit(QtCore.Qt.Key_Tab, "\t")
            return True
        return super().event(event)

    def keyPressEvent(self, event: QtGui.QKeyEvent) -> None:
        key = event.key()
        if key in self.HELD_KEYS:
            if not event.isAutoRepeat() and self._ready:
                self._held_key = key
                if self.nav_mode != self.HELD_KEYS[key]:
                    self.set_nav_mode(self.HELD_KEYS[key])
            return
        # a command's window is open: a number typed here is its value
        if not event.modifiers() & ~(QtCore.Qt.ShiftModifier
                                     | QtCore.Qt.KeypadModifier):
            from .widgets import ExpressionEdit
            if ExpressionEdit.type_ahead(event.text()):
                return
        # while sketching, keystrokes belong to the heads-up dimension input
        if self.plane_mode and key not in (QtCore.Qt.Key_Escape,
                                           QtCore.Qt.Key_Delete):
            self.plane_key_pressed.emit(key, event.text())
            if key in (QtCore.Qt.Key_Tab, QtCore.Qt.Key_Backtab,
                       QtCore.Qt.Key_Return, QtCore.Qt.Key_Enter):
                return
        if key == QtCore.Qt.Key_Escape and self.nav_mode is not None:
            self.set_nav_mode(None)     # Esc ends the bar's tool first
        elif key == QtCore.Qt.Key_Escape:
            self.escape_pressed.emit()
        elif key in (QtCore.Qt.Key_Delete, QtCore.Qt.Key_Backspace):
            self.delete_pressed.emit()
        elif key in (QtCore.Qt.Key_Return, QtCore.Qt.Key_Enter):
            self.enter_pressed.emit()
            super().keyPressEvent(event)
        elif (not self.plane_mode and key in (QtCore.Qt.Key_F5, QtCore.Qt.Key_End,
                                             QtCore.Qt.Key_PageUp)
              and event.modifiers() in (QtCore.Qt.NoModifier, QtCore.Qt.ShiftModifier)):
            if key == QtCore.Qt.Key_F5:
                self.view_command.emit("next" if event.modifiers() else "previous")
            elif event.modifiers() == QtCore.Qt.NoModifier:
                self.view_command.emit("zoom_selected" if key == QtCore.Qt.Key_End else "look_at")
            else:
                super().keyPressEvent(event)
        elif key == QtCore.Qt.Key_F6:
            self.home_clicked.emit()
        elif key == QtCore.Qt.Key_Home:
            self.before_navigation.emit()
            self.fit_all(animate=True)
        else:
            super().keyPressEvent(event)

    # Inventor's: held down, the left button pans, zooms or orbits
    HELD_KEYS = {QtCore.Qt.Key_F2: "pan", QtCore.Qt.Key_F3: "zoom",
                 QtCore.Qt.Key_F4: "orbit"}
    _held_key = None

    def _let_go_of_key(self) -> None:
        if self._held_key is not None:
            mode, self._held_key = self.HELD_KEYS[self._held_key], None
            if self.nav_mode == mode:
                self.set_nav_mode(None)

    def keyReleaseEvent(self, event: QtGui.QKeyEvent) -> None:
        if event.key() == self._held_key and not event.isAutoRepeat():
            self._let_go_of_key()
            return
        super().keyReleaseEvent(event)

    def focusOutEvent(self, event: QtGui.QFocusEvent) -> None:
        self._let_go_of_key()           # let go of in another window
        super().focusOutEvent(event)

    # ------------------------------------------------------------ context menu

    context_menu_requested = QtCore.Signal(QtCore.QPoint)
    # the house goes home; the arrow beside the cube, or a right click on
    # the cube or the house, asks for the cube's menu
    before_navigation = QtCore.Signal()
    view_command = QtCore.Signal(str)
    home_clicked = QtCore.Signal()
    cube_menu_requested = QtCore.Signal(QtCore.QPoint)
    orbit_menu_requested = QtCore.Signal(QtCore.QPoint)

    def _select_menu_target(self) -> None:
        # Keep a group of selected part faces when its menu is opened.
        ctx = self.context
        if self._model_shape is not None and ctx.HasDetected() and ctx.HasDetectedShape():
            target = ctx.DetectedShape()
            if target.ShapeType() == TopAbs_FACE and any(
                    f.IsSame(target) for f in self.selected_faces()):
                return
        ctx.SelectDetected()

    def _context_menu(self, pos: QtCore.QPoint) -> None:
        self.context_menu_requested.emit(self.mapToGlobal(pos))

    # -------------------------------------------------------------- capture

    def grab_image(self, path: str, clean: bool = False) -> bool:
        """Render the current view straight to an image file.  ``clean``
        leaves out the cube, the navigation buttons, the origin and the
        corner axes, as a document's own picture wants: the model alone."""
        if not self._ready:
            return False
        self._finish_textures()
        if not clean:
            self.view.Redraw()
            return bool(self.view.Dump(path))
        ctx, view = self.context, self.view
        hidden = []
        try:
            from OCP.AIS import AIS_ListOfInteractive
            shown = AIS_ListOfInteractive()
            ctx.DisplayedObjects(shown)
            for obj in shown:
                if obj.TransformPersistence() is not None \
                        or obj in self._origin_ais:
                    hidden.append(obj)
        except Exception:
            hidden = [o for o in self._cube_parts() + list(self._origin_ais)
                      if o is not None]
        try:
            for obj in hidden:
                ctx.Erase(obj, False)
            view.TriedronErase()
            view.Redraw()
            return bool(view.Dump(path))
        finally:
            for obj in hidden:
                ctx.Display(obj, False)
            for obj in self._origin_ais + self._sketch_axes + [self._cube, self._cube_box]:
                if obj is not None:
                    ctx.Deactivate(obj)
            self._show_triad()
            self.redraw()

    def render_image(self, path: str, width: int = 0, height: int = 0,
                     shadows: bool = True, reflections: bool = False,
                     edges: bool = False, white: bool = False,
                     scene: str = "current", floor: str = "none",
                     rotation: float = 0, exposure: float = 0, smooth: bool = False,
                     soft_shadows: bool = False, fov=None, bump=0., bump_map="") -> bool:
        from .quick_scene import scene as temporary_scene, perspective, textures
        if not self._ready:
            return False
        self._finish_textures()
        with perspective(self, fov), temporary_scene(self, scene, floor, rotation, exposure), \
                textures(self, bump, bump_map):

            def render(target):
                return self._render_sized(target, width, height, shadows, reflections, edges,
                                          white, smooth)

            if soft_shadows and shadows and scene != "current":
                from .quick_scene import soft_render
                return soft_render(self, path, render)
            return render(path)

    def _render_sized(self, path, width, height, shadows, reflections, edges, white, smooth):
        if smooth:
            w, h = self.view.Window().Size()
            w, h = width or w, height or h
            if max(w, h) <= 2048 and w*h <= 2200000:
                import tempfile
                with tempfile.TemporaryDirectory() as tmp:
                    target = os.path.join(tmp, "sample.png")
                    if self._render_image(target, w*2, h*2, shadows, reflections, edges, white):
                        source = QtGui.QImage(target)
                        return source.scaled(w, h, QtCore.Qt.IgnoreAspectRatio,
                                             QtCore.Qt.SmoothTransformation).save(path)
        return self._render_image(path, width, height, shadows, reflections, edges, white)

    def _render_image(self, path, width, height, shadows, reflections, edges, white):
        """A ray traced picture of the model as it is framed now."""
        with self.stage(True, shadows, reflections, edges, white) as shoot:
            return shoot(path, width, height)

    @contextlib.contextmanager
    def stage(self, traced: bool = True, shadows: bool = True,
              reflections: bool = False, edges: bool = False,
              white: bool = False):
        """The view cleared for pictures of the model alone, as many as
        wanted: hands back ``shoot(path, width, height)``.

        OpenCASCADE's own ray tracer on the graphics card: real shadows,
        reflections if asked, smoothed edges; or, not ``traced``, the view
        as it is shaded.  The cube, the navigation buttons, the origin and
        the corner axes are taken off for it and put back after, and the
        view is left exactly as it was.
        """
        if not self._ready:
            yield lambda *_a: False
            return
        from OCP.Graphic3d import Graphic3d_RenderingMode
        from OCP.Image import Image_AlienPixMap
        from OCP.V3d import V3d_ImageDumpOptions
        from OCP.Quantity import Quantity_Color, Quantity_TOC_RGB
        from OCP.TCollection import TCollection_AsciiString as _TAS

        ctx, view = self.context, self.view
        params = view.ChangeRenderingParams()
        # the method is read as a flag: pybind hands the enum back by
        # reference, so a copy of it changed along with the setting
        was_traced = (params.Method
                      == Graphic3d_RenderingMode.Graphic3d_RM_RAYTRACING)
        kept = (int(params.RaytracingDepth), bool(params.IsShadowEnabled),
                bool(params.IsReflectionEnabled),
                bool(params.IsAntialiasingEnabled),
                bool(params.IsTransparentShadowEnabled))
        # everything drawn in screen space or about the origin goes
        hidden = []
        try:
            from OCP.AIS import AIS_ListOfInteractive
            shown = AIS_ListOfInteractive()
            ctx.DisplayedObjects(shown)
            for obj in shown:
                if obj.TransformPersistence() is not None \
                        or obj in self._origin_ais:
                    hidden.append(obj)
        except Exception:
            hidden = [o for o in self._cube_parts() + list(self._origin_ais)
                      if o is not None]
        mode = self.display_mode

        def shoot(path, width=0, height=0) -> bool:
            view.Redraw()
            image = Image_AlienPixMap()
            options = V3d_ImageDumpOptions()
            win_w, win_h = view.Window().Size()
            options.Width = int(width or win_w)
            options.Height = int(height or win_h)
            return bool(view.ToPixMap(image, options)) and bool(
                image.Save(_TAS(path)))

        try:
            for obj in hidden:
                ctx.Erase(obj, False)
            view.TriedronErase()
            if white:
                view.SetBgGradientColors(
                    Quantity_Color(1, 1, 1, Quantity_TOC_RGB),
                    Quantity_Color(1, 1, 1, Quantity_TOC_RGB),
                    Aspect_GradientFillMethod.Aspect_GradientFillMethod_Vertical,
                    False)
            if not edges and mode == "shaded_edges":
                self.display_mode = "shaded"
                self._apply_display_mode()
                self._lay_textures()
            if traced:
                params.Method = \
                    Graphic3d_RenderingMode.Graphic3d_RM_RAYTRACING
                params.RaytracingDepth = 4 if reflections else 2
                params.IsShadowEnabled = shadows
                params.IsTransparentShadowEnabled = shadows
                params.IsReflectionEnabled = reflections
                params.IsAntialiasingEnabled = True
                self._first_trace()
            yield shoot
        finally:
            params.Method = (
                Graphic3d_RenderingMode.Graphic3d_RM_RAYTRACING if was_traced
                else Graphic3d_RenderingMode.Graphic3d_RM_RASTERIZATION)
            (params.RaytracingDepth, params.IsShadowEnabled,
             params.IsReflectionEnabled, params.IsAntialiasingEnabled,
             params.IsTransparentShadowEnabled) = kept
            if self.display_mode != mode:
                self.display_mode = mode
                self._apply_display_mode()
                self._lay_textures()
            if white:
                self.apply_background()
            for obj in hidden:
                ctx.Display(obj, False)
            for obj in self._origin_ais + self._sketch_axes + [self._cube, self._cube_box]:
                if obj is not None:
                    ctx.Deactivate(obj)
            self._show_triad()
            self.redraw()

    def shutdown(self) -> None:
        """Let go of the 3D view before Qt takes its window away.

        Called once, as the application quits. On macOS the view outliving
        its window was a crash on every exit (PR #1, from Dan Wakefield).
        """
        if getattr(self, "_shut_down", False):
            return
        self._shut_down = True
        try:
            self.view.Remove()          # detach the OCCT view from its window
        except Exception:
            pass
        self._window = None

# the two curved arrows top right of the cube: anticlockwise above,
# its head pointing left, clockwise below, its head pointing down
for _name, _ends in Viewport.ROLL_ARROWS.items():
    Viewport.CUBE_BUTTONS[_name] = Viewport._roll_arrow(*_ends)

# the navigation bar under the cube's menu arrow, top to bottom
def _circle(cx: float, cy: float, r: float, start: float = 0.0,
            end: float = 360.0, steps: int = 20):
    return tuple((cx + r * math.cos(math.radians(start + (end - start)
                                                  * i / steps)),
                  cy + r * math.sin(math.radians(start + (end - start)
                                                 * i / steps)))
                 for i in range(steps + 1))


_NAV_X, _NAV_TOP, _NAV_STEP = 24, 184, 30
# how tall the little arrow under Orbit is, which the ones below make room for
_NAV_MORE = 12


def _ellipse_arrow(rx: float, ry: float, start: float, end: float,
                   big: float = 1.0):
    """An arrow round an ellipse from ``start`` to ``end`` degrees: its
    line, and its filled head, ``big`` times the usual size."""
    def spot(degrees: float):
        a = math.radians(degrees)
        return rx * math.cos(a), ry * math.sin(a)

    a = math.radians(end)
    tx, ty = -rx * math.sin(a), ry * math.cos(a)
    size = math.hypot(tx, ty)
    tx, ty = tx / size, ty / size
    x, y = spot(end)
    tx, ty = tx * big, ty * big
    return ((tuple(spot(start + (end - start) * i / 24.0)
                   for i in range(25)), False),
            (((x + tx * 4.2, y + ty * 4.2), (x - ty * 2.6, y + tx * 2.6),
              (x + ty * 2.6, y - tx * 2.6)), "filled"))


def _orbit_sign():
    """A ring lying down and one standing up, open where one goes behind
    the other, and each with its arrow."""
    def ring(rx, ry, start, end):
        return tuple((rx * math.cos(math.radians(a)),
                      ry * math.sin(math.radians(a)))
                     for a in (start + (end - start) * i / 24.0
                               for i in range(25)))

    flat, tall = (9.0, 3.8), (3.8, 9.0)
    return (((ring(*tall, -10.0, 190.0), False),)
            + _ellipse_arrow(*flat, 128.0, 385.0, 0.8)
            + _ellipse_arrow(*tall, 215.0, 290.0, 0.8))


_ORBIT_SIGN = _orbit_sign()

# Thin lines, each its own shape at a glance.  A hand to pan; a glass to
# zoom; two rings round each other, each an arrow, to orbit; an arrow square
# to a face to look at it; and what is there between four corners to see it all.
Viewport.CUBE_BUTTONS["nav_pan"] = ((_NAV_X, _NAV_TOP), (
    (((-3.0, -8.0), (-4.2, -5.0), (-7.6, -0.9), (-7.3, 0.6), (-5.9, 0.7),
      (-4.0, -1.4), (-4.0, 5.0), (-3.4, 5.8), (-2.3, 5.8), (-1.7, 5.0),
      (-1.7, 7.2), (-1.1, 8.0), (0.0, 8.0), (0.6, 7.2), (0.6, 6.4),
      (1.2, 7.2), (2.3, 7.2), (2.9, 6.4), (2.9, 4.6), (3.5, 5.4),
      (4.6, 5.4), (5.2, 4.6), (5.2, -3.0), (4.0, -5.6), (4.0, -8.0)), True),
    (((-1.7, 5.0), (-1.7, 0.6)), False),
    (((0.6, 6.4), (0.6, 0.6)), False),
    (((2.9, 4.6), (2.9, 0.6)), False)))
Viewport.CUBE_BUTTONS["nav_zoom"] = ((_NAV_X, _NAV_TOP + _NAV_STEP), (
    (_circle(-1.8, 1.8, 5.4, steps=28), True),
    (((1.6, -2.8), (2.8, -1.6), (8.0, -6.8), (6.8, -8.0)), "filled")))
Viewport.CUBE_BUTTONS["nav_orbit"] = (
    (_NAV_X, _NAV_TOP + 2 * _NAV_STEP),
    _ORBIT_SIGN)
Viewport.CUBE_BUTTONS["nav_orbit_more"] = (
    (_NAV_X, _NAV_TOP + 5 * _NAV_STEP // 2 + _NAV_MORE // 2),
    ((((-3.2, 2.6), (3.2, 2.6), (0.0, -0.8)), "filled"),))
Viewport.CUBE_BUTTONS["nav_look"] = (
    (_NAV_X, _NAV_TOP + 3 * _NAV_STEP + _NAV_MORE), (
    (((-8.0, -4.0), (-2.5, -7.5), (-2.5, 4.0), (-8.0, 7.5)), True),
    (((8.0, 0.0), (3.0, 0.0)), False),
    (((-1.0, 0.0), (3.4, 2.8), (3.4, -2.8)), "filled")))
Viewport.CUBE_BUTTONS["nav_fit"] = (
    (_NAV_X, _NAV_TOP + 4 * _NAV_STEP + _NAV_MORE), (
    *(((((x * 7.5, y * 3.5), (x * 7.5, y * 7.5), (x * 3.5, y * 7.5)), False)
       ) for x in (-1, 1) for y in (-1, 1)),
    (((-3.5, -3.5), (3.5, -3.5), (3.5, 3.5), (-3.5, 3.5)), True)))


def _image_file(data: bytes):
    """A picture's bytes as a file OpenCASCADE can load its texture from,
    written once per picture to the temporary folder."""
    import hashlib
    import tempfile
    if not data:
        return None
    folder = os.path.join(tempfile.gettempdir(), "inventcraft-images")
    path = os.path.join(folder, hashlib.sha1(data).hexdigest() + ".png")
    if not os.path.exists(path):
        try:
            os.makedirs(folder, exist_ok=True)
            with open(path + ".part", "wb") as handle:
                handle.write(data)
            os.replace(path + ".part", path)
        except OSError:
            return None
    return path


def _picture_material(look=None):
    """The white surface under a picture, so its own colours show, lit;
    with an appearance, as shiny as that is."""
    white = Graphic3d_MaterialAspect(
        Graphic3d_NameOfMaterial.Graphic3d_NOM_PLASTER)
    white.SetDiffuseColor(_col((1.0, 1.0, 1.0)))
    white.SetAmbientColor(_col((0.78, 0.78, 0.78)))
    gloss = 0.06
    if look is not None and texturing.is_bumped(look):
        # the light's fall is what shows relief: more of it, less of the
        # even light that hides it
        white.SetAmbientColor(_col((0.45, 0.45, 0.45)))
        gloss = 0.06 + 0.3 * (1.0 - look.roughness) ** 2
        white.SetShininess(0.1 + 0.6 * (1.0 - look.roughness))
    white.SetSpecularColor(_col((gloss, gloss, gloss)))
    return white


def _movable(where) -> bool:
    """Whether a place is only a move and a turn, which something drawn
    can be given; a mirrored one is drawn where it stands."""
    if where.IsIdentity():
        return True
    move = where.Transformation()
    return not move.IsNegative() and abs(move.ScaleFactor() - 1.0) < 1e-9


def _same_body(a, b) -> bool:
    """Whether two shapes are one body in one place.

    IsEqual asks for the very same location object, and an assembly makes
    a new one for every part each time it is rebuilt, moved or not.
    """
    if not a.IsPartner(b) or a.Orientation() != b.Orientation():
        return False
    if a.IsEqual(b):
        return True
    p, q = a.Location().Transformation(), b.Location().Transformation()
    return all(abs(p.Value(i, j) - q.Value(i, j)) < 1e-9
               for i in (1, 2, 3) for j in (1, 2, 3, 4))


def _face_extent(face):
    """How long a face is along its own two directions, in millimetres,
    and whether the first of them runs upright: ((lu, lv), upright).  The
    lengths are measured along the middle of the face, so a curved face
    reports the length round its curve."""
    from OCP.BRep import BRep_Tool
    from OCP.BRepTools import BRepTools
    u0, u1, v0, v1 = BRepTools.UVBounds_s(face)
    surface = BRep_Tool.Surface_s(face)
    if surface is None:
        return None

    def along(fixed, lo, hi, first):
        pts = []
        for i in range(9):
            t = lo + (hi - lo) * i / 8.0
            p = surface.Value(t, fixed) if first else surface.Value(fixed, t)
            pts.append((p.X(), p.Y(), p.Z()))
        length = sum(math.dist(pts[i], pts[i + 1]) for i in range(8))
        rise = abs(pts[-1][2] - pts[0][2])
        span = math.dist(pts[0], pts[-1])
        return length, (rise / span if span > 1e-9 else 0.0)

    lu, ru = along((v0 + v1) / 2.0, u0, u1, True)
    lv, rv = along((u0 + u1) / 2.0, v0, v1, False)
    if lu < 1e-6 or lv < 1e-6:
        return None
    return (lu, lv), ru > 0.7 and ru > rv


_TURNED: dict = {}


def _turned_texture(path: str) -> str:
    """The texture turned a quarter, kept beside the caches so it is made
    once."""
    held = _TURNED.get(path)
    if held and os.path.isfile(held):
        return held
    try:
        from PySide6 import QtGui as _G
        from ..core import prefs
        folder = os.path.join(prefs.config_dir(), "textures")
        os.makedirs(folder, exist_ok=True)
        stamp = int(os.path.getmtime(path))
        out = os.path.join(folder, "%s.%d.turned.png" % (
            os.path.splitext(os.path.basename(path))[0], stamp))
        if not os.path.isfile(out):
            img = _G.QImage(path)
            img.transformed(_G.QTransform().rotate(90)).save(out)
        _TURNED[path] = out
        return out
    except Exception:                                   # noqa: BLE001
        return path
